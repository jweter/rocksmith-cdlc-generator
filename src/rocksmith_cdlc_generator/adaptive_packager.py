"""Private adaptive PSARC build and independent chart read-back.

A generated variant is not a new source project or a canonical registration.
Keep the original project's gates, use a pinned local packager, and require
deep content and chart equality before reporting a candidate package.
"""
from __future__ import annotations

import json
import re
import subprocess
from math import isclose
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from .adaptive_export import prepare_adaptive_dlcbuilder, require_current_candidate
from .adaptive_library_charts import LibraryChart, parse_library_chart
from .adaptive_preview import CandidatePreview
from .arrangement_gate import require_configured_arrangements_ready
from .build_staging import inspect_dlcbuilder_assets, _read_psarc_header
from .hashing import sha256_file
from .install_write_guard import assert_not_in_game_install
from .psarc_inspection import (
    bridge_available, default_bridge_path, _inspect_command,
    inspect_psarc_content, evaluate_psarc_content,
)
from .rocksmith_xml_structural_validation import require_structurally_valid




def _snapshot(rs2dlc: Path):
    folder=rs2dlc.parent.resolve()
    assets=inspect_dlcbuilder_assets(rs2dlc)
    if any(not Path(a.path).resolve().is_relative_to(folder) for a in assets):
        raise ValueError("package input outside private variant")
    return (sha256_file(rs2dlc),tuple(sorted((a.role,a.path,a.sha256) for a in assets)))


def _require_receipt(rs2dlc: Path, receipt: dict):
    digest,assets=_snapshot(rs2dlc)
    expected=sorted((a["role"],str((rs2dlc.parent/a["file"]).resolve()),a["sha256"])
                    for a in receipt["assets"])
    if digest!=receipt["dlcbuilder_sha256"] or list(assets)!=expected:
        raise ValueError("adaptive package input changed")
    role=receipt["role"]
    if sorted(a[0] for a in assets)!=sorted(["song_audio","preview_audio","album_art",role+"_xml"]):
        raise ValueError("unexpected adaptive package assets")
    xml=rs2dlc.parent/receipt["xml"]
    if not xml.resolve().is_relative_to(rs2dlc.parent) or sha256_file(xml)!=receipt["xml_sha256"]:
        raise ValueError("adaptive chart changed")
    return xml


def require_matching_chart(expected: LibraryChart, actual: LibraryChart) -> None:
    """Compare decoded chart content, not just archive member names.

    A 2 ms tolerance covers XML millisecond quantization plus binary SNG
    representation. Explicitly absent/zero sustain are equivalent.
    """
    if (expected.role,expected.tuning_midi,expected.capo)!=(actual.role,actual.tuning_midi,actual.capo):
        raise ValueError("packaged chart role, tuning or capo differs")
    def close(a,b):
        return isclose(a,b,rel_tol=0.0,abs_tol=0.002)
    if (len(expected.beat_times)!=len(actual.beat_times)
            or not all(close(a,b) for a,b in zip(expected.beat_times,actual.beat_times))):
        first=next((i for i,(a,b) in enumerate(zip(expected.beat_times,actual.beat_times))
                    if not close(a,b)),min(len(expected.beat_times),len(actual.beat_times)))
        raise ValueError(f"packaged beat grid differs: expected {len(expected.beat_times)} beats, "
                         f"decoded {len(actual.beat_times)}, first difference index {first}")
    def note_matches(a,b):
        return ((a.string,a.fret,a.midi)==(b.string,b.fret,b.midi)
                and close(a.time,b.time) and close(a.sustain or 0,b.sustain or 0)
                and a.techniques==b.techniques)
    if len(expected.notes)!=len(actual.notes) or not all(
            note_matches(a,b) for a,b in zip(expected.notes,actual.notes)):
        first=next((i for i,(a,b) in enumerate(zip(expected.notes,actual.notes))
                    if not note_matches(a,b)),min(len(expected.notes),len(actual.notes)))
        raise ValueError(f"packaged single notes differ: expected {len(expected.notes)}, "
                         f"decoded {len(actual.notes)}, first difference index {first}")
    if len(expected.chords)!=len(actual.chords):
        raise ValueError("packaged chord count differs")
    for i,(a,b) in enumerate(zip(expected.chords,actual.chords)):
        if (not close(a.time,b.time) or a.techniques!=b.techniques
                or len(a.members)!=len(b.members) or not all(
                    note_matches(x,y) for x,y in zip(a.members,b.members))):
            raise ValueError(f"packaged chord attacks or members differ at index {i}")
        # Some converters represent sustain only on chordNote, not on chord.
        if a.sustain is not None and b.sustain is not None and not close(a.sustain,b.sustain):
            raise ValueError("packaged chord sustain differs")


