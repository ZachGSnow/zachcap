"""Updates from About (update.py): GitHub's newest release, its installer downloaded and
checked, and what About is told. GitHub is a stand-in here: nothing goes out."""

import hashlib
import io
import json
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from zachcap import __version__, update
from zachcap.api import create_app

AUTH = {"Authorization": "Bearer test-token"}
LOCAL = "http://127.0.0.1"
INSTALLER = b"MZ" + bytes(range(256)) * 300
SHA = hashlib.sha256(INSTALLER).hexdigest()
NEWER = "99.0.0"
STORED = "https://release-assets.githubusercontent.com/github-production-release-asset/1/x?sig=s"


class Answer:
    """One of GitHub's answers: a status, headers and a body read in pieces."""

    def __init__(self, status: int, body: bytes = b"", headers: dict | None = None, cut: int = -1):
        self.status = status
        self._body = io.BytesIO(body)
        self._headers = headers or {}
        self._cut = cut  # the connection drops after this many bytes

    def getheader(self, name: str, default=None):
        return self._headers.get(name, default)

    def read(self, size: int = -1) -> bytes:
        if 0 <= self._cut <= self._body.tell():
            raise ConnectionResetError(10054, "The connection was reset")
        if self._cut >= 0:
            size = min(size if size >= 0 else self._cut, self._cut - self._body.tell())
        return self._body.read(size)


class GitHub:
    """A stand-in for GitHub's hosts: an answer for each address, and what was asked."""

    def __init__(self) -> None:
        self.answers: dict[str, object] = {}
        self.asked: list[tuple[str, dict]] = []
        self.down = False

    def connection(self, host: str):
        github = self

        class Connection:
            def request(self, method: str, target: str, headers: dict | None = None) -> None:
                assert method == "GET"
                if github.down:
                    raise OSError(10065, "A socket operation was attempted to an unreachable host")
                self.address = f"https://{host}{target}"
                github.asked.append((self.address, headers or {}))

            def getresponse(self):
                found = github.answers.get(self.address)
                return found() if callable(found) else (found or Answer(404))

            def close(self) -> None:
                pass

        return Connection()

    def release(self, version: str = NEWER, digest: bool = True, **change) -> dict:
        """GitHub's newest release: ``version``, its installer (moved to GitHub's file host,
        as GitHub does), and its changelog."""
        name = f"ZachCap_{version}_x64-setup.exe"
        address = f"https://github.com/ZachGSnow/zachcap/releases/download/v{version}/{name}"
        asset = {"name": name, "size": len(INSTALLER), "browser_download_url": address}
        if digest:
            asset["digest"] = f"sha256:{SHA}"
        found = {
            "tag_name": f"v{version}",
            "published_at": "2026-12-20T10:00:00Z",
            "assets": [asset],
        }
        found.update(change)
        self.answers[update.LATEST] = lambda: Answer(200, json.dumps(found).encode())
        self.answers[address] = lambda: Answer(302, headers={"Location": STORED})
        self.answers[STORED] = lambda: Answer(
            200, INSTALLER, {"Content-Length": str(len(INSTALLER))}
        )
        changes = f"## {version} - 2026-12-20\n\nBigger.\n\n### New\n\n- **A thing.**\n"
        self.answers[update.CHANGES.format(version=version)] = lambda: Answer(200, changes.encode())
        return found


