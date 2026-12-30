"""Read-side status, diagnostics, and mandate projections for continuity."""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Callable, Mapping
from functools import cache
from hashlib import sha256
from pathlib import Path
from typing import cast

from .continuity_documents import (
    _ALIAS,
    _ID,
    _acceptance_definition_digest,
    _spec_definition,
    ConstitutionVersion,
    admitted_constitutions,
    index_write as _index_write,
    parse_all as _parse_all_documents,
    admitted_project_decisions,
)
from .domain import (
    PYTHON_OBSERVERS,
    PROJECT_ADOPTION_PATH,
    PROJECT_CONSTITUTION_PATH,
    PROJECT_DECISIONS_PATH,
    ContinuityAcceptance,
    ContinuityAcceptanceCriterion,
    ContinuityAcceptanceIncrement,
    ContinuityAcceptanceTask,
    ContinuityAttempt,
    ContinuityClosure,
    ContinuityCriterionDocument,
    ContinuityDecisionDocument,
    ContinuityError,
    ContinuityFeatureDocument,
    ContinuityMandate,
    ContinuityReviewDecision,
    ContinuityStateData,
    continuity_attempt_success_attributed,
    continuity_evidence_cycle_floor,
    ContinuityTaskDocument,
)
from .lifecycle import (
    ContinuityFeatureView,
    ContinuityObjectiveCoverage,
    ContinuityStateView,
    ContinuityTaskView,
    _completion_basis_digest,
    _continuity_digest as _digest,
    _mandate_scope_matches,
    _mandate_task_ids,
    _mandate_task_scope_matches,
    _review_is_observed,
    continuity_close_blockers,
    continuity_current_checks,
    continuity_objective_coverage,
    continuity_pending_verifications,
    continuity_receipt_outcomes_current,
    continuity_stale_artifacts,
    continuity_task_prerequisites,
    continuity_task_reports,
)
from .persistence import ContinuityPersistence


def _continuity_state_view(
    state: ContinuityStateData,
) -> ContinuityStateView:
    execution = state["execution"]
    view: ContinuityStateView = {
        "checks": tuple(state["checks"]),
        "attempts": (),
        "execution": None if execution is None else {"task_id": execution["task_id"]},
        "paused_features": tuple(state["paused_features"]),
    }
    view["attempts"] = tuple(state["attempts"])
    view["task_events"] = tuple(state.get("task_events", ()))
    view["review_decisions"] = tuple(state.get("review_decisions", ()))
    view["mandates"] = tuple(_current_mandates(state).values())
    view["mandate_history"] = tuple(state.get("mandate_history", ()))
    return view


def _continuity_feature_view(
    feature: ContinuityFeatureDocument,
    state: ContinuityStateData | None = None,
    tasks: list[ContinuityTaskDocument] | None = None,
) -> ContinuityFeatureView:
    view = cast(
        ContinuityFeatureView,
        cast(object, {
            "criteria": tuple(feature["criteria"]),
            "increments": tuple(feature["increments"]),
        }),
    )
    if state is not None:
        feature_id = feature["id"]
        view["id"] = feature_id
        view["outcome"] = feature["outcome"]
        view["outcome_digest"] = _digest(feature["outcome"])
        view["cycle"] = state["features"][feature_id]["cycle"]
        view["evidence_cycle_floor"] = continuity_evidence_cycle_floor(state["reopens"], feature_id)
        mandate = _feature_mandate(state, feature_id)
        view["mandate_id"] = None if mandate is None else mandate["id"]
        view["mandate_scope_current"] = (
            mandate is None
            or (
                _mandate_scope_matches(mandate, feature)
                and (
                    tasks is None
                    or _mandate_task_scope_matches(mandate, tasks)
                )
            )
        )
    return view


def _continuity_task_view(task: ContinuityTaskDocument) -> ContinuityTaskView:
    return {
        "id": task["id"],
        "title": task["title"],
        "description": task["description"],
        "increment_id": task["increment_id"],
        "criteria_ids": tuple(task["criteria_ids"]),
        "depends_on": tuple(task["depends_on"]),
    }


def _current_review_decision(
    state: ContinuityStateData,
    feature_id: str,
    cycle: int,
    criterion: ContinuityCriterionDocument,
    check: Mapping[str, object],
    mandate_id: str | None,
) -> ContinuityReviewDecision | None:
    for decision in reversed(state.get("review_decisions", [])):
        if (
            decision["feature_id"] == feature_id
            and decision["feature_cycle"] == check.get("feature_cycle", cycle)
            and (not decision.get("verdict_message_id", "").startswith("delegated:") or decision["feature_cycle"] == cycle)
            and decision["criterion_id"] == criterion["id"]
            and decision["criterion_digest"] == _digest(criterion)
            and decision["evidence_ref"] == check.get("evidence_ref")
            and decision["task_id"] == check.get("task_id")
            and decision["task_digest"] == check.get("task_digest")
            and decision["mandate_id"] == check.get("mandate_id", mandate_id)
        ):
            return decision
    return None


_AcceptanceBasis = tuple[
    list[ContinuityAcceptanceCriterion], list[ContinuityAcceptanceTask], list[ContinuityAcceptanceIncrement],
]


def _acceptance_basis(
    state: ContinuityStateData,
    feature_id: str,
    feature: ContinuityFeatureDocument,
    tasks: list[ContinuityTaskDocument],
    mandate_id: str | None,
    coverage: ContinuityObjectiveCoverage | None = None,
    *, require_observed_reviews: bool = False,
) -> _AcceptanceBasis:
    feature_view = _continuity_feature_view(feature, state, tasks)
    state_view = _continuity_state_view(state)
    task_views = tuple(_continuity_task_view(task) for task in tasks)
    objective_coverage = (
        continuity_objective_coverage(state_view, feature_view, task_views)
        if coverage is None
        else coverage
    )
    missing_increment_task_ids = objective_coverage["missing_increment_task_ids"]
    if missing_increment_task_ids:
        raise ContinuityError(
            "ACCEPTANCE_BLOCKED",
            "Increments have no linked Tasks: "
            + ", ".join(missing_increment_task_ids),
        )
    checks = continuity_current_checks(state_view, feature_view, tasks=task_views)
    criteria: list[ContinuityAcceptanceCriterion] = []
    for criterion in feature["criteria"]:
        check = checks.get(criterion["id"])
        if check is None:
            raise ContinuityError(
                "ACCEPTANCE_BLOCKED",
                f"criterion {criterion['id']} has no current attributable evidence",
            )
        evidence_status = check.get("status")
        review_decision = (
            _current_review_decision(
                state, feature_id, state["features"][feature_id]["cycle"],
                criterion, check, mandate_id,
            )
            if evidence_status == "REPORTED" and criterion["check_kind"] == "review"
            else None
        )
        if evidence_status != "VERIFIED" and not (
            evidence_status == "REPORTED"
            and review_decision is not None
            and review_decision["decision"] == "ACCEPTED"
        ):
            raise ContinuityError(
                "ACCEPTANCE_BLOCKED",
                f"criterion {criterion['id']} is not verified or explicitly accepted as a review",
            )
        if require_observed_reviews and evidence_status == "REPORTED":
            _require_observed_review(review_decision)
        check_ref = check.get("evidence_ref")
        check_revision = check.get("recorded_revision")
        task_id = check.get("task_id")
        task_digest = check.get("task_digest")
        reported_by = check.get("reported_by_session_id")
        if (
            not isinstance(check_ref, str)
            or type(check_revision) is not int
            or not isinstance(task_id, str)
            or not isinstance(task_digest, str)
            or not isinstance(reported_by, str)
            or (
                check.get("mandate_id") != mandate_id
                and check.get("reused_from_prior_mandate") is not True
            )
        ):
            raise ContinuityError(
                "ACCEPTANCE_BLOCKED",
                f"criterion {criterion['id']} does not have current revision-bound evidence",
            )
        criteria.append({
            "criterion_id": criterion["id"],
            "criterion_digest": _digest(criterion),
            "evidence_status": cast(str, evidence_status),
            "check_ref": check_ref,
            "check_revision": check_revision,
            "task_id": task_id,
            "task_digest": task_digest,
            "reported_by_session_id": reported_by,
            "review_decision_id": (
                None if review_decision is None else review_decision["id"]
            ),
        })

    accepted_tasks: list[ContinuityAcceptanceTask] = []
    criteria_by_id = {item["id"]: item for item in feature["criteria"]}
    task_statuses = objective_coverage["task_statuses"]
    for task, _ in zip(tasks, task_views, strict=True):
        if task_statuses.get(task["id"]) != "COMPLETED":
            raise ContinuityError(
                "ACCEPTANCE_BLOCKED", f"Task {task['id']} is not complete",
            )
        attempt = next((
            item for item in reversed(state["attempts"])
            if item["task_id"] == task["id"]
        ), None)
        evidence_ref = None if attempt is None else attempt.get("evidence_ref")
        reported_revision = None if attempt is None else attempt.get("reported_revision")
        reported_by_session_id = (
            None if attempt is None else attempt.get("reported_by_session_id")
        )
        attempt_mandate_id = None if attempt is None else attempt.get("mandate_id")
        if (
            attempt is None
            or attempt.get("feature_id") != feature_id
            or type(attempt_cycle := attempt.get("feature_cycle")) is not int
            or not feature_view.get("evidence_cycle_floor", 1) <= attempt_cycle <= state["features"][feature_id]["cycle"]
            or attempt.get("task_digest") != _digest(task)
            or attempt["status"] not in ("REPORTED", "RECONCILED_COMPLETE")
            or not isinstance(evidence_ref, str)
            or type(reported_revision) is not int
            or not isinstance(reported_by_session_id, str)
        ):
            raise ContinuityError(
                "ACCEPTANCE_BLOCKED",
                f"Task {task['id']} has no current attributable completed attempt",
            )
        current_task_checks = continuity_current_checks(
            state_view, feature_view, tasks=task_views, task_id=task["id"],
        )
        check_refs: list[str] = []
        for criterion_id in task["criteria_ids"]:
            check = current_task_checks.get(criterion_id)
            review_decision = (
                None if check is None else _current_review_decision(
                    state, feature_id, state["features"][feature_id]["cycle"],
                    criteria_by_id[criterion_id],
                    check,
                    mandate_id,
                )
            )
            if check is None or not (
                check.get("status") == "VERIFIED"
                or (
                    check.get("status") == "REPORTED"
                    and review_decision is not None
                    and review_decision["decision"] == "ACCEPTED"
                )
            ):
                raise ContinuityError(
                    "ACCEPTANCE_BLOCKED",
                    f"Task {task['id']} criterion {criterion_id} has no current passing evidence",
                )
            if require_observed_reviews and check.get("status") == "REPORTED":
                _require_observed_review(review_decision)
            check_ref = check.get("evidence_ref")
            if not isinstance(check_ref, str):
                raise ContinuityError(
                    "ACCEPTANCE_BLOCKED",
                    f"Task {task['id']} criterion {criterion_id} has no current evidence reference",
                )
            check_refs.append(check_ref)
        accepted_tasks.append({
            "task_id": task["id"],
            "task_digest": _digest(task),
            "attempt": attempt["attempt"],
            "attempt_status": attempt["status"],
            "evidence_ref": evidence_ref,
            "reported_revision": reported_revision,
            "reported_by_session_id": reported_by_session_id,
            "attempt_mandate_id": (
                attempt_mandate_id
                if isinstance(attempt_mandate_id, str) else None
            ),
            "check_refs": check_refs,
        })
    increment_coverage: list[ContinuityAcceptanceIncrement] = []
    increments_by_id = {
        item["id"]: item for item in feature["increments"]
    }
    task_by_id = {item["id"]: item for item in tasks}
    for increment_projection in objective_coverage["increments"]:
        increment_id = increment_projection["id"]
        increment = increments_by_id[increment_id]
        increment_task_ids = increment_projection["task_ids"]
        increment_coverage.append({
            "increment_id": increment_id,
            "increment_digest": _digest({
                "id": increment_id, "outcome": increment["outcome"],
            }),
            "tasks": [
                {
                    "task_id": task_id,
                    "task_digest": _digest(task_by_id[task_id]),
                }
                for task_id in increment_task_ids
            ],
        })
    return criteria, accepted_tasks, increment_coverage


def _latest_acceptance(
    state: ContinuityStateData, feature_id: str, cycle: int,
) -> ContinuityAcceptance | None:
    return next(
        (
            item for item in reversed(state.get("acceptances", []))
            if item["feature_id"] == feature_id and item["cycle"] == cycle
        ),
        None,
    )


