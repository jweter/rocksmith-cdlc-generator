from __future__ import annotations

from bisect import bisect_right
from math import sqrt
from pathlib import Path
from statistics import median
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from .beats import TempoMap, read_tempo_map
from .models import ProjectManifest
from .source_import import ImportedSource


# v6 invalidates the v5 alignment/refinement authority. Product Reality proved that the
# representative Guitar Pro project remained late after v5 actually executed, so GP inputs
# now use an EOF-derived first-synchronization-point pass instead of periodic global-shift
# and leading-rest-distance ranking heuristics.
CURRENT_ALIGNMENT_METHOD = "beat-grid-piecewise-linear-v8"  # v8: start beat no longer chosen by tracker jitter


class AlignmentAnchor(BaseModel):
    source_time_seconds: float = Field(ge=0)
    audio_time_seconds: float = Field(ge=0)
    source_beat_index: int = Field(ge=0)
    audio_beat_index: int = Field(ge=0)
    confidence: float = Field(ge=0, le=1)


class AlignmentRegion(BaseModel):
    source_start_seconds: float = Field(ge=0)
    source_end_seconds: float = Field(ge=0)
    audio_start_seconds: float = Field(ge=0)
    audio_end_seconds: float = Field(ge=0)
    rms_residual_seconds: float = Field(ge=0)
    max_abs_residual_seconds: float = Field(ge=0)
    confidence: float = Field(ge=0, le=1)


class AlignmentReport(BaseModel):
    schema_version: int = 1
    method: Literal["beat-grid-piecewise-linear-v8"] = CURRENT_ALIGNMENT_METHOD
    source_path: str
    source_sha256: str
    recording_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    track_index: int = Field(ge=0)
    audio_beat_start_index: int = Field(ge=0)
    global_offset_seconds: float
    anchor_stride_beats: int = Field(gt=0)
    matched_beats: int = Field(gt=1)
    rms_residual_seconds: float = Field(ge=0)
    median_abs_residual_seconds: float = Field(ge=0)
    max_abs_residual_seconds: float = Field(ge=0)
    confidence: float = Field(ge=0, le=1)
    anchors: list[AlignmentAnchor]
    regions: list[AlignmentRegion]
    warnings: list[str] = Field(default_factory=list)
    # Tempo interval agreement cannot determine absolute beat-index phase in
    # repeated riffs. v7 invalidates legacy v6 timing evidence so a prior
    # unqualified 'best' phase cannot be silently reloaded as current.
    phase_ambiguous: bool = False
    equivalent_phase_candidates: int = Field(default=1, ge=1)

    @model_validator(mode="after")
    def anchors_are_monotonic(self) -> "AlignmentReport":
        source = [a.source_time_seconds for a in self.anchors]
        audio = [a.audio_time_seconds for a in self.anchors]
        if any(b <= a for a, b in zip(source, source[1:])):
            raise ValueError("alignment source anchors must be strictly increasing")
        if any(b <= a for a, b in zip(audio, audio[1:])):
            raise ValueError("alignment audio anchors must be strictly increasing")
        if self.phase_ambiguous != (self.equivalent_phase_candidates > 1):
            raise ValueError("phase ambiguity flag must match equivalent beat-index alternatives")
        if self.phase_ambiguous and (
            self.confidence > .59 + 1e-9
            or any(region.confidence > .59 + 1e-9 for region in self.regions)
        ):
            raise ValueError("ambiguous phase cannot contain high-confidence note timing authority")
        return self

    def write_json(self, path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.model_dump_json(indent=2), encoding="utf-8")
        return path


PHASE_EQUIVALENCE_BAND = 0.015  # window scores closer than this cannot tell two start beats apart


def _source_end(source: ImportedSource, track_index: int) -> float:
    track = next((t for t in source.tracks if t.source_track_index == track_index), None)
    if track is None:
        raise ValueError(f"source track index {track_index} not found")
    if not track.notes:
        raise ValueError("selected source track has no notes")
    return max(n.start_seconds + n.duration_seconds for n in track.notes)


