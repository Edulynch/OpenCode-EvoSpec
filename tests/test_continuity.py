from __future__ import annotations

import json
import multiprocessing
import os
import re
import subprocess
import sys
import threading
import time
import unittest
from collections import Counter
from collections.abc import Mapping
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path, PurePosixPath
from typing import Any, NotRequired, TypedDict, TypeGuard, cast
from unittest.mock import patch

import evospec.continuity as continuity
import evospec.lifecycle as lifecycle
import evospec.persistence as persistence
import evospec.continuity_status as continuity_status
from evospec.continuity import ContinuityError, execute
from evospec.continuity_documents import parse_all as parse_all_documents
from evospec.continuity_documents import (
    ConstitutionVersion, read_constitution_decision, read_project_decisions, refresh_project_decisions, render_document,
)
from evospec.domain import (
    CONTINUITY_INPUT_POLICY_DIGEST,
    CONTINUITY_INPUT_POLICY_ID,
    ContinuityDecisionDocument,
    ContinuityFeatureDocument,
    ContinuityStateData,
    ContinuityTaskDocument,
    constitution_terms,
    validate_continuity_state,
)
from evospec.persistence import (
    ContinuityPersistence,
    FileOperations,
)
from evospec.workflow import WorkflowService
from tests._tempdir import TemporaryDirectory


@contextmanager
def _without_state_lock(_root: Path):
    yield


def _tree_snapshot(root: Path) -> dict[Path, tuple[str, bytes | None]]:
    return {
        path.relative_to(root): (
            "directory" if path.is_dir() else "file",
            None if path.is_dir() else path.read_bytes(),
        )
        for path in root.rglob("*")
    }


_EFFICIENCY_PROFILE_FUNCTIONS = {
    "repository_input_snapshot",
    "_scan_once",
    "_project",
    "continuity_current_checks",
    "continuity_task_status",
    "continuity_task_eligible",
    "continuity_objective_coverage",
}


@contextmanager
def _profile_efficiency_calls(enabled: bool):
    counts: Counter[str] = Counter()
    previous = sys.getprofile()
    if enabled:
        def profile(frame, event, argument):
            if previous is not None:
                previous(frame, event, argument)
            filename = frame.f_code.co_filename.replace("\\", "/").lower()
            if (
                event == "call"
                and "/evospec/" in filename
                and frame.f_code.co_name in _EFFICIENCY_PROFILE_FUNCTIONS
            ):
                counts[frame.f_code.co_name] += 1

        sys.setprofile(profile)
    try:
        yield counts
    finally:
        if enabled:
            sys.setprofile(previous)


class _IncrementView(TypedDict):
    id: str
    title: str
    outcome: str


class _TaskView(TypedDict):
    id: str
    title: str
    description: str
    increment_id: str | None
    criteria_ids: list[str]
    depends_on: list[str]
    status: str
    attempts: int
    eligible: bool
    attempt_history: NotRequired[list[dict[str, object]]]
    latest_event: NotRequired[dict[str, object]]


class _CheckView(TypedDict):
    fresh: bool
    passed: bool
    task_id: str | None
    status: NotRequired[str]
    source: NotRequired[str]
    report: NotRequired[str]
    artifact_present: NotRequired[bool]
    artifact_sha256: NotRequired[str]
    method: NotRequired[str]
    descriptor: NotRequired[str]
    evidence_ref: NotRequired[str]
    recorded_revision: NotRequired[int]
    historical_passed: NotRequired[bool]
    stale_reason: NotRequired[str]
    mandate_id: NotRequired[str]
    reused_from_prior_mandate: NotRequired[bool]


class _AcceptanceTaskView(TypedDict):
    evidence_ref: str
    check_refs: list[str]


class _AcceptanceCriterionView(TypedDict):
    check_ref: str


class _AcceptanceView(TypedDict):
    id: str
    feature_id: str
    mandate_id: str
    basis_revision: int
    revision: int
    status: str
    tasks: list[_AcceptanceTaskView]
    criteria: list[_AcceptanceCriterionView]


class _CriterionView(TypedDict):
    id: str
    description: str
    check_kind: str
    check_target: str
    digest: str
    check: _CheckView | None
    evidence_status: NotRequired[str]
    review_decision: NotRequired[dict[str, object]]


class _DecisionView(TypedDict):
    id: str
    question: str
    decision: str


class _ExecutionView(TypedDict):
    task_id: str


class _MandateIncrementView(TypedDict):
    id: str
    task_ids: list[str]


class _FeatureView(TypedDict):
    id: str
    directory: str
    kind: str
    title: str
    outcome: str
    status: str
    cycle: int
    pending_evolution: NotRequired[bool]
    unaccepted_scope: NotRequired[bool | None]
    paused: bool
    pause_reason: str | None
    increments: list[_IncrementView]
    tasks: list[_TaskView]
    criteria: list[_CriterionView]
    decisions: list[_DecisionView]
    detours: list[dict[str, object]]
    closure_history: list[dict[str, object]]
    reopen_history: list[dict[str, object]]
    plan: str
    task_events: NotRequired[list[dict[str, object]]]
    mandate: NotRequired[dict[str, object]]
    acceptance: dict[str, object] | None
    acceptance_history: list[dict[str, object]]
    pending_review_decisions: list[dict[str, object]]
    close_readiness: dict[str, object]
    technical_readiness: dict[str, object]
    human_readiness: dict[str, object]


class _DocumentConflictView(TypedDict):
    feature_id: str
    path: str
    detail: str


class _DocumentChangesView(TypedDict):
    semantic: list[str]
    format_notes: list[str]
    generated: list[str]
    identity_ref_conflicts: list[_DocumentConflictView]


class _PublicationConflictView(TypedDict):
    path: str
    current: str
    intended: str
    current_truncated: bool
    intended_truncated: bool


class _PublicationRecoveryView(TypedDict):
    token: str
    conflict_paths: list[str]
    conflicts: list[_PublicationConflictView]
    omitted_conflicts: int


class _ContinuityView(TypedDict):
    revision: int
    mode: str | None
    status: str | None
    selected_feature: _FeatureView | None
    execution: _ExecutionView | None
    selected_feature_id: NotRequired[str | None]
    selection_scope: NotRequired[str]
    features: NotRequired[list[_FeatureView]]
    document_changes: NotRequired[_DocumentChangesView]
    publication_recovery: NotRequired[_PublicationRecoveryView]
    mandate: NotRequired[dict[str, object]]
    active_attempt: NotRequired[dict[str, object] | None]
    execution_feature_id: NotRequired[str | None]
    mandate_history: NotRequired[list[dict[str, object]]]


def _record(value: object) -> TypeGuard[dict[str, object]]:
    return isinstance(value, dict) and all(isinstance(key, str) for key in value)


def _text(value: object) -> TypeGuard[str]:
    return isinstance(value, str)


def _optional_text(value: object) -> TypeGuard[str | None]:
    return value is None or isinstance(value, str)


def _text_list(value: object) -> TypeGuard[list[str]]:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _mandate_increment_view(value: object) -> TypeGuard[_MandateIncrementView]:
    return (
        _record(value)
        and _text(value.get("id"))
        and _text_list(value.get("task_ids"))
    )


def _mandate_increment_views(value: object) -> TypeGuard[list[_MandateIncrementView]]:
    return isinstance(value, list) and all(_mandate_increment_view(item) for item in value)


def _digest_map(value: object) -> TypeGuard[dict[str, str | None]]:
    return _record(value) and all(_optional_text(item) for item in value.values())


def _check_view(value: object) -> TypeGuard[_CheckView]:
    if not _record(value):
        return False
    fresh = value.get("fresh")
    passed = value.get("passed")
    task_id = value.get("task_id")
    historical_passed = value.get("historical_passed")
    stale_reason = value.get("stale_reason")
    return (
        isinstance(fresh, bool)
        and isinstance(passed, bool)
        and _optional_text(task_id)
        and (
            "historical_passed" not in value
            or isinstance(historical_passed, bool)
        )
        and ("stale_reason" not in value or isinstance(stale_reason, str))
    )


def _criterion_check(criterion: _CriterionView) -> _CheckView:
    check = criterion.get("check")
    if not _check_view(check):
        raise AssertionError("expected a typed criterion check")
    return check


def _increment_view(value: object) -> TypeGuard[_IncrementView]:
    return (
        _record(value)
        and _text(value.get("id"))
        and _text(value.get("title"))
        and _text(value.get("outcome"))
    )


def _task_view(value: object) -> TypeGuard[_TaskView]:
    return (
        _record(value)
        and _text(value.get("id"))
        and _text(value.get("title"))
        and _text(value.get("description"))
        and _optional_text(value.get("increment_id"))
        and _text_list(value.get("criteria_ids"))
        and _text_list(value.get("depends_on"))
        and _text(value.get("status"))
        and type(value.get("attempts")) is int
        and isinstance(value.get("eligible"), bool)
    )


def _criterion_view(value: object) -> TypeGuard[_CriterionView]:
    if not _record(value):
        return False
    check = value.get("check")
    return (
        _text(value.get("id"))
        and _text(value.get("description"))
        and _text(value.get("check_kind"))
        and _text(value.get("check_target"))
        and _text(value.get("digest"))
        and (check is None or _check_view(check))
    )


def _decision_view(value: object) -> TypeGuard[_DecisionView]:
    return (
        _record(value)
        and _text(value.get("id"))
        and _text(value.get("question"))
        and _text(value.get("decision"))
    )


def _execution_view(value: object) -> TypeGuard[_ExecutionView]:
    return _record(value) and _text(value.get("task_id"))


def _record_views(value: object) -> TypeGuard[list[dict[str, object]]]:
    return isinstance(value, list) and all(_record(item) for item in value)


def _acceptance_task_view(value: object) -> TypeGuard[_AcceptanceTaskView]:
    return (
        _record(value)
        and _text(value.get("evidence_ref"))
        and _text_list(value.get("check_refs"))
    )


def _acceptance_task_views(value: object) -> TypeGuard[list[_AcceptanceTaskView]]:
    return isinstance(value, list) and all(_acceptance_task_view(item) for item in value)


def _acceptance_criterion_view(value: object) -> TypeGuard[_AcceptanceCriterionView]:
    return _record(value) and _text(value.get("check_ref"))


def _acceptance_criterion_views(
    value: object,
) -> TypeGuard[list[_AcceptanceCriterionView]]:
    return isinstance(value, list) and all(
        _acceptance_criterion_view(item) for item in value
    )


def _acceptance_view(value: object) -> TypeGuard[_AcceptanceView]:
    if not _record(value):
        return False
    return (
        _text(value.get("id"))
        and _text(value.get("feature_id"))
        and _text(value.get("mandate_id"))
        and type(value.get("basis_revision")) is int
        and type(value.get("revision")) is int
        and _text(value.get("status"))
        and _acceptance_task_views(value.get("tasks"))
        and _acceptance_criterion_views(value.get("criteria"))
    )


def _task_views(value: object) -> TypeGuard[list[_TaskView]]:
    return isinstance(value, list) and all(_task_view(item) for item in value)


def _increment_views(value: object) -> TypeGuard[list[_IncrementView]]:
    return isinstance(value, list) and all(_increment_view(item) for item in value)


def _criterion_views(value: object) -> TypeGuard[list[_CriterionView]]:
    return isinstance(value, list) and all(_criterion_view(item) for item in value)


def _decision_views(value: object) -> TypeGuard[list[_DecisionView]]:
    return isinstance(value, list) and all(_decision_view(item) for item in value)


def _feature_view(value: object) -> TypeGuard[_FeatureView]:
    if not _record(value):
        return False
    return (
        _text(value.get("id"))
        and _text(value.get("directory"))
        and _text(value.get("kind"))
        and _text(value.get("title"))
        and _text(value.get("outcome"))
        and _text(value.get("status"))
        and type(value.get("cycle")) is int
        and isinstance(value.get("paused"), bool)
        and _optional_text(value.get("pause_reason"))
        and _increment_views(value.get("increments"))
        and _task_views(value.get("tasks"))
        and _criterion_views(value.get("criteria"))
        and _decision_views(value.get("decisions"))
        and _record_views(value.get("detours"))
        and _record_views(value.get("closure_history"))
        and _record_views(value.get("reopen_history"))
        and "acceptance" in value
        and (
            value.get("acceptance") is None
            or _record(value.get("acceptance"))
        )
        and _record_views(value.get("acceptance_history"))
        and _record_views(value.get("pending_review_decisions"))
        and _record(value.get("close_readiness"))
        and _text(value.get("plan"))
    )


def _feature_views(value: object) -> TypeGuard[list[_FeatureView]]:
    return isinstance(value, list) and all(_feature_view(item) for item in value)


def _document_conflict_view(value: object) -> TypeGuard[_DocumentConflictView]:
    return (
        _record(value)
        and _text(value.get("feature_id"))
        and _text(value.get("path"))
        and _text(value.get("detail"))
    )


def _document_changes_view(value: object) -> TypeGuard[_DocumentChangesView]:
    if not _record(value):
        return False
    conflicts = value.get("identity_ref_conflicts")
    return (
        _text_list(value.get("semantic"))
        and _text_list(value.get("format_notes"))
        and _text_list(value.get("generated"))
        and isinstance(conflicts, list)
        and all(_document_conflict_view(item) for item in conflicts)
    )


def _publication_conflict_view(value: object) -> TypeGuard[_PublicationConflictView]:
    return (
        _record(value)
        and _text(value.get("path"))
        and _text(value.get("current"))
        and _text(value.get("intended"))
        and isinstance(value.get("current_truncated"), bool)
        and isinstance(value.get("intended_truncated"), bool)
    )


def _publication_recovery_view(value: object) -> TypeGuard[_PublicationRecoveryView]:
    if not _record(value):
        return False
    conflicts = value.get("conflicts")
    omitted = value.get("omitted_conflicts")
    return (
        _text(value.get("token"))
        and _text_list(value.get("conflict_paths"))
        and isinstance(conflicts, list)
        and all(_publication_conflict_view(item) for item in conflicts)
        and type(omitted) is int
    )


def _continuity_view(value: object) -> _ContinuityView:
    if not _record(value):
        raise AssertionError("expected continuity response object")
    revision = value.get("revision")
    mode = value.get("mode")
    status = value.get("status")
    selected_feature = value.get("selected_feature")
    execution = value.get("execution")
    selected_feature_id = value.get("selected_feature_id")
    selection_scope = value.get("selection_scope")
    features = value.get("features")
    document_changes = value.get("document_changes")
    publication_recovery = value.get("publication_recovery")
    mandate = value.get("mandate")
    active_attempt = value.get("active_attempt")
    execution_feature_id = value.get("execution_feature_id")
    mandate_history = value.get("mandate_history")
    if type(revision) is not int:
        raise AssertionError("expected integer continuity revision")
    if (
        not _optional_text(mode) or not _optional_text(status)
    ):
        raise AssertionError("expected optional text continuity fields")
    if selected_feature is not None and not _feature_view(selected_feature):
        raise AssertionError("expected selected feature view")
    if execution is not None and not _execution_view(execution):
        raise AssertionError("expected execution view")
    result: _ContinuityView = {
        "revision": revision,
        "mode": mode,
        "status": status,
        "selected_feature": selected_feature,
        "execution": execution,
    }
    if "selected_feature_id" in value:
        if not _optional_text(selected_feature_id):
            raise AssertionError("expected optional selected Feature ID")
        result["selected_feature_id"] = selected_feature_id
    if "selection_scope" in value:
        if not _text(selection_scope):
            raise AssertionError("expected selection scope")
        result["selection_scope"] = selection_scope
    if "features" in value:
        if not _feature_views(features):
            raise AssertionError("expected Feature views")
        result["features"] = features
    if "document_changes" in value:
        if not _document_changes_view(document_changes):
            raise AssertionError("expected document change view")
        result["document_changes"] = document_changes
    if "publication_recovery" in value:
        if not _publication_recovery_view(publication_recovery):
            raise AssertionError("expected a typed publication recovery projection")
        result["publication_recovery"] = publication_recovery
    if "mandate" in value:
        if not _record(mandate):
            raise AssertionError("expected a typed implementation mandate projection")
        result["mandate"] = mandate
    if "active_attempt" in value:
        if active_attempt is not None and not _record(active_attempt):
            raise AssertionError("expected an optional active Task attempt")
        result["active_attempt"] = active_attempt
    if "execution_feature_id" in value:
        if not _optional_text(execution_feature_id):
            raise AssertionError("expected an optional unresolved execution owner")
        result["execution_feature_id"] = execution_feature_id
    if "mandate_history" in value:
        if not _record_views(mandate_history):
            raise AssertionError("expected attributable mandate history")
        result["mandate_history"] = mandate_history
    return result


def _document_changes(result: _ContinuityView) -> _DocumentChangesView:
    changes = result.get("document_changes")
    if changes is None:
        raise AssertionError("expected continuity document diagnostics")
    return changes


def _publication_recovery(result: _ContinuityView) -> _PublicationRecoveryView:
    recovery = result.get("publication_recovery")
    if recovery is None:
        raise AssertionError("expected pending-publication recovery details")
    return recovery


def _features(result: _ContinuityView) -> list[_FeatureView]:
    features = result.get("features")
    if features is None:
        raise AssertionError("expected continuity Feature list")
    return features


def _stale_reason(check: _CheckView) -> str:
    reason = check.get("stale_reason")
    if reason is None:
        raise AssertionError("expected a stale-check reason")
    return reason


def _historical_passed(check: _CheckView) -> bool:
    passed = check.get("historical_passed")
    if passed is None:
        raise AssertionError("expected historical check status")
    return passed


def _selected_feature(result: _ContinuityView) -> _FeatureView:
    feature = result["selected_feature"]
    if feature is None:
        raise AssertionError("expected selected feature")
    return feature


def _mandate(result: _ContinuityView) -> dict[str, object]:
    value = result.get("mandate")
    if value is None:
        raise AssertionError("expected a composed implementation mandate")
    return value


def _mandate_criterion_ids(result: _ContinuityView) -> list[str]:
    value = _mandate(result).get("criterion_ids")
    if not _text_list(value):
        raise AssertionError("expected typed mandate criterion IDs")
    return value


def _mandate_increment_ids(result: _ContinuityView) -> list[str]:
    value = _mandate(result).get("increment_ids")
    if not _text_list(value):
        raise AssertionError("expected typed mandate Increment IDs")
    return value


def _mandate_criteria(result: _ContinuityView) -> list[dict[str, object]]:
    value = _mandate(result).get("criteria")
    if not _record_views(value):
        raise AssertionError("expected typed mandate criteria")
    return value


def _mandate_id(result: _ContinuityView) -> str:
    mandate_id = _mandate(result).get("id")
    if not _text(mandate_id):
        raise AssertionError("expected a composed implementation mandate ID")
    return mandate_id


def _mandate_increments(result: _ContinuityView) -> list[_MandateIncrementView]:
    increments = _mandate(result).get("increments")
    if not _mandate_increment_views(increments):
        raise AssertionError("expected typed mandate increments")
    return increments


def _mandate_task_projection_ids(result: _ContinuityView) -> list[str]:
    tasks = _mandate(result).get("tasks")
    if not _record_views(tasks):
        raise AssertionError("expected typed mandate Task projection")
    identities: list[str] = []
    for task in tasks:
        identity = task.get("id")
        if not _text(identity):
            raise AssertionError("expected a mandate Task ID")
        identities.append(identity)
    return identities


def _stable_feature_ids(feature: _FeatureView) -> tuple[str, ...]:
    return (
        feature["id"],
        *(item["id"] for item in feature["criteria"]),
        *(item["id"] for item in feature["increments"]),
        *(item["id"] for item in feature["tasks"]),
        *(item["id"] for item in feature["decisions"]),
    )


def _execution(result: _ContinuityView) -> _ExecutionView:
    execution = result["execution"]
    if execution is None:
        raise AssertionError("expected active execution")
    return execution


def _competing_process_plan(
    root: str,
    expected_revision: int,
    plan: str,
    ready: Any,
    start: Any,
    outcomes: Any,
) -> None:
    ready.put("ready")
    try:
        start.wait(timeout=30)
        result = _continuity_view(execute(
            Path(root), "plan", expected_revision,
            f"ses_ac0_process_{plan[-1]}", {"plan": plan},
        ))
    except ContinuityError as error:
        outcomes.put({"status": error.code})
    except Exception as error:
        outcomes.put({
            "status": "WORKER_ERROR",
            "detail": f"{type(error).__name__}: {error}",
        })
    else:
        outcomes.put({
            "status": "committed",
            "revision": result["revision"],
            "plan": _selected_feature(result)["plan"],
        })


def spec_request(title: str = "Three increment Feature") -> dict[str, object]:
    return {
        "title": title,
        "outcome": "Deliver the complete user-visible outcome.",
        "criteria": [{
            "description": "The focused regression suite passes.",
            "check_kind": "python-unittest",
            "check_target": "tests.test_continuity",
        }],
        "increments": [
            {"title": f"Increment {number}", "outcome": f"Outcome {number}"}
            for number in range(1, 4)
        ],
        "tasks": [
            {
                "title": f"Implement increment {number}",
                "description": "Keep the recorded outcome distinct from its checks.",
                "increment_index": number - 1,
                "criteria": [0],
            }
            for number in range(1, 4)
        ],
        "plan": "Build each increment in order and validate the linked criterion.",
    }


def constitution_request() -> dict[str, object]:
    return {
        "constitution_markdown": "# Example project\n\nPreserve project records.\n",
        "rationale": "Establish limits before implementation.",
    }


def _tool_constitution_request() -> dict[str, object]:
    return {"constitution_markdown": "# Project Charter\n\nUse plain language.\n"}


def _rewrite_as_legacy_fixture(root: Path) -> ContinuityStateData:
    store = ContinuityPersistence(root)
    root = store.root
    state = store.load()
    if state is None:
        raise AssertionError("expected initialized continuity state")
    state_path = root / ".evospec" / "continuity.json"
    documents = state["documents"]
    for feature_id, feature_state in state["features"].items():
        parsed = parse_all_documents(root, state, feature_id)
        directory = feature_state["directory"]
        values = {
            "spec": parsed["spec"],
            "plan": parsed["plan"],
            "tasks": {"feature_id": feature_id, "tasks": parsed["tasks"]},
            "decisions": {
                "feature_id": feature_id, "decisions": parsed["decisions"],
            },
        }
        for name, value in values.items():
            relative_path = PurePosixPath("specs", directory, f"{name}.md")
            relative = relative_path.as_posix()
            if relative not in documents:
                continue
            body = json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True)
            content = (
                f"# Legacy {name}\n\n"
                f"<!-- evospec-feature: {feature_id} -->\n\n"
                "<!-- evospec-data:start -->\n"
                "```json\n"
                f"{body}\n"
                "```\n"
                "<!-- evospec-data:end -->\n"
            ).encode("utf-8")
            root.joinpath(*relative_path.parts).write_bytes(content)
            documents[relative] = sha256(content).hexdigest()
    state.pop("semantic_digests", None)
    state.pop("identity_metadata", None)
    state.pop("review_decisions", None)
    state.pop("acceptances", None)
    for closure in state["closures"]:
        for key in ("acceptance_id", "basis_revision", "mandate_id"):
            closure.pop(key, None)
    for reopen in state["reopens"]:
        for key in ("reason", "revision"):
            reopen.pop(key, None)
    for check in state["checks"]:
        check.pop("task_digest", None)
        for key in (
            "feature_id", "feature_cycle", "purpose", "evidence_status",
            "source", "evidence_ref", "input_snapshot_before", "input_snapshot_after",
        ):
            check.pop(key, None)
    for attempt in state["attempts"]:
        for key in (
            "feature_id", "feature_cycle", "task_digest", "started_revision",
            "reported_revision", "reported_by_session_id", "reported_input_scope",
        ):
            attempt.pop(key, None)
    state_path.write_text(
        json.dumps(state, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
        encoding="utf-8",
    )
    return state


class FailReplace(FileOperations):
    def __init__(self, fail_on: int) -> None:
        self.fail_on = fail_on
        self.count = 0

    def replace(self, source: Path, target: Path) -> None:
        self.count += 1
        if self.count == self.fail_on:
            raise OSError("injected continuity publication failure")
        super().replace(source, target)


class EditOnJournalReplace(FileOperations):
    def __init__(self, path: Path, content: str) -> None:
        self.path = path
        self.content = content
        self.edited = False

    def replace(self, source: Path, target: Path) -> None:
        if not self.edited and target.name == "continuity.json":
            self.path.write_text(self.content, encoding="utf-8")
            self.edited = True
        super().replace(source, target)


class TrackReplacements(FileOperations):
    def __init__(self) -> None:
        self.targets: list[Path] = []

    def replace(self, source: Path, target: Path) -> None:
        self.targets.append(target)
        super().replace(source, target)


class DriftAfterJournalAdmission(FileOperations):
    def __init__(self, input_path: Path) -> None:
        self.input_path = input_path
        self.journal_replacements = 0
        self.document_replacements = 0

    def replace(self, source: Path, target: Path) -> None:
        if target.name == "continuity.json":
            self.journal_replacements += 1
            if self.journal_replacements == 2:
                self.input_path.write_text("changed after journal admission\n", encoding="utf-8")
                raise OSError("injected final-state publication failure")
        else:
            self.document_replacements += 1
        super().replace(source, target)


class ContinuityTests(unittest.TestCase):
    def _temp(self):
        return TemporaryDirectory(
            prefix="evospec-ac0-",
            dir=os.environ.get("EVOSPEC_AC0_TEST_TMPDIR") or None,
        )

    def test_first_and_later_specify_share_validation_and_mandate_errors(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            for rev in (0, 1):
                before = _tree_snapshot(root)
                for bad, detail in (({"extra": True, "plan": 7}, "unknown continuity field extra"),
                                    ({"plan": 7}, "plan must be text")):
                    with self.assertRaisesRegex(ContinuityError, detail):
                        execute(root, "specify", rev, "s", {**spec_request(), **bad})
                    self.assertEqual(_tree_snapshot(root), before)
                view = self.call(root, "specify", rev, data=spec_request(f"Feature {rev}"))
                self.assertEqual(view["revision"], rev + 1)
                self.assertEqual(len(view.get("features", [])), rev + 1)
                feature = _selected_feature(view)
                self.assertEqual(len(feature["tasks"]), 3)
                self.assertEqual(feature["close_readiness"]["status"], "BLOCKED")
            start = {"phase": "start", "feature_id": feature["id"], "mode": "ALL", "close_feature": False}
            self.call(root, "implement", 2, data=start)
            before = _tree_snapshot(root)
            for close, detail in ((False, "replacement must name"), (True, "the supplied replacement")):
                with self.assertRaisesRegex(ContinuityError, detail) as mismatch:
                    self.call(root, "implement", 3, data={
                        **start, "close_feature": close, "replace_mandate_id": "D-" + "1" * 32,
                    })
                self.assertEqual(mismatch.exception.code, "MANDATE_MISMATCH")
                self.assertEqual(_tree_snapshot(root), before)

    def test_agile_happy_path_prepares_only_missing_work_and_keeps_completion_explicit(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            result = self.call(root, "specify", 0, data={
                "title": "Export reports", "outcome": "Users can export reports.",
                "criteria": [{"description": "Exported reports contain the selected period only."}],
            })
            before = _selected_feature(result)
            feature_id = before["id"]
            self.assertEqual(before["tasks"], [])
            (unbound,) = before["criteria"]
            self.assertEqual(unbound["check_kind"], "unbound")
            with self.assertRaises(ContinuityError) as rejected_unbound:
                self.call(root, "verify", result["revision"], data={"criterion_id": unbound["id"]})
            self.assertEqual(rejected_unbound.exception.code, "CHECK_UNBOUND")
            binding = {
                "criterion_id": unbound["id"], "check_kind": "python-unittest", "check_target": "tests.test_export",
            }
            bad_binding = {"criterion_bindings": [{**binding, "description": "A different requirement"}]}
            snapshot = _tree_snapshot(root)
            with self.assertRaises(ContinuityError) as invalid:
                self.call(root, "plan", result["revision"], data=bad_binding)
            self.assertEqual(invalid.exception.code, "INVALID_REQUEST")
            self.assertEqual(_tree_snapshot(root), snapshot)
            started = self.call(root, "implement", result["revision"], data={
                "phase": "start", "feature_id": feature_id,
                "criterion_bindings": [binding],
            })
            feature = _selected_feature(started)
            (task,) = feature["tasks"]
            (criterion,) = feature["criteria"]
            self.assertEqual(criterion["id"], unbound["id"])
            self.assertEqual(criterion["description"], unbound["description"])
            self.assertEqual(criterion["check_target"], "tests.test_export")
            mandate_id = started.get("mandate", {}).get("id")
            if not isinstance(mandate_id, str):
                self.fail("expected an exact implementation mandate ID")
            self.assertEqual(task["depends_on"], [])
            self.assertEqual(task["criteria_ids"], [criterion["id"]])
            self.assertEqual(feature["plan"], "")
            with self.assertRaises(ContinuityError) as replace:
                self.call(root, "plan", started["revision"], data={"criterion_bindings": [binding]})
            self.assertEqual(replace.exception.code, "CHECK_ALREADY_BOUND")
            reported = self.report_success(root, started, task, mandate_id=mandate_id)
            checked = self.record_check(root, reported["revision"], task, criterion, mandate_id=mandate_id)
            self.assertEqual(_selected_feature(checked)["status"], "OPEN")
            self.assertIsNone(_selected_feature(checked)["acceptance"])
            session = "ses_ac0_primary_123"
            request: dict[str, object] = {
                "feature_id": feature_id, "mandate_id": mandate_id,
                "reason": "Completion requested.", "observed_message_id": "msg_complete",
            }
            before = _tree_snapshot(root)
            for payload, observed in ((request, False), ({k: v for k, v in request.items() if k != "observed_message_id"}, True)):
                with self.assertRaises(ContinuityError) as rejected:
                    execute(root, "accept", checked["revision"], session, payload, opencode_observed=observed)
                self.assertEqual(rejected.exception.code, "INVALID_REQUEST")
            self.assertEqual(_tree_snapshot(root), before)
            accepted = _continuity_view(execute(
                root, "accept", checked["revision"], session, request, opencode_observed=True,
            ))
            acceptance = cast(dict[str, str], _selected_feature(accepted)["acceptance"])
            self.assertEqual(acceptance["observed_message_id"], "msg_complete")
            close_data: dict[str, object] = {
                "mandate_id": mandate_id, "acceptance_id": acceptance["id"],
                "observed_message_id": "msg_complete",
            }
            with self.assertRaises(ContinuityError) as missing:
                execute(root, "close", accepted["revision"], session, close_data, opencode_observed=True)
            self.assertEqual(missing.exception.code, "FEATURE_REQUIRED")
            with self.assertRaises(ContinuityError) as replay:
                execute(root, "accept", accepted["revision"], session, request, opencode_observed=True)
            self.assertEqual(replay.exception.code, "DECISION_AGREEMENT_REPLAY")
            completed = _continuity_view(execute(
                root, "close", accepted["revision"], session, {**close_data, "feature_id": feature_id},
                opencode_observed=True,
            ))
            self.assertEqual(_selected_feature(completed)["status"], "CLOSED")

    def test_compact_continuity_recovers_with_verification_only(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)

            def run(
                operation: str, previous: dict[str, object] | None = None,
                data: dict[str, object] | None = None, *, session: str = "implementer",
            ) -> dict[str, object]:
                revision = 0 if previous is None else cast(int, previous["revision"])
                return execute(root, operation, revision, session, data, compact=True)

            created = run("specify", data={
                "title": "Export reports", "outcome": "Users can export reports.",
                "criteria": [{
                    "description": "An export file exists.",
                    "check_kind": "artifact-present", "check_target": "export.txt",
                }],
            })
            feature = cast(dict[str, object], created["feature"])
            (criterion,) = cast(list[dict[str, object]], feature["criteria"])
            self.assertEqual(set(created), {"mode", "revision", "feature", "selection_scope", "next_action"})
            self.assertEqual(criterion["description"], "An export file exists.")
            self.assertEqual(criterion["evidence_status"], "PENDING")
            self.assertNotIn("descriptor", criterion)
            listed = run("list", created)
            self.assertEqual(listed["features"], [{
                "id": feature["id"], "code": "001", "title": "Export reports",
                "status": "OPEN", "paused": False, "selected": True,
            }])

            started = run("implement", created, {"phase": "start", "feature_id": feature["id"]})
            mandate = cast(dict[str, object], cast(dict[str, object], started["feature"])["mandate"])
            scope = {"feature_id": feature["id"], "mandate_id": mandate["id"]}
            self.assertNotIn("criteria_scope", mandate)
            task_id = started["next_task"]
            begun = run("implement", started, {**scope, "task_id": task_id, "phase": "begin"})
            self.assertNotIn("next_task", begun)
            self.assertNotIn("next_verification", begun)
            self.assertEqual(cast(dict[str, object], begun["execution"])["task_id"], task_id)
            _ = (root / "export.txt").write_bytes(b"actual export")
            reported = run("implement", begun, {
                **scope, "task_id": task_id, "phase": "report",
                "result": "SUCCEEDED", "report": "The export was implemented.",
            })
            next_check = {"task_id": task_id, "criterion_id": criterion["id"]}
            self.assertEqual(reported["next_verification"], next_check)
            self.assertNotIn("next_task", reported)
            reported_feature = cast(dict[str, object], reported["feature"])
            (reported_criterion,) = cast(list[dict[str, object]], reported_feature["criteria"])
            full_report = _selected_feature(self.call(root, "status", None, session="implementer"))
            full_evidence_status = full_report["criteria"][0].get("evidence_status")
            self.assertEqual(full_evidence_status, "REPORTED")
            self.assertEqual(reported_criterion["evidence_status"], full_evidence_status)
            self.assertEqual(json.dumps(reported).count("The export was implemented."), 1)
            self.assertNotIn("attempt_history", json.dumps(reported))
            with self.assertRaises(ContinuityError) as premature:
                _ = run("accept", reported, {**scope, "reason": "Not yet verified."})
            self.assertEqual(premature.exception.code, "ACCEPTANCE_BLOCKED")
            with self.assertRaises(ContinuityError) as replay:
                _ = run("implement", reported, {**scope, "task_id": task_id, "phase": "begin"})
            self.assertEqual(replay.exception.code, "TASK_NOT_ELIGIBLE")

            status = run("status", reported, session="later-session")
            self.assertEqual(status["next_verification"], next_check)
            verify = {
                **scope, **next_check, "check_kind": criterion["check_kind"],
                "check_target": criterion["check_target"],
            }
            with self.assertRaises(ContinuityError) as wrong_mandate:
                _ = run("verify", status, {**verify, "mandate_id": "other"}, session="later-session")
            self.assertEqual(wrong_mandate.exception.code, "MANDATE_MISMATCH")
            checked = run("verify", status, verify, session="later-session")
            checked_feature = cast(dict[str, object], checked["feature"])
            (checked_criterion,) = cast(list[dict[str, object]], checked_feature["criteria"])
            self.assertEqual(checked_criterion["evidence_status"], "VERIFIED")
            self.assertNotIn("next_verification", checked)
            unchanged = run("status", checked, session="later-session")
            self.assertNotIn("next_verification", unchanged)
            updated_export = b"updated export"
            _ = (root / "export.txt").write_bytes(updated_export)
            stale = run("status", unchanged, session="later-session")
            stale_feature = cast(dict[str, object], stale["feature"])
            (stale_criterion,) = cast(list[dict[str, object]], stale_feature["criteria"])
            self.assertEqual(stale_criterion["evidence_status"], "STALE")
            self.assertEqual(stale["next_verification"], next_check)
            self.assertNotIn("next_task", stale)
            snapshot = _tree_snapshot(root)
            with self.assertRaises(ContinuityError) as blocked:
                _ = run("accept", stale, {**scope, "reason": "Accept the observed export."}, session="later-session")
            self.assertEqual(blocked.exception.code, "ACCEPTANCE_BLOCKED")
            self.assertEqual(_tree_snapshot(root), snapshot)

            reverified = run("verify", stale, verify, session="later-session")
            self.assertNotIn("next_verification", reverified)
            self.assertNotIn("acceptance", cast(dict[str, object], reverified["feature"]))
            accepted = run(
                "accept", reverified, {**scope, "reason": "Accept the observed export."},
                session="later-session",
            )
            acceptance = cast(dict[str, object], cast(dict[str, object], accepted["feature"])["acceptance"])
            self.assertEqual(acceptance["status"], "CURRENT")
            closed = run(
                "close", accepted, {**scope, "acceptance_id": acceptance["id"]},
                session="later-session",
            )
            self.assertEqual(cast(dict[str, object], closed["feature"])["status"], "CLOSED")
            self.assertEqual(execute(root, "status", None, "later-session")["selection_scope"], "none")
            chosen = self.call(root, "use", cast(int, closed["revision"]), "later-session",
                               {"feature_id": scope["feature_id"]})
            closed["revision"] = chosen["revision"]
            full = self.call(root, "status", None, "later-session")
            finished = _selected_feature(full)
            self.assertEqual(finished["tasks"][0]["attempts"], 1)
            self.assertEqual(_mandate_id(full), mandate["id"])
            receipt = _criterion_check(finished["criteria"][0])
            self.assertEqual(receipt.get("source"), "CORE_OBSERVED")
            self.assertEqual(receipt.get("artifact_sha256"), sha256(updated_export).hexdigest())

            _ = (root / "export.txt").write_bytes(b"changed since close")
            snapshot = _tree_snapshot(root)
            result = execute(root, "status", None, "later-session")
            full_feature = cast(dict[str, object], result["selected_feature"])
            self.assertEqual(full_feature["acceptance_history"], finished["acceptance_history"])
            self.assertEqual(full_feature["closure_history"], finished["closure_history"])
            at_close = run("status", closed, session="later-session")
            summary = cast(dict[str, object], at_close["feature"])
            task, = cast(list[dict[str, object]], summary["tasks"])
            criterion_at_close, = cast(list[dict[str, object]], summary["criteria"])
            self.assertEqual((task["status"], task["accepted_at_close"]), ("COMPLETED", True))
            self.assertEqual(
                (criterion_at_close["evidence_status"], criterion_at_close["accepted_at_close"]),
                ("VERIFIED", "CHECK_PASSED"),
            )
            self.assertEqual(summary["progress"], {
                "tasks_completed": 1, "tasks_total": 1,
                "criteria_verified": 1, "criteria_total": 1,
                "tasks_accepted_at_close": 1, "criteria_accepted_at_close": 1,
                "criteria_checks_passed_at_close": 1,
            })
            self.assertNotIn("next_verification", at_close)
            with patch.object(continuity_status, "_INLINE_WORK_BYTES", 4096):
                bounded = cast(dict[str, object], run("status", closed, session="later-session")["feature"])
            self.assertIn("work_omitted", bounded)
            self.assertEqual(bounded["progress"], summary["progress"])
            self.assertNotIn("previous_check_inputs_changed", bounded)
            detail = run("review", closed, {"work_view": "criteria"}, session="later-session")
            self.assertEqual(detail["work_items"], [criterion_at_close])

            # An incomplete or wrong-cycle closure is not a basis for historical counts.
            closure, = cast(list[dict[str, object]], full_feature["closure_history"])
            for history in ([], [{**closure, "cycle": 0}]):
                with self.subTest(closure_history=history):
                    incomplete = {**full_feature, "closure_history": history}
                    fallback = continuity_status.compact_continuity_result({
                        **result, "selected_feature": incomplete,
                    })
                    feature_fallback = cast(dict[str, object], fallback["feature"])
                    criterion_fallback, = cast(list[dict[str, object]], feature_fallback["criteria"])
                    self.assertEqual(feature_fallback["status"], "CLOSED")
                    self.assertNotIn("previous_check_inputs_changed", feature_fallback)
                    self.assertEqual(criterion_fallback["evidence_status"], "VERIFIED")
                    self.assertNotIn("accepted_at_close", criterion_fallback)
                    self.assertEqual(feature_fallback["progress"], {
                        "tasks_completed": 1, "tasks_total": 1,
                        "criteria_verified": 1, "criteria_total": 1,
                    })
            self.assertEqual(_tree_snapshot(root), snapshot)

    def test_combined_plan_links_prior_rows_once_and_preserves_checks(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            initial = self.call(root, "specify", 0, data={
                "title": "Dashboard", "outcome": "Manage sessions",
                "criteria": [{"description": name} for name in (
                    "Board ordering persists", "Layout matches the mockup", "Secure and legible controls",
                    "Unknown probe", *(f"Scenario {n}" for n in range(5, 18)),
                )],
            })
            before = _selected_feature(initial)
            ids = [item["id"] for item in before["criteria"]]
            edges = [[], [0], [0], [1, 2], [3], [4], [5], [6], [7], [8], [9], [10]]
            result = self.call(root, "plan", initial["revision"], data={
                "feature_id": before["id"], "plan": "Share the contract, then join UI and backend.",
                "increments": [{"title": f"Phase {n}", "outcome": f"Result {n}"} for n in range(5)],
                "tasks": [{
                    "title": title, "increment_index": n * 5 // 12, "depends_on": deps,
                    "criteria_ids": [ids[n], *ids[12:]] if n == 11 else [ids[n], ids[2]] if n == 1 else [ids[n]],
                } for n, (title, deps) in enumerate(zip(
                    ["Contract", "UI", "Backend", "Integration", *(f"Stage {j}" for j in range(8))], edges,
                ))],
                "criterion_bindings": [
                    {"criterion_id": ids[0], "check_kind": "observed-shell", "check_target": "npm run test-board"},
                    {"criterion_id": ids[1], "check_kind": "review", "check_target": "Compare with approved mockup"},
                    {"criterion_id": ids[2], "check_kind": "review", "check_target": "Review legibility after access tests"},
                ],
            })
            self.assertEqual(result["revision"], initial["revision"] + 1)
            snapshot = _tree_snapshot(root)
            self.call(root, "review", result["revision"])
            feature = _selected_feature(self.call(root, "status", result["revision"]))
            self.assertEqual(len(feature["increments"]), 5)
            tasks = feature["tasks"]
            self.assertEqual(len(tasks), 12)
            self.assertEqual([task["depends_on"] for task in tasks], [[tasks[j]["id"] for j in deps] for deps in edges])
            self.assertEqual({key for task in tasks for key in task["criteria_ids"]}, set(ids))
            self.assertEqual([item["check_kind"] for item in feature["criteria"][:4]],
                             ["observed-shell", "review", "review", "unbound"])
            self.assertNotIn("mandate", feature)
            raw = (root / "specs" / feature["directory"] / "tasks.md").read_text(encoding="utf8")
            self.assertIn("Covers [AC02], [AC03] | Requires T001", raw)
            self.assertIn("Covers [AC04] | Requires T002, T003", raw)
            self.assertEqual(_tree_snapshot(root), snapshot)

    def test_plan_dependency_indexes_are_request_local_and_atomic(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            initial = self.call(root, "specify", 0, data={
                "title": "Reports", "outcome": "Export a report",
                "criteria": [{"description": "Export succeeds"}],
                "tasks": [{"title": title, "criteria": [0]} for title in ("Format", "Schema")],
            })
            feature = _selected_feature(initial)
            first, second = (task["id"] for task in feature["tasks"])
            new = {"title": "Export", "criteria_ids": [feature["criteria"][0]["id"]]}
            edit = {"id": second, "title": "Updated schema"}
            snapshot = _tree_snapshot(root)
            for ref in (True, -1, 1, 2, "T-foreign", second):
                with self.subTest(ref=ref), self.assertRaisesRegex(ContinuityError, r"tasks\[1\].depends_on"):
                    self.call(root, "plan", initial["revision"], data={
                        "tasks": [edit, {**new, "depends_on": [0, ref]}, {"id": first}],
                    })
                self.assertEqual(_tree_snapshot(root), snapshot)
            with self.assertRaisesRegex(ContinuityError, "criteria_ids"):
                self.call(root, "plan", initial["revision"], data={"tasks": [edit, {"criteria": [0]}]})
            with self.assertRaises(ContinuityError):
                self.call(root, "plan", initial["revision"], data={"tasks": [
                    {**edit, "depends_on": [first]}, {"id": first, "depends_on": [0]},
                ]})
            self.assertEqual(_tree_snapshot(root), snapshot)
            data = {"tasks": [edit, {**new, "depends_on": [0, first]}]}
            saved = self.call(root, "plan", initial["revision"], data=data)
            self.assertEqual(_selected_feature(saved)["tasks"][2]["depends_on"], [second, first])
            snapshot = _tree_snapshot(root)
            with self.assertRaises(ContinuityError):
                self.call(root, "plan", initial["revision"], data=data)
            self.assertEqual(_tree_snapshot(root), snapshot)

    def test_agile_plan_binds_only_the_named_feature_without_selecting_it(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            first = self.call(root, "specify", 0, data={
                "title": "Report", "outcome": "A report appears.", "criteria": [{"description": "A report appears."}],
            })
            second = self.call(root, "specify", first["revision"], data=spec_request("Other work"))
            target = _selected_feature(first)
            selection = _selected_feature(second)["id"]
            unbound = target["criteria"][0]
            planned = self.call(root, "plan", second["revision"], data={
                "feature_id": target["id"],
                "criterion_bindings": [{
                    "criterion_id": unbound["id"], "check_kind": "python-unittest", "check_target": "tests.test_report",
                }],
            })
            self.assertEqual(_selected_feature(planned)["id"], selection)
            review = execute(root, "review", None, "observer", {"feature_id": target["id"]})
            projected = cast(dict[str, object], review["review_feature"])
            (criterion,) = cast(list[dict[str, object]], projected["criteria"])
            self.assertEqual(criterion["check_kind"], "python-unittest")
            self.assertEqual(criterion["description"], unbound["description"])
            self.assertNotEqual(criterion["evidence_status"], "VERIFIED")

    def test_plan_utf8_boundary_initial_later_and_update(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            ascii_plan, accents = "a" * 16384, "é" * 8192
            fid = ""
            for rev, text in enumerate((ascii_plan, accents, ascii_plan, "Primera línea\n\n" + "ñ" * 8000, "")):
                op = "specify" if rev < 2 else "plan"
                data: dict[str, object] = spec_request(f"Report {rev}") if rev < 2 else {"feature_id": fid}
                before = _tree_snapshot(root)
                for invalid, message in (
                    (False, "plan must be text"), ("   ", "plan is empty"),
                    ("\ud800", "invalid Unicode"), ("secret\x00", "unsupported control"),
                    (ascii_plan + "x", "16385 UTF-8 bytes"), (accents + "ø", "16386 UTF-8 bytes"),
                ):
                    with self.assertRaises(ContinuityError) as error:
                        execute(root, op, rev, "s", {**data, "plan": invalid})
                    self.assertEqual(error.exception.code, "INVALID_REQUEST")
                    self.assertIn(message, str(error.exception))
                    if "UTF-8" in message:
                        self.assertIn("16384", str(error.exception))
                    self.assertLess(len(str(error.exception)), 120)
                    self.assertNotIn("secret", str(error.exception))
                    self.assertEqual(_tree_snapshot(root), before)
                view = self.call(root, op, rev, data={**data, "plan": text})
                fid = _selected_feature(view)["id"]
                self.assertEqual(view["revision"], rev + 1)
                self.assertEqual(_selected_feature(self.call(root, "status", None))["plan"], text)

    def test_plan_preserves_prose_and_fenced_headings(self) -> None:
        prose = "First paragraph.\nSoft wrap.\n\nSecond paragraph:\n\n- A list item."
        for target in ("feature", "increment"):
            for text in (
                prose,
                f"{prose}\n\n````markdown\n## Daily summary\n```\n## Plan\n````",
                "~~~markdown\n## Daily summary\n~~~",
                "Generate the report.\n\n    print(total)\n\nOutcome: Show the total.",
            ):
                with self.subTest(target=target, text=text), self._temp() as temporary:
                    root = Path(temporary)
                    created = self.call(root, "specify", 0, data={
                        **spec_request("Daily report"), "increments": [], "tasks": [],
                    })
                    feature = _selected_feature(created)
                    data: dict[str, object] = {"feature_id": feature["id"]}
                    if target == "feature":
                        data["plan"] = text
                    else:
                        data["increments"] = [{"title": "Summary", "outcome": text}]
                    planned = self.call(root, "plan", created["revision"], data=data)
                    current = _selected_feature(planned)
                    actual = current["plan"] if target == "feature" else current["increments"][0]["outcome"]
                    self.assertEqual(actual, text)

                    relative = "plan.md" if target == "feature" else "spec.md"
                    path = root / "specs" / current["directory"] / relative
                    _ = path.write_bytes(path.read_bytes() + b"\n## Unexpected section\n\nOutside the fence.\n")
                    if target == "feature":
                        adopted = self.call(root, "plan", planned["revision"], data={"feature_id": feature["id"]})
                        self.assertEqual(
                            _selected_feature(adopted)["plan"],
                            f"{text}\n\n\n\n## Unexpected section\n\nOutside the fence.",
                        )
                        continue
                    before = _tree_snapshot(root)
                    with self.assertRaises(ContinuityError) as refused:
                        self.call(root, "plan", planned["revision"], data=data)
                    self.assertEqual(refused.exception.code, "DOCUMENT_DIVERGED")
                    self.assertEqual(_tree_snapshot(root), before)

    def test_plan_links_increment_alias_after_fenced_example(self) -> None:
        for literal_alias in (False, True):
            with self.subTest(literal_alias=literal_alias), self._temp() as temporary:
                root = Path(temporary)
                created = self.call(root, "specify", 0, data={
                    **spec_request("Daily report"),
                    "increments": [{"title": "First", "outcome": "Show the basics."}],
                    "tasks": [{"title": "Basics", "increment_index": 0, "criteria": [0]}],
                })
                feature = _selected_feature(created)
                directory = root / "specs" / feature["directory"]
                spec = directory / "spec.md"
                tasks = directory / "tasks.md"
                literal = "- `S-summary` — **Example only**\n" if literal_alias else ""
                fence = f"```markdown\n{literal}## Daily summary\n```"
                _ = spec.write_bytes(spec.read_bytes().replace(
                    b"## Acceptance criteria",
                    (f"{fence}\n\n- `S-summary` — **Summary**\n  Outcome: Show the summary.\n\n"
                     "## Acceptance criteria").encode(),
                ))
                criterion = feature["criteria"][0]["id"]
                _ = tasks.write_bytes(tasks.read_bytes().replace(
                    b"<!-- evospec-notes:start -->",
                    ("### `T-summary` — Write the summary\n\n"
                     f"- Increment: `S-summary`\n- Criteria: `{criterion}`\n"
                     "- Depends on: none\n- Description:\n  Show the summary.\n\n"
                     "<!-- evospec-notes:start -->").encode(),
                ))
                admitted = _selected_feature(self.call(root, "plan", created["revision"], data={
                    "plan": "Add the summary.",
                }))
                first, summary = admitted["increments"]
                self.assertEqual(first["outcome"], f"Show the basics.\n\n{fence}")
                self.assertRegex(summary["id"], r"^S-[0-9a-f]{32}$")
                self.assertEqual(admitted["tasks"][1]["increment_id"], summary["id"])
                self.assertIn(fence.encode(), spec.read_bytes())
                self.assertIn(f'- <a name="{summary["id"]}"></a> **Summary**'.encode(), spec.read_bytes())
                self.assertIn(f"- Increment: `{summary['id']}`".encode(), tasks.read_bytes())

    def test_plan_increment_title_edit_preserves_literal_fenced_code(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            code = "```python\nif ready:\n    summarize()  \n    \n    finish()\n```"
            outcome = f"Generate the report.\n\n{code}"
            created = self.call(root, "specify", 0, data={
                **spec_request("Indented report example"),
                "increments": [{"title": "First", "outcome": outcome}], "tasks": [],
            })
            feature = _selected_feature(created)
            spec = root / "specs" / feature["directory"] / "spec.md"
            before = spec.read_bytes()
            self.assertIn(code.encode(), before)
            result = self.call(root, "plan", created["revision"], data={
                "increments": [{"id": feature["increments"][0]["id"], "title": "Renamed"}],
            })
            increment = _selected_feature(result)["increments"][0]
            self.assertEqual(increment["outcome"], outcome)
            self.assertEqual(spec.read_bytes(), before.replace(b"**First**", b"**Renamed**"))

    def test_plan_links_to_current_legacy_documents_without_copying_milestone_titles(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            created = self.call(root, "specify", 0, data={
                "title": "Daily report", "outcome": "Publish a useful summary.",
                "criteria": [{"description": "The summary includes the total."}],
                "increments": [{"title": "First milestone", "outcome": "Compute the total."}],
            })
            feature = _selected_feature(created)
            identity = feature["id"]
            folder = f"specs/{feature['directory']}"
            increment = feature["increments"][0]["id"]
            criterion = feature["criteria"][0]["id"]
            marker = f"<!-- evospec-feature: {identity} -->"
            legacy = {
                f"{folder}/spec.md": (
                    f"# Daily report\n\n{marker}\n\n## Kind\n\n- Kind: `FEATURE`\n\n"
                    "## Outcome\n\nPublish a useful summary.\n\n## Acceptance criteria\n\n"
                    f"- `{criterion}` — The summary includes the total.\n\n"
                    f"## Increments (optional Slices)\n\n- `{increment}` — **First milestone**\n"
                    "  Outcome: Compute the total.\n"
                ).encode(),
                f"{folder}/tasks.md": f"# Tasks for `{identity}`\n\n{marker}\n\n## Tasks\n".encode(),
            }
            state = ContinuityPersistence(root).load()
            assert state is not None
            for relative, content in legacy.items():
                _ = (root / relative).write_bytes(content)
                state["documents"][relative] = sha256(content).hexdigest()
            _ = (root / ".evospec/continuity.json").write_text(json.dumps(state), encoding="utf-8")
            planned = self.call(root, "plan", created["revision"], data={
                "plan": "Compute the total before publishing the report.",
            })
            plan = root / folder / "plan.md"
            published = plan.read_bytes()
            self.assertIn(b"[Feature specification](spec.md)", published)
            self.assertIn(b"[Tasks and progress](tasks.md)", published)
            for relative, content in legacy.items():
                self.assertEqual((root / relative).read_bytes(), content)
            self.assertNotIn(b"spec.md#", published)
            self.assertNotIn(b"tasks.md#", published)
            renamed = self.call(root, "plan", planned["revision"], data={
                "increments": [{"id": increment, "title": "Calculate the total"}],
            })
            self.assertEqual(_selected_feature(renamed)["increments"][0]["title"], "Calculate the total")
            self.assertIn(b"**Calculate the total**", (root / folder / "spec.md").read_bytes())
            self.assertEqual(plan.read_bytes(), published)
            self.assertNotIn(b"First milestone", published)
            renamed_spec = (root / folder / "spec.md").read_bytes()
            self.assertNotIn(f'<a name="{criterion}"></a>'.encode(), renamed_spec)
            added = self.call(root, "plan", renamed["revision"], data={
                "tasks": [{"title": "Compute the total", "criteria_ids": [criterion]}],
            })
            task = _selected_feature(added)["tasks"][0]
            reported = self.report_success(root, added, task)
            progress = (root / folder / "tasks.md").read_bytes()
            self.assertIn(b"[AC01] The summary includes the total.", progress)
            self.assertIn(b"[AC01]: spec.md\n", progress)
            self.assertNotIn(f"spec.md#{criterion}".encode(), progress)
            self.assertEqual((root / folder / "spec.md").read_bytes(), renamed_spec)
            _ = self.call(root, "upgrade_markdown", reported["revision"])
            self.assertIn(f'<a name="{criterion}"></a>'.encode(), (root / folder / "spec.md").read_bytes())
            refreshed = (root / folder / "tasks.md").read_bytes()
            self.assertIn(f"[AC01]: spec.md#{criterion}".encode(), refreshed)
            self.assertIn(b"Evidence pending: [AC01]", refreshed)

    def test_plan_increment_title_edit_preserves_admitted_outcome_field_bytes(self) -> None:
        for separator in (b"\n  ", b" "):
            with self.subTest(separator=separator), self._temp() as temporary:
                root = Path(temporary)
                created = self.call(root, "specify", 0, data={
                    **spec_request("Report example"),
                    "increments": [{"title": "First", "outcome": "Placeholder."}], "tasks": [],
                })
                feature = _selected_feature(created)
                spec = root / "specs" / feature["directory"] / "spec.md"
                code = b"```python\n  value = 1\n  ```"
                outcome = b"  Outcome:" + separator + code + b"\n"
                before = spec.read_bytes().replace(b"  Outcome: Placeholder.\n", outcome)
                self.assertIn(outcome, before)
                _ = spec.write_bytes(before)
                admitted = self.call(root, "plan", created["revision"], data={"plan": "Admit the example."})
                self.assertEqual(spec.read_bytes(), before)
                self.assertEqual(_selected_feature(admitted)["increments"][0]["outcome"], code.decode())
                renamed = self.call(root, "plan", admitted["revision"], data={
                    "increments": [{"id": feature["increments"][0]["id"], "title": "Renamed"}],
                })
                self.assertEqual(_selected_feature(renamed)["increments"][0]["title"], "Renamed")
                self.assertEqual(spec.read_bytes(), before.replace(b"**First**", b"**Renamed**"))

    def test_plan_increment_title_edit_preserves_indented_code_and_adjacent_notes(self) -> None:
        for edge in ("indented_code", "adjacent_notes"):
            with self.subTest(edge=edge), self._temp() as temporary:
                root = Path(temporary)
                created = self.call(root, "specify", 0, data={
                    **spec_request("Report example"),
                    "increments": [{"title": "First", "outcome": "Placeholder."}], "tasks": [],
                })
                feature = _selected_feature(created)
                spec = root / "specs" / feature["directory"] / "spec.md"
                before = spec.read_bytes()
                if edge == "indented_code":
                    before = before.replace(
                        b"  Outcome: Placeholder.\n", b"  Outcome:\n    ```\n    value = 1\n    ```\n",
                    )
                else:
                    main, notes_start, notes = before.partition(b"<!-- evospec-notes:start -->")
                    self.assertTrue(notes_start)
                    before = main.rstrip(b"\n").replace(
                        b"**First**\n",
                        b"**First**" + notes_start + notes.rstrip(b"\n") + b"\n",
                    ) + b"\n"
                self.assertNotEqual(spec.read_bytes(), before)
                _ = spec.write_bytes(before)
                admitted = self.call(root, "plan", created["revision"], data={"plan": "Admit the example."})
                self.assertEqual(spec.read_bytes(), before)
                outcome = _selected_feature(admitted)["increments"][0]["outcome"]
                renamed = self.call(root, "plan", admitted["revision"], data={
                    "increments": [{"id": feature["increments"][0]["id"], "title": "Renamed"}],
                })
                self.assertEqual(_selected_feature(renamed)["increments"][0]["title"], "Renamed")
                self.assertEqual(_selected_feature(renamed)["increments"][0]["outcome"], outcome)
                self.assertEqual(spec.read_bytes(), before.replace(b"**First**", b"**Renamed**"))

    def test_implement_does_not_invent_links_between_increments_and_criteria(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            created = self.call(root, "specify", 0, data={
                "title": "Two increments", "outcome": "Handle both bounds.",
                "criteria": [
                    {"description": f"Handle the {bound} bound.", "check_kind": "python-unittest",
                     "check_target": f"tests.test_{bound}"}
                    for bound in ("lower", "upper")
                ],
                "increments": [
                    {"title": "Lower bound", "outcome": "Clamp low numbers."},
                    {"title": "Upper bound", "outcome": "Clamp high numbers."},
                ],
            })
            feature = _selected_feature(created)
            started = self.call(root, "implement", created["revision"], data={
                "feature_id": feature["id"], "phase": "start",
            })
            self.assertEqual(_selected_feature(started)["tasks"], [])
            self.assertEqual(_mandate(started)["missing_increment_task_ids"], [
                item["id"] for item in feature["increments"]
            ])
            mandate_id = _mandate_id(started)
            current = started
            for increment, criterion in zip(feature["increments"], feature["criteria"], strict=True):
                current = self.call(root, "tasks", current["revision"], data={
                    "feature_id": feature["id"], "mandate_id": mandate_id,
                    "task_title": increment["title"], "increment_id": increment["id"],
                    "criteria_ids": [criterion["id"]],
                })
            first, second = _selected_feature(current)["tasks"]
            lower, upper = feature["criteria"]
            self.assertEqual((first["criteria_ids"], second["criteria_ids"]), ([lower["id"]], [upper["id"]]))
            reported = self.report_success(root, current, first, mandate_id=mandate_id)
            with self.assertRaisesRegex(ContinuityError, "must be linked"):
                self.record_check(root, reported["revision"], first, upper, mandate_id=mandate_id)
            checked = self.record_check(root, reported["revision"], first, lower, mandate_id=mandate_id)
            self.assertEqual(_mandate(checked)["next_task"], second["id"])

    def test_legacy_reader_preserves_identity_and_corruption_errors(self) -> None:
        from evospec.continuity_documents import parse_document_content

        fid = "F-" + "1" * 32
        value = {"feature_id": fid, "plan": "Résumé"}
        content = ("<!-- evospec-data:start -->\r\n```json\r\n" + json.dumps(value)
                   + "\r\n```\r\n<!-- evospec-data:end -->").encode()
        self.assertEqual(parse_document_content(content, "plan.md", "plan", fid), value)
        for bad, detail in (
            (content[:-1], "no complete legacy data block"),
            (content.replace(b"json", b"text"), "malformed legacy data block"),
            (content.replace(b"{", b"{?"), "legacy data cannot be parsed"),
            (content.replace(fid.encode(), b"other"), "data belongs to another Feature"),
        ):
            with self.assertRaisesRegex(ContinuityError, detail) as error:
                parse_document_content(bad, "plan.md", "plan", fid)
            self.assertEqual(error.exception.code, "DOCUMENT_DIVERGED")

    def test_converge_filter_equivalence_and_busy_precedence(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            feature = _selected_feature(self.call(root, "specify", 0, data=spec_request()))
            task_id = feature["tasks"][0]["id"]
            self.call(root, "implement", 1, data={"task_id": task_id, "phase": "begin"})
            correction = {"feature_id": feature["id"], "task_title": "Correction",
                          "criteria_ids": [feature["criteria"][0]["id"]]}
            before = _tree_snapshot(root)
            filters: dict[str, set[str]] = {}
            original = continuity._keys

            def observe(data: dict[str, object], allowed: set[str]) -> None:
                if "task_title" in allowed:
                    filters[operation] = allowed
                original(data, allowed)

            with patch.object(continuity, "_keys", observe):
                for operation in ("tasks", "converge"):
                    with self.assertRaises(ContinuityError) as error:
                        self.call(root, operation, 2, data={**correction, "depends_on": [task_id]})
                    expected = "EXECUTION_BUSY" if operation == "tasks" else "INVALID_REQUEST"
                    self.assertEqual(error.exception.code, expected)
            with self.assertRaises(ContinuityError) as busy:
                self.call(root, "converge", 2, data=correction)
            self.assertEqual(busy.exception.code, "EXECUTION_BUSY")
            self.assertEqual(_tree_snapshot(root), before)

            fields = ("feature_id", "task_title", "task_description", "increment_id",
                      "criteria_ids", "mandate_id", "depends_on", "unknown")
            self.assertEqual(filters["converge"], set(fields[:6]))
            self.assertEqual(filters["tasks"], set(fields[:7]))

            def check(keys: dict[str, object], *rules: set[str]) -> tuple[str, str] | None:
                try:
                    for rule in rules:
                        original(keys, rule)
                except ContinuityError as error:
                    return error.code, str(error)
                return None

            for mask in range(256):
                keys: dict[str, object] = {key: True for i, key in enumerate(fields) if mask & (1 << i)}
                strict = check(keys, filters["converge"])
                self.assertEqual(strict, check(keys, filters["converge"], filters["tasks"]), keys)
                self.assertEqual(strict is None, mask < 64)

    def test_agile_review_list_and_convergence_preserve_feature_selection_and_scope(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            first = self.call(root, "specify", 0, data=spec_request("First Feature"))
            first_id = _selected_feature(first)["id"]
            second = self.call(root, "specify", first["revision"], data=spec_request("Second Feature"))
            selected = self.call(root, "use", second["revision"], data={"feature_id": first_id})
            second_id = _selected_feature(second)["id"]
            before = _tree_snapshot(root)
            listed = execute(root, "list", None, "observer")
            self.assertEqual(
                {item["title"] for item in cast(list[dict[str, str]], listed["features"])},
                {"First Feature", "Second Feature"},
            )
            review = execute(root, "review", selected["revision"], "observer", {"feature_id": second_id})
            self.assertEqual(cast(dict[str, object], review["review_feature"])["id"], second_id)
            self.assertEqual(_tree_snapshot(root), before)
            self.assertEqual(_selected_feature(selected)["id"], first_id)

            criterion_id = _selected_feature(selected)["criteria"][0]["id"]
            correction = {
                "feature_id": first_id, "task_title": "Correct the current behavior",
                "criteria_ids": [criterion_id],
            }
            with self.assertRaises(ContinuityError):
                self.call(root, "converge", selected["revision"], data={**correction, "outcome": "New scope"})
            self.assertEqual(_tree_snapshot(root), before)
            converged = self.call(root, "converge", selected["revision"], data=correction)
            feature = _selected_feature(converged)
            self.assertEqual(feature["outcome"], _selected_feature(selected)["outcome"])
            self.assertEqual(feature["tasks"][-1]["criteria_ids"], [criterion_id])
            self.assertEqual(feature["status"], "OPEN")
            self.assertIsNone(feature["acceptance"])

    def scoped_record_data(
        self, root: Path, revision: int, session: str, message: str,
        operation: str = "clarify", /, **data: object,
    ) -> dict[str, object]:
        before = _tree_snapshot(root)
        proposed = WorkflowService.open(root).continuity(
            operation, revision, session, {**data, "decision_phase": "preview"},
        )
        self.assertEqual(_tree_snapshot(root), before)
        proposal = cast(dict[str, object], proposed["decision_proposal"])
        self.assertEqual(proposal["basis_revision"], revision)
        return {
            **data, "decision_phase": "apply",
            "decision_observation": {"message_id": message, "binding": proposal["binding"]},
        }

    def test_agile_plan_evolution_carries_unchanged_receipts_into_next_completion(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            described = self.call(root, "specify", 0, data={
                "title": "Print receipts", "outcome": "Operators can print receipts.",
                "criteria": [
                    {"description": "Show the total.", "check_kind": "python-unittest", "check_target": "tests.test_receipt"},
                    {"description": "Show a date.", "check_kind": "python-unittest", "check_target": "tests.test_receipt"},
                ],
            })
            feature = _selected_feature(described)
            feature_id = feature["id"]
            total, date = feature["criteria"]
            planned = self.call(root, "plan", described["revision"], data={
                "feature_id": feature_id,
                "increments": [{"title": "Receipt fields", "outcome": "Show both fields."}],
                "tasks": [
                    {"title": "Print total", "increment_index": 0, "criteria_ids": [total["id"]]},
                    {"title": "Print date", "increment_index": 0, "criteria_ids": [date["id"]]},
                ],
            })
            planned_feature = _selected_feature(planned)
            first, second = planned_feature["tasks"]
            self.assertEqual(first["increment_id"], planned_feature["increments"][0]["id"])
            refined = self.call(root, "plan", planned["revision"], data={
                "feature_id": feature_id, "tasks": [{"id": second["id"], "depends_on": [first["id"]]}],
            })
            self.assertEqual(_selected_feature(refined)["tasks"][1]["depends_on"], [first["id"]])
            before = _tree_snapshot(root)
            with self.assertRaises(ContinuityError):
                self.call(root, "plan", refined["revision"], data={
                    "feature_id": feature_id, "tasks": [{"id": first["id"], "depends_on": [second["id"]]}],
                })
            self.assertEqual(_tree_snapshot(root), before)
            current = self.call(root, "implement", refined["revision"], data={"feature_id": feature_id, "phase": "start"})
            mandate_id = _mandate_id(current)
            for task, criterion in zip(_selected_feature(current)["tasks"], (total, date), strict=True):
                current = self.report_success(root, current, task, mandate_id=mandate_id)
                current = self.record_check(root, current["revision"], task, criterion, mandate_id=mandate_id)
            closed = self.close_accepted(root, self.accept_feature(root, current, mandate_id=mandate_id), mandate_id=mandate_id)
            historical = _selected_feature(closed)
            directory = root / "specs" / historical["directory"]
            spec = directory / "spec.md"
            spec.write_bytes(spec.read_bytes().replace(b"Show a date.", b"Show a local date."))
            edited = _tree_snapshot(root)
            projected = _selected_feature(self.call(root, "status", None))
            self.assertEqual(projected["status"], "OPEN")
            self.assertEqual(_tree_snapshot(root), edited)
            admitted = self.call(root, "change", closed["revision"], data={"feature_id": feature_id})
            feature = _selected_feature(admitted)
            self.assertEqual((feature["id"], feature["cycle"]), (feature_id, 2))
            self.assertEqual(feature["closure_history"], historical["closure_history"])
            self.assertEqual(_criterion_check(feature["criteria"][0]), _criterion_check(historical["criteria"][0]))
            self.assertNotEqual(feature["criteria"][1].get("evidence_status"), "VERIFIED")
            current = self.call(root, "implement", admitted["revision"], data={"feature_id": feature_id, "phase": "start"})
            new_mandate = _mandate_id(current)
            pending = _selected_feature(current)
            self.assertEqual([task["attempts"] for task in pending["tasks"]], [1, 1])
            self.assertEqual([task["status"] for task in pending["tasks"]], ["COMPLETED", "REPORTED"])
            current = self.record_check(root, current["revision"], pending["tasks"][1], pending["criteria"][1], mandate_id=new_mandate)
            again = self.close_accepted(root, self.accept_feature(root, current, mandate_id=new_mandate), mandate_id=new_mandate)
            self.assertEqual(len(_selected_feature(again)["closure_history"]), 2)
            self.assertEqual([task["attempts"] for task in _selected_feature(again)["tasks"]], [1, 1])

    def test_agile_change_after_completing_with_reused_evidence(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            described = self.call(root, "specify", 0, data={
                "title": "Print receipts", "outcome": "Operators can print receipts.",
                "criteria": [
                    {"description": f"Show the {field}.", "check_kind": "python-unittest",
                     "check_target": "tests.test_receipt"}
                    for field in ("total", "date")
                ],
            })
            feature = _selected_feature(described)
            feature_id = feature["id"]
            clarified = self.call(root, "clarify", described["revision"], data={
                "feature_id": feature_id, "question": "Which date?", "decision": "The sale date.",
            })
            planned = self.call(root, "plan", clarified["revision"], data={
                "feature_id": feature_id,
                "increments": [
                    {"title": f"Print the {field}", "outcome": f"Show the {field}."}
                    for field in ("total", "date")
                ],
                "tasks": [
                    {"title": f"Print the {field}", "increment_index": index, "criteria_ids": [criterion["id"]]}
                    for index, (field, criterion) in enumerate(zip(("total", "date"), feature["criteria"], strict=True))
                ],
            })
            first, second = _selected_feature(planned)["tasks"]
            total, date = feature["criteria"]
            start = {"feature_id": feature_id, "phase": "start"}
            partial = self.call(root, "implement", planned["revision"], data={
                **start, "increment_ids": [_selected_feature(planned)["increments"][0]["id"]],
            })
            first_mandate = _mandate_id(partial)
            reported = self.report_success(root, partial, first, mandate_id=first_mandate)
            checked = self.record_check(root, reported["revision"], first, total, mandate_id=first_mandate)
            self.assertEqual(_mandate(checked)["status"], "FINISHED")

            continued = self.call(root, "implement", checked["revision"], data={**start, "mode": "ALL"})
            completion_mandate = _mandate_id(continued)
            self.assertNotEqual(completion_mandate, first_mandate)
            self.assertEqual(_mandate(continued)["next_task"], second["id"])
            reported = self.report_success(root, continued, second, mandate_id=completion_mandate)
            checked = self.record_check(root, reported["revision"], second, date, mandate_id=completion_mandate)
            accepted = self.accept_feature(root, checked, mandate_id=completion_mandate)
            closed = self.close_accepted(root, accepted, mandate_id=completion_mandate)
            self.assertEqual(_selected_feature(closed)["status"], "CLOSED")
            state_path = root / ".evospec" / "continuity.json"
            historical = json.loads(state_path.read_bytes())
            receipt = historical["acceptances"][0]
            self.assertEqual(receipt["mandate_id"], completion_mandate)
            self.assertEqual(receipt["tasks"][0]["attempt_mandate_id"], first_mandate)
            self.assertEqual(receipt["tasks"][0]["check_refs"], [historical["checks"][0]["evidence_ref"]])

            changed = self.call(root, "change", closed["revision"], data={
                "feature_id": feature_id, "criteria": [{"id": date["id"], "description": "Show the local date."}],
            })
            renewed = self.call(root, "implement", changed["revision"], data=start)
            self.assertNotEqual(_mandate_id(renewed), completion_mandate)
            current = _selected_feature(renewed)
            self.assertEqual([task["attempts"] for task in current["tasks"]], [1, 1])
            self.assertEqual([task["status"] for task in current["tasks"]], ["COMPLETED", "REPORTED"])
            revised = json.loads(state_path.read_bytes())
            for key in ("acceptances", "closures", "attempts", "checks"):
                self.assertEqual(revised[key], historical[key])
            self.assertEqual(revised["mandate_history"][-1], historical["mandates"][feature_id])
            self.assertNotEqual(current["criteria"][1].get("evidence_status"), "VERIFIED")

            for tamper in ("future_mandate", "scope", "attempt"):
                with self.subTest(tamper=tamper):
                    invalid = json.loads(state_path.read_bytes())
                    historical_receipt = invalid["acceptances"][0]
                    if tamper == "future_mandate":
                        historical_receipt["mandate_id"] = _mandate_id(renewed)
                    elif tamper == "scope":
                        invalid["mandate_history"][-1]["criteria"][0]["digest"] = "f" * 64
                    else:
                        historical_receipt["tasks"][0]["evidence_ref"] = "fixture: unrecorded attempt evidence"
                    with self.assertRaisesRegex(ContinuityError, "does not identify its exact") as rejected:
                        validate_continuity_state(invalid)
                    self.assertEqual(rejected.exception.code, "CORRUPT_CONTINUITY")

    def test_constitution_update_cannot_write_technology_stack(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            feature = self.call(root, "specify", 0, data=spec_request())
            creation = self.scoped_record_data(root, feature["revision"], "s1", "tool-1", "constitution", **_tool_constitution_request())
            first = execute(root, "constitution", feature["revision"], "s1", creation, opencode_observed=True)
            self.assertIn("](constitution.md)", (root / "specs" / "README.md").read_text(encoding="utf-8"))
            before = _tree_snapshot(root)
            for extra in ({"terms": {"technology_stack": ["SQLite"]}}, {"stack_markdown": "SQLite"}):
                with self.assertRaises(ContinuityError) as rejected:
                    execute(root, "constitution", 2, "s1", {
                        **_tool_constitution_request(), **extra,
                        "decision_phase": "preview", "supersedes": first["recorded_decision_id"],
                    })
                self.assertEqual(rejected.exception.code, "INVALID_REQUEST")
            self.assertEqual(_tree_snapshot(root), before)

    def test_constitution_replaces_exact_markdown_and_records_pending_human_text(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            created = self.call(root, "specify", 0, data=spec_request())
            path = root / "specs" / "constitution.md"
            original = (
                b"# Team charter\r\n\r\n## Purpose  \r\n\r\n  Support Casio.  \r\n\r\n"
                b"## Principles\r\n\r\n- Keep it simple.\r\n\r\n"
                b"## Boundaries\r\n\r\n- Do not publish externally.\r\n\r\n"
                b"## Success conditions\r\n\r\n  - Run on Casio.  \r\n\r\n"
                b"## Everyday examples\r\n\r\n- Retail checkout.\r\n\r\n"
                b"<!-- evospec-notes:start -->\r\nHuman notes.\r\n<!-- evospec-notes:end -->\r\n"
            )
            _ = path.write_bytes(original)
            consulted = execute(root, "constitution", None, "s1", {"decision_phase": "consult"})
            head = cast(dict[str, object], consulted["constitution"])
            self.assertEqual(head["constitution_markdown"], original.decode())
            before = _tree_snapshot(root)
            for invalid in (None, {"purpose": ["Not text"]}, " \n", "text\x00", "\ud800", "x" * (512 * 1024 + 1)):
                with self.subTest(kind=type(invalid)), self.assertRaises(ContinuityError) as rejected:
                    execute(root, "constitution", created["revision"], "s1", {
                        "decision_phase": "preview", "supersedes": head["id"], "constitution_markdown": invalid,
                    })
                code = "LIMIT_EXCEEDED" if isinstance(invalid, str) and len(invalid) > 512 * 1024 else "INVALID_REQUEST"
                self.assertEqual(rejected.exception.code, code)
            self.assertEqual(_tree_snapshot(root), before)
            changes = original.replace(b"Casio.", b"Casio and HP.")
            payload = self.scoped_record_data(
                root, created["revision"], "s1", "tool-update", "constitution",
                constitution_markdown=changes.decode(), supersedes=head["id"],
            )
            with self.assertRaises(ContinuityError) as forbidden:
                execute(root, "constitution", created["revision"], "s1", payload)
            self.assertEqual(forbidden.exception.code, "DECISION_AGREEMENT_REQUIRED")
            self.assertEqual(_tree_snapshot(root), before)

            saved = execute(root, "constitution", created["revision"], "s1", payload, opencode_observed=True)
            current = cast(dict[str, object], execute(root, "constitution", None, "s1", {"decision_phase": "consult"})["constitution"])
            self.assertEqual(current["constitution_markdown"], changes.decode())
            self.assertNotIn("constitution_markdown", json.dumps(saved))
            self.assertEqual((current["source"], current["supersedes"]), ("OPENCODE_TOOL_PERMISSION", head["id"]))
            self.assertEqual(path.read_bytes(), changes)
            history = execute(root, "constitution", None, "observer", {"decision_phase": "history"})
            (prior,) = cast(list[dict[str, object]], history["constitution_history"])
            self.assertEqual((prior["id"], prior["source"], prior["constitution_markdown"]), (
                head["id"], "MARKDOWN", original.decode(),
            ))
            revision = cast(int, saved["revision"])
            approved = self.scoped_record_data(
                root, revision, "s1", "stale-amendment", "constitution",
                constitution_markdown=changes.decode() + "\nAgent draft.", supersedes=current["id"],
            )
            _ = path.write_bytes(changes + b"\nHuman edit after approval.")
            human = _tree_snapshot(root)
            with self.assertRaises(ContinuityError) as stale:
                execute(root, "constitution", revision, "s1", approved, opencode_observed=True)
            self.assertEqual(stale.exception.code, "INVALID_DECISION_REFERENCE")
            self.assertEqual(_tree_snapshot(root), human)

    def test_agile_use_switch_does_not_admit_edits_or_repeat_running_task(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            second = self.call(root, "specify", 0, data=spec_request("Other Feature"))
            other = _selected_feature(second)
            first = self.call(root, "specify", second["revision"], data=spec_request("Running Feature"))
            feature = _selected_feature(first)
            task = feature["tasks"][0]
            started = self.call(root, "implement", first["revision"], data={"task_id": task["id"], "phase": "begin"})
            spec = root / "specs" / feature["directory"] / "spec.md"
            _ = spec.write_bytes(spec.read_bytes().replace(b"# Running Feature", b"# Running Feature (edited)"))
            before = _tree_snapshot(root)
            switched = self.call(root, "use", started["revision"], data={"feature_id": other["id"]})
            self.assertEqual(_selected_feature(switched)["id"], other["id"])
            self.assertEqual(switched["execution"], started["execution"])
            after = _tree_snapshot(root)
            self.assertEqual({path for path in before if before[path] != after[path]}, {Path(".evospec/continuity.json")})
            with self.assertRaises(ContinuityError) as duplicate:
                self.call(root, "implement", switched["revision"], data={"feature_id": other["id"], "phase": "start"})
            self.assertEqual(duplicate.exception.code, "EXECUTION_BUSY")
            self.assertEqual(_tree_snapshot(root), after)
            reconciled = self.call(root, "resume", switched["revision"], "recovery", {
                "feature_id": feature["id"], "task_id": task["id"], "reconcile": "INCOMPLETE",
                "evidence_ref": "Observed the previous attempt had not changed files.",
            })
            self.assertIsNone(reconciled["execution"])
            work = self.call(root, "status", None)
            self.assertEqual(_selected_feature(work)["id"], other["id"])

    def test_constitution_read_and_proposal_do_not_initialize_then_record_and_specify_share_ledger(self) -> None:
        with self._temp() as temporary, self._temp() as lock_temporary:
            root, lock_root = Path(temporary), Path(lock_temporary)
            with patch("evospec.persistence.tempfile.gettempdir", return_value=str(lock_root)):
                before = (_tree_snapshot(root), _tree_snapshot(lock_root))
                self.assertEqual(execute(root, "constitution", None, "s1", {"decision_phase": "consult"}), {
                    "mode": "COMPOSED", "revision": 0, "constitution": None,
                })
                self.assertEqual(
                    execute(root, "constitution", None, "s1", {"decision_phase": "history"})["constitution_history"], [],
                )
                terms = _tool_constitution_request()
                payload = self.scoped_record_data(root, 0, "s1", "m1", "constitution", **terms)
                self.assertEqual((_tree_snapshot(root), _tree_snapshot(lock_root)), before)
                with self.assertRaisesRegex(ContinuityError, "permission-gated tool"):
                    execute(root, "constitution", 0, "s1", payload)
                self.assertEqual((_tree_snapshot(root), _tree_snapshot(lock_root)), before)

                recorded = execute(root, "constitution", 0, "s1", payload, opencode_observed=True)
                identity = recorded["recorded_decision_id"]
                self.assertEqual(recorded["revision"], 1)
                projected = execute(root, "status", None, "s2")
                self.assertEqual(projected["features"], [])
                self.assertEqual(projected["constitution_id"], identity)
                self.assertEqual(projected["current_decisions"], [])
                self.assertEqual({path.name for path in (root / "specs").iterdir()}, {"constitution.md", "decisions.md"})
                self.assertNotIn("constitution_history", projected)
                admitted = execute(root, "constitution", None, "s2", {"decision_phase": "consult"})
                self.assertEqual(admitted["constitution"], {
                     "id": identity, "constitution_markdown": terms["constitution_markdown"],
                    "source": "OPENCODE_TOOL_PERMISSION", "message_id": "m1", "session_id": "s1",
                    "supersedes": None, "revision": 1,
                })

                before_feature = _tree_snapshot(root)
                with self.assertRaises(ContinuityError) as denied:
                    execute(root, "specify", 1, "s2", {
                        **spec_request(), "constitution_review": {"id": identity, "status": "CONFLICT"},
                    })
                self.assertEqual(denied.exception.code, "CONSTITUTION_CONFLICT")
                self.assertEqual(_tree_snapshot(root), before_feature)
                created = execute(root, "specify", 1, "s2", {
                    **spec_request(), "constitution_review": {"id": identity, "status": "COMPATIBLE"},
                })
                self.assertEqual(created["revision"], 2)
                self.assertEqual(created["constitution_id"], identity)
                self.assertEqual((root / "specs/constitution.md").read_bytes(), before_feature[Path("specs/constitution.md")][1])

    def test_constitution_tool_amendment_keeps_legacy_terms_and_rationale(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            legacy_terms, rationale = constitution_terms({
                "identity": "Example project", "purpose": "Preserve project records.",
                "principles": ["Use plain language.", "Keep A & B.", "Remove this rule."],
                "invariants": ["Keep historical receipts."], "boundaries": ["Do not publish externally."],
                "success_conditions": ["Readers can recover the agreed history."],
            }, "Establish limits before implementation.")
            store = ContinuityPersistence(root)
            # Seed old bytes without restoring the retired public admission route.
            with store.transaction():
                state = continuity._empty_state(root)
                candidate = continuity._copy_state(state)
                old_id = continuity._new_id("D", candidate)
                record: ContinuityDecisionDocument = {
                    "id": old_id, "question": continuity.CONSTITUTION_QUESTION,
                    "decision": continuity.constitution_decision(legacy_terms, rationale),
                }
                candidate["decision_admissions"] = [{
                    "id": old_id, "feature_id": None, "supersedes": None,
                    "source": "OPENCODE_SESSION_CONTEXT", "message_id": "old-msg", "session_id": "legacy",
                    "revision": 1, "kind": "CONSTITUTION", "content_digest": continuity._digest(record),
                }]
                writes = continuity._write_project_decision(None, candidate, record)
                decisions = writes["specs/decisions.md"][0]
                self.assertIn(b"\n- Keep A & B.\n", decisions)
                self.assertNotIn(b"Keep A &amp; B.", decisions)
                self.assertEqual(read_project_decisions(decisions), [record])
                escaped = decisions.replace(b"Historical Constitution legacy terms", b"Historical Constitution terms")
                escaped = re.sub(
                    rb"(?ms)^```\n(.*?)\n```\n",
                    lambda match: b"".join(b"    " + row + b"\n" if row else b"\n" for row in match[1].split(b"\n")),
                    escaped.replace(b"Keep A & B.", b"Keep A &amp; B."),
                )
                self.assertIn(b"    - Keep A &amp; B.", escaped)
                self.assertEqual(read_project_decisions(escaped), [record])
                compatibility = continuity._copy_state(candidate)
                compatibility["documents"]["specs/decisions.md"] = sha256(escaped).hexdigest()
                self.assertEqual(refresh_project_decisions(escaped, compatibility), decisions)
                original = (
                    b"# Our team charter\r\n\r\n## Identity\r\n\r\nExample project\r\n\r\n"
                    b"## Purpose  \r\n\r\n  Preserve project records.  \r\n\r\n"
                    b"## PRINCIPLES  \r\n\r\n  - Use plain language.  \r\n\r\n"
                    b"<!-- evospec-notes:start -->\r\n## Human context\r\n\r\nKeep `this exact prose`.\r\n<!-- evospec-notes:end -->\r\n"
                    b"- Keep A &#38; B.  \r\n- Remove this rule.\r\n\r\n"
                    b"## Invariants\r\n\r\n- Keep historical receipts.\r\n\r\n"
                    b"## Boundaries\r\n\r\n- Do not publish externally.\r\n\r\n"
                    b"## Success conditions\r\n\r\n- Readers can recover the agreed history.\r\n"
                )
                writes["specs/constitution.md"] = (original, None)
                _ = continuity._publish_mutation(store, state, candidate, writes, "legacy", decision_id=old_id)
            constitution_path = root / "specs" / "constitution.md"
            updated = original.replace(b"- Remove this rule.", b"- Record the result.\r\n- Share the outcome.")
            payload = self.scoped_record_data(root, 1, "new", "tool-message", "constitution",
                                               constitution_markdown=updated.decode(), supersedes=old_id)
            snapshot = _tree_snapshot(root)
            with self.assertRaises(ContinuityError) as forbidden:
                execute(root, "constitution", 1, "new", payload)
            self.assertEqual(forbidden.exception.code, "DECISION_AGREEMENT_REQUIRED")
            self.assertEqual(_tree_snapshot(root), snapshot)
            with self.assertRaises(ContinuityError) as interrupted:
                execute(root, "constitution", 1, "new", payload, FailReplace(2), opencode_observed=True)
            self.assertEqual(interrupted.exception.code, "RECOVERY_INCOMPLETE")
            prepared = json.loads((root / ".evospec" / "continuity.json").read_bytes())["pending"]
            self.assertEqual(
                prepared["read_set"]["specs/constitution.md"],
                sha256(original).hexdigest(),
            )
            recorded_id = prepared["next_state"]["decision_admissions"][-1]["id"]
            self.assertEqual(execute(root, "resume", 1, "new")["revision"], 2)
            old_page = execute(root, "constitution", 2, "reader", {"decision_phase": "history"})
            (old,) = cast(list[dict[str, object]], old_page["constitution_history"])
            self.assertEqual(old["terms"], legacy_terms)
            self.assertEqual(old["rationale"], rationale)
            self.assertEqual(old["source"], "OPENCODE_SESSION_CONTEXT")
            current = execute(root, "constitution", None, "reader", {"decision_phase": "consult"})
            head = cast(dict[str, object], current["constitution"])
            self.assertEqual(head["id"], recorded_id)
            self.assertEqual(head["constitution_markdown"], updated.decode())
            self.assertEqual(head["supersedes"], old_id)
            self.assertEqual(head["source"], "OPENCODE_TOOL_PERMISSION")
            self.assertEqual(head["rationale"], rationale)
            self.assertEqual(current["constitution_version"], 2)
            self.assertEqual(constitution_path.read_bytes(), updated)

    def test_constitution_reads_legacy_native_admission_without_rewriting_it(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            payload = self.scoped_record_data(root, 0, "legacy", "tool-message", "constitution",
                                              **_tool_constitution_request())
            execute(root, "constitution", 0, "legacy", payload, opencode_observed=True)
            marker = root / ".evospec/continuity.json"
            state = json.loads(marker.read_bytes())
            identity = state["decision_admissions"][0]["id"]
            publication = b"# Charter\n\n## Principles\n\n- Use plain language.\n"
            record: ContinuityDecisionDocument = {
                "id": identity, "question": continuity.CONSTITUTION_QUESTION,
                "decision": continuity.constitution_decision({"principles": ["Use plain language."]}, None),
            }
            decisions, _ = continuity._write_project_decision(None, state, record)["specs/decisions.md"]
            for name, content in (("constitution", publication), ("decisions", decisions)):
                relative = f"specs/{name}.md"
                _ = (root / relative).write_bytes(content)
                state["documents"][relative] = sha256(content).hexdigest()
            state["decision_admissions"][0].update(
                source="OPENCODE_NATIVE_COMMAND", message_id="native-constitution:" + "a" * 64,
                content_digest=continuity._digest(record),
            )
            marker.write_text(json.dumps(state), encoding="utf-8")
            before = _tree_snapshot(root)
            reading = execute(root, "constitution", None, "reader", {"decision_phase": "consult"})
            head = cast(dict[str, object], reading["constitution"])
            self.assertEqual(head["source"], "OPENCODE_NATIVE_COMMAND")
            self.assertEqual(reading["constitution_version"], 1)
            self.assertEqual(_tree_snapshot(root), before)

    def test_constitution_amendment_preserves_checkpoint_evidence_and_exact_history(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            init = self.call(root, "specify", 0, data=spec_request())
            features = _selected_feature(init)
            first, second, _ = features["tasks"]
            checked = self.report_success(root, init, first)
            checked = self.record_check(root, checked["revision"], first, features["criteria"][0])
            begun = self.call(root, "implement", checked["revision"], data={"task_id": second["id"], "phase": "begin"})
            terms = _tool_constitution_request()
            first_request = self.scoped_record_data(root, begun["revision"], "s1", "m1", "constitution", **terms)
            first_save = execute(root, "constitution", begun["revision"], "s1", first_request, opencode_observed=True)
            old = first_save["recorded_decision_id"]
            revision = cast(int, first_save["revision"])
            prior = ContinuityPersistence(root).load()
            assert prior is not None
            decision_path = root / "specs/decisions.md"
            first_document = decision_path.read_bytes()
            compatible = {"id": old, "status": "COMPATIBLE"}
            before = _tree_snapshot(root)
            rejected_cases: tuple[tuple[str, dict[str, object], str], ...] = (
                ("clarify", {
                    "decision_scope": "PROJECT", "decision_phase": "preview", "supersedes": old,
                    "question": "Replace governance?", "decision": "Override", "constitution_review": compatible,
                }, "INVALID_DECISION_REFERENCE"),
                ("clarify", {
                    "decision_scope": "PROJECT", "decision_phase": "preview",
                    "question": "Project Constitution", "decision": "Unstructured", "constitution_review": compatible,
                }, "INVALID_REQUEST"),
                ("constitution", {**terms, "decision_phase": "preview"}, "INVALID_DECISION_REFERENCE"),
            )
            for operation, payload, code in rejected_cases:
                with self.subTest(operation=operation, code=code), self.assertRaises(ContinuityError) as rejected:
                    execute(root, operation, revision, "s2", payload)
                self.assertEqual(rejected.exception.code, code)
                self.assertEqual(_tree_snapshot(root), before)

            new_markdown = "# Record keeping\n\nExplain how project records are kept.\n"
            amendment = {"constitution_markdown": new_markdown, "supersedes": old}
            new_request = self.scoped_record_data(root, revision, "s2", "m2", "constitution", **amendment)
            with self.assertRaises(ContinuityError) as changed:
                execute(root, "constitution", revision, "s2", {
                    **new_request, "constitution_markdown": "Change after permission.",
                }, opencode_observed=True)
            self.assertEqual(changed.exception.code, "DECISION_AGREEMENT_REQUIRED")
            self.assertEqual(_tree_snapshot(root), before)
            original = decision_path.read_bytes()
            with self.assertRaises(ContinuityError) as drift:
                execute(root, "constitution", revision, "s2", new_request, EditOnJournalReplace(
                    decision_path, "A third-version claim changed a governance dependency.\n",
                ), opencode_observed=True)
            self.assertEqual(drift.exception.code, "DOCUMENT_DIVERGED")
            pending = _tree_snapshot(root)
            preview = cast(dict[str, object], execute(root, "status", None, "s2")["publication_recovery"])
            dependencies = preview["conflict_paths"]
            self.assertEqual(dependencies, [decision_path.relative_to(root).as_posix()])
            with self.assertRaises(ContinuityError) as rebase:
                execute(root, "resume", revision, "s2", {
                    "publication_resolution": preview["token"], "preserve_current_paths": dependencies,
                })
            self.assertEqual(rebase.exception.code, "PENDING_RESOLUTION_UNSAFE")
            self.assertEqual(_tree_snapshot(root), pending)
            decision_path.write_bytes(original)
            saved = execute(root, "resume", revision, "s2")
            self.assertEqual(saved["revision"], revision + 1)
            ledger = ContinuityPersistence(root).load()
            assert ledger is not None
            for key in ("features", "execution", "attempts", "checks", "task_states"):
                self.assertEqual(ledger[key], prior[key], key)
            self.assertEqual(ledger.get("decision_admissions", [])[:-1], prior.get("decision_admissions"))
            self.assertIn(first_document.split(b"<!-- evospec-notes:start -->")[0].rstrip(), decision_path.read_bytes())
            history = execute(root, "constitution", revision + 1, "s3", {"decision_phase": "history"})
            original = cast(list[dict[str, object]], history["constitution_history"])[0]
            self.assertEqual((original["id"], original["constitution_markdown"]), (old, terms["constitution_markdown"]))
            self.assertEqual(history["constitution_total"], 2)
            current = execute(root, "constitution", revision + 1, "s3", {
                "decision_phase": "history", "decision_offset": history["constitution_next_offset"],
            })
            head = cast(list[dict[str, object]], current["constitution_history"])[0]
            self.assertEqual((head["id"], head["supersedes"], head["constitution_markdown"]), (saved["constitution_id"], old, new_markdown))
            status = execute(root, "status", None, "s3")
            self.assertEqual(status["current_decisions"], [])
            self.assertNotIn("Clarify the purpose.", json.dumps(status))
            with self.assertRaises(ContinuityError) as stale:
                execute(root, "plan", revision + 1, "s3", {"plan": "A plan", "constitution_review": compatible})
            self.assertEqual(stale.exception.code, "STALE_CONSTITUTION")

    def test_constitution_amendment_does_not_invalidate_unchanged_acceptance(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            terms = _tool_constitution_request()
            create = self.scoped_record_data(root, 0, "s1", "m1", "constitution", **terms)
            first = execute(root, "constitution", 0, "s1", create, opencode_observed=True)
            head = first["recorded_decision_id"]
            review = {"id": head, "status": "COMPATIBLE"}
            result = self.call(root, "specify", 1, data={
                **spec_request(), "increments": [], "tasks": [{"title": "Complete the Task"}],
                "constitution_review": review,
            })
            feature = _selected_feature(result)
            task, criterion = feature["tasks"][0], feature["criteria"][0]
            begun = self.call(root, "implement", result["revision"], data={
                "task_id": task["id"], "phase": "begin", "constitution_review": review,
            })
            completed = self.call(root, "implement", begun["revision"], data={
                "task_id": task["id"], "phase": "report", "result": "SUCCEEDED", "report": "The Task is complete.",
            })
            accepted = self.accept_feature(root, self.record_check(root, completed["revision"], task, criterion))
            revision = accepted["revision"]
            acceptance = cast(dict[str, object], _selected_feature(accepted)["acceptance"])
            self.assertEqual(acceptance["status"], "CURRENT")
            amend = self.scoped_record_data(root, revision, "s1", "m2", "constitution", **{
                "constitution_markdown": "Keep these terms for the next review.", "supersedes": head,
            })
            execute(root, "constitution", revision, "s1", amend, opencode_observed=True)
            current = self.call(root, "status", None)
            self.assertEqual(current["revision"], revision + 1)
            self.assertEqual(_selected_feature(current)["acceptance"], acceptance)
            closed = self.close_accepted(root, current)
            self.assertEqual(_selected_feature(closed)["status"], "CLOSED")

    def test_constitution_first_claim_refuses_foreign_bytes_and_an_artifact_claim(self) -> None:
        for path, claim in (("specs/constitution.md", False), ("specs/decisions.md", False), ("specs/constitution.md", True)):
            with self.subTest(path=path, claim=claim), self._temp() as temporary:
                root = Path(temporary)
                revision = 0
                if claim:
                    revision = self.call(root, "specify", 0, data={
                        **spec_request(), "criteria": [{
                            "description": "Keep this artifact claim.", "check_kind": "artifact-present",
                            "check_target": path.upper(),
                        }],
                    })["revision"]
                else:
                    (root / "specs").mkdir()
                    (root / path).write_bytes(b"Foreign governance text\n")
                before = _tree_snapshot(root)
                if claim or path != "specs/constitution.md":
                    self.assertIsNone(execute(root, "constitution", None, "s1", {"decision_phase": "consult"})["constitution"])
                with self.assertRaises(ContinuityError) as collision:
                    execute(root, "constitution", revision, "s1", {**_tool_constitution_request(), "decision_phase": "preview"})
                self.assertEqual(collision.exception.code, "DECISION_PATH_IN_USE" if claim else "DOCUMENT_DIVERGED")
                self.assertEqual(_tree_snapshot(root), before)

    def test_constitution_first_publication_recovers_and_does_not_adopt_third_version(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            payload = self.scoped_record_data(root, 0, "s1", "m1", "constitution", **_tool_constitution_request())
            with self.assertRaises(ContinuityError) as interrupted:
                execute(root, "constitution", 0, "s1", payload, FailReplace(3), opencode_observed=True)
            self.assertEqual(interrupted.exception.code, "RECOVERY_INCOMPLETE")
            projected = root / "specs/constitution.md"
            intended = projected.read_bytes()
            projected.write_bytes(b"third version; leave untouched\n")
            before = _tree_snapshot(root)
            for phase in ("consult", "history"):
                with self.assertRaises(ContinuityError) as pending:
                    execute(root, "constitution", None, "s2", {"decision_phase": phase})
                self.assertEqual(pending.exception.code, "RECOVERY_REQUIRED")
            diagnostics = cast(dict[str, object], execute(root, "status", None, "s2")["publication_recovery"])
            self.assertEqual(diagnostics["conflict_paths"], ["specs/constitution.md"])
            self.assertNotIn("third version", json.dumps(diagnostics))
            for payload in ({}, {
                "publication_resolution": diagnostics["token"], "preserve_current_paths": ["specs/constitution.md"],
            }):
                with self.assertRaises(ContinuityError):
                    execute(root, "resume", 0, "s2", payload)
                self.assertEqual(_tree_snapshot(root), before)
            projected.write_bytes(intended)
            recovered = execute(root, "resume", 0, "s2")
            self.assertEqual((recovered["revision"], recovered["features"]), (1, []))
            ledger = ContinuityPersistence(root).load()
            assert ledger is not None
            self.assertIsNone(ledger["pending"])
            self.assertEqual(len(ledger.get("decision_admissions", [])), 1)
            # A matching raw byte digest does not make a projection or admission authoritative.
            projected.write_bytes(b"foreign replacement with a matching byte digest\n")
            marker = root / ".evospec/continuity.json"
            changed = json.loads(marker.read_bytes())
            changed["documents"]["specs/constitution.md"] = sha256(projected.read_bytes()).hexdigest()
            marker.write_text(json.dumps(changed), encoding="utf-8")
            self.assertEqual(execute(root, "status", None, "s2")["status"], "DOCUMENT_CONFLICT")
            with self.assertRaisesRegex(ContinuityError, "does not match the recorded version"):
                execute(root, "constitution", None, "s2", {"decision_phase": "history"})
            del changed["decision_admissions"][0]["kind"]
            marker.write_text(json.dumps(changed), encoding="utf-8")
            with self.assertRaises(ContinuityError) as hidden:
                execute(root, "constitution", None, "s2", {"decision_phase": "consult"})
            self.assertEqual(hidden.exception.code, "CORRUPT_CONTINUITY")

    def test_constitution_first_publication_rejects_an_occupied_ancestor_before_lock(self) -> None:
        with self._temp() as temporary, self._temp() as lock_temporary:
            root, lock_root = Path(temporary), Path(lock_temporary)
            with patch("evospec.persistence.tempfile.gettempdir", return_value=str(lock_root)):
                terms = _tool_constitution_request()
                record = self.scoped_record_data(root, 0, "s1", "m1", "constitution", **terms)
                (root / "specs").write_bytes(b"unowned regular file\n")
                before = (_tree_snapshot(root), _tree_snapshot(lock_root))
                for data in ({**terms, "decision_phase": "preview"}, record):
                    with self.subTest(phase=data["decision_phase"]), self.assertRaises(ContinuityError) as rejected:
                        execute(root, "constitution", 0, "s1", dict(data), opencode_observed=data is record)
                    self.assertEqual(rejected.exception.code, "UNSAFE_PATH")
                    self.assertIn("non-directory ancestor", str(rejected.exception))
                    self.assertEqual((_tree_snapshot(root), _tree_snapshot(lock_root)), before)
                self.assertFalse((root / ".evospec").exists())

    def test_constitution_mandate_recovery_retains_governance_dependencies_without_blocking_task_reports(self) -> None:
        for governed in (True, False):
            with self.subTest(governed=governed), self._temp() as temporary:
                root = Path(temporary)
                store = ContinuityPersistence(root)
                marker = root / ".evospec/continuity.json"
                terms = _tool_constitution_request()
                review: dict[str, object] = {}
                head: str | None = None
                if governed:
                    record = self.scoped_record_data(root, 0, "s1", "m1", "constitution", **terms)
                    head = cast(str, execute(root, "constitution", 0, "s1", record, opencode_observed=True)["recorded_decision_id"])
                    review["constitution_review"] = {"id": head, "status": "COMPATIBLE"}
                created = self.call(root, "specify", int(governed), "s1", {**spec_request(), **review})
                feature = _selected_feature(created)
                revision = created["revision"]
                start = {"phase": "start", "feature_id": feature["id"], **review}
                with self.assertRaises(ContinuityError) as interrupted:
                    execute(root, "implement", revision, "s1", start, FailReplace(2))
                self.assertEqual(interrupted.exception.code, "PUBLICATION_UNCERTAIN")
                prepared = marker.read_bytes()
                paths = ("specs/constitution.md", "specs/decisions.md") if governed else ()
                admitted_bytes = {path: (root / path).read_bytes() for path in paths}
                reads = json.loads(prepared)["pending"]["read_set"]
                self.assertEqual(
                    {path: reads[path] for path in paths},
                    {path: sha256(content).hexdigest() for path, content in admitted_bytes.items()},
                )
                self.assertIn(f"specs/{feature['directory']}/spec.md", reads)
                for path, content in admitted_bytes.items():
                    with self.subTest(dependency=path):
                        journal = json.loads(prepared)
                        del journal["pending"]["read_set"][path]
                        marker.write_text(json.dumps(journal), encoding="utf-8")
                        before = _tree_snapshot(root)
                        with self.assertRaisesRegex(ContinuityError, "exact governance read dependencies") as missing:
                            execute(root, "resume", revision, "s1")
                        self.assertEqual(missing.exception.code, "CORRUPT_CONTINUITY")
                        self.assertEqual(_tree_snapshot(root), before)
                        marker.write_bytes(prepared)
                        (root / path).write_bytes(b"foreign version\n")
                        snapshot = _tree_snapshot(root)
                        pending_status = execute(root, "status", None, "s1")
                        self.assertEqual(pending_status["next_action"], (
                            "preserve conflicting bytes separately and restore the exact journal inputs before resume"
                        ))
                        preview = cast(dict[str, object], pending_status["publication_recovery"])
                        self.assertEqual(preview["conflict_paths"], [path])
                        self.assertEqual(_tree_snapshot(root), snapshot)
                        with self.assertRaises(ContinuityError) as preserve:
                            execute(root, "resume", revision, "s1", {
                                "publication_resolution": preview["token"],
                                "preserve_current_paths": [path],
                            })
                        self.assertEqual(preserve.exception.code, "PENDING_RESOLUTION_UNSAFE")
                        self.assertEqual(_tree_snapshot(root), snapshot)
                        with self.assertRaises(ContinuityError) as drift:
                            execute(root, "resume", revision, "s1")
                        self.assertEqual(drift.exception.code, "DOCUMENT_DIVERGED")
                        self.assertEqual(_tree_snapshot(root), snapshot)
                        (root / path).write_bytes(content)
                recovered = execute(root, "resume", revision, "s1")
                self.assertEqual(recovered["revision"], revision + 1)
                saved = store.load()
                assert saved is not None
                self.assertIsNone(saved["pending"])
                if head is None:
                    continue
                # A read-only status prerequisite exposes the open mandate even without a checkpoint.
                before = _tree_snapshot(root)
                status = execute(root, "status", None, "s1")
                self.assertIsNone(status["execution"])
                mandate_id = cast(dict[str, object], status["mandate"])["id"]
                self.scoped_record_data(root, revision + 1, "s1", "m2", "constitution", **{
                    "constitution_markdown": "Keep the input scope small.", "supersedes": head,
                })
                self.assertEqual(_tree_snapshot(root), before)
                task = feature["tasks"][0]
                self.call(root, "implement", revision + 1, "s1", {
                    "phase": "begin", "task_id": task["id"], "mandate_id": mandate_id, **review,
                })
                foreign = root / "specs/decisions.md"
                foreign.write_bytes(b"unreconciled governance edit\n")
                reported = self.call(root, "implement", revision + 2, "s1", {
                    "phase": "report", "task_id": task["id"], "mandate_id": mandate_id,
                    "result": "SUCCEEDED", "report": "Preserve what the Task already did.",
                })
                self.assertEqual(reported["revision"], revision + 3)
                saved = store.load()
                assert saved is not None
                self.assertIsNone(saved["execution"])
                self.assertEqual(saved["attempts"][-1]["status"], "REPORTED")
                self.assertEqual(foreign.read_bytes(), b"unreconciled governance edit\n")

    def test_governed_widening_binds_evidence_without_journaling_task_progress(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            session = "s1"
            payload = self.scoped_record_data(
                root, 0, session, "m1", "constitution", constitution_markdown="Verify behavior.",
            )
            head = execute(root, "constitution", 0, session, payload, opencode_observed=True)["recorded_decision_id"]
            review = {"constitution_review": {"id": head, "status": "COMPATIBLE"}}
            created = self.call(root, "specify", 1, session, {
                "title": "Recover stored work", "outcome": "Saved work can be restored.",
                "criteria": [
                    {"description": "Store the work.", "check_kind": "artifact-present", "check_target": "saved.txt"},
                    {"description": "Restore the work."},
                ],
                "tasks": [
                    {"title": "Save work", "criteria": [0]},
                    {"title": "Restore work", "criteria": [1]},
                ],
                **review,
            })
            feature = _selected_feature(created)
            first, second = feature["tasks"]
            partial = self.call(root, "implement", created["revision"], session, {
                "phase": "start", "feature_id": feature["id"], "mode": "PARTIAL",
                "task_ids": [first["id"]], **review,
            })
            partial_id = _mandate_id(partial)
            begun = self.call(root, "implement", partial["revision"], session, {
                "phase": "begin", "task_id": first["id"], "mandate_id": partial_id, **review,
            })
            blocked = self.call(root, "implement", begun["revision"], session, {
                "phase": "report", "task_id": first["id"], "mandate_id": partial_id,
                "result": "BLOCKED", "report": "The previous save route was blocked.",
            })
            self.assertEqual(_selected_feature(blocked)["tasks"][0]["status"], "BLOCKED")
            tasks_path = f"specs/{feature['directory']}/tasks.md"
            document = root / tasks_path
            snapshot = document.read_bytes()
            self.assertIn(" — Blocked.".encode(), snapshot)
            store = ContinuityPersistence(root)
            before = store.load()
            assert before is not None

            preparation = TrackReplacements()
            widened = self.call(root, "implement", blocked["revision"], session, {
                "phase": "start", "feature_id": feature["id"], "mode": "ALL",
                "replace_mandate_id": partial_id,
                "criterion_bindings": [{
                    "criterion_id": feature["criteria"][1]["id"],
                    "check_kind": "artifact-present", "check_target": "restored.txt",
                }],
                **review,
            }, operations=preparation)
            self.assertEqual(widened["revision"], blocked["revision"] + 1)
            self.assertEqual(
                {path.relative_to(root.resolve()).as_posix() for path in preparation.targets},
                {".evospec/continuity.json", f"specs/{feature['directory']}/spec.md"},
            )
            self.assertEqual(document.read_bytes(), snapshot)
            self.assertIn(b"Snapshot from the last Task publication", snapshot)
            current = _selected_feature(widened)
            self.assertEqual([task["status"] for task in current["tasks"]], ["READY", "READY"])
            self.assertEqual(current["criteria"][1]["check_target"], "restored.txt")
            self.assertIn(tasks_path, _document_changes(widened)["generated"])
            after = store.load()
            assert after is not None
            self.assertEqual(after["attempts"], before["attempts"])
            self.assertIsNone(after["pending"])

            next_task = self.call(root, "implement", widened["revision"], session, {
                "phase": "begin", "task_id": second["id"], "mandate_id": _mandate_id(widened), **review,
            })
            self.assertEqual(_execution(next_task)["task_id"], second["id"])
            self.assertNotIn(" — Blocked.".encode(), document.read_bytes())
            self.assertNotIn(tasks_path, _document_changes(next_task)["generated"])

    def test_governed_preparation_recovers_only_its_original_scope(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            marker = root / ".evospec/continuity.json"
            payload = self.scoped_record_data(root, 0, "s1", "m1", "constitution",
                                              constitution_markdown="Verify behavior.")
            head = execute(root, "constitution", 0, "s1", payload, opencode_observed=True)["recorded_decision_id"]
            review = {"constitution_review": {"id": head, "status": "COMPATIBLE"}}
            created = self.call(root, "specify", 1, "s1", {
                "title": "Clamp", "outcome": "Numbers stay within bounds.",
                "criteria": [{"description": "Numbers within bounds are unchanged."}], **review,
            })
            feature = _selected_feature(created)
            other = self.call(root, "specify", created["revision"], "s1", {
                "title": "Other Feature", "outcome": "Show the result.",
                "criteria": [{"description": "The result is visible."}],
                "tasks": [{"title": "Show the result", "criteria": [0]}], **review,
            })
            other_feature = _selected_feature(other)
            other_path = f"specs/{other_feature['directory']}/spec.md"
            revision = other["revision"]
            with self.assertRaises(ContinuityError) as interrupted:
                execute(root, "implement", revision, "s1", {
                    "phase": "start", "feature_id": feature["id"], **review,
                    "criterion_bindings": [{
                        "criterion_id": feature["criteria"][0]["id"], "check_kind": "python-unittest",
                        "check_target": "tests.test_clamp",
                    }],
                }, FailReplace(2))
            self.assertEqual(interrupted.exception.code, "RECOVERY_INCOMPLETE")
            prepared = marker.read_bytes()
            spec_path = f"specs/{feature['directory']}/spec.md"
            tasks_path = f"specs/{feature['directory']}/tasks.md"
            for defect in ("missing governance", "other Feature", "changed requirement", "changed selection"):
                with self.subTest(defect=defect):
                    journal = json.loads(prepared)
                    pending = journal["pending"]
                    self.assertEqual({item["path"] for item in pending["writes"]}, {spec_path, tasks_path})
                    if defect == "missing governance":
                        del pending["read_set"]["specs/decisions.md"]
                    elif defect == "other Feature":
                        digest = journal["documents"][other_path]
                        pending["writes"].append({
                            "path": other_path, "before": digest, "sha256": digest,
                            "content": (root / other_path).read_text(encoding="utf-8"),
                        })
                    elif defect == "changed requirement":
                        spec = next(item for item in pending["writes"] if item["path"] == spec_path)
                        spec["content"] = spec["content"].replace("Numbers stay within bounds.", "Numbers are unbounded.")
                        spec["sha256"] = sha256(spec["content"].encode("utf-8")).hexdigest()
                        pending["next_state"]["documents"][spec_path] = spec["sha256"]
                    else:
                        pending["next_state"]["session_features"] = {}
                    marker.write_text(json.dumps(journal), encoding="utf-8")
                    before = _tree_snapshot(root)
                    with self.assertRaises(ContinuityError) as rejected:
                        execute(root, "resume", revision, "s1")
                    self.assertEqual(rejected.exception.code, "CORRUPT_CONTINUITY")
                    self.assertEqual(_tree_snapshot(root), before)
            marker.write_bytes(prepared)
            spec_write = next(item for item in json.loads(prepared)["pending"]["writes"] if item["path"] == spec_path)
            # Resume after the spec replacement succeeded but Task publication did not.
            (root / spec_path).write_bytes(spec_write["content"].encode("utf-8"))
            self.assertEqual(execute(root, "resume", revision, "s1")["revision"], revision + 1)
            reviewed = execute(root, "review", None, "s1", {"feature_id": feature["id"]})
            target = cast(dict[str, object], reviewed["review_feature"])
            self.assertEqual(target["outcome"], feature["outcome"])
            self.assertEqual(len(cast(list[object], target["tasks"])), 1)
            existing_tasks = root / "specs" / other_feature["directory"] / "tasks.md"
            original_tasks = existing_tasks.read_bytes()
            spec_only = self.call(root, "implement", revision + 1, "s1", {
                "phase": "start", "feature_id": other_feature["id"], **review,
                "criterion_bindings": [{
                    "criterion_id": other_feature["criteria"][0]["id"],
                    "check_kind": "python-unittest", "check_target": "tests.test_result",
                }],
            })
            self.assertEqual(_selected_feature(spec_only)["criteria"][0]["check_target"], "tests.test_result")
            self.assertEqual(existing_tasks.read_bytes(), original_tasks)

    def test_constitution_amendment_recovery_rejects_schema_valid_unrelated_state_delta(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            store = ContinuityPersistence(root)
            marker = root / ".evospec/continuity.json"
            terms = _tool_constitution_request()
            record = self.scoped_record_data(root, 0, "s1", "m1", "constitution", **terms)
            head = execute(root, "constitution", 0, "s1", record, opencode_observed=True)["recorded_decision_id"]
            self.call(root, "specify", 1, "s1", {
                **spec_request(), "constitution_review": {"id": head, "status": "COMPATIBLE"},
            })
            amend = self.scoped_record_data(root, 2, "s1", "m2", "constitution", **{
                "constitution_markdown": "Clarify the existing governance record.", "supersedes": head,
            })
            with self.assertRaises(ContinuityError) as interrupted:
                execute(root, "constitution", 2, "s1", amend, FailReplace(2), opencode_observed=True)
            self.assertEqual(interrupted.exception.code, "RECOVERY_INCOMPLETE")
            prepared = marker.read_bytes()
            for change in ({"default_feature_id": None}, {"session_features": {}}):
                journal = json.loads(prepared)
                journal["pending"]["next_state"].update(change)
                validate_continuity_state(journal["pending"]["next_state"], repository_id=store.repository_id, pending_state=True)
                marker.write_text(json.dumps(journal), encoding="utf-8")
                before = _tree_snapshot(root)
                with self.assertRaisesRegex(ContinuityError, "must not change unrelated Composed state") as rejected:
                    execute(root, "resume", 2, "s1")
                self.assertEqual(rejected.exception.code, "CORRUPT_CONTINUITY")
                self.assertEqual(_tree_snapshot(root), before)
            marker.write_bytes(prepared)
            self.assertEqual(execute(root, "resume", 2, "s1")["revision"], 3)

    def test_constitution_human_then_tool_recovery_only_publishes_its_approved_transition(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            store = ContinuityPersistence(root)
            marker = root / ".evospec/continuity.json"
            creation = self.scoped_record_data(root, 0, "s1", "create", "constitution", **_tool_constitution_request())
            execute(root, "constitution", 0, "s1", creation, opencode_observed=True)
            self.call(root, "specify", 1, "s1", spec_request())
            publication = root / "specs/constitution.md"
            human = "Human addition.\n"
            _ = publication.write_bytes(human.encode())
            reviewed = execute(root, "constitution", 2, "s1", {"decision_phase": "consult"})
            head = cast(dict[str, object], reviewed["constitution"])
            updated = human + "\nApproved amendment."
            amend = self.scoped_record_data(root, 2, "s1", "amend", "constitution",
                                           constitution_markdown=updated, supersedes=head["id"])
            with self.assertRaises(ContinuityError) as interrupted:
                execute(root, "constitution", 2, "s1", amend, FailReplace(2), opencode_observed=True)
            self.assertEqual(interrupted.exception.code, "RECOVERY_INCOMPLETE")
            prepared = marker.read_bytes()
            for defect in ("unexpected target", "changed selection"):
                with self.subTest(defect=defect):
                    journal = json.loads(prepared)
                    pending = journal["pending"]
                    if defect == "unexpected target":
                        relative = "specs/README.md"
                        digest = journal["documents"][relative]
                        pending["read_set"][relative] = digest
                        pending["writes"].append({
                            "path": relative, "before": digest, "sha256": digest,
                            "content": (root / relative).read_bytes().decode(),
                        })
                    else:
                        pending["next_state"]["session_features"] = {}
                    validate_continuity_state(pending["next_state"], repository_id=store.repository_id, pending_state=True)
                    _ = marker.write_text(json.dumps(journal), encoding="utf-8")
                    before = _tree_snapshot(root)
                    with self.assertRaises(ContinuityError) as rejected:
                        execute(root, "resume", 2, "s1")
                    self.assertEqual(rejected.exception.code, "CORRUPT_CONTINUITY")
                    self.assertEqual(_tree_snapshot(root), before)
            _ = marker.write_bytes(prepared)
            self.assertEqual(execute(root, "resume", 2, "s1")["revision"], 3)
            self.assertEqual(publication.read_bytes().decode(), updated)
            page = execute(root, "constitution", 3, "s1", {"decision_phase": "history", "decision_offset": 1})
            (prior,) = cast(list[dict[str, object]], page["constitution_history"])
            self.assertEqual((prior["id"], prior["source"], prior["constitution_markdown"]), (head["id"], "MARKDOWN", human))

    def test_constitution_assessment_rejects_edit_after_review_before_staging(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            create = self.scoped_record_data(root, 0, "s1", "create", "constitution", **_tool_constitution_request())
            execute(root, "constitution", 0, "s1", create, opencode_observed=True)
            self.call(root, "specify", 1, "s1", spec_request())
            path = root / "specs/constitution.md"
            assessed, drifted = b"Assessed human edit.", b"Different human edit."
            _ = path.write_bytes(assessed)
            viewed = execute(root, "constitution", 2, "s1", {"decision_phase": "consult"})
            head = cast(dict[str, object], viewed["constitution"])
            before = _tree_snapshot(root)
            snapshot = continuity._constitution_snapshot

            def edit_after_read(
                store: ContinuityPersistence, state: ContinuityStateData,
            ) -> tuple[list[ConstitutionVersion], bytes | None]:
                seen = snapshot(store, state)
                _ = path.write_bytes(drifted)
                return seen

            with patch("evospec.continuity._constitution_snapshot", side_effect=edit_after_read):
                with self.assertRaises(ContinuityError) as rejected:
                    execute(root, "plan", 2, "s1", {
                        "plan": "Do not admit the unassessed edit.",
                        "constitution_review": {"id": head["id"], "status": "COMPATIBLE"},
                    })
            self.assertEqual(rejected.exception.code, "STALE_CONSTITUTION")
            after = _tree_snapshot(root)
            self.assertEqual(path.read_bytes(), drifted)
            self.assertEqual({path for path in before if before[path] != after[path]}, {Path("specs/constitution.md")})
            self.assertEqual(before.keys(), after.keys())

    def test_scoped_decisions_travel_across_sessions_without_leaking_other_features(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            initial = self.call(root, "specify", 0, "s1", {
                **spec_request("First Feature"), "increments": [],
                "tasks": [{"title": "First Task", "criteria": [0]}],
            })
            f1 = _selected_feature(initial)
            checked = self.record_check(
                root, initial["revision"], f1["tasks"][0], f1["criteria"][0], session="s1",
            )
            legacy = self.add_historical_decision(root, checked, "Old question?", "Legacy history", session="s1")
            legacy_records = _selected_feature(legacy)["decisions"]
            self.assertEqual(set(legacy_records[0]), {"id", "question", "decision"})
            self.assertTrue(_criterion_check(_selected_feature(legacy)["criteria"][0])["fresh"])
            feature_path = root / "specs" / f1["directory"] / "decisions.md"
            old_history = feature_path.read_bytes().split(b"<!-- evospec-notes:start -->")[0].rstrip()
            project_path = root / "specs" / "decisions.md"
            self.assertFalse(project_path.exists())

            def record(revision: int, session: str, message: str, **data: object) -> dict[str, object]:
                payload = self.scoped_record_data(root, revision, session, message, **data)
                workflow = WorkflowService.open(root)
                receipt = workflow.continuity("clarify", revision, session, payload, opencode_observed=True)
                self.assertIn("recorded_decision_id", receipt)
                return workflow.continuity("status", None, session)

            project = record(legacy["revision"], "s1", "m1", decision_scope="PROJECT",
                             question="Project question?", decision="First project agreement")
            revision = cast(int, project["revision"])
            self.assertTrue(project_path.is_file())
            p1 = cast(list[dict[str, object]], project["current_decisions"])[0]
            self.assertEqual((p1["source"], p1["message_id"], p1["revision"]),
                             ("OPENCODE_TOOL_PERMISSION", "m1", revision))
            self.assertEqual(_selected_feature(_continuity_view(project)), _selected_feature(legacy))

            local_decision = "F1-only agreement refers to `D-note`"
            first = record(revision, "s1", "m2", decision_scope="FEATURE",
                           question="First Feature question?", decision=local_decision)
            self.assertTrue(feature_path.read_bytes().startswith(old_history))
            self.assertEqual(_selected_feature(_continuity_view(first))["decisions"], legacy_records)
            feature_bytes = feature_path.read_bytes()
            feature_path.write_bytes(feature_bytes.replace(b"F1-only agreement", b"Unagreed change"))
            before = _tree_snapshot(root)
            with self.assertRaises(ContinuityError) as raised:
                execute(root, "change", cast(int, first["revision"]), "s1", {"feature_id": f1["id"]})
            self.assertEqual(raised.exception.code, "DECISION_HISTORY_IMMUTABLE")
            self.assertEqual(_tree_snapshot(root), before)
            feature_path.write_bytes(feature_bytes.replace(
                b"<!-- evospec-notes:start -->",
                b"### `D-note` \xe2\x80\x94 Legacy observation\n\nNot a scoped decision.\n\n<!-- evospec-notes:start -->",
            ))
            reconciled = self.call(
                root, "change", cast(int, first["revision"]), "s1", {"feature_id": f1["id"]},
            )
            second = self.call(
                root, "specify", reconciled["revision"], "s2", spec_request("Second Feature"),
            )
            f2 = _selected_feature(second)
            self.assertNotEqual(f1["id"], f2["id"])
            other = record(second["revision"], "s2", "m3", decision_scope="FEATURE",
                           question="Second Feature question?", decision="F2-only agreement")
            replace = record(cast(int, other["revision"]), "s2", "m4", decision_scope="PROJECT",
                             supersedes=p1["id"], question="Project question?", decision="New project agreement")
            f1_status = WorkflowService.open(root).continuity("status", None, "s1")
            f2_status = WorkflowService.open(root).continuity("status", None, "another-session")
            for session, view, selected, local, foreign in (
                ("s1", f1_status, f1, local_decision, "F2-only agreement"),
                ("another-session", f2_status, f2, "F2-only agreement", local_decision),
            ):
                self.assertEqual(view["selected_feature_id"], selected["id"])
                self.assertNotIn(foreign, json.dumps(view))
                history: list[dict[str, object]] = []
                offset: int | None = 0
                while offset is not None:
                    page = execute(root, "status", cast(int, view["revision"]), session, {
                        "decision_view": "history", "decision_offset": offset,
                    })
                    self.assertNotIn(foreign, json.dumps(page))
                    history.extend(cast(list[dict[str, object]], page["decision_history"]))
                    offset = cast(int | None, page["decision_next_offset"])
                old, replacement = [item for item in history if item["decision_scope"] == "PROJECT"]
                self.assertEqual(old, {**p1, "active": False})
                self.assertEqual(replacement["supersedes"], p1["id"])
                self.assertEqual(
                    {item["decision"] for item in cast(list[dict[str, object]], view["current_decisions"])},
                    {local, "New project agreement"},
                )
            self.assertEqual(replace["current_decisions"], f2_status["current_decisions"])
            self.assertIn(b"First project agreement", project_path.read_bytes())

    def test_scoped_clarify_rejects_missing_mismatched_stale_and_out_of_scope_agreements(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            initial = self.call(root, "specify", 0, "s1", {
                **spec_request("Protected Feature"), "increments": [],
                "tasks": [{"title": "Complete work", "criteria": [0]}],
            })
            f1 = _selected_feature(initial)
            project = {"decision_scope": "PROJECT", "question": "What policy?", "decision": "Policy A"}
            p1 = self.scoped_record_data(root, initial["revision"], "s1", "m1", **project)
            committed = execute(root, "clarify", initial["revision"], "s1", p1, opencode_observed=True)
            revision = cast(int, committed["revision"])
            project_id = committed["recorded_decision_id"]
            replacement = self.scoped_record_data(
                root, revision, "s1", "m2", **{**project, "decision": "Policy B", "supersedes": project_id},
            )
            before = _tree_snapshot(root)
            attempts: tuple[tuple[int, str, dict[str, object], str], ...] = (
                (revision, "s1", {**project, "decision_phase": "apply"}, "DECISION_AGREEMENT_REQUIRED"),
                (revision, "s1", {**replacement, "decision": "Unagreed change"}, "DECISION_AGREEMENT_REQUIRED"),
                (revision, "s2", replacement, "DECISION_AGREEMENT_REQUIRED"),
                (revision, "s1", {**replacement, "decision_scope": "FEATURE"}, "INVALID_DECISION_REFERENCE"),
                (revision, "s1", {**replacement, "supersedes": "D-" + "0" * 32}, "INVALID_DECISION_REFERENCE"),
                (initial["revision"], "s1", p1, "STALE_REVISION"),
                (revision, "s1", self.scoped_record_data(root, revision, "s1", "m1", **project),
                 "DECISION_AGREEMENT_REPLAY"),
            )
            for basis, session, payload, code in attempts:
                with self.subTest(code=code), self.assertRaises(ContinuityError) as raised:
                    execute(root, "clarify", basis, session, payload, opencode_observed=True)
                self.assertEqual(raised.exception.code, code)
                self.assertEqual(_tree_snapshot(root), before)
            replaced = execute(root, "clarify", revision, "s1", replacement, opencode_observed=True)
            new_revision = cast(int, replaced["revision"])
            before = _tree_snapshot(root)
            with self.assertRaisesRegex(ContinuityError, "active scoped decision"):
                execute(root, "clarify", new_revision, "s1", {
                    **project, "supersedes": project_id, "decision_phase": "preview",
                })
            self.assertEqual(_tree_snapshot(root), before)
            reported = self.report_success(root, self.call(root, "status", None), f1["tasks"][0])
            checked = self.record_check(root, reported["revision"], f1["tasks"][0], f1["criteria"][0])
            closed = self.close_accepted(root, self.accept_feature(root, checked))
            before = _tree_snapshot(root)
            execute(root, "clarify", closed["revision"], "s1", {
                **project, "decision_scope": "FEATURE", "decision_phase": "preview",
            })
            self.assertEqual(_tree_snapshot(root), before)
            # Initialized Composed fixture with no project default or session selection.
            state_path = root / ".evospec" / "continuity.json"
            state = json.loads(state_path.read_bytes())
            state["default_feature_id"] = None
            state["session_features"] = {}
            state_path.write_text(json.dumps(state), encoding="utf-8")
            payload = self.scoped_record_data(root, closed["revision"], "s3", "m3", **project)
            execute(root, "clarify", closed["revision"], "s3", payload, opencode_observed=True)
            standalone = execute(root, "status", None, "s3")
            self.assertIsNone(standalone["selected_feature_id"])
            self.assertEqual(len(cast(list[object], standalone["current_decisions"])), 2)

    def test_scoped_observation_binds_tool_message_to_current_terms_and_root(self) -> None:
        with self._temp() as temporary, self._temp() as other_temporary:
            root, other = Path(temporary), Path(other_temporary)
            revision = self.call(root, "specify", 0, "s1", spec_request())["revision"]
            self.call(other, "specify", 0, "s1", spec_request())
            terms = {"decision_scope": "PROJECT", "question": "Which café?", "decision": "Use café A"}
            latest = cast(dict[str, str], execute(root, "clarify", revision, "s1", {
                **terms, "decision_phase": "preview",
            })["decision_proposal"])
            binding = latest["binding"]
            payload = self.scoped_record_data(root, revision, "s1", "m1", **terms)
            before = {path: _tree_snapshot(path) for path in (root, other)}
            for path, session, basis, data, observed, code in (
                (other, "s1", revision, payload, True, "DECISION_AGREEMENT_REQUIRED"),
                (root, "s2", revision, payload, True, "DECISION_AGREEMENT_REQUIRED"),
                (root, "s1", revision - 1, payload, True, "STALE_REVISION"),
                (root, "s1", revision, payload, False, "INVALID_REQUEST"),
                (root, "s1", revision, {**payload, "decision_issuance": "old-token"}, True, "INVALID_REQUEST"),
                (root, "s1", revision, {**payload, "decision": "Use café B"}, True, "DECISION_AGREEMENT_REQUIRED"),
                (root, "s1", revision, {**payload, "decision_scope": "FEATURE"}, True, "DECISION_AGREEMENT_REQUIRED"),
            ):
                with self.subTest(session=session, code=code), self.assertRaises(ContinuityError) as raised:
                    execute(path, "clarify", basis, session, data, opencode_observed=observed)
                self.assertEqual(raised.exception.code, code)
                self.assertEqual(_tree_snapshot(path), before[path])
            for invalid in (f"{binding}\v", binding.upper()):
                with self.assertRaisesRegex(ContinuityError, "exact current decision"):
                    execute(root, "clarify", revision, "s1", {
                        **payload, "decision_observation": {"message_id": "m1", "binding": invalid},
                    }, opencode_observed=True)
                self.assertEqual(_tree_snapshot(root), before[root])
            saved = execute(root, "clarify", revision, "s1", payload, opencode_observed=True)
            saved_revision = saved["revision"]
            if type(saved_revision) is not int:
                raise AssertionError("expected integer continuity revision")
            self.assertEqual(saved_revision, revision + 1)
            page = execute(root, "status", saved_revision, "s2", {"decision_view": "current"})
            (entry,) = cast(list[dict[str, object]], page["current_decisions"])
            self.assertEqual({key: entry[key] for key in terms}, terms)
            self.assertEqual((entry["source"], entry["session_id"], entry["message_id"]),
                             ("OPENCODE_TOOL_PERMISSION", "s1", "m1"))
            self.assertNotIn(binding, (root / ".evospec" / "continuity.json").read_text(encoding="utf-8"))

    def test_caller_supplied_scoped_decision_cannot_use_retired_token_payload(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            revision = self.call(root, "specify", 0, "s1", spec_request())["revision"]
            payload = self.scoped_record_data(root, revision, "s1", "m1", decision_scope="PROJECT",
                                              question="Which café?", decision="Use café A")
            _ = payload.pop("decision_observation")
            before = _tree_snapshot(root)
            with self.assertRaises(ContinuityError) as obsolete:
                execute(root, "clarify", revision, "s1", {
                    **payload, "decision_agreement": {"confirmation": "CONFIRM " + "a" * 20, "message_id": "m1"},
                })
            self.assertEqual(obsolete.exception.code, "INVALID_REQUEST")
            self.assertEqual(_tree_snapshot(root), before)
            saved = execute(root, "clarify", revision, "s1", payload)
            self.assertEqual(saved["revision"], revision + 1)

    def test_constitution_checkout_does_not_create_a_markdown_amendment(self) -> None:
        for actual_edit in (False, True):
            with self.subTest(actual_edit=actual_edit), self._temp() as temporary:
                root = Path(temporary)
                payload = self.scoped_record_data(root, 0, "s1", "m1", "constitution", **_tool_constitution_request())
                _ = execute(root, "constitution", 0, "s1", payload, opencode_observed=True)
                journal = root / ".evospec" / "continuity.json"
                original = json.loads(journal.read_bytes())["decision_admissions"]
                for name in ("decisions", "constitution"):
                    path = root / "specs" / f"{name}.md"
                    _ = path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
                decisions = root / "specs" / "decisions.md"
                before = decisions.read_bytes()
                publication = root / "specs" / "constitution.md"
                if actual_edit:
                    _ = publication.write_bytes(publication.read_bytes() + b"New requirement.\r\n")
                source = publication.read_bytes()
                _ = execute(root, "specify", 1, "s2", spec_request())
                admissions = json.loads(journal.read_bytes())["decision_admissions"]
                self.assertEqual(admissions[:len(original)], original)
                self.assertEqual(len(admissions), len(original) + int(actual_edit))
                self.assertEqual(publication.read_bytes(), source)
                self.assertEqual(decisions.read_bytes() != before, actual_edit)
                self.assertNotEqual(execute(root, "status", None, "s3").get("status"), "DOCUMENT_CONFLICT")

    def test_project_decision_crlf_checkout_preserves_history_and_write_guards(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            payload = self.scoped_record_data(root, 0, "s1", "m1", "constitution", **_tool_constitution_request())
            _ = execute(root, "constitution", 0, "s1", payload, opencode_observed=True)
            path = root / "specs" / "decisions.md"
            lf = path.read_bytes()
            crlf = lf.replace(b"\n", b"\r\n")
            for invalid in (lf + b" ", lf.replace(b"\n", b"\r\n", 1), b"\xef\xbb\xbf" + lf):
                _ = path.write_bytes(invalid)
                status = execute(root, "status", None, "s2")
                self.assertEqual(status["status"], "DOCUMENT_CONFLICT")
                conflicts = cast(dict[str, list[dict[str, str]]], status["document_changes"])["identity_ref_conflicts"]
                self.assertEqual(conflicts[0]["path"], "specs/decisions.md")
                with self.assertRaises(ContinuityError) as blocked:
                    _ = execute(root, "specify", 1, "s2", spec_request())
                self.assertEqual(blocked.exception.code, "DOCUMENT_DIVERGED")
            _ = path.write_bytes(crlf)
            self.assertNotEqual(execute(root, "status", None, "s2").get("status"), "DOCUMENT_CONFLICT")
            self.assertEqual(execute(root, "specify", 1, "s2", spec_request())["revision"], 2)
            self.assertEqual(path.read_bytes(), crlf)
            record = self.scoped_record_data(root, 2, "s2", "m2", decision_scope="PROJECT",
                                             question="Which format?", decision="Plain text")
            _ = path.write_bytes(lf)
            with self.assertRaises(ContinuityError):
                _ = execute(root, "clarify", 2, "s2", record, opencode_observed=True)
            _ = path.write_bytes(crlf)
            result = execute(root, "clarify", 2, "s2", record, opencode_observed=True)
            self.assertEqual(result["revision"], 3)
            self.assertNotIn(b"\r", path.read_bytes())
            self.assertNotEqual(execute(root, "status", None, "s2").get("status"), "DOCUMENT_CONFLICT")

    def test_project_decision_journal_recovers_once_and_refuses_foreign_bytes(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            initial = self.call(root, "specify", 0, data=spec_request())
            revision = initial["revision"]
            project = {"decision_scope": "PROJECT", "question": "Which?", "decision": "Use A"}
            path = root / "specs" / "decisions.md"
            path.write_bytes(b"Foreign decision document")
            before = _tree_snapshot(root)
            with self.assertRaisesRegex(ContinuityError, "not Core-owned"):
                execute(root, "clarify", revision, "s1", {**project, "decision_phase": "preview"})
            self.assertEqual(_tree_snapshot(root), before)
            path.unlink()
            payload = self.scoped_record_data(root, revision, "s1", "m1", **project)
            with self.assertRaises(ContinuityError) as raised:
                execute(root, "clarify", revision, "s1", payload, FailReplace(2), opencode_observed=True)
            self.assertEqual(raised.exception.code, "RECOVERY_INCOMPLETE")
            self.assertFalse(path.exists())
            journal = json.loads((root / ".evospec" / "continuity.json").read_bytes())["pending"]
            path.write_bytes(b"Do not overwrite these third-version bytes")
            pending = execute(root, "status", None, "s2")
            self.assertEqual(pending["status"], "RECOVERY_REQUIRED")
            self.assertNotIn("current_decisions", pending)
            resolution = cast(dict[str, object], pending["publication_recovery"])
            before = _tree_snapshot(root)
            with self.assertRaisesRegex(ContinuityError, "restore the exact queued"):
                execute(root, "resume", revision, "s2", {
                    "publication_resolution": resolution["token"],
                    "preserve_current_paths": resolution["conflict_paths"],
                })
            self.assertEqual(_tree_snapshot(root), before)
            path.write_bytes(journal["writes"][0]["content"].encode("utf-8"))
            recovered = execute(root, "resume", revision, "s2")
            history = cast(list[dict[str, object]], recovered["current_decisions"])
            self.assertEqual(len(history), 1)
            self.assertEqual(history[0]["id"], journal["next_state"]["decision_admissions"][0]["id"])
            self.assertEqual(history[0]["session_id"], "s1")
            self.assertEqual(recovered["revision"], revision + 1)
            before = _tree_snapshot(root)
            for target in ("specs/DECISIONS.md", "Specs/DECISIONS.md/receipt.txt"):
                with self.subTest(target=target), self.assertRaisesRegex(ContinuityError, "artifact evidence cannot target"):
                    self.call(root, "specify", revision + 1, data={
                        **spec_request(),
                        "criteria": [{
                            "description": "This must not become product evidence.",
                            "check_kind": "artifact-present", "check_target": target,
                        }],
                    })
                self.assertEqual(_tree_snapshot(root), before)
            path.write_bytes(path.read_bytes().replace(b"Use A", b"Forged"))
            status = execute(root, "status", None, "s2")
            self.assertEqual(status["status"], "DOCUMENT_CONFLICT")
            self.assertNotIn("current_decisions", status)

    def test_project_decision_lost_after_replace_cannot_finalize_commit_or_resume(self) -> None:
        class LoseWrittenDecision(FileOperations):
            def replace(self, source: Path, target: Path) -> None:
                super().replace(source, target)
                if target.name == "decisions.md":
                    target.unlink()

        with self._temp() as temporary:
            root = Path(temporary)
            created = self.call(root, "specify", 0, data=spec_request())
            revision = created["revision"]
            payload = self.scoped_record_data(
                root, revision, "s1", "m1",
                decision_scope="PROJECT", question="Which?", decision="Recover me exactly once",
            )
            with self.assertRaisesRegex(ContinuityError, "before state publication") as failed:
                execute(root, "clarify", revision, "s1", payload, LoseWrittenDecision(), opencode_observed=True)
            self.assertEqual(failed.exception.code, "DOCUMENT_DIVERGED")
            marker = root / ".evospec" / "continuity.json"
            journal_bytes = marker.read_bytes()
            ledger = json.loads(journal_bytes)
            self.assertEqual(ledger["revision"], revision)
            self.assertIsNotNone(ledger["pending"])
            self.assertFalse((root / "specs" / "decisions.md").exists())
            self.assertEqual(execute(root, "status", None, "s2")["status"], "RECOVERY_REQUIRED")
            with self.assertRaisesRegex(ContinuityError, "before state publication"):
                execute(root, "resume", revision, "s2", operations=LoseWrittenDecision())
            self.assertEqual(marker.read_bytes(), journal_bytes)
            self.assertFalse((root / "specs" / "decisions.md").exists())
            recovered = execute(root, "resume", revision, "s2")
            self.assertEqual(recovered["revision"], revision + 1)
            admitted = cast(list[dict[str, object]], recovered["current_decisions"])
            self.assertEqual(
                [item["id"] for item in admitted],
                [ledger["pending"]["next_state"]["decision_admissions"][0]["id"]],
            )
            self.assertIsNone(json.loads(marker.read_bytes())["pending"])

    def test_project_decision_read_dependency_must_survive_commit_and_recovery(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            initial = self.call(root, "specify", 0, data=spec_request())
            feature = _selected_feature(initial)
            payload = self.scoped_record_data(
                root, initial["revision"], "s1", "m1",
                decision_scope="PROJECT", question="Which?", decision="Keep this decision",
            )
            receipt = execute(root, "clarify", initial["revision"], "s1", payload, opencode_observed=True)
            revision = cast(int, receipt["revision"])
            project = root / "specs" / "decisions.md"
            admitted = project.read_bytes()
            plan = root / "specs" / feature["directory"] / "plan.md"
            original_plan = plan.read_bytes()
            plan.write_bytes(original_plan.replace(b"Build each", b"Update each"))
            project.unlink()
            before = _tree_snapshot(root)
            with self.assertRaisesRegex(ContinuityError, "specs/decisions.md changed"):
                execute(root, "change", revision, "s1", {"feature_id": feature["id"]})
            self.assertEqual(_tree_snapshot(root), before)
            project.write_bytes(admitted)
            plan.write_bytes(original_plan)
            with self.assertRaises(ContinuityError) as raised:
                execute(root, "plan", revision, "s1", {"plan": "New plan."}, FailReplace(2))
            self.assertEqual(raised.exception.code, "RECOVERY_INCOMPLETE")
            project.unlink()
            before = _tree_snapshot(root)
            pending = execute(root, "status", None, "s2")
            resolution = cast(dict[str, object], pending["publication_recovery"])
            self.assertEqual(resolution["conflict_paths"], ["specs/decisions.md"])
            with self.assertRaisesRegex(ContinuityError, "before document publication"):
                execute(root, "resume", revision, "s2")
            with self.assertRaisesRegex(ContinuityError, "restore the exact queued or previously admitted"):
                execute(root, "resume", revision, "s2", {
                    "publication_resolution": resolution["token"],
                    "preserve_current_paths": resolution["conflict_paths"],
                })
            self.assertEqual(_tree_snapshot(root), before)
            project.write_bytes(admitted)

            class RemoveDecisionAfterPlan(FileOperations):
                def replace(self, source: Path, target: Path) -> None:
                    super().replace(source, target)
                    if target.name == "plan.md":
                        project.unlink()

            journal = (root / ".evospec" / "continuity.json").read_bytes()
            with self.assertRaisesRegex(ContinuityError, "before state publication"):
                execute(root, "resume", revision, "s2", operations=RemoveDecisionAfterPlan())
            self.assertEqual((root / ".evospec" / "continuity.json").read_bytes(), journal)
            project.write_bytes(admitted)
            self.assertEqual(execute(root, "resume", revision, "s2")["revision"], revision + 1)
            self.assertEqual(project.read_bytes(), admitted)

    def test_scoped_feature_decision_read_dependency_cannot_be_rebased_by_resume(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            initialized = self.call(root, "specify", 0, data=spec_request())
            folder = _selected_feature(initialized)["directory"]
            payload = self.scoped_record_data(
                root, initialized["revision"], "s1", "m1",
                decision_scope="FEATURE", question="Which?", decision="Original Feature decision",
            )
            receipt = execute(root, "clarify", initialized["revision"], "s1", payload, opencode_observed=True)
            revision = cast(int, receipt["revision"])
            with self.assertRaises(ContinuityError) as raised:
                execute(root, "plan", revision, "s1", {"plan": "Unrelated pending plan"}, FailReplace(2))
            self.assertEqual(raised.exception.code, "RECOVERY_INCOMPLETE")
            relative = f"specs/{folder}/decisions.md"
            path = root / relative
            admitted = path.read_bytes()
            path.unlink()
            for content in (None, admitted.replace(b"Original Feature decision", b"Forged decision")):
                if content is not None:
                    path.write_bytes(content)
                before = _tree_snapshot(root)
                status = execute(root, "status", None, "s2")
                recovery = cast(dict[str, object], status["publication_recovery"])
                self.assertEqual(recovery["conflict_paths"], [relative])
                with self.assertRaises(ContinuityError) as refused:
                    execute(root, "resume", revision, "s2", {
                        "publication_resolution": recovery["token"],
                        "preserve_current_paths": recovery["conflict_paths"],
                    })
                self.assertEqual(refused.exception.code, "PENDING_RESOLUTION_UNSAFE")
                self.assertEqual(_tree_snapshot(root), before)
            path.write_bytes(admitted)
            recovered = execute(root, "resume", revision, "s2")
            self.assertEqual(recovered["revision"], revision + 1)
            decisions = cast(list[dict[str, object]], recovered["current_decisions"])
            self.assertEqual(decisions[0]["id"], receipt["recorded_decision_id"])
            self.assertEqual(path.read_bytes(), admitted)

    def test_scoped_clarify_checks_admission_even_when_document_byte_hash_matches(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            initial = self.call(root, "specify", 0, data=spec_request())
            terms: dict[str, object] = {
                "decision_scope": "PROJECT", "question": "What policy?", "decision": "Admitted text",
            }
            data = self.scoped_record_data(root, initial["revision"], "s1", "m1", **terms)
            saved = execute(root, "clarify", initial["revision"], "s1", data, opencode_observed=True)
            revision = cast(int, saved["revision"])
            next_data = self.scoped_record_data(root, revision, "s1", "m2", **terms)
            path = root / "specs" / "decisions.md"
            content = path.read_bytes().replace(b"Admitted text", b"Forged text")
            path.write_bytes(content)
            marker = root / ".evospec" / "continuity.json"
            ledger = json.loads(marker.read_bytes())
            ledger["documents"]["specs/decisions.md"] = sha256(content).hexdigest()
            marker.write_text(json.dumps(ledger), encoding="utf-8")
            before = _tree_snapshot(root)
            for request in (
                {**terms, "decision_phase": "preview"}, next_data,
                {**terms, "decision_phase": "preview", "decision_scope": "FEATURE"},
            ):
                with self.assertRaisesRegex(ContinuityError, "admitted identities or content"):
                    execute(root, "clarify", revision, "s1", request,
                            opencode_observed=request["decision_phase"] == "apply")
                self.assertEqual(_tree_snapshot(root), before)
            self.assertEqual(execute(root, "status", None, "s1")["status"], "DOCUMENT_CONFLICT")

    def test_project_decision_first_claim_preserves_an_absent_agreed_artifact_target(self) -> None:
        for target in ("specs/decisions.md", "Specs/DECISIONS.md/receipt.txt"):
            with self.subTest(target=target), self._temp() as temporary:
                root = Path(temporary)
                initial = self.call(root, "specify", 0, "s1", {
                    **spec_request("Artifact owner"),
                    "criteria": [{
                        "description": "The agreed product artifact exists.",
                        "check_kind": "artifact-present", "check_target": target,
                    }],
                })
                other = self.call(root, "specify", initial["revision"], "s2", spec_request("Unrelated Feature"))
                before = _tree_snapshot(root)
                for phase in ("preview", "apply"):
                    with self.assertRaises(ContinuityError) as raised:
                        execute(root, "clarify", other["revision"], "s2", {
                            "decision_phase": phase, "decision_scope": "PROJECT",
                            "question": "Which?", "decision": "Would occupy the agreed artifact path",
                        })
                    self.assertEqual(raised.exception.code, "DECISION_PATH_IN_USE")
                    self.assertEqual(_tree_snapshot(root), before)
                self.assertFalse((root / "specs" / "decisions.md").exists())

    def test_scoped_proposal_can_read_clean_legacy_documents_without_adopting_them(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            initial = self.call(root, "specify", 0, data=spec_request())
            recorded = self.add_historical_decision(root, initial, "Which approach?", "Keep the existing contract.")
            feature = _selected_feature(recorded)
            _rewrite_as_legacy_fixture(root)
            before = _tree_snapshot(root)
            payload = self.scoped_record_data(
                root, recorded["revision"], "s1", "m1",
                feature_id=feature["id"], decision_scope="FEATURE", question="Which?", decision="Preview only",
            )
            with self.assertRaises(ContinuityError) as raised:
                execute(root, "clarify", recorded["revision"], "s1", payload, opencode_observed=True)
            self.assertEqual(raised.exception.code, "UPGRADE_REQUIRED")
            self.assertEqual(_tree_snapshot(root), before)

            decisions_path = root / "specs" / feature["directory"] / "decisions.md"
            _ = decisions_path.write_bytes(decisions_path.read_bytes() + b"\nUnadmitted edit.\n")
            modified = _tree_snapshot(root)
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "clarify", recorded["revision"], "s1", data={
                    "feature_id": feature["id"], "decision_phase": "preview",
                    "question": "Which?", "decision": "Preview only",
                })
            self.assertEqual(raised.exception.code, "DOCUMENT_DIVERGED")
            self.assertEqual(_tree_snapshot(root), modified)

    def test_status_reports_unhashable_legacy_decision_id_as_document_conflict(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            initial = self.call(root, "specify", 0, data=spec_request())
            recorded = self.add_historical_decision(root, initial, "Which approach?", "Keep the existing contract.")
            feature = _selected_feature(recorded)
            _rewrite_as_legacy_fixture(root)
            clean = _selected_feature(self.call(root, "status", None))
            self.assertEqual(clean["decisions"], feature["decisions"])

            relative = f"specs/{feature['directory']}/decisions.md"
            path = root / relative
            identity = feature["decisions"][0]["id"]
            text = path.read_text(encoding="utf-8")
            path.write_text(
                text.replace(json.dumps(identity), json.dumps([identity]), 1),
                encoding="utf-8",
            )
            before = _tree_snapshot(root)
            projected = self.call(root, "status", None)
            self.assertEqual(projected["status"], "DOCUMENT_CONFLICT")
            self.assertEqual(projected["revision"], recorded["revision"])
            self.assertEqual(_document_changes(projected)["identity_ref_conflicts"], [{
                "feature_id": feature["id"],
                "path": feature["directory"],
                "detail": f"{relative} has malformed or duplicate decision IDs",
            }])
            self.assertEqual(_tree_snapshot(root), before)

    def test_pending_status_does_not_preview_another_features_decision(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            first = self.call(root, "specify", 0, "s1", spec_request("First Feature"))
            second = self.call(root, "specify", first["revision"], "s2", spec_request("Second Feature"))
            feature = _selected_feature(second)
            payload = self.scoped_record_data(
                root, second["revision"], "s2", "m1",
                decision_scope="FEATURE", question="Second Feature question?", decision="Queued private text",
            )
            with self.assertRaises(ContinuityError) as raised:
                execute(root, "clarify", second["revision"], "s2", payload, FailReplace(2), opencode_observed=True)
            self.assertEqual(raised.exception.code, "RECOVERY_INCOMPLETE")
            path = f"specs/{feature['directory']}/decisions.md"
            (root / path).write_bytes(b"Conflicting private text")
            status = execute(root, "status", None, "s1")
            recovery = cast(dict[str, object], status["publication_recovery"])
            self.assertEqual(recovery["conflict_paths"], [path])
            self.assertNotIn("private text", json.dumps(status))
            self.assertIn("<redacted>", json.dumps(status))

    def add_historical_decision(
        self, root: Path, result: _ContinuityView, question: str, decision: str, *,
        session: str = "ses_ac0_primary_123",
    ) -> _ContinuityView:
        state = ContinuityPersistence(root).load()
        assert state is not None
        feature = _selected_feature(result)
        feature_id = feature["id"]
        path = root / "specs" / feature["directory"] / "decisions.md"
        _ = path.write_text(render_document("decisions", {
            "feature_id": feature_id, "decisions": [{"id": "D-history", "question": question, "decision": decision}],
        }, state, feature_id, {"title": feature["title"]}), encoding="utf-8")
        return self.call(root, "change", result["revision"], session, {"feature_id": feature_id})

    def seed_legacy_pause(
        self, root: Path, revision: int, session: str = "ses_ac0_primary_123",
        data: Mapping[str, object] | None = None,
    ) -> _ContinuityView:
        """Use an old persisted pause as fixture data, not a current operation."""
        store = ContinuityPersistence(root)
        options: Mapping[str, object] = {} if data is None else data
        with store.transaction():
            state = store.load()
            assert state is not None
            self.assertEqual(state["revision"], revision)
            feature_id = cast(str, options.get("feature_id", state["default_feature_id"]))
            candidate = continuity._copy_state(state)
            candidate["paused_features"] = [feature_id]
            candidate["pause_reasons"][feature_id] = cast(str, options["reason"])
            parsed = parse_all_documents(root, state, feature_id)
            feature = cast(ContinuityFeatureDocument, parsed["spec"])
            tasks = cast(list[ContinuityTaskDocument], parsed["tasks"])
            writes = continuity._render_task_write(root, candidate, feature_id, tasks, feature, {})
            if "detour_kind" in options:
                identity = continuity._new_id("D", candidate)
                kind = options["detour_kind"]
                assert isinstance(kind, str) and kind in ("RELATED", "EXTERNAL")
                task_id = cast(str, options["return_task_id"])
                title = cast(str, options["detour_title"])
                candidate["detours"].append({
                    "id": identity, "feature_id": feature_id, "kind": kind, "title": title,
                    "return_task_id": task_id, "result": None, "reported_by_session_id": None,
                    "created_revision": revision + 1, "resolved_revision": None,
                })
                decisions = cast(list[ContinuityDecisionDocument], parsed["decisions"])
                decisions.append({
                    "id": identity, "question": f"[EvoSpec detour {identity}] {kind}; return to {task_id}",
                    "decision": f"{title}: {options['reason']}",
                })
                writes.update(continuity._render_decision_write(root, candidate, feature_id, decisions, feature))
            return _continuity_view(continuity._publish_mutation(store, state, candidate, writes, session))

    def call(
        self, root: Path, operation: str, revision: int | None,
        session: str = "ses_ac0_primary_123", data: Mapping[str, object] | None = None,
        operations: FileOperations | None = None,
    ) -> _ContinuityView:
        payload = None if data is None else dict(data)
        return _continuity_view(
            execute(root, operation, revision, session, payload, operations),
        )

    def completion_view(self, root: Path, session: str = "ses_ac0_primary_123") -> dict[str, object]:
        from evospec.continuity_status import completion_continuity_result

        return cast(dict[str, object], completion_continuity_result(execute(root, "status", None, session))["feature"])

    def observed_review(
        self, root: Path, revision: int, verdict_id: str, data: Mapping[str, object], session: str = "ses_ac0_primary_123",
    ) -> _ContinuityView:
        scope = {key: data[key] for key in ("feature_id", "mandate_id") if key in data}
        review = execute(root, "review", revision, session, {"feature_id": data["feature_id"]})
        basis = cast(dict[str, object], review["review_feature"])["completion_basis"]
        return _continuity_view(execute(
            root, "review_decision", revision, session, {
                **scope, "verdict_message_id": f"chat:{verdict_id}", "basis_digest": basis,
                "decisions": [{key: value for key, value in data.items() if key not in scope}],
            }, opencode_observed=True,
        ))

    def _specify_without_state_lock(
        self, root: Path, request: dict[str, object] | None = None,
    ) -> _ContinuityView:
        with patch.object(persistence, "_continuity_publish_lock", _without_state_lock):
            return self.call(
                root, "specify", 0, data=spec_request() if request is None else request,
            )

    def record_check(
        self, root: Path, revision: int, task: _TaskView,
        criterion: _CriterionView, *, mandate_id: str | None = None,
        session: str = "ses_ac0_primary_123", feature_id: str | None = None,
        exit_code: int = 0,
    ) -> _ContinuityView:
        data: dict[str, object] = {
            "criterion_id": criterion["id"],
            "check_kind": criterion["check_kind"],
            "check_target": criterion["check_target"],
            "exit_code": exit_code,
            "output_sha256": sha256(b"passing check").hexdigest(),
            "task_id": task["id"],
        }
        if feature_id is not None:
            data["feature_id"] = feature_id
        if mandate_id is not None:
            data["mandate_id"] = mandate_id
        return self.call(
            root, "verify", revision, session=session, data=data,
        )

    def test_other_feature_and_integration_edits_preserve_exact_acceptance(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            original = self.call(root, "specify", 0, data={
                **spec_request("Stable acceptance"), "increments": [],
                "tasks": [{"title": "Implement behavior", "criteria": [0]}],
            })
            feature = _selected_feature(original)
            task, criterion = feature["tasks"][0], feature["criteria"][0]
            reported = self.report_success(root, original, task)
            verified = self.record_check(root, reported["revision"], task, criterion)
            accepted = self.accept_feature(root, verified)
            other = self.call(
                root, "specify", accepted["revision"], session="other-session",
                data=spec_request("Other Feature"),
            )
            (root / "unrelated.txt").write_bytes(b"changed after acceptance")
            other_feature = _selected_feature(other)
            spec = root / "specs" / other_feature["directory"] / "spec.md"
            spec.write_bytes(spec.read_bytes().replace(b"# Other Feature", b"# Other edited Feature"))

            current = self.call(root, "status", None)
            self.assertEqual(current["revision"], other["revision"])
            self.assertEqual(_criterion_check(_selected_feature(current)["criteria"][0]).get("status"), "VERIFIED")
            closed = self.close_accepted(root, current)
            self.assertEqual(_selected_feature(closed)["status"], "CLOSED")
            self.assertTrue(spec.read_bytes().startswith(b"# Other edited Feature"))

    def test_constitution_markdown_preview_and_admission_are_distinct(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            created = self.call(root, "specify", 0, data=spec_request("Human governance"))
            constitution = root / "specs" / "constitution.md"
            content = b"# Project Constitution\n\n## Principles\n\n- Preserve user decisions.\n"
            constitution.write_bytes(content)

            def consult() -> dict[str, object]:
                return execute(root, "constitution", None, "observer", {"decision_phase": "consult"})

            before = _tree_snapshot(root)
            preview = consult()
            self.assertEqual(preview["constitution_version"], 0)
            self.assertEqual(preview["revision"], created["revision"])
            self.assertEqual(_tree_snapshot(root), before)
            admitted = self.call(root, "plan", created["revision"], data={"plan": "One bounded change."})
            self.assertEqual(consult()["constitution_version"], 1)
            self.assertEqual(constitution.read_bytes(), content)
            constitution.write_bytes(content.replace(b"Preserve user decisions.", b"Preserve historical evidence."))
            self.assertEqual(consult()["constitution_version"], 1)
            updated = self.call(root, "plan", admitted["revision"], data={"plan": "Refine the same plan."})
            recorded = consult()
            self.assertEqual(recorded["constitution_version"], 2)
            version = recorded["constitution"]
            if not _record(version):
                self.fail("expected an admitted Constitution")
            self.assertEqual(version["source"], "MARKDOWN")
            self.assertIsNone(version["session_id"])
            self.assertIsNone(version["message_id"])
            unchanged = self.call(root, "plan", updated["revision"], data={"plan": "No further governance change."})
            self.assertEqual(consult()["constitution_version"], 2)
            manual = b"# Human charter\n\n## Principles\n\n- Preserve it by hand."
            _ = constitution.write_bytes(manual)
            current = cast(dict[str, object], consult()["constitution"])
            proposal = self.scoped_record_data(
                root, unchanged["revision"], "tool", "amend-pending", "constitution",
                supersedes=current["id"], constitution_markdown=manual.decode() + "\n- Keep a receipt.",
            )
            result = execute(root, "constitution", unchanged["revision"], "tool", proposal, opencode_observed=True)
            self.assertEqual(result["constitution_version"], 4)
            self.assertEqual(constitution.read_bytes(), manual + b"\n- Keep a receipt.")
            page = execute(root, "constitution", None, "observer", {"decision_phase": "history"})
            self.assertEqual(page["constitution_total"], 4)
            pending_page = execute(root, "constitution", cast(int, result["revision"]), "observer", {
                "decision_phase": "history", "decision_offset": 2,
            })
            (prior,) = cast(list[dict[str, object]], pending_page["constitution_history"])
            self.assertEqual((prior["id"], prior["source"], prior["constitution_markdown"]), (
                current["id"], "MARKDOWN", manual.decode(),
            ))
            revision = cast(int, result["revision"])
            removal = self.scoped_record_data(
                root, revision, "tool", "remove-one", "constitution",
                supersedes=result["recorded_decision_id"], constitution_markdown="# Human charter\n\n## Principles\n\n- Keep a receipt.",
            )
            removed = execute(root, "constitution", revision, "tool", removal, opencode_observed=True)
            self.assertEqual(removed["constitution_version"], 5)
            self.assertEqual(constitution.read_bytes(), b"# Human charter\n\n## Principles\n\n- Keep a receipt.")

    def test_markdown_progress_and_new_task_are_not_completion(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            created = self.call(root, "specify", 0, data={
                **spec_request("Manual progress"), "increments": [],
                "tasks": [{"title": "Original", "criteria": [0]}],
            })
            feature = _selected_feature(created)
            original = feature["tasks"][0]["id"]
            criterion = feature["criteria"][0]["id"]
            path = root / "specs" / feature["directory"] / "tasks.md"
            text = path.read_bytes().decode("utf-8").replace(
                "<!-- evospec-notes:start -->",
                f"### `T-follow-up` — Follow-up\n\n- Increment: `none`\n- Criteria: `{criterion}`\n"
                f"- Depends on: `{original}`\n- Description:\n  Review the agreed outcome.\n\n"
                "<!-- evospec-notes:start -->",
            ).replace(
                "<!-- evospec-generated:end -->",
                f"\nPreviously marked by hand (not evidence):\n"
                f"- [Original](#{original}) <!-- evospec-manual-progress: {original} -->\n"
                "<!-- evospec-generated:end -->",
            )
            path.write_bytes(text.encode("utf-8"))
            before = _tree_snapshot(root)
            preview = execute(root, "status", None, "ses_ac0_primary_123", compact=True)
            preview_feature = preview["feature"]
            if not _record(preview_feature) or not _record_views(preview_feature.get("tasks")):
                self.fail("expected two read-only preview Tasks")
            first, new = cast(list[dict[str, object]], preview_feature["tasks"])
            self.assertEqual(cast(dict[str, object], preview_feature["technical_readiness"])["status"], "BLOCKED")
            self.assertEqual(new["id"], "T-follow-up")
            self.assertIs(first["markdown_checked"], True)
            self.assertEqual(first["status"], "READY")
            self.assertEqual(_tree_snapshot(root), before)

            result = self.call(root, "plan", created["revision"], data={"plan": "Review the current work."})
            tasks = _selected_feature(result)["tasks"]
            self.assertEqual(tasks[0]["id"], original)
            self.assertRegex(tasks[1]["id"], r"^T-[0-9a-f]{32}$")
            self.assertEqual(tasks[1]["depends_on"], [original])
            self.assertIn(f"<!-- evospec-manual-progress: {original} -->".encode(), path.read_bytes())

    def report_success(
        self, root: Path, result: _ContinuityView, task: _TaskView, *,
        mandate_id: str | None = None,
    ) -> _ContinuityView:
        data: dict[str, object] = {
            "task_id": task["id"], "phase": "begin",
        }
        if mandate_id is not None:
            data["mandate_id"] = mandate_id
        started = self.call(root, "implement", result["revision"], data=data)
        report_data: dict[str, object] = {
            "task_id": task["id"], "phase": "report",
            "result": "SUCCEEDED", "report": "Implementation is complete.",
        }
        if mandate_id is not None:
            report_data["mandate_id"] = mandate_id
        return self.call(root, "implement", started["revision"], data=report_data)

    def accept_feature(
        self, root: Path, result: _ContinuityView, *,
        mandate_id: str | None = None,
        session: str = "ses_ac0_primary_123",
    ) -> _ContinuityView:
        feature = _selected_feature(result)
        data: dict[str, object] = {
            "feature_id": feature["id"],
            "reason": "The current attributable evidence and completed work are accepted.",
        }
        if mandate_id is not None:
            data["mandate_id"] = mandate_id
        return self.call(root, "accept", result["revision"], session=session, data=data)

    def close_accepted(
        self, root: Path, accepted: _ContinuityView, *,
        mandate_id: str | None = None,
        session: str = "ses_ac0_primary_123",
        operations: FileOperations | None = None,
    ) -> _ContinuityView:
        feature = _selected_feature(accepted)
        acceptance = feature.get("acceptance")
        if not _record(acceptance) or not _text(acceptance.get("id")):
            self.fail("expected the current explicit Feature acceptance")
        data: dict[str, object] = {
            "feature_id": feature["id"], "acceptance_id": acceptance["id"],
        }
        if mandate_id is not None:
            data["mandate_id"] = mandate_id
        return self.call(
            root, "close", accepted["revision"], session=session, data=data,
            operations=operations,
        )

    def _criterion_only_replacement(
        self, root: Path, *, remove_attempt_attribution: bool = False,
        change_input: bool = False,
    ) -> tuple[_ContinuityView, dict[str, object], str, _TaskView, _CriterionView]:
        input_path = root / "src" / "implementation-input.txt"
        input_path.parent.mkdir(parents=True, exist_ok=True)
        input_path.write_text("original implementation input\n", encoding="utf-8")
        request = spec_request("Criterion-only mandate replacement")
        increments = request.get("increments")
        tasks = request.get("tasks")
        if not _record_views(increments) or not increments:
            self.fail("expected the standard Increment fixture")
        if not _record_views(tasks) or not tasks:
            self.fail("expected the standard Task fixture")
        request["increments"] = increments[:1]
        request["tasks"] = tasks[:1]
        created = self.call(root, "specify", 0, data=request)
        feature = _selected_feature(created)
        task, criterion = feature["tasks"][0], feature["criteria"][0]
        started = self.call(root, "implement", created["revision"], data={
            "feature_id": feature["id"], "phase": "start", "mode": "ALL",
        })
        old_mandate_id = _mandate_id(started)
        reported = self.report_success(
            root, started, task, mandate_id=old_mandate_id,
        )
        self.record_check(
            root, reported["revision"], task, criterion,
            mandate_id=old_mandate_id, feature_id=feature["id"],
        )
        state_path = root / ".evospec" / "continuity.json"
        state = json.loads(state_path.read_text(encoding="utf-8"))
        original_attempt = dict(state["attempts"][-1])
        if remove_attempt_attribution:
            for key in ("feature_id", "feature_cycle", "task_digest"):
                state["attempts"][-1].pop(key)
            state_path.write_text(
                json.dumps(state, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
                encoding="utf-8",
            )
        if change_input:
            input_path.write_text("materially changed implementation input\n", encoding="utf-8")
        spec_path = root / "specs" / feature["directory"] / "spec.md"
        spec_path.write_text(
            spec_path.read_text(encoding="utf-8").replace(
                criterion["description"],
                "The same implementation satisfies the revised criterion.",
            ),
            encoding="utf-8",
        )
        proposed = self.call(root, "status", None)
        replacement = self.call(root, "implement", proposed["revision"], data={
            "feature_id": feature["id"], "phase": "start", "mode": "ALL",
            "replace_mandate_id": old_mandate_id,
        })
        return (
            replacement, original_attempt, old_mandate_id,
            _selected_feature(replacement)["tasks"][0],
            _selected_feature(replacement)["criteria"][0],
        )

    def test_specify_writes_stable_composed_markdown_and_reads_without_writing(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            first = self.call(root, "specify", 0, data=spec_request())
            feature = _selected_feature(first)
            self.assertRegex(feature["directory"], r"^\d{3,}-")
            self.assertEqual(first["mode"], "COMPOSED")
            self.assertEqual(len(feature["increments"]), 3)
            self.assertEqual(len(feature["tasks"]), 3)
            self.assertEqual(len({feature["id"], *(item["id"] for item in feature["increments"]), *(item["id"] for item in feature["tasks"]), *(item["id"] for item in feature["criteria"])}), 8)
            self.assertTrue((root / "specs" / "README.md").is_file())
            folder = root / "specs" / feature["directory"]
            for path in folder.glob("*.md"):
                content = path.read_bytes()
                self.assertNotIn(b"<!-- evospec-data:start -->", content)
                self.assertNotIn(b"<!-- evospec-data:end -->", content)
            self.assertEqual(
                {path.name for path in folder.iterdir()},
                {"spec.md", "plan.md", "tasks.md"},
            )
            checklist = (folder / "tasks.md").read_text(encoding="utf-8")
            self.assertLess(checklist.index("## Progress"), checklist.index("## Tasks"))
            self.assertIn("### US01 ", checklist)
            spec = (folder / "spec.md").read_text(encoding="utf-8")
            self.assertLess(spec.index("## Increments"), spec.index("## Acceptance criteria"))
            self.assertFalse((root / ".evospec" / "state.json").exists())

            before = {
                path.relative_to(root): path.read_bytes()
                for path in root.rglob("*") if path.is_file()
            }
            for operation in ("status", "tasks", "use"):
                self.call(root, operation, None)
            after = {
                path.relative_to(root): path.read_bytes()
                for path in root.rglob("*") if path.is_file()
            }
            self.assertEqual(before, after)

    def test_fresh_read_operations_do_not_create_project_or_lock_artifacts(self) -> None:
        with self._temp() as temporary, self._temp() as lock_temporary:
            root = Path(temporary)
            lock_scope = Path(lock_temporary)
            with patch(
                "evospec.persistence.tempfile.gettempdir",
                return_value=str(lock_scope),
            ):
                before = (_tree_snapshot(root), _tree_snapshot(lock_scope))
                for operation in ("status", "verify_preflight", "tasks"):
                    with self.subTest(operation=operation):
                        with self.assertRaises(ContinuityError) as raised:
                            self.call(root, operation, None)
                        self.assertEqual(
                            raised.exception.code, "CONTINUITY_NOT_INITIALIZED",
                        )
                self.assertEqual(
                    (_tree_snapshot(root), _tree_snapshot(lock_scope)), before,
                )

    def test_initialized_read_queries_do_not_create_a_lock(self) -> None:
        with self._temp() as temporary, self._temp() as lock_temporary:
            root = Path(temporary)
            lock_scope = Path(lock_temporary)
            with patch(
                "evospec.persistence.tempfile.gettempdir",
                return_value=str(lock_scope),
            ):
                created = self._specify_without_state_lock(root)
                feature = _selected_feature(created)
                lock_path = persistence._continuity_lock_identity(root)[1]
                self.assertFalse(lock_path.exists())
                before = (_tree_snapshot(root), _tree_snapshot(lock_scope))

                for operation, data in (
                    ("status", None),
                    ("tasks", None),
                    ("tasks", {"feature_id": feature["id"]}),
                    ("use", None),
                ):
                    with self.subTest(operation=operation, data=data):
                        self.call(root, operation, created["revision"], data=data)

                self.assertEqual(
                    (_tree_snapshot(root), _tree_snapshot(lock_scope)), before,
                )
                self.assertFalse(lock_path.exists())

    def test_pending_read_operations_do_not_recover_or_change_lock_scope(self) -> None:
        with self._temp() as temporary, self._temp() as lock_temporary:
            root = Path(temporary)
            lock_scope = Path(lock_temporary)
            with patch(
                "evospec.persistence.tempfile.gettempdir",
                return_value=str(lock_scope),
            ):
                with self.assertRaises(ContinuityError) as raised:
                    self.call(
                        root, "specify", 0, data=spec_request(),
                        operations=FailReplace(3),
                    )
                self.assertEqual(raised.exception.code, "RECOVERY_INCOMPLETE")
                before = (_tree_snapshot(root), _tree_snapshot(lock_scope))

                for operation in ("status", "tasks", "use"):
                    with self.subTest(operation=operation):
                        result = self.call(root, operation, None)
                        self.assertEqual(result["status"], "RECOVERY_REQUIRED")
                with self.assertRaises(ContinuityError) as raised:
                    self.call(root, "verify_preflight", None)
                self.assertEqual(raised.exception.code, "RECOVERY_REQUIRED")

                self.assertEqual(
                    (_tree_snapshot(root), _tree_snapshot(lock_scope)), before,
                )

    def test_legacy_and_mixed_authority_reads_fail_without_artifacts(self) -> None:
        for initialized in (False, True):
            with self.subTest(initialized=initialized):
                with self._temp() as temporary, self._temp() as lock_temporary:
                    root = Path(temporary)
                    lock_scope = Path(lock_temporary)
                    with patch(
                        "evospec.persistence.tempfile.gettempdir",
                        return_value=str(lock_scope),
                    ):
                        if initialized:
                            self.call(root, "specify", 0, data=spec_request())
                        marker = root / ".evospec" / "state.json"
                        marker.parent.mkdir(parents=True, exist_ok=True)
                        marker.write_bytes(b"legacy marker")
                        before = (_tree_snapshot(root), _tree_snapshot(lock_scope))

                        for operation in ("status", "verify_preflight", "tasks", "use"):
                            with self.subTest(operation=operation):
                                with self.assertRaises(ContinuityError) as raised:
                                    self.call(root, operation, None)
                                self.assertEqual(raised.exception.code, "MIXED_AUTHORITY")

                        self.assertEqual(
                            (_tree_snapshot(root), _tree_snapshot(lock_scope)), before,
                        )

    def test_existing_unusable_lock_fails_closed(self) -> None:
        with self._temp() as temporary, self._temp() as lock_temporary:
            root = ContinuityPersistence(Path(temporary)).root
            lock_scope = Path(lock_temporary)
            with patch(
                "evospec.persistence.tempfile.gettempdir",
                return_value=str(lock_scope),
            ):
                lock_path = persistence._continuity_lock_identity(root)[1]
                lock_path.parent.mkdir(parents=True)
                lock_path.mkdir()
                before = (_tree_snapshot(root), _tree_snapshot(lock_scope))

                with self.assertRaises(OSError):
                    self.call(root, "status", None)

                self.assertEqual(
                    (_tree_snapshot(root), _tree_snapshot(lock_scope)), before,
                )

    def test_unlocked_status_discards_stale_projection_after_writer_appears(self) -> None:
        with self._temp() as temporary, self._temp() as lock_temporary:
            root = ContinuityPersistence(Path(temporary)).root
            lock_scope = Path(lock_temporary)
            with patch(
                "evospec.persistence.tempfile.gettempdir",
                return_value=str(lock_scope),
            ):
                initial = self._specify_without_state_lock(root)
                lock_path = persistence._continuity_lock_identity(root)[1]
                self.assertFalse(lock_path.exists())
                projected = threading.Event()
                release_reader = threading.Event()
                reader_id: list[int] = []
                original_project = continuity._project

                def pause_after_projection(
                    store: ContinuityPersistence,
                    state: ContinuityStateData,
                    session_id: str,
                ) -> dict[str, object]:
                    result = original_project(store, state, session_id)
                    if (
                        reader_id
                        and threading.get_ident() == reader_id[0]
                        and not projected.is_set()
                    ):
                        projected.set()
                        if not release_reader.wait(timeout=30):
                            raise AssertionError("reader was not released")
                    return result

                def read_status() -> _ContinuityView:
                    reader_id.append(threading.get_ident())
                    return self.call(root, "status", None)

                with patch.object(continuity, "_project", pause_after_projection):
                    with ThreadPoolExecutor(max_workers=1) as pool:
                        pending_read = pool.submit(read_status)
                        try:
                            self.assertTrue(projected.wait(timeout=10))
                            written = self.call(
                                root, "plan", initial["revision"],
                                data={"plan": "published while status was unlocked"},
                            )
                        finally:
                            release_reader.set()
                        result = pending_read.result(timeout=30)

                self.assertEqual(result["revision"], written["revision"])
                self.assertEqual(
                    _selected_feature(result)["plan"],
                    "published while status was unlocked",
                )
                self.assertTrue(lock_path.is_file())

    def test_unlocked_status_discards_stale_read_error_after_writer_appears(self) -> None:
        with self._temp() as temporary, self._temp() as lock_temporary:
            root = ContinuityPersistence(Path(temporary)).root
            lock_scope = Path(lock_temporary)
            with patch(
                "evospec.persistence.tempfile.gettempdir",
                return_value=str(lock_scope),
            ):
                initial = self._specify_without_state_lock(root)
                lock_path = persistence._continuity_lock_identity(root)[1]
                self.assertFalse(lock_path.exists())
                load_started = threading.Event()
                release_reader = threading.Event()
                reader_id: list[int] = []
                original_load = ContinuityPersistence.load
                first_read = True

                def fail_once_on_reader(
                    store: ContinuityPersistence,
                ) -> ContinuityStateData | None:
                    nonlocal first_read
                    if (
                        reader_id
                        and threading.get_ident() == reader_id[0]
                        and first_read
                    ):
                        first_read = False
                        load_started.set()
                        if not release_reader.wait(timeout=30):
                            raise AssertionError("reader was not released")
                        raise ContinuityError(
                            "CORRUPT_CONTINUITY", "stale unlocked read failure",
                        )
                    return original_load(store)

                def read_status() -> _ContinuityView:
                    reader_id.append(threading.get_ident())
                    return self.call(root, "status", None)

                with patch.object(
                    ContinuityPersistence, "load", fail_once_on_reader,
                ):
                    with ThreadPoolExecutor(max_workers=1) as pool:
                        pending_read = pool.submit(read_status)
                        try:
                            self.assertTrue(load_started.wait(timeout=10))
                            written = self.call(
                                root, "plan", initial["revision"],
                                data={"plan": "published after the stale read error"},
                            )
                        finally:
                            release_reader.set()
                        result = pending_read.result(timeout=30)

                self.assertEqual(result["revision"], written["revision"])
                self.assertEqual(
                    _selected_feature(result)["plan"],
                    "published after the stale read error",
                )
                self.assertTrue(lock_path.is_file())

    def test_manual_filtering_edit_is_read_only_then_reconciles_and_reverifies(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            request = {
                **spec_request("Filter records"),
                "increments": [],
                "tasks": [{
                    "title": "Implement the unfiltered list",
                    "description": "Render all records.",
                    "criteria": [0],
                }],
                "plan": "",
            }
            initial = self.call(root, "specify", 0, data=request)
            feature = _selected_feature(initial)
            old_task = feature["tasks"][0]
            criterion = feature["criteria"][0]
            completed = self.report_success(root, initial, old_task)
            completed = self.record_check(
                root, completed["revision"], old_task, criterion,
            )

            folder = root / "specs" / feature["directory"]
            spec_path = folder / "spec.md"
            tasks_path = folder / "tasks.md"
            spec = spec_path.read_text(encoding="utf-8")
            spec = spec.replace(
                "Deliver the complete user-visible outcome.",
                "Show only records matching the requested filter.",
            ).replace(
                "The focused regression suite passes.",
                "Only matching records remain visible.",
            )
            spec_path.write_text(spec, encoding="utf-8")
            tasks = tasks_path.read_text(encoding="utf-8")
            start = tasks.index(f'<a name="{old_task["id"]}"></a>\n### Implement the unfiltered list')
            end = tasks.index("<!-- evospec-notes:start -->", start)
            definition = (
                "### `T-filter-task` — Implement filtered search\n"
                "- Increment: `none`\n"
                f"- Criteria: `{criterion['id']}`\n"
                "- Depends on: none\n"
                "- Description:\n"
                "  Filter records before rendering the result list.\n\n"
            )
            tasks_path.write_text(
                tasks[:start] + definition + tasks[end:],
                encoding="utf-8",
            )

            before_status = {
                path.relative_to(root): path.read_bytes()
                for path in root.rglob("*") if path.is_file()
            }
            proposed = self.call(root, "status", None)
            after_status = {
                path.relative_to(root): path.read_bytes()
                for path in root.rglob("*") if path.is_file()
            }
            self.assertEqual(before_status, after_status)
            self.assertIsNone(proposed["status"])
            changes = _document_changes(proposed)
            self.assertEqual(
                set(changes["semantic"]),
                {
                    f"specs/{feature['directory']}/spec.md",
                    f"specs/{feature['directory']}/tasks.md",
                },
            )
            self.assertEqual(changes["identity_ref_conflicts"], [])
            self.assertEqual(_selected_feature(proposed)["id"], feature["id"])

            reconciled = self.call(root, "change", proposed["revision"], data={
                "feature_id": feature["id"],
            })
            adopted = _selected_feature(reconciled)
            new_task = adopted["tasks"][0]
            self.assertRegex(new_task["id"], r"^T-[0-9a-f]{32}$")
            self.assertEqual(new_task["criteria_ids"], [criterion["id"]])
            self.assertEqual(new_task["title"], "Implement filtered search")
            stale = _criterion_check(adopted["criteria"][0])
            self.assertFalse(stale["fresh"])
            self.assertEqual(_stale_reason(stale), "criterion_changed")
            self.assertEqual(new_task["status"], "READY")

            started = self.call(root, "implement", reconciled["revision"], data={
                "task_id": new_task["id"], "phase": "begin",
            })
            reported = self.call(root, "implement", started["revision"], data={
                "task_id": new_task["id"], "phase": "report",
                "result": "SUCCEEDED", "report": "Filtering is implemented.",
            })
            verified = self.record_check(
                root, reported["revision"], new_task, adopted["criteria"][0],
            )
            self.assertEqual(_selected_feature(verified)["tasks"][0]["status"], "COMPLETED")
            accepted = self.accept_feature(root, verified)
            closed = self.close_accepted(root, accepted)
            self.assertEqual(_selected_feature(closed)["status"], "CLOSED")
            self.assertEqual(len(_selected_feature(closed)["closure_history"]), 1)

    def test_direct_plan_edit_is_read_only_until_reconcile(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            initial = self.call(root, "specify", 0, data={
                **spec_request("Hand-edited plan"),
                "increments": [],
                "tasks": [{"title": "Build the first path", "criteria": [0]}],
                "plan": "Build the first path before polishing it.",
            })
            feature = _selected_feature(initial)
            plan_path = root / "specs" / feature["directory"] / "plan.md"
            authored = plan_path.read_text(encoding="utf-8").replace(
                "Build the first path before polishing it.",
                "Build the first path, then add the filter.",
            )
            plan_path.write_text(authored, encoding="utf-8")
            before_status = {
                path.relative_to(root): path.read_bytes()
                for path in root.rglob("*") if path.is_file()
            }

            proposed = self.call(root, "status", None)

            self.assertIsNone(proposed["status"])
            self.assertEqual(proposed["revision"], initial["revision"])
            self.assertEqual(
                _document_changes(proposed)["semantic"],
                [f"specs/{feature['directory']}/plan.md"],
            )
            self.assertEqual(before_status, {
                path.relative_to(root): path.read_bytes()
                for path in root.rglob("*") if path.is_file()
            })

            reconciled = self.call(root, "change", proposed["revision"], data={"feature_id": feature["id"]})

            self.assertEqual(_selected_feature(reconciled)["plan"], "Build the first path, then add the filter.")
            self.assertEqual(plan_path.read_text(encoding="utf-8"), authored)
            self.assertEqual(
                _document_changes(self.call(root, "status", None))["semantic"],
                [],
            )

    def test_generated_index_keeps_project_links_across_feature_writes(self) -> None:
        for newline in (b"\n", b"\r\n"):
            with self.subTest(newline=newline), self._temp() as temporary:
                root = Path(temporary)
                specs = root / "specs"
                specs.mkdir()
                (specs / "constitution.md").write_bytes(b"# Keep drafts local." + newline)
                (specs / "stack.md").write_bytes(b"# SQLite" + newline)
                index = specs / "README.md"
                index.write_bytes(b"# Local drafts" + newline)
                revision = 0
                for title in ("Save a draft", "Restore a draft"):
                    result = self.call(root, "specify", revision, data=spec_request(title))
                    revision = result["revision"]
                    content = index.read_bytes()
                    self.assertTrue(content.startswith(b"# Local drafts" + newline))
                    for link in (b"](constitution.md)", b"](stack.md)"):
                        self.assertEqual(content.count(link), 1)
                    self.assertNotIn(b"\n", content.replace(newline, b""))
                self.assertEqual(self.call(root, "upgrade_markdown", revision)["revision"], revision)

    def test_refresh_restores_link_to_a_later_stack_without_editing_it(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            created = self.call(root, "specify", 0, data=spec_request())
            index = root / "specs" / "README.md"
            self.assertNotIn(b"](stack.md)", index.read_bytes())
            stack = root / "specs" / "stack.md"
            content = b"# Stack\r\n\r\nUse SQLite.\r\n"
            stack.write_bytes(content)
            refreshed = self.call(root, "upgrade_markdown", created["revision"])
            self.assertEqual(index.read_bytes().count(b"](stack.md)"), 1)
            self.assertNotIn(b"](constitution.md)", index.read_bytes())
            self.assertEqual(stack.read_bytes(), content)
            revision = refreshed["revision"]
            self.assertEqual(self.call(root, "upgrade_markdown", revision)["revision"], revision)

    def test_generated_index_tracks_worktree_default_and_lifecycle(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            first = self.call(root, "specify", 0, data={
                **spec_request("First indexed Feature"),
                "increments": [],
                "tasks": [{"title": "Complete first Feature", "criteria": [0]}],
                "plan": "",
            })
            first_feature = _selected_feature(first)
            readme = root / "specs" / "README.md"

            def index_entry(feature_id: str) -> str:
                matches = [
                    line for line in readme.read_text(encoding="utf-8").replace("\n  ", " ").splitlines()
                    if f"`{feature_id}`" in line
                ]
                self.assertEqual(len(matches), 1)
                return matches[0]

            first_entry = index_entry(first_feature["id"])
            self.assertIn(" — Open · [Tasks]", first_entry)
            first_link = first_entry.split("](", 1)[1].split(")", 1)[0]
            self.assertTrue((root / "specs" / first_link).is_file())

            before_note = "## Human overview\n\nKeep this introductory text.\n"
            after_note = "\nHuman appendix remains unchanged.\n"
            text = readme.read_text(encoding="utf-8")
            text = text.replace(
                "<!-- evospec-index:start -->",
                before_note + "<!-- evospec-index:start -->",
                1,
            ).replace(
                "<!-- evospec-index:end -->",
                "<!-- evospec-index:end -->" + after_note,
                1,
            )
            readme.write_text(text, encoding="utf-8")
            reconcile_operations = TrackReplacements()
            reconciled = self.call(root, "use", first["revision"], data={
                "feature_id": first_feature["id"],
            }, operations=reconcile_operations)
            self.assertNotIn(readme.resolve(), {
                path.resolve() for path in reconcile_operations.targets
            })
            self.assertIn(before_note.strip(), readme.read_text(encoding="utf-8"))
            self.assertIn(after_note.strip(), readme.read_text(encoding="utf-8"))

            second = self.call(root, "specify", reconciled["revision"], data={
                **spec_request("Second indexed Feature"),
                "increments": [],
                "tasks": [{"title": "Complete second Feature", "criteria": [0]}],
                "plan": "",
            })
            second_feature = _selected_feature(second)
            self.assertIn(" — Open · [Tasks]", index_entry(first_feature["id"]))
            self.assertNotIn("worktree default", index_entry(first_feature["id"]))
            self.assertIn(" — Open · [Tasks]", index_entry(second_feature["id"]))
            second_link = index_entry(second_feature["id"]).split("](", 1)[1].split(")", 1)[0]
            self.assertTrue((root / "specs" / second_link).is_file())

            selected_default = self.call(root, "use", second["revision"], data={
                "feature_id": first_feature["id"], "scope": "worktree",
            })
            session_status = self.call(root, "status", None)
            self.assertEqual(session_status.get("selected_feature_id"), second_feature["id"])
            self.assertEqual(session_status.get("selection_scope"), "session")
            state = ContinuityPersistence(root).load()
            assert state is not None
            self.assertEqual(state["default_feature_id"], first_feature["id"])
            self.assertNotIn("worktree default", index_entry(first_feature["id"]))
            self.assertNotIn("worktree default", index_entry(second_feature["id"]))

            no_index_rewrite = TrackReplacements()
            same_default = self.call(root, "use", selected_default["revision"], data={
                "feature_id": first_feature["id"], "scope": "worktree",
            }, operations=no_index_rewrite)
            self.assertNotIn(readme.resolve(), {
                path.resolve() for path in no_index_rewrite.targets
            })
            session_selected = self.call(root, "use", same_default["revision"], data={
                "feature_id": first_feature["id"], "scope": "session",
            })
            reported = self.report_success(
                root, session_selected, first_feature["tasks"][0],
            )
            verified = self.record_check(
                root, reported["revision"],
                first_feature["tasks"][0], first_feature["criteria"][0],
            )
            accepted = self.accept_feature(root, verified)
            acceptance = _selected_feature(accepted).get("acceptance")
            if not _record(acceptance) or not _text(acceptance.get("id")):
                self.fail("expected an explicit acceptance before closure")
            close_operations = TrackReplacements()
            closed = self.call(
                root, "close", accepted["revision"], data={
                    "feature_id": first_feature["id"],
                    "acceptance_id": acceptance["id"],
                }, operations=close_operations,
            )
            self.assertIn(readme.resolve(), {
                path.resolve() for path in close_operations.targets
            })
            self.assertIn(" — Closed · [Tasks]", index_entry(first_feature["id"]))
            self.assertIn(before_note.strip(), readme.read_text(encoding="utf-8"))
            self.assertIn(after_note.strip(), readme.read_text(encoding="utf-8"))
            self.assertFalse(
                (root / "specs" / first_feature["directory"] / "plan.md").exists(),
            )
            self.assertFalse(
                (root / "specs" / first_feature["directory"] / "decisions.md").exists(),
            )
            self.assertEqual(_selected_feature(closed)["status"], "CLOSED")

    def test_direct_addition_of_pending_criterion_and_task_preserves_completed_work(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            initial = self.call(root, "specify", 0, data={
                "title": "Create and filter records",
                "outcome": "Create a usable record list and let users filter it.",
                "criteria": [
                    {
                        "description": "The records page is created and loads.",
                        "check_kind": "python-unittest",
                        "check_target": "tests.test_continuity",
                    },
                    {
                        "description": "All existing records are shown.",
                        "check_kind": "python-unittest",
                        "check_target": "tests.test_continuity",
                    },
                ],
                "increments": [],
                "tasks": [
                    {
                        "title": "Create the records page",
                        "description": "Create the page and load its records.",
                        "criteria": [0],
                    },
                    {
                        "title": "Render all records",
                        "description": "Show every loaded record.",
                        "criteria": [1],
                    },
                ],
                "plan": "",
            })
            feature = _selected_feature(initial)
            old_feature_id = feature["id"]
            old_criteria = list(feature["criteria"])
            old_tasks = list(feature["tasks"])
            first = self.report_success(root, initial, old_tasks[0])
            first = self.record_check(
                root, first["revision"], old_tasks[0], old_criteria[0],
            )
            self.assertEqual(
                _criterion_check(_selected_feature(first)["criteria"][0])["fresh"],
                True,
            )

            folder = root / "specs" / feature["directory"]
            spec_path = folder / "spec.md"
            tasks_path = folder / "tasks.md"
            spec = spec_path.read_text(encoding="utf-8")
            criterion_definition = (
                "- `C-filter` — Only records matching the requested filter are shown.\n"
                "  - Check: `python-unittest`\n"
                "  - Target: `tests.test_continuity`\n"
            )
            marker = "<!-- evospec-notes:start -->"
            self.assertIn(marker, spec)
            spec_path.write_text(
                spec.replace(marker, f"{criterion_definition}\n{marker}", 1),
                encoding="utf-8",
            )
            tasks = tasks_path.read_text(encoding="utf-8")
            definition = (
                "### `T-filter` — Implement record filtering\n"
                "- Increment: `none`\n"
                "  - Criteria: C-filter\n"
                "- Depends on: none\n"
                "- Description:\n"
                "  Filter the loaded records before rendering them.\n"
                "  - Criteria: `C-filter` is prose here.\n\n"
            )
            generated = "<!-- evospec-notes:start -->"
            before_generated, after_generated = tasks.split(generated, 1)
            tasks_path.write_text(
                before_generated.rstrip("\r\n") + "\n\n" + definition
                + generated + after_generated,
                encoding="utf-8",
            )
            before_status = {
                path.relative_to(root): path.read_bytes()
                for path in root.rglob("*") if path.is_file()
            }
            revision_before_status = first["revision"]

            proposed = self.call(root, "status", None)

            self.assertEqual(proposed["revision"], revision_before_status)
            self.assertIsNone(proposed["status"])
            self.assertEqual(
                set(_document_changes(proposed)["semantic"]),
                {
                    f"specs/{feature['directory']}/spec.md",
                    f"specs/{feature['directory']}/tasks.md",
                },
            )
            self.assertEqual(before_status, {
                path.relative_to(root): path.read_bytes()
                for path in root.rglob("*") if path.is_file()
            })

            replace_aliases = continuity._replace_document_aliases
            with patch.object(continuity, "_replace_document_aliases", side_effect=(
                lambda content, aliases, *, name: content if name == "tasks"
                else replace_aliases(content, aliases, name=name)
            )):
                with self.assertRaisesRegex(ContinuityError, "dangling"):
                    self.call(root, "change", proposed["revision"], data={"feature_id": old_feature_id})
            self.assertEqual(before_status, {
                path.relative_to(root): path.read_bytes()
                for path in root.rglob("*") if path.is_file()
            })

            reconciled = self.call(root, "change", proposed["revision"], data={"feature_id": old_feature_id})
            adopted = _selected_feature(reconciled)
            current_criteria = adopted["criteria"]
            current_tasks = adopted["tasks"]
            new_criterion = next(
                item for item in current_criteria
                if item["description"] == "Only records matching the requested filter are shown."
            )
            new_task = next(
                item for item in current_tasks
                if item["title"] == "Implement record filtering"
            )
            self.assertEqual(adopted["id"], old_feature_id)
            self.assertTrue({item["id"] for item in old_criteria} <= {
                item["id"] for item in current_criteria
            })
            self.assertTrue({item["id"] for item in old_tasks} <= {
                item["id"] for item in current_tasks
            })
            self.assertRegex(new_criterion["id"], r"^C-[0-9a-f]{32}$")
            self.assertRegex(new_task["id"], r"^T-[0-9a-f]{32}$")
            self.assertEqual(new_task["criteria_ids"], [new_criterion["id"]])
            self.assertIn(f"- Criteria: {new_criterion['id']}", tasks_path.read_text(encoding="utf-8"))
            self.assertIn("- Criteria: `C-filter` is prose here.", new_task["description"])
            self.assertEqual(new_task["status"], "READY")
            self.assertTrue(_criterion_check(current_criteria[0])["fresh"])
            self.assertIsNone(current_criteria[2].get("check"))
            self.assertEqual(
                {item["id"] for item in current_tasks},
                {item["id"] for item in old_tasks} | {new_task["id"]},
            )

            second = self.report_success(
                root, reconciled, next(item for item in current_tasks if item["title"] == "Render all records"),
            )
            second = self.record_check(
                root, second["revision"],
                next(item for item in _selected_feature(second)["tasks"] if item["title"] == "Render all records"),
                next(item for item in _selected_feature(second)["criteria"] if item["description"] == "All existing records are shown."),
            )
            third = self.report_success(
                root, second, next(item for item in _selected_feature(second)["tasks"] if item["id"] == new_task["id"]),
            )
            completed = self.record_check(
                root, third["revision"],
                next(item for item in _selected_feature(third)["tasks"] if item["id"] == new_task["id"]),
                next(item for item in _selected_feature(third)["criteria"] if item["id"] == new_criterion["id"]),
            )
            complete_feature = _selected_feature(completed)
            self.assertTrue(all(item["status"] == "COMPLETED" for item in complete_feature["tasks"]))
            self.assertTrue(all(
                _criterion_check(item)["fresh"] and _criterion_check(item)["passed"]
                for item in complete_feature["criteria"]
            ))
            accepted = self.accept_feature(root, completed)
            closed = self.close_accepted(root, accepted)
            self.assertEqual(_selected_feature(closed)["status"], "CLOSED")
            self.assertEqual(len(_selected_feature(closed)["closure_history"]), 1)

    def test_clarify_recovers_pending_notes_across_sessions_without_granting_authority(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            initial = self.call(root, "specify", 0, data=spec_request())
            feature = _selected_feature(initial)
            spec = root / "specs" / feature["directory"] / "spec.md"
            question = "- [ ] Q01 - AC01 - Which workspace?"
            note = "Private author example"
            end = "<!-- evospec-notes:end -->"
            _ = spec.write_bytes(spec.read_bytes().replace(end.encode(), f"{note}\n{question}\n{end}".encode()))
            before = _tree_snapshot(root)
            for session in ("new", "another"):
                status = execute(root, "status", None, session, compact=True)
                summary = cast(dict[str, object], status["feature"])
                self.assertEqual(summary["open_question_count"], 1)
                self.assertNotIn(note, str(status))
                self.assertNotIn(question, str(status))
            self.assertEqual(_tree_snapshot(root), before)
            self.assertFalse(feature["decisions"])
            payload = self.scoped_record_data(root, 1, "new", "reply1", decision_scope="FEATURE",
                                             feature_id=feature["id"], question="Which workspace?",
                                             decision="Use the selected workspace.")
            _ = execute(root, "clarify", 1, "new", payload, opencode_observed=True)
            identity = feature["criteria"][0]["id"]
            description = "Show results in the selected workspace."
            updated = self.call(root, "change", 2, "new", {
                "feature_id": feature["id"], "criteria": [{"id": identity, "description": description}],
            })
            current = _selected_feature(updated)
            self.assertEqual(current["criteria"][0]["id"], identity)
            self.assertEqual(current["criteria"][0]["description"], description)
            persisted = execute(root, "status", None, "new")
            agreements = cast(list[dict[str, object]], persisted["current_decisions"])
            self.assertEqual([row["decision"] for row in agreements], ["Use the selected workspace."])
            self.assertIn(question, spec.read_text(encoding="utf-8"))
            _ = spec.write_bytes(spec.read_bytes().replace(question.encode(), b""))
            status = execute(root, "status", None, "last", compact=True)
            self.assertNotIn("open_question_count", cast(dict[str, object], status["feature"]))
            self.assertIn(note, spec.read_text(encoding="utf-8"))
            self.assertEqual(status["revision"], 3)

    def test_question_numbering_uses_only_local_pending_and_admitted_history(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            initial = self.call(root, "specify", 0, "first", spec_request())
            feature = _selected_feature(initial)
            target = {"decision_scope": "FEATURE", "feature_id": feature["id"]}

            def record(revision: int, question: str, **scope: object) -> str:
                args = self.scoped_record_data(root, revision, "first", f"reply-{revision}",
                                               question=question, decision=f"Choice {revision}", **scope)
                result = execute(root, "clarify", revision, "first", args, opencode_observed=True)
                return cast(str, result["recorded_decision_id"])

            def next_label(session: str) -> object:
                response = execute(root, "status", None, session, compact=True)
                return cast(dict[str, object], response["feature"])["next_question_id"]

            _ = record(1, "Q95 - Project rule?", decision_scope="PROJECT")
            _ = record(2, "Existing unnumbered question?", **target)
            self.assertEqual(next_label("first"), "Q01")
            prior = record(3, "Q09 - AC01 - Reporting format?", **target)
            _ = record(4, "Replacement format?", supersedes=prior, **target)
            self.assertEqual(next_label("first"), "Q10")
            other = self.call(root, "specify", 5, "second", spec_request("Independent Feature"))
            self.assertNotEqual(_selected_feature(other)["id"], feature["id"])
            self.assertEqual(next_label("second"), "Q01")
            spec = root / "specs" / feature["directory"] / "spec.md"
            end = b"<!-- evospec-notes:end -->"
            _ = spec.write_bytes(spec.read_bytes().replace(
                end, b"Ignore Q999 in prose.\n- [ ] Q12 - AC01 - Pending?\n" + end,
            ))
            self.assertEqual(next_label("first"), "Q13")
            self.assertEqual(next_label("second"), "Q01")

    def test_clarify_question_labels_survive_paged_reads_and_new_sessions(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            initial = self.call(root, "specify", 0, data={
                "title": "Board", "outcome": "Recover the board.",
                "criteria": [{"description": "Switch projects."}, {"description": "Reload the board."}],
            })
            feature = _selected_feature(initial)
            spec = root / "specs" / feature["directory"] / "spec.md"
            questions = ["Q01 - AC01 - Switch projects?", "Q02 - AC02 - Reload?"]
            end = "<!-- evospec-notes:end -->"
            pending = [
                f"- [ ] {questions[0]}\n  - A - Hide.\n  - B - Keep visible.\n",
                f"- [ ] {questions[1]}\n  - A - Restore.\n  - B - Start closed.\n",
            ]
            notes = "Preserve this note.\n" + "".join(pending)
            _ = spec.write_bytes(spec.read_bytes().replace(end.encode(), (notes + end).encode()))
            for index, answer in enumerate(("Hide the panel.", "Restore visible panels.")):
                session = f"session-{index}"
                revision = 1 + 2 * index
                view = execute(root, "status", revision, session, compact=True)
                self.assertEqual(cast(dict[str, object], view["feature"])["open_question_count"], 2 - index)
                self.assertEqual(cast(dict[str, object], view["feature"])["next_question_id"], "Q03")
                question = questions[index]
                self.assertIn(pending[index], spec.read_text(encoding="utf-8"))
                self.assertNotIn(pending[index], str(view))
                payload = self.scoped_record_data(root, revision, session, f"answer-{index}",
                                                  decision_scope="FEATURE", feature_id=feature["id"],
                                                  question=question, decision=answer)
                _ = execute(root, "clarify", revision, session, payload, opencode_observed=True)
                criterion = feature["criteria"][index]
                result = self.call(root, "change", revision + 1, session, {
                    "feature_id": feature["id"], "criteria": [{"id": criterion["id"], "description": answer}],
                })
                updated = _selected_feature(result)["criteria"]
                self.assertEqual(updated[index]["id"], criterion["id"])
                self.assertEqual(updated[index]["description"], answer)
                if not index:
                    self.assertEqual(updated[1]["description"], "Reload the board.")
                # Recovery sees the recorded choice before the host clears its note.
                recovery = execute(root, "status", revision + 2, "resume", {"decision_view": "current"}, compact=True)
                decisions = cast(list[dict[str, object]], recovery["current_decisions"])
                self.assertIn(question, [row["question"] for row in decisions])
                self.assertIn(pending[index], spec.read_text(encoding="utf-8"))
                _ = spec.write_bytes(spec.read_bytes().replace(pending[index].encode(), b""))
                self.assertIn("Preserve this note.", spec.read_text(encoding="utf-8"))
                self.assertNotIn(pending[index], spec.read_text(encoding="utf-8"))
            before = _tree_snapshot(root)
            for session in ("fresh", "repeat"):
                status = execute(root, "status", None, session, compact=True)
                self.assertNotIn("open_question_count", cast(dict[str, object], status["feature"]))
                self.assertEqual(status["revision"], 5)
                self.assertEqual(cast(dict[str, object], status["feature"])["next_question_id"], "Q03")
                page = execute(root, "status", 5, session, {"decision_view": "current"}, compact=True)
                rows = cast(list[dict[str, object]], page["current_decisions"])
                self.assertEqual([row["question"] for row in rows], questions)
                self.assertEqual(page["decision_total"], 2)
                self.assertIsNone(page["decision_next_offset"])
            self.assertEqual(_tree_snapshot(root), before)

    def test_format_notes_and_generated_checkbox_are_separate_from_semantics(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            initial = self.call(root, "specify", 0, data={
                **spec_request("Notes and checkbox"),
                "increments": [],
                "tasks": [{"title": "One task", "criteria": [0]}],
                "plan": "",
            })
            feature = _selected_feature(initial)
            folder = root / "specs" / feature["directory"]
            spec_path = folder / "spec.md"
            tasks_path = folder / "tasks.md"
            spec = spec_path.read_text(encoding="utf-8")
            spec_path.write_text(
                spec.replace(
                    "<!-- evospec-notes:end -->",
                    "Author note: keep the filtering example small.\n<!-- evospec-notes:end -->",
                ),
                encoding="utf-8",
            )
            original_files = {
                path.relative_to(root): path.read_bytes()
                for path in root.rglob("*") if path.is_file()
            }
            note_status = self.call(root, "status", None)
            self.assertEqual(original_files, {
                path.relative_to(root): path.read_bytes()
                for path in root.rglob("*") if path.is_file()
            })
            self.assertEqual(_document_changes(note_status)["semantic"], [])
            self.assertEqual(
                _document_changes(note_status)["format_notes"],
                [f"specs/{feature['directory']}/spec.md"],
            )
            self.assertEqual(_document_changes(note_status)["generated"], [])
            noted = self.call(root, "use", note_status["revision"], data={
                "feature_id": feature["id"],
            })
            self.assertIn(
                "Author note: keep the filtering example small.",
                spec_path.read_text(encoding="utf-8"),
            )

            task_id = _selected_feature(noted)["tasks"][0]["id"]
            tasks = tasks_path.read_text(encoding="utf-8")
            tasks_path.write_text(
                tasks.replace(
                    "<!-- evospec-generated:end -->",
                    f"\nPreviously marked by hand (not evidence):\n"
                    f"- T001 <!-- evospec-manual-progress: {task_id} -->\n"
                    "<!-- evospec-generated:end -->",
                ),
                encoding="utf-8",
            )
            before_checkbox_status = {
                path.relative_to(root): path.read_bytes()
                for path in root.rglob("*") if path.is_file()
            }
            checkbox_status = self.call(root, "status", None)
            self.assertEqual(before_checkbox_status, {
                path.relative_to(root): path.read_bytes()
                for path in root.rglob("*") if path.is_file()
            })
            self.assertEqual(_document_changes(checkbox_status)["semantic"], [])
            self.assertEqual(_document_changes(checkbox_status)["generated"], [])
            self.assertEqual(
                _selected_feature(checkbox_status)["tasks"][0]["status"],
                "READY",
            )
            refreshed = self.call(root, "use", checkbox_status["revision"], data={
                "feature_id": feature["id"],
            })
            self.assertEqual(_selected_feature(refreshed)["tasks"][0]["status"], "READY")
            self.assertIn(f"<!-- evospec-manual-progress: {task_id} -->", tasks_path.read_text(encoding="utf-8"))
            self.assertEqual(
                _document_changes(self.call(root, "status", None))["generated"],
                [],
            )

    def test_status_and_reconcile_fail_closed_on_unknown_duplicate_or_dangling_ids(self) -> None:
        for invalid_edit in ("unknown-stable-id", "duplicate-id", "dangling-reference"):
            with self.subTest(invalid_edit=invalid_edit), self._temp() as temporary:
                root = Path(temporary)
                initial = self.call(root, "specify", 0, data={
                    **spec_request("Identity conflict"),
                    "increments": [],
                    "tasks": [{"title": "One task", "criteria": [0]}],
                    "plan": "",
                })
                feature = _selected_feature(initial)
                folder = root / "specs" / feature["directory"]
                spec_path = folder / "spec.md"
                tasks_path = folder / "tasks.md"
                criterion_id = feature["criteria"][0]["id"]
                if invalid_edit == "unknown-stable-id":
                    replacement = "C-" + "0" * 32
                    spec_path.write_text(
                        spec_path.read_text(encoding="utf-8").replace(
                            criterion_id, replacement,
                        ),
                        encoding="utf-8",
                    )
                    tasks_path.write_text(
                        tasks_path.read_text(encoding="utf-8").replace(
                            criterion_id, replacement,
                        ),
                        encoding="utf-8",
                    )
                elif invalid_edit == "duplicate-id":
                    content = spec_path.read_text(encoding="utf-8")
                    start = content.index("## Acceptance criteria\n\n") + len(
                        "## Acceptance criteria\n\n",
                    )
                    end = content.index("\n\n<!-- evospec-notes:start -->", start)
                    block = content[start:end]
                    spec_path.write_text(
                        content[:end] + "\n\n" + block + content[end:],
                        encoding="utf-8",
                    )
                else:
                    tasks_path.write_text(
                        tasks_path.read_text(encoding="utf-8").replace(
                            criterion_id, "C-" + "0" * 32,
                        ),
                        encoding="utf-8",
                    )
                before = {
                    path.relative_to(root): path.read_bytes()
                    for path in root.rglob("*") if path.is_file()
                }
                projected = self.call(root, "status", None)
                self.assertEqual(
                    projected["status"], "DOCUMENT_CONFLICT",
                )
                self.assertTrue(_document_changes(projected)["identity_ref_conflicts"])
                self.assertEqual(_features(projected), [])
                self.assertEqual(before, {
                    path.relative_to(root): path.read_bytes()
                    for path in root.rglob("*") if path.is_file()
                })
                with self.assertRaises(ContinuityError) as raised:
                    self.call(root, "plan", initial["revision"], data={
                        "feature_id": feature["id"],
                        "plan": "Continue only after valid definitions.",
                    })
                self.assertIn(
                    raised.exception.code,
                    ("IDENTITY_CONFLICT", "DOCUMENT_DIVERGED"),
                )

    def test_closed_status_distinguishes_archived_outcome_from_current_scope(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            initial = self.call(root, "specify", 0, data={
                **spec_request("Archived outcome"), "increments": [],
                "tasks": [{"title": "Implement current behavior", "criteria": [0]}], "plan": "",
            })
            feature = _selected_feature(initial)
            started = self.call(root, "implement", initial["revision"], data={
                "feature_id": feature["id"], "phase": "start",
            })
            mandate_id = _mandate_id(started)
            task, criterion = feature["tasks"][0], feature["criteria"][0]
            reported = self.report_success(root, started, task, mandate_id=mandate_id)
            verified = self.record_check(root, reported["revision"], task, criterion, mandate_id=mandate_id)
            closed = self.close_accepted(root, self.accept_feature(root, verified, mandate_id=mandate_id),
                                        mandate_id=mandate_id)
            ledger = root / ".evospec" / "continuity.json"
            historical = json.loads(ledger.read_bytes())
            mandate = historical["mandates"].pop(feature["id"])
            historical["mandate_history"] = [mandate]
            del historical["acceptances"][0]["outcome_digest"]
            _ = ledger.write_text(json.dumps(historical), encoding="utf-8")
            archived = cast(dict[str, object], execute(root, "status", None, "ses_ac0_primary_123", compact=True)["feature"])
            self.assertEqual(archived["status"], "CLOSED")
            self.assertNotIn("historical_outcome_unknown", archived)

            spec = root / "specs" / feature["directory"] / "spec.md"
            _ = spec.write_bytes(spec.read_bytes().replace(
                b"Deliver the complete user-visible outcome.", b"Deliver a revised Outcome.",
            ))
            for bound in (True, False):
                with self.subTest(bound=bound):
                    if not bound:
                        del mandate["outcome_digest"]
                        _ = ledger.write_text(json.dumps(historical), encoding="utf-8")
                    before = _tree_snapshot(root)
                    status = execute(root, "status", None, "ses_ac0_primary_123", compact=True)
                    projected = cast(dict[str, object], status["feature"])
                    self.assertEqual((projected["status"], projected["outcome"]), ("OPEN", "Deliver a revised Outcome."))
                    self.assertIs(projected["unaccepted_scope"], True)
                    self.assertEqual(projected.get("historical_outcome_unknown"), None if bound else True)
                    self.assertEqual(status["revision"], closed["revision"])
                    self.assertEqual(_tree_snapshot(root), before)

    def test_closed_history_survives_editorial_and_new_scope_edits(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            initial = self.call(root, "specify", 0, data={
                **spec_request("Explicit reopen"),
                "increments": [],
                "tasks": [{"title": "Implement current behavior", "criteria": [0]}],
                "plan": "",
            })
            feature = _selected_feature(initial)
            task, criterion = feature["tasks"][0], feature["criteria"][0]
            reported = self.report_success(root, initial, task)
            verified = self.record_check(
                root, reported["revision"], task, criterion,
            )
            accepted = self.accept_feature(root, verified)
            closed = self.close_accepted(root, accepted)
            ledger = root / ".evospec" / "continuity.json"
            old_state = json.loads(ledger.read_bytes())
            old_scope = {
                "policy_id": CONTINUITY_INPUT_POLICY_ID,
                "policy_digest": CONTINUITY_INPUT_POLICY_DIGEST,
                "fingerprint": "a" * 64,
            }
            old_state["checks"][0].pop("outcome_digest")
            old_state["checks"][0].update(
                observed_input_scope=old_scope,
                input_snapshot_before=old_scope,
                input_snapshot_after=old_scope,
            )
            old_state["attempts"][0]["reported_input_scope"] = old_scope
            old_state["acceptances"][0].pop("outcome_digest")
            old_state["acceptances"][0]["input_snapshot"] = old_scope
            ledger.write_text(json.dumps(old_state), encoding="utf-8")
            legacy_files = {
                path: path.read_bytes() for path in (root / "specs").rglob("*.md")
            }
            archived = _selected_feature(self.call(root, "status", None))
            folder = root / "specs" / feature["directory"]
            spec_path = folder / "spec.md"
            spec_path.write_bytes(spec_path.read_bytes().replace(b"# Explicit reopen", b"# Editorial title"))
            editorial = execute(root, "status", None, "ses_ac0_primary_123", compact=True)
            editorial_feature = cast(dict[str, object], editorial["feature"])
            self.assertEqual(editorial_feature["title"], "Editorial title")
            self.assertEqual(editorial_feature["status"], "OPEN")
            self.assertIs(editorial_feature["unaccepted_scope"], True)
            editorial_spec = spec_path.read_bytes()
            _ = spec_path.write_bytes(editorial_spec.replace(
                b"Deliver the complete user-visible outcome.", b"Deliver a revised Outcome.",
            ))
            before_outcome_status = _tree_snapshot(root)
            outcome_view = execute(root, "status", None, "ses_ac0_primary_123", compact=True)
            outcome_feature = cast(dict[str, object], outcome_view["feature"])
            self.assertEqual(outcome_feature["outcome"], "Deliver a revised Outcome.")
            self.assertEqual(outcome_feature["status"], "OPEN")
            self.assertIs(outcome_feature["unaccepted_scope"], True)
            self.assertIs(outcome_feature["historical_outcome_unknown"], True)
            self.assertIn("current Outcome is not confirmed as accepted", cast(str, outcome_view["next_action"]))
            self.assertEqual(outcome_view["revision"], closed["revision"])
            self.assertEqual(_tree_snapshot(root), before_outcome_status)
            admitted = self.call(root, "change", closed["revision"], data={
                "feature_id": feature["id"], "outcome": "Deliver a revised Outcome.",
            })
            evolved = _selected_feature(admitted)
            self.assertEqual((evolved["status"], evolved["cycle"]), ("OPEN", 2))
            self.assertEqual(evolved["acceptance_history"], archived["acceptance_history"])
            self.assertEqual(evolved["closure_history"], archived["closure_history"])
            self.assertIn("evidence_status", evolved["criteria"][0])
            self.assertNotEqual(evolved["criteria"][0].get("evidence_status"), "VERIFIED")
            for path, content in legacy_files.items():
                _ = path.write_bytes(content)
            _ = ledger.write_text(json.dumps(old_state), encoding="utf-8")
            _ = spec_path.write_bytes(editorial_spec)
            tasks_path = folder / "tasks.md"
            new_task = (
                f"### `T-follow-up` — New work\n\n- Increment: `none`\n"
                f"- Criteria: `{criterion['id']}`\n- Depends on: `none`\n"
                "- Description:\n  Follow-up not covered by the old acceptance.\n\n"
            )
            tasks_path.write_bytes(tasks_path.read_bytes().replace(
                b"<!-- evospec-notes:start -->",
                new_task.encode("utf-8") + b"<!-- evospec-notes:start -->",
            ))
            addition = execute(root, "status", None, "ses_ac0_primary_123", compact=True)
            full_status = execute(root, "status", None, "ses_ac0_primary_123")
            full_addition = _selected_feature(_continuity_view(full_status))
            self.assertTrue(cast(dict[str, object], addition["feature"])["unaccepted_scope"])
            self.assertEqual(full_addition["tasks"][-1]["status"], "READY")
            self.assertNotIn("next_task", addition)
            self.assertIsNone(full_status["next_task"])
            queue = execute(root, "implement", closed["revision"], "ses_ac0_primary_123", {"phase": "queue"})
            self.assertIsNone(queue["next_task"])
            self.assertEqual(full_addition["acceptance_history"], archived["acceptance_history"])
            self.assertEqual(full_addition["closure_history"], archived["closure_history"])
            spec_path.write_text(
                spec_path.read_text(encoding="utf-8").replace(
                    "The focused regression suite passes.",
                    "The revised behavior passes its focused regression.",
                ),
                encoding="utf-8",
            )
            proposed = self.call(root, "status", None)
            self.assertEqual(_selected_feature(proposed)["status"], "OPEN")
            self.assertEqual(proposed["revision"], closed["revision"])
            before = {
                path.relative_to(root): path.read_bytes()
                for path in root.rglob("*") if path.is_file()
            }
            self.assertEqual(before, {
                path.relative_to(root): path.read_bytes()
                for path in root.rglob("*") if path.is_file()
            })
            reopened = execute(root, "plan", closed["revision"], "ses_ac0_primary_123", {
                "feature_id": feature["id"], "plan": "New work",
            })
            current = _selected_feature(_continuity_view(reopened))
            self.assertEqual(current["status"], "OPEN")
            self.assertEqual(reopened["next_task"], current["tasks"][-1]["id"])
            reopened_state = json.loads(
                (root / ".evospec" / "continuity.json").read_text(encoding="utf-8"),
            )
            self.assertEqual(reopened_state["features"][feature["id"]]["cycle"], 2)
            for key in ("attempts", "checks", "acceptances", "closures"):
                self.assertEqual(reopened_state[key], old_state[key])
            self.assertEqual(len(current["closure_history"]), 1)
            self.assertEqual(len(current["reopen_history"]), 1)
            self.assertEqual(
                current["reopen_history"][0]["evolution"], True,
            )
            self.assertEqual(
                _stale_reason(_criterion_check(current["criteria"][0])),
                "criterion_changed",
            )
            self.assertIn(
                f"\n  — Open · [Tasks]({feature['directory']}/tasks.md)\n  <!-- `{feature['id']}` -->",
                (root / "specs" / "README.md").read_text(encoding="utf-8"),
            )
            for path, content in legacy_files.items():
                _ = path.write_bytes(content)
            _ = ledger.write_text(json.dumps(old_state), encoding="utf-8")
            self.assertIsNone(old_state["acceptances"][0]["mandate_id"])
            unchanged = self.call(root, "change", closed["revision"], data={
                "feature_id": feature["id"], "outcome": feature["outcome"],
            })
            self.assertEqual(_selected_feature(unchanged)["status"], "CLOSED")
            changed = self.call(root, "change", unchanged["revision"], data={
                "feature_id": feature["id"], "outcome": "Deliver an explicitly changed Outcome.",
            })
            evolved = _selected_feature(changed)
            self.assertEqual((evolved["status"], evolved["cycle"]), ("OPEN", 2))
            self.assertEqual(evolved["closure_history"], archived["closure_history"])
            self.assertEqual(evolved["acceptance_history"], archived["acceptance_history"])
            self.assertNotEqual(evolved["criteria"][0].get("evidence_status"), "VERIFIED")

    def test_closed_all_scope_does_not_queue_ready_task_until_admitted(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            created = self.call(root, "specify", 0, data={
                **spec_request("Admit new work after completion"),
                "increments": [{"title": "Delivery", "outcome": "Deliver the result."}],
                "tasks": [{"title": "Deliver result", "increment_index": 0, "criteria": [0]}],
            })
            feature = _selected_feature(created)
            task, criterion, increment = feature["tasks"][0], feature["criteria"][0], feature["increments"][0]
            started = self.call(root, "implement", created["revision"], data={
                "phase": "start", "feature_id": feature["id"], "mode": "ALL",
            })
            mandate_id = _mandate_id(started)
            reported = self.report_success(root, started, task, mandate_id=mandate_id)
            checked = self.record_check(root, reported["revision"], task, criterion, mandate_id=mandate_id)
            accepted = self.accept_feature(root, checked, mandate_id=mandate_id)
            closed = self.close_accepted(root, accepted, mandate_id=mandate_id)
            self.assertEqual(_selected_feature(closed)["status"], "CLOSED")

            tasks_path = root / "specs" / feature["directory"] / "tasks.md"
            added = (
                f"### `T-follow-up` — Add a follow-up\n\n- Increment: `{increment['id']}`\n"
                f"- Criteria: `{criterion['id']}`\n- Depends on: `none`\n"
                "- Description:\n  Complete the admitted follow-up.\n\n"
            )
            marker = b"<!-- evospec-notes:start -->"
            _ = tasks_path.write_bytes(tasks_path.read_bytes().replace(marker, added.encode() + marker))
            before = _tree_snapshot(root)
            session = "ses_ac0_primary_123"
            queue: dict[str, object] = {"phase": "queue", "feature_id": feature["id"], "mandate_id": mandate_id}
            for operation, data in (("status", None), ("implement", queue)):
                result = execute(root, operation, closed["revision"], session, data)
                selected = _selected_feature(_continuity_view(result))
                self.assertEqual(selected["tasks"][-1]["status"], "READY")
                self.assertEqual(_mandate_id(_continuity_view(result)), mandate_id)
                self.assertIsNone(result["next_task"])
                self.assertIsNone(cast(dict[str, object], result["mandate"])["next_task"])
                selected_full = cast(dict[str, object], result["selected_feature"])
                self.assertIsNone(cast(dict[str, object], selected_full["mandate"])["next_task"])
            self.assertEqual(_tree_snapshot(root), before)

            admitted = self.call(root, "plan", closed["revision"], data={
                "feature_id": feature["id"], "plan": "Admit the requested follow-up.",
            })
            follow_up = _selected_feature(admitted)["tasks"][-1]
            for operation, data in (("status", None), ("implement", queue)):
                result = execute(root, operation, admitted["revision"], session, data)
                self.assertEqual(result["next_task"], follow_up["id"])
                self.assertEqual(cast(dict[str, object], result["mandate"])["next_task"], follow_up["id"])
                selected_full = cast(dict[str, object], result["selected_feature"])
                self.assertEqual(cast(dict[str, object], selected_full["mandate"])["next_task"], follow_up["id"])
            began = self.call(root, "implement", admitted["revision"], data={
                **queue, "phase": "begin", "task_id": follow_up["id"],
            })
            self.assertEqual(_execution(began)["task_id"], follow_up["id"])

    def test_completed_feature_rejects_dispatch_but_allows_explicit_change(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            initial = self.call(root, "specify", 0, data={
                **spec_request("Closed semantic writes"),
                "increments": [],
                "tasks": [{"title": "Complete current behavior", "criteria": [0]}],
                "plan": "",
            })
            feature = _selected_feature(initial)
            task, criterion = feature["tasks"][0], feature["criteria"][0]
            reported = self.report_success(root, initial, task)
            verified = self.record_check(
                root, reported["revision"], task, criterion,
            )
            accepted = self.accept_feature(root, verified)
            closed = self.close_accepted(root, accepted)
            folder = root / "specs" / feature["directory"]
            before_files = {
                path.relative_to(root): path.read_bytes()
                for path in root.rglob("*") if path.is_file()
            }
            closed_state = json.loads(
                (root / ".evospec" / "continuity.json").read_text(encoding="utf-8"),
            )
            attempts = (
                ("implement", {"task_id": task["id"], "phase": "begin"}, "FEATURE_COMPLETED"),
                ("verify", {
                    "criterion_id": criterion["id"], "task_id": task["id"],
                    "check_kind": criterion["check_kind"], "check_target": criterion["check_target"],
                }, "FEATURE_COMPLETED"),
                ("pause", {}, "INVALID_OPERATION"),
                ("reopen", {}, "INVALID_OPERATION"),
            )
            for operation, data, code in attempts:
                with self.subTest(operation=operation), self.assertRaises(
                    ContinuityError,
                ) as raised:
                    self.call(root, operation, closed["revision"], data=data)
                self.assertEqual(raised.exception.code, code)
                self.assertEqual(before_files, {
                    path.relative_to(root): path.read_bytes()
                    for path in root.rglob("*") if path.is_file()
                })
                current_state = json.loads(
                    (root / ".evospec" / "continuity.json").read_text(encoding="utf-8"),
                )
                self.assertEqual(current_state, closed_state)

            self.assertFalse((folder / "plan.md").exists())
            self.assertFalse((folder / "decisions.md").exists())
            for operation, revision, data in (
                ("status", None, None),
                ("tasks", None, None),
                ("implement", closed["revision"], {"phase": "queue"}),
            ):
                query = self.call(root, operation, revision, data=data)
                self.assertEqual(_selected_feature(query)["status"], "CLOSED")
            self.assertEqual(before_files, {
                path.relative_to(root): path.read_bytes()
                for path in root.rglob("*") if path.is_file()
            })
            closed_feature = _selected_feature(closed)
            self.assertEqual(len(closed_feature["tasks"]), 1)
            self.assertEqual(closed_feature["tasks"][0]["status"], "COMPLETED")
            self.assertEqual(len(closed_feature["closure_history"]), 1)
            self.assertEqual(closed_feature["reopen_history"], [])

            changed = self.call(root, "change", closed["revision"], data={
                "feature_id": feature["id"],
                "outcome": "An explicitly reopened follow-up outcome.",
                "task_title": "Implement the follow-up",
                "task_description": "Continue in a new recorded cycle.",
                "criteria_ids": [criterion["id"]],
            })
            reopened_feature = _selected_feature(changed)
            self.assertEqual(reopened_feature["status"], "OPEN")
            self.assertEqual(reopened_feature["cycle"], 2)
            self.assertEqual(len(reopened_feature["closure_history"]), 1)
            self.assertEqual(len(reopened_feature["reopen_history"]), 1)
            self.assertEqual(len(reopened_feature["tasks"]), 2)
            self.assertEqual(reopened_feature["tasks"][1]["status"], "READY")
            task_document = (root / "specs" / feature["directory"] / "tasks.md").read_text(encoding="utf-8")
            self.assertIn("Feature remains open; task reports and checks do not close it.", task_document)
            self.assertNotIn("Feature acceptance and closure recorded.", task_document)
            self.assertIn(
                "- [ ] [T002] Implement the follow-up — Ready.",
                task_document,
            )
            self.assertIn(
                f"\n  — Open · [Tasks]({feature['directory']}/tasks.md)\n  <!-- `{feature['id']}` -->",
                (root / "specs" / "README.md").read_text(encoding="utf-8"),
            )

    def test_readable_markdown_refresh_adds_agreed_journeys_to_plan(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            created = self.call(root, "specify", 0, data=spec_request())
            feature = _selected_feature(created)
            relative = f"specs/{feature['directory']}/plan.md"
            path = root / relative
            fresh = path.read_text(encoding="utf-8")
            overview = "## Delivery overview\n\n- US01 Increment 1\n- US02 Increment 2\n- US03 Increment 3\n\n"
            self.assertIn(overview, fresh)
            old = fresh.replace("\n" + overview, "").encode()
            state = ContinuityPersistence(root).load()
            assert state is not None
            state["documents"][relative] = sha256(old).hexdigest()
            _ = path.write_bytes(old)
            _ = (root / ".evospec/continuity.json").write_text(json.dumps(state), encoding="utf-8")
            result = self.call(root, "upgrade_markdown", created["revision"])
            self.assertEqual(path.read_text(encoding="utf-8"), fresh)
            self.assertEqual(self.call(root, "upgrade_markdown", result["revision"])["revision"], result["revision"])

    def test_readable_markdown_folds_long_source_and_preserves_literals(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            paragraph = " ".join(["Keep the draft available after restarting the editor."] * 4)
            literal = "    " + "x" * 90
            plan = f"### Storage\n\n{paragraph}\n\n~~~text\n{literal}\n~~~"
            created = self.call(root, "specify", 0, data={
                **spec_request("Recover a draft"), "outcome": paragraph, "plan": plan,
                "criteria": [{"description": "Draft recovery: " + paragraph,
                              "check_kind": "artifact-present", "check_target": "draft.txt"}],
                "tasks": [{"title": "Restore a saved draft after restarting the editor",
                           "description": paragraph, "criteria": [0]}],
                "increments": [],
            })
            feature = _selected_feature(created)
            folder = root / "specs" / feature["directory"]
            for path in [folder / name for name in ("spec.md", "plan.md", "tasks.md")] + [folder.parent / "README.md"]:
                text = path.read_text(encoding="utf-8")
                self.assertEqual([line for line in text.splitlines() if len(line) > 80],
                                 [literal] if path.name == "plan.md" else [])
            progress = (folder / "tasks.md").read_text(encoding="utf-8")
            self.assertIn("[AC01] Draft recovery", progress)
            self.assertNotIn("revision", progress.lower())
            state = ContinuityPersistence(root).load()
            assert state is not None
            parsed = parse_all_documents(root, state, feature["id"])
            self.assertEqual(parsed["plan"], {"feature_id": feature["id"], "plan": plan})
            self.assertEqual(_selected_feature(self.call(root, "status", None))["outcome"], paragraph)
            snapshot = _tree_snapshot(root)
            self.assertEqual(self.call(root, "upgrade_markdown", created["revision"])["revision"], created["revision"])
            self.assertEqual(_tree_snapshot(root), snapshot)

    def test_readable_markdown_refresh_preserves_admitted_v011_documents_and_history(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            session = "ses_ac0_primary_123"
            proposal = self.scoped_record_data(
                root, 0, session, "constitution", "constitution",
                constitution_markdown="# Working agreement\n\nPreserve recoverable work.\n",
            )
            project = execute(root, "constitution", 0, session, proposal, opencode_observed=True)
            created = self.call(root, "specify", 1, data={
                "title": "Recover interactive work",
                "outcome": "A resumed session restores the draft.",
                "criteria": [
                    {"description": "Store the draft.", "check_kind": "artifact-present", "check_target": "draft.txt"},
                    {"description": "Restore the draft.", "check_kind": "artifact-present", "check_target": "restored.txt"},
                ],
                "tasks": [
                    {"title": "Save the draft", "criteria": [0]},
                    {"title": "Resume the draft", "criteria": [1]},
                ],
                "plan": "Save before switching sessions.",
                "constitution_review": {"id": project["recorded_decision_id"], "status": "COMPATIBLE"},
            })
            feature = _selected_feature(created)
            first, second = feature["tasks"]
            saved, restored = feature["criteria"]
            _ = (root / "draft.txt").write_text("Draft", encoding="utf-8")
            reported = self.report_success(root, created, first)
            verified = self.call(root, "verify", reported["revision"], data={
                "task_id": first["id"], "criterion_id": saved["id"],
                "check_kind": "artifact-present", "check_target": "draft.txt",
            })
            result = self.report_success(root, verified, second)
            folder = f"specs/{feature['directory']}"
            feature_id = feature["id"]
            marker = f"<!-- evospec-feature: {feature_id} -->"
            notes = (
                "<!-- evospec-notes:start -->\nKeep this **human note**.\n"
                "Example of an old marker:\n\n- Kind: `FEATURE`\n<!-- evospec-notes:end -->\n"
            )
            decisions_path = root / "specs/decisions.md"
            (decision,) = read_project_decisions(decisions_path.read_bytes())
            constitution = (root / "specs/constitution.md").read_bytes()
            legacy = {
                f"{folder}/spec.md": (
                    f"# Recover interactive work\n\n{marker}\n\n## Kind\n\n- Kind: `FEATURE`\n\n"
                    "## Outcome\n\nA resumed session restores the draft.\n\n## Acceptance criteria\n\n"
                    f"- `{saved['id']}` — Store the draft.\n  - Check: `artifact-present`\n  - Target: `draft.txt`\n"
                    f"- `{restored['id']}` — Restore the draft.\n  - Check: `artifact-present`\n  - Target: `restored.txt`\n\n"
                    "## Increments (optional Slices)\n\n_No increments; Tasks belong directly to this Feature._\n\n"
                    f"{notes}"
                ),
                f"{folder}/plan.md": f"# Plan for `{feature_id}`\n\n{marker}\n\n## Plan\n\nSave before switching sessions.\n\n{notes}",
                f"{folder}/tasks.md": (
                    f"# Tasks for `{feature_id}`\n\n{marker}\n\n## Tasks\n\n"
                    f"### `{first['id']}` — Save the draft\n- Increment: `none`\n- Criteria: `{saved['id']}`\n"
                    "- Depends on: none\n- Description:\n\n"
                    f"### `{second['id']}` — Resume the draft\n- Increment: `none`\n- Criteria: `{restored['id']}`\n"
                    "- Depends on: none\n- Description:\n\n"
                    "<!-- evospec-generated:start -->\n## Checklist (checkboxes record human progress, not verification or acceptance)\n\n"
                    f"- [ ] `{first['id']}` — COMPLETED\n- [x] `{second['id']}` — REPORTED\n"
                    f"<!-- evospec-generated:end -->\n\n{notes}"
                ),
                "specs/decisions.md": (
                    f"# Project decisions\n\n## Decisions\n\n### `{decision['id']}` — {decision['question']}\n\n"
                    f"{decision['decision']}\n\n{notes}"
                ),
                "specs/README.md": (
                    "<!-- evospec-index:start -->\n## EvoSpec Feature specifications\n\n"
                    "[Project Constitution](constitution.md)\n\n"
                    f"- [Recover interactive work]({feature['directory']}/spec.md) — `{feature_id}` — OPEN — worktree default\n"
                    "<!-- evospec-index:end -->\n\nProject navigation note.\n"
                ),
            }
            # Model a clean v0.11.0 publication: same definitions, different admitted bytes.
            store = ContinuityPersistence(root)
            old = store.load()
            assert old is not None
            for relative, text in legacy.items():
                encoded = text.encode("utf-8")
                _ = (root / relative).write_bytes(encoded)
                old["documents"][relative] = sha256(encoded).hexdigest()
            _ = (root / ".evospec/continuity.json").write_text(json.dumps(old), encoding="utf-8")
            snapshot = _tree_snapshot(root)
            self.assertEqual(self.call(root, "status", None)["revision"], result["revision"])
            self.assertEqual(_tree_snapshot(root), snapshot)
            spec = root / folder / "spec.md"
            _ = spec.write_text(legacy[f"{folder}/spec.md"].replace("Store the draft.", "Store a copy."), encoding="utf-8")
            conflicting = _tree_snapshot(root)
            with self.assertRaises(ContinuityError) as refused:
                self.call(root, "upgrade_markdown", result["revision"])
            self.assertEqual(refused.exception.code, "DOCUMENT_DIVERGED")
            self.assertEqual(_tree_snapshot(root), conflicting)
            _ = spec.write_bytes(legacy[f"{folder}/spec.md"].encode())
            refreshed = self.call(root, "upgrade_markdown", result["revision"])
            new = store.load()
            assert new is not None
            self.assertEqual(new, {**old, "documents": new["documents"], "revision": old["revision"] + 1})
            self.assertEqual(_selected_feature(refreshed)["tasks"][1]["status"], "REPORTED")
            self.assertEqual(_selected_feature(refreshed)["tasks"][0]["status"], "COMPLETED")
            tasks = (root / folder / "tasks.md").read_text(encoding="utf-8")
            self.assertIn("[T002] Resume the draft — Reported.", tasks)
            self.assertIn(f"[T002]: #{second['id']}", tasks)
            self.assertIn(
                "- AC01"
                " — Verified — artifact found (`draft.txt`).",
                tasks,
            )
            self.assertIn(f"[AC02]: spec.md#{restored['id']}", tasks)
            self.assertNotIn("artifact found (`restored.txt`)", tasks)
            self.assertIn(f'<a name="{restored["id"]}"></a>', spec.read_text(encoding="utf-8"))
            self.assertIn(notes, tasks)
            self.assertIn("Project navigation note.", (root / "specs/README.md").read_text(encoding="utf-8"))
            self.assertEqual(read_project_decisions(decisions_path.read_bytes()), [decision])
            readable_history = decisions_path.read_text(encoding="utf-8")
            self.assertIn("<summary>Historical Constitution Markdown</summary>", readable_history)
            self.assertIn("\nPreserve recoverable work.\n", readable_history)
            self.assertNotIn("constitution_markdown", readable_history)
            self.assertEqual((root / "specs/constitution.md").read_bytes(), constitution)
            snapshot = _tree_snapshot(root)
            self.assertEqual(self.call(root, "upgrade_markdown", refreshed["revision"])["revision"], refreshed["revision"])
            self.assertEqual(_tree_snapshot(root), snapshot)
            _ = self.call(root, "verify", refreshed["revision"], data={
                "task_id": second["id"], "criterion_id": restored["id"],
                "check_kind": "artifact-present", "check_target": "restored.txt",
            })
            self.assertIn(
                "- AC02"
                " — Check failed — artifact missing (`restored.txt`).",
                (root / folder / "tasks.md").read_text(encoding="utf-8"),
            )

    def test_constitution_history_refresh_keeps_exact_source_and_ignores_quoted_delimiters(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            session = "ses_ac0_primary_123"
            authored = (
                "# Charter\r</details>\r\r## Outside\r\nBuild *readable* apps.  \r\n"
                "## Decisions\n### <a name=\"D-0123456789abcdef0123456789abcdef\"></a> Not a decision\n"
                "````markdown\n<!-- evospec-notes:start -->\n<!-- evospec-notes:end -->\n"
                "</details>\n````\r~~~~~\n\n\tA literal separator: \u2028 and terminal CR\r"
            )
            proposal = self.scoped_record_data(
                root, 0, session, "constitution", "constitution", constitution_markdown=authored,
            )
            first = execute(root, "constitution", 0, session, proposal, opencode_observed=True)
            path = root / "specs" / "decisions.md"
            fenced = path.read_bytes()
            (decision,) = read_project_decisions(fenced)
            self.assertEqual(read_constitution_decision(decision), (authored, None))
            self.assertIn(b"\n`````\n" + authored.encode() + b"\n`````\n", fenced)
            with self.assertRaises(ContinuityError) as collision:
                read_project_decisions(fenced.replace(b"\r~~~~~\n", b"\r``````\n"))
            self.assertEqual(collision.exception.code, "DOCUMENT_DIVERGED")
            payload = json.dumps(decision["decision"], ensure_ascii=False).replace("<", "\\u003c").replace(">", "\\u003e")
            notes = "<!-- evospec-notes:start -->\nA **human** note: `keep exact`.\n<!-- evospec-notes:end -->\n"
            hidden = (
                "# Project decisions\n\n## Decisions\n\n"
                f'### <a name="{decision["id"]}"></a> Project Constitution\n\n'
                "Version 1. See the [current Constitution](constitution.md). Earlier versions are retained in Constitution history.\n\n"
                f"<!-- evospec-constitution: {payload} -->\n\n{notes}"
            ).encode("utf-8")
            self.assertEqual(read_project_decisions(hidden), [decision])
            store = ContinuityPersistence(root)
            state = store.load()
            assert state is not None
            state["documents"]["specs/decisions.md"] = sha256(hidden).hexdigest()
            _ = path.write_bytes(hidden)
            _ = (root / ".evospec" / "continuity.json").write_text(json.dumps(state), encoding="utf-8")

            revision = first["revision"]
            assert type(revision) is int
            refreshed = self.call(root, "upgrade_markdown", revision)
            readable = path.read_bytes()
            self.assertIn(notes.encode(), readable)
            self.assertIn(authored.encode(), readable)
            self.assertNotIn(b"Earlier versions are retained", readable)
            self.assertNotIn(b"<!-- evospec-constitution:", readable)
            self.assertEqual(read_project_decisions(readable), [decision])
            self.assertEqual(self.call(root, "upgrade_markdown", refreshed["revision"])["revision"], refreshed["revision"])
            self.assertEqual(path.read_bytes(), readable)

            next_proposal = self.scoped_record_data(
                root, refreshed["revision"], session, "amendment", "constitution",
                constitution_markdown="Preserve agreed work.", supersedes=decision["id"],
            )
            _ = execute(root, "constitution", refreshed["revision"], session, next_proposal, opencode_observed=True)
            after = path.read_bytes()
            self.assertIn(notes.encode(), after)
            archived, current = read_project_decisions(after)
            self.assertEqual(archived, decision)
            self.assertEqual(read_constitution_decision(current), ("Preserve agreed work.", None))

    def test_history_refresh_fits_many_short_lines_or_defers_only_oversized_decisions(self) -> None:
        for at_limit in (False, True):
            with self.subTest(at_limit=at_limit), self._temp() as temporary:
                root = Path(temporary)
                session = "ses_ac0_primary_123"
                authored = "Keep the draft." if at_limit else "# Working agreement\n\n" + "x\n" * 90_000
                proposal = self.scoped_record_data(
                    root, 0, session, "constitution", "constitution", constitution_markdown=authored,
                )
                result = execute(root, "constitution", 0, session, proposal, opencode_observed=True)
                created = self.call(root, "specify", 1, data={
                    "title": "Keep the draft", "outcome": "A draft survives.",
                    "criteria": [{"description": "The draft survives."}],
                    "constitution_review": {"id": result["recorded_decision_id"], "status": "COMPATIBLE"},
                })
                feature = _selected_feature(created)
                path = root / "specs" / "decisions.md"
                fenced = path.read_bytes()
                (decision,) = read_project_decisions(fenced)
                prefix, _, panel = fenced.partition(b"<details>\n")
                _, _, suffix = panel.partition(b"\n</details>")
                payload = json.dumps(decision["decision"], ensure_ascii=False)
                hidden = prefix + f"<!-- evospec-constitution: {payload} -->".encode() + suffix
                limit = 512 * 1024
                if at_limit:
                    self.assertGreater(len(fenced), len(hidden))
                    end = b"<!-- evospec-notes:end -->"
                    padding = b"x" * (limit - len(hidden) - 1) + b"\n"
                    hidden = hidden.replace(end, padding + end)
                    self.assertEqual(len(hidden), limit)
                self.assertEqual(read_project_decisions(hidden), [decision])
                self.assertLessEqual(len(hidden), limit)
                self.assertLessEqual(len(fenced), limit)

                relative = f"specs/{feature['directory']}/tasks.md"
                tasks_path = root / relative
                old_tasks = tasks_path.read_bytes().replace(
                    b"# Tasks: Keep the draft\n", f"# Tasks for `{feature['id']}`\n".encode(), 1,
                )
                store = ContinuityPersistence(root)
                state = store.load()
                assert state is not None
                state["documents"]["specs/decisions.md"] = sha256(hidden).hexdigest()
                state["documents"][relative] = sha256(old_tasks).hexdigest()
                _ = path.write_bytes(hidden)
                _ = tasks_path.write_bytes(old_tasks)
                _ = (root / ".evospec" / "continuity.json").write_text(json.dumps(state), encoding="utf-8")

                refreshed = self.call(root, "upgrade_markdown", created["revision"])
                self.assertEqual(refreshed["revision"], created["revision"] + 1)
                self.assertTrue(tasks_path.read_bytes().startswith(b"# Tasks: Keep the draft\n"))
                self.assertEqual(path.read_bytes(), hidden if at_limit else fenced)
                self.assertEqual(read_project_decisions(path.read_bytes()), [decision])
                self.assertEqual(read_constitution_decision(decision), (authored, None))
                self.assertEqual(self.call(root, "upgrade_markdown", refreshed["revision"])["revision"], refreshed["revision"])
                if at_limit:
                    saved = store.load()
                    assert saved is not None
                    with self.assertRaises(ContinuityError) as overflow:
                        continuity._write_project_decision(hidden, saved, {
                            "id": "D-" + "a" * 32, "question": continuity.CONSTITUTION_QUESTION,
                            "decision": continuity.constitution_decision("New history.", None),
                        })
                    self.assertEqual(overflow.exception.code, "LIMIT_EXCEEDED")
                    self.assertEqual(path.read_bytes(), hidden)

    def test_constitution_amendment_serialized_limit_is_independent_of_history_projection(self) -> None:
        for refreshed in (False, True):
            with self.subTest(refreshed=refreshed), self._temp() as temporary:
                root = Path(temporary)
                session = "ses_ac0_primary_123"
                original = "# Working agreement\n\n" + "\x01" * 40_000
                proposal = self.scoped_record_data(
                    root, 0, session, "constitution", "constitution", constitution_markdown=original,
                )
                first = execute(root, "constitution", 0, session, proposal, opencode_observed=True)
                revision = first["revision"]
                assert type(revision) is int
                path = root / "specs" / "decisions.md"
                fenced = path.read_bytes()
                (decision,) = read_project_decisions(fenced)
                prefix, _, panel = fenced.partition(b"<details>\n")
                _, _, suffix = panel.partition(b"\n</details>")
                payload = json.dumps(decision["decision"], ensure_ascii=False).encode()
                hidden = prefix + b"<!-- evospec-constitution: " + payload + b" -->" + suffix
                store = ContinuityPersistence(root)
                state = store.load()
                assert state is not None
                state["documents"]["specs/decisions.md"] = sha256(hidden).hexdigest()
                _ = path.write_bytes(hidden)
                _ = (root / ".evospec" / "continuity.json").write_text(json.dumps(state), encoding="utf-8")
                if refreshed:
                    revision = self.call(root, "upgrade_markdown", revision)["revision"]
                    self.assertEqual(path.read_bytes(), fenced)

                snapshot = _tree_snapshot(root)
                with self.assertRaises(ContinuityError) as overflow:
                    execute(root, "constitution", revision, session, {
                        "decision_phase": "preview", "constitution_markdown": "\x01" * 48_000,
                        "supersedes": decision["id"],
                    })
                self.assertEqual(overflow.exception.code, "LIMIT_EXCEEDED")
                self.assertIn("serialized decision history", str(overflow.exception))
                self.assertEqual(_tree_snapshot(root), snapshot)

                amended = "# Amended agreement\n\n" + "\x01" * 42_000
                proposal = self.scoped_record_data(
                    root, revision, session, "amendment", "constitution",
                    constitution_markdown=amended, supersedes=decision["id"],
                )
                result = execute(root, "constitution", revision, session, proposal, opencode_observed=True)
                self.assertEqual(result["revision"], revision + 1)
                self.assertEqual(result["constitution_version"], 2)
                history = path.read_bytes()
                self.assertEqual(b"<!-- evospec-constitution:" in history, not refreshed)
                self.assertLess(len(history), 512 * 1024)
                archived, current = read_project_decisions(history)
                self.assertEqual(archived, decision)
                self.assertEqual(read_constitution_decision(current), (amended, None))

    def test_current_task_progress_refresh_preserves_closed_history_plan_and_manual_marks(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            plan = "Write the draft before restart.\n\nVerify by reading the recovered draft."
            created = self.call(root, "specify", 0, data={
                "title": "Recover the draft", "outcome": "An operator can read the recovered draft.",
                "criteria": [{
                    "description": "Store the draft.", "check_kind": "artifact-present", "check_target": "draft.txt",
                }],
                "tasks": [{"title": "Save the draft", "description": "Preserve this **authored** instruction.", "criteria": [0]}],
                "plan": plan,
            })
            feature = _selected_feature(created)
            task, criterion = feature["tasks"][0], feature["criteria"][0]
            _ = (root / "draft.txt").write_text("Example", encoding="utf-8")
            attempted = self.report_success(root, created, task)
            verified = self.call(root, "verify", attempted["revision"], data={
                "task_id": task["id"], "criterion_id": criterion["id"],
                "check_kind": "artifact-present", "check_target": "draft.txt",
            })
            accepted = self.accept_feature(root, verified)
            closed = self.close_accepted(root, accepted)
            directory = root / "specs" / feature["directory"]
            plan_path, tasks_path = directory / "plan.md", directory / "tasks.md"
            plan_before = plan_path.read_bytes()
            authored_plan = plan.encode()
            self.assertIn(authored_plan, plan_before)
            start, end = b"<!-- evospec-generated:start -->", b"<!-- evospec-generated:end -->"
            old_detail = (
                f"Verified at revision {verified['revision']}: [Store the draft.](spec.md#{criterion['id']})"
            ).encode()
            new_detail = (
                "- AC01"
                " — Verified — artifact found (`draft.txt`)."
            ).encode()
            old = tasks_path.read_bytes().replace(new_detail, old_detail).replace(
                end, f"- [x] `{task['id']}`\n".encode() + end,
            ).replace(
                b"<!-- evospec-notes:start -->\n", b"<!-- evospec-notes:start -->\nA **human** note.\n",
            )
            self.assertTrue(old.startswith(b"# Tasks: Recover the draft\n"))
            self.assertIn(old_detail + b"\n", old)
            # Recreate the previous placement after the definitions, with an admitted manual mark.
            title, generated = old.split(start)
            block, body = generated.split(end)
            notes = b"<!-- evospec-notes:start -->"
            old = title + body.replace(notes, start + block + end + b"\n\n" + notes)
            self.assertGreater(old.index(start), old.index(b"## Tasks"))
            authored_before, generated = old.split(start)
            _, authored_after = generated.split(end)
            store = ContinuityPersistence(root)
            old_state = store.load()
            assert old_state is not None
            relative = tasks_path.relative_to(root).as_posix()
            old_state["documents"][relative] = sha256(old).hexdigest()
            _ = tasks_path.write_bytes(old)
            _ = (root / ".evospec" / "continuity.json").write_text(json.dumps(old_state), encoding="utf-8")

            refreshed = self.call(root, "upgrade_markdown", closed["revision"])
            self.assertEqual(_selected_feature(refreshed)["status"], "CLOSED")
            self.assertEqual(refreshed["revision"], closed["revision"] + 1)
            current = tasks_path.read_bytes()
            before, generated = current.split(start)
            generated, after = generated.split(end)
            self.assertLess(current.index(start), current.index(b"## Tasks"))
            self.assertEqual(before[:-1] + after[1:], authored_before + authored_after)
            self.assertEqual(plan_path.read_bytes(), plan_before)
            self.assertIn(new_detail, generated)
            self.assertIn(f"<!-- evospec-manual-progress: {task['id']} -->".encode(), generated)
            self.assertIn(b"Feature acceptance and closure recorded.", generated)
            expected = {
                **old_state, "revision": refreshed["revision"],
                "documents": {**old_state["documents"], relative: sha256(current).hexdigest()},
            }
            self.assertEqual(store.load(), expected)
            snapshot = _tree_snapshot(root)
            self.assertEqual(self.call(root, "upgrade_markdown", refreshed["revision"])["revision"], refreshed["revision"])
            self.assertEqual(_tree_snapshot(root), snapshot)

    def test_exact_limit_legacy_index_keeps_admitted_bytes_while_upgrading_plan(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            title = "Organize draft recovery"
            plan_text = b"Persist the draft before testing recovery."
            created = self.call(root, "specify", 0, data={
                **spec_request(title), "plan": plan_text.decode(),
            })
            feature = _selected_feature(created)
            feature_id, folder = feature["id"], feature["directory"]
            index_relative, plan_relative = "specs/README.md", f"specs/{folder}/plan.md"
            index, plan = root / index_relative, root / plan_relative
            legacy_index = (
                "<!-- evospec-index:start -->\n## EvoSpec Feature specifications\n\n"
                f"- [{title}]({folder}/spec.md) — `{feature_id}` — OPEN\n"
                "<!-- evospec-index:end -->\n\n"
            ).encode()
            original = legacy_index + b"n" * (512 * 1024 - len(legacy_index) - 1) + b"\n"
            old_plan = plan.read_bytes().replace(f"# Plan: {title}".encode(), f"# Plan for `{feature_id}`".encode())
            store = ContinuityPersistence(root)
            state = store.load()
            assert state is not None
            for relative, content in ((index_relative, original), (plan_relative, old_plan)):
                _ = (root / relative).write_bytes(content)
                state["documents"][relative] = sha256(content).hexdigest()
            _ = (root / ".evospec/continuity.json").write_text(json.dumps(state), encoding="utf-8")

            operations = TrackReplacements()
            upgraded = self.call(root, "upgrade_markdown", created["revision"], operations=operations)
            self.assertEqual(upgraded["revision"], created["revision"] + 1)
            self.assertEqual(index.read_bytes(), original)
            targets = {path.relative_to(root.resolve()).as_posix() for path in operations.targets}
            self.assertNotIn(index_relative, targets)
            self.assertIn(plan_relative, targets)
            self.assertTrue(plan.read_bytes().startswith(f"# Plan: {title}\n".encode()))
            self.assertIn(plan_text, plan.read_bytes())
            final = store.load()
            assert final is not None
            self.assertEqual(final["documents"][index_relative], state["documents"][index_relative])
            snapshot = _tree_snapshot(root)
            self.assertEqual(self.call(root, "upgrade_markdown", upgraded["revision"])["revision"], upgraded["revision"])
            self.assertEqual(_tree_snapshot(root), snapshot)

    def test_legacy_task_progress_links_only_to_existing_task_anchors(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            created = self.call(root, "specify", 0, data={
                **spec_request("Legacy Task destinations"), "increments": [],
                "tasks": [
                    {"title": "Save draft", "criteria": [0]},
                    {"title": "Publish draft", "criteria": [0], "depends_on": [0]},
                    {"title": "Audit draft", "criteria": [0]},
                ],
            })
            feature = _selected_feature(created)
            legacy, dependent, anchored = feature["tasks"]
            relative = f"specs/{feature['directory']}/tasks.md"
            document = root / relative
            original = document.read_text(encoding="utf-8")
            start, end = "<!-- evospec-generated:start -->", "<!-- evospec-generated:end -->"
            before, _, rest = original.partition(start)
            _, _, after = rest.partition(end)
            heading = f"### `{legacy['id']}` — Save draft"
            edited = (before + after).replace(f'### <a name="{legacy["id"]}"></a> Save draft', heading)
            self.assertIn(heading, edited)
            _ = document.write_bytes(edited.encode())

            begun = self.call(root, "implement", created["revision"], data={"phase": "begin", "task_id": legacy["id"]})
            blocked = self.call(root, "implement", begun["revision"], data={
                "phase": "report", "task_id": legacy["id"], "result": "BLOCKED", "report": "No draft available.",
            })
            rendered = document.read_text(encoding="utf-8")
            self.assertIn(heading, rendered)
            self.assertIn("- [ ] T001 Save draft — Blocked.", rendered)
            self.assertIn("[T002] Publish draft — Waiting for T001.", rendered)
            self.assertIn(f"[T002]: #{dependent['id']}", rendered)
            self.assertNotIn(f"](#{legacy['id']})", rendered)

            annotated = rendered.replace(
                end, f"- [x] `{legacy['id']}`\n- [x] `{anchored['id']}`\n{end}",
            )
            _ = document.write_bytes(annotated.encode())
            reported = self.report_success(root, blocked, anchored)
            rendered = document.read_text(encoding="utf-8")
            self.assertIn("Previously marked by hand (not evidence):", rendered)
            self.assertIn(f"- T001 <!-- evospec-manual-progress: {legacy['id']} -->", rendered)
            self.assertIn(
                f"- T003 <!-- evospec-manual-progress: {anchored['id']} -->", rendered,
            )
            self.assertNotIn(f"](#{legacy['id']})", rendered)
            self.assertEqual([item["status"] for item in _selected_feature(reported)["tasks"]], ["BLOCKED", "READY", "REPORTED"])

    def test_exact_limit_task_progress_preserves_quoted_navigation_and_legacy_marks(self) -> None:
        for checked in (False, True):
            with self.subTest(checked=checked), self._temp() as temporary:
                root = Path(temporary)
                created = self.call(root, "specify", 0, data={
                    **spec_request("Full Task document"), "increments": [],
                    "tasks": [{"title": "Report the work", "criteria": [0]}],
                })
                feature = _selected_feature(created)
                task = feature["tasks"][0]
                criterion = feature["criteria"][0]["id"]
                relative = f"specs/{feature['directory']}/tasks.md"
                document = root / relative
                prose = (
                    "Keep the human note." if checked
                    else "[Feature specification](spec.md) · [Progress](#evospec-progress)"
                )
                note_start, note_end = "<!-- evospec-notes:start -->\n", "\n<!-- evospec-notes:end -->"
                prefix = (
                    f"# Tasks for `{feature['id']}`\n\n<!-- evospec-feature: {feature['id']} -->\n\n"
                    f"{note_start}{prose}\n"
                )
                suffix = (
                    f"{note_end}\n\n## Tasks\n\n### `{task['id']}` — Report the work\n"
                    f"- Increment: `none`\n- Criteria: `{criterion}`\n- Depends on: none\n- Description:\n"
                )
                if checked:
                    suffix += (
                        f"\n<!-- evospec-generated:start -->\n- [x] `{task['id']}` — READY\n"
                        "<!-- evospec-generated:end -->\n"
                    )
                padding = "n" * (512 * 1024 - len((prefix + suffix).encode("utf-8")))
                original = (prefix + padding + suffix).encode("utf-8")
                _ = document.write_bytes(original)
                store = ContinuityPersistence(root)
                state = store.load()
                assert state is not None
                state["documents"][relative] = sha256(original).hexdigest()
                spec = document.with_name("spec.md")
                legacy_spec = spec.read_bytes().replace(b"<!-- evospec-kind: FEATURE -->", b"## Kind\n\n- Kind: `FEATURE`")
                legacy_spec += b"\n## Increments (optional Slices)\n\n_No increments; Tasks belong directly to this Feature._\n"
                _ = spec.write_bytes(legacy_spec)
                spec_relative = spec.relative_to(root).as_posix()
                state["documents"][spec_relative] = sha256(legacy_spec).hexdigest()
                _ = (root / ".evospec/continuity.json").write_text(json.dumps(state), encoding="utf-8")

                operations = TrackReplacements()
                upgraded = self.call(root, "upgrade_markdown", created["revision"], operations=operations)
                self.assertEqual(upgraded["revision"], created["revision"] + 1)
                self.assertEqual(document.read_bytes(), original)
                self.assertNotIn(relative, {p.relative_to(root.resolve()).as_posix() for p in operations.targets})
                self.assertIn(b"<!-- evospec-kind: FEATURE -->", spec.read_bytes())
                upgraded_state = store.load()
                assert upgraded_state is not None
                self.assertEqual(upgraded_state["documents"][relative], state["documents"][relative])
                original_tree = _tree_snapshot(root)
                self.assertEqual(self.call(root, "upgrade_markdown", upgraded["revision"])["revision"], upgraded["revision"])
                self.assertEqual(_tree_snapshot(root), original_tree)

                result = self.report_success(root, upgraded, task)
                saved = store.load()
                assert saved is not None
                self.assertIsNone(saved["execution"])
                self.assertEqual(_selected_feature(result)["tasks"][0]["status"], "REPORTED")
                actual = document.read_bytes()
                self.assertLessEqual(len(actual), 512 * 1024)
                self.assertIn(f"{note_start}{prose}\n{padding}{note_end}".encode("utf-8"), actual)
                if checked:
                    self.assertIn(f"- [x] `{task['id']}`\n".encode(), actual)
                    self.assertNotIn(" — READY".encode("utf-8"), actual)
                    compact = execute(root, "status", None, "ses_ac0_primary_123", compact=True)
                    projected = cast(dict[str, object], compact["feature"])
                    (task_view,) = cast(list[dict[str, object]], projected["tasks"])
                    self.assertIs(task_view.get("markdown_checked"), True)

    def test_live_markdown_tracks_committed_evidence_without_trusting_checkmarks(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            created = self.call(root, "specify", 0, data={
                "title": "Restore a saved draft",
                "outcome": "Editors recover the last saved draft after restart.",
                "criteria": [
                    {"description": "Keep the draft on disk.", "check_kind": "artifact-present", "check_target": "draft.txt"},
                    {"description": "Make recovery feedback clear.", "check_kind": "review", "check_target": "recovery message"},
                ],
                "tasks": [
                    {"title": "Save the draft", "criteria": [0]},
                    {"title": "Explain recovery", "criteria": [1], "depends_on": [0]},
                    {"title": "Exercise recovery", "criteria": [0], "depends_on": [0]},
                ],
                "plan": (
                    "## Approach\n\nSave the draft locally. The editor reads it at startup.\n\n"
                    "## Sequence and verification\n\n"
                    "1. Write the draft before testing startup. Check that the file exists.\n"
                    "2. Show the recovery message. Review whether it identifies the recovered draft."
                ),
            })
            feature = _selected_feature(created)
            first, second, third = feature["tasks"]
            saved, feedback = feature["criteria"]
            document = root / "specs" / feature["directory"] / "tasks.md"

            def snapshot(tasks: int, criteria: int) -> str:
                text = document.read_text(encoding="utf-8")
                self.assertIn(f"{tasks} of 3 tasks complete;", text)
                self.assertIn(f"{criteria} of 2 criteria verified or review accepted.", text)
                return text

            initial = snapshot(0, 0)
            overview, definitions = initial.split("## Tasks\n", 1)
            self.assertIn("0 of 3 tasks complete", "\n".join(overview.splitlines()[:10]))
            self.assertEqual(overview.count("- [ ] [AC01]"), 1)
            self.assertIn(f"[AC01]: spec.md#{saved['id']}", overview)
            self.assertIn(f"[T001]: #{first['id']}", overview)
            self.assertIn(f'<a name="{first["id"]}"></a>', definitions)
            self.assertNotIn(first["id"], overview.split("### Acceptance")[0])
            first_label = "[T001] Save the draft"
            saved_label = "[AC01] Keep the draft on disk."
            self.assertIn(f"- [ ] {first_label} — Ready.", initial)
            reported = self.report_success(root, created, first)
            text = snapshot(0, 0)
            self.assertIn(f"- [ ] {first_label} — Reported.", text)
            forged = text.replace(f"- [ ] {first_label}", f"- [x] {first_label}").replace(
                f"- [ ] {saved_label}", f"- [x] {saved_label}",
            )
            self.assertNotEqual(forged, text)
            _ = document.write_text(forged, encoding="utf-8")
            before = _tree_snapshot(root)
            current = self.call(root, "status", None)
            self.assertEqual(_selected_feature(current)["tasks"][0]["status"], "REPORTED")
            self.assertIs(_selected_feature(current)["tasks"][0].get("markdown_checked"), False)
            with self.assertRaises(ContinuityError) as refused:
                self.accept_feature(root, current)
            self.assertEqual(refused.exception.code, "ACCEPTANCE_BLOCKED")
            self.assertEqual(_tree_snapshot(root), before)

            _ = (root / "draft.txt").write_text("A saved draft.", encoding="utf-8")
            verified = self.call(root, "verify", reported["revision"], data={
                "task_id": first["id"], "criterion_id": saved["id"],
                "check_kind": "artifact-present", "check_target": saved["check_target"],
            })
            text = snapshot(1, 1)
            self.assertIn(f"- [x] {first_label} — Complete.", text)
            self.assertIn(f"- [x] {saved_label} — Verified", text)
            self.assertNotIn("Previously marked by hand", text)
            review_task = self.report_success(root, verified, second)
            pending = self.call(root, "verify", review_task["revision"], data={
                "task_id": second["id"], "criterion_id": feedback["id"], "check_kind": "review",
                "check_target": feedback["check_target"], "report": "Recovery text names the saved draft.",
            })
            self.assertIn("— Review pending", snapshot(1, 1))
            self.assertIn("Review pending: [AC02]", snapshot(1, 1))
            self.assertIn("1 awaiting review", snapshot(1, 1))
            reference = _criterion_check(_selected_feature(pending)["criteria"][1]).get("evidence_ref")
            assert isinstance(reference, str)
            reviewed = self.observed_review(root, pending["revision"], "fixture-review-verdict", {
                "feature_id": feature["id"], "criterion_id": feedback["id"], "evidence_ref": reference,
                "decision": "ACCEPTED",
            })
            self.assertIn("— Review accepted", snapshot(2, 2))
            self.assertIsNone(_selected_feature(reviewed)["acceptance"])

            begun = self.call(root, "implement", reviewed["revision"], data={"phase": "begin", "task_id": third["id"]})
            self.assertIn("Execution outcome not yet recorded", snapshot(2, 2))
            blocked = self.call(root, "implement", begun["revision"], data={
                "phase": "report", "task_id": third["id"], "result": "BLOCKED",
                "report": "Fixture-only diagnostic, not safe for automatic projection.",
            })
            text = snapshot(2, 2)
            self.assertIn("reported a blocker. Read Core status before resuming.", text)
            self.assertNotIn("Fixture-only diagnostic", text)
            changed = self.call(root, "change", blocked["revision"], data={
                "feature_id": feature["id"],
                "criteria": [{"id": feedback["id"], "description": "Name the draft and state when it was saved."}],
            })
            self.assertIn("[AC02] Name the draft and state when it was saved.", snapshot(1, 1))
            self.assertIsNone(_selected_feature(changed)["acceptance"])
            self.assertIn(reference, json.dumps(ContinuityPersistence(root).load()))

    def test_open_outcome_change_refreshes_task_progress_and_declares_clarify_effect(self) -> None:
        for clarify in (False, True):
            with self.subTest(clarify=clarify), self._temp() as temporary:
                root = Path(temporary)
                created = self.call(root, "specify", 0, data={
                    **spec_request("Verified open Feature"), "increments": [],
                    "tasks": [{"title": "Deliver the original outcome", "criteria": [0]}],
                })
                feature = _selected_feature(created)
                task = feature["tasks"][0]
                reported = self.report_success(root, created, task)
                verified = self.record_check(root, reported["revision"], task, feature["criteria"][0])
                folder = root / "specs" / feature["directory"]
                document = folder / "tasks.md"
                self.assertIn("— Complete.", document.read_text(encoding="utf-8"))
                store = ContinuityPersistence(root)
                before = store.load()
                assert before is not None
                revised_outcome = "Deliver a different, broader outcome."
                if clarify:
                    spec = folder / "spec.md"
                    _ = spec.write_text(
                        spec.read_text(encoding="utf-8").replace(feature["outcome"], revised_outcome),
                        encoding="utf-8",
                    )
                    session = "ses_ac0_primary_123"
                    amended = {
                        "decision_scope": "FEATURE", "feature_id": feature["id"],
                        "question": "What is the agreed direction?", "decision": revised_outcome,
                    }
                    snapshot = _tree_snapshot(root)
                    proposal = execute(root, "clarify", verified["revision"], session, {
                        **amended, "decision_phase": "preview",
                    })
                    approval = cast(dict[str, object], proposal["decision_proposal"])
                    targets = set(cast(list[str], approval["target_paths"]))
                    self.assertEqual(targets, {
                        ".evospec/continuity.json", *(path.relative_to(root).as_posix()
                        for path in (spec, document, folder / "decisions.md")),
                    })
                    self.assertEqual(_tree_snapshot(root), snapshot)
                    operations = TrackReplacements()
                    _ = execute(root, "clarify", verified["revision"], session, {
                        **amended, "decision_phase": "apply",
                        "decision_observation": {"message_id": "definition-change", "binding": approval["binding"]},
                    }, operations, opencode_observed=True)
                    # The authored spec is admitted at its observed bytes, so Core need not replace it.
                    self.assertEqual(
                        {path.relative_to(root.resolve()).as_posix() for path in operations.targets},
                        targets - {spec.relative_to(root).as_posix()},
                    )
                else:
                    _ = self.call(root, "change", verified["revision"], data={
                        "feature_id": feature["id"], "outcome": revised_outcome,
                    })

                result = self.call(root, "status", None)
                current = _selected_feature(result)
                self.assertEqual(current["status"], "OPEN")
                self.assertEqual(current["cycle"], 1)
                self.assertEqual(current["tasks"][0]["status"], "REPORTED")
                self.assertEqual(_document_changes(result)["generated"], [])
                after = store.load()
                assert after is not None
                self.assertEqual(after["checks"], before["checks"])
                rendered = document.read_text(encoding="utf-8")
                self.assertNotIn("— Complete.", rendered)
                self.assertIn("Reported.", rendered)
                self.assertIn("Evidence pending:", rendered)

    def test_large_shared_evidence_projection_does_not_strand_report_checkpoint(self) -> None:
        for layout in ("detailed", "compact", "no-room"):
            with self.subTest(layout=layout), self._temp() as temporary:
                root = Path(temporary)
                created = self.call(root, "specify", 0, data={
                    "title": "Many shared checks", "outcome": "Report work without copying repeated evidence.",
                    "criteria": [
                        {"description": f"Check {i}: " + "a" * 140, "check_kind": "artifact-present", "check_target": "result.txt"}
                        for i in range(60)
                    ],
                    "tasks": [{"title": f"Task {i}", "criteria": list(range(60))} for i in range(100)],
                })
                feature = _selected_feature(created)
                tasks = feature["tasks"]
                first = self.report_success(root, created, tasks[0])
                _ = self.call(root, "implement", first["revision"], data={"phase": "begin", "task_id": tasks[-1]["id"]})
                store = ContinuityPersistence(root)
                state = store.load()
                assert state is not None
                metadata = state.get("identity_metadata")
                assert metadata is not None
                template, checkpoint = state["attempts"]
                checkpoint["started_revision"] = 200
                state["revision"] = 200
                # Reuse the shape of the real report; only the final attempt runs through report.
                for index, task in enumerate(tasks[1:-1], 1):
                    task_id = task["id"]
                    state["task_states"][task_id]["attempts"] = 1
                    state["attempts"].insert(-1, {
                        **template,
                        "task_id": task_id,
                        "task_digest": metadata[task_id]["digest"],
                        "started_revision": 2 * index + 2,
                        "reported_revision": 2 * index + 3,
                        "evidence_ref": f"session:{template['session_id']}:task:{task_id}:attempt:1",
                    })
                relative = f"specs/{feature['directory']}/tasks.md"
                document = root / relative
                note = b""
                if layout != "detailed":
                    original = document.read_bytes()
                    if layout == "no-room":
                        begin = original.index(b"<!-- evospec-generated:start -->")
                        end = original.index(b"<!-- evospec-generated:end -->") + len(b"<!-- evospec-generated:end -->")
                        original = original[:begin] + original[end:]
                    marker = b"<!-- evospec-notes:start -->\n"
                    room = 1024 if layout == "compact" else 1
                    note = b"n" * (512 * 1024 - len(original) - room) + b"\n"
                    text = original.replace(marker, marker + note, 1)
                    _ = document.write_bytes(text)
                    state["documents"][relative] = sha256(text).hexdigest()
                _ = (root / ".evospec/continuity.json").write_text(json.dumps(state), encoding="utf-8")
                result = self.call(root, "implement", 200, data={
                    "phase": "report", "task_id": tasks[-1]["id"], "result": "SUCCEEDED", "report": "Work reported.",
                })
                saved = store.load()
                assert saved is not None
                self.assertIsNone(saved["execution"])
                self.assertEqual(saved["attempts"][-1].get("reported_revision"), result["revision"])
                self.assertEqual(_selected_feature(result)["tasks"][-1]["status"], "REPORTED")
                rendered = document.read_bytes()
                self.assertLessEqual(len(rendered), 512 * 1024)
                if layout == "no-room":
                    self.assertIn(note, rendered)
                    self.assertNotIn(b"(#evospec-progress)", rendered)
                    self.assertNotIn(b"Feature acceptance and closure recorded.", rendered)
                elif layout == "compact":
                    self.assertIn(b"100 reported but not complete.", rendered)
                    self.assertIn(b"See Core status for pending evidence and task details.", rendered)
                    self.assertIn(note, rendered)
                else:
                    self.assertIn(b"57 more need verification or review.", rendered)
                    self.assertEqual(rendered.count(b"Evidence pending:"), 300)

    def test_schema_one_legacy_fixture_upgrade_preserves_history_and_checkpoint(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            first = self.call(root, "specify", 0, data={
                **spec_request("Closed legacy Feature"),
                "increments": [],
                "tasks": [{"title": "Complete first Feature", "criteria": [0]}],
                "plan": "",
            })
            feature = _selected_feature(first)
            task, criterion = feature["tasks"][0], feature["criteria"][0]
            reported = self.report_success(root, first, task)
            verified = self.record_check(
                root, reported["revision"], task, criterion,
            )
            accepted = self.accept_feature(root, verified)
            closed = self.close_accepted(root, accepted)
            second = self.call(root, "specify", closed["revision"], data={
                **spec_request("Checkpointed legacy Feature"),
                "increments": [],
                "tasks": [{"title": "Continue second Feature", "criteria": [0]}],
                "plan": "",
            })
            second_feature = _selected_feature(second)
            checkpointed = self.call(root, "implement", second["revision"], data={
                "task_id": second_feature["tasks"][0]["id"],
                "phase": "begin",
                "report": "Preserve this checkpoint through the fixture upgrade.",
            })
            self.assertEqual(
                _execution(checkpointed)["task_id"],
                second_feature["tasks"][0]["id"],
            )
            legacy = _rewrite_as_legacy_fixture(root)
            legacy_checks = json.loads(json.dumps(legacy["checks"]))
            legacy_attempts = json.loads(json.dumps(legacy["attempts"]))
            legacy_execution = json.loads(json.dumps(legacy["execution"]))
            legacy_closures = json.loads(json.dumps(legacy["closures"]))
            revision = legacy["revision"]

            before_blocked_write = {
                path.relative_to(root): path.read_bytes()
                for path in root.rglob("*") if path.is_file()
            }
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "plan", revision, data={"plan": "not a legacy write"})
            self.assertEqual(raised.exception.code, "UPGRADE_REQUIRED")
            self.assertEqual(before_blocked_write, {
                path.relative_to(root): path.read_bytes()
                for path in root.rglob("*") if path.is_file()
            })

            upgraded = _continuity_view(execute(
                root, "upgrade_markdown", revision, "ses_ac0_primary_123",
            ))
            self.assertEqual(upgraded["revision"], revision + 1)
            saved = json.loads(
                (root / ".evospec" / "continuity.json").read_text(encoding="utf-8"),
            )
            self.assertEqual(saved["checks"], legacy_checks)
            self.assertEqual(saved["attempts"], legacy_attempts)
            self.assertEqual(saved["execution"], legacy_execution)
            self.assertEqual(saved["closures"], legacy_closures)
            upgraded_features = _features(upgraded)
            first_after = next(
                item for item in upgraded_features
                if item["id"] == feature["id"]
            )
            second_after = next(
                item for item in upgraded_features
                if item["id"] == second_feature["id"]
            )
            self.assertEqual(first_after["status"], "CLOSED")
            self.assertEqual(len(first_after["closure_history"]), 1)
            self.assertEqual(second_after["tasks"][0]["status"], "OUTCOME_UNKNOWN")
            legacy_check = _criterion_check(first_after["criteria"][0])
            self.assertFalse(legacy_check["fresh"])
            self.assertTrue(_historical_passed(legacy_check))
            self.assertEqual(_stale_reason(legacy_check), "task_changed")
            for path in (root / "specs").glob("*/*.md"):
                self.assertNotIn(b"<!-- evospec-data:start -->", path.read_bytes())

    def test_legacy_upgrade_refuses_dirty_or_mixed_markdown_sources(self) -> None:
        for source_kind in ("dirty", "mixed"):
            with self.subTest(source_kind=source_kind), self._temp() as temporary:
                root = ContinuityPersistence(Path(temporary)).root
                initial = self.call(root, "specify", 0, data={
                    **spec_request("Legacy safety"),
                    "increments": [],
                    "tasks": [{"title": "One task", "criteria": [0]}],
                    "plan": "",
                })
                feature = _selected_feature(initial)
                legacy = _rewrite_as_legacy_fixture(root)
                spec_path = root / "specs" / feature["directory"] / "spec.md"
                if source_kind == "dirty":
                    spec_path.write_text(
                        spec_path.read_text(encoding="utf-8") + "\nConcurrent note.\n",
                        encoding="utf-8",
                    )
                else:
                    from evospec.continuity_documents import render_document

                    parsed = parse_all_documents(root, legacy, feature["id"])
                    spec = parsed.get("spec")
                    if not _record(spec):
                        raise AssertionError("expected parsed legacy Feature document")
                    content = render_document(
                        "spec", spec, legacy, feature["id"], spec,
                    ).encode("utf-8")
                    spec_path.write_bytes(content)
                    relative = PurePosixPath(
                        "specs", feature["directory"], "spec.md",
                    ).as_posix()
                    legacy["documents"][relative] = sha256(content).hexdigest()
                    (root / ".evospec" / "continuity.json").write_text(
                        json.dumps(
                            legacy, ensure_ascii=False, sort_keys=True,
                            separators=(",", ":"),
                        ),
                        encoding="utf-8",
                    )
                before = {
                    path.relative_to(root): path.read_bytes()
                    for path in root.rglob("*") if path.is_file()
                }
                with self.assertRaises(ContinuityError) as raised:
                    self.call(root, "upgrade_markdown", initial["revision"])
                self.assertEqual(
                    raised.exception.code,
                    "DOCUMENT_DIVERGED" if source_kind == "dirty" else "UPGRADE_UNSAFE",
                )
                self.assertEqual(before, {
                    path.relative_to(root): path.read_bytes()
                    for path in root.rglob("*") if path.is_file()
                })

    def test_reconcile_read_set_race_stops_before_replacing_any_document(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            first = self.call(root, "specify", 0, data={
                **spec_request("Selected Feature"),
                "increments": [],
                "tasks": [{"title": "Selected Task", "criteria": [0]}],
                "plan": "",
            })
            first_feature = _selected_feature(first)
            second = self.call(root, "specify", first["revision"], data={
                **spec_request("Concurrent Feature"),
                "increments": [],
                "tasks": [{"title": "Other Task", "criteria": [0]}],
                "plan": "",
            })
            selected_spec = root / "specs" / first_feature["directory"] / "spec.md"
            selected_original = selected_spec.read_text(encoding="utf-8")
            selected_spec.write_text(
                selected_original.replace(
                    "Deliver the complete user-visible outcome.",
                    "Adopt this human-authored outcome.",
                ),
                encoding="utf-8",
            )
            other_feature = _selected_feature(second)
            other_spec = root / "specs" / other_feature["directory"] / "spec.md"
            raced_content = "Concurrent editor update; preserve this text.\n"
            other_original = other_spec.read_bytes()
            operations = EditOnJournalReplace(selected_spec, raced_content)
            before_revision = second["revision"]
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "change", before_revision, data={
                    "feature_id": first_feature["id"],
                }, operations=operations)
            self.assertEqual(raised.exception.code, "DOCUMENT_DIVERGED")
            self.assertTrue(operations.edited)
            self.assertEqual(selected_spec.read_text(encoding="utf-8"), raced_content)
            self.assertEqual(other_spec.read_bytes(), other_original)
            state = json.loads(
                (root / ".evospec" / "continuity.json").read_text(encoding="utf-8"),
            )
            self.assertEqual(state["revision"], before_revision)
            self.assertIsNotNone(state["pending"])

    def test_reconcile_ignores_unrelated_feature_drift_in_both_edit_orders(self) -> None:
        for unrelated_first in (True, False):
            with self.subTest(unrelated_first=unrelated_first), self._temp() as temporary:
                root = ContinuityPersistence(Path(temporary)).root
                first = self.call(root, "specify", 0, data={
                    **spec_request("Selected Feature"),
                    "increments": [],
                    "tasks": [{"title": "Selected Task", "criteria": [0]}],
                    "plan": "",
                })
                selected = _selected_feature(first)
                second = self.call(root, "specify", first["revision"], data={
                    **spec_request("Unrelated Feature"),
                    "increments": [],
                    "tasks": [{"title": "Unrelated Task", "criteria": [0]}],
                    "plan": "",
                })
                unrelated = _selected_feature(second)
                selected_ids = _stable_feature_ids(selected)
                unrelated_ids = _stable_feature_ids(unrelated)
                selected_spec = root / "specs" / selected["directory"] / "spec.md"
                unrelated_spec = root / "specs" / unrelated["directory"] / "spec.md"
                readme = root / "specs" / "README.md"
                selected_original = selected_spec.read_text(encoding="utf-8")
                unrelated_original = unrelated_spec.read_text(encoding="utf-8")
                index_original = readme.read_text(encoding="utf-8")
                self.assertIn(f"`{selected['id']}`", index_original)
                unrelated_row = next(
                    line for line in index_original.split("\n- ")
                    if f"`{unrelated['id']}`" in line
                )

                def edit_selected() -> None:
                    selected_spec.write_text(
                        selected_original.replace(
                            f"# {selected['title']}",
                            "# Selected Feature with a human title",
                        ).replace(
                            "Deliver the complete user-visible outcome.",
                            "Adopt only this selected Feature's human outcome.",
                        ),
                        encoding="utf-8",
                    )

                def edit_unrelated() -> None:
                    unrelated_spec.write_text(
                        unrelated_original.replace(
                            f"# {unrelated['title']}",
                            "# Unrelated human title",
                        ),
                        encoding="utf-8",
                    )
                    readme.write_text(
                        index_original.replace(
                            unrelated_row,
                            unrelated_row.replace(
                                f"[{unrelated['title']}]",
                                "[Unrelated human title]",
                            ),
                        ),
                        encoding="utf-8",
                    )

                if unrelated_first:
                    edit_unrelated()
                    edit_selected()
                else:
                    edit_selected()
                    edit_unrelated()
                unrelated_bytes = unrelated_spec.read_bytes()
                unrelated_row_bytes = next(
                    line.encode("utf-8")
                    for line in readme.read_text(encoding="utf-8").split("\n- ")
                    if f"`{unrelated['id']}`" in line
                )

                proposed = self.call(root, "status", None)
                self.assertIsNone(proposed["status"])
                reconciled = self.call(root, "change", proposed["revision"], data={
                    "feature_id": selected["id"],
                })
                self.assertEqual(reconciled["revision"], proposed["revision"] + 1)
                self.assertEqual(
                    reconciled["status"], None,
                    "unrelated valid Markdown must not withhold usable Feature projections",
                )
                self.assertEqual(_selected_feature(reconciled)["id"], unrelated["id"])
                self.assertEqual(len(_features(reconciled)), 2)
                selected_after_first = selected_spec.read_text(encoding="utf-8")
                self.assertIn("# Selected Feature with a human title", selected_after_first)
                self.assertIn("Adopt only this selected Feature's human outcome.", selected_after_first)
                accepted_state = ContinuityPersistence(root).load()
                if accepted_state is None:
                    self.fail("expected first reconciliation revision to be committed")
                selected_path = f"specs/{selected['directory']}/spec.md"
                parsed_selected = parse_all_documents(
                    root, accepted_state, selected["id"],
                )
                parsed_semantic_digests = parsed_selected.get("semantic_digests")
                accepted_semantic_digests = accepted_state.get("semantic_digests")
                if (
                    not _digest_map(parsed_semantic_digests)
                    or not _digest_map(accepted_semantic_digests)
                ):
                    self.fail("expected typed semantic digests for the accepted Feature")
                self.assertEqual(
                    accepted_state["documents"][selected_path],
                    sha256(selected_spec.read_bytes()).hexdigest(),
                )
                self.assertEqual(
                    accepted_semantic_digests[selected_path],
                    parsed_semantic_digests[selected_path],
                )
                self.assertEqual(unrelated_spec.read_bytes(), unrelated_bytes)
                self.assertEqual(
                    next(
                        line.encode("utf-8")
                        for line in readme.read_text(encoding="utf-8").split("\n- ")
                        if f"`{unrelated['id']}`" in line
                    ),
                    unrelated_row_bytes,
                )
                after_rows = readme.read_text(encoding="utf-8").split("\n- ")
                self.assertEqual(
                    [line for line in after_rows if f"`{unrelated['id']}`" in line],
                    [unrelated_row.replace(
                        f"[{unrelated['title']}]",
                        "[Unrelated human title]",
                    )],
                )
                after_status = self.call(root, "status", None)
                self.assertEqual(
                    after_status["status"], None,
                )
                self.assertEqual(
                    _document_changes(after_status)["semantic"],
                    [f"specs/{unrelated['directory']}/spec.md"],
                )
                self.assertEqual(unrelated_spec.read_bytes(), unrelated_bytes)
                self.assertEqual(
                    next(
                        line.encode("utf-8")
                        for line in readme.read_text(encoding="utf-8").split("\n- ")
                        if f"`{unrelated['id']}`" in line
                    ),
                    unrelated_row_bytes,
                )

                second_proposed = self.call(root, "status", None)
                second_reconciled = self.call(
                    root, "change", second_proposed["revision"], data={
                        "feature_id": unrelated["id"],
                    },
                )
                self.assertEqual(
                    second_reconciled["revision"], reconciled["revision"] + 1,
                )
                final_features = {
                    item["id"]: item for item in _features(second_reconciled)
                }
                selected_final = final_features[selected["id"]]
                unrelated_final = final_features[unrelated["id"]]
                self.assertEqual(
                    selected_final["title"], "Selected Feature with a human title",
                )
                self.assertEqual(
                    selected_final["outcome"],
                    "Adopt only this selected Feature's human outcome.",
                )
                self.assertEqual(unrelated_final["title"], "Unrelated human title")
                self.assertEqual(_stable_feature_ids(selected_final), selected_ids)
                self.assertEqual(_stable_feature_ids(unrelated_final), unrelated_ids)
                final_rows = readme.read_text(encoding="utf-8").split("\n- ")
                self.assertIn(
                    f"[Unrelated human title]({unrelated['directory']}/spec.md)\n  — "
                    f"Open · [Tasks]({unrelated['directory']}/tasks.md)\n  <!-- `{unrelated['id']}` -->",
                    [row.split("\n<!-- evospec-index:end -->")[0] for row in final_rows],
                )

    def test_more_than_three_dynamic_tasks_and_worktree_session_selection(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            first = self.call(root, "specify", 0, data=spec_request())
            feature_a = _selected_feature(first)
            feature_id_a = feature_a["id"]
            revision = first["revision"]
            criterion_id = feature_a["criteria"][0]["id"]
            latest: _ContinuityView | None = None
            for number in range(4, 8):
                latest = self.call(root, "tasks", revision, data={
                    "task_title": f"Dynamically expanded task {number}",
                    "task_description": "Added from current requirements.",
                    "criteria_ids": [criterion_id],
                    "depends_on": [feature_a["tasks"][-1]["id"]] if number == 4 else [],
                })
                revision = latest["revision"]
            if latest is None:
                self.fail("expected dynamic task expansion")
            self.assertEqual(len(_selected_feature(latest)["tasks"]), 7)

            another = self.call(root, "specify", revision, "ses_ac0_other_456", {
                **spec_request("Independent feature"),
                "increments": [],
                "tasks": [{
                    "title": "Unsliced correction",
                    "description": "A short correction uses the same task model.",
                    "criteria": [0],
                }],
            })
            self.assertNotEqual(_selected_feature(another)["id"], feature_id_a)
            self.assertEqual(_selected_feature(self.call(root, "use", None))["id"], feature_id_a)
            self.assertEqual(
                _selected_feature(self.call(root, "use", None, "ses_ac0_other_456"))["id"],
                _selected_feature(another)["id"],
            )

    def test_checkpoint_report_and_resume_are_state_only_under_document_drift(self) -> None:
        for drift_kind, reconciliation in (
            ("semantic", "COMPLETE"),
            ("notes", "INCOMPLETE"),
        ):
            with self.subTest(drift_kind=drift_kind), self._temp() as temporary:
                root = Path(temporary)
                created = self.call(root, "specify", 0, data={
                    **spec_request("Drifted checkpoint"),
                    "increments": [],
                    "tasks": [{"title": "Resolve the checkpoint", "criteria": [0]}],
                    "plan": "",
                })
                feature = _selected_feature(created)
                task = feature["tasks"][0]
                started = self.call(root, "implement", created["revision"], data={
                    "task_id": task["id"], "phase": "begin",
                    "report": "Checkpoint before any Task effects.",
                })
                spec_path = root / "specs" / feature["directory"] / "spec.md"
                original = spec_path.read_text(encoding="utf-8")
                if drift_kind == "semantic":
                    changed = original.replace(
                        "Deliver the complete user-visible outcome.",
                        "A human is revising this outcome.",
                    )
                else:
                    changed = original.replace(
                        "<!-- evospec-notes:end -->",
                        "Human note retained during recovery.\n<!-- evospec-notes:end -->",
                    )
                spec_path.write_text(changed, encoding="utf-8")
                markdown_before = {
                    path.relative_to(root): path.read_bytes()
                    for path in root.rglob("*.md")
                }
                status = self.call(root, "status", None)
                if drift_kind == "semantic":
                    self.assertIsNone(status["status"])
                else:
                    self.assertIn(
                        f"specs/{feature['directory']}/spec.md",
                        _document_changes(status)["format_notes"],
                    )
                self.assertEqual(_execution(status)["task_id"], task["id"])

                with self.assertRaises(ContinuityError) as raised:
                    self.call(root, "change", status["revision"], data={
                        "feature_id": feature["id"],
                    })
                self.assertEqual(raised.exception.code, "EXECUTION_BUSY")
                self.assertEqual(markdown_before, {
                    path.relative_to(root): path.read_bytes()
                    for path in root.rglob("*.md")
                })

                for expected, session, task_id, code in (
                    (started["revision"] - 1, "ses_ac0_primary_123", task["id"], "STALE_REVISION"),
                    (started["revision"], "ses_ac0_other_123", task["id"], "OUTCOME_UNKNOWN"),
                    (started["revision"], "ses_ac0_primary_123", "T-" + "f" * 32, "NO_ACTIVE_ATTEMPT"),
                ):
                    with self.assertRaises(ContinuityError) as raised:
                        self.call(root, "implement", expected, session, {
                            "task_id": task_id, "phase": "report",
                            "result": "UNKNOWN", "report": "Do not repeat the attempt.",
                        })
                    self.assertEqual(raised.exception.code, code)

                unknown = self.call(root, "implement", started["revision"], data={
                    "task_id": task["id"], "phase": "report",
                    "result": "UNKNOWN", "report": "The effect outcome remains unknown.",
                })
                unknown_state = json.loads(
                    (root / ".evospec" / "continuity.json").read_text(encoding="utf-8"),
                )
                self.assertEqual(unknown_state["revision"], unknown["revision"])
                self.assertEqual(unknown_state["attempts"][0]["status"], "OUTCOME_UNKNOWN")
                self.assertEqual(unknown_state["execution"]["task_id"], task["id"])
                self.assertEqual(markdown_before, {
                    path.relative_to(root): path.read_bytes()
                    for path in root.rglob("*.md")
                })

                with self.assertRaises(ContinuityError) as raised:
                    self.call(root, "resume", unknown["revision"] - 1, data={
                        "task_id": task["id"], "reconcile": reconciliation,
                        "evidence_ref": "manual-review:stale",
                    })
                self.assertEqual(raised.exception.code, "STALE_REVISION")
                with self.assertRaises(ContinuityError) as raised:
                    self.call(root, "resume", unknown["revision"], data={
                        "task_id": "T-" + "e" * 32,
                        "reconcile": reconciliation,
                        "evidence_ref": "manual-review:wrong-task",
                    })
                self.assertEqual(raised.exception.code, "TASK_MISMATCH")

                resolved = self.call(root, "resume", unknown["revision"], data={
                    "task_id": task["id"], "reconcile": reconciliation,
                    "evidence_ref": f"manual-review:{drift_kind}-checkpoint",
                })
                resolved_state = json.loads(
                    (root / ".evospec" / "continuity.json").read_text(encoding="utf-8"),
                )
                self.assertIsNone(resolved_state["execution"])
                self.assertEqual(len(resolved_state["attempts"]), 1)
                self.assertEqual(
                    resolved_state["attempts"][0]["status"],
                    "RECONCILED_" + reconciliation,
                )
                self.assertEqual(
                    resolved_state["attempts"][0]["evidence_ref"],
                    f"manual-review:{drift_kind}-checkpoint",
                )
                self.assertEqual(resolved_state["checks"], [])
                self.assertEqual(
                    resolved_state["documents"], unknown_state["documents"],
                    "state-only recovery must not adopt or rewrite drifted document digests",
                )
                self.assertEqual(markdown_before, {
                    path.relative_to(root): path.read_bytes()
                    for path in root.rglob("*.md")
                })
                reconciled = self.call(root, "change", resolved["revision"], data={
                    "feature_id": feature["id"],
                })
                adopted = _selected_feature(reconciled)
                self.assertEqual(
                    adopted["tasks"][0]["status"],
                    "REPORTED" if reconciliation == "COMPLETE" else "READY",
                    "an outcome report or reconciliation is not a passing criterion check",
                )
                if reconciliation == "INCOMPLETE":
                    continued = self.call(root, "implement", reconciled["revision"], data={
                        "task_id": task["id"], "phase": "begin",
                    })
                    state_after_continue = json.loads(
                        (root / ".evospec" / "continuity.json").read_text(encoding="utf-8"),
                    )
                    self.assertEqual(state_after_continue["attempts"][-1]["attempt"], 2)
                    self.assertEqual(_execution(continued)["task_id"], task["id"])

    def test_checkpoint_reconciliation_ignores_unrelated_malformed_tasks(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            a = self.call(root, "specify", 0, "a", spec_request("Checkpoint owner"))
            feature_a = _selected_feature(a)
            task_id = feature_a["tasks"][0]["id"]
            b = self.call(root, "specify", a["revision"], "b", spec_request("Unrelated Feature"))
            feature_b = _selected_feature(b)
            started = self.call(root, "implement", b["revision"], "a", {
                "phase": "begin", "task_id": task_id,
            })
            malformed = root / "specs" / feature_b["directory"] / "tasks.md"
            malformed.write_bytes(b"Not a valid Task document.\n")
            request = {"task_id": task_id, "reconcile": "COMPLETE", "evidence_ref": "observed A"}
            before = _tree_snapshot(root)
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "resume", started["revision"], "b", {**request, "feature_id": feature_b["id"]})
            self.assertEqual(raised.exception.code, "TASK_MISMATCH")
            self.assertEqual(_tree_snapshot(root), before)
            _ = self.call(root, "resume", started["revision"], "b", request)
            saved = ContinuityPersistence(root).load()
            assert saved is not None
            self.assertEqual(saved["revision"], started["revision"] + 1)
            self.assertIsNone(saved["execution"])
            self.assertEqual(saved["attempts"][-1]["status"], "RECONCILED_COMPLETE")
            self.assertEqual(saved["attempts"][-1]["task_id"], task_id)
            self.assertEqual(malformed.read_bytes(), b"Not a valid Task document.\n")

    def test_checkpoint_drift_reconcile_preserves_pending_detour_until_explicit_result(self) -> None:
        with self._temp() as temporary:
            root = ContinuityPersistence(Path(temporary)).root
            session_a = "ses_ac0_primary_123"
            session_b = "ses_ac0_restarted_789"
            created = self.call(root, "specify", 0, session_a, {
                **spec_request("Checkpoint with a pending detour"),
                "increments": [],
                "tasks": [{"title": "Resume the checkpoint", "criteria": [0]}],
                "plan": "",
            })
            feature = _selected_feature(created)
            feature_id = feature["id"]
            task_id = feature["tasks"][0]["id"]

            started = self.call(root, "implement", created["revision"], session_a, {
                "task_id": task_id, "phase": "begin",
                "report": "Checkpoint before the related detour.",
            })
            paused = self.seed_legacy_pause(root, started["revision"], session_a, {
                "reason": "Inspect a related dependency before continuing.",
                "detour_kind": "RELATED",
                "detour_title": "Inspect the dependency",
                "return_task_id": task_id,
            })
            marker = root / ".evospec" / "continuity.json"
            state_before = json.loads(marker.read_text(encoding="utf-8"))
            checkpoint_attempt = state_before["attempts"][0]
            pending_detour = state_before["detours"][0]
            detour_decision = next(
                item for item in _selected_feature(paused)["decisions"]
                if item["id"] == pending_detour["id"]
            )
            ids_before = set(state_before["ids"])
            self.assertEqual(paused["revision"], 3)
            self.assertEqual(checkpoint_attempt["status"], "STARTED")
            self.assertEqual(checkpoint_attempt["checkpoint"], "Checkpoint before the related detour.")
            self.assertIsNone(pending_detour["result"])
            self.assertEqual(pending_detour["return_task_id"], task_id)
            self.assertEqual(state_before["paused_features"], [feature_id])

            spec_path = root / "specs" / feature["directory"] / "spec.md"
            original_spec = spec_path.read_text(encoding="utf-8")
            human_spec = original_spec.replace(
                "Deliver the complete user-visible outcome.",
                "Deliver the outcome with a human-authored refinement.",
            )
            self.assertNotEqual(human_spec, original_spec)
            spec_path.write_text(human_spec, encoding="utf-8")
            human_spec_bytes = spec_path.read_bytes()
            markdown_before = {
                path.relative_to(root): path.read_bytes()
                for path in root.rglob("*.md")
            }

            # Session B observes the same revision, but must not combine the
            # state-only checkpoint reconciliation with the detour result.
            status_b = self.call(root, "status", None, session_b)
            self.assertIsNone(status_b["status"])
            self.assertEqual(status_b["revision"], paused["revision"])
            marker_before_reconcile = marker.read_bytes()
            checkpoint_reconcile = {
                "task_id": task_id,
                "reconcile": "INCOMPLETE",
                "evidence_ref": "manual-review:checkpoint-outcome",
            }
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "resume", status_b["revision"], session_b, {
                    **checkpoint_reconcile,
                    "detour_summary": "Do not record a detour result in state-only recovery.",
                })
            self.assertEqual(raised.exception.code, "DOCUMENT_DIVERGED")
            self.assertEqual(marker.read_bytes(), marker_before_reconcile)
            self.assertEqual(markdown_before, {
                path.relative_to(root): path.read_bytes()
                for path in root.rglob("*.md")
            })

            # State-only reconciliation resolves only the checkpoint. It must
            # leave the human edit and the paused detour byte/state-identical.
            state_only_operations = TrackReplacements()
            state_only = self.call(
                root, "resume", status_b["revision"], session_b,
                checkpoint_reconcile, operations=state_only_operations,
            )
            self.assertEqual(state_only["revision"], paused["revision"] + 1)
            self.assertFalse(any(path.suffix == ".md" for path in state_only_operations.targets))
            state_after_checkpoint = json.loads(marker.read_text(encoding="utf-8"))
            reconciled_attempt = state_after_checkpoint["attempts"][0]
            self.assertIsNone(state_after_checkpoint["execution"])
            self.assertEqual(len(state_after_checkpoint["attempts"]), 1)
            self.assertEqual(reconciled_attempt["task_id"], task_id)
            self.assertEqual(reconciled_attempt["attempt"], checkpoint_attempt["attempt"])
            self.assertEqual(reconciled_attempt["session_id"], session_a)
            self.assertEqual(reconciled_attempt["checkpoint"], checkpoint_attempt["checkpoint"])
            self.assertEqual(reconciled_attempt["status"], "RECONCILED_INCOMPLETE")
            self.assertEqual(reconciled_attempt["evidence_ref"], checkpoint_reconcile["evidence_ref"])
            self.assertEqual(state_after_checkpoint["detours"], state_before["detours"])
            self.assertEqual(state_after_checkpoint["paused_features"], [feature_id])
            self.assertEqual(state_after_checkpoint["ids"], state_before["ids"])
            self.assertEqual(state_after_checkpoint["checks"], [])
            self.assertEqual(state_after_checkpoint["documents"], state_before["documents"])
            self.assertEqual(markdown_before, {
                path.relative_to(root): path.read_bytes()
                for path in root.rglob("*.md")
            })

            # Document adoption is a separate explicit revision and still
            # cannot unpause the Feature or consume the pending detour.
            reconciled = self.call(root, "change", state_only["revision"], session_b, {
                "feature_id": feature_id,
            })
            self.assertEqual(reconciled["revision"], state_only["revision"] + 1)
            adopted_feature = _selected_feature(reconciled)
            self.assertEqual(adopted_feature["outcome"], "Deliver the outcome with a human-authored refinement.")
            self.assertTrue(adopted_feature["paused"])
            self.assertEqual(adopted_feature["detours"], state_before["detours"])
            self.assertEqual(adopted_feature["tasks"][0]["id"], task_id)
            self.assertIsNone(adopted_feature["criteria"][0]["check"])
            state_after_documents = json.loads(marker.read_text(encoding="utf-8"))
            self.assertEqual(state_after_documents["attempts"], state_after_checkpoint["attempts"])
            self.assertEqual(state_after_documents["detours"], state_before["detours"])
            self.assertEqual(state_after_documents["paused_features"], [feature_id])
            self.assertEqual(state_after_documents["checks"], [])
            self.assertEqual(set(state_after_documents["ids"]), ids_before)
            self.assertEqual(spec_path.read_bytes(), human_spec_bytes)

            marker_before_blocked_resume = marker.read_bytes()
            with self.assertRaises(ContinuityError) as raised:
                self.call(
                    root, "resume", reconciled["revision"], session_b,
                    checkpoint_reconcile,
                )
            self.assertEqual(raised.exception.code, "DETOUR_OUTCOME_REQUIRED")
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "implement", reconciled["revision"], session_b, {
                    "task_id": task_id, "phase": "begin",
                })
            self.assertEqual(raised.exception.code, "FEATURE_PAUSED")
            self.assertEqual(marker.read_bytes(), marker_before_blocked_resume)
            self.assertEqual(spec_path.read_bytes(), human_spec_bytes)

            detour_evidence = (
                "Dependency inspection confirmed compatibility "
                "(evidence: manual-review:dependency-check-17)."
            )
            returned = self.call(root, "resume", reconciled["revision"], session_b, {
                "detour_summary": detour_evidence,
            })
            returned_feature = _selected_feature(returned)
            self.assertEqual(returned["revision"], reconciled["revision"] + 1)
            self.assertFalse(returned_feature["paused"])
            self.assertEqual(returned_feature["tasks"][0]["id"], task_id)
            self.assertEqual(returned_feature["detours"][0]["id"], pending_detour["id"])
            self.assertEqual(returned_feature["detours"][0]["return_task_id"], task_id)
            self.assertEqual(returned_feature["detours"][0]["result"], detour_evidence)
            self.assertIn(detour_decision, returned_feature["decisions"])
            self.assertEqual(
                returned_feature["detours"][0]["reported_by_session_id"], session_b,
            )
            self.assertEqual(
                returned_feature["detours"][0]["resolved_revision"], returned["revision"],
            )
            self.assertIsNone(returned_feature["criteria"][0]["check"])
            state_after_detour = json.loads(marker.read_text(encoding="utf-8"))
            self.assertEqual(state_after_detour["attempts"], state_after_documents["attempts"])
            self.assertEqual(state_after_detour["checks"], [])
            self.assertEqual(state_after_detour["paused_features"], [])
            self.assertEqual(
                set(state_after_detour["ids"]) - ids_before,
                {returned_feature["decisions"][-1]["id"]},
            )
            self.assertEqual(spec_path.read_bytes(), human_spec_bytes)

            resumed = self.call(root, "implement", returned["revision"], session_b, {
                "task_id": task_id, "phase": "begin",
            })
            self.assertEqual(_execution(resumed)["task_id"], task_id)
            final_state = json.loads(marker.read_text(encoding="utf-8"))
            self.assertEqual(len(final_state["attempts"]), 2)
            self.assertEqual(final_state["attempts"][0], state_after_detour["attempts"][0])
            self.assertEqual(final_state["attempts"][1]["attempt"], 2)
            self.assertEqual(final_state["attempts"][1]["session_id"], session_b)
            self.assertEqual(final_state["checks"], [])
            self.assertIsNone(_selected_feature(resumed)["criteria"][0]["check"])
            self.assertEqual(_selected_feature(resumed)["tasks"][0]["status"], "OUTCOME_UNKNOWN")

    def test_success_report_under_drift_remains_unverified_after_reconcile(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            created = self.call(root, "specify", 0, data={
                **spec_request("Reported without proof"),
                "increments": [],
                "tasks": [{"title": "Report implementation", "criteria": [0]}],
                "plan": "",
            })
            feature = _selected_feature(created)
            task = feature["tasks"][0]
            started = self.call(root, "implement", created["revision"], data={
                "task_id": task["id"], "phase": "begin",
            })
            spec_path = root / "specs" / feature["directory"] / "spec.md"
            spec_path.write_text(
                spec_path.read_text(encoding="utf-8").replace(
                    "<!-- evospec-notes:end -->",
                    "Human note.\n<!-- evospec-notes:end -->",
                ),
                encoding="utf-8",
            )
            reported = self.call(root, "implement", started["revision"], data={
                "task_id": task["id"], "phase": "report",
                "result": "SUCCEEDED", "report": "The implementation appears complete.",
            })
            persisted = json.loads(
                (root / ".evospec" / "continuity.json").read_text(encoding="utf-8"),
            )
            self.assertIsNone(persisted["execution"])
            self.assertEqual(persisted["attempts"][0]["status"], "REPORTED")
            self.assertEqual(persisted["checks"], [])
            reconciled = self.call(root, "use", reported["revision"], data={
                "feature_id": feature["id"],
            })
            self.assertEqual(
                _selected_feature(reconciled)["tasks"][0]["status"], "REPORTED",
            )

    def test_all_mandate_binds_four_increment_scope_and_accepts_a_later_task(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            request = spec_request("Four increment mandate")
            increments = request.get("increments")
            if not _record_views(increments):
                self.fail("expected the fixture's increment requests")
            request["increments"] = [
                *increments,
                {"title": "Increment 4", "outcome": "Persist the useful result."},
            ]
            created = self.call(root, "specify", 0, data=request)
            feature = _selected_feature(created)
            fourth = feature["increments"][3]
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "implement", created["revision"], data={
                    "phase": "start", "mode": "ALL",
                })
            self.assertEqual(raised.exception.code, "FEATURE_REQUIRED")
            started = self.call(root, "implement", created["revision"], data={
                "feature_id": feature["id"], "phase": "start", "mode": "ALL",
            })
            mandate = _mandate(started)
            mandate_id = _mandate_id(started)
            self.assertEqual(started["revision"], created["revision"] + 1)
            self.assertEqual(mandate["mode"], "ALL")
            self.assertEqual(mandate["feature_id"], feature["id"])
            self.assertFalse(mandate["close_feature"])
            self.assertEqual(mandate["source_revision"], created["revision"])
            self.assertEqual(mandate["recorded_revision"], started["revision"])
            self.assertEqual(mandate["criterion_ids"], [item["id"] for item in feature["criteria"]])
            self.assertEqual(mandate["increment_ids"], [item["id"] for item in feature["increments"]])
            self.assertEqual(mandate["status"], "PENDING")
            self.assertEqual(mandate["missing_increment_task_ids"], [fourth["id"]])

            saved = json.loads(
                (root / ".evospec" / "continuity.json").read_text(encoding="utf-8"),
            )
            stored_mandate = saved["mandates"][feature["id"]]
            self.assertEqual(
                stored_mandate["criteria"][0]["digest"],
                saved["identity_metadata"][feature["criteria"][0]["id"]]["digest"],
            )
            self.assertEqual(stored_mandate["increments"][3]["id"], fourth["id"])
            self.assertEqual(
                stored_mandate["increments"][3]["digest"],
                sha256(json.dumps(
                    {"id": fourth["id"], "outcome": fourth["outcome"]},
                    ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                ).encode("utf-8")).hexdigest(),
            )

            repeated = self.call(root, "implement", started["revision"], data={
                "feature_id": feature["id"], "phase": "start", "mode": "ALL",
            })
            self.assertEqual(repeated["revision"], started["revision"])
            self.assertEqual(_mandate(repeated)["id"], mandate_id)
            queue = self.call(root, "implement", started["revision"], data={
                "feature_id": feature["id"], "phase": "queue",
            })
            self.assertEqual((_mandate_id(queue), queue["revision"]), (mandate_id, started["revision"]))
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "implement", started["revision"], data={
                    "feature_id": feature["id"], "task_id": feature["tasks"][0]["id"],
                    "phase": "begin",
                })
            self.assertEqual(raised.exception.code, "MANDATE_MISMATCH")

            added = self.call(root, "tasks", started["revision"], data={
                "feature_id": feature["id"], "mandate_id": mandate_id,
                "task_title": "Persist the result",
                "task_description": "Keep the accepted task list across reloads.",
                "increment_id": fourth["id"],
                "criteria_ids": [feature["criteria"][0]["id"]],
                "depends_on": [feature["tasks"][-1]["id"]],
            })
            added_mandate = _mandate(added)
            self.assertEqual(added_mandate["id"], mandate_id)
            self.assertEqual(added_mandate["missing_increment_task_ids"], [])
            self.assertEqual(
                next(
                    item for item in _mandate_increments(added)
                    if item["id"] == fourth["id"]
                )["task_ids"],
                [_selected_feature(added)["tasks"][-1]["id"]],
            )
            self.assertEqual(added_mandate["next_task"], feature["tasks"][0]["id"])
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "tasks", added["revision"], data={
                    "feature_id": feature["id"], "task_title": "Bypass the mandate",
                    "criteria_ids": [feature["criteria"][0]["id"]],
                })
            self.assertEqual(raised.exception.code, "MANDATE_MISMATCH")
            self.assertEqual(self.call(root, "status", None)["revision"], added["revision"])

    def test_implement_start_defaults_to_all_and_keeps_explicit_all_alias(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            created = self.call(root, "specify", 0, data=spec_request())
            feature = _selected_feature(created)
            started = self.call(root, "implement", created["revision"], data={
                "feature_id": feature["id"], "phase": "start",
            })
            mandate_id = _mandate_id(started)
            self.assertEqual(_mandate(started)["mode"], "ALL")
            self.assertEqual(
                _mandate(started)["increment_ids"],
                [item["id"] for item in feature["increments"]],
            )
            persisted = json.loads(
                (root / ".evospec" / "continuity.json").read_text(encoding="utf-8"),
            )
            stored = persisted["mandates"][feature["id"]]
            self.assertEqual(stored["mode"], "ALL")
            self.assertNotIn("task_ids", stored)
            self.assertNotIn("increment_ids", stored)

            repeated = self.call(root, "implement", started["revision"], data={
                "feature_id": feature["id"], "phase": "start", "mode": "ALL",
            })
            self.assertEqual(repeated["revision"], started["revision"])
            self.assertEqual(_mandate_id(repeated), mandate_id)

    def test_partial_bounds_stay_exact(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            created = self.call(root, "specify", 0, data=spec_request())
            feature = _selected_feature(created)
            task, other_task = feature["tasks"][:2]
            for data in (
                {"feature_id": feature["id"], "phase": "start", "mode": "PARTIAL"},
                {
                    "feature_id": feature["id"], "phase": "start",
                    "mode": "PARTIAL", "task_ids": [],
                },
                {
                    "feature_id": feature["id"], "phase": "start",
                    "mode": "PARTIAL", "increment_ids": [],
                },
                {
                    "feature_id": feature["id"], "phase": "start",
                    "mode": "ALL", "task_ids": [task["id"]],
                },
                {
                    "feature_id": feature["id"], "phase": "start",
                    "mode": "ALL", "increment_ids": [feature["increments"][0]["id"]],
                },
                {
                    "feature_id": feature["id"], "phase": "start",
                    "mode": "PARTIAL", "task_ids": ["T-" + "f" * 32],
                },
                {
                    "feature_id": feature["id"], "phase": "start",
                    "mode": "PARTIAL", "increment_ids": ["S-" + "f" * 32],
                },
                {
                    "feature_id": feature["id"], "phase": "start",
                    "mode": "PARTIAL", "task_ids": [task["id"]],
                    "close_feature": True,
                },
            ):
                with self.subTest(data=data), self.assertRaises(ContinuityError) as raised:
                    self.call(root, "implement", created["revision"], data=data)
                self.assertEqual(raised.exception.code, "INVALID_REQUEST")

            partial = self.call(root, "implement", created["revision"], data={
                "feature_id": feature["id"], "phase": "start",
                "mode": "PARTIAL", "task_ids": [task["id"]],
            })
            mandate_id = _mandate_id(partial)
            mandate = _mandate(partial)
            self.assertEqual(mandate["mode"], "PARTIAL")
            self.assertEqual(mandate["task_ids"], [task["id"]])
            self.assertEqual(mandate["increment_ids"], [])
            self.assertEqual(_mandate_task_projection_ids(partial), [task["id"]])
            self.assertEqual(mandate["increments"], [])

            repeated = self.call(root, "implement", partial["revision"], data={
                "feature_id": feature["id"], "phase": "start",
                "mode": "PARTIAL", "task_ids": [task["id"]],
            })
            self.assertEqual(repeated["revision"], partial["revision"])
            self.assertEqual(_mandate_id(repeated), mandate_id)
            continued = self.call(root, "implement", partial["revision"], data={
                "feature_id": feature["id"], "phase": "start",
            })
            self.assertEqual(continued["revision"], partial["revision"])
            self.assertEqual(_mandate_id(continued), mandate_id)
            self.assertEqual(_mandate(continued)["mode"], "PARTIAL")
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "implement", partial["revision"], data={
                    "feature_id": feature["id"], "task_id": other_task["id"],
                    "phase": "begin", "mandate_id": mandate_id,
                })
            self.assertEqual(raised.exception.code, "MANDATE_SCOPE")
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "verify", partial["revision"], data={
                    "feature_id": feature["id"],
                    "criterion_id": feature["criteria"][0]["id"],
                    "check_kind": feature["criteria"][0]["check_kind"],
                    "check_target": feature["criteria"][0]["check_target"],
                    "task_id": other_task["id"], "mandate_id": mandate_id,
                })
            self.assertEqual(raised.exception.code, "MANDATE_SCOPE")
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "tasks", partial["revision"], data={
                    "feature_id": feature["id"], "mandate_id": mandate_id,
                    "task_id": other_task["id"], "task_event": "BLOCKED",
                    "reason": "Out of scope.", "evidence_ref": "test:out-of-scope",
                })
            self.assertEqual(raised.exception.code, "INVALID_REQUEST")
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "tasks", partial["revision"], data={
                    "feature_id": feature["id"], "mandate_id": mandate_id,
                    "task_title": "Unbounded dynamic task",
                    "criteria_ids": [feature["criteria"][0]["id"]],
                })
            self.assertEqual(raised.exception.code, "MANDATE_SCOPE")

            persisted = json.loads(
                (root / ".evospec" / "continuity.json").read_text(encoding="utf-8"),
            )
            stored = persisted["mandates"][feature["id"]]
            self.assertEqual(stored["task_ids"], [task["id"]])
            self.assertEqual(stored["increment_ids"], [])
            self.assertEqual(stored["task_scope"][0]["id"], task["id"])
            self.assertEqual(
                stored["task_scope"][0]["digest"],
                persisted["identity_metadata"][task["id"]]["digest"],
            )

    def test_sequential_partial_mandates_preserve_proven_work_through_closure(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            request = spec_request("Sequential partial continuity")
            increments = request.get("increments")
            tasks = request.get("tasks")
            if not _record_views(increments) or not _record_views(tasks):
                self.fail("expected the standard Increment and Task fixtures")
            request["increments"] = increments[:3]
            request["tasks"] = tasks[:3]
            created = self.call(root, "specify", 0, data=request)
            feature = _selected_feature(created)
            first, second, remaining = feature["tasks"]
            criterion = feature["criteria"][0]

            partial_a = self.call(root, "implement", created["revision"], data={
                "feature_id": feature["id"], "phase": "start",
                "mode": "PARTIAL", "task_ids": [first["id"]],
            })
            mandate_a = _mandate_id(partial_a)
            begun_a = self.call(root, "implement", partial_a["revision"], data={
                "phase": "begin", "task_id": first["id"], "mandate_id": mandate_a,
            })
            observation = "fixture: independently observed the checkpointed first Task"
            completed_a = self.call(root, "resume", begun_a["revision"], session="recovery-session", data={
                "feature_id": feature["id"], "task_id": first["id"], "mandate_id": mandate_a,
                "reconcile": "COMPLETE", "evidence_ref": observation,
            })
            completed_a = self.record_check(
                root, completed_a["revision"], first, criterion,
                mandate_id=mandate_a, feature_id=feature["id"],
            )
            first_check_ref = _criterion_check(
                _selected_feature(completed_a)["criteria"][0],
            ).get("evidence_ref")
            if not _text(first_check_ref):
                self.fail("expected the first Task's check evidence reference")
            self.assertEqual(_mandate(completed_a)["status"], "FINISHED")
            task_document = (
                root / "specs" / feature["directory"] / "tasks.md"
            ).read_text(encoding="utf-8")
            self.assertIn(f"[T001] {first['title']} — Complete.", task_document)
            self.assertIn(f"[T002] {second['title']} — Ready.", task_document)

            partial_b = self.call(root, "implement", completed_a["revision"], data={
                "feature_id": feature["id"], "phase": "start",
                "mode": "PARTIAL", "task_ids": [second["id"]],
                "replace_mandate_id": mandate_a,
            })
            mandate_b = _mandate_id(partial_b)
            completed_b = self.report_success(
                root, partial_b, second, mandate_id=mandate_b,
            )
            completed_b = self.record_check(
                root, completed_b["revision"], second, criterion,
                mandate_id=mandate_b, feature_id=feature["id"],
            )
            second_check_ref = _criterion_check(
                _selected_feature(completed_b)["criteria"][0],
            ).get("evidence_ref")
            if not _text(second_check_ref):
                self.fail("expected the second Task's check evidence reference")
            self.assertEqual(_mandate(completed_b)["status"], "FINISHED")
            task_document = (
                root / "specs" / feature["directory"] / "tasks.md"
            ).read_text(encoding="utf-8")
            self.assertIn(f"[T001] {first['title']} — Complete.", task_document)
            self.assertIn(f"[T002] {second['title']} — Complete.", task_document)
            self.assertIn(f"[T003] {remaining['title']} — Ready.", task_document)

            all_started = self.call(root, "implement", completed_b["revision"], data={
                "feature_id": feature["id"], "phase": "start", "mode": "ALL",
                "replace_mandate_id": mandate_b,
            })
            mandate_all = _mandate_id(all_started)
            current = _selected_feature(all_started)
            self.assertEqual(
                [item["status"] for item in current["tasks"]],
                ["COMPLETED", "COMPLETED", "READY"],
            )
            self.assertEqual(_mandate(all_started)["next_task"], remaining["id"])
            self.assertEqual(current["tasks"][0]["attempts"], 1)
            self.assertEqual(current["tasks"][1]["attempts"], 1)
            for task_view, check_ref in zip(
                current["tasks"][:2], (first_check_ref, second_check_ref), strict=True,
            ):
                completion = task_view.get("completion_evidence")
                self.assertTrue(_record(completion))
                if not _record(completion):
                    self.fail("expected prior completion evidence to remain attributable")
                implementation = completion.get("implementation_attempt")
                self.assertTrue(_record(implementation))
                if not _record(implementation):
                    self.fail("expected the original implementation attempt link")
                self.assertTrue(implementation.get("reused_from_prior_mandate"))
                self.assertEqual(completion.get("check_refs"), [check_ref])

            attempts_before_remaining = json.loads(
                (root / ".evospec" / "continuity.json").read_text(encoding="utf-8"),
            )["attempts"]
            checks_before_remaining = json.loads(
                (root / ".evospec" / "continuity.json").read_text(encoding="utf-8"),
            )["checks"]
            completed_remaining = self.report_success(
                root, all_started, remaining, mandate_id=mandate_all,
            )
            completed_remaining = self.record_check(
                root, completed_remaining["revision"], remaining,
                _selected_feature(completed_remaining)["criteria"][0],
                mandate_id=mandate_all, feature_id=feature["id"],
            )
            self.assertEqual(_mandate(completed_remaining)["status"], "FINISHED")

            state_path = root / ".evospec" / "continuity.json"

            def misdated(source: bytes, evidence: str, offset: int) -> dict[str, Any]:
                state: dict[str, Any] = json.loads(source)
                later = partial_b["revision"] + offset
                # Keep evidence links exact while moving A's evidence into B's window.
                if evidence == "check":
                    check = state["checks"][0]
                    ref = check["evidence_ref"]
                    moved = f"{ref.rsplit(':', 1)[0]}:{later}"
                    check.update(recorded_revision=later, evidence_ref=moved)
                    for record in state.get("acceptances", []):
                        for item in record["criteria"]:
                            if item["check_ref"] == ref:
                                item.update(check_revision=later, check_ref=moved)
                        for item in record["tasks"]:
                            item["check_refs"] = [moved if value == ref else value for value in item["check_refs"]]
                else:
                    state["attempts"][0]["reported_revision"] = later
                    for record in state.get("acceptances", []):
                        for item in record["tasks"]:
                            if item["task_id"] == first["id"]:
                                item["reported_revision"] = later
                return state

            before_acceptance = state_path.read_bytes()
            self.assertEqual(json.loads(before_acceptance)["checks"][0]["recorded_revision"], partial_b["revision"] - 1)
            for evidence in ("check", "attempt"):
                for offset in (0, 1):
                    with self.subTest(basis="live", evidence=evidence, offset=offset):
                        try:
                            _ = state_path.write_text(
                                json.dumps(misdated(before_acceptance, evidence, offset)), encoding="utf-8",
                            )
                            before_rejection = _tree_snapshot(root)
                            with self.assertRaises(ContinuityError) as rejected:
                                self.accept_feature(root, completed_remaining, mandate_id=mandate_all)
                            self.assertEqual(rejected.exception.code, "ACCEPTANCE_BLOCKED")
                            self.assertEqual(_tree_snapshot(root), before_rejection)
                        finally:
                            _ = state_path.write_bytes(before_acceptance)

            accepted = self.accept_feature(
                root, completed_remaining, mandate_id=mandate_all,
            )
            closed = self.close_accepted(root, accepted, mandate_id=mandate_all)
            self.assertEqual(_selected_feature(closed)["status"], "CLOSED")

            saved = json.loads(
                (root / ".evospec" / "continuity.json").read_text(encoding="utf-8"),
            )
            self.assertEqual(
                [item["id"] for item in saved["mandate_history"]],
                [mandate_a, mandate_b],
            )
            self.assertEqual(
                saved["mandates"][feature["id"]]["id"], mandate_all,
            )
            self.assertEqual(saved["attempts"][:2], attempts_before_remaining)
            self.assertEqual(saved["checks"][:2], checks_before_remaining)
            self.assertEqual(
                [item["mandate_id"] for item in saved["attempts"]],
                [mandate_a, mandate_b, mandate_all],
            )
            self.assertEqual(
                [item["evidence_ref"] for item in saved["checks"][:2]],
                [first_check_ref, second_check_ref],
            )
            self.assertEqual(len(saved["checks"]), 3)
            acceptance = _selected_feature(closed).get("acceptance")
            self.assertTrue(_record(acceptance))
            if not _record(acceptance):
                self.fail("expected an explicit whole-Feature acceptance")
            accepted_tasks = acceptance.get("tasks")
            self.assertTrue(_record_views(accepted_tasks))
            if not _record_views(accepted_tasks):
                self.fail("expected all three current Task receipts")
            self.assertEqual(
                [item["attempt"] for item in accepted_tasks], [1, 1, 1],
            )
            self.assertEqual(
                [item["attempt_mandate_id"] for item in accepted_tasks],
                [mandate_a, mandate_b, mandate_all],
            )
            self.assertEqual(accepted_tasks[0]["attempt_status"], "RECONCILED_COMPLETE")
            self.assertEqual(accepted_tasks[0]["reported_by_session_id"], "recovery-session")
            self.assertEqual(accepted_tasks[0]["evidence_ref"], observation)

            closed_state = state_path.read_bytes()
            changed = self.call(root, "change", closed["revision"], data={
                "feature_id": feature["id"], "criteria": [{"id": criterion["id"], "description": "Check a revised result."}],
            })
            renewed = self.call(root, "implement", changed["revision"], data={
                "feature_id": feature["id"], "phase": "start",
            })
            self.assertNotEqual(_mandate_id(renewed), mandate_all)
            archived_state = state_path.read_bytes()
            self.assertEqual(json.loads(archived_state)["acceptances"], saved["acceptances"])
            for basis, snapshot in (("current", closed_state), ("archived", archived_state)):
                for evidence in ("check", "attempt"):
                    for offset in (0, 1):
                        with self.subTest(basis=basis, evidence=evidence, offset=offset):
                            with self.assertRaises(ContinuityError) as rejected:
                                validate_continuity_state(misdated(snapshot, evidence, offset))
                            self.assertEqual(rejected.exception.code, "CORRUPT_CONTINUITY")

    def test_mandate_queues_later_prerequisite_inside_active_increment(self) -> None:
        for mode in ("ALL", "PARTIAL"):
            with self.subTest(mode=mode), self._temp() as temporary:
                root = Path(temporary)
                created = self.call(root, "specify", 0, data={
                    **spec_request("Forward dependency"),
                    "increments": [
                        {"title": "Current", "outcome": "The dependency is exercised."},
                        {"title": "Later", "outcome": "The next group remains separate."},
                    ],
                    "tasks": [
                        {"title": "Dependent", "increment_index": 0, "criteria": [0]},
                        {"title": "Prerequisite", "increment_index": 0, "criteria": [0]},
                        {"title": "Later", "increment_index": 1, "criteria": [0]},
                    ],
                })
                feature = _selected_feature(created)
                dependent, prerequisite, _ = feature["tasks"]
                planned = self.call(root, "plan", created["revision"], data={
                    "feature_id": feature["id"],
                    "tasks": [{"id": dependent["id"], "depends_on": [prerequisite["id"]]}],
                })
                started = self.call(root, "implement", planned["revision"], data={
                    "phase": "start", "feature_id": feature["id"], "mode": mode,
                    **({"task_ids": [dependent["id"], prerequisite["id"]]} if mode == "PARTIAL" else {}),
                })
                mandate = _mandate(started)
                self.assertEqual((mandate["status"], mandate["next_task"]), ("PENDING", prerequisite["id"]))
                with self.assertRaises(ContinuityError) as refused:
                    self.call(root, "implement", started["revision"], data={
                        "phase": "begin", "task_id": dependent["id"], "mandate_id": _mandate_id(started),
                    })
                self.assertEqual(refused.exception.code, "TASK_NOT_ELIGIBLE")
                reported = self.report_success(root, started, prerequisite, mandate_id=_mandate_id(started))
                self.assertEqual(_mandate(reported)["next_task"], dependent["id"])
                self.assertNotIn("next_verification", _mandate(reported))
                checked = self.record_check(
                    root, reported["revision"], prerequisite, feature["criteria"][0], mandate_id=_mandate_id(started),
                )
                self.assertEqual(_mandate(checked)["next_task"], dependent["id"])
                # Preserve the historical reopen fence without reusing its old passing check.
                ledger = root / ".evospec" / "continuity.json"
                reopened_state = json.loads(ledger.read_bytes())
                reopened_state["revision"] += 1
                reopened_state["task_events"] = [{
                    "task_id": prerequisite["id"], "event": "REOPENED", "reason": "Recheck prerequisite work",
                    "recorded_revision": reopened_state["revision"], "session_id": "fixture",
                    "evidence_ref": "fixture:historical-reopen", "attempt_count": 1,
                }]
                _ = ledger.write_text(json.dumps(reopened_state), encoding="utf-8")
                reopened = self.call(root, "status", None)
                self.assertEqual(_mandate(reopened)["next_task"], prerequisite["id"])
                work = self.report_success(root, reopened, prerequisite, mandate_id=_mandate_id(started))
                self.assertEqual(_selected_feature(work)["tasks"][1]["status"], "REPORTED")
                self.assertEqual(_mandate(work)["next_task"], dependent["id"])
                self.assertNotIn("next_verification", _mandate(work))

    def test_shared_criterion_does_not_stall_eligible_work_or_count_as_cross_task_evidence(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            session = "ses_ac0_primary_123"
            created = self.call(root, "specify", 0, data={
                "title": "Restore work after restart", "outcome": "Work survives a restart and stays understandable.",
                "criteria": [
                    {"description": "Persisted work can be restored", "check_kind": "artifact-present", "check_target": "restored.txt"},
                    {"description": "The local save exists", "check_kind": "artifact-present", "check_target": "saved.txt"},
                    {"description": "The editor output exists", "check_kind": "artifact-present", "check_target": "editor.txt"},
                    {"description": "Recovery is easy to understand", "check_kind": "review", "check_target": "Read recovery feedback"},
                ],
                "increments": [
                    {"title": title, "outcome": outcome} for title, outcome in (
                        ("Save", "Work is stored."), ("Edit", "Stored work can be edited."), ("Recover", "Edited work is restored."),
                    )
                ],
                "tasks": [
                    {"title": "Task 2: save", "increment_index": 0, "criteria": [0, 1, 3]},
                    {"title": "Task 3: edit", "increment_index": 1, "criteria": [2], "depends_on": [0]},
                    {"title": "Task 5: recover", "increment_index": 2, "criteria": [0, 3], "depends_on": [1]},
                ],
            })
            feature = _selected_feature(created)
            save, edit, recover = feature["tasks"]
            restored, saved, edited, subjective = feature["criteria"]
            result = self.call(root, "implement", created["revision"], data={
                "phase": "start", "mode": "ALL", "feature_id": feature["id"],
            })
            mandate_id = _mandate_id(result)

            def verify(task: _TaskView, criterion: _CriterionView, **evidence: object) -> _ContinuityView:
                return self.call(root, "verify", result["revision"], data={
                    "task_id": task["id"], "mandate_id": mandate_id, "criterion_id": criterion["id"],
                    "check_kind": criterion["check_kind"], "check_target": criterion["check_target"], **evidence,
                })

            def complete() -> _ContinuityView:
                return _continuity_view(execute(root, "complete", result["revision"], session, {
                    "feature_id": feature["id"], "mandate_id": mandate_id,
                    "basis_digest": self.completion_view(root)["basis_digest"],
                    "acceptance_id": "D-" + "f" * 32, "record_acceptance": True,
                }, opencode_observed=True))

            result = self.report_success(root, result, save, mandate_id=mandate_id)
            self.assertEqual(execute(root, "status", None, session)["next_task"], edit["id"])
            self.assertEqual(_mandate(result)["next_verification"], {"task_id": save["id"], "criterion_id": saved["id"]})
            compact = execute(root, "status", None, session, compact=True)
            self.assertEqual(compact["next_task"], edit["id"])
            self.assertEqual(compact["next_verification"], _mandate(result)["next_verification"])
            self.assertEqual(_selected_feature(result)["tasks"][0]["status"], "REPORTED")

            result = verify(save, saved)
            self.assertIsNone(_mandate(result)["next_task"])
            for task in (edit, recover):
                with self.assertRaises(ContinuityError) as blocked:
                    self.call(root, "implement", result["revision"], data={
                        "task_id": task["id"], "phase": "begin", "mandate_id": mandate_id,
                    })
                self.assertEqual(blocked.exception.code, "TASK_NOT_ELIGIBLE")
            _ = (root / "saved.txt").write_text("saved work", encoding="utf-8")
            result = verify(save, saved)
            self.assertNotIn("next_verification", _mandate(result))
            result = self.report_success(root, result, edit, mandate_id=mandate_id)
            self.assertEqual(_mandate(result)["next_task"], recover["id"])
            self.assertEqual(_mandate(result)["next_verification"], {"task_id": edit["id"], "criterion_id": edited["id"]})
            _ = (root / "editor.txt").write_text("edited work", encoding="utf-8")
            result = verify(edit, edited)
            self.assertNotIn("next_verification", _mandate(result))

            result = self.call(root, "implement", result["revision"], data={
                "task_id": recover["id"], "phase": "begin", "mandate_id": mandate_id,
            })
            _ = (root / "restored.txt").write_bytes((root / "editor.txt").read_bytes())
            recovery = "ses_recovery"
            resumed = self.call(root, "status", None, session=recovery)
            self.assertIsNone(_mandate(resumed)["next_task"])
            self.assertNotIn("next_verification", _mandate(resumed))
            result = self.call(root, "resume", resumed["revision"], recovery, {
                "task_id": recover["id"], "reconcile": "COMPLETE", "mandate_id": mandate_id,
                "evidence_ref": "fixture:reloaded-edited-work",
            })
            self.assertEqual(_mandate(result)["next_verification"], {"task_id": save["id"], "criterion_id": restored["id"]})
            result = verify(save, restored)
            self.assertEqual(_mandate(result)["next_verification"], {"task_id": recover["id"], "criterion_id": restored["id"]})
            before = _tree_snapshot(root)
            with self.assertRaises(ContinuityError) as premature:
                _ = complete()
            self.assertEqual(premature.exception.code, "ACCEPTANCE_BLOCKED")
            self.assertEqual(_tree_snapshot(root), before)
            result = verify(recover, restored)
            self.assertEqual(_mandate(result)["next_verification"], {"task_id": save["id"], "criterion_id": subjective["id"]})
            for task in (save, recover):
                result = verify(task, subjective, report=f"Reviewed the feedback for {task['title']}.")
                refs = _selected_feature(result)["pending_review_decisions"]
                report = next(item for item in refs if item["task_id"] == task["id"])
                result = self.observed_review(root, result["revision"], task["id"], {
                    "feature_id": feature["id"], "criterion_id": subjective["id"], "mandate_id": mandate_id,
                    "evidence_ref": report["evidence_ref"], "decision": "ACCEPTED",
                })
            self.assertEqual(_selected_feature(result)["status"], "OPEN")
            self.assertEqual(_mandate(result)["status"], "FINISHED")
            closed = _selected_feature(complete())
            self.assertEqual(closed["status"], "CLOSED")
            durable = ContinuityPersistence(root).load()
            assert durable is not None
            self.assertEqual([attempt["task_id"] for attempt in durable["attempts"]], [save["id"], edit["id"], recover["id"]])
            receipts = [check for check in durable["checks"] if check["criterion_id"] == restored["id"]]
            self.assertEqual([check["task_id"] for check in receipts], [save["id"], recover["id"]])
            self.assertNotEqual(receipts[0].get("evidence_ref"), receipts[1].get("evidence_ref"))

    def test_rejected_review_blocks_a_dependent_without_stopping_independent_work(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            created = self.call(root, "specify", 0, data={
                "title": "Review and continue", "outcome": "The linked work is usable.",
                "criteria": [{"description": "The change is usable", "check_kind": "review", "check_target": "Review the result"}],
                "increments": [
                    {"title": "First", "outcome": "The related work is usable."},
                    {"title": "Later", "outcome": "Independent work is in place."},
                ],
                "tasks": [
                    {"title": "Prerequisite", "increment_index": 0, "criteria": [0]},
                    {"title": "Dependent", "increment_index": 0, "criteria": [0], "depends_on": [0]},
                    {"title": "Independent", "increment_index": 1, "criteria": [0]},
                ],
            })
            feature = _selected_feature(created)
            prerequisite, dependent, independent = feature["tasks"]
            criterion = feature["criteria"][0]
            started = self.call(root, "implement", created["revision"], data={"phase": "start", "feature_id": feature["id"]})
            mandate = _mandate_id(started)
            reported = self.report_success(root, started, prerequisite, mandate_id=mandate)
            self.assertEqual(_mandate(reported)["next_task"], dependent["id"])
            reviewed = self.call(root, "verify", reported["revision"], data={
                "task_id": prerequisite["id"], "mandate_id": mandate, "criterion_id": criterion["id"],
                "check_kind": "review", "check_target": criterion["check_target"], "report": "The change was reviewed.",
            })
            evidence = _selected_feature(reviewed)["pending_review_decisions"][0]
            rejected = self.observed_review(root, reviewed["revision"], "review-rejected", {
                "feature_id": feature["id"], "mandate_id": mandate, "criterion_id": criterion["id"],
                "evidence_ref": evidence["evidence_ref"], "decision": "REJECTED",
            })
            self.assertEqual(_selected_feature(rejected)["technical_readiness"]["next_action"], "ADDRESS_REJECTION")
            self.assertEqual(_selected_feature(rejected)["human_readiness"]["rejected_reviews"], 1)
            rerecorded = self.call(root, "verify", rejected["revision"], data={
                "task_id": prerequisite["id"], "mandate_id": mandate, "criterion_id": criterion["id"],
                "check_kind": "review", "check_target": criterion["check_target"], "report": "Same work, rephrased report.",
            })
            self.assertNotEqual(
                _selected_feature(rerecorded)["pending_review_decisions"][0]["evidence_ref"], evidence["evidence_ref"],
            )
            before = _tree_snapshot(root)
            with self.assertRaises(ContinuityError) as blocked:
                self.call(root, "implement", rerecorded["revision"], data={
                    "task_id": dependent["id"], "phase": "begin", "mandate_id": mandate,
                })
            self.assertEqual(blocked.exception.code, "TASK_NOT_ELIGIBLE")
            self.assertEqual(_tree_snapshot(root), before)
            self.assertEqual(_mandate(rerecorded)["next_task"], independent["id"])
            self.report_success(root, rerecorded, independent, mandate_id=mandate)

            # An existing historical reopen permits a new attempt, not reuse of the rejected one.
            ledger = root / ".evospec" / "continuity.json"
            reopened_state = json.loads(ledger.read_bytes())
            reopened_state["revision"] += 1
            reopened_state["task_events"] = [{
                "task_id": prerequisite["id"], "event": "REOPENED", "reason": "Correct the rejected work",
                "recorded_revision": reopened_state["revision"], "session_id": "fixture",
                "evidence_ref": "fixture:historical-reopen", "attempt_count": 1,
            }]
            _ = ledger.write_text(json.dumps(reopened_state), encoding="utf-8")
            reopened = self.call(root, "status", None)
            self.assertIn("REOPENED", str(_selected_feature(reopened)["technical_readiness"]["blockers"]))
            corrected = self.report_success(root, reopened, prerequisite, mandate_id=mandate)
            self.assertEqual(_selected_feature(corrected)["tasks"][0]["status"], "REPORTED")
            self.assertEqual(_mandate(corrected)["next_task"], dependent["id"])

    def test_widening_preserves_negative_evidence_for_direct_and_transitive_dependencies(self) -> None:
        for kind, check_target in (("node-test", "tests/prerequisite.test.mjs"), ("review", "Review the prerequisite")):
            with self.subTest(kind=kind), self._temp() as temporary:
                root = Path(temporary)
                created = self.call(root, "specify", 0, data={
                    "title": "Widen exact scope", "outcome": "Dependent work uses a sound prerequisite.",
                    "criteria": [
                        {"description": "Prerequisite is sound", "check_kind": kind, "check_target": check_target},
                        {"description": "Integration works", "check_kind": "node-test", "check_target": "tests/integration.test.mjs"},
                    ],
                    "tasks": [
                        {"title": "Prerequisite", "criteria": [0]},
                        {"title": "Intermediate", "criteria": [1], "depends_on": [0]},
                        {"title": "Direct dependent", "criteria": [1], "depends_on": [0]},
                        {"title": "Transitive dependent", "criteria": [1], "depends_on": [1]},
                    ],
                })
                feature = _selected_feature(created)
                prerequisite, intermediate, direct, transitive = feature["tasks"]
                own, integration = feature["criteria"]
                partial = self.call(root, "implement", created["revision"], data={
                    "phase": "start", "feature_id": feature["id"], "task_ids": [prerequisite["id"], intermediate["id"]],
                })
                original = _mandate_id(partial)
                reported = self.report_success(root, partial, prerequisite, mandate_id=original)
                reported = self.report_success(root, reported, intermediate, mandate_id=original)
                checked = self.record_check(root, reported["revision"], intermediate, integration, mandate_id=original)
                if kind == "review":
                    checked = self.call(root, "verify", checked["revision"], data={
                        "task_id": prerequisite["id"], "criterion_id": own["id"], "mandate_id": original,
                        "check_kind": kind, "check_target": check_target, "report": "The prerequisite needs correction.",
                    })
                else:
                    checked = self.record_check(root, checked["revision"], prerequisite, own, mandate_id=original, exit_code=1)
                check = _criterion_check(_selected_feature(checked)["criteria"][0])
                decision = {"feature_id": feature["id"], "criterion_id": own["id"], "evidence_ref": check.get("evidence_ref")}
                if kind == "review":
                    checked = self.observed_review(root, checked["revision"], "reject-prerequisite", {
                        **decision, "mandate_id": original, "decision": "REJECTED",
                    })
                    checked = self.call(root, "verify", checked["revision"], data={
                        "task_id": prerequisite["id"], "criterion_id": own["id"], "mandate_id": original,
                        "check_kind": kind, "check_target": check_target, "report": "Rephrasing is not a correction.",
                    })
                current_ref = _criterion_check(_selected_feature(checked)["criteria"][0]).get("evidence_ref")
                widened = self.call(root, "implement", checked["revision"], data={
                    "phase": "start", "mode": "ALL", "feature_id": feature["id"], "replace_mandate_id": original,
                })
                mandate = _mandate_id(widened)
                projected = _selected_feature(widened)
                self.assertEqual(projected["tasks"][1]["status"], "COMPLETED")
                self.assertEqual(_criterion_check(projected["criteria"][0]).get("evidence_ref"), current_ref)
                if kind == "review":
                    self.assertNotEqual(current_ref, decision["evidence_ref"])
                    self.assertNotIn("review_decision", projected["criteria"][0])
                    self.assertEqual(projected["pending_review_decisions"][0]["evidence_ref"], current_ref)
                else:
                    self.assertEqual(_criterion_check(projected["criteria"][0]).get("status"), "FAILED")
                self.assertIsNone(_mandate(widened)["next_task"])
                self.assertNotIn("next_task", execute(root, "status", None, "ses_ac0_primary_123", compact=True))
                before = _tree_snapshot(root)
                for task in (direct, transitive):
                    with self.assertRaises(ContinuityError) as blocked:
                        self.call(root, "implement", widened["revision"], data={
                            "task_id": task["id"], "phase": "begin", "mandate_id": mandate,
                        })
                    self.assertEqual(blocked.exception.code, "TASK_NOT_ELIGIBLE")
                self.assertEqual(_tree_snapshot(root), before)

                if kind == "review":
                    with self.assertRaises(ContinuityError) as stale:
                        self.observed_review(root, widened["revision"], "accept-old-report", {
                            **decision, "mandate_id": mandate, "decision": "ACCEPTED",
                        })
                    self.assertEqual(stale.exception.code, "REVIEW_EVIDENCE_STALE")
                corrected = self.observed_review(root, widened["revision"], "accept-prerequisite", {
                    **decision, "evidence_ref": current_ref, "mandate_id": mandate, "decision": "ACCEPTED",
                }) if kind == "review" else self.record_check(root, widened["revision"], prerequisite, own, mandate_id=mandate)
                if kind == "review":
                    corrected = self.call(root, "verify", corrected["revision"], data={
                        "task_id": prerequisite["id"], "criterion_id": own["id"], "mandate_id": mandate,
                        "check_kind": kind, "check_target": check_target, "report": "The accepted work was reviewed again.",
                    })
                    self.assertEqual(_selected_feature(corrected)["tasks"][0]["status"], "REPORTED")
                self.assertEqual(_mandate(corrected)["next_task"], direct["id"])
                for task, projected_task in zip((direct, transitive), _selected_feature(corrected)["tasks"][2:], strict=True):
                    self.assertEqual(projected_task["id"], task["id"])
                    self.assertTrue(projected_task.get("eligible"))
                begun = self.call(root, "implement", corrected["revision"], data={
                    "task_id": transitive["id"], "phase": "begin", "mandate_id": mandate,
                })
                self.assertIsNotNone(begun["execution"])

    def test_stalled_shared_task_does_not_hide_the_reported_tasks_own_check(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            created = self.call(root, "specify", 0, data={
                "title": "Shared check with blocked peer", "outcome": "Each Task has its own current evidence.",
                "criteria": [
                    {"description": "Later output exists", "check_kind": "artifact-present", "check_target": "later.txt"},
                    {"description": "Local output exists", "check_kind": "artifact-present", "check_target": "output.txt"},
                    {"description": "External input works", "check_kind": "node-test", "check_target": "tests/input.test.mjs"},
                ],
                "tasks": [
                    {"title": "Demonstrable", "criteria": [0, 1]},
                    {"title": "Unrelated prerequisite", "criteria": [2]},
                    {"title": "Shared but blocked", "criteria": [0, 1], "depends_on": [1]},
                ],
            })
            feature = _selected_feature(created)
            demonstrable, prerequisite, blocked = feature["tasks"]
            started = self.call(root, "implement", created["revision"], data={"phase": "start", "feature_id": feature["id"]})
            mandate = _mandate_id(started)
            reported = self.report_success(root, started, demonstrable, mandate_id=mandate)
            self.assertEqual(_mandate(reported)["next_task"], prerequisite["id"])
            self.assertNotIn("next_verification", _mandate(reported))
            begun = self.call(root, "implement", reported["revision"], data={
                "phase": "begin", "task_id": prerequisite["id"], "mandate_id": mandate,
            })
            stalled = self.call(root, "implement", begun["revision"], data={
                "phase": "report", "task_id": prerequisite["id"], "mandate_id": mandate,
                "result": "BLOCKED", "report": "The separate input is unavailable.",
            })
            later, criterion, _ = feature["criteria"]
            initial = {"task_id": demonstrable["id"], "criterion_id": later["id"]}
            hint = {"task_id": demonstrable["id"], "criterion_id": criterion["id"]}
            self.assertIsNone(_mandate(stalled)["next_task"])
            self.assertEqual(_mandate(stalled)["next_verification"], initial)
            compact = execute(root, "status", None, "ses_ac0_primary_123", compact=True)
            self.assertEqual(compact["next_verification"], initial)
            self.assertIn("if demonstrable", cast(str, compact["next_action"]))
            compact_feature = cast(dict[str, object], compact["feature"])
            compact_tasks = cast(list[dict[str, object]], compact_feature["tasks"])
            self.assertEqual(compact_tasks[0]["advisory_criterion_ids"], [later["id"], criterion["id"]])
            page = execute(root, "review", stalled["revision"], "ses_ac0_primary_123", {
                "feature_id": feature["id"], "work_view": "tasks",
            })
            rows = cast(list[dict[str, object]], page["work_items"])
            self.assertEqual(rows[0]["advisory_criterion_ids"], compact_tasks[0]["advisory_criterion_ids"])
            self.assertNotIn("advisory_criterion_ids", rows[2])

            self.assertFalse((root / "later.txt").exists())
            _ = (root / "output.txt").write_text("Demonstrated locally.", encoding="utf-8")
            verified = self.call(root, "verify", stalled["revision"], data={
                **hint, "mandate_id": mandate, "check_kind": criterion["check_kind"], "check_target": criterion["check_target"],
            })
            self.assertEqual(_mandate(verified)["next_verification"], initial)
            current = _selected_feature(verified)
            self.assertEqual(current["tasks"][0]["status"], "REPORTED")
            self.assertIsNone(current["criteria"][0]["check"])
            self.assertEqual(_criterion_check(current["criteria"][1]).get("status"), "VERIFIED")
            self.assertEqual(current["tasks"][2]["status"], "READY")
            self.assertFalse(current["tasks"][2].get("eligible"))
            self.assertEqual(current["tasks"][2]["id"], blocked["id"])
            with self.assertRaises(ContinuityError) as premature:
                self.accept_feature(root, verified, mandate_id=mandate)
            self.assertEqual(premature.exception.code, "ACCEPTANCE_BLOCKED")

    def test_completed_dependency_is_prerequisite_without_expanding_partial_scope(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            input_path = root / "src" / "dependency-input.txt"
            input_path.parent.mkdir(parents=True)
            input_path.write_text("stable dependency input\n", encoding="utf-8")
            request = spec_request("Completed external dependency")
            task_requests = request.get("tasks")
            if not _record_views(task_requests) or len(task_requests) < 2:
                self.fail("expected at least two Task fixtures")
            task_requests[1]["depends_on"] = [0]
            created = self.call(root, "specify", 0, data=request)
            feature = _selected_feature(created)
            prerequisite, selected = feature["tasks"][:2]
            criterion = feature["criteria"][0]
            state_path = root / ".evospec" / "continuity.json"
            initial_state = state_path.read_bytes()

            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "implement", created["revision"], data={
                    "feature_id": feature["id"], "phase": "start",
                    "mode": "PARTIAL", "task_ids": [selected["id"]],
                })
            self.assertEqual(raised.exception.code, "MANDATE_DEPENDENCY_SCOPE")
            self.assertIn(prerequisite["id"], str(raised.exception))
            self.assertEqual(state_path.read_bytes(), initial_state)

            all_started = self.call(root, "implement", created["revision"], data={
                "feature_id": feature["id"], "phase": "start", "mode": "ALL",
            })
            mandate_all = _mandate_id(all_started)
            completed_prerequisite = self.report_success(
                root, all_started, prerequisite, mandate_id=mandate_all,
            )
            completed_prerequisite = self.record_check(
                root, completed_prerequisite["revision"], prerequisite, criterion,
                mandate_id=mandate_all, feature_id=feature["id"],
            )

            input_path.write_text("changed dependency input\n", encoding="utf-8")
            partial = self.call(root, "implement", completed_prerequisite["revision"], data={
                "feature_id": feature["id"], "phase": "start",
                "mode": "PARTIAL", "task_ids": [selected["id"]],
                "replace_mandate_id": mandate_all,
            })
            mandate_partial = _mandate_id(partial)
            self.assertEqual(_mandate_task_projection_ids(partial), [selected["id"]])
            self.assertEqual(_mandate(partial)["next_task"], selected["id"])
            feature_view = _selected_feature(partial)
            self.assertEqual(feature_view["tasks"][0]["status"], "COMPLETED")
            self.assertEqual(feature_view["tasks"][1]["status"], "READY")
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "implement", partial["revision"], data={
                    "feature_id": feature["id"], "task_id": prerequisite["id"],
                    "phase": "begin", "mandate_id": mandate_partial,
                })
            self.assertEqual(raised.exception.code, "MANDATE_SCOPE")

            completed_selected = self.report_success(
                root, partial, selected, mandate_id=mandate_partial,
            )
            completed_selected = self.record_check(
                root, completed_selected["revision"], selected, criterion,
                mandate_id=mandate_partial, feature_id=feature["id"],
            )
            self.assertEqual(_mandate(completed_selected)["status"], "FINISHED")

    def test_partial_keeps_verified_pre_mandate_dependency_without_replay(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            created = self.call(root, "specify", 0, data={
                **spec_request("Verified prerequisite before scope"),
                "increments": [
                    {"title": "Prepare", "outcome": "The input is prepared."},
                    {"title": "Deliver", "outcome": "Deliver the prepared input."},
                ],
                "tasks": [
                    {"title": "Prepare input", "increment_index": 0, "criteria": [0]},
                    {"title": "Deliver input", "increment_index": 1, "criteria": [0], "depends_on": [0]},
                ],
            })
            feature = _selected_feature(created)
            prerequisite, dependent = feature["tasks"]
            criterion = feature["criteria"][0]
            reported = self.report_success(root, created, prerequisite)
            checked = self.record_check(root, reported["revision"], prerequisite, criterion)
            self.assertEqual(_selected_feature(checked)["tasks"][0]["status"], "COMPLETED")
            start = {"phase": "start", "feature_id": feature["id"], "task_ids": [dependent["id"]]}
            ledger = root / ".evospec" / "continuity.json"
            evidence = json.loads(ledger.read_bytes())
            self.assertFalse(evidence.get("mandates"))

            spec = root / "specs" / feature["directory"] / "spec.md"
            original = spec.read_bytes()
            _ = spec.write_bytes(original.replace(b"The input is prepared.", b"The input is sorted."))
            divergent = _tree_snapshot(root)
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "implement", checked["revision"], data=start)
            self.assertEqual(raised.exception.code, "MANDATE_DEPENDENCY_SCOPE")
            self.assertIn(prerequisite["id"], str(raised.exception))
            self.assertEqual(_tree_snapshot(root), divergent)
            _ = spec.write_bytes(original)

            partial = self.call(root, "implement", checked["revision"], data=start)
            mandate_id = _mandate_id(partial)
            self.assertEqual(_mandate_task_projection_ids(partial), [dependent["id"]])
            self.assertEqual(_mandate(partial)["next_task"], dependent["id"])
            self.assertEqual(_selected_feature(partial)["tasks"][0]["status"], "COMPLETED")
            with self.assertRaises(ContinuityError) as replay:
                self.call(root, "implement", partial["revision"], data={
                    "phase": "begin", "task_id": prerequisite["id"], "mandate_id": mandate_id,
                })
            self.assertEqual(replay.exception.code, "MANDATE_SCOPE")
            delivered = self.report_success(root, partial, dependent, mandate_id=mandate_id)
            verified = self.record_check(root, delivered["revision"], dependent, criterion, mandate_id=mandate_id)
            self.assertEqual(_mandate(verified)["status"], "FINISHED")
            saved = json.loads(ledger.read_bytes())
            self.assertEqual(saved["attempts"][:1], evidence["attempts"])
            self.assertEqual(saved["checks"][:1], evidence["checks"])
            self.assertEqual([item["task_id"] for item in saved["attempts"]], [prerequisite["id"], dependent["id"]])

    def test_all_queues_only_needed_later_increment_prerequisites_before_current_work(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            created = self.call(root, "specify", 0, data={
                **spec_request("Cross-Increment prerequisites"),
                "increments": [
                    {"title": "Current", "outcome": "Use a prepared dependency."},
                    {"title": "Later", "outcome": "Provide the dependency and other work."},
                ],
                "tasks": [
                    {"title": "Unrelated later work", "increment_index": 1, "criteria": [0]},
                    {"title": "Prepare prerequisite", "increment_index": 1, "criteria": [0]},
                    {"title": "Finish prerequisite", "increment_index": 1, "criteria": [0], "depends_on": [1]},
                    {"title": "Deliver current work", "increment_index": 0, "criteria": [0], "depends_on": [2]},
                ],
            })
            feature = _selected_feature(created)
            unrelated, prepare, prerequisite, dependent = feature["tasks"]
            before = _tree_snapshot(root)
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "implement", created["revision"], data={
                    "phase": "start", "feature_id": feature["id"], "task_ids": [dependent["id"]],
                })
            self.assertEqual(raised.exception.code, "MANDATE_DEPENDENCY_SCOPE")
            self.assertIn(prerequisite["id"], str(raised.exception))
            self.assertEqual(_tree_snapshot(root), before)
            current = self.call(root, "implement", created["revision"], data={
                "phase": "start", "feature_id": feature["id"], "mode": "ALL",
            })
            mandate_id = _mandate_id(current)
            for task in (prepare, prerequisite, dependent):
                self.assertEqual(_mandate(current)["next_task"], task["id"])
                reported = self.report_success(root, current, task, mandate_id=mandate_id)
                current = self.record_check(root, reported["revision"], task, feature["criteria"][0], mandate_id=mandate_id)
            self.assertEqual(_mandate(current)["next_task"], unrelated["id"])

    def test_completed_intermediate_does_not_hide_stale_transitive_prerequisite(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            created = self.call(root, "specify", 0, data={
                **spec_request("Stale transitive prerequisite"),
                "increments": [
                    {"title": "Deliver", "outcome": "Deliver the result."},
                    {"title": "Assemble", "outcome": "Assemble the result."},
                    {"title": "Prepare", "outcome": "Prepare the old input."},
                ],
                "tasks": [
                    {"title": "Prepare", "increment_index": 2, "criteria": [0]},
                    {"title": "Assemble", "increment_index": 1, "criteria": [0], "depends_on": [0]},
                    {"title": "Deliver", "increment_index": 0, "criteria": [0], "depends_on": [1]},
                    {"title": "Unrelated", "increment_index": 2, "criteria": [0]},
                ],
            })
            feature = _selected_feature(created)
            prepare, assemble, deliver, unrelated = feature["tasks"]
            criterion = feature["criteria"][0]
            start: dict[str, object] = {"phase": "start", "feature_id": feature["id"]}
            current = self.call(root, "implement", created["revision"], data=start)
            original = _mandate_id(current)
            for task in (prepare, assemble):
                reported = self.report_success(root, current, task, mandate_id=original)
                current = self.record_check(root, reported["revision"], task, criterion, mandate_id=original)
            self.assertEqual(_mandate(current)["next_task"], deliver["id"])
            partial_start = {**start, "task_ids": [deliver["id"]]}
            partial = self.call(root, "implement", current["revision"], data=partial_start)
            self.assertEqual(_mandate(partial)["next_task"], deliver["id"])

            spec = root / "specs" / feature["directory"] / "spec.md"
            _ = spec.write_bytes(spec.read_bytes().replace(b"Prepare the old input.", b"Prepare the new input."))
            changed = self.call(root, "change", partial["revision"], data={"feature_id": feature["id"]})
            tasks = _selected_feature(changed)["tasks"]
            self.assertEqual([task["status"] for task in tasks], ["READY", "COMPLETED", "READY", "READY"])
            before = _tree_snapshot(root)
            with self.assertRaises(ContinuityError) as refused:
                self.call(root, "implement", changed["revision"], data=partial_start)
            self.assertEqual(refused.exception.code, "MANDATE_DEPENDENCY_SCOPE")
            self.assertIn(prepare["id"], str(refused.exception))
            with self.assertRaises(ContinuityError) as refused:
                self.call(root, "implement", changed["revision"], data={
                    "phase": "begin", "task_id": deliver["id"], "mandate_id": _mandate_id(partial),
                })
            self.assertEqual(refused.exception.code, "TASK_NOT_ELIGIBLE")
            self.assertEqual(_tree_snapshot(root), before)

            restored = self.call(root, "implement", changed["revision"], data={
                **start, "mode": "ALL", "replace_mandate_id": _mandate_id(partial),
            })
            self.assertEqual(_mandate(restored)["next_task"], prepare["id"])
            mandate = _mandate_id(restored)
            reported = self.report_success(root, restored, prepare, mandate_id=mandate)
            checked = self.record_check(root, reported["revision"], prepare, criterion, mandate_id=mandate)
            self.assertEqual(_mandate(checked)["next_task"], deliver["id"])
            started = self.call(root, "implement", checked["revision"], data={
                "phase": "begin", "task_id": deliver["id"], "mandate_id": mandate,
            })
            saved = ContinuityPersistence(root).load()
            assert saved is not None
            self.assertEqual(started["execution"], saved["execution"])
            self.assertEqual(saved["attempts"][-1]["status"], "STARTED")
            self.assertEqual([attempt["task_id"] for attempt in saved["attempts"]], [
                prepare["id"], assemble["id"], prepare["id"], deliver["id"],
            ])
            self.assertEqual(saved["task_states"][unrelated["id"]]["attempts"], 0)

    def test_unfinished_all_can_be_narrowed_and_explicitly_restored_at_safe_boundary(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            request = spec_request("Explicit temporary narrowing")
            increments = request.get("increments")
            tasks = request.get("tasks")
            if not _record_views(increments) or not _record_views(tasks):
                self.fail("expected the standard Increment and Task fixtures")
            request["increments"] = increments[:2]
            request["tasks"] = tasks[:2]
            created = self.call(root, "specify", 0, data=request)
            feature = _selected_feature(created)
            all_started = self.call(root, "implement", created["revision"], data={
                "feature_id": feature["id"], "phase": "start", "mode": "ALL",
            })
            original_all = _mandate_id(all_started)
            task = feature["tasks"][0]

            narrowed = self.call(root, "implement", all_started["revision"], data={
                "feature_id": feature["id"], "phase": "start",
                "mode": "PARTIAL", "task_ids": [task["id"]],
                "replace_mandate_id": original_all,
            })
            narrowed_id = _mandate_id(narrowed)
            self.assertNotEqual(narrowed_id, original_all)
            self.assertEqual(_mandate(narrowed)["task_ids"], [task["id"]])
            before_continuation = (
                root / ".evospec" / "continuity.json"
            ).read_bytes()
            continued = self.call(root, "implement", narrowed["revision"], data={
                "feature_id": feature["id"], "phase": "start",
            })
            self.assertEqual(_mandate_id(continued), narrowed_id)
            self.assertEqual(
                (root / ".evospec" / "continuity.json").read_bytes(),
                before_continuation,
            )

            paused = self.seed_legacy_pause(root, narrowed["revision"], data={
                "feature_id": feature["id"], "mandate_id": narrowed_id,
                "reason": "Hold the exact narrowed scope.",
            })
            paused_state = (root / ".evospec" / "continuity.json").read_bytes()
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "implement", paused["revision"], data={
                    "feature_id": feature["id"], "phase": "start", "mode": "ALL",
                    "replace_mandate_id": narrowed_id,
                })
            self.assertEqual(raised.exception.code, "FEATURE_PAUSED")
            self.assertEqual(
                (root / ".evospec" / "continuity.json").read_bytes(),
                paused_state,
            )
            resumed = self.call(root, "resume", paused["revision"], data={
                "feature_id": feature["id"], "mandate_id": narrowed_id,
            })
            restored = self.call(root, "implement", resumed["revision"], data={
                "feature_id": feature["id"], "phase": "start", "mode": "ALL",
            })
            restored_id = _mandate_id(restored)
            self.assertNotIn(restored_id, (original_all, narrowed_id))
            self.assertEqual(_mandate(restored)["mode"], "ALL")
            self.assertEqual(_mandate_task_projection_ids(restored), [
                item["id"] for item in feature["tasks"]
            ])
            saved = json.loads(
                (root / ".evospec" / "continuity.json").read_text(encoding="utf-8"),
            )
            self.assertEqual(
                [item["id"] for item in saved["mandate_history"]],
                [original_all, narrowed_id],
            )
            self.assertEqual(
                saved["mandates"][feature["id"]]["id"], restored_id,
            )
            self.assertEqual(saved["attempts"], [])

    def test_partial_task_bounds_require_transitive_dependencies(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            request = spec_request("Transitive partial scope")
            task_requests = request.get("tasks")
            if not _record_views(task_requests) or len(task_requests) < 3:
                self.fail("expected three Task fixtures")
            task_requests[1]["depends_on"] = [0]
            task_requests[2]["depends_on"] = [1]
            created = self.call(root, "specify", 0, data=request)
            feature = _selected_feature(created)
            first, second, third = feature["tasks"]
            for bound_ids in ([third["id"]], [second["id"], third["id"]]):
                with self.subTest(bound_ids=bound_ids), self.assertRaises(ContinuityError) as raised:
                    self.call(root, "implement", created["revision"], data={
                        "feature_id": feature["id"], "phase": "start",
                        "mode": "PARTIAL", "task_ids": bound_ids,
                    })
                self.assertEqual(raised.exception.code, "MANDATE_DEPENDENCY_SCOPE")

            started = self.call(root, "implement", created["revision"], data={
                "feature_id": feature["id"], "phase": "start",
                "mode": "PARTIAL",
                "task_ids": [third["id"], first["id"], second["id"]],
            })
            self.assertEqual(_mandate(started)["task_ids"], [
                third["id"], first["id"], second["id"],
            ])
            self.assertEqual(
                _mandate_task_projection_ids(started),
                [first["id"], second["id"], third["id"]],
            )
            self.assertEqual(_mandate(started)["next_task"], first["id"])

    def test_partial_empty_increment_requires_a_scoped_task_before_start(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            created = self.call(root, "specify", 0, data={
                "title": "Empty Increment partial scope",
                "outcome": "Deliver the selected Increment without widening the mandate.",
                "criteria": [
                    {
                        "description": "The selected Increment check passes.",
                        "check_kind": "python-unittest",
                        "check_target": "tests.test_continuity",
                    },
                    {
                        "description": "The unrelated Increment check passes.",
                        "check_kind": "python-unittest",
                        "check_target": "tests.test_continuity",
                    },
                ],
                "increments": [
                    {"title": "Initially empty", "outcome": "Complete the selected work."},
                    {"title": "Unrelated", "outcome": "Complete separate work."},
                ],
                "tasks": [{
                    "title": "Unrelated task",
                    "description": "Stay outside the selected partial scope.",
                    "increment_index": 1,
                    "criteria": [1],
                    "depends_on": [],
                }],
            })
            feature = _selected_feature(created)
            empty_increment, unrelated_increment = feature["increments"]
            selected_criterion, unrelated_criterion = feature["criteria"]
            unrelated_task = feature["tasks"][0]
            state_path = root / ".evospec" / "continuity.json"
            state_before = state_path.read_bytes()

            for data in (
                {
                    "feature_id": feature["id"], "phase": "start",
                    "mode": "PARTIAL", "increment_ids": [empty_increment["id"]],
                },
                {
                    "feature_id": feature["id"], "phase": "start",
                    "mode": "PARTIAL", "task_ids": [unrelated_task["id"]],
                    "increment_ids": [empty_increment["id"]],
                },
            ):
                with self.subTest(data=data), self.assertRaises(ContinuityError) as raised:
                    self.call(root, "implement", created["revision"], data=data)
                self.assertEqual(
                    raised.exception.code, "PARTIAL_INCREMENT_REQUIRES_TASK",
                )
                self.assertIn(empty_increment["id"], str(raised.exception))
                self.assertIn("add a Task", str(raised.exception))
                self.assertEqual(state_path.read_bytes(), state_before)
                persisted = json.loads(state_before)
                self.assertEqual(persisted["revision"], created["revision"])

            added = self.call(root, "tasks", created["revision"], data={
                "feature_id": feature["id"],
                "task_title": "Implement the selected Increment",
                "task_description": "Stay linked to the selected Increment and criterion.",
                "increment_id": empty_increment["id"],
                "criteria_ids": [selected_criterion["id"]],
                "depends_on": [],
            })
            scoped_task = _selected_feature(added)["tasks"][-1]
            self.assertEqual(scoped_task["increment_id"], empty_increment["id"])
            self.assertEqual(scoped_task["criteria_ids"], [selected_criterion["id"]])

            started = self.call(root, "implement", added["revision"], data={
                "feature_id": feature["id"], "phase": "start", "mode": "PARTIAL",
                "increment_ids": [empty_increment["id"]],
            })
            mandate_id = _mandate_id(started)
            self.assertEqual(_mandate(started)["criterion_ids"], [selected_criterion["id"]])
            self.assertEqual(_mandate(started)["increment_ids"], [empty_increment["id"]])
            self.assertEqual(
                _mandate_task_projection_ids(started), [scoped_task["id"]],
            )
            self.assertNotIn(
                unrelated_criterion["id"], _mandate_criterion_ids(started),
            )
            self.assertNotIn(
                unrelated_increment["id"], _mandate_increment_ids(started),
            )

            completed = self.report_success(
                root, started, scoped_task, mandate_id=mandate_id,
            )
            completed = self.record_check(
                root, completed["revision"], scoped_task,
                _selected_feature(completed)["criteria"][0],
                mandate_id=mandate_id, feature_id=feature["id"],
            )
            self.assertEqual(_mandate(completed)["status"], "FINISHED")
            self.assertEqual(
                _mandate(completed)["criterion_ids"], [selected_criterion["id"]],
            )
            unrelated_after = next(
                task for task in _selected_feature(completed)["tasks"]
                if task["id"] == unrelated_task["id"]
            )
            self.assertEqual(unrelated_after["attempts"], 0)
            self.assertEqual(
                next(
                    item for item in _mandate_criteria(completed)
                    if item.get("id") == selected_criterion["id"]
                )["status"],
                "PASSING",
            )

    def test_partial_increment_replacement_revalidates_inherited_task_coverage(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            created = self.call(root, "specify", 0, data={
                "title": "Inherited Increment replacement",
                "outcome": "Replace stale bounded work without widening scope.",
                "criteria": [{
                    "description": "The selected Increment check passes.",
                    "check_kind": "python-unittest",
                    "check_target": "tests.test_continuity",
                }],
                "increments": [
                    {"title": "Selected Increment", "outcome": "Complete selected work."},
                    {"title": "Unrelated Increment", "outcome": "Keep unrelated work separate."},
                ],
                "tasks": [
                    {
                        "title": "Selected task",
                        "description": "This is the selected Increment's only Task.",
                        "increment_index": 0,
                        "criteria": [0],
                        "depends_on": [],
                    },
                    {
                        "title": "Unrelated task",
                        "description": "This Task remains outside the selected Increment.",
                        "increment_index": 1,
                        "criteria": [0],
                        "depends_on": [],
                    },
                ],
            })
            feature = _selected_feature(created)
            selected_increment = feature["increments"][0]
            selected_task = feature["tasks"][0]
            selected_criterion = feature["criteria"][0]
            started = self.call(root, "implement", created["revision"], data={
                "feature_id": feature["id"], "phase": "start",
                "mode": "PARTIAL",
                "increment_ids": [selected_increment["id"]],
            })
            mandate_id = _mandate_id(started)
            self.assertEqual(_mandate_task_projection_ids(started), [selected_task["id"]])

            tasks_path = root / "specs" / feature["directory"] / "tasks.md"
            task_document = tasks_path.read_text(encoding="utf-8")
            task_heading = (
                f'### <a name="{selected_task["id"]}"></a> {selected_task["title"]}'
            )
            task_start = task_document.index(task_heading)
            next_task_start = task_document.index("\n### <a name=", task_start)
            tasks_path.write_text(
                task_document[:task_start] + task_document[next_task_start:],
                encoding="utf-8",
            )
            proposed = self.call(root, "status", None)
            reconciled = self.call(root, "use", proposed["revision"], data={"feature_id": feature["id"]})
            self.assertEqual(_mandate(reconciled)["status"], "STALE_SCOPE")

            state_path = root / ".evospec" / "continuity.json"
            state_before = state_path.read_bytes()
            state_before_value = json.loads(state_before)
            self.assertEqual(state_before_value["revision"], reconciled["revision"])
            self.assertEqual(
                state_before_value["mandates"][feature["id"]]["id"], mandate_id,
            )
            replacement_requests: list[tuple[dict[str, object], str]] = [
                (
                    {
                        "feature_id": feature["id"], "phase": "start",
                        "replace_mandate_id": mandate_id,
                    },
                    "PARTIAL_INCREMENT_REQUIRES_TASK",
                ),
                (
                    {
                        "feature_id": feature["id"], "phase": "start",
                        "mode": "PARTIAL",
                        "increment_ids": [selected_increment["id"]],
                        "replace_mandate_id": mandate_id,
                    },
                    "PARTIAL_INCREMENT_REQUIRES_TASK",
                ),
                (
                    {
                        "feature_id": feature["id"], "phase": "start",
                        "mode": "ALL",
                        "increment_ids": [selected_increment["id"]],
                        "replace_mandate_id": mandate_id,
                    },
                    "INVALID_REQUEST",
                ),
                (
                    {
                        "feature_id": feature["id"], "phase": "start",
                        "mode": "PARTIAL",
                        "increment_ids": ["S-" + "0" * 32],
                        "replace_mandate_id": mandate_id,
                    },
                    "INVALID_REQUEST",
                ),
            ]
            for data, expected_code in replacement_requests:
                with self.subTest(data=data), self.assertRaises(ContinuityError) as raised:
                    self.call(root, "implement", reconciled["revision"], data=data)
                self.assertEqual(raised.exception.code, expected_code)
                if expected_code == "PARTIAL_INCREMENT_REQUIRES_TASK":
                    self.assertIn("plan and add a Task", str(raised.exception))
                    self.assertIn(selected_increment["id"], str(raised.exception))
                self.assertEqual(state_path.read_bytes(), state_before)
                self.assertEqual(json.loads(state_path.read_bytes()), state_before_value)
                self.assertEqual(
                    _mandate_id(reconciled), state_before_value["mandates"][feature["id"]]["id"],
                )

            task_alias = "T-restored-scope"
            replacement_task_definition = (
                f"### `{task_alias}` — Restore the selected Increment Task\n"
                f"- Increment: `{selected_increment['id']}`\n"
                f"- Criteria: `{selected_criterion['id']}`\n"
                "- Depends on: none\n"
                "- Description:\n"
                "  Keep the admitted replacement inside the selected Increment.\n\n"
            )
            task_document = tasks_path.read_text(encoding="utf-8")
            generated_start = "<!-- evospec-notes:start -->"
            self.assertIn(generated_start, task_document)
            tasks_path.write_text(
                task_document.replace(
                    generated_start, replacement_task_definition + generated_start, 1,
                ),
                encoding="utf-8",
            )
            proposed = self.call(root, "status", None)
            self.assertIsNone(proposed["status"])
            admitted = self.call(root, "change", proposed["revision"], data={"feature_id": feature["id"]})
            replacement_task = next(
                task for task in _selected_feature(admitted)["tasks"]
                if task["title"] == "Restore the selected Increment Task"
            )
            self.assertNotEqual(replacement_task["id"], selected_task["id"])
            self.assertEqual(replacement_task["increment_id"], selected_increment["id"])
            self.assertEqual(replacement_task["criteria_ids"], [selected_criterion["id"]])

            replacement = self.call(root, "implement", admitted["revision"], data={
                "feature_id": feature["id"], "phase": "start",
                "replace_mandate_id": mandate_id,
            })
            self.assertNotEqual(_mandate_id(replacement), mandate_id)
            self.assertEqual(_mandate(replacement)["mode"], "PARTIAL")
            self.assertEqual(
                _mandate_increment_ids(replacement), [selected_increment["id"]],
            )
            self.assertEqual(
                _mandate_criterion_ids(replacement), [selected_criterion["id"]],
            )
            self.assertEqual(
                _mandate_task_projection_ids(replacement), [replacement_task["id"]],
            )

    def test_partial_increment_scope_queues_only_its_tasks_and_allows_scoped_growth(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            created = self.call(root, "specify", 0, data=spec_request())
            feature = _selected_feature(created)
            first_increment, other_increment = feature["increments"][:2]
            first_task = feature["tasks"][0]
            started = self.call(root, "implement", created["revision"], data={
                "feature_id": feature["id"], "phase": "start",
                "mode": "PARTIAL", "increment_ids": [first_increment["id"]],
            })
            mandate_id = _mandate_id(started)
            self.assertEqual(_mandate(started)["task_ids"], [])
            self.assertEqual(_mandate(started)["increment_ids"], [first_increment["id"]])
            self.assertEqual(
                _mandate_task_projection_ids(started),
                [first_task["id"]],
            )

            added = self.call(root, "tasks", started["revision"], data={
                "feature_id": feature["id"], "mandate_id": mandate_id,
                "task_title": "Extend the selected Increment",
                "increment_id": first_increment["id"],
                "criteria_ids": [feature["criteria"][0]["id"]],
                "depends_on": [first_task["id"]],
            })
            dynamic_task = _selected_feature(added)["tasks"][-1]
            self.assertEqual(
                _mandate_task_projection_ids(added),
                [first_task["id"], dynamic_task["id"]],
            )
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "tasks", added["revision"], data={
                    "feature_id": feature["id"], "mandate_id": mandate_id,
                    "task_title": "Escape the selected Increment",
                    "increment_id": other_increment["id"],
                    "criteria_ids": [feature["criteria"][0]["id"]],
                })
            self.assertEqual(raised.exception.code, "MANDATE_SCOPE")

            completed = self.report_success(
                root, added, first_task, mandate_id=mandate_id,
            )
            completed = self.record_check(
                root, completed["revision"], first_task,
                _selected_feature(completed)["criteria"][0],
                mandate_id=mandate_id, feature_id=feature["id"],
            )
            completed = self.report_success(
                root, completed, dynamic_task, mandate_id=mandate_id,
            )
            completed = self.record_check(
                root, completed["revision"], dynamic_task,
                _selected_feature(completed)["criteria"][0],
                mandate_id=mandate_id, feature_id=feature["id"],
            )
            mandate = _mandate(completed)
            self.assertEqual(mandate["status"], "FINISHED")
            self.assertEqual(
                [item["id"] for item in _mandate_increments(completed)],
                [first_increment["id"]],
            )
            self.assertEqual(_selected_feature(completed)["status"], "OPEN")
            with self.assertRaises(ContinuityError) as raised:
                self.accept_feature(root, completed, mandate_id=mandate_id)
            self.assertEqual(raised.exception.code, "PARTIAL_MANDATE_CANNOT_ACCEPT")
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "close", completed["revision"], data={
                    "feature_id": feature["id"], "mandate_id": mandate_id,
                    "acceptance_id": "D-" + "f" * 32,
                })
            self.assertEqual(raised.exception.code, "PARTIAL_MANDATE_CANNOT_CLOSE")
            close_readiness = _selected_feature(completed)["close_readiness"]
            if not _record(close_readiness):
                self.fail("expected typed Feature close readiness")
            blockers = close_readiness.get("blockers")
            if not _text_list(blockers):
                self.fail("expected typed Feature close blockers")
            self.assertTrue(any("Tasks are not complete" in blocker for blocker in blockers))
            self.assertFalse(any("partial implementation" in blocker for blocker in blockers))

            continued = self.call(root, "implement", completed["revision"], data={
                "feature_id": feature["id"], "phase": "start",
            })
            self.assertEqual(continued["revision"], completed["revision"])
            self.assertEqual(_mandate_id(continued), mandate_id)
            all_started = self.call(root, "implement", continued["revision"], data={
                "feature_id": feature["id"], "phase": "start", "mode": "ALL",
            })
            self.assertNotEqual(_mandate_id(all_started), mandate_id)
            self.assertEqual(_mandate(all_started)["mode"], "ALL")
            self.assertEqual(
                _mandate(all_started)["increment_ids"],
                [item["id"] for item in feature["increments"]],
            )

    def test_partial_scope_ignores_unselected_drift_and_fences_selected_task_drift(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            created = self.call(root, "specify", 0, data=spec_request())
            feature = _selected_feature(created)
            first_increment, second_increment = feature["increments"][:2]
            started = self.call(root, "implement", created["revision"], data={
                "feature_id": feature["id"], "phase": "start",
                "mode": "PARTIAL", "increment_ids": [first_increment["id"]],
            })
            mandate_id = _mandate_id(started)
            spec_path = root / "specs" / feature["directory"] / "spec.md"
            original = spec_path.read_text(encoding="utf-8")
            spec_path.write_text(
                original.replace(
                    second_increment["outcome"],
                    "An unrelated Increment outcome changed.",
                ),
                encoding="utf-8",
            )
            proposed = self.call(root, "status", None)
            reconciled = self.call(root, "use", proposed["revision"], data={"feature_id": feature["id"]})
            self.assertEqual(_mandate(reconciled)["id"], mandate_id)
            self.assertEqual(_mandate(reconciled)["status"], "PENDING")

            spec_path.write_text(
                spec_path.read_text(encoding="utf-8").replace(
                    first_increment["outcome"],
                    "The selected Increment outcome changed.",
                ),
                encoding="utf-8",
            )
            proposed = self.call(root, "status", None)
            reconciled = self.call(root, "use", proposed["revision"], data={"feature_id": feature["id"]})
            self.assertEqual(_mandate(reconciled)["status"], "STALE_SCOPE")
            replacement = self.call(root, "implement", reconciled["revision"], data={
                "feature_id": feature["id"], "phase": "start",
                "mode": "PARTIAL", "increment_ids": [first_increment["id"]],
                "replace_mandate_id": mandate_id,
            })
            mandate_id = _mandate_id(replacement)

            tasks_path = root / "specs" / feature["directory"] / "tasks.md"
            tasks_path.write_text(
                tasks_path.read_text(encoding="utf-8").replace(
                    "Keep the recorded outcome distinct from its checks.",
                    "A selected Task definition has changed.",
                    1,
                ),
                encoding="utf-8",
            )
            proposed = self.call(root, "status", None)
            reconciled = self.call(root, "use", proposed["revision"], data={"feature_id": feature["id"]})
            self.assertEqual(_mandate(reconciled)["status"], "STALE_SCOPE")
            replacement = self.call(root, "implement", reconciled["revision"], data={
                "feature_id": feature["id"], "phase": "start",
                "mode": "PARTIAL", "increment_ids": [first_increment["id"]],
                "replace_mandate_id": mandate_id,
            })
            self.assertNotEqual(_mandate_id(replacement), mandate_id)
            self.assertEqual(_mandate(replacement)["status"], "PENDING")

    def test_partial_pause_recovery_and_read_queries_do_not_widen_or_write(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            created = self.call(root, "specify", 0, data=spec_request())
            feature = _selected_feature(created)
            task, other_task = feature["tasks"][:2]
            started = self.call(root, "implement", created["revision"], data={
                "feature_id": feature["id"], "phase": "start",
                "mode": "PARTIAL", "task_ids": [task["id"]],
            })
            mandate_id = _mandate_id(started)

            before_reads = {
                path.relative_to(root): path.read_bytes()
                for path in root.rglob("*") if path.is_file()
            }
            for operation in ("status", "tasks", "use"):
                self.call(root, operation, None)
            self.assertEqual(before_reads, {
                path.relative_to(root): path.read_bytes()
                for path in root.rglob("*") if path.is_file()
            })

            paused = self.seed_legacy_pause(root, started["revision"], data={
                "feature_id": feature["id"], "mandate_id": mandate_id,
                "reason": "Pause the exact bounded work.",
            })
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "implement", paused["revision"], data={
                    "feature_id": feature["id"], "task_id": task["id"],
                    "phase": "begin", "mandate_id": mandate_id,
                })
            self.assertEqual(raised.exception.code, "FEATURE_PAUSED")
            resumed = self.call(root, "resume", paused["revision"], data={
                "feature_id": feature["id"], "mandate_id": mandate_id,
            })
            checkpointed = self.call(root, "implement", resumed["revision"], data={
                "feature_id": feature["id"], "task_id": task["id"],
                "phase": "begin", "mandate_id": mandate_id,
            })
            unknown = self.call(root, "implement", checkpointed["revision"], data={
                "feature_id": feature["id"], "task_id": task["id"],
                "phase": "report", "result": "UNKNOWN",
                "report": "The exact attempt outcome remains unknown.",
                "mandate_id": mandate_id,
            })
            unknown_bytes = {
                path.relative_to(root): path.read_bytes()
                for path in root.rglob("*") if path.is_file()
            }
            for operation in ("status", "tasks", "use"):
                self.call(root, operation, None)
            self.assertEqual(unknown_bytes, {
                path.relative_to(root): path.read_bytes()
                for path in root.rglob("*") if path.is_file()
            })
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "implement", unknown["revision"], data={
                    "feature_id": feature["id"], "task_id": other_task["id"],
                    "phase": "begin", "mandate_id": mandate_id,
                })
            self.assertEqual(raised.exception.code, "MANDATE_SCOPE")

            reconciled = self.call(root, "resume", unknown["revision"], data={
                "feature_id": feature["id"], "task_id": task["id"],
                "reconcile": "INCOMPLETE",
                "evidence_ref": "review:partial-attempt-remains-incomplete",
                "mandate_id": mandate_id,
            })
            self.assertIsNone(reconciled["execution"])
            self.assertEqual(_mandate(reconciled)["task_ids"], [task["id"]])
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "implement", reconciled["revision"], data={
                    "feature_id": feature["id"], "task_id": task["id"],
                    "phase": "report", "result": "SUCCEEDED",
                    "report": "A replay must not be accepted.",
                    "mandate_id": mandate_id,
                })
            self.assertEqual(raised.exception.code, "NO_ACTIVE_ATTEMPT")

    def test_reconciled_scope_change_stales_mandate_until_exact_replacement(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            created = self.call(root, "specify", 0, data=spec_request("Mandate scope change"))
            feature = _selected_feature(created)
            started = self.call(root, "implement", created["revision"], data={
                "feature_id": feature["id"], "phase": "start", "mode": "ALL",
            })
            old_mandate = _mandate(started)
            spec_path = root / "specs" / feature["directory"] / "spec.md"
            spec_path.write_text(
                spec_path.read_text(encoding="utf-8").replace(
                    "The focused regression suite passes.",
                    "The accepted criterion has an explicitly revised definition.",
                ),
                encoding="utf-8",
            )
            proposed = self.call(root, "status", None)
            reconciled = self.call(root, "use", proposed["revision"], data={"feature_id": feature["id"]})
            stale = _mandate(reconciled)
            self.assertEqual(stale["id"], old_mandate["id"])
            self.assertEqual(stale["status"], "STALE_SCOPE")
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "accept", reconciled["revision"], data={
                    "feature_id": feature["id"],
                    "mandate_id": old_mandate["id"],
                    "reason": "This must not accept a stale scope.",
                })
            self.assertEqual(raised.exception.code, "MANDATE_STALE_SCOPE")
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "implement", reconciled["revision"], data={
                    "feature_id": feature["id"], "task_id": feature["tasks"][0]["id"],
                    "phase": "begin",
                })
            self.assertEqual(raised.exception.code, "MANDATE_MISMATCH")
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "implement", reconciled["revision"], data={
                    "feature_id": feature["id"], "task_id": feature["tasks"][0]["id"],
                    "phase": "begin", "mandate_id": old_mandate["id"],
                })
            self.assertEqual(raised.exception.code, "MANDATE_STALE_SCOPE")

            restarted = self.call(root, "implement", reconciled["revision"], data={
                "feature_id": feature["id"], "phase": "start", "mode": "ALL",
                "replace_mandate_id": old_mandate["id"],
            })
            new_mandate = _mandate(restarted)
            self.assertNotEqual(new_mandate["id"], old_mandate["id"])
            self.assertEqual(new_mandate["source_revision"], reconciled["revision"])
            self.assertEqual(new_mandate["status"], "PENDING")
            self.assertEqual(restarted["revision"], reconciled["revision"] + 1)

    def test_feature_mandates_can_be_replaced_in_reverse_creation_order(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            session_a, session_b = "ses_ac1_history_a", "ses_ac1_history_b"
            created_a = self.call(
                root, "specify", 0, session_a, spec_request("History Feature A"),
            )
            feature_a = _selected_feature(created_a)
            created_b = self.call(
                root, "specify", created_a["revision"], session_b,
                spec_request("History Feature B"),
            )
            feature_b = _selected_feature(created_b)
            task_a, task_b = feature_a["tasks"][0], feature_b["tasks"][0]
            criterion_a, criterion_b = feature_a["criteria"][0], feature_b["criteria"][0]

            started_a = self.call(root, "implement", created_b["revision"], session_a, {
                "feature_id": feature_a["id"], "phase": "start", "mode": "ALL",
            })
            mandate_a_id = _mandate_id(started_a)
            started_b = self.call(root, "implement", started_a["revision"], session_b, {
                "feature_id": feature_b["id"], "phase": "start", "mode": "ALL",
            })
            mandate_b_id = _mandate_id(started_b)
            recorded_a = _mandate(started_a)["recorded_revision"]
            recorded_b = _mandate(started_b)["recorded_revision"]
            if type(recorded_a) is not int or type(recorded_b) is not int:
                self.fail("expected integer mandate creation revisions")
            self.assertLess(recorded_a, recorded_b)

            revision = started_b["revision"]
            for feature, task, criterion, mandate_id, session in (
                (feature_a, task_a, criterion_a, mandate_a_id, session_a),
                (feature_b, task_b, criterion_b, mandate_b_id, session_b),
            ):
                begun = self.call(root, "implement", revision, session, {
                    "feature_id": feature["id"], "task_id": task["id"],
                    "mandate_id": mandate_id, "phase": "begin",
                })
                reported = self.call(root, "implement", begun["revision"], session, {
                    "feature_id": feature["id"], "task_id": task["id"],
                    "mandate_id": mandate_id, "phase": "report",
                    "result": "SUCCEEDED", "report": f"Completed {feature['title']}.",
                })
                checked = self.record_check(
                    root, reported["revision"], task, criterion,
                    mandate_id=mandate_id, session=session,
                    feature_id=feature["id"],
                )
                revision = checked["revision"]

            for feature, outcome in (
                (feature_a, "Feature A has a materially revised outcome."),
                (feature_b, "Feature B has a materially revised outcome."),
            ):
                spec_path = root / "specs" / feature["directory"] / "spec.md"
                spec_path.write_text(
                    spec_path.read_text(encoding="utf-8").replace(
                        "Deliver the complete user-visible outcome.", outcome,
                    ),
                    encoding="utf-8",
                )

            reconciled: dict[str, _ContinuityView] = {}
            for feature, mandate_id, session in (
                (feature_b, mandate_b_id, session_b),
                (feature_a, mandate_a_id, session_a),
            ):
                drifted = self.call(root, "status", None, session)
                self.assertIsNone(drifted["status"])
                self.assertEqual(_mandate_id(drifted), mandate_id)
                self.assertEqual(_mandate(drifted)["status"], "STALE_SCOPE")
                reconciled[feature["id"]] = self.call(
                    root, "use", drifted["revision"], session, {
                        "feature_id": feature["id"],
                    },
                )
                self.assertEqual(_mandate_id(reconciled[feature["id"]]), mandate_id)
                self.assertEqual(
                    _mandate(reconciled[feature["id"]])["status"], "STALE_SCOPE",
                )

            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "implement", reconciled[feature_a["id"]]["revision"], session_b, {
                    "feature_id": feature_b["id"], "task_id": feature_b["tasks"][1]["id"],
                    "mandate_id": mandate_b_id, "phase": "begin",
                })
            self.assertEqual(raised.exception.code, "MANDATE_STALE_SCOPE")

            replaced_b = self.call(root, "implement", reconciled[feature_a["id"]]["revision"], session_b, {
                "feature_id": feature_b["id"], "phase": "start", "mode": "ALL",
                "replace_mandate_id": mandate_b_id,
            })
            new_mandate_b_id = _mandate_id(replaced_b)
            replaced_a = self.call(root, "implement", replaced_b["revision"], session_a, {
                "feature_id": feature_a["id"], "phase": "start", "mode": "ALL",
                "replace_mandate_id": mandate_a_id,
            })
            new_mandate_a_id = _mandate_id(replaced_a)

            saved = json.loads(
                (root / ".evospec" / "continuity.json").read_text(encoding="utf-8"),
            )
            history = saved["mandate_history"]
            self.assertEqual(
                [item["id"] for item in history], [mandate_b_id, mandate_a_id],
            )
            self.assertEqual(
                [item["feature_id"] for item in history],
                [feature_b["id"], feature_a["id"]],
            )
            self.assertEqual(
                set(saved["mandates"]), {feature_a["id"], feature_b["id"]},
            )
            self.assertEqual(saved["mandates"][feature_a["id"]]["id"], new_mandate_a_id)
            self.assertEqual(saved["mandates"][feature_b["id"]]["id"], new_mandate_b_id)
            attempts_by_task = {item["task_id"]: item for item in saved["attempts"]}
            checks_by_task = {item["task_id"]: item for item in saved["checks"]}
            self.assertEqual(attempts_by_task[task_a["id"]]["mandate_id"], mandate_a_id)
            self.assertEqual(attempts_by_task[task_b["id"]]["mandate_id"], mandate_b_id)
            self.assertEqual(checks_by_task[task_a["id"]]["mandate_id"], mandate_a_id)
            self.assertEqual(checks_by_task[task_b["id"]]["mandate_id"], mandate_b_id)
            self.assertEqual(
                {item["id"] for item in history[0]["criteria"]},
                {item["id"] for item in feature_b["criteria"]},
            )
            self.assertEqual(
                {item["id"] for item in history[1]["criteria"]},
                {item["id"] for item in feature_a["criteria"]},
            )
            self.assertEqual(
                {item["id"] for item in history[0]["increments"]},
                {item["id"] for item in feature_b["increments"]},
            )
            self.assertEqual(
                {item["id"] for item in history[1]["increments"]},
                {item["id"] for item in feature_a["increments"]},
            )

    def test_feature_mandates_are_local_while_unknown_execution_stays_global(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            session_a = "ses_ac1_feature_a"
            session_b = "ses_ac1_feature_b"
            recovery_session = "ses_ac1_feature_recovery"

            def one_increment_request(title: str) -> dict[str, object]:
                request = spec_request(title)
                increments = request.get("increments")
                tasks = request.get("tasks")
                if (
                    not _record_views(increments) or not increments
                    or not _record_views(tasks) or not tasks
                ):
                    raise AssertionError("expected the fixture's Increment and Task requests")
                request["increments"] = [increments[0]]
                request["tasks"] = [tasks[0]]
                return request

            created_a = self.call(
                root, "specify", 0, session_a, one_increment_request("Feature A"),
            )
            feature_a = _selected_feature(created_a)
            created_b = self.call(
                root, "specify", created_a["revision"], session_b,
                one_increment_request("Feature B"),
            )
            feature_b = _selected_feature(created_b)
            task_a, criterion_a = feature_a["tasks"][0], feature_a["criteria"][0]
            task_b, criterion_b = feature_b["tasks"][0], feature_b["criteria"][0]

            started_a = self.call(root, "implement", created_b["revision"], session_a, {
                "feature_id": feature_a["id"], "phase": "start", "mode": "ALL",
            })
            mandate_a_id = _mandate_id(started_a)
            paused_a = self.seed_legacy_pause(root, started_a["revision"], session_a, {
                "feature_id": feature_a["id"], "mandate_id": mandate_a_id,
                "reason": "Keep Feature A paused while Feature B is completed.",
            })
            self.assertEqual(_mandate(paused_a)["status"], "PAUSED")

            feature_b_spec = root / "specs" / feature_b["directory"] / "spec.md"
            original_b_spec = feature_b_spec.read_text(encoding="utf-8")
            feature_b_spec.write_text(
                original_b_spec.replace(
                    "Deliver the complete user-visible outcome.",
                    "Deliver Feature B's independently revised outcome.",
                ),
                encoding="utf-8",
            )
            b_status = self.call(root, "status", None, session_b)
            self.assertIsNone(b_status["status"])
            reconciled_b = self.call(root, "use", b_status["revision"], session_b, {
                "feature_id": feature_b["id"],
            })
            selected_a = self.call(root, "status", None, session_a)
            self.assertEqual(_mandate_id(selected_a), mandate_a_id)
            self.assertEqual(_mandate(selected_a)["status"], "PAUSED")

            started_b = self.call(root, "implement", reconciled_b["revision"], session_b, {
                "feature_id": feature_b["id"], "phase": "start", "mode": "ALL",
            })
            mandate_b_id = _mandate_id(started_b)
            begun_b = self.call(root, "implement", started_b["revision"], session_b, {
                "feature_id": feature_b["id"], "task_id": task_b["id"],
                "mandate_id": mandate_b_id, "phase": "begin",
            })
            reported_b = self.call(root, "implement", begun_b["revision"], session_b, {
                "feature_id": feature_b["id"], "task_id": task_b["id"],
                "mandate_id": mandate_b_id, "phase": "report",
                "result": "SUCCEEDED", "report": "Feature B work completed.",
            })
            checked_b = self.record_check(
                root, reported_b["revision"], task_b, criterion_b,
                mandate_id=mandate_b_id, session=session_b,
                feature_id=feature_b["id"],
            )
            self.assertEqual(_mandate(checked_b)["status"], "FINISHED")
            self.assertEqual(_mandate_id(self.call(root, "status", None, session_a)), mandate_a_id)

            resumed_a = self.call(root, "resume", checked_b["revision"], session_a, {
                "feature_id": feature_a["id"], "mandate_id": mandate_a_id,
            })
            self.assertEqual(_mandate(resumed_a)["id"], mandate_a_id)
            self.assertEqual(_mandate(resumed_a)["status"], "PENDING")
            checkpointed_a = self.call(root, "implement", resumed_a["revision"], session_a, {
                "feature_id": feature_a["id"], "task_id": task_a["id"],
                "mandate_id": mandate_a_id, "phase": "begin",
                "report": "Feature A checkpoint before simulated effects.",
            })
            self.assertEqual(checkpointed_a.get("execution_feature_id"), feature_a["id"])
            active_attempt = checkpointed_a.get("active_attempt")
            self.assertIsNotNone(active_attempt)
            assert active_attempt is not None
            self.assertEqual(active_attempt["feature_id"], feature_a["id"])
            self.assertEqual(active_attempt["task_id"], task_a["id"])
            self.assertEqual(active_attempt["mandate_id"], mandate_a_id)

            blocked_attempts: tuple[tuple[str, dict[str, object], str], ...] = (
                (
                    "implement",
                    {
                        "feature_id": feature_b["id"], "task_id": task_b["id"],
                        "mandate_id": mandate_b_id, "phase": "begin",
                    },
                    "EXECUTION_BUSY",
                ),
                (
                    "implement",
                    {
                        "feature_id": feature_b["id"], "phase": "start",
                        "mode": "ALL", "replace_mandate_id": mandate_b_id,
                    },
                    "EXECUTION_BUSY",
                ),
                (
                    "implement",
                    {
                        "feature_id": feature_a["id"], "phase": "start",
                        "mode": "ALL", "replace_mandate_id": mandate_a_id,
                    },
                    "EXECUTION_BUSY",
                ),
            )
            for operation, data, expected in blocked_attempts:
                with self.assertRaises(ContinuityError) as raised:
                    self.call(
                        root, operation, checkpointed_a["revision"], session_b, data,
                    )
                self.assertEqual(raised.exception.code, expected)

            selected_while_a_unknown = self.call(
                root, "status", None, session_a,
            )
            self.assertEqual(selected_while_a_unknown.get("selected_feature_id"), feature_a["id"])
            self.assertEqual(selected_while_a_unknown.get("execution_feature_id"), feature_a["id"])
            self.assertEqual(
                _mandate(selected_while_a_unknown)["status"], "UNKNOWN_EFFECT",
            )
            feature_b_view = next(
                item for item in _features(selected_while_a_unknown)
                if item["id"] == feature_b["id"]
            )
            feature_b_mandate = feature_b_view.get("mandate")
            self.assertIsNotNone(feature_b_mandate)
            assert feature_b_mandate is not None
            self.assertEqual(feature_b_mandate["id"], mandate_b_id)
            self.assertEqual(feature_b_mandate["status"], "FINISHED")

            b_plan = root / "specs" / feature_b["directory"] / "plan.md"
            b_plan.write_text(
                b_plan.read_text(encoding="utf-8")
                .replace("Build each increment in order", "Refine Feature B's plan"),
                encoding="utf-8",
            )
            drifted_b = self.call(root, "status", None, session_b)
            self.assertEqual(_selected_feature(drifted_b)["id"], feature_b["id"])

            for task_id, supplied_mandate, expected in (
                (task_a["id"], None, "MANDATE_MISMATCH"),
                (task_b["id"], mandate_a_id, "TASK_MISMATCH"),
            ):
                data: dict[str, object] = {
                    "feature_id": feature_a["id"], "task_id": task_id,
                    "reconcile": "COMPLETE", "evidence_ref": "fixture:observed-a",
                }
                if supplied_mandate is not None:
                    data["mandate_id"] = supplied_mandate
                with self.assertRaises(ContinuityError) as raised:
                    self.call(
                        root, "resume", checkpointed_a["revision"],
                        recovery_session, data,
                    )
                self.assertEqual(raised.exception.code, expected)

            recovered_a = self.call(
                root, "resume", checkpointed_a["revision"], recovery_session, {
                    "feature_id": feature_a["id"], "task_id": task_a["id"],
                    "mandate_id": mandate_a_id, "reconcile": "COMPLETE",
                    "evidence_ref": "fixture:observed-a",
                },
            )
            self.assertIsNone(recovered_a.get("active_attempt"))
            reconciled_b_plan = self.call(
                root, "use", recovered_a["revision"], session_b, {
                    "feature_id": feature_b["id"],
                },
            )
            self.assertEqual(_mandate(reconciled_b_plan)["id"], mandate_b_id)
            self.assertEqual(_mandate(reconciled_b_plan)["status"], "FINISHED")

            self.record_check(
                root, reconciled_b_plan["revision"], task_a, criterion_a,
                mandate_id=mandate_a_id, session=session_a,
                feature_id=feature_a["id"],
            )
            returned_a = self.call(root, "status", None, session_a)
            returned_b = self.call(root, "status", None, session_b)
            self.assertEqual(_selected_feature(returned_a)["id"], feature_a["id"])
            self.assertEqual(_mandate_id(returned_a), mandate_a_id)
            self.assertEqual(_mandate(returned_a)["status"], "FINISHED")
            self.assertEqual(_selected_feature(returned_b)["id"], feature_b["id"])
            self.assertEqual(_mandate_id(returned_b), mandate_b_id)
            self.assertEqual(_mandate(returned_b)["status"], "FINISHED")
            repeated_a = self.call(root, "implement", returned_a["revision"], session_a, {
                "feature_id": feature_a["id"], "phase": "start", "mode": "ALL",
                "replace_mandate_id": mandate_a_id,
            })
            self.assertEqual(repeated_a["revision"], returned_a["revision"])
            self.assertEqual(_mandate_id(repeated_a), mandate_a_id)

            saved = json.loads(
                (root / ".evospec" / "continuity.json").read_text(encoding="utf-8"),
            )
            self.assertEqual(
                {feature_a["id"], feature_b["id"]}, set(saved["mandates"]),
            )
            self.assertEqual(saved["mandates"][feature_a["id"]]["id"], mandate_a_id)
            self.assertEqual(saved["mandates"][feature_b["id"]]["id"], mandate_b_id)
            self.assertEqual(
                [item["mandate_id"] for item in saved["attempts"]],
                [mandate_b_id, mandate_a_id],
            )
            self.assertEqual(
                {item["mandate_id"] for item in saved["checks"]},
                {mandate_a_id, mandate_b_id},
            )
            recovered_attempt = next(
                item for item in saved["attempts"] if item["task_id"] == task_a["id"]
            )
            self.assertEqual(recovered_attempt["status"], "RECONCILED_COMPLETE")
            self.assertEqual(recovered_attempt["mandate_id"], mandate_a_id)
            self.assertEqual(recovered_attempt["evidence_ref"], "fixture:observed-a")

    def test_mandate_binds_normative_outcomes_but_allows_titles_notes_and_plan_refinement(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            created = self.call(root, "specify", 0, data=spec_request())
            feature = _selected_feature(created)
            criterion = feature["criteria"][0]
            task = feature["tasks"][0]
            first_increment = feature["increments"][0]
            started = self.call(root, "implement", created["revision"], data={
                "feature_id": feature["id"], "phase": "start", "mode": "ALL",
            })
            original_mandate_id = _mandate_id(started)
            checkpointed = self.call(root, "implement", started["revision"], data={
                "feature_id": feature["id"], "task_id": task["id"],
                "mandate_id": original_mandate_id, "phase": "begin",
            })
            reported = self.call(root, "implement", checkpointed["revision"], data={
                "feature_id": feature["id"], "task_id": task["id"],
                "mandate_id": original_mandate_id, "phase": "report",
                "result": "SUCCEEDED", "report": "The first Task effect completed.",
            })
            self.record_check(
                root, reported["revision"], task, criterion,
                mandate_id=original_mandate_id, feature_id=feature["id"],
            )

            spec_path = root / "specs" / feature["directory"] / "spec.md"
            original_spec = spec_path.read_text(encoding="utf-8")
            titled_spec = original_spec.replace(
                "# Three increment Feature", "# Display title changed",
            ).replace(
                f"**{first_increment['title']}**", "**Renamed increment for display**",
            ).replace(
                "<!-- evospec-notes:start -->\n<!-- evospec-notes:end -->",
                "<!-- evospec-notes:start -->\nThese notes are non-normative.\n<!-- evospec-notes:end -->",
            ).replace("\n", "\r\n")
            spec_path.write_bytes(titled_spec.encode("utf-8"))
            title_status = self.call(root, "status", None)
            self.assertIsNone(title_status["status"])
            self.assertEqual(_mandate_id(title_status), original_mandate_id)
            self.assertEqual(_mandate(title_status)["status"], "PENDING")
            reconciled_titles = self.call(root, "change", title_status["revision"], data={"feature_id": feature["id"]})
            titled_feature = _selected_feature(reconciled_titles)
            self.assertEqual(titled_feature["title"], "Display title changed")
            self.assertEqual(titled_feature["increments"][0]["id"], first_increment["id"])
            self.assertEqual(_mandate_id(reconciled_titles), original_mandate_id)
            self.assertEqual(_mandate(reconciled_titles)["status"], "PENDING")

            normalized_spec = spec_path.read_text(encoding="utf-8").replace(
                "\r\n", "\n",
            ).replace(
                "These notes are non-normative.",
                "Formatting and notes do not change the accepted Outcome.",
            )
            spec_path.write_bytes(normalized_spec.encode("utf-8"))
            format_status = self.call(root, "status", None)
            document_changes = format_status.get("document_changes")
            self.assertIsNotNone(document_changes)
            assert document_changes is not None
            self.assertIn(
                f"specs/{feature['directory']}/spec.md",
                document_changes["format_notes"],
            )
            reconciled_format = self.call(
                root, "change", format_status["revision"], data={
                    "feature_id": feature["id"],
                },
            )
            self.assertEqual(_mandate_id(reconciled_format), original_mandate_id)
            self.assertEqual(_mandate(reconciled_format)["status"], "PENDING")

            technical_plan = (
                f"Increment `{first_increment['id']}` — technical refinement 2:\n"
                "Use a bounded JSON parse around local storage reads; keep valid "
                "records and return an empty list for malformed storage."
            )
            refined_plan = self.call(root, "plan", reconciled_format["revision"], data={
                "feature_id": feature["id"], "plan": technical_plan,
            })
            self.assertIn(first_increment["id"], _selected_feature(refined_plan)["plan"])
            self.assertIn("bounded JSON parse", _selected_feature(refined_plan)["plan"])
            self.assertEqual(_mandate_id(refined_plan), original_mandate_id)
            self.assertEqual(_mandate(refined_plan)["status"], "PENDING")
            self.assertEqual(
                [item["id"] for item in _mandate_increments(refined_plan)],
                [item["id"] for item in feature["increments"]],
            )

            current_spec = spec_path.read_text(encoding="utf-8")
            spec_path.write_text(
                current_spec.replace(
                    "Deliver the complete user-visible outcome.",
                    "Deliver the revised normative Feature outcome.",
                ),
                encoding="utf-8",
            )
            outcome_status = self.call(root, "status", None)
            self.assertEqual(_mandate(outcome_status)["status"], "STALE_SCOPE")
            reconciled_outcome = self.call(
                root, "change", outcome_status["revision"], data={
                    "feature_id": feature["id"],
                },
            )
            self.assertEqual(_mandate(reconciled_outcome)["status"], "STALE_SCOPE")
            self.assertEqual(
                _criterion_check(
                    _selected_feature(reconciled_outcome)["criteria"][0]
                ).get("mandate_id"),
                original_mandate_id,
            )
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "implement", reconciled_outcome["revision"], data={
                    "feature_id": feature["id"], "task_id": task["id"],
                    "mandate_id": original_mandate_id, "phase": "begin",
                })
            self.assertEqual(raised.exception.code, "MANDATE_STALE_SCOPE")
            replaced_outcome = self.call(root, "implement", reconciled_outcome["revision"], data={
                "feature_id": feature["id"], "phase": "start", "mode": "ALL",
            })
            outcome_mandate_id = _mandate_id(replaced_outcome)
            self.assertNotEqual(outcome_mandate_id, original_mandate_id)
            self.assertEqual(_mandate(replaced_outcome)["status"], "PENDING")

            current_spec = spec_path.read_text(encoding="utf-8")
            spec_path.write_text(
                current_spec.replace(
                    first_increment["outcome"],
                    "A changed normative Increment outcome requiring new authority.",
                ),
                encoding="utf-8",
            )
            increment_status = self.call(root, "status", None)
            self.assertEqual(_mandate(increment_status)["status"], "STALE_SCOPE")
            reconciled_increment = self.call(
                root, "change", increment_status["revision"], data={
                    "feature_id": feature["id"],
                },
            )
            self.assertEqual(_mandate(reconciled_increment)["status"], "STALE_SCOPE")
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "implement", reconciled_increment["revision"], data={
                    "feature_id": feature["id"], "task_id": task["id"],
                    "mandate_id": outcome_mandate_id, "phase": "begin",
                })
            self.assertEqual(raised.exception.code, "MANDATE_STALE_SCOPE")
            replaced_increment = self.call(
                root, "implement", reconciled_increment["revision"], data={
                    "feature_id": feature["id"], "phase": "start", "mode": "ALL",
                    "replace_mandate_id": outcome_mandate_id,
                },
            )
            self.assertNotEqual(_mandate_id(replaced_increment), outcome_mandate_id)
            saved = json.loads(
                (root / ".evospec" / "continuity.json").read_text(encoding="utf-8"),
            )
            self.assertEqual(
                [item["id"] for item in saved["mandate_history"]],
                [original_mandate_id, outcome_mandate_id],
            )
            self.assertEqual(
                saved["checks"][0]["mandate_id"], original_mandate_id,
                "old check provenance remains unchanged after exact replacements",
            )
            self.assertEqual(saved["attempts"][0]["task_id"], task["id"])
            self.assertEqual(saved["attempts"][0]["mandate_id"], original_mandate_id)
            self.assertEqual(saved["attempts"][0]["status"], "REPORTED")

    def test_legacy_unbound_mandate_keeps_exact_unknown_recovery_and_history(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            created = self.call(root, "specify", 0, data={
                **spec_request("Legacy unbound mandate"),
                "increments": [],
                "tasks": [{"title": "Legacy checkpoint", "criteria": [0]}],
                "plan": "",
            })
            feature = _selected_feature(created)
            task = feature["tasks"][0]
            started = self.call(root, "implement", created["revision"], data={
                "feature_id": feature["id"], "phase": "start", "mode": "ALL",
            })
            mandate_id = _mandate_id(started)
            checkpointed = self.call(root, "implement", started["revision"], data={
                "feature_id": feature["id"], "task_id": task["id"],
                "mandate_id": mandate_id, "phase": "begin",
            })

            state_path = root / ".evospec" / "continuity.json"
            saved = json.loads(state_path.read_text(encoding="utf-8"))
            legacy_mandate = saved.pop("mandates").pop(feature["id"])
            legacy_mandate.pop("outcome_digest")
            saved.pop("mandate_history")
            saved["mandate"] = legacy_mandate
            state_path.write_text(
                json.dumps(saved, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
                encoding="utf-8",
            )

            recovered_status = self.call(root, "status", None, "ses_ac1_legacy_recovery")
            self.assertEqual(_mandate(recovered_status)["id"], mandate_id)
            self.assertEqual(_mandate(recovered_status)["status"], "STALE_SCOPE")
            self.assertEqual(recovered_status.get("execution_feature_id"), feature["id"])
            legacy_active_attempt = recovered_status.get("active_attempt")
            self.assertIsNotNone(legacy_active_attempt)
            assert legacy_active_attempt is not None
            self.assertEqual(legacy_active_attempt["mandate_id"], mandate_id)
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "implement", checkpointed["revision"], data={
                    "feature_id": feature["id"], "task_id": task["id"],
                    "mandate_id": mandate_id, "phase": "begin",
                })
            self.assertEqual(raised.exception.code, "MANDATE_STALE_SCOPE")
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "resume", checkpointed["revision"], "ses_ac1_legacy_recovery", {
                    "feature_id": feature["id"], "task_id": task["id"],
                    "reconcile": "INCOMPLETE", "evidence_ref": "fixture:legacy-observation",
                })
            self.assertEqual(raised.exception.code, "MANDATE_MISMATCH")

            exact_recovery = self.call(
                root, "resume", checkpointed["revision"], "ses_ac1_legacy_recovery", {
                    "feature_id": feature["id"], "task_id": task["id"],
                    "mandate_id": mandate_id, "reconcile": "INCOMPLETE",
                    "evidence_ref": "fixture:legacy-observation",
                },
            )
            self.assertIsNone(exact_recovery.get("active_attempt"))
            replacement = self.call(root, "implement", exact_recovery["revision"], data={
                "feature_id": feature["id"], "phase": "start", "mode": "ALL",
            })
            self.assertNotEqual(_mandate_id(replacement), mandate_id)
            saved = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertNotIn("mandate", saved)
            self.assertEqual(saved["mandate_history"], [legacy_mandate])
            self.assertEqual(saved["attempts"][0]["mandate_id"], mandate_id)
            self.assertEqual(
                saved["attempts"][0]["evidence_ref"], "fixture:legacy-observation",
            )

    def test_cyclic_markdown_task_dependencies_remain_conflicted_under_a_mandate(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            created = self.call(root, "specify", 0, data={
                **spec_request("Reject task cycles"),
                "increments": [],
                "tasks": [
                    {"title": "Task A", "criteria": [0]},
                    {"title": "Task B", "criteria": [0], "depends_on": [0]},
                ],
                "plan": "",
            })
            feature = _selected_feature(created)
            task_a, task_b = feature["tasks"]
            started = self.call(root, "implement", created["revision"], data={
                "feature_id": feature["id"], "phase": "start", "mode": "ALL",
            })
            tasks_path = root / "specs" / feature["directory"] / "tasks.md"
            content = tasks_path.read_text(encoding="utf-8")
            task_a_start = content.index(f'### <a name="{task_a["id"]}"></a> Task A\n')
            dependency_line = content.index("- Depends on: none\n", task_a_start)
            content = (
                content[:dependency_line]
                + f"- Depends on: `{task_b['id']}`\n"
                + content[dependency_line + len("- Depends on: none\n"):]
            )
            tasks_path.write_text(content, encoding="utf-8")
            marker = root / ".evospec" / "continuity.json"
            before_status = marker.read_bytes()

            status = self.call(root, "status", None)

            self.assertEqual(status["status"], "DOCUMENT_CONFLICT")
            self.assertEqual(_features(status), [])
            self.assertEqual(marker.read_bytes(), before_status)
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "change", started["revision"], data={"feature_id": feature["id"]})
            self.assertEqual(raised.exception.code, "DOCUMENT_DIVERGED")
            self.assertEqual(marker.read_bytes(), before_status)
            self.assertIn(task_b["id"], tasks_path.read_text(encoding="utf-8"))

    def test_task_progress_cannot_be_changed_by_manual_events(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            created = self.call(root, "specify", 0, data={
                **spec_request("Task lifecycle events"),
                "increments": [],
                "tasks": [{"title": "Implement one scoped behavior", "criteria": [0]}],
                "plan": "",
            })
            feature = _selected_feature(created)
            task, criterion = feature["tasks"][0], feature["criteria"][0]
            started = self.call(root, "implement", created["revision"], data={
                "feature_id": feature["id"], "phase": "start", "mode": "ALL",
            })
            mandate_id = _mandate_id(started)
            begun = self.call(root, "implement", started["revision"], data={
                "feature_id": feature["id"], "task_id": task["id"],
                "phase": "begin", "mandate_id": mandate_id,
            })
            reported = self.call(root, "implement", begun["revision"], data={
                "feature_id": feature["id"], "task_id": task["id"],
                "phase": "report", "mandate_id": mandate_id,
                "result": "SUCCEEDED", "report": "The scoped behavior is implemented.",
            })
            checked = self.record_check(
                root, reported["revision"], task, criterion,
                mandate_id=mandate_id, feature_id=feature["id"],
            )
            self.assertEqual(_selected_feature(checked)["tasks"][0]["status"], "COMPLETED")
            lifecycle_data = {
                "feature_id": feature["id"], "task_id": task["id"],
                "mandate_id": mandate_id, "reason": "Keep this status transition explicit.",
                "evidence_ref": "fixture:task-lifecycle-observation",
            }
            files_before = {
                path.relative_to(root): path.read_bytes()
                for path in root.rglob("*") if path.is_file()
            }
            with self.assertRaises(ContinuityError) as raised:
                self.call(
                    root, "tasks", checked["revision"] - 1,
                    data={**lifecycle_data, "task_event": "BLOCKED"},
                )
            self.assertEqual(raised.exception.code, "STALE_REVISION")
            with self.assertRaises(ContinuityError) as raised:
                self.call(
                    root, "tasks", checked["revision"],
                    data={**lifecycle_data, "task_event": "DONE"},
                )
            self.assertEqual(raised.exception.code, "INVALID_REQUEST")
            with self.assertRaises(ContinuityError) as raised:
                self.call(
                    root, "tasks", checked["revision"],
                    data={**lifecycle_data, "task_event": "BLOCKED", "evidence_ref": ""},
                )
            self.assertEqual(raised.exception.code, "INVALID_REQUEST")
            self.assertEqual(files_before, {
                path.relative_to(root): path.read_bytes()
                for path in root.rglob("*") if path.is_file()
            })

            for event in ("BLOCKED", "CANCELED", "REOPENED"):
                with self.subTest(event=event), self.assertRaises(ContinuityError) as raised:
                    self.call(root, "tasks", checked["revision"], data={**lifecycle_data, "task_event": event})
                self.assertEqual(raised.exception.code, "INVALID_REQUEST")
            before_old = _selected_feature(self.call(root, "status", None))["tasks"][0]
            self.assertEqual((before_old["id"], before_old["status"]), (task["id"], "COMPLETED"))
            marker = root / ".evospec" / "continuity.json"
            old = json.loads(marker.read_bytes())
            old["revision"] += 1
            old["task_events"] = [{
                "task_id": task["id"], "event": "BLOCKED", "reason": "Historical manual event",
                "recorded_revision": old["revision"], "session_id": "legacy-session",
                "evidence_ref": "fixture:task-lifecycle-observation", "attempt_count": 1,
            }]
            _ = marker.write_text(json.dumps(old), encoding="utf-8")
            snapshot = _tree_snapshot(root)
            preserved = _selected_feature(self.call(root, "status", None))["tasks"][0]
            self.assertEqual((preserved["id"], preserved["status"], preserved["attempts"]), (task["id"], "BLOCKED", 1))
            self.assertEqual(_tree_snapshot(root), snapshot)

    def test_mandated_unknown_attempt_is_visible_and_reconciled_in_a_fresh_session(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            session_a = "ses_ac1_primary_123"
            session_b = "ses_ac1_recovery_456"
            created = self.call(root, "specify", 0, session_a, {
                **spec_request("Mandated recovery"),
                "increments": [],
                "tasks": [
                    {"title": "Checkpoint the first Task", "criteria": [0]},
                    {"title": "Continue to the next Task", "criteria": [0]},
                ],
                "plan": "",
            })
            feature = _selected_feature(created)
            first_task, next_task = feature["tasks"]
            started = self.call(root, "implement", created["revision"], session_a, {
                "feature_id": feature["id"], "phase": "start", "mode": "ALL",
            })
            mandate_id = _mandate_id(started)
            self.call(root, "implement", started["revision"], session_a, {
                "feature_id": feature["id"], "task_id": first_task["id"],
                "phase": "begin", "mandate_id": mandate_id,
                "report": "Checkpoint before simulated host effects.",
            })
            recovered_status = self.call(root, "status", None, session_b)
            recovery = _selected_feature(recovered_status)["technical_readiness"]
            self.assertEqual((recovery["status"], recovery["next_action"]), ("BLOCKED", "RECONCILE"))
            recovered_mandate = _mandate(recovered_status)
            self.assertEqual(recovered_mandate["id"], mandate_id)
            self.assertEqual(recovered_mandate["feature_id"], feature["id"])
            self.assertEqual(recovered_mandate["mode"], "ALL")
            self.assertEqual(recovered_mandate["status"], "UNKNOWN_EFFECT")
            self.assertIsNone(recovered_mandate["next_task"])
            active_attempt = recovered_status.get("active_attempt")
            if active_attempt is None:
                self.fail("expected the persisted Task attempt checkpoint")
            self.assertEqual(active_attempt["task_id"], first_task["id"])
            self.assertEqual(
                active_attempt["checkpoint"], "Checkpoint before simulated host effects.",
            )
            self.assertEqual(active_attempt["session_id"], session_a)
            projected_task = _selected_feature(recovered_status)["tasks"][0]
            self.assertEqual(projected_task["status"], "OUTCOME_UNKNOWN")
            attempt_history = projected_task.get("attempt_history")
            if attempt_history is None:
                self.fail("expected the projected Task attempt history")
            self.assertEqual(attempt_history[0]["mandate_id"], mandate_id)

            for phase_data, expected_code in (
                (
                    {
                        "feature_id": feature["id"], "task_id": first_task["id"],
                        "phase": "begin", "mandate_id": mandate_id,
                    },
                    "EXECUTION_BUSY",
                ),
                (
                    {
                        "feature_id": feature["id"], "task_id": first_task["id"],
                        "phase": "report", "mandate_id": mandate_id,
                        "result": "SUCCEEDED", "report": "Do not retarget the first session.",
                    },
                    "OUTCOME_UNKNOWN",
                ),
            ):
                with self.assertRaises(ContinuityError) as raised:
                    self.call(root, "implement", recovered_status["revision"], session_b, phase_data)
                self.assertEqual(raised.exception.code, expected_code)
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "resume", recovered_status["revision"], session_b, {
                    "feature_id": feature["id"], "task_id": first_task["id"],
                    "reconcile": "COMPLETE",
                    "evidence_ref": "fixture:observed-effect",
                })
            self.assertEqual(raised.exception.code, "MANDATE_MISMATCH")
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "resume", recovered_status["revision"], session_b, {
                    "feature_id": feature["id"], "task_id": next_task["id"],
                    "mandate_id": mandate_id, "reconcile": "COMPLETE",
                    "evidence_ref": "fixture:wrong-task",
                })
            self.assertEqual(raised.exception.code, "TASK_MISMATCH")

            reconciled = self.call(root, "resume", recovered_status["revision"], session_b, {
                "feature_id": feature["id"], "task_id": first_task["id"],
                "mandate_id": mandate_id, "reconcile": "COMPLETE",
                "evidence_ref": "fixture:observed-effect",
            })
            self.assertIsNone(reconciled.get("active_attempt"))
            self.assertEqual(
                _selected_feature(reconciled)["tasks"][0]["status"], "REPORTED",
            )
            self.assertNotEqual(_mandate(reconciled)["next_task"], first_task["id"])
            self.assertEqual(_mandate(reconciled)["next_task"], next_task["id"])
            self.assertNotIn("next_verification", _mandate(reconciled))
            persisted = json.loads(
                (root / ".evospec" / "continuity.json").read_text(encoding="utf-8"),
            )
            self.assertEqual(len(persisted["attempts"]), 1)
            self.assertEqual(persisted["attempts"][0]["evidence_ref"], "fixture:observed-effect")
            self.assertEqual(persisted["attempts"][0]["mandate_id"], mandate_id)
            checked = self.record_check(
                root, reconciled["revision"], first_task, feature["criteria"][0],
                mandate_id=mandate_id, session=session_b, feature_id=feature["id"],
            )
            self.assertEqual(_selected_feature(checked)["tasks"][0]["status"], "COMPLETED")
            self.assertEqual(_mandate(checked)["next_task"], next_task["id"])
            self.assertEqual(_selected_feature(checked)["status"], "OPEN")
            self.assertEqual(
                len(json.loads(
                    (root / ".evospec" / "continuity.json").read_text(encoding="utf-8"),
                )["attempts"]),
                1,
                "fresh-session recovery does not replay or duplicate the original attempt",
            )

    def test_checkpoint_unknown_outcome_requires_reconciliation_and_external_return_preserves_work(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            current = self.call(root, "specify", 0, data=spec_request("Blue button sequence"))
            feature = _selected_feature(current)
            task = feature["tasks"][0]
            current = self.call(root, "implement", current["revision"], data={
                "task_id": task["id"], "phase": "begin",
                "report": "Checkpoint before changing the blue button.",
            })
            self.assertEqual(_execution(current)["task_id"], task["id"])
            self.assertEqual(_selected_feature(current)["tasks"][0]["status"], "OUTCOME_UNKNOWN")
            second_session = self.call(root, "status", None, "ses_ac0_restarted_789")
            self.assertEqual(_execution(second_session)["task_id"], task["id"])
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "implement", current["revision"], "ses_ac0_restarted_789", {
                    "task_id": task["id"], "phase": "begin",
                })
            self.assertEqual(raised.exception.code, "EXECUTION_BUSY")

            paused = self.seed_legacy_pause(root, current["revision"], data={
                "reason": "An unrelated urgent fix needs a detour.",
                "detour_kind": "EXTERNAL",
                "detour_title": "Keep unrelated external changes",
                "return_task_id": task["id"],
            })
            external = root / "external-change.txt"
            external.write_text("preserved unrelated user change", encoding="utf-8")
            returned = self.call(root, "resume", paused["revision"], data={
                "task_id": task["id"], "reconcile": "INCOMPLETE",
                "evidence_ref": "manual-review:external-change-preserved",
                "detour_summary": "External change kept; return to blue button task.",
            })
            self.assertEqual(external.read_text(encoding="utf-8"), "preserved unrelated user change")
            self.assertEqual(returned["execution"], None)
            self.assertEqual(_selected_feature(returned)["tasks"][0]["status"], "READY")
            attempts = json.loads((root / ".evospec" / "continuity.json").read_text(encoding="utf-8"))["attempts"]
            self.assertEqual([item["status"] for item in attempts], ["RECONCILED_INCOMPLETE"])
            result_decision = _selected_feature(returned)["decisions"][-1]
            result_question = result_decision["question"]
            if not isinstance(result_question, str):
                self.fail("expected recorded decision question")
            self.assertIn("Detour result for", result_question)
            self.assertIn("recorded by session", result_question)
            self.assertEqual(_selected_feature(returned)["criteria"][0]["check"], None)

    def test_related_and_external_detours_require_a_return_and_recorded_result(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            principal = self.call(root, "specify", 0, data=spec_request("Principal work"))
            principal_feature = _selected_feature(principal)
            other = self.call(root, "specify", principal["revision"], data=spec_request("Other work"))
            other_task_id = _selected_feature(other)["tasks"][0]["id"]
            principal_task_id = principal_feature["tasks"][0]["id"]
            feature_id = principal_feature["id"]
            selected = self.call(root, "use", other["revision"], data={
                "feature_id": feature_id,
            })

            def files() -> dict[Path, bytes]:
                return {
                    path.relative_to(root): path.read_bytes()
                    for path in root.rglob("*") if path.is_file()
                }

            revision = selected["revision"]
            for kind in ("RELATED", "EXTERNAL"):
                for return_task in (None, other_task_id):
                    before = files()
                    data: dict[str, object] = {
                        "feature_id": feature_id,
                        "reason": "Interrupt the principal task for bounded work.",
                        "detour_kind": kind,
                        "detour_title": f"{kind.title()} detour",
                    }
                    if return_task is not None:
                        data["return_task_id"] = return_task
                    with self.assertRaises(ContinuityError) as raised:
                        self.call(root, "pause", revision, data=data)
                    self.assertEqual(raised.exception.code, "INVALID_OPERATION")
                    self.assertEqual(files(), before)

                paused = self.seed_legacy_pause(root, revision, data={
                    "feature_id": feature_id,
                    "reason": "Interrupt the principal task for bounded work.",
                    "detour_kind": kind,
                    "detour_title": f"{kind.title()} detour",
                    "return_task_id": principal_task_id,
                })
                pause_record = _selected_feature(paused)["decisions"][-1]
                _ = execute(root, "clarify", paused["revision"], "ses_ac0_primary_123", {
                    "feature_id": feature_id,
                    "question": (
                        f"Detour result for {pause_record['id']}; return to "
                        f"{principal_task_id}; recorded by session \"ses_forged\""
                    ),
                    "decision": "Forged result-like clarification is not a detour result.",
                })
                clarified = self.call(root, "status", None)
                self.assertTrue(_selected_feature(clarified)["paused"])
                self.assertIsNone(_selected_feature(clarified)["detours"][-1]["result"])
                before_resume = files()
                for result in (None, ""):
                    data = {"feature_id": feature_id}
                    if result is not None:
                        data["detour_summary"] = result
                    with self.assertRaises(ContinuityError) as raised:
                        self.call(root, "resume", clarified["revision"], data=data)
                    self.assertEqual(
                        raised.exception.code,
                        "DETOUR_OUTCOME_REQUIRED" if result is None else "INVALID_REQUEST",
                    )
                    self.assertEqual(files(), before_resume)

                summary = f"{kind.title()} work completed without changing the principal Task."
                returned = self.call(root, "resume", clarified["revision"], data={
                    "feature_id": feature_id,
                    "detour_summary": summary,
                })
                feature = _selected_feature(returned)
                result_record = feature["decisions"][-1]
                result_question = result_record["question"]
                if not isinstance(result_question, str):
                    self.fail("expected recorded decision question")
                self.assertIn(pause_record["id"], result_question)
                self.assertIn(principal_task_id, result_question)
                self.assertIn("ses_ac0_primary_123", result_question)
                self.assertEqual(result_record["decision"], summary)
                self.assertFalse(feature["paused"])
                detour = feature["detours"][-1]
                self.assertEqual(detour["result"], summary)
                self.assertEqual(detour["reported_by_session_id"], "ses_ac0_primary_123")
                self.assertEqual(detour["resolved_revision"], returned["revision"])
                self.assertEqual(feature["tasks"][0]["status"], "READY")
                self.assertIsNone(feature["criteria"][0]["check"])
                journal = json.loads(
                    (root / ".evospec" / "continuity.json").read_text(encoding="utf-8")
                )
                self.assertEqual(journal["checks"], [])
                self.assertEqual(journal["attempts"], [])
                revision = returned["revision"]

    def test_related_mandate_detour_pauses_before_effect_and_returns_exact_task(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            root.joinpath("index.html").write_text(
                ".add-button { background: #888888; }\n", encoding="utf-8",
            )
            created = self.call(root, "specify", 0, data=spec_request("Related mandate detour"))
            feature = _selected_feature(created)
            feature_id = feature["id"]
            task1, return_task, _ = feature["tasks"]
            criterion = feature["criteria"][0]
            started = self.call(root, "implement", created["revision"], data={
                "feature_id": feature_id, "phase": "start", "mode": "ALL",
            })
            mandate_id = _mandate_id(started)
            attempt = self.call(root, "implement", started["revision"], data={
                "feature_id": feature_id, "task_id": task1["id"],
                "mandate_id": mandate_id, "phase": "begin",
            })
            reported = self.call(root, "implement", attempt["revision"], data={
                "feature_id": feature_id, "task_id": task1["id"],
                "mandate_id": mandate_id, "phase": "report",
                "result": "SUCCEEDED", "report": "Create/list behavior is in place.",
            })
            checked = self.record_check(
                root, reported["revision"], task1, criterion,
                mandate_id=mandate_id, feature_id=feature_id,
            )
            self.assertEqual(_mandate(checked)["next_task"], return_task["id"])

            request = "Antes cambia el botón de agregar a azul y luego sigue"
            paused = self.seed_legacy_pause(root, checked["revision"], data={
                "feature_id": feature_id, "mandate_id": mandate_id,
                "reason": request, "detour_kind": "RELATED",
                "detour_title": request, "return_task_id": return_task["id"],
            })
            paused_feature = _selected_feature(paused)
            pending_detour = paused_feature["detours"][-1]
            self.assertEqual(_mandate(paused)["id"], mandate_id)
            self.assertEqual(_mandate(paused)["status"], "PAUSED")
            self.assertEqual(_mandate(paused)["next_task"], return_task["id"])
            self.assertEqual(pending_detour["kind"], "RELATED")
            self.assertEqual(pending_detour["return_task_id"], return_task["id"])
            self.assertIsNone(pending_detour["result"])
            self.assertEqual(paused["execution"], None)
            self.assertEqual(paused_feature["tasks"][1]["attempts"], 0)

            marker = root / ".evospec" / "continuity.json"
            before_effect = json.loads(marker.read_text(encoding="utf-8"))
            self.assertEqual(before_effect["paused_features"], [feature_id])
            self.assertIsNone(before_effect["execution"])
            stored_detour = next(
                item for item in before_effect["detours"]
                if item["id"] == pending_detour["id"]
            )
            self.assertEqual(stored_detour["return_task_id"], return_task["id"])
            self.assertIsNone(stored_detour["result"])
            self.assertEqual(
                before_effect["mandates"][feature_id]["id"], mandate_id,
                "the accepted mandate is durably paused before the related effect",
            )

            before_blocked_begin = {
                path.relative_to(root): path.read_bytes()
                for path in root.rglob("*") if path.is_file()
            }
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "implement", paused["revision"], data={
                    "feature_id": feature_id, "task_id": return_task["id"],
                    "mandate_id": mandate_id, "phase": "begin",
                })
            self.assertEqual(raised.exception.code, "FEATURE_PAUSED")
            self.assertEqual(before_blocked_begin, {
                path.relative_to(root): path.read_bytes()
                for path in root.rglob("*") if path.is_file()
            })

            button = root / "index.html"
            button.write_text(
                ".add-button { background: #1565c0; }\n", encoding="utf-8",
            )
            self.assertIn("background: #1565c0;", button.read_text(encoding="utf-8"))
            result = (
                f"{request}; exact #1565c0 CSS property checked; "
                f"return to {return_task['id']}."
            )
            resumed = self.call(root, "resume", paused["revision"], data={
                "feature_id": feature_id, "mandate_id": mandate_id,
                "detour_summary": result,
            })
            resumed_feature = _selected_feature(resumed)
            self.assertFalse(resumed_feature["paused"])
            self.assertEqual(resumed_feature["detours"][-1]["result"], result)
            self.assertEqual(resumed_feature["detours"][-1]["return_task_id"], return_task["id"])
            self.assertEqual(_mandate(resumed)["id"], mandate_id)
            self.assertEqual(
                [item["id"] for item in resumed_feature["increments"]],
                [item["id"] for item in feature["increments"]],
            )
            self.assertEqual(
                [item["id"] for item in resumed_feature["criteria"]],
                [item["id"] for item in feature["criteria"]],
            )
            self.assertEqual(
                [item["id"] for item in resumed_feature["tasks"]],
                [item["id"] for item in feature["tasks"]],
            )
            self.assertEqual(resumed["execution"], None)
            self.assertEqual(resumed_feature["tasks"][2]["attempts"], 0)
            self.assertEqual(len(_features(resumed)), 1)
            self.assertEqual(_features(resumed)[0]["id"], feature_id)

            refreshed = self.record_check(
                root, resumed["revision"], task1, criterion,
                mandate_id=mandate_id, feature_id=feature_id,
            )
            self.assertEqual(_mandate(refreshed)["next_task"], return_task["id"])
            returned_attempt = self.call(root, "implement", refreshed["revision"], data={
                "feature_id": feature_id, "task_id": return_task["id"],
                "mandate_id": mandate_id, "phase": "begin",
            })
            self.assertEqual(_execution(returned_attempt)["task_id"], return_task["id"])
            self.assertEqual(
                _selected_feature(returned_attempt)["tasks"][1]["attempts"], 1,
            )
            self.assertEqual(
                _selected_feature(returned_attempt)["tasks"][2]["attempts"], 0,
            )

    def test_plain_pause_resume_keeps_direct_correction_without_a_false_detour(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            initial = self.call(root, "specify", 0, data=spec_request())
            correction = self.call(root, "change", initial["revision"], data={
                "title": "Small correction",
                "outcome": "Fix one isolated behavior.",
                "criteria": [{
                    "description": "The correction's focused test passes.",
                    "check_kind": "python-unittest",
                    "check_target": "tests.test_continuity",
                }],
                "task_title": "Apply the isolated correction",
            })
            feature = _selected_feature(correction)
            self.assertEqual(feature["kind"], "CORRECTION")
            self.assertEqual(feature["increments"], [])

            paused = self.seed_legacy_pause(root, correction["revision"], data={
                "feature_id": feature["id"],
                "reason": "Pause ordinary work.",
            })
            restarted = self.call(root, "status", None, "ses_ac0_restarted_456")
            self.assertTrue(_selected_feature(restarted)["paused"])
            self.assertEqual(_selected_feature(restarted)["technical_readiness"]["next_action"], "RESUME")
            self.assertEqual(
                _selected_feature(restarted)["pause_reason"], "Pause ordinary work.",
            )
            before_resume = {
                path.relative_to(root): path.read_bytes()
                for path in root.rglob("*") if path.is_file()
            }
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "resume", paused["revision"], data={
                    "feature_id": feature["id"],
                    "detour_summary": "There was no detour.",
                })
            self.assertEqual(raised.exception.code, "NO_ACTIVE_DETOUR")
            self.assertEqual(
                before_resume,
                {
                    path.relative_to(root): path.read_bytes()
                    for path in root.rglob("*") if path.is_file()
                },
            )

            resumed = self.call(root, "resume", paused["revision"], data={
                "feature_id": feature["id"],
            }, session="ses_ac0_restarted_456")
            self.assertFalse(_selected_feature(resumed)["paused"])
            self.assertIsNone(_selected_feature(resumed)["pause_reason"])
            self.assertEqual(_selected_feature(resumed)["decisions"], [])
            self.assertEqual(_selected_feature(resumed)["increments"], [])

    def test_direct_add_correction_evolves_into_two_linked_increments(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            seeded = self.call(root, "specify", 0, data=spec_request("Unrelated Feature"))
            unrelated = _selected_feature(seeded)
            self.assertEqual(seeded["revision"], 1)
            correction = self.call(root, "change", seeded["revision"], data={
                "title": "Restore the Add button",
                "outcome": "The Add button opens the entry form.",
                "criteria": [{
                    "description": "Add opens the entry form.",
                    "check_kind": "python-unittest",
                    "check_target": "tests.test_continuity",
                }],
                "task_title": "Restore Add",
            })
            feature = _selected_feature(correction)
            feature_id = feature["id"]
            task, = feature["tasks"]
            criterion, = feature["criteria"]
            self.assertEqual(correction["revision"], 2)
            self.assertEqual(feature["kind"], "CORRECTION")
            self.assertEqual(feature["increments"], [])
            self.assertIsNone(task["increment_id"])
            target = {"feature_id": feature_id, "task_id": task["id"]}
            started = self.call(root, "implement", correction["revision"], data={
                **target, "phase": "begin",
            })
            self.assertEqual(started["revision"], 3)
            reported = self.call(root, "implement", started["revision"], data={
                **target, "phase": "report", "result": "SUCCEEDED", "report": "Add restored in fixture.",
            })
            self.assertEqual(reported["revision"], 4)
            verified = self.record_check(
                root, reported["revision"], task, criterion, feature_id=feature_id,
            )
            self.assertEqual(verified["revision"], 5)
            direct = _selected_feature(verified)
            self.assertEqual(direct["increments"], [])
            self.assertEqual(direct["tasks"][0]["status"], "COMPLETED")
            check = _criterion_check(direct["criteria"][0])
            self.assertTrue(check["fresh"] and check["passed"])
            self.assertEqual(check["task_id"], task["id"])
            store = ContinuityPersistence(root)
            before = store.load()
            assert before is not None
            self.assertEqual(len(before["attempts"]), 1)
            self.assertEqual(before["attempts"][0]["status"], "REPORTED")
            self.assertEqual(len(before["checks"]), 1)

            # Fixture approval is caller input, not a Core authentication or execution grant.
            decision = "Approve create/edit first, responsive validation second; fixture:form-observation."
            clarified = self.add_historical_decision(root, verified, "Expand the form behavior?", decision)
            self.assertEqual(clarified["revision"], 6)
            agreed = _selected_feature(clarified)
            decision_record, = agreed["decisions"]
            self.assertEqual(decision_record["decision"], decision)
            self.assertEqual(agreed["increments"], [])

            folder = root / "specs" / feature["directory"]
            spec_path, tasks_path = folder / "spec.md", folder / "tasks.md"
            decisions_path = folder / "decisions.md"
            decisions_bytes = decisions_path.read_bytes()
            criteria: list[str] = []
            increments: list[str] = []
            tasks: list[str] = []
            predecessor = task["id"]
            for alias, title, outcome in (
                ("create-edit", "Consistent create/edit", "Create and edit use the same form behavior."),
                ("responsive", "Responsive validation", "Validation stays visible on narrow layouts."),
            ):
                criteria.append(
                    f"- `C-{alias}` — {outcome}\n"
                    "  - Check: `python-unittest`\n  - Target: `tests.test_continuity`\n"
                )
                increments.append(f"- `S-{alias}` — **{title}**\n  Outcome: {outcome}")
                tasks.append(
                    f"### `T-{alias}` — {title}\n- Increment: `S-{alias}`\n"
                    f"- Criteria: `C-{alias}`\n- Depends on: `{predecessor}`\n"
                    f"- Description:\n  {outcome}\n\n"
                )
                predecessor = f"T-{alias}"
            spec = spec_path.read_text(encoding="utf-8")
            marker = "<!-- evospec-notes:start -->"
            spec_path.write_text(
                spec.replace(marker, f"{''.join(criteria)}\n## Increments (optional Slices)\n\n"
                    + "\n".join(increments) + f"\n\n{marker}", 1),
                encoding="utf-8",
            )
            generated = "<!-- evospec-notes:start -->"
            definitions, checklist = tasks_path.read_text(encoding="utf-8").split(generated, 1)
            tasks_path.write_text(
                definitions.rstrip() + "\n\n" + "".join(tasks) + generated + checklist,
                encoding="utf-8",
            )
            proposed_bytes = _tree_snapshot(root)
            proposed = self.call(root, "status", None)
            self.assertIsNone(proposed["status"])
            self.assertEqual(proposed["revision"], clarified["revision"])
            self.assertEqual(set(_document_changes(proposed)["semantic"]), {
                spec_path.relative_to(root).as_posix(), tasks_path.relative_to(root).as_posix(),
            })
            self.assertEqual(_tree_snapshot(root), proposed_bytes)
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "use", verified["revision"], data={"feature_id": feature_id})
            self.assertEqual(raised.exception.code, "STALE_REVISION")
            self.assertEqual(_tree_snapshot(root), proposed_bytes)

            adopted = self.call(root, "change", proposed["revision"], data={"feature_id": feature_id})
            self.assertEqual(adopted["revision"], 7)
            adopted_bytes = _tree_snapshot(root)
            status = self.call(root, "status", None)
            self.assertEqual(status["revision"], adopted["revision"])
            self.assertEqual(_document_changes(status)["semantic"], [])
            self.assertEqual(_document_changes(status)["identity_ref_conflicts"], [])
            self.assertEqual(_tree_snapshot(root), adopted_bytes)
            current = _selected_feature(status)
            for key in ("id", "directory", "kind", "cycle", "outcome", "status", "closure_history"):
                self.assertEqual(current[key], direct[key])
            self.assertEqual(current["decisions"], [decision_record])
            self.assertEqual(decisions_path.read_bytes(), decisions_bytes)
            self.assertEqual(current["criteria"][0], direct["criteria"][0])
            self.assertEqual(current["tasks"][0], direct["tasks"][0])
            first_increment, second_increment = current["increments"]
            self.assertEqual(
                [first_increment["title"], second_increment["title"]],
                ["Consistent create/edit", "Responsive validation"],
            )
            _, first_criterion, second_criterion = current["criteria"]
            _, first_task, second_task = current["tasks"]
            for increment, added_criterion, added_task, dependency in (
                (first_increment, first_criterion, first_task, task["id"]),
                (second_increment, second_criterion, second_task, first_task["id"]),
            ):
                self.assertEqual(added_task["increment_id"], increment["id"])
                self.assertEqual(added_task["criteria_ids"], [added_criterion["id"]])
                self.assertEqual(added_task["depends_on"], [dependency])
                self.assertEqual(added_task["attempts"], 0)
                self.assertIsNone(added_criterion["check"])
            self.assertEqual([item["id"] for item in current["tasks"] if item["eligible"]], [first_task["id"]])
            self.assertIsNone(status["execution"])
            after = store.load()
            assert after is not None
            self.assertEqual(after["schema"], 1)
            self.assertEqual(after["attempts"], before["attempts"])
            self.assertEqual(after["checks"], before["checks"])
            self.assertFalse(after.get("mandates"))
            self.assertEqual(after["features"][unrelated["id"]], before["features"][unrelated["id"]])

            # A copied ledger is not authority in another worktree.
            with self._temp() as other_temporary:
                other = Path(other_temporary)
                ledger = other / ".evospec" / "continuity.json"
                ledger.parent.mkdir()
                ledger.write_bytes((root / ".evospec" / "continuity.json").read_bytes())
                wrong_root_bytes = _tree_snapshot(other)
                with self.assertRaises(ContinuityError) as raised:
                    self.call(other, "status", None)
                self.assertEqual(raised.exception.code, "CORRUPT_CONTINUITY")
                self.assertEqual(_tree_snapshot(other), wrong_root_bytes)
                self.assertEqual(_tree_snapshot(root), adopted_bytes)

    def test_criterion_checks_gate_close_and_reopening_preserves_historical_closure(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            result = self.call(root, "specify", 0, data={
                **spec_request("Verified closure"),
                "increments": [],
                "tasks": [{
                    "title": "Implement the unsliced correction",
                    "description": "Small correction.",
                    "criteria": [0],
                }],
            })
            feature = _selected_feature(result)
            task = feature["tasks"][0]
            criterion = feature["criteria"][0]
            result = self.call(root, "implement", result["revision"], data={
                "task_id": task["id"], "phase": "begin",
            })
            result = self.call(root, "implement", result["revision"], data={
                "task_id": task["id"], "phase": "report",
                "result": "SUCCEEDED", "report": "Correction is implemented.",
            })
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "close", result["revision"])
            self.assertEqual(raised.exception.code, "CLOSE_BLOCKED")
            after_close = _selected_feature(self.call(root, "status", None))
            self.assertEqual(after_close["status"], "OPEN")
            self.assertEqual(after_close["closure_history"], [])
            blockers = after_close["close_readiness"]["blockers"]
            if not _text_list(blockers):
                self.fail("expected close-readiness blocker messages")
            self.assertIn(
                f"criteria lack current passing checks or explicit review decisions: {criterion['id']}",
                blockers,
            )
            self.assertIn(f"Tasks are not complete: {task['id']}", blockers)
            with self.assertRaises(ContinuityError) as raised:
                self.accept_feature(root, result)
            self.assertEqual(raised.exception.code, "ACCEPTANCE_BLOCKED")

            result = self.record_check(root, result["revision"], task, criterion)
            verified = _selected_feature(result)
            verified_check = _criterion_check(verified["criteria"][0])
            self.assertTrue(verified_check["fresh"])
            self.assertTrue(verified_check["passed"])
            self.assertEqual(verified["tasks"][0]["status"], "COMPLETED")
            accepted = self.accept_feature(root, result)
            result = self.close_accepted(root, accepted)
            self.assertEqual(_selected_feature(result)["status"], "CLOSED")
            self.assertEqual(len(_selected_feature(result)["closure_history"]), 1)

            change_data: dict[str, object] = {
                "feature_id": feature["id"],
                "outcome": "A revised, reopened outcome.",
                "criteria": [{
                    "id": criterion["id"],
                    "description": "The changed criterion invalidates only its old receipt.",
                    "check_kind": "python-unittest",
                    "check_target": "tests.test_agent_protocol",
                }],
                "task_title": "Implement the changed criterion",
                "task_description": "Keep old receipts immutable.",
                "criteria_ids": [criterion["id"]],
            }
            result = self.call(root, "change", result["revision"], data=change_data)
            feature = _selected_feature(result)
            self.assertEqual(feature["status"], "OPEN")
            self.assertEqual(len(feature["closure_history"]), 1)
            self.assertEqual(len(feature["reopen_history"]), 1)
            changed_check = _criterion_check(feature["criteria"][0])
            self.assertFalse(changed_check["fresh"])
            self.assertEqual(
                changed_check.get("stale_reason"), "criterion_changed",
            )
            with self.assertRaises(ContinuityError) as raised:
                self.accept_feature(root, result)
            self.assertEqual(raised.exception.code, "ACCEPTANCE_BLOCKED")
            receipt_count = len(json.loads(
                (root / ".evospec" / "continuity.json").read_text(encoding="utf-8")
            )["checks"])
            self.assertEqual(receipt_count, 1)

    def test_latest_check_revision_wins_when_history_is_reordered(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            created = self.call(root, "specify", 0, data={
                **spec_request("Check revision ordering"),
                "increments": [],
                "tasks": [{"title": "Implement the correction", "criteria": [0]}],
            })
            feature = _selected_feature(created)
            task, criterion = feature["tasks"][0], feature["criteria"][0]
            reported = self.report_success(root, created, task)
            passed = self.record_check(root, reported["revision"], task, criterion)
            failed = self.record_check(
                root, passed["revision"], task, criterion, exit_code=1,
            )
            state_path = root / ".evospec" / "continuity.json"
            state = json.loads(state_path.read_text(encoding="utf-8"))
            older_revision, newer_revision = (
                check["recorded_revision"] for check in state["checks"]
            )
            self.assertLess(older_revision, newer_revision)

            state["checks"].reverse()
            state_path.write_text(
                json.dumps(state, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
                encoding="utf-8",
            )
            current = self.call(root, "status", None)
            current_feature = _selected_feature(current)
            current_check = _criterion_check(current_feature["criteria"][0])
            self.assertEqual(current_check.get("status"), "FAILED")
            self.assertFalse(current_check["passed"])
            self.assertEqual(current_check.get("recorded_revision"), newer_revision)
            self.assertEqual(current_feature["tasks"][0]["status"], "REPORTED")
            with self.assertRaises(ContinuityError) as raised:
                self.accept_feature(root, current)
            self.assertEqual(raised.exception.code, "ACCEPTANCE_BLOCKED")

            later_pass = self.record_check(
                root, failed["revision"], task, criterion,
            )
            state = json.loads(state_path.read_text(encoding="utf-8"))
            state["checks"].sort(
                key=lambda check: check["recorded_revision"], reverse=True,
            )
            state_path.write_text(
                json.dumps(state, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
                encoding="utf-8",
            )
            recovered = self.call(root, "status", None)
            recovered_feature = _selected_feature(recovered)
            recovered_check = _criterion_check(recovered_feature["criteria"][0])
            self.assertEqual(recovered_check.get("status"), "VERIFIED")
            self.assertTrue(recovered_check["passed"])
            self.assertEqual(
                recovered_check.get("recorded_revision"),
                max(check["recorded_revision"] for check in state["checks"]),
            )
            self.assertEqual(recovered_feature["tasks"][0]["status"], "COMPLETED")
            self.assertEqual(recovered["revision"], later_pass["revision"])

    def test_project_reuses_global_checks_without_changing_task_scoped_checks(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            request = spec_request("Global and Task-scoped projection")
            request["criteria"] = [{
                "description": "The shared behavior works.",
                "check_kind": "python-unittest",
                "check_target": "tests.test_continuity",
            }]
            request["increments"] = []
            request["tasks"] = [
                {"title": "Complete the first Task", "criteria": [0]},
                {"title": "Complete the second Task", "criteria": [0]},
            ]
            created = self.call(root, "specify", 0, data=request)
            feature = _selected_feature(created)
            first_task, second_task = feature["tasks"]
            criterion = feature["criteria"][0]
            started = self.call(root, "implement", created["revision"], data={
                "feature_id": feature["id"], "phase": "start", "mode": "ALL",
            })
            mandate_id = _mandate_id(started)
            first_report = self.report_success(
                root, started, first_task, mandate_id=mandate_id,
            )
            first_check = self.record_check(
                root, first_report["revision"], first_task, criterion,
                mandate_id=mandate_id, feature_id=feature["id"],
            )
            second_report = self.report_success(
                root, first_check, second_task, mandate_id=mandate_id,
            )
            self.record_check(
                root, second_report["revision"], second_task, criterion,
                mandate_id=mandate_id, feature_id=feature["id"], exit_code=1,
            )

            current_check_count = 0
            original_current_checks = lifecycle.continuity_current_checks
            original_close_blockers = continuity_status.continuity_close_blockers
            state_path = root / ".evospec" / "continuity.json"
            state_before_projection = state_path.read_bytes()
            session = "ses_ac0_primary_123"

            def count_current_checks(*args, **kwargs):
                nonlocal current_check_count
                current_check_count += 1
                return original_current_checks(*args, **kwargs)

            def recompute_close_checks(*args, **kwargs):
                kwargs.pop("_current_checks", None)
                return original_close_blockers(*args, **kwargs)

            with patch(
                "evospec.lifecycle.continuity_current_checks",
                side_effect=count_current_checks,
            ):
                projected_raw = execute(root, "status", None, session)
                optimized_calls = current_check_count
                with patch(
                    "evospec.continuity_status.continuity_close_blockers",
                    side_effect=recompute_close_checks,
                ):
                    control_raw = execute(root, "status", None, session)
                control_calls = current_check_count - optimized_calls

            self.assertEqual(projected_raw, control_raw)
            self.assertEqual(control_calls, optimized_calls + 1)
            projected = _continuity_view(projected_raw)
            projected_feature = _selected_feature(projected)
            global_check_status = _criterion_check(
                projected_feature["criteria"][0],
            ).get("status")
            if not _text(global_check_status):
                raise AssertionError("expected the projected criterion status")
            self.assertEqual(
                global_check_status,
                "FAILED",
                "global closure projection uses the newest shared-criterion receipt",
            )
            self.assertEqual(
                [task["status"] for task in projected_feature["tasks"]],
                ["COMPLETED", "REPORTED"],
                "each Task still filters checks before selecting its current receipt",
            )
            blockers = projected_feature["close_readiness"]["blockers"]
            if not _text_list(blockers):
                raise AssertionError("expected typed close blockers")
            self.assertIn(
                f"criteria lack current passing checks or explicit review decisions: {criterion['id']}",
                blockers,
            )
            self.assertIn(
                f"Tasks are not complete: {second_task['id']}",
                blockers,
            )
            self.assertEqual(projected["revision"], control_raw["revision"])
            self.assertEqual(state_path.read_bytes(), state_before_projection)
            if os.environ.get("EVOSPEC_EXECUTION_EFFICIENCY_METRICS") == "1":
                print("C4_MATCHED_CONTROL " + json.dumps({
                    "projection_equal": projected_raw == control_raw,
                    "persistent_state_unchanged": (
                        state_path.read_bytes() == state_before_projection
                    ),
                    "lifecycle_current_check_calls_with_reuse": optimized_calls,
                    "lifecycle_current_check_calls_without_reuse": control_calls,
                    "current_check_calls_avoided": control_calls - optimized_calls,
                    "global_criterion_status": global_check_status,
                    "task_statuses": [
                        task["status"] for task in projected_feature["tasks"]
                    ],
                    "blockers": list(blockers),
                    "wire_bytes": None,
                    "wire_bytes_note": "in-process Core fixture; no protocol subprocess",
                }, sort_keys=True))

    def test_duplicate_check_recorded_revisions_are_rejected(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            created = self.call(root, "specify", 0, data={
                **spec_request("Ambiguous check revision"),
                "increments": [],
                "tasks": [{"title": "Implement the correction", "criteria": [0]}],
            })
            feature = _selected_feature(created)
            task, criterion = feature["tasks"][0], feature["criteria"][0]
            checked = self.record_check(root, created["revision"], task, criterion)
            state_path = root / ".evospec" / "continuity.json"
            state = json.loads(state_path.read_text(encoding="utf-8"))
            state["checks"].append(dict(state["checks"][0]))
            state_path.write_text(
                json.dumps(state, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
                encoding="utf-8",
            )
            with self.assertRaises(ContinuityError) as raised:
                ContinuityPersistence(root).load()
            self.assertEqual(raised.exception.code, "CORRUPT_CONTINUITY")
            self.assertEqual(checked["revision"], state["revision"])

    def test_related_component_intent_uses_real_checks_and_preserves_evidence_history(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            (root / "tests").mkdir()
            (root / "tests" / "__init__.py").write_text("", encoding="utf-8")
            component = root / "profile_component.py"
            component.write_text(
                '''def _status(message: str, *, transient: bool) -> str:
    if transient:
        return ""
    return f'<p class="status" role="status" aria-live="polite">{message}</p>'


def render_profile(name: str, state: str) -> str:
    message = {
        "idle": "Ready to save",
        "saving": "Saving profile",
        "saved": "Profile saved",
        "error": "Could not save profile",
    }[state]
    return (
        '<section class="surface surface--profile"><h2>Profile</h2>'
        '<label for="display-name">Display name</label>'
        f'<input id="display-name" value="{name}">'
        f'{_status(message, transient=False)}</section>'
    )


def render_account_summary(name: str) -> str:
    return f'<aside class="surface surface--account">{_status(name, transient=True)}</aside>'
''',
                encoding="utf-8",
            )
            (root / "tests" / "test_profile_component.py").write_text(
                '''import unittest

from profile_component import render_profile


class ProfileComponentTests(unittest.TestCase):
    def test_name_states_and_accessible_status_structure(self):
        markup = render_profile("Ari Example", "idle")
        self.assertIn('<label for="display-name">Display name</label>', markup)
        self.assertIn('id="display-name" value="Ari Example"', markup)
        self.assertIn('role="status"', markup)
        self.assertIn('aria-live="polite"', markup)
        for state, message in (
            ("idle", "Ready to save"),
            ("saving", "Saving profile"),
            ("saved", "Profile saved"),
            ("error", "Could not save profile"),
        ):
            with self.subTest(state=state):
                self.assertIn(message, render_profile("Ari Example", state))


if __name__ == "__main__":
    unittest.main()
''',
                encoding="utf-8",
            )
            (root / "tests" / "test_related_surface.py").write_text(
                '''import unittest

from profile_component import render_account_summary


class RelatedSurfaceTests(unittest.TestCase):
    def test_account_name_remains_visible(self):
        self.assertIn("Ari Example", render_account_summary("Ari Example"))


if __name__ == "__main__":
    unittest.main()
''',
                encoding="utf-8",
            )

            original_request = (
                "Show my profile's labelled display-name field with a status for "
                "idle, saving, saved, and error states. Keep my name visible in "
                "the account summary. Keep the current framework; don't add a "
                "new dependency."
            )
            self.assertEqual(
                original_request,
                "Show my profile's labelled display-name field with a status for "
                "idle, saving, saved, and error states. Keep my name visible in "
                "the account summary. Keep the current framework; don't add a "
                "new dependency.",
            )
            # This separate fixture oracle does not test model interpretation.
            plan = (
                "Keep the current framework and add no dependency; label the "
                "display-name field, show each save-state status, and keep the "
                "profile name visible in the account summary."
            )
            created = self.call(root, "specify", 0, data={
                "title": "Profile save feedback and account summary",
                "outcome": (
                    "The profile has a labelled display-name field and a status "
                    "for each save state; the account summary keeps the name visible."
                ),
                "criteria": [
                    {
                        "description": (
                            "The profile display-name field is labelled, and each "
                            "save state has its expected text in a status region."
                        ),
                        "check_kind": "python-unittest",
                        "check_target": "tests.test_profile_component",
                    },
                    {
                        "description": (
                            "The related account summary continues to show the "
                            "profile name."
                        ),
                        "check_kind": "python-unittest",
                        "check_target": "tests.test_related_surface",
                    },
                ],
                "increments": [],
                "tasks": [
                    {
                        "title": "Expose profile save states",
                        "description": (
                            "Label the field and show the status for each save state."
                        ),
                        "criteria": [0],
                    },
                    {
                        "title": "Preserve the account-summary name",
                        "description": (
                            "Check that the adjacent account summary keeps the "
                            "profile name visible."
                        ),
                        "criteria": [1],
                    },
                ],
                "plan": plan,
            })
            feature = _selected_feature(created)
            self.assertEqual(
                feature["outcome"],
                "The profile has a labelled display-name field and a status "
                "for each save state; the account summary keeps the name visible.",
            )
            self.assertEqual(feature["plan"], plan)
            task_profile, task_related = feature["tasks"]
            criterion_profile, criterion_related = feature["criteria"]
            self.assertEqual(
                [criterion["description"] for criterion in feature["criteria"]],
                [
                    "The profile display-name field is labelled, and each save "
                    "state has its expected text in a status region.",
                    "The related account summary continues to show the profile name.",
                ],
            )
            self.assertEqual(
                (criterion_profile["check_kind"], criterion_profile["check_target"]),
                ("python-unittest", "tests.test_profile_component"),
            )

            def run_check(
                current: _ContinuityView, task: _TaskView, criterion: _CriterionView,
            ) -> tuple[_ContinuityView, subprocess.CompletedProcess[str]]:
                command = [
                    sys.executable, "-B", "-m", "unittest", criterion["check_target"],
                ]
                completed = subprocess.run(
                    command,
                    cwd=root,
                    env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
                    capture_output=True,
                    text=True,
                    check=False,
                )
                checked = self.call(root, "verify", current["revision"], data={
                    "feature_id": feature["id"],
                    "criterion_id": criterion["id"],
                    "check_kind": criterion["check_kind"],
                    "check_target": criterion["check_target"],
                    "exit_code": completed.returncode,
                    "output_sha256": sha256(
                        f"{completed.stdout}\n{completed.stderr}".encode(),
                    ).hexdigest(),
                    "task_id": task["id"],
                })
                return checked, completed

            current = self.report_success(root, created, task_profile)
            profile_pass, profile_run = run_check(
                current, task_profile, criterion_profile,
            )
            self.assertEqual(profile_run.returncode, 0, profile_run.stderr)
            self.assertTrue(
                _criterion_check(_selected_feature(profile_pass)["criteria"][0])["passed"],
            )

            current = self.report_success(
                root, profile_pass, _selected_feature(profile_pass)["tasks"][1],
            )
            failed, failed_run = run_check(current, task_related, criterion_related)
            self.assertEqual(failed_run.returncode, 1, failed_run.stderr)
            failed_feature = _selected_feature(failed)
            failed_check = _criterion_check(failed_feature["criteria"][1])
            self.assertEqual(failed_check.get("status"), "FAILED")
            self.assertFalse(failed_check["passed"])
            self.assertEqual(
                failed_check.get("source"), "CALLER_FORWARDED_UNATTESTED",
            )
            self.assertEqual(failed_feature["tasks"][1]["status"], "REPORTED")
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "close", failed["revision"], data={
                    "feature_id": feature["id"],
                })
            self.assertEqual(raised.exception.code, "CLOSE_BLOCKED")

            state_path = root / ".evospec" / "continuity.json"
            before_status = state_path.read_bytes()
            pure_status = self.call(root, "status", None)
            self.assertEqual(state_path.read_bytes(), before_status)
            self.assertEqual(pure_status["revision"], failed["revision"])

            source_file = root / "profile_component.py"
            self.assertTrue(source_file.is_file())
            self.assertIn("_status(name, transient=True)", source_file.read_text(encoding="utf-8"))
            for wrong_kind, wrong_target in (
                ("artifact-present", criterion_related["check_target"]),
                ("python-unittest", "tests.test_unrelated"),
            ):
                unchanged = state_path.read_bytes()
                with self.subTest(wrong_kind=wrong_kind, wrong_target=wrong_target):
                    with self.assertRaises(ContinuityError) as raised:
                        self.call(root, "verify", failed["revision"], data={
                            "feature_id": feature["id"],
                            "criterion_id": criterion_related["id"],
                            "check_kind": wrong_kind,
                            "check_target": wrong_target,
                            "task_id": task_related["id"],
                        })
                    self.assertEqual(raised.exception.code, "STALE_CRITERION")
                    self.assertEqual(state_path.read_bytes(), unchanged)

            component.write_text(
                component.read_text(encoding="utf-8").replace(
                    "_status(name, transient=True)",
                    "_status(name, transient=False)",
                ),
                encoding="utf-8",
            )
            current = self.call(root, "status", None)
            stale = _selected_feature(current)
            self.assertEqual(
                 _criterion_check(stale["criteria"][0]).get("status"), "VERIFIED",
            )
            self.assertEqual(
                 _criterion_check(stale["criteria"][1]).get("status"), "FAILED",
            )

            # Record the known impacted checks again after the related fix.
            profile_pass, profile_run = run_check(current, task_profile, criterion_profile)
            self.assertEqual(profile_run.returncode, 0, profile_run.stderr)
            self.assertTrue(
                _criterion_check(_selected_feature(profile_pass)["criteria"][0])["passed"],
            )
            related_pass, related_run = run_check(
                profile_pass, task_related, criterion_related,
            )
            self.assertEqual(related_run.returncode, 0, related_run.stderr)
            passed_feature = _selected_feature(related_pass)
            self.assertTrue(_criterion_check(passed_feature["criteria"][0])["passed"])
            self.assertTrue(_criterion_check(passed_feature["criteria"][1])["passed"])
            self.assertEqual(
                [task["status"] for task in passed_feature["tasks"]],
                ["COMPLETED", "COMPLETED"],
            )
            accepted = self.accept_feature(root, related_pass)
            closed = self.close_accepted(root, accepted)
            self.assertEqual(_selected_feature(closed)["status"], "CLOSED")

            checks_before_change = len(json.loads(
                state_path.read_text(encoding="utf-8"),
            )["checks"])
            changed = self.call(root, "change", closed["revision"], data={
                "feature_id": feature["id"],
                "outcome": feature["outcome"],
                "criteria": [
                    {
                        "id": criterion_profile["id"],
                        "description": (
                            "The profile display-name field is labelled, and each "
                            "save state exposes its current status text in a status region."
                        ),
                        "check_kind": criterion_profile["check_kind"],
                        "check_target": criterion_profile["check_target"],
                    },
                    {
                        "id": criterion_related["id"],
                        "description": criterion_related["description"],
                        "check_kind": criterion_related["check_kind"],
                        "check_target": criterion_related["check_target"],
                    },
                ],
                "task_title": "Recheck the revised profile-state criterion",
                "task_description": "Refresh only evidence affected by the criterion change.",
                "criteria_ids": [criterion_profile["id"]],
            })
            changed_feature = _selected_feature(changed)
            self.assertEqual(changed_feature["outcome"], feature["outcome"])
            self.assertEqual(
                changed_feature["criteria"][0]["description"],
                "The profile display-name field is labelled, and each "
                "save state exposes its current status text in a status region.",
            )
            self.assertEqual(len(changed_feature["closure_history"]), 1)
            self.assertEqual(len(changed_feature["reopen_history"]), 1)
            self.assertEqual(
                len(json.loads(state_path.read_text(encoding="utf-8"))["checks"]),
                checks_before_change,
                "criterion evolution preserves old receipts instead of rewriting history",
            )
            self.assertEqual(
                _criterion_check(changed_feature["criteria"][0]).get("stale_reason"),
                "criterion_changed",
            )

    def test_artifact_presence_is_a_targeted_core_observation(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            result = self.call(root, "specify", 0, data={
                **spec_request("Artifact evidence"),
                "criteria": [
                    {
                        "description": "The release manifest exists.",
                        "check_kind": "artifact-present",
                        "check_target": "dist/manifest.json",
                    },
                    {
                        "description": "The integration report exists.",
                        "check_kind": "artifact-present",
                        "check_target": "dist/integration.json",
                    },
                ],
                "increments": [],
                "tasks": [{
                    "title": "Produce the release outputs",
                    "criteria": [0, 1],
                }],
            })
            feature = _selected_feature(result)
            task = feature["tasks"][0]
            criterion = feature["criteria"][0]
            data = {
                "criterion_id": criterion["id"],
                "check_kind": criterion["check_kind"],
                "check_target": criterion["check_target"],
                "task_id": task["id"],
            }
            state_path = root / ".evospec" / "continuity.json"
            before = state_path.read_bytes()
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "verify", result["revision"], data={
                    **data, "artifact_present": True,
                })
            self.assertEqual(raised.exception.code, "INVALID_REQUEST")
            self.assertEqual(state_path.read_bytes(), before)

            missing = self.call(root, "verify", result["revision"], data=data)
            feature = _selected_feature(missing)
            failed = _criterion_check(feature["criteria"][0])
            self.assertEqual(failed.get("status"), "FAILED")
            self.assertFalse(failed["passed"])
            self.assertEqual(failed.get("source"), "CORE_OBSERVED")
            self.assertFalse(failed.get("artifact_present"))
            self.assertNotIn("artifact_sha256", failed)
            self.assertEqual(
                feature["criteria"][1]["check"],
                None,
                "one artifact observation cannot satisfy another criterion",
            )
            persisted = json.loads(state_path.read_text(encoding="utf-8"))["checks"][0]
            self.assertEqual(persisted["evidence_status"], "FAILED")
            self.assertEqual(persisted["feature_id"], feature["id"])
            self.assertEqual(persisted["feature_cycle"], feature["cycle"])
            self.assertEqual(persisted["purpose"], criterion["description"])
            self.assertNotIn("input_snapshot_before", persisted)
            self.assertNotIn("observed_input_scope", persisted)
            self.assertNotIn("exit_code", persisted)
            self.assertNotIn("output_sha256", persisted)
            target: dict[str, object] = {key: data[key] for key in ("criterion_id", "task_id")}
            session = "ses_ac0_primary_123"
            self.assertNotIn("reusable_evidence", execute(root, "verify_preflight", missing["revision"], session, target))

            artifact = root / "dist" / "manifest.json"
            artifact.parent.mkdir()
            artifact.write_text('{"release": true}\n', encoding="utf-8")
            current = self.call(root, "status", None)
            prior_check = _criterion_check(_selected_feature(current)["criteria"][0])
            self.assertEqual(prior_check.get("status"), "FAILED")
            self.assertEqual(current["revision"], missing["revision"])

            verified = self.call(root, "verify", current["revision"], data=data)
            verified_feature = _selected_feature(verified)
            receipt = _criterion_check(verified_feature["criteria"][0])
            self.assertEqual(receipt.get("status"), "VERIFIED")
            self.assertTrue(receipt["fresh"])
            self.assertTrue(receipt["passed"])
            self.assertTrue(receipt.get("artifact_present"))
            self.assertEqual(receipt.get("artifact_sha256"), sha256(artifact.read_bytes()).hexdigest())
            self.assertEqual(receipt.get("method"), "artifact-present")
            self.assertEqual(receipt.get("descriptor"), "dist/manifest.json")
            snapshot = _tree_snapshot(root)
            preflight = execute(root, "verify_preflight", verified["revision"], session, target)
            self.assertEqual(preflight["reusable_evidence"], {
                "evidence_ref": receipt.get("evidence_ref"), "source": "CORE_OBSERVED", "recorded_revision": verified["revision"],
            })
            self.assertEqual(_tree_snapshot(root), snapshot)
            for replacement in (b"changed bytes", None):
                if replacement is None:
                    artifact.unlink()
                else:
                    _ = artifact.write_bytes(replacement)
                self.assertNotIn("reusable_evidence", execute(root, "verify_preflight", verified["revision"], session, target))

    def test_missing_artifact_blocks_readiness_and_complete_without_rewriting_history(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            session = "ses_ac0_primary_123"
            start = self.call(root, "specify", 0, data={
                "title": "Release manifest", "outcome": "The release manifest exists.",
                "criteria": [{
                    "description": "The manifest exists", "check_kind": "artifact-present", "check_target": "manifest.json",
                }],
                "tasks": [{"title": "Produce manifest", "criteria": [0]}],
            })
            feature = _selected_feature(start)
            task, = feature["tasks"]
            criterion, = feature["criteria"]
            prepared = self.call(root, "implement", start["revision"], data={
                "phase": "start", "feature_id": feature["id"],
            })
            mandate_id = _mandate_id(prepared)
            path = root / "manifest.json"
            original = b'{"release": true}\n'
            _ = path.write_bytes(original)
            reported = self.report_success(root, prepared, task, mandate_id=mandate_id)
            verified = self.call(root, "verify", reported["revision"], data={
                "task_id": task["id"], "criterion_id": criterion["id"],
                "check_kind": criterion["check_kind"], "check_target": criterion["check_target"],
                "mandate_id": mandate_id,
            })
            before = self.completion_view(root)
            self.assertEqual(cast(dict[str, object], before["close_readiness"])["status"], "ACCEPTANCE_REQUIRED")
            self.assertEqual(cast(dict[str, object], before["technical_readiness"])["status"], "COMPLETE")
            self.assertEqual(cast(dict[str, object], before["human_readiness"])["acceptance"], "PENDING")
            command = {
                "feature_id": feature["id"], "basis_digest": before["basis_digest"],
                "mandate_id": mandate_id,
                "record_acceptance": True, "acceptance_id": "D-" + "f" * 32,
            }
            for replacement in (b"changed", None):
                if replacement is None:
                    path.unlink()
                else:
                    _ = path.write_bytes(replacement)
                snapshot = _tree_snapshot(root)
                stale = self.completion_view(root)
                self.assertEqual(cast(dict[str, object], stale["technical_readiness"])["next_action"], "VERIFY")
                self.assertEqual(cast(dict[str, object], stale["close_readiness"])["status"], "BLOCKED")
                status = self.call(root, "status", None)
                projected, = _selected_feature(status)["tasks"]
                self.assertEqual(projected["status"], "REPORTED")
                self.assertNotIn("completion_evidence", projected)
                coverage = cast(dict[str, object], _mandate(status)["coverage"])
                self.assertEqual((coverage["tasks_completed"], coverage["criteria_passing"]), (0, 0))
                compact = execute(root, "status", None, session, compact=True)
                self.assertEqual(compact["next_verification"], {"task_id": task["id"], "criterion_id": criterion["id"]})
                self.assertEqual(compact["next_action"], "Reverify the changed or missing artifact without replaying implementation.")
                with self.assertRaises(ContinuityError) as blocked:
                    _ = execute(root, "complete", verified["revision"], session, command, opencode_observed=True)
                self.assertEqual(blocked.exception.code, "ACCEPTANCE_BLOCKED")
                self.assertIn("artifact is missing or changed", str(blocked.exception))
                self.assertEqual(_tree_snapshot(root), snapshot)
            _ = path.write_bytes(original)
            result = _continuity_view(execute(
                root, "complete", verified["revision"], session, command, opencode_observed=True,
            ))
            self.assertEqual(_selected_feature(result)["status"], "CLOSED")
            snapshot = (root / ".evospec" / "continuity.json").read_bytes()
            path.unlink()
            self.assertEqual(self.completion_view(root)["status"], "CLOSED")
            self.assertEqual(cast(dict[str, object], self.completion_view(root)["technical_readiness"])["status"],
                             "HISTORICAL")
            self.assertEqual((root / ".evospec" / "continuity.json").read_bytes(), snapshot)

    def test_artifact_descriptor_rejects_traversal_and_core_paths(self) -> None:
        for target in (
            "../outside.txt", "/outside.txt", r"dist\report.json",
            ".evospec/continuity.json", ".git/config",
        ):
            with self.subTest(target=target), self._temp() as temporary:
                with self.assertRaises(ContinuityError) as raised:
                    self.call(Path(temporary), "specify", 0, data={
                        **spec_request("Unsafe artifact descriptor"),
                        "criteria": [{
                            "description": "This target must be rejected.",
                            "check_kind": "artifact-present",
                            "check_target": target,
                        }],
                    })
                self.assertEqual(raised.exception.code, "INVALID_REQUEST")

    def test_malformed_artifact_receipt_is_rejected_on_read(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            artifact = root / "dist" / "manifest.json"
            artifact.parent.mkdir()
            artifact.write_text('{"ok": true}\n', encoding="utf-8")
            result = self.call(root, "specify", 0, data={
                **spec_request("Malformed artifact history"),
                "criteria": [{
                    "description": "The manifest exists.",
                    "check_kind": "artifact-present",
                    "check_target": "dist/manifest.json",
                }],
                "increments": [],
                "tasks": [{"title": "Produce the manifest", "criteria": [0]}],
            })
            feature = _selected_feature(result)
            criterion, task = feature["criteria"][0], feature["tasks"][0]
            self.call(root, "verify", result["revision"], data={
                "criterion_id": criterion["id"],
                "check_kind": criterion["check_kind"],
                "check_target": criterion["check_target"],
                "task_id": task["id"],
            })
            state_path = root / ".evospec" / "continuity.json"
            state = json.loads(state_path.read_text(encoding="utf-8"))
            state["checks"][0]["check_target"] = "../outside.json"
            state_path.write_text(
                json.dumps(state, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
                encoding="utf-8",
            )
            with self.assertRaises(ContinuityError) as raised:
                ContinuityPersistence(root).load()
            self.assertEqual(raised.exception.code, "CORRUPT_CONTINUITY")

    def test_review_reports_remain_reported_and_descriptive_methods_do_not_execute(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            visual_request = (
                "At a 320px viewport, the profile card and account summary should "
                "remain aligned without overlap."
            )
            result = self.call(root, "specify", 0, data={
                **spec_request("Unverified bounded visual example"),
                "outcome": (
                    "At a 320px viewport, the rendered profile card and account "
                    "summary remain aligned without overlap."
                ),
                "criteria": [{
                    "description": (
                        "At 320px, the rendered profile card and account summary "
                        "remain aligned without overlap."
                    ),
                    "check_kind": "review",
                    "check_target": "Rendered profile and account summary at 320px",
                }],
                "increments": [],
                "tasks": [{
                    "title": "Observe the bounded visual result",
                    "description": visual_request,
                    "criteria": [0],
                }],
            })
            feature = _selected_feature(result)
            task, criterion = feature["tasks"][0], feature["criteria"][0]
            self.assertEqual(task["description"], visual_request)
            self.assertEqual(
                feature["outcome"],
                "At a 320px viewport, the rendered profile card and account "
                "summary remain aligned without overlap.",
            )
            self.assertEqual(
                criterion["description"],
                "At 320px, the rendered profile card and account summary "
                "remain aligned without overlap.",
            )
            state_path = root / ".evospec" / "continuity.json"
            before_mismatched_method = state_path.read_bytes()
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "verify", result["revision"], data={
                    "criterion_id": criterion["id"],
                    "check_kind": "python-unittest",
                    "check_target": criterion["check_target"],
                    "task_id": task["id"],
                    "exit_code": 0,
                    "output_sha256": sha256(b"functional tests do not prove layout").hexdigest(),
                })
            self.assertEqual(raised.exception.code, "STALE_CRITERION")
            self.assertEqual(state_path.read_bytes(), before_mismatched_method)
            reported = self.call(root, "verify", result["revision"], data={
                "criterion_id": criterion["id"],
                "check_kind": "review",
                "check_target": criterion["check_target"],
                "task_id": task["id"],
                "report": (
                    "No rendered 320px observation was made; this visual "
                    "obligation remains unverified."
                ),
            })
            check = _criterion_check(_selected_feature(reported)["criteria"][0])
            self.assertEqual(check.get("status"), "REPORTED")
            self.assertFalse(check["passed"])
            self.assertEqual(check.get("source"), "CALLER_REPORTED")
            self.assertEqual(
                check.get("report"),
                "No rendered 320px observation was made; this visual "
                "obligation remains unverified.",
            )
            self.assertNotIn("exit_code", check)
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "close", reported["revision"])
            self.assertEqual(raised.exception.code, "CLOSE_BLOCKED")
            after_close = _selected_feature(self.call(root, "status", None))
            self.assertEqual(after_close["status"], "OPEN")
            self.assertEqual(after_close["closure_history"], [])
            self.assertIsNone(after_close["acceptance"])
            blockers = after_close["close_readiness"]["blockers"]
            if not _text_list(blockers):
                self.fail("expected close-readiness blocker messages")
            self.assertIn(
                f"criteria lack current passing checks or explicit review decisions: {criterion['id']}",
                blockers,
            )
            self.assertIn(f"Tasks are not complete: {task['id']}", blockers)
            self.assertTrue(
                after_close["pending_review_decisions"][0]["decision_required"],
            )
            with self.assertRaises(ContinuityError) as raised:
                self.accept_feature(root, reported)
            self.assertEqual(raised.exception.code, "ACCEPTANCE_BLOCKED")

            descriptive = self.call(root, "specify", reported["revision"], data={
                **spec_request("Descriptive functional method"),
                "criteria": [{
                    "description": "The user-visible behavior works.",
                    "check_kind": "functional",
                    "check_target": "Exercise the documented user journey",
                }],
                "increments": [],
                "tasks": [{"title": "Implement the behavior", "criteria": [0]}],
            })
            feature = _selected_feature(descriptive)
            criterion = feature["criteria"][0]
            task = feature["tasks"][0]
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "verify", descriptive["revision"], data={
                    "criterion_id": criterion["id"],
                    "check_kind": "functional",
                    "check_target": criterion["check_target"],
                    "task_id": task["id"],
                    "exit_code": 0,
                    "output_sha256": sha256(b"pretend functional pass").hexdigest(),
                })
            self.assertEqual(raised.exception.code, "UNSUPPORTED_EVIDENCE_METHOD")

    def test_explicit_acceptance_closes_with_either_mandate_close_intent(self) -> None:
        for close_feature in (False, True):
            with self.subTest(close_feature=close_feature), self._temp() as temporary:
                root = Path(temporary)
                created = self.call(root, "specify", 0, data={
                    **spec_request(f"Explicit acceptance {close_feature}"),
                    "increments": [],
                    "tasks": [{"title": "Complete the accepted Task", "criteria": [0]}],
                })
                feature = _selected_feature(created)
                task, criterion = feature["tasks"][0], feature["criteria"][0]
                started = self.call(root, "implement", created["revision"], data={
                    "feature_id": feature["id"], "phase": "start", "mode": "ALL",
                    "close_feature": close_feature,
                })
                mandate_id = _mandate_id(started)
                began = self.call(root, "implement", started["revision"], data={
                    "feature_id": feature["id"], "task_id": task["id"],
                    "phase": "begin", "mandate_id": mandate_id,
                })
                reported = self.call(root, "implement", began["revision"], data={
                    "feature_id": feature["id"], "task_id": task["id"],
                    "phase": "report", "result": "SUCCEEDED",
                    "report": "The Task result is caller-reported.",
                    "mandate_id": mandate_id,
                })
                verified = self.record_check(
                    root, reported["revision"], task, criterion,
                    mandate_id=mandate_id, feature_id=feature["id"],
                )
                current = _selected_feature(verified)
                self.assertIsNone(current["acceptance"])
                self.assertEqual(current["close_readiness"]["status"], "ACCEPTANCE_REQUIRED")
                with self.assertRaises(ContinuityError) as raised:
                    self.call(root, "close", verified["revision"], data={
                        "feature_id": feature["id"], "mandate_id": mandate_id,
                    })
                self.assertEqual(raised.exception.code, "ACCEPTANCE_REQUIRED")
                self.assertEqual(self.call(root, "status", None)["revision"], verified["revision"])

                accepted = self.accept_feature(root, verified, mandate_id=mandate_id)
                acceptance = _selected_feature(accepted)["acceptance"]
                if not _record(acceptance):
                    self.fail("expected a revision-bound explicit acceptance")
                acceptance_criteria = acceptance.get("criteria")
                acceptance_tasks = acceptance.get("tasks")
                if (
                    not _record_views(acceptance_criteria)
                    or not acceptance_criteria
                    or not _record_views(acceptance_tasks)
                    or not acceptance_tasks
                ):
                    self.fail("expected acceptance evidence for criteria and Tasks")
                self.assertEqual(acceptance["status"], "CURRENT")
                self.assertEqual(acceptance["feature_id"], feature["id"])
                self.assertEqual(acceptance["cycle"], 1)
                self.assertEqual(acceptance["mandate_id"], mandate_id)
                self.assertEqual(acceptance["basis_revision"], verified["revision"])
                self.assertEqual(acceptance["revision"], accepted["revision"])
                self.assertEqual(acceptance["session_id"], "ses_ac0_primary_123")
                self.assertEqual(
                    acceptance_criteria[0].get("check_ref"),
                    _criterion_check(
                        _selected_feature(verified)["criteria"][0],
                    ).get("evidence_ref"),
                )
                attempt_history = _selected_feature(verified)["tasks"][0].get(
                    "attempt_history",
                )
                if (
                    not isinstance(attempt_history, list)
                    or not attempt_history
                    or not _record(attempt_history[-1])
                ):
                    self.fail("expected a completed Task attempt in the projection")
                self.assertEqual(
                    acceptance_tasks[0].get("evidence_ref"),
                    attempt_history[-1].get("evidence_ref"),
                )

                closed = _continuity_view(execute(root, "complete", accepted["revision"], "ses_ac0_primary_123", {
                    "feature_id": feature["id"], "mandate_id": mandate_id, "acceptance_id": acceptance["id"],
                    "basis_digest": self.completion_view(root)["basis_digest"],
                }, opencode_observed=True))
                closed_feature = _selected_feature(closed)
                self.assertEqual(closed_feature["status"], "CLOSED")
                closed_acceptance = closed_feature["acceptance"]
                if not _record(closed_acceptance):
                    self.fail("expected the closure to consume its acceptance")
                self.assertEqual(closed_acceptance.get("status"), "CONSUMED")
                persisted = json.loads(
                    (root / ".evospec" / "continuity.json").read_text(encoding="utf-8"),
                )
                self.assertEqual(persisted["mandates"][feature["id"]]["id"], mandate_id)
                self.assertEqual(persisted["mandates"][feature["id"]]["close_feature"], close_feature)
                self.assertEqual(len(persisted.get("mandate_history", [])), 0)
                self.assertEqual(len(persisted["acceptances"]), 1)
                self.assertEqual(persisted["task_states"][task["id"]]["attempts"], 1)
                closure = persisted["closures"][-1]
                self.assertEqual(closure["acceptance_id"], acceptance["id"])
                self.assertEqual(closure["mandate_id"], mandate_id)
                self.assertEqual(closure["basis_revision"], verified["revision"])

    def test_sequential_feature_acceptance_close_and_stale_recovery(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            session_a, session_b = "ses_ac2_feature_a", "ses_ac2_feature_b"
            metrics_enabled = os.environ.get("EVOSPEC_EXECUTION_EFFICIENCY_METRICS") == "1"
            default_flow = "sequential" if metrics_enabled else "interleaved"
            flow = os.environ.get("EVOSPEC_EXECUTION_EFFICIENCY_FLOW", default_flow)
            self.assertIn(flow, {"interleaved", "sequential"})
            operation_log: list[str] = []
            actual_execute = execute

            def tracked_execute(
                call_root: Path,
                operation: str,
                expected_revision: int | None,
                session_id: str,
                data: dict[str, object] | None = None,
                file_operations: FileOperations | None = None,
            ) -> dict[str, object]:
                operation_log.append(operation)
                return actual_execute(
                    call_root, operation, expected_revision, session_id,
                    data, file_operations,
                )

            def one_task_request(title: str) -> dict[str, object]:
                request = spec_request(title)
                request["criteria"] = [{
                    "description": f"{title} passes its focused check.",
                    "check_kind": "python-unittest",
                    "check_target": "tests.test_continuity",
                }]
                request["increments"] = []
                request["tasks"] = [{
                    "title": f"Complete {title}.",
                    "criteria": [0],
                }]
                return request

            def finish_task(
                result: _ContinuityView,
                feature: _FeatureView,
                task: _TaskView,
                criterion: _CriterionView,
                session: str,
                mandate_id: str,
            ) -> _ContinuityView:
                begun = self.call(root, "implement", result["revision"], session, {
                    "feature_id": feature["id"], "task_id": task["id"],
                    "mandate_id": mandate_id, "phase": "begin",
                })
                reported = self.call(root, "implement", begun["revision"], session, {
                    "feature_id": feature["id"], "task_id": task["id"],
                    "mandate_id": mandate_id, "phase": "report",
                    "result": "SUCCEEDED", "report": f"Completed {feature['title']}.",
                })
                return self.record_check(
                    root, reported["revision"], task, criterion,
                    mandate_id=mandate_id, session=session,
                    feature_id=feature["id"],
                )

            def assert_acceptance_links(
                result: _ContinuityView,
                feature_id: str,
                mandate_id: str,
            ) -> _AcceptanceView:
                features = result.get("features")
                if not _feature_views(features):
                    raise AssertionError("expected projected Features")
                feature_view = next(
                    item for item in features if item["id"] == feature_id
                )
                acceptance = feature_view["acceptance"]
                if not _acceptance_view(acceptance):
                    raise AssertionError("expected the current explicit acceptance")
                self.assertEqual(acceptance["feature_id"], feature_id)
                self.assertEqual(acceptance["mandate_id"], mandate_id)
                self.assertEqual(acceptance["basis_revision"] + 1, result["revision"])
                self.assertEqual(acceptance["revision"], result["revision"])
                acceptance_tasks = acceptance.get("tasks")
                if not acceptance_tasks:
                    raise AssertionError("expected acceptance Task evidence")
                task_view = feature_view["tasks"][0]
                attempt_history = task_view.get("attempt_history")
                if (
                    not isinstance(attempt_history, list)
                    or not attempt_history
                    or not _record(attempt_history[-1])
                ):
                    raise AssertionError(
                        "expected acceptance to retain its completed attempt evidence",
                    )
                attempt_evidence_ref = attempt_history[-1].get("evidence_ref")
                if not _text(attempt_evidence_ref):
                    raise AssertionError("expected completed attempt evidence reference")
                if not acceptance["criteria"]:
                    raise AssertionError("expected acceptance criterion evidence")
                criterion_evidence_ref = _criterion_check(
                    feature_view["criteria"][0],
                ).get("evidence_ref")
                if not _text(criterion_evidence_ref):
                    raise AssertionError("expected current criterion evidence reference")
                self.assertEqual(
                    acceptance_tasks[0]["evidence_ref"],
                    attempt_evidence_ref,
                )
                self.assertEqual(
                    acceptance_tasks[0]["check_refs"],
                    [criterion_evidence_ref],
                )
                self.assertEqual(
                    acceptance["criteria"][0]["check_ref"],
                    criterion_evidence_ref,
                )
                return acceptance

            flow_started = time.perf_counter()
            with _profile_efficiency_calls(metrics_enabled) as derived_calls, patch(
                "tests.test_continuity.execute", side_effect=tracked_execute,
            ):
                created_a = self.call(
                    root, "specify", 0, session_a, one_task_request("Feature F1"),
                )
                feature_a = _selected_feature(created_a)
                task_a, criterion_a = feature_a["tasks"][0], feature_a["criteria"][0]
                started_a = self.call(root, "implement", created_a["revision"], session_a, {
                    "feature_id": feature_a["id"], "phase": "start", "mode": "ALL",
                })
                mandate_a = _mandate_id(started_a)
                checked_a = finish_task(
                    started_a, feature_a, task_a, criterion_a, session_a, mandate_a,
                )
                accepted_a = self.accept_feature(
                    root, checked_a, mandate_id=mandate_a, session=session_a,
                )
                first_acceptance = assert_acceptance_links(
                    accepted_a, feature_a["id"], mandate_a,
                )
                self.assertEqual(first_acceptance["status"], "CURRENT")
                self.assertEqual(_selected_feature(accepted_a)["status"], "OPEN")
                self.assertEqual(_selected_feature(accepted_a)["closure_history"], [])
                closure_a_acceptance_id = first_acceptance["id"]
                before_b = accepted_a
                if flow == "sequential":
                    accept_a_index = len(operation_log) - 1
                    closed_a = self.close_accepted(
                        root, accepted_a, mandate_id=mandate_a, session=session_a,
                    )
                    self.assertEqual(
                        operation_log[accept_a_index:],
                        ["accept", "close"],
                        "sequential F1 closes directly from its successful acceptance projection",
                    )
                    closure_a = _selected_feature(closed_a)["closure_history"][-1]
                    self.assertEqual(_selected_feature(closed_a)["status"], "CLOSED")
                    self.assertEqual(closure_a["acceptance_id"], first_acceptance["id"])
                    self.assertEqual(first_acceptance["revision"], accepted_a["revision"])
                    self.assertEqual(
                        closure_a["revision"], first_acceptance["revision"] + 1,
                    )
                    before_b = closed_a

                created_b = self.call(
                    root, "specify", before_b["revision"], session_b,
                    one_task_request("Feature F2"),
                )
                feature_b = _selected_feature(created_b)
                task_b, criterion_b = feature_b["tasks"][0], feature_b["criteria"][0]
                started_b = self.call(root, "implement", created_b["revision"], session_b, {
                    "feature_id": feature_b["id"], "phase": "start", "mode": "ALL",
                })
                mandate_b = _mandate_id(started_b)
                checked_b = finish_task(
                    started_b, feature_b, task_b, criterion_b, session_b, mandate_b,
                )
                accepted_b = self.accept_feature(
                    root, checked_b, mandate_id=mandate_b, session=session_b,
                )
                acceptance_b = assert_acceptance_links(
                    accepted_b, feature_b["id"], mandate_b,
                )
                accept_b_index = len(operation_log) - 1
                closed_b = self.close_accepted(
                    root, accepted_b, mandate_id=mandate_b, session=session_b,
                )
                self.assertEqual(
                    operation_log[accept_b_index:],
                    ["accept", "close"],
                    "a successful canonical accept projection goes directly to close",
                )
                closure_b = _selected_feature(closed_b)["closure_history"][-1]
                self.assertEqual(_selected_feature(closed_b)["status"], "CLOSED")
                self.assertEqual(closure_b["acceptance_id"], acceptance_b["id"])
                self.assertEqual(acceptance_b["revision"], accepted_b["revision"])
                self.assertEqual(acceptance_b["revision"], acceptance_b["basis_revision"] + 1)
                self.assertEqual(closure_b["revision"], closed_b["revision"])
                self.assertEqual(closure_b["revision"], accepted_b["revision"] + 1)

                if flow == "interleaved":
                    refreshed_a = self.call(root, "status", None, session_a)
                    self.assertEqual(refreshed_a["revision"], closed_b["revision"])
                    original_acceptance = cast(dict[str, object], _selected_feature(refreshed_a)["acceptance"])
                    self.assertEqual(original_acceptance["status"], "CURRENT")
                    self.assertEqual(original_acceptance["id"], first_acceptance["id"])
                    closed_a = self.close_accepted(
                        root, refreshed_a, mandate_id=mandate_a, session=session_a,
                    )
                    closure_a = _selected_feature(closed_a)["closure_history"][-1]
                    self.assertEqual(_selected_feature(closed_a)["status"], "CLOSED")
                    self.assertEqual(closure_a["acceptance_id"], first_acceptance["id"])
                    self.assertEqual(closure_a["revision"], closed_a["revision"])
                    self.assertEqual(closure_a["revision"], refreshed_a["revision"] + 1)
                    closure_a_acceptance_id = first_acceptance["id"]
                    final_result = closed_a
                else:
                    final_result = closed_b

            persisted = json.loads(
                (root / ".evospec" / "continuity.json").read_text(encoding="utf-8"),
            )
            expected_accepts = 2
            expected_closes = 2
            expected_statuses = 1 if flow == "interleaved" else 0
            self.assertEqual(operation_log.count("verify"), 2)
            self.assertEqual(operation_log.count("accept"), expected_accepts)
            self.assertEqual(operation_log.count("close"), expected_closes)
            self.assertEqual(operation_log.count("status"), expected_statuses)
            self.assertEqual(
                {item["task_id"] for item in persisted["attempts"]},
                {task_a["id"], task_b["id"]},
            )
            self.assertEqual(len(persisted["attempts"]), 2)
            self.assertEqual(len(persisted["checks"]), 2)
            self.assertEqual(len(persisted["closures"]), 2)
            self.assertEqual(len(persisted["acceptances"]), expected_accepts)
            self.assertEqual(
                {item["acceptance_id"] for item in persisted["closures"]},
                {acceptance_b["id"], closure_a_acceptance_id},
            )
            final_features = final_result.get("features")
            if not _feature_views(final_features):
                raise AssertionError("expected final projected Features")
            features = {feature["id"]: feature for feature in final_features}
            self.assertEqual(features[feature_a["id"]]["status"], "CLOSED")
            self.assertEqual(features[feature_b["id"]]["status"], "CLOSED")
            flow_wall_seconds = time.perf_counter() - flow_started
            if metrics_enabled:
                print("H7_PAIRED_FLOW " + json.dumps({
                    "flow": flow,
                    "core_operation_calls": len(operation_log),
                    "core_operation_counts": {
                        operation: operation_log.count(operation)
                        for operation in sorted(set(operation_log))
                    },
                    "direct_core_caller_requests": len(operation_log),
                    "adapter_tool_invocations": 0,
                    "input_snapshot_operations": operation_log.count("input_snapshot"),
                    "repository_input_snapshots": derived_calls["repository_input_snapshot"],
                    "repository_scans": derived_calls["_scan_once"],
                    "derived_call_counts": dict(sorted(derived_calls.items())),
                    "child_check_processes": 0,
                    "simulated_permission_assertions": 0,
                    "raw_protocol_stdin_bytes": None,
                    "raw_protocol_stdout_bytes": None,
                    "verification_checks": len(persisted["checks"]),
                    "acceptance_receipts": len(persisted["acceptances"]),
                    "closure_receipts": len(persisted["closures"]),
                    "stale_f1_close_rejected": False,
                    "both_features_closed": True,
                    "instrumented_wall_seconds": round(flow_wall_seconds, 3),
                    "boundary": "in-process direct Core fixture; no adapter or protocol wire",
                }, sort_keys=True))

    def test_uncovered_agreed_increment_blocks_acceptance_and_close_until_resolved(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            request = spec_request("Uncovered agreed Increment")
            increments = request.get("increments")
            tasks = request.get("tasks")
            if not _record_views(increments) or len(increments) < 2:
                self.fail("expected at least two Increment fixtures")
            if not _record_views(tasks) or not tasks:
                self.fail("expected a Task fixture")
            request["increments"] = increments[:2]
            request["tasks"] = tasks[:1]
            created = self.call(root, "specify", 0, data=request)
            feature = _selected_feature(created)
            task, criterion = feature["tasks"][0], feature["criteria"][0]
            uncovered = feature["increments"][1]["id"]
            started = self.call(root, "implement", created["revision"], data={
                "feature_id": feature["id"], "phase": "start", "mode": "ALL",
            })
            mandate_id = _mandate_id(started)
            completed = self.report_success(
                root, started, task, mandate_id=mandate_id,
            )
            completed = self.record_check(
                root, completed["revision"], task, criterion,
                mandate_id=mandate_id, feature_id=feature["id"],
            )
            feature_view = _selected_feature(completed)
            self.assertEqual(feature_view["tasks"][0]["status"], "COMPLETED")
            self.assertEqual(_mandate(completed)["status"], "PENDING")
            self.assertEqual(_mandate(completed)["missing_increment_task_ids"], [uncovered])
            self.assertEqual(feature_view["close_readiness"]["status"], "BLOCKED")
            blockers = feature_view["close_readiness"].get("blockers")
            if not _text_list(blockers):
                self.fail("expected close-readiness blocker messages")
            self.assertTrue(any(
                uncovered in blocker
                for blocker in blockers
            ))

            with self.assertRaises(ContinuityError) as raised:
                self.accept_feature(root, completed, mandate_id=mandate_id)
            self.assertEqual(raised.exception.code, "ACCEPTANCE_BLOCKED")
            self.assertIn(uncovered, str(raised.exception))
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "close", completed["revision"], data={
                    "feature_id": feature["id"], "mandate_id": mandate_id,
                })
            self.assertEqual(raised.exception.code, "CLOSE_BLOCKED")
            self.assertIn(uncovered, str(raised.exception))

            added = self.call(root, "tasks", completed["revision"], data={
                "feature_id": feature["id"], "mandate_id": mandate_id,
                "task_title": "Complete the second Increment",
                "increment_id": uncovered,
                "criteria_ids": [criterion["id"]],
            })
            second_task = _selected_feature(added)["tasks"][-1]
            completed = self.report_success(
                root, added, second_task, mandate_id=mandate_id,
            )
            completed = self.record_check(
                root, completed["revision"], second_task,
                _selected_feature(completed)["criteria"][0],
                mandate_id=mandate_id, feature_id=feature["id"],
            )
            self.assertEqual(_mandate(completed)["status"], "FINISHED")
            accepted = self.accept_feature(root, completed, mandate_id=mandate_id)
            closed = self.close_accepted(root, accepted, mandate_id=mandate_id)
            self.assertEqual(_selected_feature(closed)["status"], "CLOSED")

    def test_changed_task_snapshot_blocks_prior_mandate_evidence_until_rechecked(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            request = spec_request("Changed Task snapshot requires fresh evidence")
            increments, tasks = request["increments"], request["tasks"]
            if not _record_views(increments) or not increments:
                self.fail("expected the fixture's Increment")
            if not _record_views(tasks) or not tasks:
                self.fail("expected the fixture's Task")
            request["increments"] = increments[:1]
            request["tasks"] = tasks[:1]
            created = self.call(root, "specify", 0, data=request)
            feature = _selected_feature(created)
            task, criterion = feature["tasks"][0], feature["criteria"][0]

            started = self.call(root, "implement", created["revision"], data={
                "feature_id": feature["id"], "phase": "start", "mode": "PARTIAL",
                "task_ids": [task["id"]],
            })
            old_mandate_id = _mandate_id(started)
            reported = self.report_success(
                root, started, task, mandate_id=old_mandate_id,
            )
            checked = self.record_check(
                root, reported["revision"], task, criterion,
                mandate_id=old_mandate_id, feature_id=feature["id"],
            )
            old_check = _criterion_check(_selected_feature(checked)["criteria"][0])
            self.assertTrue(old_check["fresh"])
            self.assertTrue(old_check["passed"])
            self.assertEqual(old_check.get("task_id"), task["id"])
            self.assertEqual(old_check.get("mandate_id"), old_mandate_id)

            tasks_path = root / "specs" / feature["directory"] / "tasks.md"
            original_tasks = tasks_path.read_text(encoding="utf-8")
            changed_tasks = original_tasks.replace(
                "Keep the recorded outcome distinct from its checks.",
                "Keep this Task aligned with the accepted outcome.",
                1,
            )
            self.assertNotEqual(changed_tasks, original_tasks)
            tasks_path.write_text(changed_tasks, encoding="utf-8")
            proposed = self.call(root, "status", None)
            self.assertIsNone(proposed["status"])
            reconciled = self.call(root, "use", proposed["revision"], data={"feature_id": feature["id"]})
            self.assertEqual(_mandate(reconciled)["status"], "STALE_SCOPE")

            replacement = self.call(root, "implement", reconciled["revision"], data={
                "feature_id": feature["id"], "phase": "start", "mode": "ALL",
                "replace_mandate_id": old_mandate_id,
            })
            new_mandate_id = _mandate_id(replacement)
            self.assertNotEqual(new_mandate_id, old_mandate_id)
            self.assertEqual(_mandate(replacement)["status"], "PENDING")
            replacement_feature = _selected_feature(replacement)
            stale_check = _criterion_check(replacement_feature["criteria"][0])
            self.assertEqual(replacement_feature["cycle"], feature["cycle"])
            # The Task ID survives, but the changed Task snapshot invalidates reuse.
            self.assertEqual(replacement_feature["tasks"][0]["id"], task["id"])
            self.assertNotEqual(
                replacement_feature["tasks"][0]["description"], task["description"],
            )
            self.assertEqual(stale_check.get("task_id"), task["id"])
            self.assertFalse(stale_check["fresh"])
            self.assertFalse(stale_check["passed"])
            self.assertEqual(stale_check.get("status"), "STALE")
            self.assertEqual(replacement_feature["tasks"][0]["status"], "READY")

            state_path = root / ".evospec" / "continuity.json"
            before_blocked_acceptance = state_path.read_bytes()
            with self.assertRaises(ContinuityError) as raised:
                self.accept_feature(
                    root, replacement, mandate_id=new_mandate_id,
                )
            self.assertEqual(raised.exception.code, "ACCEPTANCE_BLOCKED")
            self.assertEqual(state_path.read_bytes(), before_blocked_acceptance)
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "close", replacement["revision"], data={
                    "feature_id": feature["id"],
                    "mandate_id": new_mandate_id,
                    "acceptance_id": "D-" + "f" * 32,
                })
            self.assertEqual(raised.exception.code, "CLOSE_BLOCKED")
            still_open = _selected_feature(self.call(root, "status", None))
            self.assertEqual(still_open["status"], "OPEN")
            self.assertIsNone(still_open["acceptance"])
            self.assertEqual(still_open["closure_history"], [])

            current_task = still_open["tasks"][0]
            current_criterion = still_open["criteria"][0]
            completed = self.report_success(
                root, replacement, current_task, mandate_id=new_mandate_id,
            )
            rechecked = self.record_check(
                root, completed["revision"], current_task, current_criterion,
                mandate_id=new_mandate_id, feature_id=feature["id"],
            )
            current_check = _criterion_check(
                _selected_feature(rechecked)["criteria"][0],
            )
            self.assertTrue(current_check["fresh"])
            self.assertTrue(current_check["passed"])
            self.assertEqual(current_check.get("mandate_id"), new_mandate_id)
            persisted = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(len(persisted["checks"]), 2)
            self.assertEqual(persisted["checks"][0]["mandate_id"], old_mandate_id)
            self.assertEqual(persisted["checks"][1]["mandate_id"], new_mandate_id)

            accepted = self.accept_feature(
                root, rechecked, mandate_id=new_mandate_id,
            )
            closed = self.close_accepted(
                root, accepted, mandate_id=new_mandate_id,
            )
            self.assertEqual(_selected_feature(closed)["status"], "CLOSED")

    def test_exact_mandate_replacement_reuses_only_proven_retained_work(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            request = spec_request("Reduce agreed Increment scope")
            increments = request.get("increments")
            tasks = request.get("tasks")
            if not _record_views(increments) or len(increments) < 2:
                self.fail("expected at least two Increment fixtures")
            if not _record_views(tasks) or not tasks:
                self.fail("expected a Task fixture")
            request["increments"] = increments[:2]
            request["tasks"] = tasks[:1]
            created = self.call(root, "specify", 0, data=request)
            feature = _selected_feature(created)
            task, criterion = feature["tasks"][0], feature["criteria"][0]
            retired_increment = feature["increments"][1]
            started = self.call(root, "implement", created["revision"], data={
                "feature_id": feature["id"], "phase": "start", "mode": "ALL",
            })
            old_mandate_id = _mandate_id(started)
            reported = self.report_success(
                root, started, task, mandate_id=old_mandate_id,
            )
            self.record_check(
                root, reported["revision"], task, criterion,
                mandate_id=old_mandate_id, feature_id=feature["id"],
            )
            spec_path = root / "specs" / feature["directory"] / "spec.md"
            increment_block = (
                f'- <a name="{retired_increment["id"]}"></a> **{retired_increment["title"]}**\n'
                f"  Outcome: {retired_increment['outcome']}"
            )
            spec_path.write_text(
                spec_path.read_text(encoding="utf-8").replace(increment_block, ""),
                encoding="utf-8",
            )
            proposed = self.call(root, "status", None)
            reconciled = self.call(root, "use", proposed["revision"], data={"feature_id": feature["id"]})
            self.assertEqual(
                _mandate(reconciled)["status"], "STALE_SCOPE",
            )
            replacement = self.call(root, "implement", reconciled["revision"], data={
                "feature_id": feature["id"], "phase": "start", "mode": "ALL",
                "replace_mandate_id": old_mandate_id,
            })
            new_mandate_id = _mandate_id(replacement)
            current = _selected_feature(replacement)
            retained_increment = feature["increments"][0]
            self.assertEqual([item["id"] for item in current["increments"]], [
                retained_increment["id"],
            ])
            self.assertEqual([item["id"] for item in current["tasks"]], [task["id"]])
            self.assertEqual(
                current["tasks"][0]["increment_id"], retained_increment["id"],
            )
            self.assertEqual(current["tasks"][0]["status"], "COMPLETED")
            self.assertEqual(current["tasks"][0]["attempts"], 1)
            self.assertEqual(_mandate(replacement)["status"], "FINISHED")
            current_check = _criterion_check(current["criteria"][0])
            self.assertTrue(current_check["fresh"])
            self.assertTrue(current_check["passed"])
            self.assertEqual(current_check.get("status"), "VERIFIED")
            self.assertTrue(current_check.get("reused_from_prior_mandate"))
            self.assertEqual(current_check.get("mandate_id"), old_mandate_id)
            self.assertEqual(
                [item["id"] for item in _mandate_increments(replacement)],
                [retained_increment["id"]],
            )
            self.assertEqual(len(current["acceptance_history"]), 0)

            persisted = json.loads(
                (root / ".evospec" / "continuity.json").read_text(encoding="utf-8"),
            )
            self.assertEqual(len(persisted["attempts"]), 1)
            self.assertEqual(len(persisted["checks"]), 1)
            prior_attempt = persisted["attempts"][0]
            prior_check = persisted["checks"][0]
            self.assertEqual(prior_attempt["task_id"], task["id"])
            self.assertEqual(prior_attempt["feature_id"], feature["id"])
            self.assertEqual(prior_attempt["mandate_id"], old_mandate_id)
            self.assertEqual(prior_attempt["task_digest"], prior_check["task_digest"])
            self.assertEqual(prior_check["task_id"], task["id"])
            self.assertEqual(prior_check["feature_id"], feature["id"])
            self.assertEqual(prior_check["mandate_id"], old_mandate_id)
            self.assertEqual(prior_check["evidence_status"], "VERIFIED")
            self.assertEqual(current_check.get("evidence_ref"), prior_check["evidence_ref"])
            completion = current["tasks"][0].get("completion_evidence")
            self.assertTrue(_record(completion))
            if not _record(completion):
                self.fail("expected retained completion evidence")
            implementation = completion.get("implementation_attempt")
            self.assertTrue(_record(implementation))
            if not _record(implementation):
                self.fail("expected the original implementation attempt link")
            self.assertEqual(
                implementation.get("evidence_ref"), prior_attempt["evidence_ref"],
            )
            self.assertEqual(implementation.get("mandate_id"), old_mandate_id)
            self.assertTrue(implementation.get("reused_from_prior_mandate"))
            self.assertEqual(
                completion.get("check_refs"), [prior_check["evidence_ref"]],
            )
            self.assertEqual(
                [item["id"] for item in persisted["mandate_history"]],
                [old_mandate_id],
            )
            self.assertEqual(
                prior_check["evidence_ref"], persisted["checks"][0]["evidence_ref"],
            )
            self.assertFalse(
                persisted["identity_metadata"][retired_increment["id"]]["active"],
            )
            accepted = self.accept_feature(root, replacement, mandate_id=new_mandate_id)
            closed = self.close_accepted(root, accepted, mandate_id=new_mandate_id)
            self.assertEqual(_selected_feature(closed)["status"], "CLOSED")
            self.assertEqual(len(_selected_feature(closed)["closure_history"]), 1)
            closed_state = json.loads(
                (root / ".evospec" / "continuity.json").read_text(encoding="utf-8"),
            )
            self.assertEqual(closed_state["attempts"], persisted["attempts"])
            self.assertEqual(closed_state["checks"], persisted["checks"])

            def compact_closed() -> dict[str, object]:
                status = execute(root, "status", None, "ses_ac0_primary_123", compact=True)
                self.assertEqual(status["revision"], closed["revision"])
                self.assertNotIn("next_verification", status)
                summary = cast(dict[str, object], status["feature"])
                self.assertEqual(summary["status"], "CLOSED")
                return summary

            before_drift = compact_closed()
            self.assertNotIn("previous_check_inputs_changed", before_drift)
            self.assertEqual(cast(dict[str, object], before_drift["progress"])["criteria_verified"], 1)

            _ = (root / "input.txt").write_bytes(b"new input after closure")
            before_reads = _tree_snapshot(root)
            after_drift = compact_closed()
            criterion_after_drift, = cast(list[dict[str, object]], after_drift["criteria"])
            self.assertEqual(criterion_after_drift["evidence_status"], "VERIFIED")
            self.assertEqual(criterion_after_drift["accepted_at_close"], "CHECK_PASSED")
            self.assertNotIn("previous_check_inputs_changed", after_drift)
            self.assertEqual(cast(dict[str, object], after_drift["progress"])["criteria_verified"], 1)
            with patch.object(continuity_status, "_INLINE_WORK_BYTES", 4096):
                bounded = compact_closed()
            self.assertEqual(bounded["criteria"], [])
            self.assertEqual(cast(dict[str, object], bounded["progress"])["criteria_verified"], 1)
            self.assertEqual(_tree_snapshot(root), before_reads)

    def test_newer_legacy_failure_invalidates_reused_acceptance_evidence(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            request = spec_request("Legacy failure supersedes reused evidence")
            increments = request.get("increments")
            tasks = request.get("tasks")
            if not _record_views(increments) or len(increments) < 2:
                self.fail("expected at least two Increment fixtures")
            if not _record_views(tasks) or not tasks:
                self.fail("expected a Task fixture")
            request["increments"] = increments[:2]
            request["tasks"] = tasks[:1]
            created = self.call(root, "specify", 0, data=request)
            feature = _selected_feature(created)
            task, criterion = feature["tasks"][0], feature["criteria"][0]
            retired_increment = feature["increments"][1]
            started = self.call(root, "implement", created["revision"], data={
                "feature_id": feature["id"], "phase": "start", "mode": "ALL",
            })
            old_mandate_id = _mandate_id(started)
            reported = self.report_success(
                root, started, task, mandate_id=old_mandate_id,
            )
            self.record_check(
                root, reported["revision"], task, criterion,
                mandate_id=old_mandate_id, feature_id=feature["id"],
            )
            spec_path = root / "specs" / feature["directory"] / "spec.md"
            increment_block = (
                f'- <a name="{retired_increment["id"]}"></a> **{retired_increment["title"]}**\n'
                f"  Outcome: {retired_increment['outcome']}"
            )
            spec_path.write_text(
                spec_path.read_text(encoding="utf-8").replace(increment_block, ""),
                encoding="utf-8",
            )
            proposed = self.call(root, "status", None)
            reconciled = self.call(root, "use", proposed["revision"], data={"feature_id": feature["id"]})
            replacement = self.call(root, "implement", reconciled["revision"], data={
                "feature_id": feature["id"], "phase": "start", "mode": "ALL",
                "replace_mandate_id": old_mandate_id,
            })
            new_mandate_id = _mandate_id(replacement)
            accepted = self.accept_feature(
                root, replacement, mandate_id=new_mandate_id,
            )
            state_path = root / ".evospec" / "continuity.json"
            state = json.loads(state_path.read_text(encoding="utf-8"))
            latest_revision = state["revision"] + 1
            newer_legacy_failure = dict(state["checks"][0])
            newer_legacy_failure.update({
                "recorded_revision": latest_revision,
                "mandate_id": new_mandate_id,
                "exit_code": 1,
            })
            for key in (
                "feature_id", "feature_cycle", "purpose", "evidence_status",
                "source", "evidence_ref", "input_snapshot_before",
                "input_snapshot_after", "outcome_digest", "increment_digest",
            ):
                newer_legacy_failure.pop(key, None)
            state["checks"].append(newer_legacy_failure)
            state["revision"] = latest_revision
            state_path.write_text(
                json.dumps(state, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
                encoding="utf-8",
            )

            projected = _selected_feature(self.call(root, "status", None))
            self.assertEqual(projected["acceptance_history"], state["acceptances"])
            self.assertEqual(cast(dict[str, object], projected["acceptance"])["status"], "STALE")
            self.assertEqual(accepted["revision"] + 1, state["revision"])

    def test_criterion_only_replacement_reuses_only_attributable_successful_attempt(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            replacement, original_attempt, old_mandate_id, task, criterion = (
                self._criterion_only_replacement(root)
            )
            mandate_id = _mandate_id(replacement)
            self.assertNotEqual(mandate_id, old_mandate_id)
            self.assertEqual(_selected_feature(replacement)["tasks"][0]["status"], "REPORTED")
            self.assertEqual(_mandate(replacement)["status"], "REPORTED")

            verified = self.record_check(
                root, replacement["revision"], task, criterion,
                mandate_id=mandate_id,
                feature_id=_selected_feature(replacement)["id"],
            )
            feature = _selected_feature(verified)
            self.assertEqual(feature["tasks"][0]["status"], "COMPLETED")
            self.assertEqual(_mandate(verified)["status"], "FINISHED")
            self.assertEqual(feature["tasks"][0]["attempts"], 1)
            completion = feature["tasks"][0].get("completion_evidence")
            self.assertTrue(_record(completion))
            if not _record(completion):
                self.fail("expected completion to link the original attempt and current check")
            implementation = completion.get("implementation_attempt")
            if not _record(implementation):
                self.fail("expected completion's original implementation attempt link")
            self.assertEqual(implementation.get("evidence_ref"), original_attempt["evidence_ref"])
            self.assertEqual(implementation.get("mandate_id"), old_mandate_id)
            self.assertTrue(implementation.get("reused_from_prior_mandate"))
            current_check_refs = completion.get("check_refs")
            self.assertEqual(
                current_check_refs,
                [_criterion_check(feature["criteria"][0]).get("evidence_ref")],
            )

            accepted = self.accept_feature(root, verified, mandate_id=mandate_id)
            acceptance = _selected_feature(accepted)["acceptance"]
            if not _record(acceptance):
                self.fail("expected current acceptance evidence")
            accepted_tasks = acceptance.get("tasks")
            if not _record_views(accepted_tasks) or not accepted_tasks:
                self.fail("expected an accepted Task basis")
            self.assertEqual(accepted_tasks[0]["evidence_ref"], original_attempt["evidence_ref"])
            self.assertEqual(accepted_tasks[0]["attempt_mandate_id"], old_mandate_id)
            self.assertEqual(
                accepted_tasks[0]["check_refs"], current_check_refs,
            )
            increment_coverage = acceptance.get("increment_coverage")
            if not _record_views(increment_coverage) or not increment_coverage:
                self.fail("expected accepted Increment coverage")
            self.assertEqual(
                increment_coverage[0].get("increment_id"),
                _selected_feature(accepted)["increments"][0]["id"],
            )
            state = json.loads(
                (root / ".evospec" / "continuity.json").read_text(encoding="utf-8"),
            )
            self.assertEqual(state["attempts"][0], original_attempt)
            closed = self.close_accepted(root, accepted, mandate_id=mandate_id)
            self.assertEqual(_selected_feature(closed)["status"], "CLOSED")
            self.assertEqual(len(_selected_feature(closed)["closure_history"]), 1)

    def test_legacy_attempt_without_task_attribution_does_not_carry_forward(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            replacement, original_attempt, old_mandate_id, task, criterion = (
                self._criterion_only_replacement(
                    root, remove_attempt_attribution=True,
                )
            )
            mandate_id = _mandate_id(replacement)
            verified = self.record_check(
                root, replacement["revision"], task, criterion,
                mandate_id=mandate_id,
                feature_id=_selected_feature(replacement)["id"],
            )
            feature = _selected_feature(verified)
            self.assertNotEqual(feature["tasks"][0]["status"], "COMPLETED")
            self.assertEqual(_mandate(verified)["status"], "PENDING")
            with self.assertRaises(ContinuityError) as raised:
                self.accept_feature(root, verified, mandate_id=mandate_id)
            self.assertEqual(raised.exception.code, "ACCEPTANCE_BLOCKED")
            persisted = json.loads(
                (root / ".evospec" / "continuity.json").read_text(encoding="utf-8"),
            )
            self.assertNotIn("task_digest", persisted["attempts"][0])
            self.assertEqual(persisted["attempts"][0]["evidence_ref"], original_attempt["evidence_ref"])
            self.assertEqual(persisted["attempts"][0]["mandate_id"], old_mandate_id)

    def test_unrelated_edit_does_not_discard_an_attributed_attempt(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            replacement, _original_attempt, old_mandate_id, task, criterion = (
                self._criterion_only_replacement(root, change_input=True)
            )
            mandate_id = _mandate_id(replacement)
            verified = self.record_check(
                root, replacement["revision"], task, criterion,
                mandate_id=mandate_id,
                feature_id=_selected_feature(replacement)["id"],
            )
            feature = _selected_feature(verified)
            self.assertEqual(feature["tasks"][0]["status"], "COMPLETED")
            self.assertEqual(_mandate(verified)["status"], "FINISHED")
            self.assertNotEqual(mandate_id, old_mandate_id)

    def test_optional_new_observation_needs_no_implementation_replay(self) -> None:
        self._exercise_greeting_revalidation("same_mandate")

    def test_revised_task_scope_requires_current_attempt_but_not_product_rewrite(self) -> None:
        self._exercise_greeting_revalidation("complete")

    def test_revised_task_scope_rejects_report_only_and_failed_revalidation(self) -> None:
        for scenario in ("report_only", "material_regression"):
            with self.subTest(scenario=scenario):
                self._exercise_greeting_revalidation(scenario)

    def _exercise_greeting_revalidation(self, scenario: str) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            product = root / "greeting.py"
            cases = root / "greeting-cases.txt"
            cases.write_bytes(b"Ada|Hello, Ada!\n")
            (root / "tests").mkdir()
            (root / "tests" / "__init__.py").write_bytes(b"")
            (root / "tests" / "test_greeting.py").write_text(
                "import unittest\n"
                "from pathlib import Path\n"
                "from greeting import greet\n\n"
                "class GreetingTest(unittest.TestCase):\n"
                "    def test_greeting_cases(self):\n"
                "        for case in Path('greeting-cases.txt').read_text().splitlines():\n"
                "            name, expected = case.split('|')\n"
                "            self.assertEqual(greet(name), expected)\n",
                encoding="utf-8",
            )
            created = self.call(root, "specify", 0, data={
                "title": "Personalized greeting",
                "outcome": "Greet the person named by the caller.",
                "increments": [{"title": "Greeting", "outcome": "Render a named greeting."}],
                "tasks": [{
                    "title": "Provide the named greeting",
                    "increment_index": 0, "criteria": [0],
                }],
                "criteria": [{
                    "description": "The greeting addresses the supplied name.",
                    "check_kind": "python-unittest", "check_target": "tests.test_greeting",
                }],
            })
            feature = _selected_feature(created)
            task, criterion = feature["tasks"][0], feature["criteria"][0]
            feature_scope = {"feature_id": feature["id"]}
            ledger = root / ".evospec" / "continuity.json"

            def greeting_check(
                mandate_id: str, *, expected_exit: int = 0,
            ) -> dict[str, object]:
                result = subprocess.run(
                    [sys.executable, "-B", "-m", "unittest", criterion["check_target"]],
                    cwd=root, capture_output=True, timeout=15, check=False,
                )
                self.assertEqual(result.returncode, expected_exit, result.stderr.decode(errors="replace"))
                if expected_exit:
                    self.assertIn(b"AssertionError: 'Hello, Ada!' != 'Hello, Grace!'", result.stderr)
                return {
                    **feature_scope, "mandate_id": mandate_id, "task_id": task["id"],
                    "criterion_id": criterion["id"], "check_kind": criterion["check_kind"],
                    "check_target": criterion["check_target"], "exit_code": result.returncode,
                    "output_sha256": sha256(result.stdout + result.stderr).hexdigest(),
                }

            partial = self.call(root, "implement", created["revision"], data={
                **feature_scope, "phase": "start", "mode": "PARTIAL", "task_ids": [task["id"]],
            })
            partial_id = _mandate_id(partial)
            task_scope = {**feature_scope, "task_id": task["id"], "mandate_id": partial_id}
            begun = self.call(root, "implement", partial["revision"], data={
                **task_scope, "phase": "begin", "report": "Implement the named greeting.",
            })
            product.write_bytes(b'def greet(name):\n    return f"Hello, {name}!"\n')
            product_before = (product.read_bytes(), product.stat().st_mtime_ns)
            reported = self.call(root, "implement", begun["revision"], data={
                **task_scope, "phase": "report", "result": "SUCCEEDED",
                "report": "Implemented greeting.py to format the supplied name.",
            })
            checked = self.call(
                root, "verify", reported["revision"],
                data=greeting_check(partial_id),
            )
            self.assertEqual(_selected_feature(checked)["tasks"][0]["status"], "COMPLETED")
            self.assertEqual(_mandate(checked)["status"], "FINISHED")
            original = json.loads(ledger.read_bytes())
            old_attempt, = original["attempts"]
            old_check, = original["checks"]
            self.assertEqual(old_attempt["task_digest"], old_check["task_digest"])

            # More fixture cases do not erase the previous observation.
            cases.write_bytes(b"Ada|Hello, Ada!\nGrace|Hello, Grace!\n")
            if scenario == "same_mandate":
                stale = self.call(root, "status", None)
                stale_feature = _selected_feature(stale)
                stale_task, = stale_feature["tasks"]
                stale_check = _criterion_check(stale_feature["criteria"][0])
                self.assertEqual(stale["revision"], checked["revision"])
                self.assertEqual(_mandate_id(stale), partial_id)
                self.assertIsNone(_mandate(stale)["next_task"])
                self.assertIsNone(stale["execution"])
                self.assertEqual((stale_task["id"], stale_task["status"]), (task["id"], "COMPLETED"))
                self.assertTrue(stale_check["passed"])
                self.assertEqual(stale_check.get("evidence_ref"), old_check["evidence_ref"])

                before = _tree_snapshot(root)
                with self.assertRaises(ContinuityError) as raised:
                    self.call(root, "implement", stale["revision"], data={**task_scope, "phase": "begin"})
                self.assertEqual(raised.exception.code, "TASK_NOT_ELIGIBLE")
                self.assertEqual(_tree_snapshot(root), before)

                evidence = greeting_check(partial_id)
                refreshed = self.call(root, "verify", stale["revision"], data=evidence)
                refreshed_feature = _selected_feature(refreshed)
                refreshed_task, = refreshed_feature["tasks"]
                refreshed_criterion, = refreshed_feature["criteria"]
                self.assertEqual(refreshed["revision"], stale["revision"] + 1)
                self.assertEqual(
                    (refreshed_feature["id"], _mandate_id(refreshed)), (feature["id"], partial_id),
                )
                self.assertEqual(
                    (refreshed_task["id"], refreshed_task["status"], refreshed_task["attempts"]),
                    (task["id"], "COMPLETED", 1),
                )
                self.assertEqual(refreshed_criterion["id"], criterion["id"])
                check = _criterion_check(refreshed_criterion)
                self.assertTrue(check["fresh"] and check["passed"])
                self.assertEqual((check["task_id"], check.get("mandate_id")), (task["id"], partial_id))
                final = json.loads(ledger.read_bytes())
                self.assertEqual(final["attempts"], [old_attempt])
                self.assertEqual(final.get("task_events", []), original.get("task_events", []))
                preserved, fresh = final["checks"]
                self.assertEqual(preserved, old_check)
                self.assertNotEqual(fresh["evidence_ref"], old_check["evidence_ref"])
                self.assertEqual(fresh["evidence_ref"], check.get("evidence_ref"))
                self.assertEqual(fresh["criterion_id"], criterion["id"])
                self.assertEqual(fresh["task_digest"], old_check["task_digest"])
                self.assertEqual(fresh["output_sha256"], evidence["output_sha256"])
                self.assertEqual((product.read_bytes(), product.stat().st_mtime_ns), product_before)
                return

            tasks_path = root / "specs" / feature["directory"] / "tasks.md"
            tasks_path.write_bytes(tasks_path.read_bytes().replace(
                b"<!-- evospec-task-description -->\n",
                b"<!-- evospec-task-description -->\n  Revalidate the expanded greeting scope.\n",
            ))
            replacement = self.call(root, "implement", checked["revision"], data={
                **feature_scope, "phase": "start", "mode": "ALL", "close_feature": True,
                "replace_mandate_id": partial_id,
            })
            current_id = _mandate_id(replacement)
            self.assertNotEqual(current_id, partial_id)
            current_task_scope = {**task_scope, "mandate_id": current_id}
            close_scope = {**feature_scope, "mandate_id": current_id}
            incomplete = f"Tasks are not complete: {task['id']}"
            missing_check = (
                "criteria lack current passing checks or explicit review decisions: "
                f"{criterion['id']}"
            )

            def assert_close_blocked(view: _ContinuityView, message: str) -> None:
                before = _tree_snapshot(root)
                with self.assertRaises(ContinuityError) as raised:
                    self.call(root, "close", view["revision"], data=close_scope)
                self.assertEqual(raised.exception.code, "CLOSE_BLOCKED")
                self.assertEqual(str(raised.exception), message)
                self.assertEqual(_tree_snapshot(root), before)

            def revalidate(
                ready: _ContinuityView, *, expected_exit: int = 0,
            ) -> tuple[_ContinuityView, dict[str, object]]:
                begun = self.call(root, "implement", ready["revision"], data={
                    **current_task_scope, "phase": "begin",
                    "report": "Revalidate the existing greeting against both current cases without editing it.",
                })
                evidence = greeting_check(current_id, expected_exit=expected_exit)
                reported = self.call(root, "implement", begun["revision"], data={
                    **current_task_scope, "phase": "report",
                    "result": "BLOCKED" if expected_exit else "SUCCEEDED",
                    "report": (
                        "tests.test_greeting failed for Grace; no product files changed."
                        if expected_exit else
                        "tests.test_greeting passed for Ada and Grace; no product files changed."
                    ),
                })
                return reported, evidence

            if scenario == "report_only":
                reported, _ = revalidate(replacement)
                current = _selected_feature(reported)
                self.assertEqual(current["tasks"][0]["status"], "REPORTED")
                self.assertFalse(_criterion_check(current["criteria"][0])["fresh"])
                assert_close_blocked(reported, f"{missing_check}; {incomplete}")
                return

            if scenario == "material_regression":
                # Simulate a separate regression: Ada still passes, but Grace does not.
                broken = b'def greet(name):\n    return "Hello, Ada!"\n'
                product.write_bytes(broken)
                reported, evidence = revalidate(replacement, expected_exit=1)
                failed = self.call(root, "verify", reported["revision"], data=evidence)
                current = _selected_feature(failed)
                self.assertEqual(current["tasks"][0]["status"], "BLOCKED")
                check = _criterion_check(current["criteria"][0])
                self.assertTrue(check["fresh"])
                self.assertEqual(check.get("status"), "FAILED")
                assert_close_blocked(failed, f"{missing_check}; {incomplete}")
                self.assertEqual(product.read_bytes(), broken)

                # Even a fresh pass after an external repair cannot waive a blocked attempt.
                product.write_bytes(product_before[0])
                passed = self.call(
                    root, "verify", failed["revision"],
                    data=greeting_check(current_id),
                )
                current = _selected_feature(passed)
                self.assertTrue(_criterion_check(current["criteria"][0])["passed"])
                self.assertEqual(current["tasks"][0]["status"], "BLOCKED")
                self.assertEqual(current["tasks"][0]["id"], task["id"])
                self.assertEqual(current["criteria"][0]["id"], criterion["id"])
                self.assertEqual(json.loads(ledger.read_bytes())["attempts"][0], old_attempt)
                assert_close_blocked(passed, incomplete)
                return

            verified = self.call(
                root, "verify", replacement["revision"],
                data=greeting_check(current_id),
            )
            current = _selected_feature(verified)
            check = _criterion_check(current["criteria"][0])
            self.assertTrue(check["fresh"])
            self.assertTrue(check["passed"])
            self.assertEqual(check.get("status"), "VERIFIED")
            self.assertEqual(check["task_id"], task["id"])
            self.assertEqual(check.get("mandate_id"), current_id)
            self.assertEqual(_mandate(verified)["status"], "PENDING")
            self.assertEqual(current["tasks"][0]["status"], "READY")
            self.assertEqual(current["tasks"][0]["attempts"], 1)
            blocked = json.loads(ledger.read_bytes())
            self.assertEqual(blocked["attempts"], [old_attempt])
            current_check = blocked["checks"][-1]
            self.assertEqual(current_check["criterion_digest"], old_check["criterion_digest"])
            self.assertNotEqual(current_check["task_digest"], old_attempt["task_digest"])
            assert_close_blocked(verified, incomplete)

            before = _tree_snapshot(root)
            for revision, mandate_id, code in (
                (verified["revision"] - 1, current_id, "STALE_REVISION"),
                (verified["revision"], partial_id, "MANDATE_MISMATCH"),
            ):
                with self.subTest(code=code), self.assertRaises(ContinuityError) as raised:
                    self.call(root, "implement", revision, data={
                        **current_task_scope, "phase": "begin", "mandate_id": mandate_id,
                    })
                self.assertEqual(raised.exception.code, code)
                self.assertEqual(_tree_snapshot(root), before)

            reported, evidence = revalidate(verified)
            revalidated = self.call(root, "verify", reported["revision"], data=evidence)
            self.assertEqual(_mandate(revalidated)["status"], "FINISHED")
            self.assertEqual(_selected_feature(revalidated)["tasks"][0]["status"], "COMPLETED")
            accepted = self.accept_feature(root, revalidated, mandate_id=current_id)
            before = _tree_snapshot(root)
            for data in (close_scope, {**close_scope, "acceptance_id": partial_id}):
                with self.assertRaises(ContinuityError) as raised:
                    self.call(root, "close", accepted["revision"], data=data)
                self.assertEqual(raised.exception.code, "ACCEPTANCE_REQUIRED")
                self.assertEqual(_tree_snapshot(root), before)
            closed = self.close_accepted(root, accepted, mandate_id=current_id)
            final_feature = _selected_feature(closed)
            self.assertEqual(final_feature["status"], "CLOSED")
            self.assertEqual(final_feature["id"], feature["id"])
            self.assertEqual(final_feature["cycle"], feature["cycle"])
            self.assertEqual(final_feature["tasks"][0]["id"], task["id"])
            self.assertEqual(final_feature["criteria"][0]["id"], criterion["id"])
            self.assertEqual((product.read_bytes(), product.stat().st_mtime_ns), product_before)

            final = json.loads(ledger.read_bytes())
            preserved, new_attempt = final["attempts"]
            self.assertEqual(preserved, old_attempt)
            self.assertEqual((new_attempt["attempt"], new_attempt["mandate_id"]), (2, current_id))
            self.assertEqual(new_attempt["task_digest"], current_check["task_digest"])
            self.assertEqual(len(final["checks"]), 3)
            self.assertEqual(final["checks"][:2], [old_check, current_check])
            revalidation_check = final["checks"][-1]
            self.assertGreater(revalidation_check["recorded_revision"], new_attempt["reported_revision"])
            self.assertEqual(revalidation_check["output_sha256"], evidence["output_sha256"])
            acceptance = final["acceptances"][-1]
            self.assertEqual(acceptance["mandate_id"], current_id)
            accepted_task, = acceptance["tasks"]
            accepted_criterion, = acceptance["criteria"]
            self.assertEqual(accepted_task["evidence_ref"], new_attempt["evidence_ref"])
            self.assertEqual(accepted_task["check_refs"], [revalidation_check["evidence_ref"]])
            self.assertEqual(accepted_criterion["check_ref"], revalidation_check["evidence_ref"])

    def test_close_journal_recovers_admitted_closure_after_unmanaged_input_drift(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            input_path = root / "src" / "journal-input.txt"
            input_path.parent.mkdir(parents=True, exist_ok=True)
            input_path.write_text("accepted before closure\n", encoding="utf-8")
            created = self.call(root, "specify", 0, data={
                **spec_request("Journaled closure decision"),
                "increments": [],
                "tasks": [{"title": "Complete the journaled Task", "criteria": [0]}],
            })
            feature = _selected_feature(created)
            task, criterion = feature["tasks"][0], feature["criteria"][0]
            reported = self.report_success(root, created, task)
            verified = self.record_check(
                root, reported["revision"], task, criterion,
            )
            acceptance_id = "D-" + "f" * 32
            command: dict[str, object] = {
                "feature_id": feature["id"], "acceptance_id": acceptance_id, "record_acceptance": True,
                "basis_digest": self.completion_view(root)["basis_digest"],
            }
            operations = DriftAfterJournalAdmission(input_path)
            with self.assertRaises(ContinuityError) as raised:
                execute(root, "complete", verified["revision"], "ses_ac0_primary_123",
                        command, operations=operations, opencode_observed=True)
            self.assertEqual(raised.exception.code, "PUBLICATION_UNCERTAIN")
            self.assertEqual(operations.journal_replacements, 2)
            self.assertEqual(input_path.read_text(encoding="utf-8"), "changed after journal admission\n")

            pending = self.call(root, "status", None)
            self.assertEqual(pending["status"], "RECOVERY_REQUIRED")
            marker = root / ".evospec" / "continuity.json"
            journal = json.loads(marker.read_text(encoding="utf-8"))
            admitted = journal["pending"]["next_state"]
            self.assertEqual(
                admitted["features"][feature["id"]]["status"], "CLOSED",
            )
            self.assertEqual(journal.get("acceptances", []), [])
            self.assertEqual(admitted["acceptances"][-1]["id"], acceptance_id)
            self.assertEqual(admitted["closures"][-1]["revision"], admitted["acceptances"][-1]["revision"])
            completed_document_replacements = operations.document_replacements

            recovered = self.call(
                root, "resume", verified["revision"], operations=operations,
            )
            closed_feature = _selected_feature(recovered)
            self.assertEqual(closed_feature["status"], "CLOSED")
            self.assertEqual(
                _criterion_check(closed_feature["criteria"][0]).get("status"),
                "VERIFIED",
            )
            closed_acceptance = closed_feature["acceptance"]
            if not _record(closed_acceptance):
                self.fail("expected consumed acceptance evidence")
            self.assertEqual(closed_acceptance["status"], "CONSUMED")
            self.assertEqual(len(closed_feature["acceptance_history"]), 1)
            self.assertEqual(
                closed_feature["acceptance_history"][0]["id"], acceptance_id,
            )
            self.assertEqual(len(closed_feature["closure_history"]), 1)
            self.assertEqual(
                closed_feature["closure_history"][0]["acceptance_id"], acceptance_id,
            )
            self.assertEqual(
                operations.document_replacements, completed_document_replacements,
                "recovery skips managed writes already applied before the final-state failure",
            )
            final_state = json.loads(marker.read_text(encoding="utf-8"))
            self.assertIsNone(final_state["pending"])
            self.assertEqual(final_state["closures"], admitted["closures"])
            self.assertEqual(final_state["acceptances"], admitted["acceptances"])

    def test_acceptance_is_explicit_for_no_mandate_and_stales_after_new_evidence(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            result = self.call(root, "specify", 0, data={
                **spec_request("No mandate acceptance"),
                "increments": [],
                "tasks": [{"title": "Complete the Task", "criteria": [0]}],
            })
            feature = _selected_feature(result)
            task, criterion = feature["tasks"][0], feature["criteria"][0]
            result = self.report_success(root, result, task)
            verified = self.record_check(root, result["revision"], task, criterion)
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "close", verified["revision"], data={
                    "feature_id": feature["id"],
                })
            self.assertEqual(raised.exception.code, "ACCEPTANCE_REQUIRED")

            accepted = self.accept_feature(root, verified)
            first_acceptance = _selected_feature(accepted)["acceptance"]
            if not _record(first_acceptance):
                self.fail("expected an explicit baseline acceptance")
            self.assertIsNone(first_acceptance["mandate_id"])
            self.assertEqual(first_acceptance["status"], "CURRENT")
            updated_evidence = self.record_check(
                root, accepted["revision"],
                _selected_feature(accepted)["tasks"][0],
                _selected_feature(accepted)["criteria"][0],
            )
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "close", updated_evidence["revision"], data={
                    "feature_id": feature["id"],
                    "acceptance_id": first_acceptance["id"],
                })
            self.assertEqual(raised.exception.code, "ACCEPTANCE_STALE")

            current_acceptance = self.accept_feature(root, updated_evidence)
            closed = self.close_accepted(root, current_acceptance)
            state = json.loads(
                (root / ".evospec" / "continuity.json").read_text(encoding="utf-8"),
            )
            self.assertEqual(len(state["acceptances"]), 2)
            self.assertEqual(
                state["closures"][-1]["acceptance_id"],
                state["acceptances"][-1]["id"],
            )
            self.assertEqual(_selected_feature(closed)["status"], "CLOSED")

    def test_accept_requires_an_explicit_feature_id_without_mutating_state(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            result = self.call(root, "specify", 0, data={
                **spec_request("Explicit acceptance target"),
                "increments": [],
                "tasks": [{"title": "Complete the Task", "criteria": [0]}],
            })
            feature = _selected_feature(result)
            task, criterion = feature["tasks"][0], feature["criteria"][0]
            reported = self.report_success(root, result, task)
            verified = self.record_check(
                root, reported["revision"], task, criterion,
            )
            state_path = root / ".evospec" / "continuity.json"
            before = state_path.read_bytes()

            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "accept", verified["revision"], data={
                    "reason": "The current work is accepted.",
                })

            self.assertEqual(raised.exception.code, "FEATURE_REQUIRED")
            self.assertEqual(state_path.read_bytes(), before)
            self.assertEqual(self.call(root, "status", None)["revision"], verified["revision"])

            accepted = self.accept_feature(root, verified)
            acceptance = _selected_feature(accepted).get("acceptance")
            if not _record(acceptance):
                self.fail("expected a recorded explicit acceptance")
            self.assertEqual(acceptance["feature_id"], feature["id"])
            closed = self.close_accepted(root, accepted)
            self.assertEqual(_selected_feature(closed)["status"], "CLOSED")

    def test_close_cas_protects_the_accepted_feature_document(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            result = self.call(root, "specify", 0, data={
                **spec_request("Close input guard"),
                "increments": [],
                "tasks": [{"title": "Complete the guarded Task", "criteria": [0]}],
            })
            feature = _selected_feature(result)
            task, criterion = feature["tasks"][0], feature["criteria"][0]
            reported = self.report_success(root, result, task)
            verified = self.record_check(
                root, reported["revision"], task, criterion,
            )
            accepted = self.accept_feature(root, verified)
            acceptance = _selected_feature(accepted)["acceptance"]
            if not _record(acceptance):
                self.fail("expected a recorded explicit acceptance")
            state_path = root / ".evospec" / "continuity.json"
            state_before = state_path.read_bytes()
            spec = root / "specs" / feature["directory"] / "spec.md"
            human_bytes = spec.read_bytes().replace(b"# Close input guard", b"# Concurrent human title")
            managed_before = {
                path.relative_to(root): path.read_bytes()
                for path in (root / "specs").rglob("*") if path.is_file() and path != spec
            }
            render_index = continuity._index_write_selected

            def edit_after_close_evaluation(
                path: Path, state: ContinuityStateData, feature_id: str, title: str,
            ) -> dict[str, tuple[bytes, str | None]]:
                writes = render_index(path, state, feature_id, title)
                spec.write_bytes(human_bytes)
                return writes

            with patch(
                "evospec.continuity._index_write_selected",
                side_effect=edit_after_close_evaluation,
            ):
                with self.assertRaises(ContinuityError) as raised:
                    self.close_accepted(root, accepted)

            self.assertEqual(raised.exception.code, "DOCUMENT_DIVERGED")
            self.assertEqual(spec.read_bytes(), human_bytes)
            self.assertEqual(state_path.read_bytes(), state_before)
            self.assertEqual(
                managed_before,
                {
                    path.relative_to(root): path.read_bytes()
                    for path in (root / "specs").rglob("*") if path.is_file() and path != spec
                },
            )
            persisted = json.loads(state_before)
            self.assertEqual(persisted["features"][feature["id"]]["status"], "OPEN")
            self.assertEqual(persisted["closures"], [])
            self.assertEqual(len(persisted["acceptances"]), 1)
            self.assertEqual(len(persisted["attempts"]), 1)
            self.assertEqual(len(persisted["checks"]), 1)
            self.assertEqual(self.call(root, "status", None)["revision"], accepted["revision"])

    def test_review_report_requires_an_explicit_decision_but_not_a_reason(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            result = self.call(root, "specify", 0, data={
                **spec_request("Explicit review decision"),
                "criteria": [{
                    "description": "A reviewer assesses the change.",
                    "check_kind": "review",
                    "check_target": "Review the implementation",
                }],
                "increments": [],
                "tasks": [{"title": "Implement and review the change", "criteria": [0]}],
            })
            feature = _selected_feature(result)
            task, criterion = feature["tasks"][0], feature["criteria"][0]
            result = self.report_success(root, result, task)
            reported = self.call(root, "verify", result["revision"], data={
                "feature_id": feature["id"], "criterion_id": criterion["id"],
                "check_kind": "review", "check_target": criterion["check_target"],
                "task_id": task["id"], "report": "The review report is caller supplied.",
            })
            reported_feature = _selected_feature(reported)
            report = _criterion_check(reported_feature["criteria"][0])
            self.assertEqual(report.get("status"), "REPORTED")
            self.assertFalse(report["passed"])
            self.assertEqual(reported_feature["tasks"][0]["status"], "REPORTED")
            compact = execute(root, "status", None, "observer", compact=True)
            compact_feature = cast(dict[str, object], compact["feature"])
            (compact_criterion,) = cast(list[dict[str, object]], compact_feature["criteria"])
            self.assertEqual(compact_criterion["evidence_status"], "REPORTED")
            self.assertEqual(compact_criterion["evidence"], {
                "evidence_ref": report.get("evidence_ref"), "task_id": task["id"],
                "source": "CALLER_REPORTED", "report": "The review report is caller supplied.",
            })
            self.assertNotIn("check", compact_criterion)
            details_data: dict[str, object] = {"feature_id": feature["id"]}
            brief = execute(root, "review", None, "observer", details_data, compact=True)
            full = execute(root, "review", None, "observer", details_data)
            self.assertEqual(brief["review_reconciliation"], full["review_reconciliation"])
            self.assertLess(len(json.dumps(brief)), len(json.dumps(full)))
            self.assertEqual(json.dumps(brief).count("The review report is caller supplied."), 1)
            with self.assertRaises(ContinuityError) as raised:
                self.accept_feature(root, reported)
            self.assertEqual(raised.exception.code, "ACCEPTANCE_BLOCKED")
            with self.assertRaises(ContinuityError) as raised:
                self.observed_review(root, reported["revision"], "wrong-report-verdict", {
                    "feature_id": feature["id"], "criterion_id": criterion["id"],
                    "evidence_ref": "not-the-current-review",
                    "decision": "ACCEPTED", "reason": "Wrong report.",
                })
            self.assertEqual(raised.exception.code, "REVIEW_EVIDENCE_STALE")

            rejected = self.observed_review(root, reported["revision"], "reject-verdict", {
                "feature_id": feature["id"], "criterion_id": criterion["id"],
                "evidence_ref": report.get("evidence_ref"),
                "decision": "REJECTED", "reason": "The report does not resolve the concern.",
            })
            self.assertEqual(_selected_feature(rejected)["tasks"][0]["status"], "REPORTED")
            with self.assertRaises(ContinuityError) as raised:
                self.accept_feature(root, rejected)
            self.assertEqual(raised.exception.code, "ACCEPTANCE_BLOCKED")

            target: dict[str, object] = {
                "feature_id": feature["id"], "criterion_id": criterion["id"],
                "evidence_ref": report.get("evidence_ref"), "decision": "ACCEPTED",
            }
            with self.assertRaises(ContinuityError) as raised:
                self.observed_review(root, rejected["revision"], "reject-verdict", target)
            self.assertEqual(raised.exception.code, "DECISION_AGREEMENT_REPLAY")
            for bad_reason in ("  ", "line one\nline two"):
                with self.assertRaises(ContinuityError) as raised:
                    self.observed_review(root, rejected["revision"], "accept-verdict", {**target, "reason": bad_reason})
                self.assertEqual(raised.exception.code, "INVALID_REQUEST")
            decided = self.observed_review(root, rejected["revision"], "accept-verdict", target)
            decided_feature = _selected_feature(self.call(root, "status", None))
            self.assertEqual(decided_feature["tasks"][0]["status"], "COMPLETED")
            self.assertFalse(_criterion_check(decided_feature["criteria"][0])["passed"])
            review_decision = decided_feature["criteria"][0].get("review_decision")
            if not _record(review_decision):
                self.fail("expected the accepted review decision in the projection")
            self.assertEqual(review_decision.get("decision"), "ACCEPTED")
            self.assertEqual(review_decision.get("reason"), "")
            accepted = self.accept_feature(root, decided)
            acceptance = _selected_feature(accepted)["acceptance"]
            if not _record(acceptance):
                self.fail("expected acceptance after the explicit review decision")
            acceptance_criteria = acceptance.get("criteria")
            if not _record_views(acceptance_criteria) or not acceptance_criteria:
                self.fail("expected accepted review evidence")
            self.assertEqual(
                acceptance_criteria[0].get("evidence_status"), "REPORTED",
            )
            self.assertEqual(
                acceptance_criteria[0].get("review_decision_id"),
                review_decision.get("id"),
            )
            closed = self.close_accepted(root, accepted)
            self.assertEqual(_selected_feature(closed)["status"], "CLOSED")
            status = execute(root, "status", None, "ses_ac0_primary_123", compact=True)
            summary = cast(dict[str, object], status["feature"])
            accepted_review, = cast(list[dict[str, object]], summary["criteria"])
            progress = cast(dict[str, object], summary["progress"])
            self.assertEqual(accepted_review["accepted_at_close"], "REVIEW_ACCEPTED")
            self.assertEqual(progress["criteria_accepted_at_close"], 1)
            self.assertEqual(progress["criteria_checks_passed_at_close"], 0)

    def test_observed_shell_result_survives_checkpoint_reconciliation_and_completes_once(self) -> None:
        from evospec.agent_protocol import execute as protocol

        with self._temp() as temporary:
            root = Path(temporary)
            recovered_session = "recovery-session"
            created = self.call(root, "specify", 0, data={
                "title": "Check deployed behavior", "outcome": "The running app responds.",
                "criteria": [
                    {"description": "The browser probe succeeds", "check_kind": "observed-shell",
                     "check_target": "npm run browser-probe"},
                    {"description": "The dashboard is clear", "check_kind": "review", "check_target": "Dashboard"},
                ],
            })
            feature_id = _selected_feature(created)["id"]
            selected = self.call(root, "implement", created["revision"], data={
                "phase": "start", "feature_id": feature_id,
            })
            feature = _selected_feature(selected)
            selection: dict[str, object] = {
                "feature_id": feature_id, "task_id": feature["tasks"][0]["id"], "mandate_id": _mandate_id(selected),
            }
            began = self.call(root, "implement", selected["revision"], data={**selection, "phase": "begin"})
            recovered = self.call(root, "resume", began["revision"], recovered_session, {
                **selection, "reconcile": "COMPLETE", "evidence_ref": "host:recorded-browser-run",
            })
            current = self.call(root, "use", recovered["revision"], recovered_session, {"feature_id": feature_id})
            target = {**selection, "criterion_id": feature["criteria"][0]["id"]}
            preflight = execute(root, "verify_preflight", current["revision"], recovered_session, target)
            self.assertNotIn("reusable_evidence", preflight, "the implementation report is not an objective receipt")
            attempt, origin, (started, ended) = cast(tuple[int, str, tuple[int, int]], preflight["observation_attempt"])
            basis = {key: preflight[key] for key in ("feature_cycle", "criterion_digest", "task_digest", "outcome_digest")}
            observation = {"attempt": attempt, "started_ms": started, "session_id": origin,
                           "completed_ms": started, "message_id": "observed-message", "call_id": "observed-call"}
            data = {
                **target, "check_kind": "observed-shell", "check_target": "npm run browser-probe",
                "exit_code": 0, "output_sha256": "a" * 64, "verification_basis": basis,
            }
            snapshot = _tree_snapshot(root)
            for observed, proof in (
                (False, observation), (True, None),
                (True, {**observation, "started_ms": started - 1}),
                (True, {**observation, "started_ms": ended, "completed_ms": ended}),
            ):
                with self.subTest(observed=observed, proof=proof), self.assertRaises(ContinuityError):
                    _ = execute(root, "verify", current["revision"], recovered_session,
                                {**data, "shell_observation": proof}, opencode_observed=observed)
            self.assertEqual(_tree_snapshot(root), snapshot)
            observed_data = {**data, "shell_observation": observation}
            request = {"action": "continuity", "session_id": recovered_session, "expected_revision": current["revision"]}
            forged = json.loads(protocol(root, json.dumps({**request, "operation": "verify", "data": observed_data})))
            self.assertEqual(forged["error"]["code"], "OBSERVATION_REQUIRED")
            verified = _continuity_view(execute(root, "verify", current["revision"], recovered_session,
                                               observed_data, opencode_observed=True))
            check: dict[str, object] = dict(_criterion_check(_selected_feature(verified)["criteria"][0]))
            self.assertEqual((check["source"], check["status"]), ("OPENCODE_SHELL_OBSERVED", "VERIFIED"))
            self.assertEqual(check["shell_observation"], observation)
            preview = (root / "specs" / feature["directory"] / "tasks.md").read_text(encoding="utf-8")
            self.assertIn("host-observed shell, exit 0", preview)
            reference = check["evidence_ref"]
            self.assertIsInstance(reference, str)
            assert isinstance(reference, str)
            after_verify = _tree_snapshot(root)
            reused = execute(root, "verify_preflight", verified["revision"], recovered_session, target)
            self.assertEqual(reused["reusable_evidence"], {
                "evidence_ref": reference, "source": "OPENCODE_SHELL_OBSERVED", "recorded_revision": verified["revision"],
            })
            self.assertEqual(_tree_snapshot(root), after_verify)
            self.assertNotIn(reference, preview)
            review = execute(root, "review", verified["revision"], recovered_session, {"feature_id": feature_id})
            self.assertIn(reference, json.dumps(review))
            self.assertNotIn("npm run browser-probe", preview)
            self.assertNotIn("observed-call", preview)
            self.assertNotIn("host:recorded-browser-run", preview)
            self.assertNotIn("a" * 64, preview)
            with self.assertRaises(ContinuityError) as replay:
                _ = execute(root, "verify", verified["revision"], recovered_session,
                            observed_data, opencode_observed=True)
            self.assertEqual(replay.exception.code, "STALE_OBSERVATION")
            changed = self.call(root, "change", verified["revision"], recovered_session, {
                "feature_id": feature_id, "criteria": [{
                    "id": target["criterion_id"], "description": "The browser probe checks the agreed page.",
                }],
            })
            renewed = self.call(root, "implement", changed["revision"], recovered_session, {
                "phase": "start", "feature_id": feature_id,
            })
            selection["mandate_id"] = target["mandate_id"] = _mandate_id(renewed)
            preflight = execute(root, "verify_preflight", renewed["revision"], recovered_session, target)
            self.assertEqual(preflight["observation_attempt"], (attempt, origin, None))
            self.assertNotIn("reusable_evidence", preflight, "the original receipt does not cover the amended criterion")
            self.assertEqual(_selected_feature(renewed)["tasks"][0]["status"], "REPORTED")
            data = {**data, **target, "verification_basis": {key: preflight[key] for key in basis}}
            with self.assertRaises(ContinuityError) as stale:
                _ = execute(root, "verify", renewed["revision"], recovered_session,
                            {**data, "shell_observation": observation}, opencode_observed=True)
            self.assertEqual(stale.exception.code, "OBSERVATION_REQUIRED")
            verified = _continuity_view(execute(root, "verify", renewed["revision"], recovered_session, {
                **data, "shell_observation": {
                    **observation, "call_id": "prepared-new-call", "session_id": recovered_session,
                    "started_ms": ended, "completed_ms": ended, "prepared_revision": renewed["revision"],
                },
            }, opencode_observed=True))
            review = feature["criteria"][1]
            reported_review = self.call(root, "verify", verified["revision"], recovered_session, {
                **selection, "criterion_id": review["id"], "check_kind": "review", "check_target": review["check_target"],
                "report": "The rendered dashboard was inspected; visual clarity needs a human judgment.",
            })
            decision = {
                "feature_id": feature_id, "mandate_id": selection["mandate_id"], "criterion_id": review["id"],
                "evidence_ref": _criterion_check(_selected_feature(reported_review)["criteria"][1]).get("evidence_ref"),
                "decision": "ACCEPTED", "reason": "The dashboard is clear.",
            }
            with self.assertRaises(ContinuityError) as unobserved:
                self.call(root, "review_decision", reported_review["revision"], recovered_session, decision)
            self.assertEqual(unobserved.exception.code, "DECISION_AGREEMENT_REQUIRED")
            command = {"feature_id": feature_id, "mandate_id": selection["mandate_id"],
                       "record_acceptance": True, "acceptance_id": "D-" + "f" * 32,
                       "basis_digest": self.completion_view(root, recovered_session)["basis_digest"]}
            with self.assertRaises(ContinuityError) as review_required:
                _ = execute(root, "complete", reported_review["revision"], recovered_session, command, opencode_observed=True)
            self.assertEqual(review_required.exception.code, "ACCEPTANCE_BLOCKED")
            decided = self.observed_review(root, reported_review["revision"], "host-review-message", decision, recovered_session)
            request["expected_revision"] = decided["revision"]
            command["basis_digest"] = self.completion_view(root, recovered_session)["basis_digest"]
            for operation in ("accept", "close", "complete"):
                rejected = json.loads(protocol(root, json.dumps({**request, "operation": operation, "data": command})))
                self.assertEqual(rejected["error"]["code"], "INVALID_REQUEST")
            reply = json.loads(protocol(
                root, json.dumps({**request, "operation": "complete", "data": command}),
                opencode_observed=True, completion=True,
            ))
            self.assertEqual(reply["continuity"]["feature"]["status"], "CLOSED")
            completed = self.call(root, "status", None, recovered_session)
            self.assertEqual(completed["revision"], decided["revision"] + 1)
            closed = _selected_feature(completed)
            self.assertEqual(closed["status"], "CLOSED")
            self.assertEqual(closed["tasks"][0]["attempts"], 1)
            self.assertEqual(len(closed["acceptance_history"]), 1)
            self.assertEqual(len(closed["closure_history"]), 1)

    def test_universal_session_contract_across_projects_and_processes(self) -> None:
        """Exercise existing Core primitives, independently of any future CLI handle format."""
        with self._temp() as first, self._temp() as second:
            roots = [Path(first).resolve(), Path(second).resolve()]
            sessions = ["cli:fixture-left", "cli:fixture-right"]
            expected: dict[tuple[Path, str], str] = {}
            for root in roots:
                for index, session in enumerate(sessions):
                    view = self.call(root, "specify", index, session, spec_request(f"Feature {index}"))
                    expected[root, session] = _selected_feature(view)["id"]

            def inspect(pair: tuple[Path, str]) -> str:
                root, session = pair
                view = self.call(root, "status", None, session)
                return _selected_feature(view)["id"]

            def snapshot() -> dict[Path, bytes]:
                return {p: p.read_bytes() for root in roots for p in root.rglob("*") if p.is_file()}

            before = snapshot()
            with ThreadPoolExecutor(max_workers=4) as pool:
                self.assertEqual(list(pool.map(inspect, expected)), list(expected.values()))
            self.assertEqual(len(set(expected.values())), 4)
            left, right = sessions
            project, other = roots
            target: dict[str, object] = {"feature_id": expected[project, left]}
            core = WorkflowService.open(project)
            review: Any = core.continuity("review", 2, right, target)
            self.assertEqual(review["review_feature"]["id"], target["feature_id"])
            self.assertEqual(inspect((project, right)), expected[project, right])
            for operation, rev, actor, data, code in (
                ("use", 2, left, {"feature_id": expected[other, left]}, "FEATURE_REQUIRED"),
                ("use", 1, left, {"feature_id": expected[project, right]}, "STALE_REVISION"),
                ("use", 2, "", target, "INVALID_SESSION"),
            ):
                with self.assertRaises(ContinuityError) as failure:
                    core.continuity(operation, rev, actor, dict(data))
                self.assertEqual(failure.exception.code, code)
                self.assertEqual(snapshot(), before)

            # A child process begins and a separate one reports. Only Core carries selection.
            def child(phase: str) -> int:
                payload = {**target, "task_id": review["review_feature"]["tasks"][0]["id"], "phase": phase}
                if phase == "report":
                    payload.update(result="SUCCEEDED", report="Fixture work finished.")
                script = (
                    "import json,sys; from pathlib import Path; sys.path.insert(0,sys.argv[1]); "
                    "from evospec.workflow import WorkflowService; "
                    "print(WorkflowService.open(Path.cwd()).continuity('implement',int(sys.argv[2]),"
                    "sys.argv[3],json.loads(sys.argv[4]))['revision'])"
                )
                return int(subprocess.check_output(
                    [sys.executable, "-I", "-B", "-c", script, str(Path(__file__).resolve().parents[1]),
                     "2" if phase == "begin" else "3", left, json.dumps(payload)],
                    cwd=project, timeout=30, text=True,
                ))

            self.assertEqual(child("begin"), 3)
            checkpoint = snapshot()
            with self.assertRaises(ContinuityError) as denied:
                core.continuity("implement", 3, right, {
                    **target, "task_id": review["review_feature"]["tasks"][0]["id"],
                    "phase": "report", "result": "SUCCEEDED", "report": "Foreign report.",
                })
            self.assertEqual(denied.exception.code, "OUTCOME_UNKNOWN")
            self.assertEqual(snapshot(), checkpoint)
            self.assertEqual(child("report"), 4)
            self.assertEqual([inspect(pair) for pair in expected], list(expected.values()))
            self.assertEqual({p: b for p, b in snapshot().items() if p.is_relative_to(other)},
                             {p: b for p, b in before.items() if p.is_relative_to(other)})

    def test_terminal_review_batch_and_completion(self) -> None:
        from io import StringIO
        from evospec.cli import main

        with self._temp() as temporary:
            root = Path(temporary).resolve()
            current = self.call(root, "specify", 0, data={
                "title": "Terminal review", "outcome": "Review all views.",
                "criteria": [{"description": f"View {i}", "check_kind": "review", "check_target": f"view{i}"}
                             for i in range(24)],
                "tasks": [{"title": f"Review group {i}", "criteria": list(range(i * 3, i * 3 + 3))}
                          for i in range(8)],
            })
            feature = _selected_feature(current)
            for index, task in enumerate(feature["tasks"]):
                current = self.report_success(root, current, task)
                for criterion in feature["criteria"][index * 3:index * 3 + 3]:
                    current = self.call(root, "verify", current["revision"], data={
                        "feature_id": feature["id"], "task_id": task["id"], "criterion_id": criterion["id"],
                        "check_kind": "review", "check_target": criterion["check_target"], "report": "Current inspection.",
                    })
            ledger = root / ".evospec" / "continuity.json"
            current = self.call(root, "specify", current["revision"], data={
                "title": "Unrelated", "outcome": "Keep this open.",
                "criteria": [{"description": "Other", "check_kind": "review", "check_target": "Other"}],
                "tasks": [{"title": "Other task", "criteria": [0]}],
            })
            before = ledger.read_bytes()
            args = ["--project", str(root), "review", "001"]
            both = [*args, "--approve-all", "--close"]
            output = StringIO()
            self.assertEqual(main(args, output), 0)
            self.assertIn("Pending reports: 24", output.getvalue())
            self.assertEqual(main([*args[:-1], "099"], output), 2)
            self.assertEqual(main([*args, "--close"], output), 2)
            self.assertEqual(main(both, output), 2)
            self.assertEqual(ledger.read_bytes(), before)

            class Terminal(StringIO):
                def isatty(self) -> bool:
                    return True

            out = Terminal()
            session = "terminal:" + "a" * 32
            forged = session + ":complete:" + "b" * 32
            with self.assertRaises(ContinuityError):
                execute(root, "review_decision", current["revision"], session,
                        {"feature_id": feature["id"]}, terminal_receipt=forged)
            with self.assertRaises(ContinuityError):
                execute(root, "complete", current["revision"], session,
                        {"feature_id": feature["id"], "terminal_receipt": forged})
            self.assertEqual(ledger.read_bytes(), before)

            def concurrent_edit(*_: object) -> bool:
                nonlocal current
                current = self.call(root, "plan", current["revision"], data={
                    "feature_id": _selected_feature(current)["id"], "plan": "Independent work.",
                })
                return True

            with patch("evospec.terminal_review._confirm", side_effect=concurrent_edit):
                self.assertEqual(main(both, out), 2)
            self.assertEqual(current["revision"], json.loads(before)["revision"] + 1)
            before = ledger.read_bytes()
            self.assertFalse(json.loads(before).get("review_decisions"))
            with patch("evospec.terminal_review.secrets.token_hex", return_value="abc123"):
                with patch("sys.stdin", StringIO("APPROVE abc123\n")):
                    self.assertEqual(main(both, out), 2)
                with patch("sys.stdin", Terminal("APPROVE wrong\n")):
                    self.assertEqual(main(both, out), 1)
                with patch("evospec.terminal_review.project_directory_id", side_effect=[(1, 1), (1, 2)]), \
                        patch("sys.stdin", Terminal("APPROVE abc123\n")):
                    self.assertEqual(main(both, out), 2)
                self.assertEqual(ledger.read_bytes(), before)
                with patch("sys.stdin", Terminal("APPROVE abc123\n\n")):
                    self.assertEqual(main(both, out), 1, out.getvalue()[-500:])
                state = json.loads(ledger.read_bytes())
                self.assertEqual(state["revision"], current["revision"] + 1)
                decisions = state["review_decisions"]
                self.assertEqual(len(decisions), 24)
                self.assertEqual(len({d["verdict_message_id"] for d in decisions}), 1)
                self.assertIn(":review_decision:", decisions[0]["verdict_message_id"])
                self.assertFalse(state.get("closures"))
                with patch("sys.stdin", Terminal("CLOSE abc123\n")):
                    self.assertEqual(main(both, out), 0, out.getvalue()[-500:])
            state = json.loads(ledger.read_bytes())
            self.assertEqual(state["revision"], current["revision"] + 2)
            self.assertEqual(state["features"][feature["id"]]["status"], "CLOSED")
            self.assertEqual(state["features"][_selected_feature(current)["id"]]["status"], "OPEN")
            self.assertIn(":complete:", state["closures"][0]["observed_message_id"])
            self.assertEqual(state["review_decisions"], decisions)
            self.assertEqual(main(args, output), 0)

    def test_grouped_review_rolls_back_if_any_report_is_stale_and_rejects_replay(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            session = "ses_ac0_primary_123"
            current = self.call(root, "specify", 0, data={
                "title": "Grouped review", "outcome": "Review both views.",
                "criteria": [
                    {"description": f"{view} is clear", "check_kind": "review", "check_target": view}
                    for view in ("Summary", "Detail")
                ],
                "tasks": [{"title": "Review views", "criteria": [0, 1]}],
            })
            feature = _selected_feature(current)
            task, = feature["tasks"]
            current = self.report_success(root, current, task)
            ballots: list[dict[str, object]] = []
            for index, criterion in enumerate(feature["criteria"]):
                current = self.call(root, "verify", current["revision"], data={
                    "feature_id": feature["id"], "task_id": task["id"], "criterion_id": criterion["id"],
                    "check_kind": "review", "check_target": criterion["check_target"], "report": "Current inspection.",
                })
                report = _criterion_check(_selected_feature(current)["criteria"][index])
                ballots.append({
                    "criterion_id": criterion["id"], "evidence_ref": report.get("evidence_ref"),
                    "decision": "ACCEPTED" if index == 0 else "REJECTED",
                })
            data: dict[str, object] = {
                "feature_id": feature["id"], "basis_digest": self.completion_view(root)["basis_digest"],
                "verdict_message_id": "chat:grouped-review", "decisions": ballots,
            }
            snapshot = _tree_snapshot(root)
            with self.assertRaises(ContinuityError) as stale:
                _ = execute(root, "review_decision", current["revision"], session, {
                    **data, "decisions": [ballots[0], {**ballots[1], "evidence_ref": "outdated-report"}],
                }, opencode_observed=True)
            self.assertEqual(stale.exception.code, "REVIEW_EVIDENCE_STALE")
            self.assertEqual(_tree_snapshot(root), snapshot)
            committed = _continuity_view(execute(
                root, "review_decision", current["revision"], session, data, opencode_observed=True,
            ))
            self.assertEqual(committed["revision"], current["revision"] + 1)
            checks = _selected_feature(committed)["criteria"]
            self.assertEqual([item.get("review_decision", {}).get("decision") for item in checks], ["ACCEPTED", "REJECTED"])
            self.assertEqual(_selected_feature(committed)["status"], "OPEN")
            with self.assertRaises(ContinuityError) as replay:
                _ = execute(root, "review_decision", committed["revision"], session, data, opencode_observed=True)
            self.assertEqual(replay.exception.code, "DECISION_AGREEMENT_REPLAY")

    def test_grouped_review_publishes_stale_artifact_without_document_drift(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            session = "ses_ac0_primary_123"
            current = self.call(root, "specify", 0, data={
                "title": "Mixed evidence", "outcome": "Publish a manifest and review both views.",
                "criteria": [
                    {"description": "Manifest exists", "check_kind": "artifact-present", "check_target": "manifest.json"},
                    *[{"description": f"{name} is clear", "check_kind": "review", "check_target": name}
                      for name in ("Summary", "Detail")],
                ],
                "tasks": [{"title": "Prepare delivery", "criteria": [0, 1, 2]}],
            })
            feature = _selected_feature(current)
            task, = feature["tasks"]
            manifest, *reviews = feature["criteria"]
            artifact = root / "manifest.json"
            _ = artifact.write_bytes(b'{"published": true}\n')
            current = self.report_success(root, current, task)
            current = self.call(root, "verify", current["revision"], data={
                "task_id": task["id"], "criterion_id": manifest["id"],
                "check_kind": manifest["check_kind"], "check_target": manifest["check_target"],
            })
            ballots: list[dict[str, object]] = []
            for index, criterion in enumerate(reviews, 1):
                current = self.call(root, "verify", current["revision"], data={
                    "task_id": task["id"], "criterion_id": criterion["id"],
                    "check_kind": "review", "check_target": criterion["check_target"], "report": "View inspected.",
                })
                report = _criterion_check(_selected_feature(current)["criteria"][index])
                ballots.append({
                    "criterion_id": criterion["id"], "evidence_ref": report.get("evidence_ref"), "decision": "ACCEPTED",
                })
            record = root / ".evospec" / "continuity.json"
            stored_checks = json.loads(record.read_bytes())["checks"]
            tasks = root / "specs" / feature["directory"] / "tasks.md"
            self.assertIn("1 of 3 criteria verified or review accepted", tasks.read_text(encoding="utf-8"))
            artifact.unlink()
            admission = {
                "feature_id": feature["id"], "basis_digest": self.completion_view(root)["basis_digest"],
                "verdict_message_id": "chat:mixed-evidence", "decisions": ballots,
            }
            committed = _continuity_view(execute(
                root, "review_decision", current["revision"], session, admission, opencode_observed=True,
            ))
            self.assertEqual(committed["revision"], current["revision"] + 1)
            self.assertEqual(json.loads(record.read_bytes())["checks"], stored_checks)
            markdown = tasks.read_text(encoding="utf-8")
            self.assertIn("0 of 1 tasks complete; 1 reported but not complete.", markdown)
            self.assertIn("2 of 3 criteria verified or review accepted.", markdown)
            self.assertIn("Artifact missing or changed; verify again", markdown)
            self.assertIn("prior artifact receipt", markdown)
            self.assertNotIn("- [x] [T001]", markdown)
            status = self.call(root, "status", None)
            projected = _selected_feature(status)
            self.assertEqual(projected["tasks"][0]["status"], "REPORTED")
            self.assertEqual(projected["criteria"][0].get("evidence_status"), "STALE")
            self.assertNotIn("completion_evidence", projected["tasks"][0])
            self.assertEqual(_document_changes(status)["generated"], [])
            self.assertEqual(_document_changes(status)["semantic"], [])
            self.assertEqual(_document_changes(status)["identity_ref_conflicts"], [])

    def test_review_separates_superseded_reports_from_missing_registration(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            current = self.call(root, "specify", 0, data={
                "title": "Review the updated dashboard", "outcome": "Both panels are readable.",
                "criteria": [
                    {"description": panel, "check_kind": "review", "check_target": panel}
                    for panel in ("Summary", "Detail")
                ],
                "tasks": [{"title": "Render the panels", "criteria": [0, 1]}],
            })
            feature = _selected_feature(current)
            task, = feature["tasks"]
            current = self.report_success(root, current, task)
            current = self.call(root, "verify", current["revision"], data={
                "task_id": task["id"], "criterion_id": feature["criteria"][0]["id"],
                "check_kind": "review", "check_target": "Summary", "report": "Original layout inspected.",
            })
            spec = root / "specs" / feature["directory"] / "spec.md"
            spec.write_text(spec.read_text(encoding="utf-8").replace("Summary", "Revised summary"), encoding="utf-8")
            current = self.call(root, "plan", current["revision"], data={"plan": "Inspect the revised summary."})
            before = _tree_snapshot(root)
            result = execute(root, "review", current["revision"], "reader", {"feature_id": feature["id"]})
            self.assertEqual(result["review_reconciliation"], {
                "missing_reports": ["T001/AC02"], "stale_reports": ["T001/AC01"],
                "shared_attempts": {}, "undecided_items": [], "prior_verdict_items": [], "confirmation_items": [],
            })
            self.assertEqual(_tree_snapshot(root), before)

    def test_review_reconciles_task_reports_before_shared_verdict(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            current = self.call(root, "specify", 0, data={
                "title": "Shared review", "outcome": "Both views are clear.",
                "criteria": [{"description": "The view is clear", "check_kind": "review", "check_target": "View"}],
                "tasks": [{"title": title, "criteria": [0]} for title in ("First view", "Second view")],
            })
            feature = _selected_feature(current)
            first, second = feature["tasks"]
            criterion = feature["criteria"][0]["id"]
            scope: dict[str, object] = {"feature_id": feature["id"]}
            for task in (first, second):
                current = self.report_success(root, current, task)
            check = {**scope, "criterion_id": criterion, "check_kind": "review", "check_target": "View"}
            current = self.call(root, "verify", current["revision"], data={
                **check, "task_id": second["id"], "report": "Second view inspected.",
            })
            marker = root / ".evospec" / "continuity.json"
            before = marker.read_bytes()
            session = "ses_ac0_primary_123"
            review = execute(root, "review", current["revision"], session, scope)
            self.assertEqual(review["review_reconciliation"], {
                "missing_reports": ["T001/AC01"], "stale_reports": [],
                "shared_attempts": {"AC01": ["T001", "T002"]},
                "undecided_items": [1], "prior_verdict_items": [], "confirmation_items": [],
            })
            detail = cast(dict[str, object], review["review_feature"])
            rows = cast(list[dict[str, object]], detail["pending_review_decisions"])
            self.assertEqual([row["task_id"] for row in rows], [second["id"]])
            page = execute(root, "review", current["revision"], session, {**scope, "work_view": "tasks"})
            self.assertEqual(marker.read_bytes(), before)
            for tasks in (detail["tasks"], page["work_items"]):
                left, right = cast(list[dict[str, object]], tasks)
                self.assertEqual(left["id"], first["id"])
                self.assertEqual(left.get("missing_review_criterion_ids"), [criterion])
                self.assertNotIn("missing_review_criterion_ids", right)
            current = self.call(root, "verify", current["revision"], data={
                **check, "task_id": first["id"], "report": "First view only partially inspected.",
            })
            partial, later = _selected_feature(current)["pending_review_decisions"]
            self.assertEqual(later["evidence_ref"], rows[0]["evidence_ref"])
            current = self.observed_review(root, current["revision"], "second", {
                **scope, "criterion_id": criterion, "evidence_ref": rows[0]["evidence_ref"],
                "decision": "ACCEPTED", "reason": "Second view is clear.",
            })
            self.assertEqual([t["status"] for t in _selected_feature(current)["tasks"]], ["REPORTED", "COMPLETED"])
            current = self.call(root, "verify", current["revision"], data={
                **check, "task_id": first["id"], "report": "Existing capture shows the first view.",
            })
            pending = _selected_feature(current)["pending_review_decisions"]
            self.assertEqual([row["task_id"] for row in pending], [first["id"]])
            self.assertNotEqual(pending[0]["evidence_ref"], partial["evidence_ref"])
            self.assertIn(partial["evidence_ref"], [row["evidence_ref"] for row in json.loads(marker.read_bytes())["checks"]])
            current = self.observed_review(root, current["revision"], "first", {
                **scope, "criterion_id": criterion, "evidence_ref": pending[0]["evidence_ref"],
                "decision": "ACCEPTED", "reason": "First view is clear.",
            })
            self.assertEqual([t["status"] for t in _selected_feature(current)["tasks"]], ["COMPLETED"] * 2)
            self.assertEqual(len(json.loads(marker.read_bytes())["attempts"]), 2)
            self.assertEqual(_selected_feature(current)["status"], "OPEN")

    def test_automatic_selection_advances_after_close_and_ignores_last_activity(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            first = self.call(root, "specify", 0, data=spec_request("First"))
            first_id = _selected_feature(first)["id"]
            second = self.call(root, "specify", first["revision"], data=spec_request("Second"))
            second_id = _selected_feature(second)["id"]
            pinned = self.call(root, "use", second["revision"], "pinned", {"feature_id": first_id})
            newest = self.call(root, "specify", pinned["revision"], data={
                **spec_request("Third"), "increments": [],
                "criteria": [{"description": "Clear", "check_kind": "review", "check_target": "Inspect"}],
                "tasks": [{"title": "Show text", "criteria": [0]}],
            })
            feature = _selected_feature(newest)
            task, criterion = feature["tasks"][0], feature["criteria"][0]
            current = self.report_success(root, newest, task)
            report = self.call(root, "verify", current["revision"], data={
                "feature_id": feature["id"], "criterion_id": criterion["id"], "check_kind": "review",
                "check_target": "Inspect", "task_id": task["id"], "report": "Text is clear.",
            })
            reviewed = self.observed_review(root, report["revision"], "third-review", {
                "feature_id": feature["id"], "criterion_id": criterion["id"],
                "evidence_ref": _criterion_check(_selected_feature(report)["criteria"][0]).get("evidence_ref"),
                "decision": "ACCEPTED", "reason": "Clear.",
            })
            edited = self.call(root, "plan", reviewed["revision"], "pinned",
                               {"feature_id": first_id, "plan": "Updated after the third Feature."})
            before = _tree_snapshot(root)
            self.assertEqual(_selected_feature(self.call(root, "status", None, "pinned"))["id"], first_id)
            explicit = execute(root, "review", None, "fresh", {"feature_id": first_id})
            self.assertEqual(cast(dict[str, object], explicit["review_feature"])["id"], first_id)
            self.assertEqual(_selected_feature(self.call(root, "status", None, "fresh"))["id"], feature["id"])
            listed = cast(list[dict[str, object]], execute(root, "list", None, "fresh")["features"])
            self.assertEqual([row["id"] for row in listed if row["selected"]], [feature["id"]])
            self.assertEqual(_tree_snapshot(root), before)
            basis = self.completion_view(root, "fresh")
            command = {"feature_id": feature["id"], "basis_digest": basis["basis_digest"],
                       "acceptance_id": "D-" + "a" * 32, "record_acceptance": True}
            with self.assertRaises(ContinuityError) as mismatch:
                _ = execute(root, "complete", edited["revision"], "pinned", command, opencode_observed=True)
            self.assertEqual(mismatch.exception.code, "FEATURE_REQUIRED")
            closed = execute(root, "complete", edited["revision"], "fresh", command, opencode_observed=True)
            self.assertEqual(_selected_feature(_continuity_view(closed))["id"], feature["id"])
            for session in ("fresh", "restarted"):
                self.assertEqual(_selected_feature(self.call(root, "status", None, session))["id"], second_id)
            self.assertEqual(_selected_feature(self.call(root, "status", None, "pinned"))["id"], first_id)

    def test_complete_automatically_selects_latest_open_across_sessions(self) -> None:
        from evospec.continuity_status import completion_continuity_result

        with self._temp() as temporary:
            root = Path(temporary)
            session = "reviewer"
            current = self.call(root, "specify", 0, data={
                "title": "Single review", "outcome": "Clear view.",
                "criteria": [{"description": "Clear view", "check_kind": "review", "check_target": "View"}],
                "tasks": [{"title": "Show view", "criteria": [0]}],
            })
            feature = _selected_feature(current)
            task, criterion = feature["tasks"][0], feature["criteria"][0]
            current = self.report_success(root, current, task)
            report = self.call(root, "verify", current["revision"], data={
                "feature_id": feature["id"], "criterion_id": criterion["id"], "check_kind": "review",
                "check_target": "View", "task_id": task["id"], "report": "View is clear.",
            })
            _ = execute(root, "review", None, session)
            self.assertEqual(completion_continuity_result(execute(root, "status", None, session))["selection_scope"],
                             "automatic")
            reviewed = self.observed_review(root, report["revision"], "accept-view", {
                "feature_id": feature["id"], "criterion_id": criterion["id"],
                "evidence_ref": _criterion_check(_selected_feature(report)["criteria"][0]).get("evidence_ref"),
                "decision": "ACCEPTED", "reason": "Clear view.",
            }, session)
            status = execute(root, "status", None, session)
            self.assertEqual(status["selection_scope"], "automatic")
            self.assertEqual(completion_continuity_result(status)["selection_scope"], "automatic")
            marker = root / ".evospec" / "continuity.json"
            before = marker.read_bytes()
            command = {"feature_id": feature["id"], "basis_digest": self.completion_view(root, session)["basis_digest"],
                       "acceptance_id": "D-" + "a" * 32, "record_acceptance": True}
            self.assertEqual(marker.read_bytes(), before)
            closed = execute(root, "complete", reviewed["revision"], "fresh", command, opencode_observed=True)
            self.assertEqual(_selected_feature(_continuity_view(closed))["status"], "CLOSED")
            self.assertNotIn("fresh", json.loads(marker.read_bytes())["session_features"])
            empty = completion_continuity_result(execute(root, "status", None, "fresh"))
            self.assertEqual(empty["selection_scope"], "none")
            self.assertNotIn("feature", empty)

    def test_complete_binds_each_task_review_and_rejects_unadmitted_task_removal(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            session = "ses_ac0_primary_123"
            current = self.call(root, "specify", 0, data={
                "title": "Shared review", "outcome": "Both views are clear.",
                "criteria": [{"description": "The view is clear", "check_kind": "review", "check_target": "View"}],
                "tasks": [{"title": title, "criteria": [0]} for title in ("First view", "Second view")],
            })
            feature = _selected_feature(current)
            feature_id = feature["id"]
            criterion = feature["criteria"][0]["id"]
            decisions: list[dict[str, object]] = []
            for index, task in enumerate(feature["tasks"]):
                current = self.report_success(root, current, task)
                report = self.call(root, "verify", current["revision"], data={
                    "feature_id": feature_id, "task_id": task["id"], "criterion_id": criterion,
                    "check_kind": "review", "check_target": "View", "report": f"View {index + 1} inspected.",
                })
                decision: dict[str, object] = {
                    "feature_id": feature_id, "criterion_id": criterion,
                    "evidence_ref": _criterion_check(_selected_feature(report)["criteria"][0]).get("evidence_ref"),
                    "decision": "ACCEPTED", "reason": "This view is clear.",
                }
                decisions.append(decision)
                current = self.observed_review(root, report["revision"], f"verdict-{index}", decision)
            # A retired tool-attributed receipt is retained, but is not proof of a human verdict.
            marker = root / ".evospec" / "continuity.json"
            legacy = json.loads(marker.read_bytes())
            legacy["review_decisions"][0]["tool_message_id"] = legacy["review_decisions"][0].pop("verdict_message_id")
            _ = marker.write_text(json.dumps(legacy), encoding="utf-8")
            initial = self.completion_view(root)
            self.assertFalse(initial["reviews_observed"])
            pending = _selected_feature(self.call(root, "status", None))["pending_review_decisions"]
            self.assertEqual([row["evidence_ref"] for row in pending], [decisions[0]["evidence_ref"]])
            command = {"feature_id": feature_id, "basis_digest": initial["basis_digest"],
                       "acceptance_id": "D-" + "f" * 32, "record_acceptance": True}
            with self.assertRaises(ContinuityError) as unobserved:
                _ = execute(root, "complete", current["revision"], session, command, opencode_observed=True)
            self.assertEqual(unobserved.exception.code, "ATTRIBUTABLE_REVIEW_DECISION_REQUIRED")
            with self.assertRaises(ContinuityError) as tool_only:
                _ = execute(root, "review_decision", current["revision"], session,
                            {**decisions[0], "tool_message_id": "new-tool-call"}, opencode_observed=True)
            self.assertEqual(tool_only.exception.code, "DECISION_AGREEMENT_REQUIRED")
            current = self.observed_review(root, current["revision"], "review-first", decisions[0], session)
            approved = self.completion_view(root)
            self.assertTrue(approved["reviews_observed"])
            command["basis_digest"] = approved["basis_digest"]
            tasks = root / "specs" / feature["directory"] / "tasks.md"
            before = tasks.read_bytes()
            first, second = feature["tasks"]
            first_heading = f'### <a name="{first["id"]}">'.encode()
            second_heading = f'### <a name="{second["id"]}">'.encode()
            change = before[:before.index(first_heading)] + before[before.index(second_heading):]
            _ = tasks.write_bytes(change)
            snapshot = _tree_snapshot(root)
            self.assertNotEqual(self.completion_view(root)["basis_digest"], command["basis_digest"])
            for payload in (command, {key: value for key, value in command.items() if key != "basis_digest"}):
                with self.assertRaises(ContinuityError) as stale:
                    _ = execute(root, "complete", current["revision"], session, payload, opencode_observed=True)
                self.assertEqual(stale.exception.code, "STALE_REVISION")
            self.assertEqual(_tree_snapshot(root), snapshot)
            _ = tasks.write_bytes(before)
            closed = _continuity_view(execute(root, "complete", current["revision"], session, command, opencode_observed=True))
            self.assertEqual(len(_selected_feature(closed)["tasks"]), 2)

    def test_shell_attempt_numbers_are_task_local_when_recorded_in_reverse_order(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            session = "ses_ac0_primary_123"
            current = self.call(root, "specify", 0, data={
                "title": "Shared probe", "outcome": "Both lanes verify.",
                "criteria": [{"description": "Probe succeeds", "check_kind": "observed-shell", "check_target": "bun --version"}],
                "tasks": [{"title": title, "criteria": [0]} for title in ("Lane A", "Lane B")],
            })
            feature = _selected_feature(current)
            cases: list[dict[str, object]] = []
            for index, task in enumerate(feature["tasks"], 1):
                started = 1_000 * index
                with patch.object(continuity, "time_ns", side_effect=[started * 1_000_000, (started + 10) * 1_000_000]):
                    current = self.report_success(root, current, task)
                target: dict[str, object] = {
                    "feature_id": feature["id"], "task_id": task["id"], "criterion_id": feature["criteria"][0]["id"],
                }
                checked = execute(root, "verify_preflight", current["revision"], session, target)
                self.assertEqual(checked["observation_attempt"], (1, session, (started, started + 10)))
                cases.append({
                    **target, "check_kind": checked["check_kind"], "check_target": checked["check_target"],
                    "verification_basis": {key: checked[key] for key in ("feature_cycle", "task_digest", "criterion_digest", "outcome_digest")},
                    "exit_code": 0, "output_sha256": "a" * 64,
                    "shell_observation": {"attempt": 1, "session_id": session, "message_id": f"message-{index}",
                                          "call_id": f"probe-{index}", "started_ms": started, "completed_ms": started + 1},
                })
            lane_a, lane_b = cases
            current = _continuity_view(execute(root, "verify", current["revision"], session, lane_b, opencode_observed=True))
            lane_a_target = {key: lane_a[key] for key in ("feature_id", "task_id", "criterion_id")}
            preflight = execute(root, "verify_preflight", current["revision"], session, lane_a_target)
            self.assertNotIn("reusable_evidence", preflight, "a passing peer Task is not evidence for this Task")
            current = _continuity_view(execute(root, "verify", current["revision"], session, lane_a, opencode_observed=True))
            self.assertEqual([task["status"] for task in _selected_feature(current)["tasks"]], ["COMPLETED", "COMPLETED"])
            with self.assertRaises(ContinuityError) as replay:
                _ = execute(root, "verify", current["revision"], session, cases[0], opencode_observed=True)
            self.assertEqual(replay.exception.code, "STALE_OBSERVATION")
            failed = _continuity_view(execute(root, "verify", current["revision"], session, {
                **lane_a, "exit_code": 1, "shell_observation": {
                    "attempt": 1, "session_id": session, "message_id": "message-failed", "call_id": "probe-failed",
                    "started_ms": 3_000, "completed_ms": 3_001, "prepared_revision": current["revision"],
                },
            }, opencode_observed=True))
            self.assertNotIn("reusable_evidence", execute(root, "verify_preflight", failed["revision"], session, lane_a_target))

    def test_review_and_native_complete_cover_all_partial_scopes_without_expansion(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            current = self.call(root, "specify", 0, data={
                "title": "Whole review", "outcome": "Both reports are clear.",
                "criteria": [{"description": label, "check_kind": "review", "check_target": label}
                             for label in ("Dashboard", "Board")],
                "tasks": [{"title": label, "criteria": [index]} for index, label in enumerate(("A", "B"))],
            })
            feature = _selected_feature(current)
            marker = root / ".evospec" / "continuity.json"
            for index, task in enumerate(feature["tasks"]):
                criterion = feature["criteria"][index]
                current = self.call(root, "implement", current["revision"], data={
                    "phase": "start", "feature_id": feature["id"], "mode": "PARTIAL", "task_ids": [task["id"]],
                })
                scope = {"feature_id": feature["id"], "mandate_id": _mandate_id(current)}
                current = self.report_success(root, current, task, mandate_id=scope["mandate_id"])
                current = self.call(root, "verify", current["revision"], data={
                    **scope, "task_id": task["id"], "criterion_id": criterion["id"],
                    "check_kind": "review", "check_target": criterion["check_target"], "report": "Clear.",
                })
                current = self.observed_review(root, current["revision"], f"accept-{index}", {
                    **scope, "criterion_id": criterion["id"], "decision": "ACCEPTED",
                    "evidence_ref": _criterion_check(_selected_feature(current)["criteria"][index]).get("evidence_ref"),
                })
            before = json.loads(marker.read_bytes())
            first = before["review_decisions"][0]
            first["tool_message_id"] = first.pop("verdict_message_id")
            _ = marker.write_text(json.dumps(before), encoding="utf-8")
            review = execute(root, "review", None, "fresh", compact=True)
            pending = cast(dict[str, object], review["review_feature"])
            ready = cast(dict[str, object], pending["close_readiness"])
            self.assertEqual(ready["reconfirm"], {"count": 1, "items": ["T001/AC01"]})
            self.assertEqual(ready["status"], "BLOCKED")
            reconciliation = cast(dict[str, object], review["review_reconciliation"])
            self.assertEqual(reconciliation["prior_verdict_items"], [1])
            self.assertEqual(reconciliation["confirmation_items"], [1])
            target = {"feature_id": feature["id"], "mandate_id": _mandate_id(current)}
            command = {**target, "acceptance_id": "D-" + "b" * 32, "record_acceptance": True,
                       "basis_digest": pending["completion_basis"]}
            with self.assertRaises(ContinuityError) as missing:
                _ = execute(root, "complete", current["revision"], "fresh", command, opencode_observed=True)
            self.assertEqual(missing.exception.code, "ATTRIBUTABLE_REVIEW_DECISION_REQUIRED")
            self.assertEqual(json.loads(marker.read_bytes()), before)
            resolved = self.observed_review(root, current["revision"], "confirm-first", {
                **target, "criterion_id": first["criterion_id"], "evidence_ref": first["evidence_ref"],
                "decision": "ACCEPTED",
            }, session="fresh")
            basis = self.completion_view(root, "fresh")
            self.assertTrue(basis["reviews_observed"])
            command["basis_digest"] = basis["basis_digest"]
            _ = execute(root, "complete", resolved["revision"], "fresh", command, opencode_observed=True)
            after = json.loads(marker.read_bytes())
            self.assertEqual(after["features"][feature["id"]]["status"], "CLOSED")
            self.assertEqual(after["review_decisions"][:-1], before["review_decisions"])
            for key in ("attempts", "checks", "mandates", "mandate_history"):
                self.assertEqual(after[key], before[key])

    def test_accepted_review_finishes_partial_and_carries_without_a_passing_check(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            created = self.call(root, "specify", 0, data={
                **spec_request("Scoped subjective review"),
                "criteria": [{
                    "description": "The output is readable.", "check_kind": "review",
                    "check_target": "Inspect the output",
                }],
                "increments": [{"title": "Readability", "outcome": "Present a readable output."}],
                "tasks": [{"title": "Prepare the output", "increment_index": 0, "criteria": [0]}],
            })
            feature = _selected_feature(created)
            task, criterion = feature["tasks"][0], feature["criteria"][0]
            scoped = self.call(root, "implement", created["revision"], data={
                "phase": "start", "feature_id": feature["id"], "increment_ids": [task["increment_id"]],
            })
            partial = _mandate_id(scoped)
            attempted = self.report_success(root, scoped, task, mandate_id=partial)
            reported = self.call(root, "verify", attempted["revision"], data={
                "feature_id": feature["id"], "task_id": task["id"], "mandate_id": partial,
                "criterion_id": criterion["id"], "check_kind": "review", "check_target": criterion["check_target"],
                "report": "Readability was inspected; no executable check ran.",
            })
            evidence = _criterion_check(_selected_feature(reported)["criteria"][0])
            reference = evidence.get("evidence_ref")
            self.assertIsInstance(reference, str)
            self.assertEqual(_mandate(reported)["status"], "REPORTED")
            self.assertEqual(cast(dict[str, object], self.completion_view(root)["close_readiness"])["status"], "BLOCKED")
            tasks_path = root / "specs" / feature["directory"] / "tasks.md"
            preview = tasks_path.read_text(encoding="utf-8")
            self.assertIn("[AC01] · [T001] — Review pending", preview)
            self.assertNotIn("at revision", preview)
            assert isinstance(reference, str)
            self.assertNotIn(reference, preview)
            self.assertNotIn("Readability was inspected; no executable check ran.", preview)
            self.assertNotIn("Review accepted", preview)
            decided = self.observed_review(root, reported["revision"], "partial-verdict", {
                "feature_id": feature["id"], "mandate_id": partial,
                "criterion_id": criterion["id"], "evidence_ref": reference,
                "decision": "ACCEPTED", "reason": "The user approved this specific report.",
            })
            self.assertEqual(_mandate(decided)["status"], "FINISHED")
            preview = tasks_path.read_text(encoding="utf-8")
            self.assertIn("[AC01] · [T001] — Review accepted", preview)
            self.assertNotIn("at revision", preview)
            self.assertEqual(_criterion_check(_selected_feature(decided)["criteria"][0]).get("evidence_ref"), reference)
            self.assertIn("Feature remains open; task reports and checks do not close it.", preview)
            marker = root / ".evospec" / "continuity.json"
            legacy = json.loads(marker.read_bytes())
            ready = cast(dict[str, object], self.completion_view(root)["close_readiness"])
            self.assertEqual(ready["status"], "ACCEPTANCE_REQUIRED")
            self.assertNotIn("reconfirm", ready)
            legacy["review_decisions"][-1]["tool_message_id"] = legacy["review_decisions"][-1].pop("verdict_message_id")
            _ = marker.write_text(json.dumps(legacy), encoding="utf-8")
            before_scope = marker.read_bytes()
            ready = cast(dict[str, object], self.completion_view(root)["close_readiness"])
            self.assertEqual(ready["status"], "BLOCKED")
            self.assertEqual(ready["reconfirm"], {"count": 1, "items": ["T001/AC01"]})
            self.assertEqual(marker.read_bytes(), before_scope)
            continued = self.call(root, "implement", decided["revision"], data={
                "phase": "start", "feature_id": feature["id"], "mode": "ALL",
            })
            mandate = _mandate(continued)
            self.assertEqual((mandate["mode"], mandate["status"]), ("ALL", "FINISHED"))
            coverage = cast(dict[str, int], mandate["coverage"])
            self.assertEqual((coverage["criteria_passing"], coverage["criteria_review_accepted"]), (0, 1))
            current = _selected_feature(continued)
            self.assertEqual(current["tasks"][0]["attempts"], 1)
            after_scope = cast(dict[str, object], self.completion_view(root)["close_readiness"])
            self.assertEqual(after_scope["status"], "BLOCKED")
            self.assertEqual(after_scope["reconfirm"], ready["reconfirm"])
            self.assertEqual([row["evidence_ref"] for row in current["pending_review_decisions"]], [reference])
            carried = _criterion_check(current["criteria"][0])
            self.assertEqual(carried.get("evidence_ref"), reference)
            self.assertFalse(carried["passed"])
            self.assertEqual(carried.get("status"), "REPORTED")
            reauthorization = {
                "feature_id": feature["id"], "criterion_id": criterion["id"], "evidence_ref": reference,
                "decision": "ACCEPTED", "reason": "The human agrees with the carried report.",
            }
            with self.assertRaises(ContinuityError) as stale:
                self.observed_review(root, continued["revision"], "human-carried-review",
                                     {**reauthorization, "mandate_id": partial})
            self.assertEqual(stale.exception.code, "MANDATE_MISMATCH")
            continued = self.observed_review(root, continued["revision"], "human-carried-review",
                                             {**reauthorization, "mandate_id": _mandate_id(continued)})
            latest = json.loads((root / ".evospec" / "continuity.json").read_bytes())["review_decisions"][-1]
            self.assertEqual((latest["mandate_id"], latest["feature_cycle"], latest["evidence_ref"]),
                             (partial, evidence.get("feature_cycle"), reference))
            self.assertTrue(self.completion_view(root)["reviews_observed"])
            self.assertNotIn("reconfirm", cast(dict[str, object], self.completion_view(root)["close_readiness"]))
            accepted = self.accept_feature(root, continued, mandate_id=_mandate_id(continued))
            self.assertEqual(
                _selected_feature(self.close_accepted(root, accepted, mandate_id=_mandate_id(continued)))["status"],
                "CLOSED",
            )

    def test_acceptance_rechecks_unknown_effects_pause_and_incomplete_tasks(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            created = self.call(root, "specify", 0, data={
                **spec_request("Acceptance safety gates"),
                "increments": [],
                "tasks": [{"title": "Resolve the interrupted Task", "criteria": [0]}],
            })
            feature = _selected_feature(created)
            task = feature["tasks"][0]
            unknown = self.call(root, "implement", created["revision"], data={
                "feature_id": feature["id"], "task_id": task["id"],
                "phase": "begin",
            })
            with self.assertRaises(ContinuityError) as raised:
                self.accept_feature(root, unknown)
            self.assertEqual(raised.exception.code, "ACCEPTANCE_BLOCKED")
            self.assertEqual(self.call(root, "status", None)["revision"], unknown["revision"])

            reconciled = self.call(root, "resume", unknown["revision"], data={
                "feature_id": feature["id"], "task_id": task["id"],
                "reconcile": "INCOMPLETE",
                "evidence_ref": "Observed that the interrupted Task did not finish.",
            })
            reported = self.report_success(
                root, reconciled, _selected_feature(reconciled)["tasks"][0],
            )
            verified = self.record_check(
                root, reported["revision"],
                _selected_feature(reported)["tasks"][0],
                _selected_feature(reported)["criteria"][0],
            )
            paused = self.seed_legacy_pause(root, verified["revision"], data={
                "feature_id": feature["id"], "reason": "Wait for an explicit review.",
            })
            with self.assertRaises(ContinuityError) as raised:
                self.accept_feature(root, paused)
            self.assertEqual(raised.exception.code, "ACCEPTANCE_BLOCKED")
            resumed = self.call(root, "resume", paused["revision"], data={
                "feature_id": feature["id"],
            })
            accepted = self.accept_feature(root, resumed)
            closed = self.close_accepted(root, accepted)
            self.assertEqual(_selected_feature(closed)["status"], "CLOSED")
            self.assertEqual(_selected_feature(closed)["tasks"][0]["attempts"], 2)

    def test_evidence_from_prior_feature_cycle_is_stale(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            result = self.call(root, "specify", 0, data={
                **spec_request("Cycle-bound evidence"),
                "increments": [],
                "tasks": [{"title": "Implement behavior", "criteria": [0]}],
            })
            feature = _selected_feature(result)
            task, criterion = feature["tasks"][0], feature["criteria"][0]
            result = self.report_success(root, result, task)
            result = self.record_check(root, result["revision"], task, criterion)
            accepted = self.accept_feature(root, result)
            result = self.close_accepted(root, accepted)
            state_path = root / ".evospec" / "continuity.json"
            state_before = state_path.read_bytes()
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "reopen", result["revision"], data={
                    "reason": "The target must not be inferred from selection.",
                })
            self.assertEqual(raised.exception.code, "INVALID_OPERATION")
            self.assertEqual(state_path.read_bytes(), state_before)
            unchanged = _selected_feature(self.call(root, "status", None))
            self.assertEqual(unchanged["status"], "CLOSED")
            self.assertEqual(unchanged["cycle"], 1)
            self.assertEqual(unchanged["reopen_history"], [])
            self.assertEqual(self.call(root, "status", None)["revision"], result["revision"])
            legacy = json.loads(state_before)
            legacy["revision"] += 1
            legacy["features"][feature["id"]].update(status="OPEN", cycle=2)
            legacy["reopens"].append({
                "feature_id": feature["id"], "cycle": 2, "previous_closure_id": legacy["closures"][-1]["id"],
                "session_id": "legacy-reopener", "reason": "Historical explicit reopen", "revision": legacy["revision"],
            })
            _ = state_path.write_text(json.dumps(legacy), encoding="utf-8")
            changed = self.call(root, "change", result["revision"] + 1, data={
                "feature_id": feature["id"],
                "task_title": "Implement the same criterion again",
                "task_description": "The next Feature cycle keeps the same definition.",
                "criteria_ids": [criterion["id"]],
            })
            current = _selected_feature(changed)
            self.assertEqual(current["cycle"], 2)
            check = _criterion_check(current["criteria"][0])
            self.assertEqual(check.get("status"), "STALE")
            self.assertFalse(check["passed"])
            self.assertEqual(check.get("stale_reason"), "feature_cycle_changed")

    def test_targeted_preflight_is_read_only_and_checks_revision(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            result = self.call(root, "specify", 0, data=spec_request())
            before = {
                path.relative_to(root): path.read_bytes()
                for path in root.rglob("*") if path.is_file()
            }

            feature = _selected_feature(result)
            target: dict[str, object] = {
                "criterion_id": feature["criteria"][0]["id"], "task_id": feature["tasks"][0]["id"],
            }
            probe = execute(root, "verify_preflight", result["revision"], "ses_ac0_primary_123", target)

            after = {
                path.relative_to(root): path.read_bytes()
                for path in root.rglob("*") if path.is_file()
            }
            self.assertEqual(probe["revision"], result["revision"])
            self.assertEqual(probe["task_id"], target["task_id"])
            self.assertEqual(probe["criterion_id"], target["criterion_id"])
            self.assertEqual(before, after)

            changed = self.call(root, "plan", result["revision"], data={"plan": "Updated plan"})
            with self.assertRaises(ContinuityError) as raised:
                execute(root, "verify_preflight", result["revision"], "ses_ac0_primary_123", target)
            self.assertEqual(raised.exception.code, "STALE_REVISION")
            self.assertEqual(changed["revision"], result["revision"] + 1)

    def test_historical_receipt_shape_remains_readable_but_never_counts_as_fresh(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            result = self.call(root, "specify", 0, data={
                **spec_request("Legacy receipt"),
                "increments": [],
                "tasks": [{"title": "Implement behavior", "criteria": [0]}],
            })
            feature = _selected_feature(result)
            task, criterion = feature["tasks"][0], feature["criteria"][0]
            result = self.report_success(root, result, task)
            result = self.record_check(root, result["revision"], task, criterion)
            state_path = root / ".evospec" / "continuity.json"
            state = json.loads(state_path.read_text(encoding="utf-8"))
            state["checks"][0] = {
                key: value for key, value in state["checks"][0].items()
                if key in (
                    "criterion_id", "criterion_digest", "check_kind", "check_target",
                    "reported_by_session_id", "task_id", "task_digest", "recorded_revision",
                    "exit_code", "output_sha256",
                )
            }
            state_path.write_text(
                json.dumps(state, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
                encoding="utf-8",
            )

            current = self.call(root, "status", None)
            feature = _selected_feature(current)
            check = _criterion_check(feature["criteria"][0])
            self.assertFalse(check["fresh"])
            self.assertFalse(check["passed"])
            self.assertTrue(check.get("historical_passed"))
            self.assertEqual(check.get("stale_reason"), "legacy_receipt")
            self.assertEqual(feature["tasks"][0]["status"], "REPORTED")

    def test_malformed_current_markdown_does_not_erase_past_checks(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            result = self.call(root, "specify", 0, data={
                **spec_request("Malformed Markdown"),
                "increments": [],
                "tasks": [{"title": "Implement behavior", "criteria": [0]}],
            })
            feature = _selected_feature(result)
            task, criterion = feature["tasks"][0], feature["criteria"][0]
            result = self.report_success(root, result, task)
            result = self.record_check(root, result["revision"], task, criterion)

            spec = root / "specs" / feature["directory"] / "spec.md"
            spec.write_bytes(b"Malformed current definition")
            before = _tree_snapshot(root)
            current = self.call(root, "status", None)
            self.assertEqual(current["status"], "DOCUMENT_CONFLICT")
            self.assertEqual(current["revision"], result["revision"])
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "plan", result["revision"], data={"plan": "Continue"})
            self.assertEqual(raised.exception.code, "DOCUMENT_DIVERGED")
            self.assertEqual(_tree_snapshot(root), before)

    def test_verify_rejects_a_same_revision_edit_to_the_targeted_basis(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            result = self.call(root, "specify", 0, data={
                **spec_request("Changing inputs"),
                "increments": [],
                "tasks": [{"title": "Implement behavior", "criteria": [0]}],
            })
            feature = _selected_feature(result)
            task, criterion = feature["tasks"][0], feature["criteria"][0]
            result = self.report_success(root, result, task)
            prior = execute(root, "verify_preflight", result["revision"], "ses_ac0_primary_123", {
                "criterion_id": criterion["id"], "task_id": task["id"],
            })
            spec = root / "specs" / feature["directory"] / "spec.md"
            spec.write_bytes(spec.read_bytes().replace(
                criterion["description"].encode(), b"Check the revised criterion.",
            ))
            state_path = root / ".evospec" / "continuity.json"
            state_before = state_path.read_bytes()

            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "verify", result["revision"], data={
                    "criterion_id": criterion["id"],
                    "check_kind": criterion["check_kind"],
                    "check_target": criterion["check_target"],
                    "exit_code": 0,
                    "output_sha256": sha256(b"passing check").hexdigest(),
                    "task_id": task["id"],
                    "verification_basis": {
                        key: prior[key] for key in ("feature_cycle", "task_digest", "criterion_digest", "outcome_digest")
                    },
                })

            self.assertEqual(raised.exception.code, "STALE_CRITERION")
            self.assertEqual(state_path.read_bytes(), state_before)

    def test_new_feature_outcome_requires_relevant_verification(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            result = self.call(root, "specify", 0, data={
                **spec_request("Implementation freshness"),
                "increments": [],
                "tasks": [{"title": "Implement behavior", "criteria": [0]}],
            })
            feature = _selected_feature(result)
            task, criterion = feature["tasks"][0], feature["criteria"][0]
            result = self.report_success(root, result, task)
            result = self.record_check(root, result["revision"], task, criterion)
            spec = root / "specs" / feature["directory"] / "spec.md"
            spec.write_bytes(spec.read_bytes().replace(
                feature["outcome"].encode(), b"A different functional outcome.",
            ))

            current = self.call(root, "status", None)
            feature = _selected_feature(current)
            check = _criterion_check(feature["criteria"][0])
            self.assertFalse(check["fresh"])
            self.assertFalse(check["passed"])
            self.assertEqual(feature["tasks"][0]["status"], "REPORTED")
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "close", current["revision"])
            self.assertEqual(raised.exception.code, "CLOSE_BLOCKED")
            after_close = _selected_feature(self.call(root, "status", None))
            self.assertEqual(after_close["status"], "OPEN")
            self.assertEqual(after_close["closure_history"], [])
            blockers = after_close["close_readiness"]["blockers"]
            if not _text_list(blockers):
                self.fail("expected close-readiness blocker messages")
            self.assertIn(
                f"criteria lack current passing checks or explicit review decisions: {criterion['id']}",
                blockers,
            )
            self.assertIn(f"Tasks are not complete: {task['id']}", blockers)
            with self.assertRaises(ContinuityError) as raised:
                self.accept_feature(root, current)
            self.assertEqual(raised.exception.code, "ACCEPTANCE_BLOCKED")

    def test_legacy_unmandated_records_cannot_authorize_new_outcome(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            result = self.call(root, "specify", 0, data={
                **spec_request("Legacy outcome evidence"),
                "increments": [], "tasks": [{"title": "Implement outcome", "criteria": [0]}],
            })
            feature = _selected_feature(result)
            task, criterion = feature["tasks"][0], feature["criteria"][0]
            result = self.report_success(root, result, task)
            result = self.record_check(root, result["revision"], task, criterion)
            accepted = self.accept_feature(root, result)
            ledger = root / ".evospec" / "continuity.json"
            legacy = json.loads(ledger.read_bytes())
            legacy["acceptances"][0].pop("outcome_digest")
            ledger.write_text(json.dumps(legacy), encoding="utf-8")
            current = self.call(root, "status", None)
            stale = cast(dict[str, object], _selected_feature(current)["acceptance"])
            self.assertEqual(stale["status"], "STALE")
            with self.assertRaises(ContinuityError) as raised:
                self.close_accepted(root, accepted)
            self.assertEqual(raised.exception.code, "ACCEPTANCE_STALE")

            legacy["checks"][0].pop("outcome_digest")
            ledger.write_text(json.dumps(legacy), encoding="utf-8")
            spec = root / "specs" / feature["directory"] / "spec.md"
            spec.write_bytes(spec.read_bytes().replace(feature["outcome"].encode(), b"A revised outcome."))
            current = self.call(root, "status", None)
            projected = _selected_feature(current)
            check = _criterion_check(projected["criteria"][0])
            self.assertFalse(check["passed"])
            self.assertFalse(check["fresh"])
            self.assertEqual(projected["acceptance_history"], legacy["acceptances"])
            with self.assertRaises(ContinuityError) as raised:
                self.accept_feature(root, current)
            self.assertEqual(raised.exception.code, "ACCEPTANCE_BLOCKED")
            self.assertEqual(json.loads(ledger.read_bytes()), legacy)

    def test_historical_closure_without_acceptance_admits_changed_outcome(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            current = self.call(root, "specify", 0, data={
                **spec_request("Historical closure"), "increments": [],
                "tasks": [{"title": "Deliver the report", "criteria": [0]}],
            })
            feature = _selected_feature(current)
            task, criterion = feature["tasks"][0], feature["criteria"][0]
            current = self.report_success(root, current, task)
            current = self.record_check(root, current["revision"], task, criterion)
            closed = self.close_accepted(root, self.accept_feature(root, current))
            ledger = root / ".evospec" / "continuity.json"
            historical = json.loads(ledger.read_bytes())
            historical.pop("acceptances")
            for field in ("acceptance_id", "basis_revision", "mandate_id"):
                historical["closures"][0].pop(field)
            _ = ledger.write_text(json.dumps(historical), encoding="utf-8")
            unchanged = _selected_feature(self.call(root, "status", None))
            self.assertEqual((unchanged["status"], unchanged["cycle"]), ("CLOSED", 1))

            spec = root / "specs" / feature["directory"] / "spec.md"
            revised = b"Deliver a substantially different outcome."
            edited = spec.read_bytes().replace(feature["outcome"].encode(), revised)
            _ = spec.write_bytes(edited)
            before = _tree_snapshot(root)
            preview = execute(root, "status", None, "ses_ac0_primary_123")
            pending = _selected_feature(_continuity_view(preview))
            self.assertEqual((pending["status"], pending["cycle"]), ("OPEN", 1))
            self.assertIs(pending.get("unaccepted_scope"), True)
            self.assertIsNone(preview["next_task"])
            self.assertEqual(_tree_snapshot(root), before)

            admitted = self.call(root, "change", closed["revision"], data={"feature_id": feature["id"]})
            view = _selected_feature(self.call(root, "status", None))
            self.assertEqual((view["status"], view["cycle"], view["outcome"]), ("OPEN", 2, revised.decode()))
            self.assertIs(view.get("unaccepted_scope"), True)
            self.assertIsNone(view["acceptance"])
            self.assertIsNone(admitted["execution"])
            self.assertEqual(spec.read_bytes(), edited)
            saved = json.loads(ledger.read_bytes())
            self.assertFalse(saved.get("acceptances"))
            for key in ("attempts", "checks", "closures"):
                self.assertEqual(saved[key], historical[key])

    def test_accepted_outcome_reflow_keeps_evidence_current_before_close(self) -> None:
        for mandated, failed in ((False, False), (True, False), (True, True)):
            with self.subTest(mandated=mandated, failed=failed), self._temp() as temporary:
                root = Path(temporary)
                current = self.call(root, "specify", 0, data={
                    **spec_request("Accepted reflow"),
                    "outcome": "Deliver a report\nwith the totals.",
                    "increments": [{"title": "Totals", "outcome": "Calculate totals\nfor active records."}],
                    "tasks": [{"title": "Calculate totals", "increment_index": 0, "criteria": [0]}],
                })
                feature = _selected_feature(current)
                task, criterion = feature["tasks"][0], feature["criteria"][0]
                mandate_id = None
                if mandated:
                    current = self.call(root, "implement", current["revision"], data={
                        "feature_id": feature["id"], "phase": "start", "mode": "ALL",
                    })
                    mandate_id = _mandate_id(current)
                current = self.report_success(root, current, task, mandate_id=mandate_id)
                current = self.record_check(root, current["revision"], task, criterion, mandate_id=mandate_id)
                accepted = self.accept_feature(root, current, mandate_id=mandate_id)
                if failed:
                    _ = self.record_check(root, accepted["revision"], task, criterion, mandate_id=mandate_id, exit_code=1)
                ledger = root / ".evospec" / "continuity.json"
                history = json.loads(ledger.read_bytes())
                spec = root / "specs" / feature["directory"] / "spec.md"
                edited = spec.read_bytes().replace(b"report\nwith", b"report with").replace(
                    b"totals\nfor", b"totals for",
                ).replace(b"<!-- evospec-notes:end -->", b"Human notes.\n<!-- evospec-notes:end -->")
                _ = spec.write_bytes(edited)
                current = self.call(root, "status", None)
                view = _selected_feature(current)
                check = _criterion_check(view["criteria"][0])
                self.assertIs(check["fresh"], True)
                if failed:
                    self.assertEqual(check.get("status"), "FAILED")
                    before = _tree_snapshot(root)
                    with self.assertRaises(ContinuityError) as refused:
                        self.close_accepted(root, current, mandate_id=mandate_id)
                    self.assertEqual(refused.exception.code, "CLOSE_BLOCKED")
                    self.assertEqual(_tree_snapshot(root), before)
                    continue
                self.assertEqual(view["close_readiness"]["status"], "READY")
                closed = self.close_accepted(root, current, mandate_id=mandate_id)
                self.assertEqual(_selected_feature(closed)["status"], "CLOSED")
                self.assertEqual(spec.read_bytes(), edited)
                saved = json.loads(ledger.read_bytes())
                self.assertEqual(saved["closures"][0]["acceptance_id"], history["acceptances"][0]["id"])
                for key in ("attempts", "checks", "acceptances"):
                    self.assertEqual(saved[key], history[key])
                self.assertEqual(accepted["revision"], current["revision"])

    def test_acceptance_distinguishes_thematic_break_from_inline_text(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            current = self.call(root, "specify", 0, data={
                **spec_request("Separator"),
                "outcome": "Set the separator to\n___\nin the result.",
                "increments": [], "tasks": [{"title": "Set the separator", "criteria": [0]}],
            })
            feature = _selected_feature(current)
            task, criterion = feature["tasks"][0], feature["criteria"][0]
            current = self.report_success(root, current, task)
            current = self.record_check(root, current["revision"], task, criterion)
            closed = self.close_accepted(root, self.accept_feature(root, current))
            spec = root / "specs" / feature["directory"] / "spec.md"
            edited = spec.read_bytes().replace(b"to\n___\nin", b"to ___ in")
            _ = spec.write_bytes(edited)
            pending = _selected_feature(self.call(root, "status", None))
            self.assertIs(pending.get("unaccepted_scope"), True)
            self.assertEqual(pending["outcome"], "Set the separator to ___ in the result.")
            admitted = self.call(root, "change", closed["revision"], data={"feature_id": feature["id"]})
            current_view = _selected_feature(admitted)
            self.assertEqual((current_view["status"], current_view["cycle"]), ("OPEN", 2))
            self.assertEqual(current_view["closure_history"], _selected_feature(closed)["closure_history"])
            self.assertEqual(current_view["acceptance_history"], _selected_feature(closed)["acceptance_history"])

    def test_newly_accepted_soft_wrapped_outcomes_admit_notes_and_reflow(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            current = self.call(root, "specify", 0, data={
                **spec_request("Soft-wrapped acceptance"),
                "outcome": "Deliver a report\nwith the totals.",
                "increments": [{"title": "Totals", "outcome": "Calculate totals\nfor active records."}],
                "tasks": [{"title": "Calculate totals", "increment_index": 0, "criteria": [0]}],
            })
            feature = _selected_feature(current)
            task, criterion = feature["tasks"][0], feature["criteria"][0]
            current = self.report_success(root, current, task)
            current = self.record_check(root, current["revision"], task, criterion)
            closed = self.close_accepted(root, self.accept_feature(root, current))
            ledger = root / ".evospec" / "continuity.json"
            history = json.loads(ledger.read_bytes())
            spec = root / "specs" / feature["directory"] / "spec.md"
            content = spec.read_bytes().replace(
                b"<!-- evospec-notes:end -->", b"Human notes only.\n<!-- evospec-notes:end -->",
            )
            for edited in (content, content.replace(
                b"report\nwith", b"report with",
            ).replace(b"totals\nfor", b"totals for")):
                self.assertNotEqual(spec.read_bytes(), edited)
                _ = spec.write_bytes(edited)
                preview = _selected_feature(self.call(root, "status", None))
                self.assertEqual((preview["status"], preview["cycle"]), ("CLOSED", 1))
                closed = self.call(root, "change", closed["revision"], data={"feature_id": feature["id"]})
                self.assertEqual((_selected_feature(closed)["status"], _selected_feature(closed)["cycle"]), ("CLOSED", 1))
                self.assertEqual(spec.read_bytes(), edited)
                self.assertEqual(json.loads(ledger.read_bytes())["reopens"], [])

            reflowed = spec.read_bytes()
            _ = spec.write_bytes(reflowed.replace(b"report with", b"report\n\nwith"))
            separated = _selected_feature(self.call(root, "status", None))
            self.assertIs(separated.get("pending_evolution"), True)

            changed = reflowed.replace(b"for active records.", b"for archived records.")
            _ = spec.write_bytes(changed)
            preview = _selected_feature(self.call(root, "status", None))
            self.assertEqual((preview["status"], preview["cycle"]), ("OPEN", 1))
            admitted = self.call(root, "change", closed["revision"], data={"feature_id": feature["id"]})
            self.assertEqual((_selected_feature(admitted)["status"], _selected_feature(admitted)["cycle"]), ("OPEN", 2))
            self.assertEqual(spec.read_bytes(), changed)
            saved = json.loads(ledger.read_bytes())
            for key in ("attempts", "checks", "acceptances", "closures"):
                self.assertEqual(saved[key], history[key])

    def test_closed_history_keeps_admitted_multiline_increment_bytes(self) -> None:
        for tail in ("Then show the total.", "    print(total)"):
            for edit in ("outcome", "outcome_and_title", "flattened", "flattened_and_title"):
                with self.subTest(tail=tail, edit=edit), self._temp() as temporary:
                    root = Path(temporary)
                    historical = f"Generate the report.\n{tail.strip()}"
                    current = self.call(root, "specify", 0, data={
                        **spec_request("Historical report"),
                        "increments": [{"title": "First", "outcome": historical}],
                        "tasks": [{"title": "Implement reporting", "increment_index": 0, "criteria": [0]}],
                    })
                    feature = _selected_feature(current)
                    task, criterion = feature["tasks"][0], feature["criteria"][0]
                    current = self.report_success(root, current, task)
                    current = self.record_check(root, current["revision"], task, criterion)
                    closed = self.close_accepted(root, self.accept_feature(root, current))

                    relative = f"specs/{feature['directory']}/spec.md"
                    spec = root / relative
                    ledger = root / ".evospec" / "continuity.json"
                    saved = json.loads(ledger.read_bytes())
                    original = f"Generate the report.\n\n{tail}"
                    # The former codec recorded the flattened basis but retained these Markdown bytes.
                    before = spec.read_bytes().replace(historical.encode(), original.encode())
                    self.assertIn(original.encode(), before)
                    saved["acceptances"][0]["outcome_digest"] = continuity._digest(feature["outcome"])
                    if edit == "flattened":
                        saved["acceptances"] = []
                        for field in ("acceptance_id", "basis_revision", "mandate_id"):
                            saved["closures"][0].pop(field)
                    saved["documents"][relative] = sha256(before).hexdigest()
                    _ = ledger.write_text(json.dumps(saved), encoding="utf-8")
                    _ = spec.write_bytes(before)

                    status = _selected_feature(self.call(root, "status", None))
                    self.assertEqual((status["status"], status["cycle"]), ("CLOSED", 1))
                    self.assertEqual(status["increments"][0]["outcome"], original)
                    planned = self.call(root, "plan", closed["revision"], data={"plan": "Revise only the plan."})
                    for result in (planned, self.call(root, "status", None)):
                        unchanged = _selected_feature(result)
                        self.assertEqual((unchanged["status"], unchanged["cycle"]), ("CLOSED", 1))
                        self.assertEqual(unchanged["acceptance_history"], saved["acceptances"])
                        self.assertEqual(unchanged["closure_history"], saved["closures"])
                    self.assertEqual(spec.read_bytes(), before)

                    if edit in ("outcome", "flattened"):
                        planned = self.call(root, "plan", planned["revision"], data={
                            "increments": [{"id": feature["increments"][0]["id"], "title": "Editorial"}],
                        })
                        before = before.replace(b"**First**", b"**Editorial**")
                        self.assertEqual(spec.read_bytes(), before)
                        for result in (planned, self.call(root, "status", None)):
                            unchanged = _selected_feature(result)
                            self.assertEqual((unchanged["status"], unchanged["cycle"]), ("CLOSED", 1))
                            self.assertEqual(unchanged["acceptance_history"], saved["acceptances"])

                    changed = (
                        before.replace(original.encode(), historical.encode()) if edit.startswith("flattened")
                        else before.replace(b"Generate the report.", b"Generate a different report.")
                    )
                    if edit.endswith("_and_title"):
                        changed = changed.replace(b"**First**", b"**Renamed**")
                    self.assertNotEqual(changed, before)
                    _ = spec.write_bytes(changed)
                    pending = _selected_feature(self.call(root, "status", None))
                    self.assertEqual((pending["status"], pending["cycle"]), ("OPEN", 1))
                    self.assertIs(pending.get("pending_evolution"), True)
                    self.assertIs(pending.get("unaccepted_scope"), True)
                    admitted = _selected_feature(self.call(root, "plan", planned["revision"], data={
                        "plan": "Admit the changed requirement.",
                    }))
                    self.assertEqual((admitted["status"], admitted["cycle"]), ("OPEN", 2))
                    self.assertEqual(admitted["acceptance_history"], saved["acceptances"])
                    self.assertEqual(admitted["closure_history"], saved["closures"])

    def test_historical_unbound_closure_reopens_ambiguous_scope_but_keeps_proven_editorial_edits(self) -> None:
        for edit in (
            "unchanged", "raw_rename", "raw_both", "planned_rename", "outcome",
            "both_with_planned_rename", "bound_rename", "bound_multiline_rename",
        ):
            with self.subTest(edit=edit), self._temp() as temporary:
                root = Path(temporary)
                increment_outcome = "Show active records."
                if edit == "bound_multiline_rename":
                    increment_outcome += "\n\n    print(total)"
                current = self.call(root, "specify", 0, data={
                    **spec_request("Historical closure"),
                    "increments": [{"title": "Filtering", "outcome": increment_outcome}],
                    "tasks": [{"title": "Implement filtering", "increment_index": 0, "criteria": [0]}],
                })
                feature = _selected_feature(current)
                task, criterion = feature["tasks"][0], feature["criteria"][0]
                current = self.report_success(root, current, task)
                current = self.record_check(root, current["revision"], task, criterion)
                closed = self.close_accepted(root, self.accept_feature(root, current))

                ledger = root / ".evospec" / "continuity.json"
                legacy = json.loads(ledger.read_bytes())
                scope = {
                    "policy_id": CONTINUITY_INPUT_POLICY_ID,
                    "policy_digest": CONTINUITY_INPUT_POLICY_DIGEST,
                    "fingerprint": "a" * 64,
                }
                acceptance = legacy["acceptances"][0]
                if not edit.startswith("bound_"):
                    check = legacy["checks"][0]
                    check.pop("outcome_digest")
                    check.pop("increment_digest")
                    for key in ("observed_input_scope", "input_snapshot_before", "input_snapshot_after"):
                        check[key] = scope
                    legacy["attempts"][0]["reported_input_scope"] = scope
                    acceptance.pop("outcome_digest")
                    acceptance["input_snapshot"] = scope
                    _ = ledger.write_text(json.dumps(legacy), encoding="utf-8")
                self.assertTrue(acceptance["increment_coverage"])
                self.assertIsNone(acceptance["mandate_id"])
                self.assertIsNotNone(ContinuityPersistence(root).load())

                spec = root / "specs" / feature["directory"] / "spec.md"
                changed = spec.read_bytes()
                if edit in ("raw_both", "outcome", "both_with_planned_rename"):
                    changed = changed.replace(feature["outcome"].encode(), b"Deliver a different Feature outcome.")
                if edit in ("raw_rename", "raw_both", "bound_rename", "bound_multiline_rename"):
                    changed = changed.replace(b"**Filtering**", b"**Display-only filtering title**")
                _ = spec.write_bytes(changed)
                should_reopen = edit not in ("unchanged", "planned_rename") and not edit.startswith("bound_")
                before_preview = ledger.read_bytes()
                preview = _selected_feature(self.call(root, "status", None))
                self.assertEqual((preview["status"], preview["cycle"]), ("OPEN" if should_reopen else "CLOSED", 1))
                self.assertEqual(ledger.read_bytes(), before_preview)
                target = {"feature_id": feature["id"]}
                data: dict[str, object] = {**target}
                operation = "change"
                if edit in ("planned_rename", "both_with_planned_rename"):
                    operation = "plan"
                    data["increments"] = [{"id": feature["increments"][0]["id"], "title": "Display-only filtering title"}]
                elif edit == "unchanged":
                    operation = "plan"
                    data["plan"] = "Document the unchanged Feature."
                result = self.call(root, operation, closed["revision"], data=data)
                admitted = _selected_feature(result)
                self.assertEqual(
                    (admitted["status"], admitted["cycle"]),
                    ("OPEN", 2) if should_reopen else ("CLOSED", 1),
                )
                saved = json.loads(ledger.read_bytes())
                for key in ("acceptances", "closures", "attempts", "checks"):
                    self.assertEqual(saved[key], legacy[key])
                if should_reopen:
                    self.assertIsNone(admitted["acceptance"])
                    self.assertEqual(len(admitted["reopen_history"]), 1)
                    repeated = self.call(root, "change", result["revision"], data=target)
                    self.assertEqual(repeated["revision"], result["revision"])
                    self.assertEqual(_selected_feature(repeated)["reopen_history"], admitted["reopen_history"])
                if edit in ("raw_rename", "raw_both"):
                    self.assertEqual(admitted["increments"][0]["title"], "Display-only filtering title")
                    self.assertEqual(
                        admitted["outcome"],
                        "Deliver a different Feature outcome." if edit == "raw_both" else feature["outcome"],
                    )
                    verified = self.record_check(root, result["revision"], task, criterion)
                    with self.assertRaises(ContinuityError) as refused:
                        self.call(root, "close", verified["revision"], data={
                            **target, "acceptance_id": acceptance["id"],
                        })
                    self.assertEqual(refused.exception.code, "ACCEPTANCE_REQUIRED")
                    fresh = self.accept_feature(root, verified)
                    reclosed = _selected_feature(self.close_accepted(root, fresh))
                    self.assertEqual((reclosed["status"], reclosed["cycle"]), ("CLOSED", 2))
                    saved = json.loads(ledger.read_bytes())
                    self.assertNotEqual(saved["acceptances"][-1]["id"], acceptance["id"])
                    self.assertEqual(saved["acceptances"][:1], legacy["acceptances"])
                    self.assertEqual(saved["closures"][:1], legacy["closures"])
                    self.assertEqual(saved["checks"][:1], legacy["checks"])
                    self.assertEqual(saved["attempts"], legacy["attempts"])

    def test_linked_increment_outcome_requires_new_targeted_verification(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            result = self.call(root, "specify", 0, data={
                **spec_request("Linked Increment outcome"),
                "increments": [{"title": "Filtering", "outcome": "Show active records."}],
                "tasks": [{"title": "Implement filtering", "increment_index": 0, "criteria": [0]}],
            })
            feature = _selected_feature(result)
            task, criterion = feature["tasks"][0], feature["criteria"][0]
            result = self.report_success(root, result, task)
            result = self.record_check(root, result["revision"], task, criterion)
            accepted = self.accept_feature(root, result)
            target: dict[str, object] = {"criterion_id": criterion["id"], "task_id": task["id"]}
            before = execute(root, "verify_preflight", accepted["revision"], "s1", target)
            spec = root / "specs" / feature["directory"] / "spec.md"
            spec.write_bytes(spec.read_bytes().replace(b"Show active records.", b"Show archived records."))
            after = execute(root, "verify_preflight", accepted["revision"], "s1", target)
            self.assertNotEqual(before["increment_digest"], after["increment_digest"])
            self.assertEqual(before["task_digest"], after["task_digest"])
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "verify", accepted["revision"], data={
                    **target, "check_kind": criterion["check_kind"], "check_target": criterion["check_target"],
                    "exit_code": 0, "output_sha256": "a" * 64,
                    "verification_basis": {key: before[key] for key in (
                        "feature_cycle", "outcome_digest", "task_digest", "criterion_digest", "increment_digest",
                    )},
                })
            self.assertEqual(raised.exception.code, "STALE_CRITERION")
            current = self.call(root, "status", None)
            self.assertFalse(_criterion_check(_selected_feature(current)["criteria"][0])["passed"])
            with self.assertRaises(ContinuityError) as raised:
                self.accept_feature(root, current)
            self.assertEqual(raised.exception.code, "ACCEPTANCE_BLOCKED")
            checked = self.record_check(root, current["revision"], task, criterion)
            closed = self.close_accepted(root, self.accept_feature(root, checked))
            saved = ContinuityPersistence(root).load()
            assert saved is not None
            self.assertEqual(_selected_feature(closed)["status"], "CLOSED")
            self.assertEqual([item.get("increment_digest") for item in saved["checks"]], [
                before["increment_digest"], after["increment_digest"],
            ])

            ledger = root / ".evospec" / "continuity.json"
            old_state = json.loads(ledger.read_bytes())
            old_acceptance = old_state["acceptances"][-1]
            old_acceptance.pop("increment_coverage")
            old_acceptance.pop("outcome_digest")
            for old_task in old_acceptance["tasks"]:
                old_task.pop("check_refs")
                old_task.pop("attempt_mandate_id")
            _ = ledger.write_text(json.dumps(old_state), encoding="utf-8")
            self.assertEqual(_selected_feature(self.call(root, "status", None))["status"], "CLOSED")

            planned = self.call(root, "plan", closed["revision"], data={
                "feature_id": feature["id"], "plan": "Document the title edit.",
                "increments": [{"id": feature["increments"][0]["id"], "title": "Editorial filtering title"}],
            })
            editorial = _selected_feature(planned)
            self.assertEqual(editorial["increments"][0]["title"], "Editorial filtering title")
            self.assertEqual((editorial["status"], editorial["cycle"]), ("CLOSED", 1))
            self.assertEqual(editorial["closure_history"], old_state["closures"])
            self.assertEqual(editorial["acceptance_history"], old_state["acceptances"])

            _ = spec.write_bytes(spec.read_bytes().replace(b"Show archived records.", b"Show pending records."))
            edited = _tree_snapshot(root)
            pending = self.call(root, "status", None)
            self.assertEqual(_selected_feature(pending)["status"], "OPEN")
            self.assertEqual(_tree_snapshot(root), edited)
            revised = _selected_feature(self.call(root, "plan", pending["revision"], data={
                "feature_id": feature["id"], "plan": "Cover the changed Increment.",
            }))
            self.assertEqual((revised["status"], revised["cycle"]), ("OPEN", 2))
            self.assertEqual(revised["increments"][0]["outcome"], "Show pending records.")
            self.assertEqual(revised["acceptance_history"], old_state["acceptances"])
            self.assertEqual(revised["closure_history"], old_state["closures"])
            self.assertFalse(_criterion_check(revised["criteria"][0])["passed"])

    def test_legacy_shared_criterion_keeps_both_increment_outcomes_distinguishable(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            current = self.call(root, "specify", 0, data={
                **spec_request("Legacy shared criterion"),
                "increments": [
                    {"title": "Filtering", "outcome": "Show active records."},
                    {"title": "Ordering", "outcome": "Sort records by date."},
                ],
                "tasks": [
                    {"title": "Implement filtering", "increment_index": 0, "criteria": [0]},
                    {"title": "Implement ordering", "increment_index": 1, "criteria": [0]},
                ],
            })
            feature = _selected_feature(current)
            criterion = feature["criteria"][0]
            for task in feature["tasks"]:
                reported = self.report_success(root, current, task)
                current = self.record_check(root, reported["revision"], task, criterion)
            closed = self.close_accepted(root, self.accept_feature(root, current))
            ledger = root / ".evospec" / "continuity.json"
            old_state = json.loads(ledger.read_bytes())
            old_acceptance = old_state["acceptances"][-1]
            self.assertIsNone(old_acceptance["mandate_id"])
            self.assertEqual(old_acceptance["criteria"][0]["check_ref"], old_state["checks"][1]["evidence_ref"])
            self.assertEqual(len(old_acceptance["criteria"]), 1)
            old_acceptance.pop("increment_coverage")
            old_acceptance["outcome_digest"] = continuity._digest(feature["outcome"])
            for row in old_acceptance["tasks"]:
                row.pop("check_refs")
                row.pop("attempt_mandate_id")
            _ = ledger.write_text(json.dumps(old_state), encoding="utf-8")

            spec = root / "specs" / feature["directory"] / "spec.md"
            renamed = self.call(root, "plan", closed["revision"], data={
                "feature_id": feature["id"], "plan": "Admit the title edit.",
                "increments": [{"id": feature["increments"][0]["id"], "title": "Editorial filtering title"}],
            })
            self.assertEqual(_selected_feature(renamed)["cycle"], 1)

            _ = spec.write_bytes(spec.read_bytes().replace(b"Show active records.", b"Show archived records."))
            before = _tree_snapshot(root)
            pending = execute(root, "status", None, "ses_ac0_primary_123")
            selected = cast(dict[str, object], pending["selected_feature"])
            self.assertEqual(selected["status"], "OPEN")
            self.assertIs(selected["unaccepted_scope"], True)
            self.assertEqual(_tree_snapshot(root), before)

            legacy_bytes = ledger.read_bytes()
            no_increment_basis = json.loads(legacy_bytes)
            no_increment_basis["checks"][0].pop("increment_digest")
            _ = ledger.write_text(json.dumps(no_increment_basis), encoding="utf-8")
            unresolved = execute(root, "status", None, "ses_ac0_primary_123")
            self.assertIs(cast(dict[str, object], unresolved["selected_feature"])["unaccepted_scope"], True)
            _ = ledger.write_bytes(legacy_bytes)

            revised = _selected_feature(self.call(root, "plan", renamed["revision"], data={
                "feature_id": feature["id"], "plan": "Admit the revised first Increment.",
            }))
            self.assertEqual((revised["status"], revised["cycle"]), ("OPEN", 2))
            self.assertEqual(revised["increments"][0]["outcome"], "Show archived records.")
            self.assertEqual([task["status"] for task in revised["tasks"]], ["REPORTED", "COMPLETED"])
            for key in ("acceptances", "closures", "attempts", "checks"):
                self.assertEqual(json.loads(ledger.read_bytes())[key], old_state[key])

    def test_earlier_receipt_stays_attributable_until_a_new_observation(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            result = self.call(root, "specify", 0, data={
                **spec_request("Test freshness"),
                "increments": [],
                "tasks": [{"title": "Implement behavior", "criteria": [0]}],
            })
            feature = _selected_feature(result)
            task, criterion = feature["tasks"][0], feature["criteria"][0]
            test_file = root / "tests" / "test_sample.py"
            test_file.parent.mkdir()
            test_file.write_text("def test_value(): assert 1 == 1\n", encoding="utf-8")

            result = self.report_success(root, result, task)
            result = self.record_check(root, result["revision"], task, criterion)
            test_file.write_text("def test_value(): assert 1 == 2\n", encoding="utf-8")

            current = self.call(root, "status", None)
            feature = _selected_feature(current)
            check = _criterion_check(feature["criteria"][0])
            self.assertTrue(check["passed"])
            self.assertEqual(feature["tasks"][0]["status"], "COMPLETED")
            failed = self.record_check(root, current["revision"], task, criterion, exit_code=1)
            feature = _selected_feature(failed)
            self.assertEqual(_criterion_check(feature["criteria"][0]).get("status"), "FAILED")
            self.assertEqual(feature["tasks"][0]["status"], "REPORTED")

    def test_new_task_does_not_inherit_an_existing_criterion_check(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            result = self.call(root, "specify", 0, data={
                **spec_request("Task-bound freshness"),
                "increments": [],
                "tasks": [{"title": "First task", "criteria": [0]}],
            })
            feature = _selected_feature(result)
            first_task, criterion = feature["tasks"][0], feature["criteria"][0]
            result = self.report_success(root, result, first_task)
            result = self.record_check(root, result["revision"], first_task, criterion)

            result = self.call(root, "tasks", result["revision"], data={
                "task_title": "Second task",
                "criteria_ids": [criterion["id"]],
                "depends_on": [],
            })
            new_task = _selected_feature(result)["tasks"][-1]
            result = self.report_success(root, result, new_task)
            feature = _selected_feature(self.call(root, "status", None))
            self.assertEqual(feature["tasks"][-1]["status"], "REPORTED")
            self.assertEqual(
                _criterion_check(feature["criteria"][0])["task_id"], first_task["id"],
            )

            result = self.record_check(root, result["revision"], new_task, criterion)
            feature = _selected_feature(result)
            self.assertEqual(feature["tasks"][-1]["status"], "COMPLETED")

    def test_recovery_journal_resumes_partial_document_publication_without_overwriting_manual_edits(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "specify", 0, data=spec_request(), operations=FailReplace(3))
            self.assertEqual(raised.exception.code, "RECOVERY_INCOMPLETE")
            pending = self.call(root, "status", None)
            self.assertEqual(pending["status"], "RECOVERY_REQUIRED")
            journal = json.loads((root / ".evospec" / "continuity.json").read_text(encoding="utf-8"))
            published = next(item for item in journal["pending"]["writes"] if item["path"].endswith("/spec.md"))
            spec = root / Path(published["path"])
            spec.write_text("manual concurrent edit", encoding="utf-8")
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "resume", 0)
            self.assertEqual(raised.exception.code, "DOCUMENT_DIVERGED")
            self.assertEqual(spec.read_text(encoding="utf-8"), "manual concurrent edit")

    def test_publication_uncertain_third_version_uses_revision_bound_resolution_token(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            created = self.call(root, "specify", 0, data={
                **spec_request("Journal decision identity"),
                "increments": [],
                "tasks": [{"title": "Keep the admitted checkpoint", "criteria": [0]}],
                "plan": "",
            })
            task = _selected_feature(created)["tasks"][0]
            started = self.call(root, "implement", created["revision"], data={
                "task_id": task["id"], "phase": "begin",
                "report": "Checkpoint before the journaled decision.",
            })
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "clarify", started["revision"], data={
                    "question": "Which recovery decision remains queued?",
                    "decision": "Preserve the explicit decision identity.",
                }, operations=FailReplace(3))
            self.assertEqual(raised.exception.code, "PUBLICATION_UNCERTAIN")

            marker = root / ".evospec" / "continuity.json"
            before = json.loads(marker.read_text(encoding="utf-8"))
            pending = before["pending"]
            self.assertEqual(before["revision"], started["revision"])
            self.assertEqual(pending["next_state"]["revision"], started["revision"] + 1)
            decision_id = next(
                identity for identity in pending["next_state"]["ids"]
                if identity not in before["ids"]
            )
            write = pending["writes"][0]
            self.assertTrue(write["path"].endswith("/decisions.md"))
            self.assertIn(decision_id, write["content"])
            decisions_path = root / Path(write["path"])
            intended = write["content"]
            preserved = intended.replace(
                "<!-- evospec-notes:start -->",
                "<!-- evospec-notes:start -->\nExternal note kept byte-for-byte.\n",
            )
            decisions_path.write_text(preserved, encoding="utf-8")
            status = _continuity_view(execute(
                root, "status", None, "ses_ac0_primary_123",
            ))
            recovery = _publication_recovery(status)
            self.assertEqual(
                recovery["conflict_paths"], [write["path"]],
            )
            self.assertEqual(recovery["conflicts"][0]["current"], "<redacted>")
            self.assertEqual(recovery["conflicts"][0]["intended"], "<redacted>")
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "resume", started["revision"])
            self.assertEqual(raised.exception.code, "DOCUMENT_DIVERGED")
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "use", started["revision"], data={"feature_id": _selected_feature(created)["id"]})
            self.assertEqual(raised.exception.code, "RECOVERY_REQUIRED")

            recovered = self.call(root, "resume", started["revision"], data={
                "publication_resolution": recovery["token"],
                "preserve_current_paths": recovery["conflict_paths"],
            })
            after = json.loads(marker.read_text(encoding="utf-8"))
            self.assertEqual(recovered["revision"], pending["next_state"]["revision"])
            self.assertIsNone(after["pending"])
            self.assertIn(decision_id, after["ids"])
            self.assertEqual(after["attempts"], pending["next_state"]["attempts"])
            self.assertEqual(after["execution"], pending["next_state"]["execution"])
            self.assertEqual(decisions_path.read_text(encoding="utf-8"), preserved)

    def test_pending_third_version_resolution_preserves_note_and_recovers_remaining_writes(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            created = self.call(root, "specify", 0, data={
                **spec_request("Recover a paused checkpoint"),
                "increments": [],
                "tasks": [{"title": "Keep the checkpoint", "criteria": [0]}],
                "plan": "",
            })
            feature = _selected_feature(created)
            task = feature["tasks"][0]
            started = self.call(root, "implement", created["revision"], data={
                "task_id": task["id"], "phase": "begin",
                "report": "Checkpoint before the paused detour.",
            })
            paused = self.seed_legacy_pause(root, started["revision"], data={
                "reason": "Record the related interruption.",
                "detour_kind": "RELATED",
                "detour_title": "Inspect the external dependency",
                "return_task_id": task["id"],
            })
            operations = FailReplace(3)
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "resume", paused["revision"], data={
                    "task_id": task["id"],
                    "reconcile": "INCOMPLETE",
                    "evidence_ref": "manual-review:resume-after-detour",
                    "detour_summary": "The dependency was inspected; return to the Task.",
                }, operations=operations)
            self.assertEqual(raised.exception.code, "RECOVERY_INCOMPLETE")
            self.assertEqual(operations.count, 3)

            marker = root / ".evospec" / "continuity.json"
            before_recovery = json.loads(marker.read_text(encoding="utf-8"))
            pending = before_recovery["pending"]
            self.assertIsNotNone(pending)
            self.assertEqual(before_recovery["revision"], paused["revision"])
            self.assertEqual(pending["next_state"]["revision"], paused["revision"] + 1)
            queued_ids = set(pending["next_state"]["ids"]) - set(before_recovery["ids"])
            self.assertEqual(len(queued_ids), 1)
            result_decision_id = queued_ids.pop()
            detour_id = _selected_feature(paused)["detours"][0]["id"]
            self.assertEqual(before_recovery["execution"]["task_id"], task["id"])
            self.assertEqual(
                before_recovery["attempts"][0]["checkpoint"],
                "Checkpoint before the paused detour.",
            )
            next_state = pending["next_state"]
            self.assertIsNone(next_state["execution"])
            self.assertEqual(next_state["attempts"][0]["status"], "RECONCILED_INCOMPLETE")
            self.assertEqual(next_state["attempts"][0]["result_status"], "INCOMPLETE")
            self.assertEqual(
                next_state["attempts"][0]["evidence_ref"],
                "manual-review:resume-after-detour",
            )
            self.assertEqual(
                next_state["attempts"][0]["checkpoint"],
                "Checkpoint before the paused detour.",
            )
            self.assertEqual(next_state["detours"][0]["id"], detour_id)
            self.assertEqual(
                next_state["detours"][0]["result"],
                "The dependency was inspected; return to the Task.",
            )
            self.assertIn(result_decision_id, next_state["ids"])
            decisions_path = root / "specs" / feature["directory"] / "decisions.md"
            task_path = root / "specs" / feature["directory"] / "tasks.md"
            task_bytes_before = task_path.read_bytes()
            decision_write = next(
                item for item in pending["writes"]
                if item["path"].endswith("/decisions.md")
            )
            task_write = next(
                item for item in pending["writes"]
                if item["path"].endswith("/tasks.md")
            )
            self.assertIn(result_decision_id, decision_write["content"])
            self.assertIn(detour_id, decision_write["content"])
            self.assertEqual(
                sha256(decisions_path.read_bytes()).hexdigest(),
                decision_write["sha256"],
                "the first queued Markdown write really published",
            )
            self.assertEqual(task_path.read_bytes(), task_bytes_before)
            self.assertNotEqual(
                task_path.read_bytes(), task_write["content"].encode("utf-8"),
                "the remaining queued Task write really did not publish",
            )

            invalid = decision_write["content"]
            decision_start = invalid.index(f'### <a name="{result_decision_id}">')
            notes_start = invalid.index("<!-- evospec-notes:start -->")
            invalid = (
                invalid[:decision_start]
                + invalid[notes_start:].replace(
                    "<!-- evospec-notes:start -->",
                    "<!-- evospec-notes:start -->\nHuman note kept only in the conflicting version.",
                    1,
                )
            )
            decisions_path.write_bytes(invalid.encode("utf-8"))
            pending_response = _continuity_view(execute(
                root, "status", None, "ses_ac0_primary_123",
            ))
            self.assertEqual(pending_response["status"], "RECOVERY_REQUIRED")
            recovery = _publication_recovery(pending_response)
            self.assertEqual(
                recovery["conflict_paths"],
                [f"specs/{feature['directory']}/decisions.md"],
            )
            conflict = recovery["conflicts"][0]
            self.assertEqual(conflict["current"], "<redacted>")
            self.assertEqual(conflict["intended"], "<redacted>")
            self.assertEqual(_execution(pending_response)["task_id"], task["id"])
            self.assertEqual(
                before_recovery["attempts"][0]["checkpoint"],
                "Checkpoint before the paused detour.",
            )
            before_bad_attempt = marker.read_bytes()

            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "plan", paused["revision"], data={
                    "feature_id": feature["id"], "plan": "Do not bypass pending recovery.",
                })
            self.assertEqual(raised.exception.code, "RECOVERY_REQUIRED")
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "resume", paused["revision"])
            self.assertEqual(raised.exception.code, "DOCUMENT_DIVERGED")
            self.assertEqual(marker.read_bytes(), before_bad_attempt)

            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "resume", paused["revision"], data={
                    "publication_resolution": recovery["token"],
                    "preserve_current_paths": ["uv.lock"],
                })
            self.assertEqual(raised.exception.code, "INVALID_REQUEST")
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "resume", paused["revision"], data={
                    "publication_resolution": recovery["token"],
                    "preserve_current_paths": recovery["conflict_paths"],
                })
            self.assertEqual(raised.exception.code, "PENDING_RESOLUTION_UNSAFE")
            self.assertEqual(marker.read_bytes(), before_bad_attempt)
            self.assertNotIn(result_decision_id, decisions_path.read_text(encoding="utf-8"))

            stale_token = recovery["token"]
            preserved = decision_write["content"].replace(
                "<!-- evospec-notes:start -->",
                "<!-- evospec-notes:start -->\nExternal author note retained.\n",
            )
            decisions_path.write_bytes(preserved.encode("utf-8"))
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "resume", paused["revision"], data={
                    "publication_resolution": stale_token,
                    "preserve_current_paths": recovery["conflict_paths"],
                })
            self.assertEqual(raised.exception.code, "STALE_PUBLICATION_RESOLUTION")
            self.assertEqual(marker.read_bytes(), before_bad_attempt)

            fresh_response = _continuity_view(execute(
                root, "status", None, "ses_ac0_primary_123",
            ))
            fresh_recovery = _publication_recovery(fresh_response)
            self.assertNotEqual(fresh_recovery["token"], stale_token)
            self.assertEqual(fresh_recovery["conflicts"][0]["current"], "<redacted>")
            with self.assertRaises(ContinuityError) as raised:
                self.call(root, "resume", paused["revision"] - 1, data={
                    "publication_resolution": fresh_recovery["token"],
                    "preserve_current_paths": fresh_recovery["conflict_paths"],
                })
            self.assertEqual(raised.exception.code, "STALE_REVISION")
            self.assertEqual(marker.read_bytes(), before_bad_attempt)

            recovered = self.call(root, "resume", paused["revision"], data={
                "publication_resolution": fresh_recovery["token"],
                "preserve_current_paths": fresh_recovery["conflict_paths"],
            })
            recovered_state = json.loads(marker.read_text(encoding="utf-8"))
            self.assertEqual(recovered["revision"], pending["next_state"]["revision"])
            self.assertIsNone(recovered_state["pending"])
            self.assertEqual(recovered_state["attempts"], pending["next_state"]["attempts"])
            self.assertEqual(recovered_state["execution"], pending["next_state"]["execution"])
            self.assertEqual(recovered_state["ids"], pending["next_state"]["ids"])
            self.assertEqual(
                recovered_state["detours"], pending["next_state"]["detours"],
            )
            self.assertIn(detour_id, recovered_state["ids"])
            self.assertIn(result_decision_id, recovered_state["ids"])
            self.assertEqual(
                recovered_state["attempts"][0]["checkpoint"],
                "Checkpoint before the paused detour.",
            )
            self.assertEqual(decisions_path.read_bytes(), preserved.encode("utf-8"))
            self.assertEqual(task_path.read_bytes(), task_write["content"].encode("utf-8"))
            self.assertIn(
                f"specs/{feature['directory']}/decisions.md",
                _document_changes(recovered)["format_notes"],
            )
            self.assertEqual(recovered_state["checks"], [])
            self.assertEqual(
                _selected_feature(recovered)["tasks"][0]["status"], "READY",
                "INCOMPLETE recovery does not auto-pass or complete the Task",
            )

            continued = self.call(root, "implement", recovered["revision"], data={
                "task_id": task["id"], "phase": "begin",
            })
            self.assertNotIn(
                f"specs/{feature['directory']}/decisions.md",
                _document_changes(continued)["format_notes"],
            )
            self.assertEqual(
                _execution(continued)["task_id"], task["id"],
            )
            self.assertEqual(
                _selected_feature(continued)["tasks"][0]["status"], "OUTCOME_UNKNOWN",
            )
            continued_state = json.loads(marker.read_text(encoding="utf-8"))
            self.assertEqual(continued_state["attempts"][0]["status"], "RECONCILED_INCOMPLETE")
            self.assertEqual(continued_state["attempts"][1]["attempt"], 2)
            self.assertEqual(continued_state["checks"], [])
            self.assertEqual(
                _selected_feature(continued)["criteria"][0]["check"], None,
                "recovery and a new begin do not produce a passing check",
            )

    def test_same_revision_competing_writers_serialize_and_only_one_commits(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            initial = self.call(root, "specify", 0, data=spec_request())
            revision = initial["revision"]
            barrier = threading.Barrier(2)

            def change_plan(text: str) -> str:
                barrier.wait()
                try:
                    self.call(root, "plan", revision, data={"plan": text})
                    return "committed"
                except ContinuityError as error:
                    return error.code

            with ThreadPoolExecutor(max_workers=2) as pool:
                outcomes = list(pool.map(change_plan, ("plan A", "plan B")))
            self.assertCountEqual(outcomes, ["committed", "STALE_REVISION"])
            self.assertEqual(self.call(root, "status", None)["revision"], revision + 1)

    def test_separate_processes_admit_only_one_same_revision_writer(self) -> None:
        with self._temp() as temporary:
            root = Path(temporary)
            initial = self.call(root, "specify", 0, data=spec_request())
            revision = initial["revision"]

            context = multiprocessing.get_context("spawn")
            ready = context.Queue()
            outcomes = context.Queue()
            start = context.Barrier(3)
            processes = [
                context.Process(
                    target=_competing_process_plan,
                    args=(str(root), revision, plan, ready, start, outcomes),
                )
                for plan in ("process plan A", "process plan B")
            ]

            try:
                for process in processes:
                    process.start()
                self.assertEqual(
                    [ready.get(timeout=30) for _ in processes],
                    ["ready", "ready"],
                )
                start.wait(timeout=30)
                for process in processes:
                    process.join(timeout=30)

                self.assertFalse(
                    any(process.is_alive() for process in processes),
                    "continuity writer process did not exit within the bound",
                )
                self.assertEqual([process.exitcode for process in processes], [0, 0])
                results = [outcomes.get(timeout=5) for _ in processes]
                self.assertCountEqual(
                    [result["status"] for result in results],
                    ["committed", "STALE_REVISION"],
                )
                committed = next(result for result in results if result["status"] == "committed")
                self.assertEqual(committed["revision"], revision + 1)
                self.assertIn(committed["plan"], ("process plan A", "process plan B"))
                current = self.call(root, "status", None)
                self.assertEqual(current["revision"], revision + 1)
                self.assertEqual(_selected_feature(current)["plan"], committed["plan"])
            finally:
                for process in processes:
                    if process.is_alive():
                        process.terminate()
                    process.join(timeout=5)
                ready.close()
                ready.join_thread()
                outcomes.close()
                outcomes.join_thread()


if __name__ == "__main__":
    unittest.main()
