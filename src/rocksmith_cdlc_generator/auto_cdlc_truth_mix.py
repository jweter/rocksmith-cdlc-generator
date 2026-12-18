"""Deterministic bass + guitar + drums mixture with sample-exact known truth.

The original known-truth fixture is a bass line plus a click. A real song is a
band: guitar sits in the bass register and drums keep hitting through every
bass rest. This profile renders the same bass line and beat grid, then mixes in
copyright-free guitar and drums so an engine has to find the bass *inside* the
mix. The bass truth is identical to the original fixture, so the same grading
gates apply and results stay comparable.

Guitar and drum events are recorded in the truth sidecar. They are not scored
as notes. They exist so a bass prediction that actually followed the guitar or
the drums can be named as such. This grades a synthetic fixture only; it is not
real-song accuracy and not Rocksmith gameplay.
"""

from __future__ import annotations

from array import array
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
import json
from math import exp, pi, sin
from pathlib import Path
import sys
import wave

from .auto_cdlc_truth import (
    FRAMES_PER_BEAT,
    SAMPLE_RATE,
    KnownTruthError,
    _canonical_events,
    canonical_truth,
    verify_known_truth,
)
from .corpus_differential_harness import refuse_output_inside_repository_checkout

MIX_PROFILE = "bass-guitar-drums-mix-v1"

# Guitar roots overlap the bass register on purpose (52 and 55 are bass pitches
# one octave up), so the guitar can be mistaken for bass at the same pitch.
GUITAR_ROOTS = (52, 55, 57, 59)
GUITAR_FIFTH = 7
GUITAR_SECONDS = 0.30
_INT16_MAX = 32767


def _guitar_events() -> list[dict[str, object]]:
    beat_frames, _notes = _canonical_events()
    length = round(GUITAR_SECONDS * SAMPLE_RATE)
    return [
        {
            "onset_seconds": frame / SAMPLE_RATE,
            "duration_seconds": length / SAMPLE_RATE,
            "midi": GUITAR_ROOTS[i % len(GUITAR_ROOTS)] + interval,
        }
        for i, frame in enumerate(beat_frames)
        for interval in (0, GUITAR_FIFTH)
    ]


