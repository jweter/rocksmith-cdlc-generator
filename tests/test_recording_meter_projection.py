from pathlib import Path

import pytest

from rocksmith_cdlc_generator.alignment import AlignmentAnchor, AlignmentReport
from rocksmith_cdlc_generator.beats import BeatEvent, TempoMap
from rocksmith_cdlc_generator.source_import import (
    ImportedSource, SourceNoteEvent, SourceProvenance, SourceTempoEvent,
    SourceTimeSignatureEvent, SourceTrack,
)


def _fixture():
    # Independent written clock: 4/4 at quarter=120, 7/8 at 120,
    # then 5/4 at 90. Recording starts 1.25s later and runs 2% slower.
    source_times = [0, .5, 1, 1.5, 2, 2.25, 2.5, 2.75, 3, 3.25, 3.5,
                    3.75, 3.75+2/3, 3.75+4/3, 5.75, 3.75+8/3]
    recording_times = [1.25 + t * 1.02 for t in source_times]
    source = ImportedSource(
        provenance=SourceProvenance(source_type="musicxml", source_filename="original.xml",
            source_sha256="a"*64, importer="fixture", importer_version="3"),
        ticks_per_beat=960,
        tempo_events=[SourceTempoEvent(tick=0,time_seconds=0,bpm=120),
                      SourceTempoEvent(tick=7200,time_seconds=3.75,bpm=90)],
        time_signatures=[SourceTimeSignatureEvent(tick=t,time_seconds=s,numerator=n,denominator=d)
            for t,s,n,d in [(0,0,4,4),(3840,2,7,8),(7200,3.75,5,4)]],
        tracks=[SourceTrack(source_track_index=0,name="Bass",instrument="bass",notes=[
            SourceNoteEvent(start_seconds=0,duration_seconds=.25,midi=40,import_confidence=1)])],
    )
    grid = TempoMap(engine="detector",beats=[BeatEvent(time=t,beat=i%4+1,measure=i//4+1,
        bpm=120,confidence=.8,is_downbeat=i%4==0) for i,t in enumerate(recording_times)])
    report = AlignmentReport(source_path="original.json",source_sha256="a"*64,recording_sha256="b"*64,
        track_index=0,audio_beat_start_index=0,global_offset_seconds=1.25,anchor_stride_beats=4,
        matched_beats=len(source_times),rms_residual_seconds=0,median_abs_residual_seconds=0,
        max_abs_residual_seconds=0,confidence=.9,regions=[],anchors=[AlignmentAnchor(
        source_time_seconds=source_times[i],audio_time_seconds=recording_times[i],
        source_beat_index=i,audio_beat_index=i,confidence=.9) for i in (0,4,11,15)])
    return source,grid,report,recording_times


def test_projects_mixed_meter_without_moving_recording_pulses():
    from rocksmith_cdlc_generator.recording_meter_projection import project_recording_meter
    source,grid,report,times = _fixture()
    result = project_recording_meter(source,grid,report,recording_sha256="b"*64)
    assert result.status == "candidate", result.reason
    projected = result.tempo_map
    assert projected is not None
    assert [b.time for b in projected.beats] == times
    assert [b.confidence for b in projected.beats] == [.8]*16
    assert [b.time for b in projected.beats if b.is_downbeat] == pytest.approx([1.25,3.29,5.075])
    assert [projected.meter_at_measure(m) for m in (1,2,3)] == [(4,4),(7,8),(5,4)]
    assert [b.bpm for b in projected.beats] == pytest.approx([120/1.02]*11+[90/1.02]*5)
    assert grid.meter_changes == []
    assert result.max_error_seconds == pytest.approx(0,abs=1e-9)


def test_rejects_phase_ambiguity_stale_identity_and_missing_pulses():
    from rocksmith_cdlc_generator.recording_meter_projection import project_recording_meter
    source,grid,report,_ = _fixture()
    ambiguous = report.model_copy(update={"phase_ambiguous":True,"equivalent_phase_candidates":2,"confidence":.5})
    assert project_recording_meter(source,grid,ambiguous,recording_sha256="b"*64).reason == "ambiguous_recording_phase"
    assert project_recording_meter(source,grid,report,recording_sha256="c"*64).reason == "stale_score_or_recording_identity"
    short = grid.model_copy(update={"beats":grid.beats[:-1]})
    assert project_recording_meter(source,short,report,recording_sha256="b"*64).reason == "written_recording_pulse_count_mismatch"
    inferred = grid.model_copy(deep=True)
    inferred.beats[-1].inferred = True
    assert project_recording_meter(source,inferred,report,recording_sha256="b"*64).reason == "inferred_recording_pulses"


