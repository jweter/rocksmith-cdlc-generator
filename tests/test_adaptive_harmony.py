from __future__ import annotations

import pytest

from rocksmith_cdlc_generator import adaptive_harmony as harmony
from rocksmith_cdlc_generator.reviewed_export_events import (
    ReviewedExportArrangement, ReviewedExportChordGroup, ReviewedExportNote,
)
from rocksmith_cdlc_generator.score_source import ArrangementRole
from rocksmith_cdlc_generator.source_import import SourceTrustClass


def note(i, midi, start=7.13, duration=2.0, **kw):
    data = dict(source_event_index=i, source_start_seconds=start,
                source_duration_seconds=duration, reviewed_start_seconds=start,
                reviewed_duration_seconds=duration, midi=midi,
                import_confidence=1.0, trust_class=SourceTrustClass.symbolic_verified,
                position_ready=True)
    data.update(kw)
    return ReviewedExportNote(**data)


def arrangement(notes, groups, role=ArrangementRole.rhythm):
    return ReviewedExportArrangement(
        role=role, source_track_index=0, source_output_json="synthetic.json",
        source_output_sha256="a"*64, recording_sha256="b"*64, score_sha256="c"*64,
        notes=notes, chord_groups=[
            ReviewedExportChordGroup(source_event_indices=list(g)) for g in groups
        ],
    )


@pytest.mark.parametrize("pitches,root,quality", [
    ([48, 52, 55], 0, "major"), ([45, 48, 52], 9, "minor"),
    ([40, 47, 52], 4, "power"), ([49, 53, 56], 1, "major"),
])
def test_exact_pitch_class_identity(pitches, root, quality):
    a = arrangement([note(i, p) for i,p in enumerate(pitches)], [(0,1,2)])
    f, = harmony.analyze_reviewed_harmony(a).findings
    assert (f.root_pc, f.quality, f.blocker) == (root, quality, None)
    assert f.lowest_pc == root
    assert f.start_seconds == 7.13 and f.end_seconds == 7.13 + 2.0
    assert f.source_event_indices == (0,1,2)


def test_both_instruments_use_same_clock_and_preserve_gap():
    a = arrangement([note(i,p) for i,p in enumerate((48,52,55))] +
                    [note(i+3,p,12.0) for i,p in enumerate((43,47,50))],
                    [(0,1,2),(3,4,5)])
    before = a.model_dump_json()
    g = harmony.draft_from_reviewed_harmony(a,instrument="guitar")
    b = harmony.draft_from_reviewed_harmony(a,instrument="bass")
    assert g.blocker is None and b.blocker is None
    assert g.timeline_id == b.timeline_id
    assert [(e.start_seconds,e.end_seconds) for e in g.guitar] == [(7.13,7.13 + 2.0),(12,14)]
    assert [(e.start_seconds,e.end_seconds) for e in b.bass] == [(7.13,7.13 + 2.0),(12,14)]
    assert [e.midi%12 for e in b.bass] == [0,7]
    assert g.review_required and b.review_required
    assert a.model_dump_json() == before


def test_inversion_preserved_in_both_lanes():
    a = arrangement([note(0,40),note(1,43),note(2,48)],[(0,1,2)])
    f, = harmony.analyze_reviewed_harmony(a).findings
    assert (f.root_pc,f.lowest_pc) == (0,4)
    d = harmony.draft_from_reviewed_harmony(a,instrument="bass")
    assert d.blocker is None and d.bass[0].midi % 12 == 4
    g = harmony.draft_from_reviewed_harmony(a,instrument="guitar")
    assert g.blocker is None
    v = g.guitar[0].voicing
    pitches = [p+f+v.capo for p,f in zip((40,45,50,55,59,64),v.frets) if f>=0]
    assert min(pitches)%12 == 4 and {p%12 for p in pitches} == {0,4,7}


@pytest.mark.parametrize("pitches", [[48,49,55],[48,52,55,58],[48,52]])
def test_chromatic_or_extended_or_incomplete_not_guessed(pitches):
    a = arrangement([note(i,p) for i,p in enumerate(pitches)], [tuple(range(len(pitches)))])
    f, = harmony.analyze_reviewed_harmony(a).findings
    assert f.blocker == "UNSUPPORTED_OR_AMBIGUOUS_HARMONY"
    assert f.root_pc is None and f.quality is None
    assert harmony.draft_from_reviewed_harmony(a,instrument="bass").blocker


