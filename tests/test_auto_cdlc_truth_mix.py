"""Bass + guitar + drums mixture fixture: it must be a real mix, and it must be graded as one.

Everything here is synthetic. Nothing claims a real separator or auto-cdlc was run.
"""

from __future__ import annotations

from array import array
import json
from math import sqrt
from pathlib import Path
import wave

import pytest

from rocksmith_cdlc_generator.auto_cdlc_truth import (
    SAMPLE_RATE,
    KnownTruthError,
    generate_known_truth,
    verify_known_truth,
)
from rocksmith_cdlc_generator.auto_cdlc_truth_benchmark import _grade
from rocksmith_cdlc_generator.auto_cdlc_truth_cli import build_parser
from rocksmith_cdlc_generator.auto_cdlc_truth_mix import (
    MIX_PROFILE,
    generate_mixed_truth,
    load_verified_truth,
    verify_mixed_truth,
)
from rocksmith_cdlc_generator.corpus_differential import DiffNote
from tests.test_auto_cdlc_truth_benchmark import _local_fixture, _run, _upstream_fixture


def _mix(tmp_path: Path) -> tuple[Path, Path, dict]:
    folder = tmp_path / "fixture"
    audio, truth_path = generate_mixed_truth(folder)
    return folder, audio, json.loads(truth_path.read_text(encoding="utf-8"))


def _samples(path: Path) -> array:
    with wave.open(str(path), "rb") as data:
        out = array("h")
        out.frombytes(data.readframes(data.getnframes()))
    return out


def _rms(samples: array, start_seconds: float, end_seconds: float) -> float:
    window = samples[
        round(start_seconds * SAMPLE_RATE) : round(end_seconds * SAMPLE_RATE)
    ]
    return sqrt(sum(v * v for v in window) / len(window))


def _bass(truth: dict) -> list[DiffNote]:
    return [
        DiffNote(n["onset_seconds"], n["duration_seconds"], n["midi"])
        for n in truth["bass_notes"]
    ]


def _score(truth: dict, notes: list[DiffNote]) -> dict:
    return _grade(
        truth,
        note_events=notes,
        beats=list(truth["beats_seconds"]),
        downbeats=list(truth["downbeats_seconds"]),
    )


def test_mix_is_reproducible_and_keeps_the_original_bass_truth(tmp_path: Path) -> None:
    _folder, audio, truth = _mix(tmp_path)
    again = tmp_path / "again"
    second_audio, _ = generate_mixed_truth(again)
    assert second_audio.read_bytes() == audio.read_bytes()
    original_folder = tmp_path / "original"
    _, original_path = generate_known_truth(original_folder)
    original = json.loads(original_path.read_text(encoding="utf-8"))
    assert truth["profile"] == MIX_PROFILE != original["profile"]
    assert truth["bass_notes"] == original["bass_notes"]
    assert truth["beats_seconds"] == original["beats_seconds"]
    assert truth["source_audio_sha256"] != original["source_audio_sha256"]
    assert truth["stems_in_mix"] == ["bass", "guitar", "drums"]


def test_mix_really_contains_guitar_and_drums_through_the_bass_rests(
    tmp_path: Path,
) -> None:
    _folder, audio, truth = _mix(tmp_path)
    original_audio, _ = generate_known_truth(tmp_path / "original")
    mixed, plain = _samples(audio), _samples(original_audio)
    # Beats 16 to 19 are a bass rest. The band must keep playing through it.
    rest_start, rest_end = truth["beats_seconds"][16], truth["beats_seconds"][20]
    assert not any(
        n["onset_seconds"] >= rest_start - 0.01 and n["onset_seconds"] < rest_end
        for n in truth["bass_notes"]
    )
    assert _rms(mixed, rest_start, rest_end) > 3 * _rms(plain, rest_start, rest_end)
    assert any(
        rest_start <= g["onset_seconds"] < rest_end for g in truth["guitar_notes"]
    )
    assert {h["kind"] for h in truth["drum_hits"]} == {"kick", "snare", "hat"}
    # Loud enough to be a mix, and never clipped (clipping would distort the truth).
    assert max(abs(v) for v in mixed) < 32767
    assert max(abs(v) for v in mixed) > max(abs(v) for v in plain)
    # The lead-in before the first beat is silent, as in the original fixture.
    assert _rms(mixed, 0.0, truth["beats_seconds"][0] - 0.01) == 0.0


