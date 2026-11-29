"""Packaged first-note original-clock sentinel regression tests (#796 slice 45).

Builds the *actual packaged-pipeline artifact* -- the exact Rocksmith
arrangement XML handed to the external packager -- from the reproducible
`auto_cdlc_truth` fixture via the production
`map_bass_transcription -> build_rocksmith_bass_xml` path, then checks the
sentinel against known truth. This exercises production export code the
earlier-merged `auto_cdlc_truth_benchmark` standalone fixture never reached,
so it cannot by itself prove real-song accuracy, the external binary PSARC
packager, Lead/Rhythm parity, or Rocksmith gameplay.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from rocksmith_cdlc_generator.auto_cdlc_truth import (
    generate_known_truth,
    verify_known_truth,
)
from rocksmith_cdlc_generator.beats import BeatEvent, TempoMap
from rocksmith_cdlc_generator.fret_mapping import map_bass_transcription
from rocksmith_cdlc_generator.fretboard import E_STANDARD
from rocksmith_cdlc_generator.models import AudioMetadata, ProjectManifest
from rocksmith_cdlc_generator.packaged_first_note_sentinel import (
    PackagedFirstNoteError,
    packaged_first_note_time_seconds,
    verify_packaged_first_note_clock,
)
from rocksmith_cdlc_generator.rocksmith_xml import (
    build_rocksmith_bass_xml,
    write_rocksmith_xml,
)
from rocksmith_cdlc_generator.transcription import BassTranscription, NoteEvent

# Two full 4/4 bars at the fixture's own BPM -- the same displacement class the
# merged auto_cdlc_truth "two-bar-phase-sentinel-v1" profile is named for.
_TWO_BARS_SECONDS = 4.0


def _fixture(tmp_path: Path) -> dict[str, object]:
    folder = tmp_path / "fixture"
    generate_known_truth(folder)
    _, truth = verify_known_truth(folder)
    return truth


def _manifest(duration_seconds: float) -> ProjectManifest:
    return ProjectManifest(
        project_name="packaged-sentinel-fixture",
        artist="Synthetic Fixture Artist",
        title="Synthetic Original Music",
        source_original_path="original_synthetic.wav",
        source_project_path="original_synthetic.wav",
        source_sha256="0" * 64,
        source_metadata=AudioMetadata(duration_seconds=duration_seconds, sample_rate_hz=44100, channels=1),
    )


def _wide_tempo_map() -> TempoMap:
    """A 0.5s/beat (120 BPM) grid spanning 0..34s.

    Deliberately wider than the fixture's own tight ``beats_seconds`` so a
    deliberate +/-2 bar note displacement in these tests still lands inside
    the beat grid (otherwise `build_rocksmith_bass_xml`'s own intro/noguitar
    beat-grid-bounds checks would raise before the sentinel ever ran). Beat-
    grid fidelity itself is a separate, already-covered concern; this test is
    about the packaged note clock.
    """
    beat_count = 69
    return TempoMap(
        engine="packaged-sentinel-wide-grid",
        time_signature_numerator=4,
        time_signature_denominator=4,
        beats=[
            BeatEvent(
                time=0.5 * i, beat=(i % 4) + 1, measure=(i // 4) + 1,
                bpm=120.0, confidence=1.0, is_downbeat=(i % 4 == 0),
            )
            for i in range(beat_count)
        ],
    )


def _transcription(truth: dict[str, object], *, shift_seconds: float = 0.0) -> BassTranscription:
    return BassTranscription(
        engine="known-truth-fixture",
        source_path="original_synthetic.wav",
        sample_rate_hz=44100,
        notes=[
            NoteEvent(
                start=float(note["onset_seconds"]) + shift_seconds,
                duration=float(note["duration_seconds"]),
                midi=int(note["midi"]),
                confidence=1.0, pitch_confidence=1.0, timing_confidence=1.0,
            )
            for note in truth["bass_notes"]
        ],
    )


def _build_packaged_xml(tmp_path: Path, truth: dict[str, object], *, shift_seconds: float = 0.0) -> Path:
    manifest = _manifest(float(truth["duration_seconds"]))
    tempo_map = _wide_tempo_map()
    transcription = _transcription(truth, shift_seconds=shift_seconds)
    mapping = map_bass_transcription(transcription, E_STANDARD)
    root = build_rocksmith_bass_xml(manifest, tempo_map, mapping)
    xml_path = tmp_path / "packaged" / "arr_bass_RS2.xml"
    write_rocksmith_xml(root, xml_path)
    return xml_path


def _expected_first_onset(truth: dict[str, object]) -> float:
    return min(float(note["onset_seconds"]) for note in truth["bass_notes"])


def test_packaged_xml_first_note_matches_known_truth_clock(tmp_path: Path) -> None:
    truth = _fixture(tmp_path)
    xml_path = _build_packaged_xml(tmp_path, truth)
    expected = _expected_first_onset(truth)

    assert packaged_first_note_time_seconds(xml_path) == pytest.approx(expected, abs=0.002)

    report = verify_packaged_first_note_clock(xml_path, expected)
    assert report["verdict"] == "PASS"
    assert report["failure_reasons"] == []
    assert report["phase_error_seconds"] == pytest.approx(0.0, abs=0.002)
    assert report["real_song_accuracy_proven"] is False
    assert report["binary_psarc_conversion_proven"] is False
    assert report["rocksmith_gameplay_proven"] is False


@pytest.mark.parametrize("shift_seconds", [_TWO_BARS_SECONDS, -_TWO_BARS_SECONDS])
def test_two_bar_displacement_reaching_the_packaged_xml_is_caught(tmp_path: Path, shift_seconds: float) -> None:
    """The displacement must be caught from the *packaged* artifact, not just
    the pre-package transcription -- the exact gap left open by the earlier
    merged standalone fixture."""
    truth = _fixture(tmp_path)
    xml_path = _build_packaged_xml(tmp_path, truth, shift_seconds=shift_seconds)
    expected = _expected_first_onset(truth)

    # The displacement really did reach the packaged file, not just the input.
    assert packaged_first_note_time_seconds(xml_path) == pytest.approx(expected + shift_seconds, abs=0.002)

    report = verify_packaged_first_note_clock(xml_path, expected)
    assert report["verdict"] == "FAIL"
    assert "PACKAGED_FIRST_NOTE_OUT_OF_PHASE" in report["failure_reasons"]
    assert report["phase_error_seconds"] == pytest.approx(shift_seconds, abs=0.01)


def test_missing_packaged_xml_fails_closed(tmp_path: Path) -> None:
    with pytest.raises(PackagedFirstNoteError):
        packaged_first_note_time_seconds(tmp_path / "does_not_exist.xml")


def test_packaged_xml_without_notes_fails_closed(tmp_path: Path) -> None:
    xml_path = tmp_path / "empty.xml"
    xml_path.write_text(
        '<song><levels><level><notes count="0"/></level></levels></song>',
        encoding="utf-8",
    )
    with pytest.raises(PackagedFirstNoteError):
        packaged_first_note_time_seconds(xml_path)


def test_malformed_packaged_xml_fails_closed(tmp_path: Path) -> None:
    xml_path = tmp_path / "malformed.xml"
    xml_path.write_text("<song><levels>", encoding="utf-8")
    with pytest.raises(PackagedFirstNoteError):
        packaged_first_note_time_seconds(xml_path)


def test_zero_or_negative_tolerance_is_rejected(tmp_path: Path) -> None:
    truth = _fixture(tmp_path)
    xml_path = _build_packaged_xml(tmp_path, truth)
    with pytest.raises(ValueError, match="tolerance_seconds must be positive"):
        verify_packaged_first_note_clock(xml_path, _expected_first_onset(truth), tolerance_seconds=0.0)
