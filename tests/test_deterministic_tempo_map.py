import pytest

from rocksmith_cdlc_generator.deterministic_tempo_map import (
    TempoChange,
    build_deterministic_tempo_map,
)


def test_constant_tempo_4_4() -> None:
    tempo_map = build_deterministic_tempo_map(measure_count=2, bpm=120.0)

    assert len(tempo_map.beats) == 8
    assert tempo_map.time_signature_numerator == 4
    assert tempo_map.time_signature_denominator == 4

    first = tempo_map.beats[0]
    assert first.time == pytest.approx(0.0)
    assert first.measure == 1
    assert first.beat == 1
    assert first.is_downbeat is True

    second_measure_downbeat = tempo_map.beats[4]
    assert second_measure_downbeat.measure == 2
    assert second_measure_downbeat.beat == 1
    assert second_measure_downbeat.is_downbeat is True
    assert second_measure_downbeat.time == pytest.approx(2.0)

    non_downbeats = [beat for beat in tempo_map.beats if not beat.is_downbeat]
    assert all(beat.beat != 1 for beat in non_downbeats)


def test_beat_spacing_matches_bpm() -> None:
    tempo_map = build_deterministic_tempo_map(measure_count=1, bpm=120.0)
    times = [beat.time for beat in tempo_map.beats]
    deltas = [second - first for first, second in zip(times, times[1:])]
    assert deltas == pytest.approx([0.5, 0.5, 0.5])


def test_denominator_scales_beat_duration() -> None:
    quarter_time = build_deterministic_tempo_map(
        measure_count=1, bpm=120.0, time_signature_numerator=4, time_signature_denominator=4
    )
    eighth_time = build_deterministic_tempo_map(
        measure_count=1, bpm=120.0, time_signature_numerator=6, time_signature_denominator=8
    )
    assert quarter_time.beats[1].time == pytest.approx(0.5)
    assert eighth_time.beats[1].time == pytest.approx(0.25)


def test_tempo_change_takes_effect_at_measure() -> None:
    tempo_map = build_deterministic_tempo_map(
        measure_count=3,
        bpm=120.0,
        tempo_changes=[TempoChange(measure=2, bpm=60.0)],
    )
    measure_1_beats = [beat for beat in tempo_map.beats if beat.measure == 1]
    measure_2_beats = [beat for beat in tempo_map.beats if beat.measure == 2]
    assert all(beat.bpm == pytest.approx(120.0) for beat in measure_1_beats)
    assert all(beat.bpm == pytest.approx(60.0) for beat in measure_2_beats)

    measure_2_start = measure_2_beats[0].time
    measure_2_second_beat = measure_2_beats[1].time
    assert measure_2_second_beat - measure_2_start == pytest.approx(1.0)


def test_rejects_non_positive_measure_count() -> None:
    with pytest.raises(ValueError):
        build_deterministic_tempo_map(measure_count=0, bpm=120.0)


def test_rejects_tempo_change_beyond_measure_count() -> None:
    with pytest.raises(ValueError):
        build_deterministic_tempo_map(
            measure_count=2,
            bpm=120.0,
            tempo_changes=[TempoChange(measure=5, bpm=100.0)],
        )


def test_map_round_trips_through_tempo_map_validation() -> None:
    tempo_map = build_deterministic_tempo_map(measure_count=4, bpm=95.0)
    assert tempo_map.median_bpm == pytest.approx(95.0)


def test_mixed_meter_grid_preserves_absolute_beats_and_round_trips() -> None:
    from rocksmith_cdlc_generator.beats import MeterChange, TempoMap

    grid = build_deterministic_tempo_map(
        measure_count=3, bpm=120,
        meter_changes=[MeterChange(measure=2, numerator=7, denominator=8),
                       MeterChange(measure=3, numerator=5, denominator=4)],
        tempo_changes=[TempoChange(measure=3, bpm=90)],
    )
    assert [b.time for b in grid.beats] == pytest.approx(
        [0, .5, 1, 1.5, 2, 2.25, 2.5, 2.75, 3, 3.25, 3.5,
         3.75, 3.75 + 2/3, 3.75 + 4/3, 5.75, 3.75 + 8/3]
    )
    assert [(b.measure, b.beat) for b in grid.beats] == [
        (m, b) for m, n in [(1, 4), (2, 7), (3, 5)] for b in range(1, n+1)
    ]
    assert [b.time for b in grid.beats if b.is_downbeat] == pytest.approx([0, 2, 3.75])
    assert grid.meter_at_measure(2) == (7, 8)
    assert TempoMap.model_validate_json(grid.model_dump_json()) == grid


def test_mixed_meter_rejects_duplicate_out_of_range_and_invalid_changes() -> None:
    from rocksmith_cdlc_generator.beats import MeterChange, TempoMap

    with pytest.raises(ValueError, match="power of two"):
        MeterChange(measure=2, numerator=7, denominator=3)
    change = MeterChange(measure=2, numerator=7, denominator=8)
    with pytest.raises(ValueError, match="duplicate meter"):
        build_deterministic_tempo_map(measure_count=3, bpm=120, meter_changes=[change, change])
    with pytest.raises(ValueError, match="beyond measure_count"):
        build_deterministic_tempo_map(measure_count=1, bpm=120, meter_changes=[change])
    grid = build_deterministic_tempo_map(measure_count=2, bpm=120, meter_changes=[change])
    payload = grid.model_dump()
    payload["beats"][4]["is_downbeat"] = False
    with pytest.raises(ValueError, match="downbeat"):
        TempoMap.model_validate(payload)
    payload = grid.model_dump()
    payload["beats"][5]["beat"] = 3
    with pytest.raises(ValueError, match="beat sequence"):
        TempoMap.model_validate(payload)
    legacy = build_deterministic_tempo_map(measure_count=2, bpm=120).model_dump()
    del legacy["meter_changes"]
    assert TempoMap.model_validate(legacy).meter_at_measure(2) == (4, 4)

def test_inferred_tail_uses_terminal_meter_and_quarter_bpm() -> None:
    from rocksmith_cdlc_generator.beat_grid_tail import extend_to_audio_end
    from rocksmith_cdlc_generator.beats import MeterChange, TempoMap
    from rocksmith_cdlc_generator.deterministic_tempo_map import build_deterministic_tempo_map

    grid = build_deterministic_tempo_map(measure_count=4, bpm=120,
        meter_changes=[MeterChange(measure=2, numerator=7, denominator=8)])
    extended = extend_to_audio_end(grid, grid.beats[-1].time + .51)
    assert [(b.measure, b.beat, b.bpm, b.inferred) for b in extended.beats[len(grid.beats):]] == [(5, 1, 120, True), (5, 2, 120, True)]
    assert TempoMap.model_validate_json(extended.model_dump_json()) == extended
