"""Fixed, isolated AC4.R2 protocol replay; emits one deterministic JSON record."""

from __future__ import annotations

import argparse
import base64
import hashlib
import importlib
import json
import os
from pathlib import Path
import sys
import tempfile
from typing import cast
import uuid
from types import SimpleNamespace
from unittest.mock import patch


SCHEMA = "evospec.ac4-r2-replay.v1"
PRIMARY_SESSION = "ses_ac4_r2_primary_001"
RECOVERY_SESSION = "ses_ac4_r2_recovery_002"
THIRD_SESSION = "ses_ac4_r2_readonly_003"
FIXTURE_TEXT = b"stable AC4.R2 replay input\n"
OUTPUT_DIGEST = hashlib.sha256(b"AC4.R2 replay check passed\n").hexdigest()


class _DeterministicUUIDs:
    def __init__(self) -> None:
        self.calls = 0

    def __call__(self) -> SimpleNamespace:
        self.calls += 1
        return SimpleNamespace(hex=f"{self.calls:032x}")


def _overlaps(left: Path, right: Path) -> bool:
    return left == right or left.is_relative_to(right) or right.is_relative_to(left)


def _safe_roots(import_root: Path, fixture_root: Path) -> bool:
    if _overlaps(import_root, fixture_root):
        raise ValueError("fixture root must not equal, contain, or be inside import root")
    for parent in (fixture_root, *fixture_root.parents):
        if (parent / ".git").exists():
            raise ValueError("fixture root must not be inside a Git working tree")
    if fixture_root.exists():
        if not fixture_root.is_dir():
            raise ValueError("fixture root exists and is not a directory")
        if next(fixture_root.iterdir(), None) is not None:
            raise ValueError("fixture root must be empty; replay never cleans pre-existing data")
        return False
    return True


def _managed_snapshot(root: Path, feature_directory: str | None) -> list[dict[str, str]]:
    paths = [
        root / ".evospec" / "continuity.json",
        root / "specs" / "README.md",
    ]
    if feature_directory is not None:
        folder = root / "specs" / feature_directory
        paths.extend(folder / name for name in (
            "spec.md", "plan.md", "tasks.md", "decisions.md",
        ))
    images: list[dict[str, str]] = []
    for path in sorted(paths, key=lambda item: item.relative_to(root).as_posix()):
        if path.is_file():
            content = path.read_bytes()
            images.append({
                "path": path.relative_to(root).as_posix(),
                "bytes_base64": base64.b64encode(content).decode("ascii"),
                "sha256": hashlib.sha256(content).hexdigest(),
            })
    return images


def _tree_snapshot(root: Path) -> list[dict[str, str]]:
    entries: list[dict[str, str]] = []
    for path in sorted(root.rglob("*"), key=lambda item: item.relative_to(root).as_posix()):
        relative = path.relative_to(root).as_posix()
        if path.is_symlink():
            entries.append({
                "path": relative, "kind": "symlink", "target": os.readlink(path),
            })
        elif path.is_dir():
            entries.append({"path": relative, "kind": "directory"})
        else:
            content = path.read_bytes()
            entries.append({
                "path": relative,
                "kind": "file",
                "bytes_base64": base64.b64encode(content).decode("ascii"),
                "sha256": hashlib.sha256(content).hexdigest(),
            })
    return entries