def _source_beats(source: ImportedSource, track_index: int) -> list[float]:
    if len(source.beat_times_seconds) >= 2:
        return list(source.beat_times_seconds)

    end = _source_end(source, track_index)
    tempos = sorted(source.tempo_events, key=lambda e: e.time_seconds)
    if not tempos:
        raise ValueError("imported source has no tempo events or explicit beat grid; alignment needs symbolic timing")
    if tempos[0].time_seconds > 1e-6:
        raise ValueError("first source tempo event must begin at time 0 for automatic beat alignment")

    beats: list[float] = []
    for index, event in enumerate(tempos):
        segment_end = tempos[index + 1].time_seconds if index + 1 < len(tempos) else end + 1e-9
        step = 60.0 / event.bpm
        time = event.time_seconds
        if beats and abs(time - beats[-1]) < 1e-6:
            time += step
        while time < segment_end - 1e-9 and time <= end + 1e-9:
            if not beats or time > beats[-1] + 1e-6:
                beats.append(time)
            time += step
    if len(beats) < 2:
        raise ValueError("symbolic source does not contain enough beat span to align")
    return beats


def _window_score(source_beats: list[float], audio_times: list[float], start: int) -> float:
    pairs = min(16, len(source_beats) - 1, len(audio_times) - start - 1)
    if pairs < 4:
        return float("inf")
    relative_errors: list[float] = []
    for i in range(pairs):
        source_interval = source_beats[i + 1] - source_beats[i]
        audio_interval = audio_times[start + i + 1] - audio_times[start + i]
        relative_errors.append((audio_interval - source_interval) / source_interval)
    return sqrt(sum(error * error for error in relative_errors) / len(relative_errors))


def _max_phase_start(source_count: int, audio_count: int) -> int:
    return min(32, audio_count - min(17, source_count, audio_count))


def _choose_audio_start(source_beats: list[float], tempo_map: TempoMap) -> tuple[int, list[str], int]:
    audio_times = [beat.time for beat in tempo_map.beats]
    # A short matching tail must not outrank an onset scored on more intervals.
    max_start = _max_phase_start(len(source_beats), len(audio_times))
    scores = [(start, _window_score(source_beats, audio_times, start)) for start in range(max_start + 1)]
    scores = [item for item in scores if item[1] != float("inf")]
    if not scores:
        raise ValueError("audio tempo map does not contain enough beats for alignment")

    # Window scores that differ by less than the equivalence band are the same evidence:
    # taking the lowest lets beat-tracker jitter, not the music, choose the first
    # recording beat (a 32-beat shift once put every instrument 13.9 s late). Among the
    # equivalent starts take the one that lets the most of the score fit inside the
    # recording, then the earliest, so the choice is deterministic and is still flagged
    # ambiguous below.
    best_score = min(score for _, score in scores)
    tied = [(start, score) for start, score in scores if score <= best_score + PHASE_EQUIVALENCE_BAND]
    tied.sort(key=lambda item: (-min(len(source_beats), len(audio_times) - item[0]), item[0]))
    best_start, best_score = tied[0]

    warnings: list[str] = []
    equivalent = len(tied)
    if len(scores) == 1:
        warnings.append(
            "SINGLE_PHASE_CANDIDATE: only one full comparison window fits; "
            "the recording start is unverified. Check the first playable beat."
        )
    if equivalent > 1:
        warnings.append(
            "REPEATED_PHASE_AMBIGUITY: automatic audio start-beat selection is "
            "weakly distinguished; tempo intervals alone cannot prove the "
            "first playable recording beat. Source-aware timing evidence is required."
            f" Selected beat index {best_start} at {audio_times[best_start]:.3f} s"
            f" among {equivalent} equivalent starts;"
            f" latest candidate is {max(audio_times[i] for i, _ in tied) - audio_times[best_start]:.3f} s later."
        )
    if best_score > 0.20:
        warnings.append("Symbolic and audio beat intervals differ substantially; alignment confidence is reduced.")
    return best_start, warnings, max(1, equivalent)


def _interpolate(anchors: list[AlignmentAnchor], source_time: float) -> float:
    if source_time <= anchors[0].source_time_seconds:
        first, second = anchors[0], anchors[1]
    elif source_time >= anchors[-1].source_time_seconds:
        first, second = anchors[-2], anchors[-1]
    else:
        right = bisect_right(anchors, source_time, key=lambda a: a.source_time_seconds)
        first, second = anchors[right - 1], anchors[right]
    span = second.source_time_seconds - first.source_time_seconds
    ratio = (source_time - first.source_time_seconds) / span
    return first.audio_time_seconds + ratio * (second.audio_time_seconds - first.audio_time_seconds)


