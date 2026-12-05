"""The voice coach: um and uh listened for on your track while processing, and out of the lines
again; filler words and hedging only where they fill; interrupting, long stretches, pace and
your share, from your lines only; and the same over the meetings of a few weeks."""

from collections import Counter
from datetime import date
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from zachcap import coach, pipeline
from zachcap.api import create_app
from zachcap.diarize import EMBEDDING_MODEL, Diarization
from zachcap.store import Store
from zachcap.transcript import Turn, Word
from zachcap.voiceprint import Match

LOCAL = "http://127.0.0.1"
AUTH = {"Authorization": "Bearer test-token"}


def unit(*values: float) -> np.ndarray:
    vector = np.array(values, dtype=np.float32)
    return vector / np.linalg.norm(vector)


def spoken(text: str, start: float = 0.0) -> list[Word]:
    """Whisper's words for a text, half a second each."""
    return [
        Word(start + at / 2, start + at / 2 + 0.4, f" {word}")
        for at, word in enumerate(text.split())
    ]


def text_of(words: list[Word]) -> str:
    return "".join(word.text for word in words).strip()


# Um and uh -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("heard", "kept", "sounds"),
    [
        ("Um, so the switch, uh, is fine.", "So the switch is fine.", ["um", "uh"]),
        ("We, um... should check it, uh.", "We should check it.", ["um", "uh"]),
        ("Done. Uh, don't wait.", "Done. Don't wait.", ["uh"]),
        (
            "It's, er, the iPhone. Ummm, iPhone again.",
            "It's the iPhone. iPhone again.",
            ["er", "um"],
        ),
        ("Hmm. Ah, I see. Erm, uhh, right.", "I see. Right.", ["hmm", "ah", "er", "uh"]),
        ("Uh-huh. Mm-hmm, okay. Umbrella.", "Uh-huh. Mm-hmm, okay. Umbrella.", []),
    ],
)
def test_um_and_uh_come_out_of_the_words_and_the_sentence_is_mended(heard, kept, sounds):
    words = spoken(heard, 10.0)

    left, found = coach.split_fillers(words)

    assert text_of(left) == kept
    assert [which for _, _, which in found] == sounds
    assert found == [(w.start, w.end, coach.sound(w.text)) for w in words if coach.sound(w.text)]


def test_whisper_is_asked_for_um_and_uh_on_your_track_only(tmp_path: Path):
    recorded = tmp_path / "recorded"
    recorded.mkdir()
    (recorded / "mic-000.flac").write_bytes(b"")
    imported = tmp_path / "imported"
    imported.mkdir()

    assert coach.your_track(recorded, ["mic", "system"]) == "mic"
    assert coach.your_track(recorded, ["system"]) is None  # your mic was silent
    assert coach.your_track(imported, ["system"]) == "system"  # one track, made elsewhere
    assert coach.primed(None) == coach.PRIMER
    assert coach.primed("Names and terms in this meeting: Contoso.") == (
        f"{coach.PRIMER} Names and terms in this meeting: Contoso."
    )


# Filler words and hedging ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "fillers", "hedges"),
    [
        ("It's, you know, the switch. Do you know the way?", {"you know": 1}, {}),
        ("I mean, it works. What I mean is simple.", {"I mean": 1}, {}),
        ("Like, I said, it was like, huge. I like it.", {"like": 1}, {}),
        ("So, next item. So the rest. Also, more.", {"so": 1}, {}),
        ("Actually, it actually works, honestly.", {"actually": 1, "honestly": 1}, {}),
        ("It's basically done, literally.", {"basically": 1, "literally": 1}, {}),
        ("That's the switch, right? That's right.", {"right?": 1}, {}),
        (
            "I think it's kind of slow, maybe. What kind of switch? I guess.",
            {},
            {"I think": 1, "kind of": 1, "maybe": 1, "I guess": 1},
        ),
        (
            "The sort of thing I feel like probably works. A kind of magic. We sort of did.",
            {},
            {"I feel like": 1, "probably": 1, "sort of": 1},
        ),
    ],
)
def test_filler_words_and_hedges_count_only_where_they_fill(text, fillers, hedges):
    assert coach.said(text) == (Counter(fillers), Counter(hedges))


