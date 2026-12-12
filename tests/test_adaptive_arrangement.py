from __future__ import annotations

import pytest
from pydantic import ValidationError

from rocksmith_cdlc_generator.adaptive_arrangement import (
    HarmonySpan,
    build_adaptive_draft,
    caged_major_candidates,
)

GUITAR = (40, 45, 50, 55, 59, 64)
BASS = (28, 33, 38, 43)


def span(start=7.13, end=9.13, root=0, quality="major"):
    return HarmonySpan(start_seconds=start, end_seconds=end, root_pc=root,
                       quality=quality, source_id="synthetic-score")


def test_open_chord_same_clock_and_rests():
    spans = (span(), span(12.0, 15.0, 7))
    draft = build_adaptive_draft(spans, timeline_id="aligned", instrument="guitar")
    assert draft.blocker is None and draft.review_required
    assert [(e.start_seconds, e.end_seconds) for e in draft.guitar] == [
        (7.13, 9.13), (12.0, 15.0)
    ]
    assert all(e.voicing.capo == 0 for e in draft.guitar)
    assert draft.guitar[0].voicing.frets == (-1, 3, 2, 0, 1, 0)
    assert draft.timeline_id == "aligned"
    assert not draft.bass


def test_capo_preserves_original_key_for_entire_progression():
    spans = (span(root=6, quality="minor"), span(10.0, 12.0, 2))
    draft = build_adaptive_draft(spans, timeline_id="aligned", instrument="guitar", capo=2)
    assert draft.blocker is None
    for s, e in zip(spans, draft.guitar):
        pitches = {(p+f+e.voicing.capo)%12 for p,f in zip(GUITAR,e.voicing.frets) if f>=0}
        third = 3 if s.quality == "minor" else 4
        assert pitches == {s.root_pc, (s.root_pc+third)%12, (s.root_pc+7)%12}


def test_power_chord_never_invents_third():
    d = build_adaptive_draft((span(root=4, quality="power"),),
                             timeline_id="aligned", instrument="guitar")
    v = d.guitar[0].voicing
    assert {(p+f+v.capo)%12 for p,f in zip(GUITAR,v.frets) if f>=0} == {4,11}


def test_caged_five_exact_c_major_shapes():
    shapes = caged_major_candidates(0)
    assert [s.shape for s in shapes] == list("CAGED")
    for s in shapes:
        assert {(p+f)%12 for p,f in zip(GUITAR,s.frets) if f>=0} == {0,4,7}


@pytest.mark.parametrize("root", range(12))
def test_all_caged_candidates_are_exact(root):
    for s in caged_major_candidates(root, max_fret=15):
        assert max(s.frets) <= 15
        assert {(p+f)%12 for p,f in zip(GUITAR,s.frets) if f>=0} == {
            root, (root+4)%12, (root+7)%12
        }


@pytest.mark.parametrize("root", range(12))
def test_bass_root_fifth_octave_matches_pitch_and_bounds(root):
    s = span(root=root)
    d = build_adaptive_draft((s,), timeline_id="aligned", instrument="bass",
                             bass_mode="root_fifth_octave")
    if root in (1, 2, 3):
        assert d.blocker == "NO_FIRST_POSITION_BASS_PATTERN"
        assert not d.bass
        return
    assert d.blocker is None
    assert len(d.bass) == 3
    assert d.bass[0].midi % 12 == root
    assert [e.midi-d.bass[0].midi for e in d.bass] == [0,7,12]
    assert d.bass[0].start_seconds == s.start_seconds
    assert d.bass[-1].end_seconds == s.end_seconds
    for e in d.bass:
        assert BASS[e.string]+e.fret == e.midi and 0 <= e.fret <= 5
        assert e.source_id == s.source_id and e.end_seconds > e.start_seconds
    assert d.bass[0].end_seconds == d.bass[1].start_seconds
    assert d.bass[1].end_seconds == d.bass[2].start_seconds


def test_bass_roots_no_gap_fill():
    d = build_adaptive_draft((span(), span(11.0,12.0,4)), timeline_id="aligned",
                             instrument="bass")
    assert [(e.start_seconds,e.end_seconds,e.midi%12) for e in d.bass] == [
        (7.13,9.13,0),(11.0,12.0,4)
    ]


def test_invalid_or_unsupported_inputs_do_not_emit_partial_arrangements():
    for instrument in ("guitar", "bass"):
        d = build_adaptive_draft((span(),span(8.0,10.0)), timeline_id="aligned",
                                 instrument=instrument)
        assert d.blocker == "INVALID_HARMONY_CLOCK"
        assert not d.guitar and not d.bass
    d = build_adaptive_draft((span(),span(12.0,13.0,6)), timeline_id="aligned",
                             instrument="guitar", capo=0)
    assert d.blocker == "NO_SHARED_OPEN_CHORD_CAPO" and not d.guitar
    with pytest.raises(ValidationError):
        span(quality="unknown")
    with pytest.raises(ValidationError):
        span(start=float("nan"))


def test_auto_capo_selects_one_position_without_transposing():
    spans = (span(root=6, quality="minor"), span(10.0, 12.0, 2))
    d = build_adaptive_draft(spans, timeline_id="aligned", instrument="guitar")
    assert d.blocker is None
    assert {e.voicing.capo for e in d.guitar} == {2}


def test_bass_failure_is_atomic_and_missing_timeline_blocks():
    d = build_adaptive_draft((span(), span(10.0, 12.0, 1)),
                             timeline_id="aligned", instrument="bass",
                             bass_mode="root_fifth_octave")
    assert d.blocker == "NO_FIRST_POSITION_BASS_PATTERN" and not d.bass
    d = build_adaptive_draft((span(),), timeline_id="", instrument="guitar")
    assert d.blocker == "MISSING_TIMELINE_ID" and not d.guitar

def test_inversion_requires_chord_tone_and_does_not_invent_pattern():
    with pytest.raises(ValidationError):
        HarmonySpan(start_seconds=1.0,end_seconds=2.0,root_pc=0,quality="major",
                    source_id="test",bass_pc=1)
    s = HarmonySpan(start_seconds=1.0,end_seconds=2.0,root_pc=0,quality="major",
                    source_id="test",bass_pc=4)
    d = build_adaptive_draft((s,),timeline_id="aligned",instrument="bass",
                             bass_mode="root_fifth_octave")
    assert d.blocker == "INVERSION_PATTERN_UNSUPPORTED" and not d.bass