@pytest.fixture
def github(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> GitHub:
    monkeypatch.setenv("ZACHCAP_HOME", str(tmp_path))
    stand_in = GitHub()
    monkeypatch.setattr(update, "_connection", stand_in.connection)
    return stand_in


def test_version_numbers():
    assert update.version("0.8.0") == (0, 8, 0)
    assert update.version("v0.10.2") == (0, 10, 2)
    assert update.version("0.8.0-rc.1") is None
    assert update.version("nightly") is None
    assert update.is_newer("0.10.0", "0.9.9")
    assert not update.is_newer("0.8.0", "0.8.0")
    assert not update.is_newer("0.7.9", "0.8.0")
    assert not update.is_newer("nightly", "0.8.0")
    assert update.is_newer(NEWER) and not update.is_newer(__version__)


def test_the_newest_release_with_what_is_new_in_it(github: GitHub):
    github.release()
    found = update.latest()
    assert (found.version, found.size, found.sha256) == (NEWER, len(INSTALLER), SHA)
    assert found.published == "2026-12-20T10:00:00Z"
    assert found.changes is not None and found.changes.startswith(f"## {NEWER} - 2026-12-20")
    first, headers = github.asked[0]
    assert first == update.LATEST
    assert headers["User-Agent"] == f"ZachCap/{__version__}"


def test_no_changelog_is_fetched_for_a_release_that_isnt_newer(github: GitHub):
    github.release("0.0.1")
    found = update.latest()
    assert found.version == "0.0.1" and found.changes is None
    assert [address for address, _ in github.asked] == [update.LATEST]


def test_the_sha256_file_when_github_lists_no_digest(github: GitHub):
    found = github.release(digest=False)
    name = f"ZachCap_{NEWER}_x64-setup.exe"
    address = f"https://github.com/ZachGSnow/zachcap/releases/download/v{NEWER}/{name}.sha256"
    found["assets"].append({"name": f"{name}.sha256", "size": 90, "browser_download_url": address})
    github.answers[update.LATEST] = lambda: Answer(200, json.dumps(found).encode())
    github.answers[address] = lambda: Answer(200, f"{SHA.upper()}  {name}\n".encode())
    assert update.latest().sha256 == SHA

    found["assets"].pop()
    with pytest.raises(update.UpdateError, match="no SHA-256"):
        update.latest()


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"tag_name": "nightly"}, "no version number"),
        ({"tag_name": "0.9.0"}, "no version number"),
        ({"assets": []}, "has no installer"),
        ({"assets": "none"}, "has no installer"),
    ],
)
def test_a_release_that_cant_be_used(github: GitHub, change: dict, why: str):
    github.release(**change)
    with pytest.raises(update.UpdateError, match=why):
        update.latest()


@pytest.mark.parametrize("size", [0, True, update.MOST_INSTALLER + 1, "13707968"])
def test_an_installer_listed_wrongly(github: GitHub, size):
    found = github.release()
    found["assets"][0]["size"] = size
    github.answers[update.LATEST] = lambda: Answer(200, json.dumps(found).encode())
    with pytest.raises(update.UpdateError, match="isn't listed properly"):
        update.latest()


def test_when_github_doesnt_answer_well(github: GitHub):
    github.down = True
    with pytest.raises(update.UpdateError, match="didn't answer"):
        update.latest()
    github.down = False
    for status, why in ((403, "asks to wait"), (429, "asks to wait"), (500, "answered 500")):
        github.answers[update.LATEST] = Answer(status)
        with pytest.raises(update.UpdateError, match=why):
            update.latest()
    github.answers[update.LATEST] = lambda: Answer(200, b"<html>")
    with pytest.raises(update.UpdateError, match="couldn't be read"):
        update.latest()
    github.answers[update.LATEST] = lambda: Answer(200, b" " * (update.MOST_ANSWER + 1))
    with pytest.raises(update.UpdateError, match="too long"):
        update.latest()


@pytest.mark.parametrize(
    "where",
    [
        "https://example.com/ZachCap-setup.exe",
        "http://release-assets.githubusercontent.com/x",
        "https://release-assets.githubusercontent.com:8443/x",
        "https://user@release-assets.githubusercontent.com/x",
        "https://github.com.example.com/x",
        "file:///C:/Windows/notepad.exe",
    ],
)
def test_a_redirect_is_followed_only_to_github(github: GitHub, where: str):
    found = update.Release(
        NEWER, "", "https://github.com/ZachGSnow/zachcap/x", len(INSTALLER), SHA, None
    )
    github.answers[found.installer] = lambda: Answer(302, headers={"Location": where})
    with pytest.raises(update.UpdateError, match="somewhere else"):
        update.download(found, lambda done: None, threading.Event())
    assert [address for address, _ in github.asked] == [found.installer]
    assert not list(update.folder().iterdir())


