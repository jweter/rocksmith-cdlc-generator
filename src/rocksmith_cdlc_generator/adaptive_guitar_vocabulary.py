"""AR-03: open/partial/extended guitar chord vocabulary with global capo and
transition optimization.

Pure candidate generation from explicit aligned harmony. Every shape is
verified to sound exactly its quality's pitch classes at the chosen capo, so the
sounding key is preserved and no chord is invented. One capo per arrangement,
standard tuning only, no retuning. A progression whose cheapest playable path
still needs a change larger than ``max_transition_cost`` is blocked rather than
silently simplified. Output is review-required and carries no export authority.
"""
from __future__ import annotations

from typing import Literal, NamedTuple

from .adaptive_arrangement import (
    _OPEN,
    _GUITAR,
    AdaptiveDraft,
    GuitarEvent,
    GuitarVoicing,
    HarmonySpan,
    Quality,
    _matches,
    span_blocker,
)

Kind = Literal["open", "partial"]
MAX_SPANS = 4096
DEFAULT_MAX_TRANSITION_COST = 8
CAPO_PENALTY = 4  # a capo is an intentional adaptation; use it only for a real saving
_NOTE = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
_SUFFIX = {"major": "", "minor": "m", "power": "5", "dom7": "7", "maj7": "maj7",
           "min7": "m7", "sus2": "sus2", "sus4": "sus4"}


class Shape(NamedTuple):
    root_pc: int  # pitch class of the shape's root as fretted, before any capo
    quality: Quality
    frets: tuple[int, int, int, int, int, int]  # low to high string; -1 = muted
    kind: Kind

    @property
    def name(self) -> str:
        return _NOTE[self.root_pc] + _SUFFIX[self.quality]


# Original standard-tuning forms. Extended/partial entries are added to the
# AR-01 open triads; tests prove each one sounds exactly its quality.
_EXTRA = (
    (5, "major", (-1, -1, 3, 2, 1, 1), "partial"),
    (4, "dom7", (0, 2, 0, 1, 0, 0), "open"),
    (9, "dom7", (-1, 0, 2, 0, 2, 0), "open"),
    (2, "dom7", (-1, -1, 0, 2, 1, 2), "open"),
    (7, "dom7", (3, 2, 0, 0, 0, 1), "open"),
    (11, "dom7", (-1, 2, 1, 2, 0, 2), "open"),
    (0, "maj7", (-1, 3, 2, 0, 0, 0), "open"),
    (9, "maj7", (-1, 0, 2, 1, 2, 0), "open"),
    (2, "maj7", (-1, -1, 0, 2, 2, 2), "open"),
    (7, "maj7", (3, 2, 0, 0, 0, 2), "open"),
    (4, "maj7", (0, 2, 1, 1, 0, 0), "open"),
    (5, "maj7", (-1, -1, 3, 2, 1, 0), "open"),
    (9, "min7", (-1, 0, 2, 0, 1, 0), "open"),
    (4, "min7", (0, 2, 0, 0, 0, 0), "open"),
    (2, "min7", (-1, -1, 0, 2, 1, 1), "open"),
    (9, "sus2", (-1, 0, 2, 2, 0, 0), "open"),
    (2, "sus2", (-1, -1, 0, 2, 3, 0), "open"),
    (4, "sus4", (0, 2, 2, 2, 0, 0), "open"),
    (9, "sus4", (-1, 0, 2, 2, 3, 0), "open"),
    (2, "sus4", (-1, -1, 0, 2, 3, 3), "open"),
)
VOCABULARY: tuple[Shape, ...] = tuple(
    Shape(root, quality, frets, "partial" if quality == "power" else "open")
    for root, quality, frets in _OPEN
) + tuple(Shape(*row) for row in _EXTRA)


def shapes_for(
    root_pc: int, quality: Quality, capo: int, *, allow_partial: bool = True,
    bass_pc: int | None = None,
) -> tuple[Shape, ...]:
    """Shapes that, played with ``capo``, sound exactly this chord."""
    return tuple(
        s for s in VOCABULARY
        if s.quality == quality
        and (s.root_pc + capo) % 12 == root_pc
        and (allow_partial or s.kind == "open")
        and _matches(s.frets, capo, root_pc, quality)
        and min(p + f + capo for p, f in zip(_GUITAR, s.frets) if f >= 0) % 12
        == (root_pc if bass_pc is None else bass_pc)
    )


