"""Validated private XML handoff for adaptive learning candidates.

Reuses existing Rocksmith builders. This module never registers or installs
a package, changes a source project, or asserts human/source review.
"""
from __future__ import annotations

import hashlib
import json
from math import isfinite
from pathlib import Path
from tempfile import mkdtemp
from xml.etree import ElementTree as ET

from .adaptive_guitar import GUITAR
from .adaptive_preview import CandidatePreview, GRID_MODES
from .beats import TempoMap
from .fret_mapping import BassMapping, MappedNote
from .fretboard import BassTuning
from .guitar_authoring import GuitarAuthoringChart, GuitarAuthoringNote, GuitarChordEvent
from .hashing import sha256_file
from .models import ProjectManifest
from .rocksmith_xml import build_rocksmith_bass_xml, build_rocksmith_guitar_xml, write_rocksmith_xml
from .source_import import SourceTrustClass


def variant_identity(preview: CandidatePreview, manifest: ProjectManifest, tempo: TempoMap) -> str:
    """Content-bound identity; different styles/notes/recordings have different IDs."""
    data=json.dumps([preview.model_dump(mode="json"),manifest.source_sha256,
                     manifest.artist,manifest.title,manifest.source_metadata.model_dump(mode="json"),
                     tempo.model_dump(mode="json")],sort_keys=True,separators=(",",":"))
    return hashlib.sha256(data.encode()).hexdigest()


def _interval(a,b,duration):
    if not all(isfinite(v) for v in (a,b,duration)) or not 0<=a<b<=duration:
        raise ValueError("candidate interval outside recording")
    if round(a,3)>=round(b,3):
        raise ValueError("candidate duration collapses at Rocksmith XML precision")


def _no_overlaps(intervals):
    ordered=sorted(intervals)
    if any(b[0]<a[1]-1e-9 for a,b in zip(ordered,ordered[1:])):
        raise ValueError("overlapping adaptive attacks")


def _add_adaptive_anchors(root, attacks, *, capo=0):
    """Emit fret-hand positions for our generated, known fretboard positions.

    This is a deterministic geometric policy, not an EOF algorithm port.
    Reuse the previous hand position when it covers the next fretted notes;
    open strings do not require a move. Anchor times are existing attacks.
    """
    anchors=root.find("levels/level/anchors")
    previous=None
    for start,frets in sorted(attacks):
        physical=[f+capo for f in frets if f>0]
        if previous is not None and all(previous[0]<=f<previous[0]+previous[1] for f in physical):
            continue
        fret=min(physical) if physical else max(1,capo+1)
        width=max(4,max(physical)-fret+1) if physical else 4
        fret=min(fret,25-width)
        if fret<1 or width>24 or any(not fret<=f<fret+width for f in physical):
            raise ValueError("invalid adaptive fret-hand position")
        ET.SubElement(anchors,"anchor",{"time":f"{start:.3f}","fret":str(fret),"width":f"{width:.3f}"})
        previous=(fret,width)
    anchors.set("count",str(len(anchors)))
    return root


