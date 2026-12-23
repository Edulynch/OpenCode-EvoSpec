"""Model-free MCP probes. Form responses here are synthetic, never human evidence."""

from __future__ import annotations

from contextlib import chdir
from io import BytesIO
import json
import os
from pathlib import Path
import shutil
import subprocess
import tomllib
from typing import Any
import unittest
from unittest.mock import patch
from uuid import uuid4

from evospec.agent_protocol import execute as protocol
from evospec.codex_integration import CONFIG, SKILL, CodexIntegrationProvider
from evospec.codex_mcp import Server
from evospec.codex_tools import Project
from evospec.domain import ContinuityError
from evospec.opencode_integration import (
    IntegrationRegistry, OpenCodeIntegrationProvider, _agent_command, project_directory_id,
)
from evospec.workflow import WorkflowService
from tests._tempdir import TemporaryDirectory, private_fixture_home
from tests.test_adoption import _draft
from tests.test_codex_integration import snapshot
from tests.test_continuity import constitution_request

_THREAD = "00000000-0000-4000-8000-000000000001"
_OTHER = "00000000-0000-4000-8000-000000000002"
_SPEC = {
    "title": "Export report", "outcome": "Download the export.",
    "criteria": [{"description": "Document the export", "check_kind": "review", "check_target": "README.md"}],
    "tasks": [{"title": "Explain the export", "criteria": [0]}],
}
_ACCEPT = {"action": "accept", "content": {"confirm": True}}


def packet(**fields: object) -> bytes:
    return (json.dumps({"jsonrpc": "2.0", **fields}) + "\n").encode()


def handshake(forms: bool = True) -> bytes:
    return packet(id=1, method="initialize", params={
        "protocolVersion": "2025-06-18", "capabilities": {"elicitation": {"form": {}}} if forms else {},
        "clientInfo": {"name": "fixture", "version": "1"},
    }) + packet(method="notifications/initialized")


def request(name: str, operation: str, revision: int | None, data: dict[str, Any],
            thread: str | None = _THREAD, **extra: object) -> bytes:
    args = {"operation": operation, "data": data, **extra}
    if revision is not None:
        args["expected_revision"] = revision
    return packet(id=2, method="tools/call", params={"name": name, "arguments": args, "_meta": {"threadId": thread}})


