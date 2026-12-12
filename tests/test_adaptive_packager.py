from pathlib import Path
from types import SimpleNamespace
import json
import shutil

import pytest

from rocksmith_cdlc_generator import adaptive_packager as m
from rocksmith_cdlc_generator import build_presentation,timing_review,waveform_cache,ffmpeg,reviewed_export_events
from rocksmith_cdlc_generator.adaptive_preview import preview_arrangement
from rocksmith_cdlc_generator.cli import build_parser
from rocksmith_cdlc_generator.hashing import sha256_file
from rocksmith_cdlc_generator.psarc_inspection import PsarcContentInspection
from tests.test_adaptive_harmony import arrangement,note
from tests.test_guitar_rocksmith_xml import _manifest,_tempo
from tests.test_build_staging import _write_valid_psarc


def ready(tmp_path,monkeypatch,mode="Cowboy chords"):
    source=arrangement([note(i,p,start=1.0,duration=0.5) for i,p in enumerate((48,52,55))],[(0,1,2)])
    monkeypatch.setattr(reviewed_export_events,"reviewed_export_arrangement",lambda *args:source)
    project=tmp_path/"project"
    manifest=_manifest(project).model_copy(update={"source_sha256":source.recording_sha256})
    manifest.save(project)
    tempo=project/"tempo.json"
    tempo.write_text(_tempo().model_dump_json())
    audio=project/"original.wav";audio.write_bytes(b"synthetic fixture")
    cover=project/"cover.png";cover.write_bytes(b"synthetic fixture")
    presentation=build_presentation.BuildPresentation(album_name="Fixture",year=2020,
        cover_path=cover.name,cover_sha256=sha256_file(cover))
    monkeypatch.setattr(timing_review,"authoritative_tempo_map_path",lambda _:tempo)
    monkeypatch.setattr(waveform_cache,"normalized_audio_path",lambda _:audio)
    monkeypatch.setattr(build_presentation,"load_build_presentation",lambda _:presentation)
    monkeypatch.setattr(ffmpeg,"create_preview_audio",lambda src,dst,**kw:shutil.copyfile(src,dst))
    checks=[]
    monkeypatch.setattr(m,"require_configured_arrangements_ready",lambda p:checks.append(p))
    binary=tmp_path/"cdlc-pack.exe";binary.write_bytes(b"local fixture")
    bridge=tmp_path/"bridge.exe";bridge.write_bytes(b"local bridge fixture")
    preview=preview_arrangement(source,mode=mode).model_copy(update={"tempo_map_sha256":sha256_file(tempo)})
    return preview,project,binary,bridge,checks


def mock_package(monkeypatch,*,change=None,mutate=False,exit_code=0,stdout="OK"):
    def run(cmd,**kwargs):
        output=Path(cmd[cmd.index("--salida")+1])
        _write_valid_psarc(output/"variant_p.psarc")
        if mutate:
            (output.parent/"original.wav").write_bytes(b"changed")
        return SimpleNamespace(returncode=exit_code,stdout=stdout,stderr="")
    def inspect(package,**kwargs):
        role="bass" if (package.parent.parent/"arr_bass_RS2.xml").is_file() else "rhythm"
        return PsarcContentInspection(entry_count=6,entries=["chart","json","wem","bnk","xblock","dds"],
            lead_sng=[],rhythm_sng=["chart"] if role=="rhythm" else [],
            bass_sng=["chart"] if role=="bass" else [],manifests=["json"],audio_wem=["wem"],
            sound_banks=["bnk"],xblocks=["xblock"],album_art=["dds"])
    def decode(package,**kwargs):
        xml=next(package.parent.parent.glob("arr_*_RS2.xml"))
        chart=m.parse_library_chart(xml,package_sha256=sha256_file(package))
        return change(chart) if change else chart
    monkeypatch.setattr(m.subprocess,"run",run)
    monkeypatch.setattr(m,"inspect_psarc_content",inspect)
    monkeypatch.setattr(m,"_decode_package_chart",decode)