def render_adaptive_xml(preview: CandidatePreview, manifest: ProjectManifest, tempo: TempoMap):
    """Return (role, XML, variant digest); keep generated trust distinct from source trust."""
    d=preview.draft
    if d.blocker or not d.timeline_id or not preview.candidate_event_count:
        raise ValueError("no successful adaptive candidate")
    if d.bass and (d.guitar or d.guitar_notes):
        raise ValueError("mixed instrument candidate is not one arrangement")
    duration=manifest.source_metadata.duration_seconds
    beats=[b.time for b in tempo.beats]
    # Existing Rocksmith grids can contain a trailing beat beyond songLength.
    # Keep those native markers; playable candidate intervals remain bounded
    # by the actual recording duration below.
    if (len(beats)<2 or not isfinite(duration) or duration<=0
            or any(not isfinite(t) or t<0 for t in beats)
            or (preview.source_kind!="native_library" and any(t>duration for t in beats))):
        raise ValueError("invalid source beat map")
    if any(round(a,3)>=round(b,3) for a,b in zip(beats,beats[1:])):
        raise ValueError("beat map collapses at XML precision")
    identity=variant_identity(preview,manifest,tempo)
    # Separate identity for the downstream DLC Builder; never overwrite source manifest.
    variant=manifest.model_copy(update={"title":f"{manifest.title} [{preview.mode}]",
        "source_sha256":identity})
    intervals=[]
    def checked(a,b):
        _interval(a,b,duration)
        if b>beats[-1]:
            raise ValueError("candidate lies outside supplied source beat coverage")
        intervals.append((a,b))
    if d.bass:
        if d.bass_tuning_midi is None:
            raise ValueError("bass tuning missing")
        tuning=BassTuning(name="Adaptive bass",open_midi=d.bass_tuning_midi)
        notes=[]
        for e in d.bass:
            checked(e.start_seconds,e.end_seconds)
            if not 0<=e.string<4 or not 0<=e.fret<=24 or tuning.open_midi[e.string]+e.fret!=e.midi:
                raise ValueError("invalid adaptive bass position")
            notes.append(MappedNote(start=e.start_seconds,duration=e.end_seconds-e.start_seconds,
                midi=e.midi,string=e.string,fret=e.fret,source_confidence=0.0,mapping_confidence=1.0,
                review_required=True,position_source="inferred"))
        _no_overlaps(intervals)
        mapping=BassMapping(tuning=tuning,max_fret=max(n.fret for n in notes),
                            notes=sorted(notes,key=lambda n:n.start))
        root=build_rocksmith_bass_xml(variant,tempo,mapping)
        return "bass",_add_adaptive_anchors(root,[(e.start_seconds,(e.fret,)) for e in d.bass]),identity
    capos={e.voicing.capo for e in d.guitar}
    if d.guitar_notes:
        capos.add(d.guitar_capo)
    if len(capos)!=1:
        raise ValueError("adaptive guitar requires a single capo")
    capo=next(iter(capos))
    if not 0<=capo<=24:
        raise ValueError("invalid output capo")
    def note(a,b,st,fr,midi):
        if not 0<=st<6 or not 0<=fr<=24-capo or GUITAR[st]+fr+capo!=midi:
            raise ValueError("invalid adaptive guitar position")
        return GuitarAuthoringNote(start_seconds=a,duration_seconds=b-a,
            midi=midi,string_index=st,fret=fr,
            trust_class=SourceTrustClass.symbolic_unverified,review_required=True)
    singles=[]
    chords=[]
    shapes=sorted({e.voicing.frets for e in d.guitar})
    for e in d.guitar_notes:
        checked(e.start_seconds,e.end_seconds)
        singles.append(note(e.start_seconds,e.end_seconds,e.string,e.fret,e.midi))
    for e in d.guitar:
        checked(e.start_seconds,e.end_seconds)
        shape=e.voicing.frets
        if any(f< -1 for f in shape):
            raise ValueError("invalid muted-string sentinel")
        members=[note(e.start_seconds,e.end_seconds,i,f,GUITAR[i]+f+capo)
                 for i,f in enumerate(shape) if f>=0]
        chords.append(GuitarChordEvent(start_seconds=e.start_seconds,
            sustain_seconds=e.end_seconds-e.start_seconds,chord_id=shapes.index(shape),
            shape=shape,notes=members,review_required=True))
    _no_overlaps(intervals)
    role="lead" if d.learning_mode in ("exact_melody","chord_tone_exercise") else "rhythm"
    chart=GuitarAuthoringChart(arrangement=role,source_sha256=identity,alignment_confidence=0.0,
        tuning_midi=GUITAR,capo=capo,single_notes=sorted(singles,key=lambda n:n.start_seconds),
        chords=sorted(chords,key=lambda c:c.start_seconds))
    root=build_rocksmith_guitar_xml(variant,tempo,chart)
    attacks=[(e.start_seconds,e.voicing.frets) for e in d.guitar]+[(e.start_seconds,(e.fret,)) for e in d.guitar_notes]
    return role,_add_adaptive_anchors(root,attacks,capo=capo),identity