# One meeting -----------------------------------------------------------------------------------


def a_meeting(store: Store, day: str = "2026-12-01", title: str = "Switch refresh") -> int:
    """You on the mic, Dana on the call, somebody in the room. You cut in on Dana once (at
    18 s), and talk from 40 s to 135 s in one go."""
    meeting = store.create_meeting(
        title, f"{day}T09:00:00", Path("somewhere"), duration=140.0, status="ready"
    )
    me, dana = store.me()["id"], store.person_id("Dana")
    you = store.add_speaker(meeting, "mic", "You", None, 100.0, None, Match(me, 0.9, "confirmed"))
    call = store.add_speaker(meeting, "system", "Dana", None, 13.0, None, Match(dana, 0.9, "auto"))
    room = store.add_speaker(
        meeting, "mic", "Speaker 1", None, 4.0, None, Match(None, 0.2, "unknown")
    )
    lines = [
        (you, "mic", 0.0, 10.0, "Morning, so, you know, the switches are in. I think it's "
         "kind of slow."),
        (call, "system", 10.5, 20.0, "Yes, they arrived Monday and the first floor is patched."),
        (you, "mic", 18.0, 30.0, "Basically, the second floor is Thursday, right?"),
        (room, "mic", 31.0, 35.0, "Anyone want coffee?"),
        (you, "mic", 40.0, 80.0, "Then the rollout for the rest of the building, floor by floor."),
        (you, "mic", 81.0, 135.0, "And what kind of cable do we need? Maybe the same as before."),
        (call, "system", 136.0, 140.0, "Sounds good."),
    ]  # fmt: skip
    store.add_segments(meeting, [(*line, 0.9) for line in lines])
    return meeting


def test_how_you_spoke_in_a_meeting(tmp_path: Path):
    store = Store(tmp_path / "test.db")
    meeting = a_meeting(store)

    found = coach.meeting(store, meeting)

    words = sum(len(line["text"].split()) for line in store.transcript(meeting)
                if line["speaker"] == "You")  # fmt: skip
    assert found["seconds"] == 116.0 and found["words"] == words
    assert found["words_per_minute"] == round(words / 116.0 * 60)
    assert found["share"] == round(116.0 / 133.5, 3) and found["speakers"] == 3
    assert found["questions"] == 1
    assert found["sounds"] is None  # not listened for
    assert found["filler_words"]["count"] == 3 and found["filler_words"]["at"] == [0.0, 18.0]
    assert sorted(map(tuple, found["filler_words"]["top"])) == [
        ("basically", 1), ("right?", 1), ("you know", 1)
    ]  # fmt: skip
    assert found["hedges"]["count"] == 3 and found["hedges"]["at"] == [0.0, 81.0]
    assert sorted(map(tuple, found["hedges"]["top"])) == [
        ("I think", 1), ("kind of", 1), ("maybe", 1)
    ]  # fmt: skip
    assert found["interruptions"] == {"count": 1, "at": [18.0]}  # Dana's never cut in on you
    assert found["long_stretches"] == [{"at": 40.0, "seconds": 95.0}]
    assert found["longest"] == {"at": 40.0, "seconds": 95.0}
    store.close()


