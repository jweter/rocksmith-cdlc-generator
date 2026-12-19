"""Synthetic comparison contracts. No separator, real model or private media is run."""
from __future__ import annotations

import json
from pathlib import Path
import shutil

import pytest

from rocksmith_cdlc_generator.auto_cdlc_truth import generate_known_truth, verify_known_truth
from rocksmith_cdlc_generator.bass_evidence_comparison import (
    BassEvidenceBenchmarkError,
    compare_bass_evidence_sources,
)
from rocksmith_cdlc_generator.hashing import sha256_file
from rocksmith_cdlc_generator.transcription import BassTranscription, NoteEvent


@pytest.fixture
def setup(tmp_path: Path):
    fixture = tmp_path / "known-truth"
    master, truth_file = generate_known_truth(fixture)
    project = tmp_path / "project"
    original = project / "audio" / "normalized.wav"
    original.parent.mkdir(parents=True)
    shutil.copyfile(master, original)
    output = project / "analysis" / "bass-source-comparison.json"
    return fixture, project, output


def _fake_notes(path: Path, truth: dict, *, confident: bool) -> BassTranscription:
    events = [
        NoteEvent(
            start=n["onset_seconds"], duration=n["duration_seconds"],
            midi=n["midi"], confidence=.97 if confident else .30,
            pitch_confidence=.97 if confident else .25,
            timing_confidence=.97 if confident else .20,
            review_required=not confident,
        ) for n in truth["bass_notes"]
    ]
    return BassTranscription(
        engine="synthetic-stand-in-NOT-real-pYIN",
        source_path=str(path),
        source_sha256=sha256_file(path), sample_rate_hz=44100,
        notes=events,
    )


def _prepared_sources(fixture: Path, project: Path) -> Path:
    original, _truth = verify_known_truth(fixture)
    master = project / "audio" / "normalized.wav"
    focus = project / "audio" / "derived" / "instrument_focus" / "prepared.wav"
    focus.parent.mkdir(parents=True)
    shutil.copyfile(original, focus)
    focus.with_suffix(".json").write_text(json.dumps({
        "parameters": {"role": "bass", "tuning_midi": [28,33,38,43],
                       "source_sha256": sha256_file(master)},
        "output_sha256": sha256_file(focus),
    }), encoding="utf-8")
    stem = project / "stems" / "bass.wav"
    stem.parent.mkdir(parents=True)
    shutil.copyfile(original, stem)
    (project / "stems" / "bass.json").write_text(json.dumps({
        "schema_version": 1, "instrument": "bass",
        "source_sha256": sha256_file(master),
        "output_sha256": sha256_file(stem),
        "engine": "synthetic-test", "model": "not-a-real-separator",
    }), encoding="utf-8")
    return focus


def test_readiness_never_imports_or_calls_transcriber(setup) -> None:
    fixture, project, out = setup
    def not_allowed(path: Path):
        raise AssertionError("Readiness must not load pYIN or another model")
    result = compare_bass_evidence_sources(
        fixture, project, out, transcriber=not_allowed
    )
    assert result["comparison_verdict"] == "READINESS_ONLY"
    assert result["resource_preflight"]["status"] == "READINESS_ONLY"
    assert result["source_results"]["original"]["status"] == "READY"
    assert result["source_results"]["focused"]["status"] == "UNAVAILABLE"
    assert result["source_results"]["stem"]["status"] == "UNAVAILABLE"
    assert out.is_file()
    assert "local" not in out.read_text(encoding="utf-8").lower()


def test_resource_gate_blocks_even_valid_synthetic_sources(setup) -> None:
    fixture, project, out = setup
    _prepared_sources(fixture, project)
    def not_allowed(path: Path):
        raise AssertionError("No CPU analysis without available physical RAM")
    result = compare_bass_evidence_sources(
        fixture, project, out, execute=True, memory_probe=lambda: 2.0,
        transcriber=not_allowed,
    )
    assert result["resource_preflight"]["status"] == "BLOCKED_RESOURCES"
    assert result["comparison_verdict"] == "BLOCKED_OR_UNQUALIFIED"
    assert all(item["raw_note_f1"] is None for item in result["source_results"].values())


