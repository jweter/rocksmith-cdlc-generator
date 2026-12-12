import pytest

from rocksmith_cdlc_generator.adaptive_arrangement import HarmonySpan
from rocksmith_cdlc_generator.adaptive_guitar import (
    easy_voicings, optimized_guitar_draft, voicing_pitches, INTERVALS,
)


def span(root=0,quality="major",start=1.0,end=2.0,bass=None):
    return HarmonySpan(root_pc=root,quality=quality,start_seconds=start,
                       end_seconds=end,source_id="fixture",bass_pc=bass)


@pytest.mark.parametrize("quality",list(INTERVALS))
def test_exact_voicings(quality):
    root = 9 if quality in ("dom7","min7","sus2","sus4") else 0
    s = span(root,quality)
    options = easy_voicings(s,0)
    assert options
    for v in options:
        p = voicing_pitches(v)
        assert {x%12 for x in p} == {(root+i)%12 for i in INTERVALS[quality]}
        assert min(p)%12 == root
        assert sum(f>0 for f in v.frets)<=4 and max(v.frets)<=4


def test_f_major_partial_without_capo():
    d = optimized_guitar_draft((span(5),),timeline_id="t",capo=0)
    assert d.blocker is None
    assert {p%12 for p in voicing_pitches(d.guitar[0].voicing)} == {5,9,0}


def test_whole_progression_deterministic_and_preserves_rests():
    spans=(span(0,bass=4),span(5,"dom7",start=4,end=5),span(7,start=5,end=6))
    a=optimized_guitar_draft(spans,timeline_id="t")
    b=optimized_guitar_draft(spans,timeline_id="t")
    assert a==b and a.blocker is None and a.review_required
    assert len({e.voicing.capo for e in a.guitar})==1
    for s,e in zip(spans,a.guitar):
        p=voicing_pitches(e.voicing)
        assert min(p)%12==s.lowest_pc
        assert {x%12 for x in p}=={(s.root_pc+i)%12 for i in INTERVALS[s.quality]}
        assert (e.start_seconds,e.end_seconds)==(s.start_seconds,s.end_seconds)


def test_invalid_clock_and_capo_block():
    assert optimized_guitar_draft((span(),span()),timeline_id="t").blocker
    assert optimized_guitar_draft((span(),),timeline_id="t",capo=8).blocker