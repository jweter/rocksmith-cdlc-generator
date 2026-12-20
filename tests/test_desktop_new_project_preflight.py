"""New Project must not write a project for an unreadable complete score (#884)."""
from __future__ import annotations

from pathlib import Path

import pytest

from rocksmith_cdlc_generator import desktop_app
from rocksmith_cdlc_generator.project_creation_draft import load_draft, save_draft
from rocksmith_cdlc_generator.score_source import ProjectScoreSource


class _Var:
    def __init__(self, value=""):
        self.value = value

    def get(self):
        return self.value

    def trace_add(self, *args):
        pass


class _Widget:
    def __init__(self, *args, **kwargs):
        if kwargs.get("text") == "Create Project":
            kwargs["command"]()

    def __getattr__(self, name):
        return lambda *args, **kwargs: None


class _App:
    _busy = False

    def _run_background(self, label, operation, on_success):
        self.operation = operation


def _form(monkeypatch, tmp_path, score):
    settings = tmp_path / "desktop.json"
    draft = settings.with_name("project-creation-draft.json")
    audio = tmp_path / "recording.wav"
    audio.write_bytes(b"synthetic audio placeholder")
    root = tmp_path / "projects"
    values = {"artist": "Example", "title": "Song", "audio": str(audio),
              "score": str(score) if score is not None else "", "root": str(root)}
    save_draft(draft, values)
    monkeypatch.setattr(desktop_app, "_settings_path", lambda: settings)
    monkeypatch.setattr(desktop_app.tk, "Toplevel", _Widget)
    monkeypatch.setattr(desktop_app.tk, "StringVar", _Var)
    for name in ("Label", "Entry", "Button", "Frame"):
        monkeypatch.setattr(desktop_app.ttk, name, _Widget)

    # Substitute only audio/project construction; the real score inventory and
    # registration still execute, including parsing the synthetic file bytes.
    def create_project(**kwargs):
        project = kwargs["projects_root"] / "example-song"
        project.mkdir(parents=True)
        (project / "project.json").write_text("{}", encoding="utf-8")
        return project

    monkeypatch.setattr(desktop_app, "create_project", create_project)
    app = _App()
    desktop_app.DesktopApp.new_project_dialog(app)
    return app, draft, root, values


@pytest.mark.parametrize("suffix", [".musicxml", ".mxl", ".gp5"])
def test_unreadable_score_leaves_no_project_and_retains_draft(monkeypatch, tmp_path, suffix):
    score = tmp_path / f"unreadable{suffix}"
    score.write_bytes(b"not a score")
    app, draft, root, values = _form(monkeypatch, tmp_path, score)

    with pytest.raises(ValueError) as exc:
        app.operation()

    assert not root.exists(), "unreadable score must not leave an abandoned project"
    assert "Reopen New Project" in str(exc.value)
    assert load_draft(draft) == values


def test_corrected_score_can_retry_same_project_name(monkeypatch, tmp_path):
    score = tmp_path / "score.musicxml"
    score.write_text("not a score", encoding="utf-8")
    app, draft, root, values = _form(monkeypatch, tmp_path, score)
    with pytest.raises(ValueError):
        app.operation()
    assert not root.exists()

    score.write_text(
        '<score-partwise version="3.1"><part-list><score-part id="P1">'
        '<part-name>Bass</part-name></score-part></part-list><part id="P1">'
        '<measure number="1"><note><pitch><step>E</step><octave>2</octave>'
        '</pitch><duration>1</duration></note></measure></part></score-partwise>',
        encoding="utf-8",
    )
    retry = _App()
    desktop_app.DesktopApp.new_project_dialog(retry)
    project = retry.operation()
    assert project == root / "example-song"
    inventory = ProjectScoreSource.read_json(project / "sources" / "score" / "source.json")
    assert inventory.tracks[0].note_count == 1
    assert all(not mapping.human_confirmed for mapping in inventory.arrangement_mappings)
    assert load_draft(draft) == values  # only the actual success callback clears it


def test_project_without_optional_score_still_creates(monkeypatch, tmp_path):
    app, _, root, _ = _form(monkeypatch, tmp_path, None)
    assert app.operation() == root / "example-song"


def test_base_shell_delivers_error_after_worker_exception_scope_ends(monkeypatch):
    callbacks = []
    failures = []

    class _BackgroundApp:
        _busy = False

        def _set_busy(self, busy, message):
            self._busy = busy

        def _log(self, message):
            pass

        def after(self, delay, callback):
            callbacks.append(callback)

        def _background_failed(self, error, details):
            failures.append((error, details))

    class _Thread:
        def __init__(self, target, daemon):
            self.target = target

        def start(self):
            self.target()

    def fail():
        raise ValueError("Unreadable score")

    monkeypatch.setattr(desktop_app.threading, "Thread", _Thread)
    desktop_app.DesktopApp._run_background(_BackgroundApp(), "Create", fail)
    assert len(callbacks) == 1
    callbacks[0]()
    assert str(failures[0][0]) == "Unreadable score"
    assert "ValueError: Unreadable score" in failures[0][1]
