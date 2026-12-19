"""HT-Demucs ONNX Bass separation on the CPU: chunking, overlap-add and WAV I/O.

The model file is pinned and verified by the caller before this module runs; here
nothing is downloaded and only the CPU execution provider is ever requested (the
publisher reports wrong output on DirectML). The model takes one fixed 7.8 s stereo
44.1 kHz segment and returns the stems ``drums, bass, other, vocals``. Longer audio
is cut into overlapping segments and recombined with triangular weights, so every
output sample keeps the exact clock of the input: same rate, channel count and length.

The numerical session is injected, so the chunking and clock handling are tested
without a model. Passing the tests proves the plumbing only; it says nothing about
separation quality, which `auto_cdlc_stem_grade` measures on a known-truth mixture.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING
import wave

if TYPE_CHECKING:  # numpy is an optional runtime dependency, never imported at package load
    import numpy as np

SAMPLE_RATE_HZ = 44_100
SEGMENT_FRAMES = 343_980
STEM_ORDER = ("drums", "bass", "other", "vocals")
BASS_INDEX = STEM_ORDER.index("bass")
OVERLAP_FRACTION = 0.25
MAX_INPUT_SECONDS = 45.0

SessionRun = Callable[["np.ndarray"], "np.ndarray"]
SessionFactory = Callable[[Path], SessionRun]


class OnnxDemucsError(RuntimeError):
    """A stable, path-free reason code; never model logs or private paths."""


def _numpy():  # noqa: ANN202 - returns the optional module
    try:
        import numpy
    except ImportError as exc:
        raise OnnxDemucsError("NUMPY_NOT_INSTALLED") from exc
    return numpy


def load_cpu_session(model_path: Path) -> SessionRun:
    """Open the pinned model on the CPU provider only; refuse if onnxruntime is absent."""
    try:
        import onnxruntime  # type: ignore[import-not-found,unused-ignore]
    except ImportError as exc:
        raise OnnxDemucsError("ONNXRUNTIME_NOT_INSTALLED") from exc
    options = onnxruntime.SessionOptions()
    options.log_severity_level = 3
    try:
        session = onnxruntime.InferenceSession(
            str(model_path), sess_options=options, providers=["CPUExecutionProvider"]
        )
    except Exception as exc:  # noqa: BLE001 - library errors can carry private paths
        raise OnnxDemucsError("ONNX_MODEL_LOAD_FAILED") from exc

    def run(segment: "np.ndarray") -> "np.ndarray":
        try:
            return _numpy().asarray(session.run(["stems"], {"mix": segment})[0])
        except OnnxDemucsError:
            raise
        except Exception as exc:  # noqa: BLE001 - runtime errors can carry private paths
            raise OnnxDemucsError("ONNX_INFERENCE_FAILED") from exc

    return run


def read_pcm16_wav(path: Path) -> tuple["np.ndarray", int]:
    """Return samples as float32 (channels, frames) in [-1, 1) plus the channel count."""
    np = _numpy()
    try:
        with wave.open(str(path), "rb") as audio:
            channels, width, rate = (
                audio.getnchannels(),
                audio.getsampwidth(),
                audio.getframerate(),
            )
            frames = audio.getnframes()
            if rate != SAMPLE_RATE_HZ:
                raise OnnxDemucsError("ONNX_DEMUCS_REQUIRES_44100_HZ")
            if channels not in (1, 2) or width != 2 or audio.getcomptype() != "NONE":
                raise OnnxDemucsError("ONNX_DEMUCS_REQUIRES_PCM16_MONO_OR_STEREO")
            if frames <= 0 or frames / rate > MAX_INPUT_SECONDS:
                raise OnnxDemucsError("ONNX_DEMUCS_INPUT_LENGTH_UNSUPPORTED")
            payload = audio.readframes(frames)
    except (wave.Error, EOFError, OSError) as exc:
        raise OnnxDemucsError("ONNX_DEMUCS_INPUT_NOT_PCM_WAV") from exc
    if len(payload) != frames * channels * width:
        raise OnnxDemucsError("ONNX_DEMUCS_INPUT_TRUNCATED")
    pcm = np.frombuffer(payload, dtype="<i2").astype(np.float32) / 32768.0
    return pcm.reshape(frames, channels).T.copy(), channels


def write_pcm16_wav(path: Path, samples: "np.ndarray") -> None:
    """Write float32 (channels, frames) as 16-bit PCM at the fixture rate, clipped."""
    np = _numpy()
    pcm = np.clip(np.rint(samples.T * 32768.0), -32768, 32767).astype("<i2")
    with wave.open(str(path), "wb") as out:
        out.setnchannels(samples.shape[0])
        out.setsampwidth(2)
        out.setframerate(SAMPLE_RATE_HZ)
        out.writeframes(pcm.tobytes())


def separate_bass_samples(mix: "np.ndarray", run: SessionRun) -> "np.ndarray":
    """Bass estimate for float32 ``mix`` (channels, frames); same shape as the input."""
    np = _numpy()
    channels, frames = mix.shape
    stereo = np.repeat(mix, 2, axis=0) if channels == 1 else mix
    if stereo.shape[0] != 2 or frames <= 0:
        raise OnnxDemucsError("ONNX_DEMUCS_INPUT_SHAPE_INVALID")
    stride = int(SEGMENT_FRAMES * (1.0 - OVERLAP_FRACTION))
    ramp = np.arange(SEGMENT_FRAMES)
    weights = (np.minimum(ramp + 1, SEGMENT_FRAMES - ramp) / (SEGMENT_FRAMES / 2.0)).astype(
        np.float32
    )
    accumulated = np.zeros((2, frames), dtype=np.float32)
    weight_sum = np.zeros(frames, dtype=np.float32)
    start = 0
    while True:
        chunk = stereo[:, start : start + SEGMENT_FRAMES]
        valid = chunk.shape[1]
        padded = np.zeros((1, 2, SEGMENT_FRAMES), dtype=np.float32)
        padded[0, :, :valid] = chunk
        result = np.asarray(run(padded))
        if result.shape != (1, len(STEM_ORDER), 2, SEGMENT_FRAMES):
            raise OnnxDemucsError("ONNX_DEMUCS_OUTPUT_SHAPE_UNEXPECTED")
        bass = result[0, BASS_INDEX].astype(np.float32, copy=False)
        if not np.isfinite(bass).all():
            raise OnnxDemucsError("ONNX_DEMUCS_OUTPUT_NOT_FINITE")
        accumulated[:, start : start + valid] += bass[:, :valid] * weights[:valid]
        weight_sum[start : start + valid] += weights[:valid]
        if start + SEGMENT_FRAMES >= frames:
            break
        start += stride
    estimate = accumulated / weight_sum
    if channels == 1:
        return estimate.mean(axis=0, keepdims=True).astype(np.float32)
    return estimate


def separate_wav_to_bass_wav(
    source: Path, destination: Path, session_factory: SessionFactory, model_path: Path
) -> None:
    """Separate a normalized WAV into a Bass WAV on the identical sample clock."""
    mix, _channels = read_pcm16_wav(source)
    bass = separate_bass_samples(mix, session_factory(model_path))
    write_pcm16_wav(destination, bass)


def main(argv: list[str] | None = None) -> int:
    """Worker entry point: ``python -m rocksmith_cdlc_generator.onnx_demucs SRC DST MODEL``.

    Runs in a child process so the parent can enforce a wall-clock timeout and terminate
    it. On failure it prints only a stable reason code on stdout, never paths or logs.
    """
    import sys

    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 3:
        print("ONNX_DEMUCS_WORKER_USAGE")
        return 2
    source, destination, model = (Path(a) for a in args)
    try:
        separate_wav_to_bass_wav(source, destination, load_cpu_session, model)
    except OnnxDemucsError as exc:
        print(str(exc))
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
