"""Grade a separated Bass stem against the known-truth bass + guitar + drums mix.

A future local separator is only admitted if its output can be measured. This module
is that measurement, with no model, no network and no private audio: the synthetic
mixture's three instruments are rendered separately and exactly, so a candidate Bass
stem can be scored against the true isolated Bass and against the guitar and drums it
must not contain.

Three gates, all on the candidate WAV alone:

* SI-SDR against the isolated Bass reference (scale-invariant, so a quieter stem is not
  punished for gain).
* Rest leakage: the stem's level inside the long Bass rests, where only guitar and
  drums are playing in the mix, relative to its level while the Bass plays.
* Non-bass interference: how much of the stem is the guitar or the drums, after
  removing everything a Bass-only stem would also correlate with.

Passing proves only that a stem separates *this synthetic* mixture. It says nothing about
real recordings, separator model quality, or Rocksmith gameplay.
"""

from __future__ import annotations

from array import array
import json
from math import log10, sqrt
from operator import mul
from pathlib import Path
import sys
import wave

from .auto_cdlc_truth import SAMPLE_RATE, KnownTruthError
from .auto_cdlc_truth_mix import MIX_PROFILE, load_verified_truth, render_stem_wav
from .corpus_differential_harness import refuse_output_inside_repository_checkout

SI_SDR_MIN_DB = 12.0
REST_LEAKAGE_MAX_DB = -25.0
INTERFERENCE_MAX_DB = -20.0
MIN_REST_SECONDS = 0.5
REST_GUARD_SECONDS = 0.12  # the same tolerance the off-score silence gate allows
MAX_STEM_BYTES = 16 * 1024 * 1024
_DB_CAP = 100.0
_REPORT_SCHEMA = "rocksmith-bass-stem-grade/v1"


class StemGradeError(KnownTruthError):
    """The candidate stem or fixture cannot be graded; nothing is scored."""


def _pcm(data: bytes) -> array:
    samples = array("h")
    samples.frombytes(data)
    if sys.byteorder != "little":
        samples.byteswap()
    return samples


def read_stem(path: Path, *, frames: int) -> array:
    """Read a mono 16-bit WAV on the fixture clock; refuse anything else."""
    path = Path(path).expanduser().resolve()
    try:
        if path.stat().st_size > MAX_STEM_BYTES:
            raise StemGradeError("Candidate stem is larger than the 16 MiB bound")
        with wave.open(str(path), "rb") as audio:
            layout = (audio.getnchannels(), audio.getsampwidth(), audio.getframerate())
            if layout != (1, 2, SAMPLE_RATE):
                raise StemGradeError(
                    f"Candidate stem must be mono 16-bit {SAMPLE_RATE} Hz PCM, got {layout}"
                )
            if audio.getnframes() != frames:
                raise StemGradeError(
                    f"Candidate stem has {audio.getnframes()} frames; the fixture has {frames}"
                )
            payload = audio.readframes(frames)
            if len(payload) != frames * 2:
                raise StemGradeError(
                    f"Candidate stem is truncated: {len(payload) // 2} of {frames} frames decode"
                )
            return _pcm(payload)
    except (wave.Error, EOFError, OSError) as exc:
        raise StemGradeError("Candidate stem is not a readable PCM WAV file") from exc


def _dot(a: array, b: array) -> float:
    return sum(map(mul, a, b))


def _db(ratio: float) -> float:
    if ratio <= 0:
        return -_DB_CAP
    return max(-_DB_CAP, min(_DB_CAP, 10 * log10(ratio)))


def _orthonormal(vectors: list[array]) -> list[array]:
    """Gram-Schmidt in the given order: guitar and drums are made orthogonal to the Bass."""
    basis: list[array] = []
    for vector in vectors:
        work = array("d", vector)
        for unit in basis:
            projection = _dot(work, unit)
            work = array(
                "d", (w - projection * u for w, u in zip(work, unit, strict=True))
            )
        norm = sqrt(_dot(work, work))
        if norm == 0:
            raise StemGradeError("Reference stems are not linearly independent")
        basis.append(array("d", (w / norm for w in work)))
    return basis


def _rest_windows(truth: dict[str, object]) -> list[tuple[int, int]]:
    spans = sorted(
        (
            float(n["onset_seconds"]),
            float(n["onset_seconds"]) + float(n["duration_seconds"]),
        )
        for n in truth["bass_notes"]  # type: ignore[attr-defined]
    )
    windows: list[tuple[int, int]] = []
    for (_, end), (start, _) in zip(spans, spans[1:], strict=False):
        if start - end >= MIN_REST_SECONDS:
            windows.append(
                (
                    round((end + REST_GUARD_SECONDS) * SAMPLE_RATE),
                    round((start - REST_GUARD_SECONDS) * SAMPLE_RATE),
                )
            )
    return windows


