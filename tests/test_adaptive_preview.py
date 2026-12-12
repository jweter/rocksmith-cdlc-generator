import pytest
from rocksmith_cdlc_generator import adaptive_preview as m
from rocksmith_cdlc_generator.score_source import ArrangementRole
from tests.test_adaptive_harmony import arrangement,note


@pytest.mark.parametrize("mode",["Cowboy chords","CAGED rhythm","Bass roots",
                                 "Bass chord tones","Chord-tone exercise"])
def test_candidate_preview_uses_reviewed_source_and_never_mutates(mode):
    a=arrangement([note(0,48),note(1,52),note(2,55)],[(0,1,2)])
    before=a.model_dump_json()
    p=m.preview_arrangement(a,mode=mode)
    assert p.draft.blocker is None and p.draft.review_required
    assert p.original_note_count==3 and p.candidate_event_count>0
    assert len(m.preview_rows(p))==p.candidate_event_count
    assert a.model_dump_json()==before


def test_exact_lead_mode_preserves_pitch():
    a=arrangement([note(0,64)],[],role=ArrangementRole.lead)
    p=m.preview_arrangement(a,mode="Exact lead melody")
    assert p.draft.blocker is None and p.draft.guitar_notes[0].midi==64


def test_unresolved_harmony_or_stale_source_has_no_rows(tmp_path,monkeypatch):
    a=arrangement([note(0,48)],[])
    p=m.preview_arrangement(a,mode="Cowboy chords")
    assert p.draft.blocker and not m.preview_rows(p)
    def stale(*args):
        raise ValueError("stale")
    monkeypatch.setattr(m,"reviewed_export_arrangement",stale)
    p=m.preview_project(tmp_path,source_role=ArrangementRole.rhythm,mode="Cowboy chords")
    assert p.draft.blocker=="REVIEWED_SOURCE_UNAVAILABLE" and not m.preview_rows(p)


def test_desktop_preview_module_imports():
    from rocksmith_cdlc_generator.adaptive_preview_ui import AdaptivePreviewWindow
    from rocksmith_cdlc_generator.song_workspace_ui import SongWorkspaceWindow
    assert callable(AdaptivePreviewWindow)
    assert callable(SongWorkspaceWindow._open_adaptive_preview)