from __future__ import annotations

from bisect import bisect_right
from fractions import Fraction
from math import isfinite
from pathlib import Path
from collections.abc import Callable
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .alignment import AlignmentReport, map_source_time
from .beats import BeatEvent, MeterChange, TempoMap, read_tempo_map
from .reviewed_arrangement_timing import ReviewedArrangementTiming
from .reviewed_timing_transform import map_reviewed_source_time
from .source_import import ImportedSource


class RecordingMeterProjection(BaseModel):
    """Advisory evidence, not a timing promotion or packaging authorization."""

    model_config = ConfigDict(frozen=True)
    status: Literal["candidate", "blocked"]
    reason: str
    tempo_map: TempoMap | None = None
    max_error_seconds: float | None = Field(default=None, ge=0)


def _blocked(reason: str) -> RecordingMeterProjection:
    return RecordingMeterProjection(status="blocked", reason=reason)


def project_recording_meter(
    source: ImportedSource,
    recording_grid: TempoMap,
    timing: AlignmentReport | ReviewedArrangementTiming,
    *,
    recording_sha256: str,
    tolerance_seconds: float = .05,
) -> RecordingMeterProjection:
    """Label existing recording pulses only if a complete written bar grid agrees.

    This bounded candidate supports one pulse per written denominator unit. It never
    inserts, removes, moves or increases confidence of recording beats. Pickups,
    incomplete/missing measures, pre-roll, alternate pulse rates and uncovered
    timing edges require separate reconciliation rather than a guessed meter.
    """
    if not isfinite(tolerance_seconds) or not 0 < tolerance_seconds <= .05:
        return _blocked("invalid_tolerance")
    transform: Callable[[float], float]
    if isinstance(timing, AlignmentReport):
        if timing.phase_ambiguous:
            return _blocked("ambiguous_recording_phase")
        source_hash = timing.source_sha256
        track_index = timing.track_index
        anchors = timing.anchors
        bounds = [a.source_time_seconds for a in anchors]
        mapped_times = [a.audio_time_seconds for a in anchors]
        transform = lambda seconds: map_source_time(timing, seconds)
    else:
        source_hash = timing.score_sha256
        track_index = timing.source_track_index
        bounds = [p.source_time_seconds for p in timing.points]
        mapped_times = [p.reviewed_time_seconds for p in timing.points]
        transform = lambda seconds: map_reviewed_source_time(timing, seconds)
    if (source.provenance.source_sha256 != source_hash
            or timing.recording_sha256 != recording_sha256
            or not any(t.source_track_index == track_index for t in source.tracks)):
        return _blocked("stale_score_or_recording_identity")
    if (len(bounds) < 2 or not all(isfinite(t) for t in bounds + mapped_times)
            or any(b <= a for a, b in zip(bounds, bounds[1:]))
            or any(b <= a for a, b in zip(mapped_times, mapped_times[1:]))):
        return _blocked("invalid_timing_anchors")
    if (source.provenance.importer == "rocksmith-cdlc-generator/musicxml"
            and source.provenance.importer_version != "3"):
        return _blocked("musicxml_reimport_required")
    if any(b.inferred for b in recording_grid.beats):
        return _blocked("inferred_recording_pulses")
    signatures = source.time_signatures
    tempos = source.tempo_events
    resolution = source.ticks_per_beat
    if (not resolution or not signatures or signatures[0].tick != 0
            or not tempos or tempos[0].tick != 0):
        return _blocked("missing_written_clock")
    if (any(b.tick <= a.tick for a, b in zip(tempos, tempos[1:]))
            or any(not isfinite(t.bpm) or not isfinite(t.time_seconds) for t in tempos)
            or abs(tempos[0].time_seconds) > .001):
        return _blocked("invalid_written_tempo")
    # Integrate quarter-note BPM in tick space, not in a guessed denominator.
    tempo_ticks = [t.tick for t in tempos]
    tempo_seconds = [0.0]
    for a, b in zip(tempos, tempos[1:]):
        seconds = tempo_seconds[-1] + (b.tick-a.tick) / resolution * 60 / a.bpm
        if abs(seconds - b.time_seconds) > .001:
            return _blocked("inconsistent_written_tempo_time")
        tempo_seconds.append(seconds)

    def seconds_at(tick: Fraction) -> float:
        i = bisect_right(tempo_ticks, tick) - 1
        return tempo_seconds[i] + float(tick-tempo_ticks[i]) / resolution * 60 / tempos[i].bpm

    # Importers with explicit per-bar signatures can prove the number of pulses.
    # Reject sparse signature lists and pickups rather than guessing bar identities.
    if sum(s.numerator for s in signatures) != len(recording_grid.beats):
        return _blocked("written_recording_pulse_count_mismatch")
    labels: list[tuple[int, int, int]] = []
    expected: list[float] = []
    changes: list[MeterChange] = []
    previous_meter = (signatures[0].numerator, signatures[0].denominator)
    end_tick = Fraction(0)
    for measure, signature in enumerate(signatures, 1):
        numerator, denominator = signature.numerator, signature.denominator
        if denominator & (denominator - 1):
            return _blocked("unsupported_written_denominator")
        if (signature.tick != end_tick or not isfinite(signature.time_seconds)
                or abs(seconds_at(end_tick)-signature.time_seconds) > .001):
            return _blocked("incomplete_or_inconsistent_written_measure")
        if (numerator, denominator) != previous_meter:
            changes.append(MeterChange(measure=measure,numerator=numerator,denominator=denominator))
        previous_meter = (numerator, denominator)
        unit = Fraction(4*resolution, denominator)
        for beat in range(1, numerator+1):
            source_time = seconds_at(end_tick + (beat-1)*unit)
            if source_time < bounds[0]-1e-9 or source_time > bounds[-1]+1e-9:
                return _blocked("written_pulse_outside_timing_coverage")
            expected.append(transform(source_time))
            labels.append((measure,beat,denominator))
        end_tick += numerator*unit
    if any(n.start_seconds+n.duration_seconds > seconds_at(end_tick)+.001
           for track in source.tracks for n in track.notes):
        return _blocked("notes_beyond_written_measure_coverage")
    times = [b.time for b in recording_grid.beats]
    if (len(times) < 2 or not all(isfinite(t) for t in times+expected)
            or any(b <= a for a,b in zip(times,times[1:]))
            or any(b <= a for a,b in zip(expected,expected[1:]))):
        return _blocked("invalid_projected_pulses")
    errors = [abs(a-b) for a,b in zip(times,expected)]
    # A dense pulse grid must never allow matching to an adjacent pulse.
    for i,error in enumerate(errors):
        neighbors = ([times[i]-times[i-1]] if i else []) + ([times[i+1]-times[i]] if i+1<len(times) else [])
        if error > tolerance_seconds or error >= min(neighbors)/2:
            return RecordingMeterProjection(status="blocked",reason="recording_pulse_mismatch",max_error_seconds=max(errors))
    beats: list[BeatEvent] = []
    for i,(event,(measure,beat,denominator)) in enumerate(zip(recording_grid.beats,labels)):
        if i+1 < len(times):
            bpm = 60 / (times[i+1]-times[i]) * 4/denominator
        else:
            # Last pulse has no outgoing recording interval. Preserve the previous
            # tempo only within the same written bar; otherwise leave it unresolved.
            if labels[i-1][0] != measure:
                return _blocked("terminal_tempo_unobserved")
            bpm = beats[-1].bpm
        if not isfinite(bpm) or bpm <= 0:
            return _blocked("invalid_recording_tempo")
        beats.append(event.model_copy(update={"measure":measure,"beat":beat,
            "is_downbeat":beat==1,"bpm":bpm}))
    grid = TempoMap(engine=recording_grid.engine+"+written-meter-candidate",
        engine_version=recording_grid.engine_version,sample_rate_hz=recording_grid.sample_rate_hz,
        time_signature_numerator=signatures[0].numerator,
        time_signature_denominator=signatures[0].denominator,beats=beats,meter_changes=changes)
    return RecordingMeterProjection(status="candidate",reason="complete_written_pulses_agree",
        tempo_map=grid,max_error_seconds=max(errors))


