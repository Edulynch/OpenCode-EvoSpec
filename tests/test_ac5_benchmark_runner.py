"""Synthetic transport and real (local, no-inference) functional evaluator tests."""
# unittest initializes fixture attributes in setUp.
# pyright: reportUninitializedInstanceVariable=false

from contextlib import contextmanager, redirect_stdout
import io
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from typing import Any
from urllib.parse import quote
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
        counts = usage()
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
        forms = [{"id": "frm_req"}] if self.mode in {"form", "retry_late", "compaction_only"} and self.running else []
        return asks, forms

    def interrupt(self, sid):
        self.calls.append(("interrupt", sid))
        active = self.running
        if sid == self.sid and active and self.mode != "unconfirmed":
            if not self.steps or self.mode == "overshoot":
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
