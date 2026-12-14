"""Read-side status, diagnostics, and mandate projections for continuity."""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Mapping
from hashlib import sha256
from pathlib import Path
from typing import NotRequired, TypedDict, cast

from .continuity_documents import (
    _ALIAS,
    _ID,
    ConstitutionVersion,
    admitted_constitutions,
    index_title_hint,
    index_write as _index_write,
    parse_all as _parse_all_documents,
    admitted_project_decisions,
)
from .domain import (
    PROJECT_ADOPTION_PATH,
    PROJECT_CONSTITUTION_PATH,
    PROJECT_DECISIONS_PATH,
    ContinuityAcceptance,
    ContinuityAcceptanceCriterion,
    ContinuityAcceptanceIncrement,
    ContinuityAcceptanceTask,
    ContinuityAttempt,
    ContinuityCheck,
    ContinuityClosure,
    ContinuityCriterionDocument,
    ContinuityDecisionDocument,
    ContinuityError,
    ContinuityFeatureDocument,
    ContinuityMandate,
    ContinuityReviewDecision,
    ContinuityStateData,
    continuity_evidence_cycle_floor,
    ContinuityTaskDocument,
)
from .lifecycle import (
    ContinuityFeatureView,
    ContinuityObjectiveCoverage,
    ContinuityStateView,
    ContinuityTaskView,
    _continuity_digest as _digest,
    _continuity_mandate_scope_matches,
    continuity_close_blockers,
    continuity_current_checks,
    continuity_objective_coverage,
    continuity_pending_verification,
    continuity_receipt_outcomes_current,
    continuity_task_reports,
)
from .persistence import ContinuityPersistence


class _ContinuityCheckView(TypedDict):
    criterion_id: str
    criterion_digest: str
    check_kind: str
    check_target: str
    task_id: str | None
    reported_by_session_id: str
    recorded_revision: int
    exit_code: NotRequired[int]
    output_sha256: NotRequired[str]
    task_digest: NotRequired[str]
    mandate_id: NotRequired[str]
    feature_id: NotRequired[str]
    feature_cycle: NotRequired[int]
    purpose: NotRequired[str]
    evidence_status: NotRequired[str]
    source: NotRequired[str]
    evidence_ref: NotRequired[str]
    outcome_digest: NotRequired[str]
    increment_digest: NotRequired[str]
    artifact_present: NotRequired[bool]
    artifact_sha256: NotRequired[str]
    report: NotRequired[str]


def _continuity_state_view(
    state: ContinuityStateData,
) -> ContinuityStateView:
    execution = state["execution"]
    view: ContinuityStateView = {
        "checks": tuple(_continuity_check_view(check) for check in state["checks"]),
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


def _continuity_check_view(check: ContinuityCheck) -> _ContinuityCheckView:
    return cast(_ContinuityCheckView, cast(object, dict(check)))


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
            and decision["criterion_id"] == criterion["id"]
            and decision["criterion_digest"] == _digest(criterion)
            and decision["evidence_ref"] == check.get("evidence_ref")
            and decision["task_id"] == check.get("task_id")
            and decision["task_digest"] == check.get("task_digest")
            and decision["mandate_id"] == check.get("mandate_id", mandate_id)
        ):
            return decision
    return None


def _acceptance_basis(
    state: ContinuityStateData,
    feature_id: str,
    feature: ContinuityFeatureDocument,
    tasks: list[ContinuityTaskDocument],
    mandate_id: str | None,
    coverage: ContinuityObjectiveCoverage | None = None,
) -> tuple[
    list[ContinuityAcceptanceCriterion],
    list[ContinuityAcceptanceTask],
    list[ContinuityAcceptanceIncrement],
]:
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
                    next(
                        item for item in feature["criteria"]
                        if item["id"] == criterion_id
                    ),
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


