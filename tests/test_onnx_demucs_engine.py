"""HT-Demucs ONNX engine plumbing with an injected fake session: no model, no network.

Nothing here proves separation quality. The oracle session returns the exactly rendered
isolated Bass of the synthetic mixture, so these tests show that chunking, overlap-add,
sample-clock handling, admission and the stem grader fit together.
"""

from __future__ import annotations

from array import array
import json
from pathlib import Path
from types import SimpleNamespace
import wave

import numpy as np
import pytest

from rocksmith_cdlc_generator import onnx_demucs
from rocksmith_cdlc_generator.auto_cdlc_stem_grade import grade_bass_stem
from rocksmith_cdlc_generator.auto_cdlc_truth import SAMPLE_RATE
from rocksmith_cdlc_generator.auto_cdlc_truth_mix import generate_mixed_truth, render_stem_wav
from rocksmith_cdlc_generator.bass_separator_admission import inspect_bass_separator_readiness
from rocksmith_cdlc_generator.hashing import sha256_file
from rocksmith_cdlc_generator.onnx_demucs import (
    SEGMENT_FRAMES,
    OnnxDemucsError,
    read_pcm16_wav,
    separate_bass_samples,
    write_pcm16_wav,
)
from rocksmith_cdlc_generator.stems import StemSeparationError, separate_project_bass

STRIDE = int(SEGMENT_FRAMES * (1.0 - onnx_demucs.OVERLAP_FRACTION))


def _identity_bass(calls: list[int] | None = None):
    """A session that returns its input as the Bass stem and silence elsewhere."""

    def run(segment: np.ndarray) -> np.ndarray:
        if calls is not None:
            calls.append(1)
        out = np.zeros((1, 4, 2, SEGMENT_FRAMES), dtype=np.float32)
        out[0, onnx_demucs.BASS_INDEX] = segment[0]
        return out

    return run


def _tone(frames: int, channels: int = 2) -> np.ndarray:
    t = np.arange(frames, dtype=np.float32) / SAMPLE_RATE
    wave_ = (0.5 * np.sin(2 * np.pi * 110 * t)).astype(np.float32)
    return np.stack([wave_ * (1.0 if c == 0 else 0.5) for c in range(channels)])


@pytest.mark.parametrize(
    "frames", [1, 1000, SEGMENT_FRAMES - 1, SEGMENT_FRAMES, SEGMENT_FRAMES + 1, STRIDE * 2 + 5000]
)
def test_overlap_add_reproduces_the_input_clock_exactly(frames: int) -> None:
    mix = _tone(frames)
    estimate = separate_bass_samples(mix, _identity_bass())
    assert estimate.shape == mix.shape
    assert np.allclose(estimate, mix, atol=1e-5)


def test_the_segment_count_matches_the_stride() -> None:
    calls: list[int] = []
    separate_bass_samples(_tone(STRIDE * 3), _identity_bass(calls))
    assert len(calls) == 3
    calls.clear()
    separate_bass_samples(_tone(SEGMENT_FRAMES), _identity_bass(calls))
    assert len(calls) == 1


def test_a_mono_input_comes_back_mono_and_stereo_stays_stereo() -> None:
    mono = _tone(5000, channels=1)
    assert separate_bass_samples(mono, _identity_bass()).shape == (1, 5000)
    assert np.allclose(separate_bass_samples(mono, _identity_bass()), mono, atol=1e-5)
    assert separate_bass_samples(_tone(5000), _identity_bass()).shape == (2, 5000)


def test_only_the_bass_stem_is_used() -> None:
    def drums_only(segment: np.ndarray) -> np.ndarray:
        out = np.zeros((1, 4, 2, SEGMENT_FRAMES), dtype=np.float32)
        out[0, 0] = segment[0]
        return out

    assert not np.any(separate_bass_samples(_tone(3000), drums_only))


@pytest.mark.parametrize(
    ("bad", "code"),
    [
        (np.zeros((1, 4, 2, 100), dtype=np.float32), "ONNX_DEMUCS_OUTPUT_SHAPE_UNEXPECTED"),
        (np.zeros((1, 2, 2, SEGMENT_FRAMES), dtype=np.float32), "ONNX_DEMUCS_OUTPUT_SHAPE_UNEXPECTED"),
        (np.full((1, 4, 2, SEGMENT_FRAMES), np.nan, dtype=np.float32), "ONNX_DEMUCS_OUTPUT_NOT_FINITE"),
        (np.full((1, 4, 2, SEGMENT_FRAMES), np.inf, dtype=np.float32), "ONNX_DEMUCS_OUTPUT_NOT_FINITE"),
    ],
)
def test_a_malformed_model_output_is_refused_with_a_stable_code(bad: np.ndarray, code: str) -> None:
    with pytest.raises(OnnxDemucsError, match=code):
        separate_bass_samples(_tone(3000), lambda _segment: bad)


