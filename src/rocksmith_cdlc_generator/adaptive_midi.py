"""Private Standard MIDI handoff for adaptive learning arrangements.

Use a fixed transport tempo to preserve recording-clock seconds, not to
claim the song is 120 BPM. A DAW may import the MIDI for instrument rendering;
this never changes the reviewed arrangement or grants export authority.
"""
from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from math import isfinite
from pathlib import Path
from tempfile import mkdtemp

import mido

from .adaptive_arrangement import AdaptiveDraft
from .adaptive_guitar import voicing_pitches
from .hashing import sha256_file
from .install_write_guard import assert_not_in_game_install

TICKS_PER_BEAT = 960
TEMPO = 500_000


def candidate_midi(draft: AdaptiveDraft) -> mido.MidiFile:
    if draft.blocker or not draft.timeline_id:
        raise ValueError("successful candidate required")
    # MIDI channels distinguish guitar and bass. Duplicate pitches in a
    # guitar chord are one sounding MIDI key; MIDI cannot express strings.
    events = defaultdict(set)
    for chord in draft.guitar:
        for pitch in voicing_pitches(chord.voicing):
            events[0].add((chord.start_seconds,chord.end_seconds,pitch))
    for channel,notes in ((0,draft.guitar_notes),(1,draft.bass)):
        for n in notes:
            events[channel].add((n.start_seconds,n.end_seconds,n.midi))
    if not events or not any(events.values()):
        raise ValueError("empty candidate")
    midi=mido.MidiFile(type=1,ticks_per_beat=TICKS_PER_BEAT)
    conductor=midi.add_track("Recording-clock transport (fixed 120 BPM)")
    conductor.append(mido.MetaMessage("set_tempo",tempo=TEMPO,time=0))
    for channel,notes in sorted(events.items()):
        track=midi.add_track("Adaptive guitar" if channel==0 else "Adaptive bass")
        track.append(mido.Message("program_change",channel=channel,program=25 if channel==0 else 33,time=0))
        last_end={}
        messages=[]
        for start,end,pitch in sorted(notes):
            if (not isfinite(start) or not isfinite(end) or not 0<=start<end<=86400
                    or not 0<=pitch<=127):
                raise ValueError("invalid MIDI candidate event")
            a=round(mido.second2tick(start,TICKS_PER_BEAT,TEMPO))
            b=round(mido.second2tick(end,TICKS_PER_BEAT,TEMPO))
            if b<=a:
                raise ValueError("candidate event collapses at MIDI resolution")
            if a<last_end.get(pitch,-1):
                raise ValueError("overlapping identical MIDI pitch cannot be represented safely")
            last_end[pitch]=b
            messages.extend(((a,1,pitch),(b,0,pitch)))
        previous=0
        for tick,on,pitch in sorted(messages):
            track.append(mido.Message("note_on" if on else "note_off",channel=channel,
                                      note=pitch,velocity=80 if on else 0,time=tick-previous))
            previous=tick
    return midi


def stage_candidate_midi(draft: AdaptiveDraft, *, output_root: Path,
                         protected_root: Path, library_root: Path | None = None) -> Path:
    """Create a separate DAW candidate and hash-bound local receipt."""
    assert_not_in_game_install(output_root)
    if library_root is not None:
        assert_not_in_game_install(output_root, protected_roots=(library_root,))
    output=output_root.expanduser().resolve()
    protected=protected_root.expanduser().resolve()
    if output==protected or output.is_relative_to(protected) or protected.is_relative_to(output):
        raise ValueError("MIDI output must be separate from source")
    midi=candidate_midi(draft)
    output.mkdir(parents=True,exist_ok=True)
    folder=Path(mkdtemp(prefix="adaptive-midi-",dir=output))
    assert_not_in_game_install(folder)
    if library_root is not None:
        assert_not_in_game_install(folder, protected_roots=(library_root,))
    path=folder/"candidate.mid"
    midi.save(path)
    receipt={"schema_version":1,"candidate_only":True,"timeline_id":draft.timeline_id,
             "candidate_sha256":hashlib.sha256(draft.model_dump_json().encode()).hexdigest(),
             "midi_sha256":sha256_file(path),"transport_bpm":120,"ticks_per_beat":TICKS_PER_BEAT,
             "tempo_map_preserved":False,"original_recording_modified":False,
             "package_ready":False}
    (folder/"midi_receipt.json").write_text(json.dumps(receipt,indent=2),encoding="utf-8")
    return path
