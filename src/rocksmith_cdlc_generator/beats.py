from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field, model_validator


class BeatEvent(BaseModel):
    time: float = Field(ge=0.0)
    beat: int = Field(ge=1)
    measure: int = Field(ge=1)
    bpm: float = Field(gt=0.0)
    confidence: float = Field(ge=0.0, le=1.0)
    is_downbeat: bool = False
    inferred: bool = False  # appended at the recent tempo past the last detected beat


class MeterChange(BaseModel):
    """Written meter effective at a measure boundary; opening meter is on TempoMap."""

    model_config = ConfigDict(frozen=True)
    measure: int = Field(ge=2)
    numerator: int = Field(ge=1)
    denominator: int = Field(ge=1)

    @model_validator(mode="after")
    def validate_denominator(self) -> "MeterChange":
        if self.denominator & (self.denominator - 1):
            raise ValueError("meter denominator must be a power of two")
        return self


class TempoMap(BaseModel):
    schema_version: int = 1
    engine: str
    engine_version: str | None = None
    sample_rate_hz: int = 44100
    time_signature_numerator: int = Field(default=4, ge=1)
    time_signature_denominator: int = Field(default=4, ge=1)
    beats: list[BeatEvent]
    meter_changes: list[MeterChange] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_monotonic_timestamps(self) -> "TempoMap":
        times = [beat.time for beat in self.beats]
        if any(current <= previous for previous, current in zip(times, times[1:])):
            raise ValueError("Beat timestamps must be strictly increasing")
        if self.meter_changes:
            measures = [change.measure for change in self.meter_changes]
            if measures != sorted(set(measures)):
                raise ValueError("meter changes must be unique and ordered by measure")
            starts = {beat.measure for beat in self.beats if beat.beat == 1 and beat.is_downbeat}
            if any(measure not in starts for measure in measures):
                raise ValueError("meter change requires a downbeat at its measure")
            for beat in self.beats:
                numerator, _ = self.meter_at_measure(beat.measure)
                if beat.beat > numerator or beat.is_downbeat != (beat.beat == 1):
                    raise ValueError("beat conflicts with explicit meter")
            for previous, current in zip(self.beats, self.beats[1:]):
                numerator, _ = self.meter_at_measure(previous.measure)
                expected = (previous.measure + 1, 1) if previous.beat == numerator else (previous.measure, previous.beat + 1)
                if (current.measure, current.beat) != expected:
                    raise ValueError("beat sequence conflicts with explicit meter")
        return self

    def meter_at_measure(self, measure: int) -> tuple[int, int]:
        for change in reversed(self.meter_changes):
            if change.measure <= measure:
                return change.numerator, change.denominator
        return self.time_signature_numerator, self.time_signature_denominator

    def written_beat_duration_seconds(self, beat: BeatEvent) -> float:
        """Duration at quarter-note BPM, using the active written denominator."""
        _, denominator = self.meter_at_measure(beat.measure)
        return 60.0 / beat.bpm * (4.0 / denominator)

    @property
    def median_bpm(self) -> float | None:
        if not self.beats:
            return None
        values = sorted(beat.bpm for beat in self.beats)
        middle = len(values) // 2
        if len(values) % 2:
            return values[middle]
        return (values[middle - 1] + values[middle]) / 2.0


class BeatTracker(Protocol):
    """Adapter contract for any beat/downbeat analysis engine."""

    name: str
    version: str | None

    def analyze(self, audio_path: Path) -> TempoMap:
        """Analyze canonical project audio and return a validated tempo map."""
        ...


def write_tempo_map(tempo_map: TempoMap, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(tempo_map.model_dump_json(indent=2), encoding="utf-8")


def write_beats_csv(tempo_map: TempoMap, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            ["time", "beat", "measure", "bpm", "confidence", "is_downbeat"]
        )
        for event in tempo_map.beats:
            writer.writerow(
                [
                    f"{event.time:.6f}",
                    event.beat,
                    event.measure,
                    f"{event.bpm:.6f}",
                    f"{event.confidence:.6f}",
                    str(event.is_downbeat).lower(),
                ]
            )


def read_tempo_map(path: Path) -> TempoMap:
    return TempoMap.model_validate_json(path.read_text(encoding="utf-8"))
