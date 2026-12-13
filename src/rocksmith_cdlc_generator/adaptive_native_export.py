"""Native-library candidate staging, never a playable-package claim."""
from __future__ import annotations

import json
import struct
from copy import deepcopy
from math import isfinite
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp
from xml.etree import ElementTree as ET

from .adaptive_export import render_adaptive_xml
from .adaptive_library import inspect_library_candidate
from .adaptive_library_charts import parse_library_chart
from .adaptive_native_backing import extract_native_backing
from .adaptive_native_preview import library_preview
from .beats import BeatEvent, TempoMap
from .build_staging import inspect_dlcbuilder_assets
from .dlcbuilder import build_dlcbuilder_project
from .hashing import sha256_file
from .install_write_guard import assert_not_in_game_install
from .models import AudioMetadata, ProjectManifest
from .rocksmith_xml import write_rocksmith_xml
from .rocksmith_xml_structural_validation import require_structurally_valid


def _audio_geometry(path: Path) -> tuple[int,int]:
    """Bounded RIFF fmt lookup; do not infer audio duration from compressed size."""
    with path.open("rb") as f:
        h=f.read(12)
        if len(h)!=12 or h[:4]!=b"RIFF" or h[8:]!=b"WAVE":
            raise ValueError("invalid WEM container")
        limit=struct.unpack_from("<I",h,4)[0]+8
        if limit!=path.stat().st_size:
            raise ValueError("WEM size mismatch")
        while f.tell()+8<=limit:
            tag,size=struct.unpack("<4sI",f.read(8))
            end=f.tell()+size+(size%2)
            if end>limit:
                raise ValueError("truncated WEM chunk")
            if tag==b"fmt ":
                if size<16:
                    raise ValueError("invalid WEM format")
                _,channels,rate=struct.unpack("<HHI",f.read(8))
                if channels not in (1,2) or not 8000<=rate<=192000:
                    raise ValueError("unsupported WEM geometry")
                return rate,channels
            f.seek(end)
    raise ValueError("missing WEM format")


def _native_grid(root, chart, rate):
    nodes=root.findall("ebeats/ebeat")
    if tuple(float(n.attrib["time"]) for n in nodes)!=chart.beat_times:
        raise ValueError("native beat identity mismatch")
    beats=[]
    measure=1
    beat=0
    for i,(n,t) in enumerate(zip(nodes,chart.beat_times)):
        marker=int(n.get("measure","-1"))
        if marker>=0:
            measure=marker+1
            beat=1
        else:
            beat+=1
        delta=chart.beat_times[i+1]-t if i+1<len(nodes) else t-chart.beat_times[i-1]
        beats.append(BeatEvent(time=t,beat=max(1,beat),measure=measure,bpm=60/delta,
                              confidence=0,is_downbeat=marker>=0))
    return TempoMap(engine="native-recording-grid",sample_rate_hz=rate,beats=beats)


