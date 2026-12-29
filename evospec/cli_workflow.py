"""Universal CLI boundary for the Composed Core and explicit host actions."""

from __future__ import annotations

import argparse
from collections.abc import Callable
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys
from typing import TextIO, cast
from uuid import UUID, uuid4

from .agent_protocol_schema import ProtocolError, decode_request
from .continuity import is_read_operation
from .continuity_status import WORK_DETAIL_VIEWS
from .domain import ContinuityError
from .integrations import project_directory_id
from .persistence import IntegrationRegistryError, JsonValue, RecoveryError
from .terminal_review import _show
from .workflow import WorkflowService

CHAT_DECISIONS = ("constitution", "stack", "adopt", "clarify", "policy", "discontinue")
COMMANDS = {
    "policy": "Preview or apply the working notes policy for the selected Feature",
    "discontinue": "Preview or cancel the selected unused correction",
    "status": "Show status (compact with --json)",
    "list": "List Features and their selection",
    "review": "Inspect a Feature, relay a chat decision or confirm in the local terminal",
    "delegation": "Inspect project history, confirm grants in chat or use signed delegation",
    "tasks": "Inspect tasks or append a task with --data",
    "use": "Inspect or select a Feature for this session",
    "specify": "Create a Feature",
    "plan": "Update a Feature plan",
    "implement": "Inspect a queue or preflight, start work, begin a task or report its outcome",
    "test": "Observe a trusted Python unittest module or reuse current evidence (four scope IDs only)",
    "note": "Record an unverified working note",
    "change": "Amend an existing Feature",
    "resume": "Reconcile interrupted work explicitly",
    "converge": "Add corrective work",
    "upgrade-docs": "Upgrade clean project documents explicitly",
    "adopt": "Discover sources, preview or apply adoption, or inspect history",
    "clarify": "Preview or apply a material clarification",
    "constitution": "Consult the Constitution or preview and apply an amendment",
    "stack": "Consult the Stack or preview and apply a proposal",
    "verify": "Preflight a check, inspect an artifact or submit a review report",
    "session": "Open a local project-bound session without modifying the project",
}
DATA_COMMANDS = ("delegation", "specify", "plan", "tasks", "implement", "verify", "test", "note", "change", "resume", "converge")
VIEWS = (*WORK_DETAIL_VIEWS, "reviews", "working_notes")
READ_SESSION = "evospec:read-only-status"


_MAX_DATA = 1024 * 1024


def read_data(payload: str) -> dict[str, JsonValue]:
    try:
        if payload == "-":
            source = getattr(sys.stdin, "buffer", None)
            if source is None:
                raise ProtocolError("expected binary stdin for --data -")
            raw: bytes = source.read(_MAX_DATA + 1)
        else:
            raw = payload.encode()
        if len(raw) > _MAX_DATA:
            raise ProtocolError("data exceeds 1 MiB")
        data = decode_request(raw.decode())
        # JSON escapes can represent lone surrogates and exponents can overflow.
        json.dumps(data, ensure_ascii=False, allow_nan=False).encode()
        return data
    except (ValueError, RecursionError) as error:
        raise ProtocolError("invalid UTF-8 JSON object") from error


def codex_session(thread: object) -> str:
    """Correlate a host thread without granting authority or a decision channel."""
    try:
        if isinstance(thread, str) and str(UUID(thread)) == thread:
            return "codex:" + thread
    except ValueError:
        pass
    raise ContinuityError("INVALID_SESSION", "native Codex thread metadata required")


def _handle(root: Path, identity: tuple[int, int], nonce: str, *, opencode: bool = False) -> str:
    # Correlate work only. This locator cannot authorize a protected operation.
    parts: list[str | int] = [str(root), *identity, nonce]
    if opencode:
        parts.append("opencode")
    binding = sha256(json.dumps(parts).encode()).hexdigest()
    return ("oc1." if opencode else "v1.") + f"{nonce}.{binding}"


def _session(root: Path, identity: tuple[int, int], handle: str | None, *, opencode: bool = False) -> str:
    if handle is None:
        return READ_SESSION
    match = re.fullmatch(r"(?:oc1|v1)\.([0-9a-f]{32})\.[0-9a-f]{64}", handle)
    if not match:
        raise ContinuityError("INVALID_SESSION", "invalid session handle")
    nonce = match[1]
    if _handle(root, identity, nonce, opencode=opencode) != handle:
        raise ContinuityError("INVALID_PROJECT", "session belongs to another project directory")
    return ("cli:opencode:" if opencode else "cli:") + nonce