def _review_report_superseded(state: ContinuityStateData, task_id: str, revision: object) -> bool:
    """A new decision cannot spend a report predating a Task reopening or new attempt."""
    return type(revision) is not int or any(
        item["task_id"] == task_id and item["event"] == "REOPENED" and item["recorded_revision"] >= revision
        for item in state.get("task_events", [])
    ) or any(
        item["task_id"] == task_id and item.get("started_revision", 0) >= revision
        for item in state["attempts"]
    )


def _require_observed_review(review: ContinuityReviewDecision | None) -> None:
    if not _review_is_observed(review):
        raise ContinuityError("ATTRIBUTABLE_REVIEW_DECISION_REQUIRED", "subjective evidence needs the exact host-bound decision")


def _acceptance_matches_current(
    state: ContinuityStateData,
    acceptance: ContinuityAcceptance,
    feature_id: str,
    feature: ContinuityFeatureDocument,
    tasks: list[ContinuityTaskDocument],
    mandate_id: str | None,
    coverage: ContinuityObjectiveCoverage | None = None,
    *, basis: _AcceptanceBasis | None = None,
) -> bool:
    if (
        acceptance["feature_id"] != feature_id
        or acceptance["cycle"] != state["features"][feature_id]["cycle"]
        or acceptance["mandate_id"] != mandate_id
        or not _acceptance_outcome_current(state, acceptance, feature, tasks)
    ):
        return False
    try:
        criteria, accepted_tasks, increment_coverage = basis or _acceptance_basis(
            state, feature_id, feature, tasks, mandate_id, coverage,
        )
    except ContinuityError:
        return False
    previous_increments = acceptance.get("increment_coverage")
    return (
        acceptance["criteria"] == criteria
        and acceptance["tasks"] == accepted_tasks
        and (
            previous_increments == increment_coverage
            or previous_increments is not None and _acceptance_definition_current(acceptance, feature, tasks)
            and [(row["increment_id"], row["tasks"]) for row in previous_increments]
            == [(row["increment_id"], row["tasks"]) for row in increment_coverage]
        )
    )


def _acceptance_definition_current(
    acceptance: ContinuityAcceptance, feature: ContinuityFeatureDocument, tasks: list[ContinuityTaskDocument],
) -> bool:
    return acceptance.get("outcome_digest") == _acceptance_definition_digest(feature, tasks)


def _acceptance_outcome_current(
    state: ContinuityStateData, acceptance: ContinuityAcceptance, feature: ContinuityFeatureDocument,
    tasks: list[ContinuityTaskDocument],
) -> bool:
    return (
        _acceptance_definition_current(acceptance, feature, tasks)
        or _accepted_outcome_digest(state, acceptance) == _digest(feature["outcome"])
    )


def _acceptance_mandate(
    state: ContinuityStateData, acceptance: ContinuityAcceptance,
) -> ContinuityMandate | None:
    if acceptance["mandate_id"] is not None:
        current = _feature_mandate(state, acceptance["feature_id"])
        for mandate in (current, *state.get("mandate_history", [])):
            if (
                mandate is not None and mandate["id"] == acceptance["mandate_id"]
                and mandate["feature_id"] == acceptance["feature_id"]
                and mandate["recorded_revision"] <= acceptance["basis_revision"]
            ):
                return mandate
    return None


def _accepted_outcome_digest(state: ContinuityStateData, acceptance: ContinuityAcceptance) -> str | None:
    if "outcome_digest" in acceptance:
        return acceptance["outcome_digest"]
    mandate = _acceptance_mandate(state, acceptance)
    return None if mandate is None else mandate.get("outcome_digest")


def _completed_scope_changed(
    state: ContinuityStateData, feature: ContinuityFeatureDocument,
    tasks: list[ContinuityTaskDocument],
    *,
    document_digests: Mapping[str, str | None],
    previous_spec: ContinuityFeatureDocument | None = None,
) -> bool:
    feature_id = feature["id"]
    feature_state = state["features"][feature_id]
    closure = next((item for item in reversed(state["closures"])
                    if item["feature_id"] == feature_id and item["cycle"] == feature_state["cycle"]), None)
    if closure is None:
        return False
    acceptance = next((item for item in state.get("acceptances", [])
                       if item["id"] == closure.get("acceptance_id")), None)
    if acceptance is not None and _acceptance_definition_current(acceptance, feature, tasks):
        return False

    # A historical receipt is not a fresh certification. Only compare against
    # admitted content or a verified pre-edit definition when its basis is incomplete.
    prefix = f"specs/{feature_state['directory']}"
    spec_path, tasks_path = f"{prefix}/spec.md", f"{prefix}/tasks.md"
    metadata = state.get("identity_metadata", {})
    same_spec = (
        document_digests[spec_path] == state["documents"].get(spec_path)
        or previous_spec is not None and _spec_definition(previous_spec) == _spec_definition(feature)
    )
    same_tasks = (
        document_digests[tasks_path] == state["documents"].get(tasks_path)
        or feature_id in metadata and {item["id"]: _digest(item) for item in tasks} == {
            identity: item["digest"] for identity, item in metadata.items()
            if item["kind"] == "T" and item["feature_id"] == feature_id and item["active"]
        }
    )
    return not (same_spec and same_tasks)


def _task_owner(state: ContinuityStateData, task_id: str) -> str | None:
    metadata = state.get("identity_metadata", {}).get(task_id)
    if metadata is not None:
        if metadata.get("kind") != "T" or not metadata.get("active"):
            return None
        feature_id = metadata.get("feature_id")
    else:
        execution = state["execution"]
        if execution is None or execution["task_id"] != task_id:
            return None
        feature_id = _active_attempt(state).get("feature_id")
    return feature_id if isinstance(feature_id, str) and feature_id in state["features"] else None


def _feature_mandate(
    state: ContinuityStateData, feature_id: str,
) -> ContinuityMandate | None:
    mandates = state.get("mandates")
    if mandates is not None:
        return mandates.get(feature_id)
    legacy = state.get("mandate")
    return legacy if legacy is not None and legacy["feature_id"] == feature_id else None


def _active_feature_id(state: ContinuityStateData, session_id: str) -> str | None:
    """Session choices win. The append-only ID ledger retains creation order across JSON sorting."""
    explicit = state["session_features"].get(session_id)
    if explicit is not None:
        return explicit
    features = state["features"]
    return next((key for key in reversed(state["ids"])
                 if key in features and features[key]["status"] == "OPEN"), None)


def _current_mandates(
    state: ContinuityStateData,
) -> dict[str, ContinuityMandate]:
    current = dict(state.get("mandates", {}))
    legacy = state.get("mandate")
    if legacy is not None:
        current.setdefault(legacy["feature_id"], legacy)
    return current


def _file_digest(path: Path) -> str | None:
    if not path.exists():
        return None
    try:
        if path.is_symlink() or not path.is_file():
            raise ContinuityError("UNSAFE_PATH", f"{path.name} is not a regular file")
        return sha256(path.read_bytes()).hexdigest()
    except OSError as error:
        raise ContinuityError("DOCUMENT_UNREADABLE", f"{path.name} cannot be read") from error


