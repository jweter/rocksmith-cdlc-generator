"""Frozen development / validation / held-out splits by song family (#866, CAN-06).

The canonical official-song corpus must not leak between splits: every version and
arrangement of a song family lands in the same split, a refresh for newly acquired
songs never moves a family that was already assigned, and the whole assignment is bound
to a digest so a later edit is detectable.

The module sees only opaque family identifiers (64 hex characters, produced by
``opaque_family_id`` with a private secret). It never reads audio, packages, titles or
paths, and a manifest that names a family any other way is refused, so the frozen file is
safe to keep next to sanitized evidence. Assignment is a pure function of the identifier
and the manifest's salt label: no random state, no ordering dependence.

This protects benchmark integrity only. It says nothing about engine accuracy.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from .corpus_differential_harness import (
    CorpusDifferentialHarnessError,
    refuse_output_inside_repository_checkout,
)

SCHEMA = "rocksmith-canonical-corpus-splits/v1"
SPLITS = ("development", "validation", "held_out")
DEFAULT_FRACTIONS = (0.6, 0.2, 0.2)
_FAMILY_ID = re.compile(r"^[0-9a-f]{64}$")
_LABEL = re.compile(r"^[A-Za-z0-9._-]{3,64}$")


class SplitError(ValueError):
    """The records or manifest cannot be split safely; nothing is assigned."""


@dataclass(frozen=True)
class SongRecord:
    """One arrangement of one version of a song; only the family decides the split."""

    family_id: str
    version_id: str
    arrangement: str


def opaque_family_id(family_key: str, secret: str) -> str:
    """Keyed digest of a private family key (for example, a normalized title and artist)."""
    if not family_key.strip() or len(secret) < 16:
        raise SplitError("A non-empty family key and a secret of at least 16 characters are required")
    return hmac.new(secret.encode(), family_key.strip().casefold().encode(), hashlib.sha256).hexdigest()


def _validate_fractions(fractions: tuple[float, float, float]) -> None:
    if (
        len(fractions) != 3
        or any(not isinstance(f, (int, float)) or isinstance(f, bool) or not 0 < f <= 1 for f in fractions)
        or abs(sum(fractions) - 1.0) > 1e-9
    ):
        raise SplitError("Fractions must be three positive numbers that sum to 1")


def assign_family(family_id: str, salt_label: str, fractions: tuple[float, float, float]) -> str:
    """Deterministic split for one family; independent of every other family."""
    if not isinstance(family_id, str) or not _FAMILY_ID.fullmatch(family_id):
        raise SplitError("Family identifiers must be opaque 64-character lowercase hex digests")
    _validate_fractions(fractions)
    digest = hashlib.sha256(f"{salt_label}|{family_id}".encode()).digest()
    point = int.from_bytes(digest[:8], "big") / 2**64
    if point < fractions[0]:
        return SPLITS[0]
    if point < fractions[0] + fractions[1]:
        return SPLITS[1]
    return SPLITS[2]


def _canonical_digest(body: dict[str, object]) -> str:
    text = json.dumps(body, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def _families(records: list[SongRecord]) -> list[str]:
    if not records:
        raise SplitError("At least one song record is required")
    for record in records:
        if not isinstance(record.family_id, str) or not _FAMILY_ID.fullmatch(record.family_id):
            raise SplitError("Family identifiers must be opaque 64-character lowercase hex digests")
        if (
            not isinstance(record.version_id, str) or not record.version_id.strip()
            or not isinstance(record.arrangement, str) or not record.arrangement.strip()
        ):
            raise SplitError("Each record needs a version and an arrangement")
    keys = [(r.family_id, r.version_id, r.arrangement) for r in records]
    if len(set(keys)) != len(keys):
        raise SplitError("Duplicate family, version and arrangement records")
    return sorted({r.family_id for r in records})


def _manifest(
    assignments: dict[str, str],
    salt_label: str,
    fractions: tuple[float, float, float],
    parent_digest: str | None,
    generation: int,
) -> dict[str, object]:
    body: dict[str, object] = {
        "schema": SCHEMA,
        "salt_label": salt_label,
        "fractions": list(fractions),
        "generation": generation,
        "parent_digest": parent_digest,
        "assignments": dict(sorted(assignments.items())),
        "counts": {s: sum(1 for v in assignments.values() if v == s) for s in SPLITS},
    }
    return {**body, "digest": _canonical_digest(body)}


def freeze_splits(
    records: list[SongRecord],
    salt_label: str,
    fractions: tuple[float, float, float] = DEFAULT_FRACTIONS,
) -> dict[str, object]:
    """Assign every family and return the digest-bound manifest (generation 1)."""
    if not isinstance(salt_label, str) or not _LABEL.fullmatch(salt_label):
        raise SplitError("The salt label must be 3-64 characters of letters, digits, '.', '_' or '-'")
    _validate_fractions(fractions)
    assignments = {f: assign_family(f, salt_label, fractions) for f in _families(records)}
    return _manifest(assignments, salt_label, fractions, None, 1)


def verify_manifest(manifest: dict[str, object]) -> None:
    """Refuse a manifest whose digest, schema or assignments do not hold together."""
    fields = {"schema", "salt_label", "fractions", "generation", "parent_digest", "assignments", "counts", "digest"}
    if not isinstance(manifest, dict) or set(manifest) != fields:
        raise SplitError("The manifest is malformed")
    if manifest["schema"] != SCHEMA:
        raise SplitError("Unknown manifest schema")
    body = {k: v for k, v in manifest.items() if k != "digest"}
    if manifest["digest"] != _canonical_digest(body):
        raise SplitError("The manifest digest does not match its contents")
    assignments = manifest["assignments"]
    raw_fractions = manifest["fractions"]
    salt = manifest["salt_label"]
    generation = manifest["generation"]
    parent = manifest["parent_digest"]
    counts = manifest["counts"]
    if not isinstance(assignments, dict) or not assignments or not isinstance(raw_fractions, list):
        raise SplitError("The manifest is malformed")
    if not isinstance(salt, str) or not _LABEL.fullmatch(salt):
        raise SplitError("The manifest salt label is invalid")
    fractions = tuple(raw_fractions)
    _validate_fractions(fractions)  # type: ignore[arg-type]
    if type(generation) is not int or generation < 1:
        raise SplitError("The manifest generation is invalid")
    if generation == 1:
        if parent is not None:
            raise SplitError("The first manifest must not have a parent digest")
    elif not isinstance(parent, str) or not _FAMILY_ID.fullmatch(parent):
        raise SplitError("An extended manifest needs a parent digest")

    expected_counts = {split: 0 for split in SPLITS}
    for family, split in assignments.items():
        if split not in SPLITS or not isinstance(family, str) or not _FAMILY_ID.fullmatch(family):
            raise SplitError("The manifest holds an invalid assignment")
        if split != assign_family(family, salt, fractions):  # type: ignore[arg-type]
            raise SplitError("An assignment disagrees with the deterministic rule")
        expected_counts[split] += 1
    if not isinstance(counts, dict) or counts != expected_counts or any(type(n) is not int for n in counts.values()):
        raise SplitError("The manifest counts disagree with its assignments")


def _lookup_verified_split(assignments: dict[str, str], family_id: str) -> str:
    """Look up one family only after the caller has verified the manifest."""
    if family_id not in assignments:
        raise SplitError("The family is not in the frozen manifest; extend it instead")
    return assignments[family_id]


def split_for(manifest: dict[str, object], family_id: str) -> str:
    """Split of a family in a verified manifest; unknown families are refused, not guessed."""
    verify_manifest(manifest)
    return _lookup_verified_split(manifest["assignments"], family_id)  # type: ignore[arg-type]


def extend_splits(manifest: dict[str, object], records: list[SongRecord]) -> dict[str, object]:
    """Add newly acquired families; every earlier assignment is carried over unchanged."""
    verify_manifest(manifest)
    assignments = dict(manifest["assignments"])  # type: ignore[arg-type]
    fractions = tuple(manifest["fractions"])  # type: ignore[arg-type]
    salt = str(manifest["salt_label"])
    for family in _families(records):
        assignments.setdefault(family, assign_family(family, salt, fractions))  # type: ignore[arg-type]
    return _manifest(
        assignments,
        salt,
        fractions,  # type: ignore[arg-type]
        str(manifest["digest"]),
        int(manifest["generation"]) + 1,  # type: ignore[call-overload]
    )


def check_no_leakage(manifest: dict[str, object], records: list[SongRecord]) -> dict[str, int]:
    """Prove each family, version and arrangement sits in exactly one split; return counts."""
    verify_manifest(manifest)
    _families(records)
    assignments = manifest["assignments"]
    placed: dict[tuple[str, str, str], str] = {}
    family_split: dict[str, str] = {}
    for record in records:
        split = _lookup_verified_split(assignments, record.family_id)  # type: ignore[arg-type]
        if family_split.setdefault(record.family_id, split) != split:
            raise SplitError("A family appears in more than one split")
        key = (record.family_id, record.version_id, record.arrangement)
        if placed.setdefault(key, split) != split:
            raise SplitError("A version or arrangement appears in more than one split")
    counts = {s: 0 for s in SPLITS}
    for split in placed.values():
        counts[split] += 1
    return counts


def _load_records(path: Path) -> list[SongRecord]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return [SongRecord(r["family_id"], r["version_id"], r["arrangement"]) for r in raw]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise SplitError("The records file is unreadable or malformed") from exc


def _write(manifest: dict[str, object], out: Path) -> None:
    out = Path(out).expanduser().resolve()
    refuse_output_inside_repository_checkout(out)
    if out.suffix.lower() != ".json":
        raise SplitError("The output must be a .json file")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    """``cdlc-corpus-splits freeze|extend|check``; writes only outside the checkout."""
    import argparse

    parser = argparse.ArgumentParser(prog="cdlc-corpus-splits", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    freeze = sub.add_parser("freeze", help="Create the first frozen manifest")
    freeze.add_argument("--records", type=Path, required=True)
    freeze.add_argument("--salt-label", required=True)
    freeze.add_argument("--out", type=Path, required=True)
    extend = sub.add_parser("extend", help="Add new families without moving existing ones")
    extend.add_argument("--manifest", type=Path, required=True)
    extend.add_argument("--records", type=Path, required=True)
    extend.add_argument("--out", type=Path, required=True)
    check = sub.add_parser("check", help="Verify the manifest and that the records do not leak")
    check.add_argument("--manifest", type=Path, required=True)
    check.add_argument("--records", type=Path, required=True)
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    try:
        if args.command == "freeze":
            manifest = freeze_splits(_load_records(args.records), args.salt_label)
            _write(manifest, args.out)
            print(json.dumps({"digest": manifest["digest"], "counts": manifest["counts"]}))
            return 0
        manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
        records = _load_records(args.records)
        if args.command == "extend":
            extended = extend_splits(manifest, records)
            _write(extended, args.out)
            print(json.dumps({"digest": extended["digest"], "counts": extended["counts"]}))
            return 0
        print(json.dumps({"verdict": "PASS", "counts": check_no_leakage(manifest, records)}))
        return 0
    except (SplitError, CorpusDifferentialHarnessError, OSError, ValueError) as exc:
        print(json.dumps({"verdict": "FAIL", "reason": str(exc)}))
        return 2