def _fretted(frets: tuple[int, ...]) -> int:
    return sum(1 for f in frets if f > 0)


def transition_cost(a: Shape, b: Shape) -> int:
    """Left-hand effort to change shapes: fret travel on strings fretted in both
    shapes, plus one for every string that gains or loses a fretted finger."""
    cost = 0
    for fa, fb in zip(a.frets, b.frets):
        if fa > 0 and fb > 0:
            cost += abs(fa - fb)
        elif (fa > 0) != (fb > 0):
            cost += 1
    return cost


def _best_path(
    options: list[tuple[Shape, ...]], limit: int,
) -> tuple[int, tuple[int, ...]] | None:
    """Cheapest path with every transition within ``limit``; ties break on the
    lexicographically smallest index path so output is deterministic."""
    layer = {i: (_fretted(s.frets), (i,)) for i, s in enumerate(options[0])}
    for step in range(1, len(options)):
        nxt: dict[int, tuple[int, tuple[int, ...]]] = {}
        for j, shape in enumerate(options[step]):
            best = None
            for i, (cost, path) in layer.items():
                move = transition_cost(options[step - 1][i], shape)
                if move > limit:
                    continue
                candidate = (cost + move + _fretted(shape.frets), (*path, j))
                if best is None or candidate < best:
                    best = candidate
            if best is not None:
                nxt[j] = best
        if not nxt:
            return None
        layer = nxt
    return min(layer.values())


def build_vocabulary_draft(
    spans: tuple[HarmonySpan, ...],
    *,
    timeline_id: str,
    capo: int | None = None,
    allow_partial: bool = True,
    max_transition_cost: int = DEFAULT_MAX_TRANSITION_COST,
    generated_partials: bool = False,
) -> AdaptiveDraft:
    """Pick one global capo and one shape per span with the least playing effort."""
    def blocked(reason: str) -> AdaptiveDraft:
        return AdaptiveDraft(timeline_id=timeline_id if isinstance(timeline_id, str) else "",
                             blocker=reason)

    reason = span_blocker(spans, timeline_id)
    if reason:
        return blocked(reason)
    if len(spans) > MAX_SPANS:
        return blocked("TOO_MANY_HARMONY_SPANS")
    if capo is not None and (type(capo) is not int or not 0 <= capo <= 7):
        return blocked("INVALID_CAPO")
    if type(allow_partial) is not bool or type(generated_partials) is not bool:
        return blocked("UNSUPPORTED_MODE")
    if type(max_transition_cost) is not int or not 0 <= max_transition_cost <= 64:
        return blocked("INVALID_TRANSITION_LIMIT")

    playable = False
    best: tuple[int, int, tuple[int, ...], list[tuple[Shape, ...]]] | None = None
    for candidate in range(8) if capo is None else (capo,):
        options = []
        for span in spans:
            curated = shapes_for(span.root_pc, span.quality, candidate,
                                 allow_partial=allow_partial, bass_pc=span.lowest_pc)
            if generated_partials and allow_partial:
                # Lazy import avoids a cyclic import at module initialization.
                from .adaptive_guitar import easy_voicings
                extra = tuple(Shape((span.root_pc-candidate)%12, span.quality,
                                    v.frets, "partial") for v in easy_voicings(span, candidate))
                unique = {shape.frets: shape for shape in curated}
                for shape in extra:
                    unique.setdefault(shape.frets,shape)
                curated = tuple(unique.values())
            options.append(curated)
        if not all(options):
            continue
        playable = True
        found = _best_path(options, max_transition_cost)
        if found is None:
            continue
        key = (found[0] + (CAPO_PENALTY if candidate else 0), candidate, found[1], options)
        if best is None or key[:3] < best[:3]:
            best = key
    if best is None:
        return blocked("DIFFICULT_PROGRESSION" if playable else "NO_SHARED_OPEN_CHORD_CAPO")
    _, chosen_capo, path, options = best
    events = []
    for span, choices, index in zip(spans, options, path):
        shape = choices[index]
        events.append(GuitarEvent(
            start_seconds=span.start_seconds, end_seconds=span.end_seconds,
            voicing=GuitarVoicing(frets=shape.frets, capo=chosen_capo, shape=shape.name),
            source_id=span.source_id,
        ))
    return AdaptiveDraft(timeline_id=timeline_id, guitar=tuple(events))
