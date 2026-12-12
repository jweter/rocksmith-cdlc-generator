import json
import pytest
import mido
from rocksmith_cdlc_generator.adaptive_arrangement import AdaptiveDraft,BassEvent,GuitarEvent,GuitarVoicing,GuitarNoteEvent
from rocksmith_cdlc_generator.adaptive_midi import candidate_midi,stage_candidate_midi
from rocksmith_cdlc_generator.hashing import sha256_file

def test_recording_clock_chords_and_riffs(tmp_path):
    d=AdaptiveDraft(timeline_id="fixture",
        guitar=(GuitarEvent(start_seconds=2.0,end_seconds=2.5,source_id="chord",
                           voicing=GuitarVoicing(frets=(-1,3,2,0,1,0),capo=2)),),
        guitar_notes=(GuitarNoteEvent(start_seconds=3.0,end_seconds=3.25,midi=66,string=5,fret=0,source_id="riff"),),
        guitar_capo=2)
    before=d.model_dump_json()
    p=stage_candidate_midi(d,output_root=tmp_path/"out",protected_root=tmp_path/"source")
    seen=[];seconds=0
    for message in mido.MidiFile(p):
        seconds+=message.time
        if message.type=="note_on":
            seen.append((seconds,message.note))
    assert seen==[(2.0,50),(2.0,54),(2.0,57),(2.0,62),(2.0,66),(3.0,66)]
    assert d.model_dump_json()==before
    r=json.loads((p.parent/"midi_receipt.json").read_text())
    assert r["midi_sha256"]==sha256_file(p) and not r["tempo_map_preserved"] and not r["package_ready"]
    with pytest.raises(ValueError,match="separate"):
        stage_candidate_midi(d,output_root=tmp_path/"source"/"output",protected_root=tmp_path/"source")

def test_retrigger_same_pitch_off_before_on():
    d=AdaptiveDraft(timeline_id="fixture",bass=tuple(
        BassEvent(start_seconds=a,end_seconds=b,midi=40,string=0,fret=12,source_id=str(i))
        for i,(a,b) in enumerate([(0.0,0.5),(0.5,1.0)])))
    track=candidate_midi(d).tracks[1]
    assert [(m.type,m.time) for m in track if not m.is_meta and m.type!="program_change"]==[
        ("note_on",0),("note_off",960),("note_on",0),("note_off",960)]

def test_overlapping_same_pitch_rejected():
    d=AdaptiveDraft(timeline_id="fixture",bass=tuple(
        BassEvent(start_seconds=a,end_seconds=b,midi=40,string=0,fret=12,source_id=str(i))
        for i,(a,b) in enumerate([(0.0,0.6),(0.5,1.0)])))
    with pytest.raises(ValueError,match="overlapping"):
        candidate_midi(d)

def test_blocked_or_empty_rejected():
    for d in (AdaptiveDraft(timeline_id="fixture"),AdaptiveDraft(timeline_id="fixture",blocker="bad")):
        with pytest.raises(ValueError):
            candidate_midi(d)


def test_custom_library_root_protected(tmp_path,monkeypatch):
    from rocksmith_cdlc_generator.install_write_guard import GameInstallWriteError
    monkeypatch.delenv("ROCKSMITH_INSTALL_DIR",raising=False)
    library=tmp_path/"CustomMusicInstall"
    library.mkdir()
    d=AdaptiveDraft(timeline_id="fixture",bass=(BassEvent(start_seconds=0.0,end_seconds=0.5,
        midi=40,string=0,fret=12,source_id="a"),))
    for path in (library,library/"dlc"):
        with pytest.raises(GameInstallWriteError):
            stage_candidate_midi(d,output_root=path,protected_root=tmp_path/"project",library_root=library)
    assert not list(library.iterdir())
    assert stage_candidate_midi(d,output_root=tmp_path/"out",protected_root=tmp_path/"project",library_root=library).is_file()
