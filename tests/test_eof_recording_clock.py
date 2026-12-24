from __future__ import annotations

import pytest

from rocksmith_cdlc_generator.alignment import AlignmentAnchor, AlignmentRegion, AlignmentReport
from rocksmith_cdlc_generator.eof_recording_clock import (
    EOFProjectRecordingClockReport,
    EOFRecordingClockFixture,
    EOFRecordingClockObservation,
    compare_source_to_eof_recording_clock,
)
from rocksmith_cdlc_generator.score_source import ArrangementRole
from rocksmith_cdlc_generator.source_import import (
    ImportedSource,
    SourceNoteEvent,
    SourceProvenance,
    SourceTempoEvent,
    SourceTimeSignatureEvent,
    SourceTrack,
    SourceTrustClass,
)


def _note(start: float, fret: int) -> SourceNoteEvent:
    return SourceNoteEvent(
        start_seconds=start,
        duration_seconds=0.25,
        midi=40 + fret,
        string_index=1,
        fret=fret,
        import_confidence=1.0,
        trust_class=SourceTrustClass.symbolic_unverified,
    )


def _source() -> ImportedSource:
    return ImportedSource(
        provenance=SourceProvenance(
            source_type="gp5",
            source_filename="fixture.gp5",
            source_sha256="a" * 64,
            importer="fixture",
            importer_version="1",
        ),
        tempo_events=[SourceTempoEvent(tick=0, time_seconds=0.0, bpm=120.0)],
        time_signatures=[
            SourceTimeSignatureEvent(
                tick=0,
                time_seconds=0.0,
                numerator=4,
                denominator=4,
            )
        ],
        beat_times_seconds=[float(index) * 0.5 for index in range(80)],
        tracks=[
            SourceTrack(
                source_track_index=1,
                name="Lead",
                instrument="lead",
                tuning_midi=[40, 45, 50, 55, 59, 64],
                notes=[_note(4.0, 8), _note(8.0, 9), _note(12.0, 10)],
            )
        ],
    )


def _alignment(*, offset: float) -> AlignmentReport:
    anchors = [
        AlignmentAnchor(
            source_time_seconds=float(source),
            audio_time_seconds=float(source) + offset,
            source_beat_index=source,
            audio_beat_index=source,
            confidence=0.9,
        )
        for source in (0, 10, 20, 30)
    ]
    return AlignmentReport(
        source_path="fixture.json",
        source_sha256="a" * 64,
        recording_sha256="b" * 64,
        track_index=1,
        audio_beat_start_index=0,
        global_offset_seconds=offset,
        anchor_stride_beats=10,
        matched_beats=31,
        rms_residual_seconds=0.0,
        median_abs_residual_seconds=0.0,
        max_abs_residual_seconds=0.0,
        confidence=0.9,
        anchors=anchors,
        regions=[
            AlignmentRegion(
                source_start_seconds=left.source_time_seconds,
                source_end_seconds=right.source_time_seconds,
                audio_start_seconds=left.audio_time_seconds,
                audio_end_seconds=right.audio_time_seconds,
                rms_residual_seconds=0.0,
                max_abs_residual_seconds=0.0,
                confidence=0.9,
            )
            for left, right in zip(anchors, anchors[1:])
        ],
    )


def _fixture(times: list[float]) -> EOFRecordingClockFixture:
    return EOFRecordingClockFixture(
        fixture_id="recording-clock-reference",
        score_sha256="a" * 64,
        recording_sha256="b" * 64,
        source_track_index=1,
        instrument=ArrangementRole.lead,
        eof_version="1.8RC14",
        evidence_note="Sparse local EOF observations against the same recording.",
        observations=[
            EOFRecordingClockObservation(
                event_index=index,
                eof_recording_time_seconds=time,
                score_bar=3 + index * 2,
                string_index=1,
                fret=8 + index,
            )
            for index, time in enumerate(times)
        ],
    )