def _snapshot_digest(snapshot: list[dict[str, str]]) -> str:
    encoded = json.dumps(
        snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _entries(root: Path) -> list[str]:
    return sorted(path.relative_to(root).as_posix() for path in root.rglob("*"))


def _assert_unchanged(
    checks: dict[str, object], name: str,
    before: list[dict[str, str]], after: list[dict[str, str]],
) -> None:
    unchanged = before == after
    checks[name] = {
        "unchanged": unchanged,
        "before_manifest_sha256": _snapshot_digest(before),
        "after_manifest_sha256": _snapshot_digest(after),
    }
    if not unchanged:
        raise AssertionError(f"{name}: fixture tree changed during a read/rejection")


def _object_field(parent: dict[str, object], key: str) -> dict[str, object]:
    # Protocol responses are parsed JSON; this preserves the existing wire value.
    return cast(dict[str, object], parent[key])


def _revision(response: dict[str, object]) -> int:
    # The continuity response schema already supplies an integer revision.
    return cast(int, response["revision"])


def _continuity(response: dict[str, object], label: str) -> dict[str, object]:
    value = response.get("continuity")
    if not isinstance(value, dict):
        raise AssertionError(f"{label}: expected a continuity protocol result")
    return cast(dict[str, object], value)


def _error(response: dict[str, object], label: str, expected: str) -> None:
    error = response.get("error")
    code = error.get("code") if isinstance(error, dict) else None
    if code != expected:
        raise AssertionError(f"{label}: expected {expected}, observed {code!r}")


def _module_inside(module: object, root: Path, label: str) -> None:
    origin = getattr(module, "__file__", None)
    if not isinstance(origin, str) or not Path(origin).resolve().is_relative_to(root):
        raise RuntimeError(f"{label} did not load from the explicit import root")


def _run(
    import_root: Path, fixture_root: Path, temp_root: Path,
    trace: dict[str, object],
) -> dict[str, object]:
    events = trace["protocol_events"]
    checkpoints = trace["managed_byte_checkpoints"]
    checks = trace["nonmutation_checks"]
    fixture_actions = trace["fixture_actions"]
    assert isinstance(events, list)
    assert isinstance(checkpoints, dict)
    assert isinstance(checks, dict)
    assert isinstance(fixture_actions, list)
    ids = _DeterministicUUIDs()
    trace["uuid_generator"] = ids
    workflow_root = fixture_root / "composed"
    trace["workflow_root"] = str(workflow_root)
    workflow_root.mkdir()
    input_path = workflow_root / "src" / "ac4-r2-input.txt"

    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    os.environ["TEMP"] = str(temp_root)
    os.environ["TMP"] = str(temp_root)
    os.environ["EVOSPEC_AC0_TEST_TMPDIR"] = str(temp_root)
    tempfile.tempdir = None
    if Path(tempfile.gettempdir()).resolve() != temp_root:
        raise RuntimeError("Python temporary directory did not resolve to the explicit check temp")

    sys.path.insert(0, str(import_root))
    importlib.invalidate_caches()
    with patch.object(uuid, "uuid4", ids):
        protocol = importlib.import_module("evospec.agent_protocol")
        request_module = importlib.import_module("tests.test_agent_protocol")
        _module_inside(protocol, import_root, "evospec.agent_protocol")
        _module_inside(request_module, import_root, "tests.test_agent_protocol")
        request = getattr(request_module, "request")

        def call(
            label: str,
            operation: str,
            session_id: str = PRIMARY_SESSION,
            expected_revision: int | None = None,
            data: dict[str, object] | None = None,
        ) -> dict[str, object]:
            fields: dict[str, object] = {"operation": operation}
            if expected_revision is not None:
                fields["expected_revision"] = expected_revision
            fields["session_id"] = session_id
            if data is not None:
                fields["data"] = data
            payload = request("continuity", **fields)
            response_wire = protocol.execute(workflow_root, payload)
            events.append({
                "scenario": label,
                "operation": operation,
                "request_wire": payload,
                "response_wire": response_wire,
            })
            decoded = json.loads(response_wire)
            if not isinstance(decoded, dict):
                raise AssertionError(f"{label}: protocol response is not an object")
            return cast(dict[str, object], decoded)

        empty_before = _entries(workflow_root)
        fresh = call("fresh-status", "status")
        _error(fresh, "fresh-status", "CONTINUITY_NOT_INITIALIZED")
        empty_after = _entries(workflow_root)
        checks["fresh_status_no_artifacts"] = {
            "unchanged": empty_before == empty_after == [],
            "before_entries": empty_before,
            "after_entries": empty_after,
        }
        if empty_before != empty_after or empty_after:
            raise AssertionError("fresh status created fixture artifacts")

        input_path.parent.mkdir()
        input_path.write_bytes(FIXTURE_TEXT)
        fixture_actions.append({
            "action": "seed-stable-input",
            "path": input_path.relative_to(workflow_root).as_posix(),
            "sha256": hashlib.sha256(FIXTURE_TEXT).hexdigest(),
        })
        created = _continuity(call(
            "specify-feature-increment-task", "specify",
            expected_revision=0,
            data={
                "title": "AC4 R2 replay feature",
                "outcome": "Keep the composed feature contract stable.",
                "criteria": [
                    {
                        "description": "The focused protocol check passes.",
                        "check_kind": "python-unittest",
                        "check_target": "tests.test_agent_protocol",
                    },
                    {
                        "description": "The review report is explicitly decided.",
                        "check_kind": "review",
                        "check_target": "AC4.R2 replay review",
                    },
                ],
                "increments": [{
                    "title": "Stable replay",
                    "outcome": "Preserve attributable protocol evidence.",
                }],
                "tasks": [{
                    "title": "Exercise the composed protocol",
                    "description": "Record both kinds of criterion evidence.",
                    "increment_index": 0,
                    "criteria": [0, 1],
                }],
                "plan": "Use the product protocol path with deterministic inputs.",
            },
        ), "specify")
        feature = created["selected_feature"]
        if not isinstance(feature, dict):
            raise AssertionError("specify did not return the selected Feature")
        feature_id = feature["id"]
        feature_directory = feature["directory"]
        task = feature["tasks"][0]
        criterion, review_criterion = feature["criteria"]
        task_id = task["id"]
        criterion_id = criterion["id"]
        review_criterion_id = review_criterion["id"]
        checkpoints["after_specify"] = _managed_snapshot(workflow_root, feature_directory)

        before_read = _tree_snapshot(workflow_root)
        status = _continuity(call("status-after-specify", "status"), "status")
        after_read = _tree_snapshot(workflow_root)
        _assert_unchanged(checks, "status_after_specify", before_read, after_read)
        if status["revision"] != created["revision"]:
            raise AssertionError("status changed the workflow revision")

        spec_path = workflow_root / "specs" / feature_directory / "spec.md"
        original_spec = spec_path.read_bytes()
        old_title = b"# AC4 R2 replay feature"
        new_title = "# AC4 R2 replay feature — human display title".encode("utf-8")
        if original_spec.count(old_title) != 1:
            raise AssertionError("spec title marker was not unique")
        edited_spec = original_spec.replace(old_title, new_title, 1)
        spec_path.write_bytes(edited_spec)
        fixture_actions.append({
            "action": "direct-human-title-edit",
            "path": spec_path.relative_to(workflow_root).as_posix(),
            "before_sha256": hashlib.sha256(original_spec).hexdigest(),
            "after_sha256": hashlib.sha256(edited_spec).hexdigest(),
        })
        checkpoints["after_title_edit"] = _managed_snapshot(workflow_root, feature_directory)

        before_proposal = _tree_snapshot(workflow_root)
        proposed = _continuity(
            call("status-before-reconcile", "status"), "status-before-reconcile",
        )
        after_proposal = _tree_snapshot(workflow_root)
        _assert_unchanged(checks, "status_before_reconcile", before_proposal, after_proposal)
        if proposed.get("status") != "DOCUMENT_RECONCILIATION_REQUIRED":
            raise AssertionError("direct Markdown edit was not exposed as reconciliation work")
        reconciled = _continuity(call(
            "revision-bound-reconcile", "reconcile",
            expected_revision=_revision(proposed),
            data={"feature_id": feature_id},
        ), "revision-bound-reconcile")
        if _revision(reconciled) != _revision(proposed) + 1:
            raise AssertionError("reconcile did not advance exactly one revision")
        if _object_field(reconciled, "selected_feature")["title"] != "AC4 R2 replay feature — human display title":
            raise AssertionError("reconcile did not adopt the direct human title")
        checkpoints["after_reconcile"] = _managed_snapshot(workflow_root, feature_directory)

        before_stale_cas = _tree_snapshot(workflow_root)
        stale_cas = call(
            "stale-plan-cas", "plan",
            expected_revision=_revision(created),
            data={"feature_id": feature_id, "plan": "This stale write must not publish."},
        )
        _error(stale_cas, "stale-plan-cas", "STALE_REVISION")
        after_stale_cas = _tree_snapshot(workflow_root)
        _assert_unchanged(checks, "stale_cas", before_stale_cas, after_stale_cas)

        paused = _continuity(call(
            "external-detour-pause", "pause",
            expected_revision=_revision(reconciled),
            data={
                "feature_id": feature_id,
                "reason": "Record the external dependency before returning.",
                "detour_kind": "EXTERNAL",
                "detour_title": "Resolve replay dependency",
                "return_task_id": task_id,
            },
        ), "external-detour-pause")
        checkpoints["after_pause"] = _managed_snapshot(workflow_root, feature_directory)
        before_paused_read = _tree_snapshot(workflow_root)
        paused_read = _continuity(call(
            "paused-fresh-session-status", "status", session_id=RECOVERY_SESSION,
        ), "paused-fresh-session-status")
        after_paused_read = _tree_snapshot(workflow_root)
        _assert_unchanged(checks, "paused_fresh_session_status", before_paused_read, after_paused_read)
        if not _object_field(paused_read, "selected_feature")["paused"]:
            raise AssertionError("fresh-session status lost the paused Feature projection")
        resumed_detour = _continuity(call(
            "external-detour-resume", "resume",
            session_id=RECOVERY_SESSION,
            expected_revision=_revision(paused),
            data={
                "feature_id": feature_id,
                "detour_summary": "The replay dependency was resolved.",
            },
        ), "external-detour-resume")
        checkpoints["after_detour_resume"] = _managed_snapshot(workflow_root, feature_directory)

        before_bad_reference = _tree_snapshot(workflow_root)
        bad_reference = call(
            "partial-unknown-task-reference", "implement",
            expected_revision=_revision(resumed_detour),
            data={
                "feature_id": feature_id,
                "phase": "start",
                "mode": "PARTIAL",
                "task_ids": ["T-" + "f" * 32],
            },
        )
        _error(bad_reference, "partial-unknown-task-reference", "INVALID_REQUEST")
        after_bad_reference = _tree_snapshot(workflow_root)
        _assert_unchanged(checks, "invalid_task_reference", before_bad_reference, after_bad_reference)

        partial = _continuity(call(
            "partial-mandate-start", "implement",
            expected_revision=_revision(resumed_detour),
            data={
                "feature_id": feature_id,
                "phase": "start",
                "mode": "PARTIAL",
                "task_ids": [task_id],
            },
        ), "partial-mandate-start")
        partial_mandate = _object_field(
            _object_field(partial, "selected_feature"),
            "mandate",
        )
        partial_mandate_id = partial_mandate["id"]
        if partial_mandate["mode"] != "PARTIAL" or partial_mandate["task_ids"] != [task_id]:
            raise AssertionError("PARTIAL mandate did not preserve the exact Task bound")
        checkpoints["after_partial_start"] = _managed_snapshot(workflow_root, feature_directory)

        checkpointed = _continuity(call(
            "partial-task-begin", "implement",
            expected_revision=_revision(partial),
            data={
                "feature_id": feature_id,
                "task_id": task_id,
                "mandate_id": partial_mandate_id,
                "phase": "begin",
            },
        ), "partial-task-begin")
        checkpoints["after_task_checkpoint"] = _managed_snapshot(workflow_root, feature_directory)

        before_unknown_read = _tree_snapshot(workflow_root)
        unknown_read = _continuity(call(
            "unknown-effect-fresh-session-status", "status",
            session_id=THIRD_SESSION,
        ), "unknown-effect-fresh-session-status")
        after_unknown_read = _tree_snapshot(workflow_root)
        _assert_unchanged(checks, "unknown_effect_status", before_unknown_read, after_unknown_read)
        if _object_field(unknown_read, "active_attempt")["task_id"] != task_id:
            raise AssertionError("status did not expose the exact checkpointed Task")

        before_wrong_mandate = _tree_snapshot(workflow_root)
        wrong_mandate = call(
            "wrong-mandate-resume", "resume",
            session_id=RECOVERY_SESSION,
            expected_revision=_revision(checkpointed),
            data={
                "feature_id": feature_id,
                "task_id": task_id,
                "mandate_id": "D-" + "f" * 32,
                "reconcile": "INCOMPLETE",
                "evidence_ref": "fixture:wrong-mandate",
            },
        )
        _error(wrong_mandate, "wrong-mandate-resume", "MANDATE_MISMATCH")
        after_wrong_mandate = _tree_snapshot(workflow_root)
        _assert_unchanged(checks, "wrong_mandate_resume", before_wrong_mandate, after_wrong_mandate)

        incomplete = _continuity(call(
            "exact-incomplete-resume", "resume",
            session_id=RECOVERY_SESSION,
            expected_revision=_revision(checkpointed),
            data={
                "feature_id": feature_id,
                "task_id": task_id,
                "mandate_id": partial_mandate_id,
                "reconcile": "INCOMPLETE",
                "evidence_ref": "fixture:ac4-r2-incomplete-observation",
            },
        ), "exact-incomplete-resume")
        checkpoints["after_incomplete_resume"] = _managed_snapshot(workflow_root, feature_directory)

        all_started = _continuity(call(
            "all-mandate-replaces-partial", "implement",
            expected_revision=_revision(incomplete),
            data={
                "feature_id": feature_id,
                "phase": "start",
                "mode": "ALL",
                "replace_mandate_id": partial_mandate_id,
            },
        ), "all-mandate-replaces-partial")
        all_mandate = _object_field(
            _object_field(all_started, "selected_feature"),
            "mandate",
        )
        all_mandate_id = all_mandate["id"]
        mandate_history = json.loads(
            (workflow_root / ".evospec" / "continuity.json").read_bytes(),
        )["mandate_history"]
        if all_mandate["mode"] != "ALL" or [
            item["id"] for item in mandate_history
        ] != [partial_mandate_id]:
            raise AssertionError("ALL replacement did not retain ordered PARTIAL history")
        checkpoints["after_all_start"] = _managed_snapshot(workflow_root, feature_directory)

        begun = _continuity(call(
            "all-task-begin", "implement",
            expected_revision=_revision(all_started),
            data={
                "feature_id": feature_id,
                "task_id": task_id,
                "mandate_id": all_mandate_id,
                "phase": "begin",
            },
        ), "all-task-begin")
        reported = _continuity(call(
            "all-task-success-report", "implement",
            expected_revision=_revision(begun),
            data={
                "feature_id": feature_id,
                "task_id": task_id,
                "mandate_id": all_mandate_id,
                "phase": "report",
                "result": "SUCCEEDED",
                "report": "The replay Task completed.",
            },
        ), "all-task-success-report")
        checkpoints["after_task_report"] = _managed_snapshot(workflow_root, feature_directory)

        before_snapshot = _continuity(call(
            "input-snapshot-before-check", "input_snapshot",
            expected_revision=_revision(reported),
        ), "input-snapshot-before-check")["input_snapshot"]
        after_snapshot = _continuity(call(
            "input-snapshot-after-check", "input_snapshot",
            expected_revision=_revision(reported),
        ), "input-snapshot-after-check")["input_snapshot"]
        if before_snapshot != after_snapshot:
            raise AssertionError("fixture input changed across the check snapshot pair")

        before_bad_check = _tree_snapshot(workflow_root)
        stale_check = call(
            "stale-criterion-target", "verify",
            expected_revision=_revision(reported),
            data={
                "feature_id": feature_id,
                "criterion_id": criterion_id,
                "check_kind": criterion["check_kind"],
                "check_target": "tests.test_agent_protocol.stale",
                "task_id": task_id,
                "mandate_id": all_mandate_id,
                "exit_code": 0,
                "output_sha256": OUTPUT_DIGEST,
                "input_snapshot_before": before_snapshot,
                "input_snapshot_after": after_snapshot,
            },
        )
        _error(stale_check, "stale-criterion-target", "STALE_CRITERION")
        after_bad_check = _tree_snapshot(workflow_root)
        _assert_unchanged(checks, "stale_check_target", before_bad_check, after_bad_check)

        checked = _continuity(call(
            "verified-criterion-receipt", "verify",
            expected_revision=_revision(reported),
            data={
                "feature_id": feature_id,
                "criterion_id": criterion_id,
                "check_kind": criterion["check_kind"],
                "check_target": criterion["check_target"],
                "task_id": task_id,
                "mandate_id": all_mandate_id,
                "exit_code": 0,
                "output_sha256": OUTPUT_DIGEST,
                "input_snapshot_before": before_snapshot,
                "input_snapshot_after": after_snapshot,
            },
        ), "verified-criterion-receipt")
        review_reported = _continuity(call(
            "review-report", "verify",
            expected_revision=_revision(checked),
            data={
                "feature_id": feature_id,
                "criterion_id": review_criterion_id,
                "check_kind": review_criterion["check_kind"],
                "check_target": review_criterion["check_target"],
                "task_id": task_id,
                "mandate_id": all_mandate_id,
                "report": "The fixture review confirms the scoped change.",
            },
        ), "review-report")
        saved_state = json.loads(
            (workflow_root / ".evospec" / "continuity.json").read_bytes(),
        )
        review_receipt = next(
            item for item in saved_state["checks"]
            if item["criterion_id"] == review_criterion_id
        )
        decided = _continuity(call(
            "explicit-review-decision", "review_decision",
            expected_revision=_revision(review_reported),
            data={
                "feature_id": feature_id,
                "criterion_id": review_criterion_id,
                "evidence_ref": review_receipt["evidence_ref"],
                "decision": "ACCEPTED",
                "reason": "The exact current review report is accepted for this fixture.",
                "mandate_id": all_mandate_id,
            },
        ), "explicit-review-decision")
        checkpoints["after_review_decision"] = _managed_snapshot(workflow_root, feature_directory)

        accepted = _continuity(call(
            "explicit-feature-acceptance", "accept",
            expected_revision=_revision(decided),
            data={
                "feature_id": feature_id,
                "mandate_id": all_mandate_id,
                "reason": "Both current criterion records and the completed Task are explicit.",
            },
        ), "explicit-feature-acceptance")
        acceptance = _object_field(
            _object_field(accepted, "selected_feature"),
            "acceptance",
        )
        closed = _continuity(call(
            "explicit-feature-close", "close",
            expected_revision=_revision(accepted),
            data={
                "feature_id": feature_id,
                "mandate_id": all_mandate_id,
                "acceptance_id": acceptance["id"],
            },
        ), "explicit-feature-close")
        checkpoints["after_close"] = _managed_snapshot(workflow_root, feature_directory)

        before_closed_read = _tree_snapshot(workflow_root)
        closed_read = _continuity(call(
            "closed-fresh-session-status", "status", session_id=THIRD_SESSION,
        ), "closed-fresh-session-status")
        after_closed_read = _tree_snapshot(workflow_root)
        _assert_unchanged(checks, "closed_status", before_closed_read, after_closed_read)
        if closed_read["revision"] != closed["revision"]:
            raise AssertionError("closed status changed the workflow revision")

        changed_input = b"changed after explicit close\n"
        input_before_drift = input_path.read_bytes()
        input_path.write_bytes(changed_input)
        fixture_actions.append({
            "action": "change-input-to-observe-drift",
            "path": input_path.relative_to(workflow_root).as_posix(),
            "before_sha256": hashlib.sha256(input_before_drift).hexdigest(),
            "after_sha256": hashlib.sha256(changed_input).hexdigest(),
        })
        before_drift_read = _tree_snapshot(workflow_root)
        drift_read = _continuity(call(
            "drift-fresh-session-status", "status", session_id=THIRD_SESSION,
        ), "drift-fresh-session-status")
        after_drift_read = _tree_snapshot(workflow_root)
        _assert_unchanged(checks, "drift_status", before_drift_read, after_drift_read)
        if drift_read["revision"] != closed["revision"]:
            raise AssertionError("input drift changed the workflow revision")
        checkpoints["after_input_drift_status"] = after_drift_read

        return {
            "schema": SCHEMA,
            "status": "PASS",
            "controls": {
                "fixture_root": str(fixture_root),
                "workflow_root": str(workflow_root),
                "explicit_import_root_verified": True,
                "uuid_generator": "uuid.uuid4 patched before Core import; monotonic 32-hex counter",
                "uuid_calls": ids.calls,
                "clock": "no application timestamp emitted by this replay; filesystem times excluded",
                "temporary_root": str(temp_root),
                "pycache": "disabled",
                "wire_boundary": (
                    "product evospec.agent_protocol.execute; requests use "
                    "tests.test_agent_protocol.request; no plugin/host process"
                ),
                "comparison": (
                    "complete JSON; object keys unordered, arrays ordered; "
                    "base64 file bytes compared exactly; no normalization or filtering"
                ),
            },
            "scenarios": [
                event["scenario"] for event in events
            ],
            "fixture_actions": fixture_actions,
            "managed_byte_checkpoints": checkpoints,
            "nonmutation_checks": checks,
            "protocol_events": events,
        }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--import-root", required=True, type=Path)
    parser.add_argument("--fixture-root", required=True, type=Path)
    arguments = parser.parse_args()
    import_root = arguments.import_root.expanduser().resolve(strict=True)
    fixture_root = arguments.fixture_root.expanduser().resolve()
    if not import_root.is_dir():
        parser.error("--import-root must be an existing directory")
    create_fixture_root = _safe_roots(import_root, fixture_root)

    temp_value = os.environ.get("EVOSPEC_AC0_TEST_TMPDIR")
    if not temp_value:
        parser.error("EVOSPEC_AC0_TEST_TMPDIR must name an existing isolated check temp")
    temp_root = Path(temp_value).expanduser().resolve(strict=True)
    if not temp_root.is_dir() or _overlaps(temp_root, import_root) or _overlaps(temp_root, fixture_root):
        parser.error("check temp must be an existing directory disjoint from both roots")
    for parent in (temp_root, *temp_root.parents):
        if (parent / ".git").exists():
            parser.error("check temp must not be inside a Git working tree")

    if create_fixture_root:
        fixture_root.mkdir(parents=True)
    trace: dict[str, object] = {
        "protocol_events": [],
        "managed_byte_checkpoints": {},
        "nonmutation_checks": {},
        "fixture_actions": [],
    }
    try:
        report = _run(import_root, fixture_root, temp_root, trace)
    except Exception as error:
        ids = trace.get("uuid_generator")
        report = {
            "schema": SCHEMA,
            "status": "FAILED",
            "error": {"type": type(error).__name__, "message": str(error)},
            "controls": {
                "fixture_root": str(fixture_root),
                "workflow_root": trace.get("workflow_root"),
                "uuid_calls": getattr(ids, "calls", None),
                "temporary_root": str(temp_root),
                "pycache": "disabled",
            },
            "fixture_actions": trace["fixture_actions"],
            "managed_byte_checkpoints": trace["managed_byte_checkpoints"],
            "nonmutation_checks": trace["nonmutation_checks"],
            "protocol_events": trace["protocol_events"],
        }
        print(json.dumps(report, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
        return 1
    print(json.dumps(report, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