def test_guitar_overlaps_the_bass_register_on_purpose(tmp_path: Path) -> None:
    _folder, _audio, truth = _mix(tmp_path)
    bass_pitches = {n["midi"] for n in truth["bass_notes"]}
    guitar_pitches = {n["midi"] for n in truth["guitar_notes"]}
    assert bass_pitches & guitar_pitches, (
        "guitar must share pitches with the bass to be confusable"
    )
    assert guitar_pitches - bass_pitches


def test_edited_truth_or_audio_is_rejected(tmp_path: Path) -> None:
    folder, audio, truth = _mix(tmp_path)
    truth["guitar_notes"][0]["midi"] += 1
    (folder / "fixture.json").write_text(json.dumps(truth), encoding="utf-8")
    with pytest.raises(KnownTruthError, match="differs"):
        verify_mixed_truth(folder)
    other = tmp_path / "other"
    other_audio, _ = generate_mixed_truth(other)
    other_audio.write_bytes(b"tampered")
    with pytest.raises(KnownTruthError, match="waveform"):
        verify_mixed_truth(other)
    with pytest.raises(KnownTruthError, match="unrelated synthetic audio"):
        generate_mixed_truth(other)


def test_each_verifier_refuses_the_other_profile_and_the_loader_dispatches(
    tmp_path: Path,
) -> None:
    mix_folder, _audio, _truth = _mix(tmp_path)
    plain_folder = tmp_path / "plain"
    generate_known_truth(plain_folder)
    with pytest.raises(KnownTruthError):
        verify_known_truth(mix_folder)
    with pytest.raises(KnownTruthError):
        verify_mixed_truth(plain_folder)
    assert load_verified_truth(mix_folder)[1]["profile"] == MIX_PROFILE
    assert load_verified_truth(plain_folder)[1] == verify_known_truth(plain_folder)[1]
    with pytest.raises(KnownTruthError):
        load_verified_truth(tmp_path / "missing")


def test_perfect_bass_inside_the_mix_passes_and_names_its_profile(
    tmp_path: Path,
) -> None:
    folder, _audio, truth = _mix(tmp_path)
    upstream = _upstream_fixture(tmp_path, truth)
    report = _run(folder, tmp_path, upstream=upstream)
    scored = report["engine_results"]["auto_cdlc"]
    assert report["profile"] == MIX_PROFILE
    assert scored["fixture_verdict"] == "PASS"
    assert scored["note_f1"] == 1.0
    assert scored["non_bass_leakage_notes"] == 0
    assert report["scope"] == "SYNTHETIC_FIXTURE_ONLY"
    assert report["real_song_accuracy_proven"] is False
    # A second run may replace the first report: its profile is a known one.
    assert _run(folder, tmp_path, upstream=upstream)["comparison_verdict"] == "PASS"


def test_local_project_is_graded_on_the_mix_too(tmp_path: Path) -> None:
    folder, audio, truth = _mix(tmp_path)
    project = _local_fixture(tmp_path, truth, audio)
    scored = _run(folder, tmp_path, project=project)["engine_results"]["our_generator"]
    assert scored["fixture_verdict"] == "PASS"


def test_a_single_guitar_note_taken_for_bass_fails_even_with_high_f1(
    tmp_path: Path,
) -> None:
    _folder, _audio, truth = _mix(tmp_path)
    beat = truth["beats_seconds"][5]
    guitar_at_beat = {
        n["midi"] for n in truth["guitar_notes"] if n["onset_seconds"] == beat
    }
    bass_at_beat = {
        n["midi"] for n in truth["bass_notes"] if n["onset_seconds"] == beat
    }
    leaked_pitch = next(iter(guitar_at_beat - bass_at_beat))
    scored = _score(truth, _bass(truth) + [DiffNote(beat, 0.26, leaked_pitch)])
    assert scored["note_f1"] > 0.97
    assert scored["non_bass_leakage_notes"] == 1
    assert scored["fixture_verdict"] == "FAIL"
    assert "BASS_NOTE_FROM_NON_BASS_SOURCE" in scored["failure_reasons"]
    assert "BASS_NOTE_F1_BELOW_0_90" not in scored["failure_reasons"]


