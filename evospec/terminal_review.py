"""Interactive, trusted-local review. No verdicts from argv, files or host tools."""

from __future__ import annotations

import json
from pathlib import Path
import secrets
import sys
from typing import TextIO, cast
from uuid import uuid4

from .domain import ContinuityError
from .opencode_integration import project_directory_id
from .persistence import IntegrationRegistryError, RecoveryError
from .workflow import WorkflowService


def _show(value: object) -> str:
    # Project text is untrusted. Escape controls, bidi overrides and fake prompts.
    text = json.dumps(value, ensure_ascii=False)
    return "".join(c if c.isprintable() else ascii(c)[1:-1] for c in text)


def _confirm(action: str, output: TextIO) -> bool:
    if not sys.stdin.isatty() or not output.isatty():
        raise ValueError("confirmation requires an interactive terminal on stdin and stdout")
    phrase = action + " " + secrets.token_hex(3)
    print(f"Type {phrase} to confirm or press Enter to cancel: ", end="", flush=True, file=output)
    return sys.stdin.readline().rstrip("\r\n") == phrase


def run(root: Path, selector: str, approve: bool, close: bool, output: TextIO) -> int:
    try:
        root = root.resolve(strict=True)
        identity = project_directory_id(root)
        core = WorkflowService.open(root)
        session = "terminal:" + uuid4().hex
        listing = core.continuity("list", None, session, {"feature_selector": selector})
        selection = cast(dict[str, object], listing.get("selection") or {})
        if not selection or selector not in (selection["code"], selection["id"]):
            raise ValueError("specify an exact Feature code or ID")
        target = {"feature_id": selection["id"]}
        revision = cast(int, listing["revision"])
        while True:
            result = core.continuity("review", revision, session, target)
            if "review_feature" not in result:
                raise ValueError("Feature review unavailable; check project status")
            feature = cast(dict[str, object], result["review_feature"])
            pending = cast(list[dict[str, object]], feature["pending_review_decisions"])
            readiness = cast(dict[str, object], feature["close_readiness"])
            print(f"Project {_show(str(root))} | revision {revision}", file=output)
            print(f"Feature {feature['code']} {_show(feature['title'])} | {feature['id']} | {feature['status']}",
                  file=output)
            print("Outcome", _show(feature["outcome"]), file=output)
            for task in cast(list[dict[str, object]], feature["tasks"]):
                print("Task", _show(task["title"]), task["status"], file=output)
            for criterion in cast(list[dict[str, object]], feature["criteria"]):
                print("Criterion", _show(criterion["description"]), criterion["evidence_status"], file=output)
            print("Technical", _show(feature["technical_readiness"]), file=output)
            print("Human", _show(feature["human_readiness"]), file=output)
            print("Closure", _show(readiness), file=output)
            print(f"Pending reports: {len(pending)}", file=output)
            for row in pending:
                print(f"[{row['item_number']}] {_show(row['task_title'])} / {_show(row['description'])}",
                      _show(row["report"]), _show(row["evidence_ref"]), sep="\n  ", file=output)
            if not (approve or close):
                return 0
            if feature["status"] != "OPEN" or feature["paused"]:
                raise ValueError("expected an open, unpaused Feature")
            data: dict[str, object] = {**target, "basis_digest": feature["completion_basis"]}
            mandate = cast(dict[str, object] | None, feature.get("mandate"))
            if mandate:
                data["mandate_id"] = mandate["id"]
            if approve and pending:
                if len(pending) > 200:
                    raise ValueError("too many reports for one atomic decision set (maximum 200)")
                operation = "review_decision"
                data["decisions"] = [
                    {"criterion_id": row["criterion_id"], "evidence_ref": row["evidence_ref"],
                     "decision": "ACCEPTED"} for row in pending
                ]
                print(f"Accept all {len(pending)} displayed reports together.", file=output)
                action = "APPROVE"
            elif close:
                if (pending or not feature["reviews_observed"]
                        or readiness["status"] not in ("READY", "ACCEPTANCE_REQUIRED", "ACCEPTANCE_STALE")):
                    raise ValueError("closure blocked; resolve the listed requirements first")
                operation = "complete"
                acceptance = cast(dict[str, object], feature["acceptance"] or {})
                record = acceptance.get("status") != "CURRENT"
                data.update(record_acceptance=record,
                            acceptance_id="D-" + uuid4().hex if record else acceptance["id"])
                print("Accept and close the entire Feature." if record else "Close the accepted Feature.", file=output)
                action = "CLOSE"
            else:
                return 0
            if not _confirm(action, output):
                print("Cancelled. Earlier confirmed changes are retained.", file=output)
                return 1
            if project_directory_id(root) != identity:
                raise ValueError("project directory changed")
            receipt = session + ":" + operation + ":" + uuid4().hex
            written = core.continuity(operation, revision, session, data, terminal_receipt=receipt)
            revision = cast(int, written["revision"])
            print(f"{action} recorded at revision {revision}.", file=output, flush=True)
            approve = False
            if operation == "complete":
                close = False
    except (IntegrationRegistryError, ContinuityError, OSError, RecoveryError, ValueError, RuntimeError) as error:
        print("ERROR", _show(str(error)), file=output)
        return 2
    except KeyboardInterrupt:
        print("Interrupted. Review the current state before retrying.", file=output)
        return 1
