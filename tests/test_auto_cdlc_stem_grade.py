"""A separated Bass stem is graded against the known-truth mix: synthetic fixture only.

No separator, model or private audio is involved. Candidate stems are built here from the
exactly rendered instruments, so each failure mode is deliberate and measured.
"""

from __future__ import annotations

from array import array
import hashlib
import json
from pathlib import Path
import wave

import pytest

from rocksmith_cdlc_generator.auto_cdlc_stem_grade import (
    INTERFERENCE_MAX_DB,
    REST_LEAKAGE_MAX_DB,
    SI_SDR_MIN_DB,
    StemGradeError,
    _pcm_from_wav,
    grade_bass_stem,
    write_stem_report,
)
from rocksmith_cdlc_generator.auto_cdlc_truth import (
    SAMPLE_RATE,
    KnownTruthError,
    generate_known_truth,
)
from rocksmith_cdlc_generator.auto_cdlc_truth_cli import build_parser
from rocksmith_cdlc_generator.auto_cdlc_truth_mix import (
    _render_wav,
    generate_mixed_truth,
    render_stem_wav,
)

# Recorded from the mix fixture before the per-stem refactor: the mix bytes must not move.
MIX_WAV_SHA256 = "25ace93784c41794b7dd5acd1ea1698003a4ce775f1169b9b5c91c407ef8b358"


@pytest.fixture(scope="module")
def stems() -> dict[str, array]:
    return {
        name: _pcm_from_wav(render_stem_wav(name))
        for name in ("bass", "guitar", "drums")
    }


@pytest.fixture(scope="module")
def fixture_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("mix") / "fixture"
    generate_mixed_truth(folder)
    return folder


def _write(
    path: Path,
    samples: array | list[int],
    *,
    rate: int = SAMPLE_RATE,
    channels: int = 1,
) -> Path:
    with wave.open(str(path), "wb") as out:
        out.setnchannels(channels)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(array("h", samples).tobytes())
    return path


def _blend(
    stems: dict[str, array], guitar: float = 0.0, drums: float = 0.0
) -> list[int]:
    return [
        max(-32768, min(32767, int(b + guitar * g + drums * d)))
        for b, g, d in zip(stems["bass"], stems["guitar"], stems["drums"], strict=True)
    ]


def test_the_per_stem_refactor_did_not_change_the_mix_bytes() -> None:
    assert hashlib.sha256(_render_wav()).hexdigest() == MIX_WAV_SHA256


def test_the_three_stems_are_distinct_and_same_length(stems: dict[str, array]) -> None:
    assert len({len(s) for s in stems.values()}) == 1
    assert len({bytes(s) for s in stems.values()}) == 3
    with pytest.raises(KnownTruthError, match="Unknown stem"):
        render_stem_wav("vocals")


