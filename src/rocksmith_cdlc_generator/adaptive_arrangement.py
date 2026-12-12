"""Pure, opt-in adaptive arrangement candidates from explicit aligned harmony.

This is not a chord recognizer or an export authority. No source is edited.
String indices are low to high; guitar frets are relative to the capo.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .fretboard import E_STANDARD, FretPosition, candidate_positions

Quality = Literal["major", "minor", "power", "dom7", "maj7", "min7", "sus2", "sus4"]
BassMode = Literal["roots", "root_fifth_octave"]

_GUITAR = (40, 45, 50, 55, 59, 64)
_INTERVALS = {
    "major": {0, 4, 7}, "minor": {0, 3, 7}, "power": {0, 7},
    "dom7": {0, 4, 7, 10}, "maj7": {0, 4, 7, 11}, "min7": {0, 3, 7, 10},
    "sus2": {0, 2, 7}, "sus4": {0, 5, 7},
}
# Shape root, quality, frets (negative = muted). Original standard chord forms.
_OPEN = (
    (0, "major", (-1, 3, 2, 0, 1, 0)),
    (9, "major", (-1, 0, 2, 2, 2, 0)),
    (7, "major", (3, 2, 0, 0, 0, 3)),
    (4, "major", (0, 2, 2, 1, 0, 0)),
    (2, "major", (-1, -1, 0, 2, 3, 2)),
    (9, "minor", (-1, 0, 2, 2, 1, 0)),
    (4, "minor", (0, 2, 2, 0, 0, 0)),
    (2, "minor", (-1, -1, 0, 2, 3, 1)),
    (4, "power", (0, 2, 2, -1, -1, -1)),
    (9, "power", (-1, 0, 2, 2, -1, -1)),
    (2, "power", (-1, -1, 0, 2, 3, -1)),
)


class HarmonySpan(BaseModel):
    """Caller supplies explicit harmony on an already aligned recording clock."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid", allow_inf_nan=False)
    start_seconds: float = Field(ge=0)
    end_seconds: float = Field(gt=0)
    root_pc: int = Field(ge=0, le=11)
    quality: Quality
    source_id: str = Field(min_length=1)
    bass_pc: int | None = Field(default=None, ge=0, le=11)

    @model_validator(mode="after")
    def validate_bass_pitch(self) -> "HarmonySpan":
        if self.bass_pc is not None and (self.bass_pc - self.root_pc) % 12 not in _INTERVALS[self.quality]:
            raise ValueError("inversion bass must be a chord tone")
        return self

    @property
    def lowest_pc(self) -> int:
        return self.root_pc if self.bass_pc is None else self.bass_pc


class GuitarVoicing(BaseModel):
    model_config = ConfigDict(frozen=True)
    frets: tuple[int, int, int, int, int, int]
    capo: int = 0
    shape: str | None = None


class BassEvent(BaseModel):
    model_config = ConfigDict(frozen=True)
    start_seconds: float
    end_seconds: float
    string: int
    fret: int
    midi: int
    source_id: str


class GuitarEvent(BaseModel):
    model_config = ConfigDict(frozen=True)
    start_seconds: float
    end_seconds: float
    voicing: GuitarVoicing
    source_id: str


class GuitarNoteEvent(BaseModel):
    model_config = ConfigDict(frozen=True)
    start_seconds: float
    end_seconds: float
    midi: int
    string: int
    fret: int
    source_id: str


class AdaptiveDraft(BaseModel):
    model_config = ConfigDict(frozen=True)
    timeline_id: str
    blocker: str | None = None
    guitar: tuple[GuitarEvent, ...] = ()
    guitar_notes: tuple[GuitarNoteEvent, ...] = ()
    learning_mode: str | None = None
    guitar_capo: int = 0
    bass: tuple[BassEvent, ...] = ()
    bass_tuning_midi: tuple[int,int,int,int] | None = None
    beat_grid_sha256: str | None = None
    # Candidate generation cannot confer source, timing or package authority.
    review_required: Literal[True] = True


def _matches(frets: tuple[int, ...], capo: int, root: int, quality: Quality) -> bool:
    pitches = {
        (pitch + fret + capo - root) % 12
        for pitch, fret in zip(_GUITAR, frets)
        if fret >= 0
    }
    return pitches == _INTERVALS[quality]


def caged_major_candidates(root_pc: int, *, max_fret: int = 15) -> tuple[GuitarVoicing, ...]:
    """Return exact major CAGED shapes, not a claim of ergonomic playability."""
    if type(root_pc) is not int or not 0 <= root_pc <= 11:
        return ()
    if type(max_fret) is not int or not 0 <= max_fret <= 24:
        return ()
    result = []
    for name, (root, _, frets) in zip("CAGED", _OPEN[:5]):
        shift = (root_pc - root) % 12
        moved = tuple(f + shift if f >= 0 else -1 for f in frets)
        if max(moved) <= max_fret and _matches(moved, 0, root_pc, "major"):
            result.append(GuitarVoicing(frets=moved, shape=name))
    return tuple(result)


