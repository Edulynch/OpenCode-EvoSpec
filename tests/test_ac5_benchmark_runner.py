"""Synthetic transport and real (local, no-inference) functional evaluator tests."""
# unittest initializes fixture attributes in setUp.
# pyright: reportUninitializedInstanceVariable=false

from contextlib import contextmanager, redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path, PureWindowsPath
import shutil
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from typing import Any, cast
from urllib.parse import parse_qs, quote, urlsplit
from unittest.mock import patch

from scripts.ac5_benchmark_runner import runner as ac5


SID = "ses_synthetic"
MID, PROMPT = "msg_assistant", "msg_prompt"
MODEL = {"providerID": "synthetic", "id": "fixture", "variant": "high"}
EXPECT = {"agent": "build", "model": MODEL, "config_sha256": "a" * 64, "permission_sha256": "b" * 64,
          "plugin_sha256": "c" * 64}


def usage(output=1):
    return {"input": 2, "output": output, "reasoning": 3, "cache": {"read": 5, "write": 7}}


def node_ref(path):
    binary = Path(path).resolve(strict=True)
    return {"path": str(binary), "sha256": ac5.file_sha(binary)}


class FakeNative:
    """Resource projections advance separately from HTTP admission and wait."""

    def __init__(self, workspace, mode="normal", sid=SID, mutate=None):
        self.workspace, self.mode, self.sid, self.mutate = workspace, mode, sid, mutate
        self.model, self.provenance = MODEL, None
        self.closed = threading.Event()
        self.notify = lambda _: None
        self.calls, self.rows, self.steps = [], [], []
        self.running, self.outcome, self.busy, self.idle = False, None, 0, None

    def prepare(self, expected, _profile, *, launch_deadline):
        return self.sid, expected

    def confirm_bootstrap(self, sid):
        assert sid == self.sid and not self.rows

    def check_identity(self, info, sid):
        ac5.require(info["id"] == sid and info["location"]["directory"] == str(self.workspace)
                    and not info.get("parentID") and not info.get("fork"), "ROOT_LINEAGE_MISMATCH")

    def settings(self, expected, _sid, _profile):
        self.calls.append(("settings", self.sid))
        return expected

    def events(self, notify, stopped):
        # Most tests have no SSE; one supplies a positive late alert.
        self.notify = notify

    def start(self, sid, text):
        self.busy += 10
        self.running = True
        mid = f"msg_user_{self.busy}"
        self.rows.append({"id": mid, "type": "user", "text": text})
        if self.mutate:
            self.mutate(self.workspace)
        if self.mode not in {"stall", "unconfirmed", "blocked_poll", "compaction_only"}:
            self.step()
        if self.mode in {"compaction", "compaction_only"}:
            compact = {"id": "msg_compact", "type": "compaction", "status": "completed",
                       "model": self.model, "cost": .02, "tokens": usage()}
            self.rows.append(compact)
            self.steps.append(compact)
        if self.mode in {"normal", "bad_totals", "wrong_prompt", "wrong_idle", "failed", "aux", "compaction",
                         "missing_usage", "settle_late", "natural_late_budget", "wrong_route", "bad_cost",
                         "second_preflight_inventory_error"}:
            self.finish("failed" if self.mode == "failed" else "succeeded")
        if self.mode == "wrong_prompt":
            self.rows[0]["text"] = "different"
        return mid

    def prompt(self, sid, text):
        self.calls.append(("prompt", sid))
        return self.start(sid, text)

    def command(self, sid, name, text):
        self.calls.append(("command", name))
        self.start(sid, "expanded " + text)
        return True

    def step(self):
        counts = usage(238 if self.steps else 9788) if self.mode == "question_overshoot" else usage()
        model = {**self.model, "variant": "wrong"} if self.mode == "wrong_route" else self.model
        row: dict[str, Any] = {
            "id": f"msg_step_{len(self.steps)}", "type": "assistant", "agent": "build", "model": model,
            "time": {"created": self.busy + 1, "completed": self.busy + 2}, "finish": "stop", "cost": .02,
        }
        if self.mode != "missing_usage":
            row["tokens"] = counts
        if self.mode == "retry":
            row["retry"] = {"attempt": 1, "error": {"status": 503}}
        self.steps.append(row)
        self.rows.append(row)

    def finish(self, outcome):
        self.running, self.outcome, self.idle = False, outcome, self.busy + 3
        self.rows.append({"id": f"msg_idle_{self.busy}", "type": "idle", "time": {"created": self.idle},
                          "outcome": "failed" if self.mode == "wrong_idle" else outcome})

    def info(self, sid):
        if self.mode == "blocked_poll" and self.running and not self.closed.is_set():
            self.closed.wait(.6)
        return self.stored_root(sid)

    def stored_root(self, sid):
        counts = {k: count * len(self.steps) for k, count in ac5.tokens(usage()).items()}
        if self.mode == "question_overshoot":
            counts["output"] = sum(row["tokens"]["output"] for row in self.steps)
        if self.rows and self.mode in {"bad_totals", "aux"}:
            counts["output"] += 1
        if self.mode == "natural_late_budget" and not getattr(self, "reading_final", False):
            counts = dict.fromkeys(ac5.FIELDS, 0)
        return {"id": sid, "location": {"directory": str(self.workspace)},
                "agent": "build", "model": self.model, "outcome": self.outcome,
                "time": {"busy": self.busy, **({"idle": self.idle} if self.idle is not None else {})},
                "cost": 1.0 if self.mode == "bad_cost" else .02 * len(self.steps),
                "tokens": {**{k: counts[k] for k in ac5.FIELDS[:3]},
                           "cache": {"read": counts["cache_read"], "write": counts["cache_write"]}}}

    def messages(self, sid):
        if self.mode == "natural_late_budget" and not getattr(self, "reading_final", False):
            return [{k: v for k, v in row.items() if k != "tokens"} for row in self.rows]
        return list(self.rows)

    def inbox(self, sid):
        return []

    def inventory(self):
        if self.mode == "second_preflight_inventory_error" and ("active_running", self.sid) in self.calls:
            self.calls.append(("inventory_error", self.sid))
            raise OSError("fixture inventory unavailable")
        root = self.stored_root(self.sid)
        if self.mode == "child" and self.running:
            return [root, {"id": "ses_child", "parentID": self.sid, "location": root["location"]}]
        return [root]

    def active(self):
        if self.mode == "second_preflight_inventory_error" and ("settings", self.sid) in self.calls:
            self.calls.append(("active_running", self.sid))
            return {self.sid: {"type": "running"}}
        active = {self.sid: {"type": "running"}} if self.running else {}
        if self.running and self.mode == "child":
            active["ses_child"] = {"type": "running"}
        return active

    def pending(self, sid):
        asks = [{"id": "per_req"}] if self.mode == "pending" and self.running else []
        forms = [{"id": "frm_req"}] if self.mode in {
            "form", "retry_late", "compaction_only", "question_overshoot"} and self.running else []
        return asks, forms

    def interrupt(self, sid):
        self.calls.append(("interrupt", sid))
        active = self.running
        if sid == self.sid and active and self.mode != "unconfirmed":
            if not self.steps or self.mode in {"overshoot", "question_overshoot"}:
                self.step()
            self.finish("failed" if self.mode == "failed_cancel" else "interrupted")
            self.closed.set()
        return active and self.mode != "false_ack"

    def wait(self, sid, timeout):
        self.calls.append(("wait", sid))
        if self.mode == "settle_late":
            time.sleep(.10)
        if self.mode == "retry_late":
            self.notify({"type": "session.retry.scheduled", "data": {"sessionID": sid, "error": {"status": 429}}})
        self.reading_final = True


class TransportTests(unittest.TestCase):
    workspace: Path

    def setUp(self):
        self.workspace = Path("synthetic").absolute()

    def run_mode(self, mode="normal", *, allowance=100, seconds: float = 1, smoke_interrupt=False):
        native = FakeNative(self.workspace, mode)
        self.addCleanup(native.closed.set)
        result, trace = ac5.observe(native, SID, self.workspace, EXPECT, "private fixture prompt", seconds,
                                    allowance, "without_cache_read", grace=0.35, smoke_interrupt=smoke_interrupt)
        return result, trace, native

    def test_healthy_without_sse_and_multiple_steps_are_not_double_counted(self):
        result, trace, native = self.run_mode()
        self.assertEqual(result["status"], ac5.PASS)
        self.assertEqual(result["tokens"], ac5.tokens(usage()))
        self.assertEqual(result["observed_metric"], 13)
        self.assertEqual(result["native_derived_total"], 18)
        self.assertEqual([row["message_id"] for row in trace], ["msg_step_0"])
        self.assertEqual(native.calls, [("prompt", SID), ("wait", SID)])
        result, trace, _ = self.run_mode("overshoot", allowance=13)
        self.assertEqual((result["status"], result["stop_tokens"], result["token_overshoot"]), (ac5.FAIL, 13, 13))
        self.assertTrue(result["can_continue"])
        self.assertEqual(len(trace), 2)
        self.assertEqual(result["tokens"], {k: 2 * v for k, v in ac5.tokens(usage()).items()})
        result, trace, _ = self.run_mode("compaction")
        self.assertEqual((result["status"], result["observed_metric"]), (ac5.PASS, 26))
        self.assertEqual([row["type"] for row in trace], ["assistant", "compaction"])

    def test_wall_interrupt_runs_while_poll_is_blocked(self):
        result, _, native = self.run_mode("blocked_poll", seconds=.12)
        self.assertEqual(result["stop_reason"], "TIME_LIMIT")
        self.assertEqual(result["termination"], ac5.PASS)
        self.assertEqual(native.calls, [("prompt", SID), ("interrupt", SID), ("wait", SID)])
        self.assertLess(result["seconds"], .55)

    def test_stop_does_not_infer_interruption_from_ack_or_wait(self):
        for mode, cause, terminal in (("unconfirmed", "TIME_LIMIT", None), ("false_ack", "TOKEN_LIMIT", "interrupted"),
                                      ("failed_cancel", "TOKEN_LIMIT", "failed"),
                                      ("natural_late_budget", "TOKEN_LIMIT", "succeeded")):
            with self.subTest(mode=mode):
                result, _, native = self.run_mode(mode, allowance=13, seconds=.15)
                self.assertEqual(result["stop_reason"], cause)
                self.assertEqual(result["native_outcome"], terminal)
                self.assertFalse(result["can_continue"])
                self.assertIn(("interrupt", SID), native.calls)

    def test_late_settlement_preserves_first_terminal_observation(self):
        result, _, native = self.run_mode("settle_late", seconds=.08)
        self.assertEqual(result["status"], ac5.PASS)
        self.assertLess(result["seconds"], result["observation_window_seconds"])
        self.assertNotIn(("interrupt", SID), native.calls)

    def test_terminal_timestamp_precedes_a_slow_message_read_but_not_a_late_info_reply(self):
        for late_info in (False, True):
            with self.subTest(late_info=late_info):
                now = [0.0]
                native = FakeNative(self.workspace)
                info, messages = native.info, native.messages

                def read_info(sid):
                    if native.rows:
                        now[0] = max(now[0], 1.1 if late_info else .9)
                    return info(sid)

                def read_messages(sid):
                    if native.rows:
                        now[0] = 1.1
                    return messages(sid)

                with patch.object(native, "info", side_effect=read_info), \
                        patch.object(native, "messages", side_effect=read_messages):
                    result, _ = ac5.observe(native, SID, self.workspace, EXPECT, "prompt", 1, 100,
                                            "without_cache_read", clock=lambda: now[0], grace=.35)
                self.assertEqual(result["native_outcome"], "succeeded")
                if late_info:
                    self.assertEqual(result["stop_reason"], "TIME_LIMIT")
                    self.assertGreater(result["seconds"], 1)
                    self.assertIn(("interrupt", SID), native.calls)
                    self.assertFalse(result["can_continue"])
                else:
                    self.assertEqual(result["status"], ac5.PASS)
                    self.assertLess(result["seconds"], 1)
                    self.assertGreater(result["observation_window_seconds"], 1)
                    self.assertNotIn(("interrupt", SID), native.calls)

    def test_inventory_first_terminal_uses_response_time_and_preserves_budget_stop(self):
        class InventoryTerminal(FakeNative):
            def __init__(self, workspace, observed_at):
                super().__init__(workspace, "stall")
                self.now, self.observed_at = 0.0, observed_at

            def info(self, sid):
                if self.running:
                    self.now = .80
                elif self.idle is not None and not getattr(self, "reading_final", False):
                    self.now = 1.05  # A second live poll would come too late.
                return super().info(sid)

            def inventory(self):
                if self.running:
                    self.step()
                    self.finish("succeeded")
                    self.now = self.observed_at  # Time consumed by the inventory read.
                return super().inventory()

            def wait(self, sid, timeout):
                self.now = max(self.now, 1.05)
                return super().wait(sid, timeout)

        for observed_at, limit, stop in ((.94, 100, None), (.94, 13, "TOKEN_LIMIT"), (1.01, 100, "TIME_LIMIT")):
            with self.subTest(stop=stop):
                native = InventoryTerminal(self.workspace, observed_at)
                result, _ = ac5.observe(native, SID, self.workspace, EXPECT, "prompt", 1, limit,
                                        "without_cache_read", clock=lambda: native.now, grace=.35)
                self.assertEqual(result["termination"], ac5.PASS)
                self.assertEqual(result["native_outcome"], "succeeded")
                self.assertEqual(result["stop_reason"], stop)
                if stop == "TIME_LIMIT":
                    self.assertGreater(result["seconds"], 1)
                else:
                    self.assertEqual(result["seconds"], observed_at)
                self.assertEqual(result["status"], ac5.PASS if stop is None else ac5.FAIL)
                self.assertEqual(result["can_continue"], stop is None)
                expected = [("prompt", SID), ("wait", SID)]
                if stop is not None:
                    expected.insert(1, ("interrupt", SID))
                self.assertEqual(native.calls, expected)

    def test_owned_inventory_first_token_limit_or_wrong_route_interrupts_before_next_read(self):
        class InventoryFirst(FakeNative):
            def __init__(self, workspace, drift):
                super().__init__(workspace, "exact")
                self.drift = drift

            def info(self, sid):
                value = super().info(sid)
                if self.running:
                    value["tokens"] = {"input": 0, "output": 0, "reasoning": 0, "cache": {"read": 0, "write": 0}}
                return value

            def messages(self, sid):
                rows = super().messages(sid)
                return [{k: v for k, v in row.items() if k != "tokens"} for row in rows] if self.running else rows

            def inventory(self):
                rows = super().inventory()
                if self.running and self.drift:
                    rows[0]["model"] = {**MODEL, "variant": "wrong"}
                return rows

            def pending(self, sid):
                if self.running:
                    self.calls.append(("unexpected_later_read", sid))
                return super().pending(sid)

        for drift, limit, blocker in ((False, 13, "TOKEN_LIMIT"), (True, 100, "NATIVE_SETTINGS_OR_LINEAGE_DRIFT")):
            with self.subTest(blocker=blocker):
                native = InventoryFirst(self.workspace, drift)
                result, _ = ac5.observe(native, SID, self.workspace, EXPECT, "prompt", 1, limit,
                                        "without_cache_read", grace=.35)
                self.assertEqual(result["blocker"], blocker)
                self.assertEqual(result["stop_tokens"], 13)
                self.assertEqual(result["tokens"], ac5.tokens(usage()))
                self.assertEqual(result["can_continue"], not drift)
                self.assertEqual(native.calls, [("prompt", SID), ("interrupt", SID), ("wait", SID)])

    def test_preflight_interrupts_verified_root_and_children_under_one_deadline(self):
        release, root_requested = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        children = {"ses_child_1", "ses_child_2"}
        foreign = "ses_foreign"

        class UnexpectedPreflight(FakeNative):
            def active(self):
                return {sid: {"type": "running"} for sid in children | {SID, foreign}}

            def inventory(self):
                root = self.stored_root(SID)
                child_rows = [{"id": sid, "parentID": SID, "location": root["location"]} for sid in children]
                outside = {"id": foreign, "parentID": SID,
                           "location": {"directory": str(self.workspace.parent)}}
                return [root, *child_rows, outside]

            def interrupt(self, sid):
                self.calls.append(("interrupt", sid))
                if sid == SID:
                    root_requested.set()
                elif sid in children:
                    release.wait(1)
                return True

        native = UnexpectedPreflight(self.workspace)
        result, _ = ac5.observe(native, SID, self.workspace, EXPECT, "never dispatch", 1, 100,
                                "without_cache_read", grace=.20)
        self.assertTrue(root_requested.is_set())
        self.assertCountEqual(native.calls, [("interrupt", sid) for sid in children | {SID}])
        self.assertEqual(result["interrupts"], {SID: True, **dict.fromkeys(children)})
        self.assertLess(result["observation_window_seconds"], .36)
        self.assertEqual(result["termination"], ac5.NOT_OBSERVED)
        self.assertFalse(result["can_continue"])
        self.assertEqual(result["actions"], [])

    def test_preflight_interrupts_known_active_root_before_pending_queries(self):
        native = FakeNative(self.workspace)
        native.running = True
        with patch.object(native, "pending") as pending:
            result, _ = ac5.observe(native, SID, self.workspace, EXPECT, "never dispatch", 1, 100,
                                    "without_cache_read", grace=.35)
        pending.assert_not_called()
        self.assertEqual(native.calls, [("interrupt", SID)])
        self.assertEqual(result["blocker"], "ACTION_PREFLIGHT_NOT_IDLE")
        self.assertEqual(result["termination"], ac5.NOT_OBSERVED)

    def test_projection_mismatch_unknown_usage_and_failed_outcome(self):
        for mode, blocker in (("wrong_prompt", "PROMPT_PROJECTION_MISMATCH"), ("wrong_idle", "TERMINATION_UNCONFIRMED"),
                              ("bad_totals", "SESSION_USAGE_NOT_ATTRIBUTABLE"), ("aux", "SESSION_USAGE_NOT_ATTRIBUTABLE"),
                              ("bad_cost", "SESSION_USAGE_NOT_ATTRIBUTABLE"),
                              ("missing_usage", "FINAL_USAGE_INCOMPLETE"), ("wrong_route", "EFFECTIVE_STEP_MODEL_OR_AGENT_DRIFT"),
                              ("failed", "NATIVE_EXECUTION_FAILED")):
            with self.subTest(mode=mode):
                result, _, _ = self.run_mode(mode)
                self.assertEqual(result["blocker"], blocker)
                self.assertFalse(result["can_continue"])
                self.assertNotEqual(result["status"], ac5.PASS)

    def test_permissions_forms_descendants_and_retry_are_positive_tripwires(self):
        for mode, blocker in (("pending", "NATIVE_PERMISSION_PENDING"), ("form", "NATIVE_FORM_PENDING"),
                              ("child", "NON_SINGLETON_FAMILY_UNSUPPORTED"), ("retry", "NATIVE_RETRY_SCHEDULED"),
                              ("retry_late", "PROVIDER_RATE_LIMIT")):
            with self.subTest(mode=mode):
                result, _, native = self.run_mode(mode, smoke_interrupt=(mode == "retry_late"))
                self.assertEqual(result["blocker"], blocker)
                self.assertFalse(result["can_continue"])
                self.assertIn(("interrupt", SID), native.calls)
                self.assertFalse(result["permission_reply_sent"])
                if mode == "child":
                    self.assertIn(("interrupt", "ses_child"), native.calls)

    def test_smoke_reuses_observer_and_requires_active_cancel_and_usage(self):
        result, _, _ = self.run_mode("form", smoke_interrupt=True)
        self.assertTrue(result["smoke_success"])
        self.assertTrue(result["active_observed"])
        self.assertEqual(result["form_request_ids"], ["frm_req"])
        self.assertEqual(result["native_outcome"], "interrupted")
        self.assertEqual(result["assistant_step_receipt_ids"], ["msg_step_0"])
        result, _, _ = self.run_mode("compaction_only", smoke_interrupt=True)
        self.assertEqual(result["termination"], ac5.PASS)
        self.assertEqual(result["usage"], ac5.PASS)
        self.assertEqual(result["tokens"], ac5.tokens(usage()))
        self.assertEqual(result["assistant_step_receipt_ids"], [])
        self.assertEqual(result["blocker"], "SMOKE_ASSISTANT_STEP_UNOBSERVED")
        self.assertFalse(result["smoke_success"])
        result, _, _ = self.run_mode("normal", smoke_interrupt=True)
        self.assertFalse(result["smoke_success"])

    def test_next_command_requires_wait_and_matching_stored_predecessor(self):
        native = FakeNative(self.workspace)
        actions = [{"kind": "command", "name": "speckit." + name, "text": ""}
                   for name in ("plan", "tasks")]
        result, _ = ac5.observe(native, SID, self.workspace, EXPECT, actions, 1, 100,
                                "without_cache_read", grace=.4)
        self.assertEqual(result["status"], ac5.PASS)
        self.assertEqual(native.calls, [("command", "speckit.plan"), ("wait", SID),
                                        ("command", "speckit.tasks"), ("wait", SID)])
        self.assertEqual(result["observed_metric"], 26)

    def test_sse_multiline_data_and_truncated_frame(self):
        class Response(io.BytesIO):
            status = 200

            def getheader(self, _name, _default):
                return "text/event-stream"

        self.assertEqual(list(ac5.sse(Response(b':heartbeat\r\ndata: {"type":\r\ndata: "log.synced"}\r\n\r\n'))),
                         [{"type": "log.synced"}])
        with self.assertRaisesRegex(ac5.Blocked, "TRUNCATED_SSE_FRAME"):
            list(ac5.sse(Response(b'data: {"x": 1}\n')))

    def test_native_policy_compare_uses_order_and_rejects_saved_or_dynamic_rules(self):
        native: Any = ac5.Native(1, "unused", self.workspace)
        rules = [{"action": "*", "resource": "*", "effect": "ask"},
                 {"action": "read", "resource": "web/*", "effect": "allow"}]
        payloads: dict[str, Any] = {
            "/api/session/" + SID: {"data": {"id": SID, "location": {"directory": str(self.workspace)},
                                             "agent": "build", "model": MODEL}},
            "/api/config": [],
            "/api/permission/saved": {"data": []},
        }

        def get(path, **kwargs):
            self.assertEqual(kwargs, {})
            return payloads[path.split("?")[0]]

        native.json = get
        local: dict[str, Any] = {
            "/api/agent": [{"id": "build", "permissions": rules, "model": MODEL}],
            "/api/model/default": {"id": MODEL["id"], "providerID": MODEL["providerID"], "enabled": True,
                                   "variants": [{"id": "high"}]},
            "/api/plugin": [], "/api/mcp": [], "/api/command": [],
        }
        native.local_data = local.__getitem__
        expected = {**EXPECT, "config_sha256": ac5.sha(ac5.canonical([])),
                    "permission_sha256": ac5.sha(ac5.canonical(rules)), "plugin_sha256": ac5.sha(ac5.canonical([]))}
        self.assertEqual(native.settings(expected, SID, Path("private"))["configured_model_ref"], MODEL)
        payloads["/api/session/" + SID]["data"]["model"] = {**MODEL, "variant": "wrong"}
        with self.assertRaisesRegex(ac5.Blocked, "CONFIGURED_MODEL_REF_MISMATCH"):
            native.settings(expected, SID, Path("private"))
        payloads["/api/session/" + SID]["data"]["model"] = MODEL
        rules.reverse()
        with self.assertRaisesRegex(ac5.Blocked, "EFFECTIVE_PERMISSION_RULES_UNVERIFIED"):
            native.settings(expected, SID, Path("private"))
        rules.reverse()
        payloads["/api/permission/saved"]["data"] = [{"action": "read"}]
        with self.assertRaisesRegex(ac5.Blocked, "UNEXPECTED_SAVED_PERMISSION"):
            native.settings(expected, SID, Path("private"))
        payloads["/api/permission/saved"]["data"] = []
        local["/api/plugin"] = [{"source": {"type": "file"}, "state": {"status": "active"}}]
        with self.assertRaisesRegex(ac5.Blocked, "UNAPPROVED_PLUGIN"):
            native.settings(expected, SID, Path("private"))

    def test_tagged_bootstrap_auth_admission_paging_and_settlement_wire(self):
        native = ac5.Native(8765, "fixture-password", self.workspace)
        info = {"id": SID, "location": {"directory": str(self.workspace)}, "projectID": "fixture",
                "agent": "build", "model": MODEL, "time": {"created": 1}, "cost": 0,
                "tokens": {"input": 0, "output": 0, "reasoning": 0, "cache": {"read": 0, "write": 0}}}
        location = {"directory": str(self.workspace), "project": {"id": "fixture",
                    "directory": str(self.workspace), "canonical": str(self.workspace)}}
        session = f"/api/session/{SID}"
        listing = "/api/session?order=asc&limit=100"
        messages = session + "/message"
        form = "/api/form?location%5Bdirectory%5D=" + quote(str(self.workspace), safe="")
        def page(rows):
            return {"data": rows, "cursor": {}}
        wire = [
            ("GET", listing, None, 200, page([])),
            ("GET", "/api/session/active", None, 200, {"data": {}}),
            ("GET", "/api/location", None, 200, location),
            ("POST", "/api/session", {"location": info["location"], "title": "AC5 disposable run",
                                      "agent": "build", "model": MODEL}, 200, {"data": info}),
            ("GET", session, None, 200, {"data": info}),
            ("GET", listing, None, 200, page([info])),
            ("GET", "/api/session/active", None, 200, {"data": {}}),
            ("GET", session + "/permission", None, 200, {"data": []}),
            ("GET", form, None, 200, {"location": info["location"], "data": []}),
            ("GET", messages + "?order=asc&limit=100", None, 200, page([])),
            ("GET", session + "/inbox", None, 200, {"data": []}),
            ("POST", session + "/prompt", {"text": "hello", "delivery": "queue", "resume": True},
             200, {"data": {"id": PROMPT, "sessionID": SID, "type": "user",
                            "delivery": "queue", "payload": {"text": "hello"}}}),
            ("POST", session + "/command", {"name": "speckit.plan", "text": "", "delivery": "queue"}, 204, None),
            ("GET", messages + "?order=asc&limit=100", None, 200,
             {"data": [{"id": PROMPT, "type": "user"}], "cursor": {"next": "a+?"}}),
            ("GET", messages + "?cursor=a%2B%3F", None, 200, page([{"id": MID, "type": "assistant"}])),
            ("POST", session + "/interrupt?resume=true", None, 200, {"interrupted": True}),
            ("POST", f"/api/experimental/session/{SID}/wait", None, 204, None),
        ]

        class Reply(io.BytesIO):
            def getheader(self, _name, default=None):
                return default

        with patch.object(ac5, "HTTPConnection") as connect:
            conn = connect.return_value
            def request(method, path, body, headers):
                verb, route, payload, status, data = wire.pop(0)
                self.assertEqual((method, path, body), (verb, route, ac5.canonical(payload) if payload else None))
                self.assertEqual(headers["Authorization"], "Basic b3BlbmNvZGU6Zml4dHVyZS1wYXNzd29yZA==")
                reply: Any = Reply(ac5.canonical(data))
                reply.status = status
                conn.getresponse.return_value = reply
            conn.request.side_effect = request
            self.assertEqual(native.bootstrap(time.monotonic() + 1, EXPECT), SID)
            self.assertEqual(native.prompt(SID, "hello"), PROMPT)
            self.assertTrue(native.command(SID, "speckit.plan", ""))
            self.assertEqual([row["id"] for row in native.messages(SID)], [PROMPT, MID])
            self.assertTrue(native.interrupt(SID))
            native.wait(SID, .5)
            connect.assert_called_with("127.0.0.1", 8765, timeout=.5)
            self.assertFalse(wire)


