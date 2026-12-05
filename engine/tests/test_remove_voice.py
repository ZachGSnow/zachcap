"""Taking a voice out of a meeting (somebody talking in the background): the lines leave the
transcript and everything made from it and can be brought back; processing takes out the
voices of people taken out of every meeting, and again the ones taken out before; the
recording can be silenced where they talked, never over somebody still in the meeting."""

import json
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf
from fastapi.testclient import TestClient

from zachcap import audio, pipeline, redact, related, zachcore
from zachcap.api import create_app
from zachcap.diarize import EMBEDDING_MODEL, Diarization
from zachcap.store import REDACTED, Store
from zachcap.transcript import Turn, Word
from zachcap.voiceprint import Match

LOCAL = "http://127.0.0.1"
AUTH = {"Authorization": "Bearer test-token"}
YOU, DANA, CHATTER = (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)


def unit(values) -> np.ndarray:
    vector = np.array(values, dtype=np.float32)
    return vector / np.linalg.norm(vector)


def a_meeting(store: Store, folder: Path = Path("somewhere")) -> tuple[int, dict[str, int]]:
    """You on the mic, Dana on the call, and somebody in the room talking about lunch."""
    meeting = store.create_meeting(
        "Weekly sync", "2026-12-01T09:00:00", folder, duration=20.0, status="ready"
    )
    me, dana = store.me()["id"], store.person_id("Dana")
    voices = {
        "you": store.add_speaker(
            meeting, "mic", "You", unit(YOU), 8.0, (0.0, 3.0), Match(me, 0.9, "confirmed")
        ),
        "dana": store.add_speaker(
            meeting, "system", "Dana", unit(DANA), 3.0, (3.0, 6.0), Match(dana, 0.9, "auto")
        ),
        "chatter": store.add_speaker(
            meeting,
            "mic",
            "Speaker 1",
            unit(CHATTER),
            6.0,
            (8.0, 11.0),
            Match(None, 0.2, "unknown"),
        ),
    }
    store.add_segments(
        meeting,
        [
            (voices["you"], "mic", 0.0, 3.0, "Morning, shall we start", 0.9),
            (voices["dana"], "system", 3.0, 6.0, "Yes, the backups ran fine", 0.9),
            (voices["you"], "mic", 6.0, 8.0, "Good, next item", 0.9),
            (voices["chatter"], "mic", 8.0, 11.0, "Did anyone order the pizza for lunch", 0.9),
            (voices["chatter"], "mic", 12.0, 15.0, "My parcel number is zebra55", 0.9),
            (voices["you"], "mic", 15.0, 18.0, "That's all for today", 0.9),
        ],
    )
    store.refresh_status(meeting)
    return meeting, voices


def said_by(store: Store, meeting: int, voice: int) -> list[str]:
    return [row["text"] for row in store.transcript(meeting) if row["meeting_speaker_id"] == voice]


# The store --------------------------------------------------------------------------------------


def test_a_voice_taken_out_leaves_the_transcript_and_search_and_comes_back(tmp_path: Path):
    store = Store(tmp_path / "test.db")
    meeting, voices = a_meeting(store)
    assert store.meeting(meeting)["status"] == "needs_names"  # "Who's Speaker 1?"
    pizza = next(row["id"] for row in store.transcript(meeting) if "pizza" in row["text"])
    store.edit_segment(pizza, "Did anyone order pizza")
    assert store.voice_named(meeting, "Speaker 1") == voices["chatter"]

    assert store.remove_voice(voices["chatter"]) == 2
    assert store.remove_voice(voices["chatter"]) == 0  # out already

    assert [row["text"] for row in store.transcript(meeting)] == [
        "Morning, shall we start",
        "Yes, the backups ran fine",
        "Good, next item",
        "That's all for today",
    ]
    assert store.search("pizza") == [] and store.search("zebra55") == []
    assert store.refresh_status(meeting) == "ready"  # nobody is left to name
    assert store.voice_named(meeting, "Speaker 1") is None  # not an action item's owner
    out = store.removed_voices(meeting)
    assert [(v["id"], v["lines"], v["seconds"]) for v in out] == [(voices["chatter"], 2, 6.0)]

    assert store.bring_back_voice(voices["chatter"]) == 2
    back = [
        (row["start"], row["text"], row["edited"])
        for row in store.transcript(meeting)
        if row["meeting_speaker_id"] == voices["chatter"]
    ]
    assert back == [(8.0, "Did anyone order pizza", 1), (12.0, "My parcel number is zebra55", 0)]
    assert store.search("pizza") and store.removed_voices(meeting) == []
    assert store.bring_back_voice(voices["chatter"]) == 0
    store.close()


