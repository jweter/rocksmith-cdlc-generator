"""Regression coverage for #884 UAT-004: register_score_dialog previously had
no format preflight at all. Switching the file dialog to "All files" and
picking an unsupported format (e.g. modern .gp/.gpx) fell straight into
register_project_score's raw ValueError on a background thread instead of
the same friendly, project-preserving warning the New Project dialog already
gives for the identical mistake.
"""

from __future__ import annotations

from pathlib import Path

from rocksmith_cdlc_generator import desktop_app


class _FakeApp:
    def __init__(self, project: Path) -> None:
        self.project = project
        self.background_calls: list[tuple] = []

    def _require_project(self) -> Path | None:
        return self.project

    def _run_background(self, label: str, operation, on_success=None) -> None:
        self.background_calls.append((label, operation, on_success))


def test_unsupported_score_format_warns_instead_of_crashing(monkeypatch, tmp_path: Path) -> None:
    app = _FakeApp(tmp_path)
    modern_score = tmp_path / "song.gp"
    modern_score.write_bytes(b"not a real GP7 file")
    monkeypatch.setattr(desktop_app.filedialog, "askopenfilename", lambda **kwargs: str(modern_score))
    warnings: list[tuple] = []
    monkeypatch.setattr(desktop_app.messagebox, "showwarning", lambda *args, **kwargs: warnings.append((args, kwargs)))

    desktop_app.DesktopApp.register_score_dialog(app)

    assert app.background_calls == []
    assert len(warnings) == 1
    args, kwargs = warnings[0]
    assert args[0] == desktop_app.APP_TITLE
    assert "Guitar Pro 3" in args[1]
    assert kwargs == {"parent": app}


def test_gpx_is_also_rejected_by_the_same_guard(monkeypatch, tmp_path: Path) -> None:
    app = _FakeApp(tmp_path)
    modern_score = tmp_path / "song.gpx"
    modern_score.write_bytes(b"not a real GP6 file")
    monkeypatch.setattr(desktop_app.filedialog, "askopenfilename", lambda **kwargs: str(modern_score))
    warnings: list[tuple] = []
    monkeypatch.setattr(desktop_app.messagebox, "showwarning", lambda *args, **kwargs: warnings.append((args, kwargs)))

    desktop_app.DesktopApp.register_score_dialog(app)

    assert app.background_calls == []
    assert len(warnings) == 1


def test_supported_score_format_still_reaches_the_background_worker(monkeypatch, tmp_path: Path) -> None:
    app = _FakeApp(tmp_path)
    supported_score = tmp_path / "song.gp5"
    supported_score.write_bytes(b"not a real GP5 file")
    monkeypatch.setattr(desktop_app.filedialog, "askopenfilename", lambda **kwargs: str(supported_score))
    warnings: list[tuple] = []
    monkeypatch.setattr(desktop_app.messagebox, "showwarning", lambda *args, **kwargs: warnings.append((args, kwargs)))

    desktop_app.DesktopApp.register_score_dialog(app)

    assert warnings == []
    assert len(app.background_calls) == 1
    label, operation, on_success = app.background_calls[0]
    assert label == "Registering complete score…"
    assert on_success is None


def test_cancelled_dialog_neither_warns_nor_runs_background_work(monkeypatch, tmp_path: Path) -> None:
    app = _FakeApp(tmp_path)
    monkeypatch.setattr(desktop_app.filedialog, "askopenfilename", lambda **kwargs: "")
    warnings: list[tuple] = []
    monkeypatch.setattr(desktop_app.messagebox, "showwarning", lambda *args, **kwargs: warnings.append((args, kwargs)))

    desktop_app.DesktopApp.register_score_dialog(app)

    assert warnings == []
    assert app.background_calls == []