def test_the_isolated_bass_passes_with_every_gate_reported(
    fixture_dir: Path, stems: dict[str, array], tmp_path: Path
) -> None:
    stem_path = _write(tmp_path / "bass.wav", stems["bass"])
    report = grade_bass_stem(fixture_dir, stem_path)
    assert report["verdict"] == "PASS" and report["failure_reasons"] == []
    assert report["schema"] == "rocksmith-bass-stem-grade/v2"
    truth = json.loads((fixture_dir / "fixture.json").read_text(encoding="utf-8"))
    truth_digest = hashlib.sha256(
        json.dumps(truth, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    assert report["input_sha256"] == {
        "fixture_wav": MIX_WAV_SHA256,
        "fixture_truth_canonical_json": truth_digest,
        "candidate_stem_wav": hashlib.sha256(stem_path.read_bytes()).hexdigest(),
    }
    assert report["reference_stem_sha256"] == {
        name: hashlib.sha256(render_stem_wav(name)).hexdigest()
        for name in ("bass", "guitar", "drums")
    }
    assert report["si_sdr_db"] >= SI_SDR_MIN_DB  # type: ignore[operator]
    assert report["rest_leakage_db"] <= REST_LEAKAGE_MAX_DB  # type: ignore[operator]
    assert report["non_bass_interference_db"] <= INTERFERENCE_MAX_DB  # type: ignore[operator]
    assert report["scope"] == "SYNTHETIC_FIXTURE_ONLY"
    assert report["separator_model_quality_proven"] is False
    assert report["real_song_accuracy_proven"] is False
    assert report["rest_windows"] == 1


def test_candidate_digest_binds_scored_snapshot_even_if_path_is_replaced(
    fixture_dir: Path, stems: dict[str, array], tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from rocksmith_cdlc_generator import auto_cdlc_stem_grade as grader

    stem_path = _write(tmp_path / "candidate.wav", stems["bass"])
    original_digest = hashlib.sha256(stem_path.read_bytes()).hexdigest()
    original_orthonormal = grader._orthonormal

    def replace_before_scoring(vectors: list[array]) -> list[array]:
        _write(stem_path, stems["guitar"])
        return original_orthonormal(vectors)

    monkeypatch.setattr(grader, "_orthonormal", replace_before_scoring)
    report = grade_bass_stem(fixture_dir, stem_path)

    assert report["verdict"] == "PASS"
    assert report["input_sha256"] == {
        "fixture_wav": MIX_WAV_SHA256,
        "fixture_truth_canonical_json": hashlib.sha256(
            json.dumps(
                json.loads((fixture_dir / "fixture.json").read_text(encoding="utf-8")),
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest(),
        "candidate_stem_wav": original_digest,
    }
    assert hashlib.sha256(stem_path.read_bytes()).hexdigest() != original_digest


def test_a_quiet_but_clean_stem_is_not_punished_for_gain(
    fixture_dir: Path, stems: dict[str, array], tmp_path: Path
) -> None:
    quiet = [int(v * 0.1) for v in stems["bass"]]
    assert (
        grade_bass_stem(fixture_dir, _write(tmp_path / "quiet.wav", quiet))["verdict"]
        == "PASS"
    )


def test_slight_guitar_bleed_still_passes(
    fixture_dir: Path, stems: dict[str, array], tmp_path: Path
) -> None:
    report = grade_bass_stem(
        fixture_dir, _write(tmp_path / "s.wav", _blend(stems, guitar=0.01))
    )
    assert report["verdict"] == "PASS"


def test_the_unseparated_mix_fails_every_gate(
    fixture_dir: Path, stems: dict[str, array], tmp_path: Path
) -> None:
    report = grade_bass_stem(
        fixture_dir, _write(tmp_path / "mix.wav", _blend(stems, guitar=1.0, drums=1.0))
    )
    assert report["verdict"] == "FAIL"
    assert set(report["failure_reasons"]) == {  # type: ignore[arg-type]
        "STEM_SI_SDR_BELOW_12_DB",
        "STEM_REST_LEAKAGE_ABOVE_MINUS_25_DB",
        "STEM_NON_BASS_INTERFERENCE_ABOVE_MINUS_20_DB",
    }


@pytest.mark.parametrize("leak", ["guitar", "drums"])
def test_audible_guitar_or_drum_bleed_fails_even_when_sdr_is_acceptable(
    fixture_dir: Path, stems: dict[str, array], tmp_path: Path, leak: str
) -> None:
    samples = _blend(stems, **{leak: 0.2 if leak == "guitar" else 0.1})
    report = grade_bass_stem(fixture_dir, _write(tmp_path / f"{leak}.wav", samples))
    assert report["si_sdr_db"] >= SI_SDR_MIN_DB  # type: ignore[operator]
    assert report["verdict"] == "FAIL"
    assert "STEM_REST_LEAKAGE_ABOVE_MINUS_25_DB" in report["failure_reasons"]  # type: ignore[operator]
    assert "STEM_NON_BASS_INTERFERENCE_ABOVE_MINUS_20_DB" in report["failure_reasons"]  # type: ignore[operator]


def test_a_delayed_bass_stem_fails_on_si_sdr(
    fixture_dir: Path, stems: dict[str, array], tmp_path: Path
) -> None:
    delay = int(0.05 * SAMPLE_RATE)
    delayed = [0] * delay + list(stems["bass"][:-delay])
    report = grade_bass_stem(fixture_dir, _write(tmp_path / "late.wav", delayed))
    assert report["verdict"] == "FAIL"
    assert "STEM_SI_SDR_BELOW_12_DB" in report["failure_reasons"]  # type: ignore[operator]


def test_a_polarity_flipped_stem_is_reported_as_missing_bass(
    fixture_dir: Path, stems: dict[str, array], tmp_path: Path
) -> None:
    flipped = [-v for v in stems["bass"]]
    report = grade_bass_stem(fixture_dir, _write(tmp_path / "flip.wav", flipped))
    assert report["verdict"] == "FAIL"
    assert "STEM_BASS_ABSENT" in report["failure_reasons"]  # type: ignore[operator]


def test_a_stem_with_only_guitar_and_drums_fails(
    fixture_dir: Path, stems: dict[str, array], tmp_path: Path
) -> None:
    others = [
        max(-32768, min(32767, g + d))
        for g, d in zip(stems["guitar"], stems["drums"], strict=True)
    ]
    report = grade_bass_stem(fixture_dir, _write(tmp_path / "others.wav", others))
    assert report["verdict"] == "FAIL"
    assert set(report["failure_reasons"]) >= {  # type: ignore[arg-type]
        "STEM_SI_SDR_BELOW_12_DB",
        "STEM_REST_LEAKAGE_ABOVE_MINUS_25_DB",
        "STEM_NON_BASS_INTERFERENCE_ABOVE_MINUS_20_DB",
    }


@pytest.mark.parametrize(
    ("kwargs", "match"),
    [
        ({"rate": 22050}, "mono 16-bit"),
        ({"channels": 2}, "mono 16-bit"),
    ],
)
def test_a_stem_off_the_fixture_format_is_refused(
    fixture_dir: Path,
    stems: dict[str, array],
    tmp_path: Path,
    kwargs: dict[str, int],
    match: str,
) -> None:
    with pytest.raises(StemGradeError, match=match):
        grade_bass_stem(
            fixture_dir, _write(tmp_path / "x.wav", stems["bass"], **kwargs)
        )


def test_wrong_length_silent_and_unreadable_stems_are_refused(
    fixture_dir: Path, stems: dict[str, array], tmp_path: Path
) -> None:
    with pytest.raises(StemGradeError, match="frames"):
        grade_bass_stem(
            fixture_dir, _write(tmp_path / "short.wav", stems["bass"][:1000])
        )
    with pytest.raises(StemGradeError, match="silent"):
        grade_bass_stem(
            fixture_dir, _write(tmp_path / "zero.wav", [0] * len(stems["bass"]))
        )
    junk = tmp_path / "junk.wav"
    junk.write_bytes(b"not audio")
    with pytest.raises(StemGradeError, match="readable"):
        grade_bass_stem(fixture_dir, junk)
    with pytest.raises(StemGradeError, match="readable"):
        grade_bass_stem(fixture_dir, tmp_path / "missing.wav")


def test_a_truncated_payload_with_an_intact_header_is_refused(
    fixture_dir: Path, stems: dict[str, array], tmp_path: Path
) -> None:
    whole = _write(tmp_path / "bass.wav", stems["bass"])
    cut = tmp_path / "cut.wav"
    cut.write_bytes(whole.read_bytes()[:-SAMPLE_RATE * 2])  # drop the last second
    with pytest.raises(StemGradeError, match="truncated"):
        grade_bass_stem(fixture_dir, cut)


def test_the_original_fixture_and_edited_truth_are_refused(
    fixture_dir: Path, stems: dict[str, array], tmp_path: Path
) -> None:
    stem = _write(tmp_path / "bass.wav", stems["bass"])
    plain = tmp_path / "plain"
    generate_known_truth(plain)
    with pytest.raises(StemGradeError, match="bass-guitar-drums-mix-v1"):
        grade_bass_stem(plain, stem)
    copy = tmp_path / "edited"
    generate_mixed_truth(copy)
    sidecar = json.loads((copy / "fixture.json").read_text(encoding="utf-8"))
    sidecar["bass_notes"][0]["midi"] += 1
    (copy / "fixture.json").write_text(json.dumps(sidecar), encoding="utf-8")
    with pytest.raises(KnownTruthError):
        grade_bass_stem(copy, stem)


def test_the_report_is_written_as_json_outside_the_checkout(
    fixture_dir: Path, stems: dict[str, array], tmp_path: Path
) -> None:
    report = grade_bass_stem(fixture_dir, _write(tmp_path / "bass.wav", stems["bass"]))
    written = write_stem_report(report, tmp_path / "out" / "grade.json")
    assert json.loads(written.read_text(encoding="utf-8"))["verdict"] == "PASS"
    with pytest.raises(StemGradeError, match=".json"):
        write_stem_report(report, tmp_path / "grade.txt")


def test_cli_grade_stem_prints_the_verdict_and_sets_the_exit_code(
    fixture_dir: Path,
    stems: dict[str, array],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from rocksmith_cdlc_generator import auto_cdlc_truth_cli as cli

    parsed = build_parser().parse_args(
        [
            "grade-stem",
            "--fixture-dir",
            str(fixture_dir),
            "--stem",
            "s.wav",
            "--out",
            "o.json",
        ]
    )
    assert parsed.command == "grade-stem"
    good = _write(tmp_path / "bass.wav", stems["bass"])
    bad = _write(tmp_path / "mix.wav", _blend(stems, guitar=1.0, drums=1.0))
    for stem, code, word in ((good, 0, "PASS"), (bad, 2, "FAIL")):
        argv = [
            "cdlc-auto-cdlc-truth", "grade-stem", "--fixture-dir", str(fixture_dir),
            "--stem", str(stem), "--out", str(tmp_path / f"{word}.json"),
        ]  # fmt: skip
        import sys

        old = sys.argv
        sys.argv = argv
        try:
            with pytest.raises(SystemExit) as raised:
                cli.main()
        finally:
            sys.argv = old
        assert raised.value.code == code
        assert word in capsys.readouterr().out
