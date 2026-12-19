"""Frozen song-family splits (#866 CAN-06): no private data, only opaque identifiers."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from rocksmith_cdlc_generator.canonical_corpus_splits import (
    SPLITS,
    SongRecord,
    SplitError,
    assign_family,
    check_no_leakage,
    extend_splits,
    freeze_splits,
    main,
    opaque_family_id,
    split_for,
    verify_manifest,
)

SECRET = "a-private-secret-of-sufficient-length"
FRACTIONS = (0.6, 0.2, 0.2)


def _family(n: int) -> str:
    return opaque_family_id(f"artist {n} - song {n}", SECRET)


def _records(families: range, versions: int = 2, arrangements=("bass", "lead", "rhythm")) -> list[SongRecord]:
    return [
        SongRecord(_family(n), f"v{v}", arr)
        for n in families
        for v in range(versions)
        for arr in arrangements
    ]


def test_opaque_ids_are_stable_keyed_and_hide_the_title() -> None:
    a = opaque_family_id("Artist - Song", SECRET)
    assert a == opaque_family_id("  artist - song ", SECRET)
    assert a != opaque_family_id("Artist - Song", SECRET + "x")
    assert len(a) == 64 and "artist" not in a
    with pytest.raises(SplitError):
        opaque_family_id("", SECRET)
    with pytest.raises(SplitError):
        opaque_family_id("x", "short")


def test_every_version_and_arrangement_of_a_family_lands_in_one_split() -> None:
    records = _records(range(60))
    manifest = freeze_splits(records, "corpus-2026-12")
    counts = check_no_leakage(manifest, records)
    assert sum(counts.values()) == len(records)
    for n in range(60):
        family = _family(n)
        assert {split_for(manifest, family)} <= set(SPLITS)


def test_batch_leakage_verifies_manifest_only_once(monkeypatch: pytest.MonkeyPatch) -> None:
    from rocksmith_cdlc_generator import canonical_corpus_splits as splits

    records = _records(range(120))
    manifest = freeze_splits(records, "corpus-2026-12")
    expected = {s: 0 for s in SPLITS}
    for record in records:
        expected[assign_family(record.family_id, "corpus-2026-12", FRACTIONS)] += 1
    calls = 0

    def counted_verify(value: dict[str, object]) -> None:
        nonlocal calls
        calls += 1
        verify_manifest(value)

    monkeypatch.setattr(splits, "verify_manifest", counted_verify)
    assert check_no_leakage(manifest, records) == expected
    assert calls == 1
    # The batch fast path still fails closed when a later family is unknown.
    calls = 0
    with pytest.raises(SplitError, match="extend"):
        check_no_leakage(manifest, [*records[:3], *_records(range(120, 121))])
    assert calls == 1


def test_leakage_check_rejects_empty_duplicate_and_incomplete_batches() -> None:
    records = _records(range(2))
    manifest = freeze_splits(records, "corpus-2026-12")
    with pytest.raises(SplitError, match="At least one"):
        check_no_leakage(manifest, [])
    with pytest.raises(SplitError, match="Duplicate"):
        check_no_leakage(manifest, [records[0], records[0]])
    with pytest.raises(SplitError, match="version"):
        check_no_leakage(manifest, [SongRecord(records[0].family_id, " ", "bass")])


@pytest.mark.parametrize("fractions", [(float("nan"), 0.2, 0.2), (float("inf"), 0.2, 0.2)])
def test_nonfinite_split_fractions_refused(fractions: tuple[float, float, float]) -> None:
    with pytest.raises(SplitError, match="Fractions"):
        freeze_splits(_records(range(2)), "corpus-2026-12", fractions)


def test_recomputed_manifest_digest_cannot_hide_invalid_metadata() -> None:
    from rocksmith_cdlc_generator.canonical_corpus_splits import _canonical_digest

    manifest = freeze_splits(_records(range(2)), "corpus-2026-12")
    for updates in (
        {"counts": {s: 999 for s in SPLITS}},
        {"generation": 0},
        {"generation": 2, "parent_digest": None},
        {"salt_label": "private song"},
        {"unexpected": "extra"},
        {"assignments": {}, "counts": {s: 0 for s in SPLITS}},
    ):
        tampered = {**manifest, **updates}
        tampered["digest"] = _canonical_digest({k: v for k, v in tampered.items() if k != "digest"})
        with pytest.raises(SplitError):
            verify_manifest(tampered)


def test_assignment_is_deterministic_and_independent_of_input_order() -> None:
    records = _records(range(40))
    a = freeze_splits(records, "corpus-2026-12")
    b = freeze_splits(list(reversed(records)), "corpus-2026-12")
    assert a == b
    assert freeze_splits(records, "another-salt")["assignments"] != a["assignments"]


def test_proportions_follow_the_fractions_on_a_large_corpus() -> None:
    families = [opaque_family_id(f"f{n}", SECRET) for n in range(3000)]
    seen = {s: 0 for s in SPLITS}
    for family in families:
        seen[assign_family(family, "corpus-2026-12", FRACTIONS)] += 1
    for split, fraction in zip(SPLITS, FRACTIONS, strict=True):
        assert abs(seen[split] / 3000 - fraction) < 0.04


def test_extending_never_moves_an_existing_family_and_chains_the_digest() -> None:
    first = freeze_splits(_records(range(30)), "corpus-2026-12")
    second = extend_splits(first, _records(range(20, 50)))
    assert second["generation"] == 2 and second["parent_digest"] == first["digest"]
    for family, split in first["assignments"].items():  # type: ignore[union-attr]
        assert second["assignments"][family] == split  # type: ignore[index]
    assert len(second["assignments"]) == 50  # type: ignore[arg-type]
    verify_manifest(second)


def test_a_tampered_manifest_is_refused() -> None:
    manifest = freeze_splits(_records(range(10)), "corpus-2026-12")
    family = next(iter(manifest["assignments"]))  # type: ignore[call-overload]
    flipped = json.loads(json.dumps(manifest))
    current = flipped["assignments"][family]
    flipped["assignments"][family] = next(s for s in SPLITS if s != current)
    with pytest.raises(SplitError, match="digest"):
        verify_manifest(flipped)
    # even with the digest recomputed, the rule check catches a moved family
    from rocksmith_cdlc_generator.canonical_corpus_splits import _canonical_digest

    body = {k: v for k, v in flipped.items() if k != "digest"}
    flipped["digest"] = _canonical_digest(body)
    with pytest.raises(SplitError, match="deterministic rule"):
        verify_manifest(flipped)
    with pytest.raises(SplitError):
        verify_manifest({"schema": "other"})


def test_an_unknown_family_must_be_added_by_extending_not_guessed() -> None:
    manifest = freeze_splits(_records(range(5)), "corpus-2026-12")
    with pytest.raises(SplitError, match="extend"):
        split_for(manifest, _family(999))
    with pytest.raises(SplitError, match="extend"):
        check_no_leakage(manifest, _records(range(5, 6)))


@pytest.mark.parametrize(
    "bad", ["", "Artist - Song", "C:/private/song.psarc", "A" * 64, "ab" * 31, "g" * 64]
)
def test_raw_titles_paths_and_malformed_ids_are_never_accepted(bad: str) -> None:
    with pytest.raises(SplitError):
        freeze_splits([SongRecord(bad, "v1", "bass")], "corpus-2026-12")


def test_bad_records_labels_and_fractions_are_refused() -> None:
    family = _family(1)
    with pytest.raises(SplitError, match="At least one"):
        freeze_splits([], "corpus-2026-12")
    with pytest.raises(SplitError, match="Duplicate"):
        freeze_splits([SongRecord(family, "v1", "bass")] * 2, "corpus-2026-12")
    with pytest.raises(SplitError, match="version"):
        freeze_splits([SongRecord(family, " ", "bass")], "corpus-2026-12")
    with pytest.raises(SplitError, match="salt label"):
        freeze_splits([SongRecord(family, "v1", "bass")], "x")
    for bad in [(0.5, 0.5, 0.0), (0.6, 0.3, 0.3), (1.0, 0.0, 0.0)]:
        with pytest.raises(SplitError, match="Fractions"):
            freeze_splits([SongRecord(family, "v1", "bass")], "corpus-2026-12", bad)


def test_the_manifest_holds_only_opaque_ids_and_counts() -> None:
    manifest = freeze_splits(_records(range(8)), "corpus-2026-12")
    assert set(manifest) == {
        "schema", "salt_label", "fractions", "generation", "parent_digest",
        "assignments", "counts", "digest",
    }  # fmt: skip
    text = json.dumps(manifest)
    assert "artist" not in text and "song" not in text
    assert all(len(k) == 64 for k in manifest["assignments"])  # type: ignore[union-attr]


def test_the_cli_freezes_extends_and_checks_outside_the_checkout(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def write_records(name: str, families: range) -> Path:
        path = tmp_path / name
        path.write_text(
            json.dumps(
                [
                    {"family_id": r.family_id, "version_id": r.version_id, "arrangement": r.arrangement}
                    for r in _records(families)
                ]
            ),
            encoding="utf-8",
        )
        return path

    first, out = write_records("a.json", range(12)), tmp_path / "out" / "splits.json"
    assert main(["freeze", "--records", str(first), "--salt-label", "corpus-2026-12", "--out", str(out)]) == 0
    assert json.loads(capsys.readouterr().out)["counts"]
    assert main(["check", "--manifest", str(out), "--records", str(first)]) == 0
    assert json.loads(capsys.readouterr().out)["verdict"] == "PASS"
    more = write_records("b.json", range(10, 20))
    out2 = tmp_path / "out" / "splits2.json"
    assert main(["extend", "--manifest", str(out), "--records", str(more), "--out", str(out2)]) == 0
    capsys.readouterr()
    assert json.loads(out2.read_text(encoding="utf-8"))["generation"] == 2
    # the first manifest does not know the new families, so a check against them fails
    assert main(["check", "--manifest", str(out), "--records", str(more)]) == 2
    assert "FAIL" in capsys.readouterr().out


def test_the_cli_refuses_to_write_inside_the_checkout_and_non_json(tmp_path: Path) -> None:
    records = tmp_path / "r.json"
    records.write_text(
        json.dumps([{"family_id": _family(1), "version_id": "v1", "arrangement": "bass"}]),
        encoding="utf-8",
    )
    inside = Path(__file__).resolve().parents[1] / "splits-should-not-exist.json"
    args = ["freeze", "--records", str(records), "--salt-label", "corpus-2026-12"]
    assert main([*args, "--out", str(inside)]) == 2
    assert not inside.exists()
    assert main([*args, "--out", str(tmp_path / "x.txt")]) == 2
