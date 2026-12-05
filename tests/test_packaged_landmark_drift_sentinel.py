"""Packaged later-landmark drift sentinel regression tests (#796 slice 46).

Builds the *actual packaged-pipeline artifact* -- the exact Rocksmith
arrangement XML handed to the external packager -- from the reproducible
``auto_cdlc_truth`` fixture via the production
``map_bass_transcription -> build_rocksmith_bass_xml`` path, then checks a
later note's clock time against known truth. Unlike the already-merged
``packaged_first_note_sentinel`` (slice 45), this proves a *proportional*
drift -- zero at the first note, growing with time -- is caught even though
it is invisible to a first-note-only check.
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
    verify_packaged_first_note_clock,
)
from rocksmith_cdlc_generator.packaged_landmark_drift_sentinel import (
    PackagedLandmarkDriftError,
    packaged_note_time_at_index,
    packaged_note_times_seconds,
    verify_packaged_landmark_drift,
)
from rocksmith_cdlc_generator.rocksmith_xml import (
    build_rocksmith_bass_xml,
    write_rocksmith_xml,
)
from rocksmith_cdlc_generator.transcription import BassTranscription, NoteEvent

# A 1% proportional drift rate: exactly zero at the fixture's first note, but
# large enough at the fixture's last note (roughly 19.5s later) to be far
# outside the default tolerance -- the complementary error class a constant
# two-bar displacement (slice 45) cannot represent.
_DRIFT_RATE = 0.01


def _fixture(tmp_path: Path) -> dict[str, object]:
    folder = tmp_path / "fixture"
    generate_known_truth(folder)
    _, truth = verify_known_truth(folder)
    return truth


def _manifest(duration_seconds: float) -> ProjectManifest:
    return ProjectManifest(
        project_name="landmark-drift-sentinel-fixture",
        artist="Synthetic Fixture Artist",
        title="Synthetic Original Music",
        source_original_path="original_synthetic.wav",
        source_project_path="original_synthetic.wav",
        source_sha256="0" * 64,
        source_metadata=AudioMetadata(
            duration_seconds=duration_seconds, sample_rate_hz=44100, channels=1
        ),
    )


def _wide_tempo_map() -> TempoMap:
    """A 0.5s/beat (120 BPM) grid spanning 0..34s.

    Deliberately wider than the fixture's own tight ``beats_seconds`` so a
    deliberate proportional drift in these tests still lands inside the beat
    grid (otherwise ``build_rocksmith_bass_xml``'s own intro/noguitar
    beat-grid-bounds checks would raise before the sentinel ever ran).
    Beat-grid fidelity itself is a separate, already-covered concern; this
    test is about the packaged note clock.
    """
    beat_count = 69
    return TempoMap(
        engine="landmark-drift-sentinel-wide-grid",
        time_signature_numerator=4,
        time_signature_denominator=4,
        beats=[
            BeatEvent(
                time=0.5 * i,
                beat=(i % 4) + 1,
                measure=(i // 4) + 1,
                bpm=120.0,
                confidence=1.0,
                is_downbeat=(i % 4 == 0),
            )
            for i in range(beat_count)
        ],
    )


def _sorted_truth_notes(truth: dict[str, object]) -> list[dict[str, object]]:
    return sorted(truth["bass_notes"], key=lambda note: float(note["onset_seconds"]))


def _expected_first_onset(truth: dict[str, object]) -> float:
    return _sorted_truth_notes(truth)[0]["onset_seconds"]


def _expected_last_onset(truth: dict[str, object]) -> float:
    return _sorted_truth_notes(truth)[-1]["onset_seconds"]


def _transcription(
    truth: dict[str, object], *, drift_rate: float = 0.0
) -> BassTranscription:
    first_onset = _expected_first_onset(truth)
    notes = []
    for note in _sorted_truth_notes(truth):
        onset = float(note["onset_seconds"])
        shift = drift_rate * (onset - first_onset)
        notes.append(
            NoteEvent(
                start=onset + shift,
                duration=float(note["duration_seconds"]),
                midi=int(note["midi"]),
                confidence=1.0,
                pitch_confidence=1.0,
                timing_confidence=1.0,
            )
        )
    return BassTranscription(
        engine="known-truth-fixture",
        source_path="original_synthetic.wav",
        sample_rate_hz=44100,
        notes=notes,
    )


def _build_packaged_xml(
    tmp_path: Path, truth: dict[str, object], *, drift_rate: float = 0.0
) -> Path:
    manifest = _manifest(float(truth["duration_seconds"]))
    tempo_map = _wide_tempo_map()
    transcription = _transcription(truth, drift_rate=drift_rate)
    mapping = map_bass_transcription(transcription, E_STANDARD)
    root = build_rocksmith_bass_xml(manifest, tempo_map, mapping)
    xml_path = tmp_path / "packaged" / "arr_bass_RS2.xml"
    write_rocksmith_xml(root, xml_path)
    return xml_path


def test_packaged_xml_later_landmark_matches_known_truth_clock(tmp_path: Path) -> None:
    truth = _fixture(tmp_path)
    xml_path = _build_packaged_xml(tmp_path, truth)
    expected_landmark = _expected_last_onset(truth)

    report = verify_packaged_landmark_drift(xml_path, expected_landmark, note_index=-1)

    assert report["verdict"] == "PASS"
    assert report["failure_reasons"] == []
    assert report["drift_error_seconds"] == pytest.approx(0.0, abs=0.002)
    assert report["real_song_accuracy_proven"] is False
    assert report["binary_psarc_conversion_proven"] is False
    assert report["rocksmith_gameplay_proven"] is False


def test_proportional_drift_invisible_at_first_note_is_caught_at_the_landmark(
    tmp_path: Path,
) -> None:
    """The exact gap slice 46 closes: a drift that is zero at the first note
    (so the already-merged slice 45 sentinel still reports PASS) but material
    later in the song is caught by comparing a later landmark instead."""
    truth = _fixture(tmp_path)
    xml_path = _build_packaged_xml(tmp_path, truth, drift_rate=_DRIFT_RATE)
    expected_first = _expected_first_onset(truth)
    expected_landmark = _expected_last_onset(truth)
    expected_drift = _DRIFT_RATE * (expected_landmark - expected_first)
    assert expected_drift > 0.1  # large relative to the 0.01s default tolerance

    first_note_report = verify_packaged_first_note_clock(xml_path, expected_first)
    assert first_note_report["verdict"] == "PASS"

    landmark_report = verify_packaged_landmark_drift(
        xml_path, expected_landmark, note_index=-1
    )
    assert landmark_report["verdict"] == "FAIL"
    assert (
        "PACKAGED_LANDMARK_DRIFT_OUT_OF_TOLERANCE" in landmark_report["failure_reasons"]
    )
    assert landmark_report["drift_error_seconds"] == pytest.approx(
        expected_drift, abs=0.01
    )


def test_large_drift_does_not_alias_onto_an_adjacent_note(tmp_path: Path) -> None:
    """A drift large enough to approach the spacing between notes must not
    let an index-identified landmark be silently satisfied by a neighboring
    note's time landing near the originally expected clock position."""
    truth = _fixture(tmp_path)
    drift_rate = 0.5 / 19  # produces ~0.513s of drift at the last note
    xml_path = _build_packaged_xml(tmp_path, truth, drift_rate=drift_rate)
    expected_first = _expected_first_onset(truth)
    expected_landmark = _expected_last_onset(truth)
    expected_drift = drift_rate * (expected_landmark - expected_first)
    assert expected_drift > 0.5

    # The penultimate note's *drifted* packaged time lands suspiciously close
    # to the last note's *undrifted* expected time -- proximity-based
    # matching would alias onto it and report a false PASS.
    times = packaged_note_times_seconds(xml_path)
    assert abs(times[-2] - expected_landmark) < 0.01

    landmark_report = verify_packaged_landmark_drift(
        xml_path, expected_landmark, note_index=-1
    )
    assert landmark_report["verdict"] == "FAIL"
    assert (
        "PACKAGED_LANDMARK_DRIFT_OUT_OF_TOLERANCE" in landmark_report["failure_reasons"]
    )
    assert landmark_report["packaged_landmark_seconds"] == pytest.approx(
        times[-1], abs=1e-6
    )
    assert landmark_report["drift_error_seconds"] == pytest.approx(
        expected_drift, abs=0.01
    )


