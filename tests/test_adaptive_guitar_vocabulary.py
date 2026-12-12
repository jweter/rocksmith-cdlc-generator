import pytest

from rocksmith_cdlc_generator.adaptive_arrangement import (
    _INTERVALS,
    HarmonySpan,
    build_adaptive_draft,
)
from rocksmith_cdlc_generator.adaptive_guitar_vocabulary import (
    VOCABULARY,
    build_vocabulary_draft,
    shapes_for,
    transition_cost,
)

C, D, E, F, G, A = 0, 2, 4, 5, 7, 9


def span(i, root, quality="major"):
    return HarmonySpan(start_seconds=float(i), end_seconds=float(i) + 1.0,
                       root_pc=root, quality=quality, source_id=f"s{i}")


def progression(*chords):
    return tuple(span(i, r, q) for i, (r, q) in enumerate(chords))


def test_every_shape_sounds_exactly_its_quality_at_every_capo():
    pitches = (40, 45, 50, 55, 59, 64)
    for shape in VOCABULARY:
        assert len(shape.frets) == 6 and max(shape.frets) <= 5
        for capo in range(8):
            sounding = (shape.root_pc + capo) % 12
            heard = {(p + f + capo - sounding) % 12
                     for p, f in zip(pitches, shape.frets) if f >= 0}
            assert heard == _INTERVALS[shape.quality], (shape.name, capo)
            assert shape in shapes_for(sounding, shape.quality, capo)


def test_vocabulary_is_unique_and_covers_extended_qualities():
    keys = [(s.root_pc, s.quality, s.frets) for s in VOCABULARY]
    assert len(keys) == len(set(keys))
    assert {s.quality for s in VOCABULARY} >= {
        "major", "minor", "power", "dom7", "maj7", "min7", "sus2", "sus4"}
    assert {s.kind for s in VOCABULARY} == {"open", "partial"}


def test_open_only_excludes_partial_shapes():
    assert shapes_for(F, "major", 0, allow_partial=True)
    assert not shapes_for(F, "major", 0, allow_partial=False)


def test_extended_progression_keeps_sounding_key_and_is_deterministic():
    spans = progression((A, "min7"), (D, "dom7"), (G, "maj7"), (C, "maj7"))
    one = build_vocabulary_draft(spans, timeline_id="t")
    two = build_vocabulary_draft(spans, timeline_id="t")
    assert one == two and one.blocker is None and one.review_required is True
    assert len(one.guitar) == 4
    capos = {e.voicing.capo for e in one.guitar}
    assert len(capos) == 1  # one global capo
    for event, source in zip(one.guitar, spans):
        assert (event.start_seconds, event.end_seconds, event.source_id) == (
            source.start_seconds, source.end_seconds, source.source_id)
    names = [e.voicing.shape for e in one.guitar]
    assert names == ["Am7", "D7", "Gmaj7", "Cmaj7"]


def test_open_only_progression_chooses_the_capo_that_makes_every_chord_open():
    spans = progression((C, "major"), (G, "major"), (A, "minor"), (F, "major"))
    partial = build_vocabulary_draft(spans, timeline_id="t")
    open_only = build_vocabulary_draft(spans, timeline_id="t", allow_partial=False)
    assert partial.blocker is None
    assert open_only.blocker is None
    assert {e.voicing.capo for e in open_only.guitar} == {5}
    assert [e.voicing.shape for e in open_only.guitar] == ["G", "D", "Em", "C"]


def test_explicit_capo_is_respected_or_blocks():
    spans = progression((A, "major"), (E, "major"))
    forced = build_vocabulary_draft(spans, timeline_id="t", capo=0)
    assert {e.voicing.capo for e in forced.guitar} == {0}
    shifted = build_vocabulary_draft(spans, timeline_id="t", capo=2)
    assert {e.voicing.shape for e in shifted.guitar} == {"G", "D"}  # same sounding A and E
    assert build_vocabulary_draft(spans, timeline_id="t", capo=1).blocker == (
        "NO_SHARED_OPEN_CHORD_CAPO")
    assert build_vocabulary_draft(spans, timeline_id="t", capo=8).blocker == "INVALID_CAPO"
    assert build_vocabulary_draft(spans, timeline_id="t", capo=True).blocker == "INVALID_CAPO"