def _drum_events() -> list[dict[str, object]]:
    """Kick on beats 1 and 3, snare on 2 and 4, hat on every off-beat."""
    beat_frames, _notes = _canonical_events()
    hits: list[dict[str, object]] = []
    for i, frame in enumerate(beat_frames):
        hits.append(
            {
                "onset_seconds": frame / SAMPLE_RATE,
                "kind": "kick" if i % 2 == 0 else "snare",
            }
        )
        hits.append(
            {
                "onset_seconds": (frame + FRAMES_PER_BEAT // 2) / SAMPLE_RATE,
                "kind": "hat",
            }
        )
    return hits


def _noise(seed: int):
    """Tiny deterministic noise source; never the global random module."""
    state = (seed * 2654435761 + 12345) & 0x7FFFFFFF
    while True:
        state = (state * 1103515245 + 12345) & 0x7FFFFFFF
        yield state / 0x3FFFFFFF - 1.0


STEMS = ("bass", "guitar", "drums")


def _frame_count() -> int:
    beat_frames, _notes = _canonical_events()
    return beat_frames[-1] + 2 * SAMPLE_RATE


def _add_bass(mix: array) -> None:
    _beat_frames, notes = _canonical_events()
    for note in notes:  # the bass line, unchanged from the original fixture
        start = round(float(note["onset_seconds"]) * SAMPLE_RATE)
        length = round(float(note["duration_seconds"]) * SAMPLE_RATE)
        frequency = 440 * 2 ** ((int(note["midi"]) - 69) / 12)
        for pos in range(length):
            envelope = min(1.0, pos / (0.006 * SAMPLE_RATE)) * (1 - pos / length) ** 1.2
            phase = 2 * pi * frequency * pos / SAMPLE_RATE
            mix[start + pos] += 3300 * envelope * (sin(phase) + 0.25 * sin(2 * phase))


def _add_guitar(mix: array) -> None:
    for guitar in _guitar_events():
        start = round(float(guitar["onset_seconds"]) * SAMPLE_RATE)
        length = round(float(guitar["duration_seconds"]) * SAMPLE_RATE)
        frequency = 440 * 2 ** ((int(guitar["midi"]) - 69) / 12)
        for pos in range(length):
            envelope = min(1.0, pos / (0.004 * SAMPLE_RATE)) * (1 - pos / length) ** 1.5
            phase = 2 * pi * frequency * pos / SAMPLE_RATE
            mix[start + pos] += (
                1500
                * envelope
                * (sin(phase) + 0.5 * sin(2 * phase) + 0.33 * sin(3 * phase))
            )


def _add_drums(mix: array) -> None:
    for index, hit in enumerate(_drum_events()):
        start = round(float(hit["onset_seconds"]) * SAMPLE_RATE)
        kind = hit["kind"]
        noise = _noise(index)
        if kind == "kick":
            length = round(0.18 * SAMPLE_RATE)
            phase = 0.0
            for pos in range(length):
                phase += (
                    2 * pi * (45 + 70 * exp(-pos / (0.03 * SAMPLE_RATE))) / SAMPLE_RATE
                )
                mix[start + pos] += 9000 * (1 - pos / length) ** 2 * sin(phase)
        elif kind == "snare":
            length = round(0.14 * SAMPLE_RATE)
            for pos in range(length):
                envelope = 1 - pos / length
                tone = sin(2 * pi * 190 * pos / SAMPLE_RATE)
                mix[start + pos] += (
                    5000 * envelope**2 * next(noise) + 2500 * envelope * tone
                )
        else:
            length = round(0.04 * SAMPLE_RATE)
            previous = 0.0
            for pos in range(length):
                current = next(noise)
                mix[start + pos] += (
                    1800 * (1 - pos / length) ** 3 * (current - previous)
                )
                previous = current


_ADDERS = {"bass": _add_bass, "guitar": _add_guitar, "drums": _add_drums}


def _to_wav(mix: array) -> bytes:
    samples = array("h", [0]) * len(mix)
    for i, value in enumerate(mix):
        samples[i] = max(-_INT16_MAX - 1, min(_INT16_MAX, int(value)))
    if sys.byteorder != "little":
        samples.byteswap()
    handle = BytesIO()
    with wave.open(handle, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        wav.writeframes(samples.tobytes())
    return handle.getvalue()


@lru_cache(maxsize=1)
def _render_wav() -> bytes:
    mix = array("d", [0.0]) * _frame_count()
    for stem in STEMS:  # one accumulator, in this order: the mix bytes are fixed
        _ADDERS[stem](mix)
    return _to_wav(mix)


@lru_cache(maxsize=3)
def render_stem_wav(stem: str) -> bytes:
    """One instrument of the mix on its own: the exact reference a separator is graded on."""
    if stem not in _ADDERS:
        raise KnownTruthError(f"Unknown stem {stem!r}; expected one of {STEMS}")
    mix = array("d", [0.0]) * _frame_count()
    _ADDERS[stem](mix)
    return _to_wav(mix)


def mixed_truth(wav_sha256: str) -> dict[str, object]:
    truth = canonical_truth(wav_sha256)
    truth["profile"] = MIX_PROFILE
    truth["stems_in_mix"] = ["bass", "guitar", "drums"]
    truth["guitar_notes"] = _guitar_events()
    truth["drum_hits"] = _drum_events()
    return truth


def generate_mixed_truth(destination: Path) -> tuple[Path, Path]:
    """Create or verify identical mixture fixture files, never replace unrelated data."""
    destination = destination.expanduser().resolve()
    refuse_output_inside_repository_checkout(destination / "fixture.json")
    wav_content = _render_wav()
    metadata = (
        json.dumps(
            mixed_truth(sha256(wav_content).hexdigest()), indent=2, sort_keys=True
        )
        + "\n"
    )
    wav_path = destination / "original_synthetic.wav"
    truth_path = destination / "fixture.json"
    if wav_path.exists() and wav_path.read_bytes() != wav_content:
        raise KnownTruthError("Refusing to overwrite unrelated synthetic audio")
    if truth_path.exists() and truth_path.read_text(encoding="utf-8") != metadata:
        raise KnownTruthError("Refusing to overwrite unrelated truth metadata")
    destination.mkdir(parents=True, exist_ok=True)
    if not wav_path.exists():
        wav_path.write_bytes(wav_content)
    if not truth_path.exists():
        truth_path.write_text(metadata, encoding="utf-8")
    return wav_path, truth_path


def verify_mixed_truth(directory: Path) -> tuple[Path, dict[str, object]]:
    """Regenerate the mixture AND its event metadata; reject forged or edited files."""
    directory = directory.expanduser().resolve()
    wav_path = directory / "original_synthetic.wav"
    truth_path = directory / "fixture.json"
    if not wav_path.is_file() or not truth_path.is_file():
        raise KnownTruthError("Expected fixture.json and original_synthetic.wav")
    try:
        raw = json.loads(truth_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as exc:
        raise KnownTruthError("Invalid truth JSON") from exc
    expected_wav = _render_wav()
    expected = mixed_truth(sha256(expected_wav).hexdigest())
    if raw != expected:
        raise KnownTruthError(
            "Known-truth metadata differs from reproducible fixture specification"
        )
    if (
        wav_path.stat().st_size != len(expected_wav)
        or sha256(wav_path.read_bytes()).hexdigest() != expected["source_audio_sha256"]
    ):
        raise KnownTruthError(
            "Audio bytes differ from reproducible known-truth waveform"
        )
    return wav_path, expected


def load_verified_truth(directory: Path) -> tuple[Path, dict[str, object]]:
    """Verify a fixture folder under whichever known profile its sidecar names."""
    sidecar = Path(directory).expanduser().resolve() / "fixture.json"
    try:
        profile = json.loads(sidecar.read_text(encoding="utf-8")).get("profile")
    except (OSError, UnicodeError, ValueError, AttributeError):
        profile = None
    if profile == MIX_PROFILE:
        return verify_mixed_truth(directory)
    return verify_known_truth(directory)
