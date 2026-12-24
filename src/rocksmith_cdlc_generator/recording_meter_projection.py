from __future__ import annotations

from bisect import bisect_left, bisect_right
from fractions import Fraction
from hashlib import sha256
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


class PulseEvidence(BaseModel):
    """Original index identities; possible rate patterns are diagnostic, not repairs."""

    model_config = ConfigDict(frozen=True)
    matched_written_indices: list[int]
    matched_recording_indices: list[int]
    missing_written_indices: list[int]
    leading_recording_indices: list[int]
    trailing_recording_indices: list[int]
    interior_recording_indices: list[int]
    possible_half_rate_written_indices: list[int]
    possible_double_rate_recording_indices: list[int]
    ambiguous: bool = False


def _spacing_limit(times: list[float], index: int, tolerance: float) -> float:
    gaps = ([times[index] - times[index - 1]] if index else []) + (
        [times[index + 1] - times[index]] if index + 1 < len(times) else []
    )
    return min(tolerance, min(gaps) / 2) if gaps else tolerance


def _runs(indices: list[int], step: int) -> list[int]:
    """At least three consecutive omissions/additions before suggesting a rate pattern."""
    result: list[int] = []
    run: list[int] = []
    for index in indices:
        if run and index != run[-1] + step:
            if len(run) >= 3:
                result.extend(run)
            run = []
        run.append(index)
    if len(run) >= 3:
        result.extend(run)
    return result


def _pulse_evidence(expected: list[float], times: list[float], tolerance: float) -> PulseEvidence:
    pairs: list[tuple[int, int]] = []
    ambiguous = False
    used: set[int] = set()
    for i, when in enumerate(expected):
        center = bisect_left(times, when)
        candidates = []
        for j in range(max(0, center - 1), min(len(times), center + 1)):
            error = abs(when - times[j])
            if (error <= tolerance and error < _spacing_limit(expected, i, float("inf"))
                    and error < _spacing_limit(times, j, float("inf"))):
                candidates.append(j)
        if len(candidates) > 1 or (candidates and candidates[0] in used):
            ambiguous = True
            continue
        if candidates:
            j = candidates[0]
            pairs.append((i, j))
            used.add(j)
    by_written = dict(pairs)
    missing = [i for i in range(len(expected)) if i not in by_written]
    leading: list[int] = []
    trailing: list[int] = []
    interior: list[int] = []
    for j, when in enumerate(times):
        if j in used:
            continue
        if when < expected[0] - tolerance:
            leading.append(j)
        elif when > expected[-1] + tolerance:
            trailing.append(j)
        else:
            interior.append(j)
    half = _runs([i for i in missing if i - 1 in by_written and i + 1 in by_written
                  and by_written[i + 1] == by_written[i - 1] + 1], 2)
    # A double-rate candidate requires one extra pulse near the midpoint of
    # successive matched written intervals, not just a large number of extras.
    midpoint_by_interval: dict[int, int] = {}
    for j in interior:
        i = bisect_right(expected, times[j]) - 1
        if i in by_written and i + 1 in by_written and by_written[i] == j - 1 and by_written[i + 1] == j + 1:
            midpoint = (expected[i] + expected[i + 1]) / 2
            if abs(midpoint - times[j]) <= min(tolerance, (expected[i + 1] - expected[i]) / 8):
                midpoint_by_interval[i] = j
    double = [midpoint_by_interval[i] for i in _runs(sorted(midpoint_by_interval), 1)]
    return PulseEvidence(matched_written_indices=[i for i, _ in pairs],
        matched_recording_indices=[j for _, j in pairs], missing_written_indices=missing,
        leading_recording_indices=leading, trailing_recording_indices=trailing,
        interior_recording_indices=interior, possible_half_rate_written_indices=half,
        possible_double_rate_recording_indices=double, ambiguous=ambiguous)


class PulseRepairCandidate(BaseModel):
    """Reversible proposal only; original indices and evidence digests are retained."""

    model_config = ConfigDict(frozen=True)
    tempo_map: TempoMap
    original_recording_indices: list[int | None]
    inserted_written_indices: list[int]
    excluded_recording_indices: list[int]
    original_grid_sha256: str
    reviewed_timing_sha256: str
    source_sha256: str
    recording_sha256: str


