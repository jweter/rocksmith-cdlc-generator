from array import array
from pathlib import Path
import wave

import pytest

from rocksmith_cdlc_generator.click_track_render import (
    count_in_offset_seconds,
    render_click_track_wav,
)
from rocksmith_cdlc_generator.deterministic_tempo_map import build_deterministic_tempo_map


def _read_samples(path: Path) -> array:
    with wave.open(str(path), "rb") as handle:
        assert handle.getnchannels() == 1
        assert handle.getsampwidth() == 2
        samples = array("h")
        samples.frombytes(handle.readframes(handle.getnframes()))
        return samples


def test_render_produces_mono_16bit_wav(tmp_path: Path) -> None:
    tempo_map = build_deterministic_tempo_map(measure_count=2, bpm=120.0)
    destination = tmp_path / "click.wav"

    render_click_track_wav(tempo_map, destination, count_in_measures=1, trailing_seconds=0.1)

    with wave.open(str(destination), "rb") as handle:
        assert handle.getnchannels() == 1
        assert handle.getsampwidth() == 2
        assert handle.getframerate() == tempo_map.sample_rate_hz


def test_chart_downbeat_lands_exactly_after_count_in(tmp_path: Path) -> None:
    tempo_map = build_deterministic_tempo_map(measure_count=1, bpm=120.0)
    destination = tmp_path / "click.wav"
    sample_rate = tempo_map.sample_rate_hz

    render_click_track_wav(tempo_map, destination, count_in_measures=2, trailing_seconds=0.1)
    samples = _read_samples(destination)

    # 2 measures of 4/4 count-in at 120 BPM (0.5s/beat) = 4.0s before the chart's beat 1.
    expected_frame = int(round(4.0 * sample_rate))
    # The synthesized click is a decaying sine burst; its peak-magnitude sample should
    # fall within the burst window immediately at/after the expected onset frame.
    window = samples[expected_frame : expected_frame + int(sample_rate * 0.025)]
    assert any(abs(sample) > 1000 for sample in window)
    # Silence should hold well before the expected onset (no drift/early trigger).
    quiet_window = samples[expected_frame - 2000 : expected_frame - 200]
    assert all(abs(sample) < 50 for sample in quiet_window)


def test_measure_boundaries_stay_aligned_across_full_arrangement(tmp_path: Path) -> None:
    tempo_map = build_deterministic_tempo_map(measure_count=8, bpm=140.0)
    destination = tmp_path / "click.wav"
    sample_rate = tempo_map.sample_rate_hz

    render_click_track_wav(tempo_map, destination, count_in_measures=2, trailing_seconds=0.2)
    samples = _read_samples(destination)

    seconds_per_beat = 60.0 / 140.0
    count_in_seconds = 2 * 4 * seconds_per_beat

    downbeats = [beat for beat in tempo_map.beats if beat.is_downbeat]
    for beat in downbeats:
        expected_frame = int(round((count_in_seconds + beat.time) * sample_rate))
        window = samples[expected_frame : expected_frame + int(sample_rate * 0.025)]
        assert any(abs(sample) > 1000 for sample in window), (
            f"Expected an audible downbeat click at measure {beat.measure}"
        )


def test_rejects_unsupported_subdivision(tmp_path: Path) -> None:
    tempo_map = build_deterministic_tempo_map(measure_count=1, bpm=120.0)
    with pytest.raises(ValueError):
        render_click_track_wav(tempo_map, tmp_path / "click.wav", subdivision="thirty-second")


def test_rejects_negative_count_in(tmp_path: Path) -> None:
    tempo_map = build_deterministic_tempo_map(measure_count=1, bpm=120.0)
    with pytest.raises(ValueError):
        render_click_track_wav(tempo_map, tmp_path / "click.wav", count_in_measures=-1)


def test_count_in_offset_matches_rendered_chart_downbeat_position(tmp_path: Path) -> None:
    """A caller must shift a paired chart's timestamps by this exact offset.

    `render_click_track_wav` lands the tempo map's own beat 0.0 at
    `count_in_offset_seconds()` seconds into the WAV, not at the WAV's time 0.0 ???
    the tempo map (and anything generated from it, like a Rocksmith XML chart)
    keeps its own clock starting at 0.0 regardless of count-in. Pairing this WAV
    with an unshifted chart would leave the two offset by exactly this amount, so
    this fixes the count-in/chart desync flagged in PR #476 review.
    """

    tempo_map = build_deterministic_tempo_map(measure_count=1, bpm=120.0)
    destination = tmp_path / "click.wav"
    sample_rate = tempo_map.sample_rate_hz

    offset = count_in_offset_seconds(tempo_map, count_in_measures=2)
    assert offset == pytest.approx(4.0)  # 2 measures of 4/4 at 120 BPM (0.5s/beat)

    render_click_track_wav(tempo_map, destination, count_in_measures=2, trailing_seconds=0.1)
    samples = _read_samples(destination)

    expected_frame = int(round(offset * sample_rate))
    window = samples[expected_frame : expected_frame + int(sample_rate * 0.025)]
    assert any(abs(sample) > 1000 for sample in window)


def test_count_in_offset_rejects_negative_count_in() -> None:
    tempo_map = build_deterministic_tempo_map(measure_count=1, bpm=120.0)
    with pytest.raises(ValueError):
        count_in_offset_seconds(tempo_map, -1)


