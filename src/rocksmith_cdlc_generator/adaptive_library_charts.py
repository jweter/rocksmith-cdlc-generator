"""Private, recording-clock chart inventory for existing Rocksmith songs.

Keep the package's exact attacks, sustain values and explicit chord membership.
No timing solver, inferred sustain, source promotion or package writer.
"""
from __future__ import annotations

import json
import subprocess
from math import isfinite
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal
from xml.etree import ElementTree as ET

from pydantic import BaseModel, ConfigDict, Field

from .adaptive_library import AdaptiveLibraryCandidate, inspect_library_candidate
from .local_psarc_workspace import sha256_file
from .psarc_import import PsarcImportError, _note_techniques
from .psarc_inspection import _inspect_command, default_bridge_path

Role = Literal["lead", "rhythm", "bass"]


class LibraryNote(BaseModel):
    model_config = ConfigDict(frozen=True, allow_inf_nan=False)
    time: float = Field(ge=0)
    sustain: float | None = Field(default=None, ge=0)
    string: int = Field(ge=0, le=5)
    fret: int = Field(ge=0, le=24)
    midi: int = Field(ge=0, le=127)
    techniques: tuple[str, ...] = ()


class LibraryChord(BaseModel):
    model_config = ConfigDict(frozen=True, allow_inf_nan=False)
    time: float = Field(ge=0)
    sustain: float | None = Field(default=None, ge=0)
    template_index: int = Field(ge=0)
    members: tuple[LibraryNote, ...]
    techniques: tuple[str, ...] = ()


class LibraryChart(BaseModel):
    model_config = ConfigDict(frozen=True, allow_inf_nan=False)
    role: Role
    package_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    chart_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    tuning_midi: tuple[int, ...]
    capo: int = Field(ge=0, le=24)
    beat_times: tuple[float, ...]
    notes: tuple[LibraryNote, ...]
    chords: tuple[LibraryChord, ...]
    difficulty_selection: Literal["single_level","phrase_maximum"]
    # Chart attacks are native recording-clock facts, not newly approved
    # project source authority. Sustain omissions remain omissions.
    candidate_only: Literal[True] = True


def _time(value: str) -> float:
    result = float(value)
    if not isfinite(result) or result < 0:
        raise ValueError("nonfinite or negative chart timestamp/sustain")
    return result


def _optional_sustain(node: ET.Element) -> float | None:
    return _time(node.attrib["sustain"]) if "sustain" in node.attrib else None


def _selected_events(root: ET.Element) -> tuple[list[ET.Element], str]:
    levels = {}
    for level in root.findall("levels/level"):
        difficulty = int(level.attrib["difficulty"])
        if difficulty < 0 or difficulty in levels:
            raise ValueError("invalid or duplicate difficulty level")
        levels[difficulty] = level
    if not levels:
        raise ValueError("no difficulty levels")
    def events(level):
        return level.findall("notes/note") + level.findall("chords/chord")
    if len(levels) == 1:
        return events(next(iter(levels.values()))), "single_level"
    # Rocksmith difficulty is phrase-local: the globally highest level
    # can omit phrases whose maximum difficulty is lower.
    phrases = root.findall("phrases/phrase")
    iterations = root.findall("phraseIterations/phraseIteration")
    if not phrases or not iterations:
        raise ValueError("multiple levels without explicit phrase difficulty map")
    starts = [_time(i.attrib["time"]) for i in iterations]
    if any(b < a for a,b in zip(starts,starts[1:])):
        raise ValueError("unordered phrase iterations")
    result = []
    for i, iteration in enumerate(iterations):
        phrase_id = int(iteration.attrib["phraseId"])
        if not 0 <= phrase_id < len(phrases):
            raise ValueError("invalid phrase identity")
        difficulty = int(phrases[phrase_id].attrib["maxDifficulty"])
        if difficulty not in levels:
            raise ValueError("missing phrase maximum level")
        start = starts[i]
        end = starts[i+1] if i+1 < len(starts) else float("inf")
        # A zero-length opening phrase can precede the first playable phrase
        # at the same timestamp. Its half-open interval contains no events.
        if start==end:
            if i!=0 or difficulty!=0:
                raise ValueError("ambiguous zero-length phrase iteration")
            continue
        result.extend(e for e in events(levels[difficulty])
                      if start <= _time(e.attrib["time"]) < end)
    if any(_time(e.attrib["time"]) < starts[0] for level in levels.values() for e in events(level)):
        raise ValueError("event precedes first phrase iteration")
    return result, "phrase_maximum"