@pytest.mark.parametrize("change,reason", [
    ({"review_required":True},"UNVERIFIED_CHORD_MEMBER"),
    ({"trust_class":SourceTrustClass.symbolic_unverified},"UNVERIFIED_CHORD_MEMBER"),
    ({"techniques":["bend"]},"NONSTATIC_PITCH_OR_ARTICULATION"),
    ({"reviewed_duration_seconds":1.0},"NONCOEXTENSIVE_CHORD"),
])
def test_uncertain_member_blocks(change,reason):
    a = arrangement([note(0,48),note(1,52,**change),note(2,55)],[(0,1,2)])
    f, = harmony.analyze_reviewed_harmony(a).findings
    assert f.blocker == reason
    d = harmony.draft_from_reviewed_harmony(a,instrument="guitar")
    assert d.blocker == "UNRESOLVED_HARMONIC_EVIDENCE" and not d.guitar


def test_simultaneous_unreviewed_membership_not_guessed():
    a = arrangement([note(0,48),note(1,52),note(2,55)],[])
    result = harmony.analyze_reviewed_harmony(a)
    assert result.blocker == "OVERLAPPING_HARMONIC_EVIDENCE"
    assert all(f.root_pc is None for f in result.findings)


def test_single_note_in_later_region_prevents_partial_draft():
    a = arrangement([note(0,48),note(1,52),note(2,55),note(3,60,12)],[(0,1,2)])
    d = harmony.draft_from_reviewed_harmony(a,instrument="bass")
    assert d.blocker == "UNRESOLVED_HARMONIC_EVIDENCE" and not d.bass


def test_bass_only_not_harmony_authority():
    a = arrangement([note(0,40)],[],role=ArrangementRole.bass)
    assert harmony.analyze_reviewed_harmony(a).blocker == "BASS_NOT_HARMONY_AUTHORITY"


def test_projection_revision_changes_with_clock_and_source():
    a = arrangement([note(0,48),note(1,52),note(2,55)],[(0,1,2)])
    b = arrangement([note(0,48,8),note(1,52,8),note(2,55,8)],[(0,1,2)])
    c = a.model_copy(update={"recording_sha256":"d"*64})
    assert len({harmony.analyze_reviewed_harmony(x).timeline_id for x in (a,b,c)}) == 3


def test_project_adapter_reads_current_projection(monkeypatch,tmp_path):
    a = arrangement([note(0,48),note(1,52),note(2,55)],[(0,1,2)])
    def loader(path,role):
        assert path == tmp_path and role is ArrangementRole.rhythm
        return a
    monkeypatch.setattr(harmony,"reviewed_export_arrangement",loader)
    d = harmony.draft_from_project_harmony(tmp_path,source_role=ArrangementRole.rhythm,
                                          instrument="bass")
    assert d.blocker is None and d.bass
    def stale(path,role):
        raise ValueError("stale reviewed source")
    monkeypatch.setattr(harmony,"reviewed_export_arrangement",stale)
    d = harmony.draft_from_project_harmony(tmp_path,source_role=ArrangementRole.rhythm,
                                          instrument="bass")
    assert d.blocker == "REVIEWED_SOURCE_UNAVAILABLE" and not d.bass

def physical_notes(start=7.13):
    return [note(i,p,start,string_index=st,fret=f) for i,(p,st,f) in
            enumerate(((48,1,3),(52,2,2),(55,3,0)))]


def physical_arrangement(notes, groups=(), **kw):
    a = arrangement(sorted(notes, key=lambda n: (n.source_start_seconds, n.reviewed_start_seconds)), groups)
    return a.model_copy(update={"tuning_midi":(40,45,50,55,59,64), **kw})


