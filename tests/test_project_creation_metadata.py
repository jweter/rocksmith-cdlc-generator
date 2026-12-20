"""UAT-008: local metadata suggestions preserve explicit user input."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from rocksmith_cdlc_generator import project_creation_metadata as metadata


def test_inferred_title_uses_embedded_tags(monkeypatch, tmp_path):
    audio = tmp_path / "03 Example.m4a"
    audio.touch()
    monkeypatch.setattr(metadata.shutil, "which", lambda _: "ffprobe")
    calls = []

    def probe(command, **kwargs):
        calls.append((command, kwargs))
        return subprocess.CompletedProcess(command, 0, json.dumps({
            "format": {"tags": {"TITLE": "Example", "artist": "Test Band", "track": "3/12"}}
        }), "")

    monkeypatch.setattr(metadata.subprocess, "run", probe)
    assert metadata.suggest_project_metadata(audio, artist="", title="") == ("Test Band", "Example")
    command, kwargs = calls[0]
    assert command[-1] == str(audio.resolve())
    assert command[command.index("-protocol_whitelist") + 1] == "file"
    assert kwargs["timeout"] == 2


@pytest.mark.parametrize(("tags", "stem", "expected"), [
    ({"track": "3/12"}, "03 Example", "Example"),
    ({"track": "3"}, "03 - Example", "Example"),
    ({"track": "3"}, "03. Example", "Example"),
    ({"track": "3"}, "03.Example", "03.Example"),
    ({"track": "4"}, "03 Example", "03 Example"),
    ({}, "03 Example", "03 Example"),
    ({"track": "3"}, "3.14", "3.14"),
    ({"track": "3", "title": "03 Example"}, "03 Example", "03 Example"),
    ({"track": "0"}, "00 Example", "00 Example"),
])
def test_only_inferred_matching_track_prefix_is_removed(monkeypatch, tags, stem, expected):
    monkeypatch.setattr(metadata, "_local_audio_tags", lambda _: tags)
    assert metadata.suggest_project_metadata(Path(stem + ".m4a"), artist="", title="")[1] == expected


def test_explicit_fields_are_never_overwritten(monkeypatch):
    def unexpected_probe(_):
        pytest.fail("No probe needed when both fields are explicit")
    monkeypatch.setattr(metadata, "_local_audio_tags", unexpected_probe)
    assert metadata.suggest_project_metadata(
        Path("03 Example.m4a"), artist="My Artist", title="03 Intentional Title"
    ) == ("My Artist", "03 Intentional Title")
    monkeypatch.setattr(metadata, "_local_audio_tags", lambda _: {"title": "Tag", "artist": "Tag Band"})
    assert metadata.suggest_project_metadata(
        Path("03 Example.m4a"), artist="", title="03 Intentional Title"
    ) == ("Tag Band", "03 Intentional Title")
    assert metadata.suggest_project_metadata(
        Path("03 Example.m4a"), artist="My Artist", title=""
    ) == ("My Artist", "Tag")


@pytest.mark.parametrize("payload", ["not json", "[]", '{"format": {"tags": []}}'])
def test_malformed_probe_falls_back_without_losing_title(monkeypatch, tmp_path, payload):
    audio = tmp_path / "03 Example.m4a"
    audio.touch()
    monkeypatch.setattr(metadata.shutil, "which", lambda _: "ffprobe")
    monkeypatch.setattr(metadata.subprocess, "run", lambda *a, **kw:
                        subprocess.CompletedProcess(a, 0, payload, ""))
    assert metadata.suggest_project_metadata(audio, artist="", title="") == ("", "03 Example")


def test_missing_or_timed_out_probe_is_nonblocking(monkeypatch, tmp_path):
    audio = tmp_path / "03 Example.m4a"
    audio.touch()
    monkeypatch.setattr(metadata.shutil, "which", lambda _: None)
    assert metadata.suggest_project_metadata(audio, artist="", title="") == ("", "03 Example")
    monkeypatch.setattr(metadata.shutil, "which", lambda _: "ffprobe")

    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired("ffprobe", 2)

    monkeypatch.setattr(metadata.subprocess, "run", timeout)
    assert metadata.suggest_project_metadata(audio, artist="", title="") == ("", "03 Example")


@pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"),
                    reason="local FFmpeg tools are unavailable")
def test_real_synthetic_m4a_tags(tmp_path):
    audio = tmp_path / "03 Sample.m4a"
    subprocess.run([
        "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono",
        "-t", "0.2", "-c:a", "aac", "-metadata", "title=Sample",
        "-metadata", "artist=Synthetic Artist", "-metadata", "track=3/12", str(audio),
    ], check=True, capture_output=True, timeout=15)
    before = audio.read_bytes()
    assert metadata.suggest_project_metadata(audio, artist="", title="") == ("Synthetic Artist", "Sample")
    assert audio.read_bytes() == before
