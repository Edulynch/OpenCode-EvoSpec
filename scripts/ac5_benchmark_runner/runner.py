"""One-shot AC5 development runner. Host and methodology state stay disposable."""

from __future__ import annotations

import argparse
import base64
from collections import Counter, defaultdict, deque
from contextlib import contextmanager
from functools import partial
import hashlib
from http.client import HTTPConnection, HTTPException
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path, PurePosixPath
from queue import Empty, Full, Queue
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import quote, urlencode
from typing import Any, BinaryIO


VERSION = "2.4.3"
TAG_COMMIT = "4e517ca4987fd57daffef1b47dd16c31c165b114"
FIELDS = ("input", "output", "reasoning", "cache_read", "cache_write")
METRICS = {"native_total": FIELDS, "without_cache_read": tuple(k for k in FIELDS if k != "cache_read")}
END = {"session.execution." + outcome: outcome for outcome in ("succeeded", "failed", "interrupted")}
GATES = ("oracle", "original", "changed", "browser")
PASS, FAIL, NOT_OBSERVED, NOT_RUN = "PASS", "FAIL", "NOT_OBSERVED", "NOT_RUN"
MAX_HTTP = 16 * 1024 * 1024
MAX_TREE_BYTES = 128 * 1024 * 1024
GRACE = 8
NATIVE_COMMANDS = {"init", "review", "goal", "automation"}
EVOSPEC_PLUGIN = ".opencode/plugins/evospec/index.ts"
CONFIG_FILES = {"opencode.json", "opencode.jsonc", ".opencode/opencode.json", ".opencode/opencode.jsonc"}
METHOD_COMMANDS = {
    "control": set(),
    "speckit": {"analyze", "checklist", "clarify", "constitution", "converge", "implement", "plan", "specify", "tasks"},
    "evospec": {"change", "clarify", "close", "implement", "pause", "plan", "resume", "specify", "status",
                "tasks", "use", "verify"},
}
DRIFT = {
    "location.shutdown", "config.updated", "credential.updated", "credential.switched",
    "session.moved", "session.permissions", "session.agent.selected", "session.model.selected",
    "plugin.updated", "command.updated",
}


class Blocked(Exception):
    """Only fixed, sanitized reason codes may be put in public reports."""


def require(ok, reason):
    if not ok:
        raise Blocked(reason)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode()


def sha(value):
    return hashlib.sha256(value).hexdigest()


def file_sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write_json(path, value):
    with path.open("xb") as stream:
        stream.write(json.dumps(value, indent=2, sort_keys=True, allow_nan=False).encode() + b"\n")


def read_json(blob):
    def unique(items):
        result = dict(items)
        require(len(result) == len(items), "DUPLICATE_JSON_KEY")
        return result

    def invalid(_value):
        raise Blocked("NONFINITE_JSON_NUMBER")

    return json.loads(blob, object_pairs_hook=unique, parse_constant=invalid)


def identifier(value):
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", value) is not None


def rel(value):
    path = PurePosixPath(value)
    require(bool(path.parts) and path.as_posix() == value and all(
        part not in {".", ".."} and not part.endswith(".")
        and re.fullmatch(r"[A-Za-z0-9_.-]+", part)
        and not re.fullmatch(r"(?i:CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])", part.split(".")[0])
        for part in path.parts
    ) and not path.is_absolute(), "UNSAFE_RELATIVE_PATH")
    return path