def test_rejects_large_local_phase_error_without_retiming():
    from rocksmith_cdlc_generator.recording_meter_projection import project_recording_meter
    source,grid,report,_ = _fixture()
    grid.beats[6].time += .08
    result = project_recording_meter(source,grid,report,recording_sha256="b"*64)
    assert result.status == "blocked"
    assert result.reason == "recording_pulse_mismatch"
    assert result.tempo_map is None
    assert result.max_error_seconds == pytest.approx(.08)


def test_rejects_incomplete_bar_and_uncovered_timing_edge():
    from rocksmith_cdlc_generator.recording_meter_projection import project_recording_meter
    source,grid,report,_ = _fixture()
    source.time_signatures[1].tick -= 480
    assert project_recording_meter(source,grid,report,recording_sha256="b"*64).reason == "incomplete_or_inconsistent_written_measure"
    source,grid,report,_ = _fixture()
    truncated = report.model_copy(update={"anchors":report.anchors[:-1]})
    assert project_recording_meter(source,grid,truncated,recording_sha256="b"*64).reason == "written_pulse_outside_timing_coverage"


def test_human_reviewed_transform_is_used_without_reusing_old_alignment():
    from rocksmith_cdlc_generator.accepted_score_timing import AcceptedScoreTimingPoint
    from rocksmith_cdlc_generator.recording_meter_projection import project_recording_meter
    from rocksmith_cdlc_generator.reviewed_arrangement_timing import ReviewedArrangementTiming
    from rocksmith_cdlc_generator.score_source import ArrangementRole
    source,grid,report,times = _fixture()
    timing = ReviewedArrangementTiming(role=ArrangementRole.bass,source_track_index=0,
        source_output_json="source.json",source_output_sha256="c"*64,
        recording_sha256="b"*64,score_sha256="a"*64,
        points=[AcceptedScoreTimingPoint(source_beat_index=i,source_time_seconds=(t-1.25)/1.02,
            candidate_time_seconds=t,reviewed_time_seconds=t+.1,review_origin="human_anchor") for i,t in enumerate(times)])
    # Old detected grid must not be silently accepted against changed reviewed timing.
    assert project_recording_meter(source,grid,timing,recording_sha256="b"*64).reason == "recording_pulse_mismatch"
    shifted = grid.model_copy(deep=True)
    for b in shifted.beats:
        b.time += .1
    projected = project_recording_meter(source,shifted,timing,recording_sha256="b"*64)
    assert projected.status == "candidate", projected.reason
    assert projected.tempo_map is not None
    assert [b.time for b in projected.tempo_map.beats if b.is_downbeat] == pytest.approx([1.35,3.39,5.175])


def test_missing_project_authority_is_a_named_blocker(tmp_path: Path):
    from rocksmith_cdlc_generator.recording_meter_projection import build_project_recording_meter_candidate
    result = build_project_recording_meter_candidate(tmp_path)
    assert result.status == "blocked"
    assert result.reason == "missing_or_stale_project_timing_authority"


def test_old_musicxml_tempo_artifact_needs_reimport():
    from rocksmith_cdlc_generator.recording_meter_projection import project_recording_meter
    source,grid,report,_ = _fixture()
    source.provenance.importer = "rocksmith-cdlc-generator/musicxml"
    source.provenance.importer_version = "2"
    assert project_recording_meter(source,grid,report,recording_sha256="b"*64).reason == "musicxml_reimport_required"


def test_meter_candidate_cli_blocks_missing_project(tmp_path: Path, monkeypatch, capsys):
    import json
    import sys
    from rocksmith_cdlc_generator.shared_timeline_cli import main
    monkeypatch.setattr(sys,"argv",["cdlc-shared-timeline","meter-candidate",str(tmp_path)])
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 2
    assert json.loads(capsys.readouterr().out)["status"] == "blocked"


def test_preroll_and_outro_are_reported_without_dropping_recording_evidence():
    from rocksmith_cdlc_generator.recording_meter_projection import project_recording_meter
    source, grid, report, times = _fixture()
    extra = grid.beats[0].model_copy(update={"time": .75})
    outro = grid.beats[-1].model_copy(update={"time": times[-1]+.7})
    grid = grid.model_copy(update={"beats": [extra, *grid.beats, outro]})
    result = project_recording_meter(source, grid, report, recording_sha256="b"*64)
    assert result.status == "blocked"
    assert result.reason == "uncovered_recording_edges"
    assert result.tempo_map is None
    assert result.pulse_evidence is not None
    assert result.pulse_evidence.leading_recording_indices == [0]
    assert result.pulse_evidence.trailing_recording_indices == [17]
    assert result.pulse_evidence.missing_written_indices == []
    assert result.covered_tempo_map is not None
    assert [b.time for b in result.covered_tempo_map.beats] == times
    assert len(grid.beats) == 18


