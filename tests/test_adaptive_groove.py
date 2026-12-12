import pytest

from rocksmith_cdlc_generator.adaptive_groove import beat_aware_draft
from rocksmith_cdlc_generator.beats import BeatEvent,TempoMap
from tests.test_adaptive_guitar import span


def grid():
    return TempoMap(engine="synthetic",beats=[
        BeatEvent(time=t,beat=(i%3)+1,measure=i//3+1,bpm=120 if i<3 else 90,
                  confidence=1.0,is_downbeat=i%3==0)
        for i,t in enumerate((0.0,0.5,1.0,1.5,2.2,2.9,3.6,4.3,5.0))
    ])


@pytest.mark.parametrize("instrument",["guitar","bass"])
def test_variable_grid_and_syncopation_preserve_rests(instrument):
    spans=(span(0,start=0.75,end=1.5),span(7,start=2.2,end=3.4))
    d=beat_aware_draft(spans,timeline_id="t",grid=grid(),grid_timeline_id="t",instrument=instrument)
    assert d.blocker is None and len(d.beat_grid_sha256)==64
    events=d.guitar or d.bass
    assert [(e.start_seconds,e.end_seconds) for e in events]==[
        (0.75,1.0),(1.0,1.5),(2.2,2.9),(2.9,3.4)]


def test_subdivided_bass_pattern_preserves_chord_tones():
    d=beat_aware_draft((span(0,start=0.0,end=1.5),),timeline_id="t",grid=grid(),
                       grid_timeline_id="t",instrument="bass",subdivision=2,bass_mode="chord_tones")
    assert d.blocker is None
    assert [e.midi%12 for e in d.bass]==[0,4,7,0,4,7]
    assert d.bass[-1].end_seconds==1.5


def test_invalid_grid_or_insufficient_pattern_blocks_atomically():
    kwargs=dict(timeline_id="t",grid=grid(),grid_timeline_id="t",instrument="bass")
    assert beat_aware_draft((span(start=1.0,end=1.1),),bass_mode="chord_tones",**kwargs).blocker
    assert beat_aware_draft((span(start=4.0,end=6.0),),**kwargs).blocker
    kwargs["grid_timeline_id"]="stale"
    assert beat_aware_draft((span(),),**kwargs).blocker=="GRID_TIMELINE_MISMATCH"