def _acceptance_matches_current(
    state: ContinuityStateData,
    acceptance: ContinuityAcceptance,
    feature_id: str,
    feature: ContinuityFeatureDocument,
    tasks: list[ContinuityTaskDocument],
    mandate_id: str | None,
) -> bool:
    if (
        acceptance["feature_id"] != feature_id
        or acceptance["cycle"] != state["features"][feature_id]["cycle"]
        or acceptance["mandate_id"] != mandate_id
        or not _acceptance_outcome_current(state, acceptance, feature)
    ):
        return False
    try:
        criteria, accepted_tasks, increment_coverage = _acceptance_basis(
            state, feature_id, feature, tasks, mandate_id,
        )
    except ContinuityError:
        return False
    return (
        acceptance["criteria"] == criteria
        and acceptance["tasks"] == accepted_tasks
        and acceptance.get("increment_coverage") == increment_coverage
    )


def _acceptance_outcome_current(
    state: ContinuityStateData, acceptance: ContinuityAcceptance, feature: ContinuityFeatureDocument,
) -> bool:
    return _accepted_outcome_digest(state, acceptance) == _digest(feature["outcome"])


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


def _admitted_definition_changed(
    root: Path, state: ContinuityStateData, feature: ContinuityFeatureDocument,
) -> bool:
    """Detect changed legacy scope without making current Markdown an acceptance basis."""
    feature_id = feature["id"]
    metadata = state.get("identity_metadata", {}).get(feature_id)
    if metadata is None or metadata["digest"] == _digest(feature):
        return False
    # A navigation title is only useful when it reconstructs the exact admitted definition.
    title = index_title_hint(root, state["features"][feature_id]["directory"], feature_id)
    return title is None or metadata["digest"] != _digest({**feature, "title": title})