def test_redirects_that_go_nowhere_or_round(github: GitHub):
    found = update.Release(
        NEWER, "", "https://github.com/ZachGSnow/zachcap/x", len(INSTALLER), SHA, None
    )
    github.answers[found.installer] = lambda: Answer(302)
    with pytest.raises(update.UpdateError, match="nowhere"):
        update.download(found, lambda done: None, threading.Event())
    github.answers[found.installer] = lambda: Answer(
        301, headers={"Location": "/ZachGSnow/zachcap/x"}
    )
    with pytest.raises(update.UpdateError, match="too many"):
        update.download(found, lambda done: None, threading.Event())
    assert len(github.asked) == 1 + update.REDIRECTS + 1


def test_the_installer_is_downloaded_checked_and_kept(github: GitHub):
    github.release()
    found = update.latest()
    seen: list[int] = []
    path = update.download(found, seen.append, threading.Event())
    assert path == update.folder() / update.FILE
    assert path.read_bytes() == INSTALLER
    assert seen[-1] == len(INSTALLER) and seen == sorted(seen)
    assert sorted(p.name for p in update.folder().iterdir()) == [update.FILE, update.KEPT]
    assert update.waiting() == NEWER
    assert [address for address, _ in github.asked][-2:] == [found.installer, STORED]


@pytest.mark.parametrize(
    ("body", "cut", "why"),
    [
        (INSTALLER[:-1] + b"!", -1, "SHA-256 differs"),
        (INSTALLER[:-10], -1, "before the end"),
        (INSTALLER + b"more", -1, "bigger than GitHub lists"),
        (INSTALLER, 4096, "The download stopped \\(The connection was reset\\)"),
    ],
)
def test_a_wrong_or_cut_off_download_is_deleted(github: GitHub, body: bytes, cut: int, why: str):
    github.release()
    found = update.latest()
    github.answers[STORED] = lambda: Answer(200, body, cut=cut)
    with pytest.raises(update.UpdateError, match=why):
        update.download(found, lambda done: None, threading.Event())
    assert not list(update.folder().iterdir())
    assert update.waiting() is None


def test_stopping_a_download_leaves_nothing(github: GitHub):
    github.release()
    found = update.latest()
    stop = threading.Event()
    stop.set()
    with pytest.raises(update.Cancelled):
        update.download(found, lambda done: None, stop)
    assert not list(update.folder().iterdir())


def test_a_newer_download_replaces_an_older_one(github: GitHub):
    github.release()
    update.download(update.latest(), lambda done: None, threading.Event())
    github.release("99.1.0")
    update.download(update.latest(), lambda done: None, threading.Event())
    assert update.waiting() == "99.1.0"
    assert sorted(p.name for p in update.folder().iterdir()) == [update.FILE, update.KEPT]


def test_tidy_keeps_only_an_installer_still_to_run(github: GitHub):
    where = update.folder()
    where.mkdir()
    (where / f"{update.FILE}.part").write_bytes(b"half")
    (where / update.FILE).write_bytes(INSTALLER)
    (where / update.KEPT).write_text(json.dumps({"version": NEWER}), encoding="utf-8")
    update.tidy()
    assert sorted(p.name for p in where.iterdir()) == [update.FILE, update.KEPT]

    (where / update.KEPT).write_text(json.dumps({"version": __version__}), encoding="utf-8")
    update.tidy()  # it was run: this is that version now
    assert not list(where.iterdir())
    update.tidy()  # nothing there, or no folder at all, is fine


def wait_for_download(updates: update.Updates) -> dict:
    for _ in range(200):
        state = updates.state(auto=False)
        if state["download"]["state"] != "downloading":
            return state
        time.sleep(0.02)
    raise AssertionError("the download didn't end")


def test_what_about_is_told(github: GitHub):
    updates = update.Updates()
    state = updates.state(auto=False)
    assert state["current"] == __version__
    assert state["installed"] is False  # tests run from the source
    assert (state["latest"], state["newer"], state["checked_at"], state["error"]) == (
        None,
        False,
        None,
        None,
    )
    assert state["download"] == {
        "state": "idle",
        "version": None,
        "done": 0,
        "total": 0,
        "error": None,
    }
    with pytest.raises(update.UpdateError, match="Check for updates first"):
        updates.download()

    github.down = True
    updates.check()
    state = updates.state(auto=True)
    assert state["auto"] is True
    assert state["error"].startswith("GitHub didn't answer") and state["checked_at"].endswith("Z")

    github.down = False
    github.release()
    updates.check()
    state = updates.state(auto=False)
    assert state["error"] is None and state["newer"] is True
    assert state["latest"]["version"] == NEWER and state["latest"]["size"] == len(INSTALLER)
    assert state["latest"]["changes"].startswith(f"## {NEWER}")

    github.down = True
    updates.check()  # a look that fails keeps what the last one found
    state = updates.state(auto=False)
    assert state["latest"]["version"] == NEWER and state["error"] is not None

    github.down = False
    updates.download()
    state = wait_for_download(updates)
    assert state["download"] == {
        "state": "ready",
        "version": NEWER,
        "done": 0,
        "total": len(INSTALLER),
        "error": None,
    }
    updates.download()  # already here: nothing more is asked
    assert wait_for_download(updates)["download"]["state"] == "ready"