def verification_context(
    core: WorkflowService, session: str, revision: int | None, data: dict[str, object], name: str,
) -> tuple[dict[str, object], dict[str, object]]:
    # Never import a model-supplied exit code, digest or shell observation.
    if set(data) - {"feature_id", "criterion_id", "task_id", "mandate_id", "report"}:
        raise ProtocolError("unexpected data fields for this tool")
    target = {k: v for k, v in data.items() if k != "report"}
    if name == "test" and (set(data) != {"feature_id", "task_id", "criterion_id", "mandate_id"}
                           or not all(isinstance(v, str) and v for v in data.values())):
        raise ProtocolError("test requires exactly the four scope IDs")
    pre = core.continuity("verify_preflight", revision, session, target)
    kind = pre["check_kind"]
    receipt = {
        **target, "check_kind": kind, "check_target": pre["check_target"],
        "verification_basis": {
            k: pre[k] for k in ("feature_cycle", "task_digest", "criterion_digest", "outcome_digest",
                                "increment_digest") if k in pre
        },
    }
    if name == "write":
        if kind == "review":
            receipt["report"] = data.get("report")
        elif kind != "artifact-present" or "report" in data:
            raise ContinuityError("UNSUPPORTED_EVIDENCE_METHOD", "use the supported route for this check")
    return pre, receipt


def record_python_check(
    core: WorkflowService, root: Path, session: str, revision: int, data: dict[str, object],
    pre: dict[str, object], receipt: dict[str, object], check_binding: Callable[[], None],
) -> dict[str, object]:
    from .bounded_check import TestScope, observe

    if pre["check_kind"] != "python-unittest":
        raise ContinuityError("UNSUPPORTED_EVIDENCE_METHOD", "test supports only python-unittest")
    attempt = pre.get("direct_attempt")
    if type(attempt) is not int:
        raise ContinuityError("OBSERVATION_UNAVAILABLE", "report successful implementation first")
    if "reusable_evidence" in pre:
        return {**pre, "reused": True}
    observation = observe(TestScope(
        root, revision, str(pre["feature_id"]), str(pre["mandate_id"]), str(pre["task_id"]),
        str(pre["criterion_id"]), str(pre["check_target"]), attempt,
    ))
    check_binding()
    receipt["bounded_observation"] = observation
    receipt.update(exit_code=observation.exit_code, output_sha256=observation.output_sha256)
    result = core.continuity("verify", revision, session, receipt, compact=True)
    result["observed_test"] = {
        **data, "check_kind": pre["check_kind"], "check_target": pre["check_target"],
        "source": "CLI_PYTHON_OBSERVED", "direct_attempt": attempt,
        "python_inputs_sha256": observation.inputs, "output_sha256": observation.output_sha256,
        "exit_code": observation.exit_code, "evidence_status": "FAILED" if observation.exit_code else "VERIFIED",
    }
    return result