class AttachedWire:
    """In-process HTTP transport; rejects every unexpected route and origin."""

    rules = ac5.CONTROL_BUILD_RULES
    env = {"AC5_OPENCODE_SERVER_URL": "http://127.0.0.1:8765", "OPENCODE_PASSWORD": "synthetic-smoke-secret"}
    builtins = [{"id": name, "source": {"type": "builtin"}, "state": {"status": "active"}}
                for name in sorted(ac5.POLICY_PLUGINS)]

    def __init__(self, root, fault=None, mode="form", host_fault=None):
        self.root, self.fault, self.mode = root, fault, mode
        scratch = ac5._ATTACHED_SCRATCH.get()
        self.lab_config = (scratch.root.parent if scratch else root) / "native-global"
        self.lab_config.mkdir(exist_ok=True)
        self.env = {**AttachedWire.env, ac5.LAB_CONFIG_ENV: str(self.lab_config)}
        self.global_document: Path | None = None
        self.global_projection: dict[str, Any] | None = None
        self.config_workspace: Path | None = None
        self.home = root / "synthetic-home"
        self.host_fault, self.info_reads = host_fault, 0
        self.requests: list[tuple[str, str]] = []
        self.list_queries: list[tuple[dict[str, str], int]] = []
        self.cursors: dict[str, tuple[dict[str, str], int]] = {}
        self.runs: dict[str, FakeNative] = {}
        self.titles: dict[str, str] = {}
        self.foreign = {"id": "ses_foreign", "location": {"directory": str(root / "unrelated")}}
        self.history: list[dict[str, Any]] = [self.foreign]
        self.other_active = {"ses_foreign"}

    def ordinary_source(self, projection):
        document = self.home / ".config" / "opencode" / "opencode.json"
        document.parent.mkdir(parents=True)
        document.write_text("private-config-marker", encoding="utf-8")
        self.global_document, self.global_projection = document, projection
        return document

    def drift_ordinary_source(self):
        document = self.global_document
        assert document is not None
        saved = document.lstat()
        os.utime(document, ns=(saved.st_atime_ns, saved.st_mtime_ns - 2_000_000_000))

    def connect(self, host, port, *, timeout):
        assert (host, port) == ("127.0.0.1", 8765) and timeout > 0
        wire = self

        class Reply(io.BytesIO):
            def __init__(self, status, data, headers):
                super().__init__(data if isinstance(data, bytes) else ac5.canonical(data))
                self.status, self.headers = status, headers

            def getheader(self, name, default=None):
                return self.headers.get(name, default)

        class Connection:
            def request(self, method, path, body, headers):
                status, data, out_headers = wire.dispatch(method, path, body, headers)
                self.reply = Reply(status, data, out_headers)

            def getresponse(self):
                return self.reply

            def close(self):
                pass

        return Connection()

    def state(self, sid):
        native = self.runs[sid]
        info = native.info(sid)
        times = info["time"]
        assert isinstance(times, dict)
        return {**info, "time": {**times, "created": 1},
                 "projectID": "lab", "title": self.titles[sid]}

    def related(self):
        for sid, native in self.runs.items():
            if self.fault == "active_lab":
                yield {"id": "ses_other_lab", "location": {"directory": str(native.workspace)}}
            if native.running and self.fault in {"child", "active_child"}:
                yield {"id": "ses_child", "parentID": sid, "location": self.foreign["location"]}
                yield {"id": "ses_grandchild", "parentID": "ses_child",
                       "location": {"directory": str(self.root / "also-unrelated")}}

    def dispatch(self, method, path, body, headers):
        parsed = urlsplit(path)
        path, query = parsed.path, parse_qs(parsed.query)
        self.requests.append((method, path))
        auth = headers.get("Authorization")
        if path == "/api/info" and auth is None:
            return (200 if self.fault == "anonymous" else 401), {}, {}
        assert auth == "Basic b3BlbmNvZGU6c3ludGhldGljLXNtb2tlLXNlY3JldA=="
        if path == "/api/info":
            self.info_reads += 1
            if (self.fault, self.info_reads) in {("source_drift_create_boundary", 3),
                                                 ("source_drift_prompt_boundary", 4)}:
                self.drift_ordinary_source()
            if (self.fault, self.info_reads) in {("workspace_config_create_boundary", 3),
                                                 ("workspace_config_prompt_boundary", 4)}:
                workspace = self.config_workspace
                assert workspace is not None and workspace.name == "work"
                ac5.write_json(workspace / "opencode.json", {})
            if self.host_fault == (self.info_reads, "mismatch"):
                return 200, {"version": ac5.VERSION, "pid": 124}, {}
            if self.host_fault == (self.info_reads, "unavailable"):
                return 503, b"synthetic-smoke-secret", {}
            if self.fault == "auth_rejected":
                return 401, {}, {}
            if self.fault == "redirect":
                return 302, b"", {"Location": "http://elsewhere.invalid/synthetic-smoke-secret"}
            return 200, {"version": "0.0.0" if self.fault == "version" else ac5.VERSION, "pid": 123}, {}
        if path == "/api/event":
            return (200, b'data: {"type":"session.created","data":{"sessionID":"ses_foreign"}}\n\n',
                    {"Content-Type": "text/event-stream"})
        if path in {"/api/location", "/api/config", "/api/agent", "/api/plugin", "/api/mcp", "/api/command",
                    "/api/permission/saved", "/api/form"}:
            directory, = query["location[directory]"]
            ws = Path(directory)
            assert ws.is_relative_to(self.root)
            local = [native for native in self.runs.values() if native.workspace == ws]
            data: Any = []
            if path == "/api/location":
                return 200, {"directory": directory, "project": {
                    "id": "lab", "directory": directory, "canonical": directory}}, {}
            if path == "/api/config":
                self.config_workspace = ws
                data = [{"type": "directory", "path": str(self.lab_config)}]
                if self.global_document is not None:
                    info = self.global_projection
                    if self.fault == "ordinary_drift" and ws.name == "work":
                        info = {"update": "notify"}
                    data = [{"type": "document", "path": str(self.global_document), "info": info},
                            {"type": "directory", "path": str(self.global_document.parent)}]
                if self.fault == "external":
                    data.append({"type": "document", "path": str(self.root / "unapproved.json"), "info": {}})
                for name in ac5.ATTACHED_CONFIG_PATHS:
                    candidate = ws / name
                    if candidate.is_file():
                        data.append({"type": "document", "path": str(candidate),
                                     "info": ac5.checked_config(candidate)})
                    elif candidate.is_dir():
                        data.append({"type": "directory", "path": str(candidate)})
                return 200, data, {}
            if path == "/api/permission/saved":
                assert query["projectID"] == ["lab"]
                return 200, {"data": []}, {}
            if path == "/api/agent":
                drift = (self.fault == "policy_both" or (self.fault == "policy" and ws.name == "work")
                         or (self.fault == "second_arm" and ws.parent.name == "arm-two"))
                rules = [{**r, "effect": "deny"} for r in self.rules] if drift else self.rules
                data = [{"id": "build", "name": "Build", "mode": "primary", "hidden": False, "permissions": rules,
                         "request": {"settings": {}, "headers": {}, "body": {}}}]
                if self.fault == "plan_first":
                    data.insert(0, {**data[0], "id": "plan", "name": "Plan"})
                elif self.fault == "unknown_agent":
                    data.append({**data[0], "id": "private-config-marker", "model": ac5.LIFECYCLE_SELECTION["model"]})
            elif path == "/api/plugin":
                data = self.builtins[::-1] if self.fault == "builtin_order" and ws.parent.name == "arm-two" \
                    else list(self.builtins)
                if (ws / ac5.EVOSPEC_PLUGIN).is_file():
                    data.append({"id": "evospec", "source": {"type": "local", "path": str(ws / ac5.EVOSPEC_PLUGIN)},
                                 "state": {"status": "active"}, "features": {"server": True}})
            elif path == "/api/command":
                data = [{"name": "review"}, *({"name": cmd.stem} for cmd in (ws / ".opencode/commands").glob("*.md"))]
                if self.fault == "source_drift_create_inventory" and ws.name == "work" and not self.runs:
                    self.drift_ordinary_source()
                if self.fault == "unexpected_command" and ws.name == "work":
                    data.append({"name": "unexpected"})
            elif path == "/api/form":
                data = [{**entry, "sessionID": native.sid} for native in local
                        for entry in native.pending(native.sid)[1]]
            return 200, {"data": data, "location": {"directory": directory}}, {}
        if path == "/api/session" and method == "GET":
            if "cursor" in query:
                assert set(query) == {"cursor"}
                filters, offset = self.cursors[query["cursor"][0]]
                limit = 50
            else:
                assert query.pop("order") == ["asc"]
                limit, offset = int(query.pop("limit")[0]), 0
                assert not query or set(query) in ({"directory"}, {"parentID"})
                filters = {key: values[0] for key, values in query.items()}
                if "directory" in filters:
                    assert Path(filters["directory"]).is_absolute()
            self.list_queries.append((filters, offset))
            rows = [*self.history, *(self.state(sid) for sid in self.runs)]
            if self.fault == "duplicate" and any(native.running for native in self.runs.values()):
                rows.append(self.state(next(iter(self.runs))))
            rows.extend(row for row in self.related() if self.fault == "child" or (
                self.fault == "active_child" and row["id"] == "ses_grandchild"))
            if "directory" in filters:
                rows = [row for row in rows
                        if cast(dict[str, str], row["location"])["directory"] == filters["directory"]]
            if "parentID" in filters:
                rows = [row for row in rows if row.get("parentID") == filters["parentID"]]
            page = rows[offset:offset + limit]
            cursor = {}
            if page:
                next_offset = offset + len(page)
                token = f"{next_offset}:{ac5.sha(ac5.canonical(filters))}"
                self.cursors[token] = filters, next_offset
                cursor["next"] = token
            return 200, {"data": page, "cursor": cursor}, {}
        if path == "/api/session" and method == "POST":
            doc = ac5.read_json(body)
            assert set(doc) == {"id", "location", "title", "agent", "model"} and doc["agent"] == "build"
            if self.fault == "reuse":
                return 200, {"data": self.foreign}, {}
            ws = Path(doc["location"]["directory"])
            assert ws.is_relative_to(self.root)
            sid = doc["id"]
            assert sid.startswith("ses_") and len(sid) == 36 and int(sid[4:], 16) >= 0
            if sid in self.runs:
                return 200, {"data": self.state(sid)}, {}
            assert not any(row["id"] == sid for row in self.history)
            native = self.runs[sid] = FakeNative(ws, self.mode, sid)
            native.model = doc["model"]
            self.titles[sid] = doc["title"]
            if self.fault == "input_drift":
                (ws.parent / "question.txt").write_text("changed after preflight")
            info = self.state(sid)
            if self.fault == "parent":
                info["parentID"] = "ses_foreign"
            if self.fault == "root":
                info["location"] = self.foreign["location"]
            if self.fault == "title":
                info["title"] = "unrelated title"
            return 200, {"data": info}, {}
        if path == "/api/session/active":
            active = {sid: {"type": "running"} for sid in self.other_active}
            for native in self.runs.values():
                active.update(native.active())
            for row in self.related():
                if row["id"] != "ses_grandchild":
                    active[cast(str, row["id"])] = {"type": "running"}
            return 200, {"data": active}, {}
        parts = path.removeprefix("/api/experimental").removeprefix("/api").strip("/").split("/")
        assert parts[0] == "session", (method, path)
        sid = parts[1]
        if len(parts) == 2 and method == "GET" and sid not in self.runs:
            row = next((row for row in (*self.history, *self.related()) if row["id"] == sid), None)
            if row is not None:
                return 200, {"data": row}, {}
            if self.fault == "lookup_503":
                return 503, {}, {}
            if self.fault == "lookup_404":
                return 404, {}, {}
            if self.fault == "lookup_wrong_id":
                sid = "ses_foreign"
            return 404, {"_tag": "SessionNotFoundError", "sessionID": sid, "message": "absent"}, {}
        native = self.runs[sid]
        op = parts[2] if len(parts) == 3 else ""
        if op == "message" and method == "GET":
            rows = native.messages(sid)
            if self.fault == "null_time" or (self.fault == "malformed_live_time" and native.running):
                rows = [{**row, "time": None if self.fault == "null_time" else ["synthetic-smoke-secret"]}
                        if row["type"] == "assistant" else row for row in rows]
            return 200, {"data": rows, "cursor": {}}, {}
        if op in {"permission", "inbox"} and method == "GET":
            return 200, {"data": []}, {}
        if op == "" and method == "GET":
            return 200, {"data": self.state(sid)}, {}
        if op == "prompt" and method == "POST":
            text = ac5.read_json(body)["text"]
            mid = native.prompt(sid, text)
            if self.fault == "source_drift_after_prompt":
                self.drift_ordinary_source()
            return 200, {"data": {"sessionID": sid, "delivery": "queue", "type": "user", "id": mid,
                                  "payload": {"text": text}}}, {}
        if op == "interrupt" and method == "POST":
            assert query == {"resume": ["true"]}
            return 200, {"interrupted": native.interrupt(sid)}, {}
        if op == "wait" and method == "POST":
            native.wait(sid, 1)
            return 204, b"", {}
        raise AssertionError((method, path))