def test_a_redaction_reaches_the_lines_of_a_voice_taken_out(tmp_path: Path):
    store = Store(tmp_path / "test.db")
    meeting, voices = a_meeting(store)
    store.remove_voice(voices["chatter"])

    redact.redact(store, meeting, 11.5, 16.0, with_audio=False)

    store.bring_back_voice(voices["chatter"])
    assert said_by(store, meeting, voices["chatter"]) == ["Did anyone order the pizza for lunch"]
    assert said_by(store, meeting, voices["you"])[-1] == REDACTED  # reaches into it
    store.close()
    for path in tmp_path.glob("test.db*"):
        assert b"zebra55" not in path.read_bytes(), path.name


def test_a_line_given_to_a_voice_taken_out_goes_with_it(tmp_path: Path):
    store = Store(tmp_path / "test.db")
    meeting, voices = a_meeting(store)
    store.remove_voice(voices["chatter"])
    stray = next(row["id"] for row in store.transcript(meeting) if row["text"] == "Good, next item")

    store.reassign_segment(stray, speaker_id=voices["chatter"])

    assert store.segment(stray) is None
    assert [voice["lines"] for voice in store.removed_voices(meeting)] == [3]
    store.bring_back_voice(voices["chatter"])
    assert "Good, next item" in said_by(store, meeting, voices["chatter"])
    store.close()


def test_processing_again_forgets_the_lines_taken_out_with_the_old_voices(tmp_path: Path):
    store = Store(tmp_path / "test.db")
    meeting, voices = a_meeting(store)
    store.remove_voice(voices["chatter"])

    prints = store.removed_voiceprints(meeting)
    store.clear_results(meeting)

    assert [(track, round(float(v @ unit(CHATTER)), 3)) for track, v in prints] == [("mic", 1.0)]
    assert store.removed_voices(meeting) == []
    assert store.db.execute("SELECT COUNT(*) FROM removed_lines").fetchone()[0] == 0
    store.close()


# Taking out, on a meeting's page ----------------------------------------------------------------


def test_taking_a_voice_out_of_later_meetings_learns_it_as_a_background_voice(tmp_path: Path):
    store = Store(tmp_path / "test.db")
    meeting, voices = a_meeting(store)

    result = pipeline.take_out(store, meeting, str(voices["chatter"]), later=True)

    assert result == {"lines": 2, "person": "Background voice"}
    person = store.person(store.person_id("Background voice", create=False))
    assert person["always_removed"] == 1
    assert len(store.voice_library(EMBEDDING_MODEL)[person["id"]]) == 1  # their voice, learned
    voice = store.speaker(voices["chatter"])
    assert (voice["person_id"], voice["status"]) == (person["id"], "confirmed")
    assert voice["removed_at"] and store.meeting(meeting)["status"] == "ready"

    # Another one is somebody else, unless named so.
    other, more = a_meeting(store)
    taken = pipeline.take_out(store, other, str(more["chatter"]), later=True)
    assert taken["person"] == "Background voice 2"
    again, third = a_meeting(store)
    named = pipeline.take_out(store, again, str(third["chatter"]), later=True, name=" Next  door ")
    assert named["person"] == "Next door"
    # Dana, recognized: she is the one taken out of later meetings.
    assert pipeline.take_out(store, again, str(third["dana"]), later=True)["person"] == "Dana"
    assert store.person(store.person_id("Dana"))["always_removed"] == 1
    store.close()


