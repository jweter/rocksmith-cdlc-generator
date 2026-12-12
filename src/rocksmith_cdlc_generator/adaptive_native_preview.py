"""Adapt native library chord attacks without reopening song alignment."""
from __future__ import annotations

import hashlib
from bisect import bisect_right
from collections import Counter
from tempfile import TemporaryDirectory
from pathlib import Path

from .adaptive_arrangement import AdaptiveDraft, HarmonySpan, GuitarNoteEvent, BassEvent, _INTERVALS
from .adaptive_lead import positions, _choose_positions, _range_ok
from .fretboard import BassTuning, candidate_positions
from .adaptive_groove import NativeBeatGrid, _grid_points
from .adaptive_library_charts import LibraryChart, read_library_charts
from .adaptive_preview import CandidatePreview, generate_harmony_preview, MODES


def library_preview(chart: LibraryChart, *, mode: str, capo: int | None=None,
                    low_fret: int=0, max_fret: int=7) -> CandidatePreview:
    """Chord-only learning edition; disclose every omitted source single note.

    Positive source sustain is preserved unless the next attack interrupts it.
    A zero/unknown sustain gets a short practice window ending at the next
    half-beat boundary or next source attack, whichever comes first. This is
    generated musical articulation, never source timing or sustained harmony.
    """
    identity=hashlib.sha256(chart.model_dump_json().encode("utf-8")).hexdigest()
    count=len(chart.notes)+sum(len(c.members) for c in chart.chords)
    notices=[]
    def result(draft):
        return CandidatePreview(mode=mode,source_role=chart.role,original_note_count=count,
                                source_kind="native_library",notices=tuple(notices),draft=draft)
    def blocked(reason):
        return result(AdaptiveDraft(timeline_id=identity,blocker=reason))
    if mode in ("Exact lead melody","Exact bass line"):
        draft, extra = _native_single_notes(chart,identity,mode,low_fret,max_fret)
        notices.extend(extra)
        return result(draft)
    if mode not in MODES or chart.role=="bass":
        return blocked("SELECT_GUITAR_CHORD_SOURCE_AND_HARMONY_MODE")
    if mode=="Cowboy chords + riffs":
        return _mixed_guitar_preview(chart,capo=capo,low_fret=low_fret,max_fret=max_fret)
    if not chart.chords:
        return blocked("NO_EXPLICIT_LIBRARY_CHORDS")
    grid=NativeBeatGrid(package_sha256=chart.package_sha256,chart_sha256=chart.chart_sha256,
                        beat_times=chart.beat_times)
    try:
        points=_grid_points(grid,2)
    except ValueError:
        return blocked("INVALID_NATIVE_BEAT_GRID")
    attacks=sorted({n.time for n in chart.notes}|{c.time for c in chart.chords})
    chord_counts=Counter(c.time for c in chart.chords)
    spans=[]
    omitted=0
    synthesized=0
    clipped=0
    for i,chord in enumerate(chart.chords):
        if chord.techniques or any(n.techniques or n.time!=chord.time for n in chord.members):
            omitted+=1
            continue
        if len(chord.members)<2 or len({n.string for n in chord.members})!=len(chord.members):
            return blocked("INVALID_LIBRARY_CHORD_MEMBERSHIP")
        if any(n.string>=len(chart.tuning_midi) or
               chart.tuning_midi[n.string]+n.fret+chart.capo!=n.midi for n in chord.members):
            return blocked("INVALID_LIBRARY_CHORD_POSITION")
        pcs={n.midi%12 for n in chord.members}
        matches=[(root,quality) for root in sorted(pcs) for quality,intervals in _INTERVALS.items()
                 if {(root+j)%12 for j in intervals}==pcs]
        # Suspended second/fourth inversions are ambiguous without a named root.
        if len(matches)!=1:
            omitted+=1
            continue
        root,quality=matches[0]
        if chord_counts[chord.time]>1:
            return blocked("AMBIGUOUS_SIMULTANEOUS_LIBRARY_CHORDS")
        start=chord.time
        next_attack=bisect_right(attacks,start)
        next_boundary=bisect_right(points,start+1e-9)
        if chord.sustain is not None and chord.sustain>0:
            end=start+chord.sustain
        else:
            if next_boundary==len(points):
                omitted+=1
                continue
            end=points[next_boundary]
            synthesized+=1
        if next_attack<len(attacks) and end>attacks[next_attack]:
            end=attacks[next_attack]
            clipped+=1
        if end<=start:
            omitted+=1
            continue
        spans.append(HarmonySpan(start_seconds=start,end_seconds=end,root_pc=root,
                                 quality=quality,bass_pc=min(n.midi for n in chord.members)%12,
                                 source_id=f"{identity}:chord:{i}"))
    notices.append("Chord-based learning edition; original single-note passages are not transcribed.")
    if chart.notes:
        notices.append(f"{len(chart.notes)} original single-note attacks omitted.")
    if omitted:
        notices.append(f"{omitted} unsupported or ambiguous chord attacks omitted.")
    if synthesized:
        notices.append(f"{synthesized} zero/unknown-sustain chords use generated short practice durations.")
    if clipped:
        notices.append(f"{clipped} candidate windows shortened at the next source attack.")
    if not spans:
        return blocked("NO_SUPPORTED_LIBRARY_HARMONY")
    return result(generate_harmony_preview(tuple(spans),mode=mode,timeline_id=identity,
                                           grid=grid,capo=capo,low_fret=low_fret,max_fret=max_fret))


