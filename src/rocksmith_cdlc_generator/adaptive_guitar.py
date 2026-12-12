"""Exact-pitch low-position guitar candidates and bounded sequence optimization."""
from __future__ import annotations

from functools import lru_cache
from itertools import product
from typing import Iterable

from .adaptive_arrangement import AdaptiveDraft, GuitarVoicing, HarmonySpan, _INTERVALS, _GUITAR, span_blocker

GUITAR = _GUITAR
INTERVALS = _INTERVALS
_LIMIT = 24


def voicing_pitches(v: GuitarVoicing) -> tuple[int, ...]:
    return tuple(p + f + v.capo for p,f in zip(GUITAR,v.frets) if f >= 0)


def _cost(v: GuitarVoicing) -> int:
    return (3 * sum(f > 0 for f in v.frets)
            + sum(max(0,f) for f in v.frets)
            + 2 * sum(f < 0 for f in v.frets))


def _transition(a: GuitarVoicing, b: GuitarVoicing) -> int:
    return sum(abs(max(0,x)-max(0,y)) + int((x < 0) != (y < 0))
               for x,y in zip(a.frets,b.frets))


@lru_cache(maxsize=512)
def _enumerate(root: int, quality: str, bass_pc: int, capo: int) -> tuple[GuitarVoicing, ...]:
    target = {(root+i)%12 for i in INTERVALS[quality]}
    per_string = [
        (-1, *(f for f in range(5) if (p+f+capo)%12 in target))
        for p in GUITAR
    ]
    result = []
    for frets in product(*per_string):
        sounding = [i for i,f in enumerate(frets) if f >= 0]
        fingers = [f for f in frets if f > 0]
        if not sounding or len(fingers) > 4 or (fingers and max(fingers)-min(fingers)>3):
            continue
        # A contiguous sounding region avoids requiring precise interior mutes.
        if len(sounding) != sounding[-1]-sounding[0]+1:
            continue
        v = GuitarVoicing(frets=frets,capo=capo)
        pitches = voicing_pitches(v)
        if min(pitches)%12 == bass_pc and {p%12 for p in pitches} == target:
            result.append(v)
    return tuple(sorted(result,key=lambda v:(_cost(v),v.frets))[:_LIMIT])


def easy_voicings(span: HarmonySpan, capo: int) -> tuple[GuitarVoicing,...]:
    if type(capo) is not int or not 0 <= capo <= 7:
        return ()
    return _enumerate(span.root_pc,span.quality,span.lowest_pc,capo)


def _choose(options: Iterable[tuple[GuitarVoicing,...]]) -> tuple[int,tuple[GuitarVoicing,...]] | None:
    states: dict[tuple[int,...],tuple[int,tuple[GuitarVoicing,...]]] = {}
    for row in options:
        if not row:
            return None
        next_states = {}
        for v in row:
            if not states:
                next_states[v.frets] = (_cost(v),(v,))
                continue
            cost,path = min(
                ((cost+_transition(path[-1],v),path) for cost,path in states.values()),
                key=lambda x:(x[0],tuple(q.frets for q in x[1])),
            )
            next_states[v.frets] = (cost+_cost(v),path+(v,))
        states = next_states
    return min(states.values(),key=lambda x:(x[0],tuple(v.frets for v in x[1]))) if states else None


def valid_spans(spans: tuple[HarmonySpan,...], timeline_id: str) -> bool:
    return span_blocker(spans,timeline_id) is None


def optimized_guitar_draft(
    spans: tuple[HarmonySpan,...], *, timeline_id: str, capo: int | None = None,
) -> AdaptiveDraft:
    """Use the shared vocabulary solver with generated partial candidates."""
    from .adaptive_guitar_vocabulary import build_vocabulary_draft
    return build_vocabulary_draft(spans,timeline_id=timeline_id,capo=capo,
                                  generated_partials=True)
