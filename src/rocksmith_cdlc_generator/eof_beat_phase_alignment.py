from __future__ import annotations

from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from math import ceil, floor
from typing import Sequence

from .beats import TempoMap


@dataclass(frozen=True)
class BeatPhaseCandidate:
    """One candidate mapping from symbolic beat zero to the audio beat lattice."""

    audio_beat_start_index: int
    matched_onsets: int
    total_onsets: int
    mean_abs_error_seconds: float

    @property
    def match_fraction(self) -> float:
        if self.total_onsets <= 0:
            return 0.0
        return self.matched_onsets / self.total_onsets


@dataclass(frozen=True)
class BeatPhaseSolution:
    """Authoritative symbolic-beat -> audio-beat phase decision.

    ``audio_beat_start_index`` is the only phase authority. No song-specific or
    free-floating global-seconds correction is stored here. Sub-beat positions are
    interpolated between the corresponding audio beat anchors.
    """

    audio_beat_start_index: int
    matched_onsets: int
    total_onsets: int
    mean_abs_error_seconds: float
    candidate_count: int
    equivalent_best_phases: int = 1
    phase_ambiguous: bool = False


def symbolic_beat_position_from_source_time(
    source_beat_times_seconds: Sequence[float],
    source_time_seconds: float,
) -> float:
    """Recover a symbolic fractional beat position from legacy GP source timing.

    Guitar Pro's tempo map may recover musical coordinates, but its absolute seconds
    are not allowed to become the recording clock. The returned value is a beat
    coordinate: 0.0 is source beat zero and 1.5 is halfway through source beat one.
    """

    if len(source_beat_times_seconds) < 2:
        raise ValueError("at least two source beat times are required")
    if any(
        current <= previous
        for previous, current in zip(source_beat_times_seconds, source_beat_times_seconds[1:])
    ):
        raise ValueError("source beat times must be strictly increasing")

    if source_time_seconds <= source_beat_times_seconds[0]:
        left = 0
    elif source_time_seconds >= source_beat_times_seconds[-1]:
        left = len(source_beat_times_seconds) - 2
    else:
        right = bisect_right(source_beat_times_seconds, source_time_seconds)
        left = right - 1

    start = source_beat_times_seconds[left]
    end = source_beat_times_seconds[left + 1]
    fraction = (source_time_seconds - start) / (end - start)
    return float(left) + fraction


def map_symbolic_beat_to_audio_time(
    tempo_map: TempoMap,
    *,
    audio_beat_start_index: int,
    symbolic_beat_position: float,
) -> float:
    """Map one symbolic beat coordinate onto the authoritative audio beat grid.

    Notes are never rounded to clicks. Fractional beat positions are linearly
    interpolated between adjacent audio beat anchors so eighths, sixteenths, tuplets,
    pickups and syncopation remain intact.
    """

    if symbolic_beat_position < 0.0:
        raise ValueError("symbolic beat position must be non-negative")
    if len(tempo_map.beats) < 2:
        raise ValueError("audio tempo map needs at least two beats")
    if audio_beat_start_index < 0 or audio_beat_start_index >= len(tempo_map.beats) - 1:
        raise ValueError("audio beat start index is outside the tempo map")

    whole = floor(symbolic_beat_position)
    fraction = symbolic_beat_position - whole
    left_index = audio_beat_start_index + whole
    right_index = left_index + 1
    if right_index >= len(tempo_map.beats):
        raise ValueError("symbolic beat position extends beyond the audio tempo map")

    left_time = tempo_map.beats[left_index].time
    right_time = tempo_map.beats[right_index].time
    return left_time + fraction * (right_time - left_time)


def _nearest_onset_error(
    audio_onsets_seconds: Sequence[float],
    target_seconds: float,
    tolerance_seconds: float,
) -> float | None:
    left = bisect_left(audio_onsets_seconds, target_seconds - tolerance_seconds)
    right = bisect_right(audio_onsets_seconds, target_seconds + tolerance_seconds)
    if left >= right:
        return None
    return min(abs(audio_onsets_seconds[index] - target_seconds) for index in range(left, right))


def score_beat_phase_candidate(
    tempo_map: TempoMap,
    *,
    audio_beat_start_index: int,
    symbolic_onset_positions: Sequence[float],
    audio_onsets_seconds: Sequence[float],
    tolerance_seconds: float = 0.20,
) -> BeatPhaseCandidate:
    """Score one beat-index phase without introducing an arbitrary time shift."""

    if tolerance_seconds <= 0.0:
        raise ValueError("tolerance_seconds must be positive")
    if not symbolic_onset_positions:
        raise ValueError("at least one symbolic onset is required")

    ordered_audio = sorted(audio_onsets_seconds)
    errors: list[float] = []
    for position in symbolic_onset_positions:
        try:
            target = map_symbolic_beat_to_audio_time(
                tempo_map,
                audio_beat_start_index=audio_beat_start_index,
                symbolic_beat_position=position,
            )
        except ValueError:
            continue
        error = _nearest_onset_error(ordered_audio, target, tolerance_seconds)
        if error is not None:
            errors.append(error)

    mean_error = sum(errors) / len(errors) if errors else float("inf")
    return BeatPhaseCandidate(
        audio_beat_start_index=audio_beat_start_index,
        matched_onsets=len(errors),
        total_onsets=len(symbolic_onset_positions),
        mean_abs_error_seconds=mean_error,
    )


