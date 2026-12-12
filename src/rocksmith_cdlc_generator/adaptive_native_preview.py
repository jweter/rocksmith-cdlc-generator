"""Adapt native library chord attacks without reopening song alignment."""
from __future__ import annotations

import hashlib
from bisect import bisect_right
from collections import Counter
from tempfile import TemporaryDirectory
from pathlib import Path

from .adaptive_arrangement import AdaptiveDraft, HarmonySpan, _INTERVALS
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
    if mode not in MODES or mode=="Exact lead melody" or chart.role=="bass":
        return blocked("SELECT_GUITAR_CHORD_SOURCE_AND_HARMONY_MODE")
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
        next_boundary=bisect_right(points,start)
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
