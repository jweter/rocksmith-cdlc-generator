"""Exact melody remapping and explicitly synthetic chord-tone exercises."""
from __future__ import annotations

import hashlib
from math import isclose, isfinite

from .adaptive_arrangement import AdaptiveDraft, GuitarNoteEvent, HarmonySpan
from .adaptive_guitar import GUITAR, INTERVALS, valid_spans
from .reviewed_export_events import ReviewedExportArrangement
from .score_source import ArrangementRole
from .source_import import SourceTrustClass


def positions(midi: int, low_fret: int,max_fret: int) -> tuple[tuple[int,int],...]:
    return tuple((i,midi-p) for i,p in enumerate(GUITAR) if low_fret<=midi-p<=max_fret)


def _range_ok(low: int,high: int) -> bool:
    return type(low) is int and type(high) is int and 0<=low<=high<=24


def _choose_positions(rows):
    states=[]
    for row in rows:
        if not row:
            return ()
        next_states=[]
        for st,fr in row:
            if not states:
                next_states.append((fr,((st,fr),)))
            else:
                cost,path=min(
                    ((cost+2*abs(fr-p[-1][1])+abs(st-p[-1][0]),p) for cost,p in states),
                    key=lambda x:(x[0],x[1]))
                next_states.append((cost+fr,path+((st,fr),)))
        states=next_states
    return min(states,key=lambda x:(x[0],x[1]))[1] if states else ()


def remap_lead_melody(arrangement: ReviewedExportArrangement, *,
                      low_fret: int=0,max_fret: int=12) -> AdaptiveDraft:
    identity=hashlib.sha256(arrangement.model_dump_json().encode("utf-8")).hexdigest()
    def blocked(reason):
        return AdaptiveDraft(timeline_id=identity,blocker=reason)
    if (arrangement.role is not ArrangementRole.lead or arrangement.capo!=0
            or not _range_ok(low_fret,max_fret) or not arrangement.notes):
        return blocked("UNQUALIFIED_LEAD_SOURCE_OR_REGION")
    notes=arrangement.notes
    if len({n.source_event_index for n in notes})!=len(notes):
        return blocked("DUPLICATE_SOURCE_EVENT")
    if any(n.review_required or n.trust_class not in
           (SourceTrustClass.symbolic_verified,SourceTrustClass.user_confirmed)
           or not isfinite(n.import_confidence) or n.import_confidence<0.8
           or n.techniques or n.bend_points or n.slide_target_fret is not None
           or n.link_next or not isfinite(n.reviewed_start_seconds)
           or not isfinite(n.reviewed_duration_seconds)
           or not isfinite(n.reviewed_start_seconds+n.reviewed_duration_seconds)
           or n.reviewed_start_seconds<0 or n.reviewed_duration_seconds<=0
           or n.reviewed_start_seconds+n.reviewed_duration_seconds<=n.reviewed_start_seconds
           for n in notes):
        return blocked("UNQUALIFIED_LEAD_NOTE")
    if any(b.reviewed_start_seconds<a.reviewed_start_seconds+a.reviewed_duration_seconds
           and not isclose(b.reviewed_start_seconds,a.reviewed_start_seconds+a.reviewed_duration_seconds,
                           rel_tol=0.0,abs_tol=1e-9)
           for a,b in zip(notes,notes[1:])):
        return blocked("POLYPHONIC_LEAD_UNSUPPORTED")
    chosen=_choose_positions(positions(n.midi,low_fret,max_fret) for n in notes)
    if not chosen:
        return blocked("MELODY_OUTSIDE_REGION")
    return AdaptiveDraft(timeline_id=identity,guitar_notes=tuple(
        GuitarNoteEvent(start_seconds=n.reviewed_start_seconds,
                        end_seconds=n.reviewed_start_seconds+n.reviewed_duration_seconds,
                        midi=n.midi,string=st,fret=fr,
                        source_id=f"{identity}:{n.source_event_index}")
        for n,(st,fr) in zip(notes,chosen)), learning_mode="exact_melody")


def chord_tone_exercise(spans: tuple[HarmonySpan,...],*,timeline_id: str,
                        low_fret: int=0,max_fret: int=7) -> AdaptiveDraft:
    """Invent an explicitly labelled chord-tone exercise, not a transcription."""
    def blocked(reason):
        return AdaptiveDraft(timeline_id=timeline_id,blocker=reason)
    if not valid_spans(spans,timeline_id) or not _range_ok(low_fret,max_fret):
        return blocked("INVALID_HARMONY_OR_REGION")
    events=[]
    previous=None
    for s in spans:
        offsets=sorted((s.root_pc+i-s.lowest_pc)%12 for i in INTERVALS[s.quality])
        for i,off in enumerate(offsets):
            pc=(s.lowest_pc+off)%12
            choices=[(p+f,st,f) for st,p in enumerate(GUITAR)
                     for f in range(low_fret,max_fret+1) if (p+f)%12==pc]
            if not choices:
                return blocked("CHORD_TONE_OUTSIDE_REGION")
            midi,st,fr=min(choices,key=lambda q:(abs(q[0]-previous) if previous is not None else q[0],
                                                 q[2],q[1]))
            previous=midi
            duration=s.end_seconds-s.start_seconds
            a=s.start_seconds+duration*(i/len(offsets))
            b=s.end_seconds if i==len(offsets)-1 else s.start_seconds+duration*((i+1)/len(offsets))
            if not a<b:
                return blocked("UNREPRESENTABLE_EVENT_DURATION")
            events.append(GuitarNoteEvent(start_seconds=a,end_seconds=b,midi=midi,
                                          string=st,fret=fr,source_id=s.source_id))
    return AdaptiveDraft(timeline_id=timeline_id,guitar_notes=tuple(events),
                         learning_mode="chord_tone_exercise")