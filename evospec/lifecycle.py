"""Lifecycle projections and evidence rules for Composed continuity."""

from __future__ import annotations

import json
import re
from collections import deque
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from hashlib import sha256
from typing import NotRequired, TypedDict

from .domain import (
    PYTHON_OBSERVERS,
    ContinuityCheck,
    ContinuityError,
    ContinuityFeatureDocument,
    ContinuityMandate,
    ContinuityTaskDocument,
    _continuity_mandate_evidence_in_window,
    continuity_attempt_success_attributed,
)

class _ContinuityCriterion(TypedDict):
    id: str
    description: NotRequired[str]
    check_kind: NotRequired[str]
    check_target: NotRequired[str]


class _ContinuityIncrement(TypedDict):
    id: str
    outcome: str


class _ContinuityMandateReference(TypedDict):
    id: str
    digest: str


class _ContinuityMandate(TypedDict):
    id: str
    feature_id: str
    mode: str
    criteria: list[_ContinuityMandateReference]
    increments: list[_ContinuityMandateReference]
    source_revision: int
    recorded_revision: int
    session_id: str
    close_feature: bool
    outcome_digest: NotRequired[str]
    task_ids: NotRequired[list[str]]
    increment_ids: NotRequired[list[str]]
    task_scope: NotRequired[list[_ContinuityMandateReference]]


class ContinuityFeatureView(TypedDict):
    criteria: Sequence[_ContinuityCriterion]
    increments: NotRequired[Sequence[_ContinuityIncrement]]
    id: NotRequired[str]
    cycle: NotRequired[int]
    evidence_cycle_floor: NotRequired[int]
    mandate_id: NotRequired[str | None]
    mandate_scope_current: NotRequired[bool]
    outcome_digest: NotRequired[str]
    outcome: NotRequired[str]


class ContinuityTaskView(TypedDict):
    id: str
    title: str
    description: str
    increment_id: str | None
    criteria_ids: Sequence[str]
    depends_on: Sequence[str]


class _ContinuityFeatureState(TypedDict):
    status: str


class _ContinuityReviewDecision(TypedDict):
    verdict_message_id: NotRequired[str]
    feature_id: str
    feature_cycle: int
    criterion_id: str
    criterion_digest: str
    evidence_ref: str
    task_id: str
    task_digest: str
    mandate_id: str | None
    decision: str
    revision: int


class _ContinuityAttempt(TypedDict):
    task_id: str
    attempt: int
    status: str
    session_id: str
    checkpoint: str
    result: str | None
    result_status: str | None
    evidence_ref: str | None
    mandate_id: NotRequired[str]
    feature_id: NotRequired[str]
    feature_cycle: NotRequired[int]
    task_digest: NotRequired[str]
    started_revision: NotRequired[int]
    reported_revision: NotRequired[int]
    reported_by_session_id: NotRequired[str]


class _ContinuityTaskEvent(TypedDict):
    task_id: str
    event: str
    recorded_revision: int
    attempt_count: int


class _ContinuityExecution(TypedDict):
    task_id: str


class ContinuityStateView(TypedDict):
    checks: Sequence[ContinuityCheck]
    attempts: Sequence[_ContinuityAttempt]
    execution: _ContinuityExecution | None
    paused_features: Sequence[str]
    task_events: NotRequired[Sequence[_ContinuityTaskEvent]]
    review_decisions: NotRequired[Sequence[_ContinuityReviewDecision]]
    mandates: NotRequired[Sequence[_ContinuityMandate]]
    mandate_history: NotRequired[Sequence[_ContinuityMandate]]
    stale_artifact_refs: NotRequired[frozenset[str]]


class ContinuityIncrementCoverage(TypedDict):
    id: str
    status: str
    task_ids: list[str]


_CurrentChecks = dict[str, dict[str, object]]


class ContinuityObjectiveCoverage(TypedDict):
    task_statuses: dict[str, str]
    task_implemented: dict[str, bool]
    task_eligibility: dict[str, bool]
    reported_task_checks: dict[str, _CurrentChecks]
    increments: list[ContinuityIncrementCoverage]
    missing_increment_task_ids: list[str]


def _definition_prose(text: str) -> str:
    """Compare wraps only in plain sentences; leave layout-sensitive fields exact."""
    if any(
        line and (
            not line[0].isalpha() or line.endswith("  ")
            or any(not (char.isalnum() or char in " .,!?;:'’") for char in line)
        )
        for line in text.split("\n")
    ):
        return text
    return re.sub(r"(?<=\S) ?\n(?=\S)", " ", text)


def continuity_increment_digest(
    increments: Sequence[_ContinuityIncrement], increment_id: str | None, *, reflow: bool = False,
) -> str | None:
    return next(
        (_continuity_digest({
            "id": item["id"],
            "outcome": _definition_prose(item["outcome"]) if reflow else item["outcome"],
        })
         for item in increments if item["id"] == increment_id),
        None,
    )


def continuity_receipt_outcomes_current(
    state: ContinuityStateView, feature: ContinuityFeatureView,
    task: ContinuityTaskView | None, receipt: ContinuityCheck,
) -> bool:
    # Historical receipts without their own outcome binding can use only an
    # exact source mandate, never the current wording as proof of old scope.
    outcome = receipt.get("outcome_digest")
    increment_id = None if task is None else task["increment_id"]
    observed = receipt.get("increment_digest")
    mandate_id = receipt.get("mandate_id")
    source = None
    if mandate_id is not None and (outcome is None or increment_id is not None and observed is None):
        source = next((
            mandate for group in (state.get("mandates", ()), state.get("mandate_history", ()))
            for mandate in group
            if mandate["id"] == mandate_id and mandate["feature_id"] == feature.get("id")
        ), None)
    if outcome is None and source is not None:
        outcome = source.get("outcome_digest")
    if "outcome_digest" in feature and outcome != feature["outcome_digest"]:
        text = feature.get("outcome")
        if text is None or outcome != _continuity_digest(_definition_prose(text)):
            return False
    if increment_id is None:
        return observed is None or task is None
    increments = feature.get("increments", ())
    if observed is None and source is not None:
        observed = next((item["digest"] for item in source["increments"] if item["id"] == increment_id), None)
    return observed is not None and (
        observed == continuity_increment_digest(increments, increment_id)
        or observed == continuity_increment_digest(increments, increment_id, reflow=True)
    )


