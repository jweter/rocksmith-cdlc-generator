"""Conservative harmonic analysis of the current reviewed export read model.

Chord membership is explicit; unrelated simultaneous melody/bass notes are
not combined into guessed chords. Results are candidate evidence, not authority.
"""
from __future__ import annotations

import hashlib
from math import isfinite
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from .adaptive_arrangement import AdaptiveDraft, HarmonySpan, Quality, build_adaptive_draft
from .reviewed_export_events import ReviewedExportArrangement, reviewed_export_arrangement
from .score_source import ArrangementRole
from .source_import import SourceTrustClass

_TEMPLATES: tuple[tuple[Quality, frozenset[int]], ...] = (
    ("major", frozenset((0, 4, 7))),
    ("minor", frozenset((0, 3, 7))),
    ("power", frozenset((0, 7))),
)
_TRUSTED = {SourceTrustClass.symbolic_verified, SourceTrustClass.user_confirmed}


class HarmonicFinding(BaseModel):
    model_config = ConfigDict(frozen=True)
    start_seconds: float
    end_seconds: float
    source_event_indices: tuple[int, ...]
    source_id: str
    pitch_classes: tuple[int, ...]
    lowest_pc: int
    root_pc: int | None = None
    quality: Quality | None = None
    blocker: str | None = None


class HarmonyAnalysis(BaseModel):
    model_config = ConfigDict(frozen=True)
    timeline_id: str
    recording_sha256: str
    score_sha256: str
    source_output_sha256: str
    findings: tuple[HarmonicFinding, ...] = ()
    blocker: str | None = None
    review_required: Literal[True] = True


def analyze_reviewed_harmony(arrangement: ReviewedExportArrangement) -> HarmonyAnalysis:
    """Analyze exact coextensive, explicitly reviewed chord groups.

    The digest binds the actual projected notes, membership, source and
    recording identity. It is a projection revision, not a new timing solve.
    Silence is represented by gaps; every non-chord note stays unresolved.
    """
    identity = hashlib.sha256(arrangement.model_dump_json().encode("utf-8")).hexdigest()
    meta = dict(timeline_id=identity, recording_sha256=arrangement.recording_sha256,
                score_sha256=arrangement.score_sha256,
                source_output_sha256=arrangement.source_output_sha256)

    def blocked(reason: str) -> HarmonyAnalysis:
        return HarmonyAnalysis(**meta, blocker=reason)

    notes = {n.source_event_index: n for n in arrangement.notes}
    if len(notes) != len(arrangement.notes):
        return blocked("DUPLICATE_SOURCE_EVENT")
    if any(not isfinite(n.reviewed_start_seconds) or
           not isfinite(n.reviewed_duration_seconds) or
           not isfinite(n.reviewed_start_seconds + n.reviewed_duration_seconds) or
           n.reviewed_start_seconds < 0 or
           n.reviewed_start_seconds + n.reviewed_duration_seconds <= n.reviewed_start_seconds
           for n in notes.values()):
        return blocked("INVALID_REVIEWED_CLOCK")
    if arrangement.role is ArrangementRole.bass:
        return blocked("BASS_NOT_HARMONY_AUTHORITY")
    if not notes:
        return blocked("NO_HARMONIC_EVIDENCE")
    groups = [tuple(g.source_event_indices) for g in arrangement.chord_groups]
    used = set()
    for group in groups:
        if len(group) < 2 or len(set(group)) != len(group) or any(
            i not in notes or i in used for i in group
        ):
            return blocked("INVALID_CHORD_MEMBERSHIP")
        used.update(group)
    groups.extend((i,) for i in notes if i not in used)
    findings = []
    for group in groups:
        members = [notes[i] for i in group]
        start = min(n.reviewed_start_seconds for n in members)
        end = max(n.reviewed_start_seconds + n.reviewed_duration_seconds for n in members)
        pcs = frozenset(n.midi % 12 for n in members)
        low = min(n.midi for n in members) % 12
        reason = None
        matches: list[tuple[int, Quality]] = []
        if len(group) == 1:
            reason = "MELODY_OR_SINGLE_NOTE"
        elif any(n.review_required or n.trust_class not in _TRUSTED for n in members):
            reason = "UNVERIFIED_CHORD_MEMBER"
        elif any(n.techniques or n.bend_points or n.slide_target_fret is not None
                 or n.link_next for n in members):
            reason = "NONSTATIC_PITCH_OR_ARTICULATION"
        elif any(n.reviewed_start_seconds != start or
                 n.reviewed_start_seconds + n.reviewed_duration_seconds != end
                 for n in members):
            reason = "NONCOEXTENSIVE_CHORD"
        else:
            matches = [(root, quality) for root in range(12)
                       for quality, intervals in _TEMPLATES
                       if frozenset((root + offset) % 12 for offset in intervals) == pcs]
            if len(matches) != 1:
                reason = "UNSUPPORTED_OR_AMBIGUOUS_HARMONY"
        root, quality = matches[0] if len(matches) == 1 else (None, None)
        findings.append(HarmonicFinding(
            start_seconds=start, end_seconds=end, source_event_indices=group,
            source_id=f"{identity}:" + ",".join(map(str, group)),
            pitch_classes=tuple(sorted(pcs)), lowest_pc=low, root_pc=root,
            quality=quality, blocker=reason,
        ))
    findings.sort(key=lambda f: (f.start_seconds, f.source_event_indices))
    # Never turn intersecting evidence into an invented monophonic progression.
    overlap = any(b.start_seconds < a.end_seconds for a, b in zip(findings, findings[1:]))
    return HarmonyAnalysis(**meta, findings=tuple(findings),
                           blocker="OVERLAPPING_HARMONIC_EVIDENCE" if overlap else None)


