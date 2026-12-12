from array import array
from threading import Event
import pytest
from rocksmith_cdlc_generator.adaptive_arrangement import AdaptiveDraft,BassEvent
from rocksmith_cdlc_generator.adaptive_audition import render_candidate,play_candidate


def draft():
    return AdaptiveDraft(timeline_id="fixture",bass=(
        BassEvent(start_seconds=3.0,end_seconds=3.25,string=0,fret=0,midi=28,source_id="a"),
        BassEvent(start_seconds=3.5,end_seconds=3.75,string=0,fret=2,midi=30,source_id="b")))


def test_synthetic_audition_keeps_rest_and_is_bounded():
    d=draft()
    before=d.model_dump_json()
    clip=render_candidate(d,sample_rate=8000)
    samples=array("h")
    samples.frombytes(clip.pcm)
    assert clip.start_seconds==3.0 and len(samples)==6000
    assert any(samples[:2000]) and not any(samples[2000:4000]) and any(samples[4000:])
    assert max(map(abs,samples))<=round(0.65*32767)
    assert d.model_dump_json()==before
    assert len(render_candidate(d,seconds=0.2,sample_rate=8000).pcm)==3200


def test_blocked_draft_cannot_play():
    with pytest.raises(ValueError):
        render_candidate(AdaptiveDraft(timeline_id="fixture",blocker="unavailable"))


def test_playback_uses_dedicated_device_and_stops(monkeypatch):
    from types import SimpleNamespace
    from rocksmith_cdlc_generator import audio_output
    stop=Event()
    writes=[]
    class Stream:
        def __init__(self,**kwargs):
            assert kwargs==dict(samplerate=8000,channels=1,dtype="int16",device=7)
        def __enter__(self): return self
        def __exit__(self,*args): pass
        def write(self,chunk):
            writes.append(chunk)
            stop.set()
    monkeypatch.setattr(audio_output,"_sounddevice",lambda:SimpleNamespace(RawOutputStream=Stream))
    monkeypatch.setattr(audio_output,"list_output_devices",lambda:[])
    monkeypatch.setattr(audio_output,"preferred_output_device",lambda _:SimpleNamespace(index=7))
    play_candidate(render_candidate(draft(),sample_rate=8000),stop)
    assert len(writes)==1 and len(writes[0])==2048

def test_original_backing_uses_clip_recording_offset(tmp_path,monkeypatch):
    import wave
    from rocksmith_cdlc_generator import waveform_cache
    from rocksmith_cdlc_generator.adaptive_audition import AuditionClip,mix_project_backing
    from tests.test_guitar_rocksmith_xml import _manifest
    project=tmp_path/"project"
    manifest=_manifest(project)
    manifest.save(project)
    path=project/"original.wav"
    with wave.open(str(path),"wb") as out:
        out.setnchannels(2)
        out.setsampwidth(2)
        out.setframerate(8000)
        out.writeframes(array("h",[100,300]*8000+[1000,3000]*8000).tobytes())
    monkeypatch.setattr(waveform_cache,"normalized_audio_path",lambda _:path)
    clip=AuditionClip(1.0,8000,array("h",[1000]*32).tobytes())
    mixed=mix_project_backing(clip,project,recording_sha256=manifest.source_sha256,
                              backing_gain=0.5,candidate_gain=0.5)
    samples=array("h")
    samples.frombytes(mixed.pcm)
    assert list(samples)==[1500]*32
    assert mixed.start_seconds==1.0 and mixed.sample_rate==8000
    with pytest.raises(ValueError,match="different recording"):
        mix_project_backing(clip,project,recording_sha256="b"*64)
