from pathlib import Path
import json
import pytest

from rocksmith_cdlc_generator.adaptive_native_preview import library_preview
from rocksmith_cdlc_generator.adaptive_export import render_adaptive_xml,stage_candidate_xml
from rocksmith_cdlc_generator.adaptive_guitar import voicing_pitches
from tests.test_adaptive_library_charts import parse,xml
from tests.test_guitar_rocksmith_xml import _manifest,_tempo


def mixed(tmp_path):
    chart=parse(tmp_path,xml().replace('sustain="0"','sustain="0.125"'))
    p=library_preview(chart,mode="Cowboy chords + riffs",capo=0,max_fret=12)
    assert p.draft.blocker is None
    return p


def test_mixed_preserves_chord_and_riff(tmp_path):
    p=mixed(tmp_path)
    assert len(p.draft.guitar)==len(p.draft.guitar_notes)==1
    e=p.draft.guitar_notes[0]
    assert (e.start_seconds,e.end_seconds,e.midi)==(2.0,2.125,64)
    assert not any("omitted" in n for n in p.notices)
    assert {m%12 for m in voicing_pitches(p.draft.guitar[0].voicing)}=={0,4,7}


def test_mixed_xml_private_identity_and_roundtrip(tmp_path):
    p=mixed(tmp_path)
    project=tmp_path/"project"
    manifest=_manifest(project)
    tempo=_tempo()
    role,root,identity=render_adaptive_xml(p,manifest,tempo)
    assert role=="rhythm" and root.findtext("title").endswith("[Cowboy chords + riffs]")
    assert root.find("levels/level/chords/chord").attrib["time"]=="1.000"
    assert root.find("levels/level/notes/note").attrib["time"]=="2.000"
    assert manifest.title=="Test Song"
    path=stage_candidate_xml(p,manifest,tempo,output_root=tmp_path/"out",protected_root=project)
    report=json.loads((path.parent/"adaptive_export.json").read_text())
    assert report["variant_id"]==identity and report["candidate_only"] and not report["package_ready"]
    from rocksmith_cdlc_generator.install_write_guard import GameInstallWriteError
    with pytest.raises(GameInstallWriteError):
        stage_candidate_xml(p,manifest,tempo,output_root=tmp_path/"Rocksmith2014"/"dlc",protected_root=project)
    imported=parse_roundtrip(path)
    assert imported.notes[0].midi==64
    assert {n.midi%12 for n in imported.chords[0].members}=={0,4,7}
    with pytest.raises(ValueError,match="overlap"):
        stage_candidate_xml(p,manifest,tempo,output_root=project/"out",protected_root=project)


def parse_roundtrip(path):
    from rocksmith_cdlc_generator.adaptive_library_charts import parse_library_chart
    return parse_library_chart(path,package_sha256="a"*64)


def test_bass_xml_and_invalid_pitch(tmp_path):
    chart=parse(tmp_path,xml())
    p=library_preview(chart,mode="Bass roots")
    role,root,_=render_adaptive_xml(p,_manifest(tmp_path/"project"),_tempo())
    assert role=="bass" and root.findtext("arrangement")=="Bass"
    e=p.draft.bass[0].model_copy(update=dict(midi=127))
    bad=p.model_copy(update=dict(draft=p.draft.model_copy(update=dict(bass=(e,)))))
    with pytest.raises(ValueError,match="position"):
        render_adaptive_xml(bad,_manifest(tmp_path/"project"),_tempo())

