from __future__ import annotations

from rocksmith_cdlc_generator.eof_cli import build_parser


def test_parser_accepts_alternate_score_comparison() -> None:
    args = build_parser().parse_args(["project", "--compare-score", "alternate.gp5"])
    assert str(args.project) == "project"
    assert str(args.compare_score) == "alternate.gp5"


def test_parser_accepts_short_note_truncation_check() -> None:
    args = build_parser().parse_args(["project", "--check-short-note-truncation"])
    assert str(args.project) == "project"
    assert args.check_short_note_truncation is True


def test_parser_accepts_rest_boundary_check() -> None:
    args = build_parser().parse_args(["project", "--check-rest-boundary"])
    assert str(args.project) == "project"
    assert args.check_rest_boundary is True


def test_parser_accepts_note_endpoint_resnap_check() -> None:
    args = build_parser().parse_args(["project", "--check-note-endpoint-resnap"])
    assert str(args.project) == "project"
    assert args.check_note_endpoint_resnap is True


def test_parser_accepts_note_gap_check() -> None:
    args = build_parser().parse_args(["project", "--check-note-gap"])
    assert str(args.project) == "project"
    assert args.check_note_gap is True


def test_parser_accepts_export_boundary_check() -> None:
    args = build_parser().parse_args(["project", "--check-export-boundary"])
    assert str(args.project) == "project"
    assert args.check_export_boundary is True


def test_parser_accepts_repeat_unfolding_check() -> None:
    args = build_parser().parse_args(["project", "--check-repeat-unfolding"])
    assert str(args.project) == "project"
    assert args.check_repeat_unfolding is True


def test_parser_accepts_realized_measure_numbering_check() -> None:
    args = build_parser().parse_args(["project", "--check-realized-measure-numbering"])
    assert str(args.project) == "project"
    assert args.check_realized_measure_numbering is True