def build_project_recording_meter_candidate(project_dir: Path) -> RecordingMeterProjection:
    """Read current project authority under the score lock; do not write or promote."""
    from .hashing import sha256_file
    from .models import ProjectManifest
    from .reviewed_arrangement_timing import _reviewed_arrangement_timing_locked
    from .reviewed_score_timing_authority import REVIEWED_SCORE_TIMING_PATH
    from .score_mapping_review import score_mapping_transaction
    from .shared_timeline import _safe_project_file, alignment_for_role, load_current_shared_timeline
    from .timing_review import authoritative_tempo_map_path

    project = project_dir.expanduser().resolve()
    try:
        with score_mapping_transaction(project):
            shared = load_current_shared_timeline(project)
            output = _safe_project_file(project,shared.authority_output_json)
            if sha256_file(output) != shared.authority_output_sha256:
                return _blocked("stale_authority_source")
            source = ImportedSource.read_json(output)
            if (project / REVIEWED_SCORE_TIMING_PATH).is_file():
                timing = _reviewed_arrangement_timing_locked(project,shared.authority_role)
                if timing.source_output_sha256 != shared.authority_output_sha256:
                    return _blocked("reviewed_authority_source_mismatch")
            else:
                timing = alignment_for_role(project,shared.authority_role)
            manifest = ProjectManifest.load(project)
            grid_path = authoritative_tempo_map_path(project)
            grid_digest = sha256_file(grid_path)
            grid = read_tempo_map(grid_path)
            result = project_recording_meter(source,grid,timing,recording_sha256=manifest.source_sha256)
            if sha256_file(grid_path) != grid_digest or authoritative_tempo_map_path(project) != grid_path:
                return _blocked("recording_grid_changed_during_projection")
            return result
    except (OSError,ValueError):
        return _blocked("missing_or_stale_project_timing_authority")