def fixture_presence(root):
    present = ac5.present
    return patch.object(ac5, "present", side_effect=lambda path: path.is_relative_to(root) and present(path))


class AttachedSmokeTests(unittest.TestCase):
    def preflight(self, alter=lambda _route, _query, data: data, *, declare=True, managed=None, local=None,
                  ordinary=None):
        with tempfile.TemporaryDirectory() as parent:
            root = Path(parent).resolve()
            wire = AttachedWire(root)
            staging = root / "staging"
            staging.mkdir()
            env = dict(wire.env)
            if not declare:
                del env[ac5.LAB_CONFIG_ENV]
            args = ["preflight", "--attached-host"]
            if ordinary is not None:
                doc = wire.ordinary_source(ordinary)
                source = str(doc)
                if local != "mode_conflict":
                    env.pop(ac5.LAB_CONFIG_ENV, None)
                if local == "global_missing":
                    doc.unlink()
                elif local == "global_alias":
                    source = str(doc.parent) + os.sep + "." + os.sep + doc.name
                elif local == "global_other":
                    source = str(wire.lab_config / doc.name)
                elif local == "global_extra":
                    doc.with_suffix(".jsonc").touch()
                elif local == "global_compat":
                    (wire.home / ".agents").mkdir()
                elif local == "global_overlap":
                    staging = doc.parent.parent
                args += ["--ordinary-global-config", source]
            if local == "equal":
                staging = wire.lab_config
            elif local == "ancestor":
                staging = root
            elif local == "nested":
                staging = wire.lab_config / "nested"
                staging.mkdir()
            elif local == "independent":
                (staging / ".opencode").mkdir()
                (wire.lab_config / "foreign.txt").write_text("private-config-marker", encoding="utf-8")
                env["AC5_OPENCODE_SERVER_URL"] = "http://user:private-config-marker@127.0.0.1:8765"
            elif local == "alias":
                link = root / "staging-alias"
                try:
                    link.symlink_to(staging, target_is_directory=True)
                except OSError as error:
                    if os.name == "nt" and getattr(error, "winerror", None) in {5, 1314}:
                        self.skipTest("directory symlinks unavailable without changing Windows permissions")
                    raise
                staging = link
            system = root / "system" / "opencode"
            system.parent.mkdir()
            env["ProgramData"] = str(system.parent)
            if isinstance(managed, (dict, str)):
                system.mkdir()
                if isinstance(managed, str):
                    (system / "opencode.json").write_text(managed, encoding="utf-8")
                else:
                    ac5.write_json(system / "opencode.json", managed)
                if local != "unapproved_managed":
                    env[ac5.MANAGED_CONFIG_ENV] = str(system)
            before = sorted(path.relative_to(root) for path in root.rglob("*"))
            out = io.StringIO()
            dispatch = wire.dispatch

            def read_only(method, url, body, headers):
                self.assertEqual((method, body), ("GET", None))
                status, data, out_headers = dispatch(method, url, body, headers)
                parsed = urlsplit(url)
                if parsed.path == "/api/config" and isinstance(managed, dict):
                    path = str(system / "opencode.json")
                    data = [{"type": "document", "path": path, "info": {"policies": managed["policies"]}},
                            *data, {"type": "document", "path": path, "info": {"$schema": managed["$schema"]}},
                            {"type": "directory", "path": str(system)}]
                return status, alter(parsed.path, parse_qs(parsed.query), data), out_headers

            connect = OSError("private-config-marker") if local == "down" else wire.connect
            system_discovery = (managed if isinstance(managed, Exception) else
                                 ac5.attached_system_path if os.name == "nt" else None)
            path_open = Path.open

            def no_global_file_reads(path, *args, **kwargs):
                self.assertFalse(path.is_relative_to(wire.home))
                return path_open(path, *args, **kwargs)

            with patch.dict(os.environ, env, clear=True), \
                    patch.object(Path, "home", return_value=wire.home), \
                    patch.object(Path, "open", new=no_global_file_reads), \
                    patch.object(ac5, "HTTPConnection", side_effect=connect) as transport, \
                    patch.object(ac5, "attached_system_path", side_effect=system_discovery, return_value=system), \
                    fixture_presence(root), patch.object(ac5, "run_scratch", wraps=ac5.run_scratch) as allocate, \
                    patch.object(wire, "dispatch", side_effect=read_only), redirect_stdout(out):
                code = ac5.main([*args, str(staging)])
            raw = out.getvalue()
            for private in ("synthetic-smoke-secret", "private-config-marker", "ses_foreign",
                            json.dumps(str(root))[1:-1], root.as_posix()):
                self.assertNotIn(private, raw)
            report = json.loads(raw)
            if report["checks"]["staging"]["status"] == ac5.NOT_RUN:
                allocate.assert_not_called()
                if ordinary is None:
                    transport.assert_not_called()
                else:
                    self.assertTrue(all(row == ("GET", "/api/info") for row in wire.requests))
            self.assertEqual(sorted(path.relative_to(root) for path in root.rglob("*")), before)
            self.assertFalse(wire.runs)
            return code, report, wire.requests

    def test_preflight_prepares_native_workspace_and_only_reads(self):
        def check_source(route, query, data):
            if route == "/api/config":
                self.assertEqual([entry["type"] for entry in data], ["directory", "document"])
                workspace = Path(query["location[directory]"][0])
                self.assertEqual(data[1], {"type": "document", "path": str(workspace / "opencode.json"), "info": {}})
            return data

        code, report, requests = self.preflight(check_source)
        self.assertEqual((code, report["status"]), (0, ac5.PASS))
        self.assertEqual(report["worker_completion"], ac5.PASS)
        self.assertEqual({row["status"] for row in report["checks"].values()}, {ac5.PASS})
        self.assertEqual({path for _, path in requests}, {
            "/api/info", "/api/session", "/api/session/active", "/api/session/ses_foreign", "/api/location",
            "/api/config", "/api/agent", "/api/permission/saved", "/api/plugin", "/api/command", "/api/mcp"})
        native = ac5.Native(8765, None, Path("."))
        native.model_free = True
        with patch.object(ac5, "HTTPConnection") as connect:
            for method, path in (("POST", "/api/session"), ("GET", "/api/model"),
                                 ("POST", "/api/permission/saved"), ("POST", f"/api/session/{SID}/prompt")):
                with self.assertRaisesRegex(ac5.Blocked, "^PREFLIGHT_ROUTE_NOT_READ_ONLY$"):
                    native.json(path, method=method)
            connect.assert_not_called()

    def test_preflight_collects_independent_failures_and_redacts_native_values(self):
        secret = "private-config-marker"

        def failures(route, _query, data):
            if route == "/api/config":
                data.append({"type": "document", "path": str(Path(data[0]["path"]).parent / (secret + ".json")),
                             "info": {"providers": {secret: {"apiKey": secret}}}})
            elif route == "/api/permission/saved":
                data["data"] = [{"action": "read", "resource": secret}]
            elif route == "/api/agent":
                data["data"][0]["permissions"] = [{"action": "*", "resource": "*", "effect": "allow"}]
            elif route == "/api/plugin":
                data["data"].pop()
            elif route == "/api/command":
                data["data"].append({"name": secret})
            elif route == "/api/mcp":
                return b'{not JSON "private-config-marker"'
            return data

        code, report, _ = self.preflight(failures)
        self.assertEqual((code, report["status"]), (1, "BLOCKED"))
        expected = {"config": (ac5.FAIL, "EXTERNAL_CONFIG_SOURCE"),
                    "saved_permissions": (ac5.FAIL, "UNEXPECTED_SAVED_PERMISSION"),
                    "effective_permissions": (ac5.FAIL, "CONTROL_BUILD_PERMISSION_DRIFT"),
                    "plugins": (ac5.FAIL, "MANAGED_POLICY_PLUGIN_UNVERIFIED"),
                    "commands": (ac5.FAIL, "UNAPPROVED_COMMAND_INVENTORY"),
                    "mcp": (ac5.NOT_OBSERVED, "NATIVE_SCHEMA_OR_LOCAL_IO_UNVERIFIED")}
        self.assertEqual({name: (row["status"], row["blocker"]) for name, row in report["checks"].items()
                          if row["status"] != ac5.PASS}, expected)

    def test_preflight_requires_exact_typed_source_and_live_safe_content(self):
        def mutate(mode):
            def alter(route, _query, entries):
                if route == "/api/config":
                    if mode == "directory_as_document":
                        entries[0].update(type="document", info={})
                    elif mode == "undeclared_directory":
                        entries[0]["path"] = str(Path(entries[0]["path"]).with_name("private-config-marker"))
                    elif mode == "unreported":
                        entries.pop()
                    elif mode == "virtual":
                        entries.append({"type": "document", "info": {"policies": []}})
                    elif mode == "unsafe_policy":
                        entries[1]["info"] = {"policies": [{"action": "tool.use", "resource": "private-config-marker",
                                                            "effect": "allow"}]}
                    else:
                        entries[1]["info"] = {"update": "notify"}
                return entries

            return alter

        for mode, reason in (("directory_as_document", "CONFIG_SOURCE_KIND_OR_DUPLICATE"),
                             ("undeclared_directory", "EXTERNAL_CONFIG_SOURCE"),
                             ("unreported", "CONFIG_SOURCE_INVENTORY_INCOMPLETE"),
                             ("virtual", "CONFIG_PROVENANCE_UNVERIFIED"),
                             ("unsafe_policy", "UNAPPROVED_CONFIG_CONTENT"), ("drift", "LIVE_CONFIG_CONTENT_MISMATCH")):
            with self.subTest(mode=mode):
                code, report, _ = self.preflight(mutate(mode))
                self.assertEqual((code, report["checks"]["config"]["blocker"]), (1, reason))
        code, report, requests = self.preflight(declare=False)
        self.assertEqual((code, report["checks"]["lab_config"]["blocker"], requests),
                         (1, "LAB_CONFIG_DIRECTORY_REQUIRED", []))

    def test_ordinary_preflight_accepts_only_exact_global_projection_for_lifecycle(self):
        ordinary = {"$schema": "https://opencode.ai/config.json", "update": "disable", "warming": False}
        code, report, requests = self.preflight(ordinary=ordinary)
        self.assertEqual((code, report["config_mode"], report["status"], report["technical_smoke"], report["campaign"]),
                         (0, "ordinary_global_lifecycle_only", ac5.PASS, ac5.NOT_RUN, ac5.NOT_RUN))
        self.assertEqual({row["status"] for row in report["checks"].values()}, {ac5.PASS})
        self.assertIn(("GET", "/api/config"), requests)

        for fault, check, reason in (
            ("mode_conflict", "lab_config", "ATTACHED_CONFIG_MODE_CONFLICT"),
            ("global_missing", "lab_config", "ORDINARY_GLOBAL_SOURCE_MISSING"),
            ("global_alias", "lab_config", "ORDINARY_GLOBAL_SOURCE_NOT_DEFAULT_PATH"),
            ("global_other", "lab_config", "ORDINARY_GLOBAL_SOURCE_NOT_DEFAULT_PATH"),
            ("global_extra", "lab_config", "ORDINARY_GLOBAL_DIRECTORY_NOT_SINGLE_SOURCE"),
            ("global_compat", "lab_config", "AMBIENT_CONFIG_DISCOVERY"),
            ("global_overlap", "target_scope", "LAB_CONFIG_WORKSPACE_OVERLAP"),
        ):
            with self.subTest(fault=fault):
                code, report, requests = self.preflight(ordinary=ordinary, local=fault)
                checks = report["checks"]
                self.assertEqual((code, checks[check]["blocker"]), (1, reason))
                self.assertEqual(checks["config_model"]["status"], ac5.NOT_RUN)
                if check == "lab_config":
                    self.assertEqual((checks["host"]["status"], requests), (ac5.PASS, [("GET", "/api/info")] * 2))
                else:
                    self.assertEqual(requests, [])
        code, report, requests = self.preflight(ordinary=ordinary, managed={"$schema": ordinary["$schema"],
            "policies": [{"action": "tool.use", "resource": "question:*", "effect": "deny"}]})
        self.assertEqual((code, report["checks"]["managed_config"]["blocker"], requests),
                         (1, "ORDINARY_GLOBAL_MANAGED_LAYER_UNVERIFIED", [("GET", "/api/info")] * 2))

    def test_ordinary_preflight_aggregates_redacted_live_source_and_projection_failures(self):
        def change_source(fault):
            def alter(route, _query, data):
                if route == "/api/config":
                    if fault == "precedence":
                        data[0], data[1] = data[1], data[0]
                    elif fault == "missing":
                        del data[0]
                    elif fault == "duplicate":
                        data.append(data[0].copy())
                    elif fault == "pathless":
                        del data[0]["path"]
                    elif fault == "aliased":
                        path = Path(data[0]["path"])
                        data[0]["path"] = str(path.parent) + os.sep + "." + os.sep + path.name
                    elif fault == "layered":
                        path = str(Path(data[0]["path"]).with_suffix(".jsonc"))
                        data.insert(1, {"type": "document", "path": path, "info": {}})
                    else:
                        data[0]["info"] = []
                return data
            return alter

        for fault, reason in (("precedence", "CONFIG_SOURCE_PRECEDENCE_UNVERIFIED"),
                              ("missing", "CONFIG_SOURCE_INVENTORY_INCOMPLETE"),
                              ("duplicate", "CONFIG_SOURCE_KIND_OR_DUPLICATE"),
                              ("pathless", "CONFIG_PROVENANCE_UNVERIFIED"),
                              ("aliased", "ORDINARY_GLOBAL_SOURCE_PROJECTION_UNVERIFIED"),
                              ("layered", "EXTERNAL_CONFIG_SOURCE"),
                              ("shape", "ORDINARY_GLOBAL_SOURCE_PROJECTION_UNVERIFIED")):
            with self.subTest(fault=fault):
                code, report, _ = self.preflight(change_source(fault), ordinary={})
                checks = report["checks"]
                self.assertEqual((code, checks["config"]["blocker"]), (1, reason))
                self.assertEqual({checks[key]["status"] for key in
                                  ("config_model", "config_settings", "config_policy")}, {ac5.NOT_RUN})
                self.assertEqual({checks[key]["status"] for key in
                                  ("sessions", "effective_agent", "effective_model", "effective_permissions",
                                   "saved_permissions", "plugins", "commands", "mcp", "host_identity", "cleanup")},
                                 {ac5.PASS})

        marker = "private-config-marker"

        def override(route, _query, data):
            if route == "/api/agent":
                data["data"][0]["request"]["headers"] = {"Authorization": marker}
                data["data"].append({"id": "title", "model": ac5.LIFECYCLE_SELECTION["model"]})
            elif route == "/api/permission/saved":
                data["data"].append({"action": "read", "resource": marker})
            elif route == "/api/plugin":
                data["data"].append({"id": marker, "source": {"type": "package", "package": marker},
                                     "state": {"status": "active"}})
            elif route == "/api/command":
                data["data"].append({"name": marker})
            elif route == "/api/mcp":
                data["data"].append({"name": marker})
            return data

        code, report, _ = self.preflight(override, ordinary={
            "permissions": [{"action": "question", "resource": marker, "effect": "deny"}],
            "policies": [{"action": "tool.use", "resource": marker, "effect": "deny"}],
            "default_agent": marker, "model": marker, "providers": {marker: {"apiKey": marker}},
            "plugins": [marker], "mcp": {"servers": {marker: {"url": marker}}}, marker: marker,
        })
        checks = report["checks"]
        self.assertEqual((code, report["status"]), (1, "BLOCKED"))
        self.assertEqual({k: row["blocker"] for k, row in checks.items() if row["status"] != ac5.PASS}, {
            "config_policy": "ORDINARY_GLOBAL_POLICY_UNVERIFIED",
            "config_agent": "ORDINARY_GLOBAL_CONFIG_AGENT_OVERRIDE",
            "config_model": "ORDINARY_GLOBAL_CONFIG_MODEL_OVERRIDE",
            "config_integrations": "ORDINARY_GLOBAL_CONFIG_INTEGRATION_OVERRIDE",
            "config_settings": "ORDINARY_GLOBAL_CONFIG_SETTING_UNVERIFIED",
            "effective_agent": "ORDINARY_GLOBAL_EFFECTIVE_AGENT_OVERRIDE",
            "effective_model": "ORDINARY_GLOBAL_EFFECTIVE_MODEL_OVERRIDE",
            "saved_permissions": "UNEXPECTED_SAVED_PERMISSION",
            "plugins": "UNAPPROVED_PLUGIN",
            "commands": "UNAPPROVED_COMMAND_INVENTORY",
            "mcp": "UNAPPROVED_MCP_INVENTORY",
        })

    def test_ordinary_preflight_blocks_late_source_identity_drift(self):
        document = None

        def drift(route, _query, data):
            nonlocal document
            if route == "/api/config":
                document = Path(data[0]["path"])
            elif route == "/api/mcp":
                assert document is not None
                saved = document.lstat()
                os.utime(document, ns=(saved.st_atime_ns, saved.st_mtime_ns - 2_000_000_000))
            return data

        code, report, _ = self.preflight(drift, ordinary={"share": "manual"})
        checks = report["checks"]
        self.assertEqual((code, checks["config"]["status"], checks["source_integrity"]["blocker"],
                          checks["cleanup"]["status"]), (1, ac5.PASS, "ORDINARY_GLOBAL_SOURCE_DRIFT", ac5.PASS))

    def test_ordinary_preflight_keeps_independent_agent_evidence(self):
        def agents(route, _query, data):
            if route == "/api/agent":
                build, = data["data"]
                build["permissions"] = [{"action": "question", "resource": "*", "effect": "deny"}]
                data["data"].append({**build, "id": "private-config-marker",
                                     "model": {"providerID": "private-config-marker", "id": "fixture"}})
            return data

        code, report, requests = self.preflight(agents, ordinary={})
        self.assertEqual(code, 1)
        self.assertEqual(requests.count(("GET", "/api/agent")), 1)
        checks = report["checks"]
        self.assertEqual({k: checks[k]["blocker"] for k in ("agents", "effective_model", "effective_permissions")}, {
            "agents": "UNAPPROVED_AGENT_INVENTORY",
            "effective_model": "ORDINARY_GLOBAL_EFFECTIVE_MODEL_OVERRIDE",
            "effective_permissions": "CONTROL_BUILD_PERMISSION_DRIFT",
        })
        self.assertEqual(checks["effective_agent"]["status"], ac5.PASS)

    def test_ordinary_preflight_leaves_invalid_build_rules_unobserved(self):
        for fault, reason in (("duplicate", "ORDINARY_GLOBAL_BUILD_PROJECTION_UNVERIFIED"),
                              ("missing", "ORDINARY_GLOBAL_BUILD_PROJECTION_UNVERIFIED"),
                              ("malformed", "EFFECTIVE_PERMISSION_RULES_UNVERIFIED")):
            with self.subTest(fault=fault):
                def alter(route, _query, data):
                    if route == "/api/agent":
                        agents = data["data"]
                        if fault == "duplicate":
                            agents.append(agents[0].copy())
                        elif fault == "missing":
                            agents[0]["id"] = "plan"
                        else:
                            agents[0]["permissions"] = [{"effect": ["allow"]}]
                    return data

                code, report, _ = self.preflight(alter, ordinary={})
                checks = report["checks"]
                self.assertEqual((code, checks["effective_permissions"]["status"],
                                  checks["effective_permissions"]["blocker"]), (1, ac5.NOT_OBSERVED, reason))
                self.assertEqual(checks["effective_model"]["status"], ac5.PASS)

    def test_preflight_blocks_unverified_project_and_managed_policy_context(self):
        def mismatch(route, _query, data):
            if route == "/api/location":
                data["project"]["canonical"] = str(Path(data["directory"]).parent)
            return data

        code, report, requests = self.preflight(mismatch)
        self.assertEqual((code, report["checks"]["workspace"]["blocker"]), (1, "WORKSPACE_SCOPE_UNVERIFIED"))
        self.assertEqual(report["checks"]["sessions"]["status"], ac5.PASS)
        self.assertNotIn(("GET", "/api/permission/saved"), requests)
        self.assertEqual(report["checks"]["saved_permissions"]["status"], ac5.NOT_RUN)

        code, report, requests = self.preflight(managed=ac5.Blocked("MANAGED_POLICY_PROVENANCE_UNVERIFIED"))
        self.assertEqual((code, report["checks"]["managed_config"]["blocker"]),
                         (1, "MANAGED_POLICY_PROVENANCE_UNVERIFIED"))
        self.assertFalse(requests)

    def test_preflight_rejects_overlapping_or_aliased_roots_before_effects(self):
        for fault in ("equal", "ancestor", "nested", "alias"):
            with self.subTest(fault=fault):
                code, report, requests = self.preflight(local=fault)
                check, blocker = ("preparation", "FILESYSTEM_ALIAS") if fault == "alias" \
                    else ("lab_config", "LAB_CONFIG_DIRECTORY_NOT_EMPTY") if fault == "nested" \
                    else ("target_scope", "LAB_CONFIG_WORKSPACE_OVERLAP")
                self.assertEqual((code, report["checks"][check]["blocker"], requests), (1, blocker, []))

    def test_preflight_reports_local_source_and_connection_input_before_io(self):
        code, report, requests = self.preflight(local="independent")
        self.assertEqual((code, requests), (1, []))
        checks = report["checks"]
        self.assertEqual((checks["preparation"]["blocker"], checks["lab_config"]["blocker"],
                          checks["connection_input"]["blocker"], checks["host"]["status"]),
                         ("AMBIENT_CONFIG_DISCOVERY", "LAB_CONFIG_DIRECTORY_NOT_EMPTY",
                          "ATTACHED_HOST_LOOPBACK_ORIGIN_REQUIRED", ac5.NOT_RUN))
        code, report, requests = self.preflight(local="down")
        self.assertEqual((code, report["checks"]["host"]["blocker"], requests),
                         (1, "ATTACHED_HOST_UNREACHABLE", []))
        self.assertEqual({report["checks"][key]["status"] for key in
                          ("preparation", "lab_config", "managed_config", "connection_input", "cleanup")}, {ac5.PASS})

    def test_preflight_keeps_completed_checks_when_wait_ends_before_worker(self):
        for stop, phase in ((KeyboardInterrupt, "preparation"), (ac5.Empty, "cleanup")):
            with self.subTest(phase=phase), tempfile.TemporaryDirectory() as parent:
                root = Path(parent).resolve()
                wire = AttachedWire(root)
                staging = root / "staging"
                staging.mkdir()
                reached, release = threading.Event(), threading.Event()
                jobs = []
                spawn, read_lab, rmtree = ac5.spawn_job, ac5.attached_lab_config, shutil.rmtree
                out = io.StringIO()

                def pause():
                    reached.set()
                    self.assertTrue(release.wait(5))

                def lab():
                    if phase == "preparation":
                        pause()
                    return read_lab()

                def remove(path):
                    if phase == "cleanup":
                        pause()
                    return rmtree(path)

                def stop_wait(*, timeout):
                    self.assertGreater(timeout, 0)
                    self.assertTrue(reached.wait(5))
                    raise stop

                def launch(func):
                    jobs.append(spawn(func))
                    return SimpleNamespace(get=stop_wait)

                with patch.dict(os.environ, wire.env, clear=True), fixture_presence(root), \
                        patch.object(ac5, "attached_system_path", return_value=root / "system" / "opencode"), \
                        patch.object(ac5, "attached_lab_config", side_effect=lab), \
                        patch.object(shutil, "rmtree", side_effect=remove), \
                        patch.object(ac5, "HTTPConnection", side_effect=OSError("private-config-marker")), \
                        patch.object(ac5, "spawn_job", side_effect=launch), redirect_stdout(out):
                    try:
                        self.assertEqual(ac5.main(["preflight", "--attached-host", str(staging)]), 1)
                        snapshot = out.getvalue()
                    finally:
                        release.set()
                        job, = jobs
                        self.assertTrue(job.get(timeout=5)[0])
                self.assertNotIn("private-config-marker", snapshot)
                self.assertNotIn(str(root), snapshot)
                report = json.loads(snapshot)
                self.assertEqual((report["blocker"], report["worker_completion"], report["status"]),
                                 ("PREFLIGHT_INTERRUPTED_OR_DEADLINE", ac5.NOT_OBSERVED, "BLOCKED"))
                checks = report["checks"]
                self.assertEqual(checks["preparation"]["status"], ac5.PASS)
                if phase == "preparation":
                    self.assertEqual((checks["lab_config"]["status"], checks["staging"]["status"],
                                      checks["host"]["status"], checks["cleanup"]["status"]),
                                     (ac5.NOT_OBSERVED, ac5.NOT_RUN, ac5.NOT_RUN, ac5.NOT_RUN))
                else:
                    self.assertEqual((checks["staging"]["status"], checks["host"]["blocker"],
                                      checks["sessions"]["status"], checks["cleanup"]["status"]),
                                     (ac5.PASS, "ATTACHED_HOST_UNREACHABLE", ac5.NOT_RUN, ac5.NOT_OBSERVED))
                self.assertEqual(list(staging.iterdir()), [])

    def test_preflight_accepts_only_exact_managed_policy_projection(self):
        config = {"$schema": "https://opencode.ai/config.json", "policies": [
            {"action": "tool.use", "resource": "shell:private-config-marker*", "effect": "deny"}]}
        code, report, _ = self.preflight(managed=config)
        self.assertEqual((code, report["checks"]["config"]["status"]), (0, ac5.PASS))

        def drift(route, _query, data):
            if route == "/api/config":
                data[0] = {**data[0], "info": {"policies": []}}
            return data

        code, report, _ = self.preflight(drift, managed=config)
        self.assertEqual((code, report["checks"]["config"]["blocker"]), (1, "MANAGED_CONFIG_PROJECTION_MISMATCH"))
        code, report, requests = self.preflight(managed={**config, "plugins": ["not-approved"]})
        self.assertEqual((code, report["checks"]["managed_config"]["blocker"], requests),
                         (1, "UNAPPROVED_CONFIG_CONTENT", []))
        code, report, requests = self.preflight(managed=config, local="unapproved_managed")
        self.assertEqual((code, report["checks"]["managed_config"]["blocker"], requests),
                         (1, "MANAGED_CONFIG_DIRECTORY_AUTHORIZATION_REQUIRED", []))
        code, report, requests = self.preflight(managed="/* {file:private-config-marker} */ {}")
        self.assertEqual((code, report["checks"]["managed_config"]["blocker"], requests),
                         (1, "DYNAMIC_CONFIG_SOURCE_UNAPPROVED", []))

    def test_owned_preflight_does_not_launch_or_change_native_state(self):
        out = io.StringIO()
        with patch.object(ac5, "owned_process") as launch, patch.object(ac5, "HTTPConnection") as connect, \
                patch.object(ac5, "run_scratch") as allocate, redirect_stdout(out):
            self.assertEqual(ac5.main(["preflight"]), 1)
        report = json.loads(out.getvalue())
        self.assertEqual((report["mode"], report["blocker"]),
                         ("owned_model_free_preflight", "OWNED_SERVE_REGULAR_DB_SIDE_EFFECTS_UNCONTROLLED"))
        launch.assert_not_called()
        connect.assert_not_called()
        allocate.assert_not_called()

    @contextmanager
    def attached_lab(self):
        with tempfile.TemporaryDirectory(prefix="ac5 & fixture ") as parent:
            fixture = Path(parent).resolve()
            with fixture_presence(fixture), \
                    patch.object(ac5, "attached_system_path", return_value=fixture / "system" / "opencode"), \
                    ac5.run_scratch(fixture, {"cleanup": ac5.NOT_RUN}) as root:
                workspace = root / "work"
                ac5.allocate_attached_lab(workspace)
                yield workspace

    def smoke(self, *, fault=None, mode="form", env=None, host_fault=None, ordinary=None):
        from tests import ac5_benchmark_runner_native_smoke as smoke

        with tempfile.TemporaryDirectory() as parent:
            root = Path(parent).resolve()
            wire = AttachedWire(root, fault, mode, host_fault)
            staging = root / "staging"
            staging.mkdir()
            if fault == "ambient":
                (staging / ".opencode").mkdir()
            process_env = dict(wire.env if env is None else {ac5.LAB_CONFIG_ENV: str(wire.lab_config), **env})
            args = ["--attached-host"]
            if ordinary is not None:
                process_env.pop(ac5.LAB_CONFIG_ENV)
                args += ["--ordinary-global-config", str(wire.ordinary_source(ordinary))]
            if fault != "scratch_missing":
                process_env["AC5_LAB_ROOT"] = str(staging)
            if fault == "scratch_relative":
                process_env["AC5_LAB_ROOT"] = "relative"
            elif fault == "scratch_overlap":
                process_env["AC5_LAB_ROOT"] = str(wire.lab_config)
            out = io.StringIO()
            with patch.dict(os.environ, process_env, clear=True), \
                    patch.object(Path, "home", return_value=wire.home), \
                    patch.object(ac5, "attached_system_path", return_value=root / "system" / "opencode"), \
                    fixture_presence(root), patch.object(tempfile, "gettempdir") as temp_discovery, \
                    patch.object(ac5, "run_scratch", wraps=ac5.run_scratch) as allocate, \
                    patch.object(ac5, "HTTPConnection", side_effect=wire.connect) as transport, redirect_stdout(out):
                code = smoke.main(args)
            temp_discovery.assert_not_called()
            if fault in {"scratch_missing", "scratch_relative", "scratch_overlap"}:
                allocate.assert_not_called()
                transport.assert_not_called()
                self.assertFalse(list(wire.lab_config.iterdir()))
            raw = out.getvalue()
            self.assertNotIn("synthetic-smoke-secret", raw)
            self.assertNotIn("ses_foreign", raw)
            self.assertNotIn(smoke.PROMPT, raw)
            report = json.loads(raw)
            if ordinary is not None:
                self.assertNotIn(json.dumps(str(root))[1:-1], raw)
                self.assertNotRegex(raw, r"(?i)\b[0-9a-f]{64}\b")
                self.assertNotRegex(raw, r'"(?:[^"]*sha256|qualification_manifest|transport_settings)"\s*:')
            manifest = report.get("qualification_manifest")
            if manifest:
                receipt = json.dumps(manifest, indent=2, sort_keys=True).encode() + b"\n"
                self.assertEqual(report["qualification_manifest_sha256"], ac5.sha(receipt))
                self.assertEqual(manifest["input"]["sha256"], ac5.sha(smoke.PROMPT.encode()))
                self.assertEqual(manifest["token_limit"], 10_000)
            if report["cleanup"] == ac5.PASS:
                self.assertEqual(list(staging.iterdir()), [])
            if "retained_scratch_root" in report:
                self.assertTrue(Path(report["retained_scratch_root"]).is_dir())
            if "retained_scratch_id" in report:
                self.assertTrue((staging / report["retained_scratch_id"]).is_dir())
        return code, report, wire

    def test_smoke_has_no_temp_discovery_or_effects_for_rejected_scratch(self):
        for fault, reason in (("scratch_missing", "ATTACHED_SCRATCH_PARENT_REQUIRED"),
                              ("scratch_relative", "PREFLIGHT_LAB_ROOT_REQUIRED"),
                              ("scratch_overlap", "LAB_CONFIG_WORKSPACE_OVERLAP")):
            with self.subTest(fault=fault):
                code, report, wire = self.smoke(fault=fault)
                self.assertEqual((code, report["blocker"], report["cleanup"], wire.requests),
                                 (1, reason, ac5.NOT_RUN, []))

    def test_smoke_rejects_ambient_discovery_and_identical_control_policy_drift(self):
        code, report, wire = self.smoke(fault="ambient")
        self.assertEqual((code, report["blocker"], report["cleanup"], wire.requests),
                         (1, "AMBIENT_CONFIG_DISCOVERY", ac5.NOT_RUN, []))
        code, report, wire = self.smoke(fault="policy_both")
        self.assertEqual((code, report["blocker"]), (1, "CONTROL_BUILD_PERMISSION_DRIFT"))
        self.assertFalse(any(method == "POST" for method, _ in wire.requests))
        self.assertNotIn("qualification_manifest", report)

    def test_ordinary_smoke_uses_same_contract_and_pins_before_create(self):
        code, report, wire = self.smoke(fault="plan_first", ordinary={"update": "disable"})
        self.assertEqual((code, report["config_mode"], report["preflight"], report["cancellation"]),
                         (0, "ordinary_global_lifecycle_only", ac5.PASS, ac5.PASS))
        created = wire.requests.index(("POST", "/api/session"))
        self.assertEqual(wire.requests[:created].count(("GET", "/api/config")), 2)
        for fault, projection, reason in (
            ("ordinary_drift", {"update": "disable"}, "CONFIG_PARITY_UNVERIFIED"),
            ("policy_both", {}, "CONTROL_BUILD_PERMISSION_DRIFT"),
            ("unknown_agent", {}, "UNAPPROVED_AGENT_INVENTORY"),
            (None, {"plugins": ["private-config-marker"]}, "ORDINARY_GLOBAL_CONFIG_INTEGRATION_OVERRIDE"),
        ):
            with self.subTest(fault=fault, reason=reason):
                code, report, wire = self.smoke(fault=fault, ordinary=projection)
                self.assertEqual((code, report["blocker"]), (1, reason))
                self.assertFalse(any(method == "POST" for method, _ in wire.requests))

    def test_ordinary_smoke_blocks_source_drift_at_mutation_boundaries(self):
        for fault, reason, before_create in (
            ("source_drift_create_inventory", "ORDINARY_GLOBAL_SOURCE_DRIFT", True),
            ("source_drift_create_boundary", "ORDINARY_GLOBAL_SOURCE_DRIFT", True),
            ("source_drift_prompt_boundary", "ORDINARY_GLOBAL_SOURCE_DRIFT", False),
            ("workspace_config_create_boundary", "ORDINARY_GLOBAL_WORKSPACE_CONFIG_UNAPPROVED", True),
            ("workspace_config_prompt_boundary", "ORDINARY_GLOBAL_WORKSPACE_CONFIG_UNAPPROVED", False),
        ):
            with self.subTest(fault=fault):
                code, report, wire = self.smoke(fault=fault, ordinary={"update": "disable"})
                self.assertEqual((code, report["blocker"], report["cleanup"]), (1, reason, ac5.NOT_OBSERVED))
                self.assertIn("retained_scratch_id", report)
                self.assertNotIn("retained_scratch_root", report)
                posts = [path for method, path in wire.requests if method == "POST"]
                if before_create:
                    self.assertEqual(posts, [])
                else:
                    sid, = wire.runs
                    self.assertEqual(posts, ["/api/session", f"/api/session/{sid}/interrupt"])
                    self.assertEqual(report["native"]["admitted_submissions"], 0)
                    self.assertNotEqual(report["cancellation_receipt"], "CONFIRMED")

        code, report, wire = self.smoke(fault="source_drift_after_prompt", ordinary={"update": "disable"})
        sid, = wire.runs
        self.assertEqual((code, report["blocker"], report["cancellation_receipt"], report["cleanup"]),
                         (1, "ORDINARY_GLOBAL_SOURCE_DRIFT", "CONFIRMED", ac5.PASS))
        self.assertEqual([path for method, path in wire.requests if method == "POST" and path.endswith("/interrupt")],
                         [f"/api/session/{sid}/interrupt"])

    def test_owner_entrypoint_pins_current_reference_before_new_session_and_only_interrupts_own(self):
        env = {"AC5_OPENCODE_SERVER_URL": AttachedWire.env["AC5_OPENCODE_SERVER_URL"],
               "OPENCODE_SERVER_PASSWORD": AttachedWire.env["OPENCODE_PASSWORD"]}
        code, report, wire = self.smoke(env=env)
        self.assertEqual((code, report["preflight"], report["cancellation"], report["cleanup"]),
                         (0, ac5.PASS, ac5.PASS, ac5.PASS))
        self.assertFalse(report["host_shutdown_sent"])
        self.assertEqual(report["db_os_isolation"], ac5.NOT_OBSERVED)
        self.assertEqual(report["inventory_source"], "SEPARATE_EMPTY_ROOT_CURRENT_MODEL_FREE")
        self.assertEqual(report["qualification_manifest"]["settings"]["permission_sha256"],
                         ac5.sha(ac5.canonical(AttachedWire.rules)))
        created = wire.requests.index(("POST", "/api/session"))
        self.assertEqual(wire.requests[:created].count(("GET", "/api/agent")), 2)
        sid, = wire.runs
        self.assertEqual([path for method, path in wire.requests if method == "POST" and path.endswith("/interrupt")],
                         [f"/api/session/{sid}/interrupt"])

    def test_attached_preflight_never_pages_through_large_foreign_history(self):
        with self.attached_lab() as workspace:
            wire = AttachedWire(workspace.parent, mode="normal")
            wire.history.extend({**wire.foreign, "id": f"ses_history_{i}"} for i in range(3300))
            wire.history.append({"id": "ses_nested", "location": {"directory": str(workspace / "nested")}})
            before = ac5.canonical(wire.history)
            with patch.dict(os.environ, wire.env, clear=True), \
                    patch.object(ac5, "HTTPConnection", side_effect=wire.connect):
                # The old attached route used this same unfiltered paginator.
                with self.assertRaisesRegex(ac5.Blocked, "^NATIVE_PAGINATION_LIMIT$"):
                    ac5.Native(8765, AttachedWire.env["OPENCODE_PASSWORD"], workspace).inventory()
                self.assertEqual(len(wire.list_queries), 32)
                self.assertTrue(all(not filters for filters, _ in wire.list_queries))
                wire.list_queries.clear()
                wire.requests.clear()
                with ac5.attached_opener()(workspace, None, None, launch_deadline=time.monotonic() + 5) as native:
                    sid = native.bootstrap(time.monotonic() + 5, EXPECT)
                    result, _ = ac5.observe(native, sid, workspace, EXPECT, "hello", 5, 100, "native_total")
            self.assertEqual((result["status"], result["admitted_submissions"]), (ac5.PASS, 1))
            self.assertEqual(set(tuple(filters.items()) for filters, _ in wire.list_queries), {
                (("directory", str(workspace)),), (("parentID", sid),)})
            self.assertIn(({"directory": str(workspace)}, 1), wire.list_queries)
            self.assertIn(("GET", f"/api/session/{sid}"), wire.requests[:wire.requests.index(("POST", "/api/session"))])
            self.assertIn(("GET", "/api/session/ses_foreign"), wire.requests)
            self.assertEqual([row for row in wire.requests if row[0] == "POST" and not row[1].endswith("/wait")],
                             [("POST", "/api/session"), ("POST", f"/api/session/{sid}/prompt")])
            self.assertEqual(ac5.canonical(wire.history), before)

    def test_attached_unclassifiable_active_session_blocks_dispatch(self):
        with self.attached_lab() as workspace:
            wire = AttachedWire(workspace, mode="normal")
            with patch.dict(os.environ, wire.env, clear=True), \
                    patch.object(ac5, "HTTPConnection", side_effect=wire.connect):
                with ac5.attached_opener()(workspace, None, None, launch_deadline=time.monotonic() + 5) as native:
                    sid = native.bootstrap(time.monotonic() + 5, EXPECT)
                    start = len(wire.requests)
                    wire.history.clear()  # Still in the active map, but its lookup now returns typed 404.
                    result, _ = ac5.observe(native, sid, workspace, EXPECT, "hello", 5, 100, "native_total")
        self.assertEqual((result["blocker"], result["admitted_submissions"], result["interrupts"]),
                         ("NATIVE_ACTIVE_SESSION_UNVERIFIED", 0, {}))
        self.assertEqual(wire.requests[start:].count(("GET", "/api/session/ses_foreign")), 1)
        self.assertEqual([row for row in wire.requests if row[0] == "POST"], [("POST", "/api/session")])

    def test_attached_preflight_lookup_error_interrupts_only_verified_active_root(self):
        with self.attached_lab() as workspace:
            wire = AttachedWire(workspace)
            with patch.dict(os.environ, wire.env, clear=True), \
                    patch.object(ac5, "HTTPConnection", side_effect=wire.connect):
                with ac5.attached_opener()(workspace, None, None, launch_deadline=time.monotonic() + 5) as native:
                    sid = native.bootstrap(time.monotonic() + 5, EXPECT)
                    start = len(wire.requests)
                    wire.runs[sid].start(sid, "already running")
                    wire.history.clear()
                    wire.fault = "lookup_503"
                    result, _ = ac5.observe(native, sid, workspace, EXPECT, "hello", 5, 100, "native_total")
        self.assertEqual((result["blocker"], result["admitted_submissions"], result["interrupts"]),
                         ("NATIVE_HTTP_503", 0, {sid: True}))
        self.assertTrue(result["active_observed"])
        interrupt = ("POST", f"/api/session/{sid}/interrupt")
        self.assertEqual([row for row in wire.requests if row[0] == "POST"], [("POST", "/api/session"), interrupt])
        index = wire.requests.index(interrupt)
        self.assertEqual(wire.requests[index - 2:index], [("GET", f"/api/session/{sid}"), ("GET", "/api/info")])
        self.assertLess(wire.requests.index(("GET", "/api/session/ses_foreign"), start), index - 2)

    def test_attached_creation_requires_absent_id_and_empty_exact_lab(self):
        sid = "ses_" + "a" * 32
        for kind, blocker in (("existing", "REUSED_ROOT_SESSION_ID"), ("used", "REUSED_ROOT_SESSION_ID"),
                              ("occupied", "ATTACHED_WORKSPACE_ALREADY_USED"),
                              ("lookup_503", "NATIVE_HTTP_503"), ("lookup_404", "NATIVE_HTTP_404"),
                              ("lookup_wrong_id", "NATIVE_HTTP_404")):
            with self.subTest(kind=kind), self.attached_lab() as workspace:
                wire = AttachedWire(workspace, fault=kind)
                if kind == "existing":
                    wire.history.append({**wire.foreign, "id": sid})
                if kind == "occupied":
                    wire.history.append({"id": "ses_occupant", "location": {"directory": str(workspace)}})
                with patch.dict(os.environ, wire.env, clear=True), \
                        patch.object(ac5, "HTTPConnection", side_effect=wire.connect), \
                        patch.object(ac5, "uuid4", return_value=SimpleNamespace(hex=sid[4:])):
                    with ac5.attached_opener()(workspace, None, None, launch_deadline=time.monotonic() + 5) as native:
                        if kind == "used":
                            native.used_ids.add(sid)
                        with self.assertRaisesRegex(ac5.Blocked, f"^{blocker}$"):
                            native.bootstrap(time.monotonic() + 5, EXPECT)
                self.assertFalse(wire.runs)
                self.assertFalse(any(method == "POST" for method, _ in wire.requests))

    def test_attached_create_rejects_same_id_inserted_after_absence(self):
        with self.attached_lab() as workspace:
            wire = AttachedWire(workspace, mode="normal")
            sid = "ses_" + "a" * 32
            route = f"/api/session/{sid}"
            title = "concurrent request"
            original = wire.dispatch
            receipts = []

            def dispatch(method, path, body, headers):
                status, data, out_headers = original(method, path, body, headers)
                if (method, path) in {("GET", route), ("POST", "/api/session")}:
                    receipts.append((method, status, data))
                if (method, path, status) == ("GET", route, 404):
                    # A competing client wins after the absence lookup but before our create.
                    wire.runs[sid] = FakeNative(workspace, wire.mode, sid)
                    wire.titles[sid] = title
                return status, data, out_headers

            with patch.dict(os.environ, wire.env, clear=True), \
                    patch.object(ac5, "HTTPConnection", side_effect=wire.connect), \
                    patch.object(ac5, "uuid4", return_value=SimpleNamespace(hex=sid[4:])), \
                    patch.object(wire, "dispatch", side_effect=dispatch):
                with ac5.attached_opener()(workspace, None, None, launch_deadline=time.monotonic() + 5) as native:
                    with self.assertRaisesRegex(ac5.Blocked, "^CREATED_RESPONSE_PROJECTION_MISMATCH$"):
                        native.bootstrap(time.monotonic() + 5, EXPECT)
                    with self.assertRaisesRegex(ac5.Blocked, "^ROOT_BOOTSTRAP_NOT_PROVED$"):
                        native.confirm_bootstrap(sid)
        absent, created, stored = receipts
        self.assertEqual(absent, ("GET", 404, {"_tag": "SessionNotFoundError", "sessionID": sid, "message": "absent"}))
        self.assertEqual(created, ("POST", 200, {"data": wire.state(sid)}))
        self.assertEqual(stored, ("GET", 200, created[2]))
        self.assertEqual((created[2]["data"]["id"], created[2]["data"]["title"]), (sid, title))
        self.assertEqual([row for row in wire.requests if row[0] == "POST"], [("POST", "/api/session")])

    def test_attached_interrupt_rechecks_lab_duplicates_and_never_targets_foreign_id(self):
        with self.attached_lab() as workspace:
            wire = AttachedWire(workspace)
            with patch.dict(os.environ, wire.env, clear=True), \
                    patch.object(ac5, "HTTPConnection", side_effect=wire.connect):
                with ac5.attached_opener()(workspace, None, None, launch_deadline=time.monotonic() + 5) as native:
                    sid = native.bootstrap(time.monotonic() + 5, EXPECT)
                    with self.assertRaisesRegex(ac5.Blocked, "^ROOT_BOOTSTRAP_NOT_PROVED$"):
                        native.interrupt("ses_foreign")
                    wire.history.append(wire.state(sid))
                    with self.assertRaisesRegex(ac5.Blocked, "^SESSION_INVENTORY_INVALID$"):
                        native.interrupt(sid)
            self.assertEqual([row for row in wire.requests if row[0] == "POST"], [("POST", "/api/session")])

    def test_attached_scratch_never_adopts_existing_lab(self):
        with tempfile.TemporaryDirectory() as parent:
            parent = Path(parent).resolve()
            suffix = "a" * 32
            workspace = parent / ("ac5-attached-" + suffix) / "work"
            workspace.mkdir(parents=True)
            marker = workspace / "existing.txt"
            marker.write_text("existing")
            with patch.object(ac5, "uuid4", return_value=SimpleNamespace(hex=suffix)):
                with self.assertRaises(FileExistsError), ac5.run_scratch(parent, {"cleanup": ac5.NOT_RUN}):
                    self.fail("a colliding scratch root was accepted")
            wire = AttachedWire(parent)
            with patch.dict(os.environ, wire.env, clear=True), \
                    patch.object(ac5, "HTTPConnection", side_effect=wire.connect):
                with self.assertRaisesRegex(ac5.Blocked, "^ATTACHED_FRESH_LAB_REQUIRED$"), \
                        ac5.attached_opener()(workspace, None, None, launch_deadline=time.monotonic() + 5):
                    self.fail("a manually provisioned lab was accepted")
                with ac5.run_scratch(parent, {"cleanup": ac5.NOT_RUN}) as root:
                    child = root / "work"
                    child.mkdir()
                    with self.assertRaises(FileExistsError):
                        ac5.allocate_attached_lab(child)
                    with self.assertRaisesRegex(ac5.Blocked, "^ATTACHED_FRESH_LAB_REQUIRED$"), \
                            ac5.attached_opener()(child, None, None, launch_deadline=time.monotonic() + 5):
                        self.fail("a colliding child lab was accepted")
            self.assertEqual(list(workspace.iterdir()), [marker])
            self.assertEqual(marker.read_text(), "existing")
            self.assertFalse(wire.requests)

    def test_attached_lab_replaced_before_first_open_never_reaches_http(self):
        with self.attached_lab() as workspace:
            original = ac5.evidence_identity(workspace)
            workspace.rename(workspace.with_name("original"))
            workspace.mkdir()
            self.assertNotEqual(ac5.evidence_identity(workspace), original)
            wire = AttachedWire(workspace)
            with patch.dict(os.environ, wire.env, clear=True), \
                    patch.object(ac5, "HTTPConnection") as connect:
                with self.assertRaisesRegex(ac5.Blocked, "^EVIDENCE_DIRECTORY_DRIFT$"), \
                        ac5.attached_opener()(workspace, None, None, launch_deadline=time.monotonic() + 5):
                    self.fail("a replacement lab was accepted")
                connect.assert_not_called()

    def test_attached_workspace_cannot_be_reopened_after_bootstrap(self):
        with self.attached_lab() as workspace:
            wire = AttachedWire(workspace)
            with patch.dict(os.environ, wire.env, clear=True), \
                    patch.object(ac5, "HTTPConnection", side_effect=wire.connect):
                with ac5.attached_opener()(workspace, None, None, launch_deadline=time.monotonic() + 5) as native:
                    native.unused_workspace()
                with ac5.attached_opener()(workspace, None, None, launch_deadline=time.monotonic() + 5) as native:
                    native.bootstrap(time.monotonic() + 5, EXPECT)
                before = list(wire.requests)
                with self.assertRaisesRegex(ac5.Blocked, "^ATTACHED_WORKSPACE_ALREADY_USED$"), \
                        ac5.attached_opener()(workspace, None, None, launch_deadline=time.monotonic() + 5):
                    self.fail("the consumed lab was accepted again")
            self.assertEqual(wire.requests, before)

    def test_attached_windows_alias_is_invisible_only_while_idle(self):
        for phase in ("idle", "before_create", "before_dispatch"):
            with self.subTest(phase=phase), self.attached_lab() as workspace:
                alias = workspace.with_name("WORK")
                self.assertNotEqual(str(workspace), str(alias))
                if os.name == "nt":
                    self.assertTrue(alias.samefile(workspace))
                wire = AttachedWire(workspace, mode="normal")
                foreign_id = "ses_case_alias"
                wire.history.append({"id": foreign_id, "location": {"directory": str(alias)}})
                before = ac5.canonical(wire.history)
                with patch.dict(os.environ, wire.env, clear=True), \
                        patch.object(ac5, "HTTPConnection", side_effect=wire.connect):
                    with ac5.attached_opener()(workspace, None, None, launch_deadline=time.monotonic() + 5) as native:
                        # Linux emulates only Windows path equivalence, not the wire's exact filter.
                        def windows_in_lab(row):
                            return PureWindowsPath(row["location"]["directory"]) == PureWindowsPath(workspace)

                        compare = native.in_lab if os.name == "nt" else windows_in_lab
                        with patch.object(native, "in_lab", side_effect=compare):
                            self.assertEqual(native.inventory(), [])
                            if phase == "before_create":
                                wire.other_active.add(foreign_id)
                                with self.assertRaisesRegex(ac5.Blocked, "^ATTACHED_WORKSPACE_ALREADY_USED$"):
                                    native.bootstrap(time.monotonic() + 5, EXPECT)
                            else:
                                sid = native.bootstrap(time.monotonic() + 5, EXPECT)
                                if phase == "before_dispatch":
                                    wire.other_active.add(foreign_id)
                                result, _ = ac5.observe(native, sid, workspace, EXPECT, "hello", 5, 100, "native_total")
                                if phase == "idle":
                                    self.assertEqual((result["status"], result["admitted_submissions"]), (ac5.PASS, 1))
                                else:
                                    self.assertEqual((result["blocker"], result["admitted_submissions"],
                                                      result["interrupts"]), ("UNSCOPED_SESSION_ACTIVITY", 0, {}))
                self.assertEqual(ac5.canonical(wire.history), before)
                self.assertEqual(("GET", f"/api/session/{foreign_id}") in wire.requests, phase != "idle")
                if phase != "idle":
                    posts = [row for row in wire.requests if row[0] == "POST"]
                    self.assertEqual(posts, [] if phase == "before_create" else [("POST", "/api/session")])

    def test_wrong_origin_auth_version_or_redirect_never_creates(self):
        for env, blocker in (({}, "ATTACHED_HOST_URL_REQUIRED"),
                             ({"AC5_OPENCODE_SERVER_URL": AttachedWire.env["AC5_OPENCODE_SERVER_URL"]},
                              "ATTACHED_HOST_PASSWORD_REQUIRED")):
            code, report, wire = self.smoke(env=env)
            self.assertEqual((code, report["blocker"], wire.requests), (1, blocker, []))
        for url in ("http://localhost:8765", "http://127.0.0.1", "http://127.0.0.1:8765?secret",
                    "http://127.0.0.1:8765#", "http://user:secret@127.0.0.1:8765", "http://127.0.0.1:99999"):
            with self.subTest(url=url):
                code, report, wire = self.smoke(env={**AttachedWire.env, "AC5_OPENCODE_SERVER_URL": url})
                self.assertEqual((code, report["blocker"], wire.requests),
                                 (1, "ATTACHED_HOST_LOOPBACK_ORIGIN_REQUIRED", []))
        for fault, blocker in (("anonymous", "ATTACHED_HOST_AUTH_CHALLENGE_UNVERIFIED"),
                               ("auth_rejected", "ATTACHED_HOST_HTTP_AUTH_REJECTED"),
                               ("version", "ATTACHED_HOST_VERSION_MISMATCH"), ("redirect", "NATIVE_HTTP_302")):
            with self.subTest(fault=fault):
                code, report, wire = self.smoke(fault=fault)
                self.assertEqual((code, report["blocker"]), (1, blocker))
                self.assertTrue(all(route == ("GET", "/api/info") for route in wire.requests))

    def test_settings_source_inventory_and_staged_input_drift_fail_before_dispatch(self):
        for fault, blocker in (("external", "EXTERNAL_CONFIG_SOURCE"), ("policy", "CONTROL_BUILD_PERMISSION_DRIFT"),
                               ("unexpected_command", "UNAPPROVED_COMMAND_INVENTORY"), ("input_drift", "PINNED_INPUT_DRIFT")):
            with self.subTest(fault=fault):
                code, report, wire = self.smoke(fault=fault)
                self.assertEqual((code, report["blocker"]), (1, blocker))
                expected = [("POST", "/api/session")] if fault == "input_drift" else []
                self.assertEqual([row for row in wire.requests if row[0] == "POST"], expected)

    def test_never_adopts_mismatched_roots_or_interrupts_duplicate_or_child_ids(self):
        for fault, blocker in (("reuse", "REUSED_ROOT_SESSION_ID"), ("root", "SESSION_IDENTITY_MISMATCH"),
                               ("parent", "SESSION_IDENTITY_MISMATCH"),
                               ("title", "CREATED_RESPONSE_PROJECTION_MISMATCH"),
                               ("duplicate", "SESSION_INVENTORY_INVALID"),
                               ("child", "NON_SINGLETON_FAMILY_UNSUPPORTED"),
                               ("active_child", "NON_SINGLETON_FAMILY_UNSUPPORTED"),
                               ("active_lab", "UNSCOPED_SESSION_ACTIVITY")):
            with self.subTest(fault=fault):
                code, report, wire = self.smoke(fault=fault)
                self.assertEqual((code, report["blocker"], report["cleanup"]), (1, blocker, ac5.NOT_OBSERVED))
                sid = next(iter(wire.runs), None)
                self.assertEqual([path for method, path in wire.requests if method == "POST" and path.endswith("/interrupt")],
                                 [f"/api/session/{sid}/interrupt"] if fault in {"child", "active_child"} else [])
                if fault in {"child", "active_child"}:
                    self.assertEqual(report["native"]["child_session_ids"], ["ses_child", "ses_grandchild"])
                    self.assertIn(({"parentID": "ses_child"}, 0), wire.list_queries)
                    self.assertIn(({"parentID": "ses_child"}, 1), wire.list_queries)
                    self.assertIn(({"parentID": "ses_grandchild"}, 0), wire.list_queries)
                if fault == "active_lab":
                    self.assertIn(("GET", "/api/session/ses_other_lab"), wire.requests)
                if fault in {"reuse", "root", "parent", "title", "active_lab"}:
                    self.assertEqual([row for row in wire.requests if row[0] == "POST"], [("POST", "/api/session")])
                if fault == "reuse":
                    self.assertFalse(wire.runs)

    def test_verified_question_and_threshold_stops_can_pass_with_observed_overshoot(self):
        code, report, wire = self.smoke(mode="question_overshoot")
        result = report["native"]
        self.assertEqual((code, report["blocker"], report["cancellation_receipt"]), (0, None, "CONFIRMED"))
        self.assertEqual((result["stop_reason"], result["stop_tokens"], result["observed_metric"],
                          result["token_overshoot"], result["form_request_ids"]),
                         ("SMOKE_INTERRUPT", 9800, 10050, 50, ["frm_req"]))
        sid, = wire.runs
        self.assertIn(("GET", "/api/plugin"), wire.requests[wire.requests.index(
            ("POST", f"/api/session/{sid}/interrupt")) + 1:])

        with patch(__name__ + ".usage", return_value=usage(9990)):
            code, report, wire = self.smoke(mode="overshoot")
        self.assertEqual((code, report["blocker"], report["cancellation_receipt"]), (0, None, "CONFIRMED"))
        result = report["native"]
        self.assertEqual(result["stop_reason"], "TOKEN_LIMIT")
        self.assertTrue(result["active_observed"] and result["assistant_step_receipt_ids"])
        self.assertEqual((result["stop_tokens"], result["observed_metric"], result["token_overshoot"]),
                         (10002, 20004, 10004))
        sid, = wire.runs
        self.assertEqual(wire.runs[sid].calls, [("prompt", sid), ("interrupt", sid), ("wait", sid)])

    def test_unreconciled_usage_and_unattributed_cancellation_do_not_pass(self):
        code, report, _ = self.smoke(mode="missing_usage")
        self.assertEqual((code, report["telemetry"], report["cancellation"]), (1, ac5.NOT_OBSERVED, ac5.NOT_OBSERVED))
        self.assertIsNone(report["native"]["tokens"])
        self.assertIsNone(report["native"]["token_overshoot"])
        code, report, _ = self.smoke(mode="false_ack")
        self.assertEqual((code, report["cancellation"], report["cleanup"]), (1, ac5.NOT_OBSERVED, ac5.NOT_OBSERVED))
        self.assertEqual(report["cancellation_receipt"], "ATTEMPTED_UNCONFIRMED")
        code, report, _ = self.smoke(mode="normal")
        self.assertEqual((code, report["native"]["native_outcome"], report["cancellation_receipt"]),
                         (1, "succeeded", "SKIPPED"))

    def test_malformed_post_admission_projection_has_guarded_cancellation_receipts(self):
        for fault, host_fault, receipt, terminal in (
                ("null_time", None, "ATTEMPTED_UNCONFIRMED", None),
                ("malformed_live_time", None, "CONFIRMED", "interrupted"),
                ("null_time", (5, "mismatch"), "SKIPPED", None)):
            with self.subTest(fault=fault, host_fault=host_fault):
                code, report, wire = self.smoke(fault=fault, host_fault=host_fault)
                result = report["native"]
                self.assertEqual((code, report["blocker"], report["cancellation_receipt"],
                                  result["native_outcome"], report["cleanup"]),
                                 (1, "NATIVE_PROJECTION_SCHEMA_INVALID", receipt, terminal, ac5.NOT_OBSERVED))
                self.assertEqual(result["admitted_submissions"], 1)
                self.assertFalse(report["host_shutdown_sent"])
                sid, = wire.runs
                self.assertEqual(("POST", f"/api/session/{sid}/interrupt") in wire.requests, host_fault is None)

    def test_host_identity_failure_suppresses_each_mutation_even_with_persisted_session(self):
        for index in range(3, 7):
            for fault, blocker in (("mismatch", "ATTACHED_HOST_CHANGED"), ("unavailable", "ATTACHED_HOST_ID_UNVERIFIED")):
                with self.subTest(check=index, fault=fault):
                    code, report, wire = self.smoke(host_fault=(index, fault))
                    # The fixture preserves the exact session projection when the process identity changes.
                    self.assertEqual(len(wire.runs), int(index > 3))
                    sid = next(iter(wire.runs), None)
                    allowed = ["/api/session", f"/api/session/{sid}/prompt", f"/api/session/{sid}/interrupt"][:index - 3]
                    self.assertEqual(code, 1)
                    if index <= 4:
                        self.assertEqual(report["blocker"], blocker)
                    else:
                        self.assertIn(blocker, report["native"]["issues"])
                        self.assertEqual(report["cleanup"], ac5.NOT_OBSERVED)
                        self.assertIsNone(report["native"]["native_outcome"])
                    self.assertEqual(report["cancellation_receipt"],
                                     "ATTEMPTED_UNCONFIRMED" if index == 6 else "SKIPPED")
                    self.assertEqual([path for method, path in wire.requests if method == "POST"
                                      and not path.endswith("/wait")], allowed)