def test_your_voice_stays_and_a_voice_heard_too_little_is_taken_out_of_its_meeting_only(
    tmp_path: Path,
):
    store = Store(tmp_path / "test.db")
    meeting, voices = a_meeting(store)
    brief = store.add_speaker(
        meeting, "mic", "Speaker 2", None, 1.0, None, Match(None, 0.0, "minor")
    )
    store.add_segments(meeting, [(brief, "mic", 19.0, 19.5, "Bye", 0.9)])

    with pytest.raises(ValueError, match="^That's your voice"):
        pipeline.take_out(store, meeting, str(voices["you"]))
    with pytest.raises(ValueError, match="your name"):
        pipeline.take_out(store, meeting, str(voices["chatter"]), later=True, name="me")
    store.rename_person(store.me()["id"], "Robin Gray")
    with pytest.raises(ValueError, match="your name"):  # names are told apart without case
        pipeline.take_out(store, meeting, str(voices["chatter"]), later=True, name="robin GRAY")
    with pytest.raises(ValueError, match="too little"):
        pipeline.take_out(store, meeting, str(brief), later=True)
    assert store.speaker(voices["chatter"])["removed_at"] is None  # nothing happened

    assert pipeline.take_out(store, meeting, str(brief)) == {"lines": 1, "person": None}
    with pytest.raises(ValueError, match="already"):
        pipeline.take_out(store, meeting, str(brief))
    assert store.person(store.me()["id"])["always_removed"] == 0
    store.set_always_removed(store.me()["id"], True)  # never yours
    assert store.person(store.me()["id"])["always_removed"] == 0
    store.close()


def test_confirming_matches_leaves_a_voice_taken_out_alone(tmp_path: Path):
    store = Store(tmp_path / "test.db")
    meeting, voices = a_meeting(store)
    pipeline.take_out(store, meeting, str(voices["dana"]))

    assert pipeline.confirm_matches(store, meeting) == 0
    assert store.speaker(voices["dana"])["status"] == "auto"
    assert pipeline.bring_back(store, meeting, str(voices["dana"])) == 1
    assert pipeline.confirm_matches(store, meeting) == 1
    store.close()


# Processing ------------------------------------------------------------------------------------


def processed(store: Store, meeting: int, monkeypatch, near: tuple = CHATTER) -> None:
    """Processes a meeting whose mic hears you and somebody whose voice is ``near``, and whose
    call has one voice like Dana's (the third voice: nobody known)."""
    mic = [Word(0.0, 1.0, " Morning"), Word(1.0, 2.0, " everyone."),
           Word(3.0, 4.0, " Pizza"), Word(4.0, 5.0, " anyone?")]  # fmt: skip
    call = [Word(6.0, 7.0, " Backups"), Word(7.0, 8.0, " ran.")]
    diarized = {
        "mic": Diarization(
            [Turn(0.0, 2.5, "A"), Turn(2.5, 5.0, "B")], {"A": unit(YOU), "B": unit(near)}
        ),
        "system": Diarization([Turn(5.5, 8.0, "A")], {"A": unit((0.0, 1.0, 0.1))}),
    }
    tracks = {"mic": np.zeros(8 * 16000, np.float32), "system": np.zeros(8 * 16000, np.float32)}
    monkeypatch.setattr(pipeline, "_load_tracks", lambda folder, log: tracks)
    monkeypatch.setattr(pipeline, "_transcribe", lambda *args: {"mic": mic, "system": call})
    monkeypatch.setattr(pipeline, "_diarize", lambda *args: (diarized, True))
    pipeline.process(store, meeting, log=lambda message: None)


