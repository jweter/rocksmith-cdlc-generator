import pytest

from rocksmith_cdlc_generator.adaptive_arrangement import (
    _INTERVALS,
    HarmonySpan,
    build_adaptive_draft,
)
from rocksmith_cdlc_generator.adaptive_bass_sequence import build_bass_sequence_draft
from rocksmith_cdlc_generator.fretboard import DROP_D, E_STANDARD

C, D, E, F, G, A = 0, 2, 4, 5, 7, 9


def span(i, root, quality="major", length=1.0):
    return HarmonySpan(start_seconds=float(i), end_seconds=float(i) + length,
                       root_pc=root, quality=quality, source_id=f"s{i}")


def progression(*chords):
    return tuple(span(i, r, q) for i, (r, q) in enumerate(chords))


def by_span(draft):
    groups = {}
    for event in draft.bass:
        groups.setdefault(event.source_id, []).append(event)
    return groups


def test_notes_are_chord_tones_on_real_positions_with_exact_boundaries():
    spans = progression((C, "major"), (G, "major"), (A, "minor"), (F, "major"))
    draft = build_bass_sequence_draft(spans, timeline_id="t")
    assert draft.blocker is None and draft.review_required is True
    groups = by_span(draft)
    for source in spans:
        events = groups[source.source_id]
        assert len(events) == 3
        assert events[0].start_seconds == source.start_seconds
        assert events[-1].end_seconds == source.end_seconds
        assert all(a.end_seconds == b.start_seconds for a, b in zip(events, events[1:]))
        allowed = {(source.root_pc + i) % 12 for i in _INTERVALS[source.quality]}
        assert [e.midi - events[0].midi for e in events] == [0, 7, 12]
        for e in events:
            assert e.midi % 12 in allowed
            assert E_STANDARD.open_midi[e.string] + e.fret == e.midi
            assert 0 <= e.fret <= 12


def test_arpeggio_uses_the_chords_own_third_and_never_invents_one():
    minor = build_bass_sequence_draft(progression((A, "minor")), timeline_id="t", pattern="arpeggio")
    major = build_bass_sequence_draft(progression((A, "major")), timeline_id="t", pattern="arpeggio")
    sus2 = build_bass_sequence_draft(progression((A, "sus2")), timeline_id="t", pattern="arpeggio")
    offsets = lambda d: [e.midi - d.bass[0].midi for e in d.bass]  # noqa: E731
    assert offsets(minor) == [0, 3, 7, 12]
    assert offsets(major) == [0, 4, 7, 12]
    assert offsets(sus2) == [0, 2, 7, 12]
    power = build_bass_sequence_draft(progression((A, "power")), timeline_id="t", pattern="arpeggio")
    assert power.blocker == "NO_THIRD_FOR_CHORD_QUALITY" and not power.bass
    assert build_bass_sequence_draft(progression((A, "power")), timeline_id="t").blocker is None


def test_other_tunings_use_their_own_open_strings():
    drop_d = build_bass_sequence_draft(progression((D, "major")), timeline_id="t",
                                       pattern="roots", tuning=DROP_D)
    assert (drop_d.bass[0].midi, drop_d.bass[0].string, drop_d.bass[0].fret) == (26, 0, 0)
    standard = build_bass_sequence_draft(progression((D, "major")), timeline_id="t", pattern="roots")
    assert standard.bass[0].midi == 38  # no D below the open D string at E standard's low E
    for event in drop_d.bass:
        assert DROP_D.open_midi[event.string] + event.fret == event.midi


def test_slash_bass_inversion_is_preserved_or_blocked():
    spans = progression((C, "major"))
    ok = build_bass_sequence_draft(spans, timeline_id="t", pattern="roots", inversions={"s0": E})
    assert ok.blocker is None and ok.bass[0].midi % 12 == E
    assert build_bass_sequence_draft(spans, timeline_id="t", pattern="roots",
                                     inversions={"s0": D}).blocker == "INVERSION_NOT_CHORD_TONE"
    assert build_bass_sequence_draft(spans, timeline_id="t", pattern="roots",
                                     inversions={"nope": E}).blocker == "INVALID_INVERSION"
    assert build_bass_sequence_draft(spans, timeline_id="t", pattern="roots",
                                     inversions={"s0": 12}).blocker == "INVALID_INVERSION"
    assert build_bass_sequence_draft(spans, timeline_id="t", pattern="arpeggio",
                                     inversions={"s0": E}).blocker == "INVERSION_PATTERN_UNSUPPORTED"


def test_hand_travel_is_not_worse_than_the_first_position_builder():
    def travel(draft):
        spots = [(e.string, e.fret) for e in draft.bass]
        return sum(abs(a[0] - b[0]) + (abs(a[1] - b[1]) if a[1] and b[1] else 0)
                   for a, b in zip(spots, spots[1:]))

    for chords in (
        ((E, "minor"), (A, "minor"), (D, "major"), (G, "major")),
        ((C, "major"), (A, "minor"), (F, "major"), (G, "major")),
        ((9, "major"), (6, "minor"), (2, "major"), (4, "major")),
    ):
        spans = progression(*chords)
        mine = build_bass_sequence_draft(spans, timeline_id="t", pattern="roots")
        naive = build_adaptive_draft(spans, timeline_id="t", instrument="bass")
        assert mine.blocker is None and naive.blocker is None
        assert travel(mine) <= travel(naive)


def test_output_is_deterministic():
    spans = progression((E, "minor"), (A, "minor"), (D, "major"), (G, "major"))
    assert (build_bass_sequence_draft(spans, timeline_id="t", pattern="arpeggio")
            == build_bass_sequence_draft(spans, timeline_id="t", pattern="arpeggio"))


def test_unreachable_range_blocks_without_partial_output():
    no_c = build_bass_sequence_draft(progression((C, "major")), timeline_id="t",
                                     pattern="roots", max_fret=0)
    assert no_c.blocker == "NO_PLAYABLE_BASS_RANGE" and not no_c.bass
    open_a = build_bass_sequence_draft(progression((A, "major")), timeline_id="t",
                                       pattern="roots", max_fret=0)
    assert open_a.blocker is None and open_a.bass[0].fret == 0


def test_invalid_inputs_fail_closed():
    ok = progression((A, "minor"))
    assert build_bass_sequence_draft((), timeline_id="t").blocker == "INVALID_HARMONY_SPANS"
    assert build_bass_sequence_draft(ok, timeline_id="").blocker == "MISSING_TIMELINE_ID"
    assert build_bass_sequence_draft(ok, timeline_id="t", pattern="walking").blocker == "UNSUPPORTED_MODE"
    assert build_bass_sequence_draft(ok, timeline_id="t", tuning="E Standard").blocker == (
        "UNSUPPORTED_TUNING")
    assert build_bass_sequence_draft(ok, timeline_id="t", max_fret=25).blocker == "INVALID_MAX_FRET"
    assert build_bass_sequence_draft(ok, timeline_id="t", max_fret=True).blocker == "INVALID_MAX_FRET"
    assert build_bass_sequence_draft(ok, timeline_id="t", inversions=[("s0", 9)]).blocker == (
        "INVALID_INVERSION")


@pytest.mark.parametrize("quality", sorted(_INTERVALS))
def test_every_supported_quality_yields_only_its_own_pitch_classes(quality):
    draft = build_bass_sequence_draft(progression((G, quality)), timeline_id="t",
                                      pattern="root_fifth_octave")
    assert draft.blocker is None
    allowed = {(G + i) % 12 for i in _INTERVALS[quality]}
    assert {e.midi % 12 for e in draft.bass} <= allowed