def test_a_hi_hat_taken_for_a_bass_note_fails_without_tripping_the_silence_gate(
    tmp_path: Path,
) -> None:
    _folder, _audio, truth = _mix(tmp_path)
    hat = truth["beats_seconds"][5] + 0.25
    assert any(
        abs(h["onset_seconds"] - hat) < 1e-6 and h["kind"] == "hat"
        for h in truth["drum_hits"]
    )
    scored = _score(truth, _bass(truth) + [DiffNote(hat, 0.1, 33)])
    assert (
        scored["off_score_silence_notes"] == 0
    )  # still inside the held bass note's tolerance
    assert scored["non_bass_leakage_notes"] == 1
    assert "BASS_NOTE_FROM_NON_BASS_SOURCE" in scored["failure_reasons"]


def test_guitar_stab_during_a_bass_rest_trips_both_gates(tmp_path: Path) -> None:
    _folder, _audio, truth = _mix(tmp_path)
    beat = truth["beats_seconds"][17]
    guitar_pitch = next(
        n["midi"] for n in truth["guitar_notes"] if n["onset_seconds"] == beat
    )
    scored = _score(truth, _bass(truth) + [DiffNote(beat, 0.3, guitar_pitch)])
    assert scored["off_score_silence_notes"] == 1
    assert scored["non_bass_leakage_notes"] == 1
    assert {"BASS_NOTE_IN_OFF_SCORE_SILENCE", "BASS_NOTE_FROM_NON_BASS_SOURCE"} <= set(
        scored["failure_reasons"]
    )


def test_a_plain_wrong_pitch_error_is_not_blamed_on_the_band(tmp_path: Path) -> None:
    _folder, _audio, truth = _mix(tmp_path)
    guitar_pitches = {n["midi"] for n in truth["guitar_notes"]}
    sharp = [
        DiffNote(n.onset_seconds, n.duration_seconds, n.midi + 1) for n in _bass(truth)
    ]
    assert not {n.midi for n in sharp} & guitar_pitches, (
        "premise: no guitar pitch explains these errors"
    )
    scored = _score(truth, sharp)
    assert scored["fixture_verdict"] == "FAIL"
    assert "BASS_NOTE_F1_BELOW_0_90" in scored["failure_reasons"]
    assert scored["non_bass_leakage_notes"] == 0
    assert "BASS_NOTE_FROM_NON_BASS_SOURCE" not in scored["failure_reasons"]


def test_the_original_fixture_is_unaffected_by_the_new_gate(tmp_path: Path) -> None:
    folder = tmp_path / "fixture"
    _audio, truth_path = generate_known_truth(folder)
    truth = json.loads(truth_path.read_text(encoding="utf-8"))
    assert "guitar_notes" not in truth and "drum_hits" not in truth
    scored = _score(
        truth, _bass(truth) + [DiffNote(truth["beats_seconds"][5], 0.26, 55)]
    )
    assert scored["non_bass_leakage_notes"] == 0
    assert "BASS_NOTE_FROM_NON_BASS_SOURCE" not in scored["failure_reasons"]


def test_cli_can_generate_the_mix_profile(tmp_path: Path) -> None:
    parser = build_parser()
    assert (
        parser.parse_args(["generate", "--out-dir", str(tmp_path)]).profile
        == "sentinel"
    )
    assert (
        parser.parse_args(
            ["generate", "--out-dir", str(tmp_path), "--profile", "mix"]
        ).profile
        == "mix"
    )
    with pytest.raises(SystemExit):
        parser.parse_args(
            ["generate", "--out-dir", str(tmp_path), "--profile", "other"]
        )
