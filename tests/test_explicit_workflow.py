"""Offline CLI journeys. Host identities are synthetic and never grant approval."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import chdir
from io import StringIO
import json
import os
from pathlib import Path
import socket
from typing import Any
import unittest
from unittest.mock import patch

from evospec.cli import main
from tests._tempdir import TemporaryDirectory, private_fixture_home
from tests.test_explicit_integration import BOTH, snapshot

THREAD = "01234567-1234-1234-1234-123456789abc"
CODEX = ("--client", "codex")
OPEN = ("--client", "opencode")


def spec(title: str, kind: str = "review", target: str = "README.md") -> dict[str, Any]:
    return {"title": title, "outcome": "Export a report.", "plan": "Implement export and documentation.",
            "criteria": [{"description": "Export", "check_kind": kind, "check_target": target},
                         {"description": "Guide", "check_kind": "review", "check_target": "guide"}],
            "tasks": [{"title": "Export", "criteria": [0]}, {"title": "Guide", "criteria": [1]}]}


class ExplicitWorkflowTests(unittest.TestCase):
    def setUp(self) -> None:
        base = Path(self.enterContext(TemporaryDirectory())).resolve()
        home = str(private_fixture_home(base))
        self.enterContext(patch.dict(os.environ, HOME=home, USERPROFILE=home, LOCALAPPDATA=home))
        os.environ.pop("CODEX_THREAD_ID", None)
        self.enterContext(patch.object(socket.socket, "connect", side_effect=AssertionError("network access")))
        self.root = base / "project"
        self.root.mkdir()
        self.enterContext(chdir(self.root))
        self.assertEqual(main(BOTH, StringIO()), 0)
        self.oc = (*OPEN, "--session", self.call(OPEN, "session", "open")["handle"])
        self.local = ("--session", self.call((), "session", "open")["handle"])
        self.ledger = self.root / ".evospec/continuity.json"

    def call(self, client: tuple[str, ...], *args: str, error: str = "", thread: str = THREAD) -> dict[str, Any]:
        output = StringIO()
        argv = (*client, *args, "--json")
        if client == CODEX:
            with patch.dict(os.environ, CODEX_THREAD_ID=thread):
                result = main(argv, output)
        else:
            result = main(argv, output)
        body = json.loads(output.getvalue())
        self.assertEqual(result, 2 if error else 0, (args[0], str(body)[:400]))
        if error:
            self.assertEqual(body["error"]["code"], error, body)
            return body["error"]
        return body.get("continuity", body.get("session"))

    def send(self, client: tuple[str, ...], command: str, revision: int, data: dict[str, Any],
             error: str = "", thread: str = THREAD) -> dict[str, Any]:
        return self.call(client, command, "--revision", str(revision), "--data", json.dumps(data),
                         error=error, thread=thread)

    def compare(self, revision: int, *ids: str) -> None:
        state = json.loads(self.ledger.read_bytes())
        self.assertEqual(state["revision"], revision)
        self.assertEqual(set(state["features"]), set(ids))
        for fid in ids:
            views = [self.call(client, "review", fid, "--revision", str(revision))["review_feature"]
                     for client in (self.local, self.oc, CODEX)]
            for view in views:
                self.assertEqual(view["id"], fid)
                for key in ("criteria", "tasks", "mandate", "close_readiness", "human_readiness", "technical_readiness"):
                    self.assertEqual(view.get(key), views[0].get(key))
        self.assertEqual(json.loads(self.ledger.read_bytes()), state)

    def test_round_trip_and_partial_ownership(self) -> None:
        first = self.send(self.oc, "specify", 0, spec("First"))["feature"]
        fid = first["id"]
        self.compare(1, fid)
        second = self.send(CODEX, "specify", 1, spec("Second"))["feature"]["id"]
        self.compare(2, fid, second)
        self.call(self.local, "use", fid, "--revision", "2")
        self.compare(3, fid, second)
        for client, expected in ((self.oc, fid), (CODEX, second), (self.local, fid)):
            self.assertEqual(self.call(client, "use")["feature"]["id"], expected)
        task, other = first["tasks"]
        request = {"feature_id": fid, "phase": "start", "mode": "PARTIAL", "task_ids": [task["id"]]}
        mandate = self.send(self.local, "implement", 3, request)["feature"]["mandate"]
        self.compare(4, fid, second)
        scope = {"feature_id": fid, "mandate_id": mandate["id"], "task_id": task["id"]}
        begin = {**scope, "phase": "begin"}
        self.send(CODEX, "implement", 4, {**begin, "task_id": other["id"]}, "MANDATE_SCOPE")
        self.send(CODEX, "implement", 4, begin)
        self.compare(5, fid, second)
        report = {**scope, "phase": "report", "result": "SUCCEEDED", "report": "Exported."}
        before = snapshot(self.root)
        self.send(self.oc, "implement", 5, report, "OUTCOME_UNKNOWN")
        self.send(CODEX, "implement", 5, report, "OUTCOME_UNKNOWN", "f" + THREAD[1:])
        self.send(CODEX, "implement", 4, report, "STALE_REVISION")
        self.assertEqual(snapshot(self.root), before)
        self.send(CODEX, "implement", 5, report)
        self.compare(6, fid, second)
        self.send(self.oc, "verify", 6, {**scope, "criterion_id": first["criteria"][0]["id"], "report": "Inspected."})
        self.compare(7, fid, second)
        check, = json.loads(self.ledger.read_bytes())["checks"]
        self.assertEqual((check["source"], check["evidence_status"]), ("CALLER_REPORTED", "REPORTED"))

    def test_denial_interruption_recovery_and_wrong_root(self) -> None:
        draft = spec("First")
        del draft["plan"]
        fid = self.send(CODEX, "specify", 0, draft)["feature"]["id"]
        plan = {"feature_id": fid, "plan": "Export report."}
        other = self.root.parent / "other"
        other.mkdir()
        with chdir(other):
            self.call(CODEX, "list", error="INVALID_PROJECT")
            self.call(self.oc, "list", error="INVALID_PROJECT")
            self.assertEqual(snapshot(other), {})
        self.call(CODEX, "status", error="INVALID_SESSION", thread="")
        self.call(OPEN, "status", error="INVALID_SESSION")
        self.call(("--session", self.oc[-1]), "list", error="INVALID_PROJECT")
        before = snapshot(self.root)
        with patch.object(os, "replace", side_effect=PermissionError("denied")) as replace:
            self.send(self.oc, "plan", 1, plan, "WRITE_PERMISSION_DENIED")
            replace.assert_called_once()
        self.assertEqual(snapshot(self.root), before)
        publish = os.replace

        def interrupt(source: Path, target: Path) -> None:
            if target.is_relative_to(self.root / "specs"):
                raise PermissionError("interrupted")
            publish(source, target)

        with patch.object(os, "replace", side_effect=interrupt):
            self.send(CODEX, "plan", 1, plan, "RECOVERY_INCOMPLETE")
        pending = snapshot(self.root)
        self.send(self.local, "plan", 1, plan, "RECOVERY_REQUIRED")
        self.assertEqual(snapshot(self.root), pending)
        self.send(self.oc, "resume", 1, {})
        self.compare(2, fid)

    def test_same_revision_admits_one_writer(self) -> None:
        def create(client: tuple[str, ...]) -> str:
            output = StringIO()
            main((*client, "specify", "--revision", "0", "--data", json.dumps(spec("Race")), "--json"), output)
            return json.loads(output.getvalue()).get("error", {}).get("code", "OK")

        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(create, (self.local, self.oc)))
        self.assertCountEqual(results, ["OK", "STALE_REVISION"])
        fid, = json.loads(self.ledger.read_bytes())["features"]
        self.compare(1, fid)
