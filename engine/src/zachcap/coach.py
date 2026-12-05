"""The voice coach: how you speak in meetings, worked out from your own lines. Um and uh,
filler words and hedging in what you said, interrupting, pace, long stretches, questions and
your share of the talk. All of it from what is already on this PC; none of it is sent.

Um and uh are listened for while a meeting is processed, with the setting on. Whisper writes
them down when its prompt has them (OpenAI's own advice for keeping filler words). It does
that on your track only, and they are taken out of the words again before the lines are made,
so the transcript reads as it always did. Each one is kept with its time, and is yours when it
is in or beside a line of yours on that track.
"""

from __future__ import annotations

import bisect
import dataclasses
import re
from collections import Counter
from collections.abc import Collection, Iterable
from datetime import date, timedelta
from pathlib import Path

from . import brief, insights
from .store import Store
from .transcript import Word

SETTING = "count_fillers"  # "1": listen for um and uh while meetings are processed

# With um and uh in its prompt, Whisper writes them down too. A sentence with its stops: Whisper
# copies its prompt's style (vocabulary.py). It goes before the names and terms.
PRIMER = "Um, so, uh, we were, er, thinking about it. Hmm, ah, okay."
# Each sound as it is shown, by how it is written once its repeated letters are squeezed
# ("Ummm" is "um"). Uh-huh and mm-hmm are listening, not filling: they aren't here.
_SOUNDS = {"um": "um", "uhm": "um", "uh": "uh", "er": "er", "erm": "er", "ah": "ah", "hm": "hmm"}
_EDGES = ".,!?;:\"'()[]-\u2013\u2014\u2026"
NEAR = 1.5  # seconds: a sound between lines is the nearest one's, when it is this near

# Words said to fill, which Whisper keeps. Only where they stand on their own, between commas
# or at the start of a sentence: "do you know the way", "I like it" and "it actually works"
# don't count.
_ALONE = r"(?:^|(?<=[,.;:!?]))\s*"
FILLER_WORDS = {
    "you know": re.compile(_ALONE + r"you know(?=\s*(?:[,.;:!?]|$))", re.I),
    "I mean": re.compile(_ALONE + r"I mean(?=\s*,)", re.I),
    "like": re.compile(_ALONE + r"like(?=\s*,)", re.I),
    "so": re.compile(r"(?:^|(?<=[.;:!?]))\s*so(?=\s*,)", re.I),
    "actually": re.compile(_ALONE + r"actually(?=\s*[,.;:!?])", re.I),
    "honestly": re.compile(_ALONE + r"honestly(?=\s*[,.;:!?])", re.I),
    "basically": re.compile(r"\bbasically\b", re.I),
    "literally": re.compile(r"\bliterally\b", re.I),
    "right?": re.compile(r",\s*right\s*\?", re.I),
}
# Hedging: words that make what you say sound less sure than you are.
HEDGES = {
    "I think": re.compile(r"\bI think\b", re.I),
    "I guess": re.compile(r"\bI guess\b", re.I),
    "I feel like": re.compile(r"\bI feel like\b", re.I),
    "maybe": re.compile(r"\bmaybe\b", re.I),
    "probably": re.compile(r"\bprobably\b", re.I),
}
# "Kind of" and "sort of" hedge ("it's kind of slow"), except as the noun ("what kind of
# switch", "the sort of thing").
_KIND_OF = re.compile(r"(?:\b([a-z']+)\s+)?\b(kind|sort)\s+of\b", re.I)
_A_KIND = set(
    "a an the this that these those what which whatever any some every each no one all same "
    "other another different right wrong first last only new best worst certain particular "
    "similar special usual main my your our their his her its two many several various".split()
)
LONG_STRETCH = 90.0  # seconds of talking in one go that is a long stretch
MOMENTS = 50  # the times kept of each thing, to play them


# Listening for um and uh ---------------------------------------------------------------------


def counting(store: Store) -> bool:
    return store.setting(SETTING) == "1"


def your_track(folder: Path, tracks: Collection[str]) -> str | None:
    """The track your voice is on: your mic, or the one track of a recording made elsewhere
    (imported). None when your mic was recorded but was silent."""
    if "mic" in tracks:
        return "mic"
    if "system" in tracks and not any(folder.glob("mic*.*")):
        return "system"
    return None


def primed(hotwords: str | None) -> str:
    """Whisper's prompt for your track: the um and uh first, then the names and terms."""
    return f"{PRIMER} {hotwords}" if hotwords else PRIMER