def _cycle_matches(feature: ContinuityFeatureView, observed: object) -> bool:
    cycle = feature.get("cycle")
    if cycle is None:
        return True
    return (
        cycle == 1 if observed is None else
        type(observed) is int and feature.get("evidence_cycle_floor", cycle) <= observed <= cycle
    )


def continuity_stale_artifacts(
    state: ContinuityStateView, feature: ContinuityFeatureView, tasks: Sequence[ContinuityTaskView],
    artifact_hash: Callable[[str], str | None],
) -> dict[str, str]:
    """Map stale artifacts and observed Python input snapshots to their criterion IDs."""
    from .domain import PYTHON_INPUTS

    targets = {
        item["id"]: target for item in feature["criteria"]
        if item.get("check_kind") == "artifact-present" and isinstance(target := item.get("check_target"), str)
    }
    # Only Python receipts with an input snapshot can become stale through Python file changes.
    python_ids = {item["id"] for item in feature["criteria"] if item.get("check_kind") == "python-unittest"}
    if python_ids:
        targets.update({
            receipt["criterion_id"]: PYTHON_INPUTS for receipt in state["checks"]
            if "python_inputs_sha256" in receipt and receipt["criterion_id"] in python_ids
        })
    if not targets:
        return {}
    stale: dict[str, str] = {}
    digests: dict[str, str | None] = {}
    for task in tasks:
        identities = targets.keys() & set(task["criteria_ids"])
        if not identities:
            continue
        checks = continuity_current_checks(state, feature, tasks=tasks, task_id=task["id"])
        for identity in identities:
            receipt = checks.get(identity)
            if receipt is None or receipt.get("status") != "VERIFIED":
                continue
            path = targets[identity]
            if path == PYTHON_INPUTS and "python_inputs_sha256" not in receipt:
                continue
            if path not in digests:
                try:
                    digests[path] = artifact_hash(path)
                except ContinuityError:
                    digests[path] = None  # An unreadable or unsafe replacement is not current evidence.
            key = "python_inputs_sha256" if path == PYTHON_INPUTS else "artifact_sha256"
            if digests[path] is None or digests[path] != receipt.get(key):
                reference = receipt["evidence_ref"]
                assert isinstance(reference, str)
                stale[reference] = identity
    return stale