def test_scores_three_sources_but_never_claims_separation_or_game_pass(setup) -> None:
    fixture, project, out = setup
    focus = _prepared_sources(fixture, project)
    truth = verify_known_truth(fixture)[1]
    invoked = []
    def simulated(path: Path):
        invoked.append(path)
        return _fake_notes(path, truth, confident=path.name == "bass.wav")
    result = compare_bass_evidence_sources(
        fixture, project, out, focused_path=focus, execute=True,
        memory_probe=lambda: 12.0, transcriber=simulated,
    )
    assert len(invoked) == 2
    assert result["comparison_verdict"] == "COMPARISON_SCORED"
    assert result["source_results"]["original"]["raw_note_f1"] == 1.0
    assert result["source_results"]["original"]["qualified_f1"] == 0.0
    assert result["source_results"]["focused"]["qualified_f1"] == 0.0
    assert result["source_results"]["stem"]["qualified_f1"] is None
    assert result["source_results"]["stem"]["status"] == "UNQUALIFIED_SOURCE_IDENTITY"
    assert result["source_results"]["stem"]["reason"] == "STEM_NONIDENTITY_UNPROVEN_INDISTINGUISHABLE"
    assert result["source_separation_purity"] == "NOT_PROVEN"
    assert result["gameplay_acceptance"] == "NOT_PROVEN"
    assert result["musical_acceptance"] == "NOT_PROVEN"
    assert all(value["peak_process_ram_gib"] is None for value in result["source_results"].values())
    text = out.read_text(encoding="utf-8")
    assert str(fixture) not in text and str(project) not in text
    assert "synthetic-stand-in" not in text


def test_replaces_unbound_transcription_with_unqualified_result(setup) -> None:
    fixture, project, out = setup
    truth = verify_known_truth(fixture)[1]
    def fake(path: Path):
        return _fake_notes(path, truth, confident=True).model_copy(
            update={"source_sha256": "0" * 64}
        )
    result = compare_bass_evidence_sources(
        fixture, project, out, execute=True, memory_probe=lambda: 10,
        transcriber=fake,
    )
    row = result["source_results"]["original"]
    assert row["status"] == "UNQUALIFIED"
    assert row["reason"] == "TRANSCRIPTION_INPUT_HASH_UNPROVEN"
    assert row["qualified_f1"] is None


def test_mismatched_master_or_stale_focused_receipt_never_scores(setup) -> None:
    fixture, project, out = setup
    focus = _prepared_sources(fixture, project)
    source = project / "audio" / "normalized.wav"
    source.write_bytes(b"different song")
    with pytest.raises(BassEvidenceBenchmarkError, match="PROJECT_SOURCE_DIFFERS"):
        compare_bass_evidence_sources(fixture, project, out)
    assert not out.exists()
    master, _ = verify_known_truth(fixture)
    shutil.copyfile(master, source)
    focus.with_suffix(".json").write_text(json.dumps({
        "parameters": {"role": "bass", "tuning_midi": [28, 33, 38, 43],
                       "source_sha256": "b" * 64},
        "output_sha256": sha256_file(focus)
    }))
    result = compare_bass_evidence_sources(fixture, project, out, focused_path=focus)
    assert result["source_results"]["focused"]["status"] == "UNAVAILABLE"
    assert result["source_results"]["focused"]["reason"] == "FOCUSED_RECEIPT_MISMATCH"


def test_missing_or_stale_stem_never_counts_as_verified_separation(setup) -> None:
    fixture, project, out = setup
    _prepared_sources(fixture, project)
    (project / "stems" / "bass.wav").write_bytes(b"modified")
    result = compare_bass_evidence_sources(fixture, project, out)
    assert result["source_results"]["stem"]["status"] == "UNAVAILABLE"
    assert result["source_results"]["stem"]["reason"] == "VERIFIED_STEM_UNAVAILABLE"


def test_cli_is_explicit_opt_in(setup) -> None:
    from rocksmith_cdlc_generator.bass_evidence_comparison_cli import build_parser
    fixture, project, out = setup
    args = build_parser().parse_args([
        "--fixture-dir", str(fixture),
        "--project-dir", str(project),
        "--out", str(out),
    ])
    assert args.execute is False
    assert args.focused_wav is None


