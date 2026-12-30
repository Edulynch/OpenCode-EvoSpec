"""Isolated projects and disposable signing identities. Never use a user's keys."""

from __future__ import annotations

from contextlib import chdir, closing
import sqlite3
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
from typing import Any
import unittest
from unittest.mock import patch

from evospec import delegation_signatures as signing
from evospec.cli import main
from evospec.domain import ContinuityError, validate_continuity_state
from evospec.workflow import WorkflowService
from tests._tempdir import TemporaryDirectory, private_fixture_home

CODEX = "codex:142a0213-52dc-4cc2-82de-54e8c7a09544"
OPENCODE = "cli:opencode:" + "1" * 32


class DelegationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.executable, _ = signing._system_paths()
        if not cls.executable.is_file():
            raise unittest.SkipTest("system OpenSSH is unavailable")
        cls.keys = Path(cls.enterClassContext(TemporaryDirectory())).resolve()
        cls.public: dict[str, str] = {}
        for role in ("owner", "actor", "reviewer", "other"):
            subprocess.run([str(cls.executable), "-q", "-t", "ed25519", "-N", "", "-f", role],
                           cwd=cls.keys, check=True, stdin=subprocess.DEVNULL)
            cls.public[role] = " ".join((cls.keys / (role + ".pub")).read_text().split()[:2])

    def setUp(self) -> None:
        lab = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.root = lab / "project"
        self.root.mkdir()
        self.anchors = lab / "owners"
        self.anchors.mkdir()
        self.enterContext(patch.object(signing, "_system_paths", return_value=(self.executable, self.anchors)))
        self.session = CODEX
        self.rev = 0
        self.spec: dict[str, Any] = {
            "title": "CSV export", "outcome": "Export the data", "plan": "Document CSV.",
            "criteria": [{"description": "Explain CSV", "check_kind": "review", "check_target": "README.md"}],
            "tasks": [{"title": "Document export", "criteria": [0]}],
        }
        self.feature = self.run_core("specify", self.spec)["feature"]
        self.fid = self.feature["id"]
        self.inspect = {"phase": "inspect"}
        status = self.run_core("delegation", self.inspect)
        self.assertEqual(status["delegation"]["state"], "HUMAN_ONLY")
        self.anchor = Path(status["owner_key_path"])
        self.assertEqual(self.anchor.parent, self.anchors)
        self.anchor.write_text(self.public["owner"] + "\n")
        self.grant: dict[str, Any] = {
            "action": "grant", "actor": self.public["actor"], "reviewer": self.public["reviewer"],
            "permissions": ["review", "accept", "close"], "features": "*", "expires_at": None,
            "reason": "Allow routine delivery.",
        }
        self.revoke = {"action": "revoke", "reason": "Return to human decisions."}

    def run_core(self, operation: str, data: dict[str, Any], *, rev: int | None = None) -> dict[str, Any]:
        result: dict[str, Any] = WorkflowService.open(self.root).continuity(
            operation, self.rev if rev is None else rev, self.session, data, compact=True,
        )
        self.rev = result["revision"]
        return result

    def sign(self, preview: dict[str, Any], role: str, key: str | None = None) -> str:
        result = subprocess.run(
            [str(self.executable), "-Y", "sign", "-n", preview["namespaces"][role], "-f", key or role],
            cwd=self.keys, input=preview["signing_text"].encode("ascii"), check=True, capture_output=True,
        )
        return result.stdout.decode("ascii")

    def signed(self, data: dict[str, Any]) -> dict[str, Any]:
        preview = self.run_core("delegation", {**data, "phase": "preview"})
        proofs = {role: self.sign(preview, role) for role in preview["namespaces"]}
        return {**data, "phase": "apply", "signatures": proofs}

    def apply(self, data: dict[str, Any]) -> dict[str, Any]:
        return self.run_core("delegation", self.signed(data))

    def reject(self, data: dict[str, Any], code: str, **kwargs: Any) -> None:
        ledger = self.root / ".evospec/continuity.json"
        before = ledger.read_bytes()
        with self.assertRaises(ContinuityError) as error:
            self.run_core("delegation", data, **kwargs)
        self.assertEqual(error.exception.code, code, str(error.exception))
        self.assertEqual(ledger.read_bytes(), before)

    def test_owner_scope_replacement_revocation_and_restart(self) -> None:
        first = self.apply(self.grant)
        self.assertEqual(first["delegation"]["state"], "ACTIVE")
        self.assertEqual(first["receipt"]["source"], "OWNER_SIGNED")
        self.session = OPENCODE
        narrowed = self.apply({**self.grant, "features": [self.fid], "permissions": ["review"],
                               "expires_at": "2099-01-01T00:00:00Z"})
        self.assertEqual(narrowed["delegation"]["permissions"], ["review"])
        self.assertEqual(narrowed["receipt"]["statement"]["previous"], first["receipt"]["id"])
        self.assertEqual(self.apply(self.revoke)["delegation"]["state"], "REVOKED")
        self.session = CODEX
        history = self.run_core("delegation", {**self.inspect, "offset": 2})
        self.assertEqual(history["event"], first["receipt"])
        self.assertEqual(history["total"], 3)
        self.assertIsNone(history["next_offset"])
        self.assertEqual(history["delegation"]["state"], "REVOKED")
        self.reject({**self.revoke, "phase": "preview"}, "DELEGATION_REQUIRED")

    def test_only_owner_can_grant_change_or_revoke(self) -> None:
        for request in (self.grant, {**self.grant, "permissions": ["close"]}, self.revoke):
            preview = self.run_core("delegation", {**request, "phase": "preview"})
            unsigned = {**request, "phase": "apply"}
            self.reject(unsigned, "INVALID_REQUEST")
            self.reject({**unsigned, "signatures": {"owner": self.sign(preview, "owner", "actor")}}, "SIGNATURE_INVALID")
            signed = self.signed(request)
            self.reject({**signed, "reason": "Another purpose."}, "SIGNATURE_INVALID")
            before = self.rev
            self.run_core("delegation", signed)
            self.reject(signed, "STALE_REVISION", rev=before)

    def test_no_implicit_trust_or_ambiguous_grant(self) -> None:
        preview = {**self.grant, "phase": "preview"}
        for fields in ({"actor": self.public["reviewer"]}, {"reviewer": self.public["owner"]},
                       {"actor": "Kovan"}, {"reviewer": "Vera"}, {"features": []}, {"features": ["009"]},
                       {"permissions": []}, {"permissions": ["review", "review"]}, {"expires_at": True},
                       {"expires_at": "tomorrow"}, {"approval": True}, {"owner": self.public["other"]}):
            self.reject({**preview, **fields}, "INVALID_REQUEST")
        for action in ("release", "deploy", "cancel", "discontinue", "delete", "approval_policy", "constitution"):
            self.reject({**preview, "permissions": [action]}, "INVALID_REQUEST")
        self.reject({**preview, "expires_at": "2001-12-01T00:00:00Z"}, "DELEGATION_EXPIRED")
        self.anchor.unlink()
        self.reject(preview, "OWNER_KEY_REQUIRED")

    def test_signed_history_stays_protected_if_the_owner_key_is_lost(self) -> None:
        self.apply(self.grant)
        self.anchor.unlink()
        for scope in ("revoke", "review,accept,close"):
            self.reject({"phase": "preview", "scope": scope}, "OWNER_KEY_REQUIRED")
        self.anchor.write_text(self.public["owner"])
        self.apply(self.revoke)
        self.anchor.unlink()
        self.reject({"phase": "preview", "scope": "review"}, "OWNER_KEY_REQUIRED")

    def test_invalid_history_is_rejected(self) -> None:
        self.apply(self.grant)
        state = json.loads((self.root / ".evospec/continuity.json").read_bytes())
        state["delegation_history"][0]["statement"]["permissions"] = ["release"]
        with self.assertRaises(ContinuityError) as error:
            validate_continuity_state(state)
        self.assertEqual(error.exception.code, "CORRUPT_CONTINUITY")


    def prepare(self) -> None:
        target = {"feature_id": self.fid}
        started = self.run_core("implement", {**target, "phase": "start", "mode": "ALL"})
        self.scope = {**target, "mandate_id": started["feature"]["mandate"]["id"], "task_id": self.feature["tasks"][0]["id"]}
        self.run_core("implement", {**self.scope, "phase": "begin"})
        (self.root / "README.md").write_text("CSV has a header.\n")
        self.run_core("implement", {**self.scope, "phase": "report", "result": "SUCCEEDED", "report": "Wrote README."})
        self.report = {**self.scope, "criterion_id": self.feature["criteria"][0]["id"],
                       "check_kind": "review", "check_target": "README.md", "report": "CSV header is documented."}
        self.run_core("verify", self.report)

    def decision(self, action: str) -> dict[str, Any]:
        return {
            "action": action, "feature_id": self.fid, "assessment": "FAVORABLE", "reason": "Verified the CSV example.",
            **({"evidence_refs": "all"} if action == "review" else {}),
        }

    def test_actor_cannot_sign_for_reviewer_and_review_is_evidence_bound(self) -> None:
        self.apply(self.grant)
        self.prepare()
        request = self.decision("review")
        preview = self.run_core("delegation", {**request, "phase": "preview"})
        self.assertIn("CSV", preview["signing_text"])
        signed = self.signed(request)
        proofs = signed["signatures"]
        self.reject({**signed, "signatures": {"actor": proofs["actor"]}}, "SIGNATURE_REQUIRED")
        for proof in (self.sign(preview, "reviewer", "actor"), proofs["actor"], self.sign(preview, "reviewer", "other")):
            self.reject({**signed, "signatures": {**proofs, "reviewer": proof}}, "SIGNATURE_INVALID")
        self.reject({**signed, "reason": "Different reason."}, "SIGNATURE_INVALID")
        for verdict in ("REJECTED", "UNAVAILABLE", "AMBIGUOUS", None):
            self.reject({**signed, "assessment": verdict}, "DELEGATION_BLOCKED")
        (self.root / "README.md").write_text("Changed after assessment.")
        self.reject(signed, "REVIEW_EVIDENCE_STALE")


    def test_separate_signed_actions_reach_closed_without_human_verdicts(self) -> None:
        self.apply(self.grant)
        self.prepare()
        self.reject({**self.decision("accept"), "phase": "preview"}, "DELEGATION_BLOCKED")
        receipts = []
        for action in ("review", "accept", "close"):
            if action == "accept":
                self.reject({**self.decision("close"), "phase": "preview"}, "ACCEPTANCE_REQUIRED")
            signed = self.signed(self.decision(action))
            before = self.rev
            result = self.run_core("delegation", signed)
            self.assertEqual(result["status"], "CLOSED" if action == "close" else "OPEN")
            self.assertEqual(result["receipt"]["source"], "DELEGATED")
            self.assertEqual(result["receipt"]["statement"]["action"], action)
            receipts.append(result["receipt"])
            self.reject(signed, "STALE_REVISION", rev=before)
        state = json.loads((self.root / ".evospec/continuity.json").read_bytes())
        for group, event in zip(("review_decisions", "acceptances", "closures"), receipts):
            record = state[group][0]
            self.assertEqual(record["revision"], event["revision"])
            self.assertEqual(record.get("verdict_message_id", record.get("observed_message_id")), "delegated:" + event["id"])
        self.assertEqual(state["closures"][0]["acceptance_id"], state["acceptances"][0]["id"])
        self.assertEqual(self.run_core("delegation", self.inspect)["event"], receipts[-1])


    def test_grant_replacement_review_only_and_revocation_between_transitions(self) -> None:
        self.apply(self.grant)
        self.prepare()
        original = self.signed(self.decision("review"))
        self.apply({**self.grant, "permissions": ["review"]})
        self.reject(original, "SIGNATURE_INVALID")
        verdict = self.apply(self.decision("review"))["receipt"]
        for action in ("accept", "close"):
            self.reject({**self.decision(action), "phase": "preview"}, "DELEGATION_FORBIDDEN")
        self.apply({**self.grant, "permissions": ["accept"]})
        self.apply(self.decision("accept"))
        self.reject({**self.decision("close"), "phase": "preview"}, "DELEGATION_FORBIDDEN")
        self.apply({**self.grant, "permissions": ["close"]})
        close = self.signed(self.decision("close"))
        self.apply(self.revoke)
        self.reject(close, "DELEGATION_REQUIRED")
        ledger = json.loads((self.root / ".evospec/continuity.json").read_bytes())
        self.assertEqual(ledger["features"][self.fid]["status"], "OPEN")
        self.assertEqual(ledger["delegation_history"][2], verdict)
        self.assertEqual(len(ledger["review_decisions"]), 1)
        self.assertEqual(len(ledger["acceptances"]), 1)
        self.assertEqual(ledger["closures"], [])

    def test_changed_file_after_review_blocks_acceptance_and_after_acceptance_blocks_close(self) -> None:
        self.apply(self.grant)
        self.prepare()
        self.apply(self.decision("review"))
        target = self.root / "README.md"
        original = target.read_bytes()
        for action in ("accept", "close"):
            signed = self.signed(self.decision(action))
            target.write_bytes(b"Different CSV")
            self.reject(signed, "REVIEW_EVIDENCE_STALE")
            target.write_bytes(original)
            self.run_core("delegation", signed)

    def test_human_exceptions_allow_ordinary_work_but_never_delegated_review(self) -> None:
        self.apply(self.grant)
        for marker in ("[human-only]", "[participant]", "[product-decision]", "Real participant test"):
            with self.subTest(marker=marker):
                self.feature = self.run_core("specify", {
                    **self.spec, "title": "Measure " + marker, "criteria": [
                        {**self.spec["criteria"][0], "description": marker + " Confirm the export."},
                    ],
                })["feature"]
                self.fid = self.feature["id"]
                self.prepare()
                self.reject({**self.decision("review"), "phase": "preview"}, "HUMAN_REQUIRED")

    def test_reopened_feature_requires_current_cycle(self) -> None:
        self.apply(self.grant)
        self.prepare()
        old = self.signed(self.decision("review"))
        self.run_core("delegation", old)
        self.apply(self.decision("accept"))
        self.apply(self.decision("close"))
        changed = self.run_core("change", {"feature_id": self.fid, "outcome": "Export all selected rows."})
        self.assertEqual(changed["feature"]["cycle"], 2)
        self.reject(old, "DELEGATION_BLOCKED")
        self.assertEqual(self.run_core("delegation", self.inspect)["event"]["statement"]["cycle"], 1)


    def test_registered_clients_share_signed_history_and_preserve_default_flow(self) -> None:
        home = str(private_fixture_home(self.root.parent))
        self.enterContext(patch.dict(os.environ, HOME=home, USERPROFILE=home, LOCALAPPDATA=home))
        os.environ.pop("CODEX_THREAD_ID", None)
        self.enterContext(chdir(self.root))
        self.assertEqual(main(("init", "--agent", "opencode", "--agent", "codex"), StringIO()), 0)
        codex = ("--client", "codex")
        opencode = ("--client", "opencode")

        def cli(client: tuple[str, ...], *args: str, error: str = "") -> dict[str, Any]:
            output = StringIO()
            with patch.dict(os.environ, {"CODEX_THREAD_ID": CODEX[6:]} if client == codex else {}):
                code = main((*client, *args, "--json"), output)
            body = json.loads(output.getvalue())
            self.assertEqual(code, 2 if error else 0, body)
            if error:
                self.assertEqual(body["error"]["code"], error, body)
                return body["error"]
            return body.get("continuity", body.get("session"))

        def submit(client: tuple[str, ...], data: dict[str, Any]) -> dict[str, Any]:
            args = ("delegation", "--revision", str(self.rev), "--data")
            preview = cli(client, *args, json.dumps({**data, "phase": "preview"}))
            signatures = {role: self.sign(preview, role) for role in preview["namespaces"]}
            payload = json.dumps({**data, "phase": "apply", "signatures": signatures})
            result = cli(client, *args, payload)
            self.rev = result["revision"]
            return result["receipt"]

        oc = (*opencode, "--session", cli(opencode, "session", "open")["handle"])
        self.assertNotIn("delegation", cli(codex, "status"))
        self.assertEqual(cli(oc, "delegation")["delegation"]["state"], "HUMAN_ONLY")
        cli((), "delegation", "--revision", str(self.rev), "--data",
            json.dumps({**self.grant, "phase": "preview"}), error="INVALID_REQUEST")
        cli(codex, "delegation", "--data", json.dumps({**self.grant, "phase": "apply"}), error="INVALID_REQUEST")
        grant = submit(oc, self.grant)
        before = cli(codex, "implement", "--revision", str(self.rev), "--data",
                     json.dumps({"phase": "preflight", "feature_id": self.fid}))
        self.assertEqual(before["delegation"]["grant_id"], grant["id"])
        self.assertEqual(before["delegation"]["reviewer"], self.public["reviewer"])
        self.prepare()
        for client, action in ((codex, "review"), (oc, "accept"), (codex, "close")):
            receipt = submit(client, self.decision(action))
            for other in (codex, (*opencode, "--session", cli(opencode, "session", "open")["handle"])):
                self.assertEqual(cli(other, "delegation")["event"], receipt)
                result = cli(other, "review", self.fid)
                self.assertEqual(result["delegation"]["last_decision"]["action"], action)
                self.assertEqual(result["delegation"]["last_decision"]["actor"], self.public["actor"])
                if action != "review":
                    self.assertEqual(result["review_feature"]["human_readiness"]["acceptance_source"], "DELEGATED")
        self.assertEqual(cli(oc, "review", self.fid)["review_feature"]["status"], "CLOSED")
        submit(codex, self.revoke)
        self.assertEqual(cli(oc, "status")["delegation"]["state"], "REVOKED")


    def test_session_project_and_feature_boundaries(self) -> None:
        signed = self.signed(self.grant)
        self.session = OPENCODE
        self.reject(signed, "SIGNATURE_INVALID")
        self.session = CODEX
        original = self.root
        self.root = self.root.parent / "another"
        self.root.mkdir()
        self.rev = 0
        self.run_core("specify", self.spec)
        foreign = self.run_core("delegation", self.inspect)
        Path(foreign["owner_key_path"]).write_text(self.public["owner"])
        self.reject(signed, "SIGNATURE_INVALID")
        self.root = original
        self.apply({**self.grant, "features": [self.fid]})
        other = self.run_core("specify", {**self.spec, "title": "Another export"})["feature"]["id"]
        status = self.run_core("delegation", {**self.inspect, "feature_id": other})
        self.assertEqual(status["delegation"]["state"], "OUT_OF_SCOPE")
        self.reject({**self.decision("accept"), "phase": "preview", "feature_id": other}, "DELEGATION_REQUIRED")

    def test_expiry_and_directory_substitution_fail_closed(self) -> None:
        self.apply({**self.grant, "expires_at": "2099-12-31T00:00:00Z"})
        self.prepare()
        signed = self.signed(self.decision("review"))
        with patch("evospec.delegation._expired", return_value=True):
            self.assertEqual(self.run_core("delegation", self.inspect)["delegation"]["state"], "EXPIRED")
            self.reject(signed, "DELEGATION_REQUIRED")
        with patch("evospec.delegation.project_directory_id", return_value=(11, 22)):
            self.reject(signed, "DELEGATION_REQUIRED")
        self.anchor.write_text(self.public["other"])
        self.reject(signed, "DELEGATION_REQUIRED")
        self.anchor.unlink()
        self.reject(signed, "DELEGATION_REQUIRED")
        self.assertEqual(self.run_core("delegation", self.inspect)["event"]["source"], "OWNER_SIGNED")

    def test_final_guard_rechecks_expiry_and_files(self) -> None:
        from evospec import delegation
        from evospec.persistence import ContinuityPersistence

        self.apply({**self.grant, "expires_at": "2099-12-31T00:00:00Z"})
        self.prepare()
        signed = self.signed(self.decision("review"))
        commit = ContinuityPersistence.commit

        def expire(*args: Any, **kwargs: Any) -> None:
            with patch.object(delegation, "_expired", return_value=True):
                commit(*args, **kwargs)

        def drift(*args: Any, **kwargs: Any) -> None:
            (self.root / "README.md").write_bytes(b"changed before journal")
            commit(*args, **kwargs)

        with patch.object(ContinuityPersistence, "commit", expire):
            self.reject(signed, "DELEGATION_REQUIRED")
        with patch.object(ContinuityPersistence, "commit", drift):
            self.reject(signed, "REVIEW_EVIDENCE_STALE")

    def test_missing_failed_or_stale_mandatory_check(self) -> None:
        self.apply(self.grant)
        self.feature = self.run_core("specify", {
            **self.spec, "title": "Export with a required artifact",
            "criteria": [*self.spec["criteria"], {"description": "Sample CSV", "check_kind": "artifact-present",
                                                  "check_target": "sample.csv"}],
            "tasks": [{"title": "Write sample", "criteria": [0, 1]}],
        })["feature"]
        self.fid = self.feature["id"]
        self.prepare()
        data = {**self.decision("review"), "phase": "preview"}
        self.reject(data, "DELEGATION_BLOCKED")
        verify = {**self.scope, "criterion_id": self.feature["criteria"][1]["id"],
                  "check_kind": "artifact-present", "check_target": "sample.csv"}
        self.run_core("verify", verify)
        self.reject(data, "DELEGATION_BLOCKED")
        sample = self.root / "sample.csv"
        sample.write_bytes(b"before")
        self.run_core("verify", verify)
        signed = self.signed(self.decision("review"))
        sample.write_bytes(b"after")
        self.reject(signed, "DELEGATION_BLOCKED")
        self.run_core("verify", verify)
        self.reject(signed, "SIGNATURE_INVALID")
        self.apply(self.decision("review"))
        self.apply(self.decision("accept"))
        sample.unlink()
        self.reject({**self.decision("close"), "phase": "preview"}, "DELEGATION_BLOCKED")

    def test_mixed_reports_allow_selected_review_and_require_person_for_remainder(self) -> None:
        self.apply(self.grant)
        self.feature = self.run_core("specify", {
            **self.spec, "title": "Mixed approval",
            "criteria": [*self.spec["criteria"], {**self.spec["criteria"][0], "description": "[participant] Confirm CSV"}],
            "tasks": [{"title": "Prepare sample", "criteria": [0, 1]}],
        })["feature"]
        self.fid = self.feature["id"]
        self.prepare()
        self.run_core("verify", {**self.report, "criterion_id": self.feature["criteria"][1]["id"]})
        self.reject({**self.decision("review"), "phase": "preview"}, "HUMAN_REQUIRED")
        view = self.run_core("review", {"feature_id": self.fid})["review_feature"]
        ref = view["pending_review_decisions"][0]["evidence_ref"]
        for refs in ([ref, ref], [], ["unknown"]):
            self.reject({**self.decision("review"), "phase": "preview", "evidence_refs": refs},
                        "REVIEW_EVIDENCE_STALE" if refs == ["unknown"] else "INVALID_REQUEST")
        self.apply({**self.decision("review"), "evidence_refs": [ref]})
        self.reject({**self.decision("accept"), "phase": "preview"}, "DELEGATION_BLOCKED")
        self.reject({**self.decision("review"), "phase": "preview"}, "HUMAN_REQUIRED")
        self.assertEqual(self.run_core("review", {"feature_id": self.fid})["review_feature"]
                         ["human_readiness"]["pending_reviews"], 1)

    def test_rejected_report_cannot_be_overridden_and_default_is_human(self) -> None:
        self.prepare()
        request = {**self.decision("review"), "phase": "preview"}
        self.reject(request, "DELEGATION_REQUIRED")
        feature = self.run_core("review", {"feature_id": self.fid})["review_feature"]
        row = feature["pending_review_decisions"][0]
        fields: dict[str, object] = {
            "feature_id": self.fid, "mandate_id": self.scope["mandate_id"],
            "basis_digest": feature["completion_basis"], "verdict_message_id": "chat:fixture-rejection",
            "decisions": [{"criterion_id": row["criterion_id"], "evidence_ref": row["evidence_ref"],
                           "decision": "REJECTED", "reason": "Missing example"}],
        }
        WorkflowService.open(self.root).continuity("review_decision", self.rev, self.session, fields, opencode_observed=True)
        self.rev += 1
        self.apply(self.grant)
        self.reject(request, "DELEGATION_BLOCKED")

    def test_journal_recovery_preserves_one_exact_signed_verdict(self) -> None:
        from evospec.persistence import ContinuityPersistence

        self.apply(self.grant)
        self.prepare()
        signed = self.signed(self.decision("review"))
        with patch.object(ContinuityPersistence, "recover_pending", side_effect=RuntimeError("interrupted after journal")):
            with self.assertRaisesRegex(RuntimeError, "interrupted"):
                self.run_core("delegation", signed)
        self.assertEqual(self.run_core("status", {})["status"], "RECOVERY_REQUIRED")
        self.reject(signed, "RECOVERY_REQUIRED")
        self.run_core("resume", {})
        audit = self.run_core("delegation", self.inspect)
        self.assertEqual(audit["total"], 2)
        self.assertEqual(audit["event"]["signatures"], {
            role: proof.replace("\r\n", "\n") for role, proof in signed["signatures"].items()
        })
        self.reject(signed, "DELEGATION_BLOCKED")
        state = json.loads((self.root / ".evospec/continuity.json").read_bytes())
        self.assertEqual(len(state["review_decisions"]), 1)
        state["delegation_history"].pop()
        with self.assertRaises(ContinuityError):
            validate_continuity_state(state)


    def test_observed_test_alone_requires_independent_acceptance_and_fresh_inputs(self) -> None:
        from evospec.cli_workflow import record_python_check, verification_context

        self.apply({**self.grant, "permissions": ["accept", "close"]})
        self.feature = self.run_core("specify", {
            **self.spec, "title": "Check the export", "criteria": [
                {"description": "Correct delimiter", "check_kind": "python-unittest", "check_target": "tests.test_csv"},
            ],
        })["feature"]
        self.fid = self.feature["id"]
        start = self.run_core("implement", {"feature_id": self.fid, "phase": "start", "mode": "ALL"})
        scope = {"feature_id": self.fid, "mandate_id": start["feature"]["mandate"]["id"],
                 "task_id": self.feature["tasks"][0]["id"]}
        self.run_core("implement", {**scope, "phase": "begin"})
        tests = self.root / "tests"
        tests.mkdir()
        source = self.root / "export.py"
        source.write_bytes(b"delimiter = ','\n")
        (tests / "test_csv.py").write_bytes(
            b"import unittest, export\nclass Csv(unittest.TestCase):\n"
            b"    def test_format(self):\n        self.assertEqual(export.delimiter, ',')\n"
        )
        self.run_core("implement", {**scope, "phase": "report", "report": "Implemented CSV.", "result": "SUCCEEDED"})
        ids: dict[str, object] = {**scope, "criterion_id": self.feature["criteria"][0]["id"]}
        core = WorkflowService.open(self.root)
        pre, fields = verification_context(core, self.session, self.rev, ids, "test")
        result: dict[str, Any] = record_python_check(core, self.root, self.session, self.rev, ids, pre, fields, lambda: None)
        self.rev = result["revision"]
        self.assertEqual(result["observed_test"]["evidence_status"], "VERIFIED")
        self.reject({**self.decision("accept"), "phase": "apply", "signatures": {}}, "SIGNATURE_REQUIRED")
        self.apply(self.decision("accept"))
        signed = self.signed(self.decision("close"))
        source.write_bytes(b"delimiter = ';'\n")
        self.reject(signed, "DELEGATION_BLOCKED")
        source.write_bytes(b"delimiter = ','\n")
        self.assertEqual(self.run_core("delegation", signed)["status"], "CLOSED")

    def test_new_grant_cannot_turn_an_attested_implementer_into_the_reviewer(self) -> None:
        self.apply(self.grant)
        self.prepare()
        self.apply(self.decision("review"))
        self.apply({**self.grant, "actor": self.public["other"], "reviewer": self.public["actor"]})
        self.reject({**self.decision("accept"), "phase": "preview"}, "SELF_REVIEW")

    def test_unavailable_report_target_and_changed_scope_need_new_evidence(self) -> None:
        self.apply(self.grant)
        self.prepare()
        target = self.root / "README.md"
        target.unlink()
        self.run_core("verify", self.report)
        self.reject({**self.decision("review"), "phase": "preview"}, "DELEGATION_BLOCKED")
        target.write_bytes(b"Available now.")
        self.reject({**self.decision("review"), "phase": "preview"}, "REVIEW_EVIDENCE_STALE")
        self.run_core("verify", self.report)
        signed = self.signed(self.decision("review"))
        folder = self.root / "specs" / self.feature["directory"]
        spec = folder / "spec.md"
        spec.write_bytes(spec.read_bytes().replace(b"Export the data", b"Export all data"))
        self.reject(signed, "DOCUMENT_DIVERGED")

    def test_no_wire_write_or_substitute_consent(self) -> None:
        from evospec.agent_protocol import execute

        payload = {"action": "continuity", "operation": "delegation", "expected_revision": self.rev,
                   "session_id": CODEX, "data": self.signed(self.grant)}
        before = (self.root / ".evospec/continuity.json").read_bytes()
        self.assertEqual(json.loads(execute(self.root, json.dumps(payload)))["error"]["code"], "INVALID_REQUEST")
        for key in ("observed_message_id", "source", "agent_relay", "terminal_receipt", "session_id"):
            self.reject({**self.grant, "phase": "apply", key: "trusted"}, "INVALID_REQUEST")
        self.assertEqual((self.root / ".evospec/continuity.json").read_bytes(), before)


    def test_grouped_delegation_then_human_completion_preserves_both_sources(self) -> None:
        from evospec.chat_review import proposal
        from evospec.integrations import project_directory_id

        self.apply({**self.grant, "permissions": ["review"]})
        self.feature = self.run_core("specify", {
            **self.spec, "title": "Shared criterion", "tasks": [
                {"title": "Document header", "criteria": [0]}, {"title": "Document values", "criteria": [0]},
            ],
        })["feature"]
        self.fid = self.feature["id"]
        self.prepare()
        second = {**self.scope, "task_id": self.feature["tasks"][1]["id"]}
        self.run_core("implement", {**second, "phase": "begin"})
        self.run_core("implement", {**second, "phase": "report", "result": "SUCCEEDED", "report": "Documented values."})
        self.run_core("verify", {**self.report, **second, "report": "Example values are included."})
        event = self.apply(self.decision("review"))["receipt"]
        self.assertEqual(len(event["statement"]["review_refs"]), 2)
        self.apply(self.revoke)
        feature = self.run_core("review", {"feature_id": self.fid})["review_feature"]
        preview = proposal(self.root, project_directory_id(self.root), self.session, self.rev, feature, "close")
        result = WorkflowService.open(self.root).continuity(
            "complete", self.rev, self.session, {"feature_id": self.fid, "scope": "close"},
            agent_relay=str(preview["proposal_id"]),
        )
        self.assertEqual(result["revision"], self.rev + 1)
        ledger = json.loads((self.root / ".evospec/continuity.json").read_bytes())
        self.assertTrue(ledger["closures"][0]["observed_message_id"].startswith("agent-relay:"))
        self.assertEqual({row["verdict_message_id"] for row in ledger["review_decisions"]}, {"delegated:" + event["id"]})
        self.assertEqual(len(ledger["delegation_history"]), 3)