def test_your_um_and_uh_are_the_ones_in_or_beside_your_lines(tmp_path: Path):
    store = Store(tmp_path / "test.db")
    meeting = a_meeting(store)
    store.save_fillers(
        meeting,
        "mic",
        [
            (2.0, 2.3, "um"),  # in a line of yours
            (12.0, 12.3, "um"),  # nobody near on the mic (Dana's line is on the call)
            (33.0, 33.2, "um"),  # in the line of somebody in the room
            (36.0, 36.3, "uh"),  # beside theirs, more than beside yours
            (38.6, 38.9, "uh"),  # just before a line of yours
            (100.0, 100.4, "hmm"),
        ],
    )

    sounds = coach.meeting(store, meeting)["sounds"]

    assert sounds["count"] == 3 and sounds["at"] == [2.0, 38.6, 100.0]
    assert sorted(map(tuple, sounds["top"])) == [("hmm", 1), ("uh", 1), ("um", 1)]
    # A stretch redacted takes its um and uh with it.
    store.redact_lines(meeting, 95.0, 105.0)
    assert coach.meeting(store, meeting)["sounds"]["at"] == [2.0, 38.6]
    # Processing again forgets them (they are listened for again, or not).
    store.clear_results(meeting)
    assert store.fillers(meeting) is None
    store.close()


def test_nothing_to_coach_where_you_didnt_speak(tmp_path: Path):
    store = Store(tmp_path / "test.db")
    meeting = store.create_meeting("Their call", "2026-12-01T09:00:00", Path("x"), status="ready")
    dana = store.add_speaker(
        meeting, "system", "Dana", None, 9.0, None, Match(store.person_id("Dana"), 0.9, "auto")
    )
    store.add_segments(meeting, [(dana, "system", 0.0, 9.0, "Just me today.", 0.9)])
    assert coach.meeting(store, meeting) is None
    # Nor where a voice is only suggested to be you.
    maybe = store.add_speaker(
        meeting, "mic", "Speaker 1", None, 3.0, None, Match(store.me()["id"], 0.5, "suggested")
    )
    store.add_segments(meeting, [(maybe, "mic", 10.0, 13.0, "Um, hello?", 0.9)])
    assert coach.meeting(store, meeting) is None
    store.close()


# Processing ------------------------------------------------------------------------------------


def process(store: Store, meeting: int, monkeypatch) -> list[tuple[int, str | None]]:
    """Processes a meeting with "Um, morning. Uh, shall we start?" on the mic and the call
    answering; returns Whisper's prompt for each track, by its length in seconds."""
    tracks = {"mic": np.zeros(8 * 16000, np.float32), "system": np.zeros(9 * 16000, np.float32)}
    heard = {
        8: spoken("Um, morning. Uh, shall we start?", 0.0),
        9: spoken("Yes, the backups ran.", 5.0),
    }
    prompts = []

    class Whisper:
        device = "cpu"

        def words(self, audio, language=None, hotwords=None):
            seconds = len(audio) // 16000
            prompts.append((seconds, hotwords))
            return list(heard[seconds])

        def close(self):
            pass

    diarized = {
        "mic": Diarization([Turn(0.0, 4.0, "A")], {"A": unit(1, 0, 0)}),
        "system": Diarization([Turn(5.0, 8.0, "A")], {"A": unit(0, 1, 0)}),
    }
    me = store.me()["id"]
    store.add_voice_sample(me, meeting, unit(1, 0, 0), EMBEDDING_MODEL, 30.0)
    monkeypatch.setattr("zachcap.asr.Transcriber", Whisper)
    monkeypatch.setattr(pipeline, "_load_tracks", lambda folder, log: tracks)
    monkeypatch.setattr(pipeline, "_diarize", lambda *args: (diarized, True))
    pipeline.process(store, meeting, log=lambda message: None)
    return prompts