def test_automatic_physical_group_is_candidate_not_reviewed():
    a = physical_arrangement(physical_notes())
    before = a.model_dump_json()
    f, = harmony.analyze_reviewed_harmony(a).findings
    assert (f.root_pc,f.quality,f.membership,f.blocker) == (0,"major","physical_candidate",None)
    for instrument in ("guitar","bass"):
        d = harmony.draft_from_reviewed_harmony(a,instrument=instrument)
        assert d.blocker is None and d.review_required
        assert d.guitar or d.bass
    assert a.model_dump_json() == before and not a.chord_groups


def test_reviewed_group_precedes_automatic_group():
    a = physical_arrangement(physical_notes(), [(0,1,2)])
    f, = harmony.analyze_reviewed_harmony(a).findings
    assert f.membership == "reviewed"


@pytest.mark.parametrize("change", [
    {"string_index":1,"fret":7},  # same string as first member
    {"fret":3},  # physical pitch mismatch
    {"position_ready":False},
    {"source_start_seconds":7.14},  # only reviewed time matches
    {"source_duration_seconds":1.0},
    {"reviewed_duration_seconds":1.0},
    {"composition_source_track_index":1,"composition_source_event_index":0},
])
def test_unproven_physical_group_is_not_guessed(change):
    notes = physical_notes()
    notes[1] = notes[1].model_copy(update=change)
    a = physical_arrangement(notes)
    result = harmony.analyze_reviewed_harmony(a)
    assert result.blocker == "OVERLAPPING_HARMONIC_EVIDENCE"
    assert all(f.membership == "single_note" for f in result.findings)
    assert harmony.draft_from_reviewed_harmony(a,instrument="bass").blocker


@pytest.mark.parametrize("change",[{"capo":2},{"tuning_midi":None},{"tuning_midi":(40,45,50,55)}])
def test_unqualified_tuning_never_promotes_auto_group(change):
    a = physical_arrangement(physical_notes(), **change)
    expected = "SOURCE_CAPO_PITCH_UNQUALIFIED" if "capo" in change else "OVERLAPPING_HARMONIC_EVIDENCE"
    assert harmony.analyze_reviewed_harmony(a).blocker == expected


def test_partial_review_membership_cannot_be_overridden():
    a = physical_arrangement(physical_notes(), [(0,1)])
    r = harmony.analyze_reviewed_harmony(a)
    assert r.blocker == "OVERLAPPING_HARMONIC_EVIDENCE"
    assert {f.membership for f in r.findings} == {"reviewed","single_note"}


def test_unverified_physical_notes_remain_unresolved():
    notes = physical_notes()
    notes[1] = notes[1].model_copy(update={"trust_class":SourceTrustClass.symbolic_unverified})
    a = physical_arrangement(notes)
    f, = harmony.analyze_reviewed_harmony(a).findings
    assert f.membership == "physical_candidate" and f.blocker == "UNVERIFIED_CHORD_MEMBER"
    d = harmony.draft_from_reviewed_harmony(a,instrument="guitar")
    assert d.blocker == "UNRESOLVED_HARMONIC_EVIDENCE"


def test_automatic_group_preserves_rest_and_no_second_clock():
    notes = physical_notes()
    notes += [note(i+3,p,12.0,string_index=st,fret=f) for i,(p,st,f) in
              enumerate(((43,0,3),(47,1,2),(50,2,0)))]
    a = physical_arrangement(notes)
    g = harmony.draft_from_reviewed_harmony(a,instrument="guitar")
    b = harmony.draft_from_reviewed_harmony(a,instrument="bass")
    assert g.blocker is None and b.blocker is None
    assert g.timeline_id == b.timeline_id
    assert [(e.start_seconds,e.end_seconds) for e in g.guitar] == [(7.13,7.13+2),(12,14)]
    assert [(e.start_seconds,e.end_seconds) for e in b.bass] == [(7.13,7.13+2),(12,14)]

def test_confidence_evidence_and_unqualified_source_capo():
    a = arrangement([note(0,48),note(1,52,import_confidence=0.79),note(2,55)],[(0,1,2)])
    f, = harmony.analyze_reviewed_harmony(a).findings
    assert f.minimum_import_confidence == 0.79 and f.blocker == "LOW_IMPORT_CONFIDENCE"
    a = a.model_copy(update={"capo":2})
    assert harmony.analyze_reviewed_harmony(a).blocker == "SOURCE_CAPO_PITCH_UNQUALIFIED"
