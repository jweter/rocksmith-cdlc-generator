"""Candidate fingerpicking and chord-tone walking on the supplied beat clock."""
from __future__ import annotations

import hashlib

from .adaptive_arrangement import AdaptiveDraft, BassEvent, GuitarNoteEvent, HarmonySpan
from .adaptive_guitar import GUITAR, INTERVALS, optimized_guitar_draft, valid_spans
from .adaptive_groove import BeatGrid, _grid_points, _segments
from .fretboard import BassTuning, E_STANDARD


def _prepare(spans, timeline_id, grid, grid_timeline_id, subdivision):
    if not valid_spans(spans,timeline_id) or timeline_id!=grid_timeline_id:
        raise ValueError("grid timeline mismatch")
    points=_grid_points(grid,subdivision)
    return (tuple(_segments(s,points) for s in spans),
            hashlib.sha256(grid.model_dump_json().encode("utf-8")).hexdigest())


def fingerstyle_draft(spans: tuple[HarmonySpan,...], *, timeline_id: str,
                      grid: BeatGrid,grid_timeline_id: str,capo: int | None=None) -> AdaptiveDraft:
    """Alternating low/high string plucks; not a melody transcription."""
    try:
        intervals,digest=_prepare(spans,timeline_id,grid,grid_timeline_id,2)
    except (ValueError,AttributeError):
        return AdaptiveDraft(timeline_id=timeline_id,blocker="INVALID_OR_MISMATCHED_BEAT_GRID")
    base=optimized_guitar_draft(spans,timeline_id=timeline_id,capo=capo)
    if base.blocker:
        return base
    notes=[]
    for chord,segments in zip(base.guitar,intervals):
        v=chord.voicing
        sounding=sorted(((p+f+v.capo,i,f) for i,(p,f) in enumerate(zip(GUITAR,v.frets)) if f>=0))
        pattern=(sounding[0],sounding[-1],sounding[1],sounding[-2])
        for i,(a,b) in enumerate(segments):
            midi,st,f=pattern[i%len(pattern)]
            notes.append(GuitarNoteEvent(start_seconds=a,end_seconds=b,midi=midi,
                        string=st,fret=f,source_id=chord.source_id))
    return AdaptiveDraft(timeline_id=timeline_id,guitar_notes=tuple(notes),
                         guitar_capo=base.guitar[0].voicing.capo,beat_grid_sha256=digest,
                         learning_mode="fingerstyle_pattern")


def walking_bass_draft(spans: tuple[HarmonySpan,...], *,timeline_id: str,
                       grid: BeatGrid,grid_timeline_id: str,tuning: BassTuning=E_STANDARD,
                       max_fret: int=7,low_fret: int=0) -> AdaptiveDraft:
    """Beat-by-beat chord-tone walk; no unsupported chromatic passing notes."""
    def blocked(reason):
        return AdaptiveDraft(timeline_id=timeline_id,blocker=reason)
    try:
        intervals,digest=_prepare(spans,timeline_id,grid,grid_timeline_id,1)
        tuning=BassTuning.model_validate(tuning.model_dump())
        if type(max_fret) is not int or type(low_fret) is not int or not 0<=low_fret<=max_fret<=24:
            raise ValueError("invalid region")
    except (ValueError,AttributeError):
        return blocked("INVALID_GRID_OR_BASS_REGION")
    rows=[]
    times=[]
    for s,segments in zip(spans,intervals):
        pcs={(s.root_pc+i)%12 for i in INTERVALS[s.quality]}
        for i,(a,b) in enumerate(segments):
            target={s.lowest_pc} if i==0 else pcs
            row=tuple((p+f,st,f) for st,p in enumerate(tuning.open_midi)
                      for f in range(low_fret,max_fret+1) if p+f<=127 and (p+f)%12 in target)
            if not row:
                return blocked("WALKING_BASS_OUTSIDE_REGION")
            rows.append(row)
            times.append((a,b,s.source_id))
    states=[]
    for row in rows:
        next_states=[]
        for pos in row:
            if not states:
                next_states.append((pos[2],(pos,)))
            else:
                def cost(prior):
                    last=prior[1][-1]
                    return (prior[0]+abs(last[0]-pos[0])+abs(last[2]-pos[2])
                            +4*int(last[0]==pos[0]),prior[1])
                previous=min(states,key=cost)
                next_states.append((cost(previous)[0]+pos[2],previous[1]+(pos,)))
        states=next_states
    path=min(states,key=lambda s:(s[0],s[1]))[1]
    return AdaptiveDraft(timeline_id=timeline_id,bass=tuple(
        BassEvent(start_seconds=a,end_seconds=b,source_id=source,midi=midi,string=st,fret=f)
        for (a,b,source),(midi,st,f) in zip(times,path)),
        bass_tuning_midi=tuning.open_midi,beat_grid_sha256=digest,learning_mode="walking_chord_tones")