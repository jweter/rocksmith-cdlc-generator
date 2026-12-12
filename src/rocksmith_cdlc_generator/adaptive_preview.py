"""Read-only adaptive candidate comparison for the Song Workspace."""
from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel,ConfigDict

from .adaptive_arrangement import AdaptiveDraft,HarmonySpan
from .adaptive_acoustic import fingerstyle_draft,walking_bass_draft
from .adaptive_groove import BeatGrid,beat_aware_draft
from .adaptive_reviewed_grid import load_reviewed_grid_snapshot,verify_projection_clock
from .reviewed_score_timing_authority import ReviewedScoreTimingAuthority
from .adaptive_bass import optimized_bass_draft
from .adaptive_caged import caged_rhythm_draft
from .adaptive_guitar import optimized_guitar_draft
from .adaptive_harmony import analyze_reviewed_harmony
from .adaptive_lead import chord_tone_exercise,remap_lead_melody
from .reviewed_export_events import ReviewedExportArrangement,reviewed_export_arrangement
from .score_source import ArrangementRole

GRID_MODES=("Cowboy beat strum","Bass beat roots","Fingerstyle","Walking bass")
MODES=("Cowboy chords","CAGED rhythm","Bass roots","Bass chord tones",
       "Exact lead melody","Exact bass line","Chord-tone exercise","Cowboy chords + riffs",*GRID_MODES)


class CandidatePreview(BaseModel):
    model_config=ConfigDict(frozen=True)
    mode: str
    source_role: str
    original_note_count: int
    draft: AdaptiveDraft
    source_kind: Literal["reviewed_project","native_library"] = "reviewed_project"
    notices: tuple[str,...] = ()
    recording_sha256: str | None = None
    tempo_map_sha256: str | None = None

    @property
    def candidate_event_count(self):
        return len(self.draft.guitar)+len(self.draft.guitar_notes)+len(self.draft.bass)


def preview_arrangement(arrangement: ReviewedExportArrangement, *,mode: str,
                        capo: int | None=None,low_fret: int=0,max_fret: int=7,
                        authority: ReviewedScoreTimingAuthority | None=None) -> CandidatePreview:
    def result(draft):
        return CandidatePreview(mode=mode,source_role=arrangement.role.value,
                                original_note_count=len(arrangement.notes),draft=draft,
                                recording_sha256=arrangement.recording_sha256)
    if mode not in MODES:
        return result(AdaptiveDraft(timeline_id="",blocker="UNSUPPORTED_PREVIEW_MODE"))
    if mode in GRID_MODES:
        if authority is None:
            return result(AdaptiveDraft(timeline_id="",blocker="PROMOTED_GRID_REQUIRED"))
        try:
            grid_id=verify_projection_clock(arrangement,authority)
        except ValueError:
            return result(AdaptiveDraft(timeline_id="",blocker="REVIEWED_GRID_MISMATCH"))
    if mode=="Cowboy chords + riffs":
        return result(AdaptiveDraft(timeline_id="",blocker="SELECT_NATIVE_GUITAR_CHART"))
    if mode=="Exact bass line":
        return result(AdaptiveDraft(timeline_id="",blocker="SELECT_NATIVE_BASS_CHART"))
    if mode=="Exact lead melody":
        return result(remap_lead_melody(arrangement,low_fret=low_fret,max_fret=max_fret))
    analysis=analyze_reviewed_harmony(arrangement)
    if analysis.blocker or any(f.blocker or f.root_pc is None or f.quality is None
                               for f in analysis.findings):
        return result(AdaptiveDraft(timeline_id=analysis.timeline_id,
                                    blocker=analysis.blocker or "UNRESOLVED_HARMONIC_EVIDENCE"))
    spans=tuple(HarmonySpan(start_seconds=f.start_seconds,end_seconds=f.end_seconds,
                            root_pc=f.root_pc,quality=f.quality,bass_pc=f.lowest_pc,
                            source_id=f.source_id) for f in analysis.findings)
    return result(generate_harmony_preview(
        spans,mode=mode,timeline_id=grid_id if mode in GRID_MODES else analysis.timeline_id,
        grid=authority.timing_map if mode in GRID_MODES else None,
        capo=capo,low_fret=low_fret,max_fret=max_fret))


