"""Canonical next-62 admission: merged PR+exact-head CI, not checkbox optimism."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path

import pytest

from rocksmith_cdlc_generator.slice_queue_integrity import GROUP_COUNTS, parse_slice_queue
from rocksmith_cdlc_generator.slice_readiness import (
    SliceReadinessError, classify_queue, item_fingerprint, queue_fingerprint,
    validate_contract, verified_completion_ids,
)

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "engineering" / "rocksmith-slice-dependencies.json"


def _contract() -> dict:
    contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
    # Keep the test issue synthetic. The receipt fingerprints must bind to
    # its synthetic title/criteria, not the separately reviewed live issue.
    completed = {receipt["slice"] for receipt in contract["receipts"]}
    records = parse_slice_queue(_issue_body(completed))
    by_number = {r.number: r for r in records}
    contract["reviewed_queue_git_blob_sha"] = queue_fingerprint(records)
    for receipt in contract["receipts"]:
        receipt["reviewed_item_sha256"] = item_fingerprint(by_number[receipt["slice"]])
    return contract


def _issue_body(completed: set[int] | None = None) -> str:
    completed = set(completed or ())
    lines = ["# Verified public next-62 tracker"]
    number = 0
    for letter, count in GROUP_COUNTS.items():
        lines.append(f"### {letter}. Category")
        for _ in range(count):
            number += 1
            check = "x" if number in completed else " "
            lines.append(
                f"- [{check}] **{number:02}. Concrete engineering slice {number}**"
                f" — Exact-head reviewed acceptance test for item {number}."
            )
    return "\n".join(lines)


def _fake_github(contract: dict, *, broken: str = "", broken_pr: int | None = None):
    receipts: dict[int, list[dict]] = {}
    for receipt in contract["receipts"]:
        receipts.setdefault(receipt["pr"], []).append(receipt)
    def mode_for(pr: int | None) -> str:
        return broken if broken_pr is None or broken_pr == pr else ""

    def fetch(path: str):
        if path.startswith("/pulls/"):
            pr_num = int(path.split("/")[-1])
            receipt = receipts[pr_num][0]
            scenario = mode_for(pr_num)
            return {
                "number": pr_num,
                "state": "closed",
                "merged_at": "2026-11-21T23:00:00Z",
                "merge_commit_sha": ("0" * 40 if scenario == "merge_sha" else receipt["merge_sha"]),
                "head": {"sha": ("1" * 40 if scenario == "head" else receipt["head_sha"])},
            }
        if path.startswith("/commits/"):
            head = path.split("/")[2]
            related_pr = next((p for p, rows in receipts.items() if rows[0]["head_sha"] == head), None)
            scenario = mode_for(related_pr)
            jobs = [
                {"id": 100 + i, "name": name, "status": "completed",
                 "conclusion": "success", "head_sha": head,
                 "app": {"slug": "github-actions"}}
                for i, name in enumerate(contract["required_check_jobs"])
                if not (scenario == "missing_windows" and name == "Windows desktop app")
            ]
            if scenario == "failed_python":
                jobs[0]["conclusion"] = "failure"
            if scenario in {"duplicate_checks", "old_success_new_failure",
                          "old_failure_new_success", "newer_pending"}:
                extra = deepcopy(jobs[0])
                extra["id"] = 1000
                if scenario == "old_success_new_failure":
                    extra["conclusion"] = "failure"
                if scenario == "old_failure_new_success":
                    jobs[0]["conclusion"] = "failure"
                if scenario == "newer_pending":
                    extra["status"] = "in_progress"
                    extra["conclusion"] = None
                # API response order is deliberately adversarial.
                jobs.insert(0, extra)
            if scenario == "partial_checks":
                return {"total_count": len(jobs) + 1, "check_runs": jobs}
            return {"total_count": len(jobs), "check_runs": jobs}
        raise AssertionError(f"Unexpected live proof API call: {path}")
    return fetch


def test_contract_covers_every_id_and_has_no_cycles():
    contract = _contract()
    validate_contract(contract)
    assert [r["slice"] for r in contract["rules"]] == list(range(1, 63))
    assert len(contract["receipts"]) == 38
    assert len({r["slice"] for r in contract["receipts"]}) == 38


def test_verified_merge_proof_unlocks_one_specific_next_slice():
    contract = _contract()
    done = {r["slice"] for r in contract["receipts"]}
    body = _issue_body(done)
    records = parse_slice_queue(body)
    proof = verified_completion_ids(contract, records, _fake_github(contract))
    assert proof == frozenset(done)
    report = classify_queue(body, contract, proof)
    assert report["next_slice_number"] == 48  # Next slice after reconciling #839 (45) receipt; 46 stays BLOCKED on external evidence
    assert 10 in report["verified_completed_numbers"]
    assert 21 in report["verified_completed_numbers"]
    assert 28 in report["verified_completed_numbers"]
    assert 11 in report["blocked_numbers"]  # No independently authorized Windows network sandbox
    assert 12 in report["blocked_numbers"]  # Depends on #11
    assert 31 in report["verified_completed_numbers"]  # Exact-head merge and acceptance proof from #813
    assert 32 in report["verified_completed_numbers"]  # Exact-head merge and acceptance proof from #814
    assert 38 in report["verified_completed_numbers"]  # Exact-head merge and acceptance proof from #825
    assert 39 in report["verified_completed_numbers"]  # Exact-head merge and acceptance proof from #831
    assert 42 in report["verified_completed_numbers"]  # Exact-head merge and acceptance proof from #836
    assert 43 in report["verified_completed_numbers"]  # Exact-head merge and acceptance proof from #837
    assert 44 in report["verified_completed_numbers"]  # Unblocked now that 42/43 are receipted
    assert 45 in report["verified_completed_numbers"]  # Exact-head merge and acceptance proof from #839
    assert 49 in report["verified_completed_numbers"]  # Unblocked now that 44 is admitted
    assert 46 in report["blocked_numbers"]  # Receipted dependency 45 met; still gated on PRIVATE_77_SECOND_LANDMARK_AVAILABLE
    assert report["auto_execution_authorized"] is False
    assert report["model_execution_authorized"] is False
    assert report["musical_pass_proven"] is False


@pytest.mark.parametrize("broken", [
    "merge_sha", "head", "missing_windows", "failed_python",
    "partial_checks", "old_success_new_failure", "newer_pending",
])
def test_missing_or_stale_exact_head_proof_never_unlocks_dependency(broken: str):
    contract = _contract()
    done = {r["slice"] for r in contract["receipts"]}
    body = _issue_body(done)
    confirmed = verified_completion_ids(
        contract, parse_slice_queue(body), _fake_github(contract, broken=broken)
    )
    assert 9 not in confirmed
    report = classify_queue(body, contract, confirmed)
    row18 = next(r for r in report["details"] if r["slice"] == 18)
    assert row18["status"] == "BLOCKED"
    assert {9, 10}.issubset(set(row18["missing_slices"]))
    assert 9 in report["checked_but_unverified_numbers"]


def test_checked_box_without_pr_receipt_does_not_unlock_dependency():
    contract = _contract()
    contract["receipts"] = [r for r in contract["receipts"] if r["slice"] != 10]
    done = {r["slice"] for r in _contract()["receipts"]}
    body = _issue_body(done)
    verified = verified_completion_ids(contract, parse_slice_queue(body), _fake_github(contract))
    report = classify_queue(body, contract, verified)
    assert 10 in report["checked_but_unverified_numbers"]
    assert 10 in next(r for r in report["details"] if r["slice"] == 18)["missing_slices"]


def test_external_evidence_cannot_be_inferred_from_checked_prs():
    contract = _contract()
    body = _issue_body({9})
    report = classify_queue(body, contract, frozenset({9}))
    row11 = next(r for r in report["details"] if r["slice"] == 11)
    assert row11["status"] == "BLOCKED"
    assert "WINDOWS_HOME_NETWORK_SANDBOX_AUTHORIZED" in row11["missing_evidence"]
    row18 = next(r for r in report["details"] if r["slice"] == 18)
    assert "OWNER_APPROVED_OFFLINE_MODEL_PILOT" in row18["missing_evidence"]
    assert "AVAILABLE_RAM_7_GIB" in row18["missing_evidence"]


def test_permissive_checkbox_payload_is_refused():
    contract = _contract()
    with pytest.raises(SliceReadinessError, match="PROOF_FOR_UNCHECKED_SLICE"):
        classify_queue(_issue_body(set()), contract, frozenset({9}))


def test_missing_graph_entry_wrong_id_cycle_and_unsafe_evidence_fail_closed():
    contract = _contract()
    for mutate, code in [
        (lambda c: c["rules"].pop(), "PREREQUISITE_RULE_COVERAGE_INVALID"),
        (lambda c: c["rules"][0].update(slice=2), "PREREQUISITE_RULE_ORDER_INVALID"),
        (lambda c: c["rules"][8].update(requires_completed=[10]), "PREREQUISITE_CYCLE"),
        (lambda c: c["rules"][10].update(requires_external_evidence=["owner says yes"]),
         "EXTERNAL_EVIDENCE_KEY_INVALID"),
        (lambda c: c["receipts"][0].update(head_sha="wrong"), "MERGE_RECEIPT_INVALID"),
        (lambda c: c["receipts"][0].update(reviewed_item_sha256="wrong"),
         "MERGE_RECEIPT_INVALID"),
    ]:
        damaged = deepcopy(contract)
        mutate(damaged)
        with pytest.raises(SliceReadinessError, match=code):
            validate_contract(damaged)


def test_duplicate_and_unreferenced_source_evidence_not_accepted():
    contract = _contract()
    damaged = deepcopy(contract)
    damaged["receipts"].append(damaged["receipts"][0])
    with pytest.raises(SliceReadinessError, match="MERGE_RECEIPT_INVALID"):
        validate_contract(damaged)


def test_no_private_media_or_path_in_public_decision():
    contract = _contract()
    body = _issue_body({9})
    decision = classify_queue(body, contract, frozenset({9}))
    serialized = json.dumps(decision)
    for forbidden in ("C:\\", ".wav", ".psarc", "audio/", "private/"):
        assert forbidden not in serialized


def test_director_does_not_grant_unverified_new_slice(monkeypatch):
    # The policy bridge must not consult external evidence or Github if a PR
    # already needs servicing, and it must fail closed on an invalid queue.
    from engineering import execution_director as director

    pending = {"state": "SERVICE_EXISTING_WORK", "allow_new_slice": False}
    monkeypatch.setattr(director, "github", lambda _path: (_ for _ in ()).throw(
        AssertionError("No GitHub action permitted while servicing open PR")
    ))
    actual, evidence = director._admit_next_canonical_slice(pending)
    assert actual == pending
    assert actual["allow_new_slice"] is False
    assert evidence["auto_execution_authorized"] is False

    clean = {"state": "EXECUTE_NEXT_SLICE", "allow_new_slice": True}
    policy, evidence = director._admit_next_canonical_slice(clean)
    assert policy["state"] == "HOLD"
    assert policy["allow_new_slice"] is False
    assert evidence["status"] == "BLOCKED_EVIDENCE_INVALID_OR_UNAVAILABLE"


def test_director_takes_only_current_issue_with_independent_git_proof(monkeypatch):
    from engineering import execution_director as director

    contract = _contract()
    # The real director loads reviewed live-issue hashes from disk. Inject
    # the same independently reviewed contract, re-bound to THIS synthetic
    # test issue, rather than silently weakening production hash checks.
    original_load = director.load
    monkeypatch.setattr(
        director, "load",
        lambda path, default: contract if path == director.SLICE_DEPENDENCIES
        else original_load(path, default),
    )
    done = {r["slice"] for r in contract["receipts"]}
    mock = _fake_github(contract)
    def github(path: str):
        if path == "/issues/796":
            return {"body": _issue_body(done)}
        return mock(path)
    monkeypatch.setattr(director, "github", github)
    clean = {"state": "EXECUTE_NEXT_SLICE", "allow_new_slice": True}
    policy, evidence = director._admit_next_canonical_slice(clean)
    assert policy["state"] == "EXECUTE_NEXT_SLICE"
    assert policy["allow_new_slice"] is True
    assert policy["next_slice_number"] == 48
    assert policy["advisory_only"] is True
    assert evidence["model_execution_authorized"] is False


def test_director_blocks_issue_edited_during_live_merge_verification(monkeypatch):
    from engineering import execution_director as director

    contract = _contract()
    original_load = director.load
    monkeypatch.setattr(
        director, "load",
        lambda path, default: contract if path == director.SLICE_DEPENDENCIES
        else original_load(path, default),
    )
    completed = {r["slice"] for r in contract["receipts"]}
    valid_body = _issue_body(completed)
    mock = _fake_github(contract)
    issue_reads = [valid_body, valid_body + "\\n# Changed while checks were in flight"]
    def github(path: str):
        if path == "/issues/796":
            return {"body": issue_reads.pop(0)}
        return mock(path)
    monkeypatch.setattr(director, "github", github)
    policy, report = director._admit_next_canonical_slice({
        "state": "EXECUTE_NEXT_SLICE", "allow_new_slice": True,
    })
    assert policy["state"] == "HOLD"
    assert policy["allow_new_slice"] is False
    assert "next_slice_number" not in policy
    assert report["auto_execution_authorized"] is False


def test_completed_task_rewrite_invalidates_old_verified_merge_proof():
    contract = _contract()
    done = {receipt["slice"] for receipt in contract["receipts"]}
    original = _issue_body(done)
    verified_before = verified_completion_ids(
        contract, parse_slice_queue(original), _fake_github(contract)
    )
    assert 9 in verified_before
    # Checkbox, PR merge and CI all still match, but the criterion changed.
    mutated = original.replace(
        "Exact-head reviewed acceptance test for item 9.",
        "New acceptance criterion requires different evidence for item 9.",
    )
    # A changed acceptance rule requires graph review even before checking
    # individual completed-item receipts; previous CI cannot authorize it.
    with pytest.raises(SliceReadinessError, match="QUEUE_CONTENT_REVISION_CHANGED"):
        verified_completion_ids(
            contract, parse_slice_queue(mutated), _fake_github(contract)
        )
    with pytest.raises(SliceReadinessError, match="QUEUE_CONTENT_REVISION_CHANGED"):
        classify_queue(mutated, contract, verified_before)


def test_repository_receipt_bound_to_actual_reviewed_item_text():
    from rocksmith_cdlc_generator.slice_queue_integrity import SliceRecord
    raw = json.loads(CONTRACT.read_text(encoding="utf-8"))
    nine = next(r for r in raw["receipts"] if r["slice"] == 9)
    canonical = SliceRecord(
        number=9, group="A", completed=True,
        title="Windows Job Object containment",
        acceptance="OS-enforced child-tree memory/process cap with termination proof",
    )
    assert nine["reviewed_item_sha256"] == item_fingerprint(canonical)


def test_checkbox_progress_does_not_stale_reviewed_task_semantics():
    contract = _contract()
    before = parse_slice_queue(_issue_body({9}))
    after = parse_slice_queue(_issue_body({9, 10}))
    assert queue_fingerprint(before) == queue_fingerprint(after)
    assert contract["reviewed_queue_git_blob_sha"] == queue_fingerprint(before)


def test_reviewed_queue_revision_missing_or_mismatched_blocks_instead_of_guessing():
    contract = _contract()
    body = _issue_body({9})
    del contract["reviewed_queue_git_blob_sha"]
    with pytest.raises(SliceReadinessError, match="REVIEWED_QUEUE_REVISION_MISSING"):
        classify_queue(body, contract, frozenset())
    contract = _contract()
    contract["reviewed_queue_git_blob_sha"] = "0" * 40
    with pytest.raises(SliceReadinessError, match="QUEUE_CONTENT_REVISION_CHANGED"):
        classify_queue(body, contract, frozenset())


def test_live_repository_receipt_graph_has_sha_format():
    raw = json.loads(CONTRACT.read_text(encoding="utf-8"))
    assert len(raw["reviewed_queue_git_blob_sha"]) == 40
    assert len(raw["receipts"]) == 38
    assert all(len(x["reviewed_item_sha256"]) == 64 for x in raw["receipts"])


@pytest.mark.parametrize("scenario", ["duplicate_checks", "old_failure_new_success"])
def test_latest_successful_ci_run_wins_even_if_older_attempt_was_repeated(scenario):
    contract = _contract()
    done = {receipt["slice"] for receipt in contract["receipts"]}
    body = _issue_body(done)
    confirmed = verified_completion_ids(
        contract, parse_slice_queue(body),
        _fake_github(contract, broken=scenario),
    )
    assert confirmed == frozenset(done)
    report = classify_queue(body, contract, confirmed)
    assert report["next_slice_number"] == 48


@pytest.mark.parametrize(("slice_id", "pr", "head", "merge", "title", "criterion"), [
    (10, 807, "826274daa9348921ef190e45833b9746bb81e9eb",
     "0d3be0f716847f34f7f83b662a90c08f906df260",
     "Child-tree/GPU memory evidence", "Peak total and GPU usage measured or reported unavailable"),
    (20, 808, "67730eb63c41fe1f330c693fb3c35b4bde548b06",
     "abfb5a9f2b147133a8f93dad85ec4e3756eefed5",
     "Minimal model model-card comparison", "Candidate size, family, rights and constraints are documented"),
    (21, 810, "80805fcb6f414c2d796b0be04f877c169adcb9ec",
     "2fd6bd3c1451d28bbadf61d2231f84457dde5ad1",
     "Host concurrency admission", "Model run deferred while unrelated workloads reduce RAM"),
    (28, 812, "dc3c7392db0c99850890d77b2b51f03e7ce1f076",
     "42b9d2842eb46f80ab6d6ecd79e6348fb0db7395",
     "Unrelated/percussion-only negatives", "No Bass note trust is promoted from silence/drums alone"),
    (31, 813, "8f063c675deb6649ee22d544e444a7f0ec4e4177",
     "6de994c236eb72fe8354bfac4a6b2553d6a2cbf6",
     "Octave leakage negative", "Octave-correlated non-Bass harmonics do not promote false notes"),
    (32, 814, "c401f909cb1692b57e2b2a0085d7202de060e197",
     "783b406751faea7b7256b0f9e0878945d25b56ce",
     "Attack/transient onset confidence", "Per-event onset evidence independent of fundamental estimate"),
    (36, 817, "ff3a08a781a444b2a76667c8818268b4587282ab",
     "e61082118a434a984635540318a297f827423226",
     "Explicit guitar tuning proof",
     "Missing tuning cannot invent string/fret feasibility"),
    (35, 816, "ad1b5c4b66b2cf92a13e78d9ffba88f989c104b2",
     "54e8fc08391d4bf4ebf17a6e20047f3301588a3c",
     "Role-specific source contract",
     "Lead and Rhythm are not conflated into one generic guitar stem"),
    (56, 806, "184f8b35f38618b1d7b91ac618a310016afe5ae0",
     "ac478dce644cbd85db4a8083b97691253e56c2b7",
     "Blocked/ready dependency state", "Dispatcher chooses only work with proven prerequisite evidence"),
    (37, 819, "c725d9d5b35f7dc397a85588d76fa93cb1cfdb5f",
     "116ddd5c543cf0fa158344fb7de16f391338067b",
     "Down-tuning test corpus",
     "Drop/alternate tunings are honored by candidate register mapping"),
    (40, 818, "c4e46f70f62c824d0c81f67455d37349f3bc0f34",
     "78c67e332c530fbce858979b831f8e682df8462d",
     "Lead guitar onset oracle", "First and later events align to recording-clock truth"),
    (41, 818, "c4e46f70f62c824d0c81f67455d37349f3bc0f34",
     "78c67e332c530fbce858979b831f8e682df8462d",
     "Rhythm guitar onset oracle", "First and later events align to recording-clock truth"),
    (38, 825, "cff8244f58e59f55721845e1ae1ab2bc85cfde5b",
     "952db92539f3c7288897ee43d7907493c54828de",
     "Polyphonic chord ambiguity",
     "Overlapping notes remain uncertain without independent isolation"),
    (53, 827, "712649727e592bfa61000463c44a61c761b1b7de",
     "cf0ed9e26a87b7ce8a44c450d3647188a9b38e82",
     "Game-install write protection", "Tests never mutate the live Rocksmith installation"),
    (49, 828, "e2631cca534ae20be270c3ecd9c7440f735dfc19",
     "a7a4926c49cb1635b5a5be22a852a66ec9e85d2b",
     "No phantom sustain validation", "Unexpected sustained notes through silent gaps are flagged"),
    (52, 829, "38b7461eef8289d25d791e4e9610083441926371",
     "573ed91027120b4559aff35127176d5da8e1c4a4",
     "Wwise/toolchain preflight", "Missing tooling produces blocked evidence, not misleading PASS"),
    (60, 830, "44c3dacfdcfc75305d0373bbe0bda649d5ca2ccf",
     "3a27f70def30f20a56705a5c837d5d0ebe3fe95b",
     "Evidence freshness invalidation", "Model/audio/code changes stale prior test reports"),
    (39, 831, "221ca69d4ee55698cbca0794523f6a782a1814f5",
     "a4775624c6a33f65710f512f4c2ef56c143ef121",
     "Distorted guitar harmonics", "Test overtones and octave multiples against the exact score"),
    (44, 833, "7c108a34a939d1776476b8b6204fce82074ad713",
     "8a3874f7100f644d5066a1c14c65a429e30dbdf6",
     "Role-parity export regression",
     "All three arrangements have matched song duration and validated events"),
    (42, 836, "923301531d0d9934357851dbaffa7e7e3c3d7955",
     "0036ed3fe48708b6482ca9f345b446350053b8d6",
     "Shared clock three-role switch",
     "Bass/Lead/Rhythm UI switch never retains stale playback focus"),
    (43, 837, "20c675f1f63d6298f7444388c8efbecb02351e39",
     "09a119159faa3c4f37cea04158c549f8ca02bfed",
     "String/fret ergonomic path",
     "Phrase-level choices respect explicit score fingering"),
    (45, 839, "0f3127672ca39a1c4f9f67c57df0c36aeb984d2c",
     "3243d382c45af7190c6f9d1e3110c6dedc82c818",
     "Packaged first-note original-clock sentinel",
     "Entire packaged pipeline (not the already merged standalone fixture)"
     " catches a two-bar displacement"),
])
def test_reconciled_receipt_binds_independent_pr_and_reviewed_acceptance(
    slice_id: int, pr: int, head: str, merge: str, title: str, criterion: str,
):
    from rocksmith_cdlc_generator.slice_queue_integrity import SliceRecord
    contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
    receipt = next(x for x in contract["receipts"] if x["slice"] == slice_id)
    assert receipt["pr"] == pr
    assert receipt["head_sha"] == head
    assert receipt["merge_sha"] == merge
    if slice_id in (38, 39, 42, 43, 44):
        group = "D"
    elif slice_id in (45, 49, 52, 53):
        group = "E"
    elif slice_id == 60:
        group = "F"
    elif slice_id == 10:
        group = "A"
    elif slice_id == 20:
        group = "B"
    elif slice_id in (28, 31, 32):
        group = "C"
    elif slice_id in (35, 36, 37, 40, 41):
        group = "D"
    else:
        group = "F"
    reviewed = SliceRecord(
        number=slice_id, title=title, acceptance=criterion,
        group=group,
        completed=True,
    )
    assert receipt["reviewed_item_sha256"] == item_fingerprint(reviewed)


@pytest.mark.parametrize(("slice_id", "pr", "downstream"), [
    (10, 807, 18), (20, 808, 22), (56, 806, 62),
])
@pytest.mark.parametrize("failure", ["missing_windows", "newer_pending", "head", "merge_sha"])
def test_reconciled_pr_failure_blocks_only_its_own_receipt_dependencies(
    slice_id: int, pr: int, downstream: int, failure: str,
):
    contract = _contract()
    completed = {x["slice"] for x in contract["receipts"]}
    body = _issue_body(completed)
    proven = verified_completion_ids(
        contract, parse_slice_queue(body),
        _fake_github(contract, broken=failure, broken_pr=pr),
    )
    assert slice_id not in proven
    assert {10, 20, 56}.difference({slice_id}).issubset(proven)
    report = classify_queue(body, contract, proven)
    assert slice_id in report["checked_but_unverified_numbers"]
    affected = next(x for x in report["details"] if x["slice"] == downstream)
    assert affected["status"] == "BLOCKED"
    assert slice_id in affected["missing_slices"]
    assert report["model_execution_authorized"] is False


@pytest.mark.parametrize("slice_id", [10, 20, 21, 28, 31, 32, 35, 36, 56])
def test_rewritten_recently_checked_acceptance_refuses_old_proof(slice_id: int):
    contract = _contract()
    done = {receipt["slice"] for receipt in contract["receipts"]}
    original = _issue_body(done)
    needle = f"Exact-head reviewed acceptance test for item {slice_id}."
    mutated = original.replace(needle, f"Different acceptance requires independent evidence for item {slice_id}.")
    assert mutated != original
    with pytest.raises(SliceReadinessError, match="QUEUE_CONTENT_REVISION_CHANGED"):
        verified_completion_ids(contract, parse_slice_queue(mutated), _fake_github(contract))



@pytest.mark.parametrize("failure", ["missing_windows", "newer_pending", "head", "merge_sha"])
def test_slice21_new_receipt_never_borrows_other_workflows(failure: str):
    contract = _contract()
    done = {x["slice"] for x in contract["receipts"]}
    body = _issue_body(done)
    proof = verified_completion_ids(
        contract, parse_slice_queue(body),
        _fake_github(contract, broken=failure, broken_pr=810),
    )
    assert 21 not in proof
    assert {10, 20, 56}.issubset(proof)
    report = classify_queue(body, contract, proof)
    assert 21 in report["checked_but_unverified_numbers"]
    assert report["auto_execution_authorized"] is False
    assert report["model_execution_authorized"] is False



@pytest.mark.parametrize("failure", ["missing_windows", "newer_pending", "head", "merge_sha"])
def test_slice28_original_head_ci_receipt_cannot_be_forged(failure: str):
    contract = _contract()
    done = {x["slice"] for x in contract["receipts"]}
    body = _issue_body(done)
    proof = verified_completion_ids(
        contract, parse_slice_queue(body),
        _fake_github(contract, broken=failure, broken_pr=812),
    )
    assert 28 not in proof
    assert {10, 20, 21, 56}.issubset(proof)
    report = classify_queue(body, contract, proof)
    assert 28 in report["checked_but_unverified_numbers"]
    assert 28 not in report["verified_completed_numbers"]
    assert report["next_slice_number"] == 48
    assert not report["model_execution_authorized"]



@pytest.mark.parametrize("failure", ["missing_windows", "newer_pending", "head", "merge_sha"])
def test_slice31_receipt_cannot_borrow_stale_or_other_pr_ci(failure: str):
    contract = _contract()
    done = {x["slice"] for x in contract["receipts"]}
    body = _issue_body(done)
    proof = verified_completion_ids(
        contract, parse_slice_queue(body),
        _fake_github(contract, broken=failure, broken_pr=813),
    )
    assert 31 not in proof
    assert {10, 20, 21, 28, 56}.issubset(proof)
    report = classify_queue(body, contract, proof)
    assert 31 in report["checked_but_unverified_numbers"]
    assert 31 not in report["verified_completed_numbers"]
    assert report["next_slice_number"] == 48
    assert not report["model_execution_authorized"]



@pytest.mark.parametrize("failure", ["missing_windows", "newer_pending", "head", "merge_sha"])
def test_slice32_merge_receipt_requires_its_own_exact_head_checks(failure: str):
    contract = _contract()
    completed = {receipt["slice"] for receipt in contract["receipts"]}
    body = _issue_body(completed)
    proof = verified_completion_ids(
        contract, parse_slice_queue(body),
        _fake_github(contract, broken=failure, broken_pr=814),
    )
    assert 32 not in proof
    assert {10, 20, 21, 28, 31, 56}.issubset(proof)
    report = classify_queue(body, contract, proof)
    assert 32 in report["checked_but_unverified_numbers"]
    assert 32 not in report["verified_completed_numbers"]
    assert report["next_slice_number"] == 48
    assert not report["model_execution_authorized"]


@pytest.mark.parametrize("failure", ["missing_windows", "newer_pending", "head", "merge_sha"])
def test_slice35_untrusted_original_head_blocks_dependent_tuning_work(failure: str):
    """The source-role PR cannot borrow earlier green Windows/CI receipts."""
    contract = _contract()
    completed = {receipt["slice"] for receipt in contract["receipts"]}
    body = _issue_body(completed)
    verified = verified_completion_ids(
        contract, parse_slice_queue(body),
        _fake_github(contract, broken=failure, broken_pr=816),
    )
    assert 35 not in verified
    assert 32 in verified
    report = classify_queue(body, contract, verified)
    assert {35, 36, 37, 38, 39, 40, 41, 42, 43, 44, 45, 49}.issubset(report["checked_but_unverified_numbers"])
    dependency = next(row for row in report["details"] if row["slice"] == 36)
    assert dependency["status"] == "CHECKED_BUT_PREREQUISITES_UNVERIFIED"
    assert 35 in dependency["missing_slices"]
    assert 36 not in report["verified_completed_numbers"]
    # 37 is itself a checked/receipted slice now, so a stale slice-35 parent
    # proof demotes it to unverified-prerequisites, not a bare BLOCKED gap.
    downstream = next(row for row in report["details"] if row["slice"] == 37)
    assert downstream["status"] == "CHECKED_BUT_PREREQUISITES_UNVERIFIED"
    assert 36 in downstream["missing_slices"]
    # 40/41 (guitar onset oracle) depend directly on 35, same cascade.
    for guitar_onset_slice in (40, 41):
        row = next(r for r in report["details"] if r["slice"] == guitar_onset_slice)
        assert row["status"] == "CHECKED_BUT_PREREQUISITES_UNVERIFIED"
        assert 35 in row["missing_slices"]
    # 38 (chord ambiguity) depends directly on 35, and 39 (harmonic confusion)
    # transitively depends on 35 through 38 -- both receipted/checked now, so
    # a stale slice-35 parent demotes them the same way as 36/37/40/41, not a
    # bare BLOCKED gap.
    chord_ambiguity = next(row for row in report["details"] if row["slice"] == 38)
    assert chord_ambiguity["status"] == "CHECKED_BUT_PREREQUISITES_UNVERIFIED"
    assert 35 in chord_ambiguity["missing_slices"]
    harmonic_confusion = next(row for row in report["details"] if row["slice"] == 39)
    assert harmonic_confusion["status"] == "CHECKED_BUT_PREREQUISITES_UNVERIFIED"
    assert 38 in harmonic_confusion["missing_slices"]
    # 42 (shared clock) depends directly on 35, and 43 (ergonomic path) on
    # both 35 and 36; 44 transitively depends on 35 through 42/43, and 49
    # transitively through 44 -- all four receipted/checked now, so a stale
    # slice-35 parent demotes them the same way, not a bare BLOCKED gap.
    shared_clock = next(row for row in report["details"] if row["slice"] == 42)
    assert shared_clock["status"] == "CHECKED_BUT_PREREQUISITES_UNVERIFIED"
    assert 35 in shared_clock["missing_slices"]
    ergonomic_path = next(row for row in report["details"] if row["slice"] == 43)
    assert ergonomic_path["status"] == "CHECKED_BUT_PREREQUISITES_UNVERIFIED"
    assert 35 in ergonomic_path["missing_slices"]
    role_parity = next(row for row in report["details"] if row["slice"] == 44)
    assert role_parity["status"] == "CHECKED_BUT_PREREQUISITES_UNVERIFIED"
    assert {42, 43}.issubset(role_parity["missing_slices"])
    # 45 (packaged first-note sentinel) requires both 44 and 47; 44 is
    # demoted by this same cascade, so 45 is too, not a bare BLOCKED gap.
    packaged_sentinel = next(row for row in report["details"] if row["slice"] == 45)
    assert packaged_sentinel["status"] == "CHECKED_BUT_PREREQUISITES_UNVERIFIED"
    assert 44 in packaged_sentinel["missing_slices"]
    phantom_sustain = next(row for row in report["details"] if row["slice"] == 49)
    assert phantom_sustain["status"] == "CHECKED_BUT_PREREQUISITES_UNVERIFIED"
    assert 44 in phantom_sustain["missing_slices"]
    assert report["model_execution_authorized"] is False



@pytest.mark.parametrize("failure", ["missing_windows", "newer_pending", "head", "merge_sha"])
def test_slice36_receipt_failure_blocks_down_tuning_corpus(failure: str):
    """Slice 37 cannot inherit success from its parent or an earlier PR."""
    contract = _contract()
    completed = {receipt["slice"] for receipt in contract["receipts"]}
    body = _issue_body(completed)
    raw_proof = verified_completion_ids(
        contract, parse_slice_queue(body),
        _fake_github(contract, broken=failure, broken_pr=817),
    )
    assert 36 not in raw_proof
    assert 35 in raw_proof
    report = classify_queue(body, contract, raw_proof)
    assert 36 in report["checked_but_unverified_numbers"]
    assert 36 not in report["verified_completed_numbers"]
    blocked = next(item for item in report["details"] if item["slice"] == 37)
    assert blocked["status"] == "CHECKED_BUT_PREREQUISITES_UNVERIFIED"
    assert 36 in blocked["missing_slices"]
    assert report["auto_execution_authorized"] is False
    assert report["model_execution_authorized"] is False