def _rms(samples: array, start: int, end: int) -> float:
    window = samples[start:end]
    return sqrt(_dot(window, window) / len(window)) if len(window) else 0.0


def grade_bass_stem(fixture_dir: Path, stem_path: Path) -> dict[str, object]:
    """Score one candidate Bass stem; the verdict is PASS only if every gate holds."""
    _wav, truth = load_verified_truth(fixture_dir)
    if truth.get("profile") != MIX_PROFILE:
        raise StemGradeError(f"Stem grading needs the {MIX_PROFILE} fixture")
    reference = {
        name: _pcm_from_wav(render_stem_wav(name))
        for name in ("bass", "guitar", "drums")
    }
    candidate = read_stem(stem_path, frames=len(reference["bass"]))
    if not _dot(candidate, candidate):
        raise StemGradeError("Candidate stem is silent")

    unit_bass, unit_guitar, unit_drums = _orthonormal(
        [reference["bass"], reference["guitar"], reference["drums"]]
    )
    c_bass = _dot(candidate, unit_bass)
    c_guitar = _dot(candidate, unit_guitar)
    c_drums = _dot(candidate, unit_drums)
    total = _dot(candidate, candidate)
    target = c_bass * c_bass if c_bass > 0 else 0.0
    si_sdr = _db(target / max(total - target, 1e-12)) if target else -_DB_CAP
    interference = (
        _DB_CAP
        if not target
        else _db((c_guitar * c_guitar + c_drums * c_drums) / target)
    )

    rests = _rest_windows(truth)
    if not rests:
        raise StemGradeError(
            "The fixture has no Bass rest long enough to measure leakage"
        )
    rest_level = sqrt(
        sum(_rms(candidate, a, b) ** 2 * (b - a) for a, b in rests)
        / sum(b - a for a, b in rests)
    )
    notes = [
        (
            round(float(n["onset_seconds"]) * SAMPLE_RATE),
            round(
                (float(n["onset_seconds"]) + float(n["duration_seconds"])) * SAMPLE_RATE
            ),
        )
        for n in truth["bass_notes"]  # type: ignore[attr-defined]
    ]
    note_level = sqrt(
        sum(_rms(candidate, a, b) ** 2 * (b - a) for a, b in notes)
        / sum(b - a for a, b in notes)
    )
    if not note_level:
        rest_leakage = _DB_CAP
    elif not rest_level:
        rest_leakage = -_DB_CAP
    else:
        rest_leakage = max(-_DB_CAP, min(_DB_CAP, 20 * log10(rest_level / note_level)))

    reasons: list[str] = []
    if not target:
        reasons.append("STEM_BASS_ABSENT")
    if si_sdr < SI_SDR_MIN_DB:
        reasons.append("STEM_SI_SDR_BELOW_12_DB")
    if rest_leakage > REST_LEAKAGE_MAX_DB:
        reasons.append("STEM_REST_LEAKAGE_ABOVE_MINUS_25_DB")
    if interference > INTERFERENCE_MAX_DB:
        reasons.append("STEM_NON_BASS_INTERFERENCE_ABOVE_MINUS_20_DB")
    return {
        "schema": _REPORT_SCHEMA,
        "profile": MIX_PROFILE,
        "scope": "SYNTHETIC_FIXTURE_ONLY",
        "separator_model_quality_proven": False,
        "real_song_accuracy_proven": False,
        "si_sdr_db": round(si_sdr, 2),
        "rest_leakage_db": round(rest_leakage, 2),
        "non_bass_interference_db": round(interference, 2),
        "thresholds": {
            "si_sdr_min_db": SI_SDR_MIN_DB,
            "rest_leakage_max_db": REST_LEAKAGE_MAX_DB,
            "non_bass_interference_max_db": INTERFERENCE_MAX_DB,
        },
        "rest_windows": len(rests),
        "failure_reasons": reasons,
        "verdict": "PASS" if not reasons else "FAIL",
    }


def _pcm_from_wav(data: bytes) -> array:
    import io

    with wave.open(io.BytesIO(data), "rb") as audio:
        return _pcm(audio.readframes(audio.getnframes()))


def write_stem_report(report: dict[str, object], out_path: Path) -> Path:
    out_path = Path(out_path).expanduser().resolve()
    refuse_output_inside_repository_checkout(out_path)
    if out_path.suffix.lower() != ".json":
        raise StemGradeError("Stem grade report must be a .json file")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return out_path