def _implementation_projection(
    state: ContinuityStateData, mandate: ContinuityMandate,
    feature: ContinuityFeatureDocument | None,
    tasks: list[ContinuityTaskDocument] | None,
    objective_coverage: ContinuityObjectiveCoverage | None = None, *,
    state_view: ContinuityStateView | None = None,
) -> dict[str, object]:
    view: dict[str, object] = {
        "id": mandate["id"], "mode": mandate["mode"],
        "feature_id": mandate["feature_id"],
        "source_revision": mandate["source_revision"],
        "recorded_revision": mandate["recorded_revision"],
        "started_by_session_id": mandate["session_id"],
        "close_feature": mandate["close_feature"],
        "outcome_digest": mandate.get("outcome_digest"),
        "criteria_scope": mandate["criteria"],
        "increments_scope": mandate["increments"],
        "criterion_ids": [item["id"] for item in mandate["criteria"]],
        "increment_ids": (
            list(mandate.get("increment_ids", []))
            if mandate["mode"] == "PARTIAL"
            else [item["id"] for item in mandate["increments"]]
        ),
        "next_task": None,
    }
    if mandate["mode"] == "PARTIAL":
        view["task_ids"] = list(mandate.get("task_ids", []))
    stale_reason: str | None = None
    if feature is None or tasks is None or not _mandate_scope_matches(mandate, feature):
        stale_reason = (
            "legacy mandate has no normative Feature Outcome binding"
            if "outcome_digest" not in mandate
            else "accepted Outcome, criterion, or Increment definition is unavailable or changed"
        )
    elif not _mandate_task_scope_matches(mandate, tasks):
        stale_reason = "a scoped Task definition or dependency scope changed"
    if stale_reason is not None:
        view.update({
            "status": "STALE_SCOPE",
            "stale_reason": stale_reason,
            "coverage": {
                "criteria_total": len(mandate["criteria"]), "criteria_passing": 0,
                "tasks_total": 0, "tasks_completed": 0,
                "increments_total": len(mandate["increments"]), "increments_finished": 0,
            },
            "criteria": [{"id": item["id"], "status": "STALE"} for item in mandate["criteria"]],
            "increments": [
                {"id": item["id"], "status": "STALE", "task_ids": []}
                for item in mandate["increments"]
            ],
            "tasks": [],
        })
        return view

    assert feature is not None and tasks is not None
    criterion_ids = {item["id"] for item in mandate["criteria"]}
    scoped_task_ids = set(_mandate_task_ids(mandate, tasks))
    scoped_tasks = [task for task in tasks if task["id"] in scoped_task_ids]
    current_state = _continuity_state_view(state) if state_view is None else state_view
    current_feature = _continuity_feature_view(feature, state, tasks)
    all_task_views = tuple(_continuity_task_view(item) for item in tasks)
    task_views = tuple(_continuity_task_view(item) for item in scoped_tasks)
    checks = continuity_current_checks(
        current_state, current_feature, tasks=task_views,
    )
    task_reports = continuity_task_reports(
        current_state, current_feature, task_views,
    )
    current_coverage = (
        continuity_objective_coverage(
            current_state, current_feature,
            all_task_views if mandate["mode"] == "PARTIAL" else task_views,
        )
        if mandate["mode"] == "PARTIAL" or objective_coverage is None
        else objective_coverage
    )
    task_statuses = current_coverage["task_statuses"]
    task_implemented = current_coverage["task_implemented"]
    task_eligibility = current_coverage["task_eligibility"]
    coverage_by_increment = {
        item["id"]: item for item in current_coverage["increments"]
    }
    task_projection: list[dict[str, object]] = []
    by_increment: dict[str | None, list[dict[str, object]]] = {}
    linked_tasks: dict[str, list[str]] = {identity: [] for identity in criterion_ids}
    for task in scoped_tasks:
        status = task_statuses[task["id"]]
        projection: dict[str, object] = {
            "id": task["id"], "increment_id": task["increment_id"],
            "status": status,
            "eligible": task_eligibility[task["id"]],
        }
        task_projection.append(projection)
        by_increment.setdefault(task["increment_id"], []).append(projection)
        for identity in task["criteria_ids"]:
            linked_tasks[identity].append(task["id"])

    criteria: list[dict[str, object]] = []
    for reference in mandate["criteria"]:
        identity = reference["id"]
        criterion = next(
            (item for item in feature["criteria"] if item["id"] == identity),
            None,
        )
        evidence = checks.get(identity)
        historical = None
        if evidence is None and criterion is not None:
            historical = _continuity_historical_check(
                state, feature, criterion, task_views,
                mandate["feature_id"],
            )
        report = task_reports.get(identity)
        evidence_status = (
            evidence.get("status", "STALE") if evidence is not None
            else "STALE" if historical is not None and report is None
            else "REPORTED" if report is not None
            else "PENDING"
        )
        review = (
            _current_review_decision(
                state, feature["id"], state["features"][feature["id"]]["cycle"], criterion, evidence, mandate["id"],
            )
            if evidence_status == "REPORTED" and evidence is not None and criterion is not None
            and criterion["check_kind"] == "review" else None
        )
        criteria.append({
            "id": identity,
            "status": "REVIEW_ACCEPTED" if review is not None and review["decision"] == "ACCEPTED" else {
                "VERIFIED": "PASSING",
                "FAILED": "FAILING",
                "REPORTED": "REPORTED",
                "STALE": "STALE",
            }.get(cast(str, evidence_status), "PENDING"),
            "evidence_status": evidence_status,
            "evidence": evidence or report or historical,
            **({"historical_evidence": historical} if historical is not None else {}),
        })
    increments: list[dict[str, object]] = []
    selected_increment_ids = (
        set(mandate.get("increment_ids", []))
        if mandate["mode"] == "PARTIAL"
        else {item["id"] for item in mandate["increments"]}
    )
    for reference in mandate["increments"]:
        if reference["id"] not in selected_increment_ids:
            continue
        covered = coverage_by_increment[reference["id"]]
        increments.append({
            "id": reference["id"],
            "status": covered["status"],
            "task_ids": covered["task_ids"],
        })

    missing_increment_tasks = [
        identity for identity in current_coverage["missing_increment_task_ids"]
        if identity in selected_increment_ids
    ]
    if mandate["mode"] == "PARTIAL":
        ordered_groups = [task_projection]
    elif mandate["increments"]:
        ordered_groups = (
            ([by_increment[None]] if by_increment.get(None) else [])
            + [by_increment.get(item["id"], []) for item in mandate["increments"]]
        )
    else:
        ordered_groups = [by_increment.get(None, [])]
    dependencies = {task["id"]: task["depends_on"] for task in scoped_tasks}
    next_task: str | None = None
    for group in ordered_groups:
        next_task = next((cast(str, item["id"]) for item in group if item["eligible"]), None)
        if next_task is None and mandate["mode"] == "ALL":
            # Earlier Increments have priority, but their prerequisites may be planned later.
            needed = set(continuity_task_prerequisites(
                dependencies, (cast(str, item["id"]) for item in group if item["status"] == "READY"),
            ))
            next_task = next((
                task["id"] for task in scoped_tasks
                if task["id"] in needed and task_eligibility[task["id"]]
            ), None)
        if next_task is not None:
            break

    unassigned_criteria = [
        identity for identity, linked in linked_tasks.items() if not linked
    ]
    passing_count = sum(item["status"] == "PASSING" for item in criteria)
    accepted_review_count = sum(item["status"] == "REVIEW_ACCEPTED" for item in criteria)
    failed_count = sum(item["status"] == "FAILING" for item in criteria)
    reported_count = sum(item["status"] == "REPORTED" for item in criteria)
    stale_count = sum(item["status"] == "STALE" for item in criteria)
    execution = state["execution"]
    execution_owner = (
        None if execution is None
        else _task_owner(state, execution["task_id"])
    )
    if execution is not None and execution_owner == mandate["feature_id"]:
        status = "UNKNOWN_EFFECT"
    elif mandate["feature_id"] in state["paused_features"]:
        status = "PAUSED"
    elif unassigned_criteria:
        status = "INELIGIBLE"
    elif any(item["status"] in ("BLOCKED", "CANCELED") for item in task_projection):
        status = "BLOCKED"
    elif any(item["status"] == "FAILING" for item in criteria):
        status = "BLOCKED"
    elif missing_increment_tasks:
        status = "PENDING"
    elif (
        all(item["status"] == "COMPLETED" for item in task_projection)
        and passing_count + accepted_review_count == len(mandate["criteria"])
        and all(item["status"] == "FINISHED" for item in increments)
    ):
        status = "FINISHED"
    elif any(item["status"] == "REPORTED" for item in task_projection):
        status = "REPORTED"
    elif next_task is None and any(
        item["status"] != "COMPLETED" for item in task_projection
    ):
        status = "INELIGIBLE"
    else:
        status = "PENDING"

    admitted_open = state["features"][mandate["feature_id"]]["status"] == "OPEN"
    if execution is not None or not admitted_open:
        next_task = None
    if status != "PAUSED" and execution is None and admitted_open:
        # A shared criterion may need a later Task's effects to be demonstrable.
        reviews = {item["id"] for item in feature["criteria"] if item["check_kind"] == "review"}
        # Partial coverage can include prerequisites outside the verification scope.
        reported_task_checks = current_coverage["reported_task_checks"] if task_views == all_task_views else {}
        candidates = (
            (task["id"], identity)
            for task in task_views if task_statuses[task["id"]] == "REPORTED"
            for identity in continuity_pending_verifications(
                current_state, current_feature, task_views, task,
                _current_checks=reported_task_checks.get(task["id"]),
            )
        )
        pending_review = None
        pending_shared: dict[str, list[str]] = {}
        for pending in candidates:
            task_id, identity = pending
            ready = all(other == task_id or task_implemented[other] for other in linked_tasks[identity])
            if identity in reviews:
                if next_task is None and ready and pending_review is None:
                    pending_review = pending
            elif ready:
                break
            elif next_task is None:
                # The executor can still check this Task's own behavior if already demonstrable.
                pending_shared.setdefault(task_id, []).append(identity)
        else:
            pending = pending_review
            if pending_shared:
                task_id, identities = next(iter(pending_shared.items()))
                pending = (task_id, identities[0])
                for item in task_projection:
                    if advisory := pending_shared.get(cast(str, item["id"])):
                        item["advisory_criterion_ids"] = advisory
        if pending is not None:
            view["next_verification"] = {"task_id": pending[0], "criterion_id": pending[1]}
    view.update({
        "status": status, "criteria": criteria, "increments": increments,
        "tasks": task_projection, "next_task": next_task,
        "missing_increment_task_ids": missing_increment_tasks,
        "unassigned_criterion_ids": unassigned_criteria,
        "coverage": {
            "criteria_total": len(mandate["criteria"]),
            "criteria_passing": passing_count,
            "criteria_review_accepted": accepted_review_count,
            "criteria_failed": failed_count,
            "criteria_reported": reported_count,
            "criteria_stale": stale_count,
            "tasks_total": len(task_projection),
            "tasks_completed": sum(
                item["status"] == "COMPLETED" for item in task_projection
            ),
            "increments_total": len(increments),
            "increments_finished": sum(item["status"] == "FINISHED" for item in increments),
        },
    })
    return view


def _constitution_history(
    store: ContinuityPersistence, state: ContinuityStateData,
) -> list[ConstitutionVersion]:
    return _constitution_snapshot(store, state)[0]


def _constitution_snapshot(
    store: ContinuityPersistence, state: ContinuityStateData,
) -> tuple[list[ConstitutionVersion], bytes | None]:
    publication = store.read_document_bytes(PROJECT_CONSTITUTION_PATH)
    if publication is None and PROJECT_CONSTITUTION_PATH not in state["documents"]:
        return [], None
    return admitted_constitutions(
        store.read_document_bytes(PROJECT_DECISIONS_PATH) if PROJECT_DECISIONS_PATH in state["documents"] else None,
        publication, state, preview=True,
    ), publication


def feature_directory_code(directory: str) -> str:
    return directory.partition("-")[0]


def feature_selection_summary(feature: dict[str, object]) -> dict[str, object]:
    return {key: feature[key] for key in ("id", "code", "title", "status", "paused")}


def _readiness(
    state: ContinuityStateData, feature: dict[str, object], coverage: ContinuityObjectiveCoverage,
    checks_by_task: dict[str, dict[str, dict[str, object]]], scope_current: bool,
) -> None:
    """Project whole-Feature progress without changing eligibility, verdicts or closure authority."""
    tasks = cast(list[dict[str, object]], feature["tasks"])
    criteria = {str(c["id"]): c for c in cast(list[dict[str, object]], feature["criteria"])}
    mandate = cast(dict[str, object] | None, feature.get("mandate"))
    acceptance = cast(dict[str, object] | None, feature["acceptance"])
    pending = cast(list[dict[str, object]], feature["pending_review_decisions"])
    rejected = {(row["task_id"], row["criterion_id"]) for row in pending if row.get("decision") == "REJECTED"}
    waiting = [row for row in pending if row.get("decision") != "REJECTED"]
    feature["human_readiness"] = {
        "acceptance": acceptance["status"] if acceptance else (
            "UNKNOWN" if feature["status"] == "CLOSED" else "PENDING"
        ),
        "pending_reviews": len(waiting), "rejected_reviews": len(rejected),
        **({"acceptance_source": "DELEGATED"} if acceptance
           and str(acceptance.get("observed_message_id")).startswith("delegated:") else {}),
        **({"next_review": {k: waiting[0][k] for k in ("task_id", "criterion_id")}} if waiting else {}),
    }
    if "discontinuation" in feature:
        feature["technical_readiness"] = {"status": "DISCONTINUED", "blockers": [], "next_action": "NONE"}
        feature["human_readiness"] = {"acceptance": "NOT_APPLICABLE", "pending_reviews": 0, "rejected_reviews": 0}
        feature["close_readiness"] = {"status": "DISCONTINUED", "blockers": ["Feature discontinued without delivery"]}
        return
    if feature["status"] == "CLOSED":
        feature["technical_readiness"] = {"status": "HISTORICAL", "blockers": [], "next_action": "NONE"}
        return

    blockers: list[dict[str, str]] = []

    def block(reason: str, action: str, **ids: str) -> None:
        blockers.append({"reason": reason, "action": action, **ids})

    if state["execution"] is not None:
        block("OUTCOME_UNKNOWN", "RECONCILE", task_id=state["execution"]["task_id"])
    if feature["paused"]:
        block("PAUSED", "RESUME")
    if feature.get("pending_evolution"):
        block("PENDING_EVOLUTION", "ADMIT_CHANGES")
    if not scope_current:
        block("STALE_MANDATE", "REVIEW_SCOPE")
    for increment in coverage["missing_increment_task_ids"]:
        block("MISSING_TASK", "PLAN", increment_id=increment)
    linked: set[str] = set()
    scoped = None if mandate is None else {
        str(t["id"]) for t in cast(list[dict[str, object]], mandate.get("tasks", []))
    }
    for task in tasks:
        tid = str(task["id"])
        status = str(task["status"])
        ids = cast(list[str], task["criteria_ids"])
        linked.update(ids)
        event = cast(dict[str, object], task.get("latest_event", {}))
        if status == "OUTCOME_UNKNOWN":
            if not state["execution"] or state["execution"]["task_id"] != tid:
                block(status, "RECONCILE", task_id=tid)
            continue
        if status not in ("COMPLETED", "REPORTED"):
            reason = status
            if status == "READY":
                reason = "REOPENED" if event.get("event") == "REOPENED" else "IMPLEMENTATION_REQUIRED"
            action = "IMPLEMENT" if task["eligible"] and mandate and scoped and tid in scoped else "REVIEW_SCOPE"
            if status == "READY" and not task["eligible"]:
                action = "RESOLVE_DEPENDENCY"
            block(reason, action, task_id=tid)
            continue
        checks = checks_by_task[tid]
        prior_count = len(blockers)
        history = cast(list[ContinuityAttempt], task["attempt_history"])
        start = history[-1].get("started_revision", 0) if history else 0
        if not history or not continuity_attempt_success_attributed(history[-1]):
            block("IMPLEMENTATION_UNCONFIRMED", "RECONCILE", task_id=tid)
        for cid in ids:
            check = checks.get(cid, {})
            method = criteria[cid]["check_kind"]
            scope = {"task_id": tid, "criterion_id": cid}
            if method == "review":
                if (tid, cid) in rejected:
                    block("REVIEW_REJECTED", "ADDRESS_REJECTION", **scope)
                elif check.get("status") != "REPORTED" or _review_report_superseded(
                    state, tid, check.get("recorded_revision"),
                ):
                    block("MISSING_REVIEW_REPORT", "REPORT_REVIEW", **scope)
                continue
            if method == "unbound":
                block("UNBOUND", "BIND_CHECK", **scope)
            elif check.get("status") == "FAILED":
                block("FAILED", "FIX_CHECK", **scope)
            elif check.get("status") == "STALE" or (
                check and cast(int, check["recorded_revision"]) <= start
            ) or (not check and criteria[cid].get("historical_evidence")):
                block("STALE", "VERIFY", **scope)
            elif not check.get("passed"):
                block("MISSING_CHECK", "VERIFY", **scope)
            elif check.get("source") not in ("CORE_OBSERVED", "OPENCODE_SHELL_OBSERVED", *PYTHON_OBSERVERS):
                block("UNATTESTED", "OBSERVE_CHECK", **scope)
        if not coverage["task_implemented"][tid] and len(blockers) == prior_count:
            block("IMPLEMENTATION_REJECTED", "ADDRESS_REJECTION", task_id=tid)
    for cid in criteria:
        if cid not in linked:
            block("UNASSIGNED_CRITERION", "PLAN", criterion_id=cid)
    if not tasks or not criteria:
        block("UNDEFINED_SCOPE", "PLAN")

    if blockers:
        first = blockers[0]
        if first["action"] == "RESOLVE_DEPENDENCY":
            first = next((b for b in blockers if b["action"] != "RESOLVE_DEPENDENCY"), first)
        if "task_id" in first and first["action"] != "RECONCILE" and mandate:
            target = mandate.get("next_task")
            verify = cast(dict[str, str], mandate.get("next_verification", {}))
            if first["action"] in ("IMPLEMENT", "REVIEW_SCOPE", "REPORT_REVIEW") or first["task_id"] not in (scoped or set()):
                first = next((b for b in blockers if target and b.get("task_id") == target), first)
            if verify and first["action"] in ("VERIFY", "REPORT_REVIEW", "IMPLEMENT", "REVIEW_SCOPE"):
                first = next((b for b in blockers if all(b.get(k) == v for k, v in verify.items())), first)
        action = first["action"]
        if scoped is not None and first.get("task_id") and first["task_id"] not in scoped and action != "RECONCILE":
            action = "REVIEW_SCOPE"
        target_ids = {key: value for key, value in first.items() if key.endswith("_id")}
    else:
        action = "REVIEW" if waiting else "CLOSE" if acceptance and acceptance["status"] == "CURRENT" else "ACCEPT"
        target_ids = {}
    feature["technical_readiness"] = {
        "status": "BLOCKED" if blockers else "COMPLETE", "blockers": blockers,
        "next_action": action, **target_ids,
    }


