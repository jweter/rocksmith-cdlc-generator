"""Packaged later-landmark drift sentinel (issue #796 slice 46).

Confirms a *later* note's clock time inside the actual exported Rocksmith
arrangement XML -- the literal content handed to the external packager --
matches an independently known onset, catching drift that grows over the
song's duration.

The already-merged ``packaged_first_note_sentinel`` (slice 45) proves the
packaged XML's *first* note lands at the right clock time. That alone
cannot catch a proportional/accumulating timing error (for example a small
tempo-scaling mistake) that is exactly zero at the first note and only
becomes material later in the song. This module closes that complementary
gap by comparing a note far from the start against its own independently
known onset.

The real private landmark time (and the owner's own recording it is derived
from) stays local to that operator's own ``private_product_reality``
scenario file -- see ``TimingCheckpoint``/``CheckpointObservation`` in
``private_product_reality.py`` -- and is never committed here; this module
only proves the generic mechanism against a synthetic, copyright-free
fixture, with ``expected_landmark_seconds`` supplied by the caller exactly
like ``packaged_first_note_sentinel``'s ``expected_first_onset_seconds``.

Scope: this proves the packaging-input XML's own later note matches a
synthetic known-truth onset. It does not prove real-song accuracy, the
binary PSARC/SNG conversion performed by the external ``cdlc-pack.exe``
packager, Lead/Rhythm parity, or actual Rocksmith gameplay.
"""

from __future__ import annotations

from pathlib import Path
from xml.etree import ElementTree as ET

PROFILE = "packaged-landmark-drift-sentinel-v1"
_KIND = "packaged_landmark_drift_clock_comparison_v1"


class PackagedLandmarkDriftError(ValueError):
    """Packaged arrangement XML is missing, malformed, or has no playable notes."""


def packaged_note_times_seconds(xml_path: Path) -> list[float]:
    """Read every note's clock time from an exported Rocksmith arrangement XML.

    ``xml_path`` must be the literal packaged-pipeline artifact produced by
    ``build_rocksmith_bass_xml``/``export_project_bass_authoring`` -- the same
    file handed to the external packager -- not a pre-package transcription
    or tempo object.
    """
    xml_path = xml_path.expanduser().resolve()
    if not xml_path.is_file():
        raise PackagedLandmarkDriftError(
            f"Packaged arrangement XML not found: {xml_path}"
        )
    try:
        root = ET.parse(xml_path).getroot()
    except ET.ParseError as exc:
        raise PackagedLandmarkDriftError(
            "Packaged arrangement XML is not well-formed"
        ) from exc

    times: list[float] = []
    for note in root.findall("levels/level/notes/note"):
        raw = note.attrib.get("time")
        if raw is None:
            raise PackagedLandmarkDriftError(
                "Packaged note element is missing its time attribute"
            )
        try:
            times.append(float(raw))
        except ValueError as exc:
            raise PackagedLandmarkDriftError(
                f"Packaged note time is not numeric: {raw!r}"
            ) from exc
    if not times:
        raise PackagedLandmarkDriftError("Packaged arrangement XML has no notes")
    return times


def verify_packaged_landmark_drift(
    xml_path: Path,
    expected_landmark_seconds: float,
    *,
    search_window_seconds: float = 1.0,
    tolerance_seconds: float = 0.01,
) -> dict[str, object]:
    """Compare a later packaged note's time against a known-truth landmark.

    The nearest packaged note to ``expected_landmark_seconds`` within
    ``search_window_seconds`` is treated as the landmark's packaged
    counterpart. Raises ``PackagedLandmarkDriftError`` (fails closed) when no
    packaged note falls inside that window at all, rather than silently
    comparing against an unrelated note and reporting a misleading verdict.
    """
    if tolerance_seconds <= 0:
        raise ValueError("tolerance_seconds must be positive")
    if search_window_seconds <= 0:
        raise ValueError("search_window_seconds must be positive")
    times = packaged_note_times_seconds(xml_path)
    candidates = [
        t for t in times if abs(t - expected_landmark_seconds) <= search_window_seconds
    ]
    if not candidates:
        raise PackagedLandmarkDriftError(
            "No packaged note found within the landmark search window "
            f"({expected_landmark_seconds}s +/- {search_window_seconds}s)"
        )
    packaged_seconds = min(candidates, key=lambda t: abs(t - expected_landmark_seconds))
    drift_error = packaged_seconds - float(expected_landmark_seconds)
    reasons: list[str] = []
    if abs(drift_error) > tolerance_seconds:
        reasons.append("PACKAGED_LANDMARK_DRIFT_OUT_OF_TOLERANCE")
    return {
        "schema_version": 1,
        "kind": _KIND,
        "profile": PROFILE,
        "scope": "SYNTHETIC_FIXTURE_ONLY",
        "real_song_accuracy_proven": False,
        "binary_psarc_conversion_proven": False,
        "rocksmith_gameplay_proven": False,
        "expected_landmark_seconds": round(float(expected_landmark_seconds), 6),
        "packaged_landmark_seconds": round(packaged_seconds, 6),
        "drift_error_seconds": round(drift_error, 6),
        "search_window_seconds": search_window_seconds,
        "tolerance_seconds": tolerance_seconds,
        "verdict": "FAIL" if reasons else "PASS",
        "failure_reasons": reasons,
    }