def _decode_package_chart(package: Path, *, bridge: Path, private_root: Path) -> LibraryChart:
    with TemporaryDirectory(prefix="chart-readback-",dir=private_root) as raw:
        staging=Path(raw).resolve()
        command=_inspect_command(bridge,package)
        command[-2:]=["charts",str(package),str(staging)]
        proc=subprocess.run(command,check=True,capture_output=True,text=True,timeout=300)
        paths=json.loads(proc.stdout)["chartXmlPaths"]
        if not isinstance(paths,list) or len(paths)!=1:
            raise ValueError("expected one decoded adaptive arrangement")
        xml=Path(paths[0]).resolve()
        if not xml.is_relative_to(staging) or xml.suffix.lower()!=".xml":
            raise ValueError("packaged chart escaped private staging")
        return parse_library_chart(xml,package_sha256=sha256_file(package),bridge_decoded=True)


def build_adaptive_psarc(preview: CandidatePreview, project_dir: Path, *,
                         output_root: Path, packager: Path, expected_packager_sha256: str,
                         wwise: Path | None=None, bridge_path: Path | None=None,
                         timeout_seconds: int=3600) -> Path:
    """Return a verified *candidate* package receipt, never an install action.

    Source gates remain mandatory; candidate validation and read-back are
    separate from canonical registration and from in-game acceptance.
    """
    project=project_dir.expanduser().resolve()
    assert_not_in_game_install(output_root.expanduser())
    executable=packager.expanduser().resolve()
    if not executable.is_file() or executable.suffix.lower()!=".exe":
        raise FileNotFoundError("provide the pinned local cdlc-pack.exe")
    if not re.fullmatch(r"[0-9a-f]{64}",expected_packager_sha256) or sha256_file(executable)!=expected_packager_sha256:
        raise ValueError("packager hash mismatch")
    if not 1<=timeout_seconds<=14400:
        raise ValueError("invalid packaging timeout")
    if wwise is not None:
        wwise=wwise.expanduser().resolve()
        if not wwise.is_file():
            raise FileNotFoundError("Wwise executable unavailable")
    bridge=bridge_path.expanduser().resolve() if bridge_path else default_bridge_path()
    if not bridge_available(bridge):
        raise RuntimeError("current PSARC inspection/conversion bridge required")
    require_configured_arrangements_ready(project)
    require_current_candidate(preview,project)
    rs2dlc=prepare_adaptive_dlcbuilder(preview,project,output_root=output_root)
    folder=rs2dlc.parent.resolve()
    receipt=json.loads((folder/"adaptive_export.json").read_text(encoding="utf-8"))
    role=receipt["role"]
    xml=_require_receipt(rs2dlc,receipt)
    require_structurally_valid(ET.parse(xml).getroot())
    expected=parse_library_chart(xml,package_sha256=receipt["source_sha256"])
    if expected.role!=role:
        raise ValueError("candidate arrangement role differs")
    before=_snapshot(rs2dlc)
    output=folder/"psarc"
    assert_not_in_game_install(output)
    output.mkdir(exist_ok=False)
    if sha256_file(executable)!=expected_packager_sha256:
        raise ValueError("packager changed before execution")
    command=[str(executable),str(rs2dlc),"--salida",str(output)]
    if wwise is not None:
        command.extend(["--wwise",str(wwise)])
    completed=subprocess.run(command,cwd=folder,capture_output=True,text=True,
                             encoding="utf-8",errors="replace",timeout=timeout_seconds)
    if completed.returncode!=0 or any(
            line.strip().startswith("VERIF error=") for line in completed.stdout.splitlines()):
        raise RuntimeError("adaptive packager failed")
    packages=list(output.glob("*.psarc"))
    if len(packages)!=1 or not packages[0].name.lower().endswith("_p.psarc"):
        raise ValueError("expected exactly one PC PSARC")
    package=packages[0].resolve()
    if not package.is_relative_to(output.resolve()) or not package.is_file():
        raise ValueError("package escaped private output")
    _read_psarc_header(package)
    package_sha=sha256_file(package)
    inspection=inspect_psarc_content(package,bridge_path=bridge)
    validation=evaluate_psarc_content([role],inspection)
    if validation.status!="PASS":
        raise ValueError("adaptive PSARC content validation failed")
    actual=_decode_package_chart(package,bridge=bridge,private_root=folder)
    require_matching_chart(expected,actual)
    if _snapshot(rs2dlc)!=before or sha256_file(package)!=package_sha:
        raise ValueError("package or staged inputs changed during verification")
    require_configured_arrangements_ready(project)
    require_current_candidate(preview,project)
    from .timing_review import authoritative_tempo_map_path
    if not preview.tempo_map_sha256 or sha256_file(authoritative_tempo_map_path(project))!=preview.tempo_map_sha256:
        raise ValueError("candidate beat map changed during packaging")
    # Source timing remains authoritative. Read-back confirms the bytes we
    # built, not actual game rendering or full-song educational quality.
    result={"schema_version":1,"status":"PASS","variant_id":receipt["variant_id"],
            "role":role,"package":str(package.relative_to(folder)),
            "package_sha256":package_sha,"packager_sha256":expected_packager_sha256,
            "chart_readback":"PASS","content_inspection":"PASS",
            "candidate_only":True,"gameplay_verified":False,
            "safe_for_manual_installation":False,"installed_to_rocksmith":False}
    path=folder/"adaptive_package_receipt.json"
    path.write_text(json.dumps(result,indent=2),encoding="utf-8")
    return path