def test_processing_takes_out_the_voice_of_somebody_taken_out_of_every_meeting(
    tmp_path: Path, monkeypatch
):
    store = Store(tmp_path / "test.db")
    background = store.person_id("Background voice")
    store.set_always_removed(background, True)
    first = store.create_meeting("Earlier", "2026-11-30T09:00:00", tmp_path)
    store.add_voice_sample(store.me()["id"], first, unit(YOU), EMBEDDING_MODEL, 30.0)
    store.add_voice_sample(background, first, unit(CHATTER), EMBEDDING_MODEL, 30.0)
    meeting = store.create_meeting("Weekly sync", "2026-12-01T09:00:00", tmp_path)

    processed(store, meeting, monkeypatch, near=(0.0, 0.1, 1.0))

    assert [row["text"] for row in store.transcript(meeting)] == [
        "Morning everyone.",
        "Backups ran.",
    ]
    out = store.removed_voices(meeting)
    assert [(v["display_name"], v["always_removed"], v["lines"]) for v in out] == [
        ("Background voice", 1, 1)
    ]
    assert store.meeting(meeting)["status"] == "needs_names"  # the call's voice, not theirs

    # Once they aren't any more, their voice stays in the next meeting (this one keeps it out
    # when processed again: see below).
    store.set_always_removed(background, False)
    later = store.create_meeting("Next sync", "2026-12-02T09:00:00", tmp_path)
    processed(store, later, monkeypatch, near=(0.0, 0.1, 1.0))
    assert len(store.transcript(later)) == 3 and store.removed_voices(later) == []
    store.close()


def test_processing_again_takes_out_again_the_voices_taken_out_before(tmp_path: Path, monkeypatch):
    store = Store(tmp_path / "test.db")
    first = store.create_meeting("Earlier", "2026-11-30T09:00:00", tmp_path)
    store.add_voice_sample(store.me()["id"], first, unit(YOU), EMBEDDING_MODEL, 30.0)
    meeting = store.create_meeting("Weekly sync", "2026-12-01T09:00:00", tmp_path)
    processed(store, meeting, monkeypatch)
    pizza = next(row for row in store.transcript(meeting) if row["text"] == "Pizza anyone?")
    pipeline.take_out(store, meeting, str(pizza["meeting_speaker_id"]))

    processed(store, meeting, monkeypatch, near=(0.0, 0.2, 1.0))  # a little different now

    assert [row["text"] for row in store.transcript(meeting)] == [
        "Morning everyone.",
        "Backups ran.",
    ]
    assert [v["lines"] for v in store.removed_voices(meeting)] == [1]
    store.close()


# The recording ---------------------------------------------------------------------------------


def a_recording(folder: Path, seconds: float = 20.0) -> None:
    """Both tracks, a tone all the way through, in one chunk each."""
    folder.mkdir(parents=True, exist_ok=True)
    tone = (0.3 * np.sin(2 * np.pi * 220 * np.arange(int(seconds * 16000)) / 16000)).astype(
        np.float32
    )
    for name in ("mic", "system"):
        sf.write(folder / f"{name}-000.flac", tone, 16000, subtype="PCM_16")
    info = {"tracks": {"mic": {"offset": 0.0}, "system": {"offset": 0.0}}, "complete": True}
    (folder / "recording.json").write_text(json.dumps(info), encoding="utf-8")
    sf.write(folder / "playback.flac", tone, 16000)  # the player's cached mix


def silent(track: np.ndarray, start: float, end: float) -> bool:
    return not np.any(np.abs(track[int(start * audio.RATE) : int(end * audio.RATE)]) > 1e-4)


def loud(track: np.ndarray, start: float, end: float) -> bool:
    piece = track[int(start * audio.RATE) : int(end * audio.RATE)]
    return float(np.sqrt(np.mean(piece**2))) > 0.1


def test_where_they_talked_a_little_wider_but_never_over_somebody_still_there(tmp_path: Path):
    store = Store(tmp_path / "test.db")
    meeting, voices = a_meeting(store)
    store.add_segments(meeting, [(voices["chatter"], "mic", 16.0, 17.0, "Over you", 0.9)])
    store.remove_voice(voices["chatter"])

    spans = redact.voice_spans(store, meeting, voices["chatter"])

    # 8-11 and 12-15, padded, stop where your lines (padded too) start: the line said over
    # yours at 16-17 isn't silenced at all. Dana's line is on the other track.
    assert [(round(a, 2), round(b, 2)) for a, b in spans] == [(8.15, 11.15), (11.85, 14.85)]
    store.close()