def continuity_current_checks(
    state: ContinuityStateView, feature: ContinuityFeatureView,
    *,
    tasks: Sequence[ContinuityTaskView] | None = None,
    task_id: str | None = None,
    _reviewed_since: int | None = None,
) -> dict[str, dict[str, object]]:
    """Project objective receipts and reports without upgrading reports to checks."""
    criteria = {item["id"]: item for item in feature["criteria"]}
    current = {identity: _continuity_digest(item) for identity, item in criteria.items()}
    task_criteria = None if tasks is None else {
        item["id"]: set(item["criteria_ids"]) for item in tasks
    }
    task_digests = None if tasks is None else {
        item["id"]: _continuity_digest(item) for item in tasks
    }
    tasks_by_id = {item["id"]: item for item in tasks or ()}
    latest: dict[str, dict[str, object]] = {}
    latest_revision: dict[str, int] = {}
    ambiguous_latest: set[str] = set()
    reused_check_refs: set[str] = set()
    stale_artifact_refs = state.get("stale_artifact_refs", frozenset())
    stale_artifacts: dict[str, tuple[int, dict[str, object]]] = {}
    feature_id = feature.get("id")
    current_mandate = feature.get("mandate_id")
    latest_attempts = {attempt["task_id"]: attempt["attempt"] for attempt in state["attempts"]}

    def current_receipt(
        receipt: ContinuityCheck, criterion_id: str, receipt_task_id: object,
    ) -> bool:
        criterion = criteria[criterion_id]
        criterion_check_kind = criterion.get("check_kind")
        criterion_check_target = criterion.get("check_target")
        criterion_description = criterion.get("description")
        if (
            receipt.get("criterion_digest") != current[criterion_id]
            or "evidence_ref" not in receipt
            or not isinstance(receipt_task_id, str)
            or not continuity_receipt_outcomes_current(state, feature, tasks_by_id.get(receipt_task_id), receipt)
            or task_id is not None and receipt_task_id != task_id
            or "shell_observation" in receipt
            and receipt["shell_observation"]["attempt"] != latest_attempts.get(receipt_task_id)
            or "direct_attempt" in receipt and receipt["direct_attempt"] != latest_attempts.get(receipt_task_id)
            or (
                task_digests is not None
                and receipt.get("task_digest") != task_digests.get(receipt_task_id)
            )
            or (
                task_criteria is not None
                and criterion_id not in task_criteria.get(receipt_task_id, set())
            )
            or (
                isinstance(criterion_check_kind, str)
                and receipt.get("check_kind") != criterion_check_kind
            )
            or (
                isinstance(criterion_check_target, str)
                and receipt.get("check_target") != criterion_check_target
            )
            or (
                isinstance(criterion_description, str)
                and receipt.get("purpose", criterion_description) != criterion_description
            )
        ):
            return False
        if isinstance(feature_id, str):
            if receipt.get("feature_id", feature_id) != feature_id:
                return False
        if not _cycle_matches(feature, receipt.get("feature_cycle")):
            return False
        if isinstance(current_mandate, str) or current_mandate is None and "mandate_id" in feature:
            if receipt.get("mandate_id") != current_mandate:
                task = tasks_by_id.get(receipt_task_id)
                if task is None or not _continuity_reusable_check(
                    state, feature, task, criterion, receipt,
                    require_latest=_reviewed_since is None,
                ):
                    return False
                evidence_ref = receipt.get("evidence_ref")
                if isinstance(evidence_ref, str):
                    reused_check_refs.add(evidence_ref)
                return True
        return True

    for receipt in state["checks"]:
        criterion_id = receipt.get("criterion_id")
        receipt_task_id = receipt.get("task_id")
        decision = None
        if _reviewed_since is not None:
            if (
                receipt_task_id != task_id or receipt.get("check_kind") != "review"
                or receipt.get("evidence_status") != "REPORTED"
                or type(revision := receipt.get("recorded_revision")) is not int
                or revision < _reviewed_since
                or (decision := _review_decision_current(
                    state, feature, criterion_id, {**receipt, "status": "REPORTED"},
                )) is None
            ):
                continue
        if (
            criterion_id in current
            and current_receipt(receipt, criterion_id, receipt_task_id)
        ):
            assert isinstance(criterion_id, str)
            evidence_status = receipt.get("evidence_status")
            if evidence_status is None:
                evidence_status = (
                    "VERIFIED" if receipt.get("exit_code") == 0 else "FAILED"
                )
            projection: dict[str, object] = {
                **receipt,
                "status": evidence_status,
                "passed": evidence_status == "VERIFIED",
                "fresh": True,
                "purpose": receipt.get("purpose", criteria[criterion_id].get("description")),
                "method": receipt.get("check_kind"),
                "descriptor": receipt.get("check_target"),
            }
            if receipt.get("evidence_ref") in reused_check_refs:
                projection["mandate_id"] = receipt.get("mandate_id")
                projection["reused_from_prior_mandate"] = True
            recorded_revision = receipt.get("recorded_revision") if decision is None else decision["revision"]
            if type(recorded_revision) is not int:
                continue
            if receipt.get("evidence_ref") in stale_artifact_refs:
                projection.update({
                    "status": "STALE", "passed": False, "fresh": False,
                    "historical_passed": True, "stale_reason": (
                        "python_inputs_changed" if "direct_attempt" in receipt else "artifact_missing_or_changed"
                    ),
                })
                # A later passing peer receipt cannot cover a stale Task's own required artifact.
                if task_id is None and recorded_revision > stale_artifacts.get(criterion_id, (0, {}))[0]:
                    stale_artifacts[criterion_id] = (recorded_revision, projection)
            if decision is not None:
                projection["review_verdict"] = decision["decision"]
            previous_revision = latest_revision.get(criterion_id)
            if previous_revision is not None:
                if recorded_revision < previous_revision:
                    continue
                if recorded_revision == previous_revision:
                    latest.pop(criterion_id, None)
                    ambiguous_latest.add(criterion_id)
                    continue
            latest_revision[criterion_id] = recorded_revision
            ambiguous_latest.discard(criterion_id)
            latest[criterion_id] = projection

    return {
        **{criterion_id: check for criterion_id, check in latest.items() if criterion_id not in ambiguous_latest},
        **{criterion_id: check for criterion_id, (_, check) in stale_artifacts.items()},
    }


def continuity_task_reports(
    state: ContinuityStateView,
    feature: ContinuityFeatureView,
    tasks: Sequence[ContinuityTaskView],
) -> dict[str, dict[str, object]]:
    """Project Task reports separately; they remain reports, never check receipts."""
    criteria = {
        item["id"]: item for item in feature["criteria"]
    }
    by_task = {item["id"]: item for item in tasks}
    feature_id = feature.get("id")
    mandate_id = feature.get("mandate_id")
    latest: dict[str, dict[str, object]] = {}
    latest_revision: dict[str, int] = {}
    for attempt in state["attempts"]:
        task_id = attempt.get("task_id")
        if (
            not isinstance(task_id, str)
            or task_id not in by_task
            or attempt.get("status") not in (
                "REPORTED", "RECONCILED_COMPLETE", "RECONCILED_INCOMPLETE",
            )
            or not isinstance(attempt.get("result"), str)
        ):
            continue
        reused = (
            "mandate_id" in feature
            and attempt.get("mandate_id") != mandate_id
            and _continuity_reusable_attempt(
                state, feature, by_task[task_id], attempt,
            )
        )
        if (
            isinstance(feature_id, str)
            and attempt.get("feature_id", feature_id) != feature_id
            or not _cycle_matches(feature, attempt.get("feature_cycle"))
            or "mandate_id" in feature
            and attempt.get("mandate_id") != mandate_id
            and not reused
            or "task_digest" in attempt
            and _continuity_digest(by_task[task_id]) != attempt["task_digest"]
        ):
            continue
        session = attempt.get("reported_by_session_id", attempt.get("session_id"))
        evidence: dict[str, object] = {
            "status": "REPORTED",
            "passed": False,
            "fresh": "task_digest" in attempt,
            "task_id": task_id,
            "reported_by_session_id": session,
            "result": attempt.get("result"),
            "result_status": attempt.get("result_status"),
            "source": "TASK_REPORT",
            "evidence_ref": attempt.get("evidence_ref"),
        }
        if reused:
            evidence["reused_from_prior_mandate"] = True
        for key in ("feature_id", "feature_cycle", "task_digest", "mandate_id"):
            if key in attempt:
                evidence[key] = attempt.get(key)
        revision = attempt.get("reported_revision")
        if type(revision) is int:
            evidence["recorded_revision"] = revision
        for criterion_id in by_task[task_id]["criteria_ids"]:
            if criterion_id not in criteria:
                continue
            criterion = criteria[criterion_id]
            projected = {
                **evidence,
                "purpose": criterion.get("description"),
                "method": criterion.get("check_kind"),
                "descriptor": criterion.get("check_target"),
            }
            if (
                criterion_id not in latest
                or type(revision) is int
                and revision > latest_revision.get(criterion_id, -1)
                or type(revision) is not int
                and criterion_id in latest
                and type(latest.get(criterion_id, {}).get("recorded_revision")) is not int
            ):
                latest[criterion_id] = projected
                if type(revision) is int:
                    latest_revision[criterion_id] = revision
    return latest


