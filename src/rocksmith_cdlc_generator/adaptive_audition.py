"""Short, private synthetic audition of a generated arrangement."""
from __future__ import annotations

from array import array
from dataclasses import dataclass
from math import exp, isfinite, pi, sin
from threading import Event

from .adaptive_arrangement import AdaptiveDraft
from .adaptive_guitar import voicing_pitches


@dataclass(frozen=True)
class AuditionClip:
    start_seconds: float
    sample_rate: int
    pcm: bytes


def render_candidate(draft: AdaptiveDraft, *, seconds: float=15.0,
                     sample_rate: int=44100) -> AuditionClip:
    """Render a simple pitch reference, not a guitar amplifier or original audio."""
    if draft.blocker or not isfinite(seconds) or not 0<seconds<=30:
        raise ValueError("unavailable candidate or invalid audition duration")
    if type(sample_rate) is not int or not 8000<=sample_rate<=48000:
        raise ValueError("invalid audition sample rate")
    notes=[]
    for event in draft.guitar:
        notes.extend((event.start_seconds,event.end_seconds,midi)
                     for midi in voicing_pitches(event.voicing))
    notes.extend((e.start_seconds,e.end_seconds,e.midi)
                 for e in (*draft.guitar_notes,*draft.bass))
    if not notes or any(not isfinite(a) or not isfinite(b) or not 0<=a<b
                        or not 0<=midi<=127 for a,b,midi in notes):
        raise ValueError("invalid candidate events")
    start=min(a for a,b,midi in notes)
    frames=max(1,round(min(seconds,max(b for a,b,midi in notes)-start)*sample_rate))
    mix=array("f",[0.0])*frames
    count=0
    work=0
    for a,b,midi in notes:
        lo=max(0,round((a-start)*sample_rate))
        hi=min(frames,round((b-start)*sample_rate))
        if hi<=lo:
            continue
        count+=1
        work+=hi-lo
        if count>3000 or work>frames*16:
            raise ValueError("audition exceeds bounded note density")
        omega=2*pi*440*2**((midi-69)/12)/sample_rate
        for i in range(lo,hi):
            j=i-lo
            envelope=min(1.0,j/max(1,sample_rate*0.005),
                         (hi-i)/max(1,sample_rate*0.02))*exp(-1.8*j/sample_rate)
            mix[i]+=0.10*envelope*(sin(omega*j)+0.22*sin(2*omega*j))
    # Consistent low-volume ceiling, not normalization to full scale.
    pcm=array("h",(round(max(-0.65,min(0.65,x))*32767) for x in mix))
    return AuditionClip(start,sample_rate,pcm.tobytes())


def play_candidate(clip: AuditionClip, stop: Event) -> None:
    """Play through a dedicated stream; do not change application audio settings."""
    from .audio_output import _sounddevice,list_output_devices,preferred_output_device
    sd=_sounddevice()
    device=preferred_output_device(list_output_devices())
    if device is None:
        raise RuntimeError("no output audio device")
    if stop.is_set():
        return
    with sd.RawOutputStream(samplerate=clip.sample_rate,channels=1,dtype="int16",
                            device=device.index) as stream:
        for i in range(0,len(clip.pcm),2048):
            if stop.is_set():
                break
            stream.write(clip.pcm[i:i+2048])

def mix_project_backing(clip: AuditionClip, project_dir, *, recording_sha256: str,
                        backing_gain: float=0.65, candidate_gain: float=0.5) -> AuditionClip:
    """Audition the original normalized recording at the exact candidate start.

    This is a read-only listening mix; no separation, alignment or file writes.
    """
    import wave
    from pathlib import Path
    from .models import ProjectManifest
    from .waveform_cache import normalized_audio_path
    if not all(isfinite(g) and 0<=g<=1 for g in (backing_gain,candidate_gain)):
        raise ValueError("invalid audition gain")
    if not isfinite(clip.start_seconds) or clip.start_seconds<0 or len(clip.pcm)%2:
        raise ValueError("invalid candidate clip")
    project=Path(project_dir).resolve()
    manifest=ProjectManifest.load(project)
    if manifest.source_sha256!=recording_sha256:
        raise ValueError("candidate belongs to a different recording")
    path=normalized_audio_path(project)
    with wave.open(str(path),"rb") as audio:
        rate=audio.getframerate()
        channels=audio.getnchannels()
        if (rate!=clip.sample_rate or channels not in (1,2)
                or audio.getsampwidth()!=2 or audio.getcomptype()!="NONE"):
            raise ValueError("audition requires matching normalized PCM geometry")
        start=round(clip.start_seconds*rate)
        count=len(clip.pcm)//2
        if start+count>audio.getnframes():
            raise ValueError("audition exceeds original audio duration")
        audio.setpos(start)
        backing=array("h")
        backing.frombytes(audio.readframes(count))
    if len(backing)!=count*channels:
        raise ValueError("incomplete backing audio read")
    candidate=array("h")
    candidate.frombytes(clip.pcm)
    mixed=array("h")
    for i,value in enumerate(candidate):
        original=sum(backing[i*channels+j] for j in range(channels))/channels
        combined=round(backing_gain*original+candidate_gain*value)
        mixed.append(max(-32768,min(32767,combined)))
    return AuditionClip(clip.start_seconds,clip.sample_rate,mixed.tobytes())