def test_silencing_a_voice_taken_out_touches_only_its_own_track(tmp_path: Path):
    folder = tmp_path / "meeting"
    a_recording(folder)
    store = Store(tmp_path / "test.db")
    meeting, voices = a_meeting(store, folder)
    store.remove_voice(voices["chatter"])

    result = redact.silence_voice(store, meeting, voices["chatter"])

    assert result == {"audio_files": 1, "seconds": 6.0}
    mic, call = audio.load_track(folder, "mic"), audio.load_track(folder, "system")
    assert silent(mic, 8.2, 11.1) and silent(mic, 11.9, 14.8)
    assert loud(mic, 6.0, 8.1) and loud(mic, 11.2, 11.8) and loud(mic, 14.9, 18.0)
    assert loud(call, 0.0, 20.0)
    assert not (folder / "playback.flac").exists()  # rebuilt from the silenced tracks
    voice = store.speaker(voices["chatter"])
    assert voice["silenced_at"] and voice["sample_start"] is None  # it would play silence
    store.close()


# ZachCore --------------------------------------------------------------------------------------


def test_zachcore_hears_of_nobody_taken_out(tmp_path: Path):
    store = Store(tmp_path / "test.db")
    meeting, voices = a_meeting(store)
    before = zachcore.message(store, meeting)["people"]
    assert [person["name"] for person in before] == ["Speaker 1", "Dana"]

    pipeline.take_out(store, meeting, str(voices["chatter"]))

    assert [person["name"] for person in zachcore.message(store, meeting)["people"]] == ["Dana"]
    assert "zebra55" not in json.dumps(zachcore.transcript(store, meeting))
    store.close()


# Related meetings ------------------------------------------------------------------------------


def test_a_voice_taken_out_doesnt_make_meetings_related(tmp_path: Path):
    store = Store(tmp_path / "test.db")
    pat = store.person_id("Pat")

    def with_pat(title: str, day: str, said: str) -> tuple[int, int]:
        meeting = store.create_meeting(
            title, f"{day}T09:00:00", tmp_path / title, duration=60.0, status="ready"
        )
        match = Match(pat, 1.0, "confirmed")
        voice = store.add_speaker(meeting, "system", "Pat", None, 30.0, None, match)
        store.add_segments(meeting, [(voice, "system", 0.0, 4.0, said, 0.9)])
        return meeting, voice

    budget, _ = with_pat("Budget review", "2026-11-20", "Quarterly invoices went out on time.")
    standup, pat_here = with_pat("Standup", "2026-11-21", "Printer jammed again downstairs.")
    assert [found["title"] for found in related.find(store, budget)] == ["Standup"]

    pipeline.take_out(store, standup, str(pat_here))

    assert related.find(store, budget) == []
    pipeline.bring_back(store, standup, str(pat_here))
    assert [found["title"] for found in related.find(store, budget)] == ["Standup"]
    store.close()


# The API ---------------------------------------------------------------------------------------


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("ZACHCAP_HOME", str(tmp_path))
    return TestClient(create_app("test-token"), base_url=LOCAL)


