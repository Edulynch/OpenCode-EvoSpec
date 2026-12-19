"""Codex Direct shell contract. Thread IDs here are fixtures, never approval."""

from __future__ import annotations

from contextlib import chdir, redirect_stderr
from io import BytesIO, StringIO, TextIOWrapper
import json
import os
from pathlib import Path
import shutil
import sys
from typing import Any
import unittest
from unittest.mock import Mock, patch

from evospec.cli import main
from evospec.codex_integration import CONFIG, MANIFEST, SKILL, CodexIntegrationProvider
from evospec.codex_tools import Project
from evospec.domain import ContinuityError
from evospec.opencode_integration import IntegrationRegistry, OpenCodeIntegrationProvider, project_directory_id
from evospec.workflow import WorkflowService
from tests._tempdir import TemporaryDirectory, private_fixture_home
from tests.test_codex_integration import snapshot
from tests.test_codex_mcp import _OTHER, _SPEC, _THREAD


class CodexDirectTests(unittest.TestCase):
    def setUp(self) -> None:
        base = Path(self.enterContext(TemporaryDirectory())).resolve()
        home = private_fixture_home(base)
        self.enterContext(patch.dict(os.environ, HOME=str(home), USERPROFILE=str(home), LOCALAPPDATA=str(home),
                                     CODEX_HOME=str(home / "codex"), CODEX_THREAD_ID=_THREAD))
        self.root = base / "proyecto Ω"
        self.root.mkdir()
        self.enterContext(chdir(self.root))
        self.registry = IntegrationRegistry((OpenCodeIntegrationProvider(), CodexIntegrationProvider("direct")))
        for name in ("opencode", "codex"):
            self.assertFalse(self.registry.integrate(self.root, name, dry_run=False, remove=False).conflicts)
        self.core = WorkflowService.open(self.root)

    def invoke(self, *args: str, error: str = "") -> dict[str, Any]:
        out = StringIO()
        code = main(("direct", *args), out)
        self.assertEqual(code, 2 if error else 0, out.getvalue())
        body = json.loads(out.getvalue())
        if error:
            self.assertEqual(body["error"]["code"], error, body)
            return body["error"]
        return body["continuity"]

    def call(self, tool: str, operation: str, rev: int, data: dict[str, Any], error: str = "") -> dict[str, Any]:
        return self.invoke(tool, operation, "--revision", str(rev), "--data", json.dumps(data), error=error)

    def test_read_write_plan_and_resume_from_another_host_at_exact_revision(self) -> None:
        before = snapshot(self.root)
        self.invoke("read", "status", error="CONTINUITY_NOT_INITIALIZED")
        self.assertEqual(self.invoke("read", "list")["revision"], 0)
        self.assertEqual(snapshot(self.root), before)
        data = {**_SPEC, "title": "Exportación de informes"}
        with patch.object(sys, "stdin", TextIOWrapper(BytesIO(json.dumps(data, ensure_ascii=False).encode()))):
            state = self.invoke("write", "specify", "--revision", "0", "--data", "-")
        self.assertEqual(state["revision"], 1)
        fid = state["feature"]["id"]
        observed = self.core.continuity("status", None, "opencode-fixture", {})
        selected = observed["selected_feature"]
        assert isinstance(selected, dict)
        self.assertEqual(selected["title"], data["title"])
        self.assertEqual(observed["selected_feature_id"], fid)
        plan = {"feature_id": fid, "plan": "Document CSV export."}
        self.assertEqual(self.call("write", "plan", 1, plan)["revision"], 2)
        before = snapshot(self.root)
        self.call("write", "plan", 1, plan, "STALE_REVISION")
        self.invoke("write", "plan", "--data", json.dumps(plan), error="INVALID_REQUEST")
        self.assertEqual(snapshot(self.root), before)
        self.core.continuity("plan", 2, "opencode-fixture", {**plan, "plan": "Document the CSV file."})
        self.assertEqual(self.invoke("read", "status")["revision"], 3)
        self.assertFalse((self.root / CONFIG).exists())

    def test_denied_write_stops_and_the_same_project_can_resume_in_a_writable_thread(self) -> None:
        feature = self.call("write", "specify", 0, _SPEC)["feature"]
        plan = {"feature_id": feature["id"], "plan": "Document CSV export."}
        before = snapshot(self.root)
        with patch.object(os, "replace", side_effect=PermissionError("private path")) as replace:
            error = self.call("write", "plan", 1, plan, "WRITE_PERMISSION_DENIED")
            self.assertIn("writable", error["detail"])
            self.assertIn("evospec direct read status", error["detail"])
            self.assertNotIn("private path", error["detail"])
            self.assertEqual(self.invoke("read", "status")["revision"], 1)
            self.call("write", "plan", 0, plan, "STALE_REVISION")
            self.call("decide", "clarify", 1, {}, "CONFIRMATION_REQUIRED")
            replace.assert_called_once()
        self.assertEqual(snapshot(self.root), before)
        with patch.dict(os.environ, CODEX_THREAD_ID=_OTHER):
            self.assertEqual(self.invoke("read", "list")["revision"], 1)
            self.assertEqual(self.call("write", "plan", 1, plan)["revision"], 2)
        observed = self.core.continuity("status", None, "opencode-fixture", {})
        self.assertEqual(observed["selected_feature_id"], feature["id"])
        self.assertEqual(observed["revision"], 2)

    def test_denial_after_journaling_preserves_recovery_instead_of_retrying_plan(self) -> None:
        feature = self.call("write", "specify", 0, _SPEC)["feature"]
        plan = {"feature_id": feature["id"], "plan": "Document CSV export."}
        replace = os.replace

        def deny_document(source: Path, target: Path) -> None:
            if target.is_relative_to(self.root / "specs"):
                raise PermissionError("fixture refused document publication")
            replace(source, target)

        with patch.object(os, "replace", side_effect=deny_document):
            self.call("write", "plan", 1, plan, "RECOVERY_INCOMPLETE")
        pending = self.invoke("read", "status")
        self.assertEqual(pending["status"], "RECOVERY_REQUIRED")
        self.assertEqual(pending["revision"], 1)
        before = snapshot(self.root)
        self.call("write", "plan", 1, plan, "RECOVERY_REQUIRED")
        self.assertEqual(snapshot(self.root), before)
        self.assertEqual(self.call("write", "resume", 1, {})["revision"], 2)
        self.assertEqual(self.invoke("read", "status")["revision"], 2)
        self.assertFalse(list(self.root.rglob("*.tmp")))

    def test_wrong_session_metadata_and_project_overrides_are_refused(self) -> None:
        before = snapshot(self.root)
        for thread in (None, "", "bad", _OTHER + " ", " " + _THREAD):
            with patch.dict(os.environ):
                if thread is None:
                    del os.environ["CODEX_THREAD_ID"]
                else:
                    os.environ["CODEX_THREAD_ID"] = thread
                self.call("write", "specify", 0, _SPEC, "INVALID_SESSION")
        for field in ("session_id", "_meta", "threadId", "root", "codex_elicitation", "opencode_observed",
                      "observed_message_id", "decision_observation", "verdict_message_id", "shell_observation"):
            self.call("write", "specify", 0, {**_SPEC, field: _THREAD}, "INVALID_REQUEST")
        for args in (("--project", str(self.root), "direct", "read", "list"),
                     ("direct", "read", "list", "--thread", _OTHER),
                     ("direct", "write", "specify", "--revision", "0", "--revision", "1"),
                     ("direct", "read", "list", "--data", "{}", "--data", "{}"),
                     ("direct", "write", "specify", "--revision", "0.0")):
            with redirect_stderr(StringIO()), self.assertRaises(SystemExit) as rejected:
                main(args, StringIO())
            self.assertEqual(rejected.exception.code, 2)
        self.assertEqual(snapshot(self.root), before)

    def test_direct_option_is_exclusive_to_codex_install(self) -> None:
        before = snapshot(self.root)
        for args in (("opencode",), ("--refresh",), ("list",), ("update",), ("codex", "--remove")):
            with redirect_stderr(StringIO()), self.assertRaises(SystemExit) as rejected:
                main(("integrate", *args, "--direct"), StringIO())
            self.assertEqual(rejected.exception.code, 2)
        self.assertEqual(snapshot(self.root), before)

    def test_reject_invalid_or_oversized_json_before_workflow_access(self) -> None:
        before = snapshot(self.root)
        for raw in (b"{", b"[]", b'{"a":{"b":1,"b":2}}', b'{"a":NaN}', b'{"a":1e309}',
                    b'{"a":"\\ud800"}', b'\xff', b'{} {}', b'{}' + b' ' * 1048575, b'[' * 2100):
            with patch.object(sys, "stdin", TextIOWrapper(BytesIO(raw))):
                self.invoke("read", "list", "--data", "-", error="INVALID_REQUEST")
        self.invoke("read", "list", "--revision", "-1", error="INVALID_REQUEST")
        self.assertEqual(snapshot(self.root), before)

    def test_direct_rejects_missing_replaced_moved_or_mixed_integration(self) -> None:
        for name in (MANIFEST, SKILL):
            path = self.root / name
            original = path.read_bytes()
            path.unlink()
            self.call("write", "specify", 0, _SPEC, "INVALID_PROJECT")
            path.write_bytes(b"edited")
            self.call("write", "specify", 0, _SPEC, "INVALID_PROJECT")
            path.write_bytes(original)
        child = self.root / "child"
        child.mkdir()
        copy = self.root.parent / "copy"
        shutil.copytree(self.root, copy)
        for target in (child, copy):
            with chdir(target):
                before = snapshot(target)
                self.call("write", "specify", 0, _SPEC, "INVALID_PROJECT")
                self.assertEqual(snapshot(target), before)
        with patch.object(sys, "executable", str(Path(__file__).resolve())):
            self.invoke("read", "list", error="INVALID_PROJECT")
        config = self.root / CONFIG
        config.parent.mkdir()
        config.write_bytes(b'[mcp_servers.evospec]\ncommand = "manual"\n')
        before = snapshot(self.root)
        self.call("write", "specify", 0, _SPEC, "INVALID_PROJECT")
        self.assertEqual(snapshot(self.root), before)

    def test_switch_disables_previous_entry_point(self) -> None:
        old = Project(self.root, project_directory_id(self.root))
        with self.assertRaises(ContinuityError):
            old.check()
        self.assertFalse(self.registry.integrate(self.root, "codex", dry_run=False, remove=True).conflicts)
        self.invoke("read", "list", error="INVALID_PROJECT")
        mcp = IntegrationRegistry((CodexIntegrationProvider(),))
        self.assertFalse(mcp.integrate(self.root, "codex", dry_run=False, remove=False).conflicts)
        old.check()
        self.call("write", "specify", 0, _SPEC, "INVALID_PROJECT")

    def test_no_protected_effect_via_read_or_write_or_synthetic_form(self) -> None:
        feature = self.call("write", "specify", 0, _SPEC)["feature"]
        target = {"feature_id": feature["id"]}
        change = {**target, "question": "Which format?", "decision": "CSV", "decision_phase": "preview"}
        before = snapshot(self.root)
        proposal = self.call("read", "clarify", 1, change)
        self.assertIn("decision_proposal", proposal)
        for operation in ("clarify", "adopt", "constitution", "stack", "review_decision", "complete"):
            args = {**(change if operation == "clarify" else target), "decision_phase": "apply"}
            for tool in ("read", "write"):
                self.call(tool, operation, 1, args, "INVALID_REQUEST")
            error = self.call("decide", operation, 1, args, "CONFIRMATION_REQUIRED")
            self.assertIn("Pending", error["detail"])
        for operation in ("accept", "close", "shell", "anything"):
            self.call("write", operation, 1, target, "INVALID_REQUEST")
        for operation, fields in (("use", target), ("tasks", {"task_title": "new"}),
                                  ("implement", {"phase": "start"}), ("clarify", target)):
            self.call("read", operation, 1, fields, "INVALID_REQUEST")
        self.call("write", "implement", 1, {**target, "phase": "start", "close_feature": True},
                  "CONFIRMATION_REQUIRED")
        form = Mock()
        with self.assertRaises(ContinuityError) as rejected:
            Project(self.root, project_directory_id(self.root), "direct").call({
                "name": "decide", "_meta": {"threadId": _THREAD},
                "arguments": {"operation": "clarify", "expected_revision": 1, "data": {
                    **change, "decision_phase": "apply",
                }},
            }, form)
        self.assertEqual(rejected.exception.code, "CONFIRMATION_REQUIRED")
        form.assert_not_called()
        self.assertEqual(snapshot(self.root), before)

    def _report(self, kind: str, target: str) -> dict[str, str]:
        spec = {**_SPEC, "criteria": [{"description": "Fixture", "check_kind": kind, "check_target": target}]}
        feature = self.call("write", "specify", 0, spec)["feature"]
        work = self.call("write", "implement", 1, {"feature_id": feature["id"], "phase": "start",
                                                  "mode": "ALL", "close_feature": False})
        ids = {"feature_id": feature["id"], "task_id": feature["tasks"][0]["id"],
               "mandate_id": work["feature"]["mandate"]["id"]}
        self.call("write", "implement", 2, {**ids, "phase": "begin"})
        result = {**ids, "phase": "report", "result": "SUCCEEDED", "report": "Synthetic work."}
        with patch.dict(os.environ, CODEX_THREAD_ID=_OTHER):
            self.call("write", "implement", 3, result, "OUTCOME_UNKNOWN")
        self.call("write", "implement", 3, result)
        return {**ids, "criterion_id": feature["criteria"][0]["id"]}

    def test_review_is_pending_and_cannot_be_accepted_or_closed(self) -> None:
        ids = self._report("review", "README.md")
        self.call("write", "verify", 4, {**ids, "report": "Synthetic review."})
        feature = {"feature_id": ids["feature_id"]}
        before = snapshot(self.root)
        work = self.call("read", "review", 5, {**feature, "work_view": "reviews", "work_offset": 0})
        row = work["work_items"][0]
        self.assertEqual(row["reported_by_session_id"], "codex:" + _THREAD)
        for verdict in ("ACCEPTED", "REJECTED"):
            data = {**feature, "evidence_ref": row["evidence_ref"], "decision": verdict}
            self.call("decide", "review_decision", 5, data, "CONFIRMATION_REQUIRED")
        self.call("decide", "complete", 5, feature, "CONFIRMATION_REQUIRED")
        self.assertEqual(snapshot(self.root), before)
        self.assertEqual(self.invoke("read", "status")["feature"]["status"], "OPEN")

    def test_no_manual_or_forged_shell_receipt_and_no_test_execution(self) -> None:
        ids = self._report("python-unittest", "tests.test_export")
        before = snapshot(self.root)
        self.assertEqual(self.call("read", "verify_preflight", 4, ids)["check_kind"], "python-unittest")
        for field in ("output_sha256", "exit_code", "shell_observation", "check_kind", "verification_basis"):
            self.call("write", "verify", 4, {**ids, field: "fake"}, "INVALID_REQUEST")
        self.call("write", "verify", 4, ids, "UNSUPPORTED_EVIDENCE_METHOD")
        self.call("decide", "verify", 4, ids, "CONFIRMATION_REQUIRED")
        self.assertEqual(snapshot(self.root), before)

    def test_core_can_observe_an_artifact_without_granting_closure(self) -> None:
        ids = self._report("artifact-present", "guide.md")
        (self.root / "guide.md").write_bytes(b"fixture")
        result = self.call("write", "verify", 4, ids)
        self.assertNotIn("decide (complete)", result.get("next_action", ""))
        before = snapshot(self.root)
        ledger = json.loads(before[".evospec/continuity.json"])
        self.assertEqual(ledger["checks"][-1]["source"], "CORE_OBSERVED")
        self.call("decide", "complete", 5, {"feature_id": ids["feature_id"]}, "CONFIRMATION_REQUIRED")
        self.assertEqual(snapshot(self.root), before)
