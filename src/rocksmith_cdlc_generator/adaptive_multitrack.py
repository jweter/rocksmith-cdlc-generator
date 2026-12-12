"""Conservative cross-role harmony reconciliation on reviewed projections."""
from __future__ import annotations

import hashlib
import json
from math import isclose, isfinite
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from .adaptive_arrangement import AdaptiveDraft, HarmonySpan, build_adaptive_draft
from .adaptive_harmony import HarmonicFinding, analyze_reviewed_harmony
from .reviewed_export_events import ReviewedExportArrangement, reviewed_export_arrangements
from .score_source import ArrangementRole
from .source_import import SourceTrustClass

_TRUSTED = {SourceTrustClass.symbolic_verified, SourceTrustClass.user_confirmed}


class CrossTrackSpan(BaseModel):
    model_config = ConfigDict(frozen=True)
    harmony: HarmonicFinding
    bass_event_indices: tuple[int, ...] = ()
    bass_onset_pc: int | None = None
    corroborating_chord_ids: tuple[str, ...] = ()
    blockers: tuple[str, ...] = ()


class CrossTrackHarmony(BaseModel):
    model_config = ConfigDict(frozen=True)
    timeline_id: str
    spans: tuple[CrossTrackSpan, ...] = ()
    blocker: str | None = None
    review_required: Literal[True] = True


def reconcile_harmony(
    primary: ReviewedExportArrangement,
    additional: tuple[ReviewedExportArrangement, ...],
) -> CrossTrackHarmony:
    """Compare evidence, never create a chord by pooling unrelated pitches.

    This accepts snapshots, not live project authority. Exact shared source
    identity and matching reviewed intervals are necessary, not independent
    proof of timing. A future project adapter must load all roles atomically.
    """
    others = tuple(sorted(additional, key=lambda a: a.role.value))
    projections = (primary, *others)
    identity = hashlib.sha256(json.dumps(
        [a.model_dump(mode="json") for a in projections],
        sort_keys=True, separators=(",", ":"),
    ).encode("utf-8")).hexdigest()

    def blocked(reason: str) -> CrossTrackHarmony:
        return CrossTrackHarmony(timeline_id=identity, blocker=reason)

    if not others:
        return blocked("MISSING_CROSS_TRACK_EVIDENCE")
    if primary.role is ArrangementRole.bass:
        return blocked("BASS_NOT_HARMONY_AUTHORITY")
    if len({a.role for a in projections}) != len(projections):
        return blocked("DUPLICATE_ARRANGEMENT_ROLE")
    if any(a.recording_sha256 != primary.recording_sha256 or
           a.score_sha256 != primary.score_sha256 for a in others):
        return blocked("CROSS_TRACK_SOURCE_MISMATCH")
    # Composed guitar lanes can contain events from a different source track
    # than their top-level track index. Until origin-level independence is
    # established, these projections cannot corroborate one another.
    if any(n.composition_source_track_index is not None or
           n.composition_source_event_index is not None
           for a in projections for n in a.notes):
        return blocked("COMPOSED_SOURCE_INDEPENDENCE_UNPROVEN")
    if len({a.source_track_index for a in projections}) != len(projections):
        return blocked("DUPLICATE_SOURCE_TRACK")
    if not any(a.notes for a in others):
        return blocked("MISSING_CROSS_TRACK_EVIDENCE")
    if any(a.capo != 0 for a in projections):
        return blocked("SOURCE_CAPO_PITCH_UNQUALIFIED")
    for a in projections:
        if len({n.source_event_index for n in a.notes}) != len(a.notes):
            return blocked("DUPLICATE_SOURCE_EVENT")
        if any(not isfinite(n.reviewed_start_seconds) or
               not isfinite(n.reviewed_duration_seconds) or
               not isfinite(n.reviewed_start_seconds + n.reviewed_duration_seconds) or
               n.reviewed_start_seconds < 0 or
               n.reviewed_start_seconds + n.reviewed_duration_seconds <= n.reviewed_start_seconds
               for n in a.notes):
            return blocked("INVALID_REVIEWED_CLOCK")

    base = analyze_reviewed_harmony(primary)
    if base.blocker:
        return blocked(base.blocker)
    if any(f.blocker for f in base.findings):
        return blocked("UNRESOLVED_PRIMARY_HARMONY")
    bass = next((a for a in others if a.role is ArrangementRole.bass), None)
    secondary = next((a for a in others if a.role is not ArrangementRole.bass), None)
    secondary_findings = ()
    if secondary is not None and secondary.notes:
        analysis = analyze_reviewed_harmony(secondary)
        if analysis.blocker:
            return blocked("UNRESOLVED_SECONDARY_HARMONY")
        secondary_findings = analysis.findings

    def same_boundary(a: float, b: float) -> bool:
        # Compare representational roundoff only; never move an event.
        return isclose(a, b, rel_tol=0.0, abs_tol=1e-9)

    def intersects(start: float, end: float, f: HarmonicFinding) -> bool:
        return (start < f.end_seconds and not same_boundary(start, f.end_seconds)
                and end > f.start_seconds and not same_boundary(end, f.start_seconds))

    # Never reinterpret sounding material in a primary gap as silence.
    for a in others:
        for n in a.notes:
            start = n.reviewed_start_seconds
            end = start + n.reviewed_duration_seconds
            covered = start
            for f in base.findings:
                if (f.start_seconds <= covered or same_boundary(f.start_seconds, covered)) and covered < f.end_seconds:
                    covered = min(end, f.end_seconds)
                if same_boundary(covered, end):
                    break
            if not same_boundary(covered, end):
                return blocked("SECONDARY_SOUND_OUTSIDE_PRIMARY_HARMONY")

    spans = []
    for f in base.findings:
        issues = []
        bass_indices = []
        onset_pcs = set()
        if bass is not None:
            matching = [n for n in bass.notes if intersects(
                n.reviewed_start_seconds,
                n.reviewed_start_seconds + n.reviewed_duration_seconds, f)]
            ordered = sorted(matching, key=lambda n: n.reviewed_start_seconds)
            if any(b.reviewed_start_seconds < a.reviewed_start_seconds + a.reviewed_duration_seconds
                   and not same_boundary(b.reviewed_start_seconds,
                                         a.reviewed_start_seconds + a.reviewed_duration_seconds)
                   for a, b in zip(ordered, ordered[1:])):
                issues.append("OVERLAPPING_BASS_EVIDENCE")
            for n in matching:
                bass_indices.append(n.source_event_index)
                if (n.review_required or n.trust_class not in _TRUSTED or n.techniques
                        or n.bend_points or n.slide_target_fret is not None or n.link_next
                        or not isfinite(n.import_confidence) or n.import_confidence < 0.8):
                    issues.append("UNQUALIFIED_BASS_EVIDENCE")
                    continue
                if n.midi % 12 not in f.pitch_classes:
                    issues.append("BASS_NON_CHORD_TONE")
                if n.reviewed_start_seconds <= f.start_seconds or same_boundary(n.reviewed_start_seconds, f.start_seconds):
                    onset_pcs.add(n.midi % 12)
            if len(onset_pcs) > 1:
                issues.append("AMBIGUOUS_BASS_ONSET")
        onset = next(iter(onset_pcs)) if len(onset_pcs) == 1 else None
        chord_ids = []
        for other in secondary_findings:
            if not intersects(other.start_seconds, other.end_seconds, f):
                continue
            if other.blocker:
                # A melody is not chord authority, but its presence cannot
                # certify a harmony or be silently treated as agreement.
                issues.append("UNRESOLVED_SECONDARY_HARMONY")
            elif (other.root_pc, other.quality) != (f.root_pc, f.quality):
                issues.append("CONFLICTING_GUITAR_HARMONY")
            elif (not same_boundary(other.start_seconds, f.start_seconds) or
                  not same_boundary(other.end_seconds, f.end_seconds)):
                issues.append("SECONDARY_CHORD_INTERVAL_MISMATCH")
            else:
                chord_ids.append(other.source_id)
        spans.append(CrossTrackSpan(
            harmony=f, bass_event_indices=tuple(bass_indices), bass_onset_pc=onset,
            corroborating_chord_ids=tuple(chord_ids), blockers=tuple(sorted(set(issues))),
        ))
    return CrossTrackHarmony(timeline_id=identity, spans=tuple(spans))