def test_half_rate_detected_as_evidence_not_fabricated_beats():
    from rocksmith_cdlc_generator.recording_meter_projection import project_recording_meter
    source, grid, report, _ = _fixture()
    grid = grid.model_copy(update={"beats": [b for i,b in enumerate(grid.beats) if i not in (5,7,9)]})
    result = project_recording_meter(source, grid, report, recording_sha256="b"*64)
    assert result.status == "blocked" and result.tempo_map is None
    assert result.pulse_evidence is not None
    assert result.pulse_evidence.missing_written_indices == [5,7,9]
    assert result.pulse_evidence.possible_half_rate_written_indices == [5,7,9]
    assert result.covered_tempo_map is None


def test_double_rate_detected_as_evidence_not_deleted_beats():
    from rocksmith_cdlc_generator.recording_meter_projection import project_recording_meter
    source, grid, report, _ = _fixture()
    beats = []
    for i,b in enumerate(grid.beats):
        beats.append(b)
        if 4 <= i <= 6:
            beats.append(b.model_copy(update={"time": (b.time+grid.beats[i+1].time)/2}))
    grid = grid.model_copy(update={"beats": beats})
    result = project_recording_meter(source, grid, report, recording_sha256="b"*64)
    assert result.status == "blocked" and result.tempo_map is None
    assert result.pulse_evidence is not None
    assert result.pulse_evidence.possible_double_rate_recording_indices == [5,7,9]
    assert result.pulse_evidence.interior_recording_indices == [5,7,9]
    assert result.covered_tempo_map is None


def test_isolated_missing_pulse_is_not_a_half_rate_pattern():
    from rocksmith_cdlc_generator.recording_meter_projection import project_recording_meter
    source, grid, report, _ = _fixture()
    grid = grid.model_copy(update={"beats": [b for i,b in enumerate(grid.beats) if i != 7]})
    result = project_recording_meter(source, grid, report, recording_sha256="b"*64)
    assert result.status == "blocked"
    assert result.pulse_evidence is not None
    assert result.pulse_evidence.missing_written_indices == [7]
    assert result.pulse_evidence.possible_half_rate_written_indices == []


def test_equal_pulse_counts_cannot_hide_missing_and_extra_beats():
    from rocksmith_cdlc_generator.recording_meter_projection import project_recording_meter
    source, grid, report, _ = _fixture()
    beats = [b for i,b in enumerate(grid.beats) if i != 7]
    beats.insert(1, beats[0].model_copy(update={"time": (beats[0].time+beats[1].time)/2}))
    result = project_recording_meter(source, grid.model_copy(update={"beats": beats}), report, recording_sha256="b"*64)
    assert result.status == "blocked" and result.tempo_map is None
    assert result.pulse_evidence is not None
    assert result.pulse_evidence.missing_written_indices == [7]
    assert result.pulse_evidence.interior_recording_indices == [1]
    assert result.pulse_evidence.possible_double_rate_recording_indices == []


def test_covered_window_cannot_be_mistaken_for_full_candidate():
    from rocksmith_cdlc_generator.recording_meter_projection import project_recording_meter
    source, grid, report, _ = _fixture()
    # Leading audio only: the score window remains visible, but is not promotable.
    grid = grid.model_copy(update={"beats": [grid.beats[0].model_copy(update={"time": .4}), *grid.beats]})
    result = project_recording_meter(source, grid, report, recording_sha256="b"*64)
    assert result.status == "blocked" and result.tempo_map is None
    assert result.covered_tempo_map is not None
    assert result.pulse_evidence.matched_recording_indices == list(range(1,17))
    assert result.covered_tempo_map.beats[0].time == pytest.approx(1.25)


def _reviewed_fixture(anchor_indices=(0,4,10,15)):
    from rocksmith_cdlc_generator.accepted_score_timing import AcceptedScoreTimingPoint
    from rocksmith_cdlc_generator.reviewed_arrangement_timing import ReviewedArrangementTiming
    from rocksmith_cdlc_generator.score_source import ArrangementRole
    source, grid, _, times = _fixture()
    timing = ReviewedArrangementTiming(role=ArrangementRole.bass,source_track_index=0,
        source_output_json="source.json",source_output_sha256="c"*64,
        recording_sha256="b"*64,score_sha256="a"*64,
        points=[AcceptedScoreTimingPoint(source_beat_index=i,source_time_seconds=(t-1.25)/1.02,
            candidate_time_seconds=t,reviewed_time_seconds=t,
            review_origin="human_anchor" if i in anchor_indices else "bounded_refit") for i,t in enumerate(times)])
    return source, grid, timing, times


