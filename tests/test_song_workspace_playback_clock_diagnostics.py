from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from rocksmith_cdlc_generator import song_workspace_playback_ui as playback_ui
from rocksmith_cdlc_generator.song_workspace_playback_ui import PlaybackSongWorkspaceWindow


def _window(tmp_path: Path) -> PlaybackSongWorkspaceWindow:
    window = object.__new__(PlaybackSongWorkspaceWindow)
    window.project = tmp_path
    window._last_clock_sample = None
    window._active_clock_anomaly_code = None
    return window


def _diagnostics(tmp_path: Path) -> list[dict]:
    path = tmp_path / "review" / "desktop_diagnostics.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _patch_clock(monkeypatch: pytest.MonkeyPatch, values: list[float]) -> None:
    iterator = iter(values)
    monkeypatch.setattr(playback_ui.time, "monotonic", lambda: next(iterator))


def test_first_sample_never_flags_without_a_prior_sample(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    window = _window(tmp_path)
    _patch_clock(monkeypatch, [0.0])

    window._check_playback_clock(0.0)

    assert window._last_clock_sample is not None
    assert _diagnostics(tmp_path) == []


def test_steady_playback_never_persists_a_diagnostic(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    window = _window(tmp_path)
    _patch_clock(monkeypatch, [0.0, 0.05, 0.10, 0.15, 0.20])

    for position in (0.0, 0.05, 0.10, 0.15, 0.20):
        window._check_playback_clock(position)

    assert _diagnostics(tmp_path) == []


def test_backward_jump_persists_exactly_one_diagnostic_entry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = _window(tmp_path)
    _patch_clock(monkeypatch, [0.0, 0.05, 0.10, 0.15])

    window._check_playback_clock(5.0)
    window._check_playback_clock(5.05)
    window._check_playback_clock(4.20)  # backward jump, wall still advancing normally
    window._check_playback_clock(4.15)  # still moving backward relative to the pre-jump peak

    entries = _diagnostics(tmp_path)
    assert len(entries) == 1
    assert entries[0]["level"] == "ERROR"
    assert "clock_backward_jump" in entries[0]["message"]


def test_recovering_to_normal_playback_rearms_detection_for_a_later_episode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = _window(tmp_path)
    _patch_clock(monkeypatch, [0.0, 0.05, 0.10, 0.15, 0.20, 0.25])

    window._check_playback_clock(1.0)
    window._check_playback_clock(1.05)
    window._check_playback_clock(0.20)  # first backward-jump episode
    window._check_playback_clock(0.25)  # normal advance again -> clears the active anomaly
    window._check_playback_clock(0.05)  # second, independent backward-jump episode
    window._check_playback_clock(0.10)

    entries = _diagnostics(tmp_path)
    assert len(entries) == 2
    assert all("clock_backward_jump" in entry["message"] for entry in entries)


def test_rapid_polls_below_the_anomaly_check_cadence_are_coalesced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Issue #561: redraw polls now run faster than the anomaly detector's calibrated cadence.

    Feeding it every fast redraw poll would starve `analyze_playback_clock_samples`'s
    `wall_delta >= minimum_interval_seconds` speed-mismatch check on sub-cadence gaps, so
    `_check_playback_clock` must keep coalescing samples to its own coarser interval
    regardless of how often the caller polls.
    """

    window = _window(tmp_path)
    _patch_clock(monkeypatch, [0.0, 0.01, 0.02, 0.03, 0.04, 0.05])

    window._check_playback_clock(1.00)
    baseline = window._last_clock_sample
    assert baseline is not None

    for position in (1.01, 1.02, 1.03, 1.04):
        window._check_playback_clock(position)
        assert window._last_clock_sample is baseline

    window._check_playback_clock(1.05)
    assert window._last_clock_sample is not baseline
    assert _diagnostics(tmp_path) == []


def test_reset_clears_state_so_the_next_poll_starts_a_fresh_baseline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = _window(tmp_path)
    _patch_clock(monkeypatch, [0.0, 0.05])
    window._check_playback_clock(1.0)
    window._check_playback_clock(1.05)

    window._reset_playback_clock_diagnostics()

    assert window._last_clock_sample is None
    assert window._active_clock_anomaly_code is None


def _stub_controls(window: PlaybackSongWorkspaceWindow) -> None:
    window._keep_time_visible = Mock()
    window._sync_media_controls = Mock()
    window._draw_timeline = Mock()
    window.timeline_cursor_var = Mock()
    window.winfo_exists = Mock(return_value=False)


def test_poll_pairs_position_with_read_time_not_end_of_render(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = _window(tmp_path)
    _stub_controls(window)
    transport = SimpleNamespace(position_seconds=0.0, playing=True)
    window.transport = transport
    now = [0.0]
    monkeypatch.setattr(playback_ui.time, "monotonic", lambda: now[0])

    # A slow redraw must not attach its completion time to the earlier position.
    window._draw_timeline = Mock(side_effect=lambda: now.__setitem__(0, 0.10))
    window._poll_playback()
    assert window._last_clock_sample == playback_ui.ClockSample(
        wall_clock_seconds=0.0, position_seconds=0.0
    )

    # A subsequent faster redraw must not manufacture a speed mismatch.
    now[0] = 0.15
    transport.position_seconds = 0.15
    window._draw_timeline = Mock()
    window._poll_playback()
    assert _diagnostics(tmp_path) == []


@pytest.mark.parametrize("destination", [1.0, 8.0])
def test_intentional_seek_during_playback_starts_new_clock_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, destination: float
) -> None:
    window = _window(tmp_path)
    _stub_controls(window)
    window.snapshot = SimpleNamespace(duration_seconds=20.0)
    window.transport = Mock(playing=True)
    _patch_clock(monkeypatch, [0.0, 0.10, 0.20, 0.30])
    window._check_playback_clock(5.0)
    window._check_playback_clock(5.10)

    window._seek_to(destination)
    window.transport.seek.assert_called_once_with(destination)
    window._check_playback_clock(destination + 0.10)
    window._check_playback_clock(destination + 0.20)

    assert _diagnostics(tmp_path) == []


def test_close_media_discards_previous_transport_clock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = _window(tmp_path)
    window.transport = Mock()
    _patch_clock(monkeypatch, [0.0, 0.10])
    window._check_playback_clock(5.0)

    window._close_media()
    window._check_playback_clock(0.0)

    assert _diagnostics(tmp_path) == []


@pytest.mark.parametrize("action", ["pause", "stop"])
def test_transport_action_resets_clock_before_next_poll(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, action: str
) -> None:
    window = _window(tmp_path)
    _stub_controls(window)
    window._ensure_media = Mock()
    window.transport = Mock(playing=True)
    _patch_clock(monkeypatch, [0.0, 0.30])
    window._check_playback_clock(5.0)

    # The transport may stop and restart before another scheduled UI poll.
    if action == "pause":
        window._play_pause()
        window.transport.pause.assert_called_once()
    else:
        window._stop()
        window.transport.stop.assert_called_once()

    window._check_playback_clock(0.0)
    assert _diagnostics(tmp_path) == []


def test_boundary_roundoff_does_not_discard_admitted_clock_anomaly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = _window(tmp_path)
    _patch_clock(monkeypatch, [0.10, 0.15, 0.20])
    window._check_playback_clock(1.0)
    window._check_playback_clock(1.0)
    assert len(_diagnostics(tmp_path)) == 1
    assert "clock_speed_mismatch" in _diagnostics(tmp_path)[0]["message"]

    window._check_playback_clock(1.0)
    assert len(_diagnostics(tmp_path)) == 1
