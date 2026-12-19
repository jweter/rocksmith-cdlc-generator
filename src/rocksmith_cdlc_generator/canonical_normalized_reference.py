"""One normalized, digest-bound reference arrangement for the canonical corpus (#866, CAN-04).

Extraction (CAN-03) produces notes, beats and tuning from an official package. This module
fixes the single versioned shape those results are normalized into, and binds it to the exact
evidence it came from: the SHA-256 of the mirrored package bytes and of the recording, the
extractor name and version, the trust tier, and the opaque song family from the frozen splits
(CAN-06). A later edit of any field breaks the digest.

It sees only numbers, hashes and an opaque family identifier. It never reads audio, packages,
titles or paths, so a normalized file is safe to keep next to sanitized evidence, and the
writer refuses any output inside the repository checkout.

This is a container and its checks. A valid record says the data is well-formed and bound to
its sources; it does not say the notes are musically correct.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from math import isfinite
from pathlib import Path
import re
from typing import Any

from .canonical_corpus_splits import SplitError, split_for
from .corpus_differential import DiffNote
from .corpus_differential_harness import refuse_output_inside_repository_checkout

SCHEMA = "rocksmith-canonical-normalized-reference/v1"
ARRANGEMENTS = ("bass", "lead", "rhythm")
TRUST_TIERS = ("A", "B", "C")
STRING_COUNT = 6
MAX_FRET = 24
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_TOP_KEYS = {
    "schema", "family_id", "version_id", "arrangement", "trust_tier", "tuning", "capo",
    "provenance", "notes", "beats", "counts", "digest",
}
_PROVENANCE_KEYS = {"package_sha256", "recording_sha256", "extractor", "extractor_version"}
_NOTE_KEYS = {"onset_seconds", "duration_seconds", "midi", "string", "fret"}
_BEAT_KEYS = {"time_seconds", "downbeat"}


class NormalizedReferenceError(ValueError):
    """The reference is malformed or not bound to its evidence; nothing is trusted."""


@dataclass(frozen=True)
class Beat:
    time_seconds: float
    downbeat: bool


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_time(value: object) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and isfinite(value)
        and value >= 0
    )


def _digest(body: dict[str, Any]) -> str:
    text = json.dumps(body, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(text.encode()).hexdigest()


def _fail(message: str) -> NormalizedReferenceError:
    return NormalizedReferenceError(message)


def _check_notes(notes: object) -> list[dict[str, Any]]:
    if not isinstance(notes, list) or not notes:
        raise _fail("A reference needs at least one note")
    previous = -1.0
    for note in notes:
        if not isinstance(note, dict) or set(note) != _NOTE_KEYS:
            raise _fail("Each note must have exactly the normalized fields")
        if not _is_time(note["onset_seconds"]) or not _is_time(note["duration_seconds"]):
            raise _fail("Note times must be finite and not negative")
        if not _is_int(note["midi"]) or not 0 <= note["midi"] <= 127:
            raise _fail("Note pitch must be a MIDI number from 0 to 127")
        string, fret = note["string"], note["fret"]
        if (string is None) != (fret is None):
            raise _fail("A note carries both string and fret or neither")
        if string is not None and (
            not _is_int(string)
            or not _is_int(fret)
            or not 0 <= string < STRING_COUNT
            or not 0 <= fret <= MAX_FRET
        ):
            raise _fail("Note string or fret is out of range")
        if note["onset_seconds"] < previous:
            raise _fail("Notes must be ordered by onset")
        previous = note["onset_seconds"]
    return notes  # type: ignore[return-value]


def _check_beats(beats: object) -> list[dict[str, Any]]:
    if not isinstance(beats, list) or not beats:
        raise _fail("A reference needs at least one beat")
    previous = -1.0
    for beat in beats:
        if not isinstance(beat, dict) or set(beat) != _BEAT_KEYS:
            raise _fail("Each beat must have exactly the normalized fields")
        if not _is_time(beat["time_seconds"]) or not isinstance(beat["downbeat"], bool):
            raise _fail("Beat time must be finite and not negative, and downbeat a boolean")
        if beat["time_seconds"] <= previous:
            raise _fail("Beats must be strictly increasing")
        previous = beat["time_seconds"]
    return beats  # type: ignore[return-value]


def _check_body(body: dict[str, Any]) -> None:
    if body["schema"] != SCHEMA:
        raise _fail("Unknown normalized reference schema")
    if not isinstance(body["family_id"], str) or not _SHA256.fullmatch(body["family_id"]):
        raise _fail("The family must be an opaque 64-character lowercase hex digest")
    for key in ("version_id",):
        if not isinstance(body[key], str) or not _ID.fullmatch(body[key]):
            raise _fail("The version identifier must be 1-64 letters, digits, '.', '_' or '-'")
    if body["arrangement"] not in ARRANGEMENTS or body["trust_tier"] not in TRUST_TIERS:
        raise _fail("Unknown arrangement or trust tier")
    tuning = body["tuning"]
    if (
        not isinstance(tuning, list)
        or len(tuning) != STRING_COUNT
        or not all(_is_int(t) and -24 <= t <= 24 for t in tuning)
    ):
        raise _fail("Tuning must be six semitone offsets from -24 to 24")
    if not _is_int(body["capo"]) or not 0 <= body["capo"] <= MAX_FRET:
        raise _fail("Capo must be a fret from 0 to 24")
    provenance = body["provenance"]
    if not isinstance(provenance, dict) or set(provenance) != _PROVENANCE_KEYS:
        raise _fail("Provenance must have exactly the normalized fields")
    for key in ("package_sha256", "recording_sha256"):
        if not isinstance(provenance[key], str) or not _SHA256.fullmatch(provenance[key]):
            raise _fail("Package and recording must be bound by SHA-256")
    for key in ("extractor", "extractor_version"):
        if not isinstance(provenance[key], str) or not _ID.fullmatch(provenance[key]):
            raise _fail("The extractor name and version are required")
    notes = _check_notes(body["notes"])
    beats = _check_beats(body["beats"])
    if body["counts"] != {"notes": len(notes), "beats": len(beats)}:
        raise _fail("The recorded counts do not match the content")


def build_normalized_reference(
    *,
    family_id: str,
    version_id: str,
    arrangement: str,
    trust_tier: str,
    tuning: list[int],
    capo: int,
    package_sha256: str,
    recording_sha256: str,
    extractor: str,
    extractor_version: str,
    notes: list[DiffNote],
    beats: list[Beat],
) -> dict[str, Any]:
    """Validate and freeze one arrangement; the result carries its own digest."""
    body: dict[str, Any] = {
        "schema": SCHEMA,
        "family_id": family_id,
        "version_id": version_id,
        "arrangement": arrangement,
        "trust_tier": trust_tier,
        "tuning": list(tuning),
        "capo": capo,
        "provenance": {
            "package_sha256": package_sha256,
            "recording_sha256": recording_sha256,
            "extractor": extractor,
            "extractor_version": extractor_version,
        },
        "notes": [
            {
                "onset_seconds": n.onset_seconds,
                "duration_seconds": n.duration_seconds,
                "midi": n.midi,
                "string": n.string,
                "fret": n.fret,
            }
            for n in notes
        ],
        "beats": [{"time_seconds": b.time_seconds, "downbeat": b.downbeat} for b in beats],
        "counts": {"notes": len(notes), "beats": len(beats)},
    }
    _check_body(body)
    return {**body, "digest": _digest(body)}


def verify_normalized_reference(reference: object) -> None:
    """Refuse anything that is not exactly a well-formed, digest-matching reference."""
    if not isinstance(reference, dict) or set(reference) != _TOP_KEYS:
        raise _fail("The reference must have exactly the normalized fields")
    body = {k: v for k, v in reference.items() if k != "digest"}
    _check_body(body)
    if reference["digest"] != _digest(body):
        raise _fail("The reference digest does not match its contents")


def to_diff_notes(reference: dict[str, Any]) -> list[DiffNote]:
    """The notes of a verified reference, ready for the differential metrics."""
    verify_normalized_reference(reference)
    return [
        DiffNote(n["onset_seconds"], n["duration_seconds"], n["midi"], n["string"], n["fret"])
        for n in reference["notes"]
    ]


def assigned_split(reference: dict[str, Any], splits_manifest: dict[str, object]) -> str:
    """Split of the reference's family in a frozen manifest; an unknown family is refused."""
    verify_normalized_reference(reference)
    try:
        return split_for(splits_manifest, reference["family_id"])
    except SplitError as exc:
        raise _fail(str(exc)) from exc


def write_normalized_reference(reference: dict[str, Any], out: Path) -> Path:
    """Write a verified reference as JSON, only outside the repository checkout."""
    verify_normalized_reference(reference)
    out = Path(out).expanduser().resolve()
    refuse_output_inside_repository_checkout(out)
    if out.suffix.lower() != ".json":
        raise _fail("The output must be a .json file")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(reference, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return out


def read_normalized_reference(path: Path) -> dict[str, Any]:
    """Load and verify a reference file."""
    try:
        reference = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise _fail("The reference file is unreadable or malformed") from exc
    verify_normalized_reference(reference)
    return reference  # type: ignore[no-any-return]