def _open_voicing(span: HarmonySpan, capo: int) -> GuitarVoicing | None:
    for root, quality, frets in _OPEN:
        if quality != span.quality or (root + capo) % 12 != span.root_pc:
            continue
        # Preserve the full pitch set while optionally removing low strings
        # to expose the requested inversion. Never add an invented note.
        for cut in range(6):
            candidate = tuple(-1 if i < cut else f for i, f in enumerate(frets))
            pitches = [p + f + capo for p, f in zip(_GUITAR, candidate) if f >= 0]
            if (pitches and min(pitches) % 12 == span.lowest_pc
                    and _matches(candidate, capo, span.root_pc, span.quality)):
                return GuitarVoicing(frets=candidate, capo=capo)
    return None


def _bass_positions(span: HarmonySpan, mode: BassMode) -> tuple[FretPosition, ...]:
    if mode != "roots" and span.lowest_pc != span.root_pc:
        return ()
    offsets = (0,) if mode == "roots" else (0, 7, 12)
    # Find the lowest root with all required pitches available in first position.
    for root in range(28, 56):
        if root % 12 != span.lowest_pc:
            continue
        choices = [
            candidate_positions(root + offset, E_STANDARD, max_fret=5)
            for offset in offsets
        ]
        if all(choices):
            return tuple(min(c, key=lambda p: (p.fret, p.string)) for c in choices)
    return ()


def span_blocker(spans: object, timeline_id: object) -> str | None:
    """Shared fail-closed validation of an explicit aligned harmony timeline."""
    if not isinstance(timeline_id, str) or not timeline_id.strip():
        return "MISSING_TIMELINE_ID"
    if not isinstance(spans, tuple) or not spans or any(
        not isinstance(s, HarmonySpan) for s in spans
    ):
        return "INVALID_HARMONY_SPANS"
    if any(
        s.end_seconds <= s.start_seconds or not s.source_id.strip()
        for s in spans
    ) or any(b.start_seconds < a.end_seconds for a, b in zip(spans, spans[1:])):
        return "INVALID_HARMONY_CLOCK"
    return None


def build_adaptive_draft(
    spans: tuple[HarmonySpan, ...],
    *,
    timeline_id: str,
    instrument: Literal["guitar", "bass"],
    bass_mode: BassMode = "roots",
    capo: int | None = None,
) -> AdaptiveDraft:
    """Generate either lane atomically; do not bridge unannotated rests.

    First slice accepts only explicit major/minor/power harmony and standard
    tuning. It uses one whole-window guitar chord or evenly spaced bass events,
    not a beat-aware strumming/groove generator. Unsupported cases block.
    """
    def blocked(reason: str) -> AdaptiveDraft:
        return AdaptiveDraft(timeline_id=timeline_id if isinstance(timeline_id, str) else "",
                             blocker=reason)

    reason = span_blocker(spans, timeline_id)
    if reason:
        return blocked(reason)
    if instrument not in ("guitar", "bass") or bass_mode not in ("roots", "root_fifth_octave"):
        return blocked("UNSUPPORTED_MODE")
    if capo is not None and (type(capo) is not int or not 0 <= capo <= 7):
        return blocked("INVALID_CAPO")
    if instrument == "guitar":
        for candidate in range(8) if capo is None else (capo,):
            voicings = tuple(_open_voicing(s, candidate) for s in spans)
            if all(v is not None for v in voicings):
                return AdaptiveDraft(timeline_id=timeline_id, guitar=tuple(
                    GuitarEvent(start_seconds=s.start_seconds, end_seconds=s.end_seconds,
                                voicing=v, source_id=s.source_id)
                    for s, v in zip(spans, voicings) if v is not None
                ))
        return blocked("NO_SHARED_OPEN_CHORD_CAPO")
    if capo not in (None, 0):
        return blocked("BASS_CAPO_UNSUPPORTED")
    events = []
    for span in spans:
        if bass_mode == "root_fifth_octave" and span.lowest_pc != span.root_pc:
            return blocked("INVERSION_PATTERN_UNSUPPORTED")
        positions = _bass_positions(span, bass_mode)
        if not positions:
            return blocked("NO_FIRST_POSITION_BASS_PATTERN")
        duration = span.end_seconds - span.start_seconds
        for i, position in enumerate(positions):
            start = span.start_seconds + duration * (i / len(positions))
            end = span.end_seconds if i == len(positions) - 1 else (
                span.start_seconds + duration * ((i + 1) / len(positions))
            )
            if not start < end:
                return blocked("UNREPRESENTABLE_EVENT_DURATION")
            events.append(BassEvent(start_seconds=start, end_seconds=end,
                                    string=position.string, fret=position.fret,
                                    midi=position.midi, source_id=span.source_id))
    return AdaptiveDraft(timeline_id=timeline_id, bass=tuple(events), bass_tuning_midi=E_STANDARD.open_midi)
