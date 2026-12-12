import pytest
from rocksmith_cdlc_generator.adaptive_caged import caged_region_voicings,caged_rhythm_draft
from rocksmith_cdlc_generator.adaptive_guitar import voicing_pitches
from rocksmith_cdlc_generator.adaptive_bass import optimized_bass_draft
from tests.test_adaptive_guitar import span


@pytest.mark.parametrize("quality,target",[("major",{0,4,7}),("minor",{0,3,7})])
def test_region_contains_exact_shape_fragments(quality,target):
    s=span(0,quality)
    options=caged_region_voicings(s,low_fret=5,max_fret=12)
    assert options
    for v in options:
        assert v.shape and {p%12 for p in voicing_pitches(v)}==target
        assert all(f<0 or 5<=f<=12 for f in v.frets)


def test_caged_and_bass_region_preserve_timing():
    spans=(span(0),span(7,start=3,end=4))
    g=caged_rhythm_draft(spans,timeline_id="t",low_fret=0,max_fret=7)
    b=optimized_bass_draft(spans,timeline_id="t",low_fret=0,max_fret=7,mode="roots")
    assert g.blocker is None and b.blocker is None
    assert [(e.start_seconds,e.end_seconds) for e in g.guitar]==[(1,2),(3,4)]
    assert [(e.start_seconds,e.end_seconds) for e in b.bass]==[(1,2),(3,4)]
    assert caged_rhythm_draft(spans,timeline_id="t",low_fret=0,max_fret=0).blocker