def _completed_scope_changed(
    root: Path, state: ContinuityStateData, feature: ContinuityFeatureDocument,
    tasks: list[ContinuityTaskDocument],
) -> bool:
    feature_id = feature["id"]
    cycle = state["features"][feature_id]["cycle"]
    closure = next((item for item in reversed(state["closures"])
                    if item["feature_id"] == feature_id and item["cycle"] == cycle), None)
    if closure is None:
        return False
    if _closed_criteria(closure) != {item["id"]: _digest(item) for item in feature["criteria"]}:
        return True
    acceptance = _latest_acceptance(state, feature_id, cycle)
    if acceptance is None or closure.get("acceptance_id") != acceptance["id"]:
        # Legacy closure lacks Task/Outcome evidence; expose changes against last admitted Markdown.
        metadata = state.get("identity_metadata", {})
        if feature_id not in metadata:
            return False
        return {item["id"]: _digest(item) for item in tasks} != {
            identity: item["digest"] for identity, item in metadata.items()
            if item["kind"] == "T" and item["feature_id"] == feature_id and item["active"]
        } or _admitted_definition_changed(root, state, feature)
    if {row["task_id"]: row["task_digest"] for row in acceptance["tasks"]} != {
        row["id"]: _digest(row) for row in tasks
    }:
        return True
    accepted_outcome = _accepted_outcome_digest(state, acceptance)
    current_increments = {
        row["id"]: _digest({"id": row["id"], "outcome": row["outcome"]}) for row in feature["increments"]
    }
    if "increment_coverage" in acceptance and {
        row["increment_id"]: row["increment_digest"] for row in acceptance["increment_coverage"]
    } != current_increments:
        return True
    if "increment_coverage" in acceptance and accepted_outcome is not None:
        return accepted_outcome != _digest(feature["outcome"])

    # Old accepted checks can distinguish normative drift, without adding an acceptance binding.
    check_refs = {row["check_ref"] for row in acceptance["criteria"]}
    accepted_checks = [item for item in state["checks"] if item.get("evidence_ref") in check_refs]
    receipt_outcomes = {item["outcome_digest"] for item in accepted_checks if "outcome_digest" in item}
    comparison_outcome = accepted_outcome or (next(iter(receipt_outcomes)) if len(receipt_outcomes) == 1 else None)
    admitted_increments = {
        identity: item["digest"]
        for identity, item in state.get("identity_metadata", {}).items()
        if item["kind"] == "S" and item["feature_id"] == feature_id and item["active"]
    }
    if "increment_coverage" not in acceptance:
        if feature_id in state.get("identity_metadata", {}) and admitted_increments.keys() != current_increments.keys():
            return True
        mandate = _acceptance_mandate(state, acceptance)
        task_increments = {task["id"]: task["increment_id"] for task in tasks}
        increment_evidence: dict[str, set[str]] = {}
        for check in accepted_checks:
            task_id = check["task_id"]
            if task_id is not None and (identity := task_increments.get(task_id)) is not None and "increment_digest" in check:
                increment_evidence.setdefault(identity, set()).add(check["increment_digest"])
        if mandate is not None:
            for row in mandate["increments"]:
                increment_evidence[row["id"]] = {row["digest"]}
        elif acceptance["mandate_id"] is None:
            # A shared criterion's acceptance points at only one Task's check. Recover
            # comparable Outcome evidence for the other Increments from accepted Tasks.
            uncovered = current_increments.keys() - increment_evidence.keys()
            if uncovered:
                accepted_tasks = {row["task_id"]: row["task_digest"] for row in acceptance["tasks"]}
                criteria = {row["criterion_id"]: row["criterion_digest"] for row in acceptance["criteria"]}
                for check in state["checks"]:
                    task_id = check["task_id"]
                    if task_id is None or (identity := task_increments.get(task_id)) is None:
                        continue
                    if (
                        identity in uncovered
                        and check.get("feature_id") == feature_id
                        and check.get("feature_cycle") == cycle
                        and check.get("mandate_id") is None
                        and check["recorded_revision"] <= acceptance["basis_revision"]
                        and check.get("evidence_status") == "VERIFIED"
                        and check.get("task_digest") == accepted_tasks[task_id]
                        and check["criterion_digest"] == criteria.get(check["criterion_id"])
                        and "increment_digest" in check
                    ):
                        increment_evidence.setdefault(identity, set()).add(check["increment_digest"])
        if any(
            len(digests) == 1 and current_increments.get(identity) not in digests
            for identity, digests in increment_evidence.items()
        ):
            return True
        # A changed definition without a comparable Outcome must not be absorbed as editorial.
        if any(
            row["id"] in admitted_increments
            and admitted_increments[row["id"]] != _digest(row)
            and len(increment_evidence.get(row["id"], ())) != 1
            for row in feature["increments"]
        ):
            return True
    if comparison_outcome is not None:
        return comparison_outcome != _digest(feature["outcome"])
    # A full Feature digest cannot separate an Increment title edit from an unbound Outcome.
    return admitted_increments == {
        item["id"]: _digest(item) for item in feature["increments"]
    } and _admitted_definition_changed(root, state, feature)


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


def _current_mandates(
    state: ContinuityStateData,
) -> dict[str, ContinuityMandate]:
    current = dict(state.get("mandates", {}))
    legacy = state.get("mandate")
    if legacy is not None:
        current.setdefault(legacy["feature_id"], legacy)
    return current


def _mandate_task_ids(
    mandate: ContinuityMandate,
    tasks: list[ContinuityTaskDocument],
) -> list[str]:
    if mandate["mode"] != "PARTIAL":
        return [task["id"] for task in tasks]
    explicit_task_ids = set(mandate.get("task_ids", []))
    increment_ids = set(mandate.get("increment_ids", []))
    return [
        task["id"] for task in tasks
        if task["id"] in explicit_task_ids
        or task["increment_id"] in increment_ids
    ]


