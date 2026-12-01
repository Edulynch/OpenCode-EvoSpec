"""Synthetic transport and real (local, no-inference) functional evaluator tests."""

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
from unittest.mock import patch

from scripts.ac5_benchmark_runner import runner as ac5


SID = "ses_synthetic"
MID, PROMPT = "msg_assistant", "msg_prompt"
MODEL = {"providerID": "synthetic", "id": "fixture", "variant": "high"}
EXPECT = {"agent": "build", "model": MODEL, "config_sha256": "a" * 64, "permission_sha256": "b" * 64,
          "plugin_sha256": "c" * 64}


def usage(output=1):
    return {"input": 2, "output": output, "reasoning": 3, "cache": {"read": 5, "write": 7}}


class FakeNative:
    """Wire-shaped synthetic events; cancellation, SSE and control endpoints progress independently."""

    def __init__(self, workspace, mode="normal", sid=SID, mutate=None):
        self.workspace, self.mode, self.sid, self.mutate = workspace, mode, sid, mutate
        self.launched, self.finished, self.canceled, self.closed = (
            threading.Event(), threading.Event(), threading.Event(), threading.Event())
        self.calls, self.records = [], []
        self.outcome = None
        self.settle_at = 0
        self.make("session.created", location={"directory": str(workspace)})

    def make(self, kind, **data):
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
        return expected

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
                ("session.step.started", {"assistantMessageID": MID, "model": MODEL, "agent": "build"}),
            ):
                event = self.make(type_, **data)
                if self.mode != "loss" or type_ != "session.execution.started":
                    notify(channel, event)
            if self.mode in {"stall", "permission", "unconfirmed", "pending", "child"}:
                self.canceled.wait(1)
            if self.mode == "stream_lost":
                return
            if self.mode == "rate_limit":
                notify(channel, self.make("session.retry.scheduled", error={"statusCode": 429}))
                self.canceled.wait(1)
            if self.mode == "unconfirmed":
                self.closed.wait(2)
                return
            event = self.make("session.step.ended", assistantMessageID=MID, tokens=usage())
            notify(channel, event)
            if self.mode == "duplicate":
                notify(channel, event)
            if self.mode == "conflict":
                notify(channel, {**event, "data": {**event["data"], "tokens": usage(90)}})
                self.canceled.wait(1)
            if self.mode in {"exact", "overshoot", "wrong_interrupt_cause"}:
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

    def prompt(self, sid, text):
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
        return True

    def final(self, sid):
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
    def setUp(self):
        self.workspace = Path("synthetic").absolute()

    def run_mode(self, mode="normal", *, allowance=100, seconds=1):
        native = FakeNative(self.workspace, mode)
        self.addCleanup(native.closed.set)
        result, trace = ac5.observe(native, SID, self.workspace, EXPECT, "private fixture prompt", seconds,
                                    allowance, "native_total", grace=0.35)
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

        class OverflowDuringReplay(Queue):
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
        native = ac5.Native(1, "unused", self.workspace)
        rules = [{"action": "*", "resource": "*", "effect": "ask"},
                 {"action": "read", "resource": "web/*", "effect": "allow"}]
        payloads = {
            "/api/session/" + SID: {"data": {"id": SID, "location": {"directory": str(self.workspace)}}},
            "/api/config": [],
            "/api/permission/saved": {"data": []},
        }

        def get(path, **kwargs):
            self.assertEqual(kwargs, {})
            return payloads[path.split("?")[0]]

        native.json = get
        local = {
            "/api/agent": [{"id": "build", "permissions": rules, "model": MODEL}],
            "/api/model/default": {"id": MODEL["id"], "providerID": MODEL["providerID"], "enabled": True,
                                   "variants": [{"id": "high"}]},
            "/api/plugin": [],
        }
        native.local_data = local.__getitem__
        expected = {**EXPECT, "config_sha256": ac5.sha(ac5.canonical([])),
                    "permission_sha256": ac5.sha(ac5.canonical(rules)), "plugin_sha256": ac5.sha(ac5.canonical([]))}
        with self.assertRaisesRegex(ac5.Blocked, "EFFECTIVE_NATIVE_ROUTE_UNATTESTED"):
            native.settings(expected, SID, Path("private"))
        rules.reverse()
        with self.assertRaisesRegex(ac5.Blocked, "EFFECTIVE_PERMISSION_RULES_UNVERIFIED"):
            native.settings(expected, SID, Path("private"))
        rules.reverse()
        payloads["/api/permission/saved"]["data"] = [{"action": "read"}]
        with self.assertRaisesRegex(ac5.Blocked, "UNEXPECTED_SAVED_PERMISSION"):
            native.settings(expected, SID, Path("private"))
        payloads["/api/permission/saved"]["data"] = []
        local["/api/plugin"] = [{"source": {"type": "file"}, "state": {"status": "active"}}]
        with self.assertRaisesRegex(ac5.Blocked, "DYNAMIC_PLUGIN_POLICY_UNATTESTED"):
            native.settings(expected, SID, Path("private"))

    def test_route_free_bootstrap_matches_marker_only_v243_wire(self):
        native = ac5.Native(1, "unused", self.workspace)
        fixture = FakeNative(self.workspace)
        created = fixture.records[0]
        created["data"]["projectID"] = "project-fixture"
        stored = threading.Event()
        info = {"id": SID, "location": {"directory": str(self.workspace)}, "projectID": "project-fixture",
                "time": {"created": 1}, "tokens": {"input": 0, "output": 0, "reasoning": 0,
                                                   "cache": {"read": 0, "write": 0}}}
        calls = []

        def get(path, *, method="GET", body=None):
            calls.append((method, path))
            if path == "/api/session":
                self.assertEqual(method, "POST")
                self.assertEqual(body["location"]["directory"], str(self.workspace))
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
                self.assertTrue(stop(created))
                notify(channel, created)
            else:
                notify(channel, fixture.sync())

        native.json, native.events = get, events
        native.inventory = lambda: [info] if stored.is_set() else []
        native.sample = lambda _: ([info], {}, [])
        native.pages = lambda _: ()
        sid, proof = native.bootstrap(time.monotonic() + 1)
        self.assertEqual(sid, SID)
        self.assertEqual(proof["watermarks"], {"true": {"seq": 0, "payloads": 0},
                                                 "false": {"seq": 0, "payloads": 0}})
        self.assertEqual([path for method, path in calls if method == "POST"], ["/api/session"])

    def test_live_and_finite_log_omit_after_at_bootstrap(self):
        native = ac5.Native(1, "unused", self.workspace)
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
        self.manifest, self.output = self.root / "recipe.json", self.root / "evidence"
        self.config = {
            "schema": 1, "objective": "private objective",
            "baseline": self.ref("baseline"), "prompt": self.ref("prompt.txt"),
            "host": {"version": ac5.VERSION, "tag_commit": ac5.TAG_COMMIT, "binary": str(self.root / "fake-binary"),
                     "binary_sha256": self.ref("fake-binary")["sha256"], "host_environment": [],
                     "profile": self.ref("profile")},
            "settings": EXPECT, "budgets": {"metric": "native_total", "arm_seconds": 1, "arm_tokens": 100,
                                            "total_seconds": 6, "total_tokens": 500, "business_seconds": 15},
            "product_paths": ["app.txt"],
            "evaluators": {"oracle": {**self.ref("oracle.py"), "tests": ["Checks.test_product"]},
                           "original": {**self.ref("original.py"), "tests": ["Checks.test_regression"]},
                           "changed": {"path": "changed.py", "tests": ["Checks.test_changed"]},
                           "browser": {"root": "web", "entry": "index.html", "playwright_version": "1.50.0",
                                       "chromium_version": "1.0", "steps": [
                                           {"op": "text", "selector": "#value", "expected": "new", "id": "value"}]}},
            "arms": [{"id": ident, "changed_suite_sha256": ac5.sha(check(test="test_changed").encode())}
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

    def run_campaign(self, *, mode="normal", mutate=None, browser=None, settings_drift=False, cleanup_uncertain=False):
        self.write(self.manifest, json.dumps(self.config))

        @contextmanager
        def opening(workspace, profile, _host, *, launch_deadline):
            arm_mode = mode[len(self.opens)] if isinstance(mode, tuple) else mode
            self.opens.append((workspace, profile))
            native = FakeNative(workspace, arm_mode, "ses_" + workspace.parent.name, mutate or self.mutate)
            if settings_drift:
                native.settings = lambda *_: {"changed": True}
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
        self.config["budgets"]["total_tokens"] = 18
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
        self.assertIn("1 of 2 prompt attempts; NOT_OBSERVED", (self.output / "results.md").read_text())
        self.assertIsNone(report["remaining"]["seconds"])

    def test_cross_arm_contamination_blocks_without_touching_original(self):
        def mutate(ws):
            self.mutate(ws)
            self.write(ws.parent.parent / "arm-two" / "work" / "app.txt", "cross-arm")

        report = self.run_campaign(mutate=mutate)
        self.assertEqual(len(self.opens), 1)
        self.assertEqual(report["arms"][0]["blocker"], "TREE_DRIFT")
        self.assertEqual((self.base / "app.txt").read_text(), "old")

    def test_unpinned_changes_fail_integrity_and_tampered_changed_suite_does_not_pass(self):
        def mutate(ws):
            self.mutate(ws)
            self.write(ws / "changed.py", "pass\n")

        report = self.run_campaign(mutate=mutate)
        self.assertEqual(report["arms"][0]["evaluators"]["changed"]["blocker"], "SUITE_PIN_MISMATCH")
        self.assertEqual(report["arms"][0]["integrity"]["status"], ac5.FAIL)
        self.assertEqual(len(self.opens), 1)
        self.assertNotEqual(report["comparability"], ac5.PASS)
        with self.assertRaisesRegex(ac5.Blocked, "DIFF_OUTSIDE_PRODUCT_SCOPE"):
            ac5.allowed_diff({"app.txt": ["file", "p", 0]}, {"other.txt": ["file", "q", 0]}, ["app.txt"], "changed.py")

    def test_reconciled_budget_stop_does_not_advance_contaminated_snapshot(self):
        self.config["budgets"]["arm_tokens"] = 18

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
        self.config["budgets"]["arm_tokens"] = 18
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
            self.assertEqual(ac5.browser_gate(recipe, self.base, scratch, time.monotonic() + 1)["status"],
                             ac5.NOT_OBSERVED)
        boundary = ac5.browser_gate(recipe, self.base, self.root, time.monotonic() + 1)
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
            self.assertEqual(accounting, [1, 0])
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
                    with patch.object(ac5, "browser_toolchain", return_value=(shutil.which("node"), driver, mode)):
                        result = ac5.browser_gate(recipe, product, scratch, time.monotonic() + 5)
                    self.assertEqual((result["status"], result["blocker"]), (status, blocker), result)
                    if mode == "positive":
                        self.assertEqual([check["id"] for check in result["checks"] if check["match"]], ["value"])
                    if mode == "app_error":
                        self.assertEqual(result["errors"], {"page": 1})


@unittest.skipUnless(os.environ.get("AC5_VERIFY_BROWSER") == "1", "Nox-only real browser qualification")
class RealBrowserTests(unittest.TestCase):
    def test_real_chromium_fresh_profile_dom_edit_reload_and_runtime_failure(self):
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
                evidence = ac5.browser_gate(recipe, product, scratch, time.monotonic() + 15)
                self.assertEqual(evidence["status"], ac5.PASS, evidence)
                self.assertEqual(len(evidence["checks"]), 3)
            entry.write_text(entry.read_text(encoding="utf-8") +
                             "<script>throw new Error('synthetic browser fault')</script>", encoding="utf-8")
            scratch = root / "worker-negative"
            scratch.mkdir()
            evidence = ac5.browser_gate(recipe, product, scratch, time.monotonic() + 15)
            self.assertEqual(evidence["status"], ac5.FAIL, evidence)
            self.assertGreater(evidence["errors"].get("page", 0), 0)
            self.assertFalse((root / "tmp").exists())


if __name__ == "__main__":
    unittest.main()
