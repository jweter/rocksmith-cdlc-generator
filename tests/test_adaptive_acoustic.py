from rocksmith_cdlc_generator.adaptive_acoustic import fingerstyle_draft,walking_bass_draft
from rocksmith_cdlc_generator.adaptive_guitar import GUITAR
from rocksmith_cdlc_generator.fretboard import DROP_D
from tests.test_adaptive_guitar import span
from tests.test_adaptive_groove import grid


def test_fingerstyle_preserves_inversion_key_and_clock():
    s=span(2,start=0.0,end=1.5,bass=6)
    d=fingerstyle_draft((s,),timeline_id="t",grid=grid(),grid_timeline_id="t",capo=2)
    assert d.blocker is None and d.learning_mode=="fingerstyle_pattern"
    assert d.guitar_notes[0].midi%12==6
    assert all(e.midi%12 in {2,6,9} and GUITAR[e.string]+e.fret+d.guitar_capo==e.midi
               for e in d.guitar_notes)
    assert d.guitar_notes[-1].end_seconds==1.5 and len(d.guitar_notes)==6


def test_walking_bass_chord_changes_and_rest():
    spans=(span(0,start=0.0,end=1.5),span(7,start=2.2,end=3.6,bass=11))
    d=walking_bass_draft(spans,timeline_id="t",grid=grid(),grid_timeline_id="t",tuning=DROP_D)
    assert d.blocker is None and d.learning_mode=="walking_chord_tones"
    assert d.bass[0].midi%12==0 and d.bass[3].midi%12==11
    assert d.bass[2].end_seconds==1.5 and d.bass[3].start_seconds==2.2
    assert all(DROP_D.open_midi[e.string]+e.fret==e.midi for e in d.bass)
    assert {e.midi%12 for e in d.bass[:3]}<={0,4,7}
    assert {e.midi%12 for e in d.bass[3:]}<={7,11,2}


def test_stale_grid_blocks_both_modes():
    for fn in (fingerstyle_draft,walking_bass_draft):
        d=fn((span(),),timeline_id="t",grid=grid(),grid_timeline_id="wrong")
        assert d.blocker and not d.bass and not d.guitar_notes