def _mandate_task_scope_matches(
    mandate: ContinuityMandate,
    tasks: list[ContinuityTaskDocument],
) -> bool:
    criteria = {item["id"] for item in mandate["criteria"]}
    increments = {item["id"] for item in mandate["increments"]}
    if mandate["mode"] != "PARTIAL":
        return all(
            (
                task["increment_id"] is None
                or task["increment_id"] in increments
            )
            and set(task["criteria_ids"]) <= criteria
            for task in tasks
        )
    task_scope = mandate.get("task_scope")
    if task_scope is None:
        return False
    scoped_tasks = {
        task["id"]: task for task in tasks
        if task["id"] in _mandate_task_ids(mandate, tasks)
    }
    references = {item["id"]: item["digest"] for item in task_scope}
    return (
        set(scoped_tasks) == set(references)
        and set(mandate.get("task_ids", [])) <= set(scoped_tasks)
        and all(
            references[identity] == _digest(task)
            and set(task["criteria_ids"]) <= criteria
            and (
                task["increment_id"] is None
                or task["increment_id"] in increments
            )
            for identity, task in scoped_tasks.items()
        )
    )


def _file_digest(path: Path) -> str | None:
    if not path.exists():
        return None
    try:
        if path.is_symlink() or not path.is_file():
            raise ContinuityError("UNSAFE_PATH", f"{path.name} is not a regular file")
        return sha256(path.read_bytes()).hexdigest()
    except OSError as error:
        raise ContinuityError("DOCUMENT_UNREADABLE", f"{path.name} cannot be read") from error


def _mandate_scope_matches(
    mandate: ContinuityMandate, feature: ContinuityFeatureDocument,
) -> bool:
    if (
        feature["id"] != mandate["feature_id"]
        or mandate.get("outcome_digest") != _digest(feature["outcome"])
    ):
        return False
    return _continuity_mandate_scope_matches(
        mandate["mode"], mandate["criteria"], mandate["increments"],
        feature["criteria"], feature["increments"],
    )