def test_processing_listens_for_um_and_uh_on_your_mic_when_the_coach_counts_them(
    tmp_path: Path, monkeypatch
):
    store = Store(tmp_path / "test.db")
    store.set_setting("vocabulary", "Contoso")
    meeting = store.create_meeting("Sync", "2026-12-01T09:00:00", tmp_path, status="recorded")

    prompts = process(store, meeting, monkeypatch)

    assert all(coach.PRIMER not in (prompt or "") for _, prompt in prompts)
    assert store.fillers(meeting) is None
    assert any(line["text"].startswith("Um,") for line in store.transcript(meeting))

    store.set_setting(coach.SETTING, "1")
    prompts = process(store, meeting, monkeypatch)

    assert dict(prompts)[8].startswith(coach.PRIMER) and "Contoso" in dict(prompts)[8]
    assert coach.PRIMER not in dict(prompts)[9]
    lines = [line["text"] for line in store.transcript(meeting)]
    assert lines == ["Morning. Shall we start?", "Yes, the backups ran."]
    track, heard = store.fillers(meeting)
    assert track == "mic" and [(row["start"], row["word"]) for row in heard] == [
        (0.0, "um"),
        (1.0, "uh"),
    ]
    (you,) = [voice for voice in store.speakers(meeting) if voice["track"] == "mic"]
    assert you["person_id"] == store.me()["id"] and you["status"] == "auto"
    assert coach.meeting(store, meeting)["sounds"]["count"] == 2

    store.set_setting(coach.SETTING, "0")  # off again: the next processing forgets them
    process(store, meeting, monkeypatch)
    assert store.fillers(meeting) is None
    store.close()


# Over time -------------------------------------------------------------------------------------


def test_how_you_spoke_over_the_last_weeks(tmp_path: Path):
    store = Store(tmp_path / "test.db")
    october = a_meeting(store, "2026-10-01", "October")
    listened = a_meeting(store, "2026-11-20", "Listened")
    store.save_fillers(listened, "mic", [(2.0, 2.3, "um"), (3.0, 3.3, "um"), (50.0, 50.2, "uh")])
    a_meeting(store, "2026-12-01", "Not listened")
    theirs = store.create_meeting("Theirs", "2026-12-02T09:00:00", Path("x"), status="ready")
    dana = store.add_speaker(
        theirs, "system", "Dana", None, 9.0, None, Match(store.person_id("Dana"), 0.9, "auto")
    )
    store.add_segments(theirs, [(dana, "system", 0.0, 9.0, "Just me.", 0.9)])
    store.set_setting(coach.SETTING, "1")

    month = coach.trend(store, 30, today=date(2026, 12, 3))

    assert month["first"] == "2026-11-04" and month["counting"] is True
    assert [m["title"] for m in month["meetings"]] == ["Listened", "Not listened"]
    assert [m["sounds"] for m in month["meetings"]] == [3, None]
    totals = month["totals"]
    assert totals["meetings"] == 2 and totals["seconds"] == 232.0
    assert totals["sounds"] == 3 and totals["sounds_meetings"] == 1
    assert totals["sounds_seconds"] == 116.0
    assert totals["sounds_top"] == [["um", 2], ["uh", 1]]
    assert totals["filler_words"] == 6 and totals["hedges"] == 6
    assert totals["interruptions"] == 2 and totals["long_stretches"] == 2
    assert totals["share"] == round(116.0 / 133.5, 3)
    quarter = coach.trend(store, 90, today=date(2026, 12, 3))
    assert [m["id"] for m in quarter["meetings"]][0] == october
    assert quarter["totals"]["sounds_meetings"] == 1
    store.close()


# The page --------------------------------------------------------------------------------------


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("ZACHCAP_HOME", str(tmp_path))
    return TestClient(create_app("test-token"), base_url=LOCAL)


def test_the_coach_from_the_page(client: TestClient):
    store = Store()
    meeting = a_meeting(store, date.today().isoformat())
    store.close()

    assert client.get("/api/settings", headers=AUTH).json()["count_fillers"] is False
    changed = client.put("/api/settings", headers=AUTH, json={"count_fillers": True})
    assert changed.status_code == 200
    assert client.get("/api/settings", headers=AUTH).json()["count_fillers"] is True

    page = client.get(f"/api/meetings/{meeting}", headers=AUTH).json()
    assert page["coach"]["interruptions"] == {"count": 1, "at": [18.0]}
    over = client.get("/api/coach?days=30", headers=AUTH).json()
    assert [m["id"] for m in over["meetings"]] == [meeting] and over["counting"] is True
    assert client.get("/api/coach?days=7", headers=AUTH).status_code == 400
    assert client.get("/api/coach").status_code == 401
