"""Bind adaptive beat generation to the current promoted score timing map."""
from __future__ import annotations

import hashlib
from math import isclose, isfinite
from pathlib import Path

from .reviewed_export_events import ReviewedExportArrangement, _reviewed_export_arrangement_locked
from .reviewed_score_timing_authority import (
    ReviewedScoreTimingAuthority, _load_current_reviewed_score_timing_locked,
)
from .reviewed_arrangement_timing import ReviewedArrangementTiming
from .reviewed_timing_transform import map_reviewed_source_interval
from .score_mapping_review import score_mapping_transaction
from .score_source import ArrangementRole


def verify_projection_clock(
    source: ReviewedExportArrangement, authority: ReviewedScoreTimingAuthority,
) -> str:
    """Verify projection against promoted mapping, not independent audio evidence."""
    # Revalidate mutable nested lists at the snapshot boundary.
    authority = ReviewedScoreTimingAuthority.model_validate_json(authority.model_dump_json())
    source = ReviewedExportArrangement.model_validate_json(source.model_dump_json())
    grid = authority.timing_map
    if (source.recording_sha256,source.score_sha256) != (grid.recording_sha256,grid.score_sha256):
        raise ValueError("reviewed projection source identity mismatch")
    if not source.notes or len(grid.points)<2:
        raise ValueError("empty reviewed projection or beat grid")
    if any(not isfinite(t) for p in grid.points
           for t in (p.source_time_seconds,p.reviewed_time_seconds,p.candidate_time_seconds)):
        raise ValueError("non-finite promoted grid")
    timing = ReviewedArrangementTiming(
        role=source.role,source_track_index=source.source_track_index,
        source_output_json=source.source_output_json,source_output_sha256=source.source_output_sha256,
        recording_sha256=grid.recording_sha256,score_sha256=grid.score_sha256,points=grid.points,
    )
    for n in source.notes:
        start,duration=map_reviewed_source_interval(timing,n.source_start_seconds,n.source_duration_seconds)
        if not all(isfinite(t) for t in (start,duration,n.reviewed_start_seconds,n.reviewed_duration_seconds)):
            raise ValueError("non-finite reviewed projection")
        if not (isclose(start,n.reviewed_start_seconds,rel_tol=0.0,abs_tol=1e-9)
                and isclose(start+duration,n.reviewed_start_seconds+n.reviewed_duration_seconds,
                            rel_tol=0.0,abs_tol=1e-9)):
            raise ValueError("reviewed projection does not match promoted clock")
    # Include all promoted points (including review origins) and the entire
    # arrangement; a different refit invalidates even identical local notes.
    payload=authority.model_dump_json()+"\n"+source.model_dump_json()
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def load_reviewed_grid_snapshot(
    project_dir: Path, role: ArrangementRole,
) -> tuple[ReviewedExportArrangement,ReviewedScoreTimingAuthority]:
    """Read the current validated grid and note projection under one lock."""
    project=project_dir.expanduser().resolve()
    with score_mapping_transaction(project):
        authority=_load_current_reviewed_score_timing_locked(project)
        source=_reviewed_export_arrangement_locked(project,role)
        verify_projection_clock(source,authority)
        return source,authority