def _implementation_projection(
    state: ContinuityStateData, mandate: ContinuityMandate,
    feature: ContinuityFeatureDocument | None,
    tasks: list[ContinuityTaskDocument] | None,
    objective_coverage: ContinuityObjectiveCoverage | None = None,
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
    current_state = _continuity_state_view(state)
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
    next_task: str | None = None
    for group in ordered_groups:
        if not group:
            break
        if any(item["status"] != "COMPLETED" for item in group):
            next_task = next((
                cast(str, item["id"]) for item in group if item["status"] == "READY" and item["eligible"]
            ), None)
            if next_task is None and mandate["mode"] == "ALL":
                # Earlier Increments have priority, but their prerequisites may be planned later.
                dependencies = {task["id"]: task["depends_on"] for task in scoped_tasks}
                pending = [cast(str, item["id"]) for item in group if item["status"] == "READY"]
                needed: set[str] = set()
                while pending:
                    identity = pending.pop()
                    for dependency in dependencies[identity]:
                        if task_statuses[dependency] != "COMPLETED" and dependency not in needed:
                            needed.add(dependency)
                            pending.append(dependency)
                next_task = next((
                    task["id"] for task in scoped_tasks
                    if task["id"] in needed and task_eligibility[task["id"]]
                ), None)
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
    if (
        status in ("REPORTED", "PENDING") and execution is None
        and admitted_open
    ):
        for task in task_views:
            task_id = task["id"]
            if task_statuses[task_id] != "REPORTED":
                continue
            criterion_id = continuity_pending_verification(
                current_state, current_feature, task_views, task,
            )
            if criterion_id is not None:
                view["next_verification"] = {
                    "task_id": task_id, "criterion_id": criterion_id,
                }
                break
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
    publication = store.read_document_bytes(PROJECT_CONSTITUTION_PATH)
    if publication is None and PROJECT_CONSTITUTION_PATH not in state["documents"]:
        return []
    return admitted_constitutions(
        store.read_document_bytes(PROJECT_DECISIONS_PATH) if PROJECT_DECISIONS_PATH in state["documents"] else None,
        publication, state, preview=True,
    )


def feature_directory_code(directory: str) -> str:
    return directory.partition("-")[0]


def feature_selection_summary(feature: dict[str, object]) -> dict[str, object]:
    return {key: feature[key] for key in ("id", "code", "title", "status", "paused")}


def _project_status(
    root: Path, state: ContinuityStateData, session_id: str,
    *, decision_view: str | None = None, decision_offset: int = 0,
) -> dict[str, object]:
    document_changes = _document_diagnostics(root, state)
    parsed_documents = cast(
        dict[str, dict[str, object]],
        document_changes.pop("_parsed_documents", {}),
    )
    selected = state["session_features"].get(session_id) or state["default_feature_id"]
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
                "feature_id": "", "path": PROJECT_CONSTITUTION_PATH, "detail": str(error),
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
        size=1 if decision_view is not None else 2,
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
    feature_coverage: dict[str, ContinuityObjectiveCoverage] = {}
    result: dict[str, object] = {
        "mode": "COMPOSED", "revision": state["revision"],
        "default_feature_id": state["default_feature_id"],
        "selected_feature_id": selected,
        "selection_scope": "session" if session_id in state["session_features"] else "worktree",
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
    for feature_id, parsed in parsed_documents.items():
        if feature_id in conflicted_features:
            continue
        feature = cast(ContinuityFeatureDocument, parsed["spec"])
        tasks = cast(list[ContinuityTaskDocument], parsed["tasks"])
        feature_state = state["features"][feature_id]
        pending_evolution = feature_state["status"] == "CLOSED" and _completed_scope_changed(root, state, feature, tasks)
        current_status = "OPEN" if pending_evolution else feature_state["status"]
        feature_mandate = _feature_mandate(state, feature_id)
        mandate_id = None if feature_mandate is None else feature_mandate["id"]
        continuity_state = _continuity_state_view(state)
        continuity_feature = _continuity_feature_view(feature, state, tasks)
        task_views = tuple(_continuity_task_view(item) for item in tasks)
        current_checks = continuity_current_checks(
            continuity_state, continuity_feature, tasks=task_views,
        )
        task_reports = continuity_task_reports(
            continuity_state, continuity_feature, task_views,
        )
        objective_coverage = continuity_objective_coverage(
            continuity_state, continuity_feature, task_views,
        )
        feature_coverage[feature_id] = objective_coverage
        acceptance = _latest_acceptance(
            state, feature_id, feature_state["cycle"],
        )
        acceptance_current = bool(
            acceptance is not None
            and _acceptance_matches_current(
                state, acceptance, feature_id, feature, tasks,
                mandate_id,
            )
        )
        close_blockers = list(continuity_close_blockers(
            continuity_state, feature_id,
            {"status": current_status},
            continuity_feature, task_views,
            objective_coverage,
            _current_checks=current_checks,
        ))
        acceptance_consumed = bool(
            acceptance is not None
            and any(
                item.get("acceptance_id") == acceptance["id"]
                for item in state["closures"]
                if item["feature_id"] == feature_id
            )
        )
        if pending_evolution:
            close_status = "BLOCKED"
            close_blockers.append("admit the changed Markdown with plan, change, or implement before completion")
        elif current_status == "CLOSED":
            close_status = "CLOSED"
        elif close_blockers:
            if acceptance is None:
                close_blockers.append("an explicit current Feature acceptance is required")
            elif not acceptance_current:
                close_blockers.append("the latest Feature acceptance is stale")
            close_status = "BLOCKED"
        elif acceptance is None:
            close_blockers.append("an explicit current Feature acceptance is required")
            close_status = "ACCEPTANCE_REQUIRED"
        elif not acceptance_current:
            close_blockers.append("the latest Feature acceptance is stale")
            close_status = "ACCEPTANCE_STALE"
        else:
            close_status = "READY"
        task_projection: list[dict[str, object]] = []
        markdown_checked = cast(set[str], parsed["markdown_progress"])
        for task in tasks:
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
                "eligible": objective_coverage["task_eligibility"][task["id"]],
                **({"latest_event": latest_event} if latest_event is not None else {}),
            }
            if status == "COMPLETED":
                attempt = next(
                    item for item in reversed(state["attempts"])
                    if item["task_id"] == task["id"]
                )
                task_checks = continuity_current_checks(
                    continuity_state, continuity_feature,
                    tasks=task_views, task_id=task["id"],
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
            task_projection.append(task_projection_item)
        criterion_projection: list[dict[str, object]] = []
        pending_review_decisions: list[dict[str, object]] = []
        for criterion in feature["criteria"]:
            check = current_checks.get(criterion["id"])
            review_decision = (
                None if check is None else _current_review_decision(
                    state, feature_id, feature_state["cycle"], criterion,
                    check,
                    mandate_id,
                )
            )
            if (
                criterion["check_kind"] == "review"
                and check is not None
                and check.get("status") == "REPORTED"
                and (
                    review_decision is None
                    or review_decision["decision"] != "ACCEPTED"
                )
            ):
                pending_review: dict[str, object] = {
                    "criterion_id": criterion["id"],
                    "evidence_ref": check.get("evidence_ref"),
                    "reported_by_session_id": check.get("reported_by_session_id"),
                    "decision_required": True,
                }
                if review_decision is not None:
                    pending_review["decision"] = review_decision["decision"]
                    pending_review["review_decision_id"] = review_decision["id"]
                pending_review_decisions.append(pending_review)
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
            "closure_history": [
                item for item in state["closures"] if item["feature_id"] == feature_id
            ],
            "reopen_history": [
                item for item in state["reopens"] if item["feature_id"] == feature_id
            ],
            "acceptance": (
                None if acceptance is None else {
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
            "pending_review_decisions": pending_review_decisions,
            "close_readiness": {
                "status": close_status,
                "blockers": close_blockers,
            },
        }
        if feature_mandate is not None:
            feature_view["mandate"] = _implementation_projection(
                state, feature_mandate, feature, tasks,
                objective_coverage,
            )
        if pending_evolution:
            feature_view["pending_evolution"] = True
        if acceptance_consumed and acceptance is not None:
            accepted_outcome = _accepted_outcome_digest(state, acceptance)
            if accepted_outcome is None:
                feature_view["historical_outcome_unknown"] = True
            feature_view["unaccepted_scope"] = True if pending_evolution else None if accepted_outcome is None else False
        elif _closed_receipt(feature_view) is not None:
            feature_view["historical_outcome_unknown"] = True
            if pending_evolution:
                feature_view["unaccepted_scope"] = True
        feature_views.append(feature_view)
    selected_feature = next(
        (feature for feature in feature_views if feature["id"] == selected), None
    )
    result["selected_feature"] = selected_feature
    selected_mandate = (
        None if selected is None else _feature_mandate(state, selected)
    )
    if selected_mandate is None:
        result["next_task"] = _next_task(selected_feature) if state["execution"] is None else None
    else:
        mandate_documents = parsed_documents.get(selected_mandate["feature_id"])
        implementation = _implementation_projection(
            state, selected_mandate,
            None if mandate_documents is None else cast(
                ContinuityFeatureDocument, mandate_documents["spec"],
            ),
            None if mandate_documents is None else cast(
                list[ContinuityTaskDocument], mandate_documents["tasks"],
            ),
            feature_coverage.get(selected_mandate["feature_id"]),
        )
        result["mandate"] = implementation
        result["next_task"] = (
            implementation["next_task"]
            if selected == selected_mandate["feature_id"]
            and state["execution"] is None else None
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
            for key in ("evidence_ref", "task_id", "source", "stale_reason", "exit_code")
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
            key: decision[key] for key in ("id", "decision", "reason", "observed_message_id", "tool_message_id")
            if key in decision
        }
    return item


def _compact_task(task: dict[str, object], repeated_description: object) -> dict[str, object]:
    item = {key: task[key] for key in ("id", "title", "status", "criteria_ids")}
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
        for row, item in zip(rows, items, strict=True):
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


def review_work_page(
    feature: dict[str, object], view: str, offset: int,
) -> dict[str, object]:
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


def compact_continuity_result(
    result: dict[str, object], feature_id: object = None,
) -> dict[str, object]:
    """Shape a model reply only; full projections remain available to callers."""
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
        return compact

    current: dict[str, object] = {
        key: feature[key] for key in (
            "id", "code", "title", "kind", "outcome", "status", "cycle", "directory",
            "increments", "close_readiness",
        )
    }
    compact["feature"] = current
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
        if mandate is not None and "next_verification" in mandate:
            compact["next_verification"] = mandate["next_verification"]
        elif mandate is not None and mandate["status"] == "PENDING" and mandate["next_task"] is not None:
            compact["next_task"] = mandate["next_task"]
        elif mandate is None and (task_id := _next_task(feature)) is not None:
            compact["next_task"] = task_id
    historical_outcome_unknown = feature.get("historical_outcome_unknown")
    if feature.get("pending_evolution"):
        current["unaccepted_scope"] = True
        current["pending_evolution"] = True
        next_action = "The prior completion is retained. Admit the changed work before continuing."
    elif feature["status"] == "CLOSED":
        if feature.get("unaccepted_scope"):
            current["unaccepted_scope"] = True
            next_action = "Prior closure is retained. Admit the changed scope before continuing."
        elif closed_acceptance is None:
            next_action = "Prior closure is retained. Historical Task scope is unknown."
        elif historical_outcome_unknown:
            next_action = "Prior closure is retained."
        else:
            next_action = "No remaining work."
    elif active is not None:
        next_action = "Reconcile the interrupted Task before continuing."
    elif feature["paused"]:
        next_action = "Resume the paused work when authorized."
    elif pending_detour is not None:
        next_action = "Record the detour outcome before continuing."
    elif "next_verification" in compact:
        next_action = "Verify the next pending criterion without replaying implementation."
    elif "next_task" in compact:
        task = next(item for item in tasks if item["id"] == compact["next_task"])
        next_action = f"Continue with {task['title']}."
    elif cast(dict[str, object], feature["close_readiness"])["status"] in ("READY", "ACCEPTANCE_REQUIRED", "ACCEPTANCE_STALE"):
        next_action = "Use /evospec.complete when ready to accept and close."
    else:
        next_action = "Review the current blockers and remaining criteria before continuing."
    if historical_outcome_unknown:
        current["historical_outcome_unknown"] = True
        next_action += " Historical Outcome is unknown; the current Outcome is not confirmed as accepted."
    compact["next_action"] = next_action
    _bound_compact_work(compact, current)
    return compact


def completion_continuity_result(result: dict[str, object]) -> dict[str, object]:
    """Return the session-selected completion basis without transmitting histories."""
    response = {
        key: result[key] for key in ("mode", "revision", "status", "selection_scope")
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
    reviews = (
        cast(dict[str, object], criterion.get("review_decision", {}))
        for criterion in criteria if criterion["check_kind"] == "review"
    )
    response["feature"] = {
        "id": feature["id"], "cycle": feature["cycle"], "status": feature["status"],
        "code": feature["code"], "title": feature["title"],
        "task_count": task_count, "criterion_count": criterion_count,
        "unaccepted_scope": feature.get("unaccepted_scope") if feature["status"] == "CLOSED" else False,
        **({"historical_outcome_unknown": True} if feature.get("historical_outcome_unknown") else {}),
        "basis_digest": _digest(feature),
        "mandate_id": None if mandate is None else mandate["id"],
        "close_readiness": feature["close_readiness"],
        "reviews_observed": all(
            review.get("decision") == "ACCEPTED" and bool(review.get("tool_message_id") or review.get("observed_message_id"))
            for review in reviews
        ),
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


def _decision_page(
    history: list[dict[str, object]], view: str, offset: int, *, size: int,
) -> dict[str, object]:
    records = history if view == "history" else [item for item in history if item["active"]]
    if offset > len(records):
        raise ContinuityError("INVALID_REQUEST", "decision_offset is past the end of the selected projection")
    # One dedicated record allows 24 KiB for ASCII-escaped text and <5 KiB for provenance.
    page = records[offset:offset + size]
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
                root, state, feature_id,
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
        "artifact_present", "artifact_sha256", "report",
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