def _mixed_guitar_preview(chart, *,capo,low_fret,max_fret):
    """Keep playable monophonic riffs between simplified chords, with one capo."""
    base=library_preview(chart,mode="Cowboy chords",capo=capo,low_fret=low_fret,max_fret=max_fret)
    def blocked(reason):
        return base.model_copy(update={"mode":"Cowboy chords + riffs",
            "draft":AdaptiveDraft(timeline_id=base.draft.timeline_id,blocker=reason)})
    if base.draft.blocker:
        return blocked(base.draft.blocker)
    if len(base.draft.guitar)!=len(chart.chords):
        return blocked("MIXED_UNSUPPORTED_CHORD")
    if not _range_ok(low_fret,max_fret):
        return blocked("INVALID_GUITAR_REGION")
    output_capo=base.draft.guitar[0].voicing.capo
    if any(e.voicing.capo!=output_capo for e in base.draft.guitar):
        return blocked("MIXED_CAPO_MISMATCH")
    from .adaptive_guitar import GUITAR
    grid=NativeBeatGrid(package_sha256=chart.package_sha256,chart_sha256=chart.chart_sha256,
                        beat_times=chart.beat_times)
    points=_grid_points(grid,2)
    attacks=sorted({n.time for n in chart.notes}|{c.time for c in chart.chords})
    chord_times={c.time for c in chart.chords}
    rows=[]
    durations=[]
    generated=0
    for n in chart.notes:
        if (n.techniques or n.time in chord_times or n.string>=len(chart.tuning_midi)
                or chart.tuning_midi[n.string]+n.fret+chart.capo!=n.midi):
            return blocked("MIXED_UNSUPPORTED_RIFF")
        i=bisect_right(attacks,n.time)
        boundary=attacks[i] if i<len(attacks) else float("inf")
        if n.sustain is not None and n.sustain>0:
            end=n.time+n.sustain
            if end>boundary+1e-9:
                return blocked("MIXED_OVERLAPPING_RIFF")
        else:
            i=bisect_right(points,n.time+1e-9)
            if i==len(points):
                return blocked("NO_PRACTICE_DURATION_AVAILABLE")
            end=min(boundary,points[i])
            generated+=1
        if end<=n.time or any(n.time<e.end_seconds and end>e.start_seconds for e in base.draft.guitar):
            return blocked("MIXED_OVERLAPPING_RIFF")
        durations.append((n.time,end))
        rows.append(tuple((st,n.midi-p-output_capo) for st,p in enumerate(GUITAR)
                          if low_fret<=n.midi-p-output_capo<=min(max_fret,24-output_capo)))
    if len({n.time for n in chart.notes})!=len(chart.notes):
        return blocked("MIXED_POLYPHONIC_RIFF")
    chosen=_choose_positions(rows)
    if rows and not chosen:
        return blocked("MIXED_RIFF_OUTSIDE_CAPO_REGION")
    notes=tuple(GuitarNoteEvent(start_seconds=a,end_seconds=b,midi=n.midi,string=st,fret=fr,
                                source_id=f"{base.draft.timeline_id}:note:{i}")
                for i,(n,(a,b),(st,fr)) in enumerate(zip(chart.notes,durations,chosen)))
    notices=tuple(n for n in base.notices if "omitted" not in n and "not transcribed" not in n)
    notices+=("Simplified chords and exact-pitch riffs; one shared output capo.",)
    if generated:
        notices+=(f"{generated} riff attacks use generated short practice durations.",)
    return base.model_copy(update={"mode":"Cowboy chords + riffs","notices":notices,
        "draft":base.draft.model_copy(update={"guitar_notes":notes,"guitar_capo":output_capo,
                                             "learning_mode":"mixed_cowboy_riffs"})})