def delegation_summary(root: Path, state: ContinuityStateData, feature_id: object) -> dict[str, object]:
    from .delegation import grant_status

    summary = grant_status(root, state, feature_id)
    if "delegation_history" not in state and summary["state"] == "HUMAN_ONLY":
        return {}
    last = next((e for e in reversed(state.get("delegation_history", [])) if e["source"] == "DELEGATED"
                 and e["statement"]["feature_id"] == feature_id), None)
    if last:
        summary["last_decision"] = {
            "source": last["source"], "id": last["id"], "revision": last["revision"],
            **{k: last["statement"][k] for k in ("grant_id", "grant_version", "feature_id", "cycle", "action",
                                                 "actor", "reviewer", "reason")},
        }
    return {"delegation": summary}


def _project_status(
    root: Path, state: ContinuityStateData, session_id: str,
    *, decision_view: str | None = None, decision_offset: int = 0, receipt_feature: str | None = None,
) -> dict[str, object]:
    artifact_hash = cache(ContinuityPersistence(root).evidence_hash)
    document_changes = _document_diagnostics(root, state, artifact_hash)
    parsed_documents = cast(
        dict[str, dict[str, object]],
        document_changes.pop("_parsed_documents", {}),
    )
    selected = receipt_feature or _active_feature_id(state, session_id)
    admissions = state.get("decision_admissions", [])
    scoped_ids = {item["id"] for item in admissions}
    decision_history: list[dict[str, object]] = []
    constitution_id = None
    adopted = next((item for item in admissions if "adoption_digest" in item), None)
    if adopted is not None:
        try:
            archive = ContinuityPersistence(root).read_document_bytes(PROJECT_ADOPTION_PATH)
            if archive is None or sha256(archive).hexdigest() != adopted["adoption_digest"]:
                raise ContinuityError("DOCUMENT_DIVERGED", "restore the exact admitted adoption history")
        except ContinuityError as error:
            cast(list[dict[str, str]], document_changes["identity_ref_conflicts"]).append({
                "feature_id": "", "path": PROJECT_ADOPTION_PATH, "detail": str(error),
            })
    if admissions or PROJECT_CONSTITUTION_PATH in state["documents"] or (root / PROJECT_CONSTITUTION_PATH).exists():
        try:
            constitutions = _constitution_history(ContinuityPersistence(root), state)
            constitution_id = constitutions[-1]["id"] if constitutions else None
        except ContinuityError as error:
            cast(list[dict[str, str]], document_changes["identity_ref_conflicts"]).append({
                "feature_id": "", "detail": str(error),
                "path": PROJECT_DECISIONS_PATH if str(error).startswith(PROJECT_DECISIONS_PATH) else PROJECT_CONSTITUTION_PATH,
            })
    if admissions:
        try:
            decision_history = _decision_history(root, state, parsed_documents, selected)
        except ContinuityError as error:
            cast(list[dict[str, str]], document_changes["identity_ref_conflicts"]).append({
                "feature_id": selected or "", "path": (
                    PROJECT_DECISIONS_PATH if str(error).startswith(PROJECT_DECISIONS_PATH) else "specs"
                ), "detail": str(error),
            })
    mandate_history = list(state.get("mandate_history", []))
    conflicts = cast(list[dict[str, str]], document_changes["identity_ref_conflicts"])
    conflicted_features = {item["feature_id"] for item in conflicts}
    decision_page = _decision_page(
        decision_history, decision_view or "current", decision_offset,
        dedicated=decision_view is not None,
    )
    if any(
        conflict["path"] in (PROJECT_DECISIONS_PATH, PROJECT_CONSTITUTION_PATH, PROJECT_ADOPTION_PATH)
        or conflict["path"] == "specs" and conflict["feature_id"] == selected
        for conflict in conflicts
    ):
        decision_page = {}
    if decision_view is not None:
        return {
            "mode": "COMPOSED", "revision": state["revision"], "selected_feature_id": selected,
            "decision_view": decision_view, **(
                decision_page if decision_page else {"status": "DOCUMENT_CONFLICT", "document_changes": document_changes}
            ),
        }
    feature_views: list[dict[str, object]] = []
    result: dict[str, object] = {
        "mode": "COMPOSED", "revision": state["revision"],
        **({"approval_policy": state["approval_policies"][-1]} if "approval_policies" in state else {}),
        "default_feature_id": state["default_feature_id"],
        **delegation_summary(root, state, selected),
        "selected_feature_id": selected,
        "selection_scope": "session" if session_id in state["session_features"] else (
            "automatic" if selected is not None else "none"
        ),
        "features": feature_views,
        "execution": state["execution"],
        "execution_feature_id": (
            None if state["execution"] is None
            else _task_owner(state, state["execution"]["task_id"])
        ),
        "active_attempt": (
            None if state["execution"] is None
            else _active_attempt_projection(state)
        ),
        "document_changes": document_changes,
        "mandate_history": mandate_history,
        **decision_page,
    }
    if constitution_id is not None:
        result["constitution_id"] = constitution_id
    if adopted is not None:
        result["adoption"] = {"decision_id": adopted["id"], "archive_sha256": adopted["adoption_digest"]}
    if (selected or "") in conflicted_features or any(
        error["path"] in (PROJECT_ADOPTION_PATH, PROJECT_CONSTITUTION_PATH, PROJECT_DECISIONS_PATH)
        for error in conflicts
    ):
        result["status"] = "DOCUMENT_CONFLICT"
    code_counts = Counter(feature_directory_code(item["directory"]) for item in state["features"].values())
    note_counts = Counter(n["feature_id"] for n in state.get("working_notes", []))
    for feature_id, parsed in parsed_documents.items():
        if feature_id in conflicted_features:
            continue
        feature = cast(ContinuityFeatureDocument, parsed["spec"])
        tasks = cast(list[ContinuityTaskDocument], parsed["tasks"])
        feature_state = state["features"][feature_id]
        pending_evolution = feature_state["status"] == "CLOSED" and _completed_scope_changed(
            state, feature, tasks, document_digests=cast(dict[str, str | None], parsed["bytes_digests"]),
        )
        current_status = "OPEN" if pending_evolution else feature_state["status"]
        feature_mandate = _feature_mandate(state, feature_id)
        mandate_id = None if feature_mandate is None else feature_mandate["id"]
        continuity_state = _continuity_state_view(state)
        continuity_feature = _continuity_feature_view(feature, state, tasks)
        task_views = tuple(_continuity_task_view(item) for item in tasks)
        stale_artifacts = (
            continuity_stale_artifacts(continuity_state, continuity_feature, task_views, artifact_hash)
            if feature_state["status"] != "CLOSED" else {}
        )
        if stale_artifacts:
            continuity_state["stale_artifact_refs"] = frozenset(stale_artifacts)
        current_checks = continuity_current_checks(
            continuity_state, continuity_feature, tasks=task_views,
        )
        task_reports = continuity_task_reports(
            continuity_state, continuity_feature, task_views,
        )
        objective_coverage = continuity_objective_coverage(
            continuity_state, continuity_feature, task_views,
        )
        acceptance = _latest_acceptance(
            state, feature_id, feature_state["cycle"],
        )
        acceptance_current = bool(
            acceptance is not None
            and feature_state["status"] == "OPEN"
            and not stale_artifacts
            and _acceptance_matches_current(
                state, acceptance, feature_id, feature, tasks,
                mandate_id, objective_coverage,
            )
        )
        close_feature = continuity_feature.copy()
        if acceptance_current and acceptance is not None and _acceptance_definition_current(acceptance, feature, tasks):
            close_feature["mandate_scope_current"] = True
        close_blockers = list(continuity_close_blockers(
            continuity_state, feature_id,
            {"status": current_status},
            close_feature, task_views,
            objective_coverage,
            _current_checks=current_checks,
        ))
        close_blockers.extend(
            f"criterion {identity}: " + (
                "Python test inputs changed or are unavailable"
                if current_checks.get(identity, {}).get("source") in PYTHON_OBSERVERS
                else "verified artifact is missing or changed"
            ) for identity in sorted(set(stale_artifacts.values()))
        )
        closure_history = [item for item in state["closures"] if item["feature_id"] == feature_id]
        reopen_history = [item for item in state["reopens"] if item["feature_id"] == feature_id]
        acceptance_consumed = bool(
            acceptance is not None
            and any(item.get("acceptance_id") == acceptance["id"] for item in closure_history)
        )
        if pending_evolution:
            close_status = "BLOCKED"
            close_blockers.append("admit the changed Markdown with plan, change, or implement before completion")
        elif current_status == "CLOSED":
            close_status = "CLOSED"
        else:
            close_status = "BLOCKED" if close_blockers else "READY"
            if acceptance is None:
                close_blockers.append("an explicit current Feature acceptance is required")
                if close_status == "READY":
                    close_status = "ACCEPTANCE_REQUIRED"
            elif not acceptance_current:
                close_blockers.append("the latest Feature acceptance is stale")
                if close_status == "READY":
                    close_status = "ACCEPTANCE_STALE"
        task_projection: list[dict[str, object]] = []
        criteria_by_id = {item["id"]: item for item in feature["criteria"]}
        criterion_numbers = {identity: number for number, identity in enumerate(criteria_by_id, 1)}
        reviews_observed = True
        reconfirm: list[str] = []
        pending_review_decisions: list[dict[str, object]] = []
        markdown_checked = cast(set[str], parsed["markdown_progress"])
        checks_by_task: dict[str, dict[str, dict[str, object]]] = {}
        for task_number, task in enumerate(tasks, 1):
            status = objective_coverage["task_statuses"][task["id"]]
            latest_event = next((
                item for item in reversed(state.get("task_events", []))
                if item["task_id"] == task["id"]
            ), None)
            task_projection_item: dict[str, object] = {
                **task, "status": status,
                "attempts": state["task_states"].get(task["id"], {"attempts": 0})["attempts"],
                "markdown_checked": task["id"] in markdown_checked,
                "attempt_history": [
                    item for item in state["attempts"]
                    if item["task_id"] == task["id"]
                ],
                "eligible": "discontinuation" not in feature_state and objective_coverage["task_eligibility"][task["id"]],
                **({"latest_event": latest_event} if latest_event is not None else {}),
            }
            review_ids = [identity for identity in task["criteria_ids"] if criteria_by_id[identity]["check_kind"] == "review"]
            task_checks = objective_coverage["reported_task_checks"].get(task["id"])
            if task_checks is None:
                task_checks = continuity_current_checks(
                    continuity_state, continuity_feature, tasks=task_views, task_id=task["id"],
                ) if status == "COMPLETED" or review_ids else {}
            checks_by_task[task["id"]] = task_checks
            missing_reviews: list[str] = []
            for identity in review_ids:
                criterion = criteria_by_id[identity]
                check = task_checks.get(identity)
                decision = None if check is None else _current_review_decision(
                    state, feature_id, feature_state["cycle"], criterion, check, mandate_id,
                )
                if not _review_is_observed(decision):
                    reviews_observed = False
                    if current_status != "OPEN":
                        continue
                    if (
                        check is None or check.get("status") != "REPORTED"
                        or _review_report_superseded(state, task["id"], check.get("recorded_revision"))
                    ):
                        if status == "REPORTED":
                            missing_reviews.append(identity)
                    else:
                        if decision is not None and decision["decision"] == "ACCEPTED":
                            reconfirm.append(f"T{task_number:03d}/AC{criterion_numbers[identity]:02d}")
                        pending_review_decisions.append({
                            "item_number": len(pending_review_decisions) + 1,
                            "criterion_number": criterion_numbers[identity], "task_number": task_number,
                            "task_title": task["title"],
                            "criterion_id": identity, "task_id": task["id"], "evidence_ref": check.get("evidence_ref"),
                            "description": criterion["description"], "report": check.get("report"),
                            "reported_by_session_id": check.get("reported_by_session_id"), "decision_required": True,
                            **({"decision": decision["decision"], "review_decision_id": decision["id"]}
                               if decision is not None else {}),
                        })
            if status == "COMPLETED":
                attempt = next(
                    item for item in reversed(state["attempts"])
                    if item["task_id"] == task["id"]
                )
                task_projection_item["completion_evidence"] = {
                    "implementation_attempt": {
                        "attempt": attempt["attempt"],
                        "status": attempt["status"],
                        "evidence_ref": attempt["evidence_ref"],
                        "mandate_id": attempt.get("mandate_id"),
                        "reported_revision": attempt.get("reported_revision"),
                        "reported_by_session_id": attempt.get("reported_by_session_id"),
                        "reused_from_prior_mandate": (
                            attempt.get("mandate_id") != mandate_id
                        ),
                    },
                    "check_refs": [
                        cast(str, task_checks[criterion_id]["evidence_ref"])
                        for criterion_id in task["criteria_ids"]
                    ],
                }
            if missing_reviews:
                task_projection_item["missing_review_criterion_ids"] = missing_reviews
            task_projection.append(task_projection_item)
        criterion_projection: list[dict[str, object]] = []
        for criterion in feature["criteria"]:
            check = current_checks.get(criterion["id"])
            review_decision = (
                None if check is None else _current_review_decision(
                    state, feature_id, feature_state["cycle"], criterion,
                    check,
                    mandate_id,
                )
            )
            if criterion["check_kind"] == "review":
                reviews_observed = reviews_observed and _review_is_observed(review_decision)
            historical_check = None
            if check is None:
                historical_check = _continuity_historical_check(
                    state, feature, criterion, task_views, feature_id,
                )
            task_report = task_reports.get(criterion["id"])
            evidence_status = (
                check.get("status", (
                    "VERIFIED" if check.get("passed")
                    else "STALE" if not check.get("fresh")
                    else "FAILED"
                )) if check is not None
                else "REPORTED" if task_report is not None
                else "STALE" if historical_check is not None
                else "PENDING"
            )
            criterion_projection.append({
                **criterion,
                "digest": _digest(criterion),
                "check": check or historical_check,
                "evidence_status": evidence_status,
                "evidence": check or task_report or historical_check,
                **(
                    {"reported_evidence": task_report}
                    if task_report is not None else {}
                ),
                **(
                    {"historical_evidence": historical_check}
                    if historical_check is not None and task_report is not None else {}
                ),
                **(
                    {"review_decision": review_decision}
                    if review_decision is not None else {}
                ),
                "purpose": criterion["description"],
                "method": criterion["check_kind"],
                "descriptor": criterion["check_target"],
            })
        if reconfirm:
            if close_status != "BLOCKED":
                close_blockers = []
            close_status = "BLOCKED"
            close_blockers.append("Review the earlier approvals without a linked human reply in /evospec.review.")
        code = feature_directory_code(feature_state["directory"])
        feature_view: dict[str, object] = {
            "id": feature_id, "directory": feature_state["directory"],
            "code": code if code_counts[code] == 1 else None,
            "kind": feature["kind"], "title": feature["title"],
            "outcome": feature["outcome"], "status": current_status,
            "cycle": feature_state["cycle"], "criteria": criterion_projection,
            "increments": feature["increments"], "tasks": task_projection,
            "plan": cast(dict[str, object], parsed["plan"])["plan"],
            "notes": parsed["notes"],
            **({"working_note_count": note_counts[feature_id]} if note_counts[feature_id] else {}),
            "next_question_id": _next_question_id(parsed, scoped_ids),
            "decisions": [
                item for item in cast(list[ContinuityDecisionDocument], parsed["decisions"])
                if item["id"] not in scoped_ids
            ],
            "paused": feature_id in state["paused_features"],
            "pause_reason": state["pause_reasons"].get(feature_id),
            "detours": [
                item for item in state["detours"] if item["feature_id"] == feature_id
            ],
            "task_events": [
                item for item in state.get("task_events", [])
                if any(task["id"] == item["task_id"] for task in tasks)
            ],
            "closure_history": closure_history,
            "reopen_history": reopen_history,
            "acceptance": (
                None if acceptance is None or (feature_state["status"] == "CLOSED" and not acceptance_consumed) else {
                    **acceptance,
                    "status": (
                        "CONSUMED" if acceptance_consumed
                        else "CURRENT" if acceptance_current else "STALE"
                    ),
                }
            ),
            "acceptance_history": [
                item for item in state.get("acceptances", [])
                if item["feature_id"] == feature_id
            ],
            "pending_review_decisions": [] if "discontinuation" in feature_state else pending_review_decisions,
            "reviews_observed": reviews_observed,
            "completion_basis": _completion_basis_digest(
                feature_id, feature_state["cycle"],
                cast(dict[str, str | None], parsed["bytes_digests"]),
            ),
            "close_readiness": {
                "status": close_status,
                "blockers": close_blockers,
                **({"reconfirm": {"count": len(reconfirm), "items": reconfirm[:10]}} if reconfirm else {}),
            },
        }
        if (feature["kind"] == "CORRECTION" and current_status == "OPEN" and feature_id == selected
                and feature_state["cycle"] == 1 and not pending_evolution and not feature_view["paused"]
                and state["execution"] is None and feature_mandate is None and not feature_view["acceptance_history"]
                and not feature_view["task_events"] and not pending_review_decisions
                and all(task["attempts"] == 0 for task in task_projection)
                and all(row["evidence_status"] == "PENDING" for row in criterion_projection)
                and not any(item.get("feature_id") == feature_id for item in state["checks"])
                and not any(item["feature_id"] == feature_id for item in state.get("review_decisions", []))):
            feature_view["can_cancel"] = True
        if feature_mandate is not None:
            feature_view["mandate"] = _implementation_projection(
                state, feature_mandate, feature, tasks,
                objective_coverage, state_view=continuity_state,
            )
        if "discontinuation" in feature_state:
            feature_view["discontinuation"] = feature_state["discontinuation"]
            feature_view["acceptance"] = None
            if "mandate" in feature_view:
                stopped = cast(dict[str, object], feature_view["mandate"])
                stopped.update(status="DISCONTINUED", next_task=None, close_feature=False)
                stopped.pop("next_verification", None)
                for row in cast(list[dict[str, object]], stopped["tasks"]):
                    row["eligible"] = False
        if pending_evolution:
            feature_view["pending_evolution"] = True
        evolved = any(item["cycle"] == feature_state["cycle"] and item.get("evolution") for item in reopen_history)
        if pending_evolution or (evolved and current_status == "OPEN" and not acceptance_current):
            feature_view["unaccepted_scope"] = True
        if closure_history:
            latest_closure = max(closure_history, key=lambda item: item["cycle"])
            closed_acceptance = next((item for item in state.get("acceptances", [])
                                      if item["id"] == latest_closure.get("acceptance_id")), None)
            if closed_acceptance is None or _accepted_outcome_digest(state, closed_acceptance) is None:
                feature_view["historical_outcome_unknown"] = True
            elif current_status == "CLOSED":
                feature_view["unaccepted_scope"] = False
        _readiness(state, feature_view, objective_coverage, checks_by_task,
                   continuity_feature.get("mandate_scope_current", True))
        feature_views.append(feature_view)
    selected_feature = next(
        (feature for feature in feature_views if feature["id"] == selected), None
    )
    result["selected_feature"] = selected_feature
    implementation = None if selected_feature is None else cast(dict[str, object] | None, selected_feature.get("mandate"))
    if selected_feature is None and selected is not None and (mandate := _feature_mandate(state, selected)) is not None:
        implementation = _implementation_projection(state, mandate, None, None)
    if implementation is None:
        result["next_task"] = _next_task(selected_feature) if state["execution"] is None else None
    else:
        result["mandate"] = implementation
        result["next_task"] = (
            implementation["next_task"] if state["execution"] is None and selected_feature is not None
            and not selected_feature["paused"] and not selected_feature.get("pending_evolution") else None
        )
    return result


