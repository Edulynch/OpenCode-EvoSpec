"""Synthetic transport and real (local, no-inference) functional evaluator tests."""
# unittest initializes fixture attributes in setUp.
# pyright: reportUninitializedInstanceVariable=false

from contextlib import contextmanager
import io
import json
import os
from pathlib import Path
from queue import Full, Queue
import shutil
import sys
import tempfile
import threading
import time
import unittest
from typing import Any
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
    """Wire-shaped synthetic events; cancellation, SSE and control endpoints progress independently."""

    def __init__(self, workspace, mode: str = "normal", sid=SID, mutate=None):
        self.workspace, self.mode, self.sid, self.mutate = workspace, mode, sid, mutate
        self.launched, self.finished, self.canceled, self.closed = (
            threading.Event(), threading.Event(), threading.Event(), threading.Event())
        self.calls, self.records = [], []
        self.outcome = None
        self.settle_at = 0
        self.make("session.created", location={"directory": str(workspace)})

    def make(self, kind, **data) -> dict[str, Any]:
        seq = len(self.records)
        event = {"type": kind, "id": f"evt_{seq}", "created": seq,
                 "durable": {"aggregateID": self.sid, "seq": seq, "version": 1},
                 "data": {"sessionID": self.sid, **data}}
        self.records.append(event)
        return event

    def prepare(self, expected, _profile, *, launch_deadline):
        return self.sid, expected

    def confirm_bootstrap(self, sid):
        assert sid == self.sid and not self.launched.is_set()

    def settings(self, expected, _sid, _profile):
        return {"changed": True} if self.mode == "settings_drift" else expected

    def sync(self):
        return {"type": "log.synced", "aggregateID": self.sid, "seq": len(self.records) - 1}

    def events(self, channel, _sid, notify, _seconds, _follow):
        if channel == "event":
            notify(channel, {"type": "server.connected", "data": {}})
            if self.mode == "permission" and self.launched.wait(1):
                notify(channel, {"type": "permission.asked", "data": {"sessionID": self.sid, "id": "per_req"}})
            self.closed.wait(2)
        elif channel == "replay":
            items = [e for e in self.records[1:] if self.mode != "loss" or e["durable"]["seq"] != 2]
            for item in items:
                notify(channel, item)
            if self.mode == "late_conflict":
                event = next(e for e in items if e["type"] == "session.step.ended")
                notify("log", {**event, "data": {**event["data"], "tokens": usage(90)}})
            if self.mode == "late_overflow":
                notify("event", {"type": "fixture.overflow"})
            notify(channel, self.sync())
        else:
            notify(channel, self.sync())
            if not self.launched.wait(1):
                return
            for type_, data in (
                ("session.inbox.delivered", {"inboxID": PROMPT}),
                ("session.execution.started", {}),
                ("session.step.started", {"assistantMessageID": MID,
                                          "model": {**MODEL, "variant": "wrong"} if self.mode == "wrong_route" else MODEL,
                                          "agent": "build"}),
            ):
                event = self.make(type_, **data)
                if self.mode != "loss" or type_ != "session.execution.started":
                    notify(channel, event)
            if self.mode in {"stall", "permission", "unconfirmed", "pending", "child", "wrong_route"}:
                self.canceled.wait(1)
            if self.mode == "stream_lost":
                return
            if self.mode in {"rate_limit", "retry"}:
                notify(channel, self.make("session.retry.scheduled",
                                          error={"statusCode": 429 if self.mode == "rate_limit" else 503}))
                self.canceled.wait(1)
            if self.mode == "unconfirmed":
                self.closed.wait(2)
                return
            event = self.make("session.step.ended", assistantMessageID=MID, tokens=usage())
            notify(channel, event)
            if self.mode == "retry_after_usage":
                notify(channel, self.make("session.retry.scheduled", error={"statusCode": 503}))
                self.canceled.wait(1)
            if self.mode == "duplicate":
                notify(channel, event)
            if self.mode == "conflict":
                notify(channel, {**event, "data": {**event["data"], "tokens": usage(90)}})
                self.canceled.wait(1)
            if self.mode in {"exact", "overshoot", "wrong_interrupt_cause", "inactive_ack"}:
                self.canceled.wait(1)
                if self.mode == "overshoot":
                    notify(channel, self.make("session.step.started", assistantMessageID=MID, model=MODEL,
                                              agent="build"))
                    notify(channel, self.make("session.step.ended", assistantMessageID=MID, tokens=usage()))
            self.outcome = "interrupted" if self.canceled.is_set() else "succeeded"
            if self.mode == "slow_idle":
                self.settle_at = time.monotonic() + 0.18
            cause = {"reason": "superseded" if self.mode == "wrong_interrupt_cause" else "user"} \
                if self.outcome == "interrupted" else {}
            notify(channel, self.make("session.execution." + self.outcome, **cause))
            self.finished.set()
            self.closed.wait(2)

    def prompt(self, sid, text) -> str:
        self.calls.append(("prompt", sid))
        if self.mutate:
            self.mutate(self.workspace)
        self.launched.set()
        return PROMPT

    def sample(self, sid):
        root = {"id": sid, "location": {"directory": str(self.workspace)}}
        rows, running, pending = [root], {}, []
        if self.launched.is_set() and (not self.finished.is_set() or time.monotonic() < self.settle_at):
            running[sid] = {}
        if self.mode == "pending" and running and not self.canceled.is_set():
            pending.append({"sessionID": sid, "id": "per_wait"})
        if self.mode == "child" and self.launched.is_set():
            rows.append({"id": "ses_child", "parentID": sid, "location": root["location"]})
            if not self.finished.is_set():
                running["ses_child"] = {}
        return rows, running, pending

    def interrupt(self, sid):
        self.calls.append(("interrupt", sid))
        self.canceled.set()
        return self.mode != "inactive_ack"

    def final(self, sid) -> tuple[dict[str, Any], list[dict[str, Any]], tuple[Any, ...]]:
        counts = usage()
        if self.mode == "overshoot":
            counts = {"input": 4, "output": 2, "reasoning": 6, "cache": {"read": 10, "write": 14}}
        messages = [{"id": "msg_wrong" if self.mode == "wrong_prompt" else PROMPT, "type": "user"},
                    {"id": MID, "type": "assistant", "tokens": counts, "model": MODEL, "agent": "build"},
                    {"id": "msg_idle", "type": "idle",
                     "outcome": "failed" if self.mode == "wrong_idle" else self.outcome}]
        return {"outcome": self.outcome, "time": {"idle": 2, "busy": 1},
                "tokens": usage(99) if self.mode == "bad_totals" else counts}, messages, self.sample(sid)