def _native_single_notes(chart, identity, mode, low_fret, max_fret):
    """Remap an entire monophonic chart at its native attacks and pitches."""
    def blocked(reason):
        return AdaptiveDraft(timeline_id=identity,blocker=reason), ()
    is_bass=mode=="Exact bass line"
    if chart.role != ("bass" if is_bass else "lead") or not _range_ok(low_fret,max_fret):
        return blocked("INCOMPATIBLE_SOURCE_ROLE_OR_REGION")
    if chart.chords or not chart.notes:
        return blocked("MONOPHONIC_CHART_REQUIRED")
    if any(n.techniques or n.string>=len(chart.tuning_midi) or
           chart.tuning_midi[n.string]+n.fret+chart.capo!=n.midi for n in chart.notes):
        return blocked("UNSUPPORTED_SOURCE_NOTE")
    try:
        points=_grid_points(NativeBeatGrid(package_sha256=chart.package_sha256,
                            chart_sha256=chart.chart_sha256,beat_times=chart.beat_times),2)
        tuning=BassTuning(name="Native bass tuning",open_midi=chart.tuning_midi) if is_bass else None
    except ValueError:
        return blocked("INVALID_NATIVE_GRID_OR_TUNING")
    rows=[]
    intervals=[]
    generated=0
    for i,n in enumerate(chart.notes):
        next_attack=chart.notes[i+1].time if i+1<len(chart.notes) else None
        if next_attack is not None and next_attack<=n.time:
            return blocked("POLYPHONIC_NATIVE_NOTES")
        if n.sustain is not None and n.sustain>0:
            end=n.time+n.sustain
            if next_attack is not None and end>next_attack+1e-9:
                return blocked("OVERLAPPING_NATIVE_NOTES")
        else:
            boundary=bisect_right(points,n.time+1e-9)
            if boundary==len(points):
                return blocked("NO_PRACTICE_DURATION_AVAILABLE")
            end=points[boundary]
            if next_attack is not None:
                end=min(end,next_attack)
            generated+=1
        if not n.time<end:
            return blocked("INVALID_NATIVE_NOTE_DURATION")
        intervals.append((n.time,end))
        if is_bass:
            rows.append(tuple((p.string,p.fret) for p in candidate_positions(n.midi,tuning,max_fret=max_fret)
                              if p.fret>=low_fret))
        else:
            rows.append(positions(n.midi,low_fret,max_fret))
    chosen=_choose_positions(rows)
    if not chosen:
        return blocked("EXACT_PITCH_OUTSIDE_REGION")
    events=[]
    cls=BassEvent if is_bass else GuitarNoteEvent
    for i,(n,(a,b),(st,fr)) in enumerate(zip(chart.notes,intervals,chosen)):
        events.append(cls(start_seconds=a,end_seconds=b,midi=n.midi,string=st,fret=fr,
                          source_id=f"{identity}:note:{i}"))
    notices=(f"{generated} zero/unknown-sustain notes use generated short practice durations.",) if generated else ()
    if is_bass:
        return AdaptiveDraft(timeline_id=identity,bass=tuple(events),
                             bass_tuning_midi=tuning.open_midi,learning_mode="exact_bass_line"),notices
    return AdaptiveDraft(timeline_id=identity,guitar_notes=tuple(events),learning_mode="exact_melody"),notices


def preview_library_package(source: Path, *, workspace_root: Path,rocksmith_root: Path,
                            source_role: str,mode: str,bridge_path: Path | None=None,
                            capo: int | None=None,low_fret: int=0,max_fret: int=7) -> CandidatePreview:
    charts=read_library_charts(source,workspace_root=workspace_root,rocksmith_root=rocksmith_root,
                               bridge_path=bridge_path)
    selected=[c for c in charts if c.role==source_role]
    if len(selected)!=1:
        return CandidatePreview(mode=mode,source_role=source_role,original_note_count=0,
                                source_kind="native_library",
                                draft=AdaptiveDraft(timeline_id="",blocker="LIBRARY_SOURCE_ROLE_UNAVAILABLE"))
    return library_preview(selected[0],mode=mode,capo=capo,low_fret=low_fret,max_fret=max_fret)

def preview_local_library(source: Path, *,rocksmith_root: Path,source_role: str,mode: str,
                          bridge_path: Path | None=None,capo: int | None=None,
                          low_fret: int=0,max_fret: int=7) -> CandidatePreview:
    """Ephemeral private copy and extraction; no chart files left in the project."""
    with TemporaryDirectory(prefix="adaptive-library-preview-") as folder:
        return preview_library_package(source,workspace_root=Path(folder),
            rocksmith_root=rocksmith_root,source_role=source_role,mode=mode,
            bridge_path=bridge_path,capo=capo,low_fret=low_fret,max_fret=max_fret)