def check(expected="new", test="test_product"):
    return ("import unittest, os\nfrom pathlib import Path\n"
            f"class Checks(unittest.TestCase):\n    def {test}(self):\n"
            f"        self.assertEqual((Path(os.environ['AC5_PRODUCT_ROOT']) / 'app.txt').read_text(), {expected!r})\n")


class CampaignTests(unittest.TestCase):
    root: Path
    base: Path
    profile: Path
    manifest: Path
    output: Path
    config: dict[str, Any]
    opens: list[tuple[Path, Path]]
    native_calls: list[list[tuple[str, str]]]

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.base = self.root / "baseline"
        self.profile = self.root / "profile"
        self.base.mkdir()
        self.profile.mkdir()
        self.write(self.base / "app.txt", "old")
        self.write(self.base / "changed.py", check("old", "test_changed"))
        self.write(self.root / "oracle.py", check())
        self.write(self.root / "original.py", check(test="test_regression"))
        self.write(self.root / "prompt.txt", "DO NOT EXPORT THIS PROMPT")
        self.write(self.root / "fake-binary", "never executed")
        self.write(self.root / "node.exe", "synthetic pin; never executed")
        self.manifest, self.output = self.root / "recipe.json", self.root / "evidence"
        self.config = {
            "schema": 2, "objective": "private objective",
            "baseline": self.ref("baseline"),
            "host": {"version": ac5.VERSION, "tag_commit": ac5.TAG_COMMIT, "binary": str(self.root / "fake-binary"),
                     "binary_sha256": self.ref("fake-binary")["sha256"], "host_environment": [],
                     "profile": self.ref("profile")},
            "settings": EXPECT, "budgets": {"metric": "without_cache_read", "arm_seconds": 1, "arm_tokens": 100,
                                            "total_seconds": 6, "total_tokens": 500, "business_seconds": 15},
            "product_paths": ["app.txt"],
            "evaluators": {"node": node_ref(self.root / "node.exe"),
                           "oracle": {**self.ref("oracle.py"), "tests": ["Checks.test_product"]},
                           "original": {**self.ref("original.py"), "tests": ["Checks.test_regression"]},
                           "changed": {"path": "changed.py"},
                           "browser": {"root": "web", "entry": "index.html", "playwright_version": "1.50.0",
                                       "chromium_version": "1.0", "steps": [
                                           {"op": "text", "selector": "#value", "expected": "new", "id": "value"}]}},
            "arms": [{"id": ident, "method": "control",
                      "actions": [{"kind": "prompt", "input": self.ref("prompt.txt")}]}
                     for ident in ("one", "two")],
        }
        self.opens = []
        self.native_calls = []

    def write(self, path, text):
        path.write_bytes(text.encode())

    def ref(self, name):
        path = self.root / name
        return {"path": name, "sha256": ac5.tree_sha(ac5.tree(path)) if path.is_dir() else ac5.file_sha(path)}

    def mutate(self, workspace):
        self.write(workspace / "app.txt", "new")
        self.write(workspace / "changed.py", check(test="test_changed"))

    def integration(self, arm, method):
        overlay = self.root / method
        commands = overlay / ".opencode" / "commands"
        commands.mkdir(parents=True)
        self.write(commands / f"{method}.plan.md", "fixture command")
        if method == "speckit":
            self.write(overlay / "opencode.json", '{// staged fixture\n"$schema":"https://opencode.ai/config.json",\n}')
        else:
            self.write(self.root / "evospec-agent.exe", "synthetic; never launched")
            tool = str(self.root / "evospec-agent.exe")
            plugin = overlay / ac5.EVOSPEC_PLUGIN
            plugin.parent.mkdir(parents=True)
            self.write(plugin, f"const AGENT_COMMAND = {json.dumps([tool])}\n")
            arm.update(agent_binary=self.ref("evospec-agent.exe"), plugin_sha256="d" * 64)
        arm.update(method=method, overlay=self.ref(method))
        arm["actions"] += [{"kind": "command", "name": f"{method}.plan", "input": self.ref("prompt.txt")}]
        return overlay

    def test_three_arm_recipes_pin_distinct_integrations_and_reject_unknown_inputs(self):
        one, two = self.config["arms"]
        third = {**two, "id": "three", "actions": list(two["actions"])}
        self.config["arms"].append(third)
        spec = self.integration(two, "speckit")
        self.integration(third, "evospec")
        self.write(self.manifest, json.dumps(self.config))
        doc, _, workflows, *_ = ac5.load_recipe(self.manifest)
        self.assertEqual([arm["method"] for arm in doc["arms"]], ["control", "speckit", "evospec"])
        self.assertEqual([workflows[arm["id"]][1] for arm in doc["arms"]],
                         [[], ["speckit.plan"], ["evospec.plan"]])
        self.assertEqual(workflows["three"][2], ac5.file_sha(self.root / "evospec" / ac5.EVOSPEC_PLUGIN))
        one["actions"] += [{"kind": "command", "name": "speckit.plan", "input": self.ref("prompt.txt")}]
        self.write(self.manifest, json.dumps(self.config))
        with self.assertRaisesRegex(ac5.Blocked, "UNAPPROVED_ACTION"):
            ac5.load_recipe(self.manifest)
        one["actions"].pop()
        for config in ('{"plugins":["unknown"]}', '{"mcp":{"servers":{"x":{}}}}',
                       '{"policies":[{"action":"skill.use","resource":"{file:/outside}","effect":"deny"}]}'):
            with self.subTest(config=config):
                self.write(spec / "opencode.json", config)
                two["overlay"] = self.ref("speckit")
                self.write(self.manifest, json.dumps(self.config))
                with self.assertRaisesRegex(ac5.Blocked, "UNAPPROVED_CONFIG_CONTENT"):
                    ac5.load_recipe(self.manifest)
        self.write(spec / "opencode.json", "{}")
        self.write(spec / ".opencode" / "commands" / "unknown.md", "unknown")
        two["overlay"] = self.ref("speckit")
        self.write(self.manifest, json.dumps(self.config))
        with self.assertRaisesRegex(ac5.Blocked, "OVERLAY_OUTSIDE_METHODOLOGY"):
            ac5.load_recipe(self.manifest)

    def test_native_local_plugin_exact_pin_and_containment(self):
        arm = self.config["arms"][0]
        overlay = self.integration(arm, "evospec")
        entry = overlay / ac5.EVOSPEC_PLUGIN
        plugin = {"id": "evospec", "source": {"type": "local", "path": str(entry)},
                  "state": {"status": "active"}, "features": {"server": True}}
        pin = ac5.file_sha(entry)
        self.assertEqual(ac5.checked_plugins([plugin], overlay, pin)[0]["source"]["path"], ac5.EVOSPEC_PLUGIN)
        for inventory, expected, reason in (
            ([plugin], None, "UNAPPROVED_PLUGIN"),
            ([], pin, "LOCAL_PLUGIN_INVENTORY_MISMATCH"),
            ([plugin], "e" * 64, "LOCAL_PLUGIN_PIN_MISMATCH"),
            ([{**plugin, "source": {"type": "local", "path": str(self.root / "outside.ts")}}],
             pin, "LOCAL_PLUGIN_PIN_MISMATCH"),
        ):
            with self.assertRaisesRegex(ac5.Blocked, reason):
                ac5.checked_plugins(inventory, overlay, expected)

    def test_methodology_artifacts_are_hashed_before_evaluation_and_not_executable_inputs(self):
        arm = self.config["arms"][0]
        self.integration(arm, "evospec")
        arm["actions"].pop()  # Synthetic method run; native command ordering is tested independently.
        self.config["arms"] = [arm]
        paths = ["specs/001/spec.md", "specs/001/plan.md", "specs/001/tasks.md", ".evospec/continuity.json"]
        arm["artifact_paths"] = paths

        def mutate(workspace):
            self.mutate(workspace)
            self.write(workspace / "changed.py", "raise RuntimeError('must not execute')\n")
            for path in paths:
                file = workspace / path
                file.parent.mkdir(parents=True, exist_ok=True)
                self.write(file, "{}")

        with patch.object(ac5, "suite_gate", return_value=ac5.gate(ac5.PASS)) as suite:
            result = self.run_campaign(mutate=mutate)["arms"][0]
        self.assertEqual(suite.call_count, 2)
        self.assertEqual(result["integrity"]["status"], ac5.PASS)
        self.assertEqual(result["emerging"]["provenance"], "AFTER_NATIVE_BEFORE_EVALUATION")
        self.assertEqual(set(result["emerging"]["files"]), {*paths, "changed.py"})
        self.assertEqual(result["emerging"]["files"][paths[0]]["sha256"], ac5.sha(b"{}"))
        self.assertFalse(result["evaluators"]["changed"]["executed"])
        for path in (".opencode/opencode.json", ".evospec/../auth.json", "specs/placeholder.js"):
            arm["artifact_paths"] = [path]
            self.write(self.manifest, json.dumps(self.config))
            with self.assertRaises(ac5.Blocked):
                ac5.load_recipe(self.manifest)

    def run_campaign(self, *, mode: str | tuple[str, ...] = "normal", mutate=None, browser=None,
                     settings_drift=False, cleanup_uncertain=False):
        self.write(self.manifest, json.dumps(self.config))

        @contextmanager
        def opening(workspace, profile, _host, *, launch_deadline):
            arm_mode = mode[len(self.opens)] if isinstance(mode, tuple) else mode
            self.opens.append((workspace, profile))
            native = FakeNative(workspace, arm_mode, "ses_" + workspace.parent.name, mutate or self.mutate)
            self.native_calls.append(native.calls)
            if settings_drift:
                with patch.object(native, "settings", return_value={"changed": True}):
                    yield native
                native.closed.set()
                return
            try:
                yield native
            finally:
                native.closed.set()
                native.calls.append(("host_exit", native.sid))
                if cleanup_uncertain:
                    raise ac5.Blocked("PROCESS_TREE_STOP_UNCONFIRMED")

        return ac5.campaign(self.manifest, self.output, open_native=opening,
                            browser=browser or (lambda *_: ac5.gate(ac5.PASS, fixture_only=True)))

    @unittest.skipUnless(os.name == "nt", "requires the Windows evaluator worker")
    def test_one_shot_uses_distinct_roots_and_same_reports_and_inputs(self):
        result = self.run_campaign()
        self.assertEqual(result["comparability"], ac5.PASS)
        self.assertEqual([a["status"] for a in result["arms"]], [ac5.PASS, ac5.PASS])
        self.assertEqual(result["session_duration_coverage"], {"measured": 2, "attempted": 2, "status": ac5.PASS})
        self.assertEqual(len({path for pair in self.opens for path in pair}), 4)
        self.assertEqual((self.base / "app.txt").read_text(), "old")
        for f in self.output.iterdir():
            self.assertNotIn("DO NOT EXPORT THIS PROMPT", f.read_text())
            self.assertNotIn("private objective", f.read_text())
        self.assertIn("| two | PASS", (self.output / "results.md").read_text())
        receipt = json.loads((self.output / "sha256.json").read_text())
        for name, digest in receipt.items():
            self.assertEqual(digest, ac5.file_sha(self.output / name))

    def test_exact_campaign_budget_prevents_next_arm(self):
        self.config["budgets"]["total_tokens"] = 13
        report = self.run_campaign(mode="exact")
        self.assertEqual(len(self.opens), 1)
        self.assertEqual(report["arms"][0]["native"]["token_overshoot"], 0)
        self.assertEqual(report["arms"][1]["blocker"], "CAMPAIGN_BUDGET_EXHAUSTED")

    def test_attached_run_verifies_all_arm_pins_before_any_dispatch_then_uses_own_session(self):
        self.config["host"] = {"version": ac5.VERSION, "tag_commit": ac5.TAG_COMMIT}
        builtin_sha = ac5.sha(ac5.canonical(AttachedWire.builtins))
        lab_source = ["lab", ".", "directory", None]
        workspace_source = ["workspace", ".opencode", "directory", None]
        self.config["settings"] = {**EXPECT, "config_sha256": ac5.sha(ac5.canonical([lab_source])),
                                   "permission_sha256": ac5.sha(ac5.canonical(AttachedWire.rules)),
                                   "plugin_sha256": builtin_sha}
        self.config["budgets"]["total_tokens"] = 13
        _, second = self.config["arms"]
        third = {**second, "id": "three", "actions": list(second["actions"])}
        self.config["arms"].append(third)
        speckit = self.integration(second, "speckit")
        self.integration(third, "evospec")
        second["config_sha256"] = ac5.sha(ac5.canonical([
            lab_source, ["workspace", "opencode.json", "file", ac5.file_sha(speckit / "opencode.json")],
            workspace_source]))
        third["config_sha256"] = ac5.sha(ac5.canonical([lab_source, workspace_source]))
        third["plugin_sha256"] = ac5.sha(ac5.canonical([*AttachedWire.builtins,
            {"id": "evospec", "source": {"type": "local", "path": ac5.EVOSPEC_PLUGIN},
             "state": {"status": "active"}, "features": {"server": True}}]))
        staging = self.root / "attach-staging"
        staging.mkdir()
        for fault, blocker in (("second_arm", "EFFECTIVE_PERMISSION_RULES_UNVERIFIED"),
                               ("ordinary_global", "EXTERNAL_CONFIG_SOURCE"),
                               ("builtin_order", "ATTACHED_BUILTIN_PLUGIN_PARITY_UNVERIFIED"), (None, None)):
            with self.subTest(fault=fault):
                if fault == "builtin_order":
                    second["plugin_sha256"] = ac5.sha(ac5.canonical(AttachedWire.builtins[::-1]))
                else:
                    second.pop("plugin_sha256", None)
                self.write(self.manifest, json.dumps(self.config))
                output = staging / ("attached-" + str(fault))
                wire = AttachedWire(self.root, fault, "exact")
                if fault == "ordinary_global":
                    document = wire.ordinary_source({"update": "disable"})
                    with patch.object(ac5, "campaign") as campaign, redirect_stderr(io.StringIO()):
                        with self.assertRaises(SystemExit) as rejected:
                            ac5.main(["run", str(self.manifest), str(output), "--attached-host",
                                      "--ordinary-global-config", str(document)])
                        self.assertEqual(rejected.exception.code, 2)
                        campaign.assert_not_called()
                with patch.dict(os.environ, wire.env, clear=True), \
                        patch.object(ac5, "attached_system_path", return_value=self.root / "system" / "opencode"), \
                        fixture_presence(self.root), \
                        patch.object(ac5, "HTTPConnection", side_effect=wire.connect):
                    self.assertEqual(ac5.main(["run", str(self.manifest), str(output), "--attached-host"]), 1)
                result = json.loads((output / "results.json").read_text())
                manifest = (output / "manifest.json").read_text()
                self.assertEqual(json.loads(manifest)["host"]["mode"], "attached")
                self.assertNotIn("synthetic-smoke-secret", manifest)
                self.assertEqual(result["attachment"]["cleanup"], ac5.PASS)
                if fault:
                    self.assertEqual(result["blocker"], blocker)
                    self.assertFalse(any(method == "POST" for method, _ in wire.requests))
                else:
                    self.assertEqual(result["arms"][0]["blocker"], "TOKEN_LIMIT")
                    self.assertEqual(result["arms"][1]["blocker"], "CAMPAIGN_BUDGET_EXHAUSTED")
                    self.assertEqual(result["arms"][2]["blocker"], "CAMPAIGN_BUDGET_EXHAUSTED")
                    created = wire.requests.index(("POST", "/api/session"))
                    self.assertEqual(wire.requests[:created].count(("GET", "/api/plugin")), 4)
                    self.assertEqual({arm["model_free_settings"]["builtin_plugin_sha256"] for arm in result["arms"]},
                                     {builtin_sha})
                    sid, = wire.runs
                    self.assertEqual(wire.runs[sid].calls, [("prompt", sid), ("interrupt", sid), ("wait", sid)])
        (staging / ".opencode").mkdir()
        output = staging / "blocked-before-effects"
        wire = AttachedWire(self.root)
        with patch.dict(os.environ, wire.env, clear=True), fixture_presence(self.root), \
                patch.object(ac5, "attached_system_path", return_value=self.root / "system" / "opencode"), \
                patch.object(ac5, "HTTPConnection", side_effect=wire.connect):
            with self.assertRaisesRegex(ac5.Blocked, "^AMBIENT_CONFIG_DISCOVERY$"):
                ac5.campaign(self.manifest, output, attached=True)
        self.assertFalse(wire.requests)
        self.assertFalse(output.exists())

    def test_attached_evidence_cannot_create_absent_system_config_path(self):
        self.config["host"] = {"version": ac5.VERSION, "tag_commit": ac5.TAG_COMMIT}
        self.write(self.manifest, json.dumps(self.config))
        wire = AttachedWire(self.root)
        system_base = self.root / "system"
        system_base.mkdir()
        output = system_base / "opencode"
        self.assertFalse(output.exists())
        env = {**wire.env, "ProgramData": str(system_base)}
        system_discovery = ac5.attached_system_path if os.name == "nt" else None
        with patch.dict(os.environ, env, clear=True), fixture_presence(self.root), \
                patch.object(ac5, "attached_system_path", side_effect=system_discovery, return_value=output), \
                patch.object(Path, "mkdir") as mkdir, patch.object(ac5, "HTTPConnection") as transport:
            with self.assertRaisesRegex(ac5.Blocked, "^MANAGED_CONFIG_WORKSPACE_OVERLAP$"):
                ac5.campaign(self.manifest, output, attached=True)
        mkdir.assert_not_called()
        transport.assert_not_called()
        self.assertFalse(output.exists())

    def test_evidence_exclusively_writes_under_unchanged_directory(self):
        self.config["budgets"]["total_tokens"] = 13
        report = self.run_campaign(mode="exact")
        event = self.output / "one.events.jsonl"
        receipt = json.loads((self.output / "sha256.json").read_text())
        self.assertEqual(report["arms"][0]["event_sha256"], ac5.file_sha(event))
        self.assertEqual(receipt[event.name], ac5.file_sha(event))

    def test_evidence_does_not_overwrite_an_existing_event(self):
        event = self.output / "one.events.jsonl"

        def existing(_workspace):
            self.write(event, "prior evidence")

        with self.assertRaisesRegex(ac5.Blocked, "^EVIDENCE_DIRECTORY_DRIFT$"):
            self.run_campaign(mode="exact", mutate=existing)
        self.assertEqual(event.read_text(), "prior evidence")
        self.assertFalse((self.output / "manifest.json").exists())

    def test_evidence_never_writes_into_replaced_event_parent(self):
        original = self.root / "original-evidence"

        def replace(_workspace):
            self.output.rename(original)
            self.output.mkdir()

        with self.assertRaisesRegex(ac5.Blocked, "^EVIDENCE_DIRECTORY_DRIFT$"):
            self.run_campaign(mode="exact", mutate=replace)
        self.assertEqual(list(original.iterdir()), [])
        self.assertEqual(list(self.output.iterdir()), [])

    def test_evidence_never_follows_replacement_directory_alias(self):
        original, target = self.root / "original-evidence", self.root / "other-evidence"
        alias = self.root / "fixture-alias"
        target.mkdir()
        try:
            alias.symlink_to(target, target_is_directory=True)
        except OSError as error:
            if os.name == "nt" and getattr(error, "winerror", None) in {5, 1314}:
                self.skipTest("directory symlinks unavailable without changing Windows permissions")
            raise

        def replace(_workspace):
            self.output.rename(original)
            alias.rename(self.output)

        with self.assertRaisesRegex(ac5.Blocked, "^EVIDENCE_DIRECTORY_DRIFT$"):
            self.run_campaign(mode="exact", mutate=replace)
        self.assertEqual(list(original.iterdir()), [])
        self.assertEqual(list(target.iterdir()), [])

    @unittest.skipUnless(os.name == "nt", "Windows 8.3 path spelling")
    def test_campaign_does_not_inherit_short_name_temp_spelling(self):
        import ctypes

        long_path = self.root / "AC5 long temp directory"
        long_path.mkdir()
        buf = ctypes.create_unicode_buffer(32768)
        size = getattr(ctypes, "windll").kernel32.GetShortPathNameW(str(long_path), buf, len(buf))
        self.assertGreater(size, 0)
        short_path = Path(buf.value)
        if short_path == long_path:
            self.skipTest("8.3 name generation is disabled on the test volume")
        self.assertTrue(short_path.samefile(long_path))
        with patch.object(tempfile, "tempdir", str(short_path)):
            with tempfile.TemporaryDirectory(prefix="ac5-run-") as old:
                old = Path(old)
                self.assertEqual(ac5.path_kind(old), "directory")
                self.assertNotEqual(old.resolve(strict=True), old)
                with self.assertRaisesRegex(ac5.Blocked, "^UNSAFE_PATH$"):
                    ac5.real(old, "directory")
            self.config["budgets"]["total_tokens"] = 13
            result = self.run_campaign(mode="exact")
        self.assertEqual(result["arms"][0]["native"]["blocker"], "TOKEN_LIMIT")
        self.assertEqual(self.opens[0][0].parents[2], self.output.parent)

    def test_unknown_balance_blocks_next_arm(self):
        report = self.run_campaign(mode="bad_totals")
        self.assertEqual(len(self.opens), 1)
        self.assertIsNone(report["remaining"]["tokens"])
        self.assertEqual(report["arms"][1]["status"], ac5.NOT_RUN)

    def test_second_preflight_inventory_failure_exits_without_post_settings(self):
        actions = self.config["arms"][0]["actions"]
        actions.append({**actions[0]})
        report = self.run_campaign(mode="second_preflight_inventory_error")
        first, second = report["arms"]
        native = first["native"]
        sid = "ses_arm-one"
        self.assertEqual(self.native_calls, [[("prompt", sid), ("wait", sid), ("settings", sid),
                                            ("active_running", sid), ("inventory_error", sid), ("host_exit", sid)]])
        self.assertEqual(native["admitted_submissions"], 1)
        self.assertEqual([(action["terminal"], action["delivered_id"]) for action in native["actions"]],
                         [("succeeded", "msg_user_10")])
        self.assertEqual(native["assistant_step_receipt_ids"], ["msg_step_0"])
        self.assertEqual(native["termination"], ac5.PASS)
        self.assertEqual(native["tokens"], ac5.tokens(usage()))
        self.assertEqual(report["reconciled_tokens"], native["tokens"])
        self.assertEqual(first["event_sha256"], ac5.file_sha(self.output / first["event_file"]))
        self.assertEqual(first["blocker"], "NATIVE_TRANSPORT_OR_SCHEMA_ERROR")
        self.assertEqual((native["control"], first["status"], second["status"]),
                         (ac5.NOT_OBSERVED, ac5.NOT_OBSERVED, ac5.NOT_RUN))
        self.assertFalse(native["can_continue"])

    def test_duration_subtotal_excludes_unconfirmed_attempt(self):
        observe = ac5.observe

        def observe_short(native, sid, workspace, expectation, prompt, seconds, *args, **kwargs):
            return observe(native, sid, workspace, expectation, prompt, min(seconds, 0.08),
                           *args, grace=0.35, **kwargs)

        with patch.object(ac5, "observe", side_effect=observe_short):
            report = self.run_campaign(mode=("stall", "unconfirmed"))
        first, second = (a["native"] for a in report["arms"])
        self.assertGreater(first["seconds"], 0)
        self.assertIsNone(second["seconds"])
        self.assertIsNone(second["time_overshoot"])
        self.assertGreater(second["observation_window_seconds"], 0)
        self.assertEqual(report["observed_session_seconds"], first["seconds"])
        self.assertEqual(report["session_duration_coverage"],
                         {"measured": 1, "attempted": 2, "status": ac5.NOT_OBSERVED})
        self.assertIn("1 of 2 arm execution attempts; NOT_OBSERVED", (self.output / "results.md").read_text())
        self.assertIsNone(report["remaining"]["seconds"])
        one, two = "ses_arm-one", "ses_arm-two"
        self.assertEqual(self.native_calls[0][-2:], [("settings", one), ("host_exit", one)])
        self.assertEqual(self.native_calls[1], [("prompt", two), ("interrupt", two), ("wait", two), ("host_exit", two)])
        failed = report["arms"][1]
        self.assertEqual((failed["blocker"], second["termination"]), ("TIME_LIMIT", ac5.NOT_OBSERVED))
        self.assertEqual(failed["event_sha256"], ac5.file_sha(self.output / failed["event_file"]))

    def test_owner_smoke_exits_fake_job_without_settings_on_unconfirmed_termination(self):
        from tests import ac5_benchmark_runner_native_smoke as smoke

        settings = {**EXPECT, **smoke.EXPECTATION}
        model = smoke.EXPECTATION["model"]
        assert isinstance(model, dict)
        self.write(self.manifest, json.dumps({"host": self.config["host"], "settings": settings}))
        for mode in ("unconfirmed", "form"):
            with self.subTest(mode=mode):
                calls = []

                @contextmanager
                def fake_job(workspace, _profile, _host, *, launch_deadline):
                    native = FakeNative(workspace, mode)
                    native.model = model
                    native.calls = calls
                    try:
                        yield native
                    finally:
                        calls.append(("host_exit", native.sid))

                args = SimpleNamespace(host_recipe=self.manifest, scratch_root=self.root / ("smoke-" + mode))
                out = io.StringIO()
                with patch.object(ac5, "owned_native", fake_job), patch.object(smoke, "TIME_LIMIT", .25), \
                        redirect_stdout(out):
                    code = smoke.run(args, time.monotonic() + 60)
                report = json.loads(out.getvalue())
                self.assertEqual(report["owned_process_stop"], ac5.PASS)
                self.assertEqual(report["cleanup"], ac5.PASS)
                expected = [("prompt", SID), ("interrupt", SID), ("wait", SID), ("host_exit", SID)]
                if mode == "unconfirmed":
                    self.assertEqual(code, 1)
                    self.assertEqual(report["blocker"], "TIME_LIMIT")
                    self.assertEqual(report["native"]["termination"], ac5.NOT_OBSERVED)
                else:
                    self.assertEqual(code, 0)
                    expected.insert(-1, ("settings", SID))
                self.assertEqual(calls, expected)

    def test_cross_arm_contamination_blocks_without_touching_original(self):
        def mutate(ws):
            self.mutate(ws)
            self.write(ws.parent.parent / "arm-two" / "work" / "app.txt", "cross-arm")

        report = self.run_campaign(mutate=mutate)
        self.assertEqual(len(self.opens), 1)
        self.assertEqual(report["arms"][0]["blocker"], "TREE_DRIFT")
        self.assertEqual((self.base / "app.txt").read_text(), "old")

    def test_copy_of_original_suite_is_not_a_distinct_emerging_artifact(self):
        def mutate(ws):
            self.mutate(ws)
            (ws / "changed.py").write_bytes((self.root / "original.py").read_bytes())

        report = self.run_campaign(mutate=mutate)
        self.assertEqual(report["arms"][0]["evaluators"]["changed"]["blocker"], "CHANGED_SUITE_NOT_DISTINCT")
        self.assertEqual(report["arms"][0]["integrity"]["status"], ac5.FAIL)
        self.assertEqual(len(self.opens), 1)
        self.assertNotEqual(report["comparability"], ac5.PASS)
        with self.assertRaisesRegex(ac5.Blocked, "DIFF_OUTSIDE_PRODUCT_SCOPE"):
            ac5.allowed_diff({"app.txt": ["file", "p", 0]}, {"other.txt": ["file", "q", 0]}, ["app.txt"], "changed.py")

    def test_reconciled_budget_stop_does_not_advance_contaminated_snapshot(self):
        self.config["budgets"]["arm_tokens"] = 13

        def mutate(ws):
            self.write(ws / "foreign.txt", "not authorized")

        result = self.run_campaign(mode="exact", mutate=mutate)
        first = result["arms"][0]
        self.assertEqual(first["native"]["blocker"], "TOKEN_LIMIT")
        self.assertEqual(first["integrity"]["blocker"], "DIFF_OUTSIDE_PRODUCT_SCOPE")
        self.assertEqual(first["integrity"]["status"], ac5.FAIL)
        self.assertEqual(len(self.opens), 1)
        self.assertEqual(result["reconciled_tokens"], ac5.tokens(usage()))

    def test_post_settings_on_budget_stop_retains_subtotal_and_blocks_next_arm(self):
        self.config["budgets"]["arm_tokens"] = 13
        result = self.run_campaign(mode="exact", settings_drift=True)
        self.assertEqual(result["arms"][0]["native"]["blocker"], "POST_RUN_SETTINGS_DRIFT")
        self.assertEqual(result["arms"][0]["status"], ac5.NOT_OBSERVED)
        self.assertEqual(len(self.opens), 1)
        self.assertEqual(result["reconciled_tokens"], ac5.tokens(usage()))
        self.assertIsNone(result["remaining"]["tokens"])

    def test_uncertain_owned_cleanup_does_not_discard_usage_or_open_next_arm(self):
        result = self.run_campaign(cleanup_uncertain=True)
        self.assertEqual(result["arms"][0]["blocker"], "PROCESS_TREE_STOP_UNCONFIRMED")
        self.assertEqual(result["arms"][0]["native"]["status"], ac5.NOT_OBSERVED)
        self.assertEqual(result["reconciled_tokens"], ac5.tokens(usage()))
        self.assertEqual(len(self.opens), 1)

    def test_uncertain_evaluator_teardown_stops_other_workers_and_preserves_native_result(self):
        with patch.object(ac5, "suite_gate", side_effect=ac5.Blocked("PROCESS_TREE_STOP_UNCONFIRMED")) as suite:
            result = self.run_campaign()
        first = result["arms"][0]
        suite.assert_called_once()
        self.assertEqual(first["evaluators"]["oracle"], ac5.gate(ac5.NOT_OBSERVED, "PROCESS_TREE_STOP_UNCONFIRMED"))
        self.assertEqual(first["evaluators"]["original"]["status"], ac5.NOT_RUN)
        self.assertEqual(first["native"]["status"], ac5.PASS)
        self.assertEqual(first["status"], ac5.NOT_OBSERVED)
        self.assertEqual(len(self.opens), 1)

    def test_deadline_expiring_during_input_hashing_prevents_host_start(self):
        now, seen = [100], []
        real_tree = ac5.tree

        def tree(path):
            if path.name == "work" and path.parent.name == "arm-one":
                seen.append(path)
                if len(seen) == 2:
                    now[0] += self.config["budgets"]["business_seconds"] + 1
            return real_tree(path)

        with patch.object(ac5, "tree", side_effect=tree), patch.object(ac5.time, "monotonic", side_effect=lambda: now[0]):
            result = self.run_campaign()
        self.assertEqual(self.opens, [])
        self.assertEqual(result["arms"][0]["blocker"], "BUSINESS_DEADLINE")

    def test_tampered_external_evaluator_or_baseline_cannot_launch(self):
        for name in ("oracle.py", "baseline/app.txt"):
            with self.subTest(name=name):
                path = self.root / name
                old = path.read_bytes()
                self.write(path, "tampered")
                with self.assertRaisesRegex(ac5.Blocked, "PINNED_INPUT_DRIFT"):
                    self.run_campaign()
                path.write_bytes(old)
                self.assertFalse(self.opens)

    @unittest.skipUnless(os.name == "nt", "requires the Windows evaluator worker")
    def test_aliases_and_empty_or_vacuous_evaluators_are_rejected(self):
        alias = self.base / "alias"
        os.link(self.root / "prompt.txt", alias)
        with self.assertRaisesRegex(ac5.Blocked, "FILESYSTEM_ALIAS"):
            self.run_campaign()
        alias.unlink()
        script = self.root / "vacuous.py"
        self.write(script, "import unittest\nclass Test(unittest.TestCase):\n"
                   "    def setUp(self): self.assertTrue(True)\n"
                   "    def tearDown(self): self.assertEqual(1, 1)\n"
                   "    def test_empty(self): pass\n")
        scratch = self.root / "suite-worker"
        scratch.mkdir()
        result = ac5.suite_gate(script, ac5.file_sha(script), ["Test.test_empty"], self.base, scratch,
                                time.monotonic() + 2)
        self.assertEqual(result["blocker"], "REQUIRED_ASSERTIONS_FAILED_OR_SKIPPED")

    @unittest.skipUnless(os.name == "nt", "requires the Windows evaluator worker")
    def test_known_bad_product_fails_frozen_oracle_despite_integrity(self):
        def mutate(workspace):
            self.mutate(workspace)
            self.write(workspace / "app.txt", "wrong")

        first = self.run_campaign(mutate=mutate)["arms"][0]
        self.assertEqual(first["integrity"]["status"], ac5.PASS)
        self.assertEqual(first["evaluators"]["oracle"]["status"], ac5.FAIL)
        self.assertEqual(first["status"], ac5.FAIL)

    def test_browser_unavailable_is_not_a_pass_and_vacuous_rubric_is_rejected(self):
        result = self.run_campaign(browser=lambda *_: ac5.gate(ac5.NOT_OBSERVED, "CHROMIUM_UNAVAILABLE"))
        self.assertEqual(result["arms"][0]["status"], ac5.NOT_OBSERVED)
        self.assertNotEqual(result["comparability"], ac5.PASS)
        recipe = self.config["evaluators"]["browser"]
        scratch = self.root / "browser-worker"
        scratch.mkdir()
        with patch.dict(os.environ, {"AC5_PLAYWRIGHT_CORE": "", "AC5_CHROMIUM_EXECUTABLE": ""}):
            node = self.config["evaluators"]["node"]
            self.assertEqual(ac5.browser_gate(recipe, self.base, scratch, time.monotonic() + 1, node)["status"],
                             ac5.NOT_OBSERVED)
        boundary = ac5.browser_gate(recipe, self.base, self.root, time.monotonic() + 1, node)
        self.assertEqual(boundary["blocker"], "EVALUATOR_SCRATCH_NOT_SEPARATE")
        self.assertFalse((self.root / "tmp").exists())
        with self.assertRaisesRegex(ac5.Blocked, "BROWSER_PASS_EVIDENCE_INVALID"):
            ac5.browser_verdict({"status": ac5.PASS, "checks": []}, recipe)
        proved = {"status": ac5.PASS, "checks": [{"id": "value", "match": True, "observed_sha256": "a" * 64}],
                  "dom_sha256": "b" * 64, "errors": {}, "chromium": recipe["chromium_version"]}
        self.assertEqual(ac5.browser_verdict(proved, recipe)["status"], ac5.PASS)
        self.assertEqual(ac5.browser_verdict({"status": ac5.FAIL, "errors": {"page": 1}}, recipe)["status"], ac5.FAIL)
        recipe["steps"][0]["expected"] = ""
        with self.assertRaisesRegex(ac5.Blocked, "BROWSER_ASSERTION_VACUOUS"):
            ac5.validate_browser(recipe)


