"""Codex Direct shell contract. Thread IDs here are fixtures, never approval."""

from __future__ import annotations

from contextlib import chdir, redirect_stderr
from hashlib import sha256
from io import BytesIO, StringIO, TextIOWrapper
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Any
import unittest
from unittest.mock import Mock, patch

from evospec.agent_protocol import execute as protocol
from evospec.cli import main
from evospec.codex_integration import CONFIG, MANIFEST, SKILL, CodexIntegrationProvider
from evospec.codex_tools import Project
from evospec.continuity_documents import parse_document_content, semantic_digest
from evospec.domain import ContinuityError, validate_continuity_state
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

    def universal(self, command: str, revision: int, data: dict[str, Any], error: str = "") -> dict[str, Any]:
        out = StringIO()
        rc = main(["--client", "codex", command, "--revision", str(revision),
                   "--data", json.dumps(data), "--json"], out)
        self.assertEqual(rc, 2 if error else 0, out.getvalue()[:300])
        result = json.loads(out.getvalue())
        if error:
            self.assertEqual(result["error"]["code"], error)
            return result["error"]
        return result["continuity"]

    def test_universal_writes_stop_at_denial_and_recover_explicitly(self) -> None:
        fid = self.universal("specify", 0, _SPEC)["feature"]["id"]
        plan = {"feature_id": fid, "plan": "Document the export."}
        before = snapshot(self.root)
        with patch.object(os, "replace", side_effect=PermissionError("private path")) as replace:
            error = self.universal("plan", 1, plan, "WRITE_PERMISSION_DENIED")
            self.assertNotIn("private path", error["detail"])
            replace.assert_called_once()
        self.assertEqual(before, snapshot(self.root))
        publish = os.replace

        def interrupt(source: Path, target: Path) -> None:
            if target.is_relative_to(self.root / "specs"):
                raise PermissionError("interrupted publication")
            publish(source, target)

        with patch.object(os, "replace", side_effect=interrupt):
            self.universal("plan", 1, plan, "RECOVERY_INCOMPLETE")
        pending = snapshot(self.root)
        self.universal("plan", 1, plan, "RECOVERY_REQUIRED")
        self.universal("resume", 1, {"feature_id": fid}, "INVALID_REQUEST")
        self.assertEqual(pending, snapshot(self.root))
        self.assertEqual(self.universal("resume", 1, {})["revision"], 2)
        self.universal("resume", 2, {}, "INVALID_REQUEST")
        self.assertEqual(self.universal("note", 2, self._note(fid, 2))["revision"], 3)

    def test_universal_observation_reuses_only_current_direct_results(self) -> None:
        ids, _ = self._python_check()
        before = snapshot(self.root)
        self.universal("verify", 4, {**ids, "report": "Passed"}, "UNSUPPORTED_EVIDENCE_METHOD")
        self.universal("test", 4, {**ids, "exit_code": 0}, "INVALID_REQUEST")
        self.assertEqual(before, snapshot(self.root))
        result = self.universal("test", 4, ids)
        self.assertEqual(result["observed_test"]["source"], "CODEX_DIRECT_OBSERVED")
        with patch("evospec.bounded_check.observe", side_effect=AssertionError("unexpected run")):
            self.universal("test", 4, ids, "STALE_REVISION")
            self.assertTrue(self.universal("test", 5, ids)["reused"])
        (self.root / "export.py").write_text("format = 'PDF'", encoding="utf-8")
        self.assertEqual(self.universal("test", 5, ids)["observed_test"]["evidence_status"], "FAILED")

    def test_cli_migration_same_thread_and_legacy_executor_wire(self) -> None:
        def executor(tool: str, op: str, revision: int, data: dict[str, Any], error: str = "") -> dict[str, Any]:
            # Match OlympusAgents Invocation.argv[1:] and its UTF-8 stdin, including flag order.
            args = ("direct", tool, op, "--ordinary", "--data", "-", "--revision", str(revision))
            out = StringIO()
            raw = json.dumps(data, ensure_ascii=False, allow_nan=False).encode()
            with patch("sys.stdin", TextIOWrapper(BytesIO(raw))):
                self.assertEqual(main(args, out), 2 if error else 0, out.getvalue()[:200])
            body = json.loads(out.getvalue())
            self.assertEqual(set(body), {"error" if error else "continuity"})
            if error:
                self.assertEqual(body["error"]["code"], error)
                return body["error"]
            return body["continuity"]

        feature = self.call("write", "specify", 0, _SPEC)["feature"]
        target = {"feature_id": feature["id"]}
        before = snapshot(self.root)
        plan = {**target, "plan": "Documentación Ω"}
        executor("write", "plan", 0, plan, "STALE_REVISION")
        executor("write", "use", 1, {**target, "scope": "worktree"}, "INVALID_REQUEST")
        executor("write", "plan", 1, {**plan, "actor": "kovan"}, "INVALID_REQUEST")
        executor("write", "specify", 1, _SPEC, "INVALID_REQUEST")
        executor("confirm", "clarify", 1, target, "CONFIRMATION_REQUIRED")
        with patch.dict(os.environ, CODEX_THREAD_ID=""):
            executor("write", "plan", 1, plan, "INVALID_SESSION")
            self.universal("plan", 1, plan, "INVALID_SESSION")
        with patch.object(os, "replace", side_effect=PermissionError("denied")) as denied:
            executor("write", "plan", 1, plan, "WRITE_PERMISSION_DENIED")
            denied.assert_called_once()
        self.assertEqual(before, snapshot(self.root))
        self.assertEqual(executor("write", "plan", 1, plan)["revision"], 2)
        start = self.universal("implement", 2, {**target, "phase": "start", "mode": "ALL"})
        scope = {**target, "mandate_id": start["feature"]["mandate"]["id"], "task_id": feature["tasks"][0]["id"]}
        executor("write", "implement", 3, {**scope, "phase": "begin"})
        report = {**scope, "phase": "report", "result": "SUCCEEDED", "report": "Fixture work."}
        with patch.dict(os.environ, CODEX_THREAD_ID=_OTHER):
            self.universal("implement", 4, report, "OUTCOME_UNKNOWN")
        self.universal("implement", 4, report)
        ids = {**scope, "criterion_id": feature["criteria"][0]["id"]}
        executor("read", "verify_preflight", 5, ids)
        executor("write", "verify", 5, {**ids, "report": "Reviewed fixture."})
        before = snapshot(self.root)
        old = self.call("read", "review", 6, target)["review_feature"]
        out = StringIO()
        self.assertEqual(main(["--client", "codex", "review", feature["id"], "--json"], out), 0)
        self.assertEqual(json.loads(out.getvalue())["continuity"]["review_feature"], old)
        self.assertEqual(old["criteria"][0]["evidence_status"], "REPORTED")
        self.assertEqual(before, snapshot(self.root))

    def test_cli_migration_reuses_direct_observation_without_rewriting(self) -> None:
        ids, _ = self._python_check()
        raw = json.dumps(ids).encode()
        with patch("sys.stdin", TextIOWrapper(BytesIO(raw))):
            result = self.invoke("test", "verify", "--revision", "4", "--data", "-")
        before = snapshot(self.root)
        with patch("evospec.bounded_check.observe", side_effect=AssertionError("unexpected repeat")):
            newer = self.universal("test", 5, ids)
            legacy = self.call("test", "verify", 5, ids)
        self.assertEqual(newer, legacy)
        self.assertTrue(newer["reused"])
        self.assertEqual(newer["reusable_evidence"]["evidence_ref"], result["receipt"]["evidence_ref"])
        self.assertEqual(before, snapshot(self.root))

    def test_universal_reads_match_direct_without_changing_selection(self) -> None:
        ids = self._report("review", "guide.md")
        fid = ids["feature_id"]
        before = snapshot(self.root)

        def read(*args: str, error: str = "") -> dict[str, Any]:
            out = StringIO()
            self.assertEqual(main(["--client", "codex", *args, "--json"], out), 2 if error else 0, out.getvalue())
            result = json.loads(out.getvalue())
            if error:
                self.assertEqual(result["error"]["code"], error)
                return result["error"]
            return result["continuity"]

        for command, op, payload in (
            (["status"], "status", {"summary": True}),
            (["list"], "list", {}),
            (["review", "001"], "review", {"feature_id": fid}),
            (["tasks", fid], "tasks", {"feature_id": fid}),
            (["review", fid, "--view", "tasks", "--offset", "0"], "review",
             {"feature_id": fid, "work_view": "tasks", "work_offset": 0, "detail": True}),
            (["constitution"], "constitution", {"decision_phase": "consult"}),
            (["stack"], "stack", {"decision_phase": "consult"}),
            (["verify", "--preflight", fid, "--task", ids["task_id"], "--criterion", ids["criterion_id"],
              "--mandate", ids["mandate_id"]], "verify_preflight", ids),
        ):
            with self.subTest(operation=op):
                self.assertEqual(read(*command, "--revision", "4"), self.call("read", op, 4, dict(payload)))
        read("verify", "--preflight", fid, "--task", "T-fake", "--criterion", ids["criterion_id"],
             "--mandate", ids["mandate_id"], error="INVALID_REQUEST")
        with patch.dict(os.environ, CODEX_THREAD_ID=_OTHER):
            self.assertEqual(read("status")["selection_scope"], "automatic")
        with patch.dict(os.environ, CODEX_THREAD_ID=""):
            read("status", error="INVALID_SESSION")
        self.assertEqual(snapshot(self.root), before)

    def test_summary_large_utf8_and_lossless_pages(self) -> None:
        size = 72
        spec = {
            "title": "Informes y métricas", "outcome": "Publish the selected reports.",
            "criteria": [{"description": f"Informe {i} " + "área " * 50,
                          "check_kind": "review", "check_target": f"report-{i}"} for i in range(size)],
            "increments": [{"title": f"Segment {i}", "outcome": "Entrega " * 60} for i in range(size)],
            "tasks": [{"title": f"Prepare {i}", "criteria": [i], "increment_index": i,
                       "description": "📋" * 950 if i == 0 else "Document the result. " * 22}
                      for i in range(size)],
        }
        fid = self.call("write", "specify", 0, spec)["feature"]["id"]
        before = snapshot(self.root)
        normal = self.invoke("read", "status")
        brief = self.call("read", "status", 1, {"summary": True})
        self.assertEqual(normal, self.invoke("read", "status"))
        self.assertEqual(brief, self.ordinary("read", "status", 1, {"summary": True}))
        with patch("evospec.continuity_status._INLINE_WORK_BYTES", 8 * 1024 * 1024):
            unpaged = self.invoke("read", "status")
        self.assertNotIn("work_omitted", unpaged["feature"])
        self.assertEqual(brief["revision"], normal["revision"])
        self.assertEqual(brief["selection_scope"], normal["selection_scope"])
        self.assertEqual(brief["next_action"], normal["next_action"])
        self.assertEqual(brief["next_task"], normal["next_task"])
        self.assertEqual(brief["approval_policy"]["mode"], "STANDARD")
        short = brief["feature"]
        for key in ("id", "cycle", "progress", "human_readiness"):
            self.assertEqual(short[key], normal["feature"][key])
        for key in ("technical_readiness", "close_readiness"):
            self.assertEqual(short[key]["status"], normal["feature"][key]["status"])
            self.assertTrue(short[key]["blockers"])
            self.assertGreater(short[key]["blocker_count"], 0)
        self.assertNotIn("tasks", short)
        self.assertNotIn("criteria", short)
        self.assertNotIn("increments", short)

        def encoded(body: dict[str, Any]) -> int:
            return len(json.dumps({"continuity": body}, ensure_ascii=False).encode("utf-8"))

        self.assertLessEqual(encoded(brief) * 5, encoded(unpaged), (encoded(brief), encoded(unpaged)))
        self.assertLessEqual(encoded(brief) * 5, encoded(normal), (encoded(brief), encoded(normal)))
        full: Any = self.core.continuity("review", 1, "codex:" + _THREAD, {"feature_id": fid})
        with patch("evospec.continuity_status._DETAIL_PAGE_BYTES", 100):
            oversized = self.call("read", "review", 1, {"feature_id": fid, "work_view": "tasks", "detail": True})
        self.assertEqual(oversized["work_items"], full["review_feature"]["tasks"][:1])
        self.assertEqual(oversized["work_next_offset"], 1)
        for name in ("tasks", "criteria", "increments", "reviews", "working_notes"):
            query = {"feature_id": fid, "work_view": name, "detail": True}
            total = size if name in ("tasks", "criteria", "increments") else 0
            self.assertEqual(short["work_omitted"][name], {"total": total, "next_offset": 0 if total else None})
            items: list[dict[str, Any]] = []
            pages = 0
            while True:
                page = self.call("read", "review", 1, {**query, "work_offset": len(items)})
                pages += 1
                self.assertEqual((page["revision"], page["work_total"], page["feature_id"]), (1, total, fid))
                items.extend(page["work_items"])
                if page["work_next_offset"] is None:
                    break
                self.assertTrue(page["work_items"])
                self.assertEqual(page["work_next_offset"], len(items))
            if total:
                self.assertGreater(pages, 1)
                self.assertEqual(items, full["review_feature"][name])
            else:
                self.assertFalse(items)
            self.call("read", "review", 1, {**query, "work_offset": total + 1}, "INVALID_REQUEST")
            self.call("read", "review", 0, query, "STALE_REVISION")
            self.invoke("read", "review", "--data", json.dumps(query), error="INVALID_REQUEST")
        self.assertEqual(snapshot(self.root), before)

    def test_summary_tracks_reports_notes_policy_and_unknown_execution(self) -> None:
        self.invoke("read", "status", "--data", '{"summary":true}', error="CONTINUITY_NOT_INITIALIZED")
        feature = self.call("write", "specify", 0, _SPEC)["feature"]
        fid = feature["id"]
        for invalid in ({"summary": 1}, {"summary": True, "decision_view": "current"}):
            self.call("read", "status", 1, invalid, "INVALID_REQUEST")
        self.call("read", "status", 0, {"summary": True}, "STALE_REVISION")
        work = self.call("write", "implement", 1, {"feature_id": fid, "phase": "start",
                                                  "mode": "ALL", "close_feature": False})
        scope = {"feature_id": fid, "task_id": feature["tasks"][0]["id"],
                 "mandate_id": work["feature"]["mandate"]["id"]}
        self.call("write", "implement", 2, {**scope, "phase": "begin"})
        active = self.call("read", "status", 3, {"summary": True})
        normal = self.invoke("read", "status")
        self.assertEqual(active["execution"], normal["execution"])
        self.assertIn("Reconcile", active["next_action"])
        self.assertEqual(active["feature"]["mandate"]["id"], scope["mandate_id"])
        self.call("write", "implement", 3, {**scope, "phase": "report", "result": "SUCCEEDED", "report": "Done."})
        self.call("write", "verify", 4, {**scope, "criterion_id": feature["criteria"][0]["id"], "report": "Reviewed."})
        self._policy(fid, 5, "GROUPED")
        for rev in range(6, 11):
            self.call("write", "working_note", rev, {**self._note(fid, rev), "question": f"Question {rev}?"})
        summary = self.call("read", "status", 11, {"summary": True})
        self.assertEqual(summary["approval_policy"]["mode"], "GROUPED")
        short = summary["feature"]
        self.assertEqual(short["technical_readiness"]["status"], "COMPLETE")
        self.assertEqual(short["human_readiness"]["acceptance"], "PENDING")
        self.assertEqual(short["work_omitted"]["reviews"]["total"], 1)
        self.assertEqual(short["work_omitted"]["working_notes"]["total"], 5)
        query = {"feature_id": fid, "detail": True}
        reviews = self.call("read", "review", 11, {**query, "work_view": "reviews"})
        self.assertEqual([item["report"] for item in reviews["work_items"]], ["Reviewed."])
        notes = {**query, "work_view": "working_notes"}
        first = self.call("read", "review", 11, notes)
        tail = {**notes, "work_offset": first["work_next_offset"]}
        last = self.call("read", "review", 11, tail)
        self.assertEqual([n["revision"] for n in first["work_items"] + last["work_items"]], [11, 10, 9, 8, 7])
        self.call("write", "working_note", 11, self._note(fid, 11))
        self.call("read", "review", 11, tail, "STALE_REVISION")

    def test_plan_byte_diagnostic_through_direct_and_wire(self) -> None:
        before = snapshot(self.root)
        data = {**_SPEC, "plan": "é" * 8193}
        direct = self.call("write", "specify", 0, data, "INVALID_REQUEST")
        request = {"action": "continuity", "operation": "specify", "session_id": "s",
                   "expected_revision": 0, "data": data}
        error = json.loads(protocol(self.root, json.dumps(request)))["error"]
        self.assertEqual(error["detail"], "plan uses 16386 UTF-8 bytes, maximum is 16384")
        self.assertEqual(direct["detail"], error["detail"])
        self.assertEqual(snapshot(self.root), before)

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
        self.assertEqual(self.call("read", "status", 1, {"summary": True}), pending)
        before = snapshot(self.root)
        self.call("write", "plan", 1, plan, "RECOVERY_REQUIRED")
        self.assertEqual(snapshot(self.root), before)
        self.assertEqual(self.call("write", "resume", 1, {})["revision"], 2)
        self.assertEqual(self.invoke("read", "status")["revision"], 2)
        self.assertFalse(list(self.root.rglob("*.tmp")))

    def _clarification_history(self, *, two: bool = False) -> dict[str, Any]:
        """Build a disposable historical ledger, without adding an issuer to Direct."""
        feature = self.call("write", "specify", 0, _SPEC)["feature"]
        records = [
            ("CODEX_DIRECT_WINDOWS_HELLO", "codex-direct-hello:", "Format?", "CSV"),
            ("CODEX_DIRECT_LOCAL_CONFIRMATION", "codex-direct-local:", "Encoding?", "UTF-8"),
        ][:2 if two else 1]
        for revision, (_, _, question, answer) in enumerate(records, 1):
            self.core.continuity("clarify", revision, "codex:" + _THREAD, {
                "decision_scope": "FEATURE", "feature_id": feature["id"], "decision_phase": "apply",
                "question": question, "decision": answer,
            })
        state = json.loads((self.root / ".evospec/continuity.json").read_bytes())
        for index, (source, prefix, _, _) in enumerate(records):
            entry = state["decision_admissions"][index]
            self.assertEqual(entry["source"], "CALLER_SUPPLIED")
            entry.update(source=source, message_id=prefix + (_THREAD, _OTHER)[index].replace("-", ""))
        return state

    def test_direct_history_remains_readable_across_hosts_without_granting_consent(self) -> None:
        state = self._clarification_history(two=True)
        ledger = self.root / ".evospec/continuity.json"
        ledger.write_bytes(json.dumps(state).encode())
        before = snapshot(self.root)
        data = {"decision_view": "history"}
        history = self.call("read", "status", 3, data)["decision_history"]
        self.assertEqual([item["decision"] for item in history], ["CSV", "UTF-8"])
        for entry, item in zip(state["decision_admissions"], history, strict=True):
            self.assertEqual({k: item[k] for k in entry if k != "content_digest"},
                             {k: v for k, v in entry.items() if k != "content_digest"})
        other = self.core.continuity("status", 3, "opencode-fixture", dict(data))
        self.assertEqual(other["decision_history"], history)
        pending = {"feature_id": history[0]["feature_id"], "decision_phase": "apply",
                   "question": "Delimiter?", "decision": "Comma"}
        self.call("decide", "clarify", 3, pending, "CONFIRMATION_REQUIRED")
        for item in history:
            self.call("decide", "clarify", 3, {**pending, "decision_observation": {
                "message_id": item["message_id"], "binding": "a" * 64,
            }}, "INVALID_REQUEST")
            with self.assertRaises(ContinuityError) as denied:
                self.core.continuity("clarify", 3, item["session_id"], dict(pending),
                                     codex_elicitation=item["message_id"])
            self.assertEqual(denied.exception.code, "DECISION_AGREEMENT_REQUIRED")
        self.assertEqual(snapshot(self.root), before)
        plan = {"feature_id": history[0]["feature_id"], "plan": "Document the export."}
        self.assertEqual(self.call("write", "plan", 3, plan)["revision"], 4)
        self.assertEqual(self.call("read", "status", 4, data)["decision_history"], history)
        self.assertEqual(json.loads(ledger.read_bytes())["decision_admissions"], state["decision_admissions"])

    def test_direct_history_rejects_mismatched_or_reused_requests_and_wrong_scope(self) -> None:
        state = self._clarification_history(two=True)
        ledger = self.root / ".evospec/continuity.json"
        first, second = state["decision_admissions"]
        for changes in (
            {"revision": first["revision"]}, {"source": "CODEX_DIRECT"}, {"source": first["source"]}, {"session_id": "codex:invalid"},
            {"session_id": "opencode"}, {"message_id": None}, {"message_id": "codex-direct-local:" + "0" * 32},
            {"message_id": first["message_id"]}, {"message_id": second["message_id"] + "x"},
            {"message_id": second["message_id"].upper()}, {"supersedes": first["id"]},
            {"feature_id": None}, {"kind": "CONSTITUTION"}, {"adoption_digest": "a" * 64},
            {"adoption_issuance": None}, {"content_digest": "b" * 64},
            {"session_id": "codex:" + _OTHER, "message_id": "codex-direct-local:" + _THREAD.replace("-", "")},
        ):
            with self.subTest(changes=changes):
                invalid = {**state, "decision_admissions": [first, {**second, **changes}]}
                ledger.write_bytes(json.dumps(invalid).encode())
                before = snapshot(self.root)
                self.invoke("read", "status", error="CORRUPT_CONTINUITY")
                self.assertEqual(snapshot(self.root), before)

    def test_direct_clarification_recovery_preserves_history_and_publishes_only_its_document(self) -> None:
        state = self._clarification_history()
        ledger = self.root / ".evospec/continuity.json"
        ledger.write_bytes(json.dumps(state).encode())
        owner = state["decision_admissions"][0]["feature_id"]
        replace = os.replace

        def interrupt(source: Path, target: Path) -> None:
            if target.name == "decisions.md":
                raise PermissionError("fixture interrupted publication")
            replace(source, target)

        with patch.object(os, "replace", side_effect=interrupt), self.assertRaises(ContinuityError) as interrupted:
            self.core.continuity("clarify", 2, "codex:" + _THREAD, {
                "decision_scope": "FEATURE", "feature_id": owner, "decision_phase": "apply",
                "question": "Encoding?", "decision": "UTF-8",
            })
        self.assertEqual(interrupted.exception.code, "RECOVERY_INCOMPLETE")
        pending = json.loads(ledger.read_bytes())
        journal = pending["pending"]
        prior, entry = journal["next_state"]["decision_admissions"]
        entry.update(source="CODEX_DIRECT_LOCAL_CONFIRMATION",
                     message_id="codex-direct-local:" + _OTHER.replace("-", ""))
        for forged in (
            {**journal, "writes": []},
            {**journal, "read_set": {}},
            {**journal, "next_state": {**journal["next_state"], "session_features": {"extra": owner}}},
            {**journal, "next_state": {**journal["next_state"], "decision_admissions": [
                {**prior, "session_id": "codex:" + _OTHER}, entry,
            ]}},
        ):
            with self.subTest(fields=list(forged)):
                ledger.write_bytes(json.dumps({**pending, "pending": forged}).encode())
                before = snapshot(self.root)
                self.call("write", "resume", 2, {}, "CORRUPT_CONTINUITY")
                self.assertEqual(snapshot(self.root), before)
        write, = journal["writes"]
        for original, changed in (("CSV", "XML"), ("UTF-8", "UTF-16")):
            with self.subTest(replaced=original):
                text = write["content"].replace(original, changed)
                self.assertNotEqual(text, write["content"])
                digest = sha256(text.encode()).hexdigest()
                target = write["path"]
                final = journal["next_state"]
                parsed = parse_document_content(text.encode(), target, "decisions", owner)
                forged = {**journal, "writes": [{**write, "content": text, "sha256": digest}], "next_state": {
                    **final, "documents": {**final["documents"], target: digest},
                    "semantic_digests": {**final["semantic_digests"], target: semantic_digest("decisions", parsed)},
                }}
                ledger.write_bytes(json.dumps({**pending, "pending": forged}).encode())
                before = snapshot(self.root)
                self.call("write", "resume", 2, {}, "CORRUPT_CONTINUITY")
                self.assertEqual(snapshot(self.root), before)
        ledger.write_bytes(json.dumps(pending).encode())
        self.assertEqual(self.invoke("read", "status")["status"], "RECOVERY_REQUIRED")
        self.assertEqual(self.call("write", "resume", 2, {})["revision"], 3)
        self.assertEqual(json.loads(ledger.read_bytes())["decision_admissions"], [prior, entry])
        history = self.call("read", "status", 3, {"decision_view": "history"})["decision_history"]
        self.assertEqual([item["decision"] for item in history], ["CSV", "UTF-8"])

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

    def _proposal(self) -> dict[str, Any]:
        feature = self.call("write", "specify", 0, _SPEC)["feature"]
        return {"feature_id": feature["id"], "question": "¿Formato de exportación?", "decision": "Solo CSV"}

    def test_private_review_synthetic_click_records_only_one_feature_clarification(self) -> None:
        data = self._proposal()
        before = snapshot(self.root)
        # Unit simulation at the UI boundary, never a claimed native gesture.
        with patch("evospec.direct_confirmation._review", return_value=True) as panel:
            response = self.call("confirm", "clarify", 1, data)
        panel.assert_called_once()
        shown = panel.call_args.args[0]
        self.assertEqual(shown.project.root, self.root)
        self.assertEqual(shown.title, _SPEC["title"])
        self.assertEqual(shown.session, "codex:" + _THREAD)
        self.assertEqual(shown.fields(), {"decision_scope": "FEATURE", **data})
        self.assertEqual(response["revision"], 2)
        after = snapshot(self.root)
        self.assertEqual({p for p in before.keys() | after.keys() if before.get(p) != after.get(p)},
                         {".evospec/continuity.json", shown.document})
        item, = json.loads(after[".evospec/continuity.json"])["decision_admissions"]
        self.assertEqual(item["source"], "CODEX_DIRECT_LOCAL_CONFIRMATION")
        self.assertRegex(item["message_id"], "^codex-direct-local:[a-f0-9]{32}$")
        self.assertEqual(item["feature_id"], data["feature_id"])
        self.assertEqual(item["session_id"], "codex:" + _THREAD)
        self.assertIn("Solo CSV", after[shown.document].decode())
        self.assertNotIn("binding", item)
        self.assertIn("Solo CSV", str(self.core.continuity("status", 2, "opencode", {"decision_view": "history"})))
        self.call("confirm", "clarify", 1, data, "STALE_REVISION")
        self.call("decide", "clarify", 2, data, "CONFIRMATION_REQUIRED")
        self.assertEqual(snapshot(self.root), after)

    def test_private_review_denies_invalid_data_and_every_other_operation_before_ui(self) -> None:
        data = self._proposal()
        before = snapshot(self.root)
        with patch("evospec.direct_confirmation._review") as panel:
            for op in ("adopt", "stack", "constitution", "complete", "verify", "review_decision", "plan", "accept"):
                self.call("confirm", op, 1, data, "INVALID_REQUEST")
            for extra in (
                {"threadId": _OTHER}, {"decision_observation": {}}, {"root": "elsewhere"}, {"confirm": True},
                {"supersedes": "D-1"}, {"binding": "x"}, {"opencode_observed": True}, {"direct_confirmation": True},
                {"decision_scope": "PROJECT"}, {"decision_phase": "preview"}, {"decision": "a\nb"},
                {"question": "trim me "}, {"decision": "a\u202eb"}, {"feature_id": None}, {"decision": []},
            ):
                self.call("confirm", "clarify", 1, {**data, **extra}, "INVALID_REQUEST")
            self.invoke("confirm", "clarify", "--data", json.dumps(data), error="INVALID_REQUEST")
            self.call("confirm", "clarify", 0, data, "INVALID_REQUEST")
            with patch.dict(os.environ, CODEX_THREAD_ID=""):
                self.call("confirm", "clarify", 1, data, "INVALID_SESSION")
            self.call("confirm", "clarify", 22, data, "STALE_REVISION")
            panel.assert_not_called()
        self.assertEqual(snapshot(self.root), before)

    def test_private_review_rejects_cancel_and_serializable_receipts(self) -> None:
        data = self._proposal()
        before = snapshot(self.root)
        for signal in (False, None, 1, "yes", {"click": True}):
            with patch("evospec.direct_confirmation._review", return_value=signal):
                self.call("confirm", "clarify", 1, data, "CONFIRMATION_REQUIRED")
        for fake in (True, "accepted", {"click": True}, object()):
            with self.assertRaises(ContinuityError) as rejected:
                self.core.continuity("clarify", 1, "codex:" + _THREAD, data, direct_confirmation=fake)
            self.assertEqual(rejected.exception.code, "DECISION_AGREEMENT_REQUIRED")
        self.assertEqual(snapshot(self.root), before)

    def test_private_review_rechecks_thread_integration_deadline_and_revision(self) -> None:
        data = self._proposal()
        before = snapshot(self.root)

        def move_thread(_: object) -> bool:
            os.environ["CODEX_THREAD_ID"] = _OTHER
            return True

        with patch.dict(os.environ), patch("evospec.direct_confirmation._review", side_effect=move_thread):
            self.call("confirm", "clarify", 1, data, "DECISION_AGREEMENT_REQUIRED")
        with patch("evospec.direct_confirmation._review", return_value=True), \
                patch("evospec.direct_confirmation.monotonic", side_effect=[0, 100]):
            self.call("confirm", "clarify", 1, data, "DECISION_AGREEMENT_REQUIRED")
        skill = self.root / SKILL

        def remove_skill(_: object) -> bool:
            skill.unlink()
            return True

        with patch("evospec.direct_confirmation._review", side_effect=remove_skill):
            self.call("confirm", "clarify", 1, data, "INVALID_PROJECT")
        skill.write_bytes(before[SKILL])
        self.assertEqual(snapshot(self.root), before)

        def update_plan(_: object) -> bool:
            self.call("write", "plan", 1, {"feature_id": data["feature_id"], "plan": "Revised plan"})
            return True

        with patch("evospec.direct_confirmation._review", side_effect=update_plan):
            self.call("confirm", "clarify", 1, data, "STALE_REVISION")
        ledger = json.loads(snapshot(self.root)[".evospec/continuity.json"])
        self.assertEqual(ledger["revision"], 2)
        self.assertFalse(ledger.get("decision_admissions"))

    def test_private_review_rejects_changed_binding_and_consumes_permission_before_failure(self) -> None:
        data = self._proposal()
        before = snapshot(self.root)
        from evospec import direct_confirmation as local

        preview = local._preview
        with patch.object(local, "_review", return_value=True), patch.object(local, "_preview") as read:
            original = preview(self.core, "codex:" + _THREAD, 1, {**data, "decision_scope": "FEATURE"})
            read.side_effect = [original, {**original, "binding": "changed"}]
            self.call("confirm", "clarify", 1, data, "DECISION_AGREEMENT_REQUIRED")

        def substitute(token: object, root: Path, session: str, op: str, revision: int, fields: dict[str, object]) -> None:
            with self.assertRaises(ContinuityError):
                real(token, root, session, op, revision, {**fields, "decision": "Changed"})
            real(token, root, session, op, revision, fields)

        real = local.consume
        with patch.object(local, "_review", return_value=True), patch.object(local, "consume", side_effect=substitute):
            self.call("confirm", "clarify", 1, data, "DECISION_AGREEMENT_REQUIRED")
        self.assertEqual(snapshot(self.root), before)

    def test_private_review_rechecks_identity_at_publication_and_does_not_widen_extra_writes(self) -> None:
        from evospec import direct_confirmation as local

        data = self._proposal()
        before = snapshot(self.root)
        with patch.object(local, "_review", return_value=True), \
                patch.object(local, "monotonic", side_effect=[0, 1, 2, 80]):
            self.call("confirm", "clarify", 1, data, "DECISION_AGREEMENT_REQUIRED")
        other = self.root.parent / "moved"
        shutil.copytree(self.root, other)
        with chdir(other), patch.object(local, "_review") as panel:
            self.call("confirm", "clarify", 1, data, "INVALID_PROJECT")
            panel.assert_not_called()
        preview = self.call("read", "clarify", 1, {**data, "decision_phase": "preview"})["decision_proposal"]
        preview["target_paths"].append("specs/README.md")
        with patch.object(local, "_preview", return_value=preview), patch.object(local, "_review") as panel:
            self.call("confirm", "clarify", 1, data, "CONFIRMATION_REQUIRED")
            panel.assert_not_called()
        self.assertEqual(before, snapshot(self.root))

    def test_private_review_cannot_be_submitted_through_a_generic_tool_or_another_project(self) -> None:
        from evospec.direct_confirmation import confirm
        from evospec.agent_protocol_schema import ProtocolError

        data = self._proposal()
        before = snapshot(self.root)
        with patch("evospec.direct_confirmation._review") as panel:
            project = Project(self.root, project_directory_id(self.root), "direct")
            with self.assertRaises(ProtocolError):
                project.call({"name": "confirm", "arguments": {"operation": "clarify"}})
            with self.assertRaises(ContinuityError):
                confirm(Project(self.root, project.directory_id, "mcp"), "clarify", 1, data)
            panel.assert_not_called()
        self.assertEqual(before, snapshot(self.root))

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

    def _stop_data(self, fid: str, revision: int) -> dict[str, Any]:
        view = self.call("read", "review", revision, {"feature_id": fid})["review_feature"]
        return {"feature_id": fid, "reason": "Unacceptable operating cost", "outcome": "NO_GO",
                "basis_digest": view["completion_basis"]}

    def test_discontinue_preserves_failure_and_history_across_clients(self) -> None:
        ids = self._report("artifact-present", "missing.txt")
        fid = ids["feature_id"]
        self.call("write", "verify", 4, ids)
        self.call("write", "working_note", 5, self._note(fid, 5))
        data = self._stop_data(fid, 6)
        before = snapshot(self.root)
        self.call("decide", "discontinue", 6, data, "CONFIRMATION_REQUIRED")
        self.call("write", "discontinue", 6, data, "INVALID_REQUEST")
        for rev, payload, observed, code in (
            (6, data, False, "DECISION_AGREEMENT_REQUIRED"),
            (5, data, True, "STALE_REVISION"),
            (6, {**data, "basis_digest": "0" * 64}, True, "STALE_REVISION"),
            (6, {**data, "outcome": "CLOSED"}, True, "INVALID_REQUEST"),
            (6, {**data, "reason": " "}, True, "INVALID_REQUEST"),
        ):
            with self.assertRaises(ContinuityError) as error:
                self.core.continuity("discontinue", rev, "native", dict(payload), opencode_observed=observed)
            self.assertEqual(error.exception.code, code)
        self.assertEqual(before, snapshot(self.root))
        self.core.continuity("discontinue", 6, "native", data, opencode_observed=True)
        saved = snapshot(self.root)
        old, new = (json.loads(s[".evospec/continuity.json"]) for s in (before, saved))
        for key in set(old) | set(new):
            if key not in ("features", "revision", "documents"):
                self.assertEqual(old.get(key), new.get(key), key)
        self.assertEqual([x["evidence_status"] for x in new["checks"]], ["FAILED"])
        self.assertIn(b"NO-GO", saved["specs/README.md"])
        view = self.call("read", "review", 7, {"feature_id": fid})["review_feature"]
        self.assertEqual(view["status"], "NO_GO")
        self.assertEqual(view["discontinuation"]["revision"], 7)
        self.assertEqual(view["discontinuation"]["source"], "OPENCODE_NATIVE_COMMAND")
        self.assertEqual(view["mandate"]["status"], "DISCONTINUED")
        full = json.loads(protocol(self.root, json.dumps({
            "action": "continuity", "operation": "review", "session_id": "other",
            "expected_revision": 7, "data": {"feature_id": fid},
        })))["continuity"]["review_feature"]
        self.assertFalse(full["tasks"][0]["eligible"])
        self.assertEqual(view["discontinuation"], full["discontinuation"])
        self.assertEqual(view["criteria"][0]["evidence_status"], "FAILED")
        self.assertIsNone(view["acceptance"])
        self.assertEqual(view["closure_history"], [])
        self.assertNotIn("next_task", self.invoke("read", "status"))
        self.assertIsNone(self.core.continuity("status", None, "fresh")["selected_feature_id"])
        for op in ("resume", "implement", "change", "complete"):
            with self.assertRaises(ContinuityError):
                params: dict[str, object] = {"feature_id": fid, **({"phase": "start"} if op == "implement" else {})}
                self.core.continuity(op, 7, "native", params, opencode_observed=True)
        with self.assertRaises(ContinuityError):
            self.core.continuity("discontinue", 7, "native", data, opencode_observed=True)
        self.assertEqual(saved, snapshot(self.root))
        fresh = self.call("write", "specify", 7, {**_SPEC, "title": "New evaluation"})["feature"]
        self.assertNotEqual(fresh["id"], fid)
        self.assertEqual(self.call("read", "review", 8, {"feature_id": fid})["review_feature"]["status"], "NO_GO")

    def test_discontinue_requires_reconciliation_and_recovers_once(self) -> None:
        feature = self.call("write", "specify", 0, _SPEC)["feature"]
        fid = feature["id"]
        work = self.call("write", "implement", 1, {"feature_id": fid, "phase": "start",
                                                  "mode": "ALL", "close_feature": False})
        ids = {"feature_id": fid, "mandate_id": work["feature"]["mandate"]["id"],
               "task_id": feature["tasks"][0]["id"]}
        self.call("write", "implement", 2, {**ids, "phase": "begin"})
        with self.assertRaises(ContinuityError) as unknown:
            self.core.continuity("discontinue", 3, "native", self._stop_data(fid, 3), opencode_observed=True)
        self.assertEqual(unknown.exception.code, "OUTCOME_UNKNOWN")
        self.call("write", "implement", 3, {**ids, "phase": "report", "result": "BLOCKED", "report": "No budget"})
        data = self._stop_data(fid, 4)
        replace = os.replace

        def interrupt(source: Path, target: Path) -> None:
            if Path(target).name == "README.md":
                raise PermissionError("simulated interruption")
            replace(source, target)

        with patch.object(os, "replace", side_effect=interrupt), self.assertRaises(ContinuityError):
            self.core.continuity("discontinue", 4, "native", data, opencode_observed=True)
        self.assertEqual(self.invoke("read", "status")["status"], "RECOVERY_REQUIRED")
        pending = json.loads((self.root / ".evospec/continuity.json").read_bytes())
        pending["pending"]["next_state"]["session_features"] = {}
        with self.assertRaises(ContinuityError):
            validate_continuity_state(pending)
        self.call("write", "resume", 4, {})
        self.assertEqual(self.invoke("read", "status")["feature"]["status"], "NO_GO")
        self.assertEqual(self.invoke("read", "status")["revision"], 5)

    def test_technical_readiness_is_shared_and_does_not_grant_acceptance(self) -> None:
        ids, _ = self._python_check()
        fid = ids["feature_id"]
        self.call("write", "working_note", 4, self._note(fid, 4))
        before = self.invoke("read", "status")["feature"]
        self.assertEqual(before["technical_readiness"]["next_action"], "VERIFY")
        self.assertEqual(before["technical_readiness"]["blockers"][0]["reason"], "MISSING_CHECK")
        self.call("test", "verify", 5, ids)
        saved = snapshot(self.root)
        direct = self.invoke("read", "status")["feature"]
        review = self.call("read", "review", 6, {"feature_id": fid})["review_feature"]
        wire = json.loads(protocol(self.root, json.dumps({
            "action": "continuity", "operation": "status", "session_id": "opencode-fixture",
            "expected_revision": 6, "data": {},
        })))["continuity"]["selected_feature"]
        for field in ("technical_readiness", "human_readiness", "close_readiness"):
            self.assertEqual(direct[field], review[field])
            self.assertEqual(direct[field], wire[field])
        self.assertEqual(direct["technical_readiness"], {"status": "COMPLETE", "blockers": [],
                                                         "next_action": "ACCEPT"})
        self.assertEqual(direct["human_readiness"]["acceptance"], "PENDING")
        self.assertEqual(direct["close_readiness"]["status"], "ACCEPTANCE_REQUIRED")
        self.assertEqual(direct["status"], "OPEN")
        self.assertIsNone(review["acceptance"])
        self.assertEqual(review["closure_history"], [])
        self.call("decide", "complete", 6, {"feature_id": fid}, "CONFIRMATION_REQUIRED")
        self.assertEqual(snapshot(self.root), saved)

    def test_technical_readiness_mixed_review_never_covers_objective_check(self) -> None:
        feature = self.call("write", "specify", 0, {
            **_SPEC, "criteria": [
                {"description": "Review", "check_kind": "review", "check_target": "Inspect format"},
                {"description": "File", "check_kind": "artifact-present", "check_target": "export.csv"},
            ], "tasks": [{"title": "Export", "criteria": [0, 1]}],
        })["feature"]
        work = self.call("write", "implement", 1, {"feature_id": feature["id"], "phase": "start",
                                                  "mode": "ALL", "close_feature": False})
        ids = {"feature_id": feature["id"], "task_id": feature["tasks"][0]["id"],
               "mandate_id": work["feature"]["mandate"]["id"]}
        self.call("write", "implement", 2, {**ids, "phase": "begin"})
        self.call("write", "implement", 3, {**ids, "phase": "report", "result": "SUCCEEDED", "report": "Done"})
        review, artifact = (c["id"] for c in feature["criteria"])
        self.call("write", "verify", 4, {**ids, "criterion_id": review, "report": "Looks correct"})
        pending = self.invoke("read", "status")["feature"]
        self.assertEqual(pending["technical_readiness"]["criterion_id"], artifact)
        self.assertEqual(pending["technical_readiness"]["status"], "BLOCKED")
        self.assertEqual(pending["human_readiness"]["pending_reviews"], 1)
        self.call("write", "verify", 5, {**ids, "criterion_id": artifact})
        failed = self.invoke("read", "status")["feature"]["technical_readiness"]
        self.assertEqual((failed["next_action"], failed["criterion_id"]), ("FIX_CHECK", artifact))
        (self.root / "export.csv").write_text("title", encoding="utf-8")
        self.call("write", "verify", 6, {**ids, "criterion_id": artifact})
        ready = self.invoke("read", "status")
        self.assertEqual(ready["feature"]["technical_readiness"]["status"], "COMPLETE")
        self.assertEqual(ready["feature"]["technical_readiness"]["next_action"], "REVIEW")
        self.assertEqual(ready["feature"]["human_readiness"]["next_review"]["criterion_id"], review)
        self.assertNotIn("next_task", ready)
        self.assertNotIn("next_verification", ready)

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

    def _python_check(self) -> tuple[dict[str, Any], Path]:
        ids = self._report("python-unittest", "tests.test_export")
        (self.root / "tests").mkdir()
        path = self.root / "tests/test_export.py"
        path.write_text(
            "import os, unittest, export\nclass Export(unittest.TestCase):\n"
            "    def test_format(self):\n"
            "        print('sensitive-test-output')\n"
            "        self.assertNotIn('EVOSPEC_FIXTURE_SECRET', os.environ)\n"
            "        self.assertEqual(export.format, 'CSV')\n", encoding="utf-8",
        )
        (self.root / "export.py").write_text("format = 'CSV'", encoding="utf-8")
        return ids, path

    def test_direct_test_observed_reuse_and_changed_inputs(self) -> None:
        ids, path = self._python_check()
        with patch.dict(os.environ, EVOSPEC_FIXTURE_SECRET="fixture-token"):
            reply = self.call("test", "verify", 4, ids)
        observed = reply["observed_test"]
        self.assertEqual((observed["source"], observed["direct_attempt"], observed["evidence_status"]),
                         ("CODEX_DIRECT_OBSERVED", 1, "VERIFIED"))
        ledger = (self.root / ".evospec/continuity.json").read_bytes()
        self.assertNotIn(b"sensitive-test-output", ledger)
        self.assertNotIn(b"fixture-token", ledger)
        with patch("evospec.bounded_check.observe", side_effect=AssertionError("must not run")):
            self.call("test", "verify", 4, ids, "STALE_REVISION")
            reused = self.call("test", "verify", 5, ids)
        self.assertTrue(reused["reused"])
        self.assertEqual(reused["reusable_evidence"]["evidence_ref"], reply["receipt"]["evidence_ref"])
        self.assertEqual((self.root / ".evospec/continuity.json").read_bytes(), ledger)
        (self.root / "export.py").write_text("format = 'PDF'", encoding="utf-8")
        view = json.loads(protocol(self.root, json.dumps({
            "action": "continuity", "session_id": "opencode-fixture", "operation": "review",
            "expected_revision": 5, "data": {"feature_id": ids["feature_id"]},
        })))["continuity"]
        criterion = view["review_feature"]["criteria"][0]
        self.assertEqual(criterion["evidence_status"], "STALE")
        self.assertEqual(view["review_feature"]["technical_readiness"]["next_action"], "VERIFY")
        self.assertEqual(criterion["evidence"]["python_inputs_sha256"], observed["python_inputs_sha256"])
        self.assertNotIn("reusable_evidence", self.call("read", "verify_preflight", 5, ids))
        failed = self.call("test", "verify", 5, ids)["observed_test"]
        self.assertEqual((failed["evidence_status"], failed["exit_code"]), ("FAILED", 1))
        self.assertNotIn("reusable_evidence", self.call("read", "verify_preflight", 6, ids))
        path.write_text(path.read_text().replace("'CSV'", "'PDF'"), encoding="utf-8")
        self.assertEqual(self.call("test", "verify", 6, ids)["observed_test"]["exit_code"], 0)

    def test_direct_test_denied_timeout_and_incomplete_are_pending(self) -> None:
        ids, path = self._python_check()
        before = snapshot(self.root)
        for error in (PermissionError(), subprocess.TimeoutExpired("fixture", 30)):
            with patch("evospec.bounded_check.subprocess.run", side_effect=error):
                self.call("test", "verify", 4, ids, "OBSERVATION_UNAVAILABLE")
        self.assertEqual(snapshot(self.root), before)
        path.write_text("import time; time.sleep(10)", encoding="utf-8")
        with patch("evospec.bounded_check._TIMEOUT_SECONDS", 0.5):
            self.call("test", "verify", 4, ids, "OBSERVATION_UNAVAILABLE")
        for code in ("import os; os._exit(0)", "import unittest", "raise SystemExit(1)"):
            path.write_text(code, encoding="utf-8")
            self.call("test", "verify", 4, ids, "OBSERVATION_UNAVAILABLE")
        self.assertEqual(self.invoke("read", "status")["revision"], 4)
        self.assertEqual(json.loads((self.root / ".evospec/continuity.json").read_bytes())["checks"], [])

    def test_direct_test_requires_supported_target_and_completed_attempt(self) -> None:
        spec = {**_SPEC, "criteria": [{"description": "Export", "check_kind": "python-unittest",
                                       "check_target": "tests.test_export"}]}
        feature = self.call("write", "specify", 0, spec)["feature"]
        work = self.call("write", "implement", 1, {"feature_id": feature["id"], "phase": "start",
                                                  "mode": "ALL", "close_feature": False})
        ids = {"feature_id": feature["id"], "mandate_id": work["feature"]["mandate"]["id"],
               "task_id": feature["tasks"][0]["id"], "criterion_id": feature["criteria"][0]["id"]}
        with patch("evospec.bounded_check.observe", side_effect=AssertionError("must not run")):
            self.call("test", "verify", 2, ids, "OBSERVATION_UNAVAILABLE")

    def test_direct_test_rejects_node_without_a_runner(self) -> None:
        ids = self._report("node-test", "tests/export.test.mjs")
        with patch("evospec.bounded_check.observe", side_effect=AssertionError("must not run")):
            self.call("test", "verify", 4, ids, "UNSUPPORTED_EVIDENCE_METHOD")

    def test_direct_test_rejects_forged_receipts_and_unscoped_execution(self) -> None:
        ids, _ = self._python_check()
        before = snapshot(self.root)
        with patch("evospec.bounded_check.observe", side_effect=AssertionError("must not run")):
            for key in ("command", "check_target", "direct_observation", "exit_code", "output_sha256",
                        "direct_attempt", "report", "shell_observation", "python_inputs_sha256"):
                self.call("test", "verify", 4, {**ids, key: "fake"}, "INVALID_REQUEST")
            self.ordinary("test", "verify", 4, ids, "CONFIRMATION_REQUIRED")
            self.call("test", "verify", 4, {**ids, "mandate_id": "wrong"}, "MANDATE_MISMATCH")
            self.call("test", "verify", 4, {**ids, "feature_id": "wrong"}, "FEATURE_REQUIRED")
            pre = self.call("read", "verify_preflight", 4, ids)
            with self.assertRaises(ContinuityError) as denied:
                self.core.continuity("verify", 4, "fixture", {
                    **ids, "direct_observation": {}, "exit_code": 0, "output_sha256": "0" * 64,
                    "check_target": pre["check_target"], "check_kind": pre["check_kind"],
                })
            self.assertEqual(denied.exception.code, "OBSERVATION_REQUIRED")
        self.assertEqual(snapshot(self.root), before)

    def test_direct_test_drift_before_commit_and_journal_recovery(self) -> None:
        from dataclasses import replace as change
        from evospec.bounded_check import TestScope, observe

        ids, path = self._python_check()
        original = path.read_bytes()
        scope = TestScope(self.root, 4, ids["feature_id"], ids["mandate_id"], ids["task_id"],
                          ids["criterion_id"], "tests.test_export", 1)
        receipt = observe(scope)
        for foreign in (change(scope, root=self.root.parent), change(scope, revision=3),
                        change(scope, attempt=2), change(scope, criterion="other")):
            with patch("evospec.bounded_check.observe", return_value=change(receipt, scope=foreign)):
                self.call("test", "verify", 4, ids, "OBSERVATION_REQUIRED")
        path.write_bytes(original + b"\n")
        with patch("evospec.bounded_check.observe", return_value=receipt):
            self.call("test", "verify", 4, ids, "OBSERVATION_STALE")
        path.write_bytes(original)
        replace = os.replace
        calls = 0

        def interrupt(source: Path, target: Path) -> None:
            nonlocal calls
            if Path(target).name == "continuity.json":
                calls += 1
                if calls == 2:
                    raise PermissionError("fixture")
            replace(source, target)

        with patch.object(os, "replace", side_effect=interrupt):
            self.call("test", "verify", 4, ids, "PUBLICATION_UNCERTAIN")
        with patch("evospec.bounded_check.observe", side_effect=AssertionError("must not rerun")):
            self.call("write", "resume", 4, {})
            self.assertTrue(self.call("test", "verify", 5, ids)["reused"])
        self.assertEqual(len(json.loads((self.root / ".evospec/continuity.json").read_bytes())["checks"]), 1)

    def test_no_manual_or_forged_shell_receipt_and_no_test_execution(self) -> None:
        ids = self._report("python-unittest", "tests.test_export")
        before = snapshot(self.root)
        self.assertEqual(self.call("read", "verify_preflight", 4, ids)["check_kind"], "python-unittest")
        for field in ("output_sha256", "exit_code", "shell_observation", "check_kind", "verification_basis"):
            self.call("write", "verify", 4, {**ids, field: "fake"}, "INVALID_REQUEST")
        self.call("write", "verify", 4, ids, "UNSUPPORTED_EVIDENCE_METHOD")
        self.call("decide", "verify", 4, ids, "CONFIRMATION_REQUIRED")
        self.assertEqual(snapshot(self.root), before)

    def ordinary(self, name: str, op: str, revision: int, data: dict[str, Any], error: str = "") -> dict[str, Any]:
        return self.invoke(name, op, "--ordinary", "--revision", str(revision), "--data", json.dumps(data),
                           error=error)

    def test_ordinary_two_threads_reconcile_and_opencode_reads_same_history(self) -> None:
        spec = {**_SPEC, "criteria": [{"description": "Guide", "check_kind": "artifact-present",
                                       "check_target": "guide.md"}]}
        feature = self.call("write", "specify", 0, spec)["feature"]
        fid = feature["id"]
        selected = {"feature_id": fid}
        self.core.continuity("clarify", 1, "codex:" + _THREAD, {
            **selected, "decision_scope": "FEATURE", "decision_phase": "apply",
            "question": "Format?", "decision": "CSV",
        })
        with patch.dict(os.environ, CODEX_THREAD_ID=_OTHER):
            second = self.call("write", "specify", 2, {**spec, "title": "Other"})["feature"]["id"]
            self.ordinary("write", "use", 3, selected)
        self.ordinary("write", "use", 4, {"feature_id": second})
        with patch.dict(os.environ, CODEX_THREAD_ID=_OTHER):
            plan = {**selected, "plan": "Write guide.md"}
            before = snapshot(self.root)
            self.ordinary("write", "plan", 4, plan, "STALE_REVISION")
            self.assertEqual(snapshot(self.root), before)
            view = self.invoke("read", "status", "--ordinary")
            self.assertEqual((view["revision"], view["feature"]["id"]), (5, fid))
            self.ordinary("write", "plan", 5, plan)
            started = self.ordinary("write", "implement", 6, {
                **selected, "phase": "start", "mode": "ALL", "close_feature": False,
            })
            ids = {**selected, "mandate_id": started["feature"]["mandate"]["id"],
                   "task_id": feature["tasks"][0]["id"]}
            self.ordinary("write", "implement", 7, {**ids, "phase": "begin"})
            (self.root / "guide.md").write_bytes(b"CSV guide")
            self.ordinary("write", "implement", 8, {**ids, "phase": "report", "result": "SUCCEEDED",
                                                   "report": "Created guide.md"})
            check = {**ids, "criterion_id": feature["criteria"][0]["id"]}
            self.assertEqual(self.ordinary("read", "verify_preflight", 9, check)["check_kind"], "artifact-present")
            self.assertEqual(self.ordinary("write", "verify", 9, check)["revision"], 10)
        self.assertEqual(self.invoke("read", "status", "--ordinary")["feature"]["id"], second)

        def opencode(op: str, revision: int, data: dict[str, str]) -> dict[str, Any]:
            request = dict(action="continuity", session_id="opencode-fixture", operation=op,
                           expected_revision=revision, data=data)
            return json.loads(protocol(self.root, json.dumps(request)))["continuity"]

        self.assertEqual(opencode("use", 10, selected)["revision"], 11)
        history = {"decision_view": "history"}
        with patch.dict(os.environ, CODEX_THREAD_ID=_OTHER):
            direct = self.ordinary("read", "status", 11, history)
        other = opencode("status", 11, history)
        self.assertEqual((other["revision"], other["selected_feature_id"]), (11, fid))
        self.assertEqual(other["decision_history"], direct["decision_history"])
        self.assertEqual([item["decision"] for item in direct["decision_history"]], ["CSV"])
        ledger = (self.root / ".evospec/continuity.json").read_bytes()
        with patch.object(sys, "executable", str(Path(__file__).resolve())):
            self.invoke("read", "status", "--ordinary", error="INVALID_PROJECT")
            self.assertEqual(main(("integrate", "--refresh"), StringIO()), 0)
        self.invoke("read", "status", "--ordinary", error="INVALID_PROJECT")
        self.assertEqual(main(("integrate", "--refresh"), StringIO()), 0)
        self.assertEqual(self.invoke("read", "status", "--ordinary")["revision"], 11)
        self.assertEqual(main(("integrate", "codex", "--remove"), StringIO()), 0)
        self.invoke("read", "status", "--ordinary", error="INVALID_PROJECT")
        self.assertEqual(opencode("status", 11, history), other)
        self.assertEqual((self.root / ".evospec/continuity.json").read_bytes(), ledger)

    def test_ordinary_same_revision_has_only_one_writer(self) -> None:
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        fid = self.call("write", "specify", 0, _SPEC)["feature"]["id"]
        ready = Barrier(2, timeout=20)

        def submit(plan: str) -> str:
            args = ("direct", "write", "plan", "--ordinary", "--revision", "1", "--data",
                    json.dumps({"feature_id": fid, "plan": plan}))
            out = StringIO()
            ready.wait()
            code = main(args, out)
            result = json.loads(out.getvalue())
            if code == 0:
                self.assertEqual(result["continuity"]["revision"], 2)
                return "OK"
            return str(result["error"]["code"])

        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(submit, ("First plan", "Second plan")))
        self.assertCountEqual(results, ["OK", "STALE_REVISION"])
        self.assertEqual(self.invoke("read", "status", "--ordinary")["revision"], 2)

    def test_ordinary_never_confirms_or_accepts_executor_metadata(self) -> None:
        fid = self.call("write", "specify", 0, _SPEC)["feature"]["id"]
        selected = {"feature_id": fid}
        before = snapshot(self.root)
        with patch("evospec.direct_confirmation.confirm", side_effect=AssertionError("unexpected UI")):
            for name in ("confirm", "decide"):
                self.ordinary(name, "clarify", 1, {**selected, "decision": "approved"}, "CONFIRMATION_REQUIRED")
        self.ordinary("write", "implement", 1, {**selected, "phase": "start", "close_feature": True},
                      "CONFIRMATION_REQUIRED")
        self.ordinary("write", "implement", 1, {**selected, "phase": "begin"}, "INVALID_REQUEST")
        self.ordinary("write", "verify", 1, selected, "INVALID_REQUEST")
        plan = {**selected, "plan": "Draft"}
        for field in ("actor", "permission", "approved", "threadId", "CODEX_THREAD_ID", "write_granted"):
            self.ordinary("write", "plan", 1, {**plan, field: _THREAD}, "INVALID_REQUEST")
        with patch.object(os, "replace", side_effect=PermissionError("denied")):
            self.ordinary("write", "plan", 1, plan, "WRITE_PERMISSION_DENIED")
        self.assertEqual(before, snapshot(self.root))

    def _note(self, fid: str, revision: int, answer: str = "CSV") -> dict[str, Any]:
        page = self.call("read", "review", revision, {"feature_id": fid, "work_view": "working_notes"})
        return dict(feature_id=fid, question="Format?", answer=answer, note_basis=page["note_basis"])

    def _policy(self, fid: str, rev: int, mode: str) -> None:
        data: dict[str, object] = {"feature_id": fid, "basis_digest": self._stop_data(fid, rev)["basis_digest"],
                "mode": mode, "version": 1}
        self.core.continuity("approval_policy", rev, "native", data, opencode_observed=True)
        self.assertEqual(self.invoke("read", "status")["approval_policy"]["mode"], mode)

    def test_project_policy_groups_independent_notes_and_reuses_agreements_atomically(self) -> None:
        state = self._clarification_history(two=True)
        ledger = self.root / ".evospec/continuity.json"
        ledger.write_bytes(json.dumps(state).encode())
        fid = state["default_feature_id"]
        args: dict[str, object] = {"feature_id": fid, "mode": "GROUPED", "version": 1}
        before = snapshot(self.root)
        self.call("decide", "approval_policy", 3, args, "CONFIRMATION_REQUIRED")
        self.call("write", "approval_policy", 3, args, "INVALID_REQUEST")
        with self.assertRaises(ContinuityError):
            self.core.continuity("approval_policy", 3, "native", args)
        self.call("write", "working_note", 3, {"feature_id": fid, "items": []}, "INVALID_REQUEST")
        self.assertEqual(snapshot(self.root), before)
        self._policy(fid, 3, "GROUPED")
        rows = [{"question": "Delimiter?", "answer": ","}, {"question": "Order?", "answer": "ASC"}]
        batch = {"feature_id": fid, "note_basis": self._note(fid, 4)["note_basis"], "items": rows}
        before = snapshot(self.root)
        for question, code in (("ＦＯＲＭＡＴ?", "DECISION_CONFLICT"), ("order?", "INVALID_REQUEST")):
            bad = {**batch, "items": [*rows, {"question": question, "answer": "PDF"}]}
            self.call("write", "working_note", 4, bad, code)
        self.assertEqual(snapshot(self.root), before)
        rows.append({"question": "Format?", "answer": "CSV"})
        result = self.call("write", "working_note", 4, batch)
        self.assertEqual(result["reused_agreements"], [2])
        self.assertEqual([(n["revision"], n["verified"]) for n in result["working_notes"]], [(5, False)] * 2)
        after = json.loads(ledger.read_bytes())
        self.assertEqual(after["decision_admissions"], state["decision_admissions"])
        self._policy(fid, 5, "STANDARD")
        self.assertEqual(json.loads(ledger.read_bytes())["working_notes"], after["working_notes"])
        self.call("write", "working_note", 6, batch, "INVALID_REQUEST")

    def test_policy_change_invalidates_whole_batch_and_preserves_failure(self) -> None:
        ids = self._report("artifact-present", "missing.txt")
        fid = ids["feature_id"]
        self.call("write", "verify", 4, ids)
        ledger = self.root / ".evospec/continuity.json"
        checks = json.loads(ledger.read_bytes())["checks"]
        self._policy(fid, 5, "GROUPED")
        batch = {"feature_id": fid, "note_basis": self._note(fid, 6)["note_basis"],
                 "items": [{"question": "Format?", "answer": "CSV"}]}
        self._policy(fid, 6, "EXPLICIT")
        self.call("write", "working_note", 6, batch, "STALE_REVISION")
        self.call("write", "working_note", 7, self._note(fid, 7), "CONFIRMATION_REQUIRED")
        with self.assertRaises(ContinuityError) as denied:
            self.core.continuity("clarify", 7, "fixture", {
                "feature_id": fid, "question": "Format?", "decision": "CSV", "decision_phase": "apply",
            })
        self.assertEqual(denied.exception.code, "DECISION_AGREEMENT_REQUIRED")
        self._policy(fid, 7, "GROUPED")
        self.call("write", "working_note", 8, batch, "STALE_REVISION")
        state = json.loads(ledger.read_bytes())
        self.assertEqual(state["checks"], checks)
        self.assertNotIn("working_notes", state)
        state["approval_policies"][0]["version"] = 2
        ledger.write_bytes(json.dumps(state).encode())
        self.call("read", "status", 8, {}, "CORRUPT_CONTINUITY")

    def test_working_note_round_trip_does_not_grant_a_decision(self) -> None:
        fid = self.call("write", "specify", 0, _SPEC)["feature"]["id"]
        data = self._note(fid, 1)
        first = self.call("write", "working_note", 1, data)["working_note"]
        self.assertEqual((first["revision"], first["source"], first["verified"]), (2, "AGENT_REPORTED", False))
        self.assertEqual(self.invoke("read", "status")["feature"]["working_note_count"], 1)
        query = {"feature_id": fid, "work_view": "working_notes"}
        request = dict(action="continuity", operation="review", session_id="opencode-fixture",
                       expected_revision=2, data=query)
        view = json.loads(protocol(self.root, json.dumps(request)))["continuity"]
        self.assertEqual(view["work_items"], [{**first, "current": True, "conflict": False}])
        self.assertEqual(view, self.call("read", "review", 2, query))
        before = snapshot(self.root)
        self.call("write", "working_note", 1, data, "STALE_REVISION")
        self.call("write", "working_note", 2, data, "STALE_REVISION")
        current = self._note(fid, 2)
        for extra in ({}, {"supersedes": first["id"]}, {"source": "HUMAN"}, {"verified": True},
                      {"decision_scope": "PROJECT"}, {"close_feature": True}, {"mandate_id": "fake"}):
            self.call("write", "working_note", 2, {**current, **extra}, "INVALID_REQUEST")
        self.assertEqual(before, snapshot(self.root))
        update = {**current, "answer": "CSV y JSON", "question": " FORMAT? ", "supersedes": first["id"]}
        second = self.call("write", "working_note", 2, update)["working_note"]
        page = self.call("read", "review", 3, query)
        self.assertEqual(page["work_items"], [{**second, "current": True, "conflict": False},
                                             {**first, "current": False, "conflict": False}])
        self.assertEqual(self.call("read", "status", 3, {"decision_view": "current"})["current_decisions"], [])
        self.call("decide", "complete", 3, {"feature_id": fid}, "CONFIRMATION_REQUIRED")

    def test_working_note_preserves_protected_history_and_flags_conflicts(self) -> None:
        state = self._clarification_history(two=True)
        (self.root / ".evospec/continuity.json").write_bytes(json.dumps(state).encode())
        fid = state["default_feature_id"]
        before = snapshot(self.root)
        self.call("write", "working_note", 3, {**self._note(fid, 3, "PDF"), "question": "ＦＯＲＭＡＴ?"},
                  "DECISION_CONFLICT")
        self.assertEqual(before, snapshot(self.root))
        self.call("write", "working_note", 3, {**self._note(fid, 3, ","), "question": "Delimiter?"})
        after = json.loads((self.root / ".evospec/continuity.json").read_bytes())
        self.assertEqual(after["decision_admissions"], state["decision_admissions"])
        self.core.continuity("clarify", 4, "opencode-fixture", {
            "feature_id": fid, "question": "Delimiter?", "decision": "Tab", "decision_phase": "apply",
        })
        page = self.call("read", "review", 5, {"feature_id": fid, "work_view": "working_notes"})
        self.assertTrue(page["work_items"][0]["conflict"])
        self.assertFalse(page["work_items"][0]["current"])

    def test_working_note_rejects_another_project_and_inactive_feature(self) -> None:
        fid = self.call("write", "specify", 0, _SPEC)["feature"]["id"]
        first = self._note(fid, 1)
        other = self.root.parent / "other"
        other.mkdir()
        self.registry.integrate(other, "codex", dry_run=False, remove=False)
        with chdir(other):
            second = self.call("write", "specify", 0, _SPEC)["feature"]["id"]
            self.call("write", "working_note", 1, {**first, "feature_id": second}, "STALE_REVISION")
            self.assertEqual(self.invoke("read", "status")["revision"], 1)
        self.call("write", "specify", 1, {**_SPEC, "title": "Second"})
        self.call("write", "working_note", 2, self._note(fid, 2), "FEATURE_REQUIRED")

    def test_working_note_rejects_corrupt_provenance_or_chain(self) -> None:
        fid = self.call("write", "specify", 0, _SPEC)["feature"]["id"]
        self.call("write", "working_note", 1, self._note(fid, 1))
        raw = (self.root / ".evospec/continuity.json").read_bytes()
        for field, value in (("verified", True), ("source", "HUMAN"), ("revision", True),
                             ("supersedes", "N-" + "0" * 32), ("approved", True)):
            state = json.loads(raw)
            state["working_notes"][0][field] = value
            with self.subTest(field=field), self.assertRaises(ContinuityError) as failure:
                validate_continuity_state(state)
            self.assertEqual(failure.exception.code, "CORRUPT_CONTINUITY")

    def test_working_note_recovers_once_and_pages_history_at_one_revision(self) -> None:
        fid = self.call("write", "specify", 0, _SPEC)["feature"]["id"]
        data = self._note(fid, 1)
        replace = os.replace
        calls = 0

        def interrupt(source: Path, target: Path) -> None:
            nonlocal calls
            calls += 1
            if calls == 2:
                raise PermissionError("fixture interrupts final publication")
            replace(source, target)

        with patch.object(os, "replace", side_effect=interrupt):
            self.call("write", "working_note", 1, data, "PUBLICATION_UNCERTAIN")
        self.assertEqual(self.call("write", "resume", 1, {})["revision"], 2)
        self.call("write", "working_note", 1, data, "STALE_REVISION")
        for revision in range(2, 6):
            self.call("write", "working_note", revision,
                      {**self._note(fid, revision), "question": f"Field {revision}?"})
        query = {"feature_id": fid, "work_view": "working_notes"}
        page = self.call("read", "review", 6, query)
        self.assertEqual((page["work_total"], page["work_next_offset"]), (5, 4))
        last = self.call("read", "review", 6, {**query, "work_offset": 4})
        self.assertEqual([item["revision"] for item in last["work_items"]], [2])
        self.call("read", "review", 5, {**query, "work_offset": 4}, "STALE_REVISION")

    def test_working_note_keeps_evidence_until_explicit_requirement_change(self) -> None:
        ids = self._report("artifact-present", "guide.md")
        (self.root / "guide.md").write_text("CSV", encoding="utf-8")
        self.call("write", "verify", 4, ids)
        fid = ids["feature_id"]
        self.call("write", "working_note", 5, self._note(fid, 5, "JSON"))
        before = self.call("read", "review", 6, {"feature_id": fid})["review_feature"]
        self.assertEqual(before["tasks"][0]["status"], "COMPLETED")
        self.assertEqual(before["mandate"]["id"], ids["mandate_id"])
        self.core.continuity("change", 6, "opencode-fixture", {
            "feature_id": fid, "criteria": [{"id": ids["criterion_id"], "description": "Document JSON export"}],
        })
        after = self.call("read", "review", 7, {"feature_id": fid})["review_feature"]
        self.assertNotEqual(after["tasks"][0]["status"], "COMPLETED")
        criterion = after["criteria"][0]
        self.assertEqual(criterion["historical_evidence"]["stale_reason"], "criterion_changed")
        self.assertTrue(criterion["historical_evidence"]["historical_passed"])
        self.assertEqual(criterion["evidence"]["source"], "TASK_REPORT")
        self.assertEqual(after["working_note_count"], 1)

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