def _query(args: argparse.Namespace, operation: str) -> dict[str, object]:
    if args.client and args.root is not None:
        raise ContinuityError("INVALID_PROJECT", "host commands require the registered current root without --project")
    root = Path(args.root or ".").resolve(strict=True)
    identity = project_directory_id(root)
    thread = os.environ.get("CODEX_THREAD_ID")
    opencode = args.client == "opencode"

    def check_binding() -> None:
        if project_directory_id(root) != identity:
            raise ContinuityError("INVALID_PROJECT", "project directory changed")
        if args.client is not None:
            from .explicit_integration import ExplicitProvider

            if (Path.cwd().resolve(strict=True) != root
                    or ExplicitProvider(args.client).inspect(root).state != "CURRENT"):
                raise ContinuityError("INVALID_PROJECT", "check evospec doctor at the registered project root")
            if thread != os.environ.get("CODEX_THREAD_ID") or (opencode and thread is not None):
                raise ContinuityError("INVALID_SESSION", "host session changed or conflicts with client")

    if operation == "session_open":
        if args.client == "codex" or args.session is not None:
            raise ProtocolError("open a terminal or OpenCode session without an existing handle")
        check_binding()
        return {"session": {"handle": _handle(root, identity, uuid4().hex, opencode=opencode)}}
    handles = args.session or [None]
    if len(handles) != 1 or (args.client == "codex" and args.session is not None):
        raise ProtocolError("supply one handle only for terminal or OpenCode")
    if opencode and not args.session:
        raise ContinuityError("INVALID_SESSION", "use evospec --client opencode session open first")
    session = _session(root, identity, handles[0], opencode=opencode)
    core = WorkflowService.open(root)
    if args.client == "codex":
        session = codex_session(thread)
    revisions = args.revision or [None]
    revision: int | None = revisions[0]
    if len(revisions) != 1 or (revision is not None and revision < 0):
        raise ProtocolError("supply one nonnegative revision")

    def dispatch(op: str, data: dict[str, JsonValue], *, write: bool = False) -> dict[str, object]:
        if is_read_operation(op, data) == write:
            raise ProtocolError("unexpected command effect")
        if write:
            if revision is None:
                raise ProtocolError("writes require --revision")
            if args.client is None and (session == READ_SESSION or thread is not None):
                raise ContinuityError("INVALID_SESSION", "use --session locally or --client codex in Codex")
        if data.keys() & {"decision_observation", "shell_observation", "observed_message_id",
                          "terminal_receipt", "opencode_observed", "codex_elicitation", "threadId",
                          "_meta", "session_id", "direct_observation", "bounded_observation"}:
            raise ProtocolError("host metadata is not accepted")
        check_binding()
        if op == "verify":
            testing = args.command == "test"
            pre, receipt = verification_context(core, session, revision, dict(data), "test" if testing else "write")
            if testing:
                assert revision is not None
                return record_python_check(core, root, session, revision, dict(data), pre, receipt,
                                           check_binding)
            return core.continuity(op, revision, session, receipt, compact=True)
        return core.continuity(op, revision, session, dict(data), compact=True)

    if args.command == "verify":
        if args.preflight:
            if args.data or not (args.feature and args.task and args.criterion):
                raise ProtocolError("preflight requires Feature, --task and --criterion without --data")
        elif not args.data or args.feature is not None or args.task or args.criterion or args.mandate:
            raise ProtocolError("use --preflight with IDs or --data alone")
    if operation == "delegation":
        if args.propose or args.relay:
            if (not args.client or not args.json or args.data or len(args.propose or []) != 1
                    or args.relay and (len(args.relay) != 1 or revision is None)):
                raise ProtocolError("use one --propose with a registered client and --json, relay only at --revision")
            if revision is None:
                revision = cast(int, dispatch(operation, {"phase": "inspect"})["revision"])
            scope = args.propose[0]
            if not args.relay:
                return {"continuity": dispatch(operation, {"phase": "preview", "scope": scope})}
            check_binding()
            return {"continuity": core.continuity(
                operation, revision, session, {"phase": "apply", "scope": scope}, agent_relay=args.relay[0],
            )}
        if args.data and len(args.data) != 1:
            raise ProtocolError("supply at most one delegation request")
        request: dict[str, JsonValue] = read_data(args.data[0]) if args.data else {"phase": "inspect"}
        phase = request.get("phase")
        if "scope" in request:
            raise ProtocolError("use --propose for chat grants")
        if phase not in ("inspect", "preview", "apply", "activate"):
            raise ProtocolError("use inspect, preview, apply or activate")
        if phase != "inspect" and (not args.client or not args.json or revision is None):
            raise ProtocolError("delegation requests require a registered --client, --json and --revision")
        return {"continuity": dispatch(operation, request, write=phase in ("apply", "activate"))}
    if args.command in DATA_COMMANDS and args.data:
        if len(args.data) != 1 or getattr(args, "feature", None) is not None:
            raise ProtocolError("supply one --data object without a positional Feature")
        fields = read_data(args.data[0])
        new_correction = operation == "change" and "feature_id" not in fields and "task_title" in fields
        if operation != "specify" and not new_correction and not (operation == "resume" and not fields):
            if not isinstance(fields.get("feature_id"), str) or not fields["feature_id"]:
                raise ProtocolError("supply an exact feature_id")
        if operation == "tasks" and "task_title" not in fields:
            raise ProtocolError("append requires task_title")
        if operation == "resume":
            # Core journal recovery takes precedence over any task fields. Never silently
            # substitute publication recovery for a targeted task reconciliation.
            pending = dispatch("status", {"summary": True}).get("status") == "RECOVERY_REQUIRED"
            if pending != (not fields):
                raise ProtocolError("use {} only for pending publication, otherwise supply a Feature")
        write = True
        if operation == "implement":
            phase = fields.get("phase")
            if phase in ("queue", "preflight"):
                if fields.keys() - {"feature_id", "phase", "mandate_id"}:
                    raise ProtocolError("unexpected inspection fields")
                write = False
            elif phase not in ("start", "begin", "report") or fields.get("close_feature", False) is not False:
                raise ProtocolError("use start, begin or report without closure")
        return {"continuity": dispatch(operation, fields, write=write)}
    if operation == "upgrade_markdown":
        return {"continuity": dispatch(operation, {}, write=True)}
    if operation == "use" and args.feature is not None and revision is None:
        raise ProtocolError("selection requires --revision")

    payload: dict[str, JsonValue] = {}
    if operation == "status":
        payload["summary"] = True
    elif operation in CHAT_DECISIONS:
        confirm = args.auto or args.relay
        history = getattr(args, "history", False)
        if confirm and (not args.preview or not args.client or not args.json or len(confirm) != 1):
            raise ProtocolError("repeat one registered --preview with --json and the exact proposal ID")
        if history:
            if revision is None or args.preview or getattr(args, "discover", None):
                raise ProtocolError("use --history alone with --revision")
            return {"continuity": dispatch(operation, {"decision_phase": "history"})}
        if operation == "adopt" and not args.preview and not args.discover:
            raise ProtocolError("use --discover, --preview or --history")
        payload["decision_phase"] = "consult"
        if operation == "adopt" and args.discover:
            if len(args.discover) != 1:
                raise ProtocolError("supply one source selection")
            selection = read_data(args.discover[0])
            if set(selection) != {"sources"} or not isinstance(selection["sources"], list) or not selection["sources"]:
                raise ProtocolError("supply a nonempty sources list")
            payload = {"decision_phase": "discover", "adoption": selection}
        elif args.preview:
            if len(args.preview) != 1 or revision is None:
                raise ProtocolError("preview requires one proposal and --revision")
            payload = read_data(args.preview[0])
            if "decision_phase" in payload or "decision_observation" in payload:
                raise ProtocolError("preview cannot supply a phase or confirmation")
            if args.client and args.json:
                check_binding()
                return {"continuity": core.chat_decision(
                    operation, revision, session, dict(payload),
                    "auto" if args.auto else "manual" if args.relay else None, confirm[0] if confirm else None,
                )}
            if operation in ("policy", "discontinue"):
                raise ProtocolError("use a registered --client with --json")
            payload["decision_phase"] = "preview"
    elif operation in ("review", "tasks", "verify_preflight", "use"):
        if operation == "review":
            if args.approve_all or args.close:
                raise ProtocolError("--approve-all and --close require plain local terminal review")
            if args.relay and (len(args.relay) != 1 or not args.propose or revision is None):
                raise ProtocolError("relay one proposal with its exact --propose scope and --revision")
            if args.propose and (len(args.propose) != 1 or not args.client or not args.json
                                 or args.view or args.offset):
                raise ProtocolError("use one --propose with a registered client and --json, without paging")
            if len(args.reason or []) != int(args.propose == ["cancel"]):
                raise ProtocolError("supply one --reason only with --propose cancel")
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
            listing = dispatch("list", {"feature_selector": args.feature})
            if "status" in listing:
                if operation == "review" and args.propose:
                    raise ContinuityError(str(listing["status"]), "resolve project status before proposing a decision")
                return {"continuity": listing}
            selected = cast(dict[str, object], listing.get("selection") or {})
            if not selected or args.feature not in (selected["code"], selected["id"]):
                raise ContinuityError("FEATURE_REQUIRED", "specify an exact Feature code or ID")
            payload["feature_id"] = cast(str, selected["id"])
            revision = cast(int, listing["revision"])
        elif revision is not None and operation != "use":
            # The legacy tasks projection accepts an unpinned read. Pin its selection explicitly.
            status = dispatch("status", {"summary": True})
            if "status" in status or "feature" not in status:
                return {"continuity": status}
            payload["feature_id"] = cast(str, cast(dict[str, object], status["feature"])["id"])
    if operation == "review" and args.relay:
        from .chat_review import relay_action

        scope = args.propose[0]
        action = relay_action(scope)
        if args.reason:
            payload["reason"] = args.reason[0]
        check_binding()
        result = core.continuity(action, revision, session, {**payload, "scope": scope},
                                 agent_relay=args.relay[0], compact=True)
        if "discontinuation" in result:
            stop = cast(dict[str, object], result["discontinuation"])
            return {"continuity": {"revision": result["revision"], "feature_id": stop["feature_id"],
                                   "status": stop["outcome"], "receipt": {
                                       "source": stop["source"], "client": args.client, "action": action,
                                       "proposal_id": args.relay[0], "reason": stop["reason"]}}}
        if "feature" not in result:
            return {"continuity": result}
        feature = cast(dict[str, object], result["feature"])
        return {"continuity": {
            "revision": result["revision"], "feature_id": feature["id"], "status": feature["status"],
            "human_readiness": feature["human_readiness"], "close_readiness": feature["close_readiness"],
            "receipt": {"source": "AGENT_RELAYED", "client": args.client, "action": action,
                        "proposal_id": args.relay[0]},
        }}
    result = dispatch(operation, payload, write=operation == "use" and bool(payload))
    if operation == "review" and args.propose and "review_feature" in result:
        from .chat_review import proposal

        assert revision is not None
        feature = cast(dict[str, object], result["review_feature"])
        scope = args.propose[0]
        if scope == "close":
            active = cast(dict[str, object] | None, dispatch("use", {}).get("feature"))
            if not active or active["id"] != feature["id"]:
                raise ContinuityError("FEATURE_REQUIRED", "closure requires the active Feature")
        preview = proposal(root, identity, session, revision, feature, scope, (args.reason or [None])[0])
        return {"continuity": {"revision": revision, "proposal": preview}}
    if operation == "use" and not payload and revision is not None and result.get("revision") != revision:
        raise ContinuityError("STALE_REVISION", "inspect the current selection again")
    return {"continuity": result}


