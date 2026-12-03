"""Redact a moment: when a password or an MFA code was read aloud.

The stretch is silenced in every audio file of the meeting (each file rewritten whole and
moved into place, so a crash leaves either the old file or the new one, never half of
each), what was said in it leaves the transcript and the search index, and a "Who's this?"
sample that played it moves to another line. Nothing about the redacted words is logged.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable
from pathlib import Path

import soundfile as sf

from . import audio, outbox, pipeline, snapshot, zachcore
from .store import REDACTED, Store

TRACKS = ("mic", "system")
PLAYBACK = ("playback.flac", "playback-mic.flac", "playback-system.flac")
# Whisper's line times can cut a last syllable short: the audio is silenced a little wider
# than the lines it removes.
AUDIO_PAD = 0.15


def _patiently(action: Callable[[], object], tries: int = 15, wait: float = 0.2) -> None:
    """Run a file operation, retrying while Windows reports the file in use: the player
    lets go of a recording a moment after it is told to."""
    for attempt in range(tries):
        try:
            action()
            return
        except PermissionError:
            if attempt == tries - 1:
                raise
            time.sleep(wait)


def _length(path: Path) -> float:
    """A file's length in seconds."""
    info = sf.info(path)
    if info.frames >= audio.UNKNOWN_LENGTH:  # cut off by a crash: no length in the header
        return len(audio.decode_media(path)) / audio.RATE
    return info.frames / info.samplerate


Spans = list[tuple[float, float]]  # stretches, in seconds


def _rewrite(path: Path, spans: Spans) -> bool:
    """Zero these stretches (seconds into this file) and write the file back in its own
    format. Returns whether anything changed."""
    info = sf.info(path)
    if info.frames >= audio.UNKNOWN_LENGTH:
        # The chunk a crash cut off: FFmpeg reads it (as 16 kHz mono) and it is written
        # back finished.
        samples, rate, subtype = audio.decode_media(path)[:, None], audio.RATE, "PCM_16"
    else:
        # As integers, so every sample outside the stretches comes back bit for bit.
        samples, rate = sf.read(path, dtype="int32", always_2d=True)
        subtype = info.subtype
    changed = False
    for start, end in spans:
        first, last = max(0, round(start * rate)), min(len(samples), round(end * rate))
        if last > first:
            samples[first:last] = 0
            changed = True
    if not changed:
        return False
    partial = path.with_name(f"{path.name}.redacting")
    sf.write(partial, samples, rate, subtype=subtype, format=info.format)
    _patiently(lambda: os.replace(partial, path))
    return True


def silence(folder: Path, start: float, end: float) -> int:
    """Silence start..end (seconds into the meeting) in every audio file in ``folder``.
    Returns how many files changed."""
    return silence_tracks(folder, {name: [(start, end)] for name in TRACKS})


def silence_tracks(folder: Path, wanted: dict[str, Spans]) -> int:
    """Silence stretches (seconds into the meeting) of each track in ``wanted``: in its
    recorded chunks (placed after the track's start offset in recording.json) or its single
    file (imported or synthetic). Each file is rewritten once. Returns how many changed."""
    offsets: dict[str, float] = {}
    info_path = folder / "recording.json"
    if info_path.exists():
        try:
            tracks = json.loads(info_path.read_text(encoding="utf-8")).get("tracks", {})
            offsets = {name: float(track.get("offset", 0.0)) for name, track in tracks.items()}
        except ValueError:  # cut off while being written: the tracks start together
            offsets = {}
    for stale in folder.glob("*.redacting"):  # left by an earlier redaction that crashed
        stale.unlink(missing_ok=True)
    changed = 0
    for name in TRACKS:
        spans = wanted.get(name) or []
        if not spans:
            continue
        chunks = sorted(folder.glob(f"{name}-[0-9][0-9][0-9].flac"))
        if chunks:
            begin = offsets.get(name, 0.0)
            for index, chunk in enumerate(chunks):
                try:
                    seconds = _length(chunk)
                except Exception:
                    # The chunk a crash left empty, just after it was started: no audio in
                    # it (the player and processing skip it the same way).
                    if index == len(chunks) - 1:
                        continue
                    raise
                inside = [
                    (start - begin, end - begin)
                    for start, end in spans
                    if start < begin + seconds and end > begin
                ]
                if inside:
                    changed += _rewrite(chunk, inside)
                begin += seconds
            continue
        for suffix in (".flac", ".wav"):
            path = folder / f"{name}{suffix}"
            if path.exists():
                changed += _rewrite(path, spans)
    return changed


def _without(spans: Spans, kept: Spans) -> Spans:
    """``spans`` with the parts that reach into any of ``kept`` cut off (both in order)."""
    out: Spans = []
    for start, end in spans:
        pieces = [(start, end)]
        for keep_start, keep_end in kept:
            if keep_start >= end:
                break
            pieces = [
                part
                for first, last in pieces
                for part in ((first, min(last, keep_start)), (max(first, keep_end), last))
                if part[1] - part[0] > 0.01
            ]
        out += pieces
    return out


