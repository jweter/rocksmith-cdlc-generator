"""Beat-aware candidate rhythm; never re-solve or snap the source clock."""
from __future__ import annotations

import hashlib
from math import isclose, isfinite
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field

from .adaptive_arrangement import AdaptiveDraft, HarmonySpan
from .adaptive_bass import optimized_bass_draft, Pattern
from .adaptive_guitar import optimized_guitar_draft, valid_spans
from .beats import TempoMap
from .accepted_score_timing import AcceptedScoreTimingMap
from .fretboard import BassTuning, E_STANDARD


class NativeBeatGrid(BaseModel):
    """Existing chart recording-clock beats, without fabricated meter."""
    model_config = ConfigDict(frozen=True, allow_inf_nan=False)
    package_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    chart_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    beat_times: tuple[float, ...]


BeatGrid = TempoMap | AcceptedScoreTimingMap | NativeBeatGrid


def _grid_points(grid: BeatGrid, subdivision: int) -> tuple[float,...]:
    if type(subdivision) is not int or subdivision not in (1,2,4):
        raise ValueError("unsupported subdivision")
    times=(tuple(p.reviewed_time_seconds for p in grid.points)
           if isinstance(grid,AcceptedScoreTimingMap) else grid.beat_times
           if isinstance(grid,NativeBeatGrid) else tuple(b.time for b in grid.beats))
    if (len(times)<2 or any(not isfinite(t) or t<0 for t in times)
            or any(b<=a for a,b in zip(times,times[1:]))):
        raise ValueError("invalid reviewed beat grid")
    points=[]
    for a,b in zip(times,times[1:]):
        points.extend(a+(b-a)*i/subdivision for i in range(subdivision))
    points.append(times[-1])
    if any(b<=a for a,b in zip(points,points[1:])):
        raise ValueError("unrepresentable beat subdivision")
    return tuple(points)


def _segments(s: HarmonySpan, points: tuple[float,...]) -> tuple[tuple[float,float],...]:
    def same(a,b):
        return isclose(a,b,rel_tol=0.0,abs_tol=1e-9)
    if (s.start_seconds<points[0] and not same(s.start_seconds,points[0])) or (
            s.end_seconds>points[-1] and not same(s.end_seconds,points[-1])):
        raise ValueError("grid does not cover harmony")
    boundaries=(s.start_seconds,*(p for p in points if s.start_seconds<p<s.end_seconds
                                    and not same(p,s.start_seconds) and not same(p,s.end_seconds)),s.end_seconds)
    return tuple(zip(boundaries,boundaries[1:]))


def beat_aware_draft(
    spans: tuple[HarmonySpan,...], *, timeline_id: str, grid: BeatGrid,
    grid_timeline_id: str, instrument: Literal["guitar","bass"],
    subdivision: int=1, capo: int | None=None,
    bass_mode: Pattern="roots", tuning: BassTuning=E_STANDARD,
    low_fret: int=0,max_fret: int=7,
) -> AdaptiveDraft:
    """Repeat chords or cycle selected bass patterns on supplied beat segments.

    Caller must establish the grid's authority; matching IDs alone are not
    proof. Syncopated chord boundaries remain exact, not quantized.
    """
    def blocked(reason):
        return AdaptiveDraft(timeline_id=timeline_id,blocker=reason)
    if not valid_spans(spans,timeline_id) or grid_timeline_id!=timeline_id:
        return blocked("GRID_TIMELINE_MISMATCH")
    try:
        points=_grid_points(grid,subdivision)
        intervals=[_segments(s,points) for s in spans]
    except (ValueError,AttributeError):
        return blocked("INVALID_OR_INCOMPLETE_BEAT_GRID")
    digest=hashlib.sha256(grid.model_dump_json().encode("utf-8")).hexdigest()
    if instrument=="guitar":
        base=optimized_guitar_draft(spans,timeline_id=timeline_id,capo=capo)
        if base.blocker:
            return base
        events=tuple(e.model_copy(update={"start_seconds":a,"end_seconds":b})
                     for e,segments in zip(base.guitar,intervals) for a,b in segments)
        return base.model_copy(update={"guitar":events,"beat_grid_sha256":digest})
    if instrument!="bass" or capo not in (None,0):
        return blocked("UNSUPPORTED_MODE")
    base=optimized_bass_draft(spans,timeline_id=timeline_id,tuning=tuning,mode=bass_mode,
                              low_fret=low_fret,max_fret=max_fret)
    if base.blocker:
        return base
    events=[]
    for s,segments in zip(spans,intervals):
        phrase=tuple(e for e in base.bass if s.start_seconds<=e.start_seconds<s.end_seconds)
        if not phrase or len(segments)<len(phrase):
            return blocked("INSUFFICIENT_BEATS_FOR_BASS_PATTERN")
        for i,(a,b) in enumerate(segments):
            events.append(phrase[i%len(phrase)].model_copy(update={"start_seconds":a,"end_seconds":b}))
    return base.model_copy(update={"bass":tuple(events),"beat_grid_sha256":digest})