def build(tmp_path,fixture):
    preview,project,binary,bridge,checks=fixture
    return m.build_adaptive_psarc(preview,project,output_root=tmp_path/"private",
                                 packager=binary,expected_packager_sha256=sha256_file(binary),
                                 bridge_path=bridge)


@pytest.mark.parametrize("mode",["Cowboy chords","Bass roots","CAGED rhythm","Bass chord tones"])
def test_candidate_build_and_readback(tmp_path,monkeypatch,mode):
    fixture=ready(tmp_path,monkeypatch,mode)
    mock_package(monkeypatch)
    receipt=build(tmp_path,fixture)
    result=json.loads(receipt.read_text())
    assert result["status"]=="PASS" and result["chart_readback"]=="PASS"
    assert not result["gameplay_verified"] and not result["safe_for_manual_installation"]
    assert sha256_file(receipt.parent/result["package"])==result["package_sha256"]
    assert len(fixture[-1])==2
    assert not (fixture[1]/"build").exists()


@pytest.mark.parametrize("change",[
    lambda c:c.model_copy(update={"beat_times":tuple(t+0.5 for t in c.beat_times)}),
    lambda c:c.model_copy(update={"chords":()}),
    lambda c:c.model_copy(update={"capo":c.capo+1}),
    lambda c:c.model_copy(update={"chords":(c.chords[0].model_copy(update={
        "members":(c.chords[0].members[0].model_copy(update={"midi":99}),*c.chords[0].members[1:])}),)}),
])
def test_readback_content_difference_fails(tmp_path,monkeypatch,change):
    fixture=ready(tmp_path,monkeypatch)
    mock_package(monkeypatch,change=change)
    with pytest.raises(ValueError,match="packaged"):
        build(tmp_path,fixture)
    assert not list((tmp_path/"private").rglob("adaptive_package_receipt.json"))


def test_mutated_input_never_passes(tmp_path,monkeypatch):
    fixture=ready(tmp_path,monkeypatch)
    mock_package(monkeypatch,mutate=True)
    with pytest.raises(ValueError,match="changed"):
        build(tmp_path,fixture)


@pytest.mark.parametrize("exit_code,stdout",[(1,""),(0,"VERIF error=bad SNG")])
def test_failed_packager_never_passes(tmp_path,monkeypatch,exit_code,stdout):
    fixture=ready(tmp_path,monkeypatch)
    mock_package(monkeypatch,exit_code=exit_code,stdout=stdout)
    with pytest.raises(RuntimeError,match="packager failed"):
        build(tmp_path,fixture)


def test_cli_requires_explicit_pin():
    args=build_parser().parse_args(["build-adaptive-psarc","project","--mode","Cowboy chords",
        "--output","out","--packager","pack.exe","--packager-sha256","a"*64])
    assert args.source_role=="rhythm" and args.packager_sha256=="a"*64

def test_bridge_decodes_only_inside_private_temp(tmp_path,monkeypatch):
    from tests.test_adaptive_library_charts import xml
    package=tmp_path/"built_p.psarc";_write_valid_psarc(package)
    bridge=tmp_path/"bridge.exe";bridge.write_bytes(b"fixture")
    dirs=[]
    def run(command,**kwargs):
        assert command[:3]==[str(bridge),"charts",str(package)]
        directory=Path(command[-1]);dirs.append(directory)
        path=directory/"rhythm.xml";path.write_text(xml(),encoding="utf-8")
        return SimpleNamespace(stdout=json.dumps({"chartXmlPaths":[str(path)]}))
    monkeypatch.setattr(m.subprocess,"run",run)
    chart=m._decode_package_chart(package,bridge=bridge,private_root=tmp_path)
    assert chart.role=="rhythm" and chart.package_sha256==sha256_file(package)
    assert not dirs[0].exists()
    outside=tmp_path/"outside.xml";outside.write_text(xml(),encoding="utf-8")
    monkeypatch.setattr(m.subprocess,"run",lambda *a,**kw:
        SimpleNamespace(stdout=json.dumps({"chartXmlPaths":[str(outside)]})))
    with pytest.raises(ValueError,match="escaped"):
        m._decode_package_chart(package,bridge=bridge,private_root=tmp_path)