def test_constant_two_bar_late_mapping_is_reported_on_recording_clock() -> None:
    source = _source()
    # At 120 BPM in 4/4, four seconds is exactly two bars.
    report = compare_source_to_eof_recording_clock(
        source,
        _alignment(offset=4.0),
        _fixture([4.0, 8.0, 12.0]),
    )

    assert report.classification == "constant_offset"
    assert report.first_playable_delta_seconds == pytest.approx(4.0)
    assert report.median_abs_error_seconds == pytest.approx(4.0)
    assert report.max_abs_error_seconds == pytest.approx(4.0)
    assert report.delta_spread_seconds == pytest.approx(0.0)
    assert [item.estimated_bar_delta for item in report.results] == pytest.approx([2.0, 2.0, 2.0])


def test_changing_delta_across_observations_is_classified_as_drift() -> None:
    source = _source()
    # Current mapping is source time; EOF observations diverge increasingly later.
    report = compare_source_to_eof_recording_clock(
        source,
        _alignment(offset=0.0),
        _fixture([4.0, 7.7, 11.2]),
    )

    assert report.classification == "drift"
    assert report.delta_spread_seconds == pytest.approx(0.8)
    assert report.max_abs_error_seconds == pytest.approx(0.8)


def test_single_observation_is_explicitly_insufficient_for_offset_vs_drift() -> None:
    source = _source()
    fixture = _fixture([4.0]).model_copy(
        update={"observations": [_fixture([4.0]).observations[0]]}
    )
    report = compare_source_to_eof_recording_clock(source, _alignment(offset=0.0), fixture)

    assert report.classification == "insufficient"
    assert report.max_abs_error_seconds == pytest.approx(0.0)


def test_fixture_fails_closed_for_stale_recording_hash() -> None:
    source = _source()
    fixture = _fixture([4.0, 8.0, 12.0]).model_copy(
        update={"recording_sha256": "c" * 64}
    )

    with pytest.raises(ValueError, match="stale for the current recording"):
        compare_source_to_eof_recording_clock(source, _alignment(offset=0.0), fixture)


def test_position_fingerprint_prevents_comparing_wrong_source_event() -> None:
    source = _source()
    fixture = _fixture([4.0, 8.0, 12.0])
    wrong = fixture.observations[0].model_copy(update={"fret": 7})
    fixture = fixture.model_copy(update={"observations": [wrong, *fixture.observations[1:]]})

    with pytest.raises(ValueError, match="identifies the wrong event"):
        compare_source_to_eof_recording_clock(source, _alignment(offset=0.0), fixture)


@pytest.mark.parametrize("role", [ArrangementRole.lead, ArrangementRole.rhythm, ArrangementRole.bass])
@pytest.mark.parametrize("starts, expected", [
    ([4.0], False),
    ([4.0, 4.0], False),
    ([4.0, 8.0, 12.0], True),
])
def test_recording_clock_match_requires_distinct_landmarks(
    role: ArrangementRole, starts: list[float], expected: bool
) -> None:
    source = _source()
    track = source.tracks[0].model_copy(update={
        "notes": [_note(start, 8 + index) for index, start in enumerate(starts)],
    })
    source = source.model_copy(update={"tracks": [track]})
    fixture = _fixture(starts).model_copy(update={"instrument": role})
    comparison = compare_source_to_eof_recording_clock(source, _alignment(offset=0.0), fixture)
    report = EOFProjectRecordingClockReport(
        instrument=role,
        score_sha256=fixture.score_sha256,
        recording_sha256=fixture.recording_sha256,
        source_track_index=fixture.source_track_index,
        fixture_id=fixture.fixture_id,
        fixture_sha256="c" * 64,
        eof_version=fixture.eof_version,
        evidence_note=fixture.evidence_note,
        shared_timeline_sha256="d" * 64,
        timing_tolerance_seconds=0.05,
        comparison=comparison,
    )
    assert comparison.classification == ("constant_offset" if expected else "insufficient")
    assert report.matched is expected
    if not expected:
        legacy = report.model_copy(update={
            "comparison": comparison.model_copy(update={"classification": "constant_offset"}),
        })
        assert not legacy.matched