def test_shifting_stem_content_cannot_make_it_a_ready_oracle(setup) -> None:
    from array import array
    import wave

    fixture, project, out = setup
    _prepared_sources(fixture, project)
    stem = project / "stems" / "bass.wav"
    with wave.open(str(stem), "rb") as audio:
        rate, frames = audio.getframerate(), audio.getnframes()
        samples = array("h")
        samples.frombytes(audio.readframes(frames))
    lag = round(0.2 * rate)
    altered = array("h", [0]) * lag + samples[:-lag]
    with wave.open(str(stem), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(rate)
        audio.writeframes(altered.tobytes())
    receipt = project / "stems" / "bass.json"
    data = json.loads(receipt.read_text(encoding="utf-8"))
    data["output_sha256"] = sha256_file(stem)
    receipt.write_text(json.dumps(data), encoding="utf-8")
    result = compare_bass_evidence_sources(fixture, project, out)
    assert result["source_results"]["stem"]["status"] == "UNQUALIFIED_CLOCK"
    assert result["source_results"]["stem"]["reason"] == "STEM_CLOCK_SHIFTED"


def test_each_opt_in_source_rechecks_actual_available_physical_ram(setup) -> None:
    fixture, project, out = setup
    _prepared_sources(fixture, project)
    truth = verify_known_truth(fixture)[1]
    calls = [8.0, 8.0, 1.0, 1.0]
    invoked = []
    def probe() -> float:
        return calls.pop(0)
    def fake(path: Path):
        invoked.append(path)
        return _fake_notes(path, truth, confident=True)
    result = compare_bass_evidence_sources(
        fixture, project, out, execute=True,
        focused_path=project / "audio/derived/instrument_focus/prepared.wav",
        memory_probe=probe, transcriber=fake,
    )
    assert len(invoked) == 1
    assert result["source_results"]["original"]["status"] == "SCORED_REVIEW_ONLY"
    assert result["source_results"]["focused"]["status"] == "BLOCKED_RESOURCES"
    assert result["source_results"]["stem"]["status"] == "UNQUALIFIED_SOURCE_IDENTITY"


@pytest.mark.parametrize(
    "relative",
    ["audio/normalized.wav", "stems/bass.wav", "stems/bass.json",
     "analysis/bass_raw.json", "analysis/tempo_map.json",
     "charts/bass_reconciled.json", "analysis/arbitrary.json"]
)
def test_report_cannot_overwrite_media_or_authoritative_artifacts(setup, relative: str) -> None:
    fixture, project, report = setup
    target = project / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        target.write_bytes(b"sentinel-private-project-data")
    before = target.read_bytes()
    with pytest.raises(BassEvidenceBenchmarkError, match="DEDICATED_BASS_COMPARISON_REPORT"):
        compare_bass_evidence_sources(fixture, project, target)
    assert target.read_bytes() == before
    assert not report.exists()


def test_transcriber_io_errors_are_redacted_in_report(setup) -> None:
    fixture, project, out = setup
    private_path = project / "audio" / "normalized.wav"
    def fake(path: Path):
        raise PermissionError(f"[Errno 13] Permission denied: '{private_path}'")
    result = compare_bass_evidence_sources(
        fixture, project, out, execute=True,
        memory_probe=lambda: 12.0, transcriber=fake,
    )
    assert result["source_results"]["original"]["reason"] == "ANALYZER_INPUT_FAILURE"
    assert str(private_path) not in out.read_text(encoding="utf-8")


def test_perfect_confidence_only_full_mix_can_never_be_independent_bass_pass(setup):
    fixture, project, out = setup
    truth = verify_known_truth(fixture)[1]
    def fake_full_mix(path: Path):
        return _fake_notes(path, truth, confident=True)

    result = compare_bass_evidence_sources(
        fixture, project, out, execute=True, memory_probe=lambda: 12,
        transcriber=fake_full_mix,
    )
    row = result["source_results"]["original"]
    assert row["status"] == "SCORED_REVIEW_ONLY"
    assert row["raw_note_f1"] == 1.0
    # Old "qualified_f1" is based only on pYIN self-reported confidence,
    # NOT independently verified instrument source provenance.
    assert row["qualified_f1"] == 1.0
    assert row["naive_would_pass_count"] == len(truth["bass_notes"])
    assert row["naive_truth_match_count"] == len(truth["bass_notes"])
    assert row["naive_false_positive_count"] == 0
    assert row["independent_verified_f1"] is None
    assert row["independently_verified_note_count"] == 0
    assert row["source_isolation_proven"] is False
    audit = result["confidence_only_false_pass_audit"]
    assert audit["naive_would_pass_count_across_source_evaluations"] == len(truth["bass_notes"])
    assert audit["naive_truth_match_count_across_source_evaluations"] == len(truth["bass_notes"])
    assert audit["independently_verified_note_count"] == 0
    assert audit["status"] == "UNVERIFIED_NOTES_COULD_PASS_CONFIDENCE_GATE"
    assert result["musical_acceptance"] == "NOT_PROVEN"
    assert result["gameplay_acceptance"] == "NOT_PROVEN"


def test_hash_receipted_perfectly_clock_aligned_full_mix_clone_not_scored_as_bass(setup):
    fixture, project, out = setup
    _prepared_sources(fixture, project)
    truth = verify_known_truth(fixture)[1]
    invoked = []
    def all_strong(path: Path):
        invoked.append(path.name)
        return _fake_notes(path, truth, confident=True)
    result = compare_bass_evidence_sources(
        fixture, project, out, execute=True, memory_probe=lambda: 12,
        transcriber=all_strong,
    )
    row = result["source_results"]["stem"]
    assert row["input_sha256"] is not None
    assert row["status"] == "UNQUALIFIED_SOURCE_IDENTITY"
    assert row["qualified_f1"] is None
    assert row["naive_would_pass_count"] is None
    assert "bass.wav" not in invoked
    assert result["confidence_only_false_pass_audit"]["naive_truth_match_count_across_source_evaluations"] == len(truth["bass_notes"])
    report_text = out.read_text(encoding="utf-8")
    assert str(project) not in report_text
    assert str(fixture) not in report_text


def test_unavailable_readiness_never_claims_naive_false_pass_counter(setup):
    fixture, project, out = setup
    result = compare_bass_evidence_sources(fixture, project, out)
    assert result["confidence_only_false_pass_audit"]["naive_would_pass_count_across_source_evaluations"] == 0
    assert result["confidence_only_false_pass_audit"]["independently_verified_note_count"] == 0
    assert result["source_results"]["original"]["naive_would_pass_count"] is None


def _mixed_project(tmp_path: Path, *, stem_kind: str = "bass") -> tuple[Path, Path, Path]:
    from rocksmith_cdlc_generator.auto_cdlc_truth_mix import generate_mixed_truth, render_stem_wav

    fixture = tmp_path / "mix"
    source, _ = generate_mixed_truth(fixture)
    project = tmp_path / "project"
    master = project / "audio" / "normalized.wav"
    master.parent.mkdir(parents=True)
    shutil.copyfile(source, master)
    stem = project / "stems" / "bass.wav"
    stem.parent.mkdir()
    stem.write_bytes(source.read_bytes() if stem_kind == "mix" else render_stem_wav(stem_kind))
    stem.with_suffix(".json").write_text(json.dumps({
        "schema_version": 1, "instrument": "bass",
        "source_sha256": sha256_file(master), "output_sha256": sha256_file(stem),
        "engine": "synthetic-test", "model": "not-a-real-separator",
    }), encoding="utf-8")
    return fixture, project, project / "analysis" / "bass-source-comparison.json"


@pytest.mark.parametrize("confident", [True, False])
def test_mixed_fixture_joins_isolation_and_existing_note_gates(
    tmp_path: Path, confident: bool,
) -> None:
    from rocksmith_cdlc_generator.auto_cdlc_truth_mix import load_verified_truth, MIX_PROFILE

    fixture, project, out = _mixed_project(tmp_path)
    _, truth = load_verified_truth(fixture)
    calls: list[str] = []

    def simulated(path: Path) -> BassTranscription:
        calls.append(path.name)
        return _fake_notes(path, truth, confident=confident)

    result = compare_bass_evidence_sources(
        fixture, project, out, execute=True, memory_probe=lambda: 12.0,
        transcriber=simulated,
    )
    assert "bass.wav" in calls
    assert result["fixture_profile"] == MIX_PROFILE
    row = result["source_results"]["stem"]
    isolation = row["synthetic_isolation_grade"]
    notes = row["synthetic_note_grade"]
    assert isolation["verdict"] == "PASS"
    assert isolation["input_sha256"]["candidate_stem_wav"] == row["input_sha256"]
    assert notes["fixture_verdict"] == ("PASS" if confident else "FAIL")
    assert result["synthetic_stem_pipeline_verdict"] == ("PASS" if confident else "FAIL")
    assert notes["note_precision"] == notes["note_recall"] == (1.0 if confident else 0.0)
    assert notes["scope"] == "BASS_NOTES_ONLY_NO_BEAT_OR_GAMEPLAY"
    assert "beat_f1" not in notes
    assert row["source_isolation_proven"] is False
    assert result["musical_acceptance"] == "NOT_PROVEN"
    assert result["gameplay_acceptance"] == "NOT_PROVEN"


def test_mixed_fixture_refuses_failed_isolation_even_with_perfect_simulated_notes(
    tmp_path: Path,
) -> None:
    from rocksmith_cdlc_generator.auto_cdlc_truth_mix import load_verified_truth

    fixture, project, out = _mixed_project(tmp_path, stem_kind="mix")
    _, truth = load_verified_truth(fixture)
    calls: list[str] = []

    def simulated(path: Path) -> BassTranscription:
        calls.append(path.name)
        return _fake_notes(path, truth, confident=True)

    report = compare_bass_evidence_sources(
        fixture, project, out, execute=True, memory_probe=lambda: 12.0,
        transcriber=simulated,
    )
    row = report["source_results"]["stem"]
    assert row["synthetic_isolation_grade"]["verdict"] == "FAIL"
    assert row["status"] == "UNQUALIFIED_SYNTHETIC_ISOLATION"
    assert report["synthetic_stem_pipeline_verdict"] == "FAIL"
    assert row["synthetic_note_grade"] is None
    assert "bass.wav" not in calls


def test_mixed_fixture_refuses_transcriber_hash_mismatch(tmp_path: Path) -> None:
    from rocksmith_cdlc_generator.auto_cdlc_truth_mix import load_verified_truth

    fixture, project, out = _mixed_project(tmp_path)
    _, truth = load_verified_truth(fixture)

    def simulated(path: Path) -> BassTranscription:
        return _fake_notes(path, truth, confident=True).model_copy(
            update={"source_sha256": "0" * 64}
        )

    report = compare_bass_evidence_sources(
        fixture, project, out, execute=True, memory_probe=lambda: 12.0,
        transcriber=simulated,
    )
    row = report["source_results"]["stem"]
    assert row["synthetic_isolation_grade"]["verdict"] == "PASS"
    assert row["status"] == "UNQUALIFIED"
    assert row["reason"] == "TRANSCRIPTION_INPUT_HASH_UNPROVEN"
    assert report["synthetic_stem_pipeline_verdict"] == "BLOCKED"
    assert row["synthetic_note_grade"] is None


def test_mixed_fixture_rejects_confident_but_late_note_entrance(tmp_path: Path) -> None:
    from rocksmith_cdlc_generator.auto_cdlc_truth_mix import load_verified_truth

    fixture, project, out = _mixed_project(tmp_path)
    _, truth = load_verified_truth(fixture)

    def simulated(path: Path) -> BassTranscription:
        original = _fake_notes(path, truth, confident=True)
        return original.model_copy(update={
            "notes": [note.model_copy(update={"start": note.start + 0.2}) for note in original.notes]
        })

    report = compare_bass_evidence_sources(
        fixture, project, out, execute=True, memory_probe=lambda: 12.0,
        transcriber=simulated,
    )
    row = report["source_results"]["stem"]
    assert row["synthetic_isolation_grade"]["verdict"] == "PASS"
    assert row["synthetic_note_grade"]["fixture_verdict"] == "FAIL"
    assert "FIRST_BASS_ONSET_OUT_OF_PHASE" in row["synthetic_note_grade"]["failure_reasons"]
    assert report["synthetic_stem_pipeline_verdict"] == "FAIL"


@pytest.mark.parametrize(("verdict", "exit_code"), [("PASS", 0), ("FAIL", 2), ("BLOCKED", 2)])
def test_mixed_cli_exit_tracks_joint_stem_verdict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, verdict: str, exit_code: int,
) -> None:
    import sys
    from rocksmith_cdlc_generator import bass_evidence_comparison_cli as cli

    # The original mix may score successfully while the stem fails; an opted-in
    # mixed pipeline must use the joint stem verdict, not the legacy comparison exit.
    def simulated(*args: object, **kwargs: object) -> dict:
        return {
            "comparison_verdict": "COMPARISON_SCORED",
            "source_results": {},
            "synthetic_stem_pipeline_verdict": verdict,
        }

    monkeypatch.setattr(cli, "compare_bass_evidence_sources", simulated)
    monkeypatch.setattr(sys, "argv", [
        "cdlc-bass-evidence-compare", "--fixture-dir", str(tmp_path),
        "--project-dir", str(tmp_path), "--out", str(tmp_path / "result.json"),
        "--execute",
    ])
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == exit_code