def stage_candidate_xml(preview: CandidatePreview, manifest: ProjectManifest, tempo: TempoMap,
                        *, output_root: Path, protected_root: Path) -> Path:
    """Write a unique candidate directory outside the source/live installation.

    This is only an XML handoff. The supplied manifest and tempo must describe
    the same recording; callers must bind them to the current source snapshot.
    """
    from .install_write_guard import assert_not_in_game_install
    assert_not_in_game_install(output_root.expanduser())
    output=output_root.expanduser().resolve()
    protected=protected_root.expanduser().resolve()
    if output==protected or output.is_relative_to(protected) or protected.is_relative_to(output):
        raise ValueError("candidate output and protected source must not overlap")
    role,root,identity=render_adaptive_xml(preview,manifest,tempo)
    output.mkdir(parents=True,exist_ok=True)
    folder=Path(mkdtemp(prefix=f"adaptive-{identity[:16]}-",dir=output))
    assert_not_in_game_install(folder)
    path=folder/f"arr_{role}_RS2.xml"
    write_rocksmith_xml(root,path)
    receipt={"schema_version":1,"variant_id":identity,"mode":preview.mode,"role":role,
             "source_sha256":manifest.source_sha256,"timeline_id":preview.draft.timeline_id,
             "candidate_sha256":hashlib.sha256(preview.model_dump_json().encode()).hexdigest(),
             "xml_sha256":sha256_file(path),"xml":path.name,"candidate_only":True,
             "package_ready":False,"notices":list(preview.notices)}
    (folder/"adaptive_export.json").write_text(json.dumps(receipt,indent=2),encoding="utf-8")
    return path

def require_current_candidate(preview: CandidatePreview, project: Path) -> None:
    """Check source snapshot identity, not re-align or request fresh approval."""
    from .score_source import ArrangementRole
    from .reviewed_export_events import reviewed_export_arrangement
    from .adaptive_reviewed_grid import load_reviewed_grid_snapshot, verify_projection_clock
    if preview.source_kind!="reviewed_project" or preview.draft.blocker:
        raise ValueError("package build requires a successful reviewed-project candidate")
    role=ArrangementRole(preview.source_role)
    if preview.mode in GRID_MODES:
        source,authority=load_reviewed_grid_snapshot(project,role)
        identity=verify_projection_clock(source,authority)
    else:
        source=reviewed_export_arrangement(project,role)
        identity=hashlib.sha256(source.model_dump_json().encode()).hexdigest()
    if preview.recording_sha256!=source.recording_sha256 or identity!=preview.draft.timeline_id:
        raise ValueError("candidate source changed; regenerate preview")


def stage_reviewed_project_candidate(preview: CandidatePreview, project_dir: Path, *,
                                     output_root: Path) -> Path:
    """Bind XML to the actual reviewed project recording and beat map."""
    from .beats import read_tempo_map
    from .timing_review import authoritative_tempo_map_path
    from .waveform_cache import normalized_audio_path
    project=project_dir.expanduser().resolve()
    manifest=ProjectManifest.load(project)
    if preview.source_kind!="reviewed_project" or preview.recording_sha256!=manifest.source_sha256:
        raise ValueError("candidate does not belong to this recording")
    require_current_candidate(preview,project)
    normalized_audio_path(project)
    path=authoritative_tempo_map_path(project)
    if not preview.tempo_map_sha256 or sha256_file(path)!=preview.tempo_map_sha256:
        raise ValueError("candidate beat map changed; regenerate preview")
    tempo=read_tempo_map(path)
    if sha256_file(path)!=preview.tempo_map_sha256:
        raise ValueError("beat map changed while reading")
    return stage_candidate_xml(preview,manifest,tempo,output_root=output_root,
                               protected_root=project)

