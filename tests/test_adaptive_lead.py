from rocksmith_cdlc_generator.adaptive_lead import remap_lead_melody,chord_tone_exercise
from rocksmith_cdlc_generator.score_source import ArrangementRole
from rocksmith_cdlc_generator.adaptive_guitar import GUITAR
from tests.test_adaptive_harmony import arrangement,note
from tests.test_adaptive_guitar import span


def test_exact_melody_repositions_without_octave_substitution():
    a=arrangement([note(0,64,start=1,duration=0.5),note(1,67,start=2,duration=0.5)],
                  [],role=ArrangementRole.lead)
    d=remap_lead_melody(a,low_fret=5,max_fret=12)
    assert d.blocker is None and d.learning_mode=="exact_melody"
    assert [(e.midi,e.start_seconds,e.end_seconds) for e in d.guitar_notes]==[(64,1,1.5),(67,2,2.5)]
    assert all(5<=e.fret<=12 and GUITAR[e.string]+e.fret==e.midi for e in d.guitar_notes)
    assert remap_lead_melody(a,low_fret=0,max_fret=0).blocker


def test_articulation_and_polyphony_fail_atomically():
    a=arrangement([note(0,64,techniques=["bend"])],[],role=ArrangementRole.lead)
    assert remap_lead_melody(a).blocker=="UNQUALIFIED_LEAD_NOTE"
    a=arrangement([note(0,64),note(1,67)],[],role=ArrangementRole.lead)
    assert remap_lead_melody(a).blocker=="POLYPHONIC_LEAD_UNSUPPORTED"


def test_exercise_is_labelled_and_contains_only_chord_tones():
    d=chord_tone_exercise((span(0,bass=4),span(7,start=3,end=4)),timeline_id="t")
    assert d.blocker is None and d.learning_mode=="chord_tone_exercise"
    assert [e.midi%12 for e in d.guitar_notes]==[4,7,0,7,11,2]
    assert d.guitar_notes[2].end_seconds==2 and d.guitar_notes[3].start_seconds==3

def test_adjacent_lead_roundoff_is_not_polyphony():
    a=arrangement([note(0,64,start=0.1,duration=0.2),note(1,67,start=0.3,duration=0.2)],
                  [],role=ArrangementRole.lead)
    d=remap_lead_melody(a)
    assert d.blocker is None
    assert d.guitar_notes[0].end_seconds==0.1+0.2
    assert d.guitar_notes[1].start_seconds==0.3
    a=arrangement([note(0,64,start=0.1,duration=0.21),note(1,67,start=0.3,duration=0.2)],
                  [],role=ArrangementRole.lead)
    assert remap_lead_melody(a).blocker=="POLYPHONIC_LEAD_UNSUPPORTED"
