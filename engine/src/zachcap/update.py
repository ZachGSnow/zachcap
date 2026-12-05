"""Updates from About: whether GitHub has a newer ZachCap, and its installer, downloaded for
the shell to run.

Only ZachCap's own newest release is asked for, over HTTPS, and a redirect is followed only to
GitHub's own hosts. The installer has to be the size GitHub lists and have the SHA-256 it
gives, and is kept as updates/ZachCap-setup.exe in the data folder. The shell runs it only once
Windows says it is signed by ZachCap's publisher and it is newer than the app (lib.rs,
install_update): nothing here decides that it can be trusted. Nothing is sent but the requests:
when you check, and when Look for updates is on, at the start and once a day.
"""

from __future__ import annotations

import contextlib
import hashlib
import http.client
import json
import os
import re
import ssl
import threading
import time
import traceback
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from . import __version__, about, paths

REPO = "ZachGSnow/zachcap"
LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
# The changelog as of a release: What's new in it, for About.
CHANGES = "https://raw.githubusercontent.com/" + REPO + "/v{version}/CHANGELOG.md"
# Where GitHub serves its API, releases and files from. A redirect anywhere else isn't followed.
HOSTS = frozenset(
    {
        "api.github.com",
        "github.com",
        "objects.githubusercontent.com",
        "release-assets.githubusercontent.com",
        "raw.githubusercontent.com",
    }
)
REDIRECTS = 5
TIMEOUT = 30  # seconds without a byte before a request is given up
MOST_ANSWER = 2 * 1024 * 1024  # the release, its checksum file or its changelog
MOST_INSTALLER = 512 * 1024 * 1024  # 0.7.0's was 14 MB
CHUNK = 256 * 1024
SETTING = "check_updates"  # "0" once Look for updates on its own is turned off (it starts on)
EVERY = 24 * 3600
RETRY = 3600  # after a look that failed: offline at the start, or GitHub busy
FILE = "ZachCap-setup.exe"  # the shell runs this one, from folder()
KEPT = "update.json"  # which version FILE is
_VERSION = re.compile(r"v?(\d{1,5})\.(\d{1,5})\.(\d{1,5})")
_DIGEST = re.compile(r"sha256:([0-9a-f]{64})")
_CHECKSUM = re.compile(rb"\s*([0-9a-fA-F]{64})(?![0-9a-fA-F])")


class UpdateError(Exception):
    """Why a check or a download didn't work, as the About page says it."""


class Cancelled(Exception):
    """The download was stopped from the About page."""


def version(text: str) -> tuple[int, int, int] | None:
    """(0, 8, 0) for "0.8.0" or "v0.8.0". None for anything else, a pre-release too."""
    found = _VERSION.fullmatch(text.strip())
    return (int(found[1]), int(found[2]), int(found[3])) if found else None


def is_newer(found: str, current: str | None = None) -> bool:
    """Whether ``found`` is a later version than ``current`` (this one, unless given)."""
    mine, theirs = version(current or __version__), version(found)
    return mine is not None and theirs is not None and theirs > mine


@dataclass(frozen=True)
class Release:
    """GitHub's newest release, and where its installer is."""

    version: str
    published: str  # when, as GitHub says it (ISO 8601)
    installer: str  # the address it downloads from
    size: int
    sha256: str
    changes: str | None  # CHANGELOG.md as of the release, when it is newer and that came


def on_its_own(setting: str | None) -> bool:
    """Whether ZachCap looks for updates by itself, from SETTING: it does unless that was
    turned off."""
    return setting != "0"


def folder() -> Path:
    """Where the installer is downloaded to, the data folder's updates/: the shell looks there."""
    return paths.home() / "updates"


def _connection(host: str) -> http.client.HTTPSConnection:
    """HTTPS to one of GitHub's hosts, its certificate and name checked against Windows'
    trusted roots. No proxy is used (http.client takes none from Windows or the environment)."""
    return http.client.HTTPSConnection(host, timeout=TIMEOUT, context=ssl.create_default_context())


def _allowed(url: str) -> urllib.parse.SplitResult | None:
    parts = urllib.parse.urlsplit(url)
    try:
        port = parts.port
    except ValueError:
        return None
    if (
        parts.scheme != "https"
        or parts.hostname not in HOSTS
        or port not in (None, 443)
        or parts.username is not None
        or parts.password is not None
    ):
        return None
    return parts


def _open(url: str, accept: str) -> tuple[http.client.HTTPConnection, http.client.HTTPResponse]:
    """The answer to GET ``url``, unread, after the redirects GitHub gives, followed only over
    HTTPS to its own hosts. The caller closes the connection."""
    for _ in range(REDIRECTS + 1):
        parts = _allowed(url)
        if parts is None:
            raise UpdateError("GitHub sent the download somewhere else, so it wasn't followed")
        conn = _connection(parts.hostname or "")
        target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        try:
            conn.request(
                "GET", target, headers={"Accept": accept, "User-Agent": f"ZachCap/{__version__}"}
            )
            answer = conn.getresponse()
        except ssl.SSLCertVerificationError as error:
            conn.close()
            why = error.verify_message or "not trusted"
            raise UpdateError(f"GitHub's certificate isn't trusted on this PC ({why})") from None
        except (OSError, http.client.HTTPException):
            conn.close()
            raise UpdateError("GitHub didn't answer. Are you online?") from None
        if answer.status not in (301, 302, 303, 307, 308):
            return conn, answer
        where = answer.getheader("Location")
        conn.close()
        if not where:
            raise UpdateError("GitHub answered with a redirect to nowhere")
        url = urllib.parse.urljoin(url, where)
    raise UpdateError("GitHub redirected too many times")