def _continuity_reusable_attempt(
    state: ContinuityStateView,
    feature: ContinuityFeatureView,
    task: ContinuityTaskView,
    attempt: _ContinuityAttempt,
) -> bool:
    """Allow only the latest fully attributed success across proven mandate history."""
    feature_id = feature.get("id")
    cycle = feature.get("cycle")
    current_mandate_id = feature.get("mandate_id")
    attempt_mandate_id = attempt.get("mandate_id")
    started_revision = attempt.get("started_revision")
    reported_revision = attempt.get("reported_revision")
    if (
        not isinstance(feature_id, str)
        or type(cycle) is not int
        or not isinstance(current_mandate_id, str)
        or not continuity_attempt_success_attributed(attempt)
        or not isinstance(attempt.get("result"), str)
        or not isinstance(attempt.get("evidence_ref"), str)
        or attempt_mandate_id == current_mandate_id
        or attempt.get("feature_id") != feature_id
        or not _cycle_matches(feature, attempt.get("feature_cycle"))
        or attempt.get("task_digest") != _continuity_digest(task)
        or type(started_revision) is not int
        or type(reported_revision) is not int
        or not started_revision < reported_revision
    ):
        return False
    latest_attempt = next(
        (
            item for item in reversed(state["attempts"])
            if item["task_id"] == task["id"]
        ),
        None,
    )
    if latest_attempt is None or latest_attempt.get("attempt") != attempt.get("attempt"):
        return False

    if not _continuity_evidence_scope_unchanged(
        state, feature, task, feature_id, attempt_mandate_id, current_mandate_id,
        started_revision, reported_revision, require_criterion_digests=False,
    ):
        return False

    latest_event = next(
        (
            item for item in reversed(state.get("task_events", ()))
            if item["task_id"] == task["id"]
        ),
        None,
    )
    if latest_event is not None:
        if latest_event["event"] in ("BLOCKED", "CANCELED"):
            return False
        if latest_event["event"] == "REOPENED" and (
            started_revision <= latest_event["recorded_revision"]
            or attempt["attempt"] <= latest_event["attempt_count"]
        ):
            return False
    return True


def _continuity_mandate_chain(
    state: ContinuityStateView,
    feature_id: str,
    prior_mandate_id: str | None,
    current_mandate_id: str,
) -> list[_ContinuityMandate] | None:
    history = [
        item for item in state.get("mandate_history", ())
        if item.get("feature_id") == feature_id
    ]
    prior_indexes = [
        index for index, item in enumerate(history)
        if item.get("id") == prior_mandate_id
    ]
    current = [
        item for item in state.get("mandates", ())
        if item.get("id") == current_mandate_id
        and item.get("feature_id") == feature_id
    ]
    if len(current) != 1 or (prior_mandate_id is not None and len(prior_indexes) != 1):
        return None
    chain = [*history[prior_indexes[0] if prior_mandate_id is not None else 0:], current[0]]
    outcome_digest = chain[0].get("outcome_digest")
    previous_recorded_revision = -1
    for mandate in chain:
        source_revision = mandate.get("source_revision")
        recorded_revision = mandate.get("recorded_revision")
        if (
            mandate.get("feature_id") != feature_id
            or not isinstance(outcome_digest, str)
            or mandate.get("outcome_digest") != outcome_digest
            or type(source_revision) is not int
            or type(recorded_revision) is not int
            or recorded_revision != source_revision + 1
            or recorded_revision <= previous_recorded_revision
            or source_revision < previous_recorded_revision
        ):
            return None
        previous_recorded_revision = recorded_revision
    return chain


def _continuity_evidence_scope_unchanged(
    state: ContinuityStateView, feature: ContinuityFeatureView, task: ContinuityTaskView,
    feature_id: str, prior_mandate_id: str | None, current_mandate_id: str,
    started_revision: int, reported_revision: int, *, require_criterion_digests: bool,
) -> bool:
    chain = _continuity_mandate_chain(state, feature_id, prior_mandate_id, current_mandate_id)
    if chain is None:
        return False
    source, current = chain[0], chain[-1]
    if prior_mandate_id is None:
        # Pre-mandate evidence can satisfy a prerequisite, not authorize or accept work in scope.
        if (
            current["mode"] != "PARTIAL"
            or task["id"] in current.get("task_ids", ())
            or task["increment_id"] in current.get("increment_ids", ())
            or reported_revision > source["source_revision"]
        ):
            return False
    elif (
        not _continuity_mandate_evidence_in_window(
            started_revision, reported_revision, source["recorded_revision"], chain[1]["source_revision"],
        )
        or not _continuity_mandate_covers_task(source, task)
        or not _continuity_partial_task_matches(source, task, _continuity_digest(task))
    ):
        return False
    return _continuity_task_scope_unchanged(
        chain, feature, task, require_criterion_digests=require_criterion_digests,
        require_source_references=prior_mandate_id is not None,
    )


