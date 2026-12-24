from __future__ import annotations

from hashlib import sha256
from math import floor, isfinite
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from .beats import TempoMap, read_tempo_map
from .eof_beat_phase_alignment import (
    map_symbolic_beat_to_audio_time,
    symbolic_beat_position_from_source_time,
)
from .eof_recording_clock import EOFRecordingClockFixture
from .source_import import ImportedSource


class RecordingPhaseCandidate(BaseModel):
    """Advisory phase evidence; never changes or promotes project timing."""

    model_config = ConfigDict(frozen=True)
    status: Literal["candidate", "blocked"]
    reason: str
    audio_beat_start_index: int | None = None
    max_error_seconds: float | None = None
    tested_phase_count: int = 0
    landmark_count: int = 0
    competing_phase_indices: tuple[int, ...] = ()
    score_sha256: str | None = None
    recording_sha256: str | None = None
    grid_sha256: str | None = None
    fixture_sha256: str | None = None


def resolve_recording_phase(
    source: ImportedSource,
    grid: TempoMap,
    fixture: EOFRecordingClockFixture,
    *,
    recording_sha256: str,
    tolerance_seconds: float = .05,
) -> RecordingPhaseCandidate:
    """Test all complete beat-lattice placements against independent EOF landmarks.

    Requires explicit source beats, three distinct fingerprinted note onsets spanning
    at least four symbolic beats, and a unique phase. No extrapolation, inferred
    landmark anchors or arbitrary seconds shift is permitted. A candidate establishes
    agreement with these supplied observations only, not complete musical acceptance.
    """
    def blocked(reason: str, **kwargs) -> RecordingPhaseCandidate:
        return RecordingPhaseCandidate(status="blocked", reason=reason, **kwargs)

    if not isfinite(tolerance_seconds) or not 0 < tolerance_seconds <= .05:
        return blocked("invalid_tolerance")
    if (fixture.score_sha256 != source.provenance.source_sha256
            or fixture.recording_sha256 != recording_sha256):
        return blocked("stale_score_or_recording_identity")
    track = next((t for t in source.tracks if t.source_track_index == fixture.source_track_index), None)
    if track is None or track.instrument != fixture.instrument.value:
        return blocked("wrong_source_track")
    beats = source.beat_times_seconds
    times = [b.time for b in grid.beats]
    if (len(beats) < 2 or len(times) < len(beats)
            or not all(isfinite(t) for t in [*beats, *times])
            or any(b <= a for a,b in zip(beats,beats[1:]))
            or any(b <= a for a,b in zip(times,times[1:]))):
        return blocked("invalid_or_incomplete_beat_grid")
    if any(not isfinite(n.start_seconds + n.duration_seconds)
           or n.start_seconds < beats[0] or n.start_seconds + n.duration_seconds > beats[-1] + 1e-9
           for t in source.tracks for n in t.notes):
        return blocked("notes_outside_symbolic_coverage")
    landmarks: dict[float, float] = {}
    for obs in fixture.observations:
        if obs.event_index >= len(track.notes):
            return blocked("landmark_outside_source_track")
        note = track.notes[obs.event_index]
        if obs.string_index is None or obs.fret is None:
            return blocked("missing_landmark_position")
        if (note.string_index,note.fret) != (obs.string_index,obs.fret):
            return blocked("stale_landmark_position")
        if obs.score_bar is not None and note.measure is not None and obs.score_bar != note.measure:
            return blocked("stale_landmark_measure")
        when = obs.eof_recording_time_seconds
        if not isfinite(when) or not isfinite(note.start_seconds) or not beats[0] <= note.start_seconds < beats[-1]:
            return blocked("landmark_outside_symbolic_grid")
        position = symbolic_beat_position_from_source_time(beats,note.start_seconds)
        if position in landmarks and abs(landmarks[position]-when) > 1e-6:
            return blocked("conflicting_simultaneous_landmarks")
        landmarks[position] = when
    ordered = sorted(landmarks.items())
    if len(ordered) < 3:
        return blocked("insufficient_distinct_landmarks")
    if ordered[-1][0]-ordered[0][0] < 4:
        return blocked("insufficient_landmark_span")
    if any(b[1] <= a[1] for a,b in zip(ordered,ordered[1:])):
        return blocked("nonmonotonic_recording_landmarks")
    count = len(times)-len(beats)+1
    if count * len(ordered) > 2_000_000:
        return blocked("phase_search_budget_exceeded")
    viable: list[tuple[int,float]] = []
    near: list[int] = []
    for start in range(count):
        errors = []
        usable = True
        for position, observed in ordered:
            left = start+floor(position)
            if grid.beats[left].inferred or grid.beats[left+1].inferred:
                usable = False
            mapped = map_symbolic_beat_to_audio_time(grid,audio_beat_start_index=start,
                symbolic_beat_position=position)
            errors.append(abs(mapped-observed))
        maximum = max(errors)
        if maximum <= 2*tolerance_seconds:
            near.append(start)
        if usable and maximum <= tolerance_seconds:
            viable.append((start,maximum))
    common = dict(tested_phase_count=count, landmark_count=len(ordered),
        competing_phase_indices=tuple(near),score_sha256=fixture.score_sha256,
        recording_sha256=recording_sha256,
        grid_sha256=sha256(grid.model_dump_json().encode()).hexdigest(),
        fixture_sha256=sha256(fixture.model_dump_json().encode()).hexdigest())
    if not viable:
        return blocked("no_phase_matches_all_landmarks", **common)
    if len(viable)!=1 or len(near)!=1:
        return blocked("independent_phase_ambiguous", **common)
    start,error=viable[0]
    return RecordingPhaseCandidate(status="candidate",reason="unique_landmark_supported_phase",
        audio_beat_start_index=start,max_error_seconds=error,**common)


def inspect_project_recording_phase(project_dir: Path, fixture_path: Path) -> RecordingPhaseCandidate:
    """Read current source and authoritative grid under existing project provenance gates."""
    from .hashing import sha256_file
    from .models import ProjectManifest
    from .score_mapping_review import score_mapping_transaction
    from .shared_timeline import alignment_for_role
    from .timing_review import authoritative_tempo_map_path

    project=project_dir.expanduser().resolve()
    try:
        fixture=EOFRecordingClockFixture.model_validate_json(fixture_path.read_bytes())
        with score_mapping_transaction(project):
            alignment=alignment_for_role(project,fixture.instrument)
            source_path=Path(alignment.source_path)
            source_digest=sha256_file(source_path)
            source=ImportedSource.read_json(source_path)
            grid_path=authoritative_tempo_map_path(project)
            grid_digest=sha256_file(grid_path)
            grid=read_tempo_map(grid_path)
            manifest=ProjectManifest.load(project)
            if alignment.track_index!=fixture.source_track_index or alignment.recording_sha256!=manifest.source_sha256:
                return RecordingPhaseCandidate(status="blocked",reason="stale_shared_timeline")
            result=resolve_recording_phase(source,grid,fixture,recording_sha256=manifest.source_sha256)
            if (sha256_file(source_path)!=source_digest or sha256_file(grid_path)!=grid_digest
                    or authoritative_tempo_map_path(project)!=grid_path):
                return RecordingPhaseCandidate(status="blocked",reason="phase_evidence_changed_during_inspection")
            return result
    except (OSError,ValueError):
        return RecordingPhaseCandidate(status="blocked",reason="missing_or_stale_project_phase_evidence")