def _render(body: dict[str, object], output: TextIO) -> None:
    if "session" in body:
        print(cast(dict[str, object], body["session"])["handle"], file=output)
        return
    view = cast(dict[str, object], body["continuity"])
    print("Revision:", view.get("revision", "-"), file=output)
    if "delegation" in view and ("feature" in view or "review_feature" in view):
        print("Delegation", _show(view["delegation"]), file=output)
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
    elif view.get("feature") is not None:
        feature = cast(dict[str, object], view["feature"])
        print("Feature", feature["code"], _show(feature["title"]), feature["status"], file=output)
        for task in cast(list[dict[str, object]], feature.get("tasks", [])):
            print(task["id"], task["status"], _show(task["title"]), file=output)
        if "work_omitted" in feature:
            print("Detail pages:", _show(feature["work_omitted"]), file=output)
        for field in ("mandate", "criteria"):
            if feature.get(field):
                print(field, _show(feature[field]), file=output)
        print("Next:", _show(view.get("next_action")), file=output)
    else:
        for key, value in view.items():
            if key != "revision":
                print(key, _show(value), file=output)

    for field in ("receipt", "observed_test"):
        if "feature" in view and field in view:
            print(field, _show(view[field]), file=output)


def run(args: argparse.Namespace, output: TextIO) -> int:
    command = str(args.command)
    operation = {
        "session": "session_open", "note": "working_note", "upgrade-docs": "upgrade_markdown",
        "test": "verify",
    }.get(command, command)
    if command == "verify" and args.preflight:
        operation = "verify_preflight"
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
        if command == "review" and args.relay and args.propose:
            operation = "complete" if args.propose == ["close"] else "review_decision"
        print(json.dumps({"schema_version": 1, "operation": operation, **body}, ensure_ascii=False), file=output)
    elif "error" in body:
        failure = cast(dict[str, object], body["error"])
        print("ERROR", failure["code"], _show(failure["detail"]), file=output)
    else:
        _render(body, output)
    return 2 if "error" in body else 0
