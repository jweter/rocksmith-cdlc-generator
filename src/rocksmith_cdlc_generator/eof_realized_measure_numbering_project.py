from __future__ import annotations

from pathlib import Path

from .eof_bridge import resolve_registered_score_for_eof
from .eof_realized_measure_numbering import (
    EOFRealizedMeasureNumberingReport,
    analyze_guitarpro_realized_measure_numbering,
)
from .guitarpro_import import ArrangementKind

EOF_REALIZED_MEASURE_NUMBERING_REPORT_PATH = (
    Path("review") / "eof_realized_measure_numbering_report.json"
)


def _project(project_dir: Path) -> Path:
    project = project_dir.expanduser().resolve()
    if not (project / "project.json").is_file():
        raise FileNotFoundError(f"Not a CDLC project: {project}")
    return project


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


def build_project_eof_realized_measure_numbering_report(
    project_dir: Path,
    *,
    instrument: ArrangementKind = "bass",
    track_index: int | None = None,
) -> EOFRealizedMeasureNumberingReport:
    """Build the project's written-bar/realized-bar lookup table from its registered GP score.

    The current immutable registered score is reparsed at the resolved arrangement track index.
    The result is evidence-only: it does not change notes, timing, review state, validation
    state, or package readiness. See ``eof_realized_measure_numbering`` for the composition of
    already-audited EOF-derived evidence this reuses.
    """

    project = _project(project_dir)
    score_path = resolve_registered_score_for_eof(project)
    return analyze_guitarpro_realized_measure_numbering(
        score_path,
        instrument=instrument,
        track_index=track_index,
    )


def write_project_eof_realized_measure_numbering_report(
    project_dir: Path,
    *,
    instrument: ArrangementKind = "bass",
    track_index: int | None = None,
) -> tuple[Path, EOFRealizedMeasureNumberingReport]:
    """Persist the latest advisory written-bar/realized-bar lookup table under the project."""

    project = _project(project_dir)
    report = build_project_eof_realized_measure_numbering_report(
        project,
        instrument=instrument,
        track_index=track_index,
    )
    destination = project / EOF_REALIZED_MEASURE_NUMBERING_REPORT_PATH
    _atomic_write(destination, report.model_dump_json(indent=2) + "\n")
    return destination, report
