"""Scope explicit chat decisions using the existing Core review projection."""

from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
from typing import cast

from .domain import ContinuityError


def proposal(
    root: Path, identity: tuple[int, int], session: str, revision: int,
    feature: dict[str, object], scope: str,
) -> dict[str, object]:
    """Build a stateless scope check. The digest neither authenticates nor authorizes the user."""
    if feature["status"] != "OPEN" or feature["paused"] or feature.get("pending_evolution"):
        raise ContinuityError("FEATURE_REQUIRED", "review an open, unpaused Feature with current scope")
    pending = cast(list[dict[str, object]], feature["pending_review_decisions"])
    readiness = cast(dict[str, object], feature["close_readiness"])
    selected: list[dict[str, object]] = []
    if scope == "close":
        if (pending or not feature["reviews_observed"]
                or readiness["status"] not in ("READY", "ACCEPTANCE_REQUIRED", "ACCEPTANCE_STALE")):
            raise ContinuityError("CLOSE_BLOCKED", "inspect review and resolve outstanding criteria or blockers")
    else:
        selected = pending
        if scope != "all":
            ids = scope.split(",")
            wanted = set(ids)
            selected = [row for row in pending if row["criterion_id"] in wanted]
            if len(wanted) != len(ids) or wanted != {row["criterion_id"] for row in selected}:
                raise ContinuityError("INVALID_REQUEST", "select distinct pending criterion IDs or all")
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
        "mandate_id": mandate["id"] if mandate else None,
        "action": "complete" if scope == "close" else "review_decision",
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