def _compact_mandate(mandate: dict[str, object]) -> dict[str, object]:
    return {
        key: mandate[key] for key in (
            "id", "mode", "status", "close_feature", "stale_reason",
            "task_ids", "increment_ids", "unassigned_criterion_ids",
            "missing_increment_task_ids",
        )
        if key in mandate and (key != "increment_ids" or mandate["mode"] == "PARTIAL")
        and (mandate[key] or key == "close_feature")
    }


WORK_DETAIL_VIEWS = ("tasks", "criteria", "increments")
_INLINE_WORK_BYTES = 48 * 1024
_DETAIL_PAGE_BYTES = 28 * 1024


def _compact_criterion(criterion: dict[str, object]) -> dict[str, object]:
    item = {key: criterion[key] for key in ("id", "description", "digest", "check_kind")}
    if criterion["check_kind"] != "unbound":
        item["check_target"] = criterion["check_target"]
    check = cast(dict[str, object] | None, criterion["evidence"])
    item["evidence_status"] = criterion["evidence_status"]
    if check is not None:
        evidence = {
            key: check[key]
            for key in ("evidence_ref", "task_id", "source", "stale_reason", "exit_code",
                        "direct_attempt", "python_inputs_sha256")
            if key in check
        }
        if item["evidence_status"] == "REPORTED" and "report" in check:
            evidence["report"] = check["report"]
        item["evidence"] = evidence
    historical = cast(dict[str, object] | None, criterion.get("historical_evidence", criterion["check"]))
    if historical is not None and "stale_reason" in historical:
        item["historical_evidence"] = {
            key: historical[key] for key in ("stale_reason", "historical_passed")
            if key in historical
        }
    decision = cast(dict[str, object] | None, criterion.get("review_decision"))
    if decision is not None:
        item["review_decision"] = {
            key: decision[key] for key in ("id", "decision", "reason", "observed_message_id", "tool_message_id", "verdict_message_id")
            if key in decision
        }
    return item


def _compact_task(task: dict[str, object], repeated_description: object) -> dict[str, object]:
    item = {key: task[key] for key in ("id", "title", "status", "criteria_ids")}
    if "missing_review_criterion_ids" in task:
        item["missing_review_criterion_ids"] = task["missing_review_criterion_ids"]
    if task.get("markdown_checked"):
        item["markdown_checked"] = True
    item.update({key: task[key] for key in ("increment_id", "depends_on") if task[key]})
    if task["description"] and task["description"] != repeated_description:
        item["description"] = task["description"]
    event = cast(dict[str, object] | None, task.get("latest_event"))
    if event is not None and task["status"] in ("BLOCKED", "CANCELED") and event["event"] == task["status"]:
        item["reason"] = event["reason"]
    elif task["status"] in ("REPORTED", "BLOCKED"):
        attempt = cast(list[ContinuityAttempt], task["attempt_history"])[-1]
        item["report"] = attempt["result"]
    return item


def _closed_receipt(feature: dict[str, object]) -> ContinuityClosure | None:
    if feature["status"] != "CLOSED":
        return None
    identity = (feature["id"], feature["cycle"])
    return next(
        (closure for closure in cast(list[ContinuityClosure], feature["closure_history"])
         if (closure["feature_id"], closure["cycle"]) == identity),
        None,
    )


def _closed_criteria(closure: ContinuityClosure) -> dict[str, str]:
    return {row["id"]: row["digest"] for row in closure["criteria"]}


