from __future__ import annotations

import struct
import wave
from pathlib import Path

import pytest

from rocksmith_cdlc_generator.beat_grid_tail import (
    MAX_TAIL_SECONDS,
    active_audio_end_seconds,
    extend_to_audio_end,
)
from rocksmith_cdlc_generator.beat_quality import review_tempo_map
from rocksmith_cdlc_generator.beats import BeatEvent, TempoMap


def _map(count: int, step: float = 0.4, first: float = 0.5) -> TempoMap:
    return TempoMap(
        engine="synthetic",
        beats=[
            BeatEvent(
                time=first + i * step,
                beat=i % 4 + 1,
                measure=i // 4 + 1,
                bpm=60.0 / step,
                confidence=0.5,
                is_downbeat=i % 4 == 0,
            )
            for i in range(count)
        ],
    )


def _wav(path: Path, seconds: float, loud_until: float, rate: int = 8000) -> Path:
    frames = bytearray()
    for i in range(int(seconds * rate)):
        value = 8000 if i / rate < loud_until and i % 2 else 0
        frames += struct.pack("<h", value)
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(bytes(frames))
    return path


def test_tail_beats_continue_to_the_audible_end_and_are_marked_inferred() -> None:
    detected = _map(100)
    end = detected.beats[-1].time + 2.05  # five more beats fit
    extended = extend_to_audio_end(detected, end)
    assert extended.beats[:100] == detected.beats  # detected beats are never touched
    tail = extended.beats[100:]
    assert len(tail) == 5
    assert all(b.inferred and b.confidence == 0.0 for b in tail)
    assert tail[-1].time <= end < tail[-1].time + 0.4
    assert [b.beat for b in tail] == [(99 + k) % 4 + 1 for k in range(1, 6)]
    assert tail[0].time == pytest.approx(detected.beats[-1].time + 0.4)


def test_no_tail_when_the_grid_already_reaches_the_audio_end() -> None:
    detected = _map(100)
    assert extend_to_audio_end(detected, detected.beats[-1].time + 0.1) is detected


def test_a_tracker_that_stopped_far_too_early_is_not_papered_over() -> None:
    detected = _map(100)
    far = detected.beats[-1].time + MAX_TAIL_SECONDS + 1
    assert extend_to_audio_end(detected, far) is detected


def test_too_few_beats_to_estimate_a_tempo_are_left_alone() -> None:
    detected = _map(2)
    assert extend_to_audio_end(detected, 60.0) is detected


def test_review_counts_inferred_beats_separately_and_warns() -> None:
    extended = extend_to_audio_end(_map(100), _map(100).beats[-1].time + 2.05)
    review = review_tempo_map(extended)
    assert review.beat_count == 100
    assert review.inferred_tail_beats == 5
    assert review.mean_confidence == pytest.approx(0.5)
    assert any("inferred" in w for w in review.warnings)
    assert review_tempo_map(_map(100)).inferred_tail_beats == 0


def test_audio_end_ignores_a_silent_tail(tmp_path: Path) -> None:
    wav = _wav(tmp_path / "a.wav", seconds=6.0, loud_until=4.0)
    assert active_audio_end_seconds(wav) == pytest.approx(4.0, abs=0.06)


def test_silent_or_faded_tail_gets_no_beats(tmp_path: Path) -> None:
    wav = _wav(tmp_path / "a.wav", seconds=30.0, loud_until=0.5 + 99 * 0.4 + 0.1)
    detected = _map(100)
    extended = extend_to_audio_end(detected, active_audio_end_seconds(wav))
    assert len(extended.beats) == 100


def test_unstable_terminal_intervals_are_not_extended() -> None:
    detected = _map(4)
    detected.beats[-1].time += 0.1
    assert extend_to_audio_end(detected, detected.beats[-1].time + 2.0) is detected


def test_short_stable_grid_can_extend_but_not_past_audible_end() -> None:
    detected = _map(4, step=0.5)
    extended = extend_to_audio_end(detected, 3.2)
    assert [b.time for b in extended.beats[4:]] == [2.5, 3.0]
    assert all(b.inferred and b.confidence == 0.0 for b in extended.beats[4:])


@pytest.mark.parametrize("end", [2.1, 4.5, 8.5])
def test_decimal_grid_keeps_final_boundary_beat(end):
    original = _map(4, step=0.4, first=0.5)
    extended = extend_to_audio_end(original, end)
    assert extended.beats[-1].time == pytest.approx(end)
    assert extended.beats[-1].time <= end
    assert extended.beats[-1].inferred


def test_stable_new_terminal_tempo_controls_inferred_tail() -> None:
    detected = _map(20, step=0.4)
    # A late tempo change has three consistent detected intervals at 120 BPM.
    previous = detected.beats[-4].time
    for index, beat in enumerate(detected.beats[-3:], start=1):
        beat.time = previous + index * 0.5
        beat.bpm = 120.0
    end = detected.beats[-1].time + 1.55
    extended = extend_to_audio_end(detected, end)
    assert extended.beats[:20] == detected.beats
    tail = extended.beats[20:]
    assert [b.time for b in tail] == pytest.approx(
        [detected.beats[-1].time + i * 0.5 for i in (1, 2, 3)]
    )
    assert all(b.inferred and b.confidence == 0.0 for b in tail)
    assert [b.bpm for b in tail] == pytest.approx([120.0] * 3)
