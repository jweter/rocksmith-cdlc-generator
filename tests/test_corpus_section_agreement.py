from rocksmith_cdlc_generator.corpus_section_agreement import section_agreement


def test_identical_sections_agree_fully() -> None:
    sections = [["Intro", 0.0], ["Verse", 10.0], ["Chorus", 20.0]]
    assert section_agreement(sections, [list(s) for s in sections], 0.5) == 1.0


def test_names_match_ignoring_case() -> None:
    assert section_agreement([["Intro", 0.0]], [["intro", 0.25]], 0.5) == 1.0


def test_start_exactly_at_the_tolerance_edge_matches() -> None:
    assert section_agreement([["Verse", 10.0]], [["Verse", 10.5]], 0.5) == 1.0
    assert section_agreement([["Verse", 10.0]], [["Verse", 9.5]], 0.5) == 1.0


def test_start_beyond_the_tolerance_does_not_match() -> None:
    assert section_agreement([["Verse", 10.0]], [["Verse", 10.75]], 0.5) == 0.0


def test_different_names_never_match() -> None:
    assert section_agreement([["Verse", 10.0]], [["Chorus", 10.0]], 0.5) == 0.0


def test_partial_agreement_is_a_fraction_of_the_reference() -> None:
    reference = [["Intro", 0.0], ["Verse", 10.0], ["Chorus", 20.0], ["Outro", 30.0]]
    generated = [["Intro", 0.0], ["Verse", 10.25], ["Chorus", 25.0]]
    assert section_agreement(reference, generated, 0.5) == 0.5


def test_matching_is_one_to_one() -> None:
    # One generated Verse cannot satisfy two reference Verses.
    reference = [["Verse", 10.0], ["Verse", 10.25]]
    assert section_agreement(reference, [["Verse", 10.0]], 0.5) == 0.5


def test_repeated_names_pair_in_start_order() -> None:
    reference = [["Verse", 40.0], ["Verse", 10.0]]
    generated = [["Verse", 10.25], ["Verse", 40.25]]
    assert section_agreement(reference, generated, 0.5) == 1.0


def test_a_far_earlier_generated_section_is_skipped() -> None:
    assert section_agreement([["Verse", 10.0]], [["Verse", 5.0], ["Verse", 10.25]], 0.5) == 1.0


def test_no_reference_sections_is_zero() -> None:
    assert section_agreement([], [["Verse", 10.0]], 0.5) == 0.0
    assert section_agreement([], [], 0.5) == 0.0


def test_no_generated_sections_is_zero() -> None:
    assert section_agreement([["Verse", 10.0]], [], 0.5) == 0.0


def test_negative_tolerance_is_treated_as_zero() -> None:
    assert section_agreement([["Verse", 10.0]], [["Verse", 10.0]], -1.0) == 1.0
    assert section_agreement([["Verse", 10.0]], [["Verse", 10.25]], -1.0) == 0.0


def test_inputs_are_not_modified() -> None:
    reference = [["Verse", 40.0], ["Verse", 10.0]]
    generated = [["Verse", 10.25], ["Verse", 40.25]]
    section_agreement(reference, generated, 0.5)
    assert reference == [["Verse", 40.0], ["Verse", 10.0]]
    assert generated == [["Verse", 10.25], ["Verse", 40.25]]