def solve_beat_phase(
    tempo_map: TempoMap,
    *,
    symbolic_onset_positions: Sequence[float],
    audio_onsets_seconds: Sequence[float],
    max_start_index: int | None = None,
    tolerance_seconds: float = 0.20,
    minimum_matches: int = 4,
    minimum_match_fraction: float = 0.60,
) -> BeatPhaseSolution:
    """Find which audio click corresponds to symbolic beat zero.

    Candidates are ranked by a coverage-penalized error, not by raw matched-onset
    count: every unmatched onset is charged a fixed ``tolerance_seconds`` penalty
    in the same units as measured error, then averaged over all onsets. A phase
    that misses one onset (an undetected or noisy attack is ordinary in real
    transcription) therefore still contends against a fully-matched phase when its
    matched onsets are otherwise clean, instead of being dropped outright by strict
    equality on matched-onset count. Without this, a later, fully repeated riff
    could out-match the true earliest phase by a single onset and be chosen with
    full confidence and no ambiguity signal -- the exact failure this solver exists
    to prevent (see issue #431). If multiple phases remain within tolerance of the
    lowest penalized error, the earliest reliable phase wins, preventing a complete
    score from binding to a later repeated riff without allowing an earlier but
    objectively weaker phase to steal authority.
    """

    if not symbolic_onset_positions:
        raise ValueError("at least one symbolic onset is required")
    if minimum_matches < 1:
        raise ValueError("minimum_matches must be positive")
    if not 0.0 < minimum_match_fraction <= 1.0:
        raise ValueError("minimum_match_fraction must be in (0, 1]")
    if len(tempo_map.beats) < 2:
        raise ValueError("audio tempo map needs at least two beats")

    highest_position = max(symbolic_onset_positions)
    needed_beats = floor(highest_position) + 2
    natural_max = len(tempo_map.beats) - needed_beats
    if natural_max < 0:
        raise ValueError("audio tempo map is shorter than the symbolic onset prefix")
    search_max = natural_max if max_start_index is None else min(max_start_index, natural_max)
    if search_max < 0:
        raise ValueError("max_start_index leaves no phase candidates")

    candidates = [
        score_beat_phase_candidate(
            tempo_map,
            audio_beat_start_index=index,
            symbolic_onset_positions=symbolic_onset_positions,
            audio_onsets_seconds=audio_onsets_seconds,
            tolerance_seconds=tolerance_seconds,
        )
        for index in range(search_max + 1)
    ]
    best_matches = max(candidate.matched_onsets for candidate in candidates)
    required = max(
        minimum_matches,
        ceil(len(symbolic_onset_positions) * minimum_match_fraction),
    )
    if best_matches < required:
        raise ValueError(
            "no beat-index phase has enough onset support; timing must remain review-required"
        )

    def _penalized_error(candidate: BeatPhaseCandidate) -> float:
        # Charge each unmatched onset a fixed tolerance_seconds penalty so an
        # incomplete-but-clean match cannot look identical in error terms to a
        # complete one, while still letting it compete instead of being
        # excluded outright by a strict matched-onset-count filter.
        unmatched = candidate.total_onsets - candidate.matched_onsets
        matched_error_sum = candidate.mean_abs_error_seconds * candidate.matched_onsets
        return (matched_error_sum + unmatched * tolerance_seconds) / candidate.total_onsets

    # A fixed per-onset penalty is diluted as the onset prefix grows (one
    # missed onset out of many is a smaller fraction of the mean), so onset
    # count alone cannot distinguish a genuine, independently-located repeat
    # from a trivial neighboring beat-grid alias of the very same occurrence.
    # A one-beat-shifted window over evenly spaced onsets routinely recovers
    # nearly every match by simple arithmetic coincidence, not because it is
    # a real competing phrase. Any phase that is not itself a top scorer may
    # only contend if it sits further from every top scorer than the
    # symbolic prefix's own span -- a genuine repeated phrase cannot start
    # again before the phrase being repeated has finished.
    best_scorer_indices = {
        candidate.audio_beat_start_index
        for candidate in candidates
        if candidate.matched_onsets == best_matches
    }
    # Leading rests shift both occurrences equally; only the played span separates them.
    minimum_competing_separation_beats = ceil(highest_position - min(symbolic_onset_positions))

    def _is_independent_occurrence(candidate: BeatPhaseCandidate) -> bool:
        return all(
            abs(candidate.audio_beat_start_index - anchor_index) > minimum_competing_separation_beats
            for anchor_index in best_scorer_indices
        )

    eligible = [
        candidate for candidate in candidates
        if candidate.matched_onsets >= required
        and (candidate.matched_onsets == best_matches or _is_independent_occurrence(candidate))
    ]
    # Repeated riffs can produce two *equally valid* phase offsets, often
    # separated by exactly two measures. Choosing the earliest does not
    # prove that early phase is the true recording position. Preserve the
    # earliest best candidate as a mapping hypothesis, but report the phase
    # ambiguity so downstream trust can never interpret it as a timing PASS.
    lowest_penalized_error = min(_penalized_error(candidate) for candidate in eligible)
    equivalence_tolerance = min(0.02, tolerance_seconds * .20)
    equivalent = [
        candidate for candidate in eligible
        if _penalized_error(candidate) <= lowest_penalized_error + equivalence_tolerance
    ]
    equivalent.sort(key=lambda candidate: (
        candidate.audio_beat_start_index, _penalized_error(candidate),
    ))
    chosen = equivalent[0]
    return BeatPhaseSolution(
        audio_beat_start_index=chosen.audio_beat_start_index,
        matched_onsets=chosen.matched_onsets,
        total_onsets=chosen.total_onsets,
        mean_abs_error_seconds=chosen.mean_abs_error_seconds,
        candidate_count=len(candidates),
        equivalent_best_phases=len(equivalent),
        phase_ambiguous=len(equivalent) > 1,
    )