def path_kind(path, *, linked_tool=False):
    entry = path.lstat()
    require(not stat.S_ISLNK(entry.st_mode)
            and not getattr(entry, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT,
            "FILESYSTEM_ALIAS")
    if stat.S_ISDIR(entry.st_mode):
        return "directory"
    require(stat.S_ISREG(entry.st_mode) and (linked_tool or entry.st_nlink == 1), "FILESYSTEM_ALIAS_OR_SPECIAL_FILE")
    return "file"


def real(path, kind, *, linked_tool=False):
    path = Path(os.path.abspath(path))
    for parent in reversed(path.parents):
        require(path_kind(parent) == "directory", "UNSAFE_PATH_ANCESTOR")
    require(path_kind(path, linked_tool=linked_tool) == kind and path.resolve(strict=True) == path, "UNSAFE_PATH")
    return path


def overlaps(a, b):
    return a.is_relative_to(b) or b.is_relative_to(a)


def tree(root):
    real(root, "directory")
    inventory = {}
    total = 0

    def walk(base):
        nonlocal total
        names = set()
        for path in sorted(base.iterdir()):
            require(len(inventory) < 4096, "TREE_LIMIT_EXCEEDED")
            key = path.relative_to(root).as_posix()
            nonsecret_path(key)
            name = path.name.casefold()
            require(name not in names and name != ".git", "ALIASED_OR_GIT_TREE")
            names.add(name)
            if path_kind(path) == "directory":
                inventory[key] = ["directory"]
                walk(path)
            else:
                total += path.stat().st_size
                require(total <= MAX_TREE_BYTES, "TREE_LIMIT_EXCEEDED")
                inventory[key] = ["file", file_sha(path), path.stat().st_mode & 0o111]

    walk(root)
    return inventory


def tree_sha(inventory):
    return sha(canonical(inventory))


def same_tree(root, expected):
    require(tree(root) == expected, "TREE_DRIFT")


def copy_tree(source, target, inventory, *, overlay=False):
    for name, item in sorted(inventory.items()):
        dest = target / rel(name)
        if item[0] == "directory":
            dest.mkdir(exist_ok=overlay)
        else:
            with (source / name).open("rb") as src, dest.open("xb") as out:
                shutil.copyfileobj(src, out)
            if os.name != "nt":
                dest.chmod(0o600 | item[2])


def tokens(obj):
    require(isinstance(obj, dict) and isinstance(obj.get("cache"), dict), "TOKEN_COUNTERS_MISSING")
    numbers = [obj.get(k) for k in FIELDS[:3]] + [obj["cache"].get(k) for k in ("read", "write")]
    require(all(type(x) is int and x >= 0 for x in numbers), "TOKEN_COUNTERS_INVALID")
    return dict(zip(FIELDS, numbers))


def metric_total(counters, metric):
    return sum(counters[k] for k in METRICS[metric])


def id_is(value, prefix):
    return identifier(value) and value.startswith(prefix)


def model_ref(value):
    if not isinstance(value, dict):
        return None
    keys = ("providerID", "id", "variant") if "variant" in value else ("providerID", "id")
    return {k: value[k] for k in keys} if all(identifier(value.get(k)) for k in keys) else None


def provider_limit(error):
    return re.search(r"(?i)\b429\b|rate.?limit|retry-after", canonical(error).decode()) is not None


class Ledger:
    """One aggregate. Only an independently proved, unpersisted creation can bridge seq 0."""

    def __init__(self, session, expected, workspace, *, root_proved=False):
        self.session, self.expected, self.workspace = session, expected, workspace
        self.root_proved = root_proved
        self.seen, self.ids, self.rows = {}, set(), []
        self.synced = False
        self.last_seq, self.watermark = -1, None
        self.conflicted = False
        self.started = False
        self.executions = 0
        self.terminals = []
        self.terminal = None
        self.terminal_at = None
        self.interrupt_reason = None
        self.open_steps = defaultdict(deque)
        self.by_message = defaultdict(Counter)
        self.usage = Counter(dict.fromkeys(FIELDS, 0))
        self.compaction_records, self.compaction_ends = Counter(), Counter()
        self.compactions = 0
        self.step_count = 0
        self.step_identities = {}
        self.unresolved = set()
        self.delivered = []

    def feed(self, item, elapsed):
        kind = item["type"]
        if kind == "log.synced":
            mark = item.get("seq")
            require(item.get("aggregateID") == self.session and not self.synced
                    and ((mark is None and self.last_seq == -1) or
                         (type(mark) is int and mark >= 0 and
                          (mark == self.last_seq or (mark == 0 and self.last_seq == -1 and self.root_proved)))),
                    "REPLAY_WATERMARK_MISMATCH")
            self.synced = True
            self.watermark = mark
            if mark is not None:
                self.last_seq = mark
            return
        require(isinstance(kind, str) and kind.startswith("session.") and identifier(kind),
                "UNSUPPORTED_DURABLE_EVENT")
        env, data, event_id = item["durable"], item["data"], item["id"]
        seq = env["seq"]
        require(env["aggregateID"] == data["sessionID"] == self.session and type(seq) is int and seq >= 0
                and id_is(event_id, "evt_"), "EVENT_IDENTITY_MISMATCH")
        at = item.get("location")
        if at is not None:
            require(Path(at["directory"]) == self.workspace, "EVENT_LOCATION_DRIFT")
        digest = sha(canonical(item))
        if seq in self.seen:
            self.conflicted |= self.seen[seq] != digest
            require(self.seen[seq] == digest, "CONFLICTING_EVENT_DUPLICATE")
            return
        self.conflicted |= event_id in self.ids
        require(event_id not in self.ids, "CONFLICTING_EVENT_ID")
        require(seq == self.last_seq + 1 or (seq == 1 and self.last_seq == -1 and self.root_proved),
                "DURABLE_SEQUENCE_GAP")
        self.last_seq = seq
        self.seen[seq] = digest
        self.ids.add(event_id)
        row = {"seq": seq, "event_id": event_id, "type": kind, "observed_seconds": elapsed,
               "event_sha256": digest}
        if kind in {"session.instructions.updated", "session.text.ended", "session.reasoning.ended",
                    "session.tool.input.ended", "session.skill.activated"} and isinstance(data.get("text"), str):
            row["observed_text_bytes"] = len(data["text"].encode())
        self.rows.append(row)
        if seq == 0:
            require(kind == "session.created" and not data.get("parentID") and
                    Path(data["location"]["directory"]) == self.workspace, "ROOT_LINEAGE_MISMATCH")
        else:
            require(kind != "session.created", "ROOT_LINEAGE_MISMATCH")
        if kind in DRIFT | {"session.forked", "session.deleted", "session.revert.committed"}:
            self.unresolved.add("SESSION_SETTINGS_OR_LINEAGE_DRIFT")
        if kind == "session.inbox.delivered":
            self.delivered.append(data["inboxID"])
        elif kind == "session.execution.started":
            require(not self.started or self.terminal == "succeeded", "OVERLAPPING_OR_UNEXPECTED_EXECUTION")
            self.started = True
            self.executions += 1
            self.terminal = self.terminal_at = self.interrupt_reason = None
            self.step_count = 0
        elif kind in END:
            require(self.started and self.terminal is None, "UNBOUND_OR_MULTIPLE_TERMINALS")
            self.terminal, self.terminal_at = END[kind], elapsed
            self.terminals.append(self.terminal)
            if self.terminal == "interrupted":
                self.interrupt_reason = data.get("reason")
            if kind.endswith(".failed"):
                error = data.get("error", {})
                self.unresolved.add("NATIVE_EXECUTION_FAILED")
                if provider_limit(error):
                    row["provider_limit_observed"] = True
                    self.unresolved.add("PROVIDER_RATE_LIMIT")
        elif kind == "session.retry.scheduled":
            self.unresolved.add("NATIVE_RETRY_SCHEDULED")
            if provider_limit(data.get("error", {})):
                row["provider_limit_observed"] = True
                self.unresolved.add("PROVIDER_RATE_LIMIT")
        elif kind == "session.step.started":
            mid = data["assistantMessageID"]
            require(self.started and not self.terminal and id_is(mid, "msg_"), "UNBOUND_STEP")
            self.open_steps[mid].append(seq)
            self.step_count += 1
            agent = data.get("agent") if identifier(data.get("agent")) else None
            route = model_ref(data.get("model"))
            self.step_identities[mid] = self.step_identities.get(mid, set()) | {(agent, sha(canonical(route)))}
            row.update(message_id=mid, step_start_seq=seq, native_agent=agent, native_model=route,
                       execution=self.executions)
            if agent != self.expected["agent"] or route != self.expected["model"]:
                self.unresolved.add("EFFECTIVE_STEP_MODEL_OR_AGENT_DRIFT")
        elif kind in {"session.step.ended", "session.step.failed"}:
            mid = data["assistantMessageID"]
            require(not self.terminal and self.open_steps[mid], "UNBOUND_FINALIZED_STEP")
            row.update(message_id=mid, step_start_seq=self.open_steps[mid].popleft(), execution=self.executions)
            if "tokens" not in data:
                self.unresolved.add("STEP_USAGE_UNOBSERVED")
            else:
                counts = tokens(data["tokens"])
                self.usage.update(counts)
                self.by_message[mid].update(counts)
                row["tokens"] = counts
            if kind.endswith(".failed") and provider_limit(data.get("error", {})):
                row["provider_limit_observed"] = True
                self.unresolved.add("PROVIDER_RATE_LIMIT")
        elif kind == "session.usage.recorded":
            counts = tokens(data["tokens"])
            require(data["source"] in {"title", "compaction", "generate"}, "AUXILIARY_USAGE_SOURCE_UNOBSERVED")
            row["tokens"], row["usage_source"] = counts, data["source"]
            self.usage.update(counts)
            if data["source"] == "compaction":
                self.compaction_records[tuple(counts.values())] += 1
            else:
                # The counter is attributable, but the public event has no model/settings identity.
                self.unresolved.add("AUXILIARY_ROUTE_UNOBSERVED")
        elif kind == "session.compaction.started":
            self.compactions += 1
        elif kind in {"session.compaction.ended", "session.compaction.failed"}:
            self.compactions -= 1
            require(self.compactions >= 0, "UNBOUND_COMPACTION")
            if model_ref(data.get("model")) != self.expected["model"]:
                self.unresolved.add("COMPACTION_ROUTE_UNOBSERVED")
            if "tokens" in data:
                # Ended repeats usage already booked by UsageRecorded.
                self.compaction_ends[tuple(tokens(data["tokens"]).values())] += 1

    def bind_terminal(self, info, messages, admission_ids):
        require(self.synced and self.terminal and info.get("outcome") == self.terminal
                and info["time"]["idle"] >= info["time"]["busy"], "TERMINATION_UNCONFIRMED")
        # Command POST returns no message ID; bind its only new delivered user
        # input inside the proven private root and compare the ordered projection.
        turns, pending = [], []
        for message in messages:
            if message["type"] == "user":
                pending.append(message["id"])
            elif message["type"] == "idle":
                require(len(pending) == 1, "PROMPT_OR_TERMINAL_PROJECTION_MISMATCH")
                turns.append((pending.pop(), message["outcome"]))
        require(len(admission_ids) == self.executions == len(turns) == len(self.delivered)
                and len(set(self.delivered)) == len(turns) and not pending and messages[-1]["type"] == "idle"
                and turns == list(zip(self.delivered, self.terminals))
                and all(id_is(mid, "msg_") and (ack is True or ack == mid)
                        for ack, mid in zip(admission_ids, self.delivered)),
                "PROMPT_OR_TERMINAL_PROJECTION_MISMATCH")

    def reconcile_usage(self, info, messages):
        require(not any(self.open_steps.values()) and not self.compactions
                and self.compaction_records == self.compaction_ends
                and "STEP_USAGE_UNOBSERVED" not in self.unresolved, "FINAL_USAGE_INCOMPLETE")
        require(self.terminal != "succeeded" or self.step_count > 0, "NO_NATIVE_STEP_OBSERVED")
        require(tokens(info.get("tokens")) == dict(self.usage), "SESSION_TOTAL_MISMATCH")
        assistants = {m["id"]: m for m in messages if m["type"] == "assistant"}
        require(set(assistants) == set(self.by_message), "ASSISTANT_PROJECTION_MISMATCH")
        for mid, counts in self.by_message.items():
            msg = assistants[mid]
            require(tokens(msg.get("tokens")) == dict(counts), "ASSISTANT_PROJECTION_MISMATCH")
        for mid, msg in assistants.items():
            route = model_ref(msg.get("model"))
            if (self.step_identities.get(mid) != {(msg.get("agent"), sha(canonical(route)))}
                    or route != self.expected["model"] or msg.get("agent") != self.expected["agent"]):
                self.unresolved.add("ASSISTANT_MODEL_OR_AGENT_DRIFT")


def spawn_job(notify, channel, func):
    def run():
        try:
            notify(channel, func())
        except Blocked as error:
            notify(channel + "_error", str(error))
        except (OSError, ValueError, KeyError, TypeError, HTTPException):
            notify(channel + "_error", "NATIVE_TRANSPORT_OR_SCHEMA_ERROR")

    threading.Thread(target=run, daemon=True).start()


def sse(response):
    require(response.status == 200 and response.getheader("Content-Type", "").startswith("text/event-stream"),
            f"NATIVE_SSE_HTTP_{response.status}")
    parts, size = [], 0
    while line := response.readline(MAX_HTTP + 1):
        size += len(line)
        require(size <= MAX_HTTP, "OVERSIZED_SSE_FRAME")
        line = line.rstrip(b"\r\n")
        if not line:
            if parts:
                yield read_json(b"\n".join(parts))
            parts, size = [], 0
        elif line.startswith(b"data:"):
            parts.append(line[5:].lstrip(b" "))
    require(not parts, "TRUNCATED_SSE_FRAME")


def checked_plugins(plugins, workspace, expected):
    require(isinstance(plugins, list), "PLUGIN_INVENTORY_UNVERIFIED")
    approved, locals_seen = [], 0
    for plugin in plugins:
        source = plugin["source"]
        require(plugin["state"]["status"] == "active", "PLUGIN_NOT_ACTIVE")
        if source["type"] == "builtin":
            approved.append(plugin)
            continue
        require(expected and source["type"] == "local" and plugin.get("id") == "evospec"
                and plugin["features"].get("server") is True, "UNAPPROVED_PLUGIN")
        path = Path(source["path"])
        entry = workspace / EVOSPEC_PLUGIN
        require(path in (entry, entry.parent)
                and file_sha(real(entry, "file")) == expected, "LOCAL_PLUGIN_PIN_MISMATCH")
        approved.append({**plugin, "source": {"type": "local",
                                              "path": path.relative_to(workspace).as_posix()}})
        locals_seen += 1
    require(locals_seen == int(bool(expected)), "LOCAL_PLUGIN_INVENTORY_MISMATCH")
    return approved


class Native:
    def __init__(self, port, password, workspace):
        self.port, self.workspace = port, workspace
        self.headers = {"Authorization": "Basic " + base64.b64encode(f"opencode:{password}".encode()).decode()}
        self._bootstrapped_root = None
        self.provenance: dict[str, str] | None = None

    @contextmanager
    def request(self, path, *, method="GET", body=None, timeout=1.0):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        try:
            headers = dict(self.headers)
            if body is not None:
                headers["Content-Type"] = "application/json"
            conn.request(method, path, None if body is None else canonical(body), headers)
            yield conn, conn.getresponse()
        finally:
            conn.close()

    def json(self, path, *, method="GET", body=None):
        with self.request(path, method=method, body=body) as (_, response):
            if response.status == 429 or response.getheader("Retry-After") is not None:
                raise Blocked("PROVIDER_RATE_LIMIT")
            require(response.status == 200, f"NATIVE_HTTP_{response.status}")
            raw = response.read(MAX_HTTP + 1)
            require(len(raw) <= MAX_HTTP, "OVERSIZED_NATIVE_RESPONSE")
            return read_json(raw)

    def events(self, channel, session, notify, seconds, follow=True, *, stop=None):
        if channel == "event":
            path = "/api/event?" + urlencode([("types", kind) for kind in sorted(DRIFT | {
                "permission.asked", "permission.replied", "session.created", "session.deleted", "session.forked",
            })])
        else:
            path = f"/api/experimental/session/{session}/log?follow={str(follow).lower()}"
        with self.request(path, timeout=seconds) as (_, response):
            for value in sse(response):
                notify(channel, value)
                if stop and stop(value):
                    return

    def pages(self, path):
        cursor, seen = None, set()
        for _ in range(32):
            query = {"cursor": cursor} if cursor else {"order": "asc", "limit": 100}
            page = self.json(path + "?" + urlencode(query))
            require(isinstance(page["data"], list), "NATIVE_PAGE_INVALID")
            yield from page["data"]
            cursor = page["cursor"].get("next")
            if cursor is None:
                return
            require(cursor not in seen, "NATIVE_CURSOR_LOOP")
            seen.add(cursor)
        raise Blocked("NATIVE_PAGINATION_LIMIT")

    def inventory(self):
        items = list(self.pages("/api/session"))
        require(all(id_is(s["id"], "ses_") for s in items)
                and len({s["id"] for s in items}) == len(items), "SESSION_INVENTORY_INVALID")
        return items

    def check_identity(self, info, session):
        require(info["id"] == session and Path(info["location"]["directory"]) == self.workspace
                and not info.get("parentID") and not info.get("fork"), "SESSION_IDENTITY_MISMATCH")

    def local_data(self, path):
        response = self.json(path + "?" + urlencode({"location[directory]": str(self.workspace)}))
        require(Path(response["location"]["directory"]) == self.workspace, "NATIVE_LOCATION_MISMATCH")
        return response["data"]

    def settings(self, expectation, session, profile, *, smoke=False):
        info = self.json(f"/api/session/{session}")["data"]
        self.check_identity(info, session)
        require(not info.get("permissions"), "SESSION_PERMISSION_OVERRIDE")
        entries = self.json("/api/config?" + urlencode({"location[directory]": str(self.workspace)}))
        sources = []
        for entry in entries:
            require(entry["type"] in {"directory", "document"} and "path" in entry, "UNPINNED_CONFIG_SOURCE")
            source = Path(entry["path"])
            region = next((p for p in (self.workspace, profile) if source.is_relative_to(p)), None)
            if region is None:
                raise Blocked("EXTERNAL_CONFIG_SOURCE")
            kind = "directory" if entry["type"] == "directory" else "file"
            real(source, kind)
            sources.append(["workspace" if region == self.workspace else "profile",
                            source.relative_to(region).as_posix(), kind,
                            None if kind == "directory" else file_sha(source)])
        config_hash = sha(canonical(sources))
        agents = self.local_data("/api/agent")
        selected = [agent for agent in agents if agent["id"] == expectation["agent"]]
        require(len(selected) == 1 and info.get("agent") == expectation["agent"],
                 "SESSION_AGENT_MISMATCH")
        require(model_ref(info.get("model")) == expectation["model"], "CONFIGURED_MODEL_REF_MISMATCH")
        agent = selected[0]
        saved = self.json("/api/permission/saved?" + urlencode({"location[directory]": str(self.workspace)}))
        require(saved["data"] == [], "UNEXPECTED_SAVED_PERMISSION")
        rules = agent["permissions"]
        require(isinstance(rules, list) and rules and all(isinstance(r, dict) and
                r["effect"] in {"allow", "deny", "ask"} for r in rules), "EFFECTIVE_PERMISSION_RULES_UNVERIFIED")
        permission_hash = sha(canonical(rules))
        require(self.local_data("/api/mcp") == [], "UNAPPROVED_MCP_INVENTORY")
        plugins = checked_plugins(self.local_data("/api/plugin"), self.workspace, expectation.get("plugin"))
        commands = [item["name"] for item in self.local_data("/api/command")]
        allowed = set(expectation.get("commands", ()))
        require(len(commands) == len(set(commands)) and set(commands) - NATIVE_COMMANDS == allowed,
                 "UNAPPROVED_COMMAND_INVENTORY")
        observed = {"agent": agent["id"], "configured_model_ref": model_ref(info.get("model")),
                    "config_sha256": config_hash, "permission_sha256": permission_hash,
                    "plugin_sha256": sha(canonical(plugins)), "commands": sorted(allowed)}
        if not smoke:
            for key, reason in (("config_sha256", "CONFIG_PARITY_UNVERIFIED"),
                                ("permission_sha256", "EFFECTIVE_PERMISSION_RULES_UNVERIFIED"),
                                ("plugin_sha256", "PLUGIN_INVENTORY_UNVERIFIED")):
                require(expectation[key] == observed[key], reason)
        return observed

    def fresh_root(self, sid):
        info = self.json(f"/api/session/{sid}")["data"]
        self.check_identity(info, sid)
        items, active, pending = self.sample(sid)
        require(len(items) == 1 and not active and not pending, "NATIVE_ROOT_NOT_FRESH")
        self.check_identity(items[0], sid)
        require(not any(tokens(info.get("tokens")).values()) and not info.get("outcome")
                and not info["time"].get("busy") and not info["time"].get("idle")
                and not list(self.pages(f"/api/session/{sid}/message"))
                and self.json(f"/api/session/{sid}/inbox")["data"] == [], "NATIVE_ROOT_NOT_FRESH")
        return info

    def confirm_bootstrap(self, sid):
        stored = self.fresh_root(sid)
        require(self._bootstrapped_root == (sid, stored["projectID"], stored["time"]["created"]),
                "ROOT_BOOTSTRAP_NOT_PROVED")

    def bootstrap(self, deadline, expectation=None):
        require(self.inventory() == [] and self.json("/api/session/active")["data"] == {},
                "NONEMPTY_PRIVATE_SESSION_STORE")
        location = self.json("/api/location")
        require(Path(location["directory"]) == self.workspace
                and Path(location["project"]["directory"]) == self.workspace
                and Path(location["project"]["canonical"]) == self.workspace, "WORKSPACE_SCOPE_UNVERIFIED")
        feed = Queue(32)

        def emit(channel, item):
            feed.put_nowait((channel, item))

        def receive(channel):
            remaining = deadline - time.monotonic()
            require(remaining > 0, "NATIVE_BOOTSTRAP_DEADLINE")
            try:
                observed, item = feed.get(timeout=remaining)
            except Empty:
                raise Blocked("NATIVE_BOOTSTRAP_DEADLINE") from None
            require(observed == channel, "NATIVE_BOOTSTRAP_STREAM_UNOBSERVED")
            return item

        spawn_job(emit, "event", lambda: self.events(
            "event", None, emit, GRACE, stop=lambda item: item["type"] == "session.created"))
        require((receive("event") or {}).get("type") == "server.connected", "VOLATILE_BOOTSTRAP_UNOBSERVED")
        require(time.monotonic() < deadline, "BUSINESS_DEADLINE")
        selection = {key: expectation[key] for key in ("agent", "model")} if expectation is not None else {}
        info = self.json("/api/session", method="POST",
                         body={"location": {"directory": str(self.workspace)}, "title": "AC5 disposable run",
                               **selection})["data"]
        sid = info["id"]
        require(id_is(sid, "ses_"), "SESSION_IDENTITY_MISMATCH")
        self.check_identity(info, sid)
        require(not any(tokens(info.get("tokens")).values()) and not info.get("outcome"),
                "NONEMPTY_SESSION")
        created = receive("event")
        live = Ledger(sid, {}, self.workspace)
        live.feed(created, None)
        require(live.last_seq == 0 and created["data"]["projectID"] == info["projectID"]
                == location["project"]["id"], "ROOT_LINEAGE_MISMATCH")
        stored = self.fresh_root(sid)
        require(stored["projectID"] == info["projectID"] and stored["time"]["created"] == info["time"]["created"],
                "CREATED_RESPONSE_PROJECTION_MISMATCH")
        require(not selection or all(
            item.get("agent") == selection["agent"] and model_ref(item.get("model")) == selection["model"]
            for item in (info, created["data"], stored)), "CONFIGURED_SESSION_SELECTION_UNVERIFIED")
        require(receive("event") is None, "VOLATILE_BOOTSTRAP_UNOBSERVED")
        watermarks = {}
        for follow in (True, False):
            ledger = Ledger(sid, {}, self.workspace, root_proved=True)
            spawn_job(emit, "log", lambda: self.events(
                "log", sid, emit, GRACE, follow,
                stop=(lambda item: item["type"] == "log.synced") if follow else None))
            while (item := receive("log")) is not None:
                require(not ledger.synced, "BOOTSTRAP_PAYLOAD_AFTER_WATERMARK")
                ledger.feed(item, None)
            require(ledger.synced and ledger.watermark == 0 and
                    all(live.seen.get(seq) == value for seq, value in ledger.seen.items()),
                    "DURABLE_BOOTSTRAP_UNOBSERVED")
            watermarks[str(follow).lower()] = {"seq": ledger.watermark, "payloads": len(ledger.seen)}
        self._bootstrapped_root = sid, stored["projectID"], stored["time"]["created"]
        return sid, {"volatile_created": True, "stored_root": True, "watermarks": watermarks}

    def prepare(self, expectation, profile, *, launch_deadline=float("inf")):
        sid, _ = self.bootstrap(min(launch_deadline, time.monotonic() + GRACE), expectation)
        return sid, self.settings(expectation, sid, profile)

    def prompt(self, sid, text):
        data = self.json(f"/api/session/{sid}/prompt", method="POST", body={"text": text})["data"]
        require(data["sessionID"] == sid and data["type"] == "user", "PROMPT_ADMISSION_UNVERIFIED")
        return data["id"]

    def command(self, sid, name, text):
        with self.request(f"/api/session/{sid}/command", method="POST", body={"name": name, "text": text}) as (_, response):
            if response.status == 429 or response.getheader("Retry-After") is not None:
                raise Blocked("PROVIDER_RATE_LIMIT")
            require(response.status == 204, f"NATIVE_COMMAND_HTTP_{response.status}")
        return True

    def sample(self, sid):
        items = self.inventory()
        active = self.json("/api/session/active")["data"]
        pending = self.json(f"/api/session/{sid}/permission")["data"]
        require(isinstance(active, dict) and isinstance(pending, list)
                and all(p["sessionID"] == sid and id_is(p["id"], "per") for p in pending),
                "NATIVE_CONTROL_SCHEMA_INVALID")
        return items, active, pending

    def interrupt(self, sid):
        value = self.json(f"/api/session/{sid}/interrupt?resume=false", method="POST")["interrupted"]
        require(type(value) is bool, "NATIVE_INTERRUPT_ACK_INVALID")
        return value

    def final(self, sid):
        info = self.json(f"/api/session/{sid}")["data"]
        self.check_identity(info, sid)
        require(self.json(f"/api/session/{sid}/inbox")["data"] == [], "PENDING_INBOX_UNCONFIRMED")
        return info, list(self.pages(f"/api/session/{sid}/message")), self.sample(sid)


def subprocess_env(home, passthrough=()):
    real(home, "directory")
    env = {name: os.environ[name] for name in
           ("PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "PROGRAMDATA", *passthrough) if name in os.environ}
    env.update(HOME=str(home), USERPROFILE=str(home), TMP=str(home / "tmp"), TEMP=str(home / "tmp"),
               TMPDIR=str(home / "tmp"), APPDATA=str(home / "appdata"), LOCALAPPDATA=str(home / "localappdata"),
               XDG_CACHE_HOME=str(home / "cache"), XDG_CONFIG_HOME=str(home / "config"),
               XDG_STATE_HOME=str(home / "state"), XDG_DATA_HOME=str(home / "data"),
               GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0", PYTHONNOUSERSITE="1")
    (home / "tmp").mkdir(exist_ok=True)
    real(home / "tmp", "directory")
    return env


class WindowsJob:
    """An owned Windows Job; its accounting excludes unrelated processes."""

    def __init__(self):
        require(os.name == "nt", "PROCESS_TREE_OWNERSHIP_UNSUPPORTED")
        import ctypes
        from ctypes import wintypes

        class Accounting(ctypes.Structure):
            _fields_ = [(name, ctypes.c_int64) for name in ("user", "kernel", "period_user", "period_kernel")] + [
                (name, wintypes.DWORD) for name in ("faults", "total", "active", "terminated")]

        class BasicLimits(ctypes.Structure):
            _fields_ = [
                ("process_time", ctypes.c_int64), ("job_time", ctypes.c_int64), ("flags", wintypes.DWORD),
                ("min_working_set", ctypes.c_size_t), ("max_working_set", ctypes.c_size_t),
                ("active_limit", wintypes.DWORD), ("affinity", ctypes.c_size_t),
                ("priority", wintypes.DWORD), ("scheduling", wintypes.DWORD),
            ]

        class ExtendedLimits(ctypes.Structure):
            _fields_ = [("basic", BasicLimits), ("io_counters", ctypes.c_uint64 * 6)] + [
                (name, ctypes.c_size_t) for name in ("process_memory", "job_memory", "peak_process", "peak_job")]

        self.accounting = Accounting
        self.ctypes = ctypes
        self.api = api = getattr(ctypes, "WinDLL")("kernel32", use_last_error=True)
        handle, word, ptr = wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p
        for name, args, result in (
            ("CreateJobObjectW", [ptr, wintypes.LPCWSTR], handle),
            ("SetInformationJobObject", [handle, ctypes.c_int, ptr, word], wintypes.BOOL),
            ("AssignProcessToJobObject", [handle, handle], wintypes.BOOL),
            ("QueryInformationJobObject", [handle, ctypes.c_int, ptr, word, ptr], wintypes.BOOL),
            ("TerminateJobObject", [handle, word], wintypes.BOOL),
            ("CloseHandle", [handle], wintypes.BOOL),
        ):
            fn = getattr(api, name)
            fn.argtypes, fn.restype = args, result
        self.handle = api.CreateJobObjectW(None, None)
        require(self.handle, "PROCESS_TREE_OWNERSHIP_UNAVAILABLE")
        limits = ExtendedLimits()
        limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not api.SetInformationJobObject(self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
            api.CloseHandle(self.handle)
            raise Blocked("PROCESS_TREE_KILL_ON_CLOSE_UNAVAILABLE")

    def attach(self, process):
        require(self.api.AssignProcessToJobObject(self.handle, int(process._handle)),
                "PROCESS_TREE_OWNERSHIP_UNAVAILABLE")

    def active(self):
        data = self.accounting()
        require(self.api.QueryInformationJobObject(
            self.handle, 1, self.ctypes.byref(data), self.ctypes.sizeof(data), None),
            "PROCESS_TREE_STOP_UNCONFIRMED")
        return data.active

    def stop(self):
        if self.active():
            require(self.api.TerminateJobObject(self.handle, 1), "PROCESS_TREE_STOP_UNCONFIRMED")
        deadline = time.monotonic() + 3
        while self.active():
            require(time.monotonic() < deadline, "PROCESS_TREE_STOP_UNCONFIRMED")
            time.sleep(0.02)

    def close(self):
        require(self.api.CloseHandle(self.handle), "PROCESS_TREE_STOP_UNCONFIRMED")


OWNED_LAUNCH = r"""
import subprocess, sys
if sys.stdin.buffer.readline() != b'launch\n':
    raise SystemExit(2)
child = subprocess.Popen(sys.argv[1:], stdin=subprocess.DEVNULL)
print('ac5 owned pid ' + str(child.pid), flush=True)
raise SystemExit(child.wait())
"""


@contextmanager
def owned_process(command, cwd, env, *, stdout: int | BinaryIO = subprocess.PIPE):
    job = WindowsJob()
    try:
        process = subprocess.Popen([sys.executable, "-I", "-S", "-B", "-c", OWNED_LAUNCH, *command],
                                   cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=stdout,
                                   stderr=subprocess.DEVNULL)
        attached = stopped = False
        try:
            # The wrapper cannot spawn the target before it is in the non-breakaway Job.
            job.attach(process)
            attached = True
            assert process.stdin is not None
            process.stdin.write(b"launch\n")
            process.stdin.close()
            process.stdin = None
            yield process
        finally:
            if process.stdin and not process.stdin.closed:
                process.stdin.close()
            try:
                if attached:
                    job.stop()
                process.wait(3)
                stopped = True
            except (Blocked, subprocess.TimeoutExpired):
                if process.poll() is None:
                    process.kill()
                raise Blocked("PROCESS_TREE_STOP_UNCONFIRMED") from None
            finally:
                # A surviving descendant may hold the pipe; do not join its reader on uncertainty.
                if stopped and process.stdout is not None:
                    process.stdout.close()
    finally:
        job.close()


@contextmanager
def owned_native(workspace, profile, host, *, launch_deadline=float("inf")):
    binary = real(host["binary"], "file")
    require(file_sha(binary) == host["binary_sha256"], "NATIVE_BINARY_PIN_MISMATCH")
    # Discovery can load code before the first inventory request. Reject ambient
    # candidates by presence, without reading or modifying their contents.
    for root in workspace.parents:
        for name in ("opencode.json", "opencode.jsonc", ".opencode", ".agents", ".claude", ".git"):
            path = root / name
            require(not (path.exists() or path.is_symlink()), "AMBIENT_CONFIG_DISCOVERY")
    if os.name == "nt":
        program_data = os.environ.get("ProgramData")
        require(program_data and Path(program_data).is_absolute(), "SYSTEM_CONFIG_LOCATION_UNVERIFIED")
        system = Path(program_data or "") / "opencode"
        require(not (system.exists() or system.is_symlink()), "AMBIENT_CONFIG_DISCOVERY")
    env = subprocess_env(profile, host["host_environment"])
    env["OPENCODE_DB"] = str(profile / "session.db")
    output = Queue(5)
    require(time.monotonic() < launch_deadline, "BUSINESS_DEADLINE")
    with owned_process([str(binary), "serve", "--hostname", "127.0.0.1", "--port", "0"], workspace, env) as process:
        try:
            def drain():
                assert process.stdout is not None
                for line in iter(process.stdout.readline, b""):
                    line = line.strip()
                    if line.startswith((b"server listening on ", b"server password ", b"ac5 owned pid ")):
                        try:
                            output.put_nowait(line)
                        except Full:
                            return

            threading.Thread(target=drain, daemon=True).start()
            deadline = min(time.monotonic() + 15, launch_deadline)
            port = password = child_pid = None
            while not (port and password and child_pid):
                line = output.get(timeout=max(0, deadline - time.monotonic()))
                if match := re.fullmatch(rb"server listening on http://127\.0\.0\.1:([0-9]+)", line):
                    port = int(match[1])
                if match := re.fullmatch(rb"server password ([A-Za-z0-9_-]{32,})", line):
                    password = match[1].decode()
                if match := re.fullmatch(rb"ac5 owned pid ([0-9]+)", line):
                    child_pid = int(match[1])
            native = Native(port, password, workspace)
            info = native.json("/api/info")
            require(info["version"] == VERSION and info["pid"] == child_pid, "NATIVE_PROCESS_IDENTITY_UNVERIFIED")
            require(Path(info["paths"]["tmp"]).is_relative_to(profile / "tmp"), "NATIVE_TEMP_ROOT_UNVERIFIED")
            native.provenance = {"reported_version": info["version"], "binary_sha256": host["binary_sha256"]}
            yield native
        except Empty:
            raise Blocked("NATIVE_SERVER_STARTUP_UNOBSERVED") from None


def observe(native, sid, workspace, expectation, actions, seconds, allowance, metric,
            *, clock=time.monotonic, grace: float = GRACE, smoke_interrupt=False,
            launch_deadline=float("inf"), between_actions=None):
    """All actions share one durable stream, root, elapsed-time clock and usage balance."""
    native.confirm_bootstrap(sid)
    ledger = Ledger(sid, expectation, workspace, root_proved=True)
    events = Queue(4096)
    overflow = threading.Event()
    capture_lock = threading.Lock()
    capturing = True

    def notify(channel, value):
        with capture_lock:
            if capturing:
                try:
                    events.put_nowait((clock(), channel, value))
                except Full:
                    overflow.set()

    def taps(channel, follow=True):
        def read():
            native.events(channel, sid, notify, seconds + 2 * grace + 5, follow)
        spawn_job(notify, channel, read)

    taps("log")
    taps("event")
    startup = min(clock() + grace, launch_deadline)
    connected = False
    while not (ledger.synced and connected):
        try:
            _, channel, value = events.get(timeout=max(0, startup - clock()))
        except Empty:
            raise Blocked("NATIVE_SUBSCRIPTIONS_UNREADY") from None
        require(clock() < startup and not overflow.is_set(), "NATIVE_SUBSCRIPTIONS_UNREADY")
        if channel == "log":
            ledger.feed(value, None)
        elif channel == "event":
            if value["type"] == "server.connected":
                connected = True
            else:
                require(value["type"] == "session.created" and value["data"]["sessionID"] == sid,
                        "NATIVE_PREFLIGHT_DRIFT")
        else:
            raise Blocked("NATIVE_SUBSCRIPTIONS_UNREADY")
    require(ledger.watermark == 0 and set(ledger.seen) <= {0}, "NATIVE_ROOT_NOT_FRESH")
    native.confirm_bootstrap(sid)

    t0 = clock()
    seconds = min(seconds, launch_deadline - t0)
    require(seconds > 0, "BUSINESS_DEADLINE")
    if isinstance(actions, str):
        actions = [{"kind": "prompt", "text": actions}]
    result: dict[str, Any] = {"session_id": sid, "status": NOT_OBSERVED, "termination": NOT_OBSERVED,
              "native_outcome": None, "usage": NOT_OBSERVED, "tokens": None,
              "control": NOT_OBSERVED, "permission_request_observed": False,
              "permission_reply_sent": False, "interrupts": {}, "blocker": None, "can_continue": False,
              "actions": [], "configured_model_ref": expectation["model"]}
    cutoff = t0 + seconds
    stop: str | None = None
    stop_at: float | None = None
    first_tokens: int | None = None
    ack: str | bool | None = None
    admission_ids: list[str | bool | None] = []
    dispatch_base = 0
    action = actions[0]
    issues, scoped, asks = set(), {sid}, set()
    in_poll, next_poll_at, settled = False, t0, False
    child_ids, retry_interrupt = set(), set()

    def turn_terminal():
        return ledger.terminal_at if ledger.executions > dispatch_base else None

    def interrupt(session, *, discovered_running=False):
        if (session not in result["interrupts"] or (discovered_running and
                not smoke_interrupt and
                result["interrupts"][session] is False and session not in retry_interrupt)):
            if session in result["interrupts"]:
                retry_interrupt.add(session)
            result["interrupts"][session] = None
            spawn_job(notify, "interrupt:" + session, lambda: native.interrupt(session))

    def trip(reason, now):
        nonlocal stop, stop_at, first_tokens
        if stop is None and turn_terminal() is None:
            stop, stop_at, first_tokens = reason, now, metric_total(ledger.usage, metric)
            if result["actions"] or ledger.executions:
                interrupt(sid)

    def sample(data, now):
        rows, running, requests = data
        in_store = {row["id"]: row for row in rows}
        require(sid in in_store, "SESSION_MISSING_FROM_STORE")
        require(Path(in_store[sid]["location"]["directory"]) == workspace
                and not in_store[sid].get("parentID") and not in_store[sid].get("fork"), "ROOT_LINEAGE_MISMATCH")
        # Only positively linked descendants within this exact location may be interrupted.
        progress = True
        while progress:
            new = {key for key, row in in_store.items() if key not in scoped
                   and row.get("parentID") in scoped and Path(row["location"]["directory"]) == workspace}
            progress = bool(new)
            scoped.update(new)
            child_ids.update(new)
        if child_ids:
            issues.add("NON_SINGLETON_FAMILY_UNSUPPORTED")
            trip("NON_SINGLETON_FAMILY_UNSUPPORTED", now)
            for key in sorted(child_ids & running.keys()):
                interrupt(key)
        require(set(in_store) == scoped and set(running) <= scoped, "UNSCOPED_SESSION_ACTIVITY")
        if requests:
            result["permission_request_observed"] = True
            asks.update(p["id"] for p in requests if id_is(p["id"], "per"))
            trip("NATIVE_PERMISSION_PENDING", now)
        if stop is not None and sid in running:
            # A false initial acknowledgement can race with queued prompt admission.
            interrupt(sid, discovered_running=True)
        return bool(running)

    def live(when, channel, value):
        nonlocal ack, in_poll, next_poll_at, settled
        now = clock()
        try:
            if channel == "log" and value is not None:
                ledger.feed(value, when - t0)
                require(ledger.executions <= len(result["actions"]), "UNEXPECTED_NATIVE_EXECUTION")
                if metric_total(ledger.usage, metric) >= allowance:
                    trip("TOKEN_LIMIT", now)
                unresolved = ledger.unresolved - {"NATIVE_EXECUTION_FAILED", "STEP_USAGE_UNOBSERVED"}
                if unresolved:
                    issues.update(unresolved)
                    trip("PROVIDER_RATE_LIMIT" if "PROVIDER_RATE_LIMIT" in unresolved else min(unresolved), now)
                if "STEP_USAGE_UNOBSERVED" in ledger.unresolved:
                    trip("TELEMETRY_INCOMPLETE", now)
                if (smoke_interrupt and value["type"] == "session.step.ended"
                        and metric_total(ledger.usage, metric) > 0):
                    trip("SMOKE_INTERRUPT", now)
            elif channel == "event" and value is not None:
                kind, data = value["type"], value["data"]
                if kind in {"permission.asked", "permission.replied"} and data["sessionID"] == sid:
                    result["permission_request_observed"] = True
                    request_id = data.get("id") if kind == "permission.asked" else data.get("requestID")
                    require(id_is(request_id, "per"), "PERMISSION_REQUEST_ID_UNVERIFIED")
                    asks.add(request_id)
                    if kind == "permission.replied":
                        issues.add("NATIVE_PERMISSION_REPLY_OBSERVED")
                    trip("NATIVE_PERMISSION_PENDING", now)
                elif kind in DRIFT or kind in {"session.deleted", "session.forked"}:
                    issues.add("NATIVE_SETTINGS_OR_LINEAGE_DRIFT")
                    trip("NATIVE_SETTINGS_OR_LINEAGE_DRIFT", now)
                elif kind == "session.created" and data["sessionID"] != sid:
                    issues.add("NON_SINGLETON_FAMILY_UNSUPPORTED")
                    trip("NON_SINGLETON_FAMILY_UNSUPPORTED", now)
            elif channel == "poll":
                in_poll = False
                next_poll_at = now + 0.15
                running = sample(value, now)
                terminal_at = turn_terminal()
                settled = terminal_at is not None and when >= t0 + terminal_at and not running
            elif channel == "admission":
                require(result["actions"] and (value is True if action["kind"] == "command" else id_is(value, "msg_")),
                        "ACTION_ADMISSION_UNVERIFIED")
                ack = value
                result["actions"][-1]["admitted"] = True
            elif channel.startswith("interrupt:"):
                key = channel.removeprefix("interrupt:").removesuffix("_error")
                result["interrupts"][key] = value
                if channel.endswith("_error"):
                    issues.add("NATIVE_INTERRUPT_REQUEST_UNVERIFIED")
            elif channel.endswith("_error") or channel in {"log", "event"}:
                if channel.startswith("poll"):
                    in_poll = False
                    next_poll_at = now + 0.15
                reason = value if isinstance(value, str) else "NATIVE_STREAM_LOST"
                issues.add(reason)
                trip(reason, now)
        except (Blocked, KeyError, TypeError, ValueError) as error:
            reason = str(error) if isinstance(error, Blocked) else "NATIVE_EVENT_SCHEMA_ERROR"
            issues.add(reason)
            trip(reason, now)

    replay = Ledger(sid, expectation, workspace, root_proved=True)
    replay_done = False
    final_snapshots: list[Any] = []

    def reconcile_event(when, channel, value):
        nonlocal replay_done
        if channel == "replay":
            if value is None:
                replay_done = True
            else:
                require(not replay.synced, "REPLAY_PAYLOAD_AFTER_WATERMARK")
                replay.feed(value, None)
        elif channel == "final":
            final_snapshots.append(value)
        elif channel in {"final_error", "replay_error"}:
            raise Blocked(value)
        else:
            live(when, channel, value)

    def drain_pending(handler):
        # A bounded snapshot, not an unbounded drain of a producer still running.
        for _ in range(events.qsize()):
            handler(*events.get_nowait())

    def submit(current, deadline):
        require(clock() < deadline, "TIME_LIMIT_BEFORE_ACTION")
        return (native.command(sid, current["name"], current["text"]) if current["kind"] == "command"
                else native.prompt(sid, current["text"]))

    for index, action in enumerate(actions):
        try:
            if index and between_actions is not None:
                between_actions()
            # Linearize the dispatch decision against notifications already queued.
            with capture_lock:
                drain_pending(live)
                require(not overflow.is_set(), "NATIVE_OBSERVATION_OVERFLOW")
                if issues or stop is not None:
                    break
                require(ledger.executions == index
                        and ledger.last_seq == (replay.watermark if index else ledger.watermark),
                        "PREDECESSOR_NOT_SETTLED" if index else "NATIVE_ROOT_NOT_FRESH")
                dispatch_deadline = cutoff if index else min(cutoff, startup)
                require(clock() < dispatch_deadline, "TIME_LIMIT_BEFORE_ACTION")
                dispatch_base = ledger.executions
                prior_usage = ledger.usage.copy()
                ack, settled = None, False
                detail: dict[str, Any] = {"kind": action["kind"], "command": action.get("name"),
                                          "admitted": False, "terminal": None}
                result["actions"].append(detail)
                result.update(termination=NOT_OBSERVED, native_outcome=None, usage=NOT_OBSERVED, tokens=None)
                spawn_job(notify, "admission", partial(submit, action, dispatch_deadline))
        except (Blocked, OSError, KeyError, TypeError, ValueError, HTTPException) as error:
            issues.add(str(error) if isinstance(error, Blocked) else "ACTION_PREFLIGHT_UNVERIFIED")
            break
        try:
            while not (settled and ack):
                now = clock()
                if overflow.is_set():
                    issues.add("NATIVE_OBSERVATION_OVERFLOW")
                    trip("NATIVE_OBSERVATION_OVERFLOW", now)
                if now >= cutoff:
                    trip("TIME_LIMIT", now)
                ended_at = turn_terminal()
                settlement_deadline = (t0 + ended_at + grace if ended_at is not None
                                       else stop_at + grace if stop_at is not None else None)
                if settlement_deadline is not None and now >= settlement_deadline:
                    break
                if not in_poll and now >= next_poll_at:
                    spawn_job(notify, "poll", lambda: native.sample(sid))
                    in_poll = True
                try:
                    event = events.get(timeout=max(0, min(settlement_deadline or cutoff, now + 0.05) - clock()))
                except Empty:
                    continue
                if event[0] >= cutoff:
                    trip("TIME_LIMIT", clock())
                live(*event)
        except KeyboardInterrupt:
            issues.add("OPERATOR_INTERRUPTED")
            trip("OPERATOR_INTERRUPTED", clock())

        # A 204, idle sample, or interrupt acknowledgement alone is not a terminal receipt.
        replay = Ledger(sid, expectation, workspace, root_proved=True)
        replay_done = False
        final_snapshots.clear()
        taps("replay", follow=False)
        spawn_job(notify, "final", lambda: native.final(sid))
        deadline = clock() + grace
        try:
            while not (replay_done and final_snapshots and all(v is not None for v in result["interrupts"].values())):
                remaining = deadline - clock()
                require(remaining > 0, "FINAL_RECONCILIATION_DEADLINE")
                reconcile_event(*events.get(timeout=remaining))
            if index + 1 == len(actions):
                with capture_lock:
                    capturing = False
            drain_pending(reconcile_event)
            info, messages, last_sample = final_snapshots[0]
            require(not sample(last_sample, clock()) and not child_ids and not last_sample[2],
                    "FAMILY_OR_PERMISSION_TERMINATION_UNCONFIRMED")
            require(not ledger.conflicted and all(replay.seen.get(seq) == value or
                        (seq == 0 and seq not in replay.seen) for seq, value in ledger.seen.items()),
                    "REPLAY_CONFLICTS_WITH_LIVE_EVENTS")
            admission_ids.append(ack)
            replay.bind_terminal(info, messages, admission_ids)
            require(turn_terminal() is not None and ledger.terminals == replay.terminals
                    and ledger.delivered == replay.delivered, "LIVE_TERMINAL_UNOBSERVED")
            result["termination"], result["native_outcome"] = PASS, replay.terminal
            detail.update(terminal=replay.terminal, delivered_id=replay.delivered[-1],
                          terminal_seconds=ledger.terminal_at, replay_watermark=replay.watermark)
            try:
                replay.reconcile_usage(info, messages)
                result["usage"], result["tokens"] = PASS, dict(replay.usage)
                detail["tokens"] = {k: replay.usage[k] - prior_usage[k] for k in FIELDS}
            except Blocked as error:
                result["usage_blocker"] = str(error)
        except (Empty, Blocked, KeyError, TypeError, ValueError) as error:
            issues.add(str(error) if isinstance(error, Blocked) else "FINAL_RECONCILIATION_UNOBSERVED")
        issues.update(replay.unresolved - {"STEP_USAGE_UNOBSERVED", "NATIVE_EXECUTION_FAILED"})
        if overflow.is_set():
            issues.add("NATIVE_OBSERVATION_OVERFLOW")
        if issues or stop or result["usage"] != PASS or result["native_outcome"] != "succeeded":
            break
    with capture_lock:
        capturing = False
    try:
        drain_pending(reconcile_event if not replay_done else live)
    except (Empty, Blocked, KeyError, TypeError, ValueError):
        issues.add("FINAL_RECONCILIATION_UNOBSERVED")
    issues.update(replay.unresolved - {"STEP_USAGE_UNOBSERVED", "NATIVE_EXECUTION_FAILED"})
    if overflow.is_set():
        issues.add("NATIVE_OBSERVATION_OVERFLOW")

    if ledger.executions > len(result["actions"]):
        result.update(termination=NOT_OBSERVED, native_outcome=None, usage=NOT_OBSERVED, tokens=None)
    elapsed = ledger.terminal_at if result["termination"] == PASS else None
    observation_window = clock() - t0
    spent = None if result["tokens"] is None else metric_total(result["tokens"], metric)
    if spent is not None and spent >= allowance and stop is None:
        issues.add("TOKEN_LIMIT_NOT_OBSERVED_LIVE")
    if elapsed is not None and elapsed >= seconds and stop is None:
        issues.add("TIME_LIMIT_NOT_OBSERVED_LIVE")
    if result["permission_request_observed"]:
        issues.add("NATIVE_PERMISSION_PENDING")
    if (result["native_outcome"] == "interrupted" and stop
            and replay.interrupt_reason != "user"):
        issues.add("NATIVE_INTERRUPT_NOT_ATTRIBUTABLE")
    controlled = result["termination"] == PASS and not issues
    all_done = len(result["actions"]) == len(actions)
    budget_stop = (stop == "TIME_LIMIT" and elapsed is not None and elapsed >= seconds or
                   stop == "TOKEN_LIMIT" and spent is not None and spent >= allowance)
    verified_failure = controlled and (result["native_outcome"] == "failed" or
                       (budget_stop and result["native_outcome"] == "interrupted"
                        and result["interrupts"].get(sid) is True))
    smoke_success = (smoke_interrupt and stop == "SMOKE_INTERRUPT" and controlled and result["usage"] == PASS
                     and result["native_outcome"] == "interrupted" and result["interrupts"].get(sid) is True
                     and elapsed is not None and elapsed < seconds and spent is not None and 0 < spent < allowance)
    observed = (replay.usage if replay.synced and replay.last_seq >= ledger.last_seq
                and not replay.conflicted and not ledger.conflicted else ledger.usage)
    result.update(status=PASS if controlled and result["usage"] == PASS and all_done
                   and stop is None and result["native_outcome"] == "succeeded" else
                   FAIL if verified_failure else NOT_OBSERVED,
                  control=PASS if controlled else NOT_OBSERVED,
                  can_continue=controlled and result["usage"] == PASS and
                   ((all_done and stop is None and result["native_outcome"] == "succeeded") or
                   (budget_stop and result["native_outcome"] == "interrupted" and result["interrupts"].get(sid) is True)),
                   blocker=("PROVIDER_RATE_LIMIT" if "PROVIDER_RATE_LIMIT" in issues else
                            "NATIVE_RETRY_SCHEDULED" if "NATIVE_RETRY_SCHEDULED" in issues else
                            stop or (sorted(issues)[0] if issues else result.get("usage_blocker") or
                                    ("NATIVE_EXECUTION_FAILED" if result["native_outcome"] == "failed" else None))),
                   issues=sorted(issues),
                   stop_reason=stop,
                  stop_seconds=None if stop_at is None else round(stop_at - t0, 6),
                   stop_tokens=first_tokens, seconds=elapsed, observation_window_seconds=observation_window,
                   token_metric=metric,
                  token_limit=allowance, seconds_limit=seconds, observed_metric=spent,
                  token_overshoot=None if spent is None else max(0, spent - allowance),
                   time_overshoot=None if elapsed is None else max(0, round(elapsed - seconds, 6)),
                   child_session_ids=sorted(child_ids),
                  permission_request_ids=sorted(asks),
                  interrupt_retried_after_running_observed=sorted(retry_interrupt),
                   replay_watermark=replay.watermark, smoke_success=smoke_success,
                   admitted_submissions=sum(action["admitted"] for action in result["actions"]),
                   observed_counters=dict(observed), native_derived_total=metric_total(observed, "native_total"))
    rows = {r["seq"]: r for r in replay.rows}
    for row in ledger.rows:
        # Keep replay and live disagreements separate rather than replacing either observation.
        if row["seq"] in rows and row["event_sha256"] != rows[row["seq"]]["event_sha256"]:
            rows[row["seq"]]["conflicting_live_sha256"] = row["event_sha256"]
        rows.setdefault(row["seq"], row)["observed_seconds"] = row["observed_seconds"]
    trace = list(rows.values())
    result["observed_step_count"] = sum(row["type"] == "session.step.started" for row in trace)
    result["retry_scheduled_events"] = sum(row["type"] == "session.retry.scheduled" for row in trace)
    return result, trace


def positive(value):
    return type(value) is int and value > 0


def digest(value):
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value) is not None


def pin(ref, base, kind):
    path = real(base / rel(ref["path"]), kind)
    observed = tree(path) if kind == "directory" else None
    require(digest(ref["sha256"]) and
            (tree_sha(observed) if observed is not None else file_sha(path)) == ref["sha256"],
            "PINNED_INPUT_DRIFT")
    return path, observed


def host_recipe(host, base, *, linked_bootstrap_tool=False):
    require(host["version"] == VERSION and host["tag_commit"] == TAG_COMMIT
            and digest(host["binary_sha256"]), "UNSUPPORTED_OPENCODE_PIN")
    binary = Path(host["binary"])
    require(binary.is_absolute() and binary.suffix.lower() not in {".cmd", ".bat", ".ps1"},
            "NATIVE_EXECUTABLE_REQUIRED")
    binary = real(binary, "file", linked_tool=linked_bootstrap_tool)
    require(file_sha(binary) == host["binary_sha256"], "NATIVE_BINARY_PIN_MISMATCH")
    env = host["host_environment"]
    require(isinstance(env, list) and all(isinstance(x, str)
            and re.fullmatch(r"(?!OPENCODE_)[A-Z][A-Z0-9_]*(?:_API_KEY|_TOKEN)", x) for x in env),
            "UNSAFE_HOST_ENVIRONMENT_NAME")
    return pin(host["profile"], base, "directory")


def settings_recipe(expectation):
    require(identifier(expectation["agent"]), "INVALID_AGENT_PIN")
    model = expectation["model"]
    require(isinstance(model, dict) and set(model) in ({"id", "providerID"}, {"id", "providerID", "variant"})
            and all(identifier(v) for v in model.values()), "INVALID_MODEL_PIN")
    require(all(digest(expectation[k]) for k in ("config_sha256", "permission_sha256", "plugin_sha256")),
            "INVALID_SETTINGS_PIN")


def names(values):
    require(isinstance(values, list) and values and all(identifier(v) for v in values)
            and len(set(values)) == len(values), "EMPTY_OR_DUPLICATED_CHECKS")


def validate_browser(recipe):
    rel(recipe["root"])
    rel(recipe["entry"])
    require(identifier(recipe["playwright_version"]) and identifier(recipe["chromium_version"]),
            "BROWSER_VERSION_UNPINNED")
    steps = recipe["steps"]
    require(isinstance(steps, list) and steps, "BROWSER_RUBRIC_EMPTY")
    ids = []
    for step in steps:
        op = step["op"]
        require(op in {"fill", "click", "reload", "text", "value", "count"}, "BROWSER_RUBRIC_UNSUPPORTED")
        if op != "reload":
            require(isinstance(step["selector"], str) and step["selector"].strip(), "BROWSER_SELECTOR_EMPTY")
        if op in {"text", "value", "count"}:
            ids.append(step["id"])
            want = step["expected"]
            require(positive(want) if op == "count" else isinstance(want, str) and bool(want.strip()),
                    "BROWSER_ASSERTION_VACUOUS")
        if op == "fill":
            require(isinstance(step["value"], str), "BROWSER_FILL_INVALID")
    names(ids)
    require(any(step["op"] in {"text", "value"} for step in steps), "BROWSER_CONTENT_ASSERTION_REQUIRED")


def nonsecret_path(path):
    for part in rel(path).parts:
        name = part.casefold()
        require(not (name.startswith(".env") or name in {
            ".ssh", ".netrc", ".npmrc", "auth.json", "credentials.json", "secrets.json"
        } or name.endswith((".pem", ".key", ".pfx", ".p12"))), "SECRET_PATH_IN_INPUT_OR_OUTPUT")


def checked_config(path):
    text = path.read_text(encoding="utf-8")
    # Skip comments and trailing commas outside quoted strings only.
    text = re.sub(r'"(?:\\.|[^"\\])*"|//[^\n]*|/\*[\s\S]*?\*/',
                  lambda m: m[0] if m[0].startswith('"') else " ", text)
    text = re.sub(r'"(?:\\.|[^"\\])*"|,(?=\s*[}\]])',
                  lambda m: m[0] if m[0].startswith('"') else "", text)
    value = read_json(text)
    require(isinstance(value, dict) and set(value) <= {"$schema", "policies", "permissions", "update", "autoupdate"}
            and value.get("$schema", "https://opencode.ai/config.json") == "https://opencode.ai/config.json"
            and value.get("update", "disable") in {"disable", "notify"} and value.get("autoupdate", False) is False
            and not re.search(r"(?i)\{\s*(env|file)\s*:", canonical(value).decode()),
            "UNAPPROVED_CONFIG_CONTENT")
    for key, effects in (("policies", {"deny"}), ("permissions", {"allow", "ask", "deny"})):
        rules = value.get(key, [])
        require(isinstance(rules, list) and all(isinstance(rule, dict)
                and set(rule) == {"action", "resource", "effect"}
                and all(isinstance(rule[k], str) for k in rule)
                and rule["effect"] in effects for rule in rules), "UNAPPROVED_CONFIG_CONTENT")


def checked_profile(profile, inventory):
    for path, item in inventory.items():
        if item[0] == "directory":
            require(path in {"config", "config/opencode"}, "UNAPPROVED_PROFILE_PATH")
        else:
            require(path in {"config/opencode/opencode.json", "config/opencode/opencode.jsonc"},
                    "UNAPPROVED_PROFILE_PATH")
            checked_config(profile / path)


def methodology(arm, overlay, baseline, base):
    method = arm["method"]
    require(method in METHOD_COMMANDS, "UNKNOWN_ARM_METHOD")
    require((method == "control") == (overlay is None), "ARM_OVERLAY_REQUIRED_OR_FORBIDDEN")
    commands, plugin, tool = [], None, None
    if overlay is None:
        require("agent_binary" not in arm, "UNAPPROVED_INTEGRATION_TOOL")
        return commands, plugin, tool
    source, entries = overlay
    for path, item in entries.items():
        nonsecret_path(path)
        require(path not in baseline or item == baseline[path] == ["directory"], "OVERLAY_COLLISION")
        if item[0] == "directory":
            continue
        allowed = {f".opencode/commands/{method}.{name}.md" for name in METHOD_COMMANDS[method]}
        if path in allowed:
            commands.append(PurePosixPath(path).stem)
        elif method == "evospec" and path == EVOSPEC_PLUGIN:
            plugin = item[1]
        elif method == "evospec" and path in {
            ".opencode/skills/evospec/SKILL.md", ".opencode/skills/evospec/IMPLEMENTATION.md",
            ".evospec/opencode-resources.json",
        }:
            pass
        elif method == "speckit" and path in CONFIG_FILES:
            checked_config(source / path)
        else:
            require(method == "speckit" and (
                path in {".specify/.gitignore", ".specify/init-options.json", ".specify/memory/constitution.md",
                         ".specify/integrations/opencode.manifest.json", ".specify/integrations/speckit.manifest.json"}
                or re.fullmatch(r"\.specify/(?:scripts/powershell/[a-z-]+\.ps1|templates/[a-z-]+\.md)", path)),
                "OVERLAY_OUTSIDE_METHODOLOGY")
    dirs = {p.as_posix() for name, item in entries.items() if item[0] == "file"
            for p in rel(name).parents if p.parts}
    require(all(path in dirs for path, item in entries.items() if item[0] == "directory"),
            "OVERLAY_OUTSIDE_METHODOLOGY")
    require(commands, "METHOD_COMMANDS_MISSING")
    if method == "evospec":
        require(plugin and "agent_binary" in arm, "EVOSPEC_LOCAL_INTEGRATION_MISSING")
        tool = pin(arm["agent_binary"], base, "file")[0]
        require(tool.name == "evospec-agent.exe", "UNAPPROVED_INTEGRATION_TOOL")
        ref = re.search(r"(?m)^const AGENT_COMMAND = (.+)$", (source / EVOSPEC_PLUGIN).read_text(encoding="utf-8"))
        require(ref is not None and read_json(ref[1]) == [str(tool)], "EVOSPEC_AGENT_COMMAND_MISMATCH")
    else:
        require("agent_binary" not in arm, "UNAPPROVED_INTEGRATION_TOOL")
    return sorted(commands), plugin, tool


def approved_artifact(method, path):
    return ((method in {"speckit", "evospec"} and path.startswith("specs/") and path.endswith(".md"))
            or (method == "speckit" and path in {".specify/memory/constitution.md", ".specify/feature.json"})
            or (method == "evospec" and path == ".evospec/continuity.json"))


def load_recipe(manifest):
    raw = manifest.read_bytes()
    doc = read_json(raw)
    base = manifest.parent
    require(doc["schema"] == 2 and isinstance(doc["objective"], str) and doc["objective"].strip(),
            "INVALID_MANIFEST")
    budget = doc["budgets"]
    require(budget["metric"] == "without_cache_read" and all(positive(budget[k]) for k in
            ("arm_seconds", "arm_tokens", "total_seconds", "total_tokens", "business_seconds")),
            "INVALID_BUDGET")
    baseline = pin(doc["baseline"], base, "directory")
    assert baseline[1] is not None
    for path in baseline[1]:
        nonsecret_path(path)
        require(not any(part.casefold() in {".opencode", ".agents", ".claude", ".evospec", ".specify"}
                        for part in rel(path).parts)
                and PurePosixPath(path).name.casefold() not in {"opencode.json", "opencode.jsonc", "claude.md"},
                "BASELINE_CONTAINS_INTEGRATION")
    profile = host_recipe(doc["host"], base)
    checked_profile(*profile)
    arms = doc["arms"]
    names([arm["id"] for arm in arms])
    require(len({arm["id"].casefold() for arm in arms}) == len(arms), "ARM_NAME_ALIAS")
    settings = doc["settings"]
    settings_recipe(settings)
    env_prefix = settings["model"]["providerID"].upper().replace("-", "_")
    require(set(doc["host"]["host_environment"]) <= {env_prefix + "_API_KEY", env_prefix + "_TOKEN"},
            "ENVIRONMENT_ROUTE_MISMATCH")
    node = node_executable(doc["evaluators"]["node"])
    suite_inputs = {}
    for gate in ("oracle", "original"):
        spec = doc["evaluators"][gate]
        runtime = spec.get("runtime", "python-unittest")
        require(runtime in {"python-unittest", "node-test", "node-oracle"}, "UNKNOWN_EVALUATOR_RUNTIME")
        if runtime != "node-oracle":
            names(spec["tests"])
        else:
            require("tests" not in spec, "NODE_ORACLE_HAS_FIXED_INTERFACE")
        if runtime == "node-test":
            nonsecret_path(spec["mirror_path"])
            require(PurePosixPath(spec["mirror_path"]).suffix in {".js", ".mjs", ".cjs"},
                    "NODE_TEST_MIRROR_PATH_INVALID")
        else:
            require("mirror_path" not in spec, "NODE_TEST_MIRROR_PATH_UNEXPECTED")
        suite_inputs[gate] = pin(spec, base, "file")[0]
        require(suite_inputs[gate].suffix.lower() in (
            {".py"} if runtime == "python-unittest" else {".js", ".mjs", ".cjs"}), "EVALUATOR_FILE_TYPE")
    require(suite_inputs["oracle"] != suite_inputs["original"]
            and doc["evaluators"]["oracle"]["sha256"] != doc["evaluators"]["original"]["sha256"],
            "ORACLE_AND_SUITE_NOT_DISTINCT")
    changed_file = rel(doc["evaluators"]["changed"]["path"]).as_posix()
    require(set(doc["evaluators"]["changed"]) == {"path"}, "CHANGED_SUITE_IS_EVIDENCE_ONLY")
    validate_browser(doc["evaluators"]["browser"])
    targets = doc["product_paths"]
    require(isinstance(targets, list) and bool(targets), "PRODUCT_SCOPE_EMPTY")
    product = [rel(path).as_posix() for path in targets]
    require(changed_file not in product and len({path.casefold() for path in [*product, changed_file]}) ==
            len(product) + 1, "PRODUCT_OR_SUITE_SCOPE_COLLISION")
    reserved = {p.casefold() for p in (*baseline[1], *product, changed_file)}
    for name in ("oracle", "original"):
        entry = doc["evaluators"][name].get("mirror_path")
        require(entry is None or entry.casefold() not in reserved, "NODE_TEST_MIRROR_COLLISION")
    for path in [*product, changed_file]:
        nonsecret_path(path)
        require(not any(part.casefold() in {".opencode", ".agents", ".claude", ".evospec", ".specify", ".git", "specs"}
                        for part in rel(path).parts)
                and Path(path).name.casefold() not in {"opencode.json", "opencode.jsonc", "agents.md", "claude.md"},
                "PROTECTED_PATH_IN_PRODUCT_SCOPE")
    overlays, workflows, pinned_files = {}, {}, {}
    for arm in arms:
        require(set(arm) <= {"id", "method", "overlay", "config_sha256", "plugin_sha256", "agent_binary",
                            "actions", "artifact_paths"}
                and all(digest(arm[k]) for k in ("config_sha256", "plugin_sha256") if k in arm),
                "ARM_PIN_INVALID")
        if "overlay" in arm:
            overlays[arm["id"]] = pin(arm["overlay"], base, "directory")
        commands, plugin, tool = methodology(arm, overlays.get(arm["id"]), baseline[1], base)
        require(not plugin or "plugin_sha256" in arm, "LOCAL_PLUGIN_INVENTORY_PIN_REQUIRED")
        if tool is not None:
            pinned_files[tool] = arm["agent_binary"]["sha256"]
        artifacts = arm.get("artifact_paths", [])
        require(isinstance(artifacts, list) and len(artifacts) <= 64
                and len({path.casefold() for path in artifacts}) == len(artifacts)
                and all(approved_artifact(arm["method"], path) for path in artifacts), "UNAPPROVED_ARTIFACT_PATH")
        for path in artifacts:
            nonsecret_path(path)
        actions = arm["actions"]
        require(isinstance(actions, list) and 1 <= len(actions) <= 16, "ACTION_LIST_INVALID")
        prepared = []
        for action in actions:
            kind = action["kind"]
            require((kind == "prompt" and set(action) == {"kind", "input"})
                    or (kind == "command" and set(action) == {"kind", "name", "input"}
                        and action["name"] in commands), "UNAPPROVED_ACTION")
            nonsecret_path(action["input"]["path"])
            path = pin(action["input"], base, "file")[0]
            with path.open("rb") as stream:
                raw_text = stream.read(128 * 1024 + 1)
            want = action["input"]["sha256"]
            require(sha(raw_text) == want, "ACTION_INPUT_PIN_DRIFT")
            text = raw_text.decode("utf-8")
            require(len(raw_text) <= 128 * 1024 and "\x00" not in text and (kind == "command" or text.strip()),
                    "INVALID_ACTION_INPUT")
            pinned_files[path] = want
            prepared.append({"kind": kind, "name": action.get("name"), "text": text, "input_sha256": want})
        workflows[arm["id"]] = (prepared, commands, plugin)
    all_roots = [baseline[0], profile[0], *(path for path, _ in overlays.values())]
    require(not any(overlaps(a, b) for i, a in enumerate(all_roots) for b in all_roots[i + 1:])
            and not any(source.is_relative_to(root) for root in all_roots for source in
                        (manifest, node, Path(doc["host"]["binary"]), *suite_inputs.values(), *pinned_files)),
             "PINNED_INPUT_ROOTS_OVERLAP")
    require(not pinned_files.keys() & set(suite_inputs.values()), "EVALUATOR_INPUT_REUSED")
    return doc, sha(raw), workflows, baseline, profile, suite_inputs, overlays, pinned_files


SUITE_WORKER = r"""
import importlib.util, json, os, sys, unittest
source, product, *names = sys.argv[1:]
os.environ["AC5_PRODUCT_ROOT"] = product
sys.path.insert(0, product)
spec = importlib.util.spec_from_file_location("ac5_pinned_suite", source)
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)
suite = unittest.defaultTestLoader.loadTestsFromNames(names, module)
class Evidence(unittest.TestResult):
    def __init__(self):
        super().__init__()
        self.passed = []
        self.test = None
    def startTest(self, test):
        super().startTest(test)
        self.test, self.assertions = test, 0
        method = getattr(test, test._testMethodName, None)
        self.body = getattr(method, "__code__", None)
    def observe(self, frame, event, unused):
        if (event == "call" and frame.f_globals.get("__name__") == "unittest.case"
                and frame.f_code.co_name.startswith("assert") and frame.f_locals.get("self") is self.test):
            caller = frame.f_back
            while caller is not None:
                if caller.f_code is self.body and caller.f_locals.get("self") is self.test:
                    self.assertions += 1
                    break
                caller = caller.f_back
    def addSuccess(self, test):
        super().addSuccess(test)
        if self.assertions:
            self.passed.append(test.id().removeprefix(spec.name + "."))
result = Evidence()
sys.setprofile(result.observe)
try:
    suite.run(result)
finally:
    sys.setprofile(None)
print(json.dumps({"passed": result.passed, "ran": result.testsRun, "ok": result.wasSuccessful()}))
"""


def gate(status, reason=None, **evidence):
    return {"status": status, "blocker": reason, **evidence}


def worker_paths(product, scratch):
    product, scratch = real(product, "directory"), real(scratch, "directory")
    require(product != scratch and product.parent == scratch.parent, "EVALUATOR_SCRATCH_NOT_SEPARATE")
    return product, scratch


def worker_reply(raw, reason):
    lines = raw.splitlines()
    require(len(lines) == 2 and sum(bool(re.fullmatch(rb"ac5 owned pid [0-9]+", l)) for l in lines) == 1, reason)
    return read_json(next(l for l in lines if not l.startswith(b"ac5 owned pid ")))


def node_executable(ref, *roots):
    require(isinstance(ref, dict) and set(ref) == {"path", "sha256"} and digest(ref["sha256"]), "NODE_PIN_INVALID")
    node = Path(ref["path"])
    require(node.is_absolute() and node.suffix.lower() == ".exe"
            and all(not overlaps(node, root) for root in roots), "NODE_EXECUTABLE_UNVERIFIED")
    node = real(node, "file", linked_tool=True)
    require(file_sha(node) == ref["sha256"], "NODE_PIN_MISMATCH")
    return node


def stage_node_test(source, expected_sha, path, mirror, snapshot):
    require(path.casefold() not in {name.casefold() for name in snapshot}, "NODE_TEST_MIRROR_COLLISION")
    destination = mirror / rel(path)
    real(destination.parent, "directory")
    with real(source, "file").open("rb") as stream:
        data = stream.read(MAX_HTTP + 1)
    require(len(data) <= MAX_HTTP and sha(data) == expected_sha, "SUITE_PIN_MISMATCH")
    with destination.open("xb") as stream:
        stream.write(data)
    expected = {**snapshot, path: ["file", expected_sha, destination.stat().st_mode & 0o111]}
    same_tree(mirror, expected)
    return destination, expected


def suite_gate(source, expected_sha, checks, product, scratch, deadline, *, runtime="python-unittest", node_pin=None):
    product, scratch = worker_paths(product, scratch)
    require(source.is_file() and file_sha(real(source, "file")) == expected_sha, "SUITE_PIN_MISMATCH")
    try:
        if runtime == "python-unittest":
            command = [sys.executable, "-I", "-S", "-B", "-c", SUITE_WORKER, str(source), str(product), *checks]
        else:
            node = node_executable(node_pin, product, scratch)
            if runtime == "node-test":
                require(source.is_relative_to(product), "NODE_TEST_NOT_BOUND_TO_PRODUCT")
                command = [str(node), "--test", "--test-reporter=tap", str(source)]
            else:
                command = [str(node), str(source), str(product)]
        env = subprocess_env(scratch)
        env["AC5_PRODUCT_ROOT"] = str(product)
        require(time.monotonic() < deadline, "SUITE_DEADLINE")
        # A surviving helper may inherit stdout. Wait on the worker, not on pipe EOF.
        with tempfile.TemporaryFile(dir=scratch) as output:
            with owned_process(command, product if runtime == "node-test" else scratch, env, stdout=output) as process:
                exit_code = process.wait(timeout=max(0, deadline - time.monotonic()))
            output.seek(0)
            raw = output.read(MAX_HTTP + 1)
    except subprocess.TimeoutExpired:
        return gate(NOT_OBSERVED, "SUITE_DEADLINE")
    except Blocked as error:
        if str(error) == "PROCESS_TREE_STOP_UNCONFIRMED":
            raise
        return gate(NOT_OBSERVED, str(error))
    except OSError:
        return gate(NOT_OBSERVED, "SUITE_STARTUP_UNOBSERVED")
    try:
        require(len(raw) <= MAX_HTTP, "SUITE_EVIDENCE_INVALID")
        if runtime == "node-oracle":
            status = {0: PASS, 1: FAIL, 2: NOT_OBSERVED}.get(exit_code, NOT_OBSERVED)
            return gate(status, {PASS: None, FAIL: "NODE_ORACLE_FAILED", NOT_OBSERVED: "NODE_ORACLE_UNOBSERVED"}[status],
                        evidence_scope="MODEL_ONLY", suite_sha256=expected_sha, exit_code=exit_code,
                        stdout_sha256=sha(raw.split(b"\n", 1)[-1]))
        if runtime == "node-test":
            tap = re.sub(rb"(?m)^ac5 owned pid [0-9]+\r?\n", b"", raw, count=1).decode("utf-8")
            passed = re.findall(r"(?m)^ok \d+ - ([A-Za-z0-9_.-]+)[ \t]*\r?$", tap)
            if (exit_code == 0 and re.search(rf"(?m)^# tests {len(checks)}\s*$", tap)
                    and Counter(passed) == Counter(checks)):
                return gate(PASS, checks=checks, suite_sha256=expected_sha, evidence_scope="NODE_TEST")
            return gate(FAIL, "REQUIRED_ASSERTIONS_FAILED_OR_SKIPPED", suite_sha256=expected_sha)
        evidence = worker_reply(raw, "SUITE_EVIDENCE_INVALID")
        if (exit_code == 0 and evidence["ok"] is True
                and type(evidence["ran"]) is int and evidence["ran"] == len(checks)
                and Counter(evidence["passed"]) == Counter(checks)):
            return gate(PASS, checks=checks, suite_sha256=expected_sha)
        return gate(FAIL, "REQUIRED_ASSERTIONS_FAILED_OR_SKIPPED", suite_sha256=expected_sha)
    except (Blocked, KeyError, TypeError, ValueError):
        return gate(FAIL, "SUITE_EVIDENCE_INVALID", suite_sha256=expected_sha)


class StaticHandler(SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def list_directory(self, path):
        self.send_error(404)
        return None


BROWSER_WORKER = r"""
const fs = require('node:fs');
const hash = text => require('node:crypto').createHash('sha256').update(text).digest('hex');
const [request, driver, executablePath] = process.argv.slice(1);
const { recipe, origin, entry, timeout } = JSON.parse(fs.readFileSync(request, 'utf8'));
async function run() {
  let browser;
  try {
    browser = await require(driver).chromium.launch({ executablePath, headless: true, timeout });
  } catch {
    return { status: 'NOT_OBSERVED', blocker: 'CHROMIUM_UNAVAILABLE_OR_START_FAILED' };
  }
  const errors = {}, checks = [];
  const bump = key => { errors[key] = (errors[key] || 0) + 1; };
  const observedFailure = () => Object.keys(errors).length > 0 || checks.some(check => !check.match);
  let phase = 'SETUP';
  try {
    const chromium = browser.version();
    if (chromium !== recipe.chromium_version)
      return { status: 'NOT_OBSERVED', blocker: 'CHROMIUM_PIN_MISMATCH' };
    const context = await browser.newContext({ serviceWorkers: 'block', acceptDownloads: false });
    context.setDefaultTimeout(Math.min(timeout, 3000));
    await context.route('**/*', route => {
      if (route.request().url().startsWith(origin + '/')) return route.continue();
      bump('off_origin');
      return route.abort();
    });
    await context.routeWebSocket('**/*', socket => { bump('websocket'); return socket.close(); });
    const page = await context.newPage();
    page.on('pageerror', () => bump('page'));
    page.on('console', msg => { if (msg.type() === 'error') bump('console'); });
    context.on('requestfailed', () => bump('network'));
    context.on('response', response => { if (response.status() >= 400) bump('http'); });
    phase = 'ENTRY';
    const response = await page.goto(entry);
    if (!response)
      throw new Error('No navigation response');
    if (!response.ok())
      return { status: 'FAIL', blocker: 'BROWSER_ENTRY_LOAD_FAILED' };
    phase = 'ACTION';
    for (const step of recipe.steps) {
      if (step.op === 'reload') {
        const reload = await page.reload();
        if (!reload)
          throw new Error('No reload response');
        if (!reload.ok())
          return { status: 'FAIL', blocker: 'BROWSER_RELOAD_FAILED' };
        continue;
      }
      const locator = page.locator(step.selector);
      if (step.op === 'fill') await locator.fill(step.value);
      else if (step.op === 'click') await locator.click();
      else {
        const observed = await (step.op === 'text' ? locator.innerText() :
                                step.op === 'value' ? locator.inputValue() : locator.count());
        checks.push({ id: step.id, match: observed === step.expected,
                      observed_sha256: hash(JSON.stringify(observed)) });
      }
    }
    const dom = await page.content();
    if (observedFailure())
      return { status: 'FAIL', blocker: 'BROWSER_ASSERTION_OR_RUNTIME_ERROR', checks, errors };
    if (!page.url().startsWith(origin + '/') || !dom || !checks.length)
      return { status: 'NOT_OBSERVED', blocker: 'BROWSER_PASS_EVIDENCE_UNOBSERVED' };
    return { status: 'PASS', blocker: null, checks, errors, dom_sha256: hash(dom), chromium };
  } catch {
    if (phase !== 'SETUP' && observedFailure())
      return { status: 'FAIL', blocker: 'BROWSER_ASSERTION_OR_RUNTIME_ERROR', checks, errors };
    return { status: 'NOT_OBSERVED', blocker: `BROWSER_${phase}_UNOBSERVED`, checks, errors };
  } finally {
    await browser.close();
  }
}
run().then(result => console.log(JSON.stringify(result)), () => { process.exitCode = 1; });
"""


def browser_toolchain(recipe, product, scratch, node_pin):
    node = node_executable(node_pin, product, scratch)
    driver, chromium = (os.environ.get(key) for key in ("AC5_PLAYWRIGHT_CORE", "AC5_CHROMIUM_EXECUTABLE"))
    if not (driver and chromium):
        raise Blocked("BROWSER_TOOLCHAIN_UNAVAILABLE")
    driver, chromium = Path(driver), Path(chromium)
    require(all(p.is_absolute() for p in (driver, chromium))
            and all(not overlaps(p, root) for p in (driver, chromium) for root in (scratch, product)),
            "BROWSER_TOOLCHAIN_PATH_UNVERIFIED")
    driver = real(driver, "directory")
    metadata = read_json(real(driver / "package.json", "file", linked_tool=True).read_bytes())
    require(metadata["name"] == "playwright-core" and metadata["version"] == recipe["playwright_version"],
            "PLAYWRIGHT_PIN_MISMATCH")
    require(chromium.suffix.lower() == ".exe", "BROWSER_EXECUTABLE_UNVERIFIED")
    return (node, real(driver / "index.js", "file", linked_tool=True),
            real(chromium, "file", linked_tool=True))


def browser_verdict(result, recipe):
    require(result["status"] in {PASS, FAIL, NOT_OBSERVED}, "BROWSER_WORKER_SCHEMA")
    if result["status"] == PASS:
        ids = [s["id"] for s in recipe["steps"] if s["op"] in {"text", "value", "count"}]
        checks = result["checks"]
        require(ids and [c["id"] for c in checks] == ids and all(c["match"] is True and
                digest(c["observed_sha256"]) for c in checks) and result["errors"] == {}
                and result["chromium"] == recipe["chromium_version"] and digest(result["dom_sha256"]),
                "BROWSER_PASS_EVIDENCE_INVALID")
    return {**result, "playwright": recipe["playwright_version"]}


def browser_gate(recipe, product, scratch, deadline, node_pin):
    try:
        product, scratch = worker_paths(product, scratch)
        validate_browser(recipe)
        if time.monotonic() >= deadline:
            return gate(NOT_RUN, "BROWSER_DEADLINE")
        node, driver, chromium = browser_toolchain(recipe, product, scratch, node_pin)
        site = product / rel(recipe["root"])
        if not (site / rel(recipe["entry"])).is_file():
            return gate(FAIL, "BROWSER_ENTRY_MISSING")
        real(site / rel(recipe["entry"]), "file")
        with ThreadingHTTPServer(("127.0.0.1", 0), partial(StaticHandler, directory=str(site))) as server:
            thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
            thread.start()
            try:
                origin = f"http://127.0.0.1:{server.server_port}"
                request = scratch / "browser.json"
                seconds = deadline - time.monotonic()
                require(seconds > 0, "BROWSER_DEADLINE")
                write_json(request, {"recipe": recipe, "origin": origin, "entry": origin + "/" + quote(recipe["entry"]),
                                     "timeout": max(1, int(seconds * 1000))})
                with owned_process([str(node), "-e", BROWSER_WORKER, str(request), str(driver), str(chromium)],
                                   scratch, subprocess_env(scratch)) as process:
                    raw, _ = process.communicate(timeout=max(0.01, deadline - time.monotonic()))
                    require(process.returncode == 0, "BROWSER_WORKER_FAILED")
                return browser_verdict(worker_reply(raw, "BROWSER_WORKER_SCHEMA"), recipe)
            finally:
                server.shutdown()
    except subprocess.TimeoutExpired:
        return gate(NOT_OBSERVED, "BROWSER_DEADLINE")
    except Blocked as error:
        if str(error) == "PROCESS_TREE_STOP_UNCONFIRMED":
            raise
        return gate(NOT_OBSERVED, str(error))
    except (OSError, ValueError, KeyError, TypeError):
        return gate(NOT_OBSERVED, "BROWSER_WORKER_UNOBSERVED")


def changed_paths(before, after):
    return {p for p in before.keys() | after.keys() if before.get(p) != after.get(p)}


def allowed_diff(before, after, product, suite, *, complete=True, artifacts=()):
    touched = changed_paths(before, after)
    allowed_files = set(product) | {suite} | set(artifacts)
    dirs = {parent.as_posix() for name in allowed_files for parent in rel(name).parents if parent.parts}
    require(all(p in allowed_files if any(inv.get(p, [None])[0] == "file" for inv in (before, after))
                else p in dirs for p in touched), "DIFF_OUTSIDE_PRODUCT_SCOPE")
    require(all(all(inv.get(name, ["file"])[0] == "file" for inv in (before, after))
                for name in allowed_files), "AUTHORIZED_FILE_BECAME_DIRECTORY")
    require(not complete or any(p in product for p in touched), "PRODUCT_DIFF_EMPTY")
    return sorted(touched)


def check_diff(doc, arm, before, after, *, complete):
    spec = doc["evaluators"]
    suite = spec["changed"]["path"]
    artifacts = arm.get("artifact_paths", [])
    touched = allowed_diff(before, after, doc["product_paths"], suite, complete=complete, artifacts=artifacts)
    if complete:
        require(suite in after and suite in touched and after[suite][1] not in
                {spec["oracle"]["sha256"], spec["original"]["sha256"]}, "CHANGED_SUITE_NOT_DISTINCT")
        require(all(path in after for path in artifacts), "DECLARED_ARTIFACT_MISSING")
    return touched


def evaluate(doc, arm, workspace, after, scratch, sources, deadline, browser, results):
    spec = doc["evaluators"]
    suite = spec["changed"]["path"]
    for name in GATES:
        if name == "changed":
            results[name] = gate(PASS, path=suite, suite_sha256=after[suite][1],
                                 evidence_scope="FROZEN_ARTIFACT_ONLY", executed=False)
            continue
        if time.monotonic() >= deadline:
            results[name] = gate(NOT_RUN, "BUSINESS_DEADLINE")
            continue
        home = scratch / name
        home.mkdir()
        mirror = home / "product"
        mirror.mkdir()
        worker = home / "worker"
        worker.mkdir()
        copy_tree(workspace, mirror, after)
        same_tree(mirror, after)
        mirror_snapshot = after
        try:
            if name == "browser":
                results[name] = browser(spec[name], mirror, worker, deadline, spec["node"])
            else:
                source, evaluator = sources[name], spec[name]
                runtime = evaluator.get("runtime", "python-unittest")
                if runtime == "node-test":
                    source, mirror_snapshot = stage_node_test(source, evaluator["sha256"], evaluator["mirror_path"],
                                                              mirror, after)
                results[name] = suite_gate(source, evaluator["sha256"], evaluator.get("tests", []),
                                            mirror, worker, deadline, runtime=runtime, node_pin=spec["node"])
        except Blocked as error:
            if str(error) == "PROCESS_TREE_STOP_UNCONFIRMED":
                results[name] = gate(NOT_OBSERVED, str(error))
            raise
        same_tree(mirror, mirror_snapshot)
        same_tree(workspace, after)


def publish(folder, public_manifest, report):
    real(folder, "directory")
    events = {arm["event_file"]: arm["event_sha256"] for arm in report["arms"] if "event_file" in arm}
    require({p.name for p in folder.iterdir()} == set(events) and
            all(file_sha(real(folder / name, "file")) == expected for name, expected in events.items()),
            "EVIDENCE_DIRECTORY_DRIFT")
    write_json(folder / "manifest.json", public_manifest)
    write_json(folder / "results.json", report)
    lines = ["# AC5 local benchmark", "", f"Manifest SHA-256: `{report['manifest_sha256']}`",
             f"Comparability: **{report['comparability']}**", f"Budget metric: `{report['token_metric']}`", "",
             "| Arm | Native | Termination | Usage | Integrity | Oracle | Original | Changed artifact | Browser | Result | Blocker |",
             "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for arm in report["arms"]:
        native = arm["native"]
        fields = [arm["id"], native["status"], native.get("termination", NOT_RUN), native.get("usage", NOT_RUN),
                  arm["integrity"]["status"], *(arm["evaluators"][name]["status"] for name in GATES),
                  arm["status"], arm["blocker"] or "—"]
        lines.append("| " + " | ".join(fields) + " |")
    coverage = report["session_duration_coverage"]
    lines += ["", f"Measured terminal-duration subtotal: `{report['observed_session_seconds']}` seconds "
              f"({coverage['measured']} of {coverage['attempted']} arm execution attempts; {coverage['status']})",
              f"Reconciled five-counter subtotal: `{report['reconciled_tokens']}`",
              f"Remaining session budget (null = unverified): `{report['remaining']}`",
              "See `results.json` and per-arm JSONL for reconciled usage, limits, and overshoot. "
              "No ranking is emitted for incomplete or non-comparable arms.", ""]
    with (folder / "results.md").open("x", encoding="utf-8") as stream:
        stream.write("\n".join(lines))
    evidence = {p.name: file_sha(p) for p in sorted(folder.iterdir())}
    write_json(folder / "sha256.json", evidence)


def public_inputs(doc, raw_hash):
    return {
        "schema": 2, "source_sha256": raw_hash, "objective_sha256": sha(doc["objective"].encode()),
        "baseline_sha256": doc["baseline"]["sha256"],
        "host": {k: doc["host"][k] for k in ("version", "tag_commit", "binary_sha256")},
        "profile_sha256": doc["host"]["profile"]["sha256"],
        "settings": {k: doc["settings"][k] for k in ("agent", "model", "config_sha256",
                                                    "permission_sha256", "plugin_sha256")},
        "budgets": {k: doc["budgets"][k] for k in
                    ("metric", "arm_seconds", "arm_tokens", "total_seconds", "total_tokens", "business_seconds")},
        "product_scope_sha256": sha(canonical(doc["product_paths"])),
        "evaluator_recipe_sha256": sha(canonical(doc["evaluators"])),
        "node_sha256": doc["evaluators"]["node"]["sha256"],
        "arms": [{"id": a["id"], "method": a["method"], "overlay_sha256": a.get("overlay", {}).get("sha256"),
                   "config_sha256": a.get("config_sha256", doc["settings"]["config_sha256"]),
                   "plugin_sha256": a.get("plugin_sha256", doc["settings"]["plugin_sha256"]),
                   "agent_binary_sha256": a.get("agent_binary", {}).get("sha256"),
                   "artifact_scope_sha256": sha(canonical(a.get("artifact_paths", []))),
                   "actions": [{**{k: step[k] for k in ("kind", "name") if k in step},
                                "input_sha256": step["input"]["sha256"]} for step in a["actions"]]}
                  for a in doc["arms"]],
    }


def campaign(manifest, output, *, open_native=owned_native, browser=browser_gate):
    start = time.monotonic()
    manifest = real(manifest, "file")
    doc, raw_hash, workflows, baseline, profile, suites, overlays, pinned_files = load_recipe(manifest)
    cfg = public_inputs(doc, raw_hash)
    output = Path(os.path.abspath(output))
    real(output.parent, "directory")
    require(not any(overlaps(output, path) for path in (baseline[0], profile[0], *suites.values(), *pinned_files,
                                                        Path(doc["host"]["binary"]), Path(doc["evaluators"]["node"]["path"]),
                                                        *(p for p, _ in overlays.values()))),
            "EVIDENCE_ROOT_OVERLAPS_INPUT")
    require(output != manifest, "EVIDENCE_ROOT_OVERLAPS_INPUT")
    output.mkdir()
    budget = doc["budgets"]
    deadline = start + budget["business_seconds"]
    remaining_tokens, remaining_seconds = budget["total_tokens"], budget["total_seconds"]
    report: dict[str, Any] = {"manifest_sha256": raw_hash, "token_metric": budget["metric"], "arms": [],
              "comparability": NOT_OBSERVED, "observed_session_seconds": 0,
              "session_duration_coverage": {"measured": 0, "attempted": 0},
              "reconciled_tokens": dict.fromkeys(FIELDS, 0)}
    halt = None
    with tempfile.TemporaryDirectory(prefix="ac5-run-") as temporary:
        temporary = real(Path(temporary), "directory")
        workspaces, snapshots, profiles, profile_snapshots = {}, {}, {}, {}

        def pinned_inputs():
            require(file_sha(manifest) == raw_hash, "MANIFEST_DRIFT")
            same_tree(*baseline)
            same_tree(*profile)
            for source in overlays.values():
                same_tree(*source)
            for key, source in suites.items():
                require(file_sha(real(source, "file")) == doc["evaluators"][key]["sha256"], "EVALUATOR_PIN_DRIFT")
            for source, expected in pinned_files.items():
                require(file_sha(real(source, "file")) == expected, "ARM_INPUT_PIN_DRIFT")

        def isolation(exclude=None):
            pinned_inputs()
            for name, root in workspaces.items():
                if name != exclude:
                    same_tree(root, snapshots[name])
                    same_tree(profiles[name], profile_snapshots[name])

        try:
            pinned_inputs()
            for arm in doc["arms"]:
                ident = arm["id"]
                home = temporary / ("arm-" + ident)
                home.mkdir()
                ws, host_profile = home / "work", home / "host"
                ws.mkdir()
                host_profile.mkdir()
                copy_tree(baseline[0], ws, baseline[1])
                overlay = overlays.get(ident)
                if overlay is not None:
                    copy_tree(overlay[0], ws, overlay[1], overlay=True)
                baseline_entries = baseline[1]
                assert baseline_entries is not None
                overlay_entries = overlay[1] if overlay is not None else None
                snapshots[ident] = {**baseline_entries, **(overlay_entries or {})}
                same_tree(ws, snapshots[ident])
                copy_tree(profile[0], host_profile, profile[1])
                same_tree(host_profile, profile[1])
                workspaces[ident], profiles[ident] = ws, host_profile
                profile_snapshots[ident] = profile[1]
        except (OSError, Blocked):
            halt = "WORKSPACE_STAGING_OR_INTEGRITY_BLOCKED"

        for arm in doc["arms"]:
            ident = arm["id"]
            rec: dict[str, Any] = {"id": ident, "method": arm["method"], "status": NOT_RUN, "blocker": halt,
                   "native": gate(NOT_RUN),
                   "integrity": gate(NOT_RUN), "evaluators": {k: gate(NOT_RUN) for k in GATES}}
            report["arms"].append(rec)
            if halt or remaining_tokens is None or remaining_seconds is None:
                rec["blocker"] = halt or "CAMPAIGN_BALANCE_UNVERIFIED"
                continue
            if min(remaining_tokens, remaining_seconds) <= 0:
                rec["blocker"] = halt = "CAMPAIGN_BUDGET_EXHAUSTED"
                continue
            if time.monotonic() >= deadline:
                rec["blocker"] = halt = "BUSINESS_DEADLINE"
                continue
            workspace, arm_profile = workspaces[ident], profiles[ident]
            try:
                isolation()
                same_tree(arm_profile, profile[1])
                rec["staging"] = {"workspace_sha256": tree_sha(snapshots[ident]),
                                  "profile_sha256": tree_sha(profile_snapshots[ident]),
                                  "location_sha256": sha(str(workspace).encode())}
                actions, commands, plugin = workflows[ident]
                expectation = {**doc["settings"], "commands": commands, "plugin": plugin,
                               **{k: arm[k] for k in ("config_sha256", "plugin_sha256") if k in arm}}
                require(time.monotonic() < deadline, "BUSINESS_DEADLINE")
                with open_native(workspace, arm_profile, doc["host"], launch_deadline=deadline) as native:
                    require(time.monotonic() < deadline, "BUSINESS_DEADLINE")
                    sid, observed = native.prepare(expectation, arm_profile, launch_deadline=deadline)
                    require(time.monotonic() < deadline, "BUSINESS_DEADLINE")
                    require(all(sid != a["native"].get("session_id") for a in report["arms"]),
                            "REUSED_ROOT_SESSION_ID")
                    seconds = min(budget["arm_seconds"], remaining_seconds, deadline - time.monotonic())
                    require(seconds > 0, "BUSINESS_DEADLINE")

                    def guard():
                        isolation(exclude=ident)
                        check_diff(doc, arm, snapshots[ident], tree(workspace), complete=False)
                        require(native.settings(expectation, sid, arm_profile) == observed, "ACTION_SETTINGS_DRIFT")

                    control, rows = observe(native, sid, workspace, expectation, actions, seconds,
                                            min(budget["arm_tokens"], remaining_tokens), budget["metric"],
                                            launch_deadline=deadline, between_actions=guard)
                    rec["native"] = {**control, "verified_settings": observed}
                    if provenance := getattr(native, "provenance", None):
                        rec["native"]["host"] = provenance
                    elapsed = control["seconds"]
                    coverage = report["session_duration_coverage"]
                    coverage["attempted"] += bool(control["actions"])
                    if elapsed is not None:
                        coverage["measured"] += 1
                        report["observed_session_seconds"] += elapsed
                    remaining_seconds = (max(0, remaining_seconds - elapsed)
                                         if elapsed is not None and control["control"] == PASS else None)
                    if control["tokens"] is not None:
                        for key, number in control["tokens"].items():
                            report["reconciled_tokens"][key] += number
                        remaining_tokens = max(0, remaining_tokens - control["observed_metric"])
                    else:
                        remaining_tokens = None
                    try:
                        post_settings = native.settings(expectation, sid, arm_profile) == observed
                    except (OSError, Blocked, KeyError, TypeError, ValueError, HTTPException):
                        post_settings = False
                event_path = output / (ident + ".events.jsonl")
                with event_path.open("xb") as stream:
                    for item in rows:
                        stream.write(canonical(item) + b"\n")
                rec.update(event_file=event_path.name, event_sha256=file_sha(event_path))
                isolation(exclude=ident)
                after = tree(workspace)
                profile_after = tree(arm_profile)
                touched = check_diff(doc, arm, snapshots[ident], after, complete=control["status"] == PASS)
                snapshot_hash = tree_sha(after)
                emerging = {path: {"sha256": after[path][1], "changed": path in touched}
                            for path in [doc["evaluators"]["changed"]["path"], *arm.get("artifact_paths", [])]
                            if path in after}
                rec["emerging"] = {"workspace_sha256": snapshot_hash, "files": emerging,
                                  "provenance": "AFTER_NATIVE_BEFORE_EVALUATION"}
                if not post_settings:
                    rec["native"].update(status=NOT_OBSERVED, blocker="POST_RUN_SETTINGS_DRIFT", can_continue=False)
                require(post_settings, "POST_RUN_SETTINGS_DRIFT")
                if control["status"] != PASS:
                    snapshots[ident], profile_snapshots[ident] = after, profile_after
                    rec["integrity"] = gate(PASS, snapshot_sha256=snapshot_hash, diff_paths=touched)
                    rec.update(status=control["status"], blocker=control["blocker"])
                    if not control["can_continue"]:
                        halt = "CAMPAIGN_CONTROL_OR_BALANCE_UNVERIFIED"
                        remaining_tokens = None
                    continue
                scratch = workspace.parent / "evaluation"
                scratch.mkdir()
                evaluate(doc, arm, workspace, after, scratch, suites,
                         min(deadline, time.monotonic() + 60), browser, rec["evaluators"])
                same_tree(arm_profile, profile_after)
                snapshots[ident], profile_snapshots[ident] = after, profile_after
                isolation()
                rec["integrity"] = gate(PASS, snapshot_sha256=snapshot_hash, diff_paths=touched)
                statuses = [r["status"] for r in rec["evaluators"].values()]
                status = PASS if all(s == PASS for s in statuses) else FAIL if FAIL in statuses else NOT_OBSERVED
                rec.update(status=status, blocker=None if status == PASS else "EVALUATION_GATE_NOT_PASSED")
            except (OSError, Blocked, KeyError, TypeError, ValueError, HTTPException) as error:
                reason = str(error) if isinstance(error, Blocked) else "RUNNER_IO_OR_NATIVE_SCHEMA_ERROR"
                integrity = FAIL if reason in {"DIFF_OUTSIDE_PRODUCT_SCOPE", "DECLARED_ARTIFACT_MISSING",
                    "AUTHORIZED_FILE_BECAME_DIRECTORY", "PRODUCT_DIFF_EMPTY", "EVALUATOR_PIN_DRIFT",
                    "CHANGED_SUITE_NOT_DISTINCT", "FILESYSTEM_ALIAS", "FILESYSTEM_ALIAS_OR_SPECIAL_FILE"} else NOT_OBSERVED
                if reason == "CHANGED_SUITE_NOT_DISTINCT":
                    rec["evaluators"]["changed"] = gate(NOT_RUN, reason)
                rec.update(status=integrity, blocker=reason, integrity=gate(integrity, reason))
                if (reason == "PROCESS_TREE_STOP_UNCONFIRMED" and rec["native"]["status"] != NOT_RUN
                        and not any(g["blocker"] == reason for g in rec["evaluators"].values())):
                    rec["native"].update(status=NOT_OBSERVED, blocker=reason, can_continue=False)
                elif rec["native"]["status"] == NOT_RUN:
                    rec["native"] = gate(NOT_OBSERVED, reason)
                halt = "CAMPAIGN_PREFLIGHT_OR_INTEGRITY_BLOCKED"
                remaining_seconds = remaining_tokens = None
        # A late integrity violation invalidates earlier claims too.
        if not halt:
            try:
                isolation()
            except (OSError, Blocked):
                halt = "CAMPAIGN_FINAL_INTEGRITY_BLOCKED"
        if halt and "INTEGRITY" in halt:
            for rec in report["arms"]:
                if rec["status"] == PASS:
                    rec.update(status=NOT_OBSERVED, blocker=halt, integrity=gate(NOT_OBSERVED, halt))
    coverage = report["session_duration_coverage"]
    coverage["status"] = (NOT_RUN if not coverage["attempted"] else
                          PASS if coverage["measured"] == coverage["attempted"] else NOT_OBSERVED)
    report.update(comparability=PASS if len(report["arms"]) > 1 and
                  all(a["status"] == PASS for a in report["arms"]) and not halt else NOT_OBSERVED,
                  remaining={"seconds": remaining_seconds, "tokens": remaining_tokens},
                  business_seconds=round(time.monotonic() - start, 6), blocker=halt)
    publish(output, cfg, report)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run")
    run.add_argument("manifest", type=Path)
    run.add_argument("output", type=Path, help="new evidence directory")
    fingerprint = commands.add_parser("fingerprint", help="authoring aid; never starts a run")
    fingerprint.add_argument("path", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "fingerprint":
            path = args.path
            print(tree_sha(tree(path.absolute())) if path.is_dir() else file_sha(real(path, "file")))
            return 0
        report = campaign(args.manifest, args.output)
        return 0 if all(a["status"] == PASS for a in report["arms"]) else 1
    except (Blocked, OSError, KeyError, TypeError, ValueError) as error:
        print(str(error) if isinstance(error, Blocked) else "INVALID_INPUT_OR_EVIDENCE_PATH", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
