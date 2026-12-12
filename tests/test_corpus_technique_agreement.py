from rocksmith_cdlc_generator.corpus_technique_agreement import technique_agreement


def test_identical_techniques_agree_fully() -> None:
    notes = [["bend"], ["slide", "palm_mute"], []]
    assert technique_agreement(notes, [list(n) for n in notes]) == 1.0


def test_order_within_a_note_is_ignored() -> None:
    assert technique_agreement([["bend", "vibrato"]], [["vibrato", "bend"]]) == 1.0


def test_case_is_ignored() -> None:
    assert technique_agreement([["Bend", "SLIDE"]], [["bend", "slide"]]) == 1.0


def test_a_missing_or_extra_technique_disagrees() -> None:
    assert technique_agreement([["bend", "slide"]], [["bend"]]) == 0.0
    assert technique_agreement([["bend"]], [["bend", "slide"]]) == 0.0


def test_partial_agreement_is_a_fraction_of_notes() -> None:
    reference = [["bend"], ["slide"], [], ["hammer_on"]]
    generated = [["bend"], ["pull_off"], [], ["hammer_on"]]
    assert technique_agreement(reference, generated) == 0.75


def test_notes_with_no_techniques_agree_with_each_other() -> None:
    assert technique_agreement([[], []], [[], []]) == 1.0
    assert technique_agreement([[]], [["bend"]]) == 0.0


def test_different_lengths_give_zero() -> None:
    assert technique_agreement([["bend"], ["slide"]], [["bend"]]) == 0.0
    assert technique_agreement([["bend"]], [["bend"], ["slide"]]) == 0.0


def test_empty_reference_gives_zero() -> None:
    assert technique_agreement([], []) == 0.0
    assert technique_agreement([], [["bend"]]) == 0.0


def test_notes_are_compared_position_for_position() -> None:
    assert technique_agreement([["bend"], ["slide"]], [["slide"], ["bend"]]) == 0.0


def test_inputs_are_not_modified() -> None:
    reference = [["Bend", "slide"]]
    generated = [["slide", "BEND"]]
    technique_agreement(reference, generated)
    assert reference == [["Bend", "slide"]] and generated == [["slide", "BEND"]]
