"""Scope explicit chat decisions using the existing Core review projection."""

from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
from typing import cast
from uuid import uuid4

from .domain import ContinuityError, relay_client
from .integrations import project_directory_id


def relay_action(scope: str) -> str:
    return {"close": "complete", "cancel": "discontinue"}.get(scope, "review_decision")


def proposal(
    root: Path, identity: tuple[int, int], session: str, revision: int,
    feature: dict[str, object], scope: str, reason: object = None,
) -> dict[str, object]:
    """Build a stateless scope check. The digest neither authenticates nor authorizes the user."""
    if feature["status"] != "OPEN" or feature["paused"] or feature.get("pending_evolution"):
        raise ContinuityError("FEATURE_REQUIRED", "review an open, unpaused Feature with current scope")
    pending = cast(list[dict[str, object]], feature["pending_review_decisions"])
    readiness = cast(dict[str, object], feature["close_readiness"])
    selected: list[dict[str, object]] = []
    if scope == "cancel":
        if not feature.get("can_cancel"):
            raise ContinuityError("CANCEL_BLOCKED", "select an open, unused correction without a mandate")
        if not isinstance(reason, str) or not reason.strip() or not reason.isprintable() or len(reason.encode()) > 1024:
            raise ContinuityError("INVALID_REQUEST", "give a visible reason of up to 1024 UTF-8 bytes")
    elif scope == "close":
        if (pending or not feature["reviews_observed"]
                or readiness["status"] not in ("READY", "ACCEPTANCE_REQUIRED", "ACCEPTANCE_STALE")):
            raise ContinuityError("CLOSE_BLOCKED", "inspect review and resolve outstanding criteria or blockers")
    else:
        selected = pending
        if scope != "all":
            ids = scope.split(",")
            wanted = set(ids)
            key = "evidence_ref" if wanted <= {row["evidence_ref"] for row in pending} else "criterion_id"
            selected = [row for row in pending if row[key] in wanted]
            if len(wanted) != len(ids) or wanted != {row[key] for row in selected}:
                raise ContinuityError("INVALID_REQUEST", "select distinct pending criterion IDs, evidence refs or all")
        if not 1 <= len(selected) <= 200:
            raise ContinuityError("INVALID_REQUEST", "select between 1 and 200 pending reports")

    # Keep the exact report references even when the operator needs a detail page for long text.
    reports: list[dict[str, object]] = []
    for row in selected:
        item = {k: row[k] for k in ("item_number", "task_number", "task_id", "criterion_number",
                                     "criterion_id", "evidence_ref", "decision") if k in row}
        for key in ("task_title", "description", "report"):
            value = str(row[key])
            item[key] = value[:240]
            if len(value) > 240:
                item["truncated"] = True
        reports.append(item)
    mandate = cast(dict[str, object] | None, feature.get("mandate"))
    display = {
        "project": str(root), "revision": revision, "scope": scope,
        "client": relay_client(session),
        "mandate_id": mandate["id"] if mandate else None,
        "action": relay_action(scope),
        **({"reason": reason, "outcome": "CANCELED", "effect": "Permanent. No delivery, acceptance or closure."}
           if scope == "cancel" else {}),
        "feature": {k: feature[k] for k in ("id", "code", "title", "cycle", "outcome")},
        "task_count": len(cast(list[object], feature["tasks"])),
        "criterion_count": len(cast(list[object], feature["criteria"])),
        "pending_count": len(pending), "selected_count": len(reports), "reports": reports,
        "close_readiness": readiness,
        "trust": "The agent relays your explicit decision. Core cannot verify who replied.",
    }
    binding = [identity, session, feature["completion_basis"], display]
    digest = sha256(json.dumps(binding, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {**display, "proposal_id": digest}


def resolve(
    root: Path, current: dict[str, object], session: str, operation: str,
    data: dict[str, object], relay: str,
) -> tuple[dict[str, object], str]:
    """Under the Core writer lock, derive every ballot from the current review."""
    client = relay_client(session)
    scope = data.get("scope")
    expected = {"feature_id", "scope"}
    if operation == "discontinue":
        expected.add("reason")
    if client is None or set(data) != expected or not isinstance(scope, str):
        raise ContinuityError("INVALID_REQUEST", "relay requires a client, Feature ID and exact scope")
    features = cast(list[dict[str, object]], current.get("features", []))
    feature = next((row for row in features if row["id"] == data["feature_id"]), None)
    if feature is None or "status" in current:
        raise ContinuityError("FEATURE_REQUIRED", "resolve project status and review the exact Feature again")
    preview = proposal(root, project_directory_id(root), session, cast(int, current["revision"]),
                       feature, scope, data.get("reason"))
    if preview["action"] != operation or preview["proposal_id"] != relay:
        raise ContinuityError("STALE_PROPOSAL", "scope changed. Present a fresh proposal and ask again.")
    fields = {"feature_id": feature["id"], "basis_digest": feature["completion_basis"]}
    if preview["mandate_id"]:
        fields["mandate_id"] = preview["mandate_id"]
    if operation == "discontinue":
        fields.update(reason=preview["reason"])
    elif operation == "review_decision":
        fields["decisions"] = [
            {"criterion_id": row["criterion_id"], "evidence_ref": row["evidence_ref"],
             "decision": "ACCEPTED", "reason": "Explicit approval relayed by the agent."}
            for row in cast(list[dict[str, object]], preview["reports"])
        ]
    else:
        acceptance = cast(dict[str, object], feature["acceptance"] or {})
        record = acceptance.get("status") != "CURRENT"
        fields.update(record_acceptance=record, acceptance_id="D-" + uuid4().hex if record else acceptance["id"])
    return fields, f"agent-relay:{client}:{operation}:{relay}"
