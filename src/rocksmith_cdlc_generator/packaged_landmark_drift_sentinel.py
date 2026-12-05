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

The landmark note is identified by its ordinal position (``note_index``) in
the packaged XML's own note order -- never by proximity to the expected
time. An earlier revision of this module picked whichever packaged note was
nearest ``expected_landmark_seconds``; when accumulated drift approaches the
spacing between notes, that let drift alias onto an *adjacent* note and
report a false PASS (the real landmark note had drifted past the search
radius while an unrelated neighbor happened to land inside it). Binding to
an independently known note index -- the same ordinal position the caller
already knows from the known-truth source, since export preserves input
note order -- cannot alias this way.

The real private landmark time (and the owner's own recording it is derived
from) stays local to that operator's own ``private_product_reality``
scenario file -- see ``TimingCheckpoint``/``CheckpointObservation`` in
``private_product_reality.py`` -- and is never committed here; this module
only proves the generic mechanism against a synthetic, copyright-free
fixture, with ``expected_landmark_seconds``/``note_index`` supplied by the
caller exactly like ``packaged_first_note_sentinel``'s
``expected_first_onset_seconds``.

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
    """Read every note's clock time, in document order, from an exported
    Rocksmith arrangement XML.

    ``xml_path`` must be the literal packaged-pipeline artifact produced by
    ``build_rocksmith_bass_xml``/``export_project_bass_authoring`` -- the same
    file handed to the external packager -- not a pre-package transcription
    or tempo object. Document order matches the input note order: the export
    path never reorders or deduplicates notes.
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


def packaged_note_time_at_index(xml_path: Path, note_index: int) -> float:
    """Read one packaged note's clock time, identified by ordinal position.

    ``note_index`` supports Python-style negative indexing (``-1`` is the
    last note). Raises ``PackagedLandmarkDriftError`` (fails closed) when
    ``note_index`` is out of range for the packaged XML's actual note count,
    rather than silently substituting a different note.
    """
    times = packaged_note_times_seconds(xml_path)
    resolved_index = note_index if note_index >= 0 else note_index + len(times)
    if not 0 <= resolved_index < len(times):
        raise PackagedLandmarkDriftError(
            f"Packaged arrangement XML has {len(times)} note(s); "
            f"note_index {note_index} is out of range"
        )
    return times[resolved_index]


def verify_packaged_landmark_drift(
    xml_path: Path,
    expected_landmark_seconds: float,
    note_index: int,
    *,
    tolerance_seconds: float = 0.01,
) -> dict[str, object]:
    """Compare a later packaged note's time against a known-truth landmark.

    ``note_index`` independently identifies which packaged note is the
    landmark (see ``packaged_note_time_at_index``) -- it is never inferred
    from proximity to ``expected_landmark_seconds``, which could otherwise
    alias onto an unrelated neighboring note once drift approaches the
    spacing between notes.
    """
    if tolerance_seconds <= 0:
        raise ValueError("tolerance_seconds must be positive")
    packaged_seconds = packaged_note_time_at_index(xml_path, note_index)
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
        "note_index": note_index,
        "expected_landmark_seconds": round(float(expected_landmark_seconds), 6),
        "packaged_landmark_seconds": round(packaged_seconds, 6),
        "drift_error_seconds": round(drift_error, 6),
        "tolerance_seconds": tolerance_seconds,
        "verdict": "FAIL" if reasons else "PASS",
        "failure_reasons": reasons,
    }
