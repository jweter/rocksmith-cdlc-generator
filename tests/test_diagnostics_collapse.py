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


def test_recognition_control_requests_cancel_and_restores_after_worker_stops(tmp_path):
    from rocksmith_cdlc_generator.score_measure_recognition import ScoreMeasureRecognitionCancelled

    app = _app()
    app.project = tmp_path
    app._busy = False
    app._recognition_cancellation = None
    app._active_diagnostic_task = ""
    statuses = []
    log = []
    queued = []
    captured = {}
    app.status_var = SimpleNamespace(set=statuses.append)
    app._log = log.append
    app.refresh_project = lambda: statuses.append("refreshed")
    app.after = lambda _delay, callback: queued.append(callback)

    def parent_busy(_app, busy, message=None):
        _app._busy = busy
        if message:
            statuses.append(message)

    def start(label, operation, completed, failed, guard):
        app._set_busy(True, label)
        captured.update(operation=operation, completed=completed, failed=failed, guard=guard)
        return True

    def recognize(_project, **kwargs):
        kwargs["progress"]("stale heartbeat")
        kwargs["cancellation"].check()
        raise AssertionError("cancelled recognition must not complete")

    app._run_background = start
    with (
        patch.object(desktop.GuidedDesktopApp, "_set_busy", parent_busy),
        patch.object(desktop, "is_printed_score_project", return_value=True),
        patch.object(desktop.simpledialog, "askinteger", side_effect=[2, 1, 1]),
        patch.object(desktop.simpledialog, "askstring", return_value="local-test-model"),
        patch.object(desktop, "recognize_printed_score_for_review", side_effect=recognize),
        patch.object(desktop.messagebox, "showerror") as showerror,
    ):
        button = app._recognition_button
        assert button.options["text"] == "Recognize…"
        button.options["command"]()
        assert button.options["text"] == "Cancel Recognition"
        assert button.options["state"] == "normal"
        button.options["command"]()
        assert button.options["state"] == "disabled"
        assert app._recognition_cancellation.requested
        assert "Cancellation requested" in statuses[-1]
        assert app._busy  # Until the worker actually exits.
        try:
            captured["operation"]()
        except ScoreMeasureRecognitionCancelled as exc:
            queued.pop()()
            assert "Cancellation requested" in statuses[-1]
            app._background_failed(exc, "not an unexpected error")
            captured["failed"](exc)
        else:
            raise AssertionError("worker failed to honor the cancellation")
        assert button.options["text"] == "Recognize…"
        assert button.options["state"] == "normal"
        assert app._recognition_cancellation is None
        assert not app._busy
        assert "cancelled" in statuses[-1]
        assert all("ERROR" not in line for line in log)
        showerror.assert_not_called()
