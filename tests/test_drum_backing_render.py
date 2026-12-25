from array import array
from pathlib import Path
import wave

import pytest

from rocksmith_cdlc_generator.click_track_render import (
    count_in_offset_seconds,
    render_click_track_wav,
)
from rocksmith_cdlc_generator.deterministic_tempo_map import build_deterministic_tempo_map
from rocksmith_cdlc_generator.drum_backing_render import render_drum_backing_wav


def _read(path: Path) -> array:
    with wave.open(str(path), "rb") as handle:
        samples = array("h")
        samples.frombytes(handle.readframes(handle.getnframes()))
        return samples


def test_render_is_deterministic(tmp_path: Path) -> None:
    tempo_map = build_deterministic_tempo_map(measure_count=2, bpm=120.0)
    render_drum_backing_wav(tempo_map, tmp_path / "a.wav", trailing_seconds=0.1)
    render_drum_backing_wav(tempo_map, tmp_path / "b.wav", trailing_seconds=0.1)
    assert (tmp_path / "a.wav").read_bytes() == (tmp_path / "b.wav").read_bytes()


def test_count_in_is_click_only_and_matches_click_track(tmp_path: Path) -> None:
    tempo_map = build_deterministic_tempo_map(measure_count=2, bpm=120.0)
    render_click_track_wav(tempo_map, tmp_path / "click.wav", count_in_measures=2, trailing_seconds=0.1)
    render_drum_backing_wav(tempo_map, tmp_path / "drums.wav", count_in_measures=2, trailing_seconds=0.1)
    click, drums = _read(tmp_path / "click.wav"), _read(tmp_path / "drums.wav")
    offset = int(round(count_in_offset_seconds(tempo_map, 2) * tempo_map.sample_rate_hz))
    assert len(click) == len(drums)
    assert drums[: offset - 1] == click[: offset - 1]
    assert any(drums[offset + i] != click[offset + i] for i in range(2000))


def test_drums_start_exactly_on_chart_downbeat(tmp_path: Path) -> None:
    tempo_map = build_deterministic_tempo_map(measure_count=1, bpm=120.0)
    render_drum_backing_wav(tempo_map, tmp_path / "d.wav", count_in_measures=1, include_click=False, trailing_seconds=0.1)
    samples = _read(tmp_path / "d.wav")
    offset = int(round(count_in_offset_seconds(tempo_map, 1) * tempo_map.sample_rate_hz))
    assert any(abs(s) > 1000 for s in samples[offset : offset + 200])


def test_rejects_invalid_trailing_seconds(tmp_path: Path) -> None:
    tempo_map = build_deterministic_tempo_map(measure_count=1, bpm=120.0)
    with pytest.raises(ValueError):
        render_drum_backing_wav(tempo_map, tmp_path / "x.wav", trailing_seconds=-1.0)


def test_mixed_meter_drum_and_click_duration_agree(tmp_path: Path) -> None:
    from rocksmith_cdlc_generator.beats import MeterChange

    grid = build_deterministic_tempo_map(measure_count=2, bpm=120,
        meter_changes=[MeterChange(measure=2, numerator=7, denominator=8)])
    click, drums = tmp_path / "click.wav", tmp_path / "drums.wav"
    render_click_track_wav(grid, click, count_in_measures=1, trailing_seconds=.25)
    render_drum_backing_wav(grid, drums, count_in_measures=1, trailing_seconds=.25)
    assert len(_read(click)) == len(_read(drums)) == round(6 * grid.sample_rate_hz) + 1


@pytest.mark.parametrize("render", [render_click_track_wav, render_drum_backing_wav])
def test_recording_count_in_leads_directly_into_first_beat(tmp_path: Path, render) -> None:
    grid = build_deterministic_tempo_map(measure_count=2, bpm=120.0)
    for beat in grid.beats:
        beat.time += 13.9
    path = tmp_path / "recording.wav"
    render(grid, path, count_in_measures=1)
    samples = _read(path)
    rate = grid.sample_rate_hz
    start = round(13.9 * rate)
    assert not any(samples[:start])
    for index in range(5):
        frame = round((13.9 + index * 0.5) * rate)
        assert any(samples[frame:frame + 100])