def _get(url: str, accept: str) -> bytes:
    """A small answer, whole: the release, a checksum file or the changelog."""
    conn, answer = _open(url, accept)
    try:
        if answer.status in (403, 429):
            raise UpdateError("GitHub asks to wait before looking again. Try again in an hour.")
        if answer.status != 200:
            raise UpdateError(f"GitHub answered {answer.status}")
        body = answer.read(MOST_ANSWER + 1)
    except (OSError, http.client.HTTPException):
        raise UpdateError("GitHub stopped answering. Try again.") from None
    finally:
        conn.close()
    if len(body) > MOST_ANSWER:
        raise UpdateError("GitHub's answer was too long")
    return body


def latest() -> Release:
    """GitHub's newest release (it leaves drafts and pre-releases out), with its installer, the
    size and SHA-256 GitHub lists for it, and, when it is newer than this version, its
    changelog."""
    try:
        found = json.loads(_get(LATEST, "application/vnd.github+json"))
    except ValueError:
        raise UpdateError("GitHub's answer couldn't be read") from None
    if not isinstance(found, dict):
        raise UpdateError("GitHub's answer couldn't be read")
    tag = found.get("tag_name")
    number = version(tag) if isinstance(tag, str) and tag.startswith("v") else None
    if number is None:
        raise UpdateError("GitHub's newest release has no version number")
    text = "{}.{}.{}".format(*number)
    name = f"ZachCap_{text}_x64-setup.exe"
    listed = found.get("assets")
    assets = (
        [asset for asset in listed if isinstance(asset, dict)] if isinstance(listed, list) else []
    )
    installer = next((asset for asset in assets if asset.get("name") == name), None)
    if installer is None:
        raise UpdateError(f"ZachCap {text} has no installer on GitHub yet")
    size, address = installer.get("size"), installer.get("browser_download_url")
    if (
        not isinstance(size, int)
        or isinstance(size, bool)
        or not 0 < size <= MOST_INSTALLER
        or not isinstance(address, str)
    ):
        raise UpdateError(f"ZachCap {text}'s installer isn't listed properly on GitHub")
    digest = installer.get("digest")
    given = _DIGEST.fullmatch(digest) if isinstance(digest, str) else None
    sha256 = given[1] if given else _checksum(assets, name)
    published = found.get("published_at")
    changes = None
    if is_newer(text):
        with contextlib.suppress(UpdateError):
            changes = _get(CHANGES.format(version=text), "text/plain").decode("utf-8", "replace")
    return Release(
        text, published if isinstance(published, str) else "", address, size, sha256, changes
    )


def _checksum(assets: list[dict], name: str) -> str:
    """The SHA-256 in the release's NAME.sha256 file, when GitHub lists none for the installer."""
    listed = next((asset for asset in assets if asset.get("name") == f"{name}.sha256"), None)
    address = listed.get("browser_download_url") if listed else None
    if not isinstance(address, str):
        raise UpdateError("GitHub lists no SHA-256 for the installer, so it isn't downloaded")
    found = _CHECKSUM.match(_get(address, "application/octet-stream"))
    if not found:
        raise UpdateError("The installer's SHA-256 file couldn't be read")
    return found[1].decode("ascii").lower()


def _why(error: OSError | http.client.HTTPException) -> str:
    if isinstance(error, OSError) and error.strerror:
        return error.strerror
    return str(error) or type(error).__name__


def download(release: Release, progress: Callable[[int], None], stop: threading.Event) -> Path:
    """The release's installer, downloaded to folder() as FILE: only once all of it is there,
    the size GitHub lists and with the SHA-256 it gives. What is cut off or wrong is deleted."""
    where = folder()
    where.mkdir(parents=True, exist_ok=True)
    part = where / f"{FILE}.part"
    digest = hashlib.sha256()
    done = 0
    try:
        conn, answer = _open(release.installer, "application/octet-stream")
        try:
            if answer.status != 200:
                raise UpdateError(f"GitHub answered {answer.status} for the installer")
            with part.open("wb") as out:
                while chunk := answer.read(CHUNK):
                    if stop.is_set():
                        raise Cancelled
                    done += len(chunk)
                    if done > release.size:
                        raise UpdateError(
                            "The installer is bigger than GitHub lists, so it was deleted"
                        )
                    digest.update(chunk)
                    out.write(chunk)
                    progress(done)
        except (OSError, http.client.HTTPException) as error:
            raise UpdateError(f"The download stopped ({_why(error)}). Try again.") from None
        finally:
            conn.close()
        if done != release.size:
            raise UpdateError("The download stopped before the end. Try again.")
        if digest.hexdigest() != release.sha256:
            raise UpdateError(
                "The installer isn't the one GitHub lists (its SHA-256 differs), so it was deleted"
            )
        try:
            (where / KEPT).unlink(missing_ok=True)
            os.replace(part, where / FILE)
            (where / KEPT).write_text(json.dumps({"version": release.version}), encoding="utf-8")
        except OSError as error:
            raise UpdateError(f"The installer couldn't be saved ({_why(error)})") from None
    finally:
        part.unlink(missing_ok=True)
    return where / FILE