def test_reviewed_missing_pulse_repair_is_separate_and_reversible():
    from rocksmith_cdlc_generator.recording_meter_projection import project_recording_meter
    source, grid, timing, times = _reviewed_fixture()
    original = grid.model_copy(update={"beats": [b for i,b in enumerate(grid.beats) if i != 7]})
    before = original.model_dump_json()
    result = project_recording_meter(source,original,timing,recording_sha256="b"*64)
    assert result.status == "blocked" and result.tempo_map is None
    repair = result.repair_candidate
    assert repair is not None
    assert repair.inserted_written_indices == [7]
    assert repair.excluded_recording_indices == []
    assert [b.time for b in repair.tempo_map.beats] == pytest.approx(times)
    assert repair.tempo_map.beats[7].inferred and repair.tempo_map.beats[7].confidence == 0
    assert original.model_dump_json() == before
    assert repair.original_recording_indices[7] is None


def test_reviewed_double_rate_repair_preserves_original_recording_indices():
    from rocksmith_cdlc_generator.recording_meter_projection import project_recording_meter
    source, grid, timing, times = _reviewed_fixture()
    beats = []
    for i,b in enumerate(grid.beats):
        beats.append(b)
        if 4 <= i <= 6:
            beats.append(b.model_copy(update={"time": (b.time+grid.beats[i+1].time)/2}))
    original = grid.model_copy(update={"beats": beats})
    result = project_recording_meter(source,original,timing,recording_sha256="b"*64)
    assert result.status == "blocked" and result.tempo_map is None
    repair = result.repair_candidate
    assert repair is not None
    assert repair.excluded_recording_indices == [5,7,9]
    assert repair.inserted_written_indices == []
    assert [b.time for b in repair.tempo_map.beats] == times
    assert [original.beats[i].time for i in repair.original_recording_indices] == times


def test_unreviewed_or_unbounded_pulse_errors_cannot_be_repaired():
    from rocksmith_cdlc_generator.recording_meter_projection import project_recording_meter
    source, grid, report, _ = _fixture()
    original = grid.model_copy(update={"beats": [b for i,b in enumerate(grid.beats) if i != 7]})
    assert project_recording_meter(source,original,report,recording_sha256="b"*64).repair_candidate is None
    source, grid, timing, _ = _reviewed_fixture(anchor_indices=(0,4))
    original = grid.model_copy(update={"beats": [b for i,b in enumerate(grid.beats) if i != 7]})
    assert project_recording_meter(source,original,timing,recording_sha256="b"*64).repair_candidate is None


def test_reviewed_half_rate_repair_retains_zero_confidence_for_every_reconstruction():
    from rocksmith_cdlc_generator.recording_meter_projection import project_recording_meter
    source, grid, timing, times = _reviewed_fixture()
    original = grid.model_copy(update={"beats": [b for i,b in enumerate(grid.beats) if i not in (5,7,9)]})
    result = project_recording_meter(source,original,timing,recording_sha256="b"*64)
    assert result.status == "blocked" and result.tempo_map is None
    repair = result.repair_candidate
    assert repair is not None
    assert repair.inserted_written_indices == [5,7,9]
    assert [b.time for b in repair.tempo_map.beats] == pytest.approx(times)
    assert all(repair.tempo_map.beats[i].inferred and repair.tempo_map.beats[i].confidence == 0 for i in (5,7,9))
    assert [i for i in repair.original_recording_indices if i is not None] == list(range(13))


def test_candidate_only_review_points_and_unpatterned_extras_do_not_authorize_repair():
    from rocksmith_cdlc_generator.recording_meter_projection import project_recording_meter
    source, grid, timing, _ = _reviewed_fixture()
    points = [p.model_copy(update={"review_origin":"candidate"}) if i == 7 else p for i,p in enumerate(timing.points)]
    weak = timing.model_copy(update={"points":points})
    missing = grid.model_copy(update={"beats":[b for i,b in enumerate(grid.beats) if i != 7]})
    assert project_recording_meter(source,missing,weak,recording_sha256="b"*64).repair_candidate is None
    beats = list(grid.beats)
    beats.insert(7,beats[6].model_copy(update={"time":(beats[6].time+beats[7].time)/2}))
    extra = grid.model_copy(update={"beats":beats})
    assert project_recording_meter(source,extra,timing,recording_sha256="b"*64).repair_candidate is None


def test_repair_evidence_digests_change_with_recording_or_review():
    from hashlib import sha256
    from rocksmith_cdlc_generator.recording_meter_projection import project_recording_meter
    source, grid, timing, _ = _reviewed_fixture()
    original = grid.model_copy(update={"beats":[b for i,b in enumerate(grid.beats) if i != 7]})
    repair = project_recording_meter(source,original,timing,recording_sha256="b"*64).repair_candidate
    assert repair is not None
    assert repair.original_grid_sha256 == sha256(original.model_dump_json().encode()).hexdigest()
    assert repair.reviewed_timing_sha256 == sha256(timing.model_dump_json().encode()).hexdigest()
    assert repair.source_sha256 == source.provenance.source_sha256
    assert repair.recording_sha256 == "b"*64
