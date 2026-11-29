"""Packaged first-note original-clock sentinel (issue #796 slice 45).

Confirms the first note's clock time inside the *actual exported Rocksmith
arrangement XML* -- the literal content handed to the external packager --
matches an independently known onset. The earlier, already-merged
`auto_cdlc_truth`/`auto_cdlc_truth_benchmark` standalone fixture ("two-bar-
phase-sentinel-v1") only ever compared pre-package transcription/tempo
objects; it never called `build_rocksmith_bass_xml`/`export_project_bass_
authoring`, so a timing bug introduced purely in XML export (ebeat/section
fallback selection, note-time formatting, etc.) could not have been caught
by it. This module closes that specific gap.

Scope: this proves the packaging-input XML's own first note matches a
synthetic known-truth onset. It does not prove real-song accuracy, the
binary PSARC/SNG conversion performed by the external `cdlc-pack.exe`
packager, Lead/Rhythm parity, or actual Rocksmith gameplay.
"""
from __future__ import annotations

from pathlib import Path
from xml.etree import ElementTree as ET

PROFILE = "packaged-first-note-clock-sentinel-v1"
_KIND = "packaged_first_note_clock_comparison_v1"


class PackagedFirstNoteError(ValueError):
    """Packaged arrangement XML is missing, malformed, or has no playable notes."""


def packaged_first_note_time_seconds(xml_path: Path) -> float:
    """Read the first note's clock time from an exported Rocksmith arrangement XML.

    ``xml_path`` must be the literal packaged-pipeline artifact produced by
    ``build_rocksmith_bass_xml``/``export_project_bass_authoring`` -- the same
    file handed to the external packager -- not a pre-package transcription
    or tempo object.
    """
    xml_path = xml_path.expanduser().resolve()
    if not xml_path.is_file():
        raise PackagedFirstNoteError(f"Packaged arrangement XML not found: {xml_path}")
    try:
        root = ET.parse(xml_path).getroot()
    except ET.ParseError as exc:
        raise PackagedFirstNoteError("Packaged arrangement XML is not well-formed") from exc

    times: list[float] = []
    for note in root.findall("levels/level/notes/note"):
        raw = note.attrib.get("time")
        if raw is None:
            raise PackagedFirstNoteError("Packaged note element is missing its time attribute")
        try:
            times.append(float(raw))
        except ValueError as exc:
            raise PackagedFirstNoteError(f"Packaged note time is not numeric: {raw!r}") from exc
    if not times:
        raise PackagedFirstNoteError("Packaged arrangement XML has no notes")
    return min(times)


def verify_packaged_first_note_clock(
    xml_path: Path,
    expected_first_onset_seconds: float,
    *,
    tolerance_seconds: float = 0.01,
) -> dict[str, object]:
    """Compare the packaged artifact's first note time against a known-truth onset.

    Raises ``PackagedFirstNoteError`` (fails closed) rather than returning a
    report when the packaged XML itself is missing, malformed, or empty.
    """
    if tolerance_seconds <= 0:
        raise ValueError("tolerance_seconds must be positive")
    packaged_seconds = packaged_first_note_time_seconds(xml_path)
    phase_error = packaged_seconds - float(expected_first_onset_seconds)
    reasons: list[str] = []
    if abs(phase_error) > tolerance_seconds:
        reasons.append("PACKAGED_FIRST_NOTE_OUT_OF_PHASE")
    return {
        "schema_version": 1,
        "kind": _KIND,
        "profile": PROFILE,
        "scope": "SYNTHETIC_FIXTURE_ONLY",
        "real_song_accuracy_proven": False,
        "binary_psarc_conversion_proven": False,
        "rocksmith_gameplay_proven": False,
        "expected_first_onset_seconds": round(float(expected_first_onset_seconds), 6),
        "packaged_first_note_seconds": round(packaged_seconds, 6),
        "phase_error_seconds": round(phase_error, 6),
        "tolerance_seconds": tolerance_seconds,
        "verdict": "FAIL" if reasons else "PASS",
        "failure_reasons": reasons,
    }
