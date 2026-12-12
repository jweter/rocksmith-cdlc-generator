"""Bounded CAGED-derived guitar voicings and linked bass regions."""
from __future__ import annotations

from .adaptive_arrangement import AdaptiveDraft, GuitarEvent, GuitarVoicing, HarmonySpan
from .adaptive_guitar import GUITAR, INTERVALS, _choose, valid_spans, voicing_pitches

_FORMS = (
    ("C",0,"major",(-1,3,2,0,1,0)),
    ("A",9,"major",(-1,0,2,2,2,0)),
    ("G",7,"major",(3,2,0,0,0,3)),
    ("E",4,"major",(0,2,2,1,0,0)),
    ("D",2,"major",(-1,-1,0,2,3,2)),
    ("Am",9,"minor",(-1,0,2,2,1,0)),
    ("Em",4,"minor",(0,2,2,0,0,0)),
    ("Dm",2,"minor",(-1,-1,0,2,3,1)),
)


def caged_region_voicings(span: HarmonySpan, *, low_fret: int, max_fret: int,
                         max_span: int=4) -> tuple[GuitarVoicing,...]:
    if (type(low_fret) is not int or type(max_fret) is not int or type(max_span) is not int
            or not 0<=low_fret<=max_fret<=24 or not 0<=max_span<=4):
        return ()
    target={(span.root_pc+i)%12 for i in INTERVALS[span.quality]}
    result={}
    for name,root,quality,form in _FORMS:
        if quality!=span.quality:
            continue
        for shift in range((span.root_pc-root)%12,25,12):
            moved=tuple(f+shift if f>=0 else -1 for f in form)
            for lo in range(6):
                for hi in range(lo+2,6):
                    frets=tuple(f if lo<=i<=hi else -1 for i,f in enumerate(moved))
                    active=[f for f in frets if f>=0]
                    if not active or min(active)<low_fret or max(active)>max_fret:
                        continue
                    fingers=[f for f in active if f>0]
                    if fingers and (len(fingers)>4 or max(fingers)-min(fingers)>max_span):
                        continue
                    v=GuitarVoicing(frets=frets,shape=name)
                    pitches=voicing_pitches(v)
                    if min(pitches)%12==span.lowest_pc and {p%12 for p in pitches}==target:
                        result.setdefault((frets,name),v)
    return tuple(result.values())


def caged_rhythm_draft(spans: tuple[HarmonySpan,...], *, timeline_id: str,
                       low_fret: int=0,max_fret: int=7) -> AdaptiveDraft:
    """Choose compatible shape fragments within one specified neck region."""
    if not valid_spans(spans,timeline_id):
        return AdaptiveDraft(timeline_id=timeline_id,blocker="INVALID_HARMONY_CLOCK")
    chosen=_choose(caged_region_voicings(s,low_fret=low_fret,max_fret=max_fret) for s in spans)
    if chosen is None:
        return AdaptiveDraft(timeline_id=timeline_id,blocker="NO_CAGED_REGION_PROGRESSION")
    return AdaptiveDraft(timeline_id=timeline_id,guitar=tuple(
        GuitarEvent(start_seconds=s.start_seconds,end_seconds=s.end_seconds,
                    source_id=s.source_id,voicing=v) for s,v in zip(spans,chosen[1])
    ))