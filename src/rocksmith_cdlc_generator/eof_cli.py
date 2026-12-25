from __future__ import annotations

import argparse
from pathlib import Path

from .eof_bridge import build_eof_launch_command, launch_project_score_in_eof
from .eof_export_boundary_project import write_project_eof_export_boundary_report
from .eof_fret_range_tolerance_project import (
    write_project_eof_fret_range_tolerance_report,
)
from .eof_hand_position_project import write_project_eof_hand_position_status
from .eof_note_endpoint_resnap_project import (
    write_project_eof_note_endpoint_resnap_report,
)
from .eof_note_gap_project import write_project_eof_note_gap_report
from .eof_project_report import write_project_eof_compatibility_report
from .eof_realized_measure_numbering_project import (
    write_project_eof_realized_measure_numbering_report,
)
from .eof_recording_clock import write_project_eof_recording_clock_report
from .eof_repeat_unfolding_project import write_project_eof_repeat_unfolding_report
from .eof_rest_boundary_project import write_project_eof_rest_boundary_report
from .eof_score_triangulation import write_project_eof_score_triangulation_report
from .eof_short_note_truncation_project import (
    write_project_eof_short_note_truncation_report,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cdlc-eof",
        description=(
            "Open the project's immutable registered GP3/GP4/GP5 score in Editor on Fire "
            "or validate source-bound EOF / alternate-score review evidence"
        ),
    )
    parser.add_argument("project", type=Path)
    parser.add_argument(
        "--executable",
        type=Path,
        help="Optional path to eof.exe. Otherwise ROCKSMITH_CDLC_EOF_EXE, EOF_EXE, or PATH is used.",
    )
    parser.add_argument(
        "--show-command",
        action="store_true",
        help="Print the verified launch command without starting EOF.",
    )
    parser.add_argument(
        "--compare-fixture",
        type=Path,
        help=(
            "Compare the current registered GP score with a source-bound EOF compatibility "
            "fixture and write review/eof_compatibility_report.json without launching EOF."
        ),
    )
    parser.add_argument(
        "--compare-recording-clock-fixture",
        type=Path,
        help=(
            "Compare sparse EOF-observed recording timestamps with the current promoted shared "
            "timeline and write review/eof_recording_clock_report.json."
        ),
    )
    parser.add_argument(
        "--resolve-recording-phase-fixture",
        type=Path,
        help="Inspect independently observed EOF landmarks against every complete beat-grid phase; no promotion.",
    )
    parser.add_argument(
        "--compare-score",
        type=Path,
        help=(
            "Compare a private alternate GP3/GP4/GP5 full score with the project's registered "
            "score across Bass, Lead, and Rhythm and write review/eof_score_triangulation_report.json."
        ),
    )
    parser.add_argument(
        "--validate-hand-positions",
        type=Path,
        help=(
            "Validate a source-bound EOF fret-hand-position fixture against the current "
            "registered GP score and write review/eof_hand_position_status.json."
        ),
    )
    parser.add_argument(
        "--check-short-note-truncation",
        action="store_true",
        help=(
            "Compare the current registered GP score against EOF's default short-note/"
            "staccato/mute sustain-truncation preferences and write "
            "review/eof_short_note_truncation_report.json without launching EOF."
        ),
    )
    parser.add_argument(
        "--check-rest-boundary",
        action="store_true",
        help=(
            "Compare the current registered GP score's imported note sustains against EOF's "
            "explicit-rest boundary invariant and write review/eof_rest_boundary_report.json "
            "without launching EOF."
        ),
    )
    parser.add_argument(
        "--check-note-endpoint-resnap",
        action="store_true",
        help=(
            "Compare the current registered GP score's imported note endpoints against EOF's "
            "note-tail resnap invariant and write review/eof_note_endpoint_resnap_report.json "
            "without launching EOF."
        ),
    )
    parser.add_argument(
        "--check-note-gap",
        action="store_true",
        help=(
            "Compare the project's reviewed export arrangement's same-string note sustains "
            "against EOF's max-length ceiling and write review/eof_note_gap_report.json "
            "without launching EOF."
        ),
    )
    parser.add_argument(
        "--check-export-boundary",
        action="store_true",
        help=(
            "Compare the current reviewed export arrangement against EOF-derived explicit-rest "
            "and short-note truncation boundaries and write review/eof_export_boundary_report.json "
            "without launching EOF."
        ),
    )
    parser.add_argument(
        "--check-repeat-unfolding",
        action="store_true",
        help=(
            "Compare the current registered GP score's written measure order against EOF-derived "
            "repeat/alternate-ending/navigation-symbol unfolding and write "
            "review/eof_repeat_unfolding_report.json without launching EOF."
        ),
    )
    parser.add_argument(
        "--check-fret-range-tolerance",
        action="store_true",
        help=(
            "Compare the current registered GP score against EOF's default fret-hand-position "
            "tolerance rule and write review/eof_fret_range_tolerance_report.json without "
            "launching EOF."
        ),
    )
    parser.add_argument(
        "--check-realized-measure-numbering",
        action="store_true",
        help=(
            "Build a written-bar/realized-bar lookup table from EOF-derived repeat/alternate-"
            "ending/navigation-symbol unfolding and write "
            "review/eof_realized_measure_numbering_report.json without launching EOF."
        ),
    )
    parser.add_argument(
        "--instrument",
        choices=("bass", "lead", "rhythm"),
        default="bass",
        help="Arrangement role used by source-relative EOF evidence operations (default: bass).",
    )
    parser.add_argument(
        "--timing-tolerance-seconds",
        type=float,
        default=1e-6,
        help=(
            "Non-negative timing tolerance. Source-relative --compare-fixture defaults to 0.000001; "
            "recording-clock comparison treats values below 0.05 as 0.05 seconds unless explicitly larger."
        ),
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()
    operations = [
        args.compare_fixture is not None,
        args.compare_recording_clock_fixture is not None,
        args.resolve_recording_phase_fixture is not None,
        args.compare_score is not None,
        args.validate_hand_positions is not None,
        args.check_short_note_truncation,
        args.check_rest_boundary,
        args.check_note_endpoint_resnap,
        args.check_note_gap,
        args.check_export_boundary,
        args.check_repeat_unfolding,
        args.check_fret_range_tolerance,
        args.check_realized_measure_numbering,
    ]
    if sum(operations) > 1:
        raise SystemExit("Choose only one EOF evidence operation per invocation.")
    if args.compare_fixture is not None:
        destination, report = write_project_eof_compatibility_report(
            args.project,
            args.compare_fixture,
            instrument=args.instrument,
            timing_tolerance_seconds=args.timing_tolerance_seconds,
        )
        print(report.model_dump_json(indent=2))
        print(f"Wrote advisory EOF compatibility report: {destination}")
        return
    if args.compare_recording_clock_fixture is not None:
        tolerance = max(0.05, args.timing_tolerance_seconds)
        destination, report = write_project_eof_recording_clock_report(
            args.project,
            args.compare_recording_clock_fixture,
            timing_tolerance_seconds=tolerance,
        )
        print(report.model_dump_json(indent=2))
        print(f"Wrote advisory EOF recording-clock report: {destination}")
        return
    if args.resolve_recording_phase_fixture is not None:
        from .eof_recording_phase import inspect_project_recording_phase

        result = inspect_project_recording_phase(args.project, args.resolve_recording_phase_fixture)
        print(result.model_dump_json(indent=2))
        if result.status == "blocked":
            raise SystemExit(2)
        return
    if args.compare_score is not None:
        destination, report = write_project_eof_score_triangulation_report(
            args.project,
            args.compare_score,
        )
        print(report.model_dump_json(indent=2))
        print(f"Wrote advisory alternate-score triangulation report: {destination}")
        return
    if args.validate_hand_positions is not None:
        destination, status = write_project_eof_hand_position_status(
            args.project,
            args.validate_hand_positions,
            instrument=args.instrument,
        )
        print(status.model_dump_json(indent=2))
        print(f"Wrote advisory EOF hand-position status: {destination}")
        return
    if args.check_short_note_truncation:
        destination, report = write_project_eof_short_note_truncation_report(
            args.project,
            instrument=args.instrument,
        )
        print(report.model_dump_json(indent=2))
        print(f"Wrote advisory EOF short-note-truncation report: {destination}")
        return
    if args.check_rest_boundary:
        destination, report = write_project_eof_rest_boundary_report(
            args.project,
            instrument=args.instrument,
            overlap_tolerance_seconds=args.timing_tolerance_seconds,
        )
        print(report.model_dump_json(indent=2))
        print(f"Wrote advisory EOF rest-boundary report: {destination}")
        return
    if args.check_note_endpoint_resnap:
        destination, report = write_project_eof_note_endpoint_resnap_report(
            args.project,
            instrument=args.instrument,
        )
        print(report.model_dump_json(indent=2))
        print(f"Wrote advisory EOF note-endpoint-resnap report: {destination}")
        return
    if args.check_note_gap:
        destination, report = write_project_eof_note_gap_report(
            args.project,
            instrument=args.instrument,
        )
        print(report.model_dump_json(indent=2))
        print(f"Wrote advisory EOF note-gap report: {destination}")
        return
    if args.check_export_boundary:
        destination, report = write_project_eof_export_boundary_report(
            args.project,
            instrument=args.instrument,
            overlap_tolerance_seconds=args.timing_tolerance_seconds,
        )
        print(report.model_dump_json(indent=2))
        print(f"Wrote advisory EOF export-boundary report: {destination}")
        return
    if args.check_repeat_unfolding:
        destination, report = write_project_eof_repeat_unfolding_report(
            args.project,
            instrument=args.instrument,
        )
        print(report.model_dump_json(indent=2))
        print(f"Wrote advisory EOF repeat-unfolding report: {destination}")
        return
    if args.check_fret_range_tolerance:
        destination, report = write_project_eof_fret_range_tolerance_report(
            args.project,
            instrument=args.instrument,
        )
        print(report.model_dump_json(indent=2))
        print(f"Wrote advisory EOF fret-range-tolerance report: {destination}")
        return
    if args.check_realized_measure_numbering:
        destination, report = write_project_eof_realized_measure_numbering_report(
            args.project,
            instrument=args.instrument,
        )
        print(report.model_dump_json(indent=2))
        print(f"Wrote advisory EOF realized-measure-numbering report: {destination}")
        return
    if args.show_command:
        print(build_eof_launch_command(args.project, eof_executable=args.executable))
        return
    launch_project_score_in_eof(args.project, eof_executable=args.executable)


if __name__ == "__main__":
    main()