def _write_wav(path: Path, samples: list[int] | array, *, rate: int = SAMPLE_RATE, channels: int = 1) -> Path:
    with wave.open(str(path), "wb") as out:
        out.setnchannels(channels)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(array("h", samples).tobytes())
    return path


def test_wav_round_trip_keeps_length_channels_and_values(tmp_path: Path) -> None:
    mix = _tone(4000, channels=2)
    path = tmp_path / "x.wav"
    write_pcm16_wav(path, mix)
    back, channels = read_pcm16_wav(path)
    assert channels == 2 and back.shape == mix.shape
    assert np.allclose(back, mix, atol=1.0 / 32768)


def test_input_off_the_model_clock_is_refused(tmp_path: Path) -> None:
    path = _write_wav(tmp_path / "x.wav", [1] * 100, rate=22050)
    with pytest.raises(OnnxDemucsError, match="ONNX_DEMUCS_REQUIRES_44100_HZ"):
        read_pcm16_wav(path)


@pytest.mark.parametrize(("channels", "width"), [(3, 2), (1, 1)])
def test_input_that_is_not_16_bit_mono_or_stereo_is_refused(
    tmp_path: Path, channels: int, width: int
) -> None:
    path = tmp_path / "odd.wav"
    with wave.open(str(path), "wb") as out:
        out.setnchannels(channels)
        out.setsampwidth(width)
        out.setframerate(SAMPLE_RATE)
        out.writeframes(bytes(channels * width * 50))
    with pytest.raises(OnnxDemucsError, match="REQUIRES_PCM16_MONO_OR_STEREO"):
        read_pcm16_wav(path)


def test_input_longer_than_the_pilot_bound_and_junk_are_refused(tmp_path: Path) -> None:
    long = _write_wav(tmp_path / "long.wav", [0] * int(SAMPLE_RATE * 46))
    with pytest.raises(OnnxDemucsError, match="LENGTH_UNSUPPORTED"):
        read_pcm16_wav(long)
    junk = tmp_path / "junk.wav"
    junk.write_bytes(b"nope")
    with pytest.raises(OnnxDemucsError, match="NOT_PCM_WAV"):
        read_pcm16_wav(junk)


def test_a_truncated_payload_with_an_intact_header_is_refused(tmp_path: Path) -> None:
    path = _write_wav(tmp_path / "x.wav", [5] * 2000)
    path.write_bytes(path.read_bytes()[:-1000])
    with pytest.raises(OnnxDemucsError, match="TRUNCATED|NOT_PCM_WAV"):
        read_pcm16_wav(path)