def _phase_grid():
    from rocksmith_cdlc_generator.beats import BeatEvent, TempoMap
    return TempoMap(engine="fixture", beats=[BeatEvent(time=.5*i, beat=i%4+1,
        measure=i//4+1,bpm=120,confidence=.9,is_downbeat=i%4==0) for i in range(120)])


def test_independent_landmarks_resolve_two_measure_phase_not_earliest_guess():
    from rocksmith_cdlc_generator.eof_recording_phase import resolve_recording_phase
    grid = _phase_grid()
    result = resolve_recording_phase(_source(),grid,_fixture([8,12,16]),recording_sha256="b"*64)
    assert result.status == "candidate", result.reason
    assert result.audio_beat_start_index == 8
    assert result.max_error_seconds == pytest.approx(0)
    assert result.tested_phase_count == 41
    assert result.landmark_count == 3


def test_independent_landmarks_reject_stale_and_inconsistent_evidence():
    from rocksmith_cdlc_generator.eof_recording_phase import resolve_recording_phase
    grid = _phase_grid()
    result = resolve_recording_phase(_source(),grid,_fixture([8,12,16]),recording_sha256="c"*64)
    assert result.status == "blocked" and result.audio_beat_start_index is None
    result = resolve_recording_phase(_source(),grid,_fixture([8,12.2,16]),recording_sha256="b"*64)
    assert result.reason == "no_phase_matches_all_landmarks"


def test_phase_landmarks_need_three_distinct_onsets_and_position_fingerprints():
    from rocksmith_cdlc_generator.eof_recording_phase import resolve_recording_phase
    grid = _phase_grid()
    fixture = _fixture([8,12])
    assert resolve_recording_phase(_source(),grid,fixture,recording_sha256="b"*64).reason == "insufficient_distinct_landmarks"
    fixture = _fixture([8,12,16])
    fixture = fixture.model_copy(update={"observations":[fixture.observations[0].model_copy(update={"string_index":None,"fret":None}),*fixture.observations[1:]]})
    assert resolve_recording_phase(_source(),grid,fixture,recording_sha256="b"*64).reason == "missing_landmark_position"


def test_phase_candidate_preserves_ambiguity_when_adjacent_pulses_are_too_close():
    from rocksmith_cdlc_generator.eof_recording_phase import resolve_recording_phase
    grid = _phase_grid()
    for i, beat in enumerate(grid.beats):
        beat.time = .08*i
    # Source onsets occupy symbolic positions 8, 16, 24. Two adjacent
    # phases are within the ambiguity band, despite one having zero error.
    result = resolve_recording_phase(_source(),grid,_fixture([1.28,1.92,2.56]),recording_sha256="b"*64)
    assert result.status == "blocked"
    assert result.reason == "independent_phase_ambiguous"
    assert result.audio_beat_start_index is None
    assert result.competing_phase_indices == (7,8,9)


def test_inferred_landmark_anchor_cannot_resolve_phase():
    from rocksmith_cdlc_generator.eof_recording_phase import resolve_recording_phase
    grid = _phase_grid()
    grid.beats[16].inferred = True
    result = resolve_recording_phase(_source(),grid,_fixture([8,12,16]),recording_sha256="b"*64)
    assert result.status == "blocked" and result.audio_beat_start_index is None


def test_phase_diagnostic_cli_blocks_missing_project(tmp_path, monkeypatch, capsys):
    import json
    import sys
    from rocksmith_cdlc_generator.eof_cli import main
    monkeypatch.setattr(sys,"argv",["cdlc-eof",str(tmp_path),"--resolve-recording-phase-fixture",str(tmp_path/"missing.json")])
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 2
    assert json.loads(capsys.readouterr().out)["status"] == "blocked"


def test_inferred_competing_phase_cannot_make_other_phase_unique():
    from rocksmith_cdlc_generator.eof_recording_phase import resolve_recording_phase
    grid = _phase_grid()
    for i, beat in enumerate(grid.beats):
        beat.time = .08*i
    grid.beats[15].inferred = True
    grid.beats[18].inferred = True
    result = resolve_recording_phase(_source(),grid,_fixture([1.28,1.92,2.56]),recording_sha256="b"*64)
    assert result.reason == "independent_phase_ambiguous"
    assert result.competing_phase_indices == (7,8,9)
