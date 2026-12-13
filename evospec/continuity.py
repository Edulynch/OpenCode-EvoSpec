"""Composed, document-backed work continuity for fresh projects."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from typing import Final, TypeVar, cast
from uuid import uuid4

import evospec.adoption as adoption

from .continuity_documents import (
    CONSTITUTION_QUESTION,
    admitted_project_decisions,
    constitution_decision,
    constitution_publication,
    constitution_version,
    decisions_write as _write_decisions,
)
from .continuity_documents import (
    parse_document_content as _parse_document_content,
)
from .continuity_documents import (
    parse_all as _parse_all_documents,
)
from .continuity_documents import (
    replace_aliases as _replace_document_aliases,
)
from .continuity_documents import (
    refresh_generated_checklist as _refresh_generated_checklist,
)
from .continuity_documents import (
    semantic_digest as _semantic_digest,
)
from .continuity_documents import (
    semantic_digest_for_content as _semantic_digest_for_content,
)
from .continuity_documents import (
    feature_document_writes as _writes_for_feature,
)
from .continuity_documents import (
    index_write as _index_write,
)
from .continuity_documents import (
    index_write_selected as _index_write_selected,
)
from .continuity_documents import (
    initial_documents as _build_initial_documents,
)
from .continuity_documents import (
    new_directory as _new_directory,
)
from .continuity_documents import (
    pending_document_preservation_issue as _pending_document_preservation_issue,
)
from .continuity_documents import (
    pending_index_preservation_issue as _pending_index_preservation_issue,
)
from .continuity_documents import (
    plan_write as _write_plan,
    project_decisions_write as _write_project_decision,
)
from .continuity_documents import (
    read_decisions as _read_decisions,
    read_project_decisions as _read_project_decisions,
)
from .continuity_documents import (
    read_feature as _read_feature,
)
from .continuity_documents import (
    read_plan as _read_plan,
)
from .continuity_documents import (
    read_tasks as _read_tasks,
)
from .continuity_documents import (
    spec_write as _write_spec,
)
from .continuity_documents import (
    tasks_write as _write_tasks,
)
from .domain import (
    CONTINUITY_CHECK_METHODS,
    UNBOUND_CHECK,
    CONTINUITY_INPUT_POLICY_DIGEST,
    CONTINUITY_INPUT_POLICY_ID,
    PROJECT_ADOPTION_PATH,
    PROJECT_CONSTITUTION_PATH,
    PROJECT_DECISIONS_PATH,
    ContinuityAttempt,
    ContinuityAcceptance,
    ContinuityCheck,
    ContinuityClosure,
    ContinuityConstitution,
    ContinuityCriterionDocument,
    ContinuityDecisionAdmission,
    ContinuityDecisionDocument,
    ContinuityDetour,
    ContinuityError,
    ContinuityExecution,
    ContinuityFeatureDocument,
    ContinuityFeatureIndex,
    ContinuityIncrementDocument,
    ContinuityInputScope,
    ContinuityMandate,
    ContinuityMandateTaskReference,
    ContinuityReopen,
    ContinuityReviewDecision,
    ContinuityStateData,
    ContinuityTaskDocument,
    continuity_check_descriptor_valid,
    constitution_principles,
    constitution_terms,
)
from .input_fingerprint import (
    InputSnapshot,
    InputFingerprintError,
    repository_input_snapshot,
)
from .lifecycle import (
    _continuity_digest as _digest,
    continuity_close_blockers,
    continuity_current_checks,
    continuity_objective_coverage,
    continuity_task_eligible,
    continuity_task_status,
)
from .continuity_status import (
    WORK_DETAIL_VIEWS,
    _acceptance_basis,
    _active_attempt,
    _active_attempt_projection,
    _constitution_history,
    _continuity_feature_view,
    _continuity_state_view,
    _continuity_task_view,
    _current_mandates,
    _feature_mandate,
    _file_digest,
    _implementation_projection,
    _mandate_scope_matches,
    _mandate_task_scope_matches,
    _project_status,
    _task_owner,
    compact_continuity_result,
    feature_directory_code,
    feature_selection_summary,
    review_work_page,
)
from .persistence import (
    ContinuityPersistence,
    FileOperations,
)

SCHEMA: Final = 1
_ID = re.compile(r"^[FSTCD]-[0-9a-f]{32}$")
_MAX_FEATURES = 1000
_MAX_TASKS = 1000
_MAX_CRITERIA = 200
_MAX_INCREMENTS = 100
_MAX_DECISIONS = 1000
_COMMANDS = frozenset((
    "adopt", "constitution", "specify", "clarify", "plan", "tasks", "implement", "use", "change",
    "status", "list", "review", "converge", "input_snapshot", "verify_preflight", "verify", "review_decision", "accept",
    "pause", "resume", "close", "reopen",
    "reconcile", "upgrade_markdown",
))

_DocumentRecord = TypeVar("_DocumentRecord", bound=Mapping[str, object])




def _plain_record(record: Mapping[str, object]) -> dict[str, object]:
    result: dict[str, object] = {}
    result.update(record)
    return result


def _plain_records(
    records: list[_DocumentRecord],
) -> list[dict[str, object]]:
    return [_plain_record(record) for record in records]


def _initial_documents(
    feature: ContinuityFeatureDocument,
    tasks: list[ContinuityTaskDocument],
    plan: str,
) -> dict[str, dict[str, object]]:
    return _build_initial_documents(
        _plain_record(feature), _plain_records(tasks), plan,
    )


def _render_task_write(
    root: Path, state: ContinuityStateData, feature_id: str,
    tasks: list[ContinuityTaskDocument], feature: ContinuityFeatureDocument,
) -> dict[str, tuple[bytes, str | None]]:
    try:
        input_snapshot = _continuity_input_scope(root, state)
    except ContinuityError:
        render_state = state
    else:
        render_state = cast(
            ContinuityStateData,
            cast(object, {**state, "input_snapshot": input_snapshot}),
        )
    return _write_tasks(
        root, render_state, feature_id, tasks, _plain_record(feature),
    )


def _continuity_input_scope(
    root: Path, state: ContinuityStateData,
) -> ContinuityInputScope:
    """Hash root inputs; omit only Git, Core state, and Core-owned projections."""
    try:
        snapshot = repository_input_snapshot(root, state["repository_id"])
    except InputFingerprintError as error:
        raise ContinuityError("INPUT_SNAPSHOT_UNAVAILABLE", str(error)) from error
    return _continuity_input_scope_from_snapshot(state, snapshot)


def _continuity_input_scope_from_snapshot(
    state: ContinuityStateData, snapshot: InputSnapshot,
) -> ContinuityInputScope:
    excluded = set(state["documents"]) | {"specs/README.md"}
    excluded_directories = {
        path.rsplit("/", 1)[0]
        for path in excluded
        if path.startswith("specs/") and path.count("/") == 2
    }
    payload = {
        "policy_id": CONTINUITY_INPUT_POLICY_ID,
        "policy_digest": CONTINUITY_INPUT_POLICY_DIGEST,
        "repository_id": state["repository_id"],
        "files": [
            [path, digest]
            for path, digest in snapshot.file_sha256
            if path not in excluded
        ],
        "directories": [
            path for path in snapshot.directory_paths
            if path not in excluded_directories
        ],
    }
    fingerprint = sha256(json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    ).encode("utf-8")).hexdigest()
    return {
        "policy_id": CONTINUITY_INPUT_POLICY_ID,
        "policy_digest": CONTINUITY_INPUT_POLICY_DIGEST,
        "fingerprint": fingerprint,
    }


def _input_scope_argument(value: object, name: str) -> ContinuityInputScope:
    if type(value) is not dict:
        raise ContinuityError("INVALID_REQUEST", f"{name} is not a valid Core input snapshot")
    if set(value) != {"policy_id", "policy_digest", "fingerprint"}:
        raise ContinuityError("INVALID_REQUEST", f"{name} is not a valid Core input snapshot")
    policy_id = value.get("policy_id")
    policy_digest = value.get("policy_digest")
    fingerprint = value.get("fingerprint")
    if (
        not isinstance(policy_id, str)
        or policy_id != CONTINUITY_INPUT_POLICY_ID
        or not isinstance(policy_digest, str)
        or policy_digest != CONTINUITY_INPUT_POLICY_DIGEST
        or not isinstance(fingerprint, str)
        or re.fullmatch(r"[0-9a-f]{64}", fingerprint) is None
    ):
        raise ContinuityError("INVALID_REQUEST", f"{name} is not a valid Core input snapshot")
    return {
        "policy_id": CONTINUITY_INPUT_POLICY_ID,
        "policy_digest": CONTINUITY_INPUT_POLICY_DIGEST,
        "fingerprint": fingerprint,
    }


def _render_decision_write(
    root: Path, state: ContinuityStateData, feature_id: str,
    decisions: list[ContinuityDecisionDocument],
    feature: ContinuityFeatureDocument,
) -> dict[str, tuple[bytes, str | None]]:
    return _write_decisions(
        root, state, feature_id,
        _plain_records(decisions), _plain_record(feature),
    )


def _render_plan_write(
    root: Path, state: ContinuityStateData, feature_id: str,
    feature: ContinuityFeatureDocument, plan: str,
) -> dict[str, tuple[bytes, str | None]]:
    return _write_plan(root, state, feature_id, _plain_record(feature), plan)


def _render_spec_write(
    root: Path, state: ContinuityStateData, feature_id: str,
    feature: ContinuityFeatureDocument,
) -> dict[str, tuple[bytes, str | None]]:
    return _write_spec(root, state, feature_id, _plain_record(feature))


















def execute(
    root: Path,
    operation: str,
    expected_revision: int | None,
    session_id: str,
    data: dict[str, object] | None = None,
    operations: FileOperations | None = None,
    *,
    opencode_observed: bool = False,
    compact: bool = False,
) -> dict[str, object]:
    """Run a read or revision-bound write; compact only the outward reply if requested."""
    if operation not in _COMMANDS:
        raise ContinuityError("INVALID_OPERATION", "unsupported continuity operation")
    if not isinstance(session_id, str) or not session_id.strip() or len(session_id) > 256:
        raise ContinuityError("INVALID_SESSION", "host session identity is required")
    if data is None:
        data = {}
    if type(data) is not dict:
        raise ContinuityError("INVALID_REQUEST", "continuity data must be an object")
    observed_message_id = None
    if operation in ("review_decision", "accept", "close"):
        if opencode_observed:
            if not isinstance(data.get("feature_id"), str) or not data["feature_id"]:
                raise ContinuityError("FEATURE_REQUIRED", "an observed decision requires its exact Feature ID")
            observed_message_id = _text(data.get("observed_message_id"), "observed message identity", maximum=256)
            data = {key: value for key, value in data.items() if key != "observed_message_id"}
        elif "observed_message_id" in data:
            raise ContinuityError("INVALID_REQUEST", "only the OpenCode observation route supplies user attribution")
    constitution_phase = data.get("decision_phase") if operation == "constitution" else None
    if constitution_phase == "apply" and not opencode_observed:
        raise ContinuityError("DECISION_AGREEMENT_REQUIRED", "Constitution updates require the OpenCode permission-gated tool")
    if constitution_phase in ("record", "propose"):
        raise ContinuityError("INVALID_REQUEST", "the legacy Constitution proposal and recording route is retired")
    if (
        operation == "adopt" and data.get("decision_phase") in ("record", "recover_admission")
    ) and (
        not opencode_observed or not isinstance(data.get("decision_issuance"), str)
        or re.fullmatch(r"[0-9a-f]{64}", cast(str, data["decision_issuance"])) is None
    ):
        raise ContinuityError("DECISION_AGREEMENT_REQUIRED", "governance recording requires an observed, issued decision")
    store = ContinuityPersistence(root, operations)

    # Keep the legacy guard before any lock path is created; load() checks again.
    store.assert_legacy_absent()
    if constitution_phase in ("preview", "apply"):
        store.check_constitution_paths()
    if operation == "adopt" and data.get("decision_phase") == "record":
        store.check_adoption_paths()
    if (
        operation in ("status", "list", "review", "input_snapshot", "verify_preflight")
        or operation == "adopt" and data.get("decision_phase") != "record"
        or operation == "constitution" and constitution_phase != "apply"
        or operation == "clarify" and data.get("decision_phase") == "propose"
        or operation == "tasks" and set(data) <= {"feature_id"}
        or operation == "use" and not data
    ):
        result = store.read_consistent(
            lambda: _execute_operation(
                store, operation, expected_revision, session_id, data,
            ),
        )
    else:
        with store.transaction():
            result = _execute_operation(
                store, operation, expected_revision, session_id, data, opencode_observed,
                observed_message_id=observed_message_id,
            )
    if compact and operation == "use" and not data and "status" not in result:
        feature = cast(dict[str, object] | None, result.get("selected_feature"))
        return {
            "mode": result["mode"], "revision": result["revision"],
            "feature": feature_selection_summary(feature) if feature and result["selection_scope"] == "session" else None,
        }
    return compact_continuity_result(result, data.get("feature_id")) if compact else result


def _execute_operation(
    store: ContinuityPersistence, operation: str, expected_revision: int | None,
    session_id: str, data: dict[str, object], opencode_observed: bool = False,
    *, observed_message_id: str | None = None,
) -> dict[str, object]:
    """Preserve existing semantics after the caller selects synchronization."""
    root = store.root
    state = store.load()
    if operation == "specify" and state is None:
        _expect_revision(expected_revision, 0)
        return _specify(root, store, session_id, data)
    if operation == "constitution":
        return _constitution(
            store, state if state is not None else _empty_state(root),
            expected_revision, session_id, data, opencode_observed,
        )
    if operation == "adopt":
        return _adopt(
            store, state if state is not None else _empty_state(root),
            expected_revision, session_id, data, opencode_observed,
        )
    if state is None:
        if operation == "list":
            _keys(data, {"feature_selector"})
            if "feature_selector" in data:
                raise ContinuityError("FEATURE_REQUIRED", "no matching Feature")
            return {"mode": "COMPOSED", "revision": 0, "features": []}
        if operation == "use" and not data:
            return {"mode": "COMPOSED", "revision": 0, "selected_feature": None, "selection_scope": "none"}
        raise ContinuityError(
            "CONTINUITY_NOT_INITIALIZED",
            "use explicit specify, approved Constitution creation, or approved adoption to initialize Composed continuity",
        )
    if state["pending"] is not None:
        if operation in ("status", "list", "review", "tasks", "use"):
            return _project_pending(store, state)
        if operation != "resume":
            raise ContinuityError(
                "RECOVERY_REQUIRED",
                "a document publication is incomplete; use resume to reconcile its journal",
            )
        _expect_revision(expected_revision, state["revision"])
        if (
            "publication_resolution" in data
            or "preserve_current_paths" in data
        ):
            _keys(data, {"publication_resolution", "preserve_current_paths"})
            _resolve_pending_publication(store, state, data)
            recovered = store.load()
            assert recovered is not None
            return _project(store, recovered, session_id)
        store.recover_pending(state)
        recovered = store.load()
        assert recovered is not None
        return _project(store, recovered, session_id)
    if operation == "implement" and data.get("phase") == "report":
        if _has_legacy_documents(root, state):
            raise ContinuityError(
                "UPGRADE_REQUIRED",
                "legacy JSON-in-Markdown documents require explicit upgrade_markdown before reporting",
            )
        try:
            store.check_documents(state)
        except ContinuityError as error:
            if error.code != "DOCUMENT_DIVERGED":
                raise
            return _report_attempt_state_only(
                store, state, expected_revision, session_id, data,
            )
    elif operation == "resume" and data.get("reconcile") in ("COMPLETE", "INCOMPLETE"):
        if _has_legacy_documents(root, state):
            raise ContinuityError(
                "UPGRADE_REQUIRED",
                "legacy JSON-in-Markdown documents require explicit upgrade_markdown before reconciliation",
            )
        try:
            store.check_documents(state)
        except ContinuityError as error:
            if error.code != "DOCUMENT_DIVERGED":
                raise
            return _reconcile_attempt_state_only(
                store, state, expected_revision, session_id, data,
            )
    elif operation not in ("status", "list", "review", "tasks", "use", "reconcile", "upgrade_markdown"):
        store.check_documents(state)
    if (
        operation not in ("status", "list", "review", "tasks", "use", "input_snapshot", "upgrade_markdown")
        and operation != "reconcile"
        and not (operation == "clarify" and data.get("decision_phase") == "propose")
        and _has_legacy_documents(root, state)
    ):
        raise ContinuityError(
            "UPGRADE_REQUIRED",
            "clean JSON-in-Markdown documents require explicit upgrade_markdown before writes",
        )
    if operation == "input_snapshot":
        _keys(data, set())
        _expect_revision(expected_revision, state["revision"])
        return {
            "mode": "COMPOSED", "revision": state["revision"],
            "input_snapshot": _continuity_input_scope(root, state),
        }
    if operation == "verify_preflight":
        _keys(data, {"feature_id", "criterion_id", "task_id", "mandate_id"})
        if expected_revision is not None:
            _expect_revision(expected_revision, state["revision"])
        supplied = data.get("feature_id")
        if "feature_id" in data and (not isinstance(supplied, str) or supplied not in state["features"]):
            raise ContinuityError("FEATURE_REQUIRED", "verification requires an exact existing Feature ID")
        feature_id = _selected_feature(state, session_id, supplied)
        feature = _read_feature(root, state, feature_id)
        tasks = _read_tasks(root, state, feature_id)
        criterion, task, mandate = _verification_target(state, feature, tasks, data)
        return {
            "mode": "COMPOSED", "revision": state["revision"],
            "feature_id": feature_id, "feature_cycle": state["features"][feature_id]["cycle"],
            "task_id": task["id"], "task_digest": _digest(task),
            "mandate_id": None if mandate is None else mandate["id"],
            "criterion_id": criterion["id"], "criterion_digest": _digest(criterion),
            "check_kind": criterion["check_kind"], "check_target": criterion["check_target"],
        }
    if operation in ("status", "tasks") and not data:
        return _project(store, state, session_id)
    if operation == "list":
        _keys(data, {"feature_selector"})
        if expected_revision is not None:
            _expect_revision(expected_revision, state["revision"])
        projection = _project(store, state, session_id)
        if "status" in projection:
            return projection
        features = cast(list[dict[str, object]], projection["features"])
        if "feature_selector" in data:
            return {
                "mode": "COMPOSED", "revision": state["revision"],
                "selection": feature_selection_summary(_match_feature(features, data["feature_selector"])),
            }
        session_selection = state["session_features"].get(session_id)
        return {
            "mode": "COMPOSED", "revision": state["revision"],
            "features": [
                {**feature_selection_summary(feature), "selected": feature["id"] == session_selection}
                for feature in features
            ],
        }
    if operation == "review":
        _keys(data, {"feature_id", "work_view", "work_offset"})
        work_view, work_offset = data.get("work_view"), data.get("work_offset", 0)
        if (
            ("work_view" in data and work_view not in WORK_DETAIL_VIEWS)
            or ("work_offset" in data and work_view is None)
            or type(work_offset) is not int or work_offset < 0
        ):
            raise ContinuityError("INVALID_REQUEST", "review work pages require tasks, criteria, or increments and a nonnegative offset")
        if expected_revision is not None or work_offset:
            _expect_revision(expected_revision, state["revision"])
        feature_id = _selected_feature(state, session_id, data.get("feature_id"))
        projection = _project(store, state, session_id)
        if "status" in projection:
            return projection
        features = cast(list[dict[str, object]], projection["features"])
        feature = next(item for item in features if item["id"] == feature_id)
        return {
            "mode": "COMPOSED", "revision": state["revision"],
            **(review_work_page(feature, work_view, work_offset) if isinstance(work_view, str) else {"review_feature": feature}),
        }
    if operation == "use" and not data:
        return _project(store, state, session_id)
    if operation == "status":
        _keys(data, {"decision_view", "decision_offset"})
        view, offset = data.get("decision_view"), data.get("decision_offset", 0)
        if not isinstance(view, str) or view not in ("current", "history") or type(offset) is not int or offset < 0:
            raise ContinuityError("INVALID_REQUEST", "status decision pages require current/history and a nonnegative offset")
        if offset or expected_revision is not None:
            _expect_revision(expected_revision, state["revision"])
        return _project(store, state, session_id, decision_view=view, decision_offset=offset)
    _expect_revision(expected_revision, state["revision"])
    gap_decision = operation == "clarify" and _is_gap_decision(data)
    if gap_decision and data.get("decision_phase") == "record" and not opencode_observed:
        raise ContinuityError("DECISION_AGREEMENT_REQUIRED", "a gap rule requires the observed decision route")
    if (
        operation in ("specify", "clarify", "plan", "change", "converge", "reconcile")
        or operation == "implement" and data.get("phase") in ("start", "begin")
        or operation == "tasks" and "task_title" in data
    ):
        data = _check_constitution_review(store, state, data, gap_decision=gap_decision)
    if operation == "clarify" and {"decision_scope", "decision_phase"} & data.keys():
        return _scoped_clarify(store, state, session_id, data, opencode_observed)
    return _mutate(store, state, operation, session_id, data, observed_message_id=observed_message_id)


def _constitution(
    store: ContinuityPersistence, state: ContinuityStateData, expected_revision: int | None,
    session_id: str, data: dict[str, object], opencode_observed: bool,
) -> dict[str, object]:
    if state["pending"] is not None:
        raise ContinuityError("RECOVERY_REQUIRED", "a publication is pending; inspect status and recover before consulting or changing governance")
    phase = data.get("decision_phase")
    if phase in ("consult", "history"):
        _keys(data, {"decision_phase", "decision_offset"} if phase == "history" else {"decision_phase"})
        offset = data.get("decision_offset", 0)
        if type(offset) is not int or offset < 0:
            raise ContinuityError("INVALID_REQUEST", "Constitution history offset must be nonnegative")
        if expected_revision is not None or offset:
            _expect_revision(expected_revision, state["revision"])
        history = _constitution_history(store, state)
        result: dict[str, object] = {"mode": "COMPOSED", "revision": state["revision"]}
        if phase == "consult":
            if not history:
                return {**result, "constitution": None}
            return {**result, "constitution": history[-1], "constitution_version": constitution_version(history)}
        if offset > len(history):
            raise ContinuityError("INVALID_REQUEST", "Constitution history offset is past the end")
        return {
            **result, "constitution_history": history[offset:offset + 1],
            "constitution_total": len(history),
            "constitution_next_offset": offset + 1 if offset + 1 < len(history) else None,
        }
    if phase not in ("preview", "apply"):
        raise ContinuityError("INVALID_REQUEST", "consult or read history, or use the Constitution tool to update it")
    fields = {"decision_phase", "terms", "supersedes"}
    _keys(data, fields | {"decision_observation"} if phase == "apply" else fields)
    _expect_revision(expected_revision, state["revision"])
    store.check_documents(state)
    if _has_legacy_documents(store.root, state):
        raise ContinuityError("UPGRADE_REQUIRED", "upgrade clean JSON-in-Markdown before changing governance")
    history = _constitution_history(store, state)
    head = history[-1] if history else None
    if data.get("supersedes") != (None if head is None else head["id"]):
        raise ContinuityError("INVALID_DECISION_REFERENCE", "an amendment must supersede the exact current Constitution")
    terms = constitution_principles(data.get("terms"))
    rationale = None
    if head is None:
        _check_project_path_claim(store, state, PROJECT_CONSTITUTION_PATH, include_historical=True)
    else:
        principles = terms["principles"]
        terms = head["terms"].copy()
        terms["principles"] = principles
        rationale = head.get("rationale")
        if rationale is not None:
            terms, rationale = constitution_terms(terms, rationale)
        if terms == head["terms"]:
            return {
                "mode": "COMPOSED", "revision": state["revision"], "constitution": head,
                "constitution_version": constitution_version(history), "constitution_changed": False,
            }
    result = _scoped_clarify(
        store, state, session_id, {
             **{key: value for key, value in data.items() if key not in ("terms", "rationale")},
             "decision_scope": "PROJECT",
             "decision_phase": "propose" if phase == "preview" else "record",
         }, opencode_observed, constitution=(terms, rationale), constitution_tool=True,
    )
    if phase == "apply":
        saved = store.load()
        assert saved is not None
        committed = _constitution_history(store, saved)
        result.update(
            constitution=committed[-1], constitution_version=constitution_version(committed),
            constitution_changed=True,
        )
    return result


def _adopt(
    store: ContinuityPersistence, state: ContinuityStateData, expected_revision: int | None,
    session_id: str, data: dict[str, object], opencode_observed: bool,
) -> dict[str, object]:
    if state["pending"] is not None:
        raise ContinuityError("RECOVERY_REQUIRED", "inspect status and resume the existing publication before adopting")
    phase = data.get("decision_phase")
    result: dict[str, object] = {"mode": "COMPOSED", "revision": state["revision"]}
    if phase in ("discover", "source"):
        _keys(data, {"decision_phase", "adoption"})
        selection = adoption.fields(
            data.get("adoption", {}),
            {"sources", "snapshot_id", "source_id", "offset"} if phase == "source" else set(),
            {"sources"} if phase == "discover" else None,
        )
        if expected_revision is not None or phase == "source":
            _expect_revision(expected_revision, state["revision"])
        snapshot, originals = adoption.observe(store.root, store.repository_id, selection.get("sources", []))
        if phase == "discover":
            governance = _constitution_history(store, state)
            return {
                **result, "adoption_inventory": snapshot,
                "current_authority": {
                    "status": "COMPOSED" if store.load() is not None else "UNINITIALIZED",
                    "constitution_id": governance[-1]["id"] if governance else None,
                    "feature_count": len(state["features"]),
                },
            }
        if selection["snapshot_id"] != snapshot["id"]:
            raise ContinuityError("ADOPTION_SOURCE_DRIFT", "refresh discovery before retrieving source bytes")
        return {**result, "adoption_source": adoption.source_page(originals, selection["source_id"], selection["offset"])}

    admitted = next((item for item in state.get("decision_admissions", []) if "adoption_digest" in item), None)
    if phase in ("history", "impact"):
        _keys(data, {"decision_phase", "adoption"})
        _expect_revision(expected_revision, state["revision"])
        if admitted is None:
            return {**result, "adoption": None}
        history, originals = adoption.read_archive(_adoption_archive(store, admitted))
        if phase == "impact":
            entry = adoption.fields(data.get("adoption"), {"paths"})
            return {**result, "adoption_impact": _adoption_impact(store, state, history, adoption.impact_paths(entry["paths"]))}
        entry = adoption.fields(data.get("adoption", {}), set(), {"view", "offset", "source_id"})
        offset = entry.get("offset", 0)
        view = entry.get("view", "summary")
        if type(offset) is not int or offset < 0 or (
            ("source_id" in entry) != (view == "source")
        ):
            raise ContinuityError("INVALID_REQUEST", "adoption history requires an exact view and offset")
        if view == "source":
            return {**result, "adoption_source": adoption.source_page(originals, entry["source_id"], offset)}
        inventory = cast(dict[str, object], history["snapshot"])
        if view == "summary" and offset == 0:
            return {**result, "adoption_history": {
                **{key: value for key, value in history.items() if key not in ("snapshot", "gaps", "mappings")},
                "snapshot": {key: value for key, value in inventory.items() if key != "sources"},
                "counts": {
                    "sources": len(cast(list[object], inventory["sources"])),
                    "gaps": len(cast(list[object], history["gaps"])),
                    "mappings": len(cast(list[object], history["mappings"])),
                },
                "adoption_decision_id": admitted["id"],
                "current_constitution_id": _constitution_history(store, state)[-1]["id"],
            }}
        if view not in ("sources", "mappings", "gaps"):
            raise ContinuityError("INVALID_REQUEST", "unsupported adoption history view")
        records = cast(list[object], inventory["sources"] if view == "sources" else history[view])
        if offset > len(records):
            raise ContinuityError("INVALID_REQUEST", "adoption history offset is past the end")
        return {**result, "adoption_history": {
            "view": view, "items": records[offset:offset + 1], "total": len(records),
            "next_offset": offset + 1 if offset + 1 < len(records) else None,
        }}

    if phase not in ("propose", "record", "recover_admission"):
        raise ContinuityError("INVALID_REQUEST", "adopt requires discover, source, propose, record, history, or impact")
    allowed = {"decision_phase", "decision_issuance", "adoption", "terms", "rationale"}
    _keys(data, allowed if phase == "propose" else allowed | {"decision_observation"})
    revision = state["revision"] if phase == "propose" else 0
    _expect_revision(expected_revision, revision)
    if phase == "recover_admission" and admitted is None:
        raise ContinuityError("ADOPTION_NOT_ADMITTED", "no completed adoption admission can be recovered")
    if admitted is not None and phase in ("record", "recover_admission"):
        return _recover_adoption_admission(store, state, session_id, data, admitted)
    store.check_adoption_paths()
    store.check_documents(state)
    if admitted is None:
        if store.load() is not None:
            raise ContinuityError("ADOPTION_EXISTING_AUTHORITY", "adoption initializes only a fresh Composed ledger; do not replace current governance or work")
        for relative in (PROJECT_ADOPTION_PATH, PROJECT_CONSTITUTION_PATH, PROJECT_DECISIONS_PATH):
            _check_project_path_claim(store, state, relative, include_historical=True)
    selection = adoption.fields(data.get("adoption"), {"sources", "snapshot_id", "mappings", "gaps", "limitations"})
    terms, rationale = constitution_terms(data.get("terms"), data.get("rationale"))
    snapshot, originals = adoption.observe(store.root, store.repository_id, selection["sources"])
    if selection["snapshot_id"] != snapshot["id"]:
        raise ContinuityError("ADOPTION_SOURCE_DRIFT", "refresh the exact inventory and evaluate the changed snapshot")
    history = adoption.material(snapshot, originals, selection, terms, rationale)
    archive = adoption.encode({**history, "originals": originals})
    material = _adoption_proposal_material(history, sha256(archive).hexdigest())
    if admitted is not None:
        if material["archive_sha256"] != admitted["adoption_digest"]:
            raise ContinuityError("ADOPTION_ALREADY_RECORDED", "the historical import is immutable; use AC7 for an explicit current governance amendment")
        return {**result, "status": "ALREADY_ADOPTED", "recorded_decision_id": admitted["id"]}
    return _scoped_clarify(
        store, state, session_id, {
            **{key: value for key, value in data.items() if key not in ("terms", "rationale", "adoption")},
            "decision_scope": "PROJECT",
        }, opencode_observed, constitution=(terms, rationale), adoption_publication=(material, archive),
    )


def _adoption_proposal_material(history: dict[str, object], digest: str) -> dict[str, object]:
    preview = {key: value for key, value in history.items() if key not in ("terms", "rationale")}
    if len(adoption.encode(preview)) > 8192:
        raise ContinuityError("LIMIT_EXCEEDED", "narrow adoption proposal metadata to 8 KiB without shortening original evidence")
    return {"history": preview, "archive_sha256": digest, "authority_before": "UNINITIALIZED"}


def _recover_adoption_admission(
    store: ContinuityPersistence, state: ContinuityStateData, session_id: str,
    data: dict[str, object], admitted: ContinuityDecisionAdmission,
) -> dict[str, object]:
    """Confirm only the exact admission at its completed revision, without re-reading original sources."""
    _expect_revision(admitted["revision"], state["revision"])
    store.check_documents(state)
    history, originals = adoption.read_archive(_adoption_archive(store, admitted))
    selection = adoption.fields(data.get("adoption"), {"sources", "snapshot_id", "mappings", "gaps", "limitations"})
    terms, rationale = constitution_terms(data.get("terms"), data.get("rationale"))
    snapshot = cast(dict[str, object], history["snapshot"])
    sources = [row["selector"] for row in cast(list[dict[str, object]], snapshot["sources"])]
    if (
        selection["snapshot_id"] != snapshot["id"]
        or adoption.selectors(selection["sources"]) != sources
        or adoption.material(snapshot, originals, selection, terms, rationale) != history
    ):
        raise ContinuityError("ADOPTION_ALREADY_RECORDED", "the request does not match the completed adoption")
    digest = admitted.get("adoption_digest")
    issuance = admitted.get("adoption_issuance")
    if digest is None or issuance is None:
        raise ContinuityError("CORRUPT_CONTINUITY", "adoption history requires the first observed Constitution admission")
    material = _adoption_proposal_material(history, digest)
    proposal = _constitution_proposal(0, None, None, terms, rationale, material)
    binding = _decision_binding(proposal, state, session_id, data.get("decision_issuance"))
    observation = data.get("decision_observation")
    if (
        data.get("decision_phase") == "recover_admission"
        and type(observation) is dict and set(observation) == {"message_id"}
    ):
        message_id = _text(observation["message_id"], "decision message identity", maximum=256)
    else:
        message_id = _decision_observation_message(observation, binding)
    if (
        admitted["session_id"] != session_id or admitted["message_id"] != message_id
        or issuance != data.get("decision_issuance")
    ):
        raise ContinuityError("DECISION_AGREEMENT_REPLAY", "only the original adoption admission can be recovered")
    result: dict[str, object] = {
        "mode": "COMPOSED", "revision": state["revision"], "status": "ALREADY_ADOPTED",
        "recorded_decision_id": admitted["id"],
    }
    if data.get("decision_phase") == "recover_admission":
        result["decision_proposal"] = {**proposal, "binding": binding}
    return result


def _adoption_archive(store: ContinuityPersistence, admission: ContinuityDecisionAdmission) -> bytes:
    archive = store.read_document_bytes(PROJECT_ADOPTION_PATH)
    if archive is None or sha256(archive).hexdigest() != admission.get("adoption_digest"):
        raise ContinuityError("DOCUMENT_DIVERGED", "restore the exact admitted adoption history")
    return archive


def _adoption_impact(
    store: ContinuityPersistence, state: ContinuityStateData, history: dict[str, object], paths: set[str],
) -> list[dict[str, object]]:
    records = admitted_project_decisions(store.read_document_bytes(PROJECT_DECISIONS_PATH), state)
    admissions = state.get("decision_admissions", [])
    superseded = {item["supersedes"] for item in admissions}
    result: list[dict[str, object]] = []
    for gap in cast(list[dict[str, object]], history["gaps"]):
        gap_paths = cast(list[str], gap["paths"])
        if not (paths & {adoption.path_key(path) for path in gap_paths}):
            continue
        status = cast(list[dict[str, object]], gap["assessments"])[-1]["status"]
        question = f"Adoption gap {gap['id']}"
        decision = next((
            item["id"] for item in reversed(admissions)
            if item["id"] not in superseded and item["source"] == "OPENCODE_SESSION_CONTEXT"
            and item["id"] in records and records[item["id"]]["question"] == question
        ), None)
        result.append({
            "gap_id": gap["id"], "question": gap["question"], "status": status,
            "paths": gap_paths,
            "decision_question": question, "current_decision_id": decision,
            "hold_if_material": status != "DOCUMENTED" and decision is None,
        })
    return result


def _is_gap_decision(data: dict[str, object]) -> bool:
    question = data.get("question")
    return (
        data.get("decision_phase") in ("propose", "record")
        and data.get("decision_scope") == "PROJECT" and "feature_id" not in data
        and isinstance(question, str) and re.fullmatch(r"Adoption gap GAP-[0-9a-f]{64}", question) is not None
    )


def _check_constitution_review(
    store: ContinuityPersistence, state: ContinuityStateData, data: dict[str, object],
    *, gap_decision: bool = False,
) -> dict[str, object]:
    history = _constitution_history(store, state)
    if not history and "constitution_review" not in data:
        return data
    review = data.get("constitution_review")
    if type(review) is not dict or set(review) != {"id", "status"} or review["status"] not in ("COMPATIBLE", "CONFLICT"):
        raise ContinuityError("CONSTITUTION_REVIEW_REQUIRED", "consult the current Constitution and assess the exact requested effect")
    if not history or review["id"] != history[-1]["id"]:
        raise ContinuityError("STALE_CONSTITUTION", "consult the current Constitution before revalidating this effect")
    if review["status"] == "CONFLICT":
        raise ContinuityError("CONSTITUTION_CONFLICT", "hold the effect; amend explicitly or replan and revalidate under the current Constitution")
    if gap_decision:
        # Only scoped clarification can take this branch; it validates the exact gap and declared paths.
        return {key: value for key, value in data.items() if key != "constitution_review"}
    if adopted := next((item for item in state.get("decision_admissions", []) if "adoption_digest" in item), None):
        inferred: set[str] = set()
        for field in ("criteria", "criterion_bindings"):
            criteria = data.get(field)
            if type(criteria) is list:
                inferred.update(
                    adoption.path_key(item["check_target"]) for item in criteria
                    if type(item) is dict and item.get("check_kind") == "artifact-present"
                    and isinstance(item.get("check_target"), str)
                )
        explicit = adoption.impact_paths(data["adoption_paths"]) if "adoption_paths" in data else set()
        if inferred or explicit:
            adoption_history, _ = adoption.read_archive(_adoption_archive(store, adopted))
            hits = _adoption_impact(store, state, adoption_history, inferred | explicit)
            if held := [str(hit["gap_id"]) for hit in hits if hit["hold_if_material"]]:
                raise ContinuityError("ADOPTION_GAP_REVIEW_REQUIRED", "inspect relevant gaps with adopt impact: " + ", ".join(held))
    return {key: value for key, value in data.items() if key not in ("constitution_review", "adoption_paths")}


def _constitution_proposal(
    revision: int, supersedes: object, active_task_id: str | None,
    terms: ContinuityConstitution, rationale: str | None, adoption_material: dict[str, object] | None,
) -> dict[str, object]:
    return {
        "decision_scope": "PROJECT", "feature_id": None, "supersedes": supersedes,
        "basis_revision": revision, "kind": "CONSTITUTION", "terms": terms,
        **({"rationale": rationale} if rationale is not None else {}),
        "active_task_id": active_task_id,
        **({"adoption": adoption_material} if adoption_material is not None else {}),
    }


def _decision_binding(
    proposal: dict[str, object], state: ContinuityStateData, session_id: str, issuance: object,
) -> str:
    return _digest({
        **proposal, "repository_id": state["repository_id"], "session_id": session_id,
        **({"decision_issuance": issuance} if issuance is not None else {}),
    })


def _decision_observation_message(observation: object, binding: str) -> str:
    if (
        type(observation) is not dict or set(observation) != {"binding", "message_id"}
        or observation.get("binding") != binding
    ):
        raise ContinuityError(
            "DECISION_AGREEMENT_REQUIRED",
            "recording requires attribution to the exact current decision",
        )
    return _text(observation["message_id"], "decision message_id", maximum=256)


def _scoped_clarify(
    store: ContinuityPersistence, state: ContinuityStateData, session_id: str,
    data: dict[str, object], opencode_observed: bool,
    *, constitution: tuple[ContinuityConstitution, str | None] | None = None,
    adoption_publication: tuple[dict[str, object], bytes] | None = None,
    constitution_tool: bool = False,
) -> dict[str, object]:
    phase = data.get("decision_phase")
    if phase not in ("propose", "record"):
        raise ContinuityError("INVALID_REQUEST", "scoped clarify requires decision_phase propose or record")
    fields = {"decision_phase", "decision_scope", "feature_id", "question", "decision", "supersedes",
              "decision_issuance"}
    if _is_gap_decision(data):
        fields.add("adoption_paths")
    _keys(data, fields if phase == "propose" else fields | {"decision_observation"})
    issuance = data.get("decision_issuance")
    if "decision_issuance" in data and (
        not isinstance(issuance, str) or not re.fullmatch(r"[0-9a-f]{64}", issuance)
        or (phase == "record" and not opencode_observed)
    ):
        raise ContinuityError("INVALID_REQUEST", "issued decision recording requires the OpenCode observation route")
    scope = data.get("decision_scope")
    feature: ContinuityFeatureDocument | None = None
    feature_id: str | None = None
    if scope == "PROJECT" and "feature_id" not in data:
        relative = PROJECT_DECISIONS_PATH
    elif scope == "FEATURE":
        requested_feature = data.get("feature_id")
        if "feature_id" in data and (not isinstance(requested_feature, str) or not requested_feature):
            raise ContinuityError("FEATURE_REQUIRED", "feature_id must be an exact Feature ID")
        feature_id = _selected_feature(state, session_id, requested_feature)
        entry = state["features"][feature_id]
        if entry["status"] == "CLOSED":
            raise ContinuityError("REOPEN_INTENT_REQUIRED", "scoped clarify cannot change a closed Feature")
        relative = f"specs/{entry['directory']}/decisions.md"
        feature = _read_feature(store.root, state, feature_id)
    else:
        raise ContinuityError("INVALID_REQUEST", "decision_scope must be PROJECT (no feature_id) or FEATURE")

    content = store.read_document_bytes(relative)
    if relative not in state["documents"] and content is not None:
        raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} already exists and is not Core-owned")
    project_owned = PROJECT_DECISIONS_PATH in state["documents"]
    project_content = content if feature_id is None else None
    if feature_id is not None and project_owned:
        project_content = store.read_document_bytes(PROJECT_DECISIONS_PATH)
    project_records = admitted_project_decisions(project_content, state)
    if feature_id is None:
        if not project_owned:
            _check_project_path_claim(
                store, state, PROJECT_DECISIONS_PATH, include_historical=constitution is not None,
            )
        decisions = list(project_records.values())
    else:
        decisions = _read_decisions(store.root, state, feature_id)
    if len(decisions) >= _MAX_DECISIONS:
        raise ContinuityError("LIMIT_EXCEEDED", "decision history limit is exceeded")
    history = state.get("decision_admissions", [])
    supersedes = data.get("supersedes")
    if supersedes is not None and (
        not isinstance(supersedes, str)
        or not any(
            item["id"] == supersedes and item["feature_id"] == feature_id
            and (item.get("kind") == "CONSTITUTION") == (constitution is not None)
            for item in history
        )
        or any(item["supersedes"] == supersedes for item in history)
    ):
        raise ContinuityError("INVALID_DECISION_REFERENCE", "supersedes must identify an active scoped decision here")

    gap_paths: list[str] | None = None
    if constitution is None:
        question = _text(data.get("question"), "question", maximum=2048).strip()
        decision = _text(data.get("decision"), "decision", maximum=2048).strip()
        if feature_id is None and question.casefold() == CONSTITUTION_QUESTION.casefold():
            raise ContinuityError("INVALID_REQUEST", "use the typed Constitution operation for this project decision")
        if (
            any(value.splitlines() != [value] or "<!-- evospec-" in value for value in (question, decision))
            or re.match(r"^#{1,3} ", decision)
        ):
            raise ContinuityError("INVALID_REQUEST", "scoped decision text must not contain Markdown record structure")
        if feature_id is None and isinstance(supersedes, str):
            predecessor = project_records[supersedes]["question"]
            if predecessor.casefold().startswith("adoption gap ") and question != predecessor:
                raise ContinuityError("INVALID_DECISION_REFERENCE", "an active gap rule may only be superseded on the same exact gap")
        if feature_id is None and question.casefold().startswith("adoption gap "):
            if not _is_gap_decision(data):
                raise ContinuityError("INVALID_DECISION_REFERENCE", "use the exact decision question from adopt impact")
            adopted = next((item for item in history if "adoption_digest" in item), None)
            if adopted is None:
                raise ContinuityError("INVALID_DECISION_REFERENCE", "there is no adopted history")
            archived, _ = adoption.read_archive(_adoption_archive(store, adopted))
            gap = next((
                item for item in cast(list[dict[str, object]], archived["gaps"])
                if question == f"Adoption gap {item['id']}"
            ), None)
            if gap is None:
                raise ContinuityError("INVALID_DECISION_REFERENCE", "use the exact decision question from adopt impact")
            gap_paths = cast(list[str], gap["paths"])
            if set(adoption.relevance_paths(data.get("adoption_paths"))) != set(gap_paths):
                raise ContinuityError("INVALID_DECISION_REFERENCE", "disclose the complete canonical path set for this exact gap")
            replaced = {item["supersedes"] for item in history}
            previous = next((old["id"] for old in decisions if old["question"] == question and old["id"] not in replaced), None)
            if supersedes != previous:
                raise ContinuityError("INVALID_DECISION_REFERENCE", "supersede the exact active future rule for this gap")
            if phase == "record" and (not opencode_observed or issuance is None):
                raise ContinuityError("DECISION_AGREEMENT_REQUIRED", "a future rule for a historical gap requires an observed, issued scoped decision")
    else:
        question, decision = CONSTITUTION_QUESTION, constitution_decision(*constitution)
    proposal: dict[str, object] = {
        "decision_scope": scope, "feature_id": feature_id,
        "supersedes": supersedes,
        "basis_revision": state["revision"],
    }
    if constitution is None:
        proposal.update(question=question, decision=decision)
        if gap_paths is not None:
            proposal["adoption_paths"] = gap_paths
    else:
        execution = state["execution"]
        proposal = _constitution_proposal(
            state["revision"], supersedes, None if execution is None else execution["task_id"],
            *constitution, None if adoption_publication is None else adoption_publication[0],
        )
    binding = _decision_binding(proposal, state, session_id, issuance)
    if phase == "propose":
        return {
            "mode": "COMPOSED", "revision": state["revision"],
            "decision_proposal": {**proposal, "binding": binding},
        }
    message_id = _decision_observation_message(data.get("decision_observation"), binding)
    source = (
        "OPENCODE_TOOL_PERMISSION" if constitution_tool
        else "OPENCODE_SESSION_CONTEXT" if opencode_observed else "CALLER_SUPPLIED"
    )
    if any(
        (item["source"], item["session_id"], item["message_id"]) == (source, session_id, message_id)
        for item in history
    ):
        raise ContinuityError("DECISION_AGREEMENT_REPLAY", "that decision observation was already consumed")

    candidate = _copy_state(state)
    record: ContinuityDecisionDocument = {
        "id": _new_id("D", candidate, {item["id"] for item in decisions}),
        "question": question, "decision": decision,
    }
    admission: ContinuityDecisionAdmission = {
        "id": record["id"], "feature_id": feature_id, "supersedes": supersedes,
        "content_digest": _digest(record), "source": source,
        "message_id": message_id, "session_id": session_id, "revision": state["revision"] + 1,
    }
    if constitution is not None:
        admission["kind"] = "CONSTITUTION"
    if adoption_publication is not None:
        adoption_bytes = adoption_publication[1]
        admission["adoption_digest"] = sha256(adoption_bytes).hexdigest()
        admission["adoption_issuance"] = cast(str, issuance)
    candidate.setdefault("decision_admissions", []).append(admission)
    if feature_id is not None and feature is not None:
        writes = _render_decision_write(store.root, candidate, feature_id, [*decisions, record], feature)
        parsed = _parse_document_content(writes[relative][0], relative, "decisions", feature_id)["decisions"]
    else:
        writes = _write_project_decision(project_content, candidate, record)
        parsed = _read_project_decisions(writes[relative][0])
    if parsed != [*decisions, record]:
        raise ContinuityError("DOCUMENT_DIVERGED", "scoped clarification would not preserve exact decision history")
    if constitution is not None:
        writes[PROJECT_CONSTITUTION_PATH] = (
            constitution_publication(record["id"], constitution[0]),
            state["documents"].get(PROJECT_CONSTITUTION_PATH),
        )
    if adoption_publication is not None:
        archive = adoption_publication[1]
        writes[PROJECT_ADOPTION_PATH] = (archive, None)

        def adoption_guard() -> None:
            adoption.verify_snapshot(store.root, store.repository_id, archive)
            if store.load() is not None:
                raise ContinuityError("ADOPTION_EXISTING_AUTHORITY", "the target continuity ledger appeared after preflight")
            for path in writes:
                _check_project_path_claim(store, state, path, include_historical=True)

        return _publish_mutation(
            store, state, candidate, writes, session_id, decision_id=record["id"],
            commit_guard=adoption_guard,
        )
    return _publish_mutation(store, state, candidate, writes, session_id, decision_id=record["id"])


def _project_path_artifact(kind: str, target: str, relative: str) -> bool:
    if kind != "artifact-present":
        return False
    path = target.casefold()
    return path == relative or path.startswith(relative + "/")


def _managed_project_artifact(state: ContinuityStateData, kind: str, target: str) -> bool:
    return any(
        relative in state["documents"] and _project_path_artifact(kind, target, relative)
        for relative in (PROJECT_DECISIONS_PATH, PROJECT_CONSTITUTION_PATH, PROJECT_ADOPTION_PATH)
    )


def _check_project_path_claim(
    store: ContinuityPersistence, state: ContinuityStateData, relative: str, *, include_historical: bool,
) -> None:
    if store.read_document_bytes(relative) is not None:
        raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} already exists and is not Core-owned")
    if any(
        _project_path_artifact(criterion["check_kind"], criterion["check_target"], relative)
        for owner in state["features"]
        for criterion in _read_feature(store.root, state, owner)["criteria"]
    ) or include_historical and any(
        _project_path_artifact(check["check_kind"], check["check_target"], relative)
        for check in state["checks"]
    ):
        raise ContinuityError("DECISION_PATH_IN_USE", f"{relative} is a current or recorded artifact target")


def _specify(
    root: Path, store: ContinuityPersistence,
    session_id: str, data: dict[str, object],
) -> dict[str, object]:
    _keys(data, {"title", "outcome", "criteria", "increments", "tasks", "plan"})
    state = _empty_state(root)
    record, task_records = _new_feature(data, "FEATURE", state)
    folder, _ = _new_directory(root, record["title"])
    feature_id = record["id"]
    plan = _text(
        data.get("plan", ""), "plan", maximum=16_384,
        multiline=True, allow_empty=True,
    )
    docs = _initial_documents(record, task_records, plan)
    feature_state: ContinuityFeatureIndex = {
        "directory": folder, "status": "OPEN", "cycle": 1,
    }
    state["features"] = {feature_id: feature_state}
    state["default_feature_id"] = feature_id
    state["session_features"] = {session_id: feature_id}
    state["task_states"] = {task["id"]: {"attempts": 0} for task in task_records}
    state["revision"] = 1
    writes = _writes_for_feature(root, state, feature_id, docs, initial=True)
    writes.update(_index_write(root, state, new_feature=(feature_id, folder, record["title"])))
    _refresh_document_metadata(state, writes)
    store.commit(_empty_state(root), state, writes)
    recovered = store.load()
    assert recovered is not None
    return _project(store, recovered, session_id)


def _mutate(
    store: ContinuityPersistence, state: ContinuityStateData, operation: str,
    session_id: str, data: dict[str, object],
    *, observed_message_id: str | None = None,
) -> dict[str, object]:
    root = store.root
    if operation == "status":
        _keys(data, set())
        return _project(store, state, session_id)
    if operation == "reconcile":
        return _reconcile_documents(store, state, session_id, data)
    if operation == "upgrade_markdown":
        return _upgrade_markdown(store, state, session_id, data)
    if (operation == "tasks" and not data) or (operation == "use" and not data):
        return _project(store, state, session_id)

    if operation == "reopen":
        feature_id = data.get("feature_id")
        if not isinstance(feature_id, str) or not feature_id.strip():
            raise ContinuityError(
                "FEATURE_REQUIRED", "reopen requires an explicit Feature ID",
            )

    if operation == "specify":
        _keys(data, {"title", "outcome", "criteria", "increments", "tasks", "plan"})
        if len(state["features"]) >= _MAX_FEATURES:
            raise ContinuityError("LIMIT_EXCEEDED", "project Feature limit is exceeded")
        candidate = _copy_state(state)
        record, task_records = _new_feature(data, "FEATURE", candidate)
        folder, _ordinal = _new_directory(root, record["title"])
        candidate["features"][record["id"]] = {
            "directory": folder, "status": "OPEN", "cycle": 1,
        }
        candidate["default_feature_id"] = record["id"]
        candidate["session_features"][session_id] = record["id"]
        for task in task_records:
            candidate["task_states"][task["id"]] = {"attempts": 0}
        plan = _text(
            data.get("plan", ""), "plan", maximum=16_384,
            multiline=True, allow_empty=True,
        )
        docs = _initial_documents(record, task_records, plan)
        writes = _writes_for_feature(root, candidate, record["id"], docs, initial=True)
        writes.update(_index_write(
            root, candidate, new_feature=(record["id"], folder, record["title"]),
        ))
        return _publish_mutation(store, state, candidate, writes, session_id)

    if operation == "change" and data.get("feature_id") is None:
        _keys(data, {"title", "outcome", "criteria", "task_title", "task_description"})
        criteria_value = data.get("criteria")
        record, task_records = _new_feature({
            "title": data.get("title"),
            "outcome": data.get("outcome"),
            "criteria": criteria_value,
            "increments": [],
            "tasks": [{
                "title": data.get("task_title"),
                "description": data.get("task_description", ""),
                "criteria": list(range(len(criteria_value)))
                if type(criteria_value) is list else [],
            }],
            "plan": "",
        }, "CORRECTION", state)
        folder, _ = _new_directory(root, record["title"])
        candidate = _copy_state(state)
        if len(candidate["features"]) >= _MAX_FEATURES:
            raise ContinuityError("LIMIT_EXCEEDED", "project Feature limit is exceeded")
        candidate["features"][record["id"]] = {
            "directory": folder, "status": "OPEN", "cycle": 1,
        }
        candidate["default_feature_id"] = record["id"]
        candidate["session_features"][session_id] = record["id"]
        for task in task_records:
            candidate["task_states"][task["id"]] = {"attempts": 0}
        docs = _initial_documents(record, task_records, "")
        writes = _writes_for_feature(root, candidate, record["id"], docs, initial=True)
        writes.update(_index_write(root, candidate, new_feature=(record["id"], folder, record["title"])))
        return _publish_mutation(store, state, candidate, writes, session_id)

    if operation == "accept":
        _keys(data, {"feature_id", "reason", "mandate_id"})
        if not isinstance(data.get("feature_id"), str) or not data["feature_id"]:
            raise ContinuityError(
                "FEATURE_REQUIRED", "accept requires an explicit Feature ID",
            )
    if operation == "use" and "feature_selector" in data:
        projection = _project(store, state, session_id)
        if "status" in projection:
            return projection
        matched = _match_feature(cast(list[dict[str, object]], projection["features"]), data["feature_selector"])
        feature_id = cast(str, matched["id"])
        if "feature_id" in data and data["feature_id"] != feature_id:
            raise ContinuityError("STALE_REVISION", "the Feature selection no longer matches")
    else:
        feature_id = _selected_feature(state, session_id, data.get("feature_id"))
    if operation == "resume" and set(data) <= {"feature_id"} and state["features"][feature_id]["status"] == "CLOSED":
        return _project(store, state, session_id)
    if observed_message_id is not None:
        identity = (session_id, observed_message_id)
        if operation == "review_decision":
            used = any(
                (record["session_id"], record.get("observed_message_id")) == identity
                for record in state.get("review_decisions", [])
            )
        else:
            used = any(
                (record["session_id"], record.get("observed_message_id")) == identity
                for record in state["closures"]
            ) or any(
                (record["session_id"], record.get("observed_message_id")) == identity
                and (operation == "accept" or record["id"] != data.get("acceptance_id"))
                for record in state.get("acceptances", [])
            )
        if used:
            raise ContinuityError("DECISION_AGREEMENT_REPLAY", "the user request already admitted a decision")
    if operation == "resume" and state["execution"] is not None:
        owner = _execution_feature(root, state)
        if data.get("feature_id") is not None and data["feature_id"] != owner:
            raise ContinuityError("TASK_MISMATCH", "resume must target the Feature owning the checkpointed Task")
        feature_id = owner
    feature = _read_feature(root, state, feature_id)
    tasks = _read_tasks(root, state, feature_id)
    decisions = _read_decisions(root, state, feature_id)
    candidate = _copy_state(state)
    writes: dict[str, tuple[bytes, str | None]] = {}
    commit_guard: Callable[[], None] | None = None

    if operation == "use":
        _keys(data, {"feature_id", "feature_selector", "scope"})
        scope = data.get("scope", "session")
        if scope not in ("session", "worktree"):
            raise ContinuityError("INVALID_REQUEST", "selection scope must be session or worktree")
        if scope == "worktree":
            if candidate["default_feature_id"] != feature_id:
                candidate["default_feature_id"] = feature_id
                writes.update(_index_write(root, candidate))
        else:
            candidate["session_features"][session_id] = feature_id

    elif (
        candidate["features"][feature_id]["status"] == "CLOSED"
        and operation not in ("reopen", "close")
        and not (
            operation == "implement"
            and data.get("phase", "queue") == "queue"
            and data.get("task_id") is None
        )
    ):
        raise ContinuityError(
            "REOPEN_INTENT_REQUIRED",
            "reopen a closed Feature explicitly with a reason before semantic changes; "
            "closure history is retained",
        )

    elif operation == "clarify":
        _keys(data, {"feature_id", "question", "decision"})
        question = _text(data.get("question"), "question", maximum=2048)
        answer = _text(data.get("decision"), "decision", maximum=2048)
        if len(decisions) >= _MAX_DECISIONS:
            raise ContinuityError("LIMIT_EXCEEDED", "decision history limit is exceeded")
        decisions.append({"id": _new_id("D", candidate, {item["id"] for item in decisions}), "question": question, "decision": answer})
        writes.update(_render_decision_write(root, candidate, feature_id, decisions, feature))

    elif operation == "plan":
        _keys(data, {"feature_id", "plan", "criterion_bindings"})
        if "criterion_bindings" in data:
            if candidate["execution"] is not None:
                raise ContinuityError("EXECUTION_BUSY", "reconcile the current Task before binding verification")
            _bind_criteria(feature["criteria"], data["criterion_bindings"], state)
            writes.update(_render_spec_write(root, candidate, feature_id, feature))
        if "plan" in data or "criterion_bindings" not in data:
            plan = _text(data.get("plan"), "plan", maximum=16_384, multiline=True)
            writes.update(_render_plan_write(root, candidate, feature_id, feature, plan))

    elif operation in ("tasks", "converge"):
        if operation == "converge":
            _keys(data, {"feature_id", "task_title", "task_description", "increment_id", "criteria_ids", "mandate_id"})
            if "criteria_ids" not in data:
                raise ContinuityError("INVALID_REQUEST", "convergence must name the exact criteria that need correction")
            if candidate["execution"] is not None or feature_id in candidate["paused_features"]:
                raise ContinuityError("EXECUTION_BUSY", "resume or reconcile existing work before adding a correction")
        _keys(data, {
            "feature_id", "task_title", "task_description", "increment_id",
            "criteria_ids", "depends_on", "mandate_id", "task_event",
            "task_id", "reason", "evidence_ref",
        })
        if "task_title" not in data and "task_event" not in data:
            if operation == "converge":
                raise ContinuityError("INVALID_REQUEST", "convergence needs a bounded correction Task")
            return _project(store, state, session_id)
        mandate = _validate_mandate_request(
            candidate, feature_id, data, feature, tasks,
        )
        if "task_event" in data:
            if candidate["execution"] is not None:
                raise ContinuityError(
                    "EXECUTION_BUSY", "reconcile the checkpointed Task before changing Task status",
                )
            if mandate is None:
                raise ContinuityError(
                    "MANDATE_REQUIRED", "Task lifecycle events require an active implementation mandate",
                )
            task = _by_id(tasks, data.get("task_id"), "T", "task_id")
            if not _mandate_allows_task(mandate, task):
                raise ContinuityError(
                    "MANDATE_SCOPE", "Task is outside the active implementation mandate",
                )
            event_kind = data.get("task_event")
            if event_kind not in ("BLOCKED", "CANCELED", "REOPENED"):
                raise ContinuityError(
                    "INVALID_REQUEST", "task_event must be BLOCKED, CANCELED, or REOPENED",
                )
            reason = _text(data.get("reason"), "reason", maximum=2048)
            evidence_ref = _text(data.get("evidence_ref"), "evidence_ref", maximum=2048)
            try:
                current_snapshot = _continuity_input_scope(root, state)
            except ContinuityError:
                current_snapshot = None
            task_view = _continuity_task_view(task)
            task_status = continuity_task_status(
                _continuity_state_view(state, current_snapshot),
                _continuity_feature_view(feature, state, tasks), task_view,
                tuple(_continuity_task_view(item) for item in tasks),
            )
            previous_event = next((
                item for item in reversed(candidate.get("task_events", []))
                if item["task_id"] == task["id"]
            ), None)
            if event_kind == "REOPENED":
                if task_status not in ("BLOCKED", "CANCELED", "REPORTED", "COMPLETED"):
                    raise ContinuityError(
                        "TASK_NOT_REOPENABLE",
                        "only a blocked, canceled, reported, or completed Task can be reopened",
                    )
            elif task_status in ("BLOCKED", "CANCELED") or (
                previous_event is not None
                and previous_event["event"] == "REOPENED"
                and candidate["task_states"][task["id"]]["attempts"]
                <= previous_event["attempt_count"]
            ):
                raise ContinuityError(
                    "TASK_TRANSITION_INVALID",
                    "resolve or reopen this Task before recording another blocked/canceled result",
                )
            candidate.setdefault("task_events", []).append({
                "task_id": task["id"], "event": event_kind,
                "reason": reason, "evidence_ref": evidence_ref,
                "session_id": session_id,
                "recorded_revision": state["revision"] + 1,
                "attempt_count": candidate["task_states"][task["id"]]["attempts"],
            })
            writes.update(_render_task_write(root, candidate, feature_id, tasks, feature))
        else:
            title = _text(data.get("task_title"), "task_title", maximum=2048)
            description = _text(data.get("task_description", ""), "task_description", maximum=4096, multiline=True, allow_empty=True)
            criteria_ids = _id_list(data.get("criteria_ids"), "criteria_ids", "C", _criterion_ids(feature))
            if not criteria_ids:
                raise ContinuityError("INVALID_REQUEST", "a Task must be linked to at least one current criterion")
            increment_id = data.get("increment_id")
            increments = feature["increments"]
            if increment_id is not None and increment_id not in {item["id"] for item in increments}:
                raise ContinuityError("INVALID_REQUEST", "increment_id is not part of the selected Feature")
            assert increment_id is None or isinstance(increment_id, str)
            depends_on = _id_list(data.get("depends_on", []), "depends_on", "T", {item["id"] for item in tasks})
            if len(tasks) >= _MAX_TASKS:
                raise ContinuityError("LIMIT_EXCEEDED", "Feature Task limit is exceeded")
            new_task: ContinuityTaskDocument = {
                "id": _new_id("T", candidate), "title": title, "description": description,
                "increment_id": increment_id, "criteria_ids": criteria_ids,
                "depends_on": depends_on,
            }
            if mandate is not None and not _mandate_allows_task(mandate, new_task):
                raise ContinuityError(
                    "MANDATE_SCOPE",
                    "new Task must use only criteria and Increments bound to the active mandate",
                )
            if mandate is not None and any(
                not _mandate_allows_task(
                    mandate, _by_id(tasks, dependency, "T", "depends_on"),
                )
                for dependency in depends_on
            ):
                raise ContinuityError(
                    "MANDATE_SCOPE",
                    "new Task dependencies must remain inside the active mandate",
                )
            tasks.append(new_task)
            _record_mandate_task(mandate, new_task)
            candidate["task_states"][new_task["id"]] = {"attempts": 0}
            writes.update(_render_task_write(root, candidate, feature_id, tasks, feature))

    elif operation == "implement":
        _keys(data, {
            "feature_id", "task_id", "phase", "report", "result", "mandate_id",
            "mode", "close_feature", "replace_mandate_id", "task_ids",
            "increment_ids", "criterion_bindings",
        })
        task_id = data.get("task_id")
        phase = data.get("phase", "queue")
        if "criterion_bindings" in data and phase != "start":
            raise ContinuityError("INVALID_REQUEST", "bind verification during plan or implement start")
        if phase == "start":
            if not isinstance(data.get("feature_id"), str):
                raise ContinuityError(
                    "FEATURE_REQUIRED", "implement start requires the exact Feature ID",
                )
            if task_id is not None:
                raise ContinuityError(
                    "INVALID_REQUEST", "implement start does not accept task_id",
                )
            current_mandate = _feature_mandate(candidate, feature_id)
            mode = data.get(
                "mode",
                "PARTIAL" if (
                    current_mandate is not None
                    and current_mandate["mode"] == "PARTIAL"
                    and "task_ids" not in data
                    and "increment_ids" not in data
                ) else "ALL",
            )
            if mode not in ("ALL", "PARTIAL"):
                raise ContinuityError(
                    "INVALID_REQUEST", "implement start mode must be ALL or PARTIAL",
                )
            close_feature = data.get("close_feature", False)
            if type(close_feature) is not bool:
                raise ContinuityError("INVALID_REQUEST", "close_feature must be a boolean")
            if mode == "ALL":
                if "task_ids" in data or "increment_ids" in data:
                    raise ContinuityError(
                        "INVALID_REQUEST", "ALL mode cannot include partial task or Increment bounds",
                    )
                bound_task_ids: list[str] = []
                bound_increment_ids: list[str] = []
                if not tasks and not feature["increments"] and current_mandate is None:
                    prepared_task: ContinuityTaskDocument = {
                        "id": _new_id("T", candidate),
                        "title": feature["title"],
                        "description": feature["outcome"],
                        "increment_id": None,
                        "criteria_ids": [criterion["id"] for criterion in feature["criteria"]],
                        "depends_on": [],
                    }
                    tasks.append(prepared_task)
                    candidate["task_states"][prepared_task["id"]] = {"attempts": 0}
                    writes.update(_render_task_write(root, candidate, feature_id, tasks, feature))
                selected_tasks = tasks
                criteria_scope = feature["criteria"]
                increment_scope = feature["increments"]
                task_scope: list[ContinuityMandateTaskReference] = []
            else:
                continuing_partial = (
                    current_mandate is not None
                    and current_mandate["mode"] == "PARTIAL"
                    and mode == "PARTIAL"
                    and "task_ids" not in data
                    and "increment_ids" not in data
                )
                inherited_task_ids = (
                    current_mandate.get("task_ids", [])
                    if continuing_partial and current_mandate is not None else []
                )
                inherited_increment_ids = (
                    current_mandate.get("increment_ids", [])
                    if continuing_partial and current_mandate is not None else []
                )
                if close_feature:
                    raise ContinuityError(
                        "INVALID_REQUEST", "a partial mandate cannot request whole-Feature closure",
                    )
                bound_task_ids = _id_list(
                    data.get("task_ids", inherited_task_ids),
                    "task_ids", "T",
                    {item["id"] for item in tasks},
                )
                bound_increment_ids = _id_list(
                    data.get("increment_ids", inherited_increment_ids),
                    "increment_ids", "S",
                    {item["id"] for item in feature["increments"]},
                )
                empty_increment_ids = [
                    identity for identity in bound_increment_ids
                    if not any(
                        task["increment_id"] == identity for task in tasks
                    )
                ]
                if empty_increment_ids:
                    raise ContinuityError(
                        "PARTIAL_INCREMENT_REQUIRES_TASK",
                        "selected Increment(s) have no admitted Task: "
                        f"{', '.join(empty_increment_ids)}; plan and add a Task "
                        "under each exact Increment before starting a partial mandate",
                    )
                if (
                    "task_ids" in data and not bound_task_ids
                    or "increment_ids" in data and not bound_increment_ids
                    or not bound_task_ids and not bound_increment_ids
                ):
                    raise ContinuityError(
                        "INVALID_REQUEST", "PARTIAL mode requires nonempty task_ids and/or increment_ids",
                    )
                selected_task_ids = set(bound_task_ids)
                selected_increment_ids = set(bound_increment_ids)
                selected_tasks = [
                    task for task in tasks
                    if task["id"] in selected_task_ids
                    or task["increment_id"] in selected_increment_ids
                ]
                selected_task_ids = {task["id"] for task in selected_tasks}
                task_by_id = {task["id"]: task for task in tasks}
                covered_dependencies: set[str] = set()
                pending_dependencies = [
                    dependency
                    for task in selected_tasks
                    for dependency in task["depends_on"]
                ]
                try:
                    dependency_snapshot = _continuity_input_scope(
                        root, candidate,
                    )
                except ContinuityError:
                    dependency_snapshot = None
                dependency_state = _continuity_state_view(
                    candidate, dependency_snapshot,
                )
                dependency_feature = _continuity_feature_view(
                    feature, candidate, tasks,
                )
                dependency_task_views = tuple(
                    _continuity_task_view(item) for item in tasks
                )
                while pending_dependencies:
                    dependency = pending_dependencies.pop()
                    if dependency not in selected_task_ids:
                        dependency_task = task_by_id[dependency]
                        if continuity_task_status(
                            dependency_state,
                            dependency_feature,
                            _continuity_task_view(dependency_task),
                            dependency_task_views,
                        ) == "COMPLETED":
                            continue
                        raise ContinuityError(
                            "MANDATE_DEPENDENCY_SCOPE",
                            "partial bounds must include every transitive Task dependency "
                            "unless it is already COMPLETED",
                        )
                    if dependency not in covered_dependencies:
                        covered_dependencies.add(dependency)
                        pending_dependencies.extend(
                            task_by_id[dependency]["depends_on"]
                        )
                selected_criteria_ids = {
                    criterion_id for task in selected_tasks
                    for criterion_id in task["criteria_ids"]
                }
                if not selected_tasks:
                    selected_criteria_ids = _criterion_ids(feature)
                criteria_scope = [
                    item for item in feature["criteria"]
                    if item["id"] in selected_criteria_ids
                ]
                selected_snapshot_increment_ids = selected_increment_ids | {
                    task["increment_id"] for task in selected_tasks
                    if task["increment_id"] is not None
                }
                increment_scope = [
                    item for item in feature["increments"]
                    if item["id"] in selected_snapshot_increment_ids
                ]
                task_scope = [
                    {"id": task["id"], "digest": _digest(task)}
                    for task in selected_tasks
                ]
            if candidate["execution"] is not None:
                raise ContinuityError(
                    "EXECUTION_BUSY", "reconcile the checkpointed Task before starting a mandate",
                )
            if feature_id in candidate["paused_features"]:
                raise ContinuityError(
                    "FEATURE_PAUSED", "resume the selected Feature before starting a mandate",
                )
            if "criterion_bindings" in data:
                _bind_criteria(criteria_scope, data["criterion_bindings"], state)
                writes.update(_render_spec_write(root, candidate, feature_id, feature))
            replace_id = data.get("replace_mandate_id")
            if current_mandate is not None:
                same_bounds = (
                    current_mandate["mode"] == mode
                    and current_mandate.get("task_ids", []) == bound_task_ids
                    and current_mandate.get("increment_ids", []) == bound_increment_ids
                )
                if (
                    current_mandate["feature_id"] == feature_id
                    and _mandate_scope_matches(current_mandate, feature)
                    and _mandate_task_scope_matches(current_mandate, tasks)
                    and current_mandate["close_feature"] == close_feature
                    and same_bounds
                ):
                    if replace_id not in (None, current_mandate["id"]):
                        raise ContinuityError(
                            "MANDATE_MISMATCH",
                            "replacement must name the current mandate for this Feature",
                        )
                    return _project(store, state, session_id)
                if replace_id != current_mandate["id"]:
                    raise ContinuityError(
                        "MANDATE_ACTIVE",
                        "an active mandate can be replaced only by naming its exact ID after it is finished or stale",
                    )
                if current_mandate["feature_id"] != feature_id:
                    raise ContinuityError(
                        "FEATURE_MISMATCH", "a mandate can only be replaced for its bound Feature",
                    )
                if _pending_detour(candidate, feature_id) is not None:
                    raise ContinuityError(
                        "MANDATE_ACTIVE",
                        "resolve the pending detour before replacing its implementation mandate",
                    )
                try:
                    old_snapshot = _continuity_input_scope(root, state)
                except ContinuityError:
                    old_snapshot = None
                old_status = _implementation_projection(
                    state, current_mandate, feature, tasks, old_snapshot,
                )["status"]
                if old_status not in (
                    "FINISHED", "STALE_SCOPE", "PENDING", "REPORTED",
                ):
                    raise ContinuityError(
                        "MANDATE_ACTIVE",
                        "replace only at a no-execution, unpaused boundary with no latest failure",
                    )
            elif replace_id is not None:
                raise ContinuityError(
                    "MANDATE_MISMATCH", "there is no current mandate with that replacement ID",
                )
            current_mandates = _mutable_mandates(candidate)
            mandate_id = _new_id("D", candidate)
            new_mandate: ContinuityMandate = {
                "id": mandate_id, "feature_id": feature_id, "mode": mode,
                "criteria": [
                    {"id": item["id"], "digest": _digest(item)}
                    for item in criteria_scope
                ],
                "increments": [
                    {
                        "id": item["id"],
                        "digest": _digest({
                            "id": item["id"], "outcome": item["outcome"],
                        }),
                    }
                    for item in increment_scope
                ],
                "source_revision": state["revision"],
                "recorded_revision": state["revision"] + 1,
                "session_id": session_id, "close_feature": close_feature,
                "outcome_digest": _digest(feature["outcome"]),
            }
            if mode == "PARTIAL":
                new_mandate["task_ids"] = bound_task_ids
                new_mandate["increment_ids"] = bound_increment_ids
                new_mandate["task_scope"] = task_scope
            if current_mandate is not None:
                candidate.setdefault("mandate_history", []).append(current_mandate)
            current_mandates[feature_id] = new_mandate
            candidate["mandates"] = current_mandates
            if writes:
                return _publish_mutation(store, state, candidate, writes, session_id)
            governance_reads = _governance_read_digests(state) if PROJECT_CONSTITUTION_PATH in state["documents"] else {}
            return _publish_state_only(store, state, candidate, session_id, read_set=governance_reads)
        if phase == "queue" and task_id is None:
            _validate_mandate_request(
                candidate, feature_id, data, feature, tasks,
            )
            return _project(store, state, session_id)
        task = _by_id(tasks, task_id, "T", "task_id")
        execution = candidate["execution"]
        mandate = _validate_mandate_request(
            candidate, feature_id, data, feature, tasks,
            allow_unbound_recovery=(
                phase == "report"
                and execution is not None
                and execution["task_id"] == task["id"]
            ),
        )
        if mandate is not None and not _mandate_allows_task(mandate, task):
            raise ContinuityError(
                "MANDATE_SCOPE", "Task is outside the active implementation mandate",
            )
        if phase == "begin":
            execution = candidate["execution"]
            if execution is not None:
                raise ContinuityError(
                    "EXECUTION_BUSY",
                    "one Task attempt is already unresolved for this worktree; reconcile it before dispatch",
                )
            if feature_id in candidate["paused_features"]:
                raise ContinuityError("FEATURE_PAUSED", "resume the selected Feature before dispatch")
            try:
                input_snapshot = _continuity_input_scope(root, candidate)
            except ContinuityError:
                input_snapshot = None
            if not continuity_task_eligible(
                _continuity_state_view(candidate, input_snapshot),
                _continuity_feature_view(feature, candidate, tasks),
                tuple(_continuity_task_view(item) for item in tasks),
                _continuity_task_view(task),
            ):
                raise ContinuityError("TASK_NOT_ELIGIBLE", "Task dependencies or current checks are not complete")
            task_state = candidate["task_states"][task["id"]]
            attempt = task_state["attempts"] + 1
            task_state["attempts"] = attempt
            entry: ContinuityAttempt = {
                "task_id": task["id"], "attempt": attempt, "status": "STARTED",
                "session_id": session_id, "checkpoint": _text(
                    data.get("report", f"Attempt {attempt} checkpointed before effects"),
                    "report", maximum=2048, allow_empty=False,
                ),
                "result": None, "result_status": None, "evidence_ref": None,
                "feature_id": feature_id,
                "feature_cycle": candidate["features"][feature_id]["cycle"],
                "task_digest": _digest(task),
                "started_revision": state["revision"] + 1,
            }
            if mandate is not None:
                entry["mandate_id"] = mandate["id"]
            candidate["attempts"].append(entry)
            execution_record: ContinuityExecution = {
                "task_id": task["id"], "attempt": attempt, "session_id": session_id,
                "status": "OUTCOME_UNKNOWN",
            }
            candidate["execution"] = execution_record
            writes.update(_render_task_write(root, candidate, feature_id, tasks, feature))
        elif phase == "report":
            execution = candidate["execution"]
            if execution is None or execution["task_id"] != task["id"]:
                raise ContinuityError("NO_ACTIVE_ATTEMPT", "no matching checkpointed Task attempt exists")
            if execution["session_id"] != session_id:
                raise ContinuityError(
                    "OUTCOME_UNKNOWN",
                    "a different host session cannot report or repeat this attempt; reconcile its outcome first",
                )
            result = data.get("result")
            if result not in ("SUCCEEDED", "BLOCKED", "UNKNOWN"):
                raise ContinuityError("INVALID_REQUEST", "result must be SUCCEEDED, BLOCKED, or UNKNOWN")
            statement = _text(data.get("report"), "report", maximum=4096)
            entry = _active_attempt(candidate)
            entry["result"] = statement
            entry["result_status"] = result
            entry["status"] = "REPORTED" if result != "UNKNOWN" else "OUTCOME_UNKNOWN"
            if result == "UNKNOWN":
                execution["status"] = "OUTCOME_UNKNOWN"
            else:
                candidate["execution"] = None
                entry["evidence_ref"] = f"session:{session_id}:task:{task['id']}:attempt:{entry['attempt']}"
                entry["reported_revision"] = state["revision"] + 1
                entry["reported_by_session_id"] = session_id
                try:
                    entry["reported_input_scope"] = _continuity_input_scope(root, candidate)
                except ContinuityError:
                    pass
            writes.update(_render_task_write(root, candidate, feature_id, tasks, feature))
        else:
            raise ContinuityError("INVALID_REQUEST", "implement phase must be queue, begin, or report")

    elif operation == "verify":
        criterion, task, mandate = _verification_target(candidate, feature, tasks, data, receipt=True)
        task_id = task["id"]
        method = criterion["check_kind"]
        source: str
        evidence_status: str
        artifact_present: bool | None = None
        artifact_sha256: str | None = None
        report: str | None = None
        if method in ("python-unittest", "node-test"):
            _keys(data, {
                "feature_id", "criterion_id", "exit_code", "output_sha256",
                "check_kind", "check_target", "task_id",
                "input_snapshot_before", "input_snapshot_after", "mandate_id",
            })
            exit_code = data.get("exit_code")
            if type(exit_code) is not int or not 0 <= exit_code <= 255:
                raise ContinuityError("INVALID_REQUEST", "check exit code must be between 0 and 255")
            output_digest = data.get("output_sha256")
            if not isinstance(output_digest, str) or re.fullmatch(r"[0-9a-f]{64}", output_digest) is None:
                raise ContinuityError("INVALID_REQUEST", "check output digest must be a SHA-256 value")
            input_before = _input_scope_argument(
                data.get("input_snapshot_before"), "input_snapshot_before",
            )
            input_after = _input_scope_argument(
                data.get("input_snapshot_after"), "input_snapshot_after",
            )
            current_input = _continuity_input_scope(root, state)
            if input_before != input_after or input_before != current_input:
                raise ContinuityError(
                    "STALE_INPUT", "repository inputs changed before the check receipt was admitted",
                )
            evidence_status = "VERIFIED" if exit_code == 0 else "FAILED"
            source = "CALLER_FORWARDED_UNATTESTED"
        elif method == "artifact-present":
            _keys(data, {
                "feature_id", "criterion_id", "check_kind", "check_target",
                "task_id", "mandate_id",
            })
            target = criterion["check_target"]
            if (
                target in state["documents"] or target == "specs/README.md"
                or _managed_project_artifact(state, method, target)
            ):
                raise ContinuityError(
                    "UNSAFE_ARTIFACT", "artifact evidence cannot target a Core-managed document",
                )
            try:
                snapshot = repository_input_snapshot(root, state["repository_id"])
            except InputFingerprintError as error:
                raise ContinuityError("INPUT_SNAPSHOT_UNAVAILABLE", str(error)) from error
            current_input = _continuity_input_scope_from_snapshot(state, snapshot)
            file_digests = dict(snapshot.file_sha256)
            if target in file_digests:
                artifact_present = True
                artifact_sha256 = file_digests[target]
            elif target in snapshot.directory_paths:
                raise ContinuityError(
                    "UNSAFE_ARTIFACT", "artifact target names a directory, not a regular file",
                )
            else:
                artifact_present = False
            input_before = current_input
            input_after = current_input
            evidence_status = "VERIFIED" if artifact_present else "FAILED"
            source = "CORE_OBSERVED"
        elif method == "review":
            _keys(data, {
                "feature_id", "criterion_id", "check_kind", "check_target",
                "task_id", "mandate_id", "report",
            })
            current_input = _continuity_input_scope(root, state)
            input_before = current_input
            input_after = current_input
            report = _text(data.get("report"), "review report", maximum=4096, multiline=True)
            evidence_status = "REPORTED"
            source = "CALLER_REPORTED"
        else:
            raise ContinuityError(
                "UNSUPPORTED_EVIDENCE_METHOD",
                "build, integration, and functional descriptors are not executable Core evidence",
            )

        recorded_revision = state["revision"] + 1
        feature_cycle = candidate["features"][feature_id]["cycle"]
        check: ContinuityCheck = {
            "criterion_id": criterion["id"], "criterion_digest": _digest(criterion),
            "check_kind": criterion["check_kind"], "check_target": criterion["check_target"],
            "reported_by_session_id": session_id, "task_id": task_id,
            "recorded_revision": recorded_revision,
            "observed_input_scope": current_input,
            "task_digest": _digest(task),
            "feature_id": feature_id,
            "feature_cycle": feature_cycle,
            "purpose": criterion["description"],
            "evidence_status": evidence_status,
            "source": source,
            "evidence_ref": (
                f"continuity:{feature_id}:{feature_cycle}:{criterion['id']}:{recorded_revision}"
            ),
            "input_snapshot_before": input_before,
            "input_snapshot_after": input_after,
        }
        if method in ("python-unittest", "node-test"):
            check["exit_code"] = cast(int, data["exit_code"])
            check["output_sha256"] = cast(str, data["output_sha256"])
        elif method == "artifact-present":
            assert artifact_present is not None
            check["artifact_present"] = artifact_present
            if artifact_sha256 is not None:
                check["artifact_sha256"] = artifact_sha256
        elif report is not None:
            check["report"] = report
        if mandate is not None:
            check["mandate_id"] = mandate["id"]
        candidate["checks"].append(check)
        writes.update(_render_task_write(root, candidate, feature_id, tasks, feature))

    elif operation == "review_decision":
        _keys(data, {
            "feature_id", "criterion_id", "evidence_ref", "decision",
            "reason", "mandate_id",
        })
        criterion = _by_id(
            feature["criteria"], data.get("criterion_id"), "C", "criterion_id",
        )
        if criterion["check_kind"] != "review":
            raise ContinuityError(
                "INVALID_REVIEW_DECISION",
                "only a review criterion can receive an explicit review decision",
            )
        mandate = _validate_mandate_request(
            candidate, feature_id, data, feature, tasks,
        )
        if mandate is not None and not _mandate_scope_matches(mandate, feature):
            raise ContinuityError(
                "MANDATE_STALE_SCOPE", "review decision is outside the current mandate scope",
            )
        try:
            input_snapshot = _continuity_input_scope(root, state)
        except ContinuityError as error:
            raise ContinuityError(
                "REVIEW_EVIDENCE_STALE", "current repository inputs are unavailable",
            ) from error
        current_check = continuity_current_checks(
            _continuity_state_view(state, input_snapshot),
            _continuity_feature_view(feature, state, tasks),
            tasks=tuple(_continuity_task_view(item) for item in tasks),
        ).get(criterion["id"])
        evidence_ref = data.get("evidence_ref")
        if (
            current_check is None
            or current_check.get("status") != "REPORTED"
            or current_check.get("source") != "CALLER_REPORTED"
            or current_check.get("check_kind") != "review"
            or not isinstance(evidence_ref, str)
            or current_check.get("evidence_ref") != evidence_ref
        ):
            raise ContinuityError(
                "REVIEW_EVIDENCE_STALE",
                "review decision must identify the exact current review report",
            )
        task_id = current_check.get("task_id")
        task_digest = current_check.get("task_digest")
        if (
            not isinstance(task_id, str)
            or not isinstance(task_digest, str)
            or task_id not in {item["id"] for item in tasks}
        ):
            raise ContinuityError(
                "REVIEW_EVIDENCE_STALE",
                "review report has no current attributable Task",
            )
        decision_kind = data.get("decision")
        if decision_kind not in ("ACCEPTED", "REJECTED"):
            raise ContinuityError(
                "INVALID_REQUEST", "decision must be ACCEPTED or REJECTED",
            )
        review: ContinuityReviewDecision = {
            "id": _new_id("D", candidate),
            "feature_id": feature_id,
            "feature_cycle": candidate["features"][feature_id]["cycle"],
            "criterion_id": criterion["id"],
            "criterion_digest": _digest(criterion),
            "evidence_ref": evidence_ref,
            "task_id": task_id,
            "task_digest": task_digest,
            "mandate_id": None if mandate is None else mandate["id"],
            "decision": cast(str, decision_kind),
            "reason": _text(data.get("reason"), "reason", maximum=2048),
            "revision": state["revision"] + 1,
            "session_id": session_id,
        }
        if observed_message_id is not None:
            review["observed_message_id"] = observed_message_id
        candidate.setdefault("review_decisions", []).append(review)
        writes.update(_render_task_write(root, candidate, feature_id, tasks, feature))

    elif operation == "accept":
        mandate = _validate_mandate_request(
            candidate, feature_id, data, feature, tasks,
        )
        if mandate is not None and mandate["mode"] == "PARTIAL":
            raise ContinuityError(
                "PARTIAL_MANDATE_CANNOT_ACCEPT",
                "partial work cannot accept the whole Feature; start or restore an ALL mandate",
            )
        try:
            input_snapshot = _continuity_input_scope(root, state)
        except ContinuityError as error:
            raise ContinuityError(
                "ACCEPTANCE_BLOCKED", "current repository inputs are unavailable",
            ) from error
        state_view = _continuity_state_view(state, input_snapshot)
        feature_view = _continuity_feature_view(feature, candidate, tasks)
        task_views = tuple(_continuity_task_view(item) for item in tasks)
        coverage = continuity_objective_coverage(
            state_view, feature_view, task_views,
        )
        blockers = continuity_close_blockers(
            state_view,
            feature_id,
            {"status": candidate["features"][feature_id]["status"]},
            feature_view,
            task_views,
            coverage,
        )
        if blockers:
            raise ContinuityError("ACCEPTANCE_BLOCKED", "; ".join(blockers))
        criteria, accepted_tasks, increment_coverage = _acceptance_basis(
            state, feature_id, feature, tasks, input_snapshot,
            None if mandate is None else mandate["id"],
            coverage,
        )
        acceptance: ContinuityAcceptance = {
            "id": _new_id("D", candidate),
            "feature_id": feature_id,
            "cycle": candidate["features"][feature_id]["cycle"],
            "basis_revision": state["revision"],
            "revision": state["revision"] + 1,
            "session_id": session_id,
            "reason": _text(data.get("reason"), "reason", maximum=2048),
            "mandate_id": None if mandate is None else mandate["id"],
            "input_snapshot": input_snapshot,
            "criteria": criteria,
            "tasks": accepted_tasks,
            "increment_coverage": increment_coverage,
        }
        if observed_message_id is not None:
            acceptance["observed_message_id"] = observed_message_id
        candidate.setdefault("acceptances", []).append(acceptance)
        return _publish_state_only(store, state, candidate, session_id)

    elif operation == "pause":
        _keys(data, {
            "feature_id", "reason", "detour_kind", "detour_title",
            "return_task_id", "mandate_id",
        })
        mandate = _validate_mandate_request(
            candidate, feature_id, data, feature, tasks,
        )
        if mandate is not None and candidate["execution"] is not None:
            raise ContinuityError(
                "EXECUTION_BUSY", "reconcile the checkpointed Task before pausing or detouring",
            )
        reason = _text(data.get("reason"), "reason", maximum=2048)
        detour_kind = data.get("detour_kind")
        if detour_kind is not None:
            if detour_kind not in ("RELATED", "EXTERNAL"):
                raise ContinuityError("INVALID_REQUEST", "detour_kind must be RELATED or EXTERNAL")
            if any(item["result"] is None for item in candidate["detours"]):
                raise ContinuityError(
                    "DETOUR_OUTCOME_REQUIRED",
                    "record the pending detour result before starting another detour",
                )
            detour_title = _text(data.get("detour_title"), "detour_title", maximum=2048)
            return_task = _by_id(
                tasks, data.get("return_task_id"), "T", "return_task_id",
            )
            if mandate is not None and not _mandate_allows_task(mandate, return_task):
                raise ContinuityError(
                    "MANDATE_SCOPE", "detour return Task is outside the active mandate",
                )
            return_task_id = return_task["id"]
            detour_id = _new_id("D", candidate, {item["id"] for item in decisions})
            detour: ContinuityDetour = {
                "id": detour_id, "feature_id": feature_id,
                "kind": detour_kind, "title": detour_title,
                "return_task_id": return_task_id, "result": None,
                "reported_by_session_id": None,
                "created_revision": state["revision"] + 1,
                "resolved_revision": None,
            }
            candidate["detours"].append(detour)
            decisions.append({
                "id": detour_id,
                "question": (
                    f"[EvoSpec detour {detour_id}] {detour_kind}; "
                    f"return to {return_task_id}"
                ),
                "decision": f"{detour_title}: {reason}",
            })
            writes.update(_render_decision_write(root, candidate, feature_id, decisions, feature))
        candidate["paused_features"] = sorted(set(candidate["paused_features"]) | {feature_id})
        candidate["pause_reasons"][feature_id] = reason
        writes.update(_render_task_write(root, candidate, feature_id, tasks, feature))

    elif operation == "resume":
        _keys(data, {
            "feature_id", "reconcile", "task_id", "evidence_ref", "detour_summary",
            "mandate_id",
        })
        execution = candidate["execution"]
        reconcile = data.get("reconcile")
        mandate = _validate_mandate_request(
            candidate, feature_id, data, feature, tasks,
            allow_unbound_recovery=(
                execution is not None
                and reconcile in ("COMPLETE", "INCOMPLETE")
                and data.get("task_id") == execution["task_id"]
            ),
        )
        pending_detour = _pending_detour(candidate, feature_id)
        detour_result: str | None = None
        if pending_detour is not None:
            return_task = _by_id(tasks, pending_detour["return_task_id"], "T", "return_task_id")
            if mandate is not None and not _mandate_allows_task(mandate, return_task):
                raise ContinuityError(
                    "MANDATE_SCOPE", "detour return Task is outside the active mandate",
                )
            if data.get("detour_summary") is None:
                raise ContinuityError(
                    "DETOUR_OUTCOME_REQUIRED",
                    "resume requires a recorded result for the related or external detour",
                )
            detour_result = _text(
                data["detour_summary"], "detour_summary", maximum=4096,
            )
        elif data.get("detour_summary") is not None:
            raise ContinuityError(
                "NO_ACTIVE_DETOUR",
                "there is no related or external detour to record a result for",
            )
        if execution is not None:
            if reconcile not in ("COMPLETE", "INCOMPLETE"):
                raise ContinuityError(
                    "OUTCOME_UNKNOWN_REQUIRES_RECONCILIATION",
                    "resume requires an explicit COMPLETE or INCOMPLETE reconciliation with evidence_ref",
                )
            if data.get("task_id") != execution["task_id"]:
                raise ContinuityError("TASK_MISMATCH", "reconciliation must name the exact checkpointed Task")
            if mandate is not None and not any(
                task["id"] == execution["task_id"] and _mandate_allows_task(mandate, task)
                for task in tasks
            ):
                raise ContinuityError(
                    "MANDATE_SCOPE", "checkpointed Task is outside the active mandate",
                )
            evidence_ref = _text(data.get("evidence_ref"), "evidence_ref", maximum=2048)
            entry = _active_attempt(candidate)
            entry["status"] = "RECONCILED_COMPLETE" if reconcile == "COMPLETE" else "RECONCILED_INCOMPLETE"
            entry["result_status"] = reconcile
            entry["evidence_ref"] = evidence_ref
            entry["result"] = entry.get("result") or "Outcome reconciled explicitly after interruption"
            entry["reported_revision"] = state["revision"] + 1
            entry["reported_by_session_id"] = session_id
            try:
                entry["reported_input_scope"] = _continuity_input_scope(root, candidate)
            except ContinuityError:
                pass
            candidate["execution"] = None
            writes.update(_render_task_write(root, candidate, feature_id, tasks, feature))
        elif reconcile is not None:
            raise ContinuityError("NO_ACTIVE_ATTEMPT", "there is no unresolved Task attempt to reconcile")
        if pending_detour is not None:
            assert detour_result is not None
            decisions.append({
                "id": _new_id("D", candidate, {item["id"] for item in decisions}),
                "question": (
                    f"Detour result for {pending_detour['id']}; "
                    f"return to {pending_detour['return_task_id']}; "
                    f"recorded by session {json.dumps(session_id, ensure_ascii=False)}"
                ),
                "decision": detour_result,
            })
            writes.update(_render_decision_write(root, candidate, feature_id, decisions, feature))
            pending_detour["result"] = detour_result
            pending_detour["reported_by_session_id"] = session_id
            pending_detour["resolved_revision"] = state["revision"] + 1
        candidate["paused_features"] = sorted(
            item for item in candidate["paused_features"] if item != feature_id
        )
        candidate["pause_reasons"].pop(feature_id, None)

    elif operation == "close":
        _keys(data, {"feature_id", "mandate_id", "acceptance_id"})
        mandate = _validate_mandate_request(
            candidate, feature_id, data, feature, tasks,
        )
        if mandate is not None and mandate["mode"] == "PARTIAL":
            raise ContinuityError(
                "PARTIAL_MANDATE_CANNOT_CLOSE",
                "partial work cannot close the whole Feature",
            )
        feature_state = candidate["features"][feature_id]
        if feature_state["status"] == "CLOSED":
            raise ContinuityError("ALREADY_CLOSED", "Feature is already closed in this cycle")
        try:
            current_input_snapshot = _continuity_input_scope(root, state)
        except ContinuityError as error:
            raise ContinuityError(
                "CLOSE_BLOCKED", "current input snapshot is unavailable",
            ) from error
        state_view = _continuity_state_view(state, current_input_snapshot)
        feature_view = _continuity_feature_view(feature, candidate, tasks)
        task_views = tuple(_continuity_task_view(item) for item in tasks)
        coverage = continuity_objective_coverage(
            state_view, feature_view, task_views,
        )
        blockers = continuity_close_blockers(
            state_view,
            feature_id,
            {"status": feature_state["status"]},
            feature_view,
            task_views,
            coverage,
        )
        if blockers:
            raise ContinuityError("CLOSE_BLOCKED", "; ".join(blockers))
        acceptance_id = data.get("acceptance_id")
        close_acceptance = next(
            (
                item for item in reversed(candidate.get("acceptances", []))
                if item["feature_id"] == feature_id
                and item["cycle"] == feature_state["cycle"]
            ),
            None,
        )
        if (
            close_acceptance is None
            or not isinstance(acceptance_id, str)
            or close_acceptance["id"] != acceptance_id
        ):
            raise ContinuityError(
                "ACCEPTANCE_REQUIRED",
                "close requires the exact latest acceptance decision for this Feature cycle",
            )
        if close_acceptance["revision"] != state["revision"]:
            raise ContinuityError(
                "ACCEPTANCE_STALE",
                "state changed after acceptance; reread, recheck, and record a new explicit acceptance",
            )
        criteria_basis, tasks_basis, increment_coverage_basis = _acceptance_basis(
            state, feature_id, feature, tasks, current_input_snapshot,
            None if mandate is None else mandate["id"],
            coverage,
        )
        if (
            close_acceptance["feature_id"] != feature_id
            or close_acceptance["cycle"] != feature_state["cycle"]
            or close_acceptance["mandate_id"] != (
                None if mandate is None else mandate["id"]
            )
            or close_acceptance["input_snapshot"] != current_input_snapshot
            or close_acceptance["criteria"] != criteria_basis
            or close_acceptance["tasks"] != tasks_basis
            or close_acceptance.get("increment_coverage")
            != increment_coverage_basis
        ):
            raise ContinuityError(
                "ACCEPTANCE_STALE",
                "accepted criteria, checks, Tasks, mandate, or repository inputs changed",
            )
        accepted_input_snapshot = close_acceptance["input_snapshot"]

        def check_close_input_snapshot() -> None:
            try:
                latest_input_snapshot = _continuity_input_scope(root, state)
            except ContinuityError as error:
                raise ContinuityError(
                    "CLOSE_BLOCKED", "current input snapshot is unavailable",
                ) from error
            if latest_input_snapshot != accepted_input_snapshot:
                raise ContinuityError(
                    "ACCEPTANCE_STALE",
                    "repository inputs changed before closure publication",
                )

        commit_guard = check_close_input_snapshot
        receipt: ContinuityClosure = {
            "id": _new_id("D", candidate),
            "feature_id": feature_id,
            "cycle": feature_state["cycle"], "revision": state["revision"] + 1,
            "criteria": [
                {"id": item["id"], "digest": _digest(item)}
                for item in feature["criteria"]
            ],
            "session_id": session_id,
            "acceptance_id": close_acceptance["id"],
            "basis_revision": close_acceptance["basis_revision"],
            "mandate_id": None if mandate is None else mandate["id"],
        }
        if observed_message_id is not None:
            receipt["observed_message_id"] = observed_message_id
        candidate["closures"].append(receipt)
        feature_state["status"] = "CLOSED"
        writes.update(_render_spec_write(root, candidate, feature_id, feature))
        writes.update(_render_task_write(root, candidate, feature_id, tasks, feature))
        writes.update(_index_write(root, candidate))

    elif operation == "reopen":
        _keys(data, {"feature_id", "reason"})
        feature_state = candidate["features"][feature_id]
        if feature_state["status"] != "CLOSED":
            raise ContinuityError(
                "FEATURE_NOT_CLOSED", "only a closed Feature can be explicitly reopened",
            )
        previous = next(
            (
                item for item in reversed(candidate["closures"])
                if item["feature_id"] == feature_id
                and item["cycle"] == feature_state["cycle"]
            ),
            None,
        )
        if previous is None:
            raise ContinuityError(
                "CORRUPT_CONTINUITY", "closed Feature has no current closure receipt",
            )
        candidate["reopens"].append({
            "feature_id": feature_id,
            "cycle": feature_state["cycle"] + 1,
            "previous_closure_id": previous["id"],
            "session_id": session_id,
            "reason": _text(data.get("reason"), "reason", maximum=2048),
            "revision": state["revision"] + 1,
        })
        feature_state["cycle"] += 1
        feature_state["status"] = "OPEN"
        writes.update(_render_task_write(root, candidate, feature_id, tasks, feature))
        writes.update(_index_write(root, candidate))

    elif operation == "change":
        _keys(data, {
            "feature_id", "outcome", "criteria", "task_title", "task_description",
            "increment_id", "criteria_ids", "mandate_id",
        })
        mandate = _validate_mandate_request(
            candidate, feature_id, data, feature, tasks,
        )
        changed = _amend_feature(feature, data, candidate)
        if mandate is not None and not _mandate_scope_matches(mandate, changed):
            raise ContinuityError(
                "MANDATE_STALE_SCOPE",
                "criterion definitions cannot change under this mandate; reconcile explicitly, then start a new mandate",
            )
        task_title = _text(data.get("task_title"), "task_title", maximum=2048)
        task_description = _text(data.get("task_description", ""), "task_description", maximum=4096, multiline=True, allow_empty=True)
        criteria_ids = _id_list(
            data.get("criteria_ids", [item["id"] for item in changed["criteria"]]),
            "criteria_ids", "C", _criterion_ids(changed),
        )
        if not criteria_ids:
            criteria_ids = [item["id"] for item in changed["criteria"]]
        increment_id = data.get("increment_id")
        if increment_id is not None and increment_id not in {item["id"] for item in changed["increments"]}:
            raise ContinuityError("INVALID_REQUEST", "increment_id is not part of the selected Feature")
        assert increment_id is None or isinstance(increment_id, str)
        task: ContinuityTaskDocument = {
            "id": _new_id("T", candidate), "title": task_title,
            "description": task_description, "increment_id": increment_id,
            "criteria_ids": criteria_ids, "depends_on": [],
        }
        if mandate is not None and not _mandate_allows_task(mandate, task):
            raise ContinuityError(
                "MANDATE_SCOPE", "new Task must use only criteria and Increments bound to the active mandate",
            )
        if len(tasks) >= _MAX_TASKS:
            raise ContinuityError("LIMIT_EXCEEDED", "Feature Task limit is exceeded")
        tasks.append(task)
        _record_mandate_task(mandate, task)
        candidate["task_states"][task["id"]] = {"attempts": 0}
        writes.update(_render_spec_write(root, candidate, feature_id, changed))
        writes.update(_render_task_write(root, candidate, feature_id, tasks, changed))
        feature = changed

    else:
        raise ContinuityError("INVALID_OPERATION", "unsupported continuity operation")

    if operation in ("verify", "review_decision"):
        observed_input_scope = (
            candidate["checks"][-1].get("observed_input_scope")
            if operation == "verify"
            else next(
                (
                    item.get("observed_input_scope")
                    for item in candidate["checks"]
                    if item.get("evidence_ref")
                    == candidate.get("review_decisions", [])[-1]["evidence_ref"]
                ),
                None,
            )
        )
        if (
            observed_input_scope is None
            or _continuity_input_scope(root, state) != observed_input_scope
        ):
            raise ContinuityError(
                "STALE_INPUT",
                "repository inputs changed before the evidence decision was committed",
            )
    return _publish_mutation(
        store, state, candidate, writes, session_id,
        commit_guard=commit_guard,
    )


def _publish_mutation(
    store: ContinuityPersistence, state: ContinuityStateData,
    candidate: ContinuityStateData, writes: dict[str, tuple[bytes, str | None]],
    session_id: str, *, commit_guard: Callable[[], None] | None = None,
    decision_id: str | None = None,
) -> dict[str, object]:
    candidate["revision"] = state["revision"] + 1
    read_set: dict[str, str | None] = {
        path: digest for path, digest in state["documents"].items()
    }
    if PROJECT_CONSTITUTION_PATH not in writes:
        _refresh_document_metadata(candidate, writes)
    store.commit(
        state, candidate, writes, read_set=read_set,
        commit_guard=commit_guard,
    )
    if decision_id is not None:
        return {"mode": "COMPOSED", "revision": candidate["revision"], "recorded_decision_id": decision_id}
    saved = store.load()
    assert saved is not None
    return _project(store, saved, session_id)


def _empty_state(root: Path) -> ContinuityStateData:
    return {
        "schema": SCHEMA, "mode": "COMPOSED",
        "repository_id": sha256(str(root).encode("utf-8")).hexdigest()[:16],
        "revision": 0, "features": {}, "default_feature_id": None,
        "session_features": {}, "task_states": {}, "attempts": [],
        "execution": None, "checks": [], "closures": [], "reopens": [],
        "paused_features": [], "pause_reasons": {}, "detours": [],
        "documents": {}, "ids": [], "pending": None,
        "semantic_digests": {}, "identity_metadata": {},
    }


def _refresh_document_metadata(
    state: ContinuityStateData,
    writes: dict[str, tuple[bytes, str | None]],
) -> None:
    semantic_digests = dict(state.get("semantic_digests", {}))
    identity_metadata = dict(state.get("identity_metadata", {}))
    for relative, (content, _before) in writes.items():
        if relative in ("specs/README.md", PROJECT_DECISIONS_PATH, PROJECT_CONSTITUTION_PATH):
            continue
        name = relative.rsplit("/", 1)[-1][:-3]
        directory = relative.split("/")[1]
        feature_id = next(
            (
                identity for identity, entry in state["features"].items()
                if entry["directory"] == directory
            ),
            None,
        )
        if feature_id is None:
            raise ContinuityError("INVALID_DOCUMENT", "document has no owning Feature")
        parsed = _parse_document_content(content, relative, name, feature_id)
        semantic_digests[relative] = _semantic_digest_for_content(
            content, relative, name, feature_id,
        )
        entities: list[tuple[str, str, str]] = []
        if name == "spec":
            entities.append((feature_id, "F", _digest(parsed)))
            entities.extend(
                (cast(str, item["id"]), "C", _digest(item))
                for item in cast(list[dict[str, object]], parsed["criteria"])
            )
            entities.extend(
                (cast(str, item["id"]), "S", _digest(item))
                for item in cast(list[dict[str, object]], parsed["increments"])
            )
        elif name == "tasks":
            entities.extend(
                (cast(str, item["id"]), "T", _digest(item))
                for item in cast(list[dict[str, object]], parsed["tasks"])
            )
        elif name == "decisions":
            entities.extend(
                (cast(str, item["id"]), "D", _digest(item))
                for item in cast(list[dict[str, object]], parsed["decisions"])
            )
        ids = {identity for identity, _kind, _digest_value in entities}
        kinds = {kind for _identity, kind, _digest_value in entities}
        for identity, metadata in identity_metadata.items():
            if metadata["feature_id"] == feature_id and metadata["kind"] in kinds:
                metadata["active"] = identity in ids
        for identity, kind, digest in entities:
            identity_metadata[identity] = {
                "feature_id": feature_id, "kind": kind,
                "active": True, "digest": digest,
            }
    state["semantic_digests"] = semantic_digests
    state["identity_metadata"] = identity_metadata


def _has_legacy_documents(root: Path, state: ContinuityStateData) -> bool:
    for relative in state["documents"]:
        if relative in ("specs/README.md", PROJECT_ADOPTION_PATH):
            continue
        path = root / Path(relative)
        if _file_digest(path) is None:
            continue
        content = path.read_bytes()
        if b"<!-- evospec-data:start -->" in content or b"<!-- evospec-data:end -->" in content:
            return True
    return False


def _project_pending(
    store: ContinuityPersistence, state: ContinuityStateData,
) -> dict[str, object]:
    result: dict[str, object] = {
        "mode": "COMPOSED", "revision": state["revision"],
        "status": "RECOVERY_REQUIRED", "next_action": "resume",
        "execution": state["execution"],
        "execution_feature_id": _task_owner(
            state, state["execution"]["task_id"],
        ) if state["execution"] is not None else None,
        "active_attempt": (
            None if state["execution"] is None
            else _active_attempt_projection(state)
        ),
    }
    recovery = store.pending_resolution_preview(state)
    if recovery is not None:
        result["publication_recovery"] = recovery
        conflicts = cast(list[str], recovery["conflict_paths"])
        pending = state["pending"]
        assert pending is not None
        if (
            {PROJECT_CONSTITUTION_PATH, PROJECT_DECISIONS_PATH, PROJECT_ADOPTION_PATH}.intersection(conflicts)
            or any(item["path"] == PROJECT_CONSTITUTION_PATH for item in pending["writes"])
        ):
            result["next_action"] = "preserve conflicting bytes separately and restore the exact journal inputs before resume"
        else:
            result["next_action"] = (
                "inspect current and intended bytes; explicitly preserve every third-version path "
                "or repair it, then refresh status"
            )
    return result


def _report_attempt_state_only(
    store: ContinuityPersistence, state: ContinuityStateData,
    expected_revision: int | None, session_id: str, data: dict[str, object],
) -> dict[str, object]:
    _expect_revision(expected_revision, state["revision"])
    _keys(data, {
        "feature_id", "task_id", "phase", "report", "result", "mandate_id",
    })
    execution = state["execution"]
    if execution is None or execution["task_id"] != data.get("task_id"):
        raise ContinuityError("NO_ACTIVE_ATTEMPT", "no matching checkpointed Task attempt exists")
    owner = _task_owner(state, execution["task_id"])
    mandate = _require_mandate_id(state, owner, data)
    active_attempt = _active_attempt(state)
    if mandate is not None and active_attempt.get("mandate_id") != mandate["id"]:
        raise ContinuityError(
            "MANDATE_MISMATCH", "the checkpoint was not started under this Feature mandate",
        )
    if execution["session_id"] != session_id:
        raise ContinuityError(
            "OUTCOME_UNKNOWN",
            "only the originating host session may report this checkpointed attempt",
        )
    if data.get("feature_id") is not None and data.get("feature_id") != owner:
        raise ContinuityError("TASK_MISMATCH", "report must target the Feature owning the checkpointed Task")
    if data.get("phase") != "report":
        raise ContinuityError("INVALID_REQUEST", "state-only reporting accepts only phase=report")
    result = data.get("result")
    if result not in ("SUCCEEDED", "BLOCKED", "UNKNOWN"):
        raise ContinuityError("INVALID_REQUEST", "result must be SUCCEEDED, BLOCKED, or UNKNOWN")
    statement = _text(data.get("report"), "report", maximum=4096)
    candidate = _copy_state(state)
    entry = _active_attempt(candidate)
    if entry["session_id"] != execution["session_id"]:
        raise ContinuityError("CORRUPT_CONTINUITY", "checkpoint and Task attempt sessions do not match")
    entry["result"] = statement
    entry["result_status"] = result
    entry["status"] = "REPORTED" if result != "UNKNOWN" else "OUTCOME_UNKNOWN"
    if result != "UNKNOWN":
        candidate["execution"] = None
        entry["evidence_ref"] = (
            f"session:{session_id}:task:{execution['task_id']}:attempt:{entry['attempt']}"
        )
        entry["reported_revision"] = state["revision"] + 1
        entry["reported_by_session_id"] = session_id
        try:
            entry["reported_input_scope"] = _continuity_input_scope(store.root, candidate)
        except ContinuityError:
            pass
    return _publish_state_only(store, state, candidate, session_id)


def _reconcile_attempt_state_only(
    store: ContinuityPersistence, state: ContinuityStateData,
    expected_revision: int | None, session_id: str, data: dict[str, object],
) -> dict[str, object]:
    _expect_revision(expected_revision, state["revision"])
    _keys(data, {
        "feature_id", "reconcile", "task_id", "evidence_ref", "detour_summary",
        "mandate_id",
    })
    execution = state["execution"]
    if execution is None:
        raise ContinuityError("NO_ACTIVE_ATTEMPT", "there is no unresolved Task attempt to reconcile")
    if data.get("reconcile") not in ("COMPLETE", "INCOMPLETE"):
        raise ContinuityError(
            "OUTCOME_UNKNOWN_REQUIRES_RECONCILIATION",
            "resume requires explicit COMPLETE or INCOMPLETE reconciliation with evidence_ref",
        )
    if data.get("task_id") != execution["task_id"]:
        raise ContinuityError("TASK_MISMATCH", "reconciliation must name the exact checkpointed Task")
    owner = _task_owner(state, execution["task_id"])
    mandate = _require_mandate_id(state, owner, data)
    if (
        mandate is not None
        and _active_attempt(state).get("mandate_id") != mandate["id"]
    ):
        raise ContinuityError(
            "MANDATE_MISMATCH", "the checkpoint was not started under this Feature mandate",
        )
    if data.get("feature_id") is not None and data.get("feature_id") != owner:
        raise ContinuityError("TASK_MISMATCH", "reconciliation must target the Feature owning the checkpointed Task")
    if data.get("detour_summary") is not None:
        raise ContinuityError(
            "DOCUMENT_DIVERGED",
            "state-only Task reconciliation cannot publish a detour decision; reconcile documents, then resume the detour",
        )
    pending_detours = [item for item in state["detours"] if item["result"] is None]
    if pending_detours and (
        owner is None
        or len(pending_detours) != 1
        or pending_detours[0]["feature_id"] != owner
        or pending_detours[0]["return_task_id"] != execution["task_id"]
    ):
        raise ContinuityError(
            "DETOUR_OUTCOME_REQUIRED",
            "resolve unrelated pending detours separately; only preserve a detour returning to the checkpointed Task",
        )
    evidence_ref = _text(data.get("evidence_ref"), "evidence_ref", maximum=2048)
    candidate = _copy_state(state)
    entry = _active_attempt(candidate)
    entry["status"] = (
        "RECONCILED_COMPLETE"
        if data["reconcile"] == "COMPLETE"
        else "RECONCILED_INCOMPLETE"
    )
    entry["result_status"] = cast(str, data["reconcile"])
    entry["evidence_ref"] = evidence_ref
    entry["result"] = entry.get("result") or "Outcome reconciled explicitly after interruption"
    entry["reported_revision"] = state["revision"] + 1
    entry["reported_by_session_id"] = session_id
    try:
        entry["reported_input_scope"] = _continuity_input_scope(store.root, candidate)
    except ContinuityError:
        pass
    candidate["execution"] = None
    return _publish_state_only(store, state, candidate, session_id)


def _publish_state_only(
    store: ContinuityPersistence, state: ContinuityStateData,
    candidate: ContinuityStateData, session_id: str, *, read_set: dict[str, str] | None = None,
) -> dict[str, object]:
    candidate["revision"] = state["revision"] + 1
    store.commit(state, candidate, {}, read_set={} if read_set is None else dict(read_set))
    saved = store.load()
    assert saved is not None
    return _project(store, saved, session_id)


def _governance_read_digests(state: ContinuityStateData) -> dict[str, str]:
    return {
        path: state["documents"][path]
        for path in (PROJECT_CONSTITUTION_PATH, PROJECT_DECISIONS_PATH, PROJECT_ADOPTION_PATH)
        if path in state["documents"]
    }








def _mutable_mandates(
    state: ContinuityStateData,
) -> dict[str, ContinuityMandate]:
    current = _current_mandates(state)
    cast(dict[str, object], cast(object, state)).pop("mandate", None)
    state["mandates"] = current
    state.setdefault("mandate_history", [])
    return current






def _validate_mandate_request(
    state: ContinuityStateData, feature_id: str, data: dict[str, object],
    feature: ContinuityFeatureDocument, tasks: list[ContinuityTaskDocument],
    *, check_scope: bool = True, allow_unbound_recovery: bool = False,
) -> ContinuityMandate | None:
    mandate = _feature_mandate(state, feature_id)
    supplied = data.get("mandate_id")
    if mandate is None:
        if supplied is not None:
            if any(item["id"] == supplied for item in _current_mandates(state).values()):
                raise ContinuityError(
                    "FEATURE_MISMATCH",
                    "the supplied mandate belongs to a different Feature",
                )
            raise ContinuityError("MANDATE_REQUIRED", "there is no active implementation mandate for this Feature")
        return None
    if supplied != mandate["id"]:
        raise ContinuityError(
            "MANDATE_MISMATCH", "the exact current Core mandate ID for this Feature is required",
        )
    if check_scope and not allow_unbound_recovery:
        if "outcome_digest" not in mandate:
            raise ContinuityError(
                "MANDATE_STALE_SCOPE",
                "legacy mandate has no normative Feature Outcome binding; reconcile and explicitly replace it before new effects",
            )
        if not _mandate_scope_matches(mandate, feature):
            raise ContinuityError(
                "MANDATE_STALE_SCOPE",
                "accepted Feature Outcome, criterion, or Increment outcome changed; explicitly reconcile and start a new mandate",
            )
        if not _mandate_task_scope_matches(mandate, tasks):
            raise ContinuityError(
                "MANDATE_STALE_SCOPE",
                "a scoped Task definition or dependency scope changed",
            )
    return mandate


def _require_mandate_id(
    state: ContinuityStateData, feature_id: str | None,
    data: dict[str, object],
) -> ContinuityMandate | None:
    supplied = data.get("mandate_id")
    mandate = (
        _feature_mandate(state, feature_id)
        if feature_id is not None
        else next(
            (item for item in _current_mandates(state).values() if item["id"] == supplied),
            None,
        )
    )
    if mandate is None:
        if supplied is not None:
            if any(item["id"] == supplied for item in _current_mandates(state).values()):
                raise ContinuityError(
                    "FEATURE_MISMATCH",
                    "the supplied mandate belongs to a different Feature",
                )
            raise ContinuityError("MANDATE_REQUIRED", "there is no active implementation mandate")
        return None
    if supplied != mandate["id"]:
        raise ContinuityError(
            "MANDATE_MISMATCH", "the exact active Core mandate ID is required",
        )
    if feature_id is not None and feature_id != mandate["feature_id"]:
        raise ContinuityError(
            "FEATURE_MISMATCH", "the operation must target the Feature bound to its mandate",
        )
    return mandate


def _mandate_allows_task(
    mandate: ContinuityMandate, task: ContinuityTaskDocument,
) -> bool:
    criteria = {item["id"] for item in mandate["criteria"]}
    if mandate["mode"] == "PARTIAL":
        return (
            task["id"] in set(mandate.get("task_ids", []))
            or task["increment_id"] in set(mandate.get("increment_ids", []))
        ) and set(task["criteria_ids"]) <= criteria
    increments = {item["id"] for item in mandate["increments"]}
    return (
        task["increment_id"] is None or task["increment_id"] in increments
    ) and set(task["criteria_ids"]) <= criteria


def _verification_target(
    state: ContinuityStateData, feature: ContinuityFeatureDocument,
    tasks: list[ContinuityTaskDocument], data: dict[str, object],
    *, receipt: bool = False,
) -> tuple[ContinuityCriterionDocument, ContinuityTaskDocument, ContinuityMandate | None]:
    """Apply the same current scope checks before a check and before admitting its receipt."""
    feature_id = feature["id"]
    criterion = _by_id(feature["criteria"], data.get("criterion_id"), "C", "criterion_id")
    if criterion["check_kind"] == UNBOUND_CHECK:
        raise ContinuityError("CHECK_UNBOUND", "bind this criterion during plan or implement before verification")
    if receipt and (
        data.get("check_kind") != criterion["check_kind"]
        or data.get("check_target") != criterion["check_target"]
    ):
        raise ContinuityError("STALE_CRITERION", "check target differs from the current criterion")
    if "feature_id" in data and data["feature_id"] != feature_id:
        raise ContinuityError("FEATURE_MISMATCH", "evidence Feature differs from the selected Feature")
    if state["features"][feature_id]["status"] != "OPEN":
        raise ContinuityError("REOPEN_INTENT_REQUIRED", "reopen the Feature before verifying")
    if state["execution"] is not None:
        raise ContinuityError("EXECUTION_BUSY", "reconcile the in-flight Task before verifying")
    if feature_id in state["paused_features"]:
        raise ContinuityError("FEATURE_PAUSED", "resume the Feature before verifying")
    task_id = _text(data.get("task_id"), "task_id", maximum=256)
    task = _by_id(tasks, task_id, "T", "task_id")
    mandate = _validate_mandate_request(state, feature_id, data, feature, tasks)
    if mandate is not None and not _mandate_allows_task(mandate, task):
        raise ContinuityError("MANDATE_SCOPE", "verification Task is outside the active implementation mandate")
    if criterion["id"] not in task["criteria_ids"]:
        raise ContinuityError("INVALID_REQUEST", "verification Task must be linked to the current criterion")
    return criterion, task, mandate


def _record_mandate_task(
    mandate: ContinuityMandate | None, task: ContinuityTaskDocument,
) -> None:
    if mandate is not None and mandate["mode"] == "PARTIAL":
        references = mandate.get("task_scope")
        if references is None:
            raise ContinuityError(
                "CORRUPT_CONTINUITY", "partial mandate Task scope is missing",
            )
        references.append({"id": task["id"], "digest": _digest(task)})


def _resolve_pending_publication(
    store: ContinuityPersistence, state: ContinuityStateData,
    data: dict[str, object],
) -> None:
    token = data.get("publication_resolution")
    paths_value = data.get("preserve_current_paths")
    if not isinstance(token, str) or re.fullmatch(r"pubres-v1-[0-9a-f]{64}", token) is None:
        raise ContinuityError("INVALID_REQUEST", "publication_resolution must be the current status token")
    if type(paths_value) is not list or any(not isinstance(path, str) for path in paths_value):
        raise ContinuityError("INVALID_REQUEST", "preserve_current_paths must be a list of exact managed paths")
    paths = cast(list[str], paths_value)
    if not paths or len(paths) != len(set(paths)):
        raise ContinuityError("INVALID_REQUEST", "preserve_current_paths must be nonempty and unique")
    pending = state["pending"]
    assert pending is not None
    next_state = cast(ContinuityStateData, cast(object, pending["next_state"]))
    writes = {item["path"]: item for item in pending["writes"]}
    for relative in paths:
        if relative in (PROJECT_DECISIONS_PATH, PROJECT_CONSTITUTION_PATH, PROJECT_ADOPTION_PATH):
            raise ContinuityError(
                "PENDING_RESOLUTION_UNSAFE",
                f"{relative}: restore the exact queued or previously admitted governance document",
            )
        write = writes.get(relative)
        if write is None:
            continue
        current = store.read_document_bytes(relative)
        if current is None:
            raise ContinuityError(
                "PENDING_RESOLUTION_UNSAFE",
                f"{relative} is missing; merge the queued document into ordinary Markdown and refresh status",
            )
        intended = write["content"].encode("utf-8")
        if relative == "specs/README.md":
            issue = _pending_index_preservation_issue(current, next_state)
        else:
            parts = relative.split("/")
            if len(parts) != 3:
                raise ContinuityError("UNSAFE_PATH", "publication resolution path is not a Feature document")
            feature_matches = [
                feature_id for feature_id, feature_state in next_state["features"].items()
                if feature_state["directory"] == parts[1]
            ]
            if len(feature_matches) != 1:
                raise ContinuityError("CORRUPT_CONTINUITY", "pending document has no unique Feature owner")
            feature_id = feature_matches[0]
            spec_path = f"specs/{parts[1]}/spec.md"
            spec_write = writes.get(spec_path)
            intended_spec = (
                None if spec_write is None else spec_write["content"].encode("utf-8")
            )
            current_spec = store.read_document_bytes(spec_path)
            if current_spec is None:
                current_spec = intended_spec
            if intended_spec is None:
                intended_spec = current_spec

            def parse_feature(content: bytes | None) -> dict[str, object] | None:
                if content is None:
                    return None
                if b"<!-- evospec-data:" in content:
                    return None
                value = _parse_document_content(content, spec_path, "spec", feature_id)
                return value

            try:
                current_feature = parse_feature(current_spec)
                intended_feature = parse_feature(intended_spec)
            except (ContinuityError, KeyError, TypeError, ValueError) as error:
                raise ContinuityError(
                    "PENDING_RESOLUTION_UNSAFE",
                    f"{relative} cannot be safely preserved; merge valid Feature Markdown and refresh status: {error}",
                ) from error
            issue = _pending_document_preservation_issue(
                relative, feature_id, current, intended,
                current_feature=current_feature,
                intended_feature=intended_feature,
            )
        if issue is not None:
            raise ContinuityError("PENDING_RESOLUTION_UNSAFE", f"{relative}: {issue}")
    store.resolve_pending_preserving_current(state, token, paths)


def _reconcile_documents(
    store: ContinuityPersistence, state: ContinuityStateData,
    session_id: str, data: dict[str, object],
) -> dict[str, object]:
    _keys(data, {
        "feature_id", "retire_ids", "reopen_feature_id", "reopen_reason",
        "mandate_id",
    })
    feature_id = data.get("feature_id")
    if not isinstance(feature_id, str) or feature_id not in state["features"]:
        raise ContinuityError(
            "FEATURE_REQUIRED", "reconcile requires the exact current Feature ID",
        )
    _require_mandate_id(state, feature_id, data)
    if _has_legacy_documents(store.root, state):
        raise ContinuityError(
            "UPGRADE_REQUIRED",
            "JSON-in-Markdown documents are not human authority; use explicit upgrade_markdown first",
        )
    try:
        parsed = _parse_all_documents(store.root, state, feature_id)
    except (ContinuityError, ValueError, TypeError, KeyError) as error:
        if isinstance(error, ContinuityError):
            raise
        raise ContinuityError("DOCUMENT_CONFLICT", "edited Feature documents are ambiguous or invalid") from error
    candidate = _copy_state(state)
    metadata = candidate.get("identity_metadata")
    if not isinstance(metadata, dict) or not metadata:
        raise ContinuityError(
            "UPGRADE_REQUIRED", "typed identity metadata is missing; upgrade clean composed Markdown first",
        )
    identity_metadata = metadata
    aliases: dict[str, str] = {}
    declarations: list[tuple[str, dict[str, object], str]] = []
    feature = cast(dict[str, object], parsed["spec"])
    if any(
        _managed_project_artifact(state, item["check_kind"], item["check_target"])
        for item in cast(ContinuityFeatureDocument, parsed["spec"])["criteria"]
    ):
        raise ContinuityError("UNSAFE_ARTIFACT", "artifact evidence cannot target managed project governance")
    tasks = cast(list[dict[str, object]], parsed["tasks"])
    decisions = cast(list[dict[str, object]], parsed["decisions"])
    declarations.extend(
        (cast(str, item["id"]), item, "C")
        for item in cast(list[dict[str, object]], feature["criteria"])
    )
    declarations.extend(
        (cast(str, item["id"]), item, "S")
        for item in cast(list[dict[str, object]], feature["increments"])
    )
    declarations.extend((cast(str, item["id"]), item, "T") for item in tasks)
    declarations.extend((cast(str, item["id"]), item, "D") for item in decisions)
    if feature.get("id") != feature_id:
        raise ContinuityError("IDENTITY_CONFLICT", "edited specification changed its Feature identity")
    for identity, record, kind in declarations:
        if _ID.fullmatch(identity):
            prior = identity_metadata.get(identity)
            if (
                prior is None or prior["feature_id"] != feature_id
                or prior["kind"] != kind or not prior["active"]
            ):
                raise ContinuityError(
                    "IDENTITY_CONFLICT",
                    f"{identity} is unknown, retired, or belongs to another Feature; use a new typed alias",
                )
            if kind == "D" and prior["digest"] != _digest(record):
                raise ContinuityError(
                    "DECISION_HISTORY_IMMUTABLE",
                    f"decision {identity} is historical; append a new decision instead of editing it",
                )
        else:
            if identity in aliases:
                raise ContinuityError("IDENTITY_CONFLICT", f"author alias {identity} is declared more than once")
            aliases[identity] = _new_id(kind, candidate)
    for item in cast(list[dict[str, object]], feature["criteria"]):
        item["id"] = aliases.get(cast(str, item["id"]), item["id"])
    for item in cast(list[dict[str, object]], feature["increments"]):
        item["id"] = aliases.get(cast(str, item["id"]), item["id"])
    for task in tasks:
        task["id"] = aliases.get(cast(str, task["id"]), cast(str, task["id"]))
        increment = task["increment_id"]
        task["increment_id"] = None if increment is None else aliases.get(cast(str, increment), increment)
        task["criteria_ids"] = [
            aliases.get(cast(str, item), cast(str, item))
            for item in cast(list[object], task["criteria_ids"])
        ]
        task["depends_on"] = [
            aliases.get(cast(str, item), cast(str, item))
            for item in cast(list[object], task["depends_on"])
        ]
    for item in decisions:
        item["id"] = aliases.get(cast(str, item["id"]), cast(str, item["id"]))

    current_ids = {
        cast(str, feature["id"]),
        *(cast(str, item["id"]) for item in cast(list[dict[str, object]], feature["criteria"])),
        *(cast(str, item["id"]) for item in cast(list[dict[str, object]], feature["increments"])),
        *(cast(str, item["id"]) for item in tasks),
        *(cast(str, item["id"]) for item in decisions),
    }
    prior_active = {
        identity for identity, item in identity_metadata.items()
        if item["feature_id"] == feature_id and item["active"]
    }
    retired = prior_active - current_ids
    requested_retired = data.get("retire_ids", [])
    if type(requested_retired) is not list or any(
        not isinstance(item, str) or _ID.fullmatch(item) is None
        for item in requested_retired
    ) or len(requested_retired) != len(set(requested_retired)):
        raise ContinuityError("INVALID_REQUEST", "retire_ids must be a unique list of exact stable IDs")
    if set(requested_retired) != retired:
        raise ContinuityError(
            "RETIRE_IDS_REQUIRED",
            "removed identities require the exact retire_ids list; identities are never inferred or reused",
        )
    if any(identity.startswith(("F-", "D-")) for identity in retired):
        raise ContinuityError(
            "IDENTITY_RETIREMENT_BLOCKED",
            "Feature and decision history identities cannot be retired",
        )
    execution = candidate["execution"]
    if execution is not None and execution["task_id"] in retired:
        raise ContinuityError("EXECUTION_BUSY", "reconcile cannot retire the checkpointed Task")
    if execution is not None:
        raise ContinuityError(
            "EXECUTION_BUSY", "resolve the checkpointed Task before reconciling semantic document edits",
        )
    for task in tasks:
        task_id = cast(str, task["id"])
        if task_id not in candidate["task_states"]:
            if task_id in aliases.values():
                candidate["task_states"][task_id] = {"attempts": 0}
            else:
                raise ContinuityError("CORRUPT_CONTINUITY", "current Task has no operational attempt counter")

    paths = {
        name: f"specs/{state['features'][feature_id]['directory']}/{name}.md"
        for name in ("spec", "plan", "tasks", "decisions")
    }
    read_set: dict[str, str | None] = dict(_governance_read_digests(state))
    baseline = state.get("semantic_digests", {})
    parsed_docs = {
        "spec": feature,
        "plan": cast(dict[str, object], parsed["plan"]),
        "tasks": {"feature_id": feature_id, "tasks": tasks},
        "decisions": {"feature_id": feature_id, "decisions": decisions},
    }
    semantic_changed = any(
        (
            baseline.get(paths[name]) != _semantic_digest(name, cast(dict[str, object], value))
        )
        for name, value in parsed_docs.items()
        if cast(dict[str, str | None], parsed["bytes_digests"]).get(paths[name]) is not None
    ) or any(
        baseline.get(paths[name]) is not None
        and cast(dict[str, str | None], parsed["bytes_digests"]).get(paths[name]) is None
        for name in ("plan", "decisions")
    )
    feature_state = candidate["features"][feature_id]
    reopen_feature = data.get("reopen_feature_id")
    if feature_state["status"] == "CLOSED" and semantic_changed:
        if reopen_feature != feature_id:
            raise ContinuityError(
                "REOPEN_INTENT_REQUIRED",
                "semantic edits to a closed Feature require reopen_feature_id to equal its exact Feature ID",
            )
        previous = next(
            (
                item for item in reversed(candidate["closures"])
                if item["feature_id"] == feature_id and item["cycle"] == feature_state["cycle"]
            ),
            None,
        )
        if previous is None:
            raise ContinuityError("CORRUPT_CONTINUITY", "closed Feature has no current closure receipt")
        reopen: ContinuityReopen = {
            "feature_id": feature_id, "cycle": feature_state["cycle"] + 1,
            "previous_closure_id": previous["id"], "session_id": session_id,
            "reason": _text(
                data.get("reopen_reason"), "reopen_reason", maximum=2048,
            ),
            "revision": state["revision"] + 1,
        }
        candidate["reopens"].append(reopen)
        feature_state["cycle"] += 1
        feature_state["status"] = "OPEN"
    elif reopen_feature is not None or data.get("reopen_reason") is not None:
        raise ContinuityError(
            "INVALID_REQUEST",
            "reopen intent is accepted only for semantic edits to a closed Feature",
        )

    for identity in retired:
        identity_metadata[identity]["active"] = False
    candidate["identity_metadata"] = identity_metadata
    present = cast(dict[str, str | None], parsed["bytes_digests"])
    observed_semantics = cast(
        dict[str, str | None], parsed["semantic_digests"],
    )
    writes: dict[str, tuple[bytes, str | None]] = {}
    candidate["documents"] = dict(state["documents"])
    semantic_digests = dict(state.get("semantic_digests", {}))
    try:
        reconcile_input_snapshot = _continuity_input_scope(store.root, candidate)
    except ContinuityError:
        reconcile_input_snapshot = None
    checklist_state = cast(
        ContinuityStateData,
        cast(object, {**candidate, "input_snapshot": reconcile_input_snapshot}),
    )
    for name, relative in paths.items():
        observed_digest = present[relative]
        read_set[relative] = observed_digest
        if observed_digest is None:
            candidate["documents"].pop(relative, None)
            semantic_digests.pop(relative, None)
            continue
        path = store.root / Path(relative)
        content = path.read_bytes()
        if sha256(content).hexdigest() != observed_digest:
            raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} changed while reconciliation was reading it")
        updated = _replace_document_aliases(content, aliases, name=name)
        if name == "tasks":
            updated = _refresh_generated_checklist(
                updated, checklist_state, feature_id, feature,
                cast(list[ContinuityTaskDocument], cast(object, tasks)),
            )
        writes[relative] = (updated, observed_digest)
    read_set["specs/README.md"] = _file_digest(store.root / "specs" / "README.md")
    index_writes = _index_write_selected(
        store.root, candidate, feature_id, cast(str, feature["title"]),
    )
    writes.update(index_writes)
    candidate["documents"] = {
        path: digest for path, digest in candidate["documents"].items()
        if not (
            path.startswith(f"specs/{state['features'][feature_id]['directory']}/")
            and path.rsplit("/", 1)[-1] in ("spec.md", "plan.md", "tasks.md", "decisions.md")
            and present.get(path) is None
        )
    }
    candidate["semantic_digests"] = semantic_digests
    _refresh_document_metadata(candidate, writes)
    candidate["revision"] = state["revision"] + 1
    document_drift = any(
        present.get(relative) != state["documents"].get(relative)
        or observed_semantics.get(relative) != state.get("semantic_digests", {}).get(relative)
        for relative in paths.values()
    ) or read_set["specs/README.md"] != state["documents"].get("specs/README.md")
    if not document_drift and not semantic_changed:
        raise ContinuityError("NO_DOCUMENT_CHANGES", "the selected documents already match Core state")
    store.commit(state, candidate, writes, read_set=read_set)
    saved = store.load()
    assert saved is not None
    return _project(store, saved, session_id)


def _upgrade_markdown(
    store: ContinuityPersistence, state: ContinuityStateData,
    session_id: str, data: dict[str, object],
) -> dict[str, object]:
    _keys(data, set())
    store.check_documents(state)
    if not _has_legacy_documents(store.root, state):
        if state.get("identity_metadata") and state.get("semantic_digests"):
            return _project(store, state, session_id)
        raise ContinuityError("UPGRADE_UNSAFE", "upgrade requires clean JSON-in-Markdown source documents")
    candidate = _copy_state(state)
    writes: dict[str, tuple[bytes, str | None]] = {}
    for feature_id, feature_state in state["features"].items():
        directory = feature_state["directory"]
        expected = {
            f"specs/{directory}/{name}.md"
            for name in ("spec", "tasks", "plan", "decisions")
        }
        if not {path for path in state["documents"] if path.startswith(f"specs/{directory}/")} <= expected:
            raise ContinuityError("UPGRADE_UNSAFE", "legacy Feature has unexpected managed documents")
        required = {f"specs/{directory}/spec.md", f"specs/{directory}/tasks.md"}
        if not required <= set(state["documents"]):
            raise ContinuityError("UPGRADE_UNSAFE", "legacy Feature is missing required documents")
        legacy_paths = [
            path for path in expected
            if path in state["documents"]
        ]
        if any(
            not (store.root / Path(path)).is_file()
            or b"<!-- evospec-data:start -->" not in (store.root / Path(path)).read_bytes()
            or b"<!-- evospec-data:end -->" not in (store.root / Path(path)).read_bytes()
            for path in legacy_paths
        ):
            raise ContinuityError(
                "UPGRADE_UNSAFE", "mixed or malformed Markdown format; no document was overwritten",
            )
        feature = _read_feature(store.root, state, feature_id)
        tasks = _read_tasks(store.root, state, feature_id)
        plan = _read_plan(store.root, state, feature_id)["plan"]
        decisions = _read_decisions(store.root, state, feature_id)
        docs = _initial_documents(
            feature,
            tasks,
            plan,
        )
        if f"specs/{directory}/plan.md" in state["documents"]:
            docs["plan"] = {"feature_id": feature_id, "plan": plan}
        if (
            f"specs/{directory}/decisions.md" in state["documents"]
            or decisions
        ):
            docs["decisions"] = {
                "feature_id": feature_id,
                "decisions": _plain_records(decisions),
            }
        writes.update(_writes_for_feature(store.root, state, feature_id, docs))
    _refresh_document_metadata(candidate, writes)
    candidate["revision"] = state["revision"] + 1
    store.commit(
        state, candidate, writes,
        read_set={path: digest for path, digest in state["documents"].items()},
    )
    saved = store.load()
    assert saved is not None
    return _project(store, saved, session_id)










def _project(
    store: ContinuityPersistence, state: ContinuityStateData, session_id: str,
    *, decision_view: str | None = None, decision_offset: int = 0,
) -> dict[str, object]:
    if state["pending"] is not None:
        return {
            "mode": "COMPOSED", "revision": state["revision"],
            "status": "RECOVERY_REQUIRED", "next_action": "resume",
        }
    root = store.root
    try:
        input_snapshot = _continuity_input_scope(root, state)
    except ContinuityError as error:
        input_snapshot = None
        input_snapshot_error = str(error)
    else:
        input_snapshot_error = None
    return _project_status(
        root, state, session_id, input_snapshot, input_snapshot_error,
        decision_view=decision_view, decision_offset=decision_offset,
    )












def _pending_detour(
    state: ContinuityStateData, feature_id: str,
) -> ContinuityDetour | None:
    return next(
        (
            item for item in state["detours"]
            if item["feature_id"] == feature_id and item["result"] is None
        ),
        None,
    )


def _execution_feature(root: Path, state: ContinuityStateData) -> str:
    execution = state["execution"]
    assert execution is not None
    owners = [
        feature_id for feature_id in state["features"]
        if any(task["id"] == execution["task_id"] for task in _read_tasks(root, state, feature_id))
    ]
    if len(owners) != 1:
        raise ContinuityError("CORRUPT_CONTINUITY", "checkpointed Task must belong to exactly one Feature")
    return owners[0]


def _new_feature(
    data: dict[str, object], kind: str, prior_state: ContinuityStateData,
) -> tuple[ContinuityFeatureDocument, list[ContinuityTaskDocument]]:
    _keys(data, {"title", "outcome", "criteria", "increments", "tasks", "plan"})
    title = _text(data.get("title"), "title", maximum=2048)
    outcome = _text(data.get("outcome"), "outcome", maximum=8192, multiline=True)
    criteria_raw = data.get("criteria")
    if type(criteria_raw) is not list or not criteria_raw or len(criteria_raw) > _MAX_CRITERIA:
        raise ContinuityError("INVALID_REQUEST", "a Feature needs 1 to 200 explicit acceptance criteria")
    allocated: set[str] = set()
    criteria = [_new_criterion(item, prior_state, allocated) for item in criteria_raw]
    increments_raw = data.get("increments", [])
    if type(increments_raw) is not list or len(increments_raw) > _MAX_INCREMENTS:
        raise ContinuityError("INVALID_REQUEST", "increments must be an array of at most 100 items")
    increments: list[ContinuityIncrementDocument] = [
        {
            "id": _new_id("S", prior_state, allocated),
            "title": _text(item.get("title") if type(item) is dict else None, "increment title", maximum=2048),
            "outcome": _text(item.get("outcome") if type(item) is dict else None, "increment outcome", maximum=4096, multiline=True),
        }
        for item in increments_raw
    ]
    if any(type(item) is not dict or set(item) != {"title", "outcome"} for item in increments_raw):
        raise ContinuityError("INVALID_REQUEST", "each increment needs exactly title and outcome")
    tasks_raw = data.get("tasks", [])
    if type(tasks_raw) is not list or len(tasks_raw) > _MAX_TASKS:
        raise ContinuityError("INVALID_REQUEST", "a Feature may contain up to 1000 Tasks")
    task_records: list[ContinuityTaskDocument] = []
    for index, raw in enumerate(tasks_raw):
        if type(raw) is not dict or set(raw) - {
            "title", "description", "increment_index", "criteria", "depends_on",
        }:
            raise ContinuityError("INVALID_REQUEST", "Task fields are invalid")
        title_value = _text(raw.get("title"), "Task title", maximum=2048)
        description = _text(raw.get("description", ""), "Task description", maximum=4096, multiline=True, allow_empty=True)
        increment_index = raw.get("increment_index")
        if increment_index is not None and (
            type(increment_index) is not int or not 0 <= increment_index < len(increments)
        ):
            raise ContinuityError("INVALID_REQUEST", "Task increment_index is invalid")
        criterion_indexes = raw.get("criteria", list(range(len(criteria))))
        if type(criterion_indexes) is not list or not criterion_indexes or any(
            type(value) is not int or not 0 <= value < len(criteria) for value in criterion_indexes
        ):
            raise ContinuityError("INVALID_REQUEST", "Task criteria must name current criterion indexes")
        dependency_indexes = raw.get("depends_on", [])
        if type(dependency_indexes) is not list or any(
            type(value) is not int or not 0 <= value < index for value in dependency_indexes
        ):
            raise ContinuityError("INVALID_REQUEST", "Task dependencies must refer to prior Task indexes")
        task_records.append({
            "id": _new_id("T", prior_state, allocated),
            "title": title_value, "description": description,
            "increment_id": None if increment_index is None else increments[increment_index]["id"],
            "criteria_ids": [criteria[value]["id"] for value in criterion_indexes],
            "depends_on": [task_records[value]["id"] for value in dependency_indexes],
        })
    record: ContinuityFeatureDocument = {
        "id": _new_id("F", prior_state, allocated), "kind": kind, "title": title, "outcome": outcome,
        "criteria": criteria, "increments": increments,
    }
    return record, task_records


def _new_criterion(
    raw: object, state: ContinuityStateData,
    allocated: set[str] | None = None,
) -> ContinuityCriterionDocument:
    if type(raw) is not dict or set(raw) - {"id", "description", "check_kind", "check_target"}:
        raise ContinuityError("INVALID_REQUEST", "criterion fields are invalid")
    description = _text(raw.get("description"), "criterion description", maximum=2048)
    kind, target = (
        _criterion_check(raw.get("check_kind"), raw.get("check_target"), state)
        if {"check_kind", "check_target"} & raw.keys() else (UNBOUND_CHECK, "")
    )
    return {
        "id": _new_id("C", state, allocated),
        "description": description, "check_kind": kind, "check_target": target,
    }


def _criterion_check(kind: object, value: object, state: ContinuityStateData) -> tuple[str, str]:
    target = _text(value, "criterion check_target", maximum=512)
    if (
        not isinstance(kind, str)
        or kind not in CONTINUITY_CHECK_METHODS
        or not continuity_check_descriptor_valid(kind, target)
    ):
        raise ContinuityError(
            "INVALID_REQUEST",
            "criterion check must use an allowlisted test, exact repository artifact path, or descriptive method",
        )
    if _managed_project_artifact(state, kind, target):
        raise ContinuityError("UNSAFE_ARTIFACT", "artifact evidence cannot target managed project governance")
    return kind, target


def _bind_criteria(criteria: list[ContinuityCriterionDocument], raw: object, state: ContinuityStateData) -> None:
    if type(raw) is not list or not 1 <= len(raw) <= _MAX_CRITERIA:
        raise ContinuityError("INVALID_REQUEST", "criterion_bindings must name 1 to 200 current criteria")
    for binding in raw:
        if type(binding) is not dict or set(binding) != {"criterion_id", "check_kind", "check_target"}:
            raise ContinuityError("INVALID_REQUEST", "a check binding needs only criterion_id, check_kind and check_target")
        criterion = _by_id(criteria, binding["criterion_id"], "C", "criterion_id")
        if criterion["check_kind"] != UNBOUND_CHECK:
            raise ContinuityError("CHECK_ALREADY_BOUND", "use an explicit change to replace a bound check")
        kind, target = _criterion_check(binding["check_kind"], binding["check_target"], state)
        criterion["check_kind"] = kind
        criterion["check_target"] = target


def _amend_feature(
    feature: ContinuityFeatureDocument, data: dict[str, object],
    state: ContinuityStateData,
) -> ContinuityFeatureDocument:
    result = deepcopy(feature)
    if "outcome" in data:
        result["outcome"] = _text(data["outcome"], "outcome", maximum=8192, multiline=True)
    criteria = data.get("criteria", [])
    if type(criteria) is not list or len(criteria) > _MAX_CRITERIA:
        raise ContinuityError("INVALID_REQUEST", "criteria amendment must be an array")
    current = {item["id"]: item for item in result["criteria"]}
    allocated: set[str] = {
        item["id"] for item in (*feature["criteria"], *feature["increments"])
    }
    for raw in criteria:
        if type(raw) is not dict or set(raw) - {"id", "description", "check_kind", "check_target"}:
            raise ContinuityError("INVALID_REQUEST", "criterion amendment fields are invalid")
        criterion_id = raw.get("id")
        if criterion_id is None:
            amended = _new_criterion(raw, state, allocated)
            if len(result["criteria"]) >= _MAX_CRITERIA:
                raise ContinuityError("LIMIT_EXCEEDED", "Feature criterion limit is exceeded")
            result["criteria"].append(amended)
        else:
            existing = current.get(criterion_id)
            if existing is None:
                raise ContinuityError("INVALID_REQUEST", "criterion id is not in the selected Feature")
            amended = _new_criterion({**raw, "id": None}, state, allocated)
            amended["id"] = criterion_id
            result["criteria"] = [
                amended if item["id"] == criterion_id else item for item in result["criteria"]
            ]
    return result


def _match_feature(features: list[dict[str, object]], supplied: object) -> dict[str, object]:
    label = _text(supplied, "Feature selection", maximum=2048)
    matches = [
        feature for feature in features
        if label in (feature["id"], feature["title"], feature_directory_code(cast(str, feature["directory"])))
    ]
    if len(matches) > 1:
        raise ContinuityError("FEATURE_AMBIGUOUS", "several Features match; choose an unambiguous code, title, or ID")
    if not matches:
        raise ContinuityError("FEATURE_REQUIRED", "no matching Feature")
    return matches[0]


def _selected_feature(
    state: ContinuityStateData, session_id: str, supplied: object,
) -> str:
    feature_id = supplied or state["session_features"].get(session_id) or state["default_feature_id"]
    if not isinstance(feature_id, str) or feature_id not in state["features"]:
        raise ContinuityError("FEATURE_REQUIRED", "select an existing Feature before this operation")
    return feature_id


def _id_list(value: object, name: str, prefix: str, allowed: set[str]) -> list[str]:
    if type(value) is not list or any(
        not isinstance(item, str) or item not in allowed or not item.startswith(prefix + "-")
        for item in value
    ):
        raise ContinuityError("INVALID_REQUEST", f"{name} must contain current {prefix} IDs")
    if len(value) != len(set(value)):
        raise ContinuityError("INVALID_REQUEST", f"{name} contains duplicate IDs")
    return value


def _criterion_ids(feature: ContinuityFeatureDocument) -> set[str]:
    return {item["id"] for item in feature["criteria"]}


_Record = TypeVar("_Record", ContinuityTaskDocument, ContinuityCriterionDocument)


def _by_id(
    values: list[_Record], value: object, prefix: str, name: str,
) -> _Record:
    if not isinstance(value, str) or _ID.fullmatch(value) is None or value[0] != prefix:
        raise ContinuityError("INVALID_REQUEST", f"{name} is invalid")
    for item in values:
        if item["id"] == value:
            return item
    raise ContinuityError("INVALID_REQUEST", f"{name} does not belong to the selected Feature")


def _new_id(
    prefix: str, state: ContinuityStateData, allocated: set[str] | None = None,
) -> str:
    existing = set(state["ids"])
    existing.update(state["features"])
    existing.update(state["task_states"])
    for _ in range(100):
        candidate = f"{prefix}-{uuid4().hex}"
        if candidate not in existing and (allocated is None or candidate not in allocated):
            if allocated is not None:
                allocated.add(candidate)
            state["ids"].append(candidate)
            return candidate
    raise ContinuityError("ID_ALLOCATION_FAILED", "could not allocate a collision-free identity")


def _text(
    value: object, name: str, *, maximum: int, multiline: bool = False,
    allow_empty: bool = False,
) -> str:
    if not isinstance(value, str):
        raise ContinuityError("INVALID_REQUEST", f"{name} must be text")
    try:
        value_length = len(value.encode("utf-8"))
    except UnicodeEncodeError as error:
        raise ContinuityError("INVALID_REQUEST", f"{name} contains invalid Unicode") from error
    if value_length > maximum or (not allow_empty and not value.strip()):
        raise ContinuityError("INVALID_REQUEST", f"{name} is empty or exceeds its limit")
    if "\x00" in value or any(ord(char) < 32 and char not in ("\n", "\r", "\t") for char in value):
        raise ContinuityError("INVALID_REQUEST", f"{name} contains unsupported control characters")
    if not multiline and ("\n" in value or "\r" in value):
        raise ContinuityError("INVALID_REQUEST", f"{name} must be one line")
    return value


def _keys(data: dict[str, object], allowed: set[str]) -> None:
    unknown = set(data) - allowed
    if unknown:
        raise ContinuityError("INVALID_REQUEST", f"unknown continuity field {sorted(unknown)[0]}")


def _expect_revision(actual: int | None, expected: int) -> None:
    if type(actual) is not int or actual < 0:
        raise ContinuityError("INVALID_REQUEST", "expected_revision must be a nonnegative integer")
    if actual != expected:
        raise ContinuityError(
            "STALE_REVISION",
            f"expected revision {actual}, current revision is {expected}; reread and reconcile",
        )


def _copy_state(state: ContinuityStateData) -> ContinuityStateData:
    return deepcopy(state)




__all__ = ("ContinuityError", "execute")
