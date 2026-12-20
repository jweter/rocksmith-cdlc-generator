from __future__ import annotations

import argparse
import json
from pathlib import Path

from .alignment import align_project_source
from .audio_providers import download_provider_candidate, search_jamendo, write_provider_search
from .authoring_export import export_project_bass_authoring, export_project_guitar_authoring
from .build_staging import launch_dlcbuilder, register_psarc, stage_build, verify_psarc_registration
from .upstream_packager import build_psarc_with_cdlc_pack
from .candidate_check import check_candidate, summarize_catalog
from .dlcbuilder import prepare_dlcbuilder_project
from .guitar_authoring import build_project_guitar_chart
from .guitar_validation import validate_guitar_project, validate_guitar_project_to_disk
from .guitarpro_import import import_project_guitarpro
from .mapping_pipeline import map_project_bass
from .metadata_providers import identify_project_metadata, select_project_metadata
from .midi_import import import_project_midi
from .models import ProjectManifest
from .musicxml_import import import_project_musicxml
from .official_tab_reference import verify_official_tab_registration
from .project import create_project, normalize_project
from .printed_notation_authoring import import_project_printed_notation_practice
from .psarc_import import import_project_psarc
from .reconciliation import reconcile_project_bass
from .source_intake import SourceRightsClass
from .source_workflow import add_local_source
from .stems import StemSeparationError, separate_project_bass
from .bass_separator_admission import inspect_bass_separator_readiness
from .tempo_pipeline import analyze_project_tempo
from .transcription_pipeline import analyze_project_bass
from .validation import validate_project, validate_project_to_disk


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="cdlc", description="Rocksmith CDLC Generator")
    sub = parser.add_subparsers(dest="command", required=True)

    new = sub.add_parser("new", help="Create a project from source audio")
    new.add_argument("--audio", required=True, type=Path)
    new.add_argument("--artist")
    new.add_argument("--title", required=True)
    new.add_argument("--instrument", action="append", dest="instruments", choices=["bass", "lead", "rhythm"], default=None)
    new.add_argument("--projects-root", type=Path, default=Path("projects"))

    add_source = sub.add_parser(
        "add-source",
        help="Route one local audio/notation/package source through the appropriate workflow",
    )
    add_source.add_argument("source", type=Path, help="Explicit local source file")
    add_source.add_argument("--project", type=Path, help="Existing project for notation/package imports")
    add_source.add_argument("--title", help="Required when SOURCE is audio and a new project must be created")
    add_source.add_argument("--artist")
    add_source.add_argument("--projects-root", type=Path, default=Path("projects"))
    add_source.add_argument("--instrument", choices=["bass", "lead", "rhythm"], default="bass")
    add_source.add_argument(
        "--project-instrument",
        action="append",
        dest="project_instruments",
        choices=["bass", "lead", "rhythm"],
        help="Arrangement to enable for a new audio project; repeat for multiple arrangements",
    )
    add_source.add_argument("--track-index", type=int, help="Explicit MIDI/Guitar Pro track index")
    add_source.add_argument("--part-index", type=int, help="Explicit MusicXML part index")
    add_source.add_argument("--bridge", type=Path, help="Optional PSARC bridge executable/DLL")
    add_source.add_argument(
        "--rights-class",
        choices=[
            "unknown",
            "user_owned_local",
            "licensed_download",
            "creative_commons",
            "public_domain",
            "self_recorded",
        ],
        default="unknown",
        help="Local-use/provenance classification; unknown remains admissible but reviewable",
    )
    add_source.add_argument("--license-note", help="Optional human-readable license/provenance note")

    search_audio = sub.add_parser("search-audio-provider", help="Search a provider for explicitly downloadable source audio")
    search_audio.add_argument("--provider", choices=["jamendo"], required=True)
    search_audio.add_argument("--query", required=True, help="Provider search text")
    search_audio.add_argument("--client-id", help="Provider client id; Jamendo also reads JAMENDO_CLIENT_ID")
    search_audio.add_argument("--limit", type=int, default=10, help="Maximum candidates to cache (1-50)")
    search_audio.add_argument("--output", required=True, type=Path, help="JSON path for the provider search report")

    download_audio = sub.add_parser("download-audio-provider", help="Download one provider-authorized source candidate and write provenance")
    download_audio.add_argument("--report", required=True, type=Path, help="Provider search report created by search-audio-provider")
    download_audio.add_argument("--index", required=True, type=int, help="Zero-based candidate index")
    download_audio.add_argument("--output", required=True, type=Path, help="Destination audio path")

    candidate_check = sub.add_parser(
        "candidate-check",
        help="Check a proposed song against a local CFSM library export",
    )
    candidate_check.add_argument(
        "--catalog",
        required=True,
        type=Path,
        help="Local CFSM SongsMasterGrid JSON export",
    )
    candidate_check.add_argument("--artist", required=True, help="Candidate artist")
    candidate_check.add_argument("--title", required=True, help="Candidate song title")

    library_summary = sub.add_parser(
        "library-summary",
        help="Summarize a local CFSM library export without modifying it",
    )
    library_summary.add_argument(
        "--catalog",
        required=True,
        type=Path,
        help="Local CFSM SongsMasterGrid JSON export",
    )

    normalize = sub.add_parser("normalize", help="Create canonical working WAV")
    normalize.add_argument("project", type=Path)

    tempo = sub.add_parser("tempo", help="Analyze tempo and beat grid")
    tempo.add_argument("project", type=Path)
    tempo.add_argument("--engine", choices=["librosa", "librosa-plp"], default="librosa", help="Beat tracker implementation to use")

    separate_bass = sub.add_parser("separate-bass", help="Generate stems/bass.wav with the optional audio-separator runtime")
    separate_bass.add_argument("project", type=Path)
    separate_bass.add_argument("--model", required=True, help="audio-separator model filename chosen for bass separation")
    separate_bass.add_argument("--use-directml", action="store_true", help="Use experimental DirectML acceleration when the audio-separator DML extra is installed")
    separate_bass.add_argument("--model-cache-dir", type=Path, help="Explicit pre-cached local model directory; no download/installation")
    separate_bass.add_argument("--model-manifest", type=Path, help="Required JSON manifest with SHA-256 and sizes of all declared cached model artifacts")
    separate_bass.add_argument("--model-sha256", help="SHA-256 pin of exact pre-cached model file")
    separate_bass.add_argument("--confirm-model-rights", action="store_true", help="Explicit confirmation of acceptable model license/rights")
    separate_bass.add_argument("--execute", action="store_true", help="Opt in to short, resource-gated local model execution (default is read-only)")
    separate_bass.add_argument("--timeout", type=int, default=240, help="Model process timeout in seconds (30–900)")
    separate_bass.add_argument("--engine", choices=["audio-separator", "onnx-demucs"], default="audio-separator", help="Local runtime: the audio-separator CLI, or a pinned HT-Demucs .onnx file run on the CPU with onnxruntime")

    transcribe = sub.add_parser("transcribe-bass", help="Transcribe bass note events")
    transcribe.add_argument("project", type=Path)
    transcribe.add_argument("--engine", choices=["librosa-pyin"], default="librosa-pyin")
    transcribe.add_argument("--input", type=Path, help="Optional clean bass stem. If omitted, stems/bass.wav is preferred over normalized full-mix audio.")

    import_midi = sub.add_parser("import-midi", help="Import a symbolic Bass track from a Standard MIDI File")
    import_midi.add_argument("project", type=Path)
    import_midi.add_argument("--midi", required=True, type=Path, help="MIDI file to import")
    import_midi.add_argument("--track-index", type=int, help="Explicit MIDI track index when automatic Bass selection is ambiguous")

    import_gp = sub.add_parser("import-gp", help="Import Bass, Lead, or Rhythm tablature from Guitar Pro 3/4/5")
    import_gp.add_argument("project", type=Path)
    import_gp.add_argument("--gp", required=True, type=Path, help=".gp3, .gp4, or .gp5 file to import")
    import_gp.add_argument("--instrument", choices=["bass", "lead", "rhythm"], default="bass", help="Arrangement role to import")
    import_gp.add_argument("--track-index", type=int, help="Explicit Guitar Pro track index when automatic arrangement selection is ambiguous")

    import_xml = sub.add_parser("import-musicxml", help="Import Bass, Lead, or Rhythm notation/tab from MusicXML or compressed MXL")
    import_xml.add_argument("project", type=Path)
    import_xml.add_argument("--musicxml", required=True, type=Path, help=".musicxml, .xml, or .mxl file to import")
    import_xml.add_argument("--instrument", choices=["bass", "lead", "rhythm"], default="bass", help="Arrangement role to import")
    import_xml.add_argument("--part-index", type=int, help="Explicit MusicXML part index when automatic arrangement selection is ambiguous")

    register_candidate = sub.add_parser(
        "register-score-candidate",
        help="Register an additional independent structured-score candidate (GP3/4/5 or MusicXML) without changing authoring authority",
    )
    register_candidate.add_argument("project", type=Path)
    register_candidate.add_argument("--source", required=True, type=Path, help=".gp3/.gp4/.gp5/.musicxml/.xml/.mxl candidate")
    register_candidate.add_argument("--instrument", choices=["bass", "lead", "rhythm"], default="bass", help="Arrangement role of the candidate")
    register_candidate.add_argument("--track-index", type=int, help="Explicit track/part index when automatic selection is ambiguous")

    import_notation = sub.add_parser(
        "import-notation",
        help="Build a Rocksmith Bass practice XML + click track from a printed-notation/TAB recognized-event fixture (see docs/printed-notation-tab-practice-mode.md; the fixture stands in for real image recognition, which is not implemented yet)",
    )
    import_notation.add_argument("project", type=Path)
    import_notation.add_argument("--fixture", required=True, type=Path, help="Printed-notation recognized-event fixture JSON")
    import_notation.add_argument("--title", required=True, help="Song title for the generated Rocksmith XML")
    import_notation.add_argument("--artist", required=True, help="Artist name for the generated Rocksmith XML")
    import_notation.add_argument("--page-image", type=Path, help="Optional private page image (JPG/PNG) to register as reference evidence; single-page fixtures only")
    import_notation.add_argument("--count-in-measures", type=int, default=2, help="Count-in measures rendered before the practice click track's chart beat 1")
    import_notation.add_argument("--subdivision", choices=["none", "eighth", "sixteenth"], default="none", help="Click-track subdivision")

    import_psarc = sub.add_parser("import-psarc", help="Import Bass arrangement data from a deliberately selected Rocksmith PSARC")
    import_psarc.add_argument("project", type=Path)
    import_psarc.add_argument("--psarc", required=True, type=Path, help="Rocksmith .psarc file selected by the user")
    import_psarc.add_argument("--bridge", type=Path, help="Optional RocksmithPsarcBridge executable/DLL; defaults to the bootstrapped tools path")

    identify_metadata = sub.add_parser("identify-metadata", help="Query MusicBrainz and cache ranked recording metadata candidates")
    identify_metadata.add_argument("project", type=Path)
    identify_metadata.add_argument("--limit", type=int, default=5, help="Maximum MusicBrainz candidates to cache (1-25)")
    identify_metadata.add_argument("--refresh", action="store_true", help="Explicitly refresh the MusicBrainz cache instead of reusing it")

    select_metadata = sub.add_parser("select-metadata", help="Select one cached metadata candidate for later build suggestions")
    select_metadata.add_argument("project", type=Path)
    select_metadata.add_argument("--report", required=True, type=Path, help="Cached MusicBrainz report beneath PROJECT/metadata")
    select_metadata.add_argument("--index", required=True, type=int, help="Zero-based candidate index from the cached report")

    align = sub.add_parser("align-source", help="Align an imported symbolic source to the analyzed recording beat grid")
    align.add_argument("project", type=Path)
    align.add_argument("--source", required=True, type=Path, help="Imported neutral source JSON beneath sources/imported/")
    align.add_argument("--track-index", type=int, help="Explicit source track index")
    align.add_argument("--audio-beat-index", type=int, help="Explicit analyzed audio beat index for the first symbolic beat")
    align.add_argument("--anchor-stride", type=int, default=8, help="Piecewise alignment anchor spacing in beats")

    reconcile = sub.add_parser("reconcile-bass", help="Compare aligned symbolic Bass notes against audio transcription")
    reconcile.add_argument("project", type=Path)
    reconcile.add_argument("--source", required=True, type=Path, help="Imported neutral source JSON used by alignment")
    reconcile.add_argument("--alignment", type=Path, help="Alignment JSON; defaults to analysis/alignment.json")
    reconcile.add_argument("--onset-tolerance", type=float, default=0.15, help="Maximum onset distance in seconds for pairing notes")
    reconcile.add_argument("--verified-onset-tolerance", type=float, default=0.08, help="Maximum onset distance for automatic symbolic verification")

    map_bass = sub.add_parser("map-bass", help="Map bass pitches to strings and frets")
    map_bass.add_argument("project", type=Path)
    map_bass.add_argument("--tuning", default="E Standard", help="Bass tuning: E Standard, Drop D, Eb Standard, or D Standard")
    map_bass.add_argument("--max-fret", type=int, default=24, help="Highest fret the mapper may use")
    map_bass.add_argument("--source", choices=["auto", "raw", "reconciled"], default="auto", help="Input chart: auto prefers charts/bass_reconciled.json, raw forces audio transcription, reconciled requires the reconciled chart")

    build_guitar = sub.add_parser("build-guitar-chart", help="Build an aligned six-string Lead or Rhythm authoring chart")
    build_guitar.add_argument("project", type=Path)
    build_guitar.add_argument("--source", required=True, type=Path, help="Imported neutral source JSON beneath sources/imported/")
    build_guitar.add_argument("--instrument", choices=["lead", "rhythm"], required=True)
    build_guitar.add_argument("--alignment", type=Path, help="Alignment JSON; defaults to analysis/alignment.json")
    build_guitar.add_argument("--track-index", type=int, help="Explicit source track index")

    validate = sub.add_parser("validate", help="Run the arrangement validation gate and build the human review queue")
    validate.add_argument("project", type=Path)
    validate.add_argument("--instrument", choices=["bass", "lead", "rhythm"], default="bass", help="Arrangement to validate")

    export = sub.add_parser("export", help="Export a validation-gated authoring package")
    export.add_argument("project", type=Path)
    export.add_argument("--target", choices=["rocksmith-xml", "eof"], default="rocksmith-xml", help="Authoring target. 'eof' currently emits the same Rocksmith 2014 XML bridge.")
    export.add_argument("--instrument", choices=["bass", "lead", "rhythm"], default="bass", help="Arrangement to export")

    dlcbuilder = sub.add_parser("prepare-dlcbuilder", help="Create a DLC Builder .rs2dlc project from validated Bass authoring output")
    dlcbuilder.add_argument("project", type=Path)
    dlcbuilder.add_argument("--album", help="Album name. Explicit value overrides reviewed metadata; otherwise selected metadata may supply one unambiguous release title.")
    dlcbuilder.add_argument("--year", type=int, help="Release year. Explicit value overrides reviewed metadata; otherwise selected metadata may supply the first-release year.")
    dlcbuilder.add_argument("--cover", type=Path, help="Album artwork file. If omitted, use the human-confirmed project cover when available.")
    dlcbuilder.add_argument("--preview", type=Path, help="Optional preview audio. If omitted, a 30-second 44.1 kHz WAV is generated with FFmpeg.")
    dlcbuilder.add_argument("--preview-start", type=float, default=30.0, help="Preview start time in seconds; default 30")
    dlcbuilder.add_argument("--dlc-key", help="Optional DLC key; defaults to sanitized artist + title")

    stage = sub.add_parser("stage-build", help="Verify and hash all DLC Builder inputs without touching the live Rocksmith install")
    stage.add_argument("project", type=Path)
    stage.add_argument("--dlcbuilder-project", type=Path, help="Explicit .rs2dlc path when more than one exists")

    auto_pack = sub.add_parser(
        "build-psarc", help="Build with a locally pinned cdlc-pack.exe; require independent deep PSARC verification"
    )
    auto_pack.add_argument("project", type=Path)
    auto_pack.add_argument("--packager", required=True, type=Path, help="Local prebuilt auto-cdlc cdlc-pack.exe; never downloaded by this CLI")
    auto_pack.add_argument("--packager-sha256", required=True, help="Pinned SHA-256 of the exact executable")
    auto_pack.add_argument("--wwise", type=Path, help="Optional explicit WwiseConsole.exe path")
    auto_pack.add_argument("--dlcbuilder-project", type=Path, help="Explicit .rs2dlc when more than one exists")
    auto_pack.add_argument("--timeout", type=int, default=3600, help="Process timeout in seconds (1-14400)")

    from .adaptive_preview import MODES
    adaptive = sub.add_parser("build-adaptive-psarc", help="Build a private adaptive edition of a reviewed project")
    adaptive.add_argument("project", type=Path)
    selection=adaptive.add_mutually_exclusive_group(required=True)
    selection.add_argument("--mode", choices=MODES)
    selection.add_argument("--suite", action="store_true", help="Build and verify four standard learning editions")
    adaptive.add_argument("--source-role", choices=["lead","rhythm","bass"], default="rhythm")
    adaptive.add_argument("--capo", type=int)
    adaptive.add_argument("--low-fret", type=int, default=0)
    adaptive.add_argument("--max-fret", type=int, default=7)
    adaptive.add_argument("--output", required=True, type=Path)
    adaptive.add_argument("--packager", required=True, type=Path)
    adaptive.add_argument("--packager-sha256", required=True)
    adaptive.add_argument("--wwise", type=Path)
    adaptive.add_argument("--bridge", type=Path)
    adaptive.add_argument("--timeout", type=int, default=3600)

    native = sub.add_parser("stage-adaptive-library", help="Prepare private adaptive XML and original WEM inputs from a local song")
    native.add_argument("package",type=Path)
    native.add_argument("--rocksmith-root",required=True,type=Path)
    native.add_argument("--output",required=True,type=Path)
    native.add_argument("--mode",required=True,choices=MODES)
    native.add_argument("--source-role",choices=["lead","rhythm","bass"],default="rhythm")
    native.add_argument("--capo",type=int)
    native.add_argument("--low-fret",type=int,default=0)
    native.add_argument("--max-fret",type=int,default=7)
    native.add_argument("--bridge",type=Path)

    launch = sub.add_parser("launch-dlcbuilder", help="Run build-readiness checks, then open the .rs2dlc project in DLC Builder")
    launch.add_argument("project", type=Path)
    launch.add_argument("--executable", required=True, type=Path, help="Path to DLC Builder executable")
    launch.add_argument("--dlcbuilder-project", type=Path, help="Explicit .rs2dlc path when more than one exists")

    register = sub.add_parser("register-psarc", help="Verify and stage a built PSARC outside the live Rocksmith install")
    register.add_argument("project", type=Path)
    register.add_argument("--psarc", required=True, type=Path, help="PC PSARC produced by DLC Builder")

    verify_registration = sub.add_parser(
        "verify-psarc-registration",
        help="Re-check a registered PSARC receipt against current on-disk state without mutating anything",
    )
    verify_registration.add_argument("project", type=Path)

    verify_official_tab = sub.add_parser(
        "verify-official-tab-registration",
        help="Re-check registered official TAB reference page images against current on-disk state without mutating anything",
    )
    verify_official_tab.add_argument("project", type=Path)

    inspect = sub.add_parser("inspect", help="Print project manifest")
    inspect.add_argument("project", type=Path)
    return parser