def test_without_onnxruntime_the_default_session_refuses_cleanly(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import builtins

    real_import = builtins.__import__

    def deny(name: str, *args: object, **kwargs: object):
        if name == "onnxruntime":
            raise ImportError("blocked for the test")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", deny)
    with pytest.raises(OnnxDemucsError, match="ONNXRUNTIME_NOT_INSTALLED"):
        onnx_demucs.load_cpu_session(tmp_path / "m.onnx")


# --- end to end on the synthetic known-truth mixture ------------------------------------


class _OracleSession:
    """Returns the exactly rendered stems for each call, indexed by segment position."""

    def __init__(self, bass_as_mix: bool = False) -> None:
        self.stems = {
            name: read_pcm16_wav_from_bytes(render_stem_wav(name)) for name in ("bass", "guitar", "drums")
        }
        self.calls = 0
        self.bass_as_mix = bass_as_mix

    def __call__(self, _segment: np.ndarray) -> np.ndarray:
        start = self.calls * STRIDE
        self.calls += 1
        out = np.zeros((1, 4, 2, SEGMENT_FRAMES), dtype=np.float32)
        pieces = {
            name: samples[start : start + SEGMENT_FRAMES] for name, samples in self.stems.items()
        }
        bass = pieces["bass"] if not self.bass_as_mix else sum(pieces.values())
        out[0, onnx_demucs.BASS_INDEX, :, : len(bass)] = bass
        return out


def read_pcm16_wav_from_bytes(data: bytes) -> np.ndarray:
    import io

    with wave.open(io.BytesIO(data), "rb") as audio:
        pcm = np.frombuffer(audio.readframes(audio.getnframes()), dtype="<i2")
    return pcm.astype(np.float32) / 32768.0


def _fixture(tmp_path: Path) -> Path:
    folder = tmp_path / "fixture"
    generate_mixed_truth(folder)
    return folder


def test_the_oracle_session_through_the_full_pipeline_passes_the_stem_grader(tmp_path: Path) -> None:
    folder = _fixture(tmp_path)
    out = tmp_path / "bass.wav"
    onnx_demucs.separate_wav_to_bass_wav(
        folder / "original_synthetic.wav", out, lambda _p: _OracleSession(), tmp_path / "unused.onnx"
    )
    report = grade_bass_stem(folder, out)
    assert report["verdict"] == "PASS", report


def test_a_session_that_returns_the_unseparated_mix_fails_the_stem_grader(tmp_path: Path) -> None:
    folder = _fixture(tmp_path)
    out = tmp_path / "bass.wav"
    onnx_demucs.separate_wav_to_bass_wav(
        folder / "original_synthetic.wav",
        out,
        lambda _p: _OracleSession(bass_as_mix=True),
        tmp_path / "unused.onnx",
    )
    report = grade_bass_stem(folder, out)
    assert report["verdict"] == "FAIL" and report["failure_reasons"]


# --- admission and the project-level entry point -------------------------------------------


@pytest.fixture
def ready(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    project = tmp_path / "song"
    (project / "audio").mkdir(parents=True)
    _write_wav(project / "audio" / "normalized.wav", [100, -100] * 2000)
    cache = tmp_path / "models"
    cache.mkdir()
    model = cache / "demucs.onnx"
    model.write_bytes(b"synthetic-model-bytes")
    (cache / "manifest.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "model_filename": model.name,
                "files": [
                    {
                        "path": model.name,
                        "sha256": sha256_file(model),
                        "size_bytes": model.stat().st_size,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    admission = "rocksmith_cdlc_generator.bass_separator_admission"
    monkeypatch.setattr(f"{admission}.available_memory_gib", lambda: 10.0)
    monkeypatch.setattr(
        f"{admission}.shutil.disk_usage", lambda _p: SimpleNamespace(free=20 * 1024**3)
    )
    monkeypatch.setattr(f"{admission}.importlib.util.find_spec", lambda _n: object())
    monkeypatch.setattr(
        "rocksmith_cdlc_generator.stems.inspect_host_concurrency",
        lambda: SimpleNamespace(admitted=True, code="OK"),
    )
    return project, cache, model


def _kwargs(cache: Path, model: Path, **extra: object) -> dict:
    return dict(
        model_filename=model.name,
        model_file_dir=cache,
        model_manifest_path=cache / "manifest.json",
        expected_model_sha256=sha256_file(model),
        model_rights_confirmed=True,
        **extra,
    )


def test_onnx_runtime_missing_blocks_admission(ready, monkeypatch: pytest.MonkeyPatch) -> None:
    project, cache, model = ready
    monkeypatch.setattr(
        "rocksmith_cdlc_generator.bass_separator_admission.importlib.util.find_spec", lambda _n: None
    )
    report = inspect_bass_separator_readiness(project, runtime="onnx-demucs", **_kwargs(cache, model))
    assert not report.admitted and report.code == "ONNXRUNTIME_NOT_INSTALLED"


def test_the_onnx_engine_is_admitted_only_with_every_gate_met(ready) -> None:
    project, cache, model = ready
    report = inspect_bass_separator_readiness(project, runtime="onnx-demucs", **_kwargs(cache, model))
    assert report.admitted


def test_the_onnx_engine_still_enforces_the_ram_floor(ready, monkeypatch: pytest.MonkeyPatch) -> None:
    project, cache, model = ready
    monkeypatch.setattr(
        "rocksmith_cdlc_generator.bass_separator_admission.available_memory_gib", lambda: 3.0
    )
    report = inspect_bass_separator_readiness(project, runtime="onnx-demucs", **_kwargs(cache, model))
    assert not report.admitted and report.code == "INSUFFICIENT_AVAILABLE_PHYSICAL_RAM"


def test_unknown_runtime_and_wrong_model_type_are_blocked(ready) -> None:
    project, cache, model = ready
    assert (
        inspect_bass_separator_readiness(project, runtime="mystery", **_kwargs(cache, model)).code
        == "UNKNOWN_SEPARATOR_RUNTIME"
    )
    ckpt = cache / "demucs.ckpt"
    ckpt.write_bytes(b"x")
    wrong = dict(_kwargs(cache, model), model_filename=ckpt.name, expected_model_sha256=sha256_file(ckpt))
    assert (
        inspect_bass_separator_readiness(project, runtime="onnx-demucs", **wrong).code
        == "ONNX_DEMUCS_REQUIRES_ONNX_MODEL"
    )


def test_separate_project_bass_writes_a_hash_bound_stem_and_receipt(ready) -> None:
    project, cache, model = ready
    artifact = separate_project_bass(
        project,
        model=model.name,
        model_file_dir=cache,
        model_manifest_path=cache / "manifest.json",
        expected_model_sha256=sha256_file(model),
        model_rights_confirmed=True,
        execute=True,
        engine="onnx-demucs",
        onnx_session_factory=lambda _p: _identity_bass(),
    )
    assert artifact.engine == "onnx-demucs"
    stem = project / "stems" / "bass.wav"
    receipt = json.loads((project / "stems" / "bass.json").read_text(encoding="utf-8"))
    assert receipt["engine"] == "onnx-demucs" and receipt["output_sha256"] == sha256_file(stem)
    assert receipt["model_sha256"] == sha256_file(model)
    assert receipt["network_isolation_proven"] is False
    with wave.open(str(stem), "rb") as out, wave.open(
        str(project / "audio" / "normalized.wav"), "rb"
    ) as src:
        assert out.getparams()[:4] == src.getparams()[:4]


def test_directml_is_refused_for_the_onnx_engine(ready) -> None:
    project, cache, model = ready
    with pytest.raises(StemSeparationError, match="DIRECTML_NOT_SUPPORTED"):
        separate_project_bass(
            project,
            model=model.name,
            use_directml=True,
            model_file_dir=cache,
            model_manifest_path=cache / "manifest.json",
            expected_model_sha256=sha256_file(model),
            model_rights_confirmed=True,
            execute=True,
            engine="onnx-demucs",
            onnx_session_factory=lambda _p: _identity_bass(),
        )


def test_a_model_failure_leaves_no_partial_stem(ready) -> None:
    project, cache, model = ready

    def broken(_p: Path):
        raise OnnxDemucsError("ONNX_MODEL_LOAD_FAILED")

    with pytest.raises(StemSeparationError, match="ONNX_MODEL_LOAD_FAILED"):
        separate_project_bass(
            project,
            model=model.name,
            model_file_dir=cache,
            model_manifest_path=cache / "manifest.json",
            expected_model_sha256=sha256_file(model),
            model_rights_confirmed=True,
            execute=True,
            engine="onnx-demucs",
            onnx_session_factory=broken,
        )
    assert not (project / "stems" / "bass.wav").exists()


def test_the_core_package_still_imports_without_numpy() -> None:
    import subprocess
    import sys

    code = (
        "import sys; sys.modules['numpy'] = None; "
        "import rocksmith_cdlc_generator.stems, rocksmith_cdlc_generator.cli, "
        "rocksmith_cdlc_generator.onnx_demucs; print('ok')"
    )
    src = str(Path(__file__).resolve().parents[1] / "src")
    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        env={"PYTHONPATH": src, "SYSTEMROOT": __import__("os").environ.get("SYSTEMROOT", "")},
        check=False,
    )
    assert result.stdout.strip() == "ok", result.stderr


# --- review fixes: enforced timeout, translated runtime errors, worker contract -------------------


def _fake_onnxruntime(monkeypatch: pytest.MonkeyPatch, *, load_error: bool = False, run_error: bool = False):
    seen: dict[str, object] = {}

    class Options:
        log_severity_level = 0

    class Session:
        def __init__(self, path: str, sess_options: object = None, providers: list[str] | None = None) -> None:
            if load_error:
                raise RuntimeError("C:/private/path failed")
            seen["providers"] = providers

        def run(self, names: list[str], feed: dict) -> list[np.ndarray]:
            if run_error:
                raise RuntimeError("C:/private/path out of memory")
            seen["feed_keys"] = list(feed)
            return [np.zeros((1, 4, 2, SEGMENT_FRAMES), dtype=np.float32)]

    monkeypatch.setitem(
        __import__("sys").modules,
        "onnxruntime",
        SimpleNamespace(SessionOptions=Options, InferenceSession=Session),
    )
    return seen


def test_the_session_uses_only_the_cpu_provider_and_the_published_tensor_names(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen = _fake_onnxruntime(monkeypatch)
    run = onnx_demucs.load_cpu_session(tmp_path / "m.onnx")
    assert run(np.zeros((1, 2, SEGMENT_FRAMES), dtype=np.float32)).shape == (1, 4, 2, SEGMENT_FRAMES)
    assert seen["providers"] == ["CPUExecutionProvider"] and seen["feed_keys"] == ["mix"]


def test_load_and_inference_failures_become_stable_codes_without_private_paths(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _fake_onnxruntime(monkeypatch, load_error=True)
    with pytest.raises(OnnxDemucsError) as loaded:
        onnx_demucs.load_cpu_session(tmp_path / "m.onnx")
    assert str(loaded.value) == "ONNX_MODEL_LOAD_FAILED"
    _fake_onnxruntime(monkeypatch, run_error=True)
    run = onnx_demucs.load_cpu_session(tmp_path / "m.onnx")
    with pytest.raises(OnnxDemucsError) as ran:
        run(np.zeros((1, 2, SEGMENT_FRAMES), dtype=np.float32))
    assert str(ran.value) == "ONNX_INFERENCE_FAILED" and "private" not in str(ran.value)


def test_the_worker_writes_the_stem_and_exits_zero(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    source = _write_wav(tmp_path / "in.wav", [100, -100] * 500)
    monkeypatch.setattr(onnx_demucs, "load_cpu_session", lambda _p: _identity_bass())
    assert onnx_demucs.main([str(source), str(tmp_path / "out.wav"), "m.onnx"]) == 0
    assert (tmp_path / "out.wav").is_file()


def test_the_worker_prints_only_a_stable_code_on_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = _write_wav(tmp_path / "in.wav", [1] * 100, rate=22050)
    assert onnx_demucs.main([str(source), str(tmp_path / "o.wav"), "m.onnx"]) == 3
    assert capsys.readouterr().out.strip() == "ONNX_DEMUCS_REQUIRES_44100_HZ"
    assert onnx_demucs.main(["only-one-argument"]) == 2


def _separator(ready_cache: Path, model: Path, command: list[str], timeout: int):
    from rocksmith_cdlc_generator.stems import OnnxDemucsBassStemSeparator

    sep = OnnxDemucsBassStemSeparator(
        model=model.name, model_file_dir=ready_cache, execution_authorized=True
    )
    sep.timeout_seconds = timeout
    sep._worker_command = lambda *_a: command  # type: ignore[method-assign]
    return sep


def test_a_hung_worker_is_killed_at_the_timeout(ready, tmp_path: Path) -> None:
    import sys
    import time

    project, cache, model = ready
    sep = _separator(cache, model, [sys.executable, "-c", "import time; time.sleep(120)"], 2)
    started = time.monotonic()
    with pytest.raises(StemSeparationError, match="LOCAL_SEPARATOR_TIMEOUT"):
        sep.separate(project / "audio" / "normalized.wav", tmp_path / "out.wav")
    assert time.monotonic() - started < 30
    assert not (tmp_path / "out.wav").exists()


def test_a_failing_worker_relays_only_a_stable_code(ready, tmp_path: Path) -> None:
    import sys

    project, cache, model = ready
    code = "import sys; print('ONNXRUNTIME_NOT_INSTALLED'); sys.exit(3)"
    sep = _separator(cache, model, [sys.executable, "-c", code], 60)
    with pytest.raises(StemSeparationError, match="^ONNXRUNTIME_NOT_INSTALLED$"):
        sep.separate(project / "audio" / "normalized.wav", tmp_path / "o.wav")
    noisy = "import sys; print('Traceback C:/private/song.wav failed'); sys.exit(1)"
    sep = _separator(cache, model, [sys.executable, "-c", noisy], 60)
    with pytest.raises(StemSeparationError, match="^LOCAL_SEPARATOR_PROCESS_FAILED$"):
        sep.separate(project / "audio" / "normalized.wav", tmp_path / "o.wav")


def test_the_default_engine_runs_the_worker_module_by_name(ready, tmp_path: Path) -> None:
    from rocksmith_cdlc_generator.stems import OnnxDemucsBassStemSeparator

    project, cache, model = ready
    sep = OnnxDemucsBassStemSeparator(model=model.name, model_file_dir=cache, execution_authorized=True)
    command = sep._worker_command(Path("a.wav"), Path("b.wav"), Path("m.onnx"))
    assert command[1:3] == ["-m", "rocksmith_cdlc_generator.onnx_demucs"] and sep.session_factory is None