def _reviewed_repair_events(
    recording_grid: TempoMap,
    timing: AlignmentReport | ReviewedArrangementTiming,
    expected: list[float],
    evidence: PulseEvidence,
    tolerance: float,
) -> tuple[list[BeatEvent], list[int | None]] | None:
    # Detector-derived transforms cannot independently justify repairing the detector.
    if not isinstance(timing, ReviewedArrangementTiming) or not timing.human_confirmed:
        return None
    if evidence.ambiguous or evidence.leading_recording_indices or evidence.trailing_recording_indices:
        return None
    missing = evidence.missing_written_indices
    extras = evidence.interior_recording_indices
    if not missing and not extras:
        return None
    if extras != evidence.possible_double_rate_recording_indices:
        return None
    by_written = dict(zip(evidence.matched_written_indices, evidence.matched_recording_indices))
    times = [b.time for b in recording_grid.beats]
    # Match review points by actual projected recording time, not assumed score indices.
    review_by_written = {}
    for point in timing.points:
        if point.review_origin not in {"human_anchor", "bounded_refit"}:
            continue
        i = bisect_left(expected, point.reviewed_time_seconds)
        for j in range(max(0, i - 1), min(len(expected), i + 1)):
            if abs(expected[j] - point.reviewed_time_seconds) <= 1e-7:
                review_by_written[j] = point.review_origin
    anchors = sorted(i for i, origin in review_by_written.items() if origin == "human_anchor"
                     and i in by_written and abs(times[by_written[i]] - expected[i]) <= tolerance)
    def bounded(i: int, j: int) -> bool:
        k = bisect_right(anchors, i) - 1
        return k >= 0 and k + 1 < len(anchors) and j <= anchors[k + 1]
    for i in missing:
        # Only isolated/alternating holes between observed neighbors; no extrapolation.
        if i - 1 not in by_written or i + 1 not in by_written or not bounded(i, i):
            return None
        if review_by_written.get(i) not in {"bounded_refit", "human_anchor"}:
            return None
        if not times[by_written[i - 1]] < expected[i] < times[by_written[i + 1]]:
            return None
    for j in extras:
        i = bisect_right(expected, times[j]) - 1
        if not bounded(i, i + 1) or any(k not in review_by_written for k in (i, i + 1)):
            return None
    events = []
    indices = []
    for i, when in enumerate(expected):
        j = by_written.get(i)
        indices.append(j)
        events.append(recording_grid.beats[j] if j is not None else BeatEvent(
            time=when, measure=1, beat=1, bpm=120, confidence=0, inferred=True))
    if any(b.time <= a.time for a, b in zip(events, events[1:])):
        return None
    return events, indices


class RecordingMeterProjection(BaseModel):
    """Advisory evidence, not a timing promotion or packaging authorization."""

    model_config = ConfigDict(frozen=True)
    status: Literal["candidate", "blocked"]
    reason: str
    tempo_map: TempoMap | None = None
    max_error_seconds: float | None = Field(default=None, ge=0)
    pulse_evidence: PulseEvidence | None = None
    covered_tempo_map: TempoMap | None = None  # advisory score window, never a full recording grid
    repair_candidate: PulseRepairCandidate | None = None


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

    A full candidate requires one observed pulse per written denominator unit.
    Edge-only coverage and possible half/double pulse rates are reported separately;
    they cannot authorize a full recording grid. Pickups and uncovered timing anchors
    remain blockers. No observed pulse is moved or given greater confidence.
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
    written_count = sum(s.numerator for s in signatures)
    if written_count > min(100_000, 2 * len(recording_grid.beats) + 2):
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
    evidence = _pulse_evidence(expected, times, tolerance_seconds)
    all_matched = not evidence.missing_written_indices and not evidence.ambiguous
    edge_only = all_matched and not evidence.interior_recording_indices
    repair = None
    if not edge_only:
        equal_count = len(times) == len(expected)
        repair = _reviewed_repair_events(recording_grid, timing, expected, evidence, tolerance_seconds)
        if repair is None:
            return RecordingMeterProjection(status="blocked",
                reason="recording_pulse_mismatch" if equal_count else "written_recording_pulse_count_mismatch",
                pulse_evidence=evidence,
                max_error_seconds=max(abs(a-b) for a,b in zip(times,expected)) if equal_count else None)
        matched, original_indices = repair
    else:
        matched = [recording_grid.beats[j] for j in evidence.matched_recording_indices]
    times = [event.time for event in matched]
    errors = [abs(a-b) for a,b in zip(times,expected)]
    beats: list[BeatEvent] = []
    for i,(event,(measure,beat,denominator)) in enumerate(zip(matched,labels)):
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
    if repair is not None:
        return RecordingMeterProjection(status="blocked", reason="reviewed_pulse_repair_proposed",
            pulse_evidence=evidence, repair_candidate=PulseRepairCandidate(
                tempo_map=grid, original_recording_indices=original_indices,
                inserted_written_indices=evidence.missing_written_indices,
                excluded_recording_indices=evidence.interior_recording_indices,
                original_grid_sha256=sha256(recording_grid.model_dump_json().encode()).hexdigest(),
                reviewed_timing_sha256=sha256(timing.model_dump_json().encode()).hexdigest(),
                source_sha256=source.provenance.source_sha256, recording_sha256=recording_sha256))
    if evidence.leading_recording_indices or evidence.trailing_recording_indices:
        return RecordingMeterProjection(status="blocked",reason="uncovered_recording_edges",
            covered_tempo_map=grid,max_error_seconds=max(errors),pulse_evidence=evidence)
    return RecordingMeterProjection(status="candidate",reason="complete_written_pulses_agree",
        tempo_map=grid,max_error_seconds=max(errors),pulse_evidence=evidence)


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
