"""Section agreement metric for the private-corpus differential comparator."""


def section_agreement(reference: list, generated: list, tolerance: float) -> float:
    """Fraction of reference sections matched one-to-one by a generated section.

    A section is a ``[name, start]`` list. A reference section matches a
    generated section of the same name (ignoring case) whose start lies within
    ``tolerance`` of it, inclusive, and each generated section is used at most
    once. An empty reference gives ``0.0`` and a negative tolerance counts as
    ``0.0``. Sections are lists, so they are never put in a set.
    """
    if not reference:
        return 0.0
    tolerance = max(tolerance, 0.0)
    reference_starts: dict = {}
    generated_starts: dict = {}
    for name, start in reference:
        reference_starts.setdefault(str(name).lower(), []).append(start)
    for name, start in generated:
        generated_starts.setdefault(str(name).lower(), []).append(start)
    matches = 0
    for name, wanted in reference_starts.items():
        wanted.sort()
        found = sorted(generated_starts.get(name, []))
        i = j = 0
        while i < len(wanted) and j < len(found):
            if found[j] < wanted[i] - tolerance:
                j += 1
            elif found[j] > wanted[i] + tolerance:
                i += 1
            else:
                matches += 1
                i += 1
                j += 1
    return matches / len(reference)
