from __future__ import annotations

import pytest

from rocksmith_cdlc_generator.adaptive_multitrack import (
    draft_from_multitrack_harmony, reconcile_harmony,
)
from rocksmith_cdlc_generator.score_source import ArrangementRole
from rocksmith_cdlc_generator.source_import import SourceTrustClass
from tests.test_adaptive_harmony import arrangement, note


def guitar(pitches=(48,52,55), role=ArrangementRole.rhythm):
    return arrangement([note(i,p) for i,p in enumerate(pitches)], [(0,1,2)], role=role).model_copy(update={"source_track_index": 1 if role is ArrangementRole.lead else 0})


def bass(pitch=36, **kwargs):
    return arrangement([note(0,pitch,**kwargs)], [], role=ArrangementRole.bass).model_copy(update={"source_track_index":2})


def test_corroborated_both_instruments_preserve_clock():
    g, b = guitar(), bass()
    before = (g.model_dump_json(), b.model_dump_json())
    r = reconcile_harmony(g,(b,))
    s, = r.spans
    assert r.blocker is None and not s.blockers
    assert s.bass_event_indices == (0,) and s.bass_onset_pc == 0
    gd = draft_from_multitrack_harmony(g,(b,),instrument="guitar")
    bd = draft_from_multitrack_harmony(g,(b,),instrument="bass")
    assert gd.blocker is None and bd.blocker is None
    assert gd.timeline_id == bd.timeline_id == r.timeline_id
    assert gd.guitar[0].start_seconds == bd.bass[0].start_seconds == 7.13
    assert gd.guitar[0].end_seconds == bd.bass[0].end_seconds == 7.13+2
    assert (g.model_dump_json(), b.model_dump_json()) == before


@pytest.mark.parametrize("pitch,reason", [
    (37,"BASS_NON_CHORD_TONE"),
])
def test_bass_disagreement_cannot_generate(pitch,reason):
    r = reconcile_harmony(guitar(),(bass(pitch),))
    assert reason in r.spans[0].blockers
    d = draft_from_multitrack_harmony(guitar(),(bass(pitch),),instrument="guitar")
    assert d.blocker and not d.guitar


def test_bass_fifth_after_root_corroborates():
    b = arrangement([note(0,36,duration=1),note(1,43,start=8.13,duration=1)],
                    [],role=ArrangementRole.bass).model_copy(update={"source_track_index":2})
    r = reconcile_harmony(guitar(),(b,))
    assert not r.spans[0].blockers and r.spans[0].bass_event_indices == (0,1)


def test_second_guitar_agreement_and_conflict():
    g = guitar()
    lead = guitar(role=ArrangementRole.lead)
    r = reconcile_harmony(g,(lead,bass()))
    assert len(r.spans[0].corroborating_chord_ids) == 1
    assert r.timeline_id == reconcile_harmony(g,(bass(),lead)).timeline_id
    conflict = guitar((48,51,55),role=ArrangementRole.lead)
    d = draft_from_multitrack_harmony(g,(conflict,),instrument="bass")
    assert d.blocker == "CONFLICTING_GUITAR_HARMONY" and not d.bass


@pytest.mark.parametrize("field",["recording_sha256","score_sha256"])
def test_mismatched_source_blocks(field):
    b = bass().model_copy(update={field:"d"*64})
    assert reconcile_harmony(guitar(),(b,)).blocker == "CROSS_TRACK_SOURCE_MISMATCH"


def test_duplicate_role_and_missing_evidence():
    g = guitar()
    assert reconcile_harmony(g,(g,)).blocker == "DUPLICATE_ARRANGEMENT_ROLE"
    assert reconcile_harmony(g,()).blocker == "MISSING_CROSS_TRACK_EVIDENCE"


def test_secondary_sound_in_gap_blocks():
    g = guitar()
    b = bass(start=9.0,duration=2)
    assert reconcile_harmony(g,(b,)).blocker == "SECONDARY_SOUND_OUTSIDE_PRIMARY_HARMONY"


def test_untrusted_bass_blocks_even_if_pitch_matches():
    b = bass(trust_class=SourceTrustClass.symbolic_unverified)
    r = reconcile_harmony(guitar(),(b,))
    assert r.spans[0].blockers == ("UNQUALIFIED_BASS_EVIDENCE",)


def test_digest_changes_when_bass_changes():
    assert reconcile_harmony(guitar(),(bass(),)).timeline_id != reconcile_harmony(
        guitar(),(bass(40),)).timeline_id


def test_single_note_lead_is_not_harmonic_authority():
    lead = arrangement([note(0,60)],[],role=ArrangementRole.lead).model_copy(update={"source_track_index":1})
    r = reconcile_harmony(guitar(),(lead,))
    assert r.spans[0].blockers == ("UNRESOLVED_SECONDARY_HARMONY",)