def map_source_time(report: AlignmentReport, source_time_seconds: float) -> float:
    return _interpolate(report.anchors, source_time_seconds)


def align_source_to_tempo_map(
    source: ImportedSource,
    tempo_map: TempoMap,
    *,
    source_path: Path,
    track_index: int | None = None,
    audio_beat_index: int | None = None,
    anchor_stride_beats: int = 8,
) -> AlignmentReport:
    if anchor_stride_beats < 2:
        raise ValueError("anchor stride must be at least 2 beats")
    if not source.tracks:
        raise ValueError("imported source has no tracks")
    selected_track = source.tracks[0].source_track_index if track_index is None else track_index
    source_beats = _source_beats(source, selected_track)
    if len(tempo_map.beats) < 4:
        raise ValueError("audio tempo map needs at least four beats")

    warnings: list[str] = []
    phase_candidates = 1
    if audio_beat_index is None:
        audio_start, auto_warnings, phase_candidates = _choose_audio_start(source_beats, tempo_map)
        warnings.extend(auto_warnings)
    else:
        audio_start = audio_beat_index
        if audio_start < 0 or audio_start >= len(tempo_map.beats) - 1:
            raise ValueError("audio beat index is outside the tempo map")

    matched = min(len(source_beats), len(tempo_map.beats) - audio_start)
    if matched < 4:
        raise ValueError("fewer than four beats overlap between symbolic source and audio")
    source_beats = source_beats[:matched]
    audio_beats = tempo_map.beats[audio_start : audio_start + matched]

    anchor_indices = list(range(0, matched, anchor_stride_beats))
    if anchor_indices[-1] != matched - 1:
        anchor_indices.append(matched - 1)
    anchors = [
        AlignmentAnchor(
            source_time_seconds=source_beats[i],
            audio_time_seconds=audio_beats[i].time,
            source_beat_index=i,
            audio_beat_index=audio_start + i,
            confidence=audio_beats[i].confidence,
        )
        for i in anchor_indices
    ]

    residuals = [audio_beats[i].time - _interpolate(anchors, source_beats[i]) for i in range(matched)]
    abs_residuals = [abs(value) for value in residuals]
    rms = sqrt(sum(value * value for value in residuals) / len(residuals))
    med = median(abs_residuals)
    maximum = max(abs_residuals)
    mean_beat_conf = sum(beat.confidence for beat in audio_beats) / matched
    residual_factor = max(0.0, 1.0 - med / 0.12)
    confidence = max(0.0, min(1.0, mean_beat_conf * residual_factor))
    # A perfect click grid is insufficient evidence of absolute phrase phase.
    # Cap below the 0.70 per-note verification gate while multiple phases
    # remain viable; explicit owner or independently supported phase
    # refinement is required before timing becomes verification authority.
    phase_ambiguous = phase_candidates > 1
    # A forced start has no competitor, but also no independent phase evidence.
    phase_unverified = phase_ambiguous or (
        audio_beat_index is None and _max_phase_start(len(source_beats), len(tempo_map.beats)) == 0
    )
    if phase_unverified:
        confidence = min(confidence, 0.59)

    regions: list[AlignmentRegion] = []
    for left, right in zip(anchor_indices, anchor_indices[1:]):
        region_residuals = residuals[left : right + 1]
        region_abs = [abs(value) for value in region_residuals]
        region_rms = sqrt(sum(value * value for value in region_residuals) / len(region_residuals))
        region_mean_conf = sum(beat.confidence for beat in audio_beats[left : right + 1]) / len(region_residuals)
        region_factor = max(0.0, 1.0 - median(region_abs) / 0.12)
        regions.append(
            AlignmentRegion(
                source_start_seconds=source_beats[left],
                source_end_seconds=source_beats[right],
                audio_start_seconds=audio_beats[left].time,
                audio_end_seconds=audio_beats[right].time,
                rms_residual_seconds=region_rms,
                max_abs_residual_seconds=max(region_abs),
                confidence=(
                    min(0.59, max(0.0, min(1.0, region_mean_conf * region_factor)))
                    if phase_unverified
                    else max(0.0, min(1.0, region_mean_conf * region_factor))
                ),
            )
        )

    if med > 0.08:
        warnings.append("Median beat-grid alignment residual exceeds 80 ms; review before reconciliation.")
    if confidence < 0.60:
        warnings.append("Overall alignment confidence is below 0.60; do not auto-verify symbolic notes.")
    # EOF's own tempo-map validation (src/beat.c eof_detect_tempo_map_corruption) flags
    # corruption per beat, not only in aggregate, because a single bad segment can hide
    # inside an otherwise-good chart. The rms/median/max fields above are corpus-wide and
    # can bury one bad region under many good ones (median is robust to a minority of
    # outliers by construction); check each region against the same thresholds used above.
    for region in regions:
        if region.rms_residual_seconds > 0.08 or region.confidence < 0.60:
            warnings.append(
                "Beat-grid alignment is locally inconsistent between source "
                f"{region.source_start_seconds:.3f}s and {region.source_end_seconds:.3f}s "
                f"(region RMS residual {region.rms_residual_seconds:.3f}s, confidence "
                f"{region.confidence:.2f}); this can be masked by a low overall median residual "
                "-- review this segment before reconciliation."
            )

    return AlignmentReport(
        source_path=str(source_path.resolve()),
        source_sha256=source.provenance.source_sha256,
        track_index=selected_track,
        audio_beat_start_index=audio_start,
        global_offset_seconds=audio_beats[0].time - source_beats[0],
        anchor_stride_beats=anchor_stride_beats,
        matched_beats=matched,
        rms_residual_seconds=rms,
        median_abs_residual_seconds=med,
        max_abs_residual_seconds=maximum,
        confidence=confidence,
        anchors=anchors,
        regions=regions,
        warnings=warnings,
        phase_ambiguous=phase_ambiguous,
        equivalent_phase_candidates=phase_candidates,
    )