def voice_spans(store: Store, meeting_id: int, speaker_id: int) -> Spans:
    """Where a voice taken out talked on its track, a little wider (AUDIO_PAD), but never
    into a line of a voice still in the meeting on that track: talking over somebody, they
    stay heard there. Merged and in order."""
    speaker = store.speaker(speaker_id)
    kept = sorted(
        (max(0.0, row["start"] - AUDIO_PAD), row["end"] + AUDIO_PAD)
        for row in store.transcript(meeting_id)
        if row["track"] == speaker["track"]
    )
    merged: Spans = []
    for start, end in store.removed_spans(speaker_id):
        start, end = max(0.0, start - AUDIO_PAD), end + AUDIO_PAD
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return _without(merged, kept)


def silence_voice(store: Store, meeting_id: int, speaker_id: int) -> dict:
    """Silence a voice taken out in the recording, on its own track, where nobody still in
    the meeting talks (voice_spans). Can't be undone: bringing it back brings its lines back,
    not its audio. The caller holds the player's locks and has refused meetings being
    recorded or processed; a file open in another program raises PermissionError."""
    meeting = store.meeting(meeting_id)
    folder = Path(meeting["folder"])
    if meeting["audio_removed_at"] or not folder.is_dir():
        return {"audio_files": 0, "seconds": 0.0}
    spans = voice_spans(store, meeting_id, speaker_id)
    drop_playback(folder)
    files = silence_tracks(folder, {store.speaker(speaker_id)["track"]: spans})
    store.mark_silenced(speaker_id)
    return {"audio_files": files, "seconds": round(sum(end - start for start, end in spans), 1)}


def drop_playback(folder: Path) -> None:
    """Remove the cached player files, so they are rebuilt from the silenced tracks. Raises
    PermissionError while one is still open (being played)."""
    for path in [*(folder / name for name in PLAYBACK), *folder.glob("playback*.partial.flac")]:
        _patiently(lambda path=path: path.unlink(missing_ok=True))


def _move_samples(store: Store, meeting_id: int, start: float, end: float) -> int:
    """Speakers whose "Who's this?" sample played the redacted stretch get another of their
    lines (the best length, as when processing), or none. Returns how many changed."""
    lines = store.transcript(meeting_id)
    moved = 0
    for speaker in store.speakers(meeting_id):
        s, e = speaker["sample_start"], speaker["sample_end"]
        if s is None or e is None or not (s < end and e > start):
            continue
        spans = [
            (row["start"], row["end"])
            for row in lines
            if row["meeting_speaker_id"] == speaker["id"]
            and row["text"] != REDACTED
            and not (row["start"] < end and row["end"] > start)
        ]
        score = pipeline._sample_score  # the same choice as when the meeting was processed
        best = max(spans, key=lambda span: score(span[1] - span[0]), default=None)
        store.set_speaker_sample(speaker["id"], best)
        moved += 1
    return moved


def redact(
    store: Store, meeting_id: int, start: float, end: float, with_audio: bool = True
) -> dict:
    """Redact start..end (seconds) of a meeting. Audio first (if it still exists): a file
    open in another program raises PermissionError before anything changed. Any other audio
    failure still lets the text go, and is reported, so running it again finishes the job.
    Then the lines, everything made from them (the summary and action items, which may
    repeat the words; notes and snapshots taken during the stretch), the speakers' samples,
    and the database's deleted pages. The caller holds the player's locks and has refused
    meetings being recorded, processed or summarized."""
    folder = Path(store.meeting(meeting_id)["folder"])
    files, audio_error = 0, None
    if with_audio and folder.is_dir():
        drop_playback(folder)
        try:
            files = silence(folder, max(0.0, start - AUDIO_PAD), end + AUDIO_PAD)
        except PermissionError:
            raise
        except Exception as exc:  # a damaged file: the words still leave the text
            audio_error = str(exc) or type(exc).__name__
    # All of it or none, with what the server is to take out (outbox.py).
    with store.transaction():
        row = outbox.redacting(store.db, meeting_id, start, end)
        before = zachcore.digest(zachcore.transcript(store, meeting_id)) if row else None
        removed, replaced = store.redact_lines(meeting_id, start, end)
        derived = store.forget_derived(meeting_id, start, end)
        outbox.redacted(store.db, meeting_id, start, end)
        moved = _move_samples(store, meeting_id, start, end)
        if row:
            after = zachcore.digest(zachcore.transcript(store, meeting_id))
            outbox.lines_around(store.db, row, before, after)
    for note_id in derived["snapshots"]:
        snapshot.remove_pictures(folder, note_id)
    scrubbed = store.scrub_deleted_text()
    return {
        "audio_files": files,
        "audio_error": audio_error,
        "lines_removed": removed,
        "lines_redacted": replaced,
        "samples_moved": moved,
        "summary_removed": derived["summary"],
        "items_removed": derived["items"],
        "notes_removed": len(derived["notes"]),
        "scrubbed": scrubbed,
    }
