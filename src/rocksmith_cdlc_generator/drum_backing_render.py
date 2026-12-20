from __future__ import annotations

from array import array
from pathlib import Path
import math
import wave

from .beats import TempoMap
from .click_track_render import (
    _BEAT_AMPLITUDE,
    _BEAT_FREQUENCY_HZ,
    _DOWNBEAT_AMPLITUDE,
    _DOWNBEAT_FREQUENCY_HZ,
    _mix_click_at,
    _synthesize_click,
    count_in_offset_seconds,
)

_KICK_SECONDS = 0.14
_SNARE_SECONDS = 0.12
_HAT_SECONDS = 0.04
_KICK_AMPLITUDE = 16000
_SNARE_AMPLITUDE = 9000
_HAT_AMPLITUDE = 3500
_NOISE_SEED = 0x2545F491


def _noise(length: int, amplitude: int, decay_power: float) -> array:
    # Deterministic LCG noise so repeated renders are byte-identical.
    state = _NOISE_SEED
    samples = array("h", [0] * length)
    for frame in range(length):
        state = (state * 1664525 + 1013904223) & 0xFFFFFFFF
        value = (state / 0x7FFFFFFF) - 1.0
        envelope = (1.0 - frame / length) ** decay_power
        samples[frame] = int(amplitude * envelope * value)
    return samples


def _kick(sample_rate_hz: int) -> array:
    length = max(1, int(sample_rate_hz * _KICK_SECONDS))
    samples = array("h", [0] * length)
    phase = 0.0
    for frame in range(length):
        progress = frame / length
        frequency = 50.0 + 80.0 * (1.0 - progress) ** 3
        phase += 2.0 * math.pi * frequency / sample_rate_hz
        samples[frame] = int(_KICK_AMPLITUDE * (1.0 - progress) ** 2 * math.sin(phase))
    return samples


def render_drum_backing_wav(
    tempo_map: TempoMap,
    destination: Path,
    *,
    count_in_measures: int = 2,
    include_click: bool = True,
    trailing_seconds: float = 1.0,
) -> None:
    """Render a deterministic drum backing (and optional click) WAV from a tempo map.

    Backing mode 2 of the printed-notation practice roadmap: click + synthesized
    drums. The count-in is click only. From chart beat 1 onward every drum hit is
    positioned from ``tempo_map.beats`` (kick on beats 1 and 3, snare on 2 and 4,
    closed hat on each beat and its eighth-note offbeat), so drums, click and chart
    share one authoritative clock. As with ``render_click_track_wav``, chart beat 1
    lands ``count_in_offset_seconds()`` seconds into the file.
    """

    if not math.isfinite(trailing_seconds) or trailing_seconds < 0:
        raise ValueError("trailing_seconds must be finite and non-negative")

    sample_rate_hz = tempo_map.sample_rate_hz
    beats_per_measure = tempo_map.time_signature_numerator
    count_in_seconds = count_in_offset_seconds(tempo_map, count_in_measures)
    first_beat = tempo_map.beats[0]
    seconds_per_beat = 60.0 / first_beat.bpm * (4.0 / tempo_map.time_signature_denominator)
    count_in_beats = count_in_measures * beats_per_measure

    last_beat = tempo_map.beats[-1]
    last_spb = 60.0 / last_beat.bpm * (4.0 / tempo_map.time_signature_denominator)
    total_seconds = count_in_seconds + last_beat.time + last_spb + trailing_seconds
    buffer = array("h", [0]) * (int(math.ceil(total_seconds * sample_rate_hz)) + 1)

    beat_click = _synthesize_click(sample_rate_hz, _BEAT_FREQUENCY_HZ, _BEAT_AMPLITUDE)
    downbeat_click = _synthesize_click(sample_rate_hz, _DOWNBEAT_FREQUENCY_HZ, _DOWNBEAT_AMPLITUDE)
    kick = _kick(sample_rate_hz)
    snare = _noise(max(1, int(sample_rate_hz * _SNARE_SECONDS)), _SNARE_AMPLITUDE, 2.0)
    hat = _noise(max(1, int(sample_rate_hz * _HAT_SECONDS)), _HAT_AMPLITUDE, 3.0)

    def frame_for(time_seconds: float) -> int:
        return int(round((count_in_seconds + time_seconds) * sample_rate_hz))

    for beat_index in range(count_in_beats, 0, -1):
        is_downbeat = ((count_in_beats - beat_index) % beats_per_measure) == 0
        click = downbeat_click if is_downbeat else beat_click
        _mix_click_at(buffer, frame_for(-beat_index * seconds_per_beat), click)

    beat_in_measure = 0
    for index, beat in enumerate(tempo_map.beats):
        if beat.is_downbeat:
            beat_in_measure = 0
        if include_click:
            _mix_click_at(buffer, frame_for(beat.time), downbeat_click if beat.is_downbeat else beat_click)
        if beat_in_measure % 2 == 0:
            _mix_click_at(buffer, frame_for(beat.time), kick)
        else:
            _mix_click_at(buffer, frame_for(beat.time), snare)
        _mix_click_at(buffer, frame_for(beat.time), hat)
        next_time = tempo_map.beats[index + 1].time if index + 1 < len(tempo_map.beats) else beat.time + last_spb
        _mix_click_at(buffer, frame_for((beat.time + next_time) / 2.0), hat)
        beat_in_measure += 1

    destination.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(destination), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate_hz)
        handle.writeframes(buffer.tobytes())