@unittest.skipUnless(os.name == "nt", "Windows Job Object qualification")
class OwnedProcessTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "requires existing Node")
    def test_pinned_node_oracle_and_original_test_have_separate_evidence(self):
        available = shutil.which("node")
        assert available is not None
        node = node_ref(available)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            workspace = root / "work"
            (workspace / "tests").mkdir(parents=True)
            (workspace / "changed.test.mjs").write_bytes(b"// generated, not executed")
            oracle = root / "oracle.mjs"
            oracle.write_text("""import fs from "node:fs";
import path from "node:path";
console.log('MODEL_ONLY');
process.exitCode = fs.readFileSync(path.join(process.argv[2], "app.mjs"), "utf8").includes('"right"') ? 0 : 1;
""", encoding="utf-8")
            # The frozen source's adjacent fixture is good even when the actual evaluated arm is bad.
            frozen = root / "frozen"
            (frozen / "tests").mkdir(parents=True)
            (frozen / "app.mjs").write_bytes(b'export const value = "right";')
            original = frozen / "tests" / "original.test.mjs"
            original.write_text("""import test from "node:test";
import assert from "node:assert/strict";
import { value } from "../app.mjs";
test("original", () => assert.equal(value, "right"));
""", encoding="utf-8")
            original_sha = ac5.file_sha(original)
            doc = {"evaluators": {
                "node": node, "oracle": {"runtime": "node-oracle", "sha256": ac5.file_sha(oracle)},
                "original": {"runtime": "node-test", "sha256": original_sha,
                             "mirror_path": "tests/original.test.mjs", "tests": ["original"]},
                "changed": {"path": "changed.test.mjs"}, "browser": {},
            }}
            with patch.object(ac5.shutil, "which", side_effect=AssertionError("must never resolve Node from PATH")):
                for value, expected in (("right", ac5.PASS), ("wrong", ac5.FAIL)):
                    (workspace / "app.mjs").write_bytes(f'export const value = "{value}";'.encode())
                    scratch = root / value
                    scratch.mkdir()
                    results: dict[str, Any] = {}
                    ac5.evaluate(doc, {}, workspace, ac5.tree(workspace), scratch, {"original": original, "oracle": oracle},
                                 time.monotonic() + 10, lambda *_: ac5.gate(ac5.NOT_RUN), results)
                    self.assertEqual(results["original"]["status"], expected, results)
                    self.assertEqual((results["oracle"]["status"], results["oracle"]["evidence_scope"]),
                                     (expected, "MODEL_ONLY"))
                    self.assertFalse((workspace / "tests" / original.name).exists())
            self.assertEqual(ac5.file_sha(original), original_sha)

    def test_kill_on_close_stops_nested_fixture_on_abrupt_owner_exit(self):
        owner = r'''
import os, sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from scripts.ac5_benchmark_runner import runner
leaf = "from pathlib import Path; import time; Path('leaf-ready').touch(); time.sleep(60)"
try:
    with runner.owned_process([sys.executable, "-I", "-S", "-B", "-c", leaf], Path.cwd(),
                              runner.subprocess_env(Path.cwd()), stdout=sys.stdout.buffer):
        deadline = time.monotonic() + 4
        while not Path("leaf-ready").exists():
            if time.monotonic() >= deadline:
                raise SystemExit(78)
            time.sleep(0.01)
        os._exit(79)
except runner.Blocked as error:
    if str(error) == "PROCESS_TREE_OWNERSHIP_UNAVAILABLE":
        raise SystemExit(77) from None
    raise
'''
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            repo = Path(__file__).resolve().parents[1]
            command = [sys.executable, "-I", "-S", "-B", "-c", owner, str(repo)]
            try:
                # Read EOF before the outer Job's normal cleanup. The inner
                # launcher and 60s leaf both inherited that stdout handle.
                with ac5.owned_process(command, root, ac5.subprocess_env(root)) as process:
                    output, _ = process.communicate(timeout=8)
                    if process.returncode == 77:
                        self.skipTest("owned nested Job assignment unavailable on this host")
                    self.assertEqual(process.returncode, 79, output)
                    self.assertEqual(output.count(b"ac5 owned pid "), 2)
                    self.assertTrue((root / "leaf-ready").is_file())
            except ac5.Blocked as error:
                if str(error) == "PROCESS_TREE_OWNERSHIP_UNAVAILABLE":
                    self.skipTest("owned outer Job assignment unavailable on this host")
                raise

    def test_node_pin_mismatch_blocks_both_workers_before_launch(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            product, scratch = root / "product", root / "worker"
            product.mkdir()
            scratch.mkdir()
            binary, source = root / "node.exe", root / "frozen.mjs"
            binary.write_bytes(b"invalid executable, must not start")
            source.write_bytes(b"// not executed")
            pin = {"path": str(binary), "sha256": "a" * 64}
            deadline = time.monotonic() + 5
            recipe = {"root": "web", "entry": "index.html", "playwright_version": "1.0",
                      "chromium_version": "1.0", "steps": [
                          {"op": "text", "selector": "p", "id": "value", "expected": "right"}]}
            with patch.object(ac5, "owned_process") as launch:
                self.assertEqual(ac5.suite_gate(source, ac5.file_sha(source), [], product, scratch, deadline,
                                                runtime="node-oracle", node_pin=pin)["blocker"], "NODE_PIN_MISMATCH")
                self.assertEqual(ac5.browser_gate(recipe, product, scratch, deadline, pin)["blocker"], "NODE_PIN_MISMATCH")
                launch.assert_not_called()

    def test_suite_worker_stops_inheriting_helper_before_passing(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            product, scratch = root / "product", root / "worker"
            product.mkdir()
            scratch.mkdir()
            accounting = []
            stop = ac5.WindowsJob.stop

            def observe_stop(job):
                accounting.append(job.active())
                stop(job)
                accounting.append(job.active())

            suite = root / "oracle.py"
            suite.write_text('''import os, subprocess, sys, time, unittest
from pathlib import Path
class Checks(unittest.TestCase):
    def test_helper(self):
        code = "from pathlib import Path; import time; Path('helper-ready').touch(); time.sleep(60)"
        helper = subprocess.Popen([sys.executable, "-I", "-S", "-B", "-c", code])
        marker = Path("helper-ready")
        deadline = time.monotonic() + 3
        while not marker.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertTrue(marker.is_file())
        self.assertIsNone(helper.poll())
        self.assertEqual(Path(os.environ["HOME"]), Path.cwd())
        self.assertEqual(Path(os.environ["TMP"]), Path.cwd() / "tmp")
''', encoding="utf-8")
            with patch.object(ac5.WindowsJob, "stop", observe_stop):
                verdict = ac5.suite_gate(suite, ac5.file_sha(suite), ["Checks.test_helper"], product, scratch,
                                        time.monotonic() + 5)
            self.assertEqual(verdict["status"], ac5.PASS, verdict)
            # The wrapper can be signaled while its Job accounting entry is still retiring.
            self.assertIn(accounting[0], (1, 2))
            self.assertEqual(accounting[1:], [0])
            self.assertTrue((scratch / "helper-ready").is_file())

    def test_suite_worker_deadline_is_not_an_assertion_failure(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            product, scratch = root / "product", root / "worker"
            product.mkdir()
            scratch.mkdir()
            suite = root / "oracle.py"
            suite.write_text("import time; time.sleep(60)\n", encoding="utf-8")
            verdict = ac5.suite_gate(suite, ac5.file_sha(suite), ["Checks.test_sleep"], product, scratch,
                                    time.monotonic() + 0.25)
            self.assertEqual(verdict, ac5.gate(ac5.NOT_OBSERVED, "SUITE_DEADLINE"))

    @unittest.skipUnless(shutil.which("node"), "requires Node for a synthetic browser driver")
    def test_browser_worker_distinguishes_setup_loss_and_observed_app_failure(self):
        available = shutil.which("node")
        assert available is not None
        node = node_ref(available)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            product = root / "product"
            site = product / "web"
            site.mkdir(parents=True)
            (site / "index.html").write_text("fixture", encoding="utf-8")
            driver = root / "fake-driver.cjs"
            driver.write_text('''
exports.chromium = { launch: async ({ executablePath: mode }) => ({
  version: () => '1.0', close: async () => {},
  newContext: async () => {
    const events = {};
    let url;
    return {
      setDefaultTimeout() {}, async route() {}, on() {},
      async routeWebSocket() { if (mode === 'setup') throw Error('missing setup'); },
      async newPage() { return {
        on(name, listener) { events[name] = listener; },
        async goto(entry) {
          url = entry;
          if (mode === 'no_response') return null;
          if (mode === 'app_error') events.pageerror();
          return { ok: () => true };
        },
        locator() { return { async innerText() {
          if (mode === 'driver_lost') throw Error('closed');
          return mode === 'incorrect' ? 'wrong' : 'right';
        } }; },
        async content() { return '<p>right</p>'; },
        url: () => url,
      }; },
    };
  },
}) };
''', encoding="utf-8")
            recipe = {"root": "web", "entry": "index.html", "playwright_version": "1.0",
                      "chromium_version": "1.0", "steps": [
                          {"op": "text", "selector": "p", "id": "value", "expected": "right"}]}
            for mode, status, blocker in (
                ("setup", ac5.NOT_OBSERVED, "BROWSER_SETUP_UNOBSERVED"),
                ("no_response", ac5.NOT_OBSERVED, "BROWSER_ENTRY_UNOBSERVED"),
                ("driver_lost", ac5.NOT_OBSERVED, "BROWSER_ACTION_UNOBSERVED"),
                ("app_error", ac5.FAIL, "BROWSER_ASSERTION_OR_RUNTIME_ERROR"),
                ("incorrect", ac5.FAIL, "BROWSER_ASSERTION_OR_RUNTIME_ERROR"),
                ("positive", ac5.PASS, None),
            ):
                with self.subTest(mode=mode):
                    scratch = root / mode
                    scratch.mkdir()
                    with patch.object(ac5, "browser_toolchain", return_value=(node["path"], driver, mode)):
                        result = ac5.browser_gate(recipe, product, scratch, time.monotonic() + 5, node)
                    self.assertEqual((result["status"], result["blocker"]), (status, blocker), result)
                    if mode == "positive":
                        self.assertEqual([check["id"] for check in result["checks"] if check["match"]], ["value"])
                    if mode == "app_error":
                        self.assertEqual(result["errors"], {"page": 1})


@unittest.skipUnless(os.environ.get("AC5_VERIFY_BROWSER") == "1", "Nox-only real browser qualification")
class RealBrowserTests(unittest.TestCase):
    def test_real_chromium_fresh_profile_dom_edit_reload_and_runtime_failure(self):
        node = {"path": os.environ["AC5_NODE_EXECUTABLE"], "sha256": os.environ["AC5_NODE_SHA256"]}
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            product = root / "product"
            product.mkdir()
            site = product / "web"
            site.mkdir()
            entry = site / "index.html"
            entry.write_text("""<!doctype html><html><body>
<input id="stock"><button id="save">Save</button><p id="display"></p>
<script>
const stock = document.querySelector('#stock');
const display = document.querySelector('#display');
display.textContent = localStorage.getItem('stock') || '10';
document.querySelector('#save').onclick = () => {
  localStorage.setItem('stock', stock.value);
  display.textContent = stock.value;
};
</script></body></html>""", encoding="utf-8")
            recipe = {"root": "web", "entry": "index.html", "playwright_version": os.environ["AC5_PLAYWRIGHT_VERSION"],
                      "chromium_version": os.environ["AC5_CHROMIUM_VERSION"],
                      "steps": [{"op": "text", "selector": "#display", "expected": "10", "id": "starts-clean"},
                                {"op": "fill", "selector": "#stock", "value": "2"},
                                {"op": "click", "selector": "#save"},
                                {"op": "text", "selector": "#display", "expected": "2", "id": "edited"},
                                {"op": "reload"},
                                {"op": "text", "selector": "#display", "expected": "2", "id": "persisted"}]}
            for attempt in range(2):
                scratch = root / f"worker-{attempt}"
                scratch.mkdir()
                evidence = ac5.browser_gate(recipe, product, scratch, time.monotonic() + 15, node)
                self.assertEqual(evidence["status"], ac5.PASS, evidence)
                self.assertEqual(len(evidence["checks"]), 3)
            entry.write_text(entry.read_text(encoding="utf-8") +
                             "<script>throw new Error('synthetic browser fault')</script>", encoding="utf-8")
            scratch = root / "worker-negative"
            scratch.mkdir()
            evidence = ac5.browser_gate(recipe, product, scratch, time.monotonic() + 15, node)
            self.assertEqual(evidence["status"], ac5.FAIL, evidence)
            self.assertGreater(evidence["errors"].get("page", 0), 0)
            self.assertFalse((root / "tmp").exists())


if __name__ == "__main__":
    unittest.main()
