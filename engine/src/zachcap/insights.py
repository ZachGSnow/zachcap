"""How the conversation went, per speaker: pace, longest stretch, questions, interruptions.

Worked out from the transcript alone. Lines by the same person less than STRETCH_GAP apart
count as one stretch. An interruption is a line that starts while someone else's line on
the other side of the call is still going (each side is one track, so overlaps only show up
between your mic and the call audio). Only for the speakers that are listed (see brief.py).
"""

from __future__ import annotations

from . import brief
from .store import Store

STRETCH_GAP = 2.0  # seconds of silence that still counts as the same stretch of talking
OVERLAP = 0.5  # seconds of talking over someone before it counts as an interruption
MIN_PACE_SECONDS = 20  # too little speech gives a meaningless words-per-minute


def meeting_insights(store: Store, meeting_id: int) -> dict:
    rows = brief.listed_lines(store, meeting_id)
    people: dict[str, dict] = {}
    for row in rows:
        stats = people.setdefault(
            row["speaker"],
            {"speaker": row["speaker"], "words": 0, "seconds": 0.0, "questions": 0,
             "interruptions": 0, "longest": 0.0, "longest_at": None},
        )  # fmt: skip
        stats["words"] += len(row["text"].split())
        stats["seconds"] += max(0.0, row["end"] - row["start"])
        stats["questions"] += row["text"].rstrip().endswith("?")

    for speaker, start, end in stretches(rows):
        stats = people[speaker]
        if end - start > stats["longest"]:
            stats["longest"], stats["longest_at"] = end - start, start

    for index in interrupting(rows):
        people[rows[index]["speaker"]]["interruptions"] += 1

    speakers = sorted(people.values(), key=lambda s: -s["seconds"])
    for stats in speakers:
        stats["seconds"] = round(stats["seconds"], 1)
        stats["longest"] = round(stats["longest"], 1)
        enough = stats["seconds"] >= MIN_PACE_SECONDS
        stats["words_per_minute"] = (
            round(stats["words"] / stats["seconds"] * 60) if enough else None
        )
    longest = max(speakers, key=lambda s: s["longest"], default=None)
    return {
        "speakers": speakers,
        "longest": {"speaker": longest["speaker"], "seconds": longest["longest"],
                    "at": longest["longest_at"]} if longest and longest["longest"] else None,
        "questions": sum(s["questions"] for s in speakers),
    }  # fmt: skip


def stretches(rows) -> list[tuple[str, float, float]]:
    """(speaker, start, end) of each stretch of talking: one person, with no pause over
    STRETCH_GAP and nobody else in between."""
    found: list[tuple[str, float, float]] = []
    for row in rows:
        if found and row["speaker"] == found[-1][0] and row["start"] - found[-1][2] <= STRETCH_GAP:
            speaker, start, end = found[-1]
            found[-1] = (speaker, start, max(end, row["end"]))
        else:
            found.append((row["speaker"], row["start"], row["end"]))
    return found


def interrupting(rows) -> list[int]:
    """Where in ``rows`` a line starts while someone on the other track is still talking."""
    found = []
    for index, row in enumerate(rows):
        for earlier in reversed(rows[max(0, index - 6) : index]):
            if (
                earlier["speaker"] != row["speaker"]
                and earlier["track"] != row["track"]
                and earlier["start"] < row["start"] < earlier["end"] - OVERLAP
            ):
                found.append(index)
                break
    return found
