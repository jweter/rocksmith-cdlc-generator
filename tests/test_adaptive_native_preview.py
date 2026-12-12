import pytest
from rocksmith_cdlc_generator import adaptive_native_preview as m
from rocksmith_cdlc_generator.adaptive_guitar import voicing_pitches
from tests.test_adaptive_library_charts import parse,xml

@pytest.mark.parametrize("mode",["Cowboy chords","CAGED rhythm","Bass roots","Bass chord tones","Cowboy beat strum","Bass beat roots","Fingerstyle","Walking bass"])
def test_library_preview_preserves_native_attack(tmp_path,mode):
    chart=parse(tmp_path,xml())
    before=chart.model_dump_json()
    p=m.library_preview(chart,mode=mode)
    d=p.draft
    assert d.blocker is None and d.review_required and p.source_kind=="native_library"
    events=d.guitar or d.bass or d.guitar_notes
    assert events[0].start_seconds==1.0 and events[-1].end_seconds==1.5
    assert any("1 original single-note attacks omitted" in n for n in p.notices)
    assert chart.model_dump_json()==before

def test_capo_sounding_pitch_preserved(tmp_path):
    chart=parse(tmp_path,xml(2))
    p=m.library_preview(chart,mode="Cowboy chords")
    assert not p.draft.blocker
    assert {n%12 for n in voicing_pitches(p.draft.guitar[0].voicing)}=={2,6,9}

def test_zero_sustain(tmp_path):
    chart=parse(tmp_path,xml())
    chord=chart.chords[0].model_copy(update=dict(sustain=0.0))
    chart=chart.model_copy(update=dict(chords=(chord,)))
    p=m.library_preview(chart,mode="Cowboy chords")
    assert not p.draft.blocker
    assert p.draft.guitar[0].end_seconds==1.25
    assert any("generated short practice" in n for n in p.notices)

def test_no_harmony(tmp_path):
    chart=parse(tmp_path,xml())
    chord=chart.chords[0].model_copy(update=dict(members=chart.chords[0].members[:2]))
    chart=chart.model_copy(update=dict(chords=(chord,)))
    p=m.library_preview(chart,mode="Bass roots")
    assert p.draft.blocker=="NO_SUPPORTED_LIBRARY_HARMONY"
    assert not p.draft.bass

@pytest.mark.parametrize("role,mode,tuning,midi",[
    ("lead","Exact lead melody",(40,45,50,55,59,64),64),
    ("bass","Exact bass line",(26,33,38,43),38),
])
def test_native_exact_single_note_chart(tmp_path,role,mode,tuning,midi):
    from rocksmith_cdlc_generator.adaptive_library_charts import LibraryNote
    chart=parse(tmp_path,xml()).model_copy(update=dict(role=role,tuning_midi=tuning,
        chords=(),notes=(LibraryNote(time=0.75,sustain=0.125,string=2,
                                     fret=midi-tuning[2],midi=midi),
                         LibraryNote(time=1.0,sustain=0,string=2,
                                     fret=midi+1-tuning[2],midi=midi+1))))
    # Guitar's selected source string must not exceed the model fret limit.
    p=m.library_preview(chart,mode=mode,max_fret=12)
    assert not p.draft.blocker
    events=p.draft.bass or p.draft.guitar_notes
    assert [(e.start_seconds,e.end_seconds,e.midi) for e in events]==[
        (0.75,0.875,midi),(1.0,1.25,midi+1)]
    if role=="bass":
        assert p.draft.bass_tuning_midi==tuning
    assert any("generated short practice" in notice for notice in p.notices)


def test_roundoff_at_halfbeat_does_not_create_micro_phrase(tmp_path):
    chart=parse(tmp_path,xml())
    chord=chart.chords[0].model_copy(update={
        "time":0.3,"sustain":None,
        "members":tuple(n.model_copy(update={"time":0.3}) for n in chart.chords[0].members)})
    chart=chart.model_copy(update={"chords":(chord,),"beat_times":(0.1,0.5,0.9,1.3)})
    p=m.library_preview(chart,mode="Bass chord tones")
    assert not p.draft.blocker
    assert p.draft.bass[0].start_seconds==0.3
    assert p.draft.bass[-1].end_seconds==0.5