def generate_harmony_preview(spans: tuple[HarmonySpan,...], *,mode: str,timeline_id: str,
                             grid: BeatGrid | None=None,capo: int | None=None,
                             low_fret: int=0,max_fret: int=7) -> AdaptiveDraft:
    """Shared musical dispatcher for reviewed scores and native library charts."""
    if mode not in MODES or mode in ("Exact lead melody","Exact bass line","Cowboy chords + riffs"):
        return AdaptiveDraft(timeline_id=timeline_id,blocker="UNSUPPORTED_HARMONY_MODE")
    kwargs=dict(timeline_id=timeline_id)
    if mode in GRID_MODES:
        if grid is None:
            return AdaptiveDraft(timeline_id=timeline_id,blocker="BEAT_GRID_REQUIRED")
        kwargs=dict(timeline_id=timeline_id,grid=grid,grid_timeline_id=timeline_id)
        if mode=="Cowboy beat strum":
            draft=beat_aware_draft(spans,instrument="guitar",capo=capo,**kwargs)
        elif mode=="Fingerstyle":
            draft=fingerstyle_draft(spans,capo=capo,**kwargs)
        elif mode=="Bass beat roots":
            draft=beat_aware_draft(spans,instrument="bass",bass_mode="roots",
                                  low_fret=low_fret,max_fret=max_fret,**kwargs)
        else:
            draft=walking_bass_draft(spans,low_fret=low_fret,max_fret=max_fret,**kwargs)
    elif mode=="Cowboy chords":
        draft=optimized_guitar_draft(spans,capo=capo,**kwargs)
    elif mode=="CAGED rhythm":
        draft=caged_rhythm_draft(spans,low_fret=low_fret,max_fret=max_fret,**kwargs)
    elif mode in ("Bass roots","Bass chord tones"):
        draft=optimized_bass_draft(spans,mode="roots" if mode=="Bass roots" else "chord_tones",
                                   low_fret=low_fret,max_fret=max_fret,**kwargs)
    else:
        draft=chord_tone_exercise(spans,low_fret=low_fret,max_fret=max_fret,**kwargs)
    return draft


def preview_project(project: Path,*,source_role: ArrangementRole,mode: str,
                    capo: int | None=None,low_fret: int=0,max_fret: int=7) -> CandidatePreview:
    authority=None
    try:
        if mode in GRID_MODES:
            source,authority=load_reviewed_grid_snapshot(project,source_role)
        else:
            source=reviewed_export_arrangement(project,source_role)
    except (ValueError,OSError):
        return CandidatePreview(mode=mode,source_role=source_role.value,original_note_count=0,
                                draft=AdaptiveDraft(timeline_id="",blocker="REVIEWED_GRID_UNAVAILABLE" if mode in GRID_MODES else "REVIEWED_SOURCE_UNAVAILABLE"))
    result=preview_arrangement(source,mode=mode,capo=capo,low_fret=low_fret,max_fret=max_fret,
                               authority=authority)
    # Bind the existing project beat-map revision for later audition/export.
    # No additional approval or alignment is requested.
    from .hashing import sha256_file
    from .timing_review import authoritative_tempo_map_path
    try:
        digest=sha256_file(authoritative_tempo_map_path(project))
    except (ValueError,OSError):
        digest=None
    return result.model_copy(update={"tempo_map_sha256":digest})


def preview_rows(preview: CandidatePreview,*,limit: int=200) -> tuple[tuple[str,...],...]:
    if preview.draft.blocker:
        return ()
    rows=[]
    for e in preview.draft.guitar[:limit]:
        rows.append((f"{e.start_seconds:.3f}",f"{e.end_seconds:.3f}","Chord",
                     " ".join("x" if f<0 else str(f) for f in e.voicing.frets),
                     f"Capo {e.voicing.capo}"))
    for e in (preview.draft.guitar_notes or preview.draft.bass)[:limit]:
        rows.append((f"{e.start_seconds:.3f}",f"{e.end_seconds:.3f}",f"MIDI {e.midi}",
                     f"String {e.string+1}, fret {e.fret}",
                     f"Capo {preview.draft.guitar_capo}" if preview.draft.guitar_notes else ""))
    return tuple(sorted(rows,key=lambda row:float(row[0]))[:limit])