def test_taking_out_bringing_back_and_silencing_from_the_page(client: TestClient, tmp_path: Path):
    folder = tmp_path / "call"
    a_recording(folder)
    store = Store()
    meeting, voices = a_meeting(store, folder)
    store.save_summary(meeting, "claude-opus-5-5", {"overview": "Backups, and lunch"}, 1, 1, 0.0)
    store.close()
    url = f"/api/meetings/{meeting}/speakers"

    taken = client.post(f"{url}/{voices['chatter']}/take-out", headers=AUTH, json={}).json()

    assert taken == {"lines": 2, "person": None, "status": "ready"}
    page = client.get(f"/api/meetings/{meeting}", headers=AUTH).json()
    assert [voice["id"] for voice in page["speakers"]] == [voices["you"], voices["dana"]]
    assert page["speakers"][0]["voiceprint"] is True
    assert [(v["id"], v["lines"], v["silenced_at"]) for v in page["removed_voices"]] == [
        (voices["chatter"], 2, None)
    ]
    assert page["summary_before_removal"] is True  # it may still say what they said
    assert "zebra55" not in json.dumps(page["segments"])
    assert client.get("/api/search?q=zebra55", headers=AUTH).json() == []
    assert (folder / "playback.flac").exists()  # the recording is as it was

    silenced = client.post(f"{url}/{voices['chatter']}/silence", headers=AUTH).json()
    assert silenced == {"audio_files": 1, "seconds": 6.0}
    assert silent(audio.load_track(folder, "mic"), 8.2, 11.1)
    page = client.get(f"/api/meetings/{meeting}", headers=AUTH).json()
    assert page["removed_voices"][0]["silenced_at"]

    back = client.post(f"{url}/{voices['chatter']}/bring-back", headers=AUTH).json()
    assert back == {"lines": 2, "status": "needs_names"}
    page = client.get(f"/api/meetings/{meeting}", headers=AUTH).json()
    assert len(page["speakers"]) == 3 and page["removed_voices"] == []
    assert page["summary_before_removal"] is False
    again = client.post(f"{url}/{voices['chatter']}/bring-back", headers=AUTH)
    assert again.status_code == 400
    not_out = client.post(f"{url}/{voices['chatter']}/silence", headers=AUTH)
    assert not_out.status_code == 400


def test_taking_out_and_silencing_at_once_and_later_meetings(client: TestClient, tmp_path: Path):
    folder = tmp_path / "call"
    a_recording(folder)
    store = Store()
    meeting, voices = a_meeting(store, folder)
    store.close()
    url = f"/api/meetings/{meeting}/speakers"

    taken = client.post(
        f"{url}/{voices['chatter']}/take-out",
        headers=AUTH,
        json={"later": True, "silence": True},
    ).json()

    assert taken["person"] == "Background voice" and taken["audio_files"] == 1
    people = {p["name"]: p for p in client.get("/api/people", headers=AUTH).json()}
    assert people["Background voice"]["always_removed"] == 1
    stop = client.put(
        f"/api/people/{people['Background voice']['id']}/always-removed",
        headers=AUTH,
        json={"on": False},
    )
    assert stop.json() == {"always_removed": False}
    mine = client.put(
        f"/api/people/{people['You']['id']}/always-removed", headers=AUTH, json={"on": True}
    )
    assert mine.status_code == 400
    assert (
        client.put("/api/people/999/always-removed", headers=AUTH, json={"on": True}).status_code
        == 404
    )

    you = client.post(f"{url}/{voices['you']}/take-out", headers=AUTH, json={})
    assert you.status_code == 400 and "your voice" in you.json()["detail"]
    elsewhere = client.post(f"/api/meetings/{meeting}/speakers/999/take-out", headers=AUTH, json={})
    assert elsewhere.status_code == 404

    # A stray line of theirs, given to them, goes with them.
    stray = client.get(f"/api/meetings/{meeting}", headers=AUTH).json()["segments"][2]
    given = client.post(
        f"/api/segments/{stray['id']}/speaker", headers=AUTH, json={"speaker_id": voices["chatter"]}
    ).json()
    assert given == {"ok": True, "taken_out": True}


def test_a_meeting_being_recorded_keeps_its_voices(client: TestClient, tmp_path: Path):
    store = Store()
    meeting, voices = a_meeting(store)
    store.update_meeting(meeting, status="recording")
    store.close()

    refused = client.post(
        f"/api/meetings/{meeting}/speakers/{voices['chatter']}/take-out", headers=AUTH, json={}
    )

    assert refused.status_code == 409