class CodexMcpTests(unittest.TestCase):
    def setUp(self) -> None:
        base = Path(self.enterContext(TemporaryDirectory())).resolve()
        home = private_fixture_home(base)
        self.enterContext(patch.dict(os.environ, HOME=str(home), USERPROFILE=str(home), LOCALAPPDATA=str(home),
                                     CODEX_HOME=str(home / ".codex")))
        self.root = base / "fixture Ω"
        self.root.mkdir()
        self.registry = IntegrationRegistry((OpenCodeIntegrationProvider(), CodexIntegrationProvider()))
        for name in ("opencode", "codex"):
            self.assertFalse(self.registry.integrate(self.root, name, dry_run=False, remove=False).conflicts)
        self.project = Project(self.root, project_directory_id(self.root))
        self.enterContext(chdir(self.root))
        self.core = WorkflowService.open(self.root)
        self.ledger = self.root / ".evospec/continuity.json"

    def rpc(self, raw: bytes) -> list[dict[str, Any]]:
        out = BytesIO()
        Server(self.project, BytesIO(raw), out).serve()
        return [json.loads(line) for line in out.getvalue().splitlines()]

    def call(self, tool: str, op: str, revision: int | None = None, *, data: dict[str, Any] | None = None,
             error: str = "", thread: str | None = _THREAD, forms: bool = True,
             answer: dict[str, Any] | None = None, extra: dict[str, Any] | None = None) -> dict[str, Any]:
        raw = handshake(forms) + request(tool, op, revision, data or {}, thread, **(extra or {}))
        token = uuid4()
        if answer is not None:
            raw += packet(id="codex-elicitation:" + token.hex, result=answer)
        with patch("evospec.codex_mcp.uuid4", return_value=token):
            replies = self.rpc(raw)
        response = replies[-1]
        self.assertEqual(response["id"], 2, replies)
        payload = response["result"]
        body = json.loads(payload["content"][0]["text"])
        self.assertEqual(payload["isError"], bool(error), body)
        if error:
            self.assertEqual(body["error"]["code"], error, body)
            return body
        return body["continuity"]

    def test_initialize_list_ping_malformed_and_disallowed_rpc(self) -> None:
        before = snapshot(self.root)
        replies = self.rpc(
            packet(id=0, method="tools/list") + handshake() + packet(id=2, method="tools/list")
            + packet(id=3, method="ping") + packet(id=4, method="bad")
            + b'{"method":"ping","method":"tools/call"}\n\xff\n' + b"x" * 1048577 + b"\n"
            + packet(id=5, method="ping")
        )
        self.assertEqual(replies[0]["error"]["code"], -32600)
        self.assertEqual(replies[1]["result"]["protocolVersion"], "2025-06-18")
        tools = replies[2]["result"]["tools"]
        self.assertEqual({t["name"]: t["annotations"]["readOnlyHint"] for t in tools},
                         {"read": True, "write": False, "decide": False})
        self.assertEqual([row["error"]["code"] for row in replies[4:-1]], [-32601, -32700, -32700, -32700])
        self.assertEqual(replies[-1]["result"], {})
        self.assertEqual(snapshot(self.root), before)

    def test_read_only_classification_rejects_effectful_variants_before_access(self) -> None:
        before = snapshot(self.root)
        for op, data in (
            ("implement", {"phase": "begin"}), ("implement", {"task_id": "T-1"}),
            ("tasks", {"task_title": "side effect"}), ("use", {"feature_id": "F-1"}),
            ("clarify", {}), ("adopt", {"decision_phase": "apply"}),
            ("constitution", {"decision_phase": "apply"}), ("stack", {"decision_phase": "apply"}),
            ("specify", _SPEC), ("verify", {}), ("complete", {}), ("resume", {}),
        ):
            self.call("read", op, 0, data=data, error="INVALID_REQUEST")
        self.assertEqual(self.call("read", "list")["revision"], 0)
        self.call("read", "status", error="CONTINUITY_NOT_INITIALIZED")
        self.assertEqual(snapshot(self.root), before)

    def test_only_native_identity_and_revision_may_reach_core(self) -> None:
        for bad in (None, "", "session", " " + _THREAD, _THREAD * 2):
            self.call("write", "specify", 0, data=_SPEC, thread=bad, error="INVALID_SESSION")
        for field in ("session_id", "_meta", "root", "threadId", "action", "opencode_observed", "codex_elicitation"):
            self.call("write", "specify", 0, data=_SPEC, extra={field: _THREAD}, error="INVALID_REQUEST")
        for invalid in (None, True, 1.2, -1, "0"):
            self.call("write", "specify", data=_SPEC, extra={"expected_revision": invalid}, error="INVALID_REQUEST")
        for op in ("accept", "close", "complete", "review_decision", "clarify", "shell", "status"):
            self.call("write", op, 0, error="INVALID_REQUEST")
        self.assertFalse(self.ledger.exists())
        state = self.call("write", "specify", 0, data=_SPEC)
        self.assertEqual(state["revision"], 1)
        before = snapshot(self.root)
        self.call("write", "specify", 0, data=_SPEC, thread=_OTHER, error="STALE_REVISION")
        self.assertEqual(snapshot(self.root), before)

    @unittest.skipUnless(os.name == "nt", "Windows short names only")
    def test_stdio_accepts_short_spelling_of_the_same_physical_root(self) -> None:
        import ctypes

        buf = ctypes.create_unicode_buffer(32768)
        size = ctypes.windll.kernel32.GetShortPathNameW(str(self.root), buf, len(buf))
        self.assertTrue(0 < size < len(buf))
        alias = Path(buf.value)
        if alias == self.root:
            self.skipTest("8.3 name creation disabled on this volume")
        self.assertTrue(alias.samefile(self.root))
        before = snapshot(self.root)
        server = tomllib.loads((self.root / CONFIG).read_text(encoding="utf8"))["mcp_servers"]["evospec"]
        result = subprocess.run([server["command"], *server["args"]], cwd=alias, capture_output=True,
                                input=handshake() + request("read", "list", None, {}), timeout=20, check=True)
        record = json.loads(json.loads(result.stdout.splitlines()[-1])["result"]["content"][0]["text"])
        self.assertEqual(record["continuity"]["revision"], 0)
        self.assertEqual(snapshot(self.root), before)

    def test_redirected_ancestor_cannot_substitute_for_a_short_name(self) -> None:
        link = self.root.parent / "redirected"
        try:
            link.symlink_to(self.root.parent, target_is_directory=True)
        except OSError:
            self.skipTest("directory links unavailable on host")
        try:
            redirected = link / self.root.name
            self.assertTrue(redirected.samefile(self.root))
            with patch.object(Path, "cwd", return_value=redirected), self.assertRaises(ContinuityError):
                self.project.check()
        finally:
            link.unlink()

    def test_stdio_binding_crosses_hosts_and_rejects_copies_or_removed_resources(self) -> None:
        with self.assertRaises(ContinuityError):
            Project(self.root, (0, 0)).check()
        server = tomllib.loads((self.root / CONFIG).read_text(encoding="utf8"))["mcp_servers"]["evospec"]
        command = [server["command"], *server["args"]]
        shadow = self.root / "evospec"
        shadow.mkdir()
        (shadow / "__init__.py").write_bytes(b"raise RuntimeError('shadow package')")
        raw = handshake() + request("write", "specify", 0, _SPEC)
        result = subprocess.run(command, input=raw, capture_output=True, timeout=20, check=True)
        record = json.loads(json.loads(result.stdout.splitlines()[-1])["result"]["content"][0]["text"])
        fid = record["continuity"]["feature"]["id"]
        envelope = {"action": "continuity", "session_id": "opencode-fixture", "operation": "status"}
        check = subprocess.run(_agent_command(), input=json.dumps(envelope).encode(), timeout=20,
                               capture_output=True, check=True)
        self.assertEqual(json.loads(check.stdout)["continuity"]["selected_feature"]["id"], fid)
        response = json.loads(protocol(self.root, json.dumps({
            **envelope, "operation": "plan", "expected_revision": 1,
            "data": {"feature_id": fid, "plan": "Shared implementation plan."},
        })))
        self.assertEqual(response["continuity"]["revision"], 2)
        self.assertEqual(self.call("read", "status")["revision"], 2)
        other = self.root.parent / "copied"
        shutil.copytree(self.root, other)
        for wrong in (other, self.root.parent):
            self.assertEqual(subprocess.run(command, cwd=wrong, input=raw, capture_output=True, timeout=20).returncode, 2)
        self.assertFalse(self.registry.integrate(self.root, "codex", dry_run=False, remove=True).conflicts)
        self.call("read", "status", error="INVALID_PROJECT")
        self.assertEqual(subprocess.run(command, input=raw, capture_output=True, timeout=20).returncode, 2)
        self.assertEqual(json.loads(protocol(self.root, json.dumps(envelope)))["continuity"]["revision"], 2)

    def test_project_policy_requires_a_fresh_owner_form(self) -> None:
        fid = self.call("write", "specify", 0, data=_SPEC)["feature"]["id"]
        args = {"feature_id": fid, "mode": "EXPLICIT", "version": 1}
        before = snapshot(self.root)
        self.call("decide", "approval_policy", 1, data=args, forms=False, error="CONFIRMATION_REQUIRED")
        self.call("decide", "approval_policy", 1, data=args, answer={"action": "decline"}, error="CONFIRMATION_DECLINED")
        self.call("decide", "approval_policy", 1, data={**args, "version": True}, error="INVALID_REQUEST")
        self.assertEqual(snapshot(self.root), before)
        result = self.call("decide", "approval_policy", 1, data=args, answer=_ACCEPT)
        self.assertEqual(result["approval_policy"]["source"], "CODEX_MCP_ELICITATION")
        self.call("decide", "approval_policy", 1, data={**args, "mode": "STANDARD"}, error="STALE_REVISION")
        self.call("decide", "complete", 2, data={"feature_id": fid}, error="CLOSE_BLOCKED")

        self.call("decide", "clarify", 2, data={
            "feature_id": fid, "decision_phase": "apply", "question": "Format?", "decision": "CSV",
        }, answer=_ACCEPT)
        entry = json.loads(self.ledger.read_bytes())["decision_admissions"][-1]
        self.assertEqual(entry["source"], "CODEX_MCP_ELICITATION")

    def test_discontinue_requires_current_form_and_leaves_delivery_unaccepted(self) -> None:
        feature = self.call("write", "specify", 0, data=_SPEC)["feature"]
        fid = feature["id"]
        args = {"feature_id": fid, "outcome": "CANCELED", "reason": "No longer needed"}
        before = snapshot(self.root)
        self.call("decide", "discontinue", 1, data=args, forms=False, error="CONFIRMATION_REQUIRED")
        self.call("decide", "discontinue", 1, data=args, answer={"action": "decline"}, error="CONFIRMATION_DECLINED")
        self.call("decide", "discontinue", 0, data=args, error="STALE_REVISION")
        self.call("decide", "discontinue", 1, data={**args, "reason": ""}, error="INVALID_REQUEST")
        self.assertEqual(snapshot(self.root), before)
        result = self.call("decide", "discontinue", 1, data=args, answer=_ACCEPT)
        self.assertEqual(result["discontinuation"]["source"], "CODEX_MCP_ELICITATION")
        self.assertEqual(result["discontinuation"]["reason"], args["reason"])
        status = self.call("read", "status")["feature"]
        self.assertEqual(status["status"], "CANCELED")
        self.assertEqual(status["technical_readiness"]["next_action"], "NONE")
        self.call("decide", "complete", 2, data={"feature_id": fid}, error="CLOSE_BLOCKED")
        self.assertIn("Canceled", (self.root / "specs/README.md").read_text(encoding="utf-8"))

    def test_clarification_rejects_forgery_refusal_missing_form_and_replay(self) -> None:
        feature = self.call("write", "specify", 0, data=_SPEC)["feature"]
        args = {"feature_id": feature["id"], "decision_phase": "apply", "question": "What format?", "decision": "CSV"}
        before = snapshot(self.root)
        self.call("decide", "clarify", 1, data={**args, "decision_observation": {}}, error="INVALID_REQUEST")
        self.call("decide", "clarify", 1, data=args, forms=False, error="CONFIRMATION_REQUIRED")
        for bad in ({"action": "decline"}, {"action": "cancel"}, {"action": "accept", "content": {"confirm": 1}},
                    {"action": "accept", "content": {"confirm": True, "id": "fake"}}):
            self.call("decide", "clarify", 1, data=args, answer=bad, error="CONFIRMATION_DECLINED")
        for tail in (packet(id="wrong", result=_ACCEPT), packet(method="notifications/cancelled", params={"requestId": 2})):
            results = self.rpc(handshake() + request("decide", "clarify", 1, args) + tail)
            self.assertTrue(results[-1]["result"]["isError"])
        self.assertEqual(snapshot(self.root), before)
        reply = self.call("decide", "clarify", 1, data=args, answer=_ACCEPT)
        self.assertEqual(reply["revision"], 2)
        entry = json.loads(self.ledger.read_bytes())["decision_admissions"][-1]
        self.assertEqual(entry["source"], "CODEX_MCP_ELICITATION")
        self.assertEqual(entry["session_id"], "codex:" + _THREAD)
        self.assertTrue(entry["message_id"].startswith("codex-elicitation:"))
        self.assertEqual(self.core.continuity("status", None, "opencode")["revision"], 2)
        self.call("decide", "clarify", 1, data=args, error="STALE_REVISION")
        with self.assertRaises(ContinuityError):
            self.core.continuity("clarify", 2, "other", dict(args), codex_elicitation=entry["message_id"])
        with self.assertRaises(ContinuityError):
            self.core.continuity("verify", 2, "codex:" + _THREAD, {}, codex_elicitation=entry["message_id"])

    def test_approval_cannot_cross_a_revision_or_modified_binding(self) -> None:
        feature = self.call("write", "specify", 0, data=_SPEC)["feature"]
        args = {"feature_id": feature["id"], "decision_phase": "apply", "question": "What format?", "decision": "CSV"}

        def change_plan(*args: object) -> dict[str, object]:
            self.core.continuity("plan", 1, "other", {"feature_id": feature["id"], "plan": "Other plan."})
            return {"id": "codex-elicitation:" + uuid4().hex}

        with patch.object(Server, "_form", side_effect=change_plan):
            self.call("decide", "clarify", 1, data=args, error="STALE_REVISION")
        self.assertEqual(self.call("read", "status")["revision"], 2)
        with patch.object(Server, "_form", side_effect=lambda *args: (
            (self.root / SKILL).write_bytes(b"# edited") and {"id": "codex-elicitation:" + uuid4().hex}
        )):
            self.call("decide", "clarify", 2, data=args, error="INVALID_PROJECT")
        self.assertEqual(self.core.continuity("status", None, "other")["revision"], 2)

    def test_constitution_and_stack_use_the_same_governance(self) -> None:
        draft = {"decision_phase": "apply", "constitution_markdown": constitution_request()["constitution_markdown"]}
        self.call("decide", "constitution", 0, data=draft, answer=_ACCEPT)
        current = self.core.continuity("constitution", None, "other", {"decision_phase": "consult"})
        self.assertEqual(current["revision"], 1)
        constitution: Any = current["constitution"]
        unchanged = self.call("decide", "constitution", 1, forms=False,
                              data={**draft, "supersedes": constitution["id"]})
        self.assertFalse(unchanged["constitution_changed"])
        stack = self.call("read", "stack")
        payload = {"decision_phase": "apply", "stack_markdown": "# Technology\n\nUse the standard library.\n",
                   "stack_basis": stack["stack_basis"]}
        self.call("decide", "stack", 1, data=payload, thread=_OTHER, error="STALE_STACK")
        self.call("decide", "stack", 1, data=payload, answer=_ACCEPT)
        self.assertEqual(self.core.continuity("stack", None, "other")["stack_markdown"], payload["stack_markdown"])
        current_basis = self.call("read", "stack")["stack_basis"]
        unchanged = self.call("decide", "stack", 2, data={**payload, "stack_basis": current_basis}, forms=False)
        self.assertFalse(unchanged["stack_changed"])
        self.assertEqual(unchanged["revision"], 2)

    def test_approved_adoption_reads_only_selected_sources(self) -> None:
        (self.root / "guide.md").write_bytes(b"# Project guidance\n")
        proposal = _draft(self.root, ["guide.md"])
        self.call("decide", "adopt", 0, data={**proposal, "decision_phase": "apply"}, answer=_ACCEPT)
        self.assertEqual(self.core.continuity("adopt", 1, "other", {"decision_phase": "history"})["revision"], 1)
        self.assertEqual((self.root / "guide.md").read_bytes(), b"# Project guidance\n")

    def begin_and_report(self, spec: dict[str, Any]) -> dict[str, str]:
        feature = self.call("write", "specify", 0, data=spec)["feature"]
        fid = feature["id"]
        work = self.call("write", "implement", 1, data={"feature_id": fid, "phase": "start",
                                                       "mode": "ALL", "close_feature": False})
        target = {"feature_id": fid, "mandate_id": work["feature"]["mandate"]["id"],
                  "task_id": feature["tasks"][0]["id"]}
        self.call("write", "implement", 2, data={**target, "phase": "begin"})
        report = {**target, "phase": "report", "result": "SUCCEEDED", "report": "Fixture report."}
        self.call("write", "implement", 3, data=report, thread=_OTHER, error="OUTCOME_UNKNOWN")
        result = self.call("write", "implement", 3, data=report)
        self.assertNotIn("/evospec.", result.get("next_action", ""))
        return {**target, "criterion_id": feature["criteria"][0]["id"]}

    def test_review_and_completion_require_separate_forms_bound_to_current_work(self) -> None:
        target = self.begin_and_report(_SPEC)
        feature = {"feature_id": target["feature_id"]}
        self.call("write", "verify", 4, data={**target, "report": "Fixture review."})
        work = self.call("read", "review", 5, data={**feature, "work_view": "reviews", "work_offset": 0})
        ref = work["work_items"][0]["evidence_ref"]
        self.call("decide", "complete", 5, data=feature, error="CLOSE_BLOCKED")
        ballot = {**feature, "evidence_ref": ref, "decision": "ACCEPTED"}
        self.call("decide", "review_decision", 5, data={**ballot, "verdict_message_id": "chat:x"},
                  error="INVALID_REQUEST")
        approved = self.call("decide", "review_decision", 5, data=ballot, answer=_ACCEPT)
        self.assertNotIn("/evospec.", approved["next_action"])
        before = snapshot(self.root)
        self.call("decide", "complete", 6, data=feature, answer={"action": "decline"}, error="CONFIRMATION_DECLINED")
        self.assertEqual(snapshot(self.root), before)
        self.assertEqual(self.call("decide", "complete", 6, data=feature, answer=_ACCEPT)["revision"], 7)
        status: Any = self.core.continuity("review", 7, "opencode", dict(feature))
        self.assertEqual(status["review_feature"]["status"], "CLOSED")
        ledger = json.loads(self.ledger.read_bytes())
        review = ledger["review_decisions"][0]["verdict_message_id"]
        completion = ledger["closures"][0]["observed_message_id"]
        self.assertTrue(review.startswith("codex-elicitation:"))
        self.assertNotEqual(review, completion)
        self.assertEqual(ledger["acceptances"][0]["observed_message_id"], completion)
        self.assertIn("Codex", ledger["acceptances"][0]["reason"])

    def test_model_cannot_supply_test_receipts_or_observed_shell_metadata(self) -> None:
        target = self.begin_and_report({
            **_SPEC, "criteria": [{"description": "Run unit checks", "check_kind": "python-unittest",
                                   "check_target": "tests.test_export"}],
        })
        for field in ("output_sha256", "exit_code", "shell_observation", "check_kind", "verification_basis"):
            self.call("write", "verify", 4, data={**target, field: "fake"}, error="INVALID_REQUEST")
            self.call("decide", "verify", 4, data={**target, field: "fake"}, error="INVALID_REQUEST")
        self.call("write", "verify", 4, data=target, error="UNSUPPORTED_EVIDENCE_METHOD")
        self.call("decide", "verify", 4, data=target, answer=_ACCEPT, error="CONFIRMATION_DECLINED")
        self.call("decide", "verify", 4, data=target, answer={
            "action": "accept", "content": {"confirm": True, "exit_code": 1, "output_sha256": "a" * 64},
        })
        check = json.loads(self.ledger.read_bytes())["checks"][-1]
        self.assertEqual(check["source"], "CALLER_FORWARDED_UNATTESTED")
        self.assertEqual(check["exit_code"], 1)

    def test_core_observes_artifact_and_rechecks_it_before_closure(self) -> None:
        target = self.begin_and_report({
            **_SPEC, "criteria": [{"description": "Publish guide", "check_kind": "artifact-present",
                                   "check_target": "docs/export.md"}],
        })
        guide = self.root / "docs/export.md"
        guide.parent.mkdir()
        guide.write_bytes(b"guide")
        self.call("write", "verify", 4, data=target)
        self.assertEqual(json.loads(self.ledger.read_bytes())["checks"][-1]["source"], "CORE_OBSERVED")
        guide.write_bytes(b"changed")
        self.call("decide", "complete", 5, data={"feature_id": target["feature_id"]}, error="CLOSE_BLOCKED")
