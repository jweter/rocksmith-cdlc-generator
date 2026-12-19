"""CLI for copyright-free known-truth audio and independent external comparison."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

from .auto_cdlc_truth import KnownTruthError, generate_known_truth


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cdlc-auto-cdlc-truth",
        description=(
            "Generate a fully reproducible synthetic song with sample-exact "
            "ground truth, then compare external Bass MIDI/SVL or local analysis "
            "on absolute audio time without ever writing into Rocksmith."
        ),
    )
    commands = parser.add_subparsers(dest="command", required=True)
    generate = commands.add_parser("generate", help="Create an original synthetic WAV and verified truth sidecar")
    generate.add_argument("--out-dir", type=Path, required=True)
    generate.add_argument(
        "--profile", choices=("sentinel", "mix"), default="sentinel",
        help="sentinel: bass plus click (default). mix: the same bass inside guitar and drums.",
    )
    compare = commands.add_parser("evaluate", help="Compare one or both engines to verified synthetic truth")
    compare.add_argument("--fixture-dir", type=Path, required=True)
    compare.add_argument("--upstream-dir", type=Path, help="Auto-cdlc .mid/.svl/diagnostico.json folder")
    compare.add_argument("--local-project", type=Path, help="Our project with original WAV + Bass/tempo analyses")
    compare.add_argument("--out", type=Path, required=True, help="Aggregate-only JSON outside checkout")
    stem = commands.add_parser(
        "grade-stem",
        help="Score a separated Bass stem WAV against the synthetic mix's isolated instruments",
    )
    stem.add_argument("--fixture-dir", type=Path, required=True, help="A `generate --profile mix` folder")
    stem.add_argument("--stem", type=Path, required=True, help="Candidate mono 16-bit 44.1 kHz Bass stem WAV")
    stem.add_argument("--out", type=Path, required=True, help="Aggregate-only JSON outside checkout")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    try:
        if args.command == "generate":
            if args.profile == "mix":
                from .auto_cdlc_truth_mix import generate_mixed_truth

                audio, truth = generate_mixed_truth(args.out_dir)
            else:
                audio, truth = generate_known_truth(args.out_dir)
            print(f"Synthetic audio: {audio}")
            print(f"Verified truth: {truth}")
            return
        if args.command == "grade-stem":
            from .auto_cdlc_stem_grade import grade_bass_stem, write_stem_report

            report = grade_bass_stem(args.fixture_dir, args.stem)
            write_stem_report(report, args.out)
            print(f"Bass stem grade: {report['verdict']}")
            print(
                f"  SI-SDR {report['si_sdr_db']} dB, rest leakage {report['rest_leakage_db']} dB, "
                f"non-bass interference {report['non_bass_interference_db']} dB"
            )
            for reason in report["failure_reasons"]:
                print(f"  {reason}")
            print("Synthetic fixture only; separator quality and real songs are not proven.")
            raise SystemExit(0 if report["verdict"] == "PASS" else 2)
        # Generate needs only the lightweight standard-library audio code. Do
        # not import mido or analysis engines until evaluation is requested.
        from .auto_cdlc_truth_benchmark import run_known_truth_benchmark

        result = run_known_truth_benchmark(
            args.fixture_dir,
            upstream_dir=args.upstream_dir,
            local_project=args.local_project,
            out_path=args.out,
        )
    except (KnownTruthError, ValueError, OSError) as exc:
        print(f"synthetic truth benchmark error: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
    print(f"Synthetic fixture comparison: {result['comparison_verdict']}")
    for name, metrics in result["engine_results"].items():
        print(f"  {name}: {metrics['fixture_verdict']} ({','.join(metrics['failure_reasons']) or 'no threshold errors'})")
    print("No real-song or gameplay readiness is implied.")
    raise SystemExit(0 if result["comparison_verdict"] == "PASS" else 2)


if __name__ == "__main__":
    main()