def main() -> None:
    args = build_parser().parse_args()

    if args.command == "new":
        project = create_project(audio=args.audio, projects_root=args.projects_root, artist=args.artist, title=args.title, instruments=args.instruments or ["bass"])
        print(project)
        return
    if args.command == "add-source":
        result = add_local_source(
            args.source,
            project=args.project,
            title=args.title,
            artist=args.artist,
            instruments=args.project_instruments,
            projects_root=args.projects_root,
            rights_class=SourceRightsClass(args.rights_class),
            license_note=args.license_note,
            instrument=args.instrument,
            track_index=args.track_index,
            part_index=args.part_index,
            bridge_path=args.bridge,
        )
        print(result.model_dump_json(indent=2))
        return
    if args.command == "search-audio-provider":
        if args.provider == "jamendo":
            report = search_jamendo(args.query, client_id=args.client_id, limit=args.limit)
        else:  # pragma: no cover - argparse constrains providers
            raise ValueError(f"Unsupported audio provider: {args.provider}")
        output = write_provider_search(report, args.output)
        print(output)
        print(report.model_dump_json(indent=2))
        return
    if args.command == "download-audio-provider":
        audio_path, receipt_path = download_provider_candidate(
            args.report,
            index=args.index,
            destination=args.output,
        )
        print(json.dumps({"audio": str(audio_path), "provenance": str(receipt_path)}, indent=2))
        return
    if args.command == "candidate-check":
        result = check_candidate(args.catalog, artist=args.artist, title=args.title)
        print(json.dumps(result.to_dict(), indent=2))
        return
    if args.command == "library-summary":
        summary = summarize_catalog(args.catalog)
        print(json.dumps(summary.to_dict(), indent=2))
        return
    if args.command == "normalize":
        print(normalize_project(args.project))
        return
    if args.command == "tempo":
        outputs = analyze_project_tempo(args.project, engine=args.engine)
        print(json.dumps({key: str(value) for key, value in outputs.items()}, indent=2))
        return
    if args.command == "separate-bass":
        readiness = inspect_bass_separator_readiness(
            args.project,
            model_filename=args.model,
            model_file_dir=args.model_cache_dir,
            model_manifest_path=args.model_manifest,
            expected_model_sha256=args.model_sha256,
            model_rights_confirmed=args.confirm_model_rights,
            runtime=args.engine,
        )
        print(json.dumps(readiness.public_dict(), sort_keys=True, indent=2))
        if not args.execute:
            return
        if not readiness.admitted:
            raise SystemExit(2)
        try:
            artifact = separate_project_bass(
                args.project, model=args.model, use_directml=args.use_directml,
                model_file_dir=args.model_cache_dir,
                model_manifest_path=args.model_manifest,
                expected_model_sha256=args.model_sha256,
                model_rights_confirmed=args.confirm_model_rights, execute=True,
                timeout_seconds=args.timeout, engine=args.engine,
            )
        except StemSeparationError as exc:
            # Codes are private-path-free and never contain model stderr.
            raise SystemExit(f"LOCAL_BASS_SEPARATION_BLOCKED: {exc}") from exc
        print(artifact.model_dump_json(indent=2))
        return
    if args.command == "transcribe-bass":
        outputs = analyze_project_bass(args.project, engine=args.engine, input_path=args.input)
        print(json.dumps({key: str(value) for key, value in outputs.items()}, indent=2))
        return
    if args.command == "import-midi":
        print(import_project_midi(args.project, args.midi, track_index=args.track_index))
        return
    if args.command == "import-gp":
        print(import_project_guitarpro(
            args.project,
            args.gp,
            track_index=args.track_index,
            instrument=args.instrument,
        ))
        return
    if args.command == "import-musicxml":
        print(import_project_musicxml(
            args.project,
            args.musicxml,
            part_index=args.part_index,
            instrument=args.instrument,
        ))
        return
    if args.command == "register-score-candidate":
        from .multi_source_registration import register_score_candidate

        print(register_score_candidate(
            args.project,
            args.source,
            instrument=args.instrument,
            track_index=args.track_index,
        ).model_dump_json(indent=2))
        return
    if args.command == "import-notation":
        outputs = import_project_printed_notation_practice(
            args.project,
            args.fixture,
            title=args.title,
            artist=args.artist,
            page_image=args.page_image,
            count_in_measures=args.count_in_measures,
            subdivision=None if args.subdivision == "none" else args.subdivision,
        )
        print(json.dumps({key: str(value) for key, value in outputs.items()}, indent=2))
        return
    if args.command == "import-psarc":
        print(import_project_psarc(args.project, args.psarc, bridge_path=args.bridge))
        return
    if args.command == "identify-metadata":
        output = identify_project_metadata(args.project, limit=args.limit, refresh=args.refresh)
        print(output)
        print(output.read_text(encoding="utf-8"))
        return
    if args.command == "select-metadata":
        print(select_project_metadata(args.project, args.report, index=args.index))
        return
    if args.command == "align-source":
        print(align_project_source(
            args.project,
            args.source,
            track_index=args.track_index,
            audio_beat_index=args.audio_beat_index,
            anchor_stride_beats=args.anchor_stride,
        ))
        return
    if args.command == "reconcile-bass":
        outputs = reconcile_project_bass(
            args.project,
            args.source,
            alignment_path=args.alignment,
            onset_tolerance_seconds=args.onset_tolerance,
            verified_onset_tolerance_seconds=args.verified_onset_tolerance,
        )
        print(json.dumps({key: str(value) for key, value in outputs.items()}, indent=2))
        return
    if args.command == "map-bass":
        outputs = map_project_bass(args.project, tuning_name=args.tuning, max_fret=args.max_fret, source=args.source)
        print(json.dumps({key: str(value) for key, value in outputs.items()}, indent=2))
        return
    if args.command == "build-guitar-chart":
        print(build_project_guitar_chart(
            args.project,
            args.source,
            arrangement=args.instrument,
            alignment_path=args.alignment,
            track_index=args.track_index,
        ))
        return
    if args.command == "validate":
        if args.instrument == "bass":
            report = validate_project(args.project)
            output = validate_project_to_disk(args.project)
        else:
            report = validate_guitar_project(args.project, arrangement=args.instrument)
            output = validate_guitar_project_to_disk(args.project, arrangement=args.instrument)
        print(report.model_dump_json(indent=2))
        print(f"Validation report: {output}")
        if not report.can_package:
            raise SystemExit(2)
        return
    if args.command == "export":
        if args.instrument == "bass":
            outputs = export_project_bass_authoring(args.project)
        else:
            outputs = export_project_guitar_authoring(args.project, arrangement=args.instrument)
        print(json.dumps({key: str(value) for key, value in outputs.items()}, indent=2))
        return
    if args.command == "prepare-dlcbuilder":
        output = prepare_dlcbuilder_project(
            args.project,
            album_name=args.album,
            year=args.year,
            cover=args.cover,
            preview=args.preview,
            preview_start_seconds=args.preview_start,
            dlc_key=args.dlc_key,
        )
        print(output)
        return
    if args.command == "stage-build":
        print(stage_build(args.project, dlcbuilder_project=args.dlcbuilder_project))
        return
    if args.command == "build-psarc":
        print(build_psarc_with_cdlc_pack(
            args.project, packager=args.packager, expected_packager_sha256=args.packager_sha256,
            wwise=args.wwise, dlcbuilder_project=args.dlcbuilder_project,
            timeout_seconds=args.timeout,
        ))
        return
    if args.command == "stage-adaptive-library":
        from .adaptive_native_export import stage_native_variant
        print(stage_native_variant(args.package,rocksmith_root=args.rocksmith_root,
              output_root=args.output,source_role=args.source_role,mode=args.mode,
              bridge_path=args.bridge,capo=args.capo,low_fret=args.low_fret,max_fret=args.max_fret))
        return
    if args.command == "build-adaptive-psarc":
        from .adaptive_packager import build_adaptive_psarc,build_adaptive_suite
        from .adaptive_preview import preview_project
        from .score_source import ArrangementRole
        if args.suite:
            path=build_adaptive_suite(args.project,output_root=args.output,
                source_role=args.source_role,packager=args.packager,
                capo=args.capo,low_fret=args.low_fret,max_fret=args.max_fret,
                expected_packager_sha256=args.packager_sha256,wwise=args.wwise,
                bridge_path=args.bridge,timeout_seconds=args.timeout)
            print(path)
            if json.loads(path.read_text(encoding="utf-8"))["status"]!="PASS":
                raise SystemExit(1)
            return
        preview=preview_project(args.project,source_role=ArrangementRole(args.source_role),
                                mode=args.mode,capo=args.capo,
                                low_fret=args.low_fret,max_fret=args.max_fret)
        if preview.draft.blocker:
            raise SystemExit(f"Adaptive candidate unavailable: {preview.draft.blocker}")
        print(build_adaptive_psarc(preview,args.project,output_root=args.output,
              packager=args.packager,expected_packager_sha256=args.packager_sha256,
              wwise=args.wwise,bridge_path=args.bridge,timeout_seconds=args.timeout))
        return
    if args.command == "launch-dlcbuilder":
        print(launch_dlcbuilder(args.project, executable=args.executable, dlcbuilder_project=args.dlcbuilder_project))
        return
    if args.command == "register-psarc":
        print(register_psarc(args.project, args.psarc))
        return
    if args.command == "verify-psarc-registration":
        verification = verify_psarc_registration(args.project)
        print(verification.model_dump_json(indent=2))
        if verification.status != "PASS":
            raise SystemExit(2)
        return
    if args.command == "verify-official-tab-registration":
        tab_verification = verify_official_tab_registration(args.project)
        print(tab_verification.model_dump_json(indent=2))
        if tab_verification.status != "PASS":
            raise SystemExit(2)
        return
    if args.command == "inspect":
        manifest = ProjectManifest.load(args.project.resolve())
        print(json.dumps(manifest.model_dump(mode="json"), indent=2))


if __name__ == "__main__":
    main()