def _continuity_mandate_reference(
    mandate: _ContinuityMandate,
    key: str,
    identity: str,
) -> dict[str, object] | None:
    references = mandate.get(key, [])
    if not isinstance(references, Sequence):
        return None
    return next(
        (
            item for item in references
            if isinstance(item, dict) and item.get("id") == identity
        ),
        None,
    )


def _continuity_mandate_covers_task(
    mandate: _ContinuityMandate, task: ContinuityTaskView,
) -> bool:
    criterion_ids = {
        item.get("id") for item in mandate.get("criteria", ())
    }
    if not set(task["criteria_ids"]) <= criterion_ids:
        return False
    if mandate.get("mode") == "PARTIAL":
        return (
            task["id"] in mandate.get("task_ids", [])
            or task["increment_id"] in mandate.get("increment_ids", [])
        )
    increment_ids = {
        item.get("id") for item in mandate.get("increments", ())
    }
    return task["increment_id"] is None or task["increment_id"] in increment_ids


def _continuity_partial_task_matches(
    mandate: _ContinuityMandate,
    task: ContinuityTaskView,
    task_digest: str,
) -> bool:
    if mandate.get("mode") != "PARTIAL":
        return True
    references = mandate.get("task_scope", ())
    return any(
        item.get("id") == task["id"] and item.get("digest") == task_digest
        for item in references
    )


def _continuity_task_scope_unchanged(
    chain: Sequence[_ContinuityMandate],
    feature: ContinuityFeatureView,
    task: ContinuityTaskView,
    *,
    require_criterion_digests: bool,
    require_source_references: bool,
) -> bool:
    for criterion_id in task["criteria_ids"]:
        criterion = next(
            (
                item for item in feature["criteria"]
                if item["id"] == criterion_id
            ),
            None,
        )
        if criterion is None:
            return False
        digest = _continuity_digest(criterion)
        source_reference = _continuity_mandate_reference(
            chain[0], "criteria", criterion_id,
        )
        if require_source_references and source_reference is None:
            return False
        if require_criterion_digests and any(
            (reference := _continuity_mandate_reference(
                mandate, "criteria", criterion_id,
            )) is not None
            and reference.get("digest") != digest
            for mandate in chain
        ):
            return False
    increment_id = task["increment_id"]
    if increment_id is not None:
        increment = next(
            (
                item for item in feature.get("increments", ())
                if item["id"] == increment_id
            ),
            None,
        )
        if increment is None:
            return False
        digest = _continuity_digest({
            "id": increment_id, "outcome": increment["outcome"],
        })
        source_reference = _continuity_mandate_reference(
            chain[0], "increments", increment_id,
        )
        if require_source_references and source_reference is None:
            return False
        if any(
            (reference := _continuity_mandate_reference(
                mandate, "increments", increment_id,
            )) is not None
            and reference.get("digest") != digest
            for mandate in chain
        ):
            return False
    return True


def _continuity_reusable_check(
    state: ContinuityStateView,
    feature: ContinuityFeatureView,
    task: ContinuityTaskView,
    criterion: _ContinuityCriterion,
    receipt: ContinuityCheck,
    *,
    require_latest: bool,
) -> bool:
    feature_id = feature.get("id")
    cycle = receipt.get("feature_cycle")
    current_mandate_id = feature.get("mandate_id")
    source_mandate_id = receipt.get("mandate_id")
    recorded_revision = receipt.get("recorded_revision")
    if (
        not isinstance(feature_id, str)
        or type(cycle) is not int
        or not isinstance(current_mandate_id, str)
        or source_mandate_id == current_mandate_id
        or receipt.get("feature_id") != feature_id
        or not _cycle_matches(feature, cycle)
        or receipt.get("task_id") != task["id"]
        or receipt.get("task_digest") != _continuity_digest(task)
        or receipt.get("criterion_id") != criterion["id"]
        or receipt.get("criterion_digest") != _continuity_digest(criterion)
        or receipt.get("check_kind") != criterion.get("check_kind")
        or receipt.get("check_target") != criterion.get("check_target")
        or receipt.get("purpose") != criterion.get("description")
        or not (
            receipt.get("evidence_status") in ("VERIFIED", "FAILED")
            and receipt.get("source") in ("CALLER_FORWARDED_UNATTESTED", "CORE_OBSERVED", "OPENCODE_SHELL_OBSERVED",
                                          *PYTHON_OBSERVERS)
            or receipt.get("evidence_status") == "REPORTED" and receipt.get("source") == "CALLER_REPORTED"
        )
        or type(recorded_revision) is not int
        or receipt.get("evidence_ref")
        != (
            f"continuity:{feature_id}:{cycle}:{criterion['id']}:"
            f"{recorded_revision}"
        )
    ):
        return False
    if not _continuity_evidence_scope_unchanged(
        state, feature, task, feature_id, source_mandate_id, current_mandate_id,
        recorded_revision, recorded_revision, require_criterion_digests=True,
    ):
        return False
    return not require_latest or not any(
        item.get("criterion_id") == criterion["id"]
        and item.get("task_id") == task["id"]
        and item.get("feature_id", feature_id) == feature_id
        and type(item.get("recorded_revision")) is int
        and item["recorded_revision"] > recorded_revision
        for item in state["checks"]
    )


def continuity_task_status(
    state: ContinuityStateView,
    feature: ContinuityFeatureView,
    task: ContinuityTaskView,
    tasks: Sequence[ContinuityTaskView] | None = None,
) -> str:
    """Derive operational status; a report alone never completes a Task."""
    return _continuity_task_progress(state, feature, task, tasks)[0]