class TransportTests(unittest.TestCase):
    workspace: Path

    def setUp(self):
        self.workspace = Path("synthetic").absolute()

    def run_mode(self, mode="normal", *, allowance=100, seconds: float = 1, smoke_interrupt=False):
        native = FakeNative(self.workspace, mode)
        self.addCleanup(native.closed.set)
        result, trace = ac5.observe(native, SID, self.workspace, EXPECT, "private fixture prompt", seconds,
                                    allowance, "native_total", grace=0.35, smoke_interrupt=smoke_interrupt)
        return native, result, trace

    def test_normal_and_duplicate_reconcile_all_five_without_double_counting(self):
        for mode in ("normal", "duplicate"):
            with self.subTest(mode=mode):
                native, result, trace = self.run_mode(mode)
                self.assertEqual((result["status"], result["termination"], result["usage"]), (ac5.PASS,) * 3)
                self.assertEqual(result["tokens"], ac5.tokens(usage()))
                self.assertEqual(result["observed_metric"], 18)
                self.assertEqual(ac5.metric_total(result["tokens"], "without_cache_read"), 13)
                self.assertEqual(len(trace), len(native.records) - 1)
                self.assertEqual(native.calls, [("prompt", SID)])

    def test_first_action_does_not_dispatch_after_queued_startup_drift(self):
        class StartupDrift(FakeNative):
            def __init__(self, workspace):
                super().__init__(workspace)
                self.confirmations = 0
                self.ready = threading.Event()
                self.queued = threading.Event()

            def confirm_bootstrap(self, sid):
                super().confirm_bootstrap(sid)
                self.confirmations += 1
                if self.confirmations == 2:
                    self.ready.set()
                    assert self.queued.wait(2)

            def events(self, channel, _sid, notify, _seconds, _follow):
                if channel != "event":
                    return super().events(channel, _sid, notify, _seconds, _follow)
                notify(channel, {"type": "server.connected", "data": {}})
                if self.ready.wait(2):
                    notify(channel, {"type": "config.updated", "data": {}})
                    self.queued.set()
                self.closed.wait(2)

        native = StartupDrift(self.workspace)
        self.addCleanup(native.closed.set)
        result, _ = ac5.observe(native, SID, self.workspace, EXPECT, "must not launch", 1, 100, "native_total")
        self.assertEqual(result["blocker"], "NATIVE_SETTINGS_OR_LINEAGE_DRIFT")
        self.assertEqual(result["actions"], [])
        self.assertEqual((result["admitted_submissions"], result["observed_step_count"]), (0, 0))
        self.assertEqual(native.calls, [])

    def test_every_scheduled_retry_invalidates_even_after_smoke_stop(self):
        for mode, blocker in (("retry", "NATIVE_RETRY_SCHEDULED"), ("rate_limit", "PROVIDER_RATE_LIMIT"),
                              ("retry_after_usage", "NATIVE_RETRY_SCHEDULED")):
            with self.subTest(mode=mode):
                native, result, _ = self.run_mode(mode, smoke_interrupt=True)
                self.assertEqual(result["blocker"], blocker, result)
                self.assertIn("NATIVE_RETRY_SCHEDULED", result["issues"])
                self.assertEqual(result["retry_scheduled_events"], 1)
                self.assertFalse(result["can_continue"])
                self.assertFalse(result["smoke_success"])
                self.assertEqual(result["tokens"], ac5.tokens(usage()))
                self.assertEqual((result["admitted_submissions"], result["observed_step_count"]), (1, 1))
                self.assertEqual(native.calls, [("prompt", SID), ("interrupt", SID)])

    def test_conflicting_duplicate_interrupts_even_if_replay_recovers_totals(self):
        native, result, _ = self.run_mode("conflict")
        self.assertIn(("interrupt", SID), native.calls)
        self.assertIn("CONFLICTING_EVENT_DUPLICATE", result["issues"])
        self.assertFalse(result["can_continue"])

    def test_gap_is_not_silently_recovered_by_watermark(self):
        native, result, _ = self.run_mode("loss")
        self.assertIn(("interrupt", SID), native.calls)
        self.assertIn("DURABLE_SEQUENCE_GAP", result["issues"])
        self.assertIsNone(result["tokens"])

    def test_stream_loss_requests_interrupt_even_if_socket_closed(self):
        native, result, _ = self.run_mode("stream_lost")
        self.assertIn(("interrupt", SID), native.calls)
        self.assertIn("NATIVE_STREAM_LOST", result["issues"])
        self.assertEqual(result["termination"], ac5.NOT_OBSERVED)

    def test_permission_ask_event_or_pending_read_never_replied(self):
        for mode in ("permission", "pending"):
            with self.subTest(mode=mode):
                native, result, _ = self.run_mode(mode)
                self.assertEqual(result["blocker"], "NATIVE_PERMISSION_PENDING")
                self.assertTrue(result["permission_request_observed"])
                self.assertFalse(result["permission_reply_sent"])
                self.assertEqual(native.calls, [("prompt", SID), ("interrupt", SID)])
                self.assertFalse(result["can_continue"])

    def test_exact_limit_and_overshoot_include_multiple_steps_per_message(self):
        for mode, overshoot in (("exact", 0), ("overshoot", 18)):
            with self.subTest(mode=mode):
                _, result, trace = self.run_mode(mode, allowance=18)
                self.assertEqual(result["stop_tokens"], 18)
                self.assertEqual(result["token_overshoot"], overshoot)
                self.assertEqual(result["status"], ac5.FAIL)
                self.assertEqual(result["blocker"], "TOKEN_LIMIT")
                self.assertEqual(result["native_outcome"], "interrupted")
                self.assertTrue(result["can_continue"])
                completed = [row for row in trace if row["type"] == "session.step.ended"]
                self.assertEqual(len({row["step_start_seq"] for row in completed}), len(completed))

    def test_time_limit_is_independent_of_silent_sse(self):
        _, result, _ = self.run_mode("stall", seconds=0.07)
        self.assertEqual(result["blocker"], "TIME_LIMIT")
        self.assertLess(result["stop_seconds"], 0.25)
        self.assertEqual(result["termination"], ac5.PASS)

    def test_interrupt_acknowledgement_is_not_completion(self):
        _, result, _ = self.run_mode("unconfirmed", seconds=0.04)
        self.assertEqual(result["interrupts"][SID], True)
        self.assertEqual(result["termination"], ac5.NOT_OBSERVED)
        self.assertIsNone(result["seconds"])
        self.assertIsNone(result["time_overshoot"])
        self.assertGreaterEqual(result["observation_window_seconds"], result["stop_seconds"])
        self.assertFalse(result["can_continue"])

    def test_unrelated_terminal_cause_does_not_qualify_interrupt(self):
        _, result, _ = self.run_mode("wrong_interrupt_cause", allowance=18)
        self.assertTrue(result["interrupts"][SID])
        self.assertIn("NATIVE_INTERRUPT_NOT_ATTRIBUTABLE", result["issues"])
        self.assertEqual(result["status"], ac5.NOT_OBSERVED)
        self.assertFalse(result["can_continue"])

    def test_terminal_before_cutoff_can_settle_later_without_time_interrupt(self):
        native, result, _ = self.run_mode("slow_idle", seconds=0.10)
        self.assertEqual(result["status"], ac5.PASS, result)
        self.assertLess(result["seconds"], 0.10)
        self.assertGreater(result["observation_window_seconds"], 0.10)
        self.assertEqual(native.calls, [("prompt", SID)])

    def test_original_prompt_and_idle_projection_are_required_for_termination(self):
        for mode in ("wrong_prompt", "wrong_idle"):
            with self.subTest(mode=mode):
                _, result, _ = self.run_mode(mode)
                self.assertEqual(result["termination"], ac5.NOT_OBSERVED)
                self.assertEqual(result["status"], ac5.NOT_OBSERVED)
                self.assertIsNone(result["seconds"])
                self.assertIn("PROMPT_OR_TERMINAL_PROJECTION_MISMATCH", result["issues"])

    def test_late_duplicate_conflict_and_late_queue_overflow_fail_closed(self):
        _, conflict, _ = self.run_mode("late_conflict")
        self.assertIn("CONFLICTING_EVENT_DUPLICATE", conflict["issues"])
        self.assertEqual(conflict["termination"], ac5.NOT_OBSERVED)

        class OverflowDuringReplay(Queue[tuple[Any, ...]]):
            def put_nowait(self, item):
                if isinstance(item[-1], dict) and item[-1].get("type") == "fixture.overflow":
                    raise Full
                return super().put_nowait(item)

        with patch.object(ac5, "Queue", OverflowDuringReplay):
            _, overflow, _ = self.run_mode("late_overflow")
        self.assertIn("NATIVE_OBSERVATION_OVERFLOW", overflow["issues"])
        self.assertEqual(overflow["status"], ac5.NOT_OBSERVED)
        self.assertEqual(overflow["tokens"], ac5.tokens(usage()))
        self.assertFalse(overflow["can_continue"])

    def test_unexpected_descendant_fails_closed_and_is_interrupted_if_scoped(self):
        native, result, _ = self.run_mode("child")
        self.assertIn("ses_child", result["child_session_ids"])
        self.assertIn(("interrupt", "ses_child"), native.calls)
        self.assertIn("NON_SINGLETON_FAMILY_UNSUPPORTED", result["issues"])
        self.assertFalse(result["can_continue"])

    def test_projection_mismatch_and_rate_limit_fail_closed(self):
        _, result, _ = self.run_mode("bad_totals")
        self.assertEqual(result["usage"], ac5.NOT_OBSERVED)
        self.assertEqual(result["usage_blocker"], "SESSION_TOTAL_MISMATCH")
        native, result, _ = self.run_mode("rate_limit")
        self.assertIn("PROVIDER_RATE_LIMIT", result["issues"])
        self.assertIn(("interrupt", SID), native.calls)
        self.assertFalse(result["can_continue"])

    def test_rejected_route_interrupts_but_books_step_once(self):
        native, result, trace = self.run_mode("wrong_route")
        self.assertIn(("interrupt", SID), native.calls)
        self.assertIn("EFFECTIVE_STEP_MODEL_OR_AGENT_DRIFT", result["issues"])
        self.assertIn("ASSISTANT_MODEL_OR_AGENT_DRIFT", result["issues"])
        self.assertEqual(result["status"], ac5.NOT_OBSERVED)
        self.assertEqual(result["tokens"], ac5.tokens(usage()))
        self.assertEqual(result["native_derived_total"], 18)
        self.assertEqual([r["native_model"]["variant"] for r in trace if "native_model" in r], ["wrong"])

    def test_smoke_waits_for_accounted_usage_then_requires_active_cancel_no_retry(self):
        for mode, success in (("exact", True), ("inactive_ack", False)):
            with self.subTest(mode=mode):
                native, result, _ = self.run_mode(mode, smoke_interrupt=True)
                self.assertEqual(result["smoke_success"], success)
                self.assertEqual(result["stop_tokens"], 18)
                self.assertEqual(result["native_derived_total"], 18)
                self.assertEqual(native.calls.count(("interrupt", SID)), 1)

    def test_command_ack_does_not_start_successor_before_terminal_replay(self):
        class Multi(FakeNative):
            def __init__(self, workspace, complete):
                super().__init__(workspace)
                self.complete = complete
                self.queue: Queue[int] = Queue()
                self.verified = 0
                self.active = False
                self.messages: list[dict[str, Any]] = []
                self.subscriptions = 0

            def events(self, channel, _sid, notify, _seconds, _follow):
                if channel != "log":
                    return super().events(channel, _sid, notify, _seconds, _follow)
                self.subscriptions += 1
                notify(channel, self.sync())
                for _ in range(2):
                    try:
                        turn = self.queue.get(timeout=1)
                    except ac5.Empty:
                        break
                    mid, pid = f"msg_assistant{turn}", f"msg_user{turn}"
                    notify(channel, self.make("session.execution.started"))
                    notify(channel, self.make("session.inbox.delivered", inboxID=pid))
                    notify(channel, self.make("session.step.started", assistantMessageID=mid, model=MODEL, agent="build"))
                    notify(channel, self.make("session.step.ended", assistantMessageID=mid, tokens=usage()))
                    if not self.complete:
                        self.closed.wait(2)  # Admission and completed step, but no terminal.
                        return
                    self.messages.extend([{"id": pid, "type": "user"},
                                          {"id": mid, "type": "assistant", "agent": "build",
                                           "model": MODEL, "tokens": usage()},
                                          {"id": f"msg_idle{turn}", "type": "idle", "outcome": "succeeded"}])
                    self.active = False
                    notify(channel, self.make("session.execution.succeeded"))
                self.closed.wait(2)

            def command(self, sid, name, _text):
                self.calls.append(("command", name))
                self.active = True
                self.queue.put(1)
                return True

            def prompt(self, sid, text):
                assert self.verified == 1 and not self.active
                self.calls.append(("prompt", sid))
                self.active = True
                self.queue.put(2)
                return "msg_user2"

            def sample(self, sid):
                rows, _, requests = super().sample(sid)
                return rows, {sid: {}} if self.active else {}, requests

            def final(self, sid):
                self.verified += 1
                n = len(self.messages) // 3
                counts = {k: v * n for k, v in usage().items() if isinstance(v, int)}
                return {"outcome": "succeeded", "time": {"idle": 2, "busy": 1},
                        "tokens": {**counts, "cache": {"read": 5 * n, "write": 7 * n}}}, self.messages, self.sample(sid)

        for complete, allowance, reason in ((True, 100, None), (False, 100, "TIME_LIMIT"), (True, 13, "TOKEN_LIMIT")):
            with self.subTest(complete=complete, allowance=allowance):
                native = Multi(self.workspace, complete)
                self.addCleanup(native.closed.set)
                result, _ = ac5.observe(native, SID, self.workspace, EXPECT, [
                    {"kind": "command", "name": "speckit.plan", "text": ""},
                    {"kind": "prompt", "text": "fixture"},
                ], 0.6 if complete else 0.08, allowance, "without_cache_read", grace=0.35)
                self.assertEqual(native.calls[0], ("command", "speckit.plan"))
                self.assertEqual(native.subscriptions, 1)
                self.assertEqual(result["blocker"], reason, result)
                if reason:
                    self.assertEqual(len(result["actions"]), 1)
                    self.assertNotIn(("prompt", SID), native.calls)
                    self.assertEqual(result["observed_counters"], ac5.tokens(usage()))
                else:
                    self.assertEqual(result["status"], ac5.PASS, result)
                    self.assertEqual(native.calls[1], ("prompt", SID))
                    self.assertEqual([step["terminal"] for step in result["actions"]], ["succeeded"] * 2)
                    self.assertEqual([step["tokens"] for step in result["actions"]], [ac5.tokens(usage())] * 2)
                    self.assertEqual(result["observed_metric"], 26)

    def test_compaction_mirror_does_not_double_count_and_unbound_title_blocks_parity(self):
        native = FakeNative(self.workspace)
        ledger = ac5.Ledger(SID, EXPECT, self.workspace)
        for event in (
            native.records[0],
            native.make("session.execution.started"),
            native.make("session.compaction.started"),
            native.make("session.usage.recorded", source="compaction", tokens=usage()),
            native.make("session.compaction.ended", model=MODEL, tokens=usage()),
        ):
            ledger.feed(event, 0)
        self.assertEqual(ledger.usage, ac5.tokens(usage()))
        self.assertEqual(ledger.compaction_records, ledger.compaction_ends)
        ledger.feed(native.make("session.usage.recorded", source="title", tokens=usage()), 0)
        self.assertEqual(ac5.metric_total(ledger.usage, "native_total"), 36)
        self.assertIn("AUXILIARY_ROUTE_UNOBSERVED", ledger.unresolved)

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

    def test_route_free_bootstrap_matches_marker_only_v243_wire(self):
        native: Any = ac5.Native(1, "unused", self.workspace)
        fixture = FakeNative(self.workspace)
        created = fixture.records[0]
        created["data"]["projectID"] = "project-fixture"
        created["data"].update(agent="build", model=MODEL)
        stored = threading.Event()
        info = {"id": SID, "location": {"directory": str(self.workspace)}, "projectID": "project-fixture",
                "agent": "build", "model": MODEL,
                "time": {"created": 1}, "tokens": {"input": 0, "output": 0, "reasoning": 0,
                                                   "cache": {"read": 0, "write": 0}}}
        calls = []

        def get(path, *, method="GET", body=None):
            calls.append((method, path))
            if path == "/api/session":
                self.assertEqual(method, "POST")
                assert body is not None
                self.assertEqual(body["location"]["directory"], str(self.workspace))
                self.assertEqual(body["model"], MODEL)
                self.assertEqual(body["agent"], "build")
                stored.set()
                return {"data": info}
            if path == "/api/location":
                return {"directory": str(self.workspace), "project": {"id": "project-fixture",
                        "directory": str(self.workspace), "canonical": str(self.workspace)}}
            if path == "/api/session/" + SID:
                return {"data": info}
            self.assertIn(path, ("/api/session/active", f"/api/session/{SID}/inbox"))
            return {"data": {} if path.endswith("/active") else []}

        def events(channel, _sid, notify, _seconds, follow=True, *, stop=None):
            if channel == "event":
                notify(channel, {"type": "server.connected", "data": {}})
                self.assertTrue(stored.wait(1))
                assert stop is not None
                self.assertTrue(stop(created))
                notify(channel, created)
            else:
                notify(channel, fixture.sync())

        native.json, native.events = get, events
        native.inventory = lambda: [info] if stored.is_set() else []
        native.sample = lambda _: ([info], {}, [])
        native.pages = lambda _: ()
        sid, proof = native.bootstrap(time.monotonic() + 1, EXPECT)
        self.assertEqual(sid, SID)
        self.assertEqual(proof["watermarks"], {"true": {"seq": 0, "payloads": 0},
                                                 "false": {"seq": 0, "payloads": 0}})
        self.assertEqual([path for method, path in calls if method == "POST"], ["/api/session"])

    def test_live_and_finite_log_omit_after_at_bootstrap(self):
        native: Any = ac5.Native(1, "unused", self.workspace)
        seen = []

        @contextmanager
        def request(path, **_):
            seen.append(path)
            yield None, object()

        native.request = request
        with patch.object(ac5, "sse", return_value=iter(())):
            for follow in (True, False):
                native.events("log", SID, lambda *_: None, 1, follow)
        self.assertEqual(seen, [f"/api/experimental/session/{SID}/log?follow={f}" for f in ("true", "false")])

    def test_native_command_uses_no_content_admission_contract(self):
        native = ac5.Native(1, "unused", self.workspace)

        class Accepted:
            status = 204

            def getheader(self, _name):
                return None

        @contextmanager
        def request(path, *, method, body):
            self.assertEqual((method, path, body), ("POST", f"/api/session/{SID}/command",
                                                   {"name": "speckit.plan", "text": ""}))
            yield None, Accepted()

        with patch.object(native, "request", side_effect=request):
            self.assertIs(native.command(SID, "speckit.plan", ""), True)

    def test_zero_marker_is_only_bridged_for_independently_proved_root(self):
        with self.assertRaisesRegex(ac5.Blocked, "REPLAY_WATERMARK_MISMATCH"):
            ac5.Ledger(SID, EXPECT, self.workspace).feed({"type": "log.synced", "aggregateID": SID, "seq": 0}, None)
        with self.assertRaisesRegex(ac5.Blocked, "REPLAY_WATERMARK_MISMATCH"):
            ac5.Ledger(SID, EXPECT, self.workspace, root_proved=True).feed(
                {"type": "log.synced", "aggregateID": SID, "seq": 1}, None)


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
            if settings_drift:
                with patch.object(native, "settings", return_value={"changed": True}):
                    yield native
                native.closed.set()
                return
            try:
                yield native
            finally:
                native.closed.set()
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

    def test_unknown_balance_blocks_next_arm(self):
        report = self.run_campaign(mode="bad_totals")
        self.assertEqual(len(self.opens), 1)
        self.assertIsNone(report["remaining"]["tokens"])
        self.assertEqual(report["arms"][1]["status"], ac5.NOT_RUN)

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
