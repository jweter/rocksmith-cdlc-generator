"""Carry the beat grid through the end of the audible recording (#884, UAT-010).

A beat tracker can stop before the music does: on the owner's real-song test it ended at
148.97 s while the recording is audible until about 152 s of 153.90 s, so the click stopped
early and the score no longer fit the grid. This module appends the missing tail beats at
a stable recent detected tempo, marks every one as ``inferred`` with zero confidence, and never
moves, removes or re-times a detected beat. It extends only through audible audio, so a
silent or faded tail gets no beats, and it refuses to invent more than ``MAX_TAIL_SECONDS``
(a tracker that stopped that far early is a detection failure to report, not to paper over).
"""

from __future__ import annotations

from array import array
from pathlib import Path
from statistics import median
import sys
import wave

from .beats import BeatEvent, TempoMap

MAX_TAIL_SECONDS = 30.0
RECENT_INTERVALS = 16
BOUNDARY_EPSILON = 1e-9  # Sub-sample tolerance for decimal beat periods.
WINDOW_SECONDS = 0.05
AUDIBLE_PEAK_FRACTION = 0.003  # about -50 dBFS of full scale


def active_audio_end_seconds(wav_path: Path) -> float:
    """End of the last 50 ms window whose peak is audible (16-bit PCM WAV only)."""
    with wave.open(str(wav_path), "rb") as audio:
        if audio.getsampwidth() != 2:
            raise ValueError("Tail detection needs 16-bit PCM audio")
        channels, rate, frames = audio.getnchannels(), audio.getframerate(), audio.getnframes()
        samples = array("h")
        samples.frombytes(audio.readframes(frames))
    if sys.byteorder != "little":
        samples.byteswap()
    window = max(1, int(rate * WINDOW_SECONDS)) * channels
    threshold = AUDIBLE_PEAK_FRACTION * 32768
    last = 0
    for start in range(0, len(samples), window):
        chunk = samples[start : start + window]
        if max(max(chunk), -min(chunk)) >= threshold:
            last = start + len(chunk)
    return last / channels / rate


def extend_to_audio_end(tempo_map: TempoMap, audio_end_seconds: float) -> TempoMap:
    """Return the map with inferred beats appended up to ``audio_end_seconds``."""
    beats = tempo_map.beats
    if len(beats) < 4:
        return tempo_map
    window = beats[-RECENT_INTERVALS - 1 :]
    recent = [b.time - a.time for a, b in zip(window, window[1:])]
    # Use a stable terminal tempo, not the median of an earlier tempo section.
    # Three consistent terminal intervals are the minimum evidence for inference.
    terminal = recent[-3:]
    step = median(terminal)
    if not 0.15 <= step <= 2.0 or any(abs(gap - step) > step * 0.03 for gap in terminal):
        return tempo_map
    gap = audio_end_seconds - beats[-1].time
    if step <= 0 or gap + BOUNDARY_EPSILON < step or gap > MAX_TAIL_SECONDS:
        return tempo_map
    last = beats[-1]
    numerator, denominator = tempo_map.meter_at_measure(last.measure)
    # Never infer a new meter or extrapolate across a recent denominator transition.
    if any(tempo_map.meter_at_measure(b.measure)[1] != denominator for b in beats[-4:-1]):
        return tempo_map
    extra: list[BeatEvent] = []
    time, beat, measure = last.time, last.beat, last.measure
    while True:
        time = last.time + (len(extra) + 1) * step
        if time > audio_end_seconds + BOUNDARY_EPSILON:
            break
        beat += 1
        if beat > numerator:
            beat, measure = 1, measure + 1
        extra.append(
            BeatEvent(
                time=min(time, audio_end_seconds),
                beat=beat,
                measure=measure,
                bpm=60.0 / step * (4.0 / denominator),
                confidence=0.0,
                is_downbeat=beat == 1,
                inferred=True,
            )
        )
    if not extra:
        return tempo_map
    return tempo_map.model_copy(update={"beats": [*beats, *extra]})