def sound(text: str) -> str | None:
    """The filler sound a word is ("Ummm," is "um"), or None."""
    bare = text.strip().strip(_EDGES).lower()
    return _SOUNDS.get(re.sub(r"(.)\1+", r"\1", bare))


def split_fillers(words: list[Word]) -> tuple[list[Word], list[tuple[float, float, str]]]:
    """``words`` without their um and uh, and those as (start, end, which). The words around
    one are mended: a sentence it began starts with a capital again, a full stop on it moves
    to the word before, and "we, um, should" loses both commas."""
    kept: list[Word] = []
    heard: list[tuple[float, float, str]] = []
    capital = False  # the next word kept begins a sentence
    for word in words:
        which = sound(word.text)
        if which is None:
            if capital:
                word = dataclasses.replace(word, text=_capitalized(word.text))
                capital = False
            kept.append(word)
            continue
        heard.append((word.start, word.end, which))
        said = word.text.strip()
        before = kept[-1].text.rstrip() if kept else ""
        if said[:1].isupper() and (not before or _ends(before)):
            capital = True
        if said.endswith((",", "...", "\u2026")):
            if before.endswith(","):
                kept[-1] = dataclasses.replace(kept[-1], text=before[:-1])
        elif said[-1:] in (".", "?", "!") and before and not _ends(before):
            kept[-1] = dataclasses.replace(kept[-1], text=before.rstrip(",;:") + said[-1])
            capital = True
    return kept, heard


def _ends(text: str) -> bool:
    """Whether a word ends a sentence (an ellipsis is a pause)."""
    return text.endswith((".", "?", "!")) and not text.endswith("...")


def _capitalized(text: str) -> str:
    """A word with a capital first letter, when it is all small letters ("iPhone" stays)."""
    letters = text.strip().strip(_EDGES)
    if not letters[:1].isalpha() or letters != letters.lower():
        return text
    at = text.index(letters[0])
    return text[:at] + text[at].upper() + text[at + 1 :]


# How you spoke -------------------------------------------------------------------------------


def said(text: str) -> tuple[Counter, Counter]:
    """The filler words and the hedges in a line, counted."""
    fillers = +Counter({name: len(found.findall(text)) for name, found in FILLER_WORDS.items()})
    hedges = +Counter({name: len(found.findall(text)) for name, found in HEDGES.items()})
    for found in _KIND_OF.finditer(text):
        if (found[1] or "").lower() not in _A_KIND:
            hedges[f"{found[2].lower()} of"] += 1
    return fillers, hedges


def meeting(store: Store, meeting_id: int) -> dict | None:
    """How you spoke in a meeting; None when you didn't say anything in it (or no voice in it
    is known to be you). ``sounds`` is None when um and uh weren't listened for."""
    mine = store.my_voices(meeting_id)
    if not mine:
        return None
    lines = store.transcript(meeting_id)
    own = [line for line in lines if line["meeting_speaker_id"] in mine]
    if not own:
        return None
    listed = brief.listed_lines(store, meeting_id)
    names = {line["speaker"] for line in own}
    seconds = sum(max(0.0, line["end"] - line["start"]) for line in own)
    words = sum(len(line["text"].split()) for line in own)
    everyone = sum(max(0.0, line["end"] - line["start"]) for line in listed)

    fillers, hedges = Counter(), Counter()
    filler_at, hedge_at = [], []
    for line in own:
        found_fillers, found_hedges = said(line["text"])
        fillers += found_fillers
        hedges += found_hedges
        if found_fillers:
            filler_at.append(line["start"])
        if found_hedges:
            hedge_at.append(line["start"])
    interrupting = [
        listed[at]["start"]
        for at in insights.interrupting(listed)
        if listed[at]["meeting_speaker_id"] in mine
    ]
    stretches = [
        (start, end - start)
        for speaker, start, end in insights.stretches(listed)
        if speaker in names
    ]
    longest = max(stretches, key=lambda stretch: stretch[1], default=None)
    return {
        "seconds": round(seconds, 1),
        "words": words,
        "share": round(min(1.0, seconds / everyone), 3) if everyone else None,
        "speakers": len({line["speaker"] for line in listed}),
        "words_per_minute": (
            round(words / seconds * 60) if seconds >= insights.MIN_PACE_SECONDS else None
        ),
        "questions": sum(line["text"].rstrip().endswith("?") for line in own),
        "sounds": _sounds(store, meeting_id, lines, mine),
        "filler_words": _found(fillers, filler_at),
        "hedges": _found(hedges, hedge_at),
        "interruptions": {"count": len(interrupting), "at": interrupting[:MOMENTS]},
        "long_stretches": [
            {"at": start, "seconds": round(length, 1)}
            for start, length in stretches
            if length >= LONG_STRETCH
        ][:MOMENTS],
        "longest": {"at": longest[0], "seconds": round(longest[1], 1)} if longest else None,
    }