def parse_library_chart(xml_path: Path, *, package_sha256: str,
                        bridge_decoded: bool = False) -> LibraryChart:
    """Parse XML without changing recording timestamps.

    Authored RS2 XML uses capo-relative chordNote frets (EOF convention).
    The pinned SNG decoder instead reconstructs chordNote frets directly
    from absolute SNG template frets. Only its known output uses that lane.
    Single notes are unchanged by this distinction.
    """
    try:
        data = xml_path.read_bytes()
        root = ET.fromstring(data)
        role = (root.findtext("arrangement") or "").strip().lower()
        if role not in ("lead","rhythm","bass"):
            raise ValueError("unsupported chart role")
        standard = (28,33,38,43) if role == "bass" else (40,45,50,55,59,64)
        tuning = root.find("tuning")
        if tuning is None:
            raise ValueError("missing tuning")
        pitches = tuple(p+int(tuning.attrib[f"string{i}"]) for i,p in enumerate(standard))
        if any(not 0<=p<=127 for p in pitches):
            raise ValueError("invalid tuning pitch")
        capo = int(root.findtext("capo") or "0")
        if not 0<=capo<=24 or (role=="bass" and capo):
            raise ValueError("unsupported capo")
        beats = tuple(_time(b.attrib["time"]) for b in root.findall("ebeats/ebeat"))
        if len(beats)<2 or any(b<=a for a,b in zip(beats,beats[1:])):
            raise ValueError("invalid chart beat grid")
        templates = root.findall("chordTemplates/chordTemplate")
        def note(node, *, start=None, string=None, fret=None, inherited_sustain=None):
            time = _time(node.attrib["time"]) if "time" in node.attrib else start
            st = int(node.attrib["string"]) if "string" in node.attrib else string
            fr = int(node.attrib["fret"]) if "fret" in node.attrib else fret
            if time is None or st is None or fr is None or not 0<=st<len(pitches):
                raise ValueError("invalid note position")
            if not 0<=fr<=24 or fr+capo>24:
                raise ValueError("invalid note fret")
            sustain = _optional_sustain(node) if "sustain" in node.attrib else inherited_sustain
            return LibraryNote(time=time,sustain=sustain,string=st,fret=fr,
                               midi=pitches[st]+fr+capo,techniques=tuple(_note_techniques(node)))
        selected, selection = _selected_events(root)
        singles, chords = [], []
        for e in selected:
            if e.tag=="note":
                singles.append(note(e))
                continue
            idx = int(e.attrib["chordId"])
            if not 0<=idx<len(templates):
                raise ValueError("unknown chord template")
            start = _time(e.attrib["time"])
            sustain = _optional_sustain(e)
            # Existing audited exporter: template frets absolute, child
            # note frets capo-relative. Do not apply the capo twice.
            template = tuple(int(templates[idx].get(f"fret{i}","-1")) for i in range(len(pitches)))
            if any(f < -1 for f in template):
                raise ValueError("invalid chord template fret")
            children = {}
            for child in e.findall("chordNote"):
                st = int(child.attrib["string"])
                if st in children or not 0<=st<len(pitches) or template[st]<0:
                    raise ValueError("invalid or duplicate chord member")
                children[st]=child
            members=[]
            for st,f in enumerate(template):
                if f<0:
                    continue
                relative=f-capo
                child=children.get(st,ET.Element("chordNote"))
                if bridge_decoded and "fret" in child.attrib:
                    if int(child.attrib["fret"])!=f:
                        raise ValueError("decoded chord child disagrees with absolute template")
                    child=ET.fromstring(ET.tostring(child))
                    child.set("fret",str(relative))
                n=note(child,start=start,string=st,fret=relative,inherited_sustain=sustain)
                if n.string!=st or n.fret!=relative:
                    raise ValueError("chord child disagrees with template")
                members.append(n)
            if len(members)<2:
                raise ValueError("chord has fewer than two members")
            chords.append(LibraryChord(time=start,sustain=sustain,template_index=idx,
                         members=tuple(members),techniques=tuple(_note_techniques(e))))
        if not singles and not chords:
            raise ValueError("empty selected chart")
        import hashlib
        return LibraryChart(role=role,package_sha256=package_sha256,
            chart_sha256=hashlib.sha256(data).hexdigest(),tuning_midi=pitches,capo=capo,
            beat_times=beats,notes=tuple(sorted(singles,key=lambda n:(n.time,n.string))),
            chords=tuple(sorted(chords,key=lambda c:c.time)),difficulty_selection=selection)
    except (ValueError,KeyError,OSError,ET.ParseError) as exc:
        raise PsarcImportError(f"Invalid library chart: {exc}") from exc