class ChatDelegationTests(unittest.TestCase):
    """Exercise registered clients without any signing tools or administrative setup."""

    def setUp(self) -> None:
        lab = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.root = lab / "project"
        self.root.mkdir()
        self.enterContext(chdir(self.root))
        home = str(private_fixture_home(lab))
        self.enterContext(patch.dict(os.environ, HOME=home, USERPROFILE=home, LOCALAPPDATA=home))
        os.environ.pop("CODEX_THREAD_ID", None)
        self.enterContext(patch.object(signing, "_system_paths", return_value=(lab / "missing", lab / "keys")))
        self.assertEqual(main(("init", "--agent", "codex", "--agent", "opencode"), StringIO()), 0)
        self.cx = ("--client", "codex")
        oc = ("--client", "opencode")
        self.oc = (*oc, "--session", self.cli(oc, "session", "open")["handle"])
        self.all = "review,accept,close"
        self.rev = 0
        self.feature = self.write(self.cx, "specify", {
            "title": "CSV", "outcome": "Explain CSV format", "plan": "Document the format",
            "criteria": [{"description": "CSV header", "check_kind": "review", "check_target": "README.md"}],
            "tasks": [{"title": "Document CSV", "criteria": [0]}],
        })["feature"]
        self.fid = self.feature["id"]
        self.ledger = self.root / ".evospec/continuity.json"

    def cli(self, client: tuple[str, ...], *args: str, error: str = "") -> dict[str, Any]:
        output = StringIO()
        before = self.ledger.read_bytes() if error else None
        with patch.dict(os.environ, {"CODEX_THREAD_ID": CODEX[6:]} if client == self.cx else {}):
            code = main((*client, *args, "--json"), output)
        reply = json.loads(output.getvalue())
        self.assertEqual(code, 2 if error else 0, reply)
        if error:
            self.assertEqual(reply["error"]["code"], error, reply)
            self.assertEqual(self.ledger.read_bytes(), before)
            return reply["error"]
        return reply.get("continuity", reply.get("session"))

    def write(self, client: tuple[str, ...], command: str, data: dict[str, Any], error: str = "") -> dict[str, Any]:
        result = self.cli(client, command, "--revision", str(self.rev), "--data", json.dumps(data), error=error)
        if not error:
            self.rev = result["revision"]
        return result

    def grant(self, scope: str, client: tuple[str, ...] | None = None) -> dict[str, Any]:
        host = client or self.cx
        args = ("delegation", "--propose", scope)
        before = self.ledger.read_bytes()
        preview = self.cli(host, *args)
        self.assertEqual(self.ledger.read_bytes(), before)
        self.assertEqual(preview["revision"], self.rev)
        self.assertIn("cannot authenticate", preview["trust"])
        result = self.cli(host, *args, "--revision", str(self.rev), "--relay", preview["proposal_id"])
        self.rev += 1
        self.assertEqual(result["revision"], self.rev)
        self.assertEqual(result["receipt"]["source"], "AGENT_RELAYED")
        self.assertEqual(result["receipt"]["id"], preview["proposal_id"])
        self.assertEqual(result["receipt"]["statement"], preview["statement"])
        return result

    def prepare(self) -> None:
        target = {"feature_id": self.fid}
        start = self.write(self.cx, "implement", {**target, "phase": "start", "mode": "ALL"})
        scope = {**target, "mandate_id": start["feature"]["mandate"]["id"], "task_id": self.feature["tasks"][0]["id"]}
        self.write(self.cx, "implement", {**scope, "phase": "begin"})
        (self.root / "README.md").write_bytes(b"Documented CSV.")
        self.write(self.cx, "implement", {**scope, "phase": "report", "result": "SUCCEEDED", "report": "CSV done."})
        self.report = {**scope, "criterion_id": self.feature["criteria"][0]["id"], "report": "CSV has a header."}
        self.write(self.cx, "verify", self.report)

    def decision(self, action: str) -> dict[str, Any]:
        return {"phase": "preview", "feature_id": self.fid, "action": action, "reason": "Checked the CSV header.",
                "assessment": "FAVORABLE", **({"evidence_refs": "all"} if action == "review" else {})}

    def apply_decision(self, action: str) -> dict[str, Any]:
        request = self.decision(action)
        preview = self.write(self.oc, "delegation", request)
        result = self.write(self.oc, "delegation", {**request, "phase": "apply", "proposal_id": preview["proposal_id"]})
        event = result["receipt"]
        self.assertEqual(event["source"], "DELEGATED")
        self.assertEqual(event["id"], preview["proposal_id"])
        self.assertEqual(event["statement"]["actor"], [CODEX])
        self.assertTrue(event["statement"]["reviewer"].startswith("cli:opencode:"))
        self.assertEqual(event, self.cli(self.cx, "delegation")["event"])
        return result

    def prepare_kit(self, title: str, *, mixed: bool = False) -> None:
        descriptions = ["Check the 60-second timer and five blank sheets"]
        if mixed:
            descriptions.append("Score results from five real participants")
        self.feature = self.write(self.cx, "specify", {
            "title": title, "outcome": "Prepare the evaluation materials.",
            "criteria": [{"description": text, "check_kind": "review", "check_target": "kit.md"}
                         for text in descriptions],
            "tasks": [{"title": "Check kit", "criteria": list(range(len(descriptions)))}],
        })["feature"]
        self.fid = self.feature["id"]
        start = self.write(self.cx, "implement", {"feature_id": self.fid, "phase": "start", "mode": "ALL"})
        scope = {"feature_id": self.fid, "mandate_id": start["feature"]["mandate"]["id"],
                 "task_id": self.feature["tasks"][0]["id"]}
        self.write(self.cx, "implement", {**scope, "phase": "begin"})
        (self.root / "kit.md").write_bytes(b"Timer: 60 seconds. Blank sheets: 5. Attempts: 0.")
        self.write(self.cx, "implement", {**scope, "phase": "report", "result": "SUCCEEDED", "report": "Kit ready."})
        for criterion in self.feature["criteria"]:
            self.write(self.cx, "verify", {**scope, "criterion_id": criterion["id"], "report": "Kit ready. No scores."})

    def test_kit_title_does_not_reserve_materials_for_a_human(self) -> None:
        self.grant(self.all)
        for title in ("Prepare a kit for five real participants", "Prepare an evaluation kit"):
            with self.subTest(title=title):
                self.prepare_kit(title)
                self.apply_decision("review")
                self.apply_decision("accept")
                self.assertEqual(self.apply_decision("close")["status"], "CLOSED")

    def test_advisor_policy_and_evidence_guards(self) -> None:
        self.write(self.cx, "delegation", {"phase": "activate"})
        self.prepare()
        request = {**self.decision("review"), "advisor": True}
        preview = self.write(self.cx, "delegation", request)
        self.assertEqual(preview["advisor_request"]["criteria"][0]["description"], "CSV header")
        self.assertEqual(len(preview["advisor_request"]["reports"]), 1)
        apply = {**request, "phase": "apply", "proposal_id": preview["proposal_id"]}
        self.write(self.cx, "delegation", apply, "ADVISOR_UNAVAILABLE")
        self.write(self.cx, "delegation", {**apply, "advisor": "FAVORABLE"}, "ADVISOR_DISABLED")
        self.write(self.cx, "delegation", {**apply, "reason": "Different."}, "STALE_PROPOSAL")

        def policy(value: str, *args: str) -> dict[str, Any]:
            self.assertEqual(main(("integrate", *args, "--reviewer", value), StringIO()), 0)
            return self.cli(self.cx, "delegation")["delegation"]

        strict = "INDEPENDENT_SESSION"
        default = "INDEPENDENT_ADVISOR"
        self.assertEqual(self.cli(self.cx, "delegation")["delegation"]["reviewer"], default)
        self.assertEqual(policy(strict, "--global")["reviewer"], strict)
        self.write(self.cx, "delegation", apply, "ADVISOR_DISABLED")
        self.assertEqual(policy(default)["review_policy_source"], "project")
        self.write(self.cx, "delegation", apply, "ADVISOR_UNAVAILABLE")
        self.assertEqual(policy("inherit")["reviewer"], strict)
        self.assertEqual(policy(default, "--global")["reviewer"], default)
        self.assertEqual(policy(strict)["reviewer"], strict)
        self.write(self.cx, "delegation", request, "ADVISOR_DISABLED")
        self.write(self.cx, "delegation", self.decision("review"), "SELF_REVIEW")
        self.assertEqual(policy("inherit")["review_policy_source"], "global")
        (self.root / "README.md").write_bytes(b"Changed")
        self.write(self.cx, "delegation", apply, "REVIEW_EVIDENCE_STALE")
        self.grant("revoke")
        self.write(self.cx, "delegation", request, "DELEGATION_REQUIRED")

    def test_opencode_advisor_requires_parent_session_and_unique_verdict(self) -> None:
        from evospec.advisor import verify

        os.environ.pop("XDG_DATA_HOME", None)
        os.environ.pop("OPENCODE_DB", None)
        folder = Path.home() / ".local/share/opencode"
        folder.mkdir(parents=True)
        proposal = "a" * 64
        child = "ses_child"
        parent = "ses_parent"
        with closing(sqlite3.connect(folder / "opencode.db")) as db:
            db.executescript("""
                CREATE TABLE session_v2(id,parent_id,directory,agent,fork_session_id,idle_outcome);
                CREATE TABLE session_message(session_id,id,seq,type,data);
                CREATE TABLE session_part(session_id,type,message_id,data);
            """)
            db.execute("INSERT INTO session_v2 VALUES(?,NULL,?,NULL,NULL,NULL)", (parent, str(self.root)))
            db.execute("INSERT INTO session_v2 VALUES(?,?,?,'explore',NULL,'succeeded')",
                       (child, parent, str(self.root)))
            for i, (kind, data) in enumerate((
                ("user", {"text": proposal}), ("assistant", {"agent": "explore", "finish": "stop"}), ("idle", {}),
            )):
                db.execute("INSERT INTO session_message VALUES(?,?,?,?,?)", (child, i, i, kind, json.dumps(data)))
            db.execute("INSERT INTO session_part VALUES(?,'text',1,?)",
                       (child, json.dumps({"text": "EVOSPEC FAVORABLE " + proposal})))
            db.commit()

            def blocked() -> None:
                with self.assertRaises(ContinuityError):
                    verify(self.root, OPENCODE, proposal)

            blocked()
            tool = {"name": "shell", "state": {"status": "completed",
                    "input": {"command": "evospec --client opencode session open --json"},
                    "content": [{"type": "text", "text": "oc1." + "1" * 32 + "." + "2" * 64}]}}
            db.execute("INSERT INTO session_part VALUES(?,'tool',0,?)", (parent, json.dumps(tool)))
            db.commit()
            self.assertEqual(verify(self.root, OPENCODE, proposal)["child"], child)
            with self.assertRaises(ContinuityError):
                verify(self.root, "cli:opencode:" + "3" * 32, proposal)
            with self.assertRaises(ContinuityError):
                verify(self.root.parent, OPENCODE, proposal)
            db.execute("INSERT INTO session_part VALUES(?,'tool',2,'{}')", (child,))
            db.commit()
            blocked()
            db.execute("DELETE FROM session_part WHERE session_id=? AND type='tool'", (child,))
            db.execute("INSERT INTO session_v2 VALUES('ses_other',?,?,'explore',NULL,'succeeded')",
                       (parent, str(self.root)))
            db.execute("INSERT INTO session_message VALUES('ses_other',0,0,'user',?)",
                       (json.dumps({"text": proposal}),))
            db.commit()
            blocked()

    def test_opencode_private_advisor_requires_bound_executor_and_isolated_sibling(self) -> None:
        from hashlib import sha256

        from evospec.advisor import verify

        base = Path.home() / ".local/share/olympus"
        folder = base / "opencode"
        folder.mkdir(parents=True)
        self.enterContext(patch.dict(os.environ, XDG_DATA_HOME=str(base), OPENCODE_DB=str(folder / "opencode.db")))
        proposal = "a" * 64
        nonce = OPENCODE.split(":")[-1]
        digest = sha256(f"olympus-v1:ses_root:ses_worker:{nonce}:{proposal}".encode()).hexdigest()
        preview = {"revision": 7, "proposal_id": proposal, "olympus_binding": digest,
                   "advisor_request": {"opencode_sibling": "olympus-v1"},
                   "statement": {"session_id": OPENCODE, "reviewer": "INDEPENDENT_ADVISOR"}}
        command = """'{"phase":"preview","advisor":true}' | evospec --client opencode """ \
                  "--session OLYMPUS_SESSION delegation --revision 7 --data - --json"
        tool = {"name": "shell", "state": {"status": "completed", "input": {"command": command},
                "metadata": {"exit": 0, "truncated": False},
                "content": [{"type": "text", "text": json.dumps({"continuity": preview})}]}}
        with closing(sqlite3.connect(folder / "opencode.db")) as db:
            db.executescript("""
                CREATE TABLE session_v2(id,parent_id,directory,agent,fork_session_id,idle_outcome,
                                        metadata,permission,time_created);
                CREATE TABLE session_message(session_id,id,seq,type,data);
                CREATE TABLE session_part(session_id,type,message_id,data,time_created);
            """)
            for agent, sid, meta, rules in (
                ("kael", "ses_root", {}, None),
                ("kovan", "ses_worker", {"olympusScopedKovan": "ses_worker", "olympusEvoOpened": True}, None),
                ("vera", "ses_child", {"olympusAnalysisOnly": True},
                 json.dumps([{"action": "*", "resource": "*", "effect": "deny"}])),
            ):
                db.execute("INSERT INTO session_v2 VALUES(?,?,?,?,NULL,'succeeded',?,?,8)",
                           (sid, None if agent == "kael" else "ses_root", str(self.root), agent, json.dumps(meta), rules))
            prompt = "You are a subagent spawned by another session.\nANALYSIS_ONLY\nEVOSPEC_REVIEW\n" + proposal
            for i, (kind, data) in enumerate((
                ("user", {"text": prompt}), ("assistant", {"agent": "vera", "finish": "stop"}), ("idle", {}),
            )):
                db.execute("INSERT INTO session_message VALUES('ses_child',?,?,?,?)", (i, i, kind, json.dumps(data)))
            db.execute("INSERT INTO session_part VALUES('ses_child','text',1,?,9)",
                       (json.dumps({"text": "EVOSPEC FAVORABLE " + proposal}),))
            db.execute("INSERT INTO session_part VALUES('ses_worker','tool',0,?,7)", (json.dumps(tool),))
            db.commit()
            self.assertEqual(verify(self.root, OPENCODE, proposal), {
                "parent": "ses_root", "executor": "ses_worker", "child": "ses_child",
                "role": "vera", "proposal_id": proposal,
            })
            direct = ("evospec --client opencode --session OLYMPUS_SESSION delegation --revision 7 "
                      """--data '{"phase":"preview","advisor":true}' --json""")
            for variant in (direct, direct + "; echo x", direct.replace("revision 7", "revision 8")):
                replaced = json.loads(json.dumps(tool))
                replaced["state"]["input"]["command"] = variant
                db.execute("UPDATE session_part SET data=? WHERE type='tool'", (json.dumps(replaced),))
                db.commit()
                if variant == direct:
                    self.assertEqual(verify(self.root, OPENCODE, proposal)["executor"], "ses_worker")
                else:
                    with self.assertRaises(ContinuityError):
                        verify(self.root, OPENCODE, proposal)
            db.execute("UPDATE session_part SET data=? WHERE type='tool'", (json.dumps(tool),))
            db.commit()
            with patch("evospec.advisor_hosts._opencode_history", side_effect=[
                (folder / "opencode.db", 1, 1), (folder / "opencode.db", 1, 2),
            ]), self.assertRaises(ContinuityError) as changed:
                verify(self.root, OPENCODE, proposal)
            self.assertEqual(changed.exception.code, "ADVISOR_UNAVAILABLE")
            for override in (":memory:", "opencode.db", str(Path.home() / "other.db")):
                with patch.dict(os.environ, OPENCODE_DB=override), self.assertRaises(ContinuityError) as missing:
                    verify(self.root, OPENCODE, proposal)
                self.assertEqual(missing.exception.code, "ADVISOR_UNAVAILABLE")
            with patch.dict(os.environ):
                del os.environ["OPENCODE_DB"]
                self.assertEqual(verify(self.root, OPENCODE, proposal)["executor"], "ses_worker")
                os.environ["XDG_DATA_HOME"] = str(base.parent)
                with self.assertRaises(ContinuityError) as unavailable:
                    verify(self.root, OPENCODE, proposal)
                self.assertEqual(unavailable.exception.code, "ADVISOR_UNAVAILABLE")
                self.assertFalse((base.parent / "opencode/opencode.db").exists())
            baseline = self.enterContext(closing(sqlite3.connect(":memory:")))
            db.backup(baseline)
            for sql in (
                "UPDATE session_v2 SET permission='[]' WHERE agent='vera'",
                "UPDATE session_v2 SET metadata='{}' WHERE agent='kovan'",
                "UPDATE session_v2 SET metadata='{}' WHERE agent='vera'",
                "UPDATE session_v2 SET parent_id='ses_other' WHERE agent='kovan'",
                "UPDATE session_v2 SET agent='build' WHERE agent='kael'",
                "UPDATE session_v2 SET fork_session_id='ses_other'",
                "UPDATE session_part SET time_created=10",
                "UPDATE session_part SET data=replace(data,'olympus-v1','unsupported')",
                "UPDATE session_part SET data=replace(data,'false','true')",
                "UPDATE session_part SET data=replace(data,'exit\": 0','exit\": 1')",
                "UPDATE session_part SET data=replace(data,'{0}','other')".format(nonce),
                "UPDATE session_part SET data=replace(data,'olympus_binding','unbound')",
                "UPDATE session_message SET data=replace(data,'ANALYSIS_ONLY','SCOPED_WORK')",
                "INSERT INTO session_part VALUES('ses_child','tool',2,'{}',9)",
            ):
                with self.subTest(sql=sql):
                    db.execute(sql)
                    db.commit()
                    with self.assertRaises(ContinuityError) as blocked:
                        verify(self.root, OPENCODE, proposal)
                    self.assertEqual(blocked.exception.code, "ADVISOR_UNAVAILABLE")
                    baseline.backup(db)

    def test_codex_mixed_rollout_paths_and_duplicate_verdicts(self) -> None:
        from evospec.advisor import verify

        parent = CODEX[6:]
        child, other = parent[:-1] + "0", parent[:-1] + "1"
        home = Path.home() / ".codex"
        sessions = home / "sessions"
        sessions.mkdir(parents=True)
        proposal = "a" * 64

        def write(uid: str, token: str) -> Path:
            text = "EVOSPEC FAVORABLE " + token
            rows = [
                ("session_meta", {"id": uid, "parent_thread_id": parent, "agent_role": "explorer"}),
                ("event_msg", {"type": "task_started", "turn_id": "t"}),
                ("response_item", {"type": "message", "role": "assistant", "phase": "final_answer",
                                   "content": [{"text": text}]}),
                ("event_msg", {"type": "task_complete", "turn_id": "t", "last_agent_message": text}),
            ]
            path = sessions / f"rollout-{uid}.jsonl"
            path.write_text("".join(json.dumps({"type": k, "payload": v}) + "\n" for k, v in rows), encoding="utf-8")
            return path

        def extended(path: Path) -> str:
            return "\\\\?\\" + str(path) if os.name == "nt" else str(path)

        with closing(sqlite3.connect(home / "state_5.sqlite")) as db:
            db.executescript("CREATE TABLE threads(id,rollout_path,agent_role);"
                             "CREATE TABLE thread_spawn_edges(parent_thread_id,child_thread_id);")
            old = write(other, "b" * 64)
            current = write(child, proposal)
            for uid, location in ((other, extended(old)), (child, str(current))):
                db.execute("INSERT INTO threads VALUES(?,?,'explorer')", (uid, location))
                db.execute("INSERT INTO thread_spawn_edges VALUES(?,?)", (parent, uid))
            db.commit()
            self.assertEqual(verify(self.root, CODEX, proposal)["child"], child)
            db.execute("UPDATE threads SET rollout_path=? WHERE id=?", (extended(current), child))
            db.commit()
            self.assertEqual(verify(self.root, CODEX, proposal)["child"], child)

            def blocked(detail: str) -> None:
                with self.assertRaises(ContinuityError) as caught:
                    verify(self.root, CODEX, proposal)
                self.assertEqual(caught.exception.code, "ADVISOR_UNAVAILABLE")
                self.assertIn(detail, str(caught.exception))
                self.assertNotIn(str(home), str(caught.exception))

            _ = write(other, proposal)
            blocked("Multiple matching")
            _ = write(other, "b" * 64)
            _ = write(child, "c" * 64)
            blocked("No matching")
            _ = write(child, proposal)
            outside = home / "sessions-other" / old.name
            outside.parent.mkdir()
            outside.write_bytes(old.read_bytes())
            for bad in (outside, sessions / "missing" / old.name, current):
                db.execute("UPDATE threads SET rollout_path=? WHERE id=?", (extended(bad), other))
                db.commit()
                blocked("Codex session path")

    def test_advisor_fork_excludes_only_proven_parent_history(self) -> None:
        from evospec.advisor import verify

        parent = CODEX[6:]
        child = parent[:-1] + "0"
        home = Path.home() / ".codex"
        (home / "sessions").mkdir(parents=True)
        path = home / "sessions" / f"rollout-{child}.jsonl"
        with closing(sqlite3.connect(home / "state_5.sqlite")) as db:
            db.executescript("CREATE TABLE threads(id,rollout_path,agent_role);"
                             "CREATE TABLE thread_spawn_edges(parent_thread_id,child_thread_id);")
            db.execute("INSERT INTO threads VALUES(?,?,?)", (child, str(path), "codex-vera"))
            db.execute("INSERT INTO thread_spawn_edges VALUES(?,?)", (parent, child))
            db.commit()

        def row(kind: str, **payload: object) -> str:
            return json.dumps({"type": kind, "payload": payload}) + "\n"

        proposal = "a" * 64
        text = "EVOSPEC FAVORABLE " + proposal
        final = row("response_item", type="message", role="assistant", phase="final_answer", content=[{"text": text}])
        complete = row("event_msg", type="task_complete", turn_id="t", last_agent_message=text)
        tool = row("response_item", type="custom_tool_call")
        settings = row("event_msg", type="thread_settings_applied", thread_id=child)
        start = row("event_msg", type="task_started", turn_id="t")
        prefix = [row("session_meta", id=parent), tool, final, complete, final, complete]
        prefix.extend([row("response_item", type="reasoning")] * (133 - len(prefix)))
        own = [settings, start, final, complete]
        meta: dict[str, object] = dict(id=child, parent_thread_id=parent, agent_role="codex-vera",
                                       forked_from_id=parent, subagent_history_start_ordinal=134)

        def check(history: list[str], **changes: object) -> dict[str, str]:
            header = row("session_meta", **{**meta, **changes})
            path.write_bytes((header + "".join(history)).encode())
            return verify(self.root, CODEX, proposal)

        self.assertEqual(check(prefix + own)["child"], child)
        for ordinal in (None, True, -1, 133, 135, 200):
            with self.subTest(ordinal=ordinal), self.assertRaises(ContinuityError):
                check(prefix + own, subagent_history_start_ordinal=ordinal)
        with self.assertRaises(ContinuityError):
            check(prefix + own, forked_from_id="other")
        for history in (
            [row("session_meta", id="other"), *prefix[1:], *own],
            [*prefix, settings, start],  # Only the parent answered.
            [*prefix, *(line.replace(proposal, "b" * 64) for line in own)],
            [*prefix, settings.replace(child, parent), start, final, complete],
            [*prefix, settings, start, tool, final, complete],
            [*prefix, *own, tool],
            [*prefix, *own, start],
            [*prefix, settings, start, final, final, complete],
            [*prefix, settings, start, final, complete.replace('"t"', '"wrong"')],
            [*prefix, settings, start, final, complete.replace("FAVORABLE", "REJECTED")],
            [*prefix, settings, start, final, complete, settings, start, final, complete],
        ):
            with self.assertRaises(ContinuityError) as blocked:
                check(history)
            self.assertEqual(blocked.exception.code, "ADVISOR_UNAVAILABLE")
        with self.assertRaises(ContinuityError):
            check(prefix + [*own, tool, *own], subagent_history_start_ordinal=139)
        with self.assertRaises(ContinuityError) as malformed:
            check(prefix + [line.replace(text, "Quoted " + text) for line in own])
        self.assertEqual(malformed.exception.code, "ADVISOR_FORMAT")
        with self.assertRaises(ContinuityError) as negative:
            check(prefix + [line.replace("FAVORABLE", "REJECTED") for line in own])
        self.assertEqual(negative.exception.code, "ADVISOR_REJECTED")

    def test_advisor_native_receipts(self) -> None:
        self.write(self.cx, "delegation", {"phase": "activate"})
        self.prepare()
        home = Path.home() / ".codex"
        (home / "sessions").mkdir(parents=True)
        with closing(sqlite3.connect(home / "state_5.sqlite")) as db:
            db.executescript("CREATE TABLE threads(id,rollout_path,agent_role);"
                             "CREATE TABLE thread_spawn_edges(parent_thread_id,child_thread_id);")
            for i, action in enumerate(("review", "accept", "close")):
                request = {**self.decision(action), "advisor": True}
                preview = self.write(self.cx, "delegation", request)
                proposal = preview["proposal_id"]
                packet = preview["advisor_request"]
                self.assertIn("negative or inconclusive", packet["decision_scope"])
                self.assertIn("unmet required outcomes", packet["decision_scope"])
                self.assertIn("needed for this action", packet["decision_scope"])
                self.assertEqual(packet["reply_blocks"], {
                    "favorable": f"```text\nEVOSPEC FAVORABLE {proposal}\n```",
                    "rejected": f"```text\nEVOSPEC REJECTED {proposal} <finding>\n```",
                })
                if action == "review":
                    self.assertEqual(packet["review_decisions"], [])
                else:
                    decision, = packet["review_decisions"]
                    self.assertEqual(decision["decision"], "ACCEPTED")
                    self.assertEqual(decision["evidence_ref"], packet["reports"][0]["evidence_ref"])
                if action == "close":
                    self.assertEqual(packet["acceptance"]["id"], preview["statement"]["acceptance_id"])
                else:
                    self.assertIsNone(packet["acceptance"])
                apply = {**request, "phase": "apply", "proposal_id": proposal}
                child = CODEX[6:-1] + str(i)
                path = home / "sessions" / f"rollout-{child}.jsonl"
                db.execute("INSERT INTO threads VALUES(?,?,?)", (child, str(path), "codex-vera"))
                db.execute("INSERT INTO thread_spawn_edges VALUES(?,?)", (CODEX[6:], child))
                db.commit()

                def verdict(result: str, *, tool: bool = False) -> None:
                    text = "EVOSPEC " + result + " " + proposal
                    rows = [
                        ("session_meta", {"id": child, "parent_thread_id": CODEX[6:], "agent_role": "codex-vera"}),
                        ("event_msg", {"type": "task_started", "turn_id": "turn"}),
                        ("response_item", {"type": "function_call" if tool else "reasoning"}),
                        ("response_item", {"type": "message", "role": "assistant", "phase": "final_answer",
                                           "content": [{"text": text}]}),
                        ("event_msg", {"type": "task_complete", "turn_id": "turn", "last_agent_message": text}),
                    ]
                    path.write_text("".join(json.dumps({"type": kind, "payload": data}) + "\n"
                                            for kind, data in rows), encoding="utf-8")

                verdict("REJECTED")
                self.write(self.cx, "delegation", apply, "ADVISOR_REJECTED")
                raw = path.read_text(encoding="utf-8")
                rejected = "EVOSPEC REJECTED " + proposal
                for answer, expected in (
                    (rejected + " Missing source", "ADVISOR_REJECTED"),
                    ("EVOSPEC FAVORABLE " + proposal + "\u3011\u3010\uff1a", "ADVISOR_FORMAT"),
                    (packet["reply_blocks"]["favorable"] + " extra", "ADVISOR_FORMAT"),
                    (packet["reply_blocks"]["favorable"] + "\\n" + packet["reply_blocks"]["rejected"], "ADVISOR_FORMAT"),
                    (packet["reply_blocks"]["favorable"].replace(proposal, proposal[1:] + proposal[:1]), "ADVISOR_UNAVAILABLE"),
                    ("```text\n" + packet["reply_blocks"]["favorable"] + "\n```", "ADVISOR_FORMAT"),
                    (packet["reply_blocks"]["rejected"].replace("<finding>", "Missing data"), "ADVISOR_REJECTED"),
                    ("EVOSPEC FAVORABLE " + proposal + "\n\nExtra paragraph", "ADVISOR_FORMAT"),
                    ("EVOSPEC FAVORABLE " + proposal + " " + rejected, "ADVISOR_FORMAT"),
                ):
                    path.write_text(raw.replace(rejected, json.dumps(answer)[1:-1]), encoding="utf-8")
                    self.write(self.cx, "delegation", apply, expected)
                verdict("FAVORABLE", tool=True)
                self.write(self.cx, "delegation", apply, "ADVISOR_UNAVAILABLE")
                verdict("FAVORABLE")
                if action == "close":
                    exact = "EVOSPEC FAVORABLE " + proposal
                    fenced = packet["reply_blocks"]["favorable"]
                    path.write_text(path.read_text(encoding="utf-8").replace(exact, json.dumps(fenced)[1:-1]),
                                    encoding="utf-8")
                result = self.write(self.cx, "delegation", apply)
                s = result["receipt"]["statement"]
                self.assertEqual(s["advisor"]["proposal_id"], proposal)
                self.assertEqual(s["actor"], [CODEX])
                self.assertEqual(s["session_id"], CODEX)
                self.assertEqual(s["reviewer"], "codex:" + child)
                self.assertEqual(result["status"], "CLOSED" if action == "close" else "OPEN")
        self.assertEqual(self.cli(self.cx, "delegation")["revision"], self.rev)

    def test_mixed_kit_keeps_participant_results_protected(self) -> None:
        self.grant(self.all)
        self.prepare_kit("Prepare a kit for five real participants", mixed=True)
        view = self.cli(self.oc, "review", self.fid)["review_feature"]
        ref = view["pending_review_decisions"][0]["evidence_ref"]
        request = {**self.decision("review"), "evidence_refs": [ref]}
        preview = self.write(self.oc, "delegation", request)
        self.write(self.oc, "delegation", {**request, "phase": "apply", "proposal_id": preview["proposal_id"]})
        detail = self.write(self.oc, "delegation", self.decision("review"), "HUMAN_REQUIRED")["detail"]
        self.write(self.cx, "delegation", {**self.decision("review"), "advisor": True}, "HUMAN_REQUIRED")
        self.assertIn("criterion.description", detail)
        self.assertIn("real_participant", detail)
        self.assertNotIn("Score results", detail)
        self.write(self.oc, "delegation", self.decision("accept"), "DELEGATION_BLOCKED")
        self.write(self.oc, "delegation", self.decision("close"), "DELEGATION_BLOCKED")

    def test_owner_marker_after_participant_title_still_applies(self) -> None:
        self.grant(self.all)
        self.prepare_kit("Prepare a kit for real participants [owner-only]")
        detail = self.write(self.oc, "delegation", self.decision("review"), "HUMAN_REQUIRED")["detail"]
        self.assertIn("feature.title", detail)
        self.assertIn("owner_only", detail)
        self.assertNotIn("Prepare a kit", detail)

    def test_auto_enrollment_and_manual_pause_through_both_clients(self) -> None:
        activate = {"phase": "activate"}
        self.assertEqual(self.cli(self.cx, "delegation")["delegation"]["state"], "AUTO_AVAILABLE")
        result = self.write(self.cx, "delegation", activate)
        self.assertEqual(result["receipt"]["source"], "INTEGRATION_AUTO")
        self.assertEqual(result["delegation"]["state"], "ACTIVE")
        self.write(self.oc, "delegation", activate, "DELEGATION_REQUIRED")
        self.prepare()
        self.write(self.cx, "delegation", self.decision("review"), "SELF_REVIEW")
        self.apply_decision("review")
        pending = self.write(self.oc, "delegation", self.decision("accept"))
        self.assertEqual(main(("integrate", "--approval", "manual"), StringIO()), 0)
        self.assertEqual(self.cli(self.oc, "delegation")["delegation"]["state"], "HUMAN_ONLY")
        self.write(self.oc, "delegation", {**self.decision("accept"), "phase": "apply",
                                          "proposal_id": pending["proposal_id"]}, "DELEGATION_REQUIRED")
        self.assertEqual(main(("integrate", "--approval", "inherit"), StringIO()), 0)
        self.apply_decision("accept")
        self.assertEqual(self.apply_decision("close")["status"], "CLOSED")
        self.assertEqual(self.grant("revoke")["delegation"]["state"], "REVOKED")
        self.write(self.oc, "delegation", activate, "DELEGATION_REQUIRED")

    def test_upgrade_preserves_existing_grant_and_global_manual_pauses_it(self) -> None:
        prior = self.grant("review")
        from evospec.persistence import load_integration_index

        index = next(self.root.parent.rglob("projects.json"))
        identity = load_integration_index()[self.root]
        index.write_text(json.dumps({"schema": 1, "projects": {str(self.root): identity}}), encoding="utf8")
        before = self.ledger.read_bytes()
        status = self.cli(self.cx, "delegation")["delegation"]
        self.assertEqual(status["approval_source"], "legacy")
        self.assertEqual(status["state"], "ACTIVE")
        self.assertEqual(status["permissions"], ["review"])
        self.assertEqual(main(("integrate", "--global", "--approval", "manual"), StringIO()), 0)
        self.assertEqual(self.cli(self.oc, "delegation")["delegation"]["state"], "HUMAN_ONLY")
        self.assertEqual(main(("integrate", "--approval", "auto"), StringIO()), 0)
        self.assertEqual(self.cli(self.cx, "delegation")["delegation"]["grant_id"], prior["receipt"]["id"])
        self.write(self.oc, "delegation", {"phase": "activate"}, "DELEGATION_REQUIRED")
        self.assertEqual(self.ledger.read_bytes(), before)

    def test_registration_change_or_invalid_index_blocks_auto(self) -> None:
        index = next(self.root.parent.rglob("projects.json"))
        original = index.read_bytes()
        corrupt = json.loads(original)
        corrupt["default_approval"] = "unexpected"
        index.write_text(json.dumps(corrupt), encoding="utf8")
        self.write(self.cx, "delegation", {"phase": "activate"}, "DELEGATION_REQUIRED")
        index.write_bytes(original)
        self.write(self.cx, "delegation", {"phase": "activate"})
        with patch("evospec.integrations.project_directory_id", return_value=(1, 2)):
            snapshot = WorkflowService.open(self.root).continuity("delegation", None, CODEX, {"phase": "inspect"})
            summary = snapshot["delegation"]
            assert isinstance(summary, dict)
            self.assertEqual(summary["state"], "HUMAN_ONLY")

    def test_global_manual_and_project_override(self) -> None:
        def mode(*args: str) -> None:
            self.assertEqual(main(("integrate", *args), StringIO()), 0)

        mode("--global", "--approval", "manual")
        self.write(self.cx, "delegation", {"phase": "activate"}, "DELEGATION_REQUIRED")
        mode("--approval", "auto")
        self.write(self.oc, "delegation", {"phase": "activate"})
        listing = StringIO()
        self.assertEqual(main(("integrate", "list"), listing), 0)
        self.assertIn("Global approval: manual", listing.getvalue())
        self.assertIn("approval: auto (project)", listing.getvalue())
        mode("--approval", "inherit")
        self.assertEqual(self.cli(self.cx, "delegation")["delegation"]["state"], "HUMAN_ONLY")
        mode("--global", "--approval", "auto")
        self.assertEqual(self.cli(self.oc, "delegation")["delegation"]["state"], "ACTIVE")

    def test_chat_grant_review_accept_close_and_revoke_without_keys(self) -> None:
        self.assertEqual(self.cli(self.cx, "delegation")["delegation"]["state"], "AUTO_AVAILABLE")
        first = self.grant(self.all)
        status = self.cli(self.oc, "delegation")["delegation"]
        self.assertEqual(status["authorization"], "AGENT_RELAYED")
        self.assertEqual(status["state"], "ACTIVE")
        self.assertEqual(status["permissions"], ["review", "accept", "close"])
        self.assertEqual(status["features"], "*")
        self.assertIsNone(status["expires_at"])
        self.prepare()
        self.assertIn("independent reviewer", self.cli(self.cx, "status")["next_action"])
        self.write(self.cx, "delegation", self.decision("review"), "SELF_REVIEW")
        self.write(self.oc, "delegation", self.decision("accept"), "DELEGATION_BLOCKED")
        self.apply_decision("review")
        self.write(self.oc, "delegation", self.decision("close"), "ACCEPTANCE_REQUIRED")
        self.apply_decision("accept")
        self.assertEqual(self.apply_decision("close")["status"], "CLOSED")
        self.assertEqual(self.grant("revoke", self.oc)["delegation"]["state"], "REVOKED")
        self.assertEqual(self.cli(self.cx, "review", self.fid)["review_feature"]["status"], "CLOSED")
        history = self.write(self.cx, "delegation", {"phase": "inspect", "offset": 4})
        self.assertEqual(history["event"], first["receipt"])

    def test_grant_requires_exact_registered_relay_and_current_revision(self) -> None:
        args = ("delegation", "--propose", self.all)
        preview = self.cli(self.cx, *args)
        relay = ("--revision", str(self.rev), "--relay", preview["proposal_id"])
        self.cli((), *args, error="INVALID_REQUEST")
        self.cli(self.cx, *args, "--relay", preview["proposal_id"], error="INVALID_REQUEST")
        self.cli(self.oc, *args, *relay, error="STALE_PROPOSAL")
        self.cli(self.cx, "delegation", "--propose", "review", *relay, error="STALE_PROPOSAL")
        self.cli(self.cx, *args, *relay, "--data", "{}", error="INVALID_REQUEST")
        for scope in ("", "review,review", "deploy", "all", "cancel", "review,close,accept,release"):
            self.cli(self.cx, "delegation", "--propose", scope, error="INVALID_REQUEST")
        for extra in ({}, {"agent_relay": preview["proposal_id"]}):
            self.write(self.cx, "delegation", {"phase": "apply", "scope": self.all, **extra}, "INVALID_REQUEST")
        with self.assertRaisesRegex(ContinuityError, "explicit reply"):
            WorkflowService.open(self.root).continuity("delegation", self.rev, CODEX, {"phase": "apply", "scope": self.all})
        self.grant(self.all)
        self.cli(self.cx, *args, *relay, error="STALE_REVISION")

    def test_review_only_replacement_and_revocation_stop_unauthorized_writes(self) -> None:
        self.grant("review", self.oc)
        self.prepare()
        self.apply_decision("review")
        self.write(self.oc, "delegation", self.decision("accept"), "DELEGATION_FORBIDDEN")
        self.grant("accept,close")
        self.apply_decision("accept")
        close = self.decision("close")
        pending = self.write(self.oc, "delegation", close)
        self.grant("revoke")
        self.write(self.oc, "delegation", {**close, "phase": "apply", "proposal_id": pending["proposal_id"]},
                   "DELEGATION_REQUIRED")
        self.assertEqual(self.cli(self.cx, "review", self.fid)["review_feature"]["status"], "OPEN")
        self.cli(self.oc, "delegation", "--propose", "revoke", error="DELEGATION_REQUIRED")

    def test_review_checks_session_evidence_reason_and_favorable_assessment(self) -> None:
        self.grant(self.all)
        self.prepare()
        request = self.decision("review")
        preview = self.write(self.oc, "delegation", request)
        apply = {**request, "phase": "apply", "proposal_id": preview["proposal_id"]}
        self.write(self.cx, "delegation", apply, "SELF_REVIEW")
        for missing in ("assessment", "feature_id", "reason", "proposal_id"):
            self.write(self.oc, "delegation", {k: v for k, v in apply.items() if k != missing}, "INVALID_REQUEST")
        self.write(self.oc, "delegation", {**apply, "reviewer": "someone"}, "INVALID_REQUEST")
        self.write(self.oc, "delegation", {**apply, "assessment": "UNAVAILABLE"}, "DELEGATION_BLOCKED")
        self.write(self.oc, "delegation", {**apply, "reason": "Changed"}, "STALE_PROPOSAL")
        other = ("--client", "opencode")
        next_session = (*other, "--session", self.cli(other, "session", "open")["handle"])
        self.write(next_session, "delegation", apply, "STALE_PROPOSAL")
        (self.root / "README.md").write_bytes(b"Changed.")
        self.write(self.oc, "delegation", apply, "REVIEW_EVIDENCE_STALE")

    def test_provisioned_anchor_prevents_chat_takeover(self) -> None:
        args = ("delegation", "--propose", self.all)
        proposal = self.cli(self.cx, *args)
        key = Path(self.cli(self.cx, "delegation")["owner_key_path"])
        key.parent.mkdir(exist_ok=True)
        key.write_bytes(b"not even a valid key")
        self.cli(self.cx, *args, "--revision", str(self.rev), "--relay", proposal["proposal_id"],
                 error="OWNER_KEY_REQUIRED")
        key.unlink()
        self.grant(self.all)
        key.write_bytes(b"provisioned later")
        self.assertEqual(self.cli(self.oc, "delegation")["delegation"]["state"], "BLOCKED")
        self.cli(self.oc, "delegation", "--propose", "revoke", error="OWNER_KEY_REQUIRED")

    def test_changed_project_and_wire_requests_cannot_relay_a_grant(self) -> None:
        from evospec.agent_protocol import execute

        args = ("delegation", "--propose", self.all)
        preview = self.cli(self.cx, *args)
        with patch("evospec.delegation.project_directory_id", return_value=(100, 200)):
            self.cli(self.cx, *args, "--revision", str(self.rev), "--relay", preview["proposal_id"],
                     error="STALE_PROPOSAL")
        before = self.ledger.read_bytes()
        for phase in ("preview", "apply"):
            payload = {"action": "continuity", "operation": "delegation", "expected_revision": self.rev,
                       "session_id": CODEX, "data": {"phase": phase, "scope": self.all}}
            self.assertEqual(json.loads(execute(self.root, json.dumps(payload)))["error"]["code"], "INVALID_REQUEST")
        self.assertEqual(self.ledger.read_bytes(), before)
        self.grant("review")
        with patch("evospec.delegation.project_directory_id", return_value=(100, 200)):
            self.assertEqual(self.cli(self.oc, "delegation")["delegation"]["state"], "BLOCKED")

    def test_chat_history_rejects_forged_provenance(self) -> None:
        self.grant(self.all)
        self.prepare()
        self.apply_decision("review")
        for event_index, field, value in (
            (0, "source", "OWNER_SIGNED"), (0, "signatures", {"owner": "fake"}),
            (1, "source", "AGENT_RELAYED"), (1, "id", "0" * 64),
        ):
            state = json.loads(self.ledger.read_bytes())
            state["delegation_history"][event_index][field] = value
            with self.assertRaises(ContinuityError) as error:
                validate_continuity_state(state)
            self.assertEqual(error.exception.code, "CORRUPT_CONTINUITY")

    def test_a_session_reporting_evidence_cannot_be_the_independent_reviewer(self) -> None:
        self.grant(self.all)
        self.prepare()
        self.write(self.oc, "verify", self.report)
        self.write(self.cx, "verify", self.report)
        self.write(self.oc, "delegation", self.decision("review"), "SELF_REVIEW")