def test_difficult_progression_is_blocked_not_simplified():
    spans = progression((E, "major"), (F, "major"))
    assert build_vocabulary_draft(spans, timeline_id="t", capo=0).blocker is None
    hard = build_vocabulary_draft(spans, timeline_id="t", capo=0, max_transition_cost=0)
    assert hard.blocker == "DIFFICULT_PROGRESSION" and not hard.guitar
    same = progression((E, "major"), (E, "major"))
    assert build_vocabulary_draft(same, timeline_id="t", capo=0, max_transition_cost=0).blocker is None


def test_no_shared_capo_is_a_distinct_blocker():
    spans = progression((C, "major"), (1, "major"))
    assert build_vocabulary_draft(spans, timeline_id="t").blocker == "NO_SHARED_OPEN_CHORD_CAPO"


def test_transition_cost_is_symmetric_and_zero_for_the_same_shape():
    shapes = [s for s in VOCABULARY if s.kind == "open"]
    for a in shapes:
        assert transition_cost(a, a) == 0
        for b in shapes:
            assert transition_cost(a, b) == transition_cost(b, a)


def test_invalid_inputs_fail_closed():
    ok = progression((A, "minor"))
    assert build_vocabulary_draft((), timeline_id="t").blocker == "INVALID_HARMONY_SPANS"
    assert build_vocabulary_draft(ok, timeline_id=" ").blocker == "MISSING_TIMELINE_ID"
    assert build_vocabulary_draft(list(ok), timeline_id="t").blocker == "INVALID_HARMONY_SPANS"
    overlap = (span(0, A, "minor"), HarmonySpan(start_seconds=0.5, end_seconds=2.0, root_pc=E,
                                                 quality="minor", source_id="x"))
    assert build_vocabulary_draft(overlap, timeline_id="t").blocker == "INVALID_HARMONY_CLOCK"
    assert build_vocabulary_draft(ok, timeline_id="t", max_transition_cost=-1).blocker == (
        "INVALID_TRANSITION_LIMIT")
    assert build_vocabulary_draft(ok, timeline_id="t", allow_partial="yes").blocker == (
        "UNSUPPORTED_MODE")
    with pytest.raises(ValueError):
        span(0, A, "diminished")


def test_ar01_builder_is_unchanged_for_extended_qualities():
    spans = progression((E, "dom7"))
    assert build_adaptive_draft(spans, timeline_id="t", instrument="guitar").blocker == (
        "NO_SHARED_OPEN_CHORD_CAPO")
    bass = build_adaptive_draft(spans, timeline_id="t", instrument="bass")
    assert bass.blocker is None and bass.bass


def test_a_capo_is_not_used_for_a_marginal_saving():
    spans = progression((A, "min7"), (D, "dom7"), (G, "maj7"), (C, "maj7"))
    cheaper_with_capo = build_vocabulary_draft(spans, timeline_id="t", capo=5)
    open_position = build_vocabulary_draft(spans, timeline_id="t", capo=0)
    assert cheaper_with_capo.blocker is None and open_position.blocker is None
    assert {e.voicing.capo for e in build_vocabulary_draft(spans, timeline_id="t").guitar} == {0}


def test_generated_partials_share_solver_and_preserve_inversion():
    from rocksmith_cdlc_generator.adaptive_guitar import optimized_guitar_draft,voicing_pitches
    s=HarmonySpan(start_seconds=1.0,end_seconds=2.0,root_pc=C,quality="major",
                  source_id="slash",bass_pc=E)
    a=build_vocabulary_draft((s,),timeline_id="t",generated_partials=True)
    b=optimized_guitar_draft((s,),timeline_id="t")
    assert a==b and a.blocker is None
    pitches=voicing_pitches(a.guitar[0].voicing)
    assert min(pitches)%12==E and {p%12 for p in pitches}=={C,E,G}
    assert build_vocabulary_draft((s,),timeline_id="t",generated_partials=False).blocker