def test_subdivision_adds_extra_clicks_between_beats(tmp_path: Path) -> None:
    tempo_map = build_deterministic_tempo_map(measure_count=1, bpm=120.0)
    sample_rate = tempo_map.sample_rate_hz
    seconds_per_beat = 60.0 / 120.0

    plain = tmp_path / "plain.wav"
    subdivided = tmp_path / "subdivided.wav"
    render_click_track_wav(tempo_map, plain, count_in_measures=0, trailing_seconds=0.1)
    render_click_track_wav(
        tempo_map, subdivided, count_in_measures=0, subdivision="eighth", trailing_seconds=0.1
    )

    plain_samples = _read_samples(plain)
    subdivided_samples = _read_samples(subdivided)

    midpoint_frame = int(round((seconds_per_beat / 2.0) * sample_rate))
    window_plain = plain_samples[midpoint_frame : midpoint_frame + int(sample_rate * 0.025)]
    window_subdivided = subdivided_samples[
        midpoint_frame : midpoint_frame + int(sample_rate * 0.025)
    ]
    assert all(abs(sample) < 50 for sample in window_plain)
    assert any(abs(sample) > 500 for sample in window_subdivided)


def test_full_track_buffer_avoids_frame_sized_python_list(tmp_path: Path) -> None:
    import tracemalloc

    tempo = build_deterministic_tempo_map(measure_count=8, bpm=120.0)
    dest = tmp_path / "full.wav"
    if tracemalloc.is_tracing():
        pytest.skip("requires isolated allocation tracking")
    tracemalloc.start()
    try:
        render_click_track_wav(tempo, dest, count_in_measures=0, trailing_seconds=0.0)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    samples = _read_samples(dest)
    last = round(tempo.beats[-1].time * tempo.sample_rate_hz)
    assert any(samples[last:])
    assert peak < 6 * len(samples)


@pytest.mark.parametrize("tail", [-1.0, float("nan"), float("inf"), -float("inf")])
def test_invalid_tail_preserves_existing_click_track(tmp_path: Path, tail: float) -> None:
    tempo = build_deterministic_tempo_map(measure_count=2, bpm=120.0)
    dest = tmp_path / "click.wav"
    dest.write_bytes(b"previous render")
    with pytest.raises(ValueError, match="trailing_seconds"):
        render_click_track_wav(tempo, dest, count_in_measures=0, trailing_seconds=tail)
    assert dest.read_bytes() == b"previous render"


def test_interrupted_render_preserves_previous_wav(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tempo = build_deterministic_tempo_map(measure_count=1, bpm=120.0)
    target = tmp_path / "click.wav"
    target.write_bytes(b"previous")

    def fail(writer: wave.Wave_write, data: bytes) -> None:
        writer.writeframesraw(data[:100])
        raise OSError("interrupted")

    monkeypatch.setattr(wave.Wave_write, "writeframes", fail)
    with pytest.raises(OSError, match="interrupted"):
        render_click_track_wav(tempo, target)
    assert target.read_bytes() == b"previous"
    assert list(tmp_path.iterdir()) == [target]


@pytest.mark.parametrize("measures,bpm,count_in", [(1, 200.0, 0), (9, 210.0, 1)])
def test_fast_final_subdivision_preserves_full_click(
    tmp_path: Path, measures: int, bpm: float, count_in: int
) -> None:
    grid = build_deterministic_tempo_map(
        measure_count=measures, bpm=bpm, time_signature_denominator=16
    )
    short = tmp_path / "short.wav"
    padded = tmp_path / "padded.wav"
    for path, tail in ((short, 0.0), (padded, 0.1)):
        render_click_track_wav(
            grid, path, count_in_measures=count_in, subdivision="sixteenth", trailing_seconds=tail
        )
    assert _read_samples(short).tobytes().rstrip(b"\0") == _read_samples(padded).tobytes().rstrip(b"\0")


def test_mixed_meter_click_uses_final_denominator_and_opening_count_in(tmp_path: Path) -> None:
    from rocksmith_cdlc_generator.beats import MeterChange
    from rocksmith_cdlc_generator.deterministic_tempo_map import TempoChange

    grid = build_deterministic_tempo_map(measure_count=2, bpm=120,
        meter_changes=[MeterChange(measure=2, numerator=7, denominator=8)],
        tempo_changes=[TempoChange(measure=2, bpm=60)])
    destination = tmp_path / "mixed.wav"
    render_click_track_wav(grid, destination, count_in_measures=1, trailing_seconds=0)
    samples = _read_samples(destination)
    rate = grid.sample_rate_hz
    assert count_in_offset_seconds(grid, 1) == pytest.approx(2)
    # Second bar starts at score time 2; 7 eighth notes at quarter=60 take 3.5s.
    assert len(samples) == round(7.5 * rate) + 1
    for time in [0, .5, 1, 1.5, 2, 2.5, 3, 3.5, 4, 4.5, 5, 5.5, 6, 6.5, 7]:
        start = round(time * rate)
        assert any(abs(s) > 1000 for s in samples[start:start + round(.025 * rate)])
    # The second-bar downbeat is accented; the next eighth-note pulse is not.
    assert max(abs(s) for s in samples[4*rate:4*rate+1000]) > max(abs(s) for s in samples[round(4.5*rate):round(4.5*rate)+1000])


def test_count_in_matches_song_subdivision_grid(tmp_path: Path) -> None:
    tempo = build_deterministic_tempo_map(measure_count=1, bpm=120.0)
    path = tmp_path / "grid.wav"
    render_click_track_wav(tempo, path, count_in_measures=1, subdivision="eighth")
    samples = _read_samples(path)
    rate = tempo.sample_rate_hz
    for beat in range(4):
        start = round((0.25 + beat * 0.5) * rate)
        song = start + 2 * rate
        assert any(samples[start : start + 100])
        assert samples[start : start + 100] == samples[song : song + 100]
