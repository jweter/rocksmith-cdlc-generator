"""Headless regression for #884 / UAT-006 diagnostics taking up the song viewport."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

from rocksmith_cdlc_generator import diagnostic_guided_desktop as desktop


class _Widget:
    """Minimal Tk geometry and text recording stand-in; no display required."""

    def __init__(self, master=None, **kwargs):
        self.master = master
        self.options = dict(kwargs)
        self.manager = ""
        self.contents = ""
        self.children = []
        if hasattr(master, "children"):
            master.children.append(self)

    def pack(self, **kwargs):
        self.manager = "pack"

    def pack_forget(self):
        self.manager = ""

    def winfo_manager(self):
        return self.manager

    def configure(self, **kwargs):
        self.options.update(kwargs)

    def insert(self, _index, text):
        self.contents += text

    def delete(self, _first, _last):
        self.contents = ""

    def index(self, _index):
        return f"{self.contents.count(chr(10)) + 1}.0"

    def see(self, _index):
        pass


def _app():
    app = object.__new__(desktop.LiveDiagnosticsGuidedDesktopApp)
    app.children = []
    app.winfo_children = lambda: list(app.children)
    with (
        patch.object(desktop.GuidedDesktopApp, "_build_layout"),
        patch.object(desktop.ttk, "LabelFrame", _Widget),
        patch.object(desktop.ttk, "Frame", _Widget),
        patch.object(desktop.ttk, "Label", _Widget),
        patch.object(desktop.ttk, "Button", _Widget),
        patch.object(desktop.tk, "Text", _Widget),
    ):
        app._build_layout()
    return app


def test_diagnostics_start_collapsed_and_can_be_toggled_repeatedly():
    app = _app()
    text = app.live_diagnostics_text
    assert text.winfo_manager() == ""
    assert app.live_diagnostics_summary.winfo_manager() == "pack"
    assert app.live_diagnostics_toggle.options["text"] == "Show details"

    app.live_diagnostics_toggle.options["command"]()
    assert text.winfo_manager() == "pack"
    assert app.live_diagnostics_toggle.options["text"] == "Hide details"
    app.live_diagnostics_toggle.options["command"]()
    assert text.winfo_manager() == ""
    assert app.live_diagnostics_toggle.options["text"] == "Show details"
    app.live_diagnostics_toggle.options["command"]()
    assert text.winfo_manager() == "pack"


def test_collapsed_diagnostics_keep_full_event_but_bound_visible_summary():
    app = _app()
    line = "[12:34:56] ERROR   Operation failed:\n" + "detail " * 40
    app._append_live_diagnostic(line)

    assert app.live_diagnostics_text.winfo_manager() == ""
    assert app.live_diagnostics_text.contents == line.rstrip() + "\n"
    assert app.live_diagnostics_text.options["state"] == "disabled"
    summary = app.live_diagnostics_summary.options["text"]
    assert summary.startswith("[12:34:56] ERROR Operation failed:")
    assert "\n" not in summary
    assert len(summary) == 110 and summary.endswith("...")
    app._toggle_live_diagnostics()
    assert app.live_diagnostics_text.contents == line.rstrip() + "\n"


def test_restoring_project_diagnostics_updates_or_clears_summary_without_opening():
    app = _app()
    assert app.live_diagnostics_text.winfo_manager() == ""
    app.project = None
    lines = ["[12:00:00] INFO    Started", "[12:00:01] WARNING Review needed"]
    with patch.object(desktop, "read_recent_project_diagnostics", return_value=lines):
        app._render_persisted_diagnostics()
    assert app.live_diagnostics_text.contents == "\n".join(lines) + "\n"
    assert app.live_diagnostics_summary.options["text"] == lines[-1]
    assert app.live_diagnostics_text.winfo_manager() == ""

    with patch.object(desktop, "read_recent_project_diagnostics", return_value=[]):
        app._render_persisted_diagnostics()
    assert app.live_diagnostics_summary.options["text"].startswith("No recent diagnostic events.")
    assert app.live_diagnostics_text.contents == "No project diagnostics recorded yet.\n"
    assert app.live_diagnostics_text.winfo_manager() == ""


def test_full_activity_log_remains_reachable_without_expanding_details():
    app = _app()
    selected = []
    notebook = _Widget()
    notebook.select = selected.append
    app.log_tab = SimpleNamespace(master=notebook)
    frame = app.live_diagnostics_text.master
    activity = next(
        widget
        for child in frame.children
        for widget in child.children
        if widget.options.get("text") == "Open full Activity Log"
    )
    assert activity.winfo_manager() == "pack"
    with patch.object(desktop.ttk, "Notebook", _Widget):
        activity.options["command"]()
    assert selected == [app.log_tab]
    assert app.live_diagnostics_text.winfo_manager() == ""