def align_project_source(
    project_dir: Path,
    source_path: Path,
    *,
    track_index: int | None = None,
    audio_beat_index: int | None = None,
    anchor_stride_beats: int = 8,
) -> Path:
    project_dir = project_dir.resolve()
    source_path = source_path.resolve()
    source = ImportedSource.read_json(source_path)
    tempo_path = project_dir / "analysis" / "tempo_map.json"
    if not tempo_path.is_file():
        raise FileNotFoundError("analysis/tempo_map.json not found; run `cdlc tempo` first")
    report = align_source_to_tempo_map(
        source,
        read_tempo_map(tempo_path),
        source_path=source_path,
        track_index=track_index,
        audio_beat_index=audio_beat_index,
        anchor_stride_beats=anchor_stride_beats,
    )
    manifest = ProjectManifest.load(project_dir)
    report = report.model_copy(update={"recording_sha256": manifest.source_sha256})
    alignment_path = report.write_json(project_dir / "analysis" / "alignment.json")

    transcription_path = project_dir / "analysis" / "bass_raw.json"
    if transcription_path.is_file():
        if source.provenance.source_type.strip().lower() == "guitarpro":
            # Product Reality #431/#455: the recording beat/click grid is already correct.
            # Solve only which authoritative audio beat corresponds to symbolic GP beat zero,
            # then rebuild the shared transform from that beat phase. Do not apply a
            # free-floating seconds shift or re-run the retired periodic timing heuristics.
            from .eof_beat_phase_project_alignment import refine_project_alignment_from_beat_phase

            (project_dir / "analysis" / "alignment_onset_refinement.json").unlink(missing_ok=True)
            (project_dir / "analysis" / "alignment_leading_rest_refinement.json").unlink(missing_ok=True)
            refine_project_alignment_from_beat_phase(project_dir, source_path)
        else:
            # Non-Guitar-Pro symbolic sources retain the existing evidence-driven passes
            # until their mature-reference timing semantics are audited separately.
            from .alignment_leading_rest_refinement import refine_project_alignment_from_leading_rest
            from .alignment_onset_refinement import refine_project_alignment_from_bass_onsets

            refine_project_alignment_from_bass_onsets(project_dir, source_path)
            refine_project_alignment_from_leading_rest(project_dir, source_path)

    return alignment_path
