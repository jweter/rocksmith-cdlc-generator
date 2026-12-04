from __future__ import annotations

from pathlib import Path

from rocksmith_cdlc_generator.eof_realized_measure_numbering import (
    EOF_UPSTREAM_COMMIT,
    EOF_UPSTREAM_PATH,
    EOF_UPSTREAM_REPOSITORY,
    analyze_guitarpro_realized_measure_numbering,
    compute_realized_measure_numbering,
)
from rocksmith_cdlc_generator.eof_repeat_unfolding import EOFRepeatUnfoldingReport

_SCORE = Path(__file__).parent / "fixtures" / "eof" / "synthetic.gp5"


def _report(
    *,
    measure_count: int,
    eof_measure_sequence: list[int],
    has_repeat_or_alt_ending_markers: bool = True,
    has_navigation_symbols: bool = False,
    generator_measure_sequence: list[int] | None = None,
) -> EOFRepeatUnfoldingReport:
    """Build a minimal ``EOFRepeatUnfoldingReport`` to drive the pure numbering function.

    ``compute_realized_measure_numbering`` only reads the fields constructed here; the rest
    of ``EOFRepeatUnfoldingReport``'s own behavior is exercised by
    ``tests/test_eof_repeat_unfolding.py``, not re-tested here.
    """

    generator_sequence = generator_measure_sequence or list(range(measure_count))
    return EOFRepeatUnfoldingReport(
        source_sha256="a" * 64,
        track_index=0,
        measure_count=measure_count,
        has_repeat_or_alt_ending_markers=has_repeat_or_alt_ending_markers,
        has_navigation_symbols=has_navigation_symbols,
        generator_measure_sequence=generator_sequence,
        eof_measure_sequence=eof_measure_sequence,
        sequence_matches=generator_sequence == eof_measure_sequence,
        reason="test fixture",
    )


def test_no_repeat_markers_written_and_realized_bar_numbers_are_identical():
    report = compute_realized_measure_numbering(
        _report(
            measure_count=3,
            eof_measure_sequence=[0, 1, 2],
            has_repeat_or_alt_ending_markers=False,
        )
    )

    assert report.written_measure_count == 3
    assert report.realized_measure_count == 3
    assert [
        (m.written_bar_number, m.realized_bar_number, m.occurrence)
        for m in report.mappings
    ] == [
        (1, 1, 1),
        (2, 2, 1),
        (3, 3, 1),
    ]
    assert "identical" in report.reason
    assert report.source_sha256 == "a" * 64
    assert report.track_index == 0


def test_simple_repeat_gives_each_written_bar_a_second_realized_occurrence():
    # Written bars 1-3 (0-based 0-2) play twice: realized bars 1-6.
    report = compute_realized_measure_numbering(
        _report(measure_count=3, eof_measure_sequence=[0, 1, 2, 0, 1, 2])
    )

    assert report.written_measure_count == 3
    assert report.realized_measure_count == 6
    mapping_tuples = [
        (m.written_bar_number, m.realized_bar_number, m.occurrence)
        for m in report.mappings
    ]
    assert mapping_tuples == [
        (1, 1, 1),
        (2, 2, 1),
        (3, 3, 1),
        (1, 4, 2),
        (2, 5, 2),
        (3, 6, 2),
    ]
    assert "diverge" in report.reason


def test_resolve_written_bar_finds_the_requested_occurrence():
    report = compute_realized_measure_numbering(
        _report(measure_count=3, eof_measure_sequence=[0, 1, 2, 0, 1, 2])
    )

    first_pass = report.resolve_written_bar(1, occurrence=1)
    second_pass = report.resolve_written_bar(1, occurrence=2)

    assert first_pass is not None and first_pass.realized_bar_number == 1
    assert second_pass is not None and second_pass.realized_bar_number == 4
    assert report.resolve_written_bar(1, occurrence=3) is None


def test_resolve_realized_bar_finds_the_written_bar_and_occurrence():
    report = compute_realized_measure_numbering(
        _report(measure_count=3, eof_measure_sequence=[0, 1, 2, 0, 1, 2])
    )

    mapping = report.resolve_realized_bar(5)

    assert mapping is not None
    assert mapping.written_bar_number == 2
    assert mapping.occurrence == 2
    assert report.resolve_realized_bar(999) is None


def test_report_records_upstream_provenance():
    report = compute_realized_measure_numbering(
        _report(
            measure_count=1,
            eof_measure_sequence=[0],
            has_repeat_or_alt_ending_markers=False,
        )
    )

    assert (
        report.upstream_repository
        == EOF_UPSTREAM_REPOSITORY
        == "raynebc/editor-on-fire"
    )
    assert report.upstream_commit == EOF_UPSTREAM_COMMIT
    assert report.upstream_path == EOF_UPSTREAM_PATH == "src/gp_import.c"


def test_analyze_guitarpro_realized_measure_numbering_on_the_synthetic_fixture():
    report = analyze_guitarpro_realized_measure_numbering(_SCORE, instrument="bass")

    assert report.has_repeat_or_alt_ending_markers is False
    assert report.written_measure_count == report.realized_measure_count
    assert [m.written_bar_number for m in report.mappings] == [
        m.realized_bar_number for m in report.mappings
    ]