def draft_from_reviewed_harmony(
    arrangement: ReviewedExportArrangement,
    *,
    instrument: Literal["guitar", "bass"],
    bass_mode: Literal["roots", "root_fifth_octave"] = "roots",
    capo: int | None = None,
) -> AdaptiveDraft:
    """Only fully resolved root-position spans can enter AR-01.

    Inversions remain explicit evidence, not silently discarded. Reanalyze
    the supplied projection every time; no stale cached span is accepted.
    """
    analysis = analyze_reviewed_harmony(arrangement)
    if analysis.blocker:
        return AdaptiveDraft(timeline_id=analysis.timeline_id, blocker=analysis.blocker)
    spans = []
    for f in analysis.findings:
        if f.blocker or f.root_pc is None or f.quality is None:
            return AdaptiveDraft(timeline_id=analysis.timeline_id,
                                 blocker="UNRESOLVED_HARMONIC_EVIDENCE")
        if f.lowest_pc != f.root_pc:
            return AdaptiveDraft(timeline_id=analysis.timeline_id,
                                 blocker="INVERSION_NOT_SUPPORTED_BY_DRAFT")
        spans.append(HarmonySpan(start_seconds=f.start_seconds, end_seconds=f.end_seconds,
                                 root_pc=f.root_pc, quality=f.quality, source_id=f.source_id))
    return build_adaptive_draft(tuple(spans), timeline_id=analysis.timeline_id,
                                instrument=instrument, bass_mode=bass_mode, capo=capo)


def draft_from_project_harmony(
    project_dir: Path,
    *,
    source_role: ArrangementRole,
    instrument: Literal["guitar", "bass"],
    bass_mode: Literal["roots", "root_fifth_octave"] = "roots",
    capo: int | None = None,
) -> AdaptiveDraft:
    """Resolve current reviewed source/timing using the existing locked loader."""
    try:
        arrangement = reviewed_export_arrangement(project_dir, source_role)
    except (ValueError, OSError):
        return AdaptiveDraft(timeline_id="", blocker="REVIEWED_SOURCE_UNAVAILABLE")
    return draft_from_reviewed_harmony(arrangement, instrument=instrument,
                                      bass_mode=bass_mode, capo=capo)
