import pytest
from rocksmith_cdlc_generator.adaptive_bass import optimized_bass_draft
from rocksmith_cdlc_generator.fretboard import E_STANDARD,DROP_D,EB_STANDARD,D_STANDARD
from tests.test_adaptive_guitar import span


@pytest.mark.parametrize("tuning",[E_STANDARD,DROP_D,EB_STANDARD,D_STANDARD])
def test_chord_tone_inversion_and_tuning(tuning):
    s=span(0,"major7",bass=4)
    d=optimized_bass_draft((s,),timeline_id="t",tuning=tuning,max_fret=12)
    assert d.blocker is None and d.bass_tuning_midi==tuning.open_midi
    assert [e.midi%12 for e in d.bass]==[4,7,11,0]
    assert all(tuning.open_midi[e.string]+e.fret==e.midi for e in d.bass)
    assert d.bass[0].start_seconds==s.start_seconds and d.bass[-1].end_seconds==s.end_seconds


@pytest.mark.parametrize("root",range(12))
def test_all_roots_have_exact_octave_phrase_in_wider_region(root):
    d=optimized_bass_draft((span(root),),timeline_id="t",mode="root_fifth_octave",max_fret=12)
    assert d.blocker is None
    assert [e.midi-d.bass[0].midi for e in d.bass]==[0,7,12]
    assert d.bass[0].midi%12==root


def test_rests_determinism_and_atomic_failure():
    spans=(span(0),span(7,start=4,end=5))
    d=optimized_bass_draft(spans,timeline_id="t",mode="roots")
    assert d==optimized_bass_draft(spans,timeline_id="t",mode="roots")
    assert [(e.start_seconds,e.end_seconds) for e in d.bass]==[(1,2),(4,5)]
    assert optimized_bass_draft(spans,timeline_id="t",low_fret=0,max_fret=0).blocker
    assert optimized_bass_draft((span(0,bass=4),),timeline_id="t",mode="root_fifth_octave").blocker