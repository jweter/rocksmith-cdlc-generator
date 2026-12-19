from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from rocksmith_cdlc_generator.canonical_corpus_splits import (
    SongRecord,
    freeze_splits,
    opaque_family_id,
)
from rocksmith_cdlc_generator.canonical_normalized_reference import (
    Beat,
    NormalizedReferenceError,
    assigned_split,
    build_normalized_reference,
    read_normalized_reference,
    to_diff_notes,
    verify_normalized_reference,
    write_normalized_reference,
)
from rocksmith_cdlc_generator.corpus_differential import DiffNote

SECRET = "unit-test-secret-0123456789"
FAMILY = opaque_family_id("synthetic family one", SECRET)
HASH_A = "a" * 64
HASH_B = "b" * 64


def _build(**overrides: object) -> dict:
    args: dict = {
        "family_id": FAMILY,
        "version_id": "v1",
        "arrangement": "bass",
        "trust_tier": "A",
        "tuning": [0, 0, 0, 0, 0, 0],
        "capo": 0,
        "package_sha256": HASH_A,
        "recording_sha256": HASH_B,
        "extractor": "pinned-bridge",
        "extractor_version": "1.0.0",
        "notes": [DiffNote(0.5, 0.25, 40, 0, 0), DiffNote(1.0, 0.5, 43, 0, 3)],
        "beats": [Beat(0.0, True), Beat(0.5, False), Beat(1.0, False)],
    }
    args.update(overrides)
    return build_normalized_reference(**args)


def test_build_verifies_and_round_trips_through_a_file(tmp_path: Path) -> None:
    reference = _build()
    verify_normalized_reference(reference)
    assert reference["counts"] == {"notes": 2, "beats": 3}
    path = write_normalized_reference(reference, tmp_path / "ref.json")
    assert read_normalized_reference(path) == reference


def test_digest_is_deterministic_and_changes_with_any_bound_field() -> None:
    base = _build()
    assert _build()["digest"] == base["digest"]
    assert _build(recording_sha256="c" * 64)["digest"] != base["digest"]
    assert _build(package_sha256="c" * 64)["digest"] != base["digest"]
    assert _build(version_id="v2")["digest"] != base["digest"]
    assert _build(extractor_version="1.0.1")["digest"] != base["digest"]


def test_diff_notes_feed_the_differential_metrics_unchanged() -> None:
    notes = [DiffNote(0.5, 0.25, 40, 0, 0), DiffNote(1.0, 0.5, 43, None, None)]
    assert to_diff_notes(_build(notes=notes)) == notes


@pytest.mark.parametrize(
    "overrides",
    [
        {"family_id": "Not Opaque"},
        {"family_id": "A" * 64},
        {"version_id": "bad version!"},
        {"version_id": ""},
        {"arrangement": "keys"},
        {"trust_tier": "D"},
        {"tuning": [0] * 5},
        {"tuning": [0, 0, 0, 0, 0, 99]},
        {"tuning": [0, 0, 0, 0, 0, True]},
        {"capo": -1},
        {"capo": 25},
        {"package_sha256": "short"},
        {"recording_sha256": "G" * 64},
        {"extractor": ""},
        {"extractor_version": "has space"},
        {"notes": []},
        {"beats": []},
        {"notes": [DiffNote(1.0, 0.5, 40), DiffNote(0.5, 0.5, 40)]},
        {"notes": [DiffNote(0.5, 0.5, 128)]},
        {"notes": [DiffNote(0.5, 0.5, -1)]},
        {"notes": [DiffNote(0.5, 0.5, 40, 6, 0)]},
        {"notes": [DiffNote(0.5, 0.5, 40, 0, 25)]},
        {"notes": [DiffNote(0.5, 0.5, 40, 0, None)]},
        {"beats": [Beat(0.5, True), Beat(0.5, False)]},
        {"beats": [Beat(1.0, True), Beat(0.5, False)]},
        {"beats": [Beat(0.5, 1)]},  # type: ignore[arg-type]
    ],
)
def test_build_refuses_malformed_input(overrides: dict) -> None:
    with pytest.raises(NormalizedReferenceError):
        _build(**overrides)


