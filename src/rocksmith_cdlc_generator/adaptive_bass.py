"""Bounded pitch-preserving bass sequence planning on explicit harmony."""
from __future__ import annotations

from itertools import product
from typing import Literal

from .adaptive_arrangement import AdaptiveDraft, BassEvent, HarmonySpan
from .adaptive_guitar import INTERVALS, valid_spans
from .fretboard import BassTuning, E_STANDARD, FretPosition, candidate_positions

Pattern = Literal["roots","root_fifth_octave","chord_tones"]


def _step(a: FretPosition,b: FretPosition) -> int:
    return 2*abs(a.fret-b.fret)+abs(a.string-b.string)+abs(a.midi-b.midi)


def _path_cost(path: tuple[FretPosition,...]) -> int:
    return sum(p.fret for p in path)+sum(_step(a,b) for a,b in zip(path,path[1:]))


def _key(path: tuple[FretPosition,...]) -> tuple:
    return tuple((p.midi,p.string,p.fret) for p in path)


def _patterns(span: HarmonySpan,mode: Pattern,tuning: BassTuning,
              low_fret: int,max_fret: int) -> tuple[tuple[FretPosition,...],...]:
    if mode=="roots":
        offsets=(0,)
    elif mode=="root_fifth_octave":
        if span.lowest_pc!=span.root_pc:
            return ()
        offsets=(0,7,12)
    else:
        offsets=tuple(sorted((span.root_pc+i-span.lowest_pc)%12 for i in INTERVALS[span.quality]))
    choices=[]
    # Limit to a physically present ascending phrase; no octave substitution
    # within a pattern. All pitch classes remain exact.
    for start in range(min(tuning.open_midi),min(127,max(tuning.open_midi)+max_fret)+1):
        if start%12!=span.lowest_pc or start+max(offsets)>127:
            continue
        rows=[tuple(p for p in candidate_positions(start+off,tuning,max_fret=max_fret)
                    if p.fret>=low_fret) for off in offsets]
        if all(rows):
            choices.extend(product(*rows))
    return tuple(sorted(choices,key=lambda p:(_path_cost(p),_key(p)))[:32])


def optimized_bass_draft(
    spans: tuple[HarmonySpan,...], *, timeline_id: str,
    tuning: BassTuning=E_STANDARD, mode: Pattern="chord_tones",
    low_fret: int=0, max_fret: int=7,
) -> AdaptiveDraft:
    """Plan exact chord-tone phrases with a bounded whole-song transition cost."""
    def blocked(reason):
        return AdaptiveDraft(timeline_id=timeline_id,blocker=reason)
    if not valid_spans(spans,timeline_id):
        return blocked("INVALID_HARMONY_CLOCK")
    if (mode not in ("roots","root_fifth_octave","chord_tones")
            or type(low_fret) is not int or type(max_fret) is not int
            or not 0<=low_fret<=max_fret<=24):
        return blocked("INVALID_BASS_PATTERN_OR_RANGE")
    try:
        tuning=BassTuning.model_validate(tuning.model_dump())
    except (AttributeError,ValueError):
        return blocked("INVALID_BASS_TUNING")
    states=[]
    for span in spans:
        rows=_patterns(span,mode,tuning,low_fret,max_fret)
        if not rows:
            return blocked("NO_BASS_PATTERN_IN_REGION")
        next_states=[]
        for row in rows:
            if not states:
                next_states.append((_path_cost(row),(row,)))
            else:
                cost,paths=min(
                    ((cost+_step(paths[-1][-1],row[0]),paths) for cost,paths in states),
                    key=lambda x:(x[0],tuple(_key(p) for p in x[1])))
                next_states.append((cost+_path_cost(row),paths+(row,)))
        states=next_states
    _,paths=min(states,key=lambda x:(x[0],tuple(_key(p) for p in x[1])))
    events=[]
    for s,row in zip(spans,paths):
        duration=s.end_seconds-s.start_seconds
        for i,p in enumerate(row):
            start=s.start_seconds+duration*(i/len(row))
            end=s.end_seconds if i==len(row)-1 else s.start_seconds+duration*((i+1)/len(row))
            if not start<end:
                return blocked("UNREPRESENTABLE_EVENT_DURATION")
            events.append(BassEvent(start_seconds=start,end_seconds=end,
                                    source_id=s.source_id,string=p.string,fret=p.fret,midi=p.midi))
    return AdaptiveDraft(timeline_id=timeline_id,bass=tuple(events),
                         bass_tuning_midi=tuning.open_midi)