def stage_native_variant(source: Path, *, rocksmith_root: Path, output_root: Path,
                         source_role: str, mode: str, bridge_path: Path | None=None,
                         capo: int | None=None, low_fret: int=0,max_fret: int=7) -> Path:
    """Regenerate from a verified copy; keep all generated inputs private.

    Reuse encoded audio, including the original preview. No source alignment,
    stem separation, anchor inference, packager launch or installation.
    """
    assert_not_in_game_install(output_root)
    assert_not_in_game_install(output_root,protected_roots=(rocksmith_root,))
    live=rocksmith_root.expanduser().resolve()
    out=output_root.expanduser().resolve()
    if out==live or out.is_relative_to(live) or live.is_relative_to(out):
        raise ValueError("native output and live installation must be separate")
    source=source.expanduser().resolve()
    with TemporaryDirectory(prefix="adaptive-native-stage-") as raw:
        scratch=Path(raw)
        candidate=inspect_library_candidate(source,workspace_root=scratch,
                                            rocksmith_root=live,bridge_path=bridge_path)
        assets=extract_native_backing(candidate,source_role=source_role,
                                      destination=scratch/"backing",bridge_path=bridge_path)
        chart_path=Path(assets["chartXml"])
        chart=parse_library_chart(chart_path,package_sha256=candidate.source_sha256,
                                  bridge_decoded=True)
        if chart.role!=source_role:
            raise ValueError("native role mismatch")
        cents=assets.get("centOffset")
        if cents is None or not isfinite(float(cents)) or float(cents)!=0:
            raise ValueError("native tuning pitch offset unsupported")
        duration=float(assets["songLength"])
        if not isfinite(duration) or duration<=0:
            raise ValueError("invalid native song duration")
        rate,channels=_audio_geometry(Path(assets["main"]))
        original=ET.parse(chart_path).getroot()
        tempo=_native_grid(original,chart,rate)
        preview=library_preview(chart,mode=mode,capo=capo,low_fret=low_fret,max_fret=max_fret)
        if preview.draft.blocker:
            raise ValueError(preview.draft.blocker)
        manifest=ProjectManifest(project_name="native-adaptive",artist=assets["artist"],
            title=assets["title"],source_original_path=assets["main"],source_project_path=assets["main"],
            source_sha256=candidate.source_sha256,
            source_metadata=AudioMetadata(duration_seconds=duration,sample_rate_hz=rate,channels=channels))
        role,root,identity=render_adaptive_xml(preview,manifest,tempo)
        # Preserve the original measure markers; do not synthesize musical meter.
        # Only time signature events are carried, not source-specific technique cues.
        for tag in ("ebeats","events"):
            old=root.find(tag)
            idx=list(root).index(old)
            root.remove(old)
            src=original.find(tag)
            nodes=[] if src is None else [deepcopy(n) for n in src
                if tag=="ebeats" or n.get("code","").startswith("TS:")]
            new=ET.Element(tag,{"count":str(len(nodes))})
            new.extend(nodes)
            root.insert(idx,new)
        root.find("albumName").text=assets["album"]
        root.find("albumYear").text=str(assets["year"])
        require_structurally_valid(root)
        variant=manifest.model_copy(update={"source_sha256":identity,
            "title":f"{manifest.title} [{mode}]","arrangement_instruments":[role]})
        xml_name=f"arr_{role}_RS2.xml"
        offsets=tuple(int(root.find("tuning").attrib[f"string{i}"]) for i in range(6))
        payload=build_dlcbuilder_project(variant,audio_path="original.wem",preview_path="preview.wem",
            album_art_path="cover.dds",album_name=assets["album"],year=assets["year"],
            arrangements={role:(xml_name,offsets)},preview_start_seconds=0,
            dlc_key=f"adaptive{identity[:32]}")
        out.mkdir(parents=True,exist_ok=True)
        folder=Path(mkdtemp(prefix=f"adaptive-native-{identity[:12]}-",dir=out)).resolve()
        assert_not_in_game_install(folder)
        assert_not_in_game_install(folder,protected_roots=(live,))
        import shutil
        for key,name in (("main","original.wem"),("preview","preview.wem"),("cover","cover.dds")):
            p=Path(assets[key])
            digest=sha256_file(p)
            shutil.copyfile(p,folder/name)
            if sha256_file(folder/name)!=digest:
                raise ValueError("native asset copy changed")
        xml=folder/xml_name
        write_rocksmith_xml(root,xml)
        project=folder/f"{payload['DLCKey']}.rs2dlc"
        project.write_text(json.dumps(payload,indent=2),encoding="utf-8")
        staged=inspect_dlcbuilder_assets(project)
        if any(not Path(a.path).resolve().is_relative_to(folder) for a in staged):
            raise ValueError("native asset escaped candidate folder")
        if sha256_file(source)!=candidate.source_sha256 or sha256_file(candidate.private_copy)!=candidate.source_sha256:
            raise ValueError("source package changed")
        receipt={"schema_version":1,"source_kind":"native_library","source_sha256":candidate.source_sha256,
            "source_chart_sha256":chart.chart_sha256,"variant_id":identity,"mode":mode,"role":role,
            "timeline_id":preview.draft.timeline_id,"xml":xml.name,"xml_sha256":sha256_file(xml),
            "dlcbuilder_sha256":sha256_file(project),"dlcbuilder_project":project.name,
            "assets":[{"role":a.role,"file":Path(a.path).name,"sha256":a.sha256} for a in staged],
            "candidate_only":True,"package_ready":False,"native_audio_reused":True,
            "source_volume_preserved":False,"preview_start_preserved":False,
            "notices":list(preview.notices)}
        (folder/"adaptive_export.json").write_text(json.dumps(receipt,indent=2),encoding="utf-8")
        return project