def read_library_charts(source: Path, *, workspace_root: Path,rocksmith_root: Path,
                        bridge_path: Path | None=None) -> tuple[LibraryChart,...]:
    """Use the existing bridge on a verified private copy, never the live package."""
    candidate=inspect_library_candidate(source,workspace_root=workspace_root,
                                        rocksmith_root=rocksmith_root,bridge_path=bridge_path)
    return _read_private_charts(candidate,workspace_root=workspace_root,rocksmith_root=rocksmith_root,
                                bridge_path=bridge_path)


def _read_private_charts(candidate: AdaptiveLibraryCandidate, *,workspace_root: Path,
                         rocksmith_root: Path,bridge_path: Path | None=None) -> tuple[LibraryChart,...]:
    private=candidate.private_copy.resolve()
    workspace=workspace_root.expanduser().resolve()
    live=rocksmith_root.expanduser().resolve()
    if (workspace==live or workspace.is_relative_to(live) or live.is_relative_to(workspace)
            or not private.is_relative_to(workspace) or private.is_relative_to(live)):
        raise ValueError("chart extraction requires a separate private workspace")
    if sha256_file(private)!=candidate.source_sha256:
        raise ValueError("private package changed")
    bridge=bridge_path.resolve() if bridge_path is not None else default_bridge_path()
    command=_inspect_command(bridge,private)
    with TemporaryDirectory(prefix="adaptive-charts-",dir=workspace) as directory:
        staging=Path(directory).resolve()
        command[-2:]=["charts",str(private),str(staging)]
        try:
            proc=subprocess.run(command,check=True,capture_output=True,text=True)
            payload=json.loads(proc.stdout)
            paths=payload["chartXmlPaths"]
            if not isinstance(paths,list) or not paths:
                raise ValueError("bridge returned no chart paths")
            charts=[]
            for raw in paths:
                path=Path(raw).resolve()
                if not path.is_relative_to(staging) or path.suffix.lower()!=".xml":
                    raise ValueError("chart output escaped private staging")
                charts.append(parse_library_chart(path,package_sha256=candidate.source_sha256,bridge_decoded=True))
        except (subprocess.CalledProcessError,ValueError,KeyError,TypeError) as exc:
            raise PsarcImportError("Private chart conversion failed") from exc
        roles=tuple(c.role for c in charts)
        if len(set(roles))!=len(roles) or set(roles)!=set(candidate.available_roles):
            raise PsarcImportError("converted chart roles disagree with package inventory")
        if sha256_file(private)!=candidate.source_sha256:
            raise ValueError("private package changed during chart conversion")
        return tuple(charts)
