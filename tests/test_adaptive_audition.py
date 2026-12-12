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
