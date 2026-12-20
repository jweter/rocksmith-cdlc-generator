"""UAT-006: the automatic song control must follow project and busy state."""
from pathlib import Path
from types import SimpleNamespace

from rocksmith_cdlc_generator.desktop_app import DesktopApp
from rocksmith_cdlc_generator import diagnostic_guided_desktop as diagnostic


def _app(cls, project=None):
    app = object.__new__(cls)
    app.project = project
    app._busy = False
    app.run_button = SimpleNamespace(configure=lambda **kwargs: vars(app.run_button).update(kwargs))
    app.run_button.state = "normal"
    return app


def test_idle_without_project_stays_disabled():
    app = _app(DesktopApp)
    DesktopApp._set_busy(app, True)
    assert app.run_button.state == "disabled"
    DesktopApp._set_busy(app, False)
    assert app.run_button.state == "disabled"


def test_refresh_without_project_disables_stale_control():
    app = _app(DesktopApp)
    DesktopApp.refresh_project(app)
    assert app.run_button.state == "disabled"


def test_valid_project_idle_busy_and_missing_manifest(tmp_path: Path):
    app = _app(DesktopApp, tmp_path)
    manifest = tmp_path / "project.json"
    manifest.write_text("{}", encoding="utf-8")
    DesktopApp._set_busy(app, False)
    assert app.run_button.state == "normal"
    DesktopApp._set_busy(app, True)
    assert app.run_button.state == "disabled"
    DesktopApp._set_busy(app, False)
    assert app.run_button.state == "normal"
    manifest.unlink()
    DesktopApp.refresh_project(app)
    assert app.run_button.state == "disabled"


def test_printed_score_never_reenables_song_automatic_control(monkeypatch, tmp_path: Path):
    (tmp_path / "project.json").write_text("{}", encoding="utf-8")
    app = _app(diagnostic.LiveDiagnosticsGuidedDesktopApp, tmp_path)
    monkeypatch.setattr(diagnostic, "is_printed_score_project", lambda project: True)
    DesktopApp._set_busy(app, False)
    assert app.run_button.state == "disabled"
    monkeypatch.setattr(diagnostic, "is_printed_score_project", lambda project: False)
    DesktopApp._set_busy(app, False)
    assert app.run_button.state == "normal"