def test_out_of_range_note_index_fails_closed(tmp_path: Path) -> None:
    truth = _fixture(tmp_path)
    xml_path = _build_packaged_xml(tmp_path, truth)
    note_count = len(packaged_note_times_seconds(xml_path))

    with pytest.raises(PackagedLandmarkDriftError, match="out of range"):
        packaged_note_time_at_index(xml_path, note_count)
    with pytest.raises(PackagedLandmarkDriftError, match="out of range"):
        packaged_note_time_at_index(xml_path, -note_count - 1)


def test_missing_packaged_xml_fails_closed(tmp_path: Path) -> None:
    with pytest.raises(PackagedLandmarkDriftError):
        packaged_note_times_seconds(tmp_path / "does_not_exist.xml")


def test_packaged_xml_without_notes_fails_closed(tmp_path: Path) -> None:
    xml_path = tmp_path / "empty.xml"
    xml_path.write_text(
        '<song><levels><level><notes count="0"/></level></levels></song>',
        encoding="utf-8",
    )
    with pytest.raises(PackagedLandmarkDriftError):
        packaged_note_times_seconds(xml_path)


def test_malformed_packaged_xml_fails_closed(tmp_path: Path) -> None:
    xml_path = tmp_path / "malformed.xml"
    xml_path.write_text("<song><levels>", encoding="utf-8")
    with pytest.raises(PackagedLandmarkDriftError):
        packaged_note_times_seconds(xml_path)


def test_zero_or_negative_tolerance_is_rejected(tmp_path: Path) -> None:
    truth = _fixture(tmp_path)
    xml_path = _build_packaged_xml(tmp_path, truth)
    with pytest.raises(ValueError, match="tolerance_seconds must be positive"):
        verify_packaged_landmark_drift(
            xml_path, _expected_last_onset(truth), note_index=-1, tolerance_seconds=0.0
        )