def test_capo_source_not_silently_assumed():
    g = guitar().model_copy(update={"capo":2})
    assert reconcile_harmony(g,(bass(),)).blocker == "SOURCE_CAPO_PITCH_UNQUALIFIED"
def test_duplicate_track_is_not_independent_evidence():
    b = bass().model_copy(update={"source_track_index":0})
    assert reconcile_harmony(guitar(),(b,)).blocker == "DUPLICATE_SOURCE_TRACK"


def test_empty_track_is_not_corroboration():
    b = bass().model_copy(update={"notes":[]})
    assert reconcile_harmony(guitar(),(b,)).blocker == "MISSING_CROSS_TRACK_EVIDENCE"


def test_bass_overlap_is_unresolved():
    b = arrangement([note(0,36,duration=1.5),note(1,43,start=8.13,duration=0.5)],
                    [],role=ArrangementRole.bass).model_copy(update={"source_track_index":2})
    assert "OVERLAPPING_BASS_EVIDENCE" in reconcile_harmony(guitar(),(b,)).spans[0].blockers


@pytest.mark.parametrize("composed_role", [ArrangementRole.rhythm, ArrangementRole.lead])
def test_composed_source_cannot_count_as_independent_evidence(composed_role):
    g = guitar()
    lead = guitar(role=ArrangementRole.lead)
    composed = g if composed_role is ArrangementRole.rhythm else lead
    origin_track = 1 if composed_role is ArrangementRole.rhythm else 0
    composed = composed.model_copy(update={"notes": [
        n.model_copy(update={"composition_source_track_index": origin_track,
                             "composition_source_event_index": n.source_event_index})
        for n in composed.notes
    ]})
    if composed_role is ArrangementRole.rhythm:
        g = composed
    else:
        lead = composed
    result = reconcile_harmony(g,(lead,))
    assert result.blocker == "COMPOSED_SOURCE_INDEPENDENCE_UNPROVEN"
    assert not result.spans
    for instrument in ("guitar","bass"):
        d = draft_from_multitrack_harmony(g,(lead,),instrument=instrument)
        assert d.blocker == result.blocker and not d.guitar and not d.bass


def test_secondary_chord_roundoff_does_not_reject_agreement():
    g = guitar()
    lead = guitar(role=ArrangementRole.lead)
    lead = lead.model_copy(update={"notes": [
        n.model_copy(update={"reviewed_duration_seconds": 2.000000000000001})
        for n in lead.notes
    ]})
    r = reconcile_harmony(g,(lead,))
    assert r.blocker is None and not r.spans[0].blockers
    assert len(r.spans[0].corroborating_chord_ids) == 1
    for instrument in ("guitar","bass"):
        d = draft_from_multitrack_harmony(g,(lead,),instrument=instrument)
        assert d.blocker is None
        event = (d.guitar or d.bass)[0]
        assert event.start_seconds == 7.13 and event.end_seconds == 7.13+2


def test_material_secondary_boundary_difference_still_blocks():
    g = guitar()
    lead = guitar(role=ArrangementRole.lead)
    lead = lead.model_copy(update={"notes": [
        n.model_copy(update={"reviewed_duration_seconds": 1.999})
        for n in lead.notes
    ]})
    r = reconcile_harmony(g,(lead,))
    assert "SECONDARY_CHORD_INTERVAL_MISMATCH" in r.spans[0].blockers

def test_bass_onset_inversion_drives_both_drafts():
    g,b = guitar(),bass(40)
    gd = draft_from_multitrack_harmony(g,(b,),instrument="guitar")
    bd = draft_from_multitrack_harmony(g,(b,),instrument="bass")
    assert gd.blocker is None and bd.blocker is None
    assert bd.bass[0].midi % 12 == 4
    v = gd.guitar[0].voicing
    pitches = [p+f+v.capo for p,f in zip((40,45,50,55,59,64),v.frets) if f>=0]
    assert min(pitches)%12 == 4 and {p%12 for p in pitches} == {0,4,7}

def test_low_confidence_bass_cannot_corroborate():
    r = reconcile_harmony(guitar(),(bass(import_confidence=0.79),))
    assert r.spans[0].blockers == ("UNQUALIFIED_BASS_EVIDENCE",)


def test_multitrack_project_adapter_uses_atomic_loader(tmp_path,monkeypatch):
    from rocksmith_cdlc_generator import adaptive_multitrack as m
    def load(project,roles):
        assert project == tmp_path and roles == (ArrangementRole.rhythm,ArrangementRole.bass)
        return guitar(),bass()
    monkeypatch.setattr(m,"reviewed_export_arrangements",load)
    d = m.draft_from_project_multitrack(tmp_path,primary_role=ArrangementRole.rhythm,
                                       secondary_roles=(ArrangementRole.bass,),instrument="bass")
    assert d.blocker is None and d.bass
