from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .eof_realized_measure_position import realized_measure_positions
from .eof_repeat_unfolding import (
    EOF_UPSTREAM_COMMIT,
    EOF_UPSTREAM_FUNCTION,
    EOF_UPSTREAM_PATH,
    EOF_UPSTREAM_REPOSITORY,
    EOFRepeatUnfoldingReport,
    analyze_guitarpro_repeat_unfolding,
)
from .guitarpro_import import ArrangementKind

EVIDENCE_NOTE = (
    "EOF-derived realized-bar-numbering evidence, built from the already-audited "
    "repeat/alternate-ending/navigation-symbol unfolding sequence (see "
    "eof_repeat_unfolding.py). Advisory and source-bound only: it may reveal that the "
    "generator's written bar numbers diverge from the recording's realized bar numbers "
    "(for example, diagnosing 'audio is at bar 34 while generated material is at bar "
    "36'); it never rewrites canonical chart, timing, or export state."
)


class RealizedBarMapping(BaseModel):
    """One written-bar <-> realized-bar correspondence, both 1-based for human display.

    ``realized_bar_number`` is the bar's position in the EOF-derived playback order after
    repeats/alternate-endings/navigation symbols are unfolded -- the number a listener would
    count while the recording plays. ``written_bar_number`` is the bar's position in the
    authored Guitar Pro score -- the number a reader would count on the printed page.
    ``occurrence`` distinguishes repeated passes over the same written bar (1 for the first
    time it plays, 2 for the second, and so on).
    """

    model_config = ConfigDict(frozen=True)

    realized_bar_number: int = Field(ge=1)
    written_bar_number: int = Field(ge=1)
    occurrence: int = Field(ge=1)


class EOFRealizedMeasureNumberingReport(BaseModel):
    """Advisory written-bar/realized-bar lookup table derived from EOF repeat-unfolding evidence.

    This composes two already-audited pieces of evidence -- ``eof_repeat_unfolding``'s
    EOF-derived playback-measure sequence and ``eof_realized_measure_position``'s
    occurrence-aware indexing of that sequence -- into the specific lookup a human reviewer
    needs when a recording-relative bar number (what they hear or what EOF reports) does not
    match the score's own written bar number. No new upstream EOF behavior is ported here.
    """

    model_config = ConfigDict(frozen=True)

    schema_version: Literal[1] = 1
    upstream_repository: str = EOF_UPSTREAM_REPOSITORY
    upstream_commit: str = EOF_UPSTREAM_COMMIT
    upstream_path: str = EOF_UPSTREAM_PATH
    upstream_function: str = EOF_UPSTREAM_FUNCTION
    source_sha256: str
    track_index: int = Field(ge=0)
    written_measure_count: int = Field(ge=0)
    realized_measure_count: int = Field(ge=0)
    has_repeat_or_alt_ending_markers: bool
    has_navigation_symbols: bool
    mappings: tuple[RealizedBarMapping, ...] = Field(default_factory=tuple)
    reason: str
    evidence_note: str = EVIDENCE_NOTE

    def resolve_written_bar(
        self, written_bar_number: int, occurrence: int = 1
    ) -> RealizedBarMapping | None:
        """Look up which realized (recording-order) bar one written-bar occurrence plays as."""

        for mapping in self.mappings:
            if (
                mapping.written_bar_number == written_bar_number
                and mapping.occurrence == occurrence
            ):
                return mapping
        return None

    def resolve_realized_bar(
        self, realized_bar_number: int
    ) -> RealizedBarMapping | None:
        """Look up which written bar/occurrence one realized (recording-order) bar is."""

        for mapping in self.mappings:
            if mapping.realized_bar_number == realized_bar_number:
                return mapping
        return None

    def write_json(self, path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.model_dump_json(indent=2) + "\n", encoding="utf-8")
        return path


def compute_realized_measure_numbering(
    report: EOFRepeatUnfoldingReport,
) -> EOFRealizedMeasureNumberingReport:
    """Derive a 1-based written-bar/realized-bar lookup table from a repeat-unfolding report.

    Pure function: deterministic, no I/O. ``report.eof_measure_sequence`` is already the
    audited EOF-derived playback order (0-based written-measure indices); this only adds the
    occurrence-aware indexing and the human-facing (1-based) bar numbers a reviewer needs.
    """

    positions = realized_measure_positions(report.eof_measure_sequence)
    mappings = tuple(
        RealizedBarMapping(
            realized_bar_number=position.realized_measure_index + 1,
            written_bar_number=position.written_measure_index + 1,
            occurrence=position.occurrence,
        )
        for position in positions
    )

    if report.has_repeat_or_alt_ending_markers or report.has_navigation_symbols:
        reason = (
            f"{report.measure_count} written bar(s) realize {len(mappings)} playback bar(s) "
            "after EOF-derived repeat/alternate-ending/navigation-symbol unfolding; written "
            "and realized bar numbers diverge starting at the first repeated or skipped bar."
        )
    else:
        reason = (
            "No repeat, alternate-ending, or navigation-symbol markers were present; written "
            "and realized bar numbers are identical."
        )

    return EOFRealizedMeasureNumberingReport(
        source_sha256=report.source_sha256,
        track_index=report.track_index,
        written_measure_count=report.measure_count,
        realized_measure_count=len(mappings),
        has_repeat_or_alt_ending_markers=report.has_repeat_or_alt_ending_markers,
        has_navigation_symbols=report.has_navigation_symbols,
        mappings=mappings,
        reason=reason,
    )


def analyze_guitarpro_realized_measure_numbering(
    path: Path,
    *,
    instrument: ArrangementKind = "bass",
    track_index: int | None = None,
) -> EOFRealizedMeasureNumberingReport:
    """Convenience I/O wrapper: parse a Guitar Pro file once, then compute the pure report.

    Reuses ``eof_repeat_unfolding.analyze_guitarpro_repeat_unfolding`` rather than
    re-implementing Guitar Pro loading, track selection, or repeat/navigation unfolding.
    """

    repeat_report = analyze_guitarpro_repeat_unfolding(
        path,
        instrument=instrument,
        track_index=track_index,
    )
    return compute_realized_measure_numbering(repeat_report)
