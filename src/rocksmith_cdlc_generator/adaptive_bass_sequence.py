"""AR-04: bass chord-tone sequences with position optimization across tunings.

Pure candidate generation from explicit aligned harmony. Each span's notes are
built only from that chord's own tones (root, fifth, octave, and the third when
the quality defines one), so no pitch outside the harmony is introduced. A
global least-movement search chooses the octave and the string/fret of every
note so the hand travels as little as possible across chord changes, within the
tuning's real range. A slash-bass inversion is preserved (roots-only) rather
than reinterpreted. Span boundaries are kept exactly; notes are evenly spaced
inside a span, not a beat-aware groove (AR-05). Output is review-required.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Literal

from .adaptive_arrangement import (
    _INTERVALS,
    AdaptiveDraft,
    BassEvent,
    HarmonySpan,
    span_blocker,
)
from .fretboard import E_STANDARD, BassTuning, candidate_positions

BassPattern = Literal["roots", "root_fifth_octave", "arpeggio"]
MAX_SPANS = 4096
DEFAULT_MAX_FRET = 12
_THIRD = {"major": 4, "minor": 3, "dom7": 4, "maj7": 4, "min7": 3, "sus2": 2, "sus4": 5}


def _offsets(pattern: str, quality: str) -> tuple[int, ...] | None:
    if pattern == "roots":
        return (0,)
    if pattern == "root_fifth_octave":
        return (0, 7, 12)
    if pattern == "arpeggio":
        third = _THIRD.get(quality)
        return None if third is None else (0, third, 7, 12)  # never invent a third
    return None


def _move(a: tuple[int, int], b: tuple[int, int]) -> int:
    """Hand travel between (string, fret) spots; an open string needs no hand shift."""
    (sa, fa), (sb, fb) = a, b
    shift = abs(fa - fb) if fa > 0 and fb > 0 else 0
    return shift + abs(sa - sb)


def build_bass_sequence_draft(
    spans: tuple[HarmonySpan, ...],
    *,
    timeline_id: str,
    pattern: BassPattern = "root_fifth_octave",
    tuning: BassTuning = E_STANDARD,
    max_fret: int = DEFAULT_MAX_FRET,
    inversions: Mapping[str, int] | None = None,
) -> AdaptiveDraft:
    """Choose octave and position for every chord-tone note with least hand movement.

    ``inversions`` maps a span's ``source_id`` to the pitch class the bass must
    sound (a slash chord); it must be a chord tone and is supported with
    ``pattern="roots"`` only.
    """
    def blocked(reason: str) -> AdaptiveDraft:
        return AdaptiveDraft(timeline_id=timeline_id if isinstance(timeline_id, str) else "",
                             blocker=reason)

    reason = span_blocker(spans, timeline_id)
    if reason:
        return blocked(reason)
    if len(spans) > MAX_SPANS:
        return blocked("TOO_MANY_HARMONY_SPANS")
    if pattern not in ("roots", "root_fifth_octave", "arpeggio"):
        return blocked("UNSUPPORTED_MODE")
    if not isinstance(tuning, BassTuning):
        return blocked("UNSUPPORTED_TUNING")
    if type(max_fret) is not int or not 0 <= max_fret <= 24:
        return blocked("INVALID_MAX_FRET")
    inversions = {} if inversions is None else inversions
    if not isinstance(inversions, Mapping):
        return blocked("INVALID_INVERSION")
    known = {s.source_id for s in spans}
    if any(k not in known or type(v) is not int or not 0 <= v <= 11
           for k, v in inversions.items()):
        return blocked("INVALID_INVERSION")
    if inversions and pattern != "roots":
        return blocked("INVERSION_PATTERN_UNSUPPORTED")

    low, high = tuning.open_midi[0], tuning.open_midi[-1] + max_fret
    plan: list[tuple[HarmonySpan, tuple[int, ...], int]] = []
    for span in spans:
        offsets = _offsets(pattern, span.quality)
        if offsets is None:
            return blocked("NO_THIRD_FOR_CHORD_QUALITY")
        bass_pc = inversions.get(span.source_id, span.root_pc)
        if (bass_pc - span.root_pc) % 12 not in _INTERVALS[span.quality]:
            return blocked("INVERSION_NOT_CHORD_TONE")
        plan.append((span, offsets, bass_pc))

    # state = (midi, string, fret) of the previous note; value = (cost, notes so far)
    layer: dict[tuple[int, int, int], tuple[int, tuple[tuple[int, int, int], ...]]] = {}
    first = True
    for span, offsets, bass_pc in plan:
        starts = [m for m in range(low, high + 1) if m % 12 == bass_pc]
        runs: list[tuple[int, ...]] = [
            tuple(s + o for o in offsets) for s in starts if s + offsets[-1] <= high
        ]
        if not runs:
            return blocked("NO_PLAYABLE_BASS_RANGE")
        nxt: dict[tuple[int, int, int], tuple[int, tuple[tuple[int, int, int], ...]]] = {}
        for run in runs:
            spots = [candidate_positions(m, tuning, max_fret=max_fret) for m in run]
            if not all(spots):
                continue
            # best path through this run's notes, entering from every prior state
            entry: dict[tuple[int, int, int], tuple[int, tuple[tuple[int, int, int], ...]]] = {}
            for p in spots[0]:
                state = (p.midi, p.string, p.fret)
                base = (p.fret // 4, (state,))
                if first:
                    entry[state] = base
                    continue
                best = min(
                    (c + _move((s[1], s[2]), (p.string, p.fret)) + p.fret // 4, path + (state,))
                    for s, (c, path) in layer.items()
                )
                entry[state] = best
            for step in range(1, len(run)):
                moved: dict[tuple[int, int, int], tuple[int, tuple[tuple[int, int, int], ...]]] = {}
                for p in spots[step]:
                    state = (p.midi, p.string, p.fret)
                    moved[state] = min(
                        (c + _move((s[1], s[2]), (p.string, p.fret)) + p.fret // 4, path + (state,))
                        for s, (c, path) in entry.items()
                    )
                entry = moved
            for state, value in entry.items():
                if state not in nxt or value < nxt[state]:
                    nxt[state] = value
        if not nxt:
            return blocked("NO_PLAYABLE_BASS_RANGE")
        layer = nxt
        first = False

    _, path = min(layer.values())
    events: list[BassEvent] = []
    cursor = 0
    for span, offsets, _ in plan:
        notes = path[cursor:cursor + len(offsets)]
        cursor += len(offsets)
        duration = span.end_seconds - span.start_seconds
        for i, (midi, string, fret) in enumerate(notes):
            start = span.start_seconds + duration * (i / len(notes))
            end = span.end_seconds if i == len(notes) - 1 else (
                span.start_seconds + duration * ((i + 1) / len(notes)))
            if not start < end:
                return blocked("UNREPRESENTABLE_EVENT_DURATION")
            if tuning.open_midi[string] + fret != midi:
                return blocked("POSITION_PITCH_MISMATCH")
            events.append(BassEvent(start_seconds=start, end_seconds=end, string=string,
                                    fret=fret, midi=midi, source_id=span.source_id))
    return AdaptiveDraft(timeline_id=timeline_id, bass=tuple(events))