def test_project_dlcbuilder_variant_ids_and_asset_binding(tmp_path,monkeypatch):
    import shutil
    from rocksmith_cdlc_generator import build_presentation,timing_review,waveform_cache,ffmpeg
    from rocksmith_cdlc_generator.hashing import sha256_file
    from rocksmith_cdlc_generator.adaptive_export import prepare_adaptive_dlcbuilder
    from rocksmith_cdlc_generator import reviewed_export_events
    from rocksmith_cdlc_generator.adaptive_preview import preview_arrangement
    from tests.test_adaptive_harmony import arrangement,note
    source=arrangement([note(i,m,start=1.0,duration=0.5) for i,m in enumerate((48,52,55))],[(0,1,2)])
    monkeypatch.setattr(reviewed_export_events,"reviewed_export_arrangement",lambda *args:source)
    p=preview_arrangement(source,mode="Cowboy chords")
    project=tmp_path/"project"
    manifest=_manifest(project).model_copy(update={"source_sha256":source.recording_sha256})
    manifest.save(project)
    tempo=project/"tempo.json"
    tempo.write_text(_tempo().model_dump_json())
    audio=project/"original.wav"
    audio.write_bytes(b"synthetic audio fixture")
    cover=project/"cover.png"
    cover.write_bytes(b"synthetic cover fixture")
    p=p.model_copy(update=dict(source_kind="reviewed_project",recording_sha256=manifest.source_sha256,
                               tempo_map_sha256=sha256_file(tempo)))
    pres=build_presentation.BuildPresentation(album_name="Fixture",year=2020,
        cover_path=cover.name,cover_sha256=sha256_file(cover))
    monkeypatch.setattr(timing_review,"authoritative_tempo_map_path",lambda _:tempo)
    monkeypatch.setattr(waveform_cache,"normalized_audio_path",lambda _:audio)
    monkeypatch.setattr(build_presentation,"load_build_presentation",lambda _:pres)
    monkeypatch.setattr(ffmpeg,"create_preview_audio",lambda src,dst,**kw:shutil.copyfile(src,dst))
    out=prepare_adaptive_dlcbuilder(p,project,output_root=tmp_path/"out")
    payload=json.loads(out.read_text())
    fields=payload["Arrangements"][0]["Fields"][0]
    assert payload["DLCKey"].startswith("adaptive") and fields["PersistentID"]
    assert payload["Title"]["Value"].endswith("[Cowboy chords]")
    receipt=json.loads((out.parent/"adaptive_export.json").read_text())
    assert not receipt["package_ready"] and receipt["original_audio_sha256"]==sha256_file(audio)
    assert all(sha256_file(out.parent/a["file"])==a["sha256"] for a in receipt["assets"])
    assert (project/"project.json").is_file() and not (project/"build").exists()
    bad=p.model_copy(update=dict(recording_sha256="d"*64))
    with pytest.raises(ValueError,match="does not belong"):
        prepare_adaptive_dlcbuilder(bad,project,output_root=tmp_path/"out")


    # Editing the reviewed source is distinct from changing the audio beat map.
    changed=source.model_copy(update={"source_output_sha256":"e"*64})
    monkeypatch.setattr(reviewed_export_events,"reviewed_export_arrangement",lambda *args:changed)
    with pytest.raises(ValueError,match="source changed"):
        prepare_adaptive_dlcbuilder(p,project,output_root=tmp_path/"out")


@pytest.mark.parametrize("mode",["Cowboy chords","CAGED rhythm","Bass roots","Bass chord tones"])
def test_generated_anchors_cover_adaptive_attacks(tmp_path,mode):
    p=library_preview(parse(tmp_path,xml()),mode=mode)
    _,root,_=render_adaptive_xml(p,_manifest(tmp_path/"project"),_tempo())
    anchors=root.findall("levels/level/anchors/anchor")
    assert anchors and int(root.find("levels/level/anchors").get("count"))==len(anchors)
    attacks=[(e.start_seconds,e.voicing.frets,e.voicing.capo) for e in p.draft.guitar]
    attacks += [(e.start_seconds,(e.fret,),0) for e in p.draft.bass]
    for time,frets,capo in attacks:
        a=next(a for a in reversed(anchors) if float(a.get("time"))<=time+0.0005)
        low,width=int(a.get("fret")),float(a.get("width"))
        assert all(low<=f+capo<low+width for f in frets if f>0)
