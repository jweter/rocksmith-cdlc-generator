"""Technique agreement metric for the private-corpus differential comparator."""


def technique_agreement(reference: list, generated: list) -> float:
    """Fraction of notes whose technique-name sets are equal, ignoring order and case.

    Both arguments hold one entry per note, each entry a list of technique
    names. The caller has already aligned them note for note, so no alignment
    is done here. Lists of different length, or an empty reference, give ``0.0``.
    """
    if not reference or len(reference) != len(generated):
        return 0.0
    equal = sum(
        1
        for wanted, found in zip(reference, generated)
        if {str(name).lower() for name in wanted} == {str(name).lower() for name in found}
    )
    return equal / len(reference)