def prepare_adaptive_dlcbuilder(preview: CandidatePreview, project_dir: Path, *,
                                output_root: Path, preview_start_seconds: float=0.0) -> Path:
    """Prepare self-contained DLC Builder inputs for the current reviewed project.

    Existing confirmed cover and original normalized audio are copied into a
    new private variant directory. This does not grant packaging authority.
    """
    import shutil
    from xml.etree import ElementTree as ET
    from .build_presentation import load_build_presentation,build_presentation_cover_path
    from .dlcbuilder import build_dlcbuilder_project
    from .build_staging import inspect_dlcbuilder_assets
    from .waveform_cache import normalized_audio_path
    from .ffmpeg import create_preview_audio

    project=project_dir.expanduser().resolve()
    manifest=ProjectManifest.load(project)
    presentation=load_build_presentation(project)
    if presentation is None:
        raise ValueError("Confirm existing Metadata & Cover before preparing package inputs")
    if not isfinite(preview_start_seconds) or not 0<=preview_start_seconds<manifest.source_metadata.duration_seconds:
        raise ValueError("invalid preview start")
    audio=normalized_audio_path(project)
    cover=build_presentation_cover_path(project,presentation)
    audio_sha=sha256_file(audio)
    cover_sha=sha256_file(cover)
    if manifest.normalized_audio.output is not None and audio_sha!=manifest.normalized_audio.output.sha256:
        raise ValueError("original audio changed after validation")
    if cover_sha!=presentation.cover_sha256:
        raise ValueError("cover changed after validation")
    xml=stage_reviewed_project_candidate(preview,project,output_root=output_root)
    folder=xml.parent
    receipt_path=folder/"adaptive_export.json"
    receipt=json.loads(receipt_path.read_text(encoding="utf-8"))
    role=receipt["role"]
    identity=receipt["variant_id"]
    # Namespace IDs by variant, not by original song SHA. The source manifest
    # is never replaced; the variant manifest is only an in-memory builder input.
    variant=manifest.model_copy(update={"source_sha256":identity,
        "title":f"{manifest.title} [{preview.mode}]","arrangement_instruments":[role]})
    local_audio=folder/"original.wav"
    local_cover=folder/f"cover{cover.suffix.lower()}"
    local_preview=folder/"preview.wav"
    shutil.copyfile(audio,local_audio)
    shutil.copyfile(cover,local_cover)
    if sha256_file(local_audio)!=audio_sha or sha256_file(local_cover)!=cover_sha:
        raise ValueError("copied presentation or audio changed")
    create_preview_audio(local_audio,local_preview,start_seconds=preview_start_seconds,
                         duration_seconds=min(30.0,manifest.source_metadata.duration_seconds-preview_start_seconds))
    tuning=ET.parse(xml).getroot().find("tuning")
    offsets=tuple(int(tuning.attrib[f"string{i}"]) for i in range(6))
    payload=build_dlcbuilder_project(variant,audio_path=local_audio.name,
        preview_path=local_preview.name,album_art_path=local_cover.name,
        album_name=presentation.album_name,year=presentation.year,
        arrangements={role:(xml.name,offsets)},preview_start_seconds=preview_start_seconds,
        dlc_key=f"adaptive{identity[:32]}")
    destination=folder/f"{payload['DLCKey']}.rs2dlc"
    destination.write_text(json.dumps(payload,indent=2),encoding="utf-8")
    assets=inspect_dlcbuilder_assets(destination)
    if any(not Path(asset.path).resolve().is_relative_to(folder) for asset in assets):
        raise ValueError("candidate assets escaped private directory")
    receipt.update({"dlcbuilder_project":destination.name,
        "dlcbuilder_sha256":sha256_file(destination),
        "assets":[{"role":a.role,"file":Path(a.path).name,"sha256":a.sha256} for a in assets],
        "original_audio_sha256":audio_sha,"package_ready":False})
    receipt_path.write_text(json.dumps(receipt,indent=2),encoding="utf-8")
    return destination
