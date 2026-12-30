"""Composed, document-backed work continuity for fresh projects."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from time import time_ns
from typing import Final, TypeVar, cast
from uuid import uuid4

import evospec.adoption as adoption
from . import delegation

from .continuity_documents import (
    CONSTITUTION_QUESTION,
    _acceptance_definition_digest,
    admitted_constitutions,
    admitted_project_decisions,
    constitution_decision,
    constitution_text,
    constitution_version,
    decisions_write as _write_decisions,
    document_markdown,
    legacy_constitution_stack,
    legacy_stack_markdown,
    read_constitution_markdown,
    refresh_feature_documents,
    refresh_index,
    refresh_project_decisions,
    refresh_task_progress,
    separate_constitution,
    spec_criterion_anchors,
    stack_index,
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
    project_decision_source,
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
    PYTHON_OBSERVERS,
    TOOL_DECISION_SOURCES,
    ToolDecisionSource,
    terminal_identity,
    CONTINUITY_CHECK_METHODS,
    UNBOUND_CHECK,
    PROJECT_ADOPTION_PATH,
    PROJECT_CONSTITUTION_PATH,
    PROJECT_DECISIONS_PATH,
    PROJECT_STACK_PATH,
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
    ContinuityIncrementDocument,
    ContinuityMandate,
    ContinuityMandateTaskReference,
    ContinuityReviewDecision,
    ContinuityStateData,
    DelegationEvent,
    ApprovalPolicy,
    POLICY_MODES,
    WorkingNote,
    working_note_key,
    ContinuityTaskDocument,
    continuity_check_descriptor_valid,
    continuity_shell_observation_valid,
    continuity_attempt_success_attributed,
    product_constitution,
)
from .lifecycle import (
    _completion_basis_digest,
    _continuity_digest as _digest,
    _definition_prose,
    _mandate_scope_matches,
    _mandate_task_scope_matches,
    continuity_close_blockers,
    continuity_current_checks,
    continuity_increment_digest,
    continuity_objective_coverage,
    continuity_stale_artifacts,
    continuity_task_eligible,
    continuity_task_prerequisites,
    continuity_task_status,
)
from .continuity_status import (
    WORK_DETAIL_VIEWS,
    _acceptance_basis,
    _acceptance_definition_current,
    _acceptance_matches_current,
    _active_attempt,
    _active_attempt_projection,
    _constitution_history,
    _constitution_snapshot,
    _continuity_feature_view,
    _completed_scope_changed,
    _continuity_state_view,
    _continuity_task_view,
    _active_feature_id,
    _current_mandates,
    _decision_history,
    _feature_mandate,
    _file_digest,
    _latest_acceptance,
    _project_status,
    _review_report_superseded,
    _task_owner,
    compact_continuity_result,
    delegation_summary,
    detail_page,
    feature_directory_code,
    feature_selection_summary,
    review_reconciliation,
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
    "adopt", "constitution", "stack", "specify", "clarify", "plan", "tasks", "implement", "use", "change",
    "status", "list", "review", "converge", "verify_preflight", "verify", "review_decision", "accept",
    "resume", "close", "complete",
    "upgrade_markdown", "working_note", "discontinue", "approval_policy", "delegation",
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
    writes: dict[str, tuple[bytes, str | None]],
    aliases: dict[str, str] | None = None,
) -> dict[str, tuple[bytes, str | None]]:
    spec = writes.get(f"specs/{state['features'][feature_id]['directory']}/spec.md")
    return _write_tasks(
        root, state, feature_id, tasks, _plain_record(feature), aliases,
        staged_spec=None if spec is None else spec[0],
    )


def _render_decision_write(
    root: Path, state: ContinuityStateData, feature_id: str,
    decisions: list[ContinuityDecisionDocument],
    feature: ContinuityFeatureDocument,
    aliases: dict[str, str] | None = None,
) -> dict[str, tuple[bytes, str | None]]:
    return _write_decisions(
        root, state, feature_id,
        _plain_records(decisions), _plain_record(feature), aliases,
    )


def _render_plan_write(
    root: Path, state: ContinuityStateData, feature_id: str,
    feature: ContinuityFeatureDocument, plan: str,
) -> dict[str, tuple[bytes, str | None]]:
    return _write_plan(root, state, feature_id, _plain_record(feature), plan)


def _render_spec_write(
    root: Path, state: ContinuityStateData, feature_id: str,
    feature: ContinuityFeatureDocument,
    aliases: dict[str, str] | None = None,
) -> dict[str, tuple[bytes, str | None]]:
    return _write_spec(root, state, feature_id, _plain_record(feature), aliases)


















def is_read_operation(operation: str, data: Mapping[str, object]) -> bool:
    """Use the same effect classification for host tools and Core synchronization."""
    return (
        operation in ("status", "list", "review", "verify_preflight")
        or operation == "delegation" and data.get("phase") in ("inspect", "preview")
        or operation in ("adopt", "constitution", "stack") and data.get("decision_phase") != "apply"
        or operation == "clarify" and data.get("decision_phase") == "preview"
        or operation == "tasks" and set(data) <= {"feature_id"}
        or operation == "use" and not data
        or operation == "implement" and (
            data.get("phase") == "preflight"
            or data.get("phase", "queue") == "queue" and "task_id" not in data
        )
    )


def execute(
    root: Path,
    operation: str,
    expected_revision: int | None,
    session_id: str,
    data: dict[str, object] | None = None,
    operations: FileOperations | None = None,
    *,
    opencode_observed: bool = False,
    terminal_receipt: str | None = None,
    agent_relay: str | None = None,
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
    source: ToolDecisionSource | None = "OPENCODE_TOOL_PERMISSION" if opencode_observed else None
    if agent_relay is not None and (
        source or terminal_receipt is not None
        or operation not in ("review_decision", "complete", "discontinue", "delegation")
        or operation == "delegation" and (set(data) != {"phase", "scope"} or data["phase"] != "apply")
        or not isinstance(agent_relay, str) or not re.fullmatch(r"[0-9a-f]{64}", agent_relay)
    ):
        raise ContinuityError("INVALID_REQUEST", "invalid agent relay")
    if terminal_receipt is not None and (
        source or operation not in ("review_decision", "complete")
        or not terminal_identity(session_id, terminal_receipt, operation) or not data.get("feature_id")
    ):
        raise ContinuityError("DECISION_AGREEMENT_REQUIRED", "invalid terminal confirmation")
    if operation in ("complete", "review_decision") and not source and terminal_receipt is None and agent_relay is None:
        raise ContinuityError("DECISION_AGREEMENT_REQUIRED", "an explicit operator decision is required")
    if operation == "verify" and "shell_observation" in data and not opencode_observed:
        raise ContinuityError("OBSERVATION_REQUIRED", "only the host observation route can record a shell result")
    observed_message_id = terminal_receipt
    if operation in ("review_decision", "accept", "close"):
        provenance_key = "verdict_message_id" if operation == "review_decision" else "observed_message_id"
        if opencode_observed:
            verdict = data.get(provenance_key)
            if operation == "review_decision" and (
                not isinstance(verdict, str) or not verdict.startswith("chat:") or not verdict[5:].strip()
            ):
                raise ContinuityError("DECISION_AGREEMENT_REQUIRED", "review requires a host-observed human verdict")
            if not isinstance(data.get("feature_id"), str) or not data["feature_id"]:
                raise ContinuityError("FEATURE_REQUIRED", "an observed decision requires its exact Feature ID")
            observed_message_id = _text(data.get(provenance_key), "host message identity", maximum=256)
            data = {key: value for key, value in data.items() if key != provenance_key}
        elif provenance_key in data:
            raise ContinuityError("INVALID_REQUEST", "only the host observation route supplies user attribution")
    constitution_phase = data.get("decision_phase") if operation == "constitution" else None
    if constitution_phase == "apply" and not source:
        raise ContinuityError("DECISION_AGREEMENT_REQUIRED", "Constitution updates require the host's permission-gated tool")
    stack_phase = data.get("decision_phase") if operation == "stack" else None
    if stack_phase == "apply" and not source:
        raise ContinuityError("DECISION_AGREEMENT_REQUIRED", "Stack updates require the host's permission-gated tool")
    if constitution_phase in ("record", "propose"):
        raise ContinuityError("INVALID_REQUEST", "the legacy Constitution proposal and recording route is retired")
    if operation == "adopt" and data.get("decision_phase") == "apply" and not source:
        raise ContinuityError("DECISION_AGREEMENT_REQUIRED", "adoption requires the permission-gated host tool")
    store = ContinuityPersistence(root, operations)

    # Keep the legacy guard before any lock path is created; load() checks again.
    store.assert_legacy_absent()
    if constitution_phase in ("preview", "apply"):
        store.check_constitution_paths()
    if operation == "adopt" and data.get("decision_phase") == "apply":
        store.check_adoption_paths()
    if is_read_operation(operation, data):
        result = store.read_consistent(
            lambda: _execute_operation(
                store, operation, expected_revision, session_id, data,
            ),
        )
    else:
        with store.transaction():
            result = _execute_operation(
                store, operation, expected_revision, session_id, data, source,
                observed_message_id=observed_message_id, agent_relay=agent_relay,
            )
    if operation == "status" and data.get("summary") is True and "status" not in result:
        reply = compact_continuity_result(result, status_only=True)
        reply["approval_policy"] = result.get("approval_policy", {"version": 1, "mode": "STANDARD"})
        if "delegation" in result:
            reply["delegation"] = result["delegation"]
        return reply
    if compact and operation == "use" and not data and "status" not in result:
        feature = cast(dict[str, object] | None, result.get("selected_feature"))
        return {
            "mode": result["mode"], "revision": result["revision"],
            "feature": feature_selection_summary(feature) if feature else None,
        }
    if not compact or operation == "delegation":
        return result
    # Only the originating successful write can acknowledge a new checkpoint.
    receipt = None
    if operation == "verify":
        receipt = "verify"
    elif operation == "implement":
        if data.get("phase") == "begin":
            receipt = "begin"
        elif data.get("phase") == "report" and data.get("result") == "SUCCEEDED":
            receipt = "report"
    reply = compact_continuity_result(
        result, data.get("feature_id"), receipt=receipt,
        task_id=data.get("task_id"), criterion_id=data.get("criterion_id"),
    )
    for field in ("approval_policy", "delegation"):
        if field in result:
            reply[field] = result[field]
    return reply


def chat_decision(
    root: Path, operations: FileOperations | None, action: str, revision: int, session: str,
    data: dict[str, object], approval: str | None, proposal_id: str | None,
) -> dict[str, object]:
    """Rebuild the exact registered chat proposal under the writer lock before publication."""
    from .chat_review import proposal
    from .domain import relay_client
    from .integrations import approval_mode, project_directory_id

    client = relay_client(session)
    if client is None or action not in ("constitution", "stack", "adopt", "clarify", "policy", "discontinue"):
        raise ContinuityError("INVALID_REQUEST", "use a registered chat decision")
    if (approval not in (None, "manual", "auto") or (approval is None) != (proposal_id is None)
            or data.keys() & {"decision_phase", "decision_observation", "terminal_receipt"}):
        raise ContinuityError("INVALID_REQUEST", "use the exact proposal without host metadata")
    store = ContinuityPersistence(root, operations)
    store.assert_legacy_absent()
    if action == "constitution":
        store.check_constitution_paths()
    if action == "adopt":
        store.check_adoption_paths()

    def decide() -> dict[str, object]:
        state = store.load() or _empty_state(root)
        _expect_revision(revision, state["revision"])
        if state["pending"] is not None:
            raise ContinuityError("RECOVERY_REQUIRED", "reconcile publication before deciding")
        mode, origin = approval_mode(root)
        if origin in ("unregistered", "unverified"):
            raise ContinuityError("INVALID_PROJECT", "verify the integration registration")
        identity = project_directory_id(root)
        status = delegation.grant_status(root, state, data.get("feature_id"))
        policies = state.get("approval_policies", [])
        protected = policies and policies[-1]["mode"] == "EXPLICIT" and action in ("policy", "clarify")
        if mode == "auto":
            delegation.check_chat_owner(state["repository_id"])
        automatic = (mode == "auto" and not protected and status["state"] in ("ACTIVE", "AUTO_AVAILABLE")
                     and status.get("features", "*") == "*" and status.get("permissions") == list(delegation.ACTIONS))
        required = "auto" if automatic else "manual"
        fields = dict(data)
        preview: dict[str, object]
        if action in ("policy", "discontinue"):
            _keys(data, {"feature_id", "mode"} if action == "policy" else {"feature_id", "reason"})
            fid = _selected_feature(state, session, data.get("feature_id"))
            if fid != data.get("feature_id") or fid != _active_feature_id(state, session):
                raise ContinuityError("FEATURE_REQUIRED", "select the exact active Feature")
            current = _project(store, state, session)
            feature = next((f for f in cast(list[dict[str, object]], current.get("features", []))
                            if f["id"] == fid), None)
            if not feature or "status" in current:
                raise ContinuityError("FEATURE_REQUIRED", "inspect the active Feature")
            fields["basis_digest"] = feature["completion_basis"]
            if action == "policy":
                fields["version"] = 1
                preview = _set_policy(store, state, session, fields, None, preview=True)
            else:
                cancel = proposal(root, identity, session, revision, feature, "cancel", data.get("reason"))
                preview = {"revision": revision, "decision_proposal": {**cancel, "binding": cancel["proposal_id"]}}
        else:
            preview = _execute_operation(store, action, revision, session, {**data, "decision_phase": "preview"})
        if "decision_proposal" not in preview:
            if approval is not None:
                raise ContinuityError("STALE_PROPOSAL", "no pending change")
            return preview
        decision = cast(dict[str, object], preview["decision_proposal"])
        digest = _digest([str(root), identity, session, action, revision, mode, origin, required, data, decision])
        if approval is None:
            return {**preview, "approval": required, "proposal_id": digest, "action": action, "project": str(root)}
        if required != approval:
            raise ContinuityError("DECISION_AGREEMENT_REQUIRED", "use the approval route from a fresh preview")
        if proposal_id != digest or approval_mode(root) != (mode, origin) or project_directory_id(root) != identity:
            raise ContinuityError("STALE_PROPOSAL", "preview changed; inspect and decide again")
        source: ToolDecisionSource = "INTEGRATION_AUTO" if automatic else "AGENT_RELAYED"
        message = f"chat:{source}:{client}:{action}:{digest}"
        if action == "policy":
            result = _set_policy(store, state, session, fields, source, chat_id=message)
        elif action == "discontinue":
            result = _discontinue(store, state, session, fields, message, source=source)
        else:
            fields.update(decision_phase="apply", decision_observation={"binding": decision["binding"], "message_id": message})
            result = _execute_operation(store, action, revision, session, fields, source)
        if result.get("revision") != revision + 1:
            raise ContinuityError("RECOVERY_REQUIRED", "inspect publication before continuing")
        return {**{k: v for k, v in result.items() if k in (
            "revision", "recorded_decision_id", "constitution_id", "constitution_version", "stack_sha256",
            "discontinuation", "approval_policy",
        )}, "receipt": {"source": source, "client": client, "action": action, "proposal_id": digest}}

    if approval is None:
        return store.read_consistent(decide)
    with store.transaction():
        return decide()


def _execute_operation(
    store: ContinuityPersistence, operation: str, expected_revision: int | None,
    session_id: str, data: dict[str, object], observation_source: ToolDecisionSource | None = None,
    *, observed_message_id: str | None = None, agent_relay: str | None = None,
) -> dict[str, object]:
    """Preserve existing semantics after the caller selects synchronization."""
    root = store.root
    state = store.load()
    if operation == "specify" and state is None:
        _expect_revision(expected_revision, 0)
        return _mutate(store, _empty_state(root), operation, session_id, data)
    if operation == "constitution":
        return _constitution(
            store, state if state is not None else _empty_state(root),
            expected_revision, session_id, data, observation_source,
        )
    if operation == "stack":
        return _stack(store, state if state is not None else _empty_state(root), expected_revision, session_id, data)
    if operation == "adopt":
        return _adopt(
            store, state if state is not None else _empty_state(root),
            expected_revision, session_id, data, observation_source,
        )
    if state is None:
        if operation == "delegation" and data == {"phase": "inspect"}:
            if expected_revision is not None:
                _expect_revision(expected_revision, 0)
            return delegation.inspect_history(root, _empty_state(root), data)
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
    summary = operation == "status" and "summary" in data
    detail = operation == "review" and "detail" in data
    if summary:
        if set(data) != {"summary"} or data["summary"] is not True:
            raise ContinuityError("INVALID_REQUEST", "summary must be true and cannot be combined with decision pages")
        if expected_revision is not None:
            _expect_revision(expected_revision, state["revision"])
    if detail:
        if data["detail"] is not True or not data.get("feature_id") or "work_view" not in data:
            raise ContinuityError("INVALID_REQUEST", "detail requires true, an exact Feature ID and a work view")
        _expect_revision(expected_revision, state["revision"])
    if state["pending"] is not None:
        if (
            operation in ("status", "list", "review")
            or operation == "tasks" and set(data) <= {"feature_id"}
            or operation == "use" and not data
        ):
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
    if operation == "delegation":
        if data.get("phase") == "inspect":
            if expected_revision is not None or data.get("offset"):
                _expect_revision(expected_revision, state["revision"])
            return delegation.inspect_history(root, state, data)
        _expect_revision(expected_revision, state["revision"])
        if data == {"phase": "activate"}:
            event = delegation.automatic_grant(root, state, session_id)
            statement = event["statement"]
        elif data.get("phase") not in ("preview", "apply"):
            raise ContinuityError("INVALID_REQUEST", "use inspect, preview or apply")
        elif data.get("action") in delegation.ACTIONS:
            from .delegation_evidence import decision_statement, review_packet

            statement = decision_statement(store, state, session_id, data)
            if data["phase"] == "preview":
                preview = delegation.preview(statement)
                if data.get("advisor"):
                    preview["advisor_request"] = review_packet(store, state, statement)
                return preview
            event = (delegation.chat_event(statement, data.get("proposal_id")) if statement["schema"] == 2
                     else delegation.signed_event(statement, data.get("signatures")))
            operation_name, fields = delegation.mutation(state, event)

            def guard_decision() -> None:
                if decision_statement(store, state, session_id, data) != statement:
                    raise ContinuityError("STALE_PROPOSAL", "delegated scope or evidence changed before commit")
                delegation.guard_grant(root, state, statement)

            written = _mutate(
                store, state, operation_name, session_id, fields, observed_message_id="delegated:" + event["id"],
                delegated=event, delegation_guard=guard_decision,
            )
            return {"mode": "COMPOSED", "revision": written["revision"], "feature_id": statement["feature_id"],
                    "status": "CLOSED" if operation_name == "close" else "OPEN", "receipt": event}
        else:
            chat = "scope" in data
            if chat and data["phase"] == "apply" and agent_relay is None:
                raise ContinuityError("DECISION_AGREEMENT_REQUIRED", "relay an explicit reply to the current grant proposal")
            statement = (delegation.chat_statement if chat else delegation.owner_statement)(root, state, session_id, data)
            if data["phase"] == "preview":
                return delegation.preview(statement)
            event = (delegation.chat_event(statement, agent_relay) if chat
                     else delegation.signed_event(statement, data.get("signatures")))
        candidate = _copy_state(state)
        candidate.setdefault("delegation_history", []).append(event)
        candidate["revision"] = event["revision"]
        store.commit(state, candidate, {}, read_set={}, commit_guard=lambda: delegation.guard_owner(root, statement))
        return {"mode": "COMPOSED", "revision": event["revision"], "receipt": event,
                "delegation": delegation.grant_status(root, candidate)}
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
        reusable = _reusable_objective_evidence(store, state, feature, task, criterion)
        attempt = _direct_attempt(state, feature, task) if criterion["check_kind"] == "python-unittest" else None
        return {
            "mode": "COMPOSED", "revision": state["revision"],
            "feature_id": feature_id,
            "task_id": task["id"],
            **_verification_basis(state, feature, task, criterion),
            "mandate_id": None if mandate is None else mandate["id"],
            "criterion_id": criterion["id"],
            "check_kind": criterion["check_kind"], "check_target": criterion["check_target"],
            **({"reusable_evidence": reusable} if reusable is not None else {}),
            **({"direct_attempt": attempt} if attempt is not None else {}),
            **({"observation_attempt": _observation_attempt(state, feature, task, criterion)}
               if criterion["check_kind"] == "observed-shell" else {}),
        }
    if summary or (operation in ("status", "tasks") and not data):
        return _project(store, state, session_id)
    if operation == "list":
        _keys(data, {"feature_selector"})
        if expected_revision is not None:
            _expect_revision(expected_revision, state["revision"])
        projection = _project(store, state, session_id)
        if "features" not in projection:
            return projection
        features = cast(list[dict[str, object]], projection["features"])
        if "feature_selector" in data:
            return {
                "mode": "COMPOSED", "revision": state["revision"],
                "selection": feature_selection_summary(_match_feature(features, data["feature_selector"])),
            }
        session_selection = _active_feature_id(state, session_id)
        return {
            "mode": "COMPOSED", "revision": state["revision"],
            "features": [
                {**feature_selection_summary(feature), "selected": feature["id"] == session_selection}
                for feature in features
            ],
        }
    if operation == "review":
        _keys(data, {"feature_id", "work_view", "work_offset", "detail"})
        work_view, work_offset = data.get("work_view"), data.get("work_offset", 0)
        if (
            ("work_view" in data and work_view not in (*WORK_DETAIL_VIEWS, "reviews", "working_notes"))
            or ("work_offset" in data and work_view is None)
            or type(work_offset) is not int or work_offset < 0
        ):
            raise ContinuityError("INVALID_REQUEST", "review needs a supported work view and a nonnegative offset")
        if expected_revision is not None or work_offset:
            _expect_revision(expected_revision, state["revision"])
        feature_id = _selected_feature(state, session_id, data.get("feature_id"))
        if work_view == "working_notes":
            return _working_note_page(store, state, feature_id, work_offset)
        projection = _project(store, state, session_id)
        features = cast(list[dict[str, object]], projection.get("features", []))
        feature = next((item for item in features if item["id"] == feature_id), None)
        if feature is None:
            return projection
        if detail and isinstance(work_view, str):
            return {"mode": "COMPOSED", "revision": state["revision"], **detail_page(feature, work_view, work_offset)}
        return {
            "mode": "COMPOSED", "revision": state["revision"],
            **delegation_summary(root, state, feature_id),
            **(review_work_page(feature, work_view, work_offset) if isinstance(work_view, str) else {
                "review_feature": feature, "review_reconciliation": review_reconciliation(feature, state),
            }),
        }
    if operation == "use" and not data:
        return _project(store, state, session_id)
    if operation == "implement" and data.get("phase") == "preflight":
        _keys(data, {"phase", "feature_id"})
        _expect_revision(expected_revision, state["revision"])
        feature_id = data.get("feature_id")
        if not isinstance(feature_id, str) or feature_id not in state["features"]:
            raise ContinuityError("FEATURE_REQUIRED", "implement start requires an exact existing Feature ID")
        if "discontinuation" in state["features"][feature_id]:
            raise ContinuityError("FEATURE_DISCONTINUED", "discontinued work cannot start")
        parsed = _parse_all_documents(root, state, feature_id)
        mandate = _feature_mandate(state, feature_id)
        return {
            "mode": "COMPOSED", "revision": state["revision"], "feature_id": feature_id,
            "basis": _digest(parsed["bytes_digests"]),
            **delegation_summary(root, state, feature_id),
            "mandate": None if mandate is None else {
                "id": mandate["id"], "mode": mandate["mode"],
                "task_ids": mandate.get("task_ids", []), "increment_ids": mandate.get("increment_ids", []),
            },
        }
    if operation == "implement" and data.get("phase", "queue") == "queue" and "task_id" not in data:
        _keys(data, {"phase", "feature_id", "mandate_id"})
        if expected_revision is not None:
            _expect_revision(expected_revision, state["revision"])
        feature_id = _selected_feature(state, session_id, data.get("feature_id"))
        if "mandate_id" in data:
            _require_mandate_id(state, feature_id, data)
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
    if agent_relay is not None:
        from .chat_review import resolve

        data, observed_message_id = resolve(root, _project(store, state, session_id), session_id,
                                            operation, data, agent_relay)
    if operation in ("accept", "close") and "delegation_history" in state and observation_source is None:
        raise ContinuityError("DECISION_AGREEMENT_REQUIRED", "use signed delegation or explicit human review")
    if operation == "approval_policy":
        return _set_policy(store, state, session_id, data, observation_source)
    if operation == "discontinue":
        return _discontinue(store, state, session_id, data, observed_message_id)
    if operation == "working_note":
        return _append_working_note(store, state, session_id, data)
    if (operation == "clarify" and data.get("decision_phase") != "preview"
            and "approval_policies" in state and state["approval_policies"][-1]["mode"] == "EXPLICIT"
            and not observation_source):
        raise ContinuityError("DECISION_AGREEMENT_REQUIRED", "project policy requires protected clarification")
    gap_decision = operation == "clarify" and _is_gap_decision(data)
    if gap_decision and data.get("decision_phase") != "preview" and not observation_source:
        raise ContinuityError("DECISION_AGREEMENT_REQUIRED", "a gap rule requires the permission-gated host tool")
    constitution_assessed = None
    if (
        operation in ("specify", "clarify", "plan", "change", "converge")
        or operation == "implement" and data.get("phase") in ("start", "begin")
        or operation == "tasks" and "task_title" in data
    ):
        data, constitution_assessed = _check_constitution_review(store, state, data, gap_decision=gap_decision)
    if operation == "clarify":
        return _scoped_clarify(
            store, state, session_id, data, observation_source, constitution_assessed=constitution_assessed,
        )
    return _mutate(store, state, operation, session_id, data, observed_message_id=observed_message_id,
                   constitution_assessed=constitution_assessed)


def _constitution(
    store: ContinuityPersistence, state: ContinuityStateData, expected_revision: int | None,
    session_id: str, data: dict[str, object], observation_source: ToolDecisionSource | None,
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
        history, publication = _constitution_snapshot(store, state)
        result: dict[str, object] = {"mode": "COMPOSED", "revision": state["revision"]}
        if phase == "consult":
            if not history:
                return {**result, "constitution": None}
            assert publication is not None
            current = {key: value for key, value in history[-1].items() if key != "terms"}
            current["constitution_markdown"] = constitution_text(publication)
            return {**result, "constitution": current, "constitution_version": constitution_version(history)}
        history = [entry for entry in history if not entry.get("pending")]
        if offset > len(history):
            raise ContinuityError("INVALID_REQUEST", "Constitution history offset is past the end")
        return {
            **result, "constitution_history": history[offset:offset + 1],
            "constitution_total": len(history),
            "constitution_next_offset": offset + 1 if offset + 1 < len(history) else None,
        }
    if phase not in ("preview", "apply"):
        raise ContinuityError("INVALID_REQUEST", "consult or read history, or use the Constitution tool to update it")
    fields = {"decision_phase", "constitution_markdown", "supersedes"}
    _keys(data, fields | {"decision_observation"} if phase == "apply" else fields)
    _expect_revision(expected_revision, state["revision"])
    markdown = document_markdown(data.get("constitution_markdown"), "Constitution")
    history, publication = _constitution_snapshot(store, state)
    head = history[-1] if history else None
    if state["revision"] == 0 or head is None:
        _check_project_path_claim(store, state, PROJECT_CONSTITUTION_PATH, include_historical=True)
    if data.get("supersedes") != (None if head is None else head["id"]):
        raise ContinuityError("INVALID_DECISION_REFERENCE", "an amendment must supersede the exact current Constitution")
    if head is not None:
        assert publication is not None
        if markdown.encode("utf-8") == publication:
            return {
                "mode": "COMPOSED", "revision": state["revision"], "constitution_id": head["id"],
                "constitution_version": constitution_version(history), "constitution_changed": False,
            }
        if legacy_constitution_stack(publication, history, state["documents"].get(PROJECT_CONSTITUTION_PATH)) is not None:
            raise ContinuityError("STACK_CONFLICT", "explicitly separate the legacy Technology Stack before replacing Constitution Markdown")
    result = _scoped_clarify(
        store, state, session_id, {
             **{key: value for key, value in data.items() if key != "constitution_markdown"},
             "decision_scope": "PROJECT",
         }, observation_source, constitution=(markdown, None if head is None else head.get("rationale")),
        constitution_tool=True, constitution_before=_document_digest(publication),
        constitution_head=None if head is None else head["id"],
    )
    if phase == "apply":
        result.update(
            constitution_id=result["recorded_decision_id"],
            constitution_version=constitution_version(history) + 1 + int(head is not None and bool(head.get("pending"))),
            constitution_changed=True,
        )
    return result


def _legacy_product(content: bytes) -> ContinuityConstitution | None:
    try:
        return read_constitution_markdown(content)
    except ContinuityError:
        return None


def _document_digest(content: bytes | None) -> str | None:
    return None if content is None else sha256(content).hexdigest()


def _stack_basis(
    state: ContinuityStateData, session_id: str, stack: bytes | None, constitution: bytes | None,
) -> str:
    return _decision_binding({
        "kind": "STACK_CONSULTATION", "basis_revision": state["revision"],
        PROJECT_STACK_PATH: _document_digest(stack),
        PROJECT_CONSTITUTION_PATH: _document_digest(constitution),
    }, state, session_id)


def _expect_stack_basis(supplied: object, current: str) -> None:
    if supplied != current:
        raise ContinuityError(
            "STALE_STACK", "consult the current Stack and Constitution before proposing technology changes",
        )


def _stack(
    store: ContinuityPersistence, state: ContinuityStateData, expected_revision: int | None, session_id: str,
    data: dict[str, object],
) -> dict[str, object]:
    if state["pending"] is not None:
        raise ContinuityError("RECOVERY_REQUIRED", "inspect and recover the pending publication before consulting Stack")
    phase = data.get("decision_phase", "consult")
    if phase not in ("consult", "preview", "apply"):
        raise ContinuityError("INVALID_REQUEST", "consult Stack or explicitly approve a Stack update")
    fields = {"decision_phase"}
    if phase != "consult":
        fields |= {"stack_markdown", "separate_stack", "stack_basis"}
    if phase == "apply":
        fields.add("decision_observation")
    _keys(data, fields)
    if phase != "consult" or expected_revision is not None:
        _expect_revision(expected_revision, state["revision"])
    current = store.read_document_bytes(PROJECT_STACK_PATH)
    governance, constitution = _constitution_snapshot(store, state)
    basis = _stack_basis(state, session_id, current, constitution)
    if phase != "consult":
        _expect_stack_basis(data.get("stack_basis"), basis)
    try:
        markdown = None if current is None else current.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ContinuityError("DOCUMENT_DIVERGED", "specs/stack.md is not UTF-8; preserve it and reconcile manually") from error
    terms = (
        _legacy_product(constitution)
        if constitution is not None and (not governance or "terms" in governance[-1] or PROJECT_CONSTITUTION_PATH not in state["documents"])
        else None
    )
    legacy = None if constitution is None else legacy_constitution_stack(
        constitution, governance, state["documents"].get(PROJECT_CONSTITUTION_PATH),
    )
    result: dict[str, object] = {
        "mode": "COMPOSED", "revision": state["revision"], "stack_path": PROJECT_STACK_PATH,
        "legacy_stack": legacy,
        "stack_status": (
            "CONFLICT" if current is not None and legacy is not None else
            "INDEPENDENT" if current is not None else "LEGACY" if legacy is not None else "ABSENT"
        ),
    }
    if phase == "consult":
        return {
            **result, "stack_markdown": markdown, "stack_basis": basis,
            "constitution_markdown": None if constitution is None else constitution_text(constitution),
            "constitution_terms": None if terms is None else product_constitution(terms),
        }
    separate = data.get("separate_stack", False)
    if type(separate) is not bool or separate and legacy is None:
        raise ContinuityError("INVALID_REQUEST", "separate_stack requires a current embedded Technology Stack")
    if legacy is not None and not separate:
        raise ContinuityError("STACK_CONFLICT", "explicitly separate the current embedded Technology Stack before defining independent choices")
    if legacy is not None and current is None:
        if "stack_markdown" in data:
            raise ContinuityError("INVALID_REQUEST", "separate existing choices unchanged before amending them")
        content = legacy_stack_markdown(legacy)
    else:
        if separate and "stack_markdown" not in data:
            raise ContinuityError("STACK_CONFLICT", "both sources exist; explicitly agree on the reconciled Markdown before separating")
        content = document_markdown(data.get("stack_markdown"), "Stack").encode("utf-8")
    relative = "specs/README.md"
    index = store.read_document_bytes(relative)
    reads = {
        **_governance_read_digests(state),
        PROJECT_CONSTITUTION_PATH: _document_digest(constitution),
        PROJECT_STACK_PATH: _document_digest(current),
        relative: _document_digest(index),
    }
    rendered_index = stack_index(index, include_constitution=constitution is not None)
    writes = {PROJECT_STACK_PATH: (content, reads[PROJECT_STACK_PATH])}
    if rendered_index != index:
        writes[relative] = (rendered_index, reads[relative])
    if separate:
        assert constitution is not None
        if terms is None or "technology_stack" not in terms:
            raise ContinuityError("STACK_CONFLICT", "restore the recognizable legacy Constitution layout before separating its Stack")
        if PROJECT_CONSTITUTION_PATH in state["documents"] and governance[-1].get("pending"):
            raise ContinuityError("STALE_CONSTITUTION", "record pending product changes separately before separating Stack")
        _check_project_path_usage(store, state, PROJECT_CONSTITUTION_PATH, include_historical=True)
        writes[PROJECT_CONSTITUTION_PATH] = (separate_constitution(constitution), reads[PROJECT_CONSTITUTION_PATH])
    elif content == current and rendered_index == index:
        return {**result, "stack_changed": False}
    _check_project_path_usage(store, state, PROJECT_STACK_PATH, include_historical=True)
    stack_digest = sha256(content).hexdigest()
    proposal: dict[str, object] = {
        "kind": "STACK", "decision_scope": "PROJECT", "feature_id": None, "supersedes": None,
        "basis_revision": state["revision"], "target_paths": [".evospec/continuity.json", *sorted(writes)],
        "stack_basis": basis, "stack_sha256": stack_digest, "legacy_stack": legacy, "separate_stack": separate,
        **({"legacy_stack_markdown": content.decode("utf-8")} if "stack_markdown" not in data else {}),
    }
    binding = _decision_binding({**proposal, "documents": reads}, state, session_id)
    if phase == "preview":
        return {"mode": "COMPOSED", "revision": state["revision"], "decision_proposal": {**proposal, "binding": binding}}
    _ = _decision_observation_message(data.get("decision_observation"), binding)
    candidate = _copy_state(state)
    candidate["revision"] += 1
    store.commit(state, candidate, writes, read_set=reads)
    return {
        **result, "revision": candidate["revision"], "stack_sha256": stack_digest,
        "legacy_stack": None, "stack_status": "INDEPENDENT", "stack_changed": True,
    }


def _adopt(
    store: ContinuityPersistence, state: ContinuityStateData, expected_revision: int | None,
    session_id: str, data: dict[str, object], observation_source: ToolDecisionSource | None,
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
        snapshot, originals = adoption.observe(store.root, store.repository_id, adoption.local_paths(selection.get("sources", [])))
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
        return {**result, "adoption_source": adoption.source_page(originals, selection["source_id"], selection["offset"], text=True)}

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
            return {**result, "adoption_source": adoption.source_page(
                originals, entry["source_id"], offset, text=history["version"] == 2,
            )}
        inventory = cast(dict[str, object], history["snapshot"])
        if view == "summary" and offset == 0:
            return {**result, "adoption_history": {
                **{key: value for key, value in history.items() if key not in ("snapshot", "gaps", "mappings")},
                "snapshot": {key: value for key, value in inventory.items() if key != "sources"},
                "counts": {
                    "sources": len(cast(list[object], inventory["sources"])),
                    **({"gaps": len(cast(list[object], history["gaps"])),
                        "mappings": len(cast(list[object], history["mappings"]))} if history["version"] == 1 else {}),
                },
                "adoption_decision_id": admitted["id"],
                "current_constitution_id": _constitution_history(store, state)[-1]["id"],
            }}
        if view not in ("sources", "mappings", "gaps"):
            raise ContinuityError("INVALID_REQUEST", "unsupported adoption history view")
        records = cast(list[object], inventory["sources"] if view == "sources" else history.get(view, []))
        if offset > len(records):
            raise ContinuityError("INVALID_REQUEST", "adoption history offset is past the end")
        return {**result, "adoption_history": {
            "view": view, "items": records[offset:offset + 1], "total": len(records),
            "next_offset": offset + 1 if offset + 1 < len(records) else None,
        }}

    if phase not in ("preview", "apply"):
        raise ContinuityError("INVALID_REQUEST", "adopt requires discover, source, preview, apply, history, or impact")
    allowed = {"decision_phase", "adoption", "constitution_markdown", "rationale", "stack_markdown", "stack_basis"}
    _keys(data, allowed if phase == "preview" else allowed | {"decision_observation"})
    _expect_revision(expected_revision, state["revision"])
    if admitted is not None or store.load() is not None:
        raise ContinuityError("ADOPTION_EXISTING_AUTHORITY", "adoption does not replace a ledger; inspect adoption history or amend current governance")
    store.check_adoption_paths()
    store.check_documents(state)
    for relative in (PROJECT_ADOPTION_PATH, PROJECT_CONSTITUTION_PATH, PROJECT_DECISIONS_PATH):
        _check_project_path_claim(store, state, relative, include_historical=True)
    selection = adoption.fields(data.get("adoption"), {"sources", "snapshot_id", "limitations"})
    markdown = document_markdown(data.get("constitution_markdown"), "Constitution")
    rationale = document_markdown(data.get("rationale"), "Adoption rationale")
    stack = document_markdown(data["stack_markdown"], "Stack").encode("utf-8") if "stack_markdown" in data else None
    if stack is not None:
        _expect_stack_basis(data.get("stack_basis"), _stack_basis(
            state, session_id, store.read_document_bytes(PROJECT_STACK_PATH),
            store.read_document_bytes(PROJECT_CONSTITUTION_PATH),
        ))
        _check_project_path_claim(store, state, PROJECT_STACK_PATH, include_historical=True)
    elif "stack_basis" in data:
        raise ContinuityError("INVALID_REQUEST", "adoption stack_basis requires explicitly agreed Stack Markdown")
    snapshot, originals = adoption.observe(store.root, store.repository_id, adoption.local_paths(selection["sources"]))
    if selection["snapshot_id"] != snapshot["id"]:
        raise ContinuityError("ADOPTION_SOURCE_DRIFT", "refresh the exact inventory and evaluate the changed snapshot")
    history = adoption.material(snapshot, originals, selection, markdown, rationale, stack)
    archive = adoption.encode({**history, "originals": originals})
    if len(archive) > 512 * 1024:
        raise ContinuityError("LIMIT_EXCEEDED", f"{PROJECT_ADOPTION_PATH} exceeds the document size limit")
    material = _adoption_proposal_material(history, sha256(archive).hexdigest())
    return _scoped_clarify(
        store, state, session_id, {
             **{key: value for key, value in data.items()
                if key not in ("constitution_markdown", "rationale", "adoption", "stack_markdown", "stack_basis")},
            "decision_scope": "PROJECT",
          }, observation_source, constitution=(markdown, rationale), adoption_publication=(material, archive),
        adoption_stack=(stack, cast(str, data["stack_basis"])) if stack is not None else None,
    )


def _adoption_proposal_material(history: dict[str, object], digest: str) -> dict[str, object]:
    preview = {key: value for key, value in history.items() if key not in ("constitution_markdown", "rationale")}
    if len(adoption.encode(preview)) > 8192:
        raise ContinuityError("LIMIT_EXCEEDED", "narrow adoption proposal metadata to 8 KiB without shortening original evidence")
    return {"history": preview, "archive_sha256": digest, "authority_before": "UNINITIALIZED"}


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
    for gap in cast(list[dict[str, object]], history.get("gaps", [])):
        gap_paths = cast(list[str], gap["paths"])
        if not (paths & {adoption.path_key(path) for path in gap_paths}):
            continue
        status = cast(list[dict[str, object]], gap["assessments"])[-1]["status"]
        question = f"Adoption gap {gap['id']}"
        decision = next((
            item["id"] for item in reversed(admissions)
            if item["id"] not in superseded and item["source"] in (
                "OPENCODE_SESSION_CONTEXT", *TOOL_DECISION_SOURCES,
            )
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
        data.get("decision_scope") == "PROJECT" and "feature_id" not in data
        and isinstance(question, str) and re.fullmatch(r"Adoption gap GAP-[0-9a-f]{64}", question) is not None
    )


def _check_constitution_review(
    store: ContinuityPersistence, state: ContinuityStateData, data: dict[str, object],
    *, gap_decision: bool = False,
) -> tuple[dict[str, object], str | None]:
    history, publication = _constitution_snapshot(store, state)
    assessed = None
    if "constitution_review" not in data:
        if not history and "adoption_paths" not in data:
            return data, assessed
    review = data.get("constitution_review")
    if "constitution_review" in data:
        if type(review) is not dict or set(review) != {"id", "status"} or review["status"] not in ("COMPATIBLE", "CONFLICT"):
            raise ContinuityError("INVALID_REQUEST", "Constitution assessment must name the exact version and status")
        if not history or review["id"] != history[-1]["id"]:
            raise ContinuityError("STALE_CONSTITUTION", "consult the current Constitution before revalidating this effect")
        if review["status"] == "CONFLICT":
            raise ContinuityError("CONSTITUTION_CONFLICT", "hold the effect; amend explicitly or replan and revalidate under the current Constitution")
        assessed = _document_digest(publication)
    if gap_decision:
        # Only scoped clarification can take this branch; it validates the exact gap and declared paths.
        return {key: value for key, value in data.items() if key != "constitution_review"}, assessed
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
    return {key: value for key, value in data.items() if key not in ("constitution_review", "adoption_paths")}, assessed


def _constitution_proposal(
    revision: int, supersedes: object, active_task_id: str | None,
    markdown: str, rationale: str | None, adoption_material: dict[str, object] | None,
) -> dict[str, object]:
    return {
        "decision_scope": "PROJECT", "feature_id": None, "supersedes": supersedes,
        "basis_revision": revision, "kind": "CONSTITUTION",
        "constitution_sha256": sha256(markdown.encode("utf-8")).hexdigest(),
        "target_paths": [
            ".evospec/continuity.json",
            *(adoption.TARGETS[1:] if adoption_material is not None else
              (PROJECT_CONSTITUTION_PATH, PROJECT_DECISIONS_PATH)),
        ],
        **({"rationale_sha256": sha256(rationale.encode("utf-8")).hexdigest()} if rationale is not None else {}),
        "active_task_id": active_task_id,
        **({"adoption": adoption_material} if adoption_material is not None else {}),
    }


def _decision_binding(
    proposal: dict[str, object], state: ContinuityStateData, session_id: str,
) -> str:
    return _digest({
        **proposal, "repository_id": state["repository_id"], "session_id": session_id,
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


def _set_policy(
    store: ContinuityPersistence, state: ContinuityStateData, session: str, data: dict[str, object],
    source: ToolDecisionSource | None, *, chat_id: str | None = None, preview: bool = False,
) -> dict[str, object]:
    if not preview and source != "OPENCODE_TOOL_PERMISSION" and not chat_id:
        raise ContinuityError("DECISION_AGREEMENT_REQUIRED", "project policy requires owner confirmation")
    _keys(data, {"feature_id", "basis_digest", "version", "mode"})
    fid = _selected_feature(state, session, data.get("feature_id"))
    if fid != data.get("feature_id") or fid != _active_feature_id(state, session):
        raise ContinuityError("FEATURE_REQUIRED", "select the exact Feature before changing project policy")
    if state["execution"] is not None:
        raise ContinuityError("OUTCOME_UNKNOWN", "resolve outstanding effects first")
    history = state.get("approval_policies", [])
    mode = data.get("mode")
    if (type(data.get("version")) is not int or data["version"] != 1 or not isinstance(mode, str)
            or mode not in POLICY_MODES or mode == (history[-1]["mode"] if history else "STANDARD")):
        raise ContinuityError("INVALID_REQUEST", "choose a different supported v1 policy")
    parsed = _parse_all_documents(store.root, state, fid)
    reads = dict(cast(dict[str, str | None], parsed["bytes_digests"]))
    if (data.get("basis_digest") != _completion_basis_digest(fid, state["features"][fid]["cycle"], reads)
            or any(state["documents"].get(k) != v for k, v in reads.items())):
        raise ContinuityError("STALE_REVISION", "inspect current project and Feature")
    reads.update(_governance_read_digests(state))
    record: ApprovalPolicy = {
        "version": 1, "mode": mode, "revision": state["revision"] + 1, "feature_id": fid,
        "source": str(source) if chat_id else "OPENCODE_NATIVE_COMMAND",
        "message_id": chat_id or f"policy:{fid}:{state['revision']}", "session_id": session,
    }
    if preview:
        return {"revision": state["revision"], "decision_proposal": {
            **data, "previous": history[-1]["mode"] if history else "STANDARD", "binding": _digest(reads),
        }}
    if any(p["message_id"] == record["message_id"] for p in history):
        raise ContinuityError("DECISION_AGREEMENT_REQUIRED", "policy confirmation already used")
    candidate = _copy_state(state)
    candidate["approval_policies"] = [*history, record]
    candidate["revision"] = record["revision"]
    store.commit(state, candidate, {}, read_set=reads)
    return {"mode": "COMPOSED", "revision": record["revision"], "approval_policy": record}


def _discontinue(
    store: ContinuityPersistence, state: ContinuityStateData, session: str, data: dict[str, object],
    message_id: str | None, *, source: str = "AGENT_RELAYED",
) -> dict[str, object]:
    """Record a terminal non-delivery outcome without running the acceptance or closure workflow."""
    if message_id is None:
        raise ContinuityError("DECISION_AGREEMENT_REQUIRED", "a protected discontinuation decision is required")
    _keys(data, {"feature_id", "basis_digest", "reason"})
    fid = _selected_feature(state, session, data.get("feature_id"))
    entry = state["features"][fid]
    if entry["status"] != "OPEN":
        raise ContinuityError("FEATURE_NOT_OPEN", "only an open Feature can be discontinued")
    if fid != data.get("feature_id") or fid != _active_feature_id(state, session):
        raise ContinuityError("FEATURE_REQUIRED", "select the exact Feature before discontinuing")
    if state["execution"] is not None:
        raise ContinuityError("OUTCOME_UNKNOWN", "reconcile the checkpoint before discontinuing")
    if fid in state["paused_features"]:
        raise ContinuityError("FEATURE_PAUSED", "resume paused work before discontinuing")
    reason = _text(data.get("reason"), "reason", maximum=1024)
    parsed = _parse_all_documents(store.root, state, fid)
    reads = dict(cast(dict[str, str | None], parsed["bytes_digests"]))
    basis = _completion_basis_digest(fid, entry["cycle"], reads)
    if data.get("basis_digest") != basis or any(state["documents"].get(k) != v for k, v in reads.items()):
        raise ContinuityError("STALE_REVISION", "review the current admitted Feature documents")
    reads.update(_governance_read_digests(state))
    revision = state["revision"] + 1
    if any(item.get("discontinuation", {}).get("message_id") == message_id for item in state["features"].values()):
        raise ContinuityError("DECISION_AGREEMENT_REQUIRED", "discontinuation decision already used")
    candidate = _copy_state(state)
    candidate["revision"] = revision
    target = candidate["features"][fid]
    target["status"] = "CANCELED"
    target["discontinuation"] = {
        "feature_id": fid, "cycle": entry["cycle"], "revision": revision, "outcome": target["status"],
        "reason": reason, "session_id": session, "basis_digest": basis, "message_id": message_id,
        "source": source,
    }
    title = cast(ContinuityFeatureDocument, parsed["spec"])["title"]
    writes = _index_write_selected(store.root, candidate, fid, title)
    store.commit(state, candidate, writes, read_set=reads)
    return {"mode": "COMPOSED", "revision": revision, "discontinuation": target["discontinuation"]}


def _note_context(
    store: ContinuityPersistence, state: ContinuityStateData, feature_id: str,
) -> tuple[str, dict[str, str | None], dict[str, set[str]], set[str]]:
    parsed = _parse_all_documents(store.root, state, feature_id)
    reads = dict(cast(dict[str, str | None], parsed["bytes_digests"]))
    reads.update(_governance_read_digests(state))
    agreements: dict[str, set[str]] = {}
    reusable: set[str] = set()
    for item in _decision_history(store.root, state, {feature_id: parsed}, feature_id):
        if item["active"]:
            key = working_note_key(cast(str, item["question"]))
            agreements.setdefault(key, set()).add(cast(str, item["decision"]))
            if item["source"] not in ("CALLER_SUPPLIED", "MARKDOWN"):
                reusable.add(key)
    basis = _digest([state["repository_id"], feature_id, state["revision"], reads])
    return basis, reads, agreements, reusable


def _working_note_page(
    store: ContinuityPersistence, state: ContinuityStateData, feature_id: str, offset: int,
) -> dict[str, object]:
    basis, _, agreements, _ = _note_context(store, state, feature_id)
    notes = [n for n in reversed(state.get("working_notes", [])) if n["feature_id"] == feature_id]
    if offset > len(notes):
        raise ContinuityError("INVALID_REQUEST", "working note offset exceeds history")
    replaced = {n["supersedes"] for n in notes}
    rows: list[dict[str, object]] = []
    for note in notes[offset:offset + 4]:
        protected = agreements.get(working_note_key(note["question"]), set())
        conflict = bool(protected and protected != {note["answer"]})
        rows.append({**note, "conflict": conflict, "current": note["id"] not in replaced and not conflict})
    end = offset + len(rows)
    return {
        "mode": "COMPOSED", "revision": state["revision"], "feature_id": feature_id,
        **({"approval_policy": state["approval_policies"][-1]} if "approval_policies" in state else {}),
        "note_basis": basis, "work_view": "working_notes", "work_items": rows,
        "work_total": len(notes), "work_next_offset": end if end < len(notes) else None,
    }


def _append_working_note(
    store: ContinuityPersistence, state: ContinuityStateData, session_id: str, data: dict[str, object],
) -> dict[str, object]:
    """Record reported context only. A requirement amendment still uses the change workflow."""
    policies = state.get("approval_policies", [])
    mode = policies[-1]["mode"] if policies else "STANDARD"
    if mode == "EXPLICIT":
        raise ContinuityError("CONFIRMATION_REQUIRED", "use protected clarify for project decisions")
    grouped = "items" in data
    if grouped:
        _keys(data, {"feature_id", "note_basis", "items"})
        if mode != "GROUPED" or type(data["items"]) is not list or not 1 <= len(data["items"]) <= 8:
            raise ContinuityError("INVALID_REQUEST", "GROUPED requires one to eight questions")
        items = cast(list[object], data["items"])
    else:
        _keys(data, {"feature_id", "note_basis", "question", "answer", "supersedes"})
        items = [{k: v for k, v in data.items() if k not in ("feature_id", "note_basis")}]
    fid = _selected_feature(state, session_id, data.get("feature_id"))
    if data.get("feature_id") != fid or _active_feature_id(state, session_id) != fid:
        raise ContinuityError("FEATURE_REQUIRED", "select the exact Feature before recording a working note")
    if state["features"][fid]["status"] != "OPEN" or fid in state["paused_features"]:
        raise ContinuityError("FEATURE_REQUIRED", "working notes require an open, unpaused Feature")
    basis, reads, agreements, reusable = _note_context(store, state, fid)
    if data.get("note_basis") != basis:
        raise ContinuityError("STALE_REVISION", "reread working_notes for this project and Feature")
    history = state.get("working_notes", [])
    added: list[WorkingNote] = []
    seen: set[str] = set()
    reused: list[int] = []
    for index, raw in enumerate(items):
        if type(raw) is not dict:
            raise ContinuityError("INVALID_REQUEST", "expected a question and answer")
        item = cast(dict[str, object], raw)
        _keys(item, {"question", "answer", "supersedes"})
        question = _text(item.get("question"), "question", maximum=512).strip()
        answer = _text(item.get("answer"), "answer", maximum=2048).strip()
        key = working_note_key(question)
        if key in seen:
            raise ContinuityError("INVALID_REQUEST", "questions must be independent and unique")
        seen.add(key)
        if key in agreements and agreements[key] != {answer}:
            raise ContinuityError("DECISION_CONFLICT", "a protected agreement differs. No note was saved")
        prior = next((n for n in reversed(history)
                      if n["feature_id"] == fid and working_note_key(n["question"]) == key), None)
        if grouped and key in reusable:
            if "supersedes" in item:
                raise ContinuityError("INVALID_REQUEST", "reuse the agreement without superseding a note")
            reused.append(index)
            continue
        if item.get("supersedes") != (prior["id"] if prior else None) or (prior and prior["answer"] == answer):
            raise ContinuityError("INVALID_REQUEST", "use the latest working note ID and a changed answer")
        added.append({
            "id": "N-" + uuid4().hex, "feature_id": fid, "revision": state["revision"] + 1,
            "question": question, "answer": answer, "source": "AGENT_REPORTED", "verified": False,
            "supersedes": prior["id"] if prior else None,
        })
    if len(history) + len(added) > 1000:
        raise ContinuityError("LIMIT_EXCEEDED", "working note history limit reached")
    candidate = _copy_state(state)
    if added:
        candidate["working_notes"] = [*history, *added]
        candidate["revision"] += 1
        store.commit(state, candidate, {}, read_set=reads)
    return {"mode": "COMPOSED", "revision": candidate["revision"], **(
        {"working_notes": added, "reused_agreements": reused} if grouped else {"working_note": added[0]}
    )}


def _scoped_clarify(
    store: ContinuityPersistence, state: ContinuityStateData, session_id: str,
    data: dict[str, object], observation_source: ToolDecisionSource | None,
    *, constitution: tuple[str, str | None] | None = None,
    adoption_publication: tuple[dict[str, object], bytes] | None = None,
    adoption_stack: tuple[bytes, str] | None = None,
    constitution_tool: bool = False,
    constitution_before: str | None = None,
    constitution_head: str | None = None,
    constitution_assessed: str | None = None,
) -> dict[str, object]:
    phase = data.get("decision_phase", "apply")
    if phase not in ("preview", "apply"):
        raise ContinuityError("INVALID_REQUEST", "clarify requires decision_phase preview or apply")
    fields = {"decision_phase", "decision_scope", "feature_id", "question", "decision", "supersedes"}
    if _is_gap_decision(data):
        fields.add("adoption_paths")
    observed = observation_source is not None
    _keys(data, fields | {"decision_observation"} if phase == "apply" and observed else fields)
    scope = data.get("decision_scope", "FEATURE")
    feature: ContinuityFeatureDocument | None = None
    feature_id: str | None = None
    candidate = _copy_state(state)
    writes: dict[str, tuple[bytes, str | None]] = {}
    read_set: dict[str, str | None] = dict(_governance_read_digests(state))
    aliases: dict[str, str] = {}
    drafted: dict[str, object] = {}
    if scope == "PROJECT" and "feature_id" not in data:
        relative = PROJECT_DECISIONS_PATH
    elif scope == "FEATURE":
        requested_feature = data.get("feature_id")
        if "feature_id" in data and (not isinstance(requested_feature, str) or not requested_feature):
            raise ContinuityError("FEATURE_REQUIRED", "feature_id must be an exact Feature ID")
        feature_id = _selected_feature(state, session_id, requested_feature)
        entry = state["features"][feature_id]
        if "discontinuation" in entry:
            raise ContinuityError("FEATURE_DISCONTINUED", "discontinued Feature history is read-only")
        relative = f"specs/{entry['directory']}/decisions.md"
        drafted, writes, read_set, aliases = _admit_feature_documents(
            store, state, candidate, feature_id, legacy_preview=phase == "preview",
        )
        if constitution_assessed is None:
            read_set.pop(PROJECT_CONSTITUTION_PATH, None)
        feature = cast(ContinuityFeatureDocument, drafted["spec"])
    else:
        raise ContinuityError("INVALID_REQUEST", "decision_scope must be PROJECT (no feature_id) or FEATURE")
    if constitution_assessed is not None:
        if _document_digest(store.read_document_bytes(PROJECT_CONSTITUTION_PATH)) != constitution_assessed:
            raise ContinuityError("STALE_CONSTITUTION", "the assessed Constitution changed before publication")
        read_set[PROJECT_CONSTITUTION_PATH] = constitution_assessed

    content = store.read_document_bytes(relative)
    if feature_id is None and relative not in state["documents"] and content is not None:
        raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} already exists and is not Core-owned")
    project_owned = PROJECT_DECISIONS_PATH in state["documents"]
    project_content = content if feature_id is None else None
    if feature_id is not None and project_owned:
        project_content = store.read_document_bytes(PROJECT_DECISIONS_PATH)
    project_records = admitted_project_decisions(project_content, state)
    if project_content is not None:
        read_set[PROJECT_DECISIONS_PATH] = sha256(project_content).hexdigest()
        project_content = project_decision_source(project_content, state["documents"].get(PROJECT_DECISIONS_PATH))
    if feature_id is None:
        if not project_owned:
            _check_project_path_claim(
                store, state, PROJECT_DECISIONS_PATH, include_historical=constitution is not None,
            )
        decisions = list(project_records.values())
    else:
        decisions = cast(list[ContinuityDecisionDocument], drafted["decisions"])
    if len(decisions) >= _MAX_DECISIONS:
        raise ContinuityError("LIMIT_EXCEEDED", "decision history limit is exceeded")
    history = state.get("decision_admissions", [])
    supersedes = data.get("supersedes")
    if supersedes is not None and not isinstance(supersedes, str):
        raise ContinuityError("INVALID_DECISION_REFERENCE", "supersedes must identify an active scoped decision here")
    if supersedes is not None and not (constitution_tool and supersedes == constitution_head) and (
        not any(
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
                item for item in cast(list[dict[str, object]], archived.get("gaps", []))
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
    else:
        question, decision = CONSTITUTION_QUESTION, constitution_decision(*constitution)
    proposal: dict[str, object] = {
        "decision_scope": scope, "feature_id": feature_id,
        "supersedes": supersedes,
        "basis_revision": state["revision"],
    }
    if constitution is None:
        extra_paths: set[str] = set()
        if feature is not None:
            tasks = cast(list[ContinuityTaskDocument], drafted["tasks"])
            prefix = f"specs/{state['features'][feature['id']]['directory']}"
            if _completed_scope_changed(state, feature, tasks, document_digests=read_set):
                index = store.read_document_bytes("specs/README.md")
                read_set["specs/README.md"] = None if index is None else sha256(index).hexdigest()
                extra_paths.update(("specs/README.md", f"{prefix}/tasks.md"))
            elif f"{prefix}/spec.md" in writes:
                _stage_task_progress(store, candidate, feature, tasks, writes, read_set)
        proposal.update(
            question=question, decision=decision,
            target_paths=[".evospec/continuity.json", *sorted(writes.keys() | extra_paths | {relative})],
        )
        if gap_paths is not None:
            proposal["adoption_paths"] = gap_paths
    else:
        execution = state["execution"]
        proposal = _constitution_proposal(
            state["revision"], supersedes, None if execution is None else execution["task_id"],
            *constitution, None if adoption_publication is None else adoption_publication[0],
        )
        if PROJECT_CONSTITUTION_PATH not in state["documents"] and "specs/README.md" in state["documents"]:
            proposal["target_paths"] = [*cast(list[str], proposal["target_paths"]), "specs/README.md"]
        if adoption_stack is not None:
            stack_content, stack_basis = adoption_stack
            relative_index = "specs/README.md"
            prior_index = store.read_document_bytes(relative_index)
            read_set.update({relative_index: _document_digest(prior_index), PROJECT_STACK_PATH: None})
            writes[PROJECT_STACK_PATH] = (stack_content, None)
            writes[relative_index] = (stack_index(prior_index, include_constitution=True), read_set[relative_index])
            proposal.update(stack_basis=stack_basis, stack_sha256=sha256(stack_content).hexdigest())
            proposal["target_paths"] = [*cast(list[str], proposal["target_paths"]), PROJECT_STACK_PATH, relative_index]
    if constitution_tool:
        candidate["revision"] += 1
        _stage_constitution(store, state, candidate, writes, read_set)
        if read_set.get(PROJECT_CONSTITUTION_PATH) != constitution_before:
            raise ContinuityError("STALE_CONSTITUTION", "the Constitution changed before recording")
        if PROJECT_DECISIONS_PATH in writes:
            project_content = writes[PROJECT_DECISIONS_PATH][0]
            decisions = _read_project_decisions(project_content)
    # Include the actual decision document as well as the revision in the
    # adapter's preflight fence; direct Markdown edits do not bump revision.
    binding = _decision_binding({
        **proposal, "documents": read_set,
        "decision_document": sha256(content).hexdigest() if content is not None else None,
    }, state, session_id)
    if phase == "preview":
        if constitution is not None:
            # Project the exact serialized size, including a pending human version and the new record.
            _ = _write_project_decision(project_content, candidate, {
                "id": "D-" + "0" * 32, "question": question, "decision": decision,
            })
        return {
            "mode": "COMPOSED", "revision": state["revision"],
            "decision_proposal": {**proposal, "binding": binding},
        }
    message_id = _decision_observation_message(data.get("decision_observation"), binding) if observed else None
    source = observation_source or "CALLER_SUPPLIED"
    if message_id is not None and any(
        (item["source"], item["session_id"], item["message_id"]) == (source, session_id, message_id)
        for item in history
    ):
        raise ContinuityError("DECISION_AGREEMENT_REPLAY", "that decision observation was already consumed")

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
    candidate.setdefault("decision_admissions", []).append(admission)
    if feature_id is not None and feature is not None:
        writes.update(_render_decision_write(store.root, candidate, feature_id, [*decisions, record], feature, aliases))
        parsed = _parse_document_content(writes[relative][0], relative, "decisions", feature_id)["decisions"]
    else:
        writes.update(_write_project_decision(project_content, candidate, record))
        parsed = _read_project_decisions(writes[relative][0])
    if parsed != [*decisions, record]:
        raise ContinuityError("DOCUMENT_DIVERGED", "scoped clarification would not preserve exact decision history")
    if constitution is not None:
        previous = store.read_document_bytes(PROJECT_CONSTITUTION_PATH)
        before = read_set.get(PROJECT_CONSTITUTION_PATH)
        if (None if previous is None else sha256(previous).hexdigest()) != before:
            raise ContinuityError("DOCUMENT_DIVERGED", "Constitution changed before amendment")
        writes[PROJECT_CONSTITUTION_PATH] = (
            constitution[0].encode("utf-8"),
            before,
        )
    if adoption_publication is not None:
        archive = adoption_publication[1]
        writes[PROJECT_ADOPTION_PATH] = (archive, None)

        def adoption_guard() -> None:
            adoption.verify_snapshot(store.root, store.repository_id, archive)
            if store.load() is not None:
                raise ContinuityError("ADOPTION_EXISTING_AUTHORITY", "the target continuity ledger appeared after preflight")
            for path in writes:
                if path != "specs/README.md":
                    _check_project_path_claim(store, state, path, include_historical=True)

        return _publish_mutation(
            store, state, candidate, writes, session_id, decision_id=record["id"],
            commit_guard=adoption_guard, read_set=read_set,
            approved_paths=set(cast(list[str], proposal["target_paths"])) - {".evospec/continuity.json"},
        )
    return _publish_mutation(
        store, state, candidate, writes, session_id, decision_id=record["id"], read_set=read_set,
        stage_governance=False,
        approved_paths=set(cast(list[str], proposal["target_paths"])) - {".evospec/continuity.json"},
    )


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
    _check_project_path_usage(store, state, relative, include_historical=include_historical)


def _check_project_path_usage(
    store: ContinuityPersistence, state: ContinuityStateData, relative: str, *, include_historical: bool,
) -> None:
    if any(
        _project_path_artifact(criterion["check_kind"], criterion["check_target"], relative)
        for owner in state["features"]
        for criterion in _read_feature(store.root, state, owner)["criteria"]
    ) or include_historical and any(
        _project_path_artifact(check["check_kind"], check["check_target"], relative)
        for check in state["checks"]
    ):
        raise ContinuityError("DECISION_PATH_IN_USE", f"{relative} is a current or recorded artifact target")


def _mutate(
    store: ContinuityPersistence, state: ContinuityStateData, operation: str,
    session_id: str, data: dict[str, object],
    *, observed_message_id: str | None = None, constitution_assessed: str | None = None,
    delegated: DelegationEvent | None = None, delegation_guard: Callable[[], None] | None = None,
) -> dict[str, object]:
    root = store.root
    if operation == "status":
        _keys(data, set())
        return _project(store, state, session_id)
    if operation == "upgrade_markdown":
        return _upgrade_markdown(store, state, session_id, data)
    if (operation == "tasks" and set(data) <= {"feature_id"}) or (operation == "use" and not data):
        return _project(store, state, session_id)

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
        plan = _plan_text(data.get("plan", ""))
        docs = _initial_documents(record, task_records, plan)
        writes = _writes_for_feature(root, candidate, record["id"], docs, initial=True)
        writes.update(_index_write(
            root, candidate, new_feature=(record["id"], folder, record["title"]),
        ))
        return _publish_mutation(store, state, candidate, writes, session_id, constitution_assessed=constitution_assessed)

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
        return _publish_mutation(store, state, candidate, writes, session_id, constitution_assessed=constitution_assessed)

    if operation == "accept":
        _keys(data, {"feature_id", "reason", "mandate_id"})
        if not isinstance(data.get("feature_id"), str) or not data["feature_id"]:
            raise ContinuityError(
                "FEATURE_REQUIRED", "accept requires an explicit Feature ID",
            )
    if operation == "resume" and state["execution"] is not None:
        feature_id = _execution_feature(state)
        if data.get("feature_id") is not None and data["feature_id"] != feature_id:
            raise ContinuityError("TASK_MISMATCH", "resume must target the Feature owning the checkpointed Task")
    elif operation == "use" and "feature_selector" in data:
        projection = _project(store, state, session_id)
        if "features" not in projection:
            return projection
        matched = _match_feature(cast(list[dict[str, object]], projection["features"]), data["feature_selector"])
        feature_id = cast(str, matched["id"])
        if "feature_id" in data and data["feature_id"] != feature_id:
            raise ContinuityError("STALE_REVISION", "the Feature selection no longer matches")
    else:
        feature_id = _selected_feature(state, session_id, data.get("feature_id"))
    if "discontinuation" in state["features"][feature_id] and operation != "use":
        raise ContinuityError("FEATURE_DISCONTINUED", "start a new Feature to revisit discontinued work")
    if operation == "complete" and (
        data.get("feature_id") != feature_id or (
            not terminal_identity(session_id, observed_message_id, "complete")
            and _active_feature_id(state, session_id) != feature_id
        )
    ):
        raise ContinuityError("FEATURE_REQUIRED", "complete requires the current active Feature")
    if operation == "resume" and set(data) <= {"feature_id"} and state["features"][feature_id]["status"] == "CLOSED":
        return _project(store, state, session_id)
    if observed_message_id is not None:
        identity = (session_id, observed_message_id)
        if operation == "review_decision":
            used = any(
                (record["session_id"], record.get("verdict_message_id")) == identity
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
    candidate = _copy_state(state)
    if delegated is not None:
        candidate.setdefault("delegation_history", []).append(delegated)
    if operation == "use":
        _keys(data, {"feature_id", "feature_selector", "scope"})
        scope = data.get("scope", "session")
        if scope == "session":
            if candidate["session_features"].get(session_id) == feature_id:
                return _project(store, state, session_id)
            candidate["session_features"][session_id] = feature_id
            return _publish_state_only(store, state, candidate, session_id)
        if scope != "worktree":
            raise ContinuityError("INVALID_REQUEST", "selection scope must be session or worktree")
        if candidate["default_feature_id"] == feature_id:
            return _project(store, state, session_id)
        candidate["default_feature_id"] = feature_id
        return _publish_mutation(store, state, candidate, _index_write(root, candidate), session_id, stage_governance=False)
    recovering_attempt = (
        operation == "implement" and data.get("phase") == "report"
        or operation == "resume" and data.get("reconcile") in ("COMPLETE", "INCOMPLETE")
    )
    try:
        if recovering_attempt:
            _ = _constitution_history(store, state)
            if PROJECT_DECISIONS_PATH in state["documents"]:
                _ = admitted_project_decisions(store.read_document_bytes(PROJECT_DECISIONS_PATH), state)
        parsed, writes, read_set, aliases = _admit_feature_documents(store, state, candidate, feature_id)
    except ContinuityError as error:
        if error.code in ("DOCUMENT_DIVERGED", "IDENTITY_CONFLICT", "EXECUTION_BUSY"):
            if operation == "implement" and data.get("phase") == "report":
                return _report_attempt_state_only(store, state, state["revision"], session_id, data)
            if operation == "resume" and data.get("reconcile") in ("COMPLETE", "INCOMPLETE"):
                return _reconcile_attempt_state_only(store, state, state["revision"], session_id, data)
        raise
    feature = cast(ContinuityFeatureDocument, parsed["spec"])
    tasks = cast(list[ContinuityTaskDocument], parsed["tasks"])
    decisions = cast(list[ContinuityDecisionDocument], parsed["decisions"])
    if delegated is not None and (writes or aliases or delegated["statement"]["basis_digest"] != _completion_basis_digest(
        feature_id, state["features"][feature_id]["cycle"], cast(dict[str, str | None], parsed["bytes_digests"]),
    )):
        raise ContinuityError("STALE_PROPOSAL", "a delegated decision cannot admit document changes")
    # IDs shown by a read-only preview can be named on the continuation that admits them.
    data = {
        key: (
            aliases.get(value, value) if isinstance(value, str)
            else [aliases.get(item, item) if isinstance(item, str) else item for item in cast(list[object], value)]
            if type(value) is list else value
        ) if key in ("task_id", "task_ids", "increment_id", "increment_ids", "criteria_ids", "criterion_id", "depends_on")
        else value
        for key, value in data.items()
    }
    commit_guard: Callable[[], None] | None = delegation_guard
    previous_spec: ContinuityFeatureDocument | None = None
    spec_path = f"specs/{state['features'][feature_id]['directory']}/spec.md"
    if (
        operation in ("plan", "change") and state["features"][feature_id]["status"] == "CLOSED"
        and read_set[spec_path] == state["documents"].get(spec_path)
    ):
        previous_spec = deepcopy(feature)

    if operation == "plan":
        _keys(data, {"feature_id", "plan", "criterion_bindings", "increments", "tasks"})
        if {"increments", "tasks", "criterion_bindings"} & data.keys() and candidate["execution"] is not None and _execution_feature(candidate) == feature_id:
            raise ContinuityError("EXECUTION_BUSY", "reconcile this Feature's checkpoint before changing its work")
        if "increments" in data or "tasks" in data:
            _organize_work(candidate, feature, tasks, data)
        if "criterion_bindings" in data:
            _bind_criteria(feature["criteria"], data["criterion_bindings"], state)
        if "criterion_bindings" in data or "increments" in data:
            writes.update(_render_spec_write(root, candidate, feature_id, feature, aliases))
        if "tasks" in data and tasks:
            writes.update(_render_task_write(root, candidate, feature_id, tasks, feature, writes, aliases))
        if "plan" in data:
            plan = _plan_text(data["plan"])
            writes.update(_render_plan_write(root, candidate, feature_id, feature, plan))
        if not writes:
            raise ContinuityError("INVALID_REQUEST", "supply plan, increments, tasks, criterion_bindings, or edit the managed Markdown")

    elif operation in ("tasks", "converge"):
        if operation == "converge":
            _keys(data, {"feature_id", "task_title", "task_description", "increment_id", "criteria_ids", "mandate_id"})
            if "criteria_ids" not in data:
                raise ContinuityError("INVALID_REQUEST", "convergence must name the exact criteria that need correction")
            if candidate["execution"] is not None or feature_id in candidate["paused_features"]:
                raise ContinuityError("EXECUTION_BUSY", "resume or reconcile existing work before adding a correction")
        else:
            _keys(data, {
                "feature_id", "task_title", "task_description", "increment_id",
                "criteria_ids", "depends_on", "mandate_id",
            })
        if "task_title" not in data:
            if operation == "converge":
                raise ContinuityError("INVALID_REQUEST", "convergence needs a bounded correction Task")
            return _project(store, state, session_id)
        mandate = None if operation == "converge" and "mandate_id" not in data else _validate_mandate_request(
            candidate, feature_id, data, feature, tasks,
        )
        if candidate["execution"] is not None and _execution_feature(candidate) == feature_id:
            raise ContinuityError("EXECUTION_BUSY", "reconcile this Feature's checkpoint before adding work")
        before = len(tasks)
        _organize_work(candidate, feature, tasks, {"tasks": [{
            "title": data["task_title"], "description": data.get("task_description", ""),
            "criteria_ids": data.get("criteria_ids"), "depends_on": data.get("depends_on", []),
            "increment_id": data.get("increment_id"),
        }]})
        new_task = tasks[before]
        if mandate is not None and (
            not _mandate_allows_task(mandate, new_task)
            or any(not _mandate_allows_task(mandate, _by_id(tasks, dependency, "T", "depends_on"))
                   for dependency in new_task["depends_on"])
        ):
            raise ContinuityError("MANDATE_SCOPE", "new work and dependencies must stay within the active mandate")
        _record_mandate_task(mandate, new_task)
        writes.update(_render_task_write(root, candidate, feature_id, tasks, feature, writes, aliases))

    elif operation == "implement":
        _keys(data, {
            "feature_id", "task_id", "phase", "report", "result", "mandate_id",
            "mode", "close_feature", "replace_mandate_id", "task_ids",
            "increment_ids", "criterion_bindings", "implementation_basis",
        })
        task_id = data.get("task_id")
        phase = data.get("phase", "queue")
        if "implementation_basis" in data:
            if phase != "start":
                raise ContinuityError("INVALID_REQUEST", "implementation basis is only for start")
            if data["implementation_basis"] != _digest(parsed["bytes_digests"]):
                raise ContinuityError("STALE_REVISION", "implementation documents changed since preflight")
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
            if candidate["features"][feature_id]["status"] == "CLOSED":
                if writes:
                    return _publish_mutation(store, state, candidate, writes, session_id, read_set=read_set,
                                             constitution_assessed=constitution_assessed)
                return _project(store, state, session_id)
            if current_mandate is None and not writes and not (
                {"mode", "task_ids", "increment_ids", "criterion_bindings", "replace_mandate_id", "close_feature"} & data.keys()
            ):
                task_views = tuple(_continuity_task_view(task) for task in tasks)
                if not continuity_close_blockers(
                    _continuity_state_view(state), feature_id, {"status": "OPEN"},
                    _continuity_feature_view(feature, state, tasks), task_views,
                ):
                    return _project(store, state, session_id)
            partial_scope = current_mandate if current_mandate is not None and current_mandate["mode"] == "PARTIAL" else None
            mode = data.get(
                "mode",
                "PARTIAL" if (
                    "task_ids" in data or "increment_ids" in data or partial_scope is not None
                ) else "ALL",
            )
            if mode not in ("ALL", "PARTIAL"):
                raise ContinuityError(
                    "INVALID_REQUEST", "implement start mode must be ALL or PARTIAL",
                )
            close_feature = data.get("close_feature", False)
            if type(close_feature) is not bool:
                raise ContinuityError("INVALID_REQUEST", "close_feature must be a boolean")
            external_dependencies: list[str] = []

            def require_completed_dependencies() -> None:
                if not external_dependencies:
                    return
                dependency_state = _continuity_state_view(candidate)
                dependency_feature = _continuity_feature_view(feature, candidate, tasks)
                dependency_tasks = tuple(_continuity_task_view(item) for item in tasks)
                by_id = {task["id"]: task for task in dependency_tasks}
                for identity in external_dependencies:
                    if continuity_task_status(
                        dependency_state, dependency_feature, by_id[identity], dependency_tasks,
                    ) != "COMPLETED":
                        raise ContinuityError(
                            "MANDATE_DEPENDENCY_SCOPE",
                            f"unfinished prerequisite Task {identity} is outside the selected scope; "
                            "complete it first or explicitly include it",
                        )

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
                    writes.update(_render_task_write(root, candidate, feature_id, tasks, feature, writes, aliases))
                selected_tasks = tasks
                criteria_scope = feature["criteria"]
                increment_scope = feature["increments"]
                task_scope: list[ContinuityMandateTaskReference] = []
            else:
                inherited = partial_scope if not {"task_ids", "increment_ids"} & data.keys() else None
                if close_feature:
                    raise ContinuityError(
                        "INVALID_REQUEST", "a partial mandate cannot request whole-Feature closure",
                    )
                bound_task_ids = _id_list(
                    data.get("task_ids", [] if inherited is None else inherited.get("task_ids", [])),
                    "task_ids", "T",
                    {item["id"] for item in tasks},
                )
                bound_increment_ids = _id_list(
                    data.get("increment_ids", [] if inherited is None else inherited.get("increment_ids", [])),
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
                external_dependencies = [
                    dependency for dependency in continuity_task_prerequisites(
                        {task["id"]: task["depends_on"] for task in tasks},
                        (task["id"] for task in selected_tasks),
                    ) if dependency not in selected_task_ids
                ]
                selected_criteria_ids = {
                    criterion_id for task in selected_tasks
                    for criterion_id in task["criteria_ids"]
                }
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
                writes.update(_render_spec_write(root, candidate, feature_id, feature, aliases))
            replace_id = data.get("replace_mandate_id")
            if current_mandate is not None:
                same_bounds = (
                    current_mandate["mode"] == mode
                    and current_mandate.get("task_ids", []) == bound_task_ids
                    and current_mandate.get("increment_ids", []) == bound_increment_ids
                )
                same_scope = (
                    current_mandate["feature_id"] == feature_id
                    and _mandate_scope_matches(current_mandate, feature)
                    and _mandate_task_scope_matches(current_mandate, tasks)
                    and current_mandate["close_feature"] == close_feature
                    and same_bounds
                )
                if replace_id not in (None, current_mandate["id"]):
                    raise ContinuityError(
                        "MANDATE_MISMATCH",
                        "replacement must name the current mandate for this Feature" if same_scope
                        else "the supplied replacement is not the current implementation scope",
                    )
                if same_scope:
                    require_completed_dependencies()
                    if writes:
                        return _publish_mutation(store, state, candidate, writes, session_id, read_set=read_set,
                                                 constitution_assessed=constitution_assessed)
                    return _project(store, state, session_id)
                if _pending_detour(candidate, feature_id) is not None:
                    raise ContinuityError(
                        "MANDATE_ACTIVE",
                        "resolve the pending detour before replacing its implementation mandate",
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
            require_completed_dependencies()
            return _publish_mutation(store, state, candidate, writes, session_id, read_set=read_set,
                                     constitution_assessed=constitution_assessed)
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
            if candidate["features"][feature_id]["status"] == "CLOSED":
                raise ContinuityError("FEATURE_COMPLETED", "admit the requested change before starting new work")
            execution = candidate["execution"]
            if execution is not None:
                raise ContinuityError(
                    "EXECUTION_BUSY",
                    "one Task attempt is already unresolved for this worktree; reconcile it before dispatch",
                )
            if feature_id in candidate["paused_features"]:
                raise ContinuityError("FEATURE_PAUSED", "resume the selected Feature before dispatch")
            if not continuity_task_eligible(
                _continuity_state_view(candidate),
                _continuity_feature_view(feature, candidate, tasks),
                tuple(_continuity_task_view(item) for item in tasks),
                _continuity_task_view(task),
            ):
                raise ContinuityError("TASK_NOT_ELIGIBLE", "Task is not ready or a prerequisite is unfinished or blocked")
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
            observation_criteria = {
                criterion["id"]: _digest(_verification_basis(candidate, feature, task, criterion))
                for criterion in feature["criteria"]
                if criterion["id"] in task["criteria_ids"] and criterion["check_kind"] == "observed-shell"
            }
            if observation_criteria:
                entry["observation_start_ms"] = time_ns() // 1_000_000
                entry["observation_criteria"] = observation_criteria
            if mandate is not None:
                entry["mandate_id"] = mandate["id"]
            candidate["attempts"].append(entry)
            execution_record: ContinuityExecution = {
                "task_id": task["id"], "attempt": attempt, "session_id": session_id,
                "status": "OUTCOME_UNKNOWN",
            }
            candidate["execution"] = execution_record
            writes.update(_render_task_write(root, candidate, feature_id, tasks, feature, writes, aliases))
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
                _end_observation_window(entry)
                entry["reported_revision"] = state["revision"] + 1
                entry["reported_by_session_id"] = session_id
            writes.update(_render_task_write(root, candidate, feature_id, tasks, feature, writes, aliases))
        else:
            raise ContinuityError("INVALID_REQUEST", "implement phase must be start, queue, begin, or report")

    elif operation == "verify":
        criterion, task, mandate = _verification_target(candidate, feature, tasks, data, receipt=True)
        basis = _verification_basis(candidate, feature, task, criterion)
        if "verification_basis" in data and data["verification_basis"] != basis:
            raise ContinuityError("STALE_CRITERION", "the exact verification basis changed before recording")
        task_id = task["id"]
        method = criterion["check_kind"]
        source: str
        evidence_status: str
        artifact_present: bool | None = None
        artifact_sha256: str | None = None
        report: str | None = None
        shell_observation = None
        observation_key = "bounded_observation"
        python_observation = data.get(observation_key)
        if method in ("python-unittest", "node-test", "observed-shell"):
            _keys(data, {
                "feature_id", "criterion_id", "exit_code", "output_sha256",
                "check_kind", "check_target", "task_id",
                "mandate_id", "verification_basis",
            } | ({"shell_observation"} if method == "observed-shell" else set())
              | ({observation_key} if method == "python-unittest" else set()))
            exit_code = data.get("exit_code")
            if type(exit_code) is not int or not 0 <= exit_code <= 255:
                raise ContinuityError("INVALID_REQUEST", "check exit code must be between 0 and 255")
            output_digest = data.get("output_sha256")
            if not isinstance(output_digest, str) or re.fullmatch(r"[0-9a-f]{64}", output_digest) is None:
                raise ContinuityError("INVALID_REQUEST", "check output digest must be a SHA-256 value")
            evidence_status = "VERIFIED" if exit_code == 0 else "FAILED"
            source = "CALLER_FORWARDED_UNATTESTED"
            if observation_key in data:
                from .bounded_check import TestObservation, TestScope, snapshot

                if (
                    not isinstance(python_observation, TestObservation) or mandate is None
                    or python_observation.scope.attempt != _direct_attempt(state, feature, task)
                    or python_observation.scope != TestScope(
                        store.root, state["revision"], feature_id, mandate["id"], task_id,
                        criterion["id"], criterion["check_target"], python_observation.scope.attempt,
                    )
                    or python_observation.exit_code != exit_code or python_observation.output_sha256 != output_digest
                    or data.get("verification_basis") != basis
                ):
                    raise ContinuityError("OBSERVATION_REQUIRED", "expected a current bounded Python observation")
                source = "CLI_PYTHON_OBSERVED"

                def assert_python_inputs() -> None:
                    if snapshot(store.root) != python_observation.inputs:
                        raise ContinuityError("OBSERVATION_STALE", "Python inputs changed during verification")

                assert_python_inputs()
                commit_guard = assert_python_inputs
            if method == "observed-shell":
                attempt_number, origin, window = _observation_attempt(state, feature, task, criterion)
                observed = data.get("shell_observation")
                if (
                    data.get("verification_basis") != basis or not continuity_shell_observation_valid(observed)
                    or observed["completed_ms"] > time_ns() // 1_000_000 or observed["attempt"] != attempt_number
                    or (
                        (observed["prepared_revision"] != state["revision"] or observed["session_id"] != session_id)
                        if "prepared_revision" in observed else (
                            window is None or observed["session_id"] != origin
                            or not window[0] <= observed["started_ms"] <= observed["completed_ms"] < window[1]
                        )
                    )
                ):
                    raise ContinuityError("OBSERVATION_REQUIRED", "a current attributable terminal shell result is required")
                if any(
                    old["criterion_id"] == criterion["id"]
                    and (prior := old.get("shell_observation")) is not None
                    and (
                        (prior["session_id"], prior["call_id"]) == (observed["session_id"], observed["call_id"])
                        or old["task_id"] == task_id and prior["attempt"] == observed["attempt"]
                        and prior["started_ms"] >= observed["started_ms"]
                    )
                    for old in state["checks"]
                ):
                    raise ContinuityError("STALE_OBSERVATION", "this criterion already has this or a newer shell result")
                shell_observation = observed
                source = "OPENCODE_SHELL_OBSERVED"
        elif method == "artifact-present":
            _keys(data, {
                "feature_id", "criterion_id", "check_kind", "check_target",
                "task_id", "mandate_id", "verification_basis",
            })
            target = criterion["check_target"]
            if (
                target.casefold() in {path.casefold() for path in candidate["documents"]}
                or target.casefold() == "specs/readme.md"
                or _managed_project_artifact(candidate, method, target)
            ):
                raise ContinuityError(
                    "UNSAFE_ARTIFACT", "artifact evidence cannot target a Core-managed document",
                )
            artifact_sha256 = store.artifact_hash(target)
            artifact_present = artifact_sha256 is not None

            def assert_artifact_observation() -> None:
                if store.artifact_hash(target) != artifact_sha256:
                    raise ContinuityError("STALE_ARTIFACT", "the exact artifact changed before recording")

            commit_guard = assert_artifact_observation
            evidence_status = "VERIFIED" if artifact_present else "FAILED"
            source = "CORE_OBSERVED"
        elif method == "review":
            _keys(data, {
                "feature_id", "criterion_id", "check_kind", "check_target",
                "task_id", "mandate_id", "report", "verification_basis",
            })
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
            "outcome_digest": _digest(_definition_prose(feature["outcome"])),
            "task_digest": _digest(task),
            "feature_id": feature_id,
            "feature_cycle": feature_cycle,
            "purpose": criterion["description"],
            "evidence_status": evidence_status,
            "source": source,
            "evidence_ref": (
                f"continuity:{feature_id}:{feature_cycle}:{criterion['id']}:{recorded_revision}"
            ),
        }
        increment_digest = continuity_increment_digest(feature["increments"], task["increment_id"], reflow=True)
        if increment_digest is not None:
            check["increment_digest"] = increment_digest
        if method in ("python-unittest", "node-test", "observed-shell"):
            check["exit_code"] = cast(int, data["exit_code"])
            check["output_sha256"] = cast(str, data["output_sha256"])
            if shell_observation is not None:
                check["shell_observation"] = shell_observation
            if python_observation is not None:
                from .bounded_check import TestObservation

                assert isinstance(python_observation, TestObservation)
                check["direct_attempt"] = python_observation.scope.attempt
                check["python_inputs_sha256"] = python_observation.inputs
        elif method == "artifact-present":
            assert artifact_present is not None
            check["artifact_present"] = artifact_present
            if artifact_sha256 is not None:
                check["artifact_sha256"] = artifact_sha256
        elif report is not None:
            check["report"] = report
            # A descriptive or unavailable target remains reviewable by a person.
            if delegation.grant_status(root, state, feature_id)["state"] in ("ACTIVE", "AUTO_AVAILABLE"):
                try:
                    digest = store.artifact_hash(criterion["check_target"])
                except ContinuityError:
                    digest = None
                check["review_sha256"] = digest
        if mandate is not None:
            check["mandate_id"] = mandate["id"]
        candidate["checks"].append(check)
        writes.update(_render_task_write(root, candidate, feature_id, tasks, feature, writes, aliases))

    elif operation == "review_decision":
        _keys(data, {"feature_id", "mandate_id", "basis_digest", "decisions"})
        if state["features"][feature_id]["status"] != "OPEN":
            raise ContinuityError("FEATURE_COMPLETED", "no new review decision is needed for completed work")
        if data.get("basis_digest") != _completion_basis_digest(
            feature_id, state["features"][feature_id]["cycle"],
            cast(dict[str, str | None], parsed["bytes_digests"]),
        ):
            raise ContinuityError("STALE_REVISION", "review requires the presented document basis")
        mandate = _validate_mandate_request(
            candidate, feature_id, data, feature, tasks,
        )
        if mandate is not None and not _mandate_scope_matches(mandate, feature):
            raise ContinuityError(
                "MANDATE_STALE_SCOPE", "review decision is outside the current mandate scope",
            )
        group = data.get("decisions")
        if type(group) is not list or not 1 <= len(group) <= 200:
            raise ContinuityError("INVALID_REQUEST", "review requires a bounded nonempty decision set")
        assert observed_message_id is not None
        view_state = _continuity_state_view(state)
        view_feature = _continuity_feature_view(feature, state, tasks)
        view_tasks = tuple(_continuity_task_view(item) for item in tasks)
        by_task = {task["id"]: task for task in tasks}
        reports = {check["evidence_ref"]: check for check in state["checks"] if "evidence_ref" in check}
        accepted = {
            record["evidence_ref"] for record in state.get("review_decisions", [])
            if record.get("verdict_message_id") and record["decision"] == "ACCEPTED"
        }
        seen: set[str] = set()
        for item in cast(list[object], group):
            if type(item) is not dict:
                raise ContinuityError("INVALID_REQUEST", "review decision must be an object")
            ballot = cast(dict[str, object], item)
            _keys(ballot, {"criterion_id", "evidence_ref", "decision", "reason"})
            criterion = _by_id(feature["criteria"], ballot.get("criterion_id"), "C", "criterion_id")
            if criterion["check_kind"] != "review":
                raise ContinuityError("INVALID_REVIEW_DECISION", "only review criteria can receive review decisions")
            ref = ballot.get("evidence_ref")
            if not isinstance(ref, str) or ref in seen:
                raise ContinuityError("INVALID_REQUEST", "review report references must be unique")
            seen.add(ref)
            report_source = reports.get(ref)
            report_task_id = None if report_source is None else report_source.get("task_id")
            review_task = by_task.get(report_task_id) if isinstance(report_task_id, str) else None
            if report_source is None or review_task is None or ref in accepted:
                raise ContinuityError("REVIEW_EVIDENCE_STALE", "review requires an undecided current Task report")
            current = continuity_current_checks(
                view_state, view_feature, tasks=view_tasks, task_id=review_task["id"],
            ).get(criterion["id"])
            if (
                current is None or current["status"] != "REPORTED" or current["evidence_ref"] != ref
                or _review_report_superseded(state, review_task["id"], current.get("recorded_revision"))
            ):
                raise ContinuityError("REVIEW_EVIDENCE_STALE", "review requires the exact current report")
            verdict, reason = ballot.get("decision"), ballot.get("reason", "")
            if verdict not in ("ACCEPTED", "REJECTED"):
                raise ContinuityError("INVALID_REQUEST", "decision must be ACCEPTED or REJECTED")
            review: ContinuityReviewDecision = {
                "id": _new_id("D", candidate),
                "feature_id": feature_id,
                "feature_cycle": cast(int, current["feature_cycle"]),
                "criterion_id": criterion["id"],
                "criterion_digest": _digest(criterion),
                "evidence_ref": ref,
                "task_id": review_task["id"],
                "task_digest": cast(str, current["task_digest"]),
                "mandate_id": cast(str | None, current.get("mandate_id")),
                "decision": cast(str, verdict),
                "reason": _text(reason, "reason", maximum=2048, allow_empty=reason == ""),
                "revision": state["revision"] + 1,
                "session_id": session_id,
                "verdict_message_id": observed_message_id,
            }
            candidate.setdefault("review_decisions", []).append(review)
        writes.update(_render_task_write(root, candidate, feature_id, tasks, feature, writes, aliases))

    elif operation in ("accept", "close", "complete"):
        if operation != "accept":
            _keys(data, {"feature_id", "mandate_id", "acceptance_id", "record_acceptance", "basis_digest"}
                  if operation == "complete" else {"feature_id", "mandate_id", "acceptance_id"})
        feature_state = candidate["features"][feature_id]
        if operation == "complete" and data.get("basis_digest") != _completion_basis_digest(
            feature_id, feature_state["cycle"],
            cast(dict[str, str | None], parsed["bytes_digests"]),
        ):
            raise ContinuityError("STALE_REVISION", "completion requires the exact approved document basis")
        if feature_state["status"] == "CLOSED":
            if operation == "complete":
                return _project(store, state, session_id)
            raise ContinuityError(
                "FEATURE_COMPLETED" if operation == "accept" else "ALREADY_CLOSED",
                "Feature is already closed in this cycle",
            )
        acceptance = _latest_acceptance(state, feature_id, feature_state["cycle"])
        acceptance_id = data.get("acceptance_id")
        record_acceptance = data.get("record_acceptance", False)
        if type(record_acceptance) is not bool:
            raise ContinuityError("INVALID_REQUEST", "record_acceptance must be boolean")
        accepted_scope = (
            operation != "accept" and not record_acceptance and acceptance is not None
            and acceptance["id"] == acceptance_id and acceptance["mandate_id"] == data.get("mandate_id")
            and _acceptance_definition_current(acceptance, feature, tasks)
        )
        mandate = _validate_mandate_request(
            candidate, feature_id, data, feature, tasks, equivalent_accepted_scope=accepted_scope,
        )
        # Complete checks every task, even outside the last implementation.
        if operation != "complete" and mandate is not None and mandate["mode"] == "PARTIAL":
            verb = "CLOSE" if operation == "close" else "ACCEPT"
            raise ContinuityError(
                f"PARTIAL_MANDATE_CANNOT_{verb}", "partial work cannot complete the whole Feature",
            )
        mandate_id = None if mandate is None else mandate["id"]
        state_view = _continuity_state_view(state)
        feature_view = _continuity_feature_view(feature, candidate, tasks)
        if accepted_scope:
            feature_view["mandate_scope_current"] = True
        task_views = tuple(_continuity_task_view(item) for item in tasks)

        def assert_current_artifacts() -> None:
            if stale := continuity_stale_artifacts(state_view, feature_view, task_views, store.evidence_hash):
                raise ContinuityError(
                    "CLOSE_BLOCKED" if operation == "close" else "ACCEPTANCE_BLOCKED",
                    "verified artifact is missing or changed: " + ", ".join(sorted(set(stale.values()))),
                )

        if any(item["check_kind"] == "artifact-present" for item in feature["criteria"]):
            assert_current_artifacts()
            commit_guard = delegation_guard or assert_current_artifacts
        coverage = continuity_objective_coverage(state_view, feature_view, task_views)
        blockers = continuity_close_blockers(
            state_view, feature_id, {"status": feature_state["status"]}, feature_view, task_views, coverage,
        )
        if blockers:
            raise ContinuityError("CLOSE_BLOCKED" if operation == "close" else "ACCEPTANCE_BLOCKED", "; ".join(blockers))
        basis = _acceptance_basis(
            state, feature_id, feature, tasks, mandate_id, coverage, require_observed_reviews=operation == "complete" or delegated is not None,
        ) if operation in ("accept", "complete") else None
        current_acceptance = acceptance is not None and _acceptance_matches_current(
            state, acceptance, feature_id, feature, tasks, mandate_id, coverage, basis=basis,
        )
        if record_acceptance or operation == "accept":
            if record_acceptance:
                if current_acceptance:
                    raise ContinuityError("STALE_REVISION", "reuse the existing current acceptance")
                if (
                    not isinstance(acceptance_id, str) or not acceptance_id.startswith("D-")
                    or _ID.fullmatch(acceptance_id) is None or acceptance_id in candidate["ids"]
                ):
                    raise ContinuityError("INVALID_REQUEST", "complete requires a new exact acceptance ID")
                new_acceptance_id = acceptance_id
                candidate["ids"].append(new_acceptance_id)
            else:
                new_acceptance_id = _new_id("D", candidate)
            assert basis is not None
            criteria, accepted_tasks, increment_coverage = basis
            new_acceptance: ContinuityAcceptance = {
                "id": new_acceptance_id, "feature_id": feature_id, "cycle": feature_state["cycle"],
                "basis_revision": state["revision"], "revision": state["revision"] + 1,
                "session_id": session_id,
                "reason": "Confirmed in the EvoSpec terminal." if terminal_identity(session_id, observed_message_id, "complete")
                else "Explicit acceptance and closure relayed by the agent." if str(observed_message_id).startswith("agent-relay:")
                else "Requested through /evospec.complete." if record_acceptance
                else _text(data.get("reason"), "reason", maximum=2048),
                "mandate_id": mandate_id, "outcome_digest": _acceptance_definition_digest(feature, tasks),
                "criteria": criteria, "tasks": accepted_tasks, "increment_coverage": increment_coverage,
            }
            if observed_message_id is not None:
                new_acceptance["observed_message_id"] = observed_message_id
            candidate.setdefault("acceptances", []).append(new_acceptance)
            acceptance = new_acceptance
        elif acceptance is None or acceptance["id"] != acceptance_id:
            raise ContinuityError("ACCEPTANCE_REQUIRED", "close requires the exact latest acceptance for this cycle")
        elif not current_acceptance:
            raise ContinuityError("ACCEPTANCE_STALE", "accepted criteria, checks, Tasks, Increments, or scope changed")
        if operation == "accept":
            return _publish_mutation(store, state, candidate, writes, session_id, read_set=read_set,
                                     commit_guard=commit_guard, stage_governance=delegated is None)
        receipt: ContinuityClosure = {
            "id": _new_id("D", candidate), "feature_id": feature_id, "cycle": feature_state["cycle"],
            "revision": state["revision"] + 1, "session_id": session_id,
            "criteria": [{"id": item["id"], "digest": _digest(item)} for item in feature["criteria"]],
            "acceptance_id": acceptance["id"], "basis_revision": acceptance["basis_revision"], "mandate_id": mandate_id,
        }
        if observed_message_id is not None:
            receipt["observed_message_id"] = observed_message_id
        candidate["closures"].append(receipt)
        feature_state["status"] = "CLOSED"
        writes.update(_render_task_write(root, candidate, feature_id, tasks, feature, writes, aliases))
        writes.update(_index_write_selected(root, candidate, feature_id, feature["title"]))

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
            _end_observation_window(entry)
            entry["reported_revision"] = state["revision"] + 1
            entry["reported_by_session_id"] = session_id
            candidate["execution"] = None
            writes.update(_render_task_write(root, candidate, feature_id, tasks, feature, writes, aliases))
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
            writes.update(_render_decision_write(root, candidate, feature_id, decisions, feature, aliases))
            pending_detour["result"] = detour_result
            pending_detour["reported_by_session_id"] = session_id
            pending_detour["resolved_revision"] = state["revision"] + 1
        candidate["paused_features"] = sorted(
            item for item in candidate["paused_features"] if item != feature_id
        )
        candidate["pause_reasons"].pop(feature_id, None)

    elif operation == "change":
        _keys(data, {
            "feature_id", "outcome", "criteria", "task_title", "task_description",
            "increment_id", "criteria_ids", "mandate_id",
        })
        if "mandate_id" in data:
            _require_mandate_id(candidate, feature_id, data)
        if candidate["execution"] is not None and _execution_feature(candidate) == feature_id:
            raise ContinuityError("EXECUTION_BUSY", "reconcile this Feature's checkpoint before changing its work")
        changed = _amend_feature(feature, data, candidate)
        if "task_title" not in data:
            if {"task_description", "criteria_ids", "increment_id"} & data.keys():
                raise ContinuityError("INVALID_REQUEST", "Task details require task_title")
            if changed != feature:
                writes.update(_render_spec_write(root, candidate, feature_id, changed, aliases))
            if not writes:
                return _project(store, state, session_id)
            return _publish_mutation(
                store, state, candidate, writes, session_id, read_set=read_set, refresh_index=True,
                previous_spec=previous_spec, constitution_assessed=constitution_assessed,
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
        if len(tasks) >= _MAX_TASKS:
            raise ContinuityError("LIMIT_EXCEEDED", "Feature Task limit is exceeded")
        tasks.append(task)
        candidate["task_states"][task["id"]] = {"attempts": 0}
        writes.update(_render_spec_write(root, candidate, feature_id, changed, aliases))
        writes.update(_render_task_write(root, candidate, feature_id, tasks, changed, writes, aliases))
        feature = changed

    else:
        raise ContinuityError("INVALID_OPERATION", "unsupported continuity operation")

    return _publish_mutation(
        store, state, candidate, writes, session_id,
        commit_guard=commit_guard, read_set=read_set, refresh_index=operation in ("plan", "change"),
        stage_governance=operation != "complete" and delegated is None,
        receipt_feature=feature_id if operation in ("complete", "close") else None,
        previous_spec=previous_spec, constitution_assessed=constitution_assessed,
    )


def _publish_mutation(
    store: ContinuityPersistence, state: ContinuityStateData,
    candidate: ContinuityStateData, writes: dict[str, tuple[bytes, str | None]],
    session_id: str, *, commit_guard: Callable[[], None] | None = None,
    decision_id: str | None = None,
    read_set: dict[str, str | None] | None = None,
    refresh_index: bool = False,
    receipt_feature: str | None = None,
    stage_governance: bool = True,
    approved_paths: set[str] | None = None,
    previous_spec: ContinuityFeatureDocument | None = None,
    constitution_assessed: str | None = None,
) -> dict[str, object]:
    candidate["revision"] = state["revision"] + 1
    if read_set is None:
        read_set = dict(_governance_read_digests(state))
    if stage_governance and PROJECT_CONSTITUTION_PATH not in writes:
        _stage_constitution(store, state, candidate, writes, read_set, constitution_assessed=constitution_assessed)
    if (
        PROJECT_CONSTITUTION_PATH in writes and PROJECT_CONSTITUTION_PATH not in state["documents"]
        and "specs/README.md" in state["documents"] and "specs/README.md" not in writes
    ):
        writes.update(_index_write(store.root, candidate, include_constitution=True))
        read_set["specs/README.md"] = state["documents"]["specs/README.md"]
    governed_preparation = PROJECT_CONSTITUTION_PATH in state["documents"] and any(
        mandate["recorded_revision"] == candidate["revision"]
        for mandate in candidate.get("mandates", {}).values()
    )
    changed_directories = {path.split("/")[1] for path in writes if path.count("/") == 2}
    for feature_id, entry in candidate["features"].items():
        if entry["directory"] in changed_directories:
            parsed = _parse_all_documents(store.root, candidate, feature_id, writes=writes, artifact_hash=store.evidence_hash)
            prior = state["features"].get(feature_id)
            if prior is None:
                continue
            feature = cast(ContinuityFeatureDocument, parsed["spec"])
            tasks = cast(list[ContinuityTaskDocument], parsed["tasks"])
            spec_path = f"specs/{entry['directory']}/spec.md"
            reopened = prior["status"] == "CLOSED" and _completed_scope_changed(
                state, feature, tasks,
                document_digests=cast(dict[str, str | None], parsed["bytes_digests"]),
                previous_spec=previous_spec if previous_spec is not None and previous_spec["id"] == feature_id else None,
            )
            if reopened:
                previous = next(
                    item for item in reversed(state["closures"])
                    if item["feature_id"] == feature_id and item["cycle"] == prior["cycle"]
                )
                entry["status"] = "OPEN"
                entry["cycle"] += 1
                candidate["reopens"].append({
                    "feature_id": feature_id, "cycle": entry["cycle"], "previous_closure_id": previous["id"],
                    "session_id": session_id, "reason": "Admitted changes to the completed Feature's work.",
                    "revision": candidate["revision"], "evolution": True,
                })
                writes.update(_index_write_selected(store.root, candidate, feature_id, feature["title"]))
            elif refresh_index and spec_path in writes and "specs/README.md" not in writes:
                updated = _index_write_selected(store.root, candidate, feature_id, feature["title"])
                content, before = updated["specs/README.md"]
                if sha256(content).hexdigest() != before:
                    writes.update(updated)
            tasks_path = f"specs/{entry['directory']}/tasks.md"
            generated = cast(Mapping[str, bool], parsed["generated_current"])
            # Refresh an authorized Task publication; governed preparation grants no extra Task write.
            progress_stale = generated.get(tasks_path) is False
            if (not governed_preparation and (reopened or spec_path in writes and progress_stale)
                    or tasks_path in writes and progress_stale):
                _stage_task_progress(
                    store, candidate, feature, tasks, writes,
                    cast(Mapping[str, str | None], parsed["bytes_digests"]), force=reopened,
                )
    if approved_paths is not None and writes.keys() != approved_paths:
        raise ContinuityError("STALE_REVISION", "decision publication does not match the preflight targets")
    # Keep the write guard bound to the actual checkout, including its line endings.
    if PROJECT_DECISIONS_PATH in writes and PROJECT_DECISIONS_PATH in read_set:
        writes[PROJECT_DECISIONS_PATH] = (writes[PROJECT_DECISIONS_PATH][0], read_set[PROJECT_DECISIONS_PATH])
    _refresh_document_metadata(candidate, writes)
    store.commit(
        state, candidate, writes, read_set=read_set,
        commit_guard=commit_guard,
    )
    if decision_id is not None:
        return {"mode": "COMPOSED", "revision": candidate["revision"], "recorded_decision_id": decision_id}
    saved = store.load()
    assert saved is not None
    # Render the receipt against the closed target, never the next automatic choice.
    if receipt_feature is not None and receipt_feature != _active_feature_id(saved, session_id):
        return _project_status(store.root, saved, session_id, receipt_feature=receipt_feature)
    return _project(store, saved, session_id)


def _stage_task_progress(
    store: ContinuityPersistence, state: ContinuityStateData, feature: ContinuityFeatureDocument,
    tasks: list[ContinuityTaskDocument], writes: dict[str, tuple[bytes, str | None]],
    observed: Mapping[str, str | None], *, force: bool = False,
) -> None:
    feature_id = feature["id"]
    directory = f"specs/{state['features'][feature_id]['directory']}"
    spec_path = f"{directory}/spec.md"
    if spec_path in writes:
        spec = writes[spec_path][0]
    else:
        spec = store.read_document_bytes(spec_path)
        if spec is None or sha256(spec).hexdigest() != observed[spec_path]:
            raise ContinuityError("DOCUMENT_DIVERGED", f"{spec_path} changed while it was being read")
    relative = f"{directory}/tasks.md"
    if relative in writes:
        content, before = writes[relative]
    else:
        before = observed[relative]
        content = store.read_document_bytes(relative)
        if content is None or sha256(content).hexdigest() != before:
            raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} changed while it was being read")
    progress = refresh_task_progress(
        content.decode("utf-8"), state, feature_id, _plain_record(feature), tasks,
        anchors=spec_criterion_anchors(spec.decode("utf-8"), spec_path),
        artifact_hash=store.evidence_hash,
    ).encode("utf-8")
    if force or progress != content:
        writes[relative] = (progress, before)


def _stage_constitution(
    store: ContinuityPersistence, state: ContinuityStateData, candidate: ContinuityStateData,
    writes: dict[str, tuple[bytes, str | None]], read_set: dict[str, str | None],
    *, constitution_assessed: str | None = None,
) -> None:
    content = store.read_document_bytes(PROJECT_CONSTITUTION_PATH)
    before = _document_digest(content)
    if constitution_assessed is not None and before != constitution_assessed:
        raise ContinuityError("STALE_CONSTITUTION", "the assessed Constitution changed before publication")
    if content is None and PROJECT_CONSTITUTION_PATH not in state["documents"]:
        return
    decisions = (
        store.read_document_bytes(PROJECT_DECISIONS_PATH)
        if PROJECT_DECISIONS_PATH in state["documents"] else None
    )
    history = admitted_constitutions(decisions, content, state, preview=True)
    assert content is not None and before is not None
    read_set[PROJECT_CONSTITUTION_PATH] = before
    if decisions is not None:
        read_set[PROJECT_DECISIONS_PATH] = sha256(decisions).hexdigest()
    current = history[-1]
    if not current.get("pending"):
        return
    legacy_stack = legacy_constitution_stack(
        content, history, state["documents"].get(PROJECT_CONSTITUTION_PATH),
    )
    if legacy_stack is not None and (
        "constitution_markdown" in current
        or not any(version.get("terms", {}).get("technology_stack") == legacy_stack for version in history[:-1])
    ):
        raise ContinuityError("STACK_CONFLICT", "separate the legacy Technology Stack before recording these Constitution changes")
    if decisions is None:
        _check_project_path_claim(store, state, PROJECT_DECISIONS_PATH, include_historical=True)
    if any(
        _project_path_artifact(check["check_kind"], check["check_target"], PROJECT_CONSTITUTION_PATH)
        for check in state["checks"]
    ):
        raise ContinuityError("DECISION_PATH_IN_USE", "Constitution path is a recorded artifact target")
    identity = current["id"]
    candidate["ids"].append(identity)
    version_content = current.get("constitution_markdown") or current.get("terms")
    assert version_content is not None
    record: ContinuityDecisionDocument = {
        "id": identity, "question": CONSTITUTION_QUESTION,
        "decision": constitution_decision(version_content, None),
    }
    candidate.setdefault("decision_admissions", []).append({
        "id": identity, "feature_id": None, "kind": "CONSTITUTION",
        "supersedes": current["supersedes"], "content_digest": _digest(record),
        "source": "MARKDOWN", "session_id": None, "message_id": None,
        "revision": candidate["revision"],
    })
    previous = writes.get(PROJECT_DECISIONS_PATH)
    if previous is not None:
        decisions = previous[0]
    elif decisions is not None:
        decisions = project_decision_source(decisions, state["documents"].get(PROJECT_DECISIONS_PATH))
    writes.update(_write_project_decision(decisions, candidate, record))
    writes[PROJECT_CONSTITUTION_PATH] = (content, before)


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
        if relative in ("specs/README.md", PROJECT_DECISIONS_PATH, PROJECT_CONSTITUTION_PATH, PROJECT_ADOPTION_PATH, PROJECT_STACK_PATH):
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
            or any(item["path"] in (PROJECT_CONSTITUTION_PATH, PROJECT_STACK_PATH) for item in pending["writes"])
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
        _end_observation_window(entry)
        entry["reported_revision"] = state["revision"] + 1
        entry["reported_by_session_id"] = session_id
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
    owner = _execution_feature(state)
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
        len(pending_detours) != 1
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
    _end_observation_window(entry)
    entry["reported_revision"] = state["revision"] + 1
    entry["reported_by_session_id"] = session_id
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
    *, equivalent_accepted_scope: bool = False, allow_unbound_recovery: bool = False,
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
    if not allow_unbound_recovery:
        if "outcome_digest" not in mandate:
            raise ContinuityError(
                "MANDATE_STALE_SCOPE",
                "legacy mandate has no normative Feature Outcome binding; reconcile and explicitly replace it before new effects",
            )
        if not equivalent_accepted_scope and not _mandate_scope_matches(mandate, feature):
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


def _verification_basis(
    state: ContinuityStateData, feature: ContinuityFeatureDocument, task: ContinuityTaskDocument,
    criterion: ContinuityCriterionDocument,
) -> dict[str, str | int]:
    basis: dict[str, str | int] = {
        "feature_cycle": state["features"][feature["id"]]["cycle"],
        "task_digest": _digest(task), "criterion_digest": _digest(criterion),
        "outcome_digest": _digest(feature["outcome"]),
    }
    increment_digest = continuity_increment_digest(feature["increments"], task["increment_id"])
    if increment_digest is not None:
        basis["increment_digest"] = increment_digest
    return basis


def _end_observation_window(attempt: ContinuityAttempt) -> None:
    if "observation_start_ms" in attempt:
        attempt["observation_end_ms"] = max(attempt["observation_start_ms"], time_ns() // 1_000_000)


def _direct_attempt(
    state: ContinuityStateData, feature: ContinuityFeatureDocument, task: ContinuityTaskDocument,
) -> int | None:
    latest = next((a for a in reversed(state["attempts"]) if a["task_id"] == task["id"]), None)
    if (latest is None or not continuity_attempt_success_attributed(latest)
            or latest.get("feature_id") != feature["id"] or latest.get("task_digest") != _digest(task)
            or latest.get("feature_cycle") != state["features"][feature["id"]]["cycle"]):
        return None
    return latest["attempt"]


def _reusable_objective_evidence(
    store: ContinuityPersistence, state: ContinuityStateData, feature: ContinuityFeatureDocument,
    task: ContinuityTaskDocument, criterion: ContinuityCriterionDocument,
) -> dict[str, object] | None:
    kind = criterion["check_kind"]
    if kind not in ("artifact-present", "observed-shell", "python-unittest"):
        return None
    task_id = task["id"]
    check = continuity_current_checks(
        _continuity_state_view(state), _continuity_feature_view(feature, state),
        tasks=(_continuity_task_view(task),), task_id=task_id,
    ).get(criterion["id"])
    if check is None or check["status"] != "VERIFIED":
        return None
    revision = check["recorded_revision"]
    assert type(revision) is int
    if any(
        event["task_id"] == task_id and event["recorded_revision"] >= revision
        for event in state.get("task_events", [])
    ) or any(
        attempt["task_id"] == task_id and attempt.get("started_revision", 0) >= revision
        for attempt in state["attempts"]
    ):
        return None
    if kind == "artifact-present":
        if check["source"] != "CORE_OBSERVED" or store.artifact_hash(criterion["check_target"]) != check.get("artifact_sha256"):
            return None
    elif kind == "python-unittest":
        from .bounded_check import snapshot

        if check["source"] not in PYTHON_OBSERVERS or snapshot(store.root) != check.get("python_inputs_sha256"):
            return None
        return {key: check[key] for key in ("evidence_ref", "source", "recorded_revision", "python_inputs_sha256",
                                             "direct_attempt", "exit_code", "output_sha256", "evidence_status")}
    elif check["source"] != "OPENCODE_SHELL_OBSERVED":
        return None
    return {key: check[key] for key in ("evidence_ref", "source", "recorded_revision")}


def _observation_attempt(
    state: ContinuityStateData, feature: ContinuityFeatureDocument, task: ContinuityTaskDocument,
    criterion: ContinuityCriterionDocument,
) -> tuple[int, str, tuple[int, int] | None]:
    attempt = next((item for item in reversed(state["attempts"]) if item["task_id"] == task["id"]), None)
    if (
        attempt is None or not continuity_attempt_success_attributed(attempt)
        or attempt.get("feature_id") != feature["id"] or attempt.get("task_digest") != _digest(task)
    ):
        raise ContinuityError("OBSERVATION_STALE", "an attributable implementation result for this Task is required")
    window = None
    if (
        "observation_start_ms" in attempt and "observation_end_ms" in attempt
        and attempt.get("observation_criteria", {}).get(criterion["id"]) == _digest(_verification_basis(state, feature, task, criterion))
    ):
        window = attempt["observation_start_ms"], attempt["observation_end_ms"]
    return attempt["attempt"], attempt["session_id"], window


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
        raise ContinuityError("FEATURE_COMPLETED", "no new workflow verification is needed for completed work; use Test for a separate observation")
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


def _admit_feature_documents(
    store: ContinuityPersistence, state: ContinuityStateData,
    candidate: ContinuityStateData, feature_id: str, *, legacy_preview: bool = False,
) -> tuple[
    dict[str, object], dict[str, tuple[bytes, str | None]], dict[str, str | None], dict[str, str],
]:
    """Stage the selected human Markdown in the same transaction as its continuation."""
    parsed = _parse_all_documents(store.root, state, feature_id)
    if parsed["legacy_format"]:
        if not legacy_preview:
            raise ContinuityError("UPGRADE_REQUIRED", "use upgrade_markdown for clean JSON-in-Markdown")
        observed = cast(dict[str, str | None], parsed["bytes_digests"])
        for relative, digest in observed.items():
            if state["documents"].get(relative) != digest:
                raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} differs from its admitted legacy bytes")
        if cast(ContinuityFeatureDocument, parsed["spec"])["id"] != feature_id:
            raise ContinuityError("IDENTITY_CONFLICT", "legacy specification changed its Feature identity")
        _ = _decision_history(store.root, state, {feature_id: parsed}, feature_id)
        return parsed, {}, {**_governance_read_digests(state), **observed}, {}
    identity_metadata = candidate.get("identity_metadata", {})
    if feature_id not in identity_metadata:
        raise ContinuityError(
            "UPGRADE_REQUIRED", "typed identity metadata is missing; upgrade clean composed Markdown first",
        )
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
            if kind == "D" and prior["digest"] != _digest(record) and any(
                entry["id"] == identity for entry in state.get("decision_admissions", [])
            ):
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
    if any(entry["id"] in retired for entry in state.get("decision_admissions", [])):
        raise ContinuityError(
            "IDENTITY_RETIREMENT_BLOCKED",
            "an explicitly recorded decision is retained as historical evidence",
        )
    execution = candidate["execution"]
    present = cast(dict[str, str | None], parsed["bytes_digests"])
    if execution is not None and _task_owner(state, execution["task_id"]) == feature_id and any(
        digest != state["documents"].get(relative) for relative, digest in present.items()
    ):
        raise ContinuityError("EXECUTION_BUSY", "resolve the selected Feature's checkpoint before admitting its edits")
    if execution is not None and execution["task_id"] in retired:
        raise ContinuityError("EXECUTION_BUSY", "resolve the checkpoint before retiring its Task")
    if execution is not None and any(
        task["id"] == execution["task_id"] and _digest(task) != _active_attempt(state).get("task_digest", _digest(task))
        for task in tasks
    ):
        raise ContinuityError(
            "EXECUTION_BUSY", "resolve the checkpoint before changing its Task",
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
    for identity in retired:
        identity_metadata[identity]["active"] = False
    candidate["identity_metadata"] = identity_metadata
    writes: dict[str, tuple[bytes, str | None]] = {}
    candidate["documents"] = dict(state["documents"])
    semantic_digests = dict(state.get("semantic_digests", {}))
    for name, relative in paths.items():
        observed_digest = present[relative]
        read_set[relative] = observed_digest
        if observed_digest is None:
            candidate["documents"].pop(relative, None)
            semantic_digests.pop(relative, None)
            continue
        if observed_digest == state["documents"].get(relative):
            continue
        content = store.read_document_bytes(relative)
        if content is None or sha256(content).hexdigest() != observed_digest:
            raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} changed while it was being read")
        updated = _replace_document_aliases(content, aliases, name=name)
        writes[relative] = (updated, observed_digest)
        candidate["documents"][relative] = observed_digest
    candidate["semantic_digests"] = semantic_digests
    return parsed, writes, read_set, aliases


def _upgrade_markdown(
    store: ContinuityPersistence, state: ContinuityStateData,
    session_id: str, data: dict[str, object],
) -> dict[str, object]:
    _keys(data, set())
    store.check_documents(state)
    candidate = _copy_state(state)
    writes: dict[str, tuple[bytes, str | None]] = {}
    legacy = _has_legacy_documents(store.root, state)
    if not legacy:
        if state["features"] and not (state.get("identity_metadata") and state.get("semantic_digests")):
            raise ContinuityError("UPGRADE_UNSAFE", "refresh requires admitted Feature identities and definitions")
        for feature_id in state["features"]:
            writes.update(refresh_feature_documents(store.root, state, feature_id, artifact_hash=store.evidence_hash))
        if PROJECT_DECISIONS_PATH in state["documents"]:
            decisions = store.read_document_bytes(PROJECT_DECISIONS_PATH)
            if decisions is None:
                raise ContinuityError("DOCUMENT_DIVERGED", "the admitted project decisions disappeared")
            refreshed = refresh_project_decisions(decisions, state)
            if refreshed != decisions:
                writes[PROJECT_DECISIONS_PATH] = (refreshed, state["documents"][PROJECT_DECISIONS_PATH])
        relative_index = "specs/README.md"
        if relative_index in state["documents"]:
            index = store.read_document_bytes(relative_index)
            digest = state["documents"][relative_index]
            if index is None or sha256(index).hexdigest() != digest:
                raise ContinuityError("DOCUMENT_DIVERGED", "the admitted Feature index changed during refresh")
            refreshed_index = refresh_index(store.root, index, state)
            if refreshed_index != index:
                writes[relative_index] = (refreshed_index, digest)
        if not writes:
            return _project(store, state, session_id)
    for feature_id, feature_state in state["features"].items() if legacy else ():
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
        writes.update(_writes_for_feature(store.root, state, feature_id, docs, artifact_hash=store.evidence_hash))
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
    return _project_status(
        store.root, state, session_id,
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


def _execution_feature(state: ContinuityStateData) -> str:
    execution = state["execution"]
    assert execution is not None
    owner = _task_owner(state, execution["task_id"])
    if owner is None:
        raise ContinuityError("CORRUPT_CONTINUITY", "checkpointed Task has no admitted Feature owner")
    return owner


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
            existing = current.get(criterion_id) if isinstance(criterion_id, str) else None
            if existing is None:
                raise ContinuityError("INVALID_REQUEST", "criterion id is not in the selected Feature")
            if "description" in raw:
                existing["description"] = _text(raw["description"], "criterion description", maximum=2048)
            if {"check_kind", "check_target"} & raw.keys():
                existing["check_kind"], existing["check_target"] = _criterion_check(
                    raw.get("check_kind", existing["check_kind"]), raw.get("check_target", existing["check_target"]), state,
                )
    return result


def _organize_work(
    state: ContinuityStateData, feature: ContinuityFeatureDocument,
    tasks: list[ContinuityTaskDocument], data: dict[str, object],
) -> None:
    """Apply a bounded planning delta without replacing an existing work list."""
    increments = feature["increments"]
    attempted = {entry["task_id"] for entry in state["attempts"]}
    attempted.update(task_id for entry in state["checks"] if (task_id := entry.get("task_id")) is not None)
    edited: set[str] = set()
    for raw in _plan_items(data.get("increments", []), "increments", {"id", "title", "outcome"}, _MAX_INCREMENTS):
        identity = raw.get("id")
        if identity is None:
            increment: ContinuityIncrementDocument = {
                "id": _new_id("S", state), "title": "", "outcome": "",
            }
            increments.append(increment)
        else:
            increment = _by_id(increments, identity, "S", "increment id")
        if increment["id"] in edited:
            raise ContinuityError("INVALID_REQUEST", "plan can update an Increment only once")
        edited.add(increment["id"])
        if "outcome" in raw and any(task["id"] in attempted and task["increment_id"] == increment["id"] for task in tasks):
            raise ContinuityError("INVALID_REQUEST", "plan cannot redefine an Increment with evidence; use an explicit change")
        increment["title"] = _text(raw.get("title", increment["title"]), "Increment title", maximum=2048)
        increment["outcome"] = _text(raw.get("outcome", increment["outcome"]), "Increment outcome", maximum=4096, multiline=True)
    increment_ids = {item["id"] for item in increments}
    request_ids: list[str] = []
    rows = _plan_items(data.get("tasks", []), "tasks", {
        "id", "title", "description", "increment_id", "increment_index", "criteria_ids", "depends_on",
    }, _MAX_TASKS)
    for index_in_request, raw in enumerate(rows):
        row = f"tasks[{index_in_request}]"
        identity = raw.get("id")
        if identity is None:
            task: ContinuityTaskDocument = {
                "id": _new_id("T", state), "title": "", "description": "",
                "increment_id": None, "criteria_ids": [], "depends_on": [],
            }
            tasks.append(task)
            state["task_states"][task["id"]] = {"attempts": 0}
        else:
            task = _by_id(tasks, identity, "T", "task id")
        if task["id"] in attempted or task["id"] in edited:
            raise ContinuityError("INVALID_REQUEST", "plan can refine each pending Task once; preserve Tasks with attempts or evidence")
        edited.add(task["id"])
        task["title"] = _text(raw.get("title", task["title"]), "Task title", maximum=2048)
        task["description"] = _text(
            raw.get("description", task["description"]), "Task description", maximum=4096, multiline=True, allow_empty=True,
        )
        increment_id = raw.get("increment_id", task["increment_id"])
        if "increment_index" in raw:
            index = raw["increment_index"]
            if "increment_id" in raw or type(index) is not int or not 0 <= index < len(increments):
                raise ContinuityError("INVALID_REQUEST", "use one existing increment_id or a valid zero-based increment_index")
            increment_id = increments[index]["id"]
        if increment_id is not None and (not isinstance(increment_id, str) or increment_id not in increment_ids):
            raise ContinuityError("INVALID_REQUEST", "Task Increment must belong to this Feature")
        task["increment_id"] = increment_id
        task["criteria_ids"] = _id_list(
            raw.get("criteria_ids", task["criteria_ids"]), f"{row}.criteria_ids", "C", _criterion_ids(feature),
        )
        if not task["criteria_ids"]:
            raise ContinuityError("INVALID_REQUEST", f"{row}.criteria_ids requires at least one current criterion ID")
        dependencies = raw.get("depends_on", task["depends_on"])
        if type(dependencies) is list:
            resolved: list[object] = []
            for ref in cast(list[object], dependencies):
                if isinstance(ref, str):
                    resolved.append(ref)
                elif type(ref) is int and 0 <= ref < len(request_ids):
                    resolved.append(request_ids[ref])
                else:
                    raise ContinuityError(
                        "INVALID_REQUEST", f"{row}.depends_on requires current Task IDs or earlier zero-based Task rows",
                    )
            dependencies = resolved
        task["depends_on"] = _id_list(
            dependencies, f"{row}.depends_on", "T", {item["id"] for item in tasks if item is not task},
        )
        request_ids.append(task["id"])
    if len(increments) > _MAX_INCREMENTS or len(tasks) > _MAX_TASKS:
        raise ContinuityError("LIMIT_EXCEEDED", "plan exceeds the Feature work limit")


def _plan_items(value: object, name: str, allowed: set[str], limit: int) -> list[dict[str, object]]:
    if type(value) is not list or len(value) > limit:
        raise ContinuityError("INVALID_REQUEST", f"plan {name} must be an array of up to {limit} objects")
    for index, item in enumerate(cast(list[object], value)):
        if type(item) is not dict:
            raise ContinuityError("INVALID_REQUEST", f"{name}[{index}] must be an object")
        if set(item) - allowed:
            if name == "tasks" and "criteria" in item:
                raise ContinuityError(
                    "INVALID_REQUEST", f"tasks[{index}].criteria is for specify. Use criteria_ids with current C IDs for plan",
                )
            raise ContinuityError("INVALID_REQUEST", f"{name}[{index}] contains unsupported fields")
    return cast(list[dict[str, object]], value)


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
    feature_id = supplied if supplied is not None else _active_feature_id(state, session_id)
    if feature_id is None:
        raise ContinuityError("FEATURE_REQUIRED", "no open Feature; specify one or select existing history with use")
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


_Record = TypeVar("_Record", ContinuityTaskDocument, ContinuityCriterionDocument, ContinuityIncrementDocument)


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


def _plan_text(value: object) -> str:
    """An explicit empty string is the historical no-plan value."""
    return _text(value, "plan", maximum=16_384, multiline=True, allow_empty=value == "")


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
        detail = f"{name} is empty or exceeds its limit"
        if name == "plan":
            detail = (f"plan uses {value_length} UTF-8 bytes, maximum is {maximum}"
                      if value_length > maximum else "plan is empty (whitespace only)")
        raise ContinuityError("INVALID_REQUEST", detail)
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