def _continuity_task_progress(
    state: ContinuityStateView, feature: ContinuityFeatureView,
    task: ContinuityTaskView, tasks: Sequence[ContinuityTaskView] | None,
    *, reported_task_checks: dict[str, _CurrentChecks] | None = None,
) -> tuple[str, bool]:
    """Distinguish completion from successful work that can unblock a dependent Task."""
    execution = state["execution"]
    if execution is not None and execution["task_id"] == task["id"]:
        return "OUTCOME_UNKNOWN", False
    attempts = [item for item in state["attempts"] if item["task_id"] == task["id"]]
    events = [
        item for item in state.get("task_events", ())
        if item["task_id"] == task["id"]
    ]
    latest_event = events[-1] if events else None
    if latest_event is not None:
        if latest_event["event"] == "BLOCKED":
            return "BLOCKED", False
        if latest_event["event"] == "CANCELED":
            return "CANCELED", False
        if latest_event["event"] == "REOPENED" and len(attempts) <= latest_event["attempt_count"]:
            return "READY", False
    if not attempts:
        return "READY", False
    last = attempts[-1]
    feature_id = feature.get("id")
    if (
        isinstance(feature_id, str)
        and last.get("feature_id", feature_id) != feature_id
        or not _cycle_matches(feature, last.get("feature_cycle"))
        or "task_digest" in last and last["task_digest"] != _continuity_digest(task)
        or "mandate_id" in feature
        and last.get("mandate_id") != feature.get("mandate_id")
        and not _continuity_reusable_attempt(state, feature, task, last)
    ):
        return "READY", False
    if last["status"] in ("STARTED", "OUTCOME_UNKNOWN"):
        return "OUTCOME_UNKNOWN", False
    if last["status"] == "RECONCILED_INCOMPLETE":
        return "READY", False
    if last.get("result_status") == "BLOCKED":
        return "BLOCKED", False
    if last["status"] == "REPORTED" and last.get("result_status") != "SUCCEEDED":
        return "REPORTED", False
    if last["status"] not in ("REPORTED", "RECONCILED_COMPLETE"):
        return "READY", False
    current_checks = continuity_current_checks(
        state, feature, tasks=tasks, task_id=task["id"],
    )
    checks = current_checks
    if latest_event is not None and latest_event["event"] == "REOPENED":
        checks = {
            identity: check for identity, check in checks.items()
            if type(recorded_revision := check.get("recorded_revision")) is int
            and recorded_revision > latest_event["recorded_revision"]
        }
    verdicts = {
        identity: review["decision"] for identity, check in checks.items()
        if (review := _review_decision_current(state, feature, identity, check)) is not None
    }
    if all(
        checks.get(identity, {}).get("passed") is True or verdicts.get(identity) == "ACCEPTED"
        for identity in task["criteria_ids"]
    ):
        return "COMPLETED", True
    implemented = (
        "task_digest" in last and continuity_attempt_success_attributed(last)
        and not any(check.get("status") == "FAILED" for check in checks.values())
    )
    if implemented and any(
        decision["task_id"] == task["id"] and decision["decision"] == "REJECTED"
        for decision in state.get("review_decisions", ())
    ):
        # Replacing a report is not a decision about the implementation it describes.
        start = last.get("started_revision", 0)
        if latest_event is not None and latest_event["event"] == "REOPENED":
            start = max(start, latest_event["recorded_revision"] + 1)
        reviewed = continuity_current_checks(
            state, feature, tasks=tasks, task_id=task["id"], _reviewed_since=start,
        )
        implemented = all(check.get("review_verdict") != "REJECTED" for check in reviewed.values())
    if reported_task_checks is not None:
        # Pending verification applies its own reopen cutoff to these checks.
        reported_task_checks[task["id"]] = current_checks
    return "REPORTED", implemented


def continuity_task_prerequisites(
    dependencies: Mapping[str, Sequence[str]], task_ids: Iterable[str],
) -> Iterator[str]:
    """Walk prerequisite closure, regardless of intermediate Task status."""
    pending = deque(dependency for identity in task_ids for dependency in dependencies[identity])
    seen: set[str] = set()
    while pending:
        dependency = pending.popleft()
        if dependency not in seen:
            seen.add(dependency)
            yield dependency
            pending.extend(dependencies.get(dependency, ()))


def continuity_task_eligible(
    state: ContinuityStateView,
    feature: ContinuityFeatureView,
    tasks: Sequence[ContinuityTaskView],
    task: ContinuityTaskView,
    *,
    task_progress: Mapping[str, tuple[str, bool]] | None = None,
) -> bool:
    """Require current successful work for every transitive in-scope dependency."""
    by_id = {item["id"]: item for item in tasks}

    def progress(identity: str) -> tuple[str, bool]:
        if task_progress is not None:
            return task_progress.get(identity, ("", False))
        item = by_id.get(identity)
        return ("", False) if item is None else _continuity_task_progress(state, feature, item, tasks)

    if progress(task["id"])[0] != "READY":
        return False
    partial = next((
        mandate for mandate in state.get("mandates", ())
        if mandate["id"] == feature.get("mandate_id") and mandate["mode"] == "PARTIAL"
    ), None)
    for dependency in continuity_task_prerequisites(
        {identity: item["depends_on"] for identity, item in by_id.items()}, (task["id"],),
    ):
        status, implemented = progress(dependency)
        if not implemented or (
            partial is not None and not _continuity_mandate_covers_task(partial, by_id[dependency])
            and status != "COMPLETED"
        ):
            return False
    return True