def draft_from_multitrack_harmony(
    primary: ReviewedExportArrangement,
    additional: tuple[ReviewedExportArrangement, ...],
    *,
    instrument: Literal["guitar", "bass"],
    bass_mode: Literal["roots", "root_fifth_octave"] = "roots",
    capo: int | None = None,
) -> AdaptiveDraft:
    result = reconcile_harmony(primary, additional)
    if result.blocker:
        return AdaptiveDraft(timeline_id=result.timeline_id, blocker=result.blocker)
    spans = []
    for span in result.spans:
        f = span.harmony
        if span.blockers:
            return AdaptiveDraft(timeline_id=result.timeline_id, blocker=span.blockers[0])
        if f.root_pc is None or f.quality is None:
            return AdaptiveDraft(timeline_id=result.timeline_id, blocker="UNRESOLVED_PRIMARY_HARMONY")
        spans.append(HarmonySpan(
            start_seconds=f.start_seconds, end_seconds=f.end_seconds,
            root_pc=f.root_pc, quality=f.quality,
            bass_pc=span.bass_onset_pc if span.bass_onset_pc is not None else f.lowest_pc,
            source_id=f"{result.timeline_id}:{f.source_id}",
        ))
    return build_adaptive_draft(tuple(spans), timeline_id=result.timeline_id,
                                instrument=instrument, bass_mode=bass_mode, capo=capo)
def draft_from_project_multitrack(
    project_dir: Path,
    *,
    primary_role: ArrangementRole,
    secondary_roles: tuple[ArrangementRole, ...],
    instrument: Literal["guitar", "bass"],
    bass_mode: Literal["roots", "root_fifth_octave"] = "roots",
    capo: int | None = None,
) -> AdaptiveDraft:
    """Read one atomic snapshot through existing reviewed-source authority."""
    try:
        primary, *additional = reviewed_export_arrangements(project_dir, (primary_role, *secondary_roles))
    except (ValueError, OSError):
        return AdaptiveDraft(timeline_id="", blocker="REVIEWED_SOURCE_UNAVAILABLE")
    return draft_from_multitrack_harmony(primary, tuple(additional), instrument=instrument,
                                         bass_mode=bass_mode, capo=capo)
