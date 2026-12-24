"""Codex tool boundaries. WorkflowService is the only workflow implementation."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import os
from pathlib import Path
from typing import cast
from uuid import UUID, uuid4

from .agent_protocol_schema import ProtocolError, parse_continuity_request
from .codex_integration import CodexIntegrationProvider, Transport
from .continuity import is_read_operation
from .continuity_status import completion_continuity_result
from .domain import ContinuityError
from .opencode_integration import _redirected, project_directory_id
from .persistence import JsonValue
from .workflow import WorkflowService

_Form = Callable[[str, dict[str, object], bool], dict[str, object]]
_PREVIEW = ("adopt", "clarify", "constitution", "stack")
_OPERATIONS = {
    "read": ("status", "list", "review", "tasks", "use", "implement", "verify_preflight", *_PREVIEW),
    "write": ("specify", "use", "plan", "tasks", "change", "implement", "resume", "converge",
              "upgrade_markdown", "verify"),
    "decide": (*_PREVIEW, "review_decision", "complete", "verify", "discontinue", "approval_policy"),
}
_DESCRIPTIONS = {
    "read": "Inspect EvoSpec. Start with status. Use review for detail, decision_phase preview for proposals.",
    "write": "Apply a revision-bound EvoSpec change. Verify only a Core artifact or submit a review report.",
    "decide": "Ask the user via a native form about an exact proposal, report, test receipt or Feature completion.",
}


def tool_definitions() -> list[dict[str, object]]:
    return [{
        "name": name,
        "description": _DESCRIPTIONS[name],
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["operation"] if name == "read" else ["operation", "expected_revision"],
            "properties": {
                "operation": {"type": "string", "enum": operations},
                "expected_revision": {"type": "integer", "minimum": 0},
                "data": {"type": "object", "description": "EvoSpec operation fields. Never pass host metadata."},
            },
        },
        "annotations": {"readOnlyHint": name == "read", "destructiveHint": name != "read", "openWorldHint": False},
    } for name, operations in _OPERATIONS.items()]


def codex_projection(result: dict[str, object], *, direct: bool = False, universal: bool = False) -> dict[str, object]:
    """Translate only generated host hints. Preserve all user-authored fields verbatim."""
    action = result.get("next_action")
    review = "evospec direct read review" if direct else "read (review)"
    if universal:
        review = "evospec --client codex review FEATURE --json"
    if isinstance(action, str) and action.startswith("Use /evospec."):
        if direct and "/evospec.complete" in action:
            result["next_action"] = "Completion pending. Use a trusted confirmation channel to finish this Feature."
        elif direct and "/evospec.review" in action:
            result["next_action"] = f"Inspect reports with {review}. Confirm through a trusted host."
        else:
            result["next_action"] = action.replace("/evospec.review", review).replace(
                "/evospec.complete", "decide (complete)",
            )
    for key in ("feature", "review_feature"):
        feature = result.get(key)
        if isinstance(feature, dict) and isinstance(readiness := feature.get("close_readiness"), dict):
            blockers = readiness.get("blockers")
            if isinstance(blockers, list):
                readiness["blockers"] = [
                    b.replace("/evospec.review", review) if isinstance(b, str) else b for b in blockers
                ]
    return result


def _session(meta: JsonValue) -> str:
    thread = meta.get("threadId") if isinstance(meta, dict) else None
    try:
        if isinstance(thread, str) and str(UUID(thread)) == thread:
            return "codex:" + thread
    except ValueError:
        pass
    raise ContinuityError("INVALID_SESSION", "native Codex thread metadata required")


def _object(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        raise ProtocolError("expected an object in the current workflow projection")
    return cast(dict[str, object], value)


def _only(data: dict[str, object], *keys: str) -> None:
    if set(data) - set(keys):
        raise ProtocolError("unexpected data fields for this tool")


def verification_context(
    core: WorkflowService, session: str, revision: int | None, data: dict[str, object], name: str,
) -> tuple[dict[str, object], dict[str, object]]:
    # Never import a model-supplied exit code, digest or shell observation.
    _only(data, "feature_id", "criterion_id", "task_id", "mandate_id", "report")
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


@dataclass(frozen=True)
class Project:
    root: Path
    directory_id: tuple[int, int]
    transport: Transport = "mcp"

    def _at_root(self) -> bool:
        cwd = Path.cwd()
        if os.name != "nt" or str(cwd) == str(self.root):
            return cwd == self.root
        # Windows can inherit an 8.3 spelling of TEMP. Never follow a junction to the pinned root.
        return (not any(_redirected(p.lstat()) for p in (cwd, *cwd.parents))
                and cwd.resolve(strict=True) == self.root and cwd.samefile(self.root))

    def check(self) -> None:
        if (not self._at_root() or project_directory_id(self.root) != self.directory_id
                or CodexIntegrationProvider(self.transport).inspect(self.root).state != "CURRENT"):
            raise ContinuityError("INVALID_PROJECT", "start Codex at the integrated root and check evospec doctor")

    def shell(
        self, name: str, operation: str, revision: int | None, data: dict[str, JsonValue],
        *, thread: str | None, legacy: bool = False,
    ) -> dict[str, object]:
        """Both shell syntaxes share one checked dispatch. Only generated guidance differs."""
        if self.transport != "direct":
            raise ProtocolError("a shell request requires the registered shell transport")
        result = self.call({
            "name": name, "_meta": {"threadId": thread},
            "arguments": {"operation": operation, "expected_revision": revision, "data": data},
        })
        return codex_projection(result, direct=True, universal=not legacy)

    def call(self, params: dict[str, JsonValue], form: _Form | None = None) -> dict[str, object]:
        name = params.get("name")
        args = params.get("arguments")
        test = self.transport == "direct" and name == "test"
        if not isinstance(name, str) or (not test and name not in _OPERATIONS) or not isinstance(args, dict):
            raise ProtocolError("unknown tool or missing arguments")
        if set(args) - {"operation", "expected_revision", "data"}:
            raise ProtocolError("only operation, expected_revision and data are tool arguments")
        session = _session(params.get("_meta"))
        operation, revision, _, fields = parse_continuity_request({
            "action": "continuity", "session_id": session, **args,
        })
        data: dict[str, object] = dict(fields)
        direct_note = self.transport == "direct" and name == "write" and operation == "working_note"
        if test and operation != "verify":
            raise ProtocolError("test only supports verify")
        if not test and not direct_note and (operation not in _OPERATIONS[name] or (name == "read") != is_read_operation(operation, data)):
            raise ProtocolError("operation or phase not allowed through this tool")
        if name != "read" and revision is None:
            raise ProtocolError("a write requires an exact expected_revision")
        self.check()
        if self.transport == "direct":
            # A shell environment identifies work for continuity, never a human decision.
            if data.keys() & {
                "session_id", "threadId", "_meta", "root", "codex_elicitation", "opencode_observed",
                "decision_observation", "observed_message_id", "verdict_message_id", "shell_observation",
            }:
                raise ProtocolError("Direct does not accept host metadata")
            if name == "decide" or (operation == "implement" and data.get("close_feature") is True):
                raise ContinuityError(
                    "CONFIRMATION_REQUIRED",
                    "Pending. Direct recorded nothing. Use a trusted confirmation channel in Codex MCP or OpenCode.",
                )
        core = WorkflowService.open(self.root)
        if operation == "verify":
            return self._verify(core, session, revision, data, name, form)
        if name == "decide":
            if form is None:
                raise ProtocolError("missing confirmation channel")
            return self._decide(core, session, revision, operation, data, form)
        return core.continuity(operation, revision, session, data, compact=True)

    def _verify(
        self, core: WorkflowService, session: str, revision: int | None,
        data: dict[str, object], name: str, form: _Form | None,
    ) -> dict[str, object]:
        pre, receipt = verification_context(core, session, revision, data, name)
        kind = pre["check_kind"]
        if name == "test":
            from .bounded_check import TestScope, observe

            if kind != "python-unittest":
                raise ContinuityError("UNSUPPORTED_EVIDENCE_METHOD", "test supports only python-unittest")
            attempt = pre.get("direct_attempt")
            if type(attempt) is not int:
                raise ContinuityError("OBSERVATION_UNAVAILABLE", "report successful implementation first")
            if "reusable_evidence" in pre:
                return {**pre, "reused": True}
            assert revision is not None
            observation = observe(TestScope(
                self.root, revision, str(pre["feature_id"]), str(pre["mandate_id"]), str(pre["task_id"]),
                str(pre["criterion_id"]), str(pre["check_target"]), attempt,
            ))
            self.check()
            receipt.update(direct_observation=observation, exit_code=observation.exit_code,
                           output_sha256=observation.output_sha256)
            result = core.continuity("verify", revision, session, receipt, compact=True)
            result["observed_test"] = {
                **data, "check_kind": kind, "check_target": pre["check_target"],
                "source": "CODEX_DIRECT_OBSERVED", "direct_attempt": attempt,
                "python_inputs_sha256": observation.inputs, "output_sha256": observation.output_sha256,
                "exit_code": observation.exit_code, "evidence_status": "FAILED" if observation.exit_code else "VERIFIED",
            }
            return result
        elif (kind in ("python-unittest", "node-test") and name == "decide"
              and form is not None and "report" not in data):
            # Only the host form can supply the two result fields. Core labels these unattested.
            answer = form("Record a manually supplied test result (unattested)", pre, True)
            receipt.update(exit_code=answer["exit_code"], output_sha256=answer["output_sha256"])
            self.check()
        elif name != "write":
            raise ContinuityError("UNSUPPORTED_EVIDENCE_METHOD", "use the supported route for this check")
        return core.continuity("verify", revision, session, receipt, compact=True)

    def _decide(
        self, core: WorkflowService, session: str, revision: int | None, operation: str,
        data: dict[str, object], form: _Form,
    ) -> dict[str, object]:
        if operation in _PREVIEW:
            if data.get("decision_phase") != "apply" or "decision_observation" in data:
                raise ProtocolError("request apply without attribution, or preview with read")
            preview = core.continuity(operation, revision, session, {**data, "decision_phase": "preview"})
            if preview.get("constitution_changed") is False or preview.get("stack_changed") is False:
                return preview
            proposal = _object(preview.get("decision_proposal"))
            answer = form("Approve " + operation, {"proposal": proposal, "requested": data}, False)
            data["decision_observation"] = {"binding": proposal["binding"], "message_id": answer["id"]}
        else:
            status = core.continuity("status", None, session)
            if status.get("revision") != revision or status.get("selected_feature_id") != data.get("feature_id"):
                raise ContinuityError("STALE_REVISION", "read the current Feature and revision first")
            feature = _object(status.get("selected_feature"))
            subject = _object(completion_continuity_result(status).get("feature"))
            change = {"feature_id": feature["id"], "basis_digest": subject["basis_digest"]}
            if subject["mandate_id"] is not None:
                change["mandate_id"] = subject["mandate_id"]
            if operation == "approval_policy":
                _only(data, "feature_id", "version", "mode")
                from .domain import POLICY_MODES

                current = _object(status.get("approval_policy") or {"version": 1, "mode": "STANDARD"})
                if (type(data.get("version")) is not int or data["version"] != 1
                        or data.get("mode") not in POLICY_MODES or data["mode"] == current["mode"]):
                    raise ProtocolError("select a different v1 project policy")
                change.pop("mandate_id", None)
                change.update(mode=data["mode"], version=1)
                answer = form("Change working notes policy for ALL Features in this project",
                              {"current": current, "requested": change, "revision": revision,
                               "effect": "STANDARD single notes, GROUPED up to eight, EXPLICIT protected clarify only. "
                                         "Protected decisions always require confirmation."}, False)
            elif operation == "discontinue":
                _only(data, "feature_id", "outcome", "reason")
                reason = data.get("reason")
                if (feature["status"] != "OPEN" or feature["paused"] or status.get("execution")
                        or data.get("outcome") not in ("CANCELED", "NO_GO")
                        or not isinstance(reason, str) or not reason.strip() or not reason.isprintable()
                        or len(reason.encode("utf-8")) > 1024):
                    raise ProtocolError("select active open work, resolve effects and give an outcome and reason")
                change.pop("mandate_id", None)
                change.update(outcome=data["outcome"], reason=reason.strip())
                answer = form("Permanently discontinue this Feature without acceptance or delivery",
                              {"feature": subject, "revision": revision, "decision": change}, False)
            elif operation == "review_decision":
                _only(data, "feature_id", "evidence_ref", "decision")
                reports = cast(list[dict[str, object]], feature["pending_review_decisions"])
                item = next((r for r in reports if r["evidence_ref"] == data.get("evidence_ref")), None)
                verdict = data.get("decision")
                if item is None or verdict not in ("ACCEPTED", "REJECTED"):
                    raise ProtocolError("choose an exact pending evidence_ref and ACCEPTED or REJECTED")
                change["decisions"] = [{
                    "criterion_id": item["criterion_id"], "evidence_ref": item["evidence_ref"], "decision": verdict,
                }]
                answer = form("Record review verdict " + str(verdict), {"feature": subject, "report": item}, False)
            else:
                _only(data, "feature_id")
                readiness = _object(subject["close_readiness"])
                if (subject["status"] != "OPEN" or subject["reviews_observed"] is not True
                        or readiness["status"] not in ("READY", "ACCEPTANCE_REQUIRED", "ACCEPTANCE_STALE")):
                    raise ContinuityError("CLOSE_BLOCKED", "inspect current completion blockers with review")
                acceptance = _object(subject["acceptance"] or {})
                record = acceptance.get("status") != "CURRENT"
                change.update(record_acceptance=record, acceptance_id="D-" + uuid4().hex if record else acceptance["id"])
                scope = {"feature": subject, "outcome": feature["outcome"], "revision": revision,
                         "criteria": [row["description"] for row in cast(list[dict[str, object]], feature["criteria"])],
                         "tasks": [row["title"] for row in cast(list[dict[str, object]], feature["tasks"])]}
                answer = form("Accept and close the entire Feature" if record else "Close the accepted Feature",
                              scope, False)
            data = change
        # No lock is held across user input. Core rechecks revision and document binding under the lock.
        self.check()
        return core.continuity(operation, revision, session, data, codex_elicitation=str(answer["id"]), compact=True)