def continuity_pending_verifications(
    state: ContinuityStateView, feature: ContinuityFeatureView,
    tasks: Sequence[ContinuityTaskView], task: ContinuityTaskView,
    *, _current_checks: _CurrentChecks | None = None,
) -> Iterator[str]:
    """Yield missing bound receipts for this reported Task, without borrowing from another."""
    attempt = next((
        item for item in reversed(state["attempts"]) if item["task_id"] == task["id"]
    ), None)
    if (
        attempt is None or attempt.get("task_digest") != _continuity_digest(task)
        or not (
            attempt["status"] == "RECONCILED_COMPLETE"
            or (attempt["status"] == "REPORTED" and attempt.get("result_status") == "SUCCEEDED")
        )
    ):
        return
    checks = (
        continuity_current_checks(state, feature, tasks=tasks, task_id=task["id"])
        if _current_checks is None else _current_checks
    )
    reopened = next((
        item["recorded_revision"] for item in reversed(state.get("task_events", ()))
        if item["task_id"] == task["id"] and item["event"] == "REOPENED"
    ), 0)
    for criterion in feature["criteria"]:
        identity = criterion["id"]
        if identity not in task["criteria_ids"] or criterion.get("check_kind") not in (
            "python-unittest", "node-test", "artifact-present", "observed-shell", "review",
        ):
            continue
        check = checks.get(identity)
        if check is None or check.get("status") == "STALE" or (
            type(revision := check.get("recorded_revision")) is int and revision <= reopened
        ):
            yield identity


def continuity_objective_coverage(
    state: ContinuityStateView,
    feature: ContinuityFeatureView,
    tasks: Sequence[ContinuityTaskView],
) -> ContinuityObjectiveCoverage:
    """Derive current Increment-to-Task coverage and operational Task states once."""
    reported_task_checks: dict[str, _CurrentChecks] = {}
    progress = {
        task["id"]: _continuity_task_progress(
            state, feature, task, tasks, reported_task_checks=reported_task_checks,
        )
        for task in tasks
    }
    task_statuses = {identity: status for identity, (status, _) in progress.items()}
    task_eligibility = {
        task["id"]: continuity_task_eligible(state, feature, tasks, task, task_progress=progress)
        for task in tasks
    }
    task_ids_by_increment: dict[str, list[str]] = {
        increment["id"]: [] for increment in feature.get("increments", ())
    }
    for task in tasks:
        if task["increment_id"] in task_ids_by_increment:
            assert task["increment_id"] is not None
            task_ids_by_increment[task["increment_id"]].append(task["id"])

    increments: list[ContinuityIncrementCoverage] = []
    for increment_id, task_ids in task_ids_by_increment.items():
        statuses = [task_statuses[task_id] for task_id in task_ids]
        if not statuses:
            status = "PENDING"
        elif "OUTCOME_UNKNOWN" in statuses:
            status = "UNKNOWN_EFFECT"
        elif any(item in ("BLOCKED", "CANCELED") for item in statuses):
            status = "BLOCKED"
        elif all(item == "COMPLETED" for item in statuses):
            status = "FINISHED"
        elif "REPORTED" in statuses:
            status = "REPORTED"
        elif "READY" in statuses and not any(task_eligibility[task_id] for task_id in task_ids):
            status = "INELIGIBLE"
        else:
            status = "PENDING"
        increments.append({
            "id": increment_id,
            "status": status,
            "task_ids": task_ids,
        })
    return {
        "task_statuses": task_statuses,
        "task_implemented": {identity: implemented for identity, (_, implemented) in progress.items()},
        "task_eligibility": task_eligibility,
        "reported_task_checks": reported_task_checks,
        "increments": increments,
        "missing_increment_task_ids": [
            item["id"] for item in increments if not item["task_ids"]
        ],
    }


def _review_is_observed(review: Mapping[str, object] | None) -> bool:
    return review is not None and review["decision"] == "ACCEPTED" and bool(review.get("verdict_message_id"))


def _review_decision_current(
    state: ContinuityStateView,
    feature: ContinuityFeatureView,
    criterion_id: str,
    check: dict[str, object],
) -> _ContinuityReviewDecision | None:
    if (
        check.get("check_kind") != "review"
        or check.get("status") != "REPORTED"
        or not isinstance(check.get("evidence_ref"), str)
    ):
        return None
    feature_id = feature.get("id")
    feature_cycle = feature.get("cycle")
    for decision in reversed(state.get("review_decisions", ())):
        if (
            decision["criterion_id"] == criterion_id
            and decision["evidence_ref"] == check["evidence_ref"]
            and (not decision.get("verdict_message_id", "").startswith("delegated:")
                 or decision["feature_cycle"] == feature_cycle)
            and decision["criterion_digest"] == check.get("criterion_digest")
            and decision["task_id"] == check.get("task_id")
            and decision["task_digest"] == check.get("task_digest")
            and (
                not isinstance(feature_id, str)
                or decision["feature_id"] == feature_id
            )
            and (
                type(feature_cycle) is not int
                or decision["feature_cycle"] == check.get("feature_cycle", feature_cycle)
            )
            and (
                "mandate_id" not in feature
                or decision["mandate_id"] == check.get("mandate_id", feature.get("mandate_id"))
            )
        ):
            return decision
    return None


