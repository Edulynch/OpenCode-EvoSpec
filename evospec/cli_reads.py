"""Read-only CLI boundary for the Composed Core and registered Codex Direct projects."""

from __future__ import annotations

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from typing import TextIO, cast
from uuid import uuid4

from .agent_protocol_schema import ProtocolError
from .codex_direct import _data
from .codex_tools import Project, codex_projection
from .continuity import is_read_operation
from .continuity_status import WORK_DETAIL_VIEWS
from .domain import ContinuityError
from .opencode_integration import project_directory_id
from .persistence import IntegrationRegistryError, JsonValue, RecoveryError
from .terminal_review import _show
from .workflow import WorkflowService

COMMANDS = {
    "status": "Show status (compact with --json)",
    "list": "List Features and their selection",
    "review": "Inspect a Feature or confirm decisions in the local terminal",
    "tasks": "Inspect tasks for a Feature",
    "constitution": "Consult the Constitution or preview an amendment",
    "stack": "Consult the Stack or preview a proposal",
    "verify": "Inspect a verification target without running it",
    "session": "Open a local project-bound session without modifying the project",
}
VIEWS = (*WORK_DETAIL_VIEWS, "reviews", "working_notes")
READ_SESSION = "evospec:read-only-status"


def _handle(root: Path, identity: tuple[int, int], nonce: str) -> str:
    # Correlate work only. This locator cannot authorize a protected operation.
    binding = sha256(json.dumps([str(root), *identity, nonce]).encode()).hexdigest()
    return f"v1.{nonce}.{binding}"


def _session(root: Path, identity: tuple[int, int], handle: str | None) -> str:
    if handle is None:
        return READ_SESSION
    match = re.fullmatch(r"v1\.([0-9a-f]{32})\.[0-9a-f]{64}", handle)
    if not match:
        raise ContinuityError("INVALID_SESSION", "invalid terminal session handle")
    nonce = match[1]
    if _handle(root, identity, nonce) != handle:
        raise ContinuityError("INVALID_PROJECT", "session belongs to another project directory")
    return "cli:" + nonce


def _query(args: argparse.Namespace, operation: str) -> dict[str, object]:
    if args.client and args.root is not None:
        raise ContinuityError("INVALID_PROJECT", "Codex reads require the registered current root without --project")
    root = Path(args.root or ".").resolve(strict=True)
    identity = project_directory_id(root)
    if operation == "session_open":
        if args.client or args.session is not None:
            raise ProtocolError("open a local session without --client or --session")
        return {"session": {"handle": _handle(root, identity, uuid4().hex)}}
    handles = args.session or [None]
    if len(handles) != 1:
        raise ProtocolError("supply only one terminal session")
    session = _session(root, identity, handles[0])
    core = WorkflowService.open(root)
    project = Project(root, identity, "direct") if args.client else None
    thread = os.environ.get("CODEX_THREAD_ID")
    revisions = args.revision or [None]
    revision: int | None = revisions[0]
    if len(revisions) != 1 or (revision is not None and revision < 0):
        raise ProtocolError("supply one nonnegative revision")

    def read(op: str, data: dict[str, JsonValue]) -> dict[str, object]:
        if not is_read_operation(op, data):
            raise ProtocolError("this command only allows reads")
        if project is not None:
            response = project.call({
                "name": "read", "_meta": {"threadId": thread},
                "arguments": {"operation": op, "expected_revision": revision, "data": data},
            })
            return codex_projection(response, direct=True)
        if project_directory_id(root) != identity:
            raise ContinuityError("INVALID_PROJECT", "project directory changed")
        return core.continuity(op, revision, session, dict(data), compact=True)

    payload: dict[str, JsonValue] = {}
    if operation == "status":
        payload["summary"] = True
    elif operation in ("constitution", "stack"):
        payload["decision_phase"] = "consult"
        if args.preview:
            if len(args.preview) != 1 or revision is None:
                raise ProtocolError("preview requires one proposal and --revision")
            payload = _data(args.preview[0])
            if "decision_phase" in payload or "decision_observation" in payload:
                raise ProtocolError("preview cannot supply a phase or confirmation")
            payload["decision_phase"] = "preview"
    elif operation in ("review", "tasks", "verify_preflight"):
        if operation == "review":
            if args.approve_all or args.close:
                raise ProtocolError("approval and closure require plain local terminal review")
            if args.offset and (not args.view or len(args.offset) != 1):
                raise ProtocolError("use one --offset with a view")
            if args.view:
                if len(args.view) != 1 or revision is None:
                    raise ProtocolError("detail pages require one view and --revision")
                payload.update(work_view=args.view[0], work_offset=(args.offset or [0])[0], detail=True)
        if operation == "verify_preflight":
            for key in ("task", "criterion", "mandate"):
                values = getattr(args, key)
                if values is not None:
                    if len(values) != 1:
                        raise ProtocolError(f"duplicate {key} identifier")
                    payload[key + "_id"] = values[0]
        if args.feature is not None:
            listing = read("list", {"feature_selector": args.feature})
            if "status" in listing:
                return {"continuity": listing}
            selected = cast(dict[str, object], listing.get("selection") or {})
            if not selected or args.feature not in (selected["code"], selected["id"]):
                raise ContinuityError("FEATURE_REQUIRED", "specify an exact Feature code or ID")
            payload["feature_id"] = cast(str, selected["id"])
            revision = cast(int, listing["revision"])
        elif revision is not None:
            # The legacy tasks projection accepts an unpinned read. Pin its selection explicitly.
            status = read("status", {"summary": True})
            if "status" in status or "feature" not in status:
                return {"continuity": status}
            payload["feature_id"] = cast(str, cast(dict[str, object], status["feature"])["id"])
    return {"continuity": read(operation, payload)}