def _closed_acceptance(feature: dict[str, object], closure: ContinuityClosure | None) -> ContinuityAcceptance | None:
    record = cast(dict[str, object] | None, feature["acceptance"])
    if (
        closure is None or record is None or record["status"] != "CONSUMED"
        or (record["feature_id"], record["cycle"], record["id"])
        != (closure["feature_id"], closure["cycle"], closure.get("acceptance_id"))
    ):
        return None
    # State validation binds this acceptance to the exact attempts and checks.
    return cast(ContinuityAcceptance, cast(object, record))


def _compact_work_rows(
    feature: dict[str, object], view: str, closure: ContinuityClosure | None,
    acceptance: ContinuityAcceptance | None,
    *, repeated_description: object = None,
) -> list[dict[str, object]]:
    rows = cast(list[dict[str, object]], feature[view])
    if view == "tasks":
        accepted_tasks = {} if acceptance is None else {
            task["task_id"]: task["task_digest"] for task in acceptance["tasks"]
        }
        items = [_compact_task(row, repeated_description) for row in rows]
        mandate = cast(dict[str, object] | None, feature.get("mandate"))
        advisories = {} if mandate is None else {
            task["id"]: task["advisory_criterion_ids"]
            for task in cast(list[dict[str, object]], mandate.get("tasks", []))
            if "advisory_criterion_ids" in task
        }
        for row, item in zip(rows, items, strict=True):
            if row["id"] in advisories:
                item["advisory_criterion_ids"] = advisories[row["id"]]
            digest = accepted_tasks.get(cast(str, row["id"]))
            if digest is not None and digest == _digest(
                _continuity_task_view(cast(ContinuityTaskDocument, cast(object, row)))
            ):
                item["accepted_at_close"] = True
        return items
    if view == "criteria":
        accepted_criteria = {} if acceptance is None else {
            criterion["criterion_id"]: criterion for criterion in acceptance["criteria"]
        }
        items = [_compact_criterion(row) for row in rows]
        legacy_scope = _closed_criteria(closure) if closure is not None and acceptance is None else None
        for item in items:
            identity = cast(str, item["id"])
            if legacy_scope is not None:
                item["in_scope_at_close"] = legacy_scope.get(identity) == item["digest"]
            accepted = accepted_criteria.get(identity)
            if accepted is not None and accepted["criterion_digest"] == item["digest"]:
                item["accepted_at_close"] = (
                    "CHECK_PASSED" if accepted["evidence_status"] == "VERIFIED" else "REVIEW_ACCEPTED"
                )
        return items
    return rows


def _json_size(value: object) -> int:
    # The wire encoder escapes non-ASCII; measure escaped JSON, not source text.
    return len(json.dumps(value, ensure_ascii=True, separators=(",", ":")))


def _work_page(rows: list[dict[str, object]], offset: int, budget: int) -> list[dict[str, object]]:
    page: list[dict[str, object]] = []
    for row in rows[offset:]:
        budget -= _json_size(row) + 1
        if budget < 0:
            break
        page.append(row)
    return page


def review_reconciliation(feature: dict[str, object], state: ContinuityStateData) -> dict[str, object]:
    """Index sources for inspection. A matching criterion never transfers a verdict."""
    tasks = cast(list[dict[str, object]], feature["tasks"])
    criteria = cast(list[dict[str, object]], feature["criteria"])
    labels = {row["id"]: f"AC{i:02}" for i, row in enumerate(criteria, 1) if row["check_kind"] == "review"}
    prior = {(check.get("task_id"), check["criterion_id"]) for check in state["checks"]
             if check.get("check_kind") == "review" and check.get("feature_id") == feature["id"]}
    missing: list[str] = []
    stale: list[str] = []
    sources: dict[str, list[str]] = {}
    for index, task in enumerate(tasks, 1):
        name = f"T{index:03}"
        if task["status"] in ("REPORTED", "COMPLETED") and task["attempt_history"]:
            for key in cast(list[str], task["criteria_ids"]):
                if key in labels:
                    sources.setdefault(labels[key], []).append(name)
        for key in cast(list[str], task.get("missing_review_criterion_ids", [])):
            target = stale if (task["id"], key) in prior else missing
            target.append(f"{name}/{labels[key]}")
    reports = cast(list[dict[str, object]], feature["pending_review_decisions"])
    return {
        "missing_reports": missing, "stale_reports": stale,
        "shared_attempts": {key: names for key, names in sources.items() if len(names) > 1},
        "undecided_items": [row["item_number"] for row in reports if "decision" not in row],
        "prior_verdict_items": [row["item_number"] for row in reports if "decision" in row],
        "confirmation_items": [row["item_number"] for row in reports if row.get("decision") == "ACCEPTED"],
    }


def review_work_page(
    feature: dict[str, object], view: str, offset: int,
) -> dict[str, object]:
    if view == "reviews":
        rows = cast(list[dict[str, object]], feature["pending_review_decisions"])
        if offset > len(rows):
            raise ContinuityError("INVALID_REQUEST", "work_offset is past the end of the selected review view")
        page = _work_page(rows, offset, _DETAIL_PAGE_BYTES)
        if not page and offset < len(rows):
            page = [{"item_number": rows[offset]["item_number"], "detail_omitted": True}]
        end = offset + len(page)
        mandate = cast(dict[str, object] | None, feature.get("mandate"))
        return {
            "feature_id": feature["id"], "work_view": view, "work_total": len(rows),
            "work_items": page, "work_next_offset": end if end < len(rows) else None,
            "review_feature": {
                **{key: feature[key] for key in ("id", "title", "cycle", "status", "completion_basis")},
                **({"mandate": {"id": mandate["id"]}} if mandate is not None else {}),
            },
        }
    source = f"specs/{feature['directory']}/{'tasks' if view == 'tasks' else 'spec'}.md"
    closure = _closed_receipt(feature)
    rows = _compact_work_rows(feature, view, closure, _closed_acceptance(feature, closure))
    if offset > len(rows):
        raise ContinuityError("INVALID_REQUEST", "work_offset is past the end of the selected review view")
    page = _work_page(rows, offset, _DETAIL_PAGE_BYTES)
    if not page and offset < len(rows):
        # Never trap pagination on a single oversized record, including reconciled Markdown.
        row = rows[offset]
        page = [{"id": row["id"], "detail_omitted": True}]
    end = offset + len(page)
    return {
        "feature_id": feature["id"], "work_view": view, "work_total": len(rows),
        "work_items": page, "work_next_offset": end if end < len(rows) else None, "work_source": source,
    }