def test_verify_refuses_edits_and_foreign_shapes() -> None:
    reference = _build()
    tampered = copy.deepcopy(reference)
    tampered["notes"][0]["midi"] = 41
    with pytest.raises(NormalizedReferenceError, match="digest"):
        verify_normalized_reference(tampered)
    extra = {**reference, "title": "Some Song"}
    with pytest.raises(NormalizedReferenceError, match="exactly"):
        verify_normalized_reference(extra)
    missing = {k: v for k, v in reference.items() if k != "counts"}
    with pytest.raises(NormalizedReferenceError, match="exactly"):
        verify_normalized_reference(missing)
    foreign: tuple[object, ...] = (None, [], "text", 7)
    for not_a_dict in foreign:
        with pytest.raises(NormalizedReferenceError):
            verify_normalized_reference(not_a_dict)


def test_verify_refuses_a_note_with_extra_private_fields() -> None:
    reference = _build()
    reference["notes"][0]["title"] = "Some Song"
    with pytest.raises(NormalizedReferenceError, match="exactly"):
        verify_normalized_reference(reference)


def test_verify_refuses_count_mismatch_even_with_a_matching_digest() -> None:
    reference = _build()
    body = {k: v for k, v in reference.items() if k != "digest"}
    body["counts"] = {"notes": 99, "beats": 3}
    from rocksmith_cdlc_generator.canonical_normalized_reference import _digest

    with pytest.raises(NormalizedReferenceError, match="counts"):
        verify_normalized_reference({**body, "digest": _digest(body)})


def test_non_finite_numbers_in_a_file_are_refused(tmp_path: Path) -> None:
    reference = _build()
    path = write_normalized_reference(reference, tmp_path / "ref.json")
    text = path.read_text(encoding="utf-8").replace('"onset_seconds": 0.5', '"onset_seconds": NaN', 1)
    path.write_text(text, encoding="utf-8")
    with pytest.raises(NormalizedReferenceError):
        read_normalized_reference(path)


def test_unreadable_file_is_refused(tmp_path: Path) -> None:
    missing = tmp_path / "nope.json"
    with pytest.raises(NormalizedReferenceError, match="unreadable"):
        read_normalized_reference(missing)
    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    with pytest.raises(NormalizedReferenceError, match="unreadable"):
        read_normalized_reference(broken)


def test_assigned_split_uses_the_frozen_manifest() -> None:
    manifest = freeze_splits([SongRecord(FAMILY, "v1", "bass")], "can-04-test")
    assert assigned_split(_build(), manifest) in {"development", "validation", "held_out"}


def test_assigned_split_refuses_a_family_outside_the_manifest() -> None:
    other = opaque_family_id("synthetic family two", SECRET)
    manifest = freeze_splits([SongRecord(other, "v1", "bass")], "can-04-test")
    with pytest.raises(NormalizedReferenceError, match="not in the frozen manifest"):
        assigned_split(_build(), manifest)


def test_writer_refuses_a_non_json_name(tmp_path: Path) -> None:
    with pytest.raises(NormalizedReferenceError, match=".json"):
        write_normalized_reference(_build(), tmp_path / "ref.txt")


def test_writer_refuses_an_unverified_reference(tmp_path: Path) -> None:
    reference = _build()
    reference["capo"] = 3
    with pytest.raises(NormalizedReferenceError):
        write_normalized_reference(reference, tmp_path / "ref.json")
    assert not (tmp_path / "ref.json").exists()


def test_written_file_holds_no_path_or_title_fields(tmp_path: Path) -> None:
    path = write_normalized_reference(_build(), tmp_path / "ref.json")
    text = path.read_text(encoding="utf-8").lower()
    for forbidden in ("title", "artist", "path", "filename"):
        assert forbidden not in json.loads(text) and f'"{forbidden}"' not in text