def _found(counted: Counter, at: list[float]) -> dict:
    return {
        "count": sum(counted.values()),
        "top": [[name, n] for name, n in counted.most_common()],
        "at": at[:MOMENTS],
    }


def _sounds(store: Store, meeting_id: int, lines, mine: set[int]) -> dict | None:
    """The um and uh of yours: each in or beside one of your lines on the track they were
    listened for on (the nearest line, when it is between lines)."""
    listened = store.fillers(meeting_id)
    if listened is None:
        return None
    track, heard = listened
    on_track = [line for line in lines if line["track"] == track]
    starts = [line["start"] for line in on_track]
    counted: Counter = Counter()
    at: list[float] = []
    for start, end, word in heard:
        place = bisect.bisect_right(starts, start)
        nearest = None  # (how far, the line)
        for line in on_track[max(0, place - 8) : place + 2]:
            apart = max(0.0, line["start"] - end, start - line["end"])
            if apart <= NEAR and (nearest is None or apart < nearest[0]):
                nearest = (apart, line)
        if nearest is not None and nearest[1]["meeting_speaker_id"] in mine:
            counted[word] += 1
            at.append(start)
    return _found(counted, at)


# Over time -----------------------------------------------------------------------------------

TREND_DAYS = (30, 90, 365)


def trend(store: Store, days: int = 90, today: date | None = None) -> dict:
    """How you spoke in each meeting of the last ``days`` days that you spoke in, oldest
    first, and over all of them."""
    last = today or date.today()
    first = last - timedelta(days=days - 1)
    meetings = []
    for row in store.meetings_between(first.isoformat(), last.isoformat()):
        found = meeting(store, row["id"])
        if found is not None:
            meetings.append({"id": row["id"], "title": row["title"], **_briefly(row, found)})
    return {
        "days": days,
        "first": first.isoformat(),
        "counting": counting(store),
        "meetings": meetings,
        "totals": _totals(meetings),
    }


def _briefly(row, found: dict) -> dict:
    sounds = found["sounds"]
    return {
        "started_at": row["started_at"],
        "seconds": found["seconds"],
        "words": found["words"],
        "share": found["share"],
        "speakers": found["speakers"],
        "words_per_minute": found["words_per_minute"],
        "questions": found["questions"],
        "sounds": sounds["count"] if sounds else None,
        "sounds_top": sounds["top"] if sounds else [],
        "filler_words": found["filler_words"]["count"],
        "filler_words_top": found["filler_words"]["top"],
        "hedges": found["hedges"]["count"],
        "hedges_top": found["hedges"]["top"],
        "interruptions": found["interruptions"]["count"],
        "long_stretches": len(found["long_stretches"]),
        "longest": found["longest"]["seconds"] if found["longest"] else 0.0,
    }


def _totals(meetings: list[dict]) -> dict:
    seconds = sum(m["seconds"] for m in meetings)
    words = sum(m["words"] for m in meetings)
    listened = [m for m in meetings if m["sounds"] is not None]
    shared = [m["share"] for m in meetings if m["share"] is not None and m["speakers"] > 1]
    return {
        "meetings": len(meetings),
        "seconds": round(seconds, 1),
        "words": words,
        "words_per_minute": (
            round(words / seconds * 60) if seconds >= insights.MIN_PACE_SECONDS else None
        ),
        "share": round(sum(shared) / len(shared), 3) if shared else None,
        "questions": sum(m["questions"] for m in meetings),
        "sounds": sum(m["sounds"] for m in listened) if listened else None,
        "sounds_seconds": round(sum(m["seconds"] for m in listened), 1),
        "sounds_meetings": len(listened),
        "sounds_top": _top(m["sounds_top"] for m in listened),
        "filler_words": sum(m["filler_words"] for m in meetings),
        "filler_words_top": _top(m["filler_words_top"] for m in meetings),
        "hedges": sum(m["hedges"] for m in meetings),
        "hedges_top": _top(m["hedges_top"] for m in meetings),
        "interruptions": sum(m["interruptions"] for m in meetings),
        "long_stretches": sum(m["long_stretches"] for m in meetings),
    }


def _top(lists: Iterable[list]) -> list[list]:
    counted: Counter = Counter()
    for top in lists:
        for name, n in top:
            counted[name] += n
    return [[name, n] for name, n in counted.most_common()]