def _render(body: dict[str, object], output: TextIO) -> None:
    if "session" in body:
        print(cast(dict[str, object], body["session"])["handle"], file=output)
        return
    view = cast(dict[str, object], body["continuity"])
    print("Revision:", view.get("revision", "-"), file=output)
    if "features" in view:
        features = cast(list[dict[str, object]], view["features"])
        if not features:
            print("No Features.", file=output)
        for row in features:
            print("*" if row.get("selected") else "-", row["code"], row["id"], row["status"],
                  _show(row["title"]), file=output)
    elif "work_view" in view:
        print("Feature", view["feature_id"], view["work_view"], "total", view["work_total"], file=output)
        for item in cast(list[object], view["work_items"]):
            print(_show(item), file=output)
        if view.get("work_next_offset") is not None:
            print("Next offset:", view["work_next_offset"], file=output)
    elif "review_feature" in view:
        review = cast(dict[str, object], view["review_feature"])
        print("Feature", review["code"], _show(review["title"]), review["status"], file=output)
        print("Outcome:", _show(review["outcome"]), file=output)
        for key in ("tasks", "criteria", "pending_review_decisions"):
            for row in cast(list[object], review[key]):
                print(key, _show(row), file=output)
        for key in ("technical_readiness", "human_readiness", "close_readiness"):
            print(key, _show(review[key]), file=output)
    elif "feature" in view:
        feature = cast(dict[str, object], view["feature"])
        print("Feature", feature["code"], _show(feature["title"]), feature["status"], file=output)
        for task in cast(list[dict[str, object]], feature.get("tasks", [])):
            print(task["id"], task["status"], _show(task["title"]), file=output)
        if "work_omitted" in feature:
            print("Detail pages:", _show(feature["work_omitted"]), file=output)
        print("Next:", _show(view.get("next_action")), file=output)
    else:
        for key, value in view.items():
            if key != "revision":
                print(key, _show(value), file=output)


def run(args: argparse.Namespace, output: TextIO) -> int:
    command = str(args.command)
    operation = {"session": "session_open", "verify": "verify_preflight"}.get(command, command)
    body: dict[str, object]
    try:
        body = _query(args, operation)
    except ContinuityError as error:
        body = {"error": {"code": error.code, "detail": str(error)}}
    except ProtocolError as error:
        body = {"error": {"code": "INVALID_REQUEST", "detail": str(error)}}
    except RecoveryError:
        body = {"error": {"code": "RECOVERY_REQUIRED", "detail": "inspect project recovery before continuing"}}
    except (IntegrationRegistryError, OSError, RuntimeError, ValueError):
        body = {"error": {"code": "INVALID_PROJECT", "detail": "check the project root and evospec doctor"}}
    if args.json:
        print(json.dumps({"schema_version": 1, "operation": operation, **body}, ensure_ascii=False), file=output)
    elif "error" in body:
        failure = cast(dict[str, object], body["error"])
        print("ERROR", failure["code"], _show(failure["detail"]), file=output)
    else:
        _render(body, output)
    return 2 if "error" in body else 0