def _bound_compact_work(compact: dict[str, object], feature: dict[str, object]) -> None:
    if _json_size(compact) <= _INLINE_WORK_BYTES - 4096:
        return
    work = {key: cast(list[dict[str, object]], feature.pop(key)) for key in WORK_DETAIL_VIEWS}
    # Reserve room for the reply envelope, omission metadata and adapter context.
    available = max(0, _INLINE_WORK_BYTES - _json_size(compact) - 4096)
    omitted: dict[str, dict[str, int]] = {}
    for index, key in enumerate(sorted(work, key=lambda key: _json_size(work[key]))):
        rows = work[key]
        page = _work_page(rows, 0, available // (len(work) - index))
        feature[key] = page
        available = max(0, available - _json_size(page))
        if len(page) < len(rows):
            omitted[key] = {"total": len(rows), "next_offset": len(page)}
    if omitted:
        feature["work_omitted"] = omitted


def _focus_write_receipt(
    compact: dict[str, object], current: dict[str, object], receipt: str,
    task_id: object, criterion_id: object,
) -> bool:
    """Narrow successful writes only after computing whole-Feature progress and next actions."""
    tasks = cast(list[dict[str, object]], current["tasks"])
    criteria = cast(list[dict[str, object]], current["criteria"])
    task = next((row for row in tasks if row["id"] == task_id), None)
    if task is None:
        return False
    scope: dict[str, object] = {"phase": receipt, "task_id": task_id, "task_status": task["status"]}
    if receipt == "verify":
        check = next((row for row in criteria if row["id"] == criterion_id), None)
        if check is None or check["evidence_status"] not in ("VERIFIED", "REPORTED"):
            return False
        evidence = cast(dict[str, object], check.get("evidence", {}))
        if evidence.get("task_id") != task_id or "evidence_ref" not in evidence:
            return False
        scope["criterion_id"] = criterion_id
        scope["evidence_ref"] = evidence["evidence_ref"]
        scope["evidence_status"] = check["evidence_status"]
        linked = {cast(str, criterion_id)}
    else:
        linked = set(cast(list[str], task["criteria_ids"]))
    hint = cast(dict[str, str], compact.get("next_verification", {}))
    if hint:
        linked.add(hint["criterion_id"])
    compact["receipt"] = scope
    focused = dict(current)
    focused["tasks"] = [task]
    focused["criteria"] = [row for row in criteria if row["id"] in linked]
    focused["increments"] = []
    focused.pop("outcome")
    # A filtered list is not a page. Keep the original offsets if detail must be paged.
    if _json_size({**compact, "feature": focused}) <= _INLINE_WORK_BYTES - 4096:
        compact["feature"] = focused
        return True
    return False


def _status_summary(current: dict[str, object], feature: dict[str, object]) -> None:
    """Reduce only the outgoing status copy, after computing progress and the next action."""
    counts = {view: len(cast(list[object], current.pop(view))) for view in WORK_DETAIL_VIEWS}
    counts["reviews"] = len(cast(list[object], feature["pending_review_decisions"]))
    counts["working_notes"] = cast(int, feature.get("working_note_count", 0))
    current["work_omitted"] = {
        view: {"total": count, "next_offset": 0 if count else None} for view, count in counts.items()
    }
    current.pop("outcome")
    current["paused"] = feature["paused"]
    mandate = cast(dict[str, object] | None, current.get("mandate"))
    if mandate is not None:
        for field in ("task_ids", "increment_ids", "unassigned_criterion_ids", "missing_increment_task_ids"):
            if field in mandate:
                mandate[field + "_count"] = len(cast(list[object], mandate.pop(field)))
    for key in ("technical_readiness", "close_readiness"):
        state = cast(dict[str, object], feature[key])
        blockers = cast(list[object], state["blockers"])
        first = blockers[:1]
        # A closure blocker can enumerate every unresolved ID in one string.
        if first and isinstance(first[0], str) and len(first[0]) > 512:
            first = [first[0][:512] + "…"]
        current[key] = {**state, "blockers": first, "blocker_count": len(blockers),
                        "blockers_omitted": len(blockers) > 1 or first != blockers[:1]}


def detail_page(feature: dict[str, object], view: str, offset: int) -> dict[str, object]:
    """Return complete review rows. A single large row travels alone, never as a placeholder."""
    key = "pending_review_decisions" if view == "reviews" else view
    rows = cast(list[dict[str, object]], feature[key])
    if offset > len(rows):
        raise ContinuityError("INVALID_REQUEST", "work_offset is past the end of the selected review view")
    page = _work_page(rows, offset, _DETAIL_PAGE_BYTES) or rows[offset:offset + 1]
    end = offset + len(page)
    return {
        "feature_id": feature["id"], "work_view": view, "work_total": len(rows),
        "work_items": page, "work_next_offset": end if end < len(rows) else None,
    }


def compact_continuity_result(
    result: dict[str, object], feature_id: object = None, *, status_only: bool = False,
    receipt: str | None = None, task_id: object = None, criterion_id: object = None,
) -> dict[str, object]:
    """Shape a model reply only; full projections remain available to callers."""
    if "review_feature" in result and "work_view" not in result:
        review = cast(dict[str, object], result["review_feature"])
        criteria = cast(list[dict[str, object]], review["criteria"])
        tasks = cast(list[dict[str, object]], review["tasks"])
        rows = [_compact_criterion(item) for item in criteria]
        # Keep each pending report once, keyed by Task as well as criterion.
        pending = cast(list[dict[str, object]], review["pending_review_decisions"])
        refs = {row["evidence_ref"] for row in pending}
        for row in rows:
            evidence = cast(dict[str, object] | None, row.get("evidence"))
            if evidence and evidence.get("evidence_ref") in refs:
                evidence.pop("report", None)
        task_rows: list[dict[str, object]] = []
        for task in tasks:
            item = _compact_task(task, None)
            item["attempts"] = task["attempts"]
            history = cast(list[ContinuityAttempt], task["attempt_history"])
            if history and task["status"] == "COMPLETED":
                item["report"] = history[-1]["result"]
            task_rows.append(item)
        summary = {**review, "criteria": rows, "tasks": task_rows}
        if review.get("mandate"):
            summary["mandate"] = _compact_mandate(cast(dict[str, object], review["mandate"]))
        return {**result, "review_feature": summary}
    if "status" in result and not (
        result["status"] == "DOCUMENT_CONFLICT" and isinstance(feature_id, str)
        and any(item["id"] == feature_id for item in cast(list[dict[str, object]], result.get("features", [])))
        and not any(
            item["path"] in (PROJECT_ADOPTION_PATH, PROJECT_CONSTITUTION_PATH, PROJECT_DECISIONS_PATH)
            for item in cast(dict[str, list[dict[str, str]]], result["document_changes"])["identity_ref_conflicts"]
        )
    ):
        # Keep stop diagnostics, not historical records or actionable hints.
        if "selected_feature" not in result:
            return result
        stopped = {
            key: value for key, value in result.items()
            if key not in ("features", "selected_feature", "mandate", "mandate_history", "next_task")
        }
        if "mandate" in result:
            stopped["mandate"] = _compact_mandate(cast(dict[str, object], result["mandate"]))
        return stopped
    if "selected_feature" not in result:
        # List, explicit review/decision details, and specialized receipts own their shapes.
        return result
    features = cast(list[dict[str, object]], result["features"])
    selected = result.get("selected_feature")
    feature = cast(dict[str, object] | None, selected)
    if isinstance(feature_id, str):
        feature = next((item for item in features if item["id"] == feature_id), feature)
    compact = {key: result[key] for key in ("mode", "revision", "constitution_id") if key in result}
    if feature is None:
        if (features or status_only) and result.get("selection_scope") == "none":
            compact["selection_scope"] = "none"
            compact["next_action"] = "specify"
        return compact

    current: dict[str, object] = {
        key: feature[key] for key in (
            "id", "code", "title", "kind", "outcome", "status", "cycle", "directory",
            "increments", "close_readiness", "technical_readiness", "human_readiness",
        )
    }
    compact["feature"] = current
    readiness = cast(dict[str, object], current["technical_readiness"])
    blockers = cast(list[dict[str, str]], readiness["blockers"])
    if len(blockers) > 5:
        current["technical_readiness"] = {**readiness, "blockers": blockers[:5], "blocker_count": len(blockers)}
    current["next_question_id"] = feature["next_question_id"]
    if feature.get("working_note_count"):
        current["working_note_count"] = feature["working_note_count"]
    # Summarize advisory questions without copying private author notes into compact status.
    spec_notes = cast(dict[str, str], feature.get("notes", {})).get("spec", "")
    open_questions = sum(
        bool(re.match(r"^- \[ \] Q[0-9]+\s+\S", line)) for line in spec_notes.splitlines()
    )
    if open_questions:
        current["open_question_count"] = open_questions
    current["unique_title"] = sum(
        item["id"] == feature["title"] or item["title"] == feature["title"]
        for item in features
    ) == 1
    compact["selection_scope"] = result["selection_scope"]
    if result["selected_feature_id"] != feature["id"]:
        compact["selected_feature_id"] = result["selected_feature_id"]
    if feature["paused"]:
        current["pause_reason"] = feature["pause_reason"]
    detours = cast(list[dict[str, object]], feature["detours"])
    pending_detour = next((item for item in detours if item["result"] is None), None)
    if pending_detour is not None:
        current["pending_detour"] = {
            key: pending_detour[key] for key in ("id", "kind", "title", "return_task_id")
        }
    acceptance = cast(dict[str, object] | None, feature["acceptance"])
    if acceptance is not None:
        current["acceptance"] = {key: acceptance[key] for key in ("id", "status")}

    closure = _closed_receipt(feature)
    closed_acceptance = _closed_acceptance(feature, closure)
    criteria = _compact_work_rows(feature, "criteria", closure, closed_acceptance)
    current["criteria"] = criteria

    tasks = _compact_work_rows(feature, "tasks", closure, closed_acceptance, repeated_description=feature["outcome"])
    current["tasks"] = tasks
    progress = {
        "tasks_completed": sum(item["status"] == "COMPLETED" for item in tasks),
        "tasks_total": len(tasks),
        "criteria_verified": sum(item["evidence_status"] == "VERIFIED" for item in criteria),
        "criteria_total": len(criteria),
    }
    if checked := sum(bool(item.get("markdown_checked")) for item in tasks):
        progress["tasks_marked_in_markdown"] = checked
    if closed_acceptance is not None:
        if len(closed_acceptance["tasks"]) == len(tasks) and all("accepted_at_close" in item for item in tasks):
            progress["tasks_accepted_at_close"] = len(tasks)
        if len(closed_acceptance["criteria"]) == len(criteria) and all("accepted_at_close" in item for item in criteria):
            progress["criteria_accepted_at_close"] = len(criteria)
            progress["criteria_checks_passed_at_close"] = sum(
                item["accepted_at_close"] == "CHECK_PASSED" for item in criteria
            )
    elif closure is not None:
        current["historical_closure"] = {"criterion_count": len(closure["criteria"]), "task_count": None}
    current["progress"] = progress

    mandate = cast(dict[str, object] | None, feature.get("mandate"))
    if mandate is not None:
        current["mandate"] = _compact_mandate(mandate)
    active = cast(dict[str, object] | None, result.get("execution"))
    if active is not None:
        attempt = cast(dict[str, object], result["active_attempt"])
        compact["execution"] = {
            **active, "feature_id": result["execution_feature_id"],
            "checkpoint": attempt["checkpoint"],
            **({"result": attempt["result"]} if attempt["result"] else {}),
            **(
                {"mandate_id": attempt["mandate_id"]}
                if "mandate_id" in attempt and (
                    mandate is None or attempt["mandate_id"] != mandate["id"]
                ) else {}
            ),
        }
    if active is None and not feature["paused"] and feature["status"] == "OPEN" and not feature.get("pending_evolution"):
        if mandate is not None:
            if "next_verification" in mandate:
                compact["next_verification"] = mandate["next_verification"]
            if mandate["next_task"] is not None:
                compact["next_task"] = mandate["next_task"]
        else:
            if (next_id := _next_task(feature)) is not None:
                compact["next_task"] = next_id
            reported_tasks = {item["id"] for item in tasks if item["status"] == "REPORTED"}
            for row in criteria:
                evidence = cast(dict[str, object] | None, row.get("evidence"))
                if evidence and evidence.get("stale_reason") == "artifact_missing_or_changed" and evidence["task_id"] in reported_tasks:
                    compact["next_verification"] = {"task_id": evidence["task_id"], "criterion_id": row["id"]}
                    break
    historical_outcome_unknown = feature.get("historical_outcome_unknown")
    if "discontinuation" in feature:
        current["discontinuation"] = feature["discontinuation"]
        next_action = "Discontinued without delivery. Start a new Feature to revisit this work."
    elif feature.get("pending_evolution"):
        current["pending_evolution"] = True
        next_action = "The prior completion is retained. Admit the changed work before continuing."
    elif feature["status"] == "CLOSED":
        if closed_acceptance is None:
            next_action = "Prior closure is retained. Historical Task scope is unknown."
        elif historical_outcome_unknown:
            next_action = "Prior closure is retained."
        else:
            next_action = "No remaining work."
    elif active is not None:
        if receipt == "begin" and active["task_id"] == task_id:
            next_action = "Checkpoint recorded. Perform the authorized Task once, then report its outcome."
        else:
            next_action = "Reconcile the interrupted Task before continuing."
    elif feature["paused"]:
        next_action = "Resume the paused work when authorized."
    elif pending_detour is not None:
        next_action = "Record the detour outcome before continuing."
    elif readiness["next_action"] == "ADDRESS_REJECTION":
        next_action = "Address the rejected work before requesting another review. Preserve unrelated evidence."
    elif readiness["next_action"] == "FIX_CHECK":
        next_action = "Correct the failing behavior and verify the affected criterion again."
    elif readiness["next_action"] == "OBSERVE_CHECK":
        next_action = "Obtain a current observed result for the unattested check."
    elif readiness["next_action"] == "REPORT_REVIEW":
        next_action = "Record the missing review report without repeating implementation."
    elif cast(dict[str, object], feature["close_readiness"]).get("reconfirm"):
        next_action = "Use /evospec.review to confirm earlier approvals without a linked human reply."
    elif readiness["next_action"] == "REVIEW":
        next_action = "Use /evospec.review for the pending human decision. Technical work is complete."
    elif "next_verification" in compact:
        target = cast(dict[str, str], compact["next_verification"])
        criterion = next(item for item in criteria if item["id"] == target["criterion_id"])
        evidence = cast(dict[str, object] | None, criterion.get("evidence"))
        if criterion["check_kind"] == "review":
            next_action = "Use /evospec.review for remaining subjective evidence."
        elif evidence and evidence.get("stale_reason") == "artifact_missing_or_changed":
            next_action = "Reverify the changed or missing artifact without replaying implementation."
        else:
            next_action = "Verify the next pending criterion if demonstrable, without replaying implementation."
    elif "next_task" in compact:
        task = next(item for item in tasks if item["id"] == compact["next_task"])
        next_action = (
            f"During authorized Implement, continue now with phase=begin for next_task ({task['title']}). "
            "Progress is intermediate. Status alone grants no authority."
            if mandate is not None and mandate["status"] == "REPORTED"
            else f"Continue with {task['title']}."
        )
    elif cast(dict[str, object], feature["close_readiness"])["status"] in ("READY", "ACCEPTANCE_REQUIRED", "ACCEPTANCE_STALE"):
        next_action = "Use /evospec.complete when ready to accept and close."
    else:
        next_action = "Review the current blockers and remaining criteria before continuing."
    authority = cast(dict[str, object], result.get("delegation", {}))
    action = str(readiness["next_action"]).lower()
    if authority.get("state") == "AUTO_AVAILABLE":
        next_action = "Activate automatic delegation before implementation and arrange independent review."
    if (authority.get("state") == "ACTIVE" and feature["id"] == result.get("selected_feature_id")
            and readiness["status"] == "COMPLETE" and action in cast(list[str], authority["permissions"])
            and not pending_detour and not cast(dict[str, object], feature["close_readiness"]).get("reconfirm")):
        if authority.get("authorization") in ("AGENT_RELAYED", "INTEGRATION_AUTO"):
            if authority.get("review_policy") == "INDEPENDENT_ADVISOR" and authority.get("approval") == "auto":
                next_action = f"Preview {action} with advisor=true and send evidence to an independent reviewer."
            else:
                next_action = f"Have an independent reviewer preview {action} in their own session or request human review."
        else:
            next_action = f"Inspect the signed delegation preview for {action}. Require current independent proofs."
    if historical_outcome_unknown:
        current["historical_outcome_unknown"] = True
        next_action += " Historical Outcome is unknown; the current Outcome is not confirmed as accepted."
    if feature.get("unaccepted_scope"):
        current["unaccepted_scope"] = True
    compact["next_action"] = next_action
    if receipt is not None and _focus_write_receipt(compact, current, receipt, task_id, criterion_id):
        return compact
    if status_only:
        _status_summary(current, feature)
    else:
        _bound_compact_work(compact, current)
    return compact


def completion_continuity_result(result: dict[str, object]) -> dict[str, object]:
    """Return the completion basis without transmitting histories."""
    response = {
        key: result[key] for key in ("mode", "revision", "status", "selection_scope", "approval_policy")
        if key in result
    }
    feature = cast(dict[str, object] | None, result.get("selected_feature"))
    if feature is None:
        return response
    mandate = cast(dict[str, object] | None, feature.get("mandate"))
    acceptance = cast(dict[str, object] | None, feature["acceptance"])
    criteria = cast(list[dict[str, object]], feature["criteria"])
    task_count: int | None = len(cast(list[object], feature["tasks"]))
    criterion_count: int | None = len(criteria)
    if feature["status"] == "CLOSED":
        closure = _closed_receipt(feature)
        closed = _closed_acceptance(feature, closure)
        task_count = None if closed is None else len(closed["tasks"])
        criterion_count = None if closure is None else len(closure["criteria"])
    response["feature"] = {
        "id": feature["id"], "cycle": feature["cycle"], "status": feature["status"],
        "code": feature["code"], "title": feature["title"],
        "task_count": task_count, "criterion_count": criterion_count,
        "unaccepted_scope": feature.get("unaccepted_scope", False),
        **({"historical_outcome_unknown": True} if feature.get("historical_outcome_unknown") else {}),
        "basis_digest": feature["completion_basis"],
        "mandate_id": None if mandate is None else mandate["id"],
        "close_readiness": feature["close_readiness"],
        "technical_readiness": feature["technical_readiness"],
        "human_readiness": feature["human_readiness"],
        "reviews_observed": feature["reviews_observed"],
        "acceptance": (
            None if acceptance is None else {key: acceptance[key] for key in ("id", "status")}
        ),
    }
    return response


def _decision_history(
    root: Path, state: ContinuityStateData,
    documents: dict[str, dict[str, object]], selected: str | None,
) -> list[dict[str, object]]:
    content = (
        ContinuityPersistence(root).read_document_bytes(PROJECT_DECISIONS_PATH)
        if PROJECT_DECISIONS_PATH in state["documents"] else None
    )
    by_owner: dict[str | None, dict[str, ContinuityDecisionDocument]] = {
        None: admitted_project_decisions(content, state),
    }
    if selected is not None and selected in documents:
        by_owner[selected] = {
            item["id"]: item
            for item in cast(list[ContinuityDecisionDocument], documents[selected]["decisions"])
        }
    admissions = state.get("decision_admissions", [])
    replaced = {item["supersedes"] for item in admissions}
    result: list[dict[str, object]] = []
    for entry in admissions:
        owner = entry["feature_id"]
        if owner not in by_owner or entry.get("kind") == "CONSTITUTION":
            continue
        record = by_owner[owner].get(entry["id"])
        if record is None or (owner is not None and _digest(record) != entry["content_digest"]):
            raise ContinuityError("DOCUMENT_DIVERGED", "scoped decision does not match its admitted content")
        result.append({
            **record, "decision_scope": "PROJECT" if owner is None else "FEATURE",
            "feature_id": owner, "supersedes": entry["supersedes"],
            "active": entry["id"] not in replaced,
            "source": entry["source"], "message_id": entry["message_id"],
            "session_id": entry["session_id"], "revision": entry["revision"],
        })
    return result


def _next_question_id(parsed: dict[str, object], scoped_ids: set[str]) -> str:
    """Advisory Feature label. Supersession never frees an earlier number."""
    notes = cast(dict[str, str], parsed["notes"]).get("spec", "")
    labels = [
        int(match[1]) for match in re.finditer(r"(?m)^- \[ \] Q([0-9]{1,9})\s+\S", notes)
    ]
    for record in cast(list[ContinuityDecisionDocument], parsed["decisions"]):
        if record["id"] in scoped_ids:
            match = re.match(r"Q([0-9]{1,9})\b", record["question"])
            if match:
                labels.append(int(match[1]))
    return f"Q{max(labels, default=0) + 1:02d}"


def _decision_page(
    history: list[dict[str, object]], view: str, offset: int, *, dedicated: bool,
) -> dict[str, object]:
    records = history if view == "history" else [item for item in history if item["active"]]
    if offset > len(records):
        raise ContinuityError("INVALID_REQUEST", "decision_offset is past the end of the selected projection")
    if dedicated:
        # Match agent_protocol's ASCII wire encoding. A single maximum-sized
        # record may exceed the batch budget but still fits the 32 KiB reply.
        page: list[dict[str, object]] = []
        remaining = 24 * 1024 - 2
        for index in range(offset, len(records)):
            record = records[index]
            size = len(json.dumps(record, ensure_ascii=True, separators=(",", ":"))) + bool(page)
            if page and size > remaining:
                break
            page.append(record)
            remaining -= size
    else:
        page = records[offset:offset + 2]
    next_offset = offset + len(page)
    return {
        "decision_history" if view == "history" else "current_decisions": page,
        "decision_total": len(records),
        "decision_next_offset": next_offset if next_offset < len(records) else None,
    }


def _next_task(feature: object) -> str | None:
    if type(feature) is not dict or feature.get("paused") or feature.get("status") != "OPEN" or feature.get("pending_evolution"):
        return None
    return next(
        (
            task["id"] for task in feature["tasks"]
            if task["status"] == "READY" and task["eligible"]
        ),
        None,
    )


def _document_diagnostics(
    root: Path, state: ContinuityStateData,
    artifact_hash: Callable[[str], str | None],
) -> dict[str, object]:
    semantic: set[str] = set()
    format_notes: set[str] = set()
    generated: set[str] = set()
    conflicts: list[dict[str, str]] = []
    parsed_documents: dict[str, dict[str, object]] = {}
    semantic_baseline = state.get("semantic_digests", {})
    identity_metadata = state.get("identity_metadata", {})
    for feature_id in sorted(state["features"]):
        try:
            parsed = _parse_all_documents(
                root, state, feature_id, artifact_hash=artifact_hash,
            )
        except ContinuityError as error:
            conflicts.append({
                "feature_id": feature_id,
                "path": state["features"][feature_id]["directory"],
                "detail": str(error),
            })
            continue
        parsed_documents[feature_id] = parsed
        feature = cast(dict[str, object], parsed["spec"])
        identities: list[tuple[str, str]] = [(feature_id, "F")]
        identities.extend(
            (cast(str, item["id"]), "C")
            for item in cast(list[dict[str, object]], feature["criteria"])
        )
        identities.extend(
            (cast(str, item["id"]), "S")
            for item in cast(list[dict[str, object]], feature["increments"])
        )
        identities.extend(
            (cast(str, item["id"]), "T")
            for item in cast(list[dict[str, object]], parsed["tasks"])
        )
        identities.extend(
            (cast(str, item["id"]), "D")
            for item in cast(list[dict[str, object]], parsed["decisions"])
        )
        if identity_metadata:
            for identity, kind in identities:
                if _ID.fullmatch(identity):
                    metadata = identity_metadata.get(identity)
                    if (
                        metadata is None or metadata["feature_id"] != feature_id
                        or metadata["kind"] != kind or not metadata["active"]
                    ):
                        conflicts.append({
                            "feature_id": feature_id,
                            "path": state["features"][feature_id]["directory"],
                            "detail": (
                                f"{identity} is unknown, retired, or belongs to another "
                                "Feature or identity kind"
                            ),
                        })
                elif (
                    _ALIAS.fullmatch(identity) is None
                    or not identity.startswith(kind + "-")
                ):
                    conflicts.append({
                        "feature_id": feature_id,
                        "path": state["features"][feature_id]["directory"],
                        "detail": f"{identity} is not a stable identity or typed author alias",
                    })
        byte_digests = cast(dict[str, str | None], parsed["bytes_digests"])
        semantic_digests = cast(dict[str, str | None], parsed["semantic_digests"])
        generated_current = cast(dict[str, bool], parsed["generated_current"])
        for relative, actual in byte_digests.items():
            expected_bytes = state["documents"].get(relative)
            expected_semantics = semantic_baseline.get(relative)
            actual_semantics = semantic_digests[relative]
            if actual != expected_bytes:
                if expected_semantics is None and expected_bytes is None:
                    semantic.add(relative)
                elif expected_semantics is None:
                    conflicts.append({
                        "feature_id": feature_id, "path": relative,
                        "detail": "semantic baseline is unavailable; use explicit upgrade_markdown or inspect the legacy source",
                    })
                elif actual_semantics != expected_semantics:
                    semantic.add(relative)
                elif generated_current.get(relative) is not False:
                    format_notes.add(relative)
            elif (
                expected_semantics is not None
                and actual_semantics != expected_semantics
            ):
                semantic.add(relative)
            if relative in generated_current and not generated_current[relative]:
                generated.add(relative)
    readme = "specs/README.md"
    try:
        readme_path = root / Path(readme)
        actual_readme_digest = _file_digest(readme_path)
        actual_readme = (
            readme_path.read_bytes() if actual_readme_digest is not None else None
        )
        expected_readme = state["documents"].get(readme)
        if actual_readme_digest != expected_readme:
            if actual_readme is not None and expected_readme is not None:
                format_notes.add(readme)
            try:
                expected_generated = _index_write(root, state, allow_external=True)[readme][0]
            except ContinuityError as error:
                conflicts.append({"feature_id": "", "path": readme, "detail": str(error)})
            else:
                if actual_readme != expected_generated:
                    generated.add(readme)
                elif actual_readme is not None:
                    format_notes.add(readme)
    except OSError as error:
        conflicts.append({"feature_id": "", "path": readme, "detail": f"{readme} cannot be read: {error}"})
    return {
        "semantic": sorted(semantic),
        "format_notes": sorted(format_notes),
        "generated": sorted(generated),
        "identity_ref_conflicts": conflicts,
        "_parsed_documents": parsed_documents,
    }


def _continuity_historical_check(
    state: ContinuityStateData, feature: ContinuityFeatureDocument,
    criterion: ContinuityCriterionDocument,
    tasks: tuple[ContinuityTaskView, ...], feature_id: str,
) -> dict[str, object] | None:
    receipt = next(
        (
            item for item in reversed(state["checks"])
            if item["criterion_id"] == criterion["id"]
        ),
        None,
    )
    if receipt is None:
        return None
    current_mandate = _feature_mandate(state, feature_id)
    current_mandate_id = None if current_mandate is None else current_mandate["id"]
    current_task = next(
        (item for item in tasks if item["id"] == receipt["task_id"]),
        None,
    )
    if (
        receipt["criterion_digest"] != _digest(criterion)
        or receipt["check_kind"] != criterion["check_kind"]
        or receipt["check_target"] != criterion["check_target"]
        or receipt.get("purpose", criterion["description"]) != criterion["description"]
    ):
        stale_reason = "criterion_changed"
    elif "evidence_ref" in receipt and not continuity_receipt_outcomes_current(
        _continuity_state_view(state), _continuity_feature_view(feature, state),
        current_task, receipt,
    ):
        stale_reason = "outcome_changed"
    elif (
        receipt.get("feature_id", feature_id) != feature_id
        or (
            receipt.get("feature_cycle") is not None
            and receipt.get("feature_cycle") != state["features"][feature_id]["cycle"]
        )
        or (
            receipt.get("feature_cycle") is None
            and state["features"][feature_id]["cycle"] != 1
        )
    ):
        stale_reason = "feature_cycle_changed"
    elif (
        receipt.get("mandate_id") != current_mandate_id
        or current_mandate is not None
        and (
            not _mandate_scope_matches(current_mandate, feature)
            or not _mandate_task_scope_matches(
                current_mandate,
                cast(list[ContinuityTaskDocument], list(tasks)),
            )
        )
    ):
        stale_reason = "mandate_changed"
    elif (
        current_task is None
        or receipt.get("task_digest") != _digest(current_task)
    ):
        stale_reason = "task_changed"
    elif "evidence_ref" not in receipt:
        stale_reason = "legacy_receipt"
    elif not any(
        task["id"] == receipt["task_id"]
        and criterion["id"] in task["criteria_ids"]
        for task in tasks
    ):
        stale_reason = "task_not_current"
    else:
        return None
    evidence_status = receipt.get("evidence_status")
    historical_passed = (
        evidence_status == "VERIFIED"
        if isinstance(evidence_status, str)
        else receipt.get("exit_code") == 0
    )
    result: dict[str, object] = {
        "passed": False, "fresh": False,
        "status": "STALE",
        "historical_passed": historical_passed,
        "check_kind": receipt["check_kind"],
        "check_target": receipt["check_target"],
        "task_id": receipt["task_id"],
        "reported_by_session_id": receipt["reported_by_session_id"],
        "recorded_revision": receipt["recorded_revision"],
        "stale_reason": stale_reason,
        "purpose": receipt.get("purpose", criterion["description"]),
        "method": receipt["check_kind"],
        "descriptor": receipt["check_target"],
    }
    for key in (
        "exit_code", "output_sha256", "mandate_id", "feature_id",
        "feature_cycle", "evidence_status", "source", "evidence_ref",
        "artifact_present", "artifact_sha256", "report", "direct_attempt", "python_inputs_sha256",
    ):
        if key in receipt:
            result[key] = receipt.get(key)
    return result


def _active_attempt(state: ContinuityStateData) -> ContinuityAttempt:
    execution = state["execution"]
    if execution is None:
        raise ContinuityError("NO_ACTIVE_ATTEMPT", "no Task attempt is in progress")
    for attempt in reversed(state["attempts"]):
        if attempt["task_id"] == execution["task_id"] and attempt["attempt"] == execution["attempt"]:
            return attempt
    raise ContinuityError("CORRUPT_CONTINUITY", "active Task attempt is missing from history")


def _active_attempt_projection(state: ContinuityStateData) -> dict[str, object]:
    attempt = dict(_active_attempt(state))
    execution = state["execution"]
    assert execution is not None
    owner = _task_owner(state, execution["task_id"])
    if owner is not None:
        attempt["feature_id"] = owner
    return attempt
