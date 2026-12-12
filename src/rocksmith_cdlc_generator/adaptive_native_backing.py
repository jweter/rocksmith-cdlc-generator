"""Private native Rocksmith audio and artwork extraction.

Use the verified source copy and its bank media IDs. Never decode, upload,
transcode, or replace the original package.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from .adaptive_library import AdaptiveLibraryCandidate
from .hashing import sha256_file
from .install_write_guard import assert_not_in_game_install
from .psarc_inspection import _inspect_command, default_bridge_path


def extract_native_backing(candidate: AdaptiveLibraryCandidate, *, source_role: str,
                           destination: Path, bridge_path: Path | None=None) -> dict:
    if source_role not in candidate.available_roles:
        raise ValueError("source arrangement unavailable")
    assert_not_in_game_install(destination)
    directory=destination.resolve()
    private=candidate.private_copy.resolve()
    assert_not_in_game_install(private)
    if directory==private.parent or private.is_relative_to(directory):
        raise ValueError("backing output overlaps source copy")
    if directory.exists() and any(directory.iterdir()):
        raise ValueError("backing output must be empty")
    if sha256_file(private)!=candidate.source_sha256:
        raise ValueError("private source package changed")
    directory.mkdir(parents=True,exist_ok=True)
    bridge=bridge_path.resolve() if bridge_path else default_bridge_path()
    command=_inspect_command(bridge,private)
    command[-2:]=["backing",str(private),str(directory),source_role]
    completed=subprocess.run(command,check=True,capture_output=True,text=True,timeout=300)
    data=json.loads(completed.stdout)
    for key,name,magic in (("main","original.wem",b"RIFF"),("preview","preview.wem",b"RIFF"),
                           ("cover","cover.dds",b"DDS "),("chartXml","source.xml",None)):
        expected=directory/name
        if Path(data[key]).resolve()!=expected or not expected.is_file():
            raise ValueError("unexpected native backing output")
        if magic:
            with expected.open("rb") as f:
                header=f.read(12)
            if header[:4]!=magic or (key in ("main","preview") and header[8:12]!=b"WAVE"):
                raise ValueError("invalid native backing asset header")
        data[key]=str(expected)
    if sha256_file(private)!=candidate.source_sha256:
        raise ValueError("private source package changed during extraction")
    return data