def test_source_gate_is_not_bypassed(tmp_path,monkeypatch):
    fixture=ready(tmp_path,monkeypatch)
    def gate(_):
        raise ValueError("existing source validation failed")
    monkeypatch.setattr(m,"require_configured_arrangements_ready",gate)
    with pytest.raises(ValueError,match="existing source validation"):
        build(tmp_path,fixture)
    assert not (tmp_path/"private").exists()


def test_pin_mismatch_never_launches(tmp_path,monkeypatch):
    preview,project,binary,bridge,_=ready(tmp_path,monkeypatch)
    with pytest.raises(ValueError,match="hash mismatch"):
        m.build_adaptive_psarc(preview,project,output_root=tmp_path/"private",
            packager=binary,expected_packager_sha256="a"*64,bridge_path=bridge)
    assert not (tmp_path/"private").exists()

def test_suite_isolated_four_editions_and_failure_report(tmp_path,monkeypatch):
    from rocksmith_cdlc_generator import adaptive_preview
    seen=[]
    def preview(project,*,source_role,mode,capo,low_fret,max_fret):
        assert (low_fret,max_fret)==(5,12)
        assert capo==(2 if mode=="Cowboy chords" else None)
        return SimpleNamespace(mode=mode,draft=SimpleNamespace(blocker=None))
    def build_variant(candidate,project,*,output_root,**kwargs):
        seen.append(candidate.mode)
        if candidate.mode=="CAGED rhythm":
            raise ValueError("candidate unavailable")
        folder=output_root/candidate.mode.replace(" ","-")
        folder.mkdir()
        receipt=folder/"adaptive_package_receipt.json"
        receipt.write_text(json.dumps({"variant_id":candidate.mode,"package_sha256":"a"*64}))
        return receipt
    monkeypatch.setattr(adaptive_preview,"preview_project",preview)
    monkeypatch.setattr(m,"build_adaptive_psarc",build_variant)
    result=m.build_adaptive_suite(tmp_path/"project",output_root=tmp_path/"out",
        packager=tmp_path/"pack.exe",expected_packager_sha256="b"*64,
        capo=2,low_fret=5,max_fret=12)
    report=json.loads(result.read_text())
    assert seen==["Cowboy chords","CAGED rhythm","Bass roots","Bass chord tones"]
    assert report["status"]=="FAIL" and report["package_readback_pass_count"]==3
    assert not report["gameplay_verified"]
    assert report["results"][1]["detail"]=="candidate unavailable"
    args=build_parser().parse_args(["build-adaptive-psarc","project","--suite","--output","out",
        "--packager","pack.exe","--packager-sha256","a"*64])
    assert args.suite and args.mode is None

def test_beat_map_change_during_build_rejects_receipt(tmp_path,monkeypatch):
    fixture=ready(tmp_path,monkeypatch)
    def change(chart):
        (fixture[1]/"tempo.json").write_text("updated tempo revision")
        return chart
    mock_package(monkeypatch,change=change)
    with pytest.raises(ValueError,match="beat map changed"):
        build(tmp_path,fixture)
    assert not list((tmp_path/"private").rglob("adaptive_package_receipt.json"))


def test_grid_diagnostic_does_not_relax_qualification(tmp_path,monkeypatch):
    fixture=ready(tmp_path,monkeypatch)
    mock_package(monkeypatch,change=lambda c:c.model_copy(update={
        "beat_times":(*c.beat_times[:-1],c.beat_times[-1]+0.02)}))
    with pytest.raises(ValueError,match="first difference index"):
        build(tmp_path,fixture)
    assert not list((tmp_path/"private").rglob("adaptive_package_receipt.json"))