def test_a_look_on_its_own_is_due_daily_or_an_hour_after_one_that_failed(github: GitHub):
    updates = update.Updates()
    assert updates.due()  # none yet
    github.release()
    updates.check()
    assert not updates.due()
    updates._checked -= update.EVERY - 60
    assert not updates.due()
    updates._checked -= 60
    assert updates.due()

    github.down = True  # offline when ZachCap started, say
    updates.check()
    assert not updates.due()
    updates._checked -= update.RETRY
    assert updates.due()
    github.down = False
    updates.check()
    updates._checked -= update.RETRY
    assert not updates.due()  # it worked: a day again


def test_a_failed_download_says_why_until_the_next(github: GitHub):
    github.release()
    github.answers[STORED] = lambda: Answer(200, INSTALLER[:100])
    updates = update.Updates()
    updates.check()
    updates.download()
    state = wait_for_download(updates)
    assert state["download"]["state"] == "failed"
    assert "before the end" in state["download"]["error"]
    github.release()
    updates.download()
    assert wait_for_download(updates)["download"]["state"] == "ready"


def test_an_older_download_isnt_offered_for_a_newer_release(github: GitHub):
    github.release()
    update.download(update.latest(), lambda done: None, threading.Event())
    updates = update.Updates()
    assert updates.state(auto=False)["download"]["state"] == "ready"  # after a restart
    github.release("99.1.0")
    updates.check()
    state = updates.state(auto=False)
    assert state["download"]["state"] == "idle" and state["download"]["version"] == "99.1.0"


# The page --------------------------------------------------------------------------------------


@pytest.fixture
def client(github: GitHub) -> TestClient:
    return TestClient(create_app("test-token"), base_url=LOCAL)


def test_updates_from_the_page(client: TestClient, github: GitHub):
    # Looking on its own starts on, and stays off once turned off.
    assert client.get("/api/settings", headers=AUTH).json()["check_updates"] is True
    assert client.get("/api/update", headers=AUTH).json()["auto"] is True
    client.put("/api/settings", headers=AUTH, json={"check_updates": False})
    assert client.get("/api/settings", headers=AUTH).json()["check_updates"] is False
    assert client.get("/api/update", headers=AUTH).json()["auto"] is False
    client.put("/api/settings", headers=AUTH, json={"check_updates": True})
    assert client.get("/api/settings", headers=AUTH).json()["check_updates"] is True
    assert (update.on_its_own(None), update.on_its_own("1"), update.on_its_own("0")) == (
        True,
        True,
        False,
    )

    state = client.get("/api/update", headers=AUTH).json()
    assert state["auto"] is True and state["latest"] is None
    refused = client.post("/api/update/download", headers=AUTH)
    assert refused.status_code == 409 and "Check for updates first" in refused.json()["detail"]

    github.release()
    state = client.post("/api/update/check", headers=AUTH).json()
    assert state["newer"] is True and state["latest"]["version"] == NEWER
    client.post("/api/update/download", headers=AUTH)
    for _ in range(200):
        state = client.get("/api/update", headers=AUTH).json()
        if state["download"]["state"] != "downloading":
            break
        time.sleep(0.02)
    assert state["download"]["state"] == "ready"
    assert client.post("/api/update/cancel", headers=AUTH).status_code == 200

    for method, path in (
        ("get", "/api/update"),
        ("post", "/api/update/check"),
        ("post", "/api/update/download"),
    ):
        assert getattr(client, method)(path).status_code == 401