def continuity_close_blockers(
    state: ContinuityStateView,
    feature_id: str,
    feature_state: _ContinuityFeatureState,
    feature: ContinuityFeatureView,
    tasks: Sequence[ContinuityTaskView],
    coverage: ContinuityObjectiveCoverage | None = None,
    *,
    _current_checks: dict[str, dict[str, object]] | None = None,
) -> tuple[str, ...]:
    """Return objective closure blockers without treating reports as evidence."""
    objective_coverage = (
        continuity_objective_coverage(state, feature, tasks)
        if coverage is None else coverage
    )
    blockers: list[str] = []
    if state["execution"] is not None:
        blockers.append("a checkpointed Task has an unknown outcome")
    if feature_id in state["paused_features"]:
        blockers.append("paused work must be explicitly resumed before closure")
    if not feature.get("mandate_scope_current", True):
        blockers.append("the current implementation mandate scope is stale")
    if objective_coverage["missing_increment_task_ids"]:
        blockers.append(
            "Increments have no linked Tasks: "
            + ", ".join(objective_coverage["missing_increment_task_ids"])
        )
    checks = (
        continuity_current_checks(state, feature, tasks=tasks)
        if _current_checks is None else _current_checks
    )
    missing = [
        item["id"] for item in feature["criteria"]
        if not checks.get(item["id"], {}).get("passed")
        and (
            (review := _review_decision_current(
                state, feature, item["id"], checks.get(item["id"], {}),
            ))
            is None
            or review["decision"] != "ACCEPTED"
        )
    ]
    incomplete = [
        task["id"] for task in tasks
        if objective_coverage["task_statuses"][task["id"]] != "COMPLETED"
    ]
    if missing:
        blockers.append(
            "criteria lack current passing checks or explicit review decisions: "
            + ", ".join(missing)
        )
    if incomplete:
        blockers.append("Tasks are not complete: " + ", ".join(incomplete))
    if feature_state["status"] != "OPEN":
        blockers.append("only an open Feature can be closed")
    return tuple(blockers)


def _continuity_digest(value: object) -> str:
    return sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _continuity_mandate_scope_matches(
    mode: str,
    mandate_criteria: Sequence[Mapping[str, object]],
    mandate_increments: Sequence[Mapping[str, object]],
    criteria: Sequence[Mapping[str, object]],
    increments: Sequence[Mapping[str, object]],
) -> bool:
    """Compare a mandate's exact current Outcome/criterion/Increment references."""
    criterion_ids = {item.get("id") for item in mandate_criteria}
    increment_ids = {item.get("id") for item in mandate_increments}
    criteria_scope = [
        {"id": item["id"], "digest": _continuity_digest(item)}
        for item in criteria
        if mode == "ALL" or item["id"] in criterion_ids
    ]
    increment_scope = [
        {
            "id": item["id"],
            "digest": _continuity_digest({
                "id": item["id"], "outcome": item["outcome"],
            }),
        }
        for item in increments
        if mode == "ALL" or item["id"] in increment_ids
    ]
    return (
        mandate_criteria == criteria_scope
        and mandate_increments == increment_scope
    )


def _mandate_scope_matches(mandate: ContinuityMandate, feature: ContinuityFeatureDocument) -> bool:
    return (
        feature["id"] == mandate["feature_id"] and mandate.get("outcome_digest") == _continuity_digest(feature["outcome"])
        and _continuity_mandate_scope_matches(
            mandate["mode"], mandate["criteria"], mandate["increments"], feature["criteria"], feature["increments"],
        )
    )


def _completion_basis_digest(
    feature_id: str, cycle: int, documents: Mapping[str, str | None],
) -> str:
    return _continuity_digest((feature_id, cycle, documents))

def _mandate_task_ids(mandate: ContinuityMandate, tasks: Sequence[ContinuityTaskDocument]) -> list[str]:
    task_ids = set(mandate.get("task_ids", []))
    increments = set(mandate.get("increment_ids", []))
    return [
        task["id"] for task in tasks
        if mandate["mode"] == "ALL" or task["id"] in task_ids or task["increment_id"] in increments
    ]


def _mandate_task_scope_matches(mandate: ContinuityMandate, tasks: Sequence[ContinuityTaskDocument]) -> bool:
    criteria = {item["id"] for item in mandate["criteria"]}
    increments = {item["id"] for item in mandate["increments"]}
    scoped = set(_mandate_task_ids(mandate, tasks))
    selected = [task for task in tasks if task["id"] in scoped]
    if mandate["mode"] == "PARTIAL":
        references = {item["id"]: item["digest"] for item in mandate.get("task_scope", [])}
        if (
            references != {task["id"]: _continuity_digest(task) for task in selected}
            or not set(mandate.get("task_ids", [])) <= scoped
            or "task_scope" not in mandate
        ):
            return False
    return all(
        (task["increment_id"] is None or task["increment_id"] in increments) and set(task["criteria_ids"]) <= criteria
        for task in selected
    )


# Visible markers travel with the criterion digest and survive Markdown round trips.
_HUMAN_BOUNDARY = re.compile(
    r"\b(?:(?P<human_only>human[- ]only)|(?P<owner_only>owner[- ]only)|"
    r"(?P<real_participant>real[- ]participants?)|(?P<unresolved_product_decision>unresolved product decision))\b"
    r"|(?P<participant>\[participant\])|(?P<product_decision>\[product-decision\])", re.IGNORECASE,
)


def delegation_boundary(
    feature: ContinuityFeatureDocument, task: ContinuityTaskDocument, criterion_id: str,
) -> str | None:
    criterion = next(c for c in feature["criteria"] if c["id"] == criterion_id)
    for field, text in (
        ("feature.title", feature["title"]), ("feature.outcome", feature["outcome"]),
        ("task.title", task["title"]), ("task.description", task["description"]),
        ("criterion.description", criterion["description"]), ("criterion.check_target", criterion["check_target"]),
    ):
        for match in _HUMAN_BOUNDARY.finditer(text):
            # A title can name the audience of a kit without requiring participant results.
            if field == "feature.title" and match.lastgroup == "real_participant":
                continue
            return f"{field} ({match.lastgroup})"
    return None
