from contextlib import contextmanager

import pytest

from rocksmith_cdlc_generator import adaptive_reviewed_grid as m
from rocksmith_cdlc_generator import adaptive_preview as preview
from rocksmith_cdlc_generator.accepted_score_timing import AcceptedScoreTimingMap, AcceptedScoreTimingPoint
from rocksmith_cdlc_generator.reviewed_score_timing_authority import ReviewedScoreTimingAuthority
from rocksmith_cdlc_generator.score_source import ArrangementRole
from tests.test_adaptive_harmony import arrangement, note


def fixture(offset=4.0):
    points=[
        AcceptedScoreTimingPoint(source_beat_index=i,source_time_seconds=float(i),
            candidate_time_seconds=float(i)+4.0,reviewed_time_seconds=t+offset,
            review_origin="human_anchor" if i in (0,6) else "bounded_refit")
        for i,t in enumerate((0.0,0.5,1.0,1.75,2.5,3.25,4.0))
    ]
    authority=ReviewedScoreTimingAuthority(timing_map=AcceptedScoreTimingMap(
        recording_sha256="b"*64,score_sha256="c"*64,authority_track_index=0,
        authority_output_sha256="a"*64,human_anchor_count=2,bounded_region_count=1,
        reviewed_beat_count=7,unchanged_beat_count=0,
        max_abs_adjustment_seconds=max(abs(p.reviewed_time_seconds-p.candidate_time_seconds) for p in points),
        points=points))
    # Two chords separated by a source rest. First chord starts off the beat.
    notes=[note(i,p,start=offset+0.25,duration=0.75,source_start_seconds=0.5,
                source_duration_seconds=1.5) for i,p in enumerate((48,52,55))]
    notes += [note(i+3,p,start=offset+2.5,duration=1.5,source_start_seconds=4.0,
                   source_duration_seconds=2.0) for i,p in enumerate((43,47,50))]
    return arrangement(notes,[(0,1,2),(3,4,5)]),authority


@pytest.mark.parametrize("mode",preview.GRID_MODES)
def test_approved_grid_modes_preserve_offset_and_rest(mode):
    a,authority=fixture()
    before=(a.model_dump_json(),authority.model_dump_json())
    result=preview.preview_arrangement(a,mode=mode,authority=authority)
    d=result.draft
    assert d.blocker is None and d.review_required and len(d.beat_grid_sha256)==64
    events=d.guitar or d.guitar_notes or d.bass
    assert events[0].start_seconds==4.25 and events[-1].end_seconds==8.0
    assert all(e.end_seconds<=5.0 or e.start_seconds>=6.5 for e in events)
    assert (a.model_dump_json(),authority.model_dump_json())==before


def test_shifted_projection_is_rejected_even_with_matching_source_hashes():
    a,authority=fixture()
    shifted,_=fixture(offset=8.0)
    assert shifted.recording_sha256==a.recording_sha256
    result=preview.preview_arrangement(shifted,mode="Cowboy beat strum",authority=authority)
    assert result.draft.blocker=="REVIEWED_GRID_MISMATCH"
    assert not result.draft.guitar


def test_revision_changes_and_missing_grid_blocks():
    a,authority=fixture()
    shifted,new_authority=fixture(offset=8.0)
    assert m.verify_projection_clock(a,authority)!=m.verify_projection_clock(shifted,new_authority)
    assert preview.preview_arrangement(a,mode="Fingerstyle").draft.blocker=="PROMOTED_GRID_REQUIRED"


def test_project_loader_reads_both_under_one_lock(tmp_path,monkeypatch):
    a,authority=fixture()
    held=False
    calls=[]
    @contextmanager
    def lock(project):
        nonlocal held
        assert not held and project==tmp_path.resolve()
        held=True
        try:
            yield
        finally:
            held=False
    def grid(project):
        assert held
        calls.append("grid")
        return authority
    def source(project,role):
        assert held and role is ArrangementRole.rhythm
        calls.append("notes")
        return a
    monkeypatch.setattr(m,"score_mapping_transaction",lock)
    monkeypatch.setattr(m,"_load_current_reviewed_score_timing_locked",grid)
    monkeypatch.setattr(m,"_reviewed_export_arrangement_locked",source)
    result=preview.preview_project(tmp_path,source_role=ArrangementRole.rhythm,mode="Bass beat roots")
    assert calls==["grid","notes"] and not held and result.draft.blocker is None
    def stale(project):
        raise ValueError("stale authority")
    monkeypatch.setattr(m,"_load_current_reviewed_score_timing_locked",stale)
    result=preview.preview_project(tmp_path,source_role=ArrangementRole.rhythm,mode="Fingerstyle")
    assert result.draft.blocker=="REVIEWED_GRID_UNAVAILABLE"
    assert not result.draft.guitar_notes


def test_beat_boundary_roundoff_does_not_create_tiny_extra_events():
    from rocksmith_cdlc_generator.adaptive_groove import _segments
    from tests.test_adaptive_guitar import span
    assert _segments(span(start=0.1+0.2,end=0.6),(0.0,0.3,0.6))==((0.1+0.2,0.6),)
