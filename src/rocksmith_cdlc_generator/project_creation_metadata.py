"""Local, editable metadata suggestions for a new project (never musical authority)."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path


def _local_audio_tags(path: Path) -> dict[str, str]:
    probe = shutil.which("ffprobe")
    if probe is None or not path.is_file():
        return {}
    try:
        result = subprocess.run(
            [
                probe, "-v", "error", "-protocol_whitelist", "file",
                "-show_entries", "format_tags", "-of", "json",
                str(path.resolve()),
            ],
            check=True, capture_output=True, encoding="utf-8",
            errors="replace", timeout=2,
        )
        payload = json.loads(result.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        # A suggestion must not prevent browsing or creating a project.
        return {}
    if not isinstance(payload, dict) or not isinstance(payload.get("format"), dict):
        return {}
    tags = payload["format"].get("tags")
    if not isinstance(tags, dict):
        return {}
    return {
        key.casefold(): value.strip()
        for key, value in tags.items()
        if key.casefold() in {"title", "artist", "track"} and isinstance(value, str)
    }


def _filename_title(stem: str, track_tag: str) -> str:
    """Remove a filename index only if the local track tag corroborates it."""
    track = re.fullmatch(r"([0-9]{1,3})(?:/[0-9]{1,3})?", track_tag)
    prefix = re.fullmatch(r"([0-9]{1,3})(?:\s*-\s*|\.\s+|\s+)(\S.*)", stem)
    if track and prefix and 0 < int(track[1]) == int(prefix[1]):
        return prefix[2]
    return stem


def suggest_project_metadata(
    audio: Path, *, artist: str, title: str,
) -> tuple[str, str]:
    """Return editable artist/title suggestions, preserving every nonblank field.

    An embedded title is not a filename and is never stripped. A missing or
    unreadable tag leaves the filename intact unless its track index can be
    corroborated. No source is modified and no remote lookup is performed.
    """
    if artist.strip() and title.strip():
        return artist, title
    tags = _local_audio_tags(audio)
    return (
        artist if artist.strip() else tags.get("artist", ""),
        title if title.strip() else (
            tags.get("title") or _filename_title(audio.stem, tags.get("track", ""))
        ),
    )