def build_adaptive_suite(project_dir: Path, *,output_root: Path,packager: Path,
                         expected_packager_sha256: str,source_role: str="rhythm",
                         capo: int | None=None,low_fret: int=0,max_fret: int=7,
                         wwise: Path | None=None,bridge_path: Path | None=None,
                         timeout_seconds: int=3600) -> Path:
    """Unattended four-edition package/read-back run; never claim gameplay."""
    from tempfile import mkdtemp
    from .adaptive_preview import preview_project
    from .score_source import ArrangementRole
    project=project_dir.expanduser().resolve()
    assert_not_in_game_install(output_root.expanduser())
    root=output_root.expanduser().resolve()
    if root==project or root.is_relative_to(project) or project.is_relative_to(root):
        raise ValueError("suite output must be separate from source project")
    root.mkdir(parents=True,exist_ok=True)
    suite=Path(mkdtemp(prefix="adaptive-suite-",dir=root))
    results=[]
    for mode in ("Cowboy chords","CAGED rhythm","Bass roots","Bass chord tones"):
        try:
            preview=preview_project(project,source_role=ArrangementRole(source_role),mode=mode,
                                    capo=capo if mode=="Cowboy chords" else None,
                                    low_fret=low_fret,max_fret=max_fret)
            if preview.draft.blocker:
                raise ValueError(preview.draft.blocker)
            receipt=build_adaptive_psarc(preview,project,output_root=suite,
                         packager=packager,expected_packager_sha256=expected_packager_sha256,
                         wwise=wwise,bridge_path=bridge_path,timeout_seconds=timeout_seconds)
            result=json.loads(receipt.read_text(encoding="utf-8"))
            results.append({"mode":mode,"status":"PASS","receipt":str(receipt.relative_to(suite)),
                            "variant_id":result["variant_id"],"package_sha256":result["package_sha256"]})
        except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as exc:
            results.append({"mode":mode,"status":"FAIL","reason":type(exc).__name__,
                            "detail":str(exc)})
    passed=sum(r["status"]=="PASS" for r in results)
    summary={"schema_version":1,"status":"PASS" if passed==len(results) else "FAIL",
             "package_readback_pass_count":passed,"total":len(results),
             "gameplay_verified":False,"installed_to_rocksmith":False,"results":results}
    path=suite/"adaptive_suite.json"
    path.write_text(json.dumps(summary,indent=2),encoding="utf-8")
    return path