def waiting() -> str | None:
    """The version of the installer downloaded and waiting to be run, when it is newer than
    this one."""
    where = folder()
    try:
        kept = json.loads((where / KEPT).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    found = kept.get("version") if isinstance(kept, dict) else None
    if isinstance(found, str) and is_newer(found) and (where / FILE).is_file():
        return found
    return None


def tidy() -> None:
    """At the start: a download that was cut off, and an installer that has been run (it isn't
    newer than this version now), are deleted. One still running stays until the next start."""
    where = folder()
    if not where.is_dir():
        return
    (where / f"{FILE}.part").unlink(missing_ok=True)
    if waiting() is None:
        for name in (FILE, KEPT):
            with contextlib.suppress(OSError):
                (where / name).unlink(missing_ok=True)


def _when(seconds: float | None) -> str | None:
    if seconds is None:
        return None
    return datetime.fromtimestamp(seconds, UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


class Updates:
    """The last look at GitHub and the download, for About. One download at a time."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._found: Release | None = None
        self._checked: float | None = None
        self._error: str | None = None
        self._checking = False
        self._loading: threading.Thread | None = None
        self._stop = threading.Event()
        self._done = 0
        self._failed: str | None = None

    def check(self) -> None:
        """Ask GitHub now. What it said, or why it didn't, is kept for state(); a look that
        fails keeps what the last one found."""
        with self._lock:
            if self._checking:
                return
            self._checking = True
        found, error = None, None
        try:
            found = latest()
        except UpdateError as exc:
            error = str(exc)
        except Exception:  # never let a look end the thread that asked
            traceback.print_exc()
            error = "The look for updates failed"
        with self._lock:
            self._checking = False
            self._checked = time.time()
            self._error = error
            if found is not None:
                self._found = found

    def download(self) -> None:
        """Download the newest release's installer in the background, unless it is here."""
        with self._lock:
            found = self._found
            if found is None or not is_newer(found.version):
                raise UpdateError("There's no newer version to download. Check for updates first.")
            if self._loading is not None and self._loading.is_alive():
                return
            if waiting() == found.version:
                return
            self._stop = threading.Event()
            self._done = 0
            self._failed = None
            self._loading = threading.Thread(
                target=self._download, args=(found, self._stop), name="zachcap-update", daemon=True
            )
            self._loading.start()

    def _download(self, release: Release, stop: threading.Event) -> None:
        failed = None
        try:
            download(release, self._progress, stop)
        except Cancelled:
            pass
        except UpdateError as exc:
            failed = str(exc)
        except Exception:
            traceback.print_exc()
            failed = "The download failed"
        with self._lock:
            self._failed = failed

    def _progress(self, done: int) -> None:
        self._done = done

    def cancel(self) -> None:
        with self._lock:
            self._stop.set()

    def state(self, auto: bool) -> dict:
        """What About shows: this version, the newest on GitHub and the download."""
        ready = waiting()
        with self._lock:
            found = self._found
            loading = self._loading is not None and self._loading.is_alive()
            if ready is not None and found is not None and ready != found.version:
                ready = None  # an older download; the newest replaces it
            download = {
                "state": "downloading"
                if loading
                else "ready"
                if ready
                else "failed"
                if self._failed
                else "idle",
                "version": ready or (found.version if found else None),
                "done": self._done if loading else 0,
                "total": found.size if found else 0,
                "error": None if loading or ready else self._failed,
            }
            return {
                "current": __version__,
                "installed": about.build() is not None,
                "auto": auto,
                "checking": self._checking,
                "checked_at": _when(self._checked),
                "error": self._error,
                "latest": None
                if found is None
                else {
                    "version": found.version,
                    "published": found.published,
                    "size": found.size,
                    "changes": found.changes,
                },
                "newer": found is not None and is_newer(found.version),
                "download": download,
            }

    def due(self) -> bool:
        """Whether a look on its own is due: none yet, a day since the last, or an hour since
        one that failed."""
        with self._lock:
            if self._checked is None:
                return True
            return time.time() - self._checked >= (RETRY if self._error else EVERY)

    def run_forever(self, auto: Callable[[], bool]) -> None:
        """Look on its own while Look for updates is on: a minute after the start, then once a
        day (an hour after a look that failed)."""
        time.sleep(60)
        while True:
            try:
                if self.due() and auto():
                    self.check()
            except Exception:
                traceback.print_exc()
            time.sleep(600)
