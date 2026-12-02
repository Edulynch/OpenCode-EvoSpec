"""One-shot AC5 development runner for an owned or explicitly attached lab host."""

from __future__ import annotations

import argparse
import base64
from collections import Counter
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from functools import partial
import hashlib
from http.client import HTTPConnection, HTTPException
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import math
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
from typing import Any, BinaryIO, Callable, cast
from uuid import uuid4


VERSION = "2.4.3"
TAG_COMMIT = "4e517ca4987fd57daffef1b47dd16c31c165b114"
FIELDS = ("input", "output", "reasoning", "cache_read", "cache_write")
METRICS = {"native_total": FIELDS, "without_cache_read": tuple(k for k in FIELDS if k != "cache_read")}
OUTCOMES = {"succeeded", "failed", "interrupted"}
GATES = ("oracle", "original", "changed", "browser")
PASS, FAIL, NOT_OBSERVED, NOT_RUN = "PASS", "FAIL", "NOT_OBSERVED", "NOT_RUN"
MAX_HTTP = 16 * 1024 * 1024
MAX_TREE_BYTES = 128 * 1024 * 1024
NATIVE_PAGE_LIMIT, NATIVE_PAGE_SIZE = 32, 100
GRACE = 8
PREFLIGHT_SECONDS = 20
PREFLIGHT_GET_ROUTES = {
    "/api/info", "/api/session", "/api/session/active", "/api/location", "/api/config",
    "/api/agent", "/api/permission/saved", "/api/plugin", "/api/command", "/api/mcp",
}
LAB_CONFIG_ENV = "AC5_OPENCODE_LAB_CONFIG_DIR"
MANAGED_CONFIG_ENV = "AC5_OPENCODE_MANAGED_CONFIG_DIR"
MANAGED_CONFIG_NAMES = ("opencode.json", "opencode.jsonc")
LIFECYCLE_SELECTION = {"agent": "build", "model": {"providerID": "openai", "id": "gpt-6.2-sol", "variant": "high"}}
MANAGED_POLICY_ACTIONS = {"provider.use", "tool.use", "integration.connect", "integration.use",
                          "mcp.use", "skill.use", "plugin.use", "websearch.use"}
NATIVE_COMMANDS = {"init", "review", "goal", "automation"}
NATIVE_AGENTS = {"build", "plan", "general", "explore", "compaction", "title", "summary"}
POLICY_PLUGINS = {"opencode.config.policy", "opencode.provider.opencode"}
EVOSPEC_PLUGIN = ".opencode/plugins/evospec/index.ts"
CONFIG_FILES = {"opencode.json", "opencode.jsonc", ".opencode/opencode.json", ".opencode/opencode.jsonc"}
ATTACHED_CONFIG_PATHS = ("opencode.json", "opencode.jsonc", ".opencode/opencode.json",
                         ".opencode/opencode.jsonc", ".opencode")
# Agent.Info.default plus AgentPlugin's Build-specific rule at the pinned tag.
CONTROL_BUILD_RULES = [
    {"action": action, "resource": resource, "effect": effect} for action, resource, effect in (
        ("*", "*", "allow"), ("skill", "*@sha256:*", "ask"), ("read", "*.env", "ask"),
        ("read", "*.env.*", "ask"), ("read", "*.env.example", "allow"), ("question", "*", "allow"),
    )
]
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


CONTROL_ERRORS = (Blocked, OSError, KeyError, TypeError, ValueError, HTTPException)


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


def tokens(obj) -> dict[str, int]:
    require(isinstance(obj, dict) and isinstance(obj.get("cache"), dict), "TOKEN_COUNTERS_MISSING")
    numbers = [obj.get(k) for k in FIELDS[:3]] + [obj["cache"].get(k) for k in ("read", "write")]
    require(all(type(x) is int and x >= 0 for x in numbers), "TOKEN_COUNTERS_INVALID")
    return dict(zip(FIELDS, cast(list[int], numbers)))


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
    return (isinstance(error, dict) and (error.get("status") == 429 or "retryAfterMs" in error)
            or re.search(r"(?i)\b429\b|rate.?limit|retry-after", canonical(error).decode()) is not None)


def spawn_job(func):
    reply = Queue(1)

    def run():
        try:
            reply.put((True, func()))
        except CONTROL_ERRORS as error:
            reply.put((False, str(error) if isinstance(error, Blocked) else "NATIVE_TRANSPORT_OR_SCHEMA_ERROR"))

    threading.Thread(target=run, daemon=True).start()
    return reply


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
                and isinstance(plugin.get("features"), dict) and plugin["features"].get("server") is True,
                "UNAPPROVED_PLUGIN")
        path = Path(source["path"])
        entry = workspace / EVOSPEC_PLUGIN
        require(path in (entry, entry.parent)
                and file_sha(real(entry, "file")) == expected, "LOCAL_PLUGIN_PIN_MISMATCH")
        approved.append({**plugin, "source": {"type": "local",
                                              "path": path.relative_to(workspace).as_posix()}})
        locals_seen += 1
    require(locals_seen == int(bool(expected)), "LOCAL_PLUGIN_INVENTORY_MISMATCH")
    return approved


_ConfigSnapshot = tuple[list[list[str | None]], dict[str, Any] | None]


class Native:
    attached = False
    model_free = False
    ordinary_global = False

    def __init__(self, port, password, workspace):
        self.port, self.workspace = port, workspace
        self.headers = ({} if password is None else
                        {"Authorization": "Basic " + base64.b64encode(f"opencode:{password}".encode()).decode()})
        self._bootstrapped_root = None
        self.provenance: dict[str, str] | None = None

    @contextmanager
    def request(self, path, *, method="GET", body=None, timeout=1.0):
        if self.model_free:
            route = path.partition("?")[0]
            require(method == "GET" and body is None and
                    (route in PREFLIGHT_GET_ROUTES or
                     route.startswith("/api/session/") and id_is(route.removeprefix("/api/session/"), "ses_")),
                    "PREFLIGHT_ROUTE_NOT_READ_ONLY")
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
            return self.json_response(response)

    @staticmethod
    def json_response(response, status=200):
        if response.status == 429 or response.getheader("Retry-After") is not None:
            raise Blocked("PROVIDER_RATE_LIMIT")
        require(response.status == status, f"NATIVE_HTTP_{response.status}")
        raw = response.read(MAX_HTTP + 1)
        require(len(raw) <= MAX_HTTP, "OVERSIZED_NATIVE_RESPONSE")
        return read_json(raw)

    def events(self, notify, stopped):
        kinds = DRIFT | {"permission.asked", "permission.replied", "session.created", "session.deleted",
                         "session.forked", "session.retry.scheduled"}
        path = "/api/event?" + urlencode([("types", kind) for kind in sorted(kinds)])
        try:
            with self.request(path, timeout=GRACE) as (_, response):
                for value in sse(response):
                    if stopped.is_set():
                        return
                    notify(value)
        except CONTROL_ERRORS:
            # Only positive observations are usable on this volatile feed.
            return

    def pages(self, path, **filters):
        cursor, seen = None, set()
        for _ in range(NATIVE_PAGE_LIMIT):
            query = {"cursor": cursor} if cursor else {"order": "asc", "limit": NATIVE_PAGE_SIZE, **filters}
            page = self.json(path + "?" + urlencode(query))
            require(isinstance(page["data"], list) and isinstance(page["cursor"], dict), "NATIVE_PAGE_INVALID")
            yield from page["data"]
            cursor = page["cursor"].get("next")
            if cursor is None:
                return
            require(isinstance(cursor, str) and cursor and cursor not in seen, "NATIVE_CURSOR_LOOP")
            seen.add(cursor)
        raise Blocked("NATIVE_PAGINATION_LIMIT")

    def inventory(self):
        return self.session_rows()

    def session_rows(self, **filters):
        items = list(self.pages("/api/session", **filters))
        require(all(id_is(s["id"], "ses_") for s in items)
                and len({s["id"] for s in items}) == len(items), "SESSION_INVENTORY_INVALID")
        return items

    def check_identity(self, info, session):
        require(info["id"] == session and Path(info["location"]["directory"]) == self.workspace
                and not info.get("parentID") and not info.get("fork"), "SESSION_IDENTITY_MISMATCH")
        if self._bootstrapped_root is not None:
            require(self._bootstrapped_root == (session, info["projectID"], info["time"]["created"]),
                    "ROOT_LINEAGE_MISMATCH")

    def info(self, sid):
        info = self.json(f"/api/session/{sid}")["data"]
        self.check_identity(info, sid)
        return info

    def messages(self, sid):
        return list(self.pages(f"/api/session/{sid}/message"))

    def inbox(self, sid):
        return self.json(f"/api/session/{sid}/inbox")["data"]

    def local_data(self, path):
        response = self.scoped_json(path)
        directory = response["location"]["directory"]
        require(Path(directory) == self.workspace
                and (not self.ordinary_global or exact_path(directory, self.workspace)), "NATIVE_LOCATION_MISMATCH")
        return response["data"]

    def scoped_json(self, path, **query):
        return self.json(path + "?" + urlencode({"location[directory]": str(self.workspace), **query}))

    def settings(self, expectation, session, profile):
        info = self.info(session)
        require(not info.get("permissions"), "SESSION_PERMISSION_OVERRIDE")
        require(info.get("agent") == expectation["agent"], "SESSION_AGENT_MISMATCH")
        require(model_ref(info.get("model")) == expectation["model"], "CONFIGURED_MODEL_REF_MISMATCH")
        return {**self.verify_settings(expectation, profile), "configured_model_ref": expectation["model"]}

    def config_inventory(self, profile):
        entries = self.scoped_json("/api/config")
        require(isinstance(entries, list), "UNPINNED_CONFIG_SOURCE")
        sources = []
        for entry in entries:
            require(entry["type"] in {"directory", "document"} and "path" in entry, "UNPINNED_CONFIG_SOURCE")
            source = Path(entry["path"])
            region = next((p for p in (self.workspace, profile) if p is not None and source.is_relative_to(p)), None)
            if region is None:
                raise Blocked("EXTERNAL_CONFIG_SOURCE")
            kind = "directory" if entry["type"] == "directory" else "file"
            real(source, kind)
            sources.append(["workspace" if region == self.workspace else "profile",
                            source.relative_to(region).as_posix(), kind,
                            None if kind == "directory" else file_sha(source)])
        return sha(canonical(sources))

    def agent_rows(self):
        agents = self.local_data("/api/agent")
        require(isinstance(agents, list) and all(isinstance(agent, dict) and isinstance(agent.get("id"), str)
                                                for agent in agents),
                "AGENT_INVENTORY_UNVERIFIED")
        return agents

    def approved_agent_ids(self, agents):
        ids = [agent["id"] for agent in agents]
        require(all(identifier(ident) and ident in NATIVE_AGENTS for ident in ids)
                and len(ids) == len(set(ids)), "UNAPPROVED_AGENT_INVENTORY")

    def selected_agent(self, expectation):
        agents = self.agent_rows()
        if self.attached:
            self.approved_agent_ids(agents)
        selected = [agent for agent in agents if agent["id"] == expectation["agent"]]
        require(len(selected) == 1, "SESSION_AGENT_MISMATCH")
        agent = selected[0]
        if self.attached:
            require(agent.get("mode") in {"primary", "all"} and agent.get("hidden") is False
                    and ("model" not in agent or model_ref(agent["model"]) == expectation.get("model"))
                    and agent.get("request") == {"settings": {}, "headers": {}, "body": {}},
                    "UNAPPROVED_AGENT_SETTINGS")
        return agent

    def ordinary_build(self, expectation, probe):
        agents = probe("agent_projection", self.agent_rows)
        if agents is None:
            return None
        probe("agents", lambda: self.approved_agent_ids(agents))
        probe("effective_model", lambda: require(
            all("model" not in item for item in agents), "ORDINARY_GLOBAL_EFFECTIVE_MODEL_OVERRIDE"))
        matching = [agent for agent in agents if agent["id"] == expectation["agent"]]
        if len(matching) != 1:
            for name in ("effective_agent", "effective_permissions"):
                probe(name, lambda: require(False, "ORDINARY_GLOBAL_BUILD_PROJECTION_UNVERIFIED"))
            return None
        build = matching[0]
        # The smoke explicitly sets and verifies Build; list position is not needed to attest to a default.
        probe("effective_agent", lambda: require(
            build.get("name") == "Build" and build.get("mode") == "primary"
            and build.get("hidden") is False and build.get("request") == {"settings": {}, "headers": {}, "body": {}}
            and not set(build) - {"id", "name", "description", "mode", "hidden", "request", "permissions", "model"},
            "ORDINARY_GLOBAL_EFFECTIVE_AGENT_OVERRIDE"))
        return build

    def permission_inventory(self, agent, expectation):
        rules = agent.get("permissions") if self.ordinary_global else agent["permissions"]
        require(isinstance(rules, list) and rules and all(isinstance(r, dict) and
                r.get("effect") in ("allow", "deny", "ask") and (not self.attached or (
                set(r) == {"action", "resource", "effect"} and
                all(isinstance(r[key], str) and r[key] for key in ("action", "resource")))) for r in rules),
                "EFFECTIVE_PERMISSION_RULES_UNVERIFIED")
        if expectation.get("empty_control"):
            require(rules == CONTROL_BUILD_RULES, "CONTROL_BUILD_PERMISSION_DRIFT")
        return sha(canonical(rules))

    def saved_permissions(self, **query):
        saved = self.scoped_json("/api/permission/saved", **query)["data"]
        require(isinstance(saved, list), "SAVED_PERMISSION_INVENTORY_UNVERIFIED")
        require(not saved, "UNEXPECTED_SAVED_PERMISSION")

    def no_mcp(self):
        require(self.local_data("/api/mcp") == [], "UNAPPROVED_MCP_INVENTORY")

    def plugin_inventory(self, expectation):
        plugins = checked_plugins(self.local_data("/api/plugin"), self.workspace, expectation.get("plugin"))
        if self.attached:
            ids = [entry["id"] for entry in plugins]
            require(all(identifier(ident) for ident in ids) and len(ids) == len(set(ids)),
                    "PLUGIN_INVENTORY_UNVERIFIED")
            require(POLICY_PLUGINS <= {p["id"] for p in plugins if p["source"]["type"] == "builtin"},
                    "MANAGED_POLICY_PLUGIN_UNVERIFIED")
        if self.ordinary_global:
            require(all(p["source"] == {"type": "builtin"} for p in plugins), "ORDINARY_GLOBAL_PLUGIN_UNVERIFIED")
        return plugins

    def command_inventory(self, expectation):
        items = self.local_data("/api/command")
        require(isinstance(items, list), "COMMAND_INVENTORY_UNVERIFIED")
        commands = [item["name"] for item in items]
        allowed = set(expectation.get("commands", ()))
        require(all(identifier(command) for command in commands)
                and len(commands) == len(set(commands)) and set(commands) - NATIVE_COMMANDS == allowed,
                  "UNAPPROVED_COMMAND_INVENTORY")
        return commands

    def settings_inventory(self, expectation, profile):
        observed = self.inspect_settings(expectation, profile, lambda _name, read: read())
        if observed is None:
            raise Blocked("SETTINGS_INVENTORY_UNVERIFIED")
        return observed

    def inspect_settings(self, expectation, profile, probe, *, diagnostic=False):
        attached_native = self if isinstance(self, AttachedNative) else None
        ordinary = attached_native if attached_native is not None and attached_native.ordinary_global else None
        project = None
        if attached_native is not None:
            if probe("source_scope", attached_native.config_roots) is None:
                return None
            project = probe("workspace", attached_native.workspace_project)
            if project is None:
                return None
        if ordinary is not None:
            snapshot: _ConfigSnapshot | None = probe("config", ordinary.config_sources)
            config_hash = None
            if snapshot is not None:
                sources, info = snapshot
                config_hash = ordinary_config_projection(sources, info, probe, diagnostic)
        else:
            config_hash = probe("config", lambda: self.config_inventory(profile))
        agent = (self.ordinary_build(expectation, probe) if ordinary is not None else
                 probe("agents", lambda: self.selected_agent(expectation)))
        if self.attached and project is not None:
            probe("saved_permissions", lambda: self.saved_permissions(projectID=project))
        elif not self.attached:
            probe("saved_permissions", self.saved_permissions)
        permission_hash = None if agent is None else probe(
            "effective_permissions", lambda: self.permission_inventory(agent, expectation))
        probe("mcp", self.no_mcp)
        plugins = probe("plugins", lambda: self.plugin_inventory(expectation))
        commands = probe("commands", lambda: self.command_inventory(expectation))
        if diagnostic or agent is None:
            # The diagnostic path deliberately returns only gate statuses, never reusable settings pins.
            return None
        observed = {"agent": agent["id"], "config_sha256": config_hash, "permission_sha256": permission_hash,
                    "plugin_sha256": sha(canonical(plugins)), "commands": sorted(set(commands) - NATIVE_COMMANDS)}
        if self.attached:
            observed["native_commands"] = sorted(set(commands) & NATIVE_COMMANDS)
            observed["builtin_plugin_sha256"] = sha(canonical(
                [entry for entry in plugins if entry["source"]["type"] == "builtin"]))
        return observed

    def verify_settings(self, expectation, profile):
        observed = self.settings_inventory(expectation, profile)
        for key, reason in (("config_sha256", "CONFIG_PARITY_UNVERIFIED"),
                            ("permission_sha256", "EFFECTIVE_PERMISSION_RULES_UNVERIFIED"),
                            ("plugin_sha256", "PLUGIN_INVENTORY_UNVERIFIED")):
            require(expectation[key] == observed[key], reason)
        return observed

    def fresh_root(self, sid):
        info = self.info(sid)
        items = self.inventory()
        active = self.active()
        if self.attached:
            active = {key: value for key, value in active.items() if key == sid}
        require(len(items) == 1 and not active and not any(self.pending(sid)), "NATIVE_ROOT_NOT_FRESH")
        self.check_identity(items[0], sid)
        require(items[0] == info, "ROOT_INVENTORY_MISMATCH")
        require(not any(tokens(info.get("tokens")).values()) and not info.get("outcome")
                and not info["time"].get("busy") and not info["time"].get("idle")
                and not self.messages(sid) and self.inbox(sid) == [], "NATIVE_ROOT_NOT_FRESH")
        return info

    def confirm_bootstrap(self, sid):
        require(self._bootstrapped_root is not None and self._bootstrapped_root[0] == sid,
                "ROOT_BOOTSTRAP_NOT_PROVED")

    def bootstrap(self, deadline, expectation):
        require(self.inventory() == [] and self.json("/api/session/active")["data"] == {},
                "NONEMPTY_PRIVATE_SESSION_STORE")
        location = self.json("/api/location")
        require(Path(location["directory"]) == self.workspace
                and Path(location["project"]["directory"]) == self.workspace
                and Path(location["project"]["canonical"]) == self.workspace, "WORKSPACE_SCOPE_UNVERIFIED")
        return self.create_root(deadline, expectation, project=location["project"]["id"])

    def create_root(self, deadline, expectation, *, project=None, requested_id=None, title="AC5 disposable run",
                    before_create=None):
        selection = {key: expectation[key] for key in ("agent", "model")}
        body = {"location": {"directory": str(self.workspace)}, "title": title, **selection}
        if requested_id is not None:
            body["id"] = requested_id
        if before_create is not None:
            before_create()
        require(time.monotonic() < deadline, "NATIVE_BOOTSTRAP_DEADLINE")
        info = self.json("/api/session", method="POST", body=body)["data"]
        sid = info["id"]
        require(id_is(sid, "ses_"), "SESSION_IDENTITY_MISMATCH")
        require(requested_id is None or sid == requested_id, "REUSED_ROOT_SESSION_ID")
        self.check_identity(info, sid)
        require(not any(tokens(info.get("tokens")).values()) and not info.get("outcome"),
                "NONEMPTY_SESSION")
        if self.attached:
            require(identifier(info["projectID"]) and type(info["time"]["created"]) is int, "ROOT_LINEAGE_MISMATCH")
        else:
            require(info["projectID"] == project, "ROOT_LINEAGE_MISMATCH")
        stored = self.fresh_root(sid)
        require(stored["projectID"] == info["projectID"] and stored["time"]["created"] == info["time"]["created"],
                "CREATED_RESPONSE_PROJECTION_MISMATCH")
        if self.attached:
            require(info.get("title") == stored.get("title") == title, "CREATED_RESPONSE_PROJECTION_MISMATCH")
        require(all(
            item.get("agent") == selection["agent"] and model_ref(item.get("model")) == selection["model"]
            for item in (info, stored)), "CONFIGURED_SESSION_SELECTION_UNVERIFIED")
        require(time.monotonic() < deadline, "NATIVE_BOOTSTRAP_DEADLINE")
        self._bootstrapped_root = sid, stored["projectID"], stored["time"]["created"]
        return sid

    def prepare(self, expectation, profile, *, launch_deadline=float("inf")):
        sid = self.bootstrap(min(launch_deadline, time.monotonic() + GRACE), expectation)
        return sid, self.settings(expectation, sid, profile)

    def prompt(self, sid, text):
        data = self.json(f"/api/session/{sid}/prompt", method="POST",
                         body={"text": text, "delivery": "queue", "resume": True})["data"]
        require(data["sessionID"] == sid and data["type"] == "user" and data["delivery"] == "queue"
                and id_is(data["id"], "msg_") and data["payload"]["text"] == text,
                "PROMPT_ADMISSION_UNVERIFIED")
        return data["id"]

    def command(self, sid, name, text):
        with self.request(f"/api/session/{sid}/command", method="POST",
                          body={"name": name, "text": text, "delivery": "queue"}) as (_, response):
            if response.status == 429 or response.getheader("Retry-After") is not None:
                raise Blocked("PROVIDER_RATE_LIMIT")
            require(response.status == 204, f"NATIVE_COMMAND_HTTP_{response.status}")
        return True

    def active(self):
        active = self.json("/api/session/active")["data"]
        require(isinstance(active, dict) and all(id_is(k, "ses_") and v == {"type": "running"}
                                                for k, v in active.items()), "NATIVE_CONTROL_SCHEMA_INVALID")
        return active

    def pending(self, sid):
        pending = self.json(f"/api/session/{sid}/permission")["data"]
        forms = self.local_data("/api/form")
        require(isinstance(pending, list) and all(p["sessionID"] == sid and id_is(p["id"], "per") for p in pending)
                and isinstance(forms, list) and all(f["sessionID"] == sid and id_is(f["id"], "frm_") for f in forms),
                "NATIVE_CONTROL_SCHEMA_INVALID")
        return pending, forms

    def interrupt(self, sid):
        value = self.json(f"/api/session/{sid}/interrupt?resume=true", method="POST")["interrupted"]
        require(type(value) is bool, "NATIVE_INTERRUPT_ACK_INVALID")
        return value

    def wait(self, sid, timeout):
        with self.request(f"/api/experimental/session/{sid}/wait", method="POST", timeout=timeout) as (_, response):
            if response.status == 429 or response.getheader("Retry-After") is not None:
                raise Blocked("PROVIDER_RATE_LIMIT")
            require(response.status == 204, f"NATIVE_WAIT_HTTP_{response.status}")


class _AttachedScratch:
    def __init__(self, root, identity, arm_ids):
        self.root, self.identity = root, identity
        self.allowed = ({str(root / ("arm-" + ident) / "work") for ident in arm_ids}
                        or {str(root / "reference"), str(root / "work")})
        self.allocated: dict[str, tuple[tuple[int, int], ...]] = {}
        self.started: set[Path] = set()
        self.live = True

    def verify(self, workspace):
        key = str(workspace)
        require(self.live and key in self.allocated, "ATTACHED_FRESH_LAB_REQUIRED")
        check_evidence_directory(self.root, self.identity)
        check_evidence_directory(workspace, self.allocated[key])


_ATTACHED_SCRATCH: ContextVar[_AttachedScratch | None] = ContextVar("ac5_attached_scratch", default=None)


def allocate_attached_lab(workspace):
    """Exclusively create a planned lab and record its identity before staging or host reads."""
    scratch = _ATTACHED_SCRATCH.get()
    key = str(workspace)
    if scratch is None or not scratch.live or key not in scratch.allowed or key in scratch.allocated:
        raise Blocked("ATTACHED_FRESH_LAB_REQUIRED")
    check_evidence_directory(scratch.root, scratch.identity)
    workspace.mkdir(exist_ok=False)
    scratch.allocated[key] = evidence_identity(workspace)


class AttachedNative(Native):
    """A client only. It does not own the listener, database or other sessions."""

    attached = True

    def __init__(self, port, password, workspace, used_ids, scratch, lab_config=None):
        super().__init__(port, password, workspace)
        self.used_ids, self.scratch = used_ids, scratch
        self.lab_config = lab_config
        self.ordinary_global = isinstance(lab_config, OrdinaryGlobalConfig)
        self.workspace_project_id: str | None = None
        self.host_pid: int | None = None
        self.host_identity_error: str | None = None

    def check_identity(self, info, session):
        super().check_identity(info, session)
        fork = info.get("fork")
        require(info.get("parentID") is None and (fork is None or fork is False), "SESSION_IDENTITY_MISMATCH")
        require(self.workspace_project_id is None or info["projectID"] == self.workspace_project_id,
                "SESSION_WORKSPACE_PROJECT_MISMATCH")

    def inventory(self):
        self.scratch.verify(self.workspace)
        require(self.workspace.is_absolute(), "WORKSPACE_SCOPE_UNVERIFIED")
        # V2.4.3 can miss idle Windows aliases. The exclusive random scratch root limits
        # that risk; it does not prove historical absence or relax any live/ownership check.
        rows = self.session_rows(directory=str(self.workspace))
        require(all(Path(row["location"]["directory"]) == self.workspace for row in rows),
                "SESSION_INVENTORY_INVALID")
        return rows

    def lookup_session(self, sid, *, mismatch="SESSION_IDENTITY_MISMATCH"):
        with self.request(f"/api/session/{sid}") as (_, response):
            if response.status == 404:
                error = self.json_response(response, 404)
                require(isinstance(error, dict) and error.get("_tag") == "SessionNotFoundError"
                        and error.get("sessionID") == sid and isinstance(error.get("message"), str),
                        "NATIVE_HTTP_404")
                return None
            row = self.json_response(response)["data"]
        require(row["id"] == sid, mismatch)
        return row

    def active_row(self, sid):
        row = self.lookup_session(sid, mismatch="NATIVE_ACTIVE_SESSION_UNVERIFIED")
        require(row is not None, "NATIVE_ACTIVE_SESSION_UNVERIFIED")
        return row

    def in_lab(self, row):
        return Path(row["location"]["directory"]) == self.workspace

    def extend_scoped_inventory(self, sid, indexed, active, read):
        rows = list(indexed.values())
        by_parent = {}
        for key in sorted(active.keys() - indexed.keys()):
            # The active map is global, including sessions not yet visible in the scoped listings.
            row = read(partial(self.active_row, key))
            rows.append(row)
            if self.in_lab(row):
                indexed[key] = row
        for row in rows:
            by_parent.setdefault(row.get("parentID"), []).append(row)

        scoped, parents = {sid}, [sid]
        for parent in parents:
            # A descendant can move out of the lab; do not add a directory predicate.
            children = read(partial(self.session_rows, parentID=parent))
            for row in children + by_parent.get(parent, []):
                key = row["id"]
                require(row.get("parentID") == parent, "SESSION_INVENTORY_INVALID")
                prior = indexed.setdefault(key, row)
                require(prior.get("parentID") == parent
                        and Path(prior["location"]["directory"]) == Path(row["location"]["directory"]),
                        "SESSION_INVENTORY_INVALID")
                if key not in scoped:
                    require(len(scoped) < NATIVE_PAGE_LIMIT * NATIVE_PAGE_SIZE, "NATIVE_PAGINATION_LIMIT")
                    scoped.add(key)
                    parents.append(key)
        return scoped

    def unused_workspace(self, *, deadline=float("inf")):
        deadline = min(deadline, time.monotonic() + GRACE)
        require(not self.inventory(), "ATTACHED_WORKSPACE_ALREADY_USED")
        for key in self.active():
            require(time.monotonic() < deadline, "NATIVE_BOOTSTRAP_DEADLINE")
            require(not self.in_lab(self.active_row(key)), "ATTACHED_WORKSPACE_ALREADY_USED")

    def workspace_project(self):
        self.scratch.verify(self.workspace)
        location = self.scoped_json("/api/location")
        project = location["project"]
        require(all(Path(path) == self.workspace and (not self.ordinary_global or exact_path(path, self.workspace))
                    for path in (location["directory"], project["directory"], project["canonical"]))
                and identifier(project["id"]) and project["id"] != "global", "WORKSPACE_SCOPE_UNVERIFIED")
        require(self.workspace_project_id in (None, project["id"]), "WORKSPACE_PROJECT_DRIFT")
        self.workspace_project_id = project["id"]
        return project["id"]

    def config_inventory(self, profile):
        require(not self.ordinary_global, "ORDINARY_GLOBAL_LIFECYCLE_ONLY")
        sources, _ = self.config_sources()
        return sha(canonical(sources))

    def config_sources(self) -> _ConfigSnapshot:
        lab, system, leading, trailing = self.config_roots()
        entries = self.scoped_json("/api/config")
        require(isinstance(entries, list), "UNPINNED_CONFIG_SOURCE")
        # In the ordinary lane, the single global document must precede its discovery directory.
        ordinary = self.lab_config.document if isinstance(self.lab_config, OrdinaryGlobalConfig) else None
        expected = [*leading]
        if ordinary is not None:
            expected.append((ordinary, "document"))
        expected.append((lab, "directory"))
        for name in ATTACHED_CONFIG_PATHS:
            source = self.workspace / name
            if present(source):
                expected.append((source, "directory" if name == ".opencode" else "document"))
        if system is not None:
            expected.extend([*trailing, (system, "directory")])
        managed = {**leading, **trailing}
        expected_keys, expected_paths = set(expected), {path for path, _ in expected}
        sources, seen = [], []
        known = set()
        ordinary_info = None
        for entry in entries:
            require(isinstance(entry, dict), "UNPINNED_CONFIG_SOURCE")
            kind = entry.get("type")
            require(kind in ("directory", "document"), "UNPINNED_CONFIG_SOURCE")
            require(isinstance(entry.get("path"), str), "CONFIG_PROVENANCE_UNVERIFIED")
            source = Path(entry["path"])
            require(source.is_absolute() and ".." not in source.parts, "UNPINNED_CONFIG_SOURCE")
            require(source in expected_paths, "UNPINNED_CONFIG_SOURCE" if source.is_relative_to(self.workspace)
                    else "EXTERNAL_CONFIG_SOURCE")
            info = entry.get("info")
            if ordinary is not None:
                fields = {"type", "path"} | ({"info"} if kind == "document" else set())
                require(set(entry) == fields and (kind != "document" or isinstance(info, dict))
                        and any(exact_path(entry["path"], path) for path in expected_paths),
                        "ORDINARY_GLOBAL_SOURCE_PROJECTION_UNVERIFIED")
            key = (source, "policy" if kind == "document" and (source, "policy") in leading
                   and isinstance(info, dict) and "policies" in info else kind)
            require(key in expected_keys and key not in known, "CONFIG_SOURCE_KIND_OR_DUPLICATE")
            known.add(key)
            seen.append(key)
            if kind == "directory":
                require(set(entry) == {"type", "path"}, "UNPINNED_CONFIG_SOURCE")
                real(source, "directory")
                digest = None
            elif key in managed:
                expected_info, digest = managed[key]
                require(info == expected_info, "MANAGED_CONFIG_PROJECTION_MISMATCH")
            elif source == ordinary:
                ordinary_info, digest = info, None
            else:
                real(source, "file")
                raw = checked_config(source, static_source=True)
                if "autoupdate" in raw:
                    require(raw.pop("autoupdate") is False, "UNAPPROVED_CONFIG_CONTENT")
                    raw.setdefault("update", "disable")
                checked_config_info(info)
                require(info == raw, "LIVE_CONFIG_CONTENT_MISMATCH")
                digest = file_sha(source)
            if source == ordinary:
                region, name = "ordinary-global", source.name
            elif source.is_relative_to(self.workspace):
                region, name = "workspace", source.relative_to(self.workspace).as_posix()
            elif key in managed:
                region, name = ("system-policy" if key[1] == "policy" else "system"), source.name
            else:
                region, name = ("lab" if source == lab else "system"), "."
            sources.append([region, name, "directory" if kind == "directory" else "file", digest])
        require(known == expected_keys, "CONFIG_SOURCE_INVENTORY_INCOMPLETE")
        require(seen == expected, "CONFIG_SOURCE_PRECEDENCE_UNVERIFIED")
        if ordinary is not None:
            check_attached_config(self.lab_config)
        return sources, ordinary_info

    def config_roots(self, *, allow_neutral_workspace=True):
        if self.lab_config is None:
            raise Blocked("LAB_CONFIG_DIRECTORY_REQUIRED")
        lab = lab_config_root(self.lab_config)
        system = attached_system_path()
        attached_ambient(self.workspace.parents)
        attached_ambient((self.workspace,), (".agents", ".claude", ".git", ".hg"))
        attached_protected(self.workspace, lab, system)
        check_attached_config(self.lab_config)
        for name in ATTACHED_CONFIG_PATHS:
            path = self.workspace / name
            if present(path):
                if self.ordinary_global:
                    require(allow_neutral_workspace and name == "opencode.json"
                            and checked_config(real(path, "file"), static_source=True) == {},
                            "ORDINARY_GLOBAL_WORKSPACE_CONFIG_UNAPPROVED")
                    continue
                if name == ".opencode":
                    real(path, "directory")
                else:
                    checked_config(real(path, "file"), static_source=True)
        observed_system, leading, trailing = attached_managed_config(system, ordinary_global=self.ordinary_global)
        return lab, observed_system, leading, trailing

    def prepare(self, expectation, profile, *, launch_deadline=float("inf")):
        # A model-free receipt is not authority. Recheck on this client before any session create.
        if not self.ordinary_global:
            self.verify_settings(expectation, profile)
        return super().prepare(expectation, profile, launch_deadline=launch_deadline)

    def verify_mutation_source(self):
        if self.ordinary_global:
            self.scratch.verify(self.workspace)
            self.config_roots(allow_neutral_workspace=False)

    def bootstrap(self, deadline, expectation):
        require(self.workspace not in self.scratch.started, "ATTACHED_WORKSPACE_ALREADY_USED")
        self.scratch.started.add(self.workspace)
        self.unused_workspace(deadline=deadline)
        sid = "ses_" + uuid4().hex
        require(sid not in self.used_ids and self.lookup_session(sid) is None, "REUSED_ROOT_SESSION_ID")

        def before_create():
            if self.ordinary_global:
                require(all(expectation.get(key) == value for key, value in LIFECYCLE_SELECTION.items())
                        and expectation.get("empty_control") is True and not expectation.get("plugin")
                        and not expectation.get("commands"), "ORDINARY_GLOBAL_LIFECYCLE_ONLY")
                self.verify_settings(expectation, None)
            self.verify_host()
            self.verify_mutation_source()

        # Bind the create receipt to this request even if a different client creates a session concurrently.
        return self.create_root(deadline, expectation, requested_id=sid,
                                title="AC5 disposable run " + uuid4().hex, before_create=before_create)

    def verify_host(self):
        self.scratch.verify(self.workspace)
        if self.host_identity_error is not None:
            raise Blocked(self.host_identity_error)
        try:
            info = self.json("/api/info")
        except CONTROL_ERRORS:
            info = None
        if (self.host_pid is None or not isinstance(info, dict) or not positive(info.get("pid"))
                or not isinstance(info.get("version"), str)):
            self.host_identity_error = "ATTACHED_HOST_ID_UNVERIFIED"
        elif (info["version"], info["pid"]) != (VERSION, self.host_pid):
            self.host_identity_error = "ATTACHED_HOST_CHANGED"
        if self.host_identity_error is not None:
            raise Blocked(self.host_identity_error)

    def verify_session(self, sid):
        self.confirm_bootstrap(sid)
        # Recheck the lab projection for missing or duplicated roots before a mutation.
        matching = [item for item in self.inventory() if item["id"] == sid]
        require(len(matching) == 1, "SESSION_MISSING_FROM_STORE")
        self.check_identity(matching[0], sid)
        row = self.lookup_session(sid)
        require(row is not None, "SESSION_MISSING_FROM_STORE")
        self.check_identity(row, sid)

    def interrupt(self, sid, *, deadline: float | None = None, on_attempt: Callable[[], None] | None = None):
        if deadline is None:
            deadline = time.monotonic() + GRACE
        self.verify_session(sid)
        self.verify_host()
        require(time.monotonic() < deadline, "NATIVE_SETTLEMENT_DEADLINE")
        if on_attempt is not None:
            on_attempt()
        return super().interrupt(sid)


def present(path):
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    return True


def attached_system_path():
    require(sys.platform != "darwin", "MANAGED_PREFERENCES_PROVENANCE_UNVERIFIED")
    if os.name == "nt":
        base = Path(os.environ.get("ProgramData", r"C:\ProgramData"))
        require(base.is_absolute() and ".." not in base.parts, "SYSTEM_CONFIG_LOCATION_UNVERIFIED")
    else:
        base = Path("/etc")
    # Reserve the would-be native directory even when there is nothing to load.
    return real(base, "directory") / "opencode"


def managed_entries(system):
    if not present(system):
        return None, {}, {}
    real(system, "directory")
    with os.scandir(system) as children:
        names = set()
        for child in children:
            require(child.name in MANAGED_CONFIG_NAMES, "UNSUPPORTED_SYSTEM_CONFIG_ENTRY")
            names.add(child.name)
    if names:
        declared = Path(os.environ.get(MANAGED_CONFIG_ENV, ""))
        require(declared.is_absolute() and ".." not in declared.parts
                and declared == system, "MANAGED_CONFIG_DIRECTORY_AUTHORIZATION_REQUIRED")
        real(declared, "directory")
    preceding, trailing = {}, {}
    for name in MANAGED_CONFIG_NAMES:
        if name not in names:
            continue
        path = real(system / name, "file")
        with path.open("rb") as stream:
            raw = stream.read(128 * 1024 + 1)
        require(len(raw) <= 128 * 1024, "MANAGED_CONFIG_CONTENT_UNVERIFIED")
        value = parse_checked_config(raw.decode("utf-8"), static_source=True)
        # Only static deny policies (not agent permissions or other settings) are provable here.
        require(set(value) <= {"$schema", "policies"} and all(
            rule["action"] in MANAGED_POLICY_ACTIONS and rule["resource"] for rule in value.get("policies", [])
        ), "MANAGED_CONFIG_CONTENT_UNVERIFIED")
        digest = sha(raw)
        if "policies" in value:
            preceding[(path, "policy")] = ({"policies": value.pop("policies")}, digest)
        trailing[(path, "document")] = (value, digest)
    return system, dict(reversed(tuple(preceding.items()))), trailing


def attached_connection() -> tuple[int, str]:
    url = os.environ.get("AC5_OPENCODE_SERVER_URL")
    require(url, "ATTACHED_HOST_URL_REQUIRED")
    match = re.fullmatch(r"http://127\.0\.0\.1:([1-9][0-9]{0,4})", url or "")
    require(match is not None and int(match[1]) <= 65535, "ATTACHED_HOST_LOOPBACK_ORIGIN_REQUIRED")
    assert match is not None
    port = int(match[1])
    password = os.environ.get("OPENCODE_PASSWORD") or os.environ.get("OPENCODE_SERVER_PASSWORD")
    if not password:
        raise Blocked("ATTACHED_HOST_PASSWORD_REQUIRED")
    return port, password


def attached_lab_config():
    config = os.environ.get(LAB_CONFIG_ENV)
    require(config, "LAB_CONFIG_DIRECTORY_REQUIRED")
    path = Path(config or "")
    require(path.is_absolute() and ".." not in path.parts and path != path.parent, "UNSAFE_LAB_CONFIG_DIRECTORY")
    path = real(path, "directory")
    identity = evidence_identity(path)
    check_lab_config(path, identity)
    return path, identity


@dataclass(frozen=True)
class OrdinaryGlobalConfig:
    document: Path
    identity: tuple[tuple[tuple[int, int], tuple[int, int]], int, int, int, int, int]


def exact_path(value, path):
    # Path equality on Windows alone accepts case aliases; Path also collapses dot components.
    return value.replace("/", os.sep) == str(path)


def ordinary_global_identity(document):
    directory = document.parent
    try:
        real(document, "file")
    except FileNotFoundError:
        raise Blocked("ORDINARY_GLOBAL_SOURCE_MISSING") from None
    require(str(document.resolve(strict=True)) == str(document), "ORDINARY_GLOBAL_SOURCE_ALIAS")
    # These discovery roots aren't fully represented by /api/config. Check only existence and entry names.
    attached_ambient((directory.parent.parent,), (".agents", ".claude"))
    with os.scandir(directory) as entries:
        require(all(entry.name == document.name for entry in entries), "ORDINARY_GLOBAL_DIRECTORY_NOT_SINGLE_SOURCE")
    entry = document.lstat()
    require(entry.st_ino > 0, "ORDINARY_GLOBAL_SOURCE_IDENTITY_UNVERIFIED")
    return evidence_identity(directory), entry.st_dev, entry.st_ino, entry.st_size, entry.st_mtime_ns, entry.st_ctime_ns


def attached_lifecycle_config(declared):
    if declared is None:
        return attached_lab_config()
    require(not os.environ.get(LAB_CONFIG_ENV), "ATTACHED_CONFIG_MODE_CONFLICT")
    document = Path(declared)
    home = Path.home()
    require(home.is_absolute() and ".." not in home.parts and home != home.parent
            and not home.drive.startswith("\\\\") and document.name in MANAGED_CONFIG_NAMES
            and exact_path(declared, home / ".config" / "opencode" / document.name),
            "ORDINARY_GLOBAL_SOURCE_NOT_DEFAULT_PATH")
    return OrdinaryGlobalConfig(document, ordinary_global_identity(document))


def lab_config_root(lab_config):
    return lab_config.document.parent if isinstance(lab_config, OrdinaryGlobalConfig) else lab_config[0]


def check_attached_config(lab_config):
    if isinstance(lab_config, OrdinaryGlobalConfig):
        require(ordinary_global_identity(lab_config.document) == lab_config.identity, "ORDINARY_GLOBAL_SOURCE_DRIFT")
    else:
        check_lab_config(*lab_config)


def attached_managed_config(system, *, ordinary_global):
    if not ordinary_global:
        return managed_entries(system)
    if not present(system):
        return None, {}, {}
    with os.scandir(real(system, "directory")) as entries:
        # Effective Build rules do not attest to independently enforced system policy decisions.
        require(next(entries, None) is None, "ORDINARY_GLOBAL_MANAGED_LAYER_UNVERIFIED")
    return system, {}, {}


def ordinary_config_projection(sources, info, probe, diagnostic):
    agent = {"default_agent", "agents"}
    model = {"model", "providers"}
    integrations = {"plugins", "mcp", "commands", "skills", "instructions", "references", "websearch", "enterprise"}
    policy = {"policies", "permissions"}
    neutral = {"$schema": ("https://opencode.ai/config.json",), "update": ("disable", "notify"),
               "share": ("disabled", "manual"), "automations": (False,), "warming": (False,)}
    for name, fields, reason in (
        ("config_policy", policy, "ORDINARY_GLOBAL_POLICY_UNVERIFIED"),
        ("config_agent", agent, "ORDINARY_GLOBAL_CONFIG_AGENT_OVERRIDE"),
        ("config_model", model, "ORDINARY_GLOBAL_CONFIG_MODEL_OVERRIDE"),
        ("config_integrations", integrations, "ORDINARY_GLOBAL_CONFIG_INTEGRATION_OVERRIDE"),
    ):
        probe(name, lambda: require(not fields.intersection(info), reason))
    probe("config_settings", lambda: require(
        not (set(info) - policy - agent - model - integrations - neutral.keys())
        and all(type(info[key]) is type(values[0]) and info[key] in values
                for key, values in neutral.items() if key in info), "ORDINARY_GLOBAL_CONFIG_SETTING_UNVERIFIED"))
    if diagnostic:
        return None
    # Only approved, finite non-secret settings enter the current-smoke identity. No file bytes or raw document hash.
    return sha(canonical([row if row[0] != "ordinary-global" else [*row[:3], info] for row in sources]))


def attached_ambient(ancestors, names=("opencode.json", "opencode.jsonc", ".opencode", ".agents", ".claude",
                                     ".git", ".hg")):
    require(not any(present(base / name) for base in ancestors for name in names),
            "AMBIENT_CONFIG_DISCOVERY")


def attached_protected(target, lab, system):
    require(not overlaps(target, lab), "LAB_CONFIG_WORKSPACE_OVERLAP")
    require(not overlaps(target, system), "MANAGED_CONFIG_WORKSPACE_OVERLAP")
    require(not overlaps(lab, system), "LAB_AND_MANAGED_CONFIG_OVERLAP")


def attached_staging(parent, lab_config):
    root = attached_parent(parent)
    system = attached_system_path()
    attached_protected(root, lab_config_root(lab_config), system)
    check_attached_config(lab_config)
    attached_managed_config(system, ordinary_global=isinstance(lab_config, OrdinaryGlobalConfig))
    return root


def attached_parent(parent):
    require(parent.is_absolute() and ".." not in parent.parts and parent != parent.parent,
            "PREFLIGHT_LAB_ROOT_REQUIRED")
    root = real(parent, "directory")
    require(not overlaps(root, Path(__file__).resolve().parents[2]), "PREFLIGHT_LAB_CHECKOUT_OVERLAP")
    attached_ambient((root, *root.parents))
    return root


def check_lab_config(lab, identity):
    check_evidence_directory(lab, identity)
    require(next(lab.iterdir(), None) is None, "LAB_CONFIG_DIRECTORY_NOT_EMPTY")


def attached_host_pid(native, *, challenge):
    try:
        # Direct HTTPConnection does not follow redirects or use a proxy.
        if challenge:
            anonymous = Native(native.port, None, native.workspace)
            anonymous.model_free = native.model_free
            with anonymous.request("/api/info") as (_, response):
                if response.status == 429 or response.getheader("Retry-After") is not None:
                    raise Blocked("PROVIDER_RATE_LIMIT")
                require(response.status == 401, "ATTACHED_HOST_AUTH_CHALLENGE_UNVERIFIED")
        info = native.json("/api/info")
    except Blocked as error:
        if str(error) in {"NATIVE_HTTP_401", "NATIVE_HTTP_403"}:
            raise Blocked("ATTACHED_HOST_HTTP_AUTH_REJECTED") from None
        if str(error) == "PROVIDER_RATE_LIMIT":
            raise Blocked("ATTACHED_HOST_HTTP_RATE_LIMITED") from None
        raise
    except OSError:
        raise Blocked("ATTACHED_HOST_UNREACHABLE") from None
    require(isinstance(info, dict) and info.get("version") == VERSION, "ATTACHED_HOST_VERSION_MISMATCH")
    require(positive(info.get("pid")), "ATTACHED_HOST_ID_UNVERIFIED")
    return info["pid"]


def attached_opener(*, model_free=False, connection=None, lab_config=None):
    port, password = attached_connection() if connection is None else connection
    if lab_config is None:
        lab_config = attached_lab_config()
    pid = None
    used_ids: set[str] = set()

    @contextmanager
    def opening(workspace, _profile, _host, *, launch_deadline):
        nonlocal pid
        scratch = _ATTACHED_SCRATCH.get()
        if scratch is None:
            raise Blocked("ATTACHED_FRESH_LAB_REQUIRED")
        scratch.verify(workspace)
        require(workspace not in scratch.started, "ATTACHED_WORKSPACE_ALREADY_USED")
        require(time.monotonic() < launch_deadline, "BUSINESS_DEADLINE")
        native = AttachedNative(port, password, workspace, used_ids, scratch, lab_config)
        native.config_roots()
        native.model_free = model_free
        observed_pid = attached_host_pid(native, challenge=pid is None)
        require(pid is None or pid == observed_pid, "ATTACHED_HOST_CHANGED")
        pid = observed_pid
        native.host_pid = pid
        native.provenance = {"mode": "attached", "reported_version": VERSION}
        try:
            yield native
        finally:
            if native._bootstrapped_root is not None:
                used_ids.add(native._bootstrapped_root[0])

    return opening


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


def message_usage(messages, expectation):
    """The tagged projection stores one assistant per step, but can reuse its ID on retry."""
    counts: Counter[str] = Counter(dict.fromkeys(FIELDS, 0))
    cost, incomplete, problems, trace = 0.0, False, set(), []
    turns, user, seen = [], None, set()
    for msg in messages:
        mid, kind = msg["id"], msg["type"]
        require(id_is(mid, "msg_") and mid not in seen, "MESSAGE_IDENTITY_MISMATCH")
        seen.add(mid)
        if kind == "user":
            require(user is None, "UNEXPECTED_USER_INPUT")
            user = msg
        elif kind == "idle":
            require(user is not None and msg["outcome"] in OUTCOMES, "UNBOUND_TERMINAL_MESSAGE")
            turns.append((user, msg))
            user = None
        elif kind in {"assistant", "compaction"}:
            require(user is not None, "UNBOUND_USAGE_MESSAGE")
            route = model_ref(msg.get("model"))
            row = {"type": kind, "message_id": mid, "native_model": route}
            if kind == "assistant":
                agent = msg.get("agent")
                row["native_agent"] = agent if identifier(agent) else None
                if route != expectation["model"] or agent != expectation["agent"]:
                    problems.add("EFFECTIVE_STEP_MODEL_OR_AGENT_DRIFT")
                retry = msg.get("retry")
                require(retry is None or isinstance(retry, dict), "NATIVE_PROJECTION_SCHEMA_INVALID")
                if retry:
                    problems.add("NATIVE_RETRY_SCHEDULED")
                    if provider_limit(retry.get("error", {})):
                        problems.add("PROVIDER_RATE_LIMIT")
                finish = msg.get("finish")
                times = msg["time"]
                require(isinstance(times, dict), "NATIVE_PROJECTION_SCHEMA_INVALID")
                complete = (type(times.get("completed")) is int
                            and finish in {"stop", "length", "tool-calls", "content-filter", "error", "unknown"})
                row["finish"] = finish if complete else None
                if finish in {"error", "unknown", "content-filter"} and not msg.get("error"):
                    problems.add("STEP_OUTCOME_UNVERIFIED")
            else:
                complete = msg["status"] in {"completed", "failed"}
                if complete and route != expectation["model"]:
                    problems.add("COMPACTION_ROUTE_UNOBSERVED")
            if msg.get("error") and provider_limit(msg["error"]):
                problems.add("PROVIDER_RATE_LIMIT")
            if "tokens" in msg:
                row["tokens"] = tokens(msg["tokens"])
                counts.update(row["tokens"])
            price = msg.get("cost")
            priced = type(price) in {int, float} and math.isfinite(price) and price >= 0
            incomplete |= not complete or "tokens" not in msg or not priced
            if priced:
                cost += price
            trace.append(row)
        else:
            require(kind in {"system", "skill"}, "UNEXPECTED_TRANSCRIPT_MESSAGE")
        if kind == "idle" and msg.get("error") and provider_limit(msg["error"]):
            problems.add("PROVIDER_RATE_LIMIT")
    return dict(counts), cost, incomplete, problems, trace, turns, user


def observe(native, sid, workspace, expectation, actions, seconds, allowance, metric,
            *, clock=time.monotonic, grace: float = GRACE, smoke_interrupt=False,
            launch_deadline=float("inf"), between_actions=None):
    """One verified root and budget; resources are authoritative, SSE is a positive-only tripwire."""
    native.confirm_bootstrap(sid)
    attached = getattr(native, "attached", False)
    t0 = clock()
    seconds = min(seconds, launch_deadline - t0)
    require(seconds > 0, "BUSINESS_DEADLINE")
    cutoff = t0 + seconds
    if isinstance(actions, str):
        actions = [{"kind": "prompt", "text": actions}]
    result: dict[str, Any] = {
        "session_id": sid, "actions": [], "configured_model_ref": expectation["model"], "interrupts": {},
        "termination": NOT_OBSERVED, "native_outcome": None, "usage": NOT_OBSERVED, "tokens": None,
        "assistant_step_receipt_ids": [],
    }
    issues, asks, forms, children = set(), set(), set(), set()
    owned_active: set[str] = set()
    interrupt_jobs: dict[str, Any] = {}
    interrupt_attempted = threading.Event()
    alerts: set[str] = set()
    alert_lock, listener_done = threading.Lock(), threading.Event()
    prior: list[dict[str, Any]] = []
    trace: list[dict[str, Any]] = []
    counters = dict.fromkeys(FIELDS, 0)
    elapsed = stop = stop_at = stop_tokens = None
    prior_idle = -1
    before_action = None
    saw_active = False

    def event(item):
        if not isinstance(item, dict) or not isinstance(item.get("data"), dict):
            return
        kind, data = item.get("type"), item.get("data", {})
        if not isinstance(kind, str):
            return
        if kind == "session.retry.scheduled" and data.get("sessionID") == sid:
            reason = "PROVIDER_RATE_LIMIT" if provider_limit(data.get("error", {})) else "NATIVE_RETRY_SCHEDULED"
        elif kind in {"permission.asked", "permission.replied"} and data.get("sessionID") == sid:
            reason = "NATIVE_PERMISSION_PENDING"
        elif attached and (kind in {"session.created", "session.deleted", "session.forked"}
                           or kind in DRIFT and kind.startswith("session.")) and (
                data.get("sessionID") or data.get("id")) != sid:
            return
        elif kind in DRIFT | {"session.deleted", "session.forked"} or (
                kind == "session.created" and data.get("sessionID") != sid):
            reason = "NATIVE_SETTINGS_OR_LINEAGE_DRIFT"
        else:
            return
        with alert_lock:
            if not listener_done.is_set():
                alerts.add(reason)

    def live_guard():
        with alert_lock:
            if alerts:
                raise Blocked("PROVIDER_RATE_LIMIT" if "PROVIDER_RATE_LIMIT" in alerts else min(alerts))

    def response(queue, deadline, *, monitor=False, stamp=False) -> Any:
        while (remaining := deadline - clock()) > 0:
            if monitor:
                live_guard()
            try:
                ok, payload = queue.get(timeout=min(remaining, 0.05))
            except Empty:
                continue
            observed_at = clock()
            if observed_at >= deadline:
                break
            if not ok:
                raise Blocked(payload)
            return (payload, observed_at) if stamp else payload
        raise Blocked("TIME_LIMIT" if deadline == cutoff else "NATIVE_SETTLEMENT_DEADLINE")

    def call(func, deadline, *, monitor=False, stamp=False):
        require(clock() < deadline, "TIME_LIMIT" if deadline == cutoff else "NATIVE_SETTLEMENT_DEADLINE")
        if monitor:
            live_guard()
        return response(spawn_job(func), deadline, monitor=monitor, stamp=stamp)

    def account(counts):
        nonlocal counters
        counters = {k: max(counters[k], counts[k]) for k in FIELDS}

    def budget(counts):
        if metric_total(counts, metric) >= allowance:
            raise Blocked("TOKEN_LIMIT")
        if issues:
            raise Blocked("PROVIDER_RATE_LIMIT" if "PROVIDER_RATE_LIMIT" in issues else min(issues))

    def root_info(info):
        counts = tokens(info["tokens"])
        account(counts)
        if (info.get("agent") != expectation["agent"] or model_ref(info.get("model")) != expectation["model"]
                or info.get("permissions") or info.get("revert")):
            issues.add("NATIVE_SETTINGS_OR_LINEAGE_DRIFT")
        return counts

    def request_interrupt(session, deadline):
        result["interrupts"][session] = None
        interrupt_jobs[session] = spawn_job(partial(native.interrupt, session, **(
            {"deadline": deadline, "on_attempt": interrupt_attempted.set} if attached else {})))

    def collect_interrupt(session, deadline):
        try:
            result["interrupts"][session] = response(interrupt_jobs[session], deadline)
        except Blocked as error:
            issues.update({str(error), "NATIVE_INTERRUPT_REQUEST_UNVERIFIED"})

    def scoped_sample(read):
        nonlocal saw_active
        active = read(native.active)
        items, observed_at = read(native.inventory, stamp=True)
        indexed = {row["id"]: row for row in items}
        require(sid in indexed, "SESSION_MISSING_FROM_STORE")
        native.check_identity(indexed[sid], sid)
        if attached:
            # Keep proven root activity even if a different active ID cannot be classified.
            owned_active.clear()
            if sid in active:
                owned_active.add(sid)
                saw_active = True
            scoped = native.extend_scoped_inventory(sid, indexed, active, read)
            active = {key: value for key, value in active.items() if key in indexed}
        else:
            scoped = {sid}
            while new := {key for key, row in indexed.items() if key not in scoped
                          and row.get("parentID") in scoped and Path(row["location"]["directory"]) == workspace}:
                scoped.update(new)
            owned_active.clear()
            owned_active.update(scoped & active.keys())
            saw_active |= sid in owned_active
        children.update(scoped - {sid})
        if interrupt_jobs and not attached:
            for child in sorted(owned_active - {sid} - interrupt_jobs.keys()):
                request_interrupt(child, None)
        return indexed[sid], active, indexed, scoped, observed_at

    def record_terminal(info, observed_at):
        nonlocal candidate, terminal_at, saw_active
        times = info["time"]
        require(isinstance(times, dict), "NATIVE_PROJECTION_SCHEMA_INVALID")
        if type(times.get("idle")) is int and times["idle"] > prior_idle:
            terminal_at = observed_at
            candidate = times.get("busy"), times["idle"], info.get("outcome")
        elif attached and type(times.get("busy")) is int and times["busy"] > max(0, prior_idle) and not info.get("outcome"):
            # The live projection can expose a new busy turn before its first active-set sample.
            saw_active = True

    def control(read, *, check_budget, idle_reason=None, capture_terminal=False):
        root, active, indexed, scoped, observed_at = scoped_sample(read)
        if capture_terminal:
            record_terminal(root, observed_at)
        counts = root_info(root)
        if check_budget:
            budget(counts)
        require(set(indexed) == scoped and set(active) <= scoped, "UNSCOPED_SESSION_ACTIVITY")
        require(not children, "NON_SINGLETON_FAMILY_UNSUPPORTED")
        if idle_reason is not None:
            require(not active, idle_reason)
        if capture_terminal and candidate is not None:
            # Settlement will recheck pending resources; don't spend the poll deadline on them.
            return root, bool(active), False, False
        pending, questions = read(lambda: native.pending(sid))
        asks.update(p["id"] for p in pending)
        forms.update(f["id"] for f in questions)
        return root, bool(active), bool(pending), bool(questions)

    def transcript(messages, ack, action, *, final=False):
        nonlocal trace
        counts, cost, incomplete, problems, rows, turns, pending = message_usage(messages, expectation)
        account(counts)
        trace = rows
        issues.update(problems)
        require(messages[:len(prior)] == prior, "PREDECESSOR_TRANSCRIPT_DRIFT")
        require(len(turns) <= len(result["actions"]), "UNEXPECTED_NATIVE_EXECUTION")
        current = turns[-1] if len(turns) == len(result["actions"]) else None
        require(not current or pending is None, "UNEXPECTED_USER_INPUT")
        user = current[0] if current else pending
        if user is not None and action["kind"] == "prompt":
            require(user["id"] == ack and user["text"] == action["text"], "PROMPT_PROJECTION_MISMATCH")
        if final:
            require(current and messages[-1] == current[1], "TERMINAL_MESSAGE_UNCONFIRMED")
        return counts, cost, incomplete, current

    def settle(deadline, ack, action, candidate=None, *, check_budget=False):
        read = partial(call, deadline=deadline, monitor=check_budget)
        read(lambda: native.wait(sid, max(0.01, deadline - clock())))
        info = read(lambda: native.info(sid))
        counts = root_info(info)
        if check_budget:
            budget(counts)
        messages = read(lambda: native.messages(sid))
        projected, cost, incomplete, turn = transcript(messages, ack, action, final=True)
        if check_budget:
            budget(projected)
        if turn is None:
            raise Blocked("TERMINAL_MESSAGE_UNCONFIRMED")
        outcome, times = info["outcome"], info["time"]
        busy, idle = times["busy"], times["idle"]
        require(type(busy) is int and type(idle) is int and idle > prior_idle
                and busy <= turn[1]["time"]["created"] <= idle and outcome == turn[1]["outcome"]
                and (candidate is None or candidate == (busy, idle, outcome)), "TERMINATION_UNCONFIRMED")
        require(read(lambda: native.inbox(sid)) == [], "PENDING_INBOX_UNCONFIRMED")
        stored, *activity = control(read, check_budget=check_budget, idle_reason="NATIVE_STILL_ACTIVE_OR_PENDING")
        require(not any(activity), "NATIVE_STILL_ACTIVE_OR_PENDING")
        require(stored == info, "TERMINAL_RESOURCE_DRIFT")
        require(read(lambda: native.info(sid)) == info, "TERMINAL_RESOURCE_DRIFT")
        if attached:
            read(native.verify_host)
        return info, messages, counts, projected, cost, incomplete, turn

    def reason(error):
        return ("OPERATOR_INTERRUPTED" if isinstance(error, KeyboardInterrupt) else
                str(error) if isinstance(error, Blocked) else "NATIVE_TRANSPORT_OR_SCHEMA_ERROR")

    thread = threading.Thread(target=native.events, args=(event, listener_done), daemon=True)
    thread.start()
    try:
        for index, action in enumerate(actions):
            ack = None
            dispatch = None
            settled = None
            terminal_at = None
            candidate = None
            detail: dict[str, Any] = {"kind": action["kind"], "command": action.get("name"),
                                      "admitted": False, "terminal": None}
            try:
                if index and between_actions is not None:
                    call(between_actions, cutoff, monitor=True)
                read_live = partial(call, deadline=cutoff, monitor=True)
                stored, *activity = control(read_live, check_budget=True, idle_reason="ACTION_PREFLIGHT_NOT_IDLE")
                require(not any(activity)
                        and call(lambda: native.inbox(sid), cutoff, monitor=True) == [],
                        "ACTION_PREFLIGHT_NOT_IDLE")
                if index:
                    require(stored == before_action and read_live(lambda: native.messages(sid)) == prior
                            and call(lambda: native.info(sid), cutoff, monitor=True) == before_action,
                            "PREDECESSOR_TRANSCRIPT_DRIFT")
                else:
                    require(not any(tokens(stored["tokens"]).values()) and not stored.get("outcome")
                            and not stored["time"].get("busy") and not stored["time"].get("idle")
                            and not read_live(lambda: native.messages(sid)), "NATIVE_ROOT_NOT_FRESH")
                live_guard()
                require(clock() < cutoff, "TIME_LIMIT")
                result["actions"].append(detail)
                result.update(termination=NOT_OBSERVED, native_outcome=None, usage=NOT_OBSERVED, tokens=None,
                              assistant_step_receipt_ids=[])
                elapsed = None

                def submit():
                    if attached:
                        native.verify_session(sid)
                        native.verify_host()
                        native.verify_mutation_source()
                    require(clock() < cutoff, "TIME_LIMIT")
                    return (native.command(sid, action["name"], action["text"]) if action["kind"] == "command"
                            else native.prompt(sid, action["text"]))

                dispatch = spawn_job(submit)
                ack = response(dispatch, cutoff, monitor=True)
                require(ack is True if action["kind"] == "command" else id_is(ack, "msg_"),
                        "ACTION_ADMISSION_UNVERIFIED")
                detail["admitted"] = True
                while True:
                    info, observed_at = read_live(lambda: native.info(sid), stamp=True)
                    record_terminal(info, observed_at)
                    budget(root_info(info))
                    if candidate is None:
                        messages = read_live(lambda: native.messages(sid))
                        projected, _, _, _ = transcript(messages, ack, action)
                        budget(projected)
                        _, active, permission, question = control(read_live, check_budget=True, capture_terminal=True)
                        if candidate is None:
                            require(not permission, "NATIVE_PERMISSION_PENDING")
                            if active and smoke_interrupt and (question or metric_total(projected, metric) > 0):
                                raise Blocked("SMOKE_INTERRUPT")
                            require(not question, "NATIVE_FORM_PENDING")
                            listener_done.wait(max(0, min(0.10, cutoff - clock())))
                            continue
                    assert terminal_at is not None
                    settled = settle(terminal_at + grace, ack, action, candidate, check_budget=True)
                    break
            except (*CONTROL_ERRORS, KeyboardInterrupt) as error:
                stop, stop_at, stop_tokens = reason(error), clock() - t0, metric_total(counters, metric)
                if stop not in {"TOKEN_LIMIT", "TIME_LIMIT", "SMOKE_INTERRUPT"}:
                    issues.add(stop)
                if stop in {"SESSION_IDENTITY_MISMATCH", "ROOT_LINEAGE_MISMATCH", "SESSION_MISSING_FROM_STORE"} or (
                        attached and stop in {"SESSION_INVENTORY_INVALID", "ATTACHED_HOST_CHANGED",
                                             "ATTACHED_HOST_ID_UNVERIFIED"}):
                    break
                if dispatch is None and not owned_active:
                    break
                deadline = clock() + grace
                if dispatch is not None or sid in owned_active:
                    request_interrupt(sid, deadline)
                for child in sorted(owned_active - {sid}):
                    request_interrupt(child, deadline)
                if sid in interrupt_jobs:
                    collect_interrupt(sid, deadline)
                if attached and not interrupt_attempted.is_set():
                    break
                if dispatch is None:
                    result.update(termination=NOT_OBSERVED, native_outcome=None, usage=NOT_OBSERVED, tokens=None,
                                  assistant_step_receipt_ids=[])
                    elapsed = None
                try:
                    if dispatch is not None:
                        if ack is None:
                            # Never replay a timed-out submission. It may already have reached the host.
                            ack = response(dispatch, deadline)
                            detail["admitted"] = (ack is True if action["kind"] == "command" else id_is(ack, "msg_"))
                            if result["interrupts"][sid] is False:
                                scoped_sample(partial(call, deadline=deadline))
                                if sid in owned_active:
                                    request_interrupt(sid, deadline)
                                    collect_interrupt(sid, deadline)
                        require(detail["admitted"], "ACTION_ADMISSION_UNVERIFIED")
                        settled = settle(deadline, ack, action, candidate)
                        if terminal_at is None:
                            terminal_at = clock()
                except (*CONTROL_ERRORS, KeyboardInterrupt) as error:
                    issues.add(reason(error))
                finally:
                    for child in sorted(interrupt_jobs.keys() - {sid}):
                        collect_interrupt(child, deadline)
            if settled is None:
                break
            info, messages, counts, projected, cost, incomplete, turn = settled
            outcome = info["outcome"]
            assert terminal_at is not None
            elapsed = terminal_at - t0
            result.update(termination=PASS, native_outcome=outcome)
            detail.update(terminal=outcome, delivered_id=turn[0]["id"], terminal_seconds=elapsed)
            if incomplete:
                issues.add("FINAL_USAGE_INCOMPLETE")
            elif counts != projected or counts != counters or type(info.get("cost")) not in {int, float} or not math.isclose(
                    cost, info["cost"], rel_tol=1e-9, abs_tol=1e-12):
                issues.add("SESSION_USAGE_NOT_ATTRIBUTABLE")
            elif outcome == "succeeded" and not any(
                    msg["type"] == "assistant" for msg in messages[len(prior):]):
                issues.add("NO_NATIVE_STEP_OBSERVED")
            else:
                result.update(usage=PASS, tokens=counts)
                current_ids = {msg["id"] for msg in messages[len(prior):]}
                result["assistant_step_receipt_ids"] = [
                    row["message_id"] for row in trace if row["message_id"] in current_ids
                    and row["type"] == "assistant" and row["native_agent"] == expectation["agent"]
                    and row["native_model"] == expectation["model"] and metric_total(row["tokens"], metric) > 0
                ]
            if outcome == "succeeded" and any(msg.get("error") for msg in messages[len(prior):]):
                issues.add("SUCCESS_CONFLICTS_WITH_MESSAGE_ERROR")
            if outcome == "interrupted" and result["interrupts"].get(sid) is not True:
                issues.add("NATIVE_INTERRUPT_NOT_ATTRIBUTABLE")
            prior, prior_idle, before_action = messages, info["time"]["idle"], info
            with alert_lock:
                issues.update(alerts)
            if issues or stop or outcome != "succeeded":
                break
    finally:
        with alert_lock:
            listener_done.set()
            issues.update(alerts)

    spent = None if result["tokens"] is None else metric_total(result["tokens"], metric)
    terminal, interrupted = result["native_outcome"], result["interrupts"].get(sid) is True
    controlled = result["termination"] == PASS and not issues
    completed = controlled and stop is None and terminal == "succeeded" and len(result["actions"]) == len(actions)
    budget_stop = controlled and (stop == "TIME_LIMIT" or
                                  stop == "TOKEN_LIMIT" and spent is not None and spent >= allowance)
    smoke_candidate = (controlled and terminal == "interrupted" and interrupted and saw_active
                       and elapsed is not None and spent is not None and spent > 0)
    if attached:
        smoke_candidate = (smoke_candidate and smoke_interrupt and stop_at is not None and stop_at < seconds
                           and (stop == "SMOKE_INTERRUPT" or stop == "TOKEN_LIMIT" and budget_stop))
        result["cancellation_receipt"] = (
            "CONFIRMED" if interrupted and result["termination"] == PASS and terminal == "interrupted" else
            "ATTEMPTED_UNCONFIRMED" if interrupt_attempted.is_set() else "SKIPPED")
    else:
        smoke_candidate = (smoke_candidate and stop == "SMOKE_INTERRUPT" and elapsed is not None and elapsed < seconds
                           and spent is not None and spent < allowance)
    smoke_success = smoke_candidate and bool(result["assistant_step_receipt_ids"])
    result.update(status=PASS if completed and spent is not None else
                  FAIL if budget_stop or controlled and terminal == "failed" else NOT_OBSERVED,
                  control=PASS if controlled else NOT_OBSERVED, smoke_success=smoke_success,
                  can_continue=spent is not None and (completed or budget_stop and terminal == "interrupted" and interrupted),
                  blocker=("PROVIDER_RATE_LIMIT" if "PROVIDER_RATE_LIMIT" in issues else
                           "NATIVE_RETRY_SCHEDULED" if "NATIVE_RETRY_SCHEDULED" in issues else
                           "SMOKE_ASSISTANT_STEP_UNOBSERVED" if smoke_candidate and not smoke_success else
                           stop or (min(issues) if issues else "NATIVE_EXECUTION_FAILED" if terminal == "failed" else None)),
                  issues=sorted(issues), stop_reason=stop, stop_seconds=stop_at, stop_tokens=stop_tokens,
                  seconds=elapsed, observation_window_seconds=clock() - t0, token_metric=metric,
                  token_limit=allowance, seconds_limit=seconds, observed_metric=spent,
                  token_overshoot=None if spent is None else max(0, spent - allowance),
                  time_overshoot=None if elapsed is None else max(0, elapsed - seconds),
                  child_session_ids=sorted(children), permission_request_ids=sorted(asks),
                  form_request_ids=sorted(forms), active_observed=saw_active,
                  permission_request_observed=bool(asks) or "NATIVE_PERMISSION_PENDING" in alerts,
                  permission_reply_sent=False, admitted_submissions=sum(a["admitted"] for a in result["actions"]),
                  observed_counters=counters, native_derived_total=metric_total(counters, "native_total"),
                  observed_step_count=sum(row["type"] == "assistant" for row in trace),
                  retry_observability="POSITIVE_ONLY_NOT_EXHAUSTIVE")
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
    require(all(digest(expectation.get(k)) for k in ("config_sha256", "permission_sha256", "plugin_sha256")),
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


def checked_config(path, *, static_source=False):
    return parse_checked_config(path.read_text(encoding="utf-8"), static_source=static_source)


def parse_checked_config(text, *, static_source=False):
    if static_source:
        # Native substitution runs before JSONC parsing, including inside block comments.
        require(not re.search(r"(?i)\{\s*(env|file)\s*:", text), "DYNAMIC_CONFIG_SOURCE_UNAPPROVED")
    # Skip comments and trailing commas outside quoted strings only.
    text = re.sub(r'"(?:\\.|[^"\\])*"|//[^\n]*|/\*[\s\S]*?\*/',
                  lambda m: m[0] if m[0].startswith('"') else " ", text)
    text = re.sub(r'"(?:\\.|[^"\\])*"|,(?=\s*[}\]])',
                  lambda m: m[0] if m[0].startswith('"') else "", text)
    value = read_json(text)
    checked_config_info(value)
    return value


def checked_config_info(value):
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


def load_recipe(manifest, *, attached=False):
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
    host = doc["host"]
    if attached:
        require(host == {"version": VERSION, "tag_commit": TAG_COMMIT}, "ATTACHED_HOST_PIN_INVALID")
        profile = None, {}
        binary_inputs = []
    else:
        profile = host_recipe(host, base)
        checked_profile(*profile)
        binary_inputs = [Path(host["binary"])]
    arms = doc["arms"]
    names([arm["id"] for arm in arms])
    require(len({arm["id"].casefold() for arm in arms}) == len(arms), "ARM_NAME_ALIAS")
    settings = doc["settings"]
    settings_recipe(settings)
    if not attached:
        env_prefix = settings["model"]["providerID"].upper().replace("-", "_")
        require(set(host["host_environment"]) <= {env_prefix + "_API_KEY", env_prefix + "_TOKEN"},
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
    all_roots = [baseline[0], *(path for path, _ in overlays.values())]
    if profile[0] is not None:
        all_roots.append(profile[0])
    require(not any(overlaps(a, b) for i, a in enumerate(all_roots) for b in all_roots[i + 1:])
             and not any(source.is_relative_to(root) for root in all_roots for source in
                         (manifest, node, *binary_inputs, *suite_inputs.values(), *pinned_files)),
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


def evidence_identity(folder):
    try:
        folder = real(folder, "directory")
        entries = [path.lstat() for path in (folder.parent, folder)]
    except (OSError, Blocked):
        raise Blocked("EVIDENCE_DIRECTORY_DRIFT") from None
    require(all(entry.st_ino > 0 and stat.S_ISDIR(entry.st_mode)
                and not getattr(entry, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                for entry in entries), "EVIDENCE_DIRECTORY_DRIFT")
    parent, current = ((entry.st_dev, entry.st_ino) for entry in entries)
    return parent, current


def check_evidence_directory(folder, identity):
    # This compares filesystem identities, not an atomic check-and-open.
    require(evidence_identity(folder) == identity, "EVIDENCE_DIRECTORY_DRIFT")


def publish(folder, public_manifest, report, identity):
    check_evidence_directory(folder, identity)
    events = {arm["event_file"]: arm["event_sha256"] for arm in report["arms"] if "event_file" in arm}
    require({p.name for p in folder.iterdir()} == set(events) and
            all(file_sha(real(folder / name, "file")) == expected for name, expected in events.items()),
            "EVIDENCE_DIRECTORY_DRIFT")
    check_evidence_directory(folder, identity)
    write_json(folder / "manifest.json", public_manifest)
    check_evidence_directory(folder, identity)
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
    check_evidence_directory(folder, identity)
    with (folder / "results.md").open("x", encoding="utf-8") as stream:
        stream.write("\n".join(lines))
    check_evidence_directory(folder, identity)
    evidence = {p.name: file_sha(real(p, "file")) for p in sorted(folder.iterdir())}
    check_evidence_directory(folder, identity)
    write_json(folder / "sha256.json", evidence)


def public_inputs(doc, raw_hash):
    attached = "binary_sha256" not in doc["host"]
    return {
        "schema": 2, "source_sha256": raw_hash, "objective_sha256": sha(doc["objective"].encode()),
        "baseline_sha256": doc["baseline"]["sha256"],
        "host": ({**doc["host"], "mode": "attached"} if attached else
                 {k: doc["host"][k] for k in ("version", "tag_commit", "binary_sha256")}),
        "profile_sha256": None if attached else doc["host"]["profile"]["sha256"],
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


@contextmanager
def run_scratch(parent, attached_receipt=None, *, arm_ids=()):
    if attached_receipt is None:
        with tempfile.TemporaryDirectory(prefix="ac5-run-", dir=parent) as temporary:
            yield real(Path(temporary), "directory")
        return
    root = real(parent, "directory") / ("ac5-attached-" + uuid4().hex)
    root.mkdir(mode=0o700, exist_ok=False)
    identity = evidence_identity(root)
    scratch = _AttachedScratch(root, identity, arm_ids)
    token = _ATTACHED_SCRATCH.set(scratch)
    try:
        yield root
    finally:
        scratch.live = False
        _ATTACHED_SCRATCH.reset(token)
        if attached_receipt["cleanup"] != NOT_OBSERVED:
            try:
                check_evidence_directory(root, identity)
                shutil.rmtree(root)
                attached_receipt["cleanup"] = PASS
            except (OSError, Blocked):
                attached_receipt["cleanup"] = NOT_OBSERVED
        if attached_receipt["cleanup"] != PASS:
            attached_receipt["retained_scratch_root"] = str(root)


PREFLIGHT_CHECKS = ("preparation", "lab_config", "managed_config", "connection_input", "target_scope",
                    "staging", "host", "sessions", "source_scope", "workspace", "config", "agents",
                    "effective_permissions", "saved_permissions", "plugins", "commands", "mcp",
                    "host_identity", "integrity", "cleanup")
ORDINARY_GLOBAL_CHECKS = ("config_policy", "config_agent", "config_model", "config_integrations", "config_settings",
                          "agent_projection", "effective_agent", "effective_model", "source_integrity")
PREFLIGHT_ERRORS = CONTROL_ERRORS + (RecursionError, OverflowError)


def preflight_report(*, ordinary_global=False) -> dict[str, Any]:
    checks = (*PREFLIGHT_CHECKS, *ORDINARY_GLOBAL_CHECKS) if ordinary_global else PREFLIGHT_CHECKS
    return {"mode": "attached_model_free_preflight", "version_pin": VERSION, "worker_completion": NOT_RUN,
            "config_mode": "ordinary_global_lifecycle_only" if ordinary_global else "empty_isolated_lab",
            "technical_smoke": NOT_RUN, "campaign": NOT_RUN,
            "checks": {name: gate(NOT_RUN, "PREFLIGHT_PREREQUISITE_NOT_VERIFIED") for name in checks}}


def attached_preflight(parent, deadline, report, lock, cancelled, ordinary_global_config=None):
    checks = report["checks"]
    stopped = False

    def may_start():
        return not cancelled.is_set() and time.monotonic() < deadline

    def record(name, status, reason=None):
        with lock:
            checks[name] = gate(status, reason)

    def check(name, probe):
        nonlocal stopped
        with lock:
            if stopped or cancelled.is_set():
                return None
            if not may_start():
                report["blocker"] = "PREFLIGHT_INTERRUPTED_OR_DEADLINE"
                stopped = True
                return None
            checks[name] = gate(NOT_OBSERVED, "PREFLIGHT_CHECK_UNCONFIRMED")
        try:
            value = probe()
        except PREFLIGHT_ERRORS as error:
            code = str(error) if isinstance(error, Blocked) else "NATIVE_SCHEMA_OR_LOCAL_IO_UNVERIFIED"
            stopped = code in {"PROVIDER_RATE_LIMIT", "ATTACHED_HOST_HTTP_RATE_LIMITED", "PREFLIGHT_DEADLINE"}
            unobserved = (stopped or name in {"source_scope", "host", "host_identity"} or not isinstance(error, Blocked)
                          or code.startswith("NATIVE_HTTP_") or ordinary_global_config is not None and code in {
                              "AGENT_INVENTORY_UNVERIFIED", "ORDINARY_GLOBAL_BUILD_PROJECTION_UNVERIFIED",
                              "EFFECTIVE_PERMISSION_RULES_UNVERIFIED"})
            record(name, NOT_OBSERVED if unobserved else FAIL, code)
            return None
        record(name, PASS)
        return value

    root = check("preparation", lambda: attached_parent(parent))
    lab = check("lab_config", lambda: attached_lifecycle_config(ordinary_global_config))
    connection: tuple[int, str] | None = check("connection_input", attached_connection)

    def check_managed():
        system = attached_system_path()
        if lab is not None:
            require(not overlaps(lab_config_root(lab), system), "LAB_AND_MANAGED_CONFIG_OVERLAP")
        attached_managed_config(system, ordinary_global=ordinary_global_config is not None)
        return system

    managed = check("managed_config", check_managed)
    target = None
    if root is not None and lab is not None and managed is not None:
        def target_scope():
            attached_protected(root, lab_config_root(lab), managed)
            return root

        target = check("target_scope", target_scope)
    if target is None or connection is None or lab is None or managed is None:
        if ordinary_global_config is not None and connection is not None and (lab is None or managed is None):
            # /api/info is independent of scratch and does not initialize a requested Location.
            def host_only():
                port, password = connection
                native = Native(port, password, parent)
                native.model_free = True
                return attached_host_pid(native, challenge=True)

            check("host", host_only)
        return

    cleanup = {"cleanup": NOT_RUN}
    with ExitStack() as stack:
        def prepare():
            root = attached_staging(target, lab)
            with lock:
                require(may_start(), "PREFLIGHT_DEADLINE")
                checks["cleanup"] = gate(NOT_OBSERVED, "ATTACHED_SCRATCH_CLEANUP_UNCONFIRMED")
            scratch = stack.enter_context(run_scratch(root, cleanup))
            workspace = scratch / "work"
            require(may_start(), "PREFLIGHT_DEADLINE")
            allocate_attached_lab(workspace)
            config = workspace / "opencode.json"
            require(may_start(), "PREFLIGHT_DEADLINE")
            cleanup["cleanup"] = NOT_OBSERVED
            # Neutral document proves native project config discovery without changing policy.
            write_json(config, {})
            return scratch, workspace, config, config.lstat()

        prepared = check("staging", prepare)
        if prepared is not None:
            scratch, workspace, config, original_config = prepared

            def unchanged():
                tracker = _ATTACHED_SCRATCH.get()
                if tracker is None:
                    raise Blocked("PREFLIGHT_STAGING_DRIFT")
                tracker.verify(workspace)
                require({p.name for p in scratch.iterdir()} == {"work"}
                        and {p.name for p in workspace.iterdir()} == {"opencode.json"}
                        and os.path.samestat(original_config, real(config, "file").lstat()),
                        "PREFLIGHT_STAGING_DRIFT")
                with real(config, "file").open("rb") as stream:
                    require(stream.read(4) == b"{}\n", "PREFLIGHT_STAGING_DRIFT")
                return True

            if check("integrity", unchanged):
                native = check("host", lambda: stack.enter_context(
                    attached_opener(model_free=True, connection=connection, lab_config=lab)(
                        workspace, None, None, launch_deadline=deadline)))
                if native is not None:
                    check("sessions", lambda: native.unused_workspace(deadline=deadline))
                    native.inspect_settings({"agent": "build", "empty_control": True}, None, check, diagnostic=True)
                    if native.ordinary_global:
                        check("source_integrity", native.config_roots)
                    check("host_identity", native.verify_host)
            # Local reconciliation is safe even after the host requests a rate-limit stop.
            record("integrity", NOT_OBSERVED, "PREFLIGHT_CHECK_UNCONFIRMED")
            try:
                if unchanged():
                    record("integrity", PASS)
                    cleanup["cleanup"] = NOT_RUN
            except (OSError, Blocked):
                record("integrity", NOT_OBSERVED, "PREFLIGHT_STAGING_DRIFT")
    if cleanup["cleanup"] != NOT_RUN:
        with lock:
            checks["cleanup"] = gate(cleanup["cleanup"],
                                      None if cleanup["cleanup"] == PASS else "ATTACHED_SCRATCH_CLEANUP_UNCONFIRMED")
            if "retained_scratch_root" in cleanup:
                report["retained_scratch_id"] = Path(cleanup["retained_scratch_root"]).name


def preflight_main(parent, *, attached, ordinary_global_config=None):
    report = preflight_report(ordinary_global=ordinary_global_config is not None)
    if not attached:
        # Foreground serve always starts Automation on the same DB that carries credentials and grants.
        # A private DB would hide those inputs; a normal DB is not a model-free, state-neutral launch.
        report.update(mode="owned_model_free_preflight", status="BLOCKED",
                      blocker="OWNED_SERVE_REGULAR_DB_SIDE_EFFECTS_UNCONTROLLED")
        print(json.dumps(report, indent=2, sort_keys=True))
        return 1
    # Socket inactivity timeouts alone do not bound a streaming/trickled response.
    deadline = time.monotonic() + PREFLIGHT_SECONDS
    lock, cancelled = threading.Lock(), threading.Event()
    try:
        ok, _ = spawn_job(partial(
            attached_preflight, parent, deadline, report, lock, cancelled, ordinary_global_config)).get(
                timeout=max(0, deadline - time.monotonic()))
        report["worker_completion"] = PASS
        if not ok:
            report["blocker"] = "PREFLIGHT_SETUP_OR_CLEANUP_UNVERIFIED"
        elif time.monotonic() >= deadline:
            report["blocker"] = "PREFLIGHT_INTERRUPTED_OR_DEADLINE"
    except (Empty, KeyboardInterrupt):
        with lock:
            cancelled.set()
            # Rows are replaced, not mutated. Publish a consistent snapshot while the worker unwinds.
            report = {**report, "checks": dict(report["checks"])}
        report.update(blocker="PREFLIGHT_INTERRUPTED_OR_DEADLINE", worker_completion=NOT_OBSERVED)
    report["status"] = (PASS if "blocker" not in report and
                        all(item["status"] == PASS for item in report["checks"].values()) else "BLOCKED")
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["status"] == PASS else 1


def campaign(manifest, output, *, attached=False, open_native=None, browser=browser_gate):
    start = time.monotonic()
    manifest = real(manifest, "file")
    doc, raw_hash, workflows, baseline, profile, suites, overlays, pinned_files = load_recipe(manifest, attached=attached)
    cfg = public_inputs(doc, raw_hash)
    output = Path(os.path.abspath(output))
    real(output.parent, "directory")
    if attached:
        lab = attached_lab_config()
        attached_staging(output.parent, lab)
        if open_native is None:
            open_native = attached_opener(lab_config=lab)
    elif open_native is None:
        open_native = owned_native
    host_paths = [] if attached else [profile[0], Path(doc["host"]["binary"])]
    require(not any(overlaps(output, path) for path in (baseline[0], *host_paths, *suites.values(), *pinned_files,
                                                       Path(doc["evaluators"]["node"]["path"]),
                                                       *(p for p, _ in overlays.values()))),
            "EVIDENCE_ROOT_OVERLAPS_INPUT")
    require(output != manifest, "EVIDENCE_ROOT_OVERLAPS_INPUT")
    output.mkdir()
    evidence_root = evidence_identity(output)
    budget = doc["budgets"]
    deadline = start + budget["business_seconds"]
    remaining_tokens, remaining_seconds = budget["total_tokens"], budget["total_seconds"]
    report: dict[str, Any] = {"manifest_sha256": raw_hash, "token_metric": budget["metric"], "arms": [],
              "comparability": NOT_OBSERVED, "observed_session_seconds": 0,
              "session_duration_coverage": {"measured": 0, "attempted": 0},
              "reconciled_tokens": dict.fromkeys(FIELDS, 0)}
    halt = None
    attached_receipt = {"cleanup": NOT_RUN, "host_shutdown_sent": False,
                        "db_os_isolation": NOT_OBSERVED} if attached else None
    if attached:
        report["attachment"] = attached_receipt
    # The default Windows TEMP can be spelled through an 8.3 alias; use the
    # already checked evidence parent without weakening real() for any path.
    with run_scratch(output.parent, attached_receipt, arm_ids=tuple(arm["id"] for arm in doc["arms"])) as temporary:
        workspaces, snapshots, profiles, profile_snapshots = {}, {}, {}, {}

        def pinned_inputs():
            require(file_sha(manifest) == raw_hash, "MANIFEST_DRIFT")
            same_tree(*baseline)
            if profile[0] is not None:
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

        def arm_settings(arm):
            _, commands, plugin = workflows[arm["id"]]
            return {**doc["settings"], "commands": commands, "plugin": plugin,
                    **{k: arm[k] for k in ("config_sha256", "plugin_sha256") if k in arm}}

        try:
            pinned_inputs()
            for arm in doc["arms"]:
                ident = arm["id"]
                home = temporary / ("arm-" + ident)
                home.mkdir()
                ws, host_profile = home / "work", home / "host"
                if attached:
                    allocate_attached_lab(ws)
                else:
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
                if profile[0] is not None:
                    copy_tree(profile[0], host_profile, profile[1])
                same_tree(host_profile, profile[1])
                workspaces[ident], profiles[ident] = ws, host_profile
                profile_snapshots[ident] = profile[1]
        except (OSError, Blocked):
            halt = "WORKSPACE_STAGING_OR_INTEGRITY_BLOCKED"

        attached_settings = {}
        if attached and not halt:
            try:
                # Check every arm's effective metadata against the declared common/per-arm pins
                # before any first arm can infer. Recheck the selected arm at session admission.
                for arm in doc["arms"]:
                    ident = arm["id"]
                    with open_native(workspaces[ident], profiles[ident], doc["host"], launch_deadline=deadline) as native:
                        native.unused_workspace(deadline=deadline)
                        observed = native.verify_settings(arm_settings(arm), profiles[ident])
                        if attached_settings:
                            common = next(iter(attached_settings.values()))
                            require(observed["native_commands"] == common["native_commands"],
                                    "ATTACHED_NATIVE_COMMAND_PARITY_UNVERIFIED")
                            require(observed["builtin_plugin_sha256"] == common["builtin_plugin_sha256"],
                                    "ATTACHED_BUILTIN_PLUGIN_PARITY_UNVERIFIED")
                        attached_settings[ident] = observed
                    isolation()
            except CONTROL_ERRORS as error:
                halt = str(error) if isinstance(error, Blocked) else "ATTACHED_SETTINGS_PREFLIGHT_UNVERIFIED"

        for arm in doc["arms"]:
            ident = arm["id"]
            rec: dict[str, Any] = {"id": ident, "method": arm["method"], "status": NOT_RUN, "blocker": halt,
                   "native": gate(NOT_RUN),
                   "integrity": gate(NOT_RUN), "evaluators": {k: gate(NOT_RUN) for k in GATES}}
            if ident in attached_settings:
                rec["model_free_settings"] = attached_settings[ident]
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
                                   "profile_sha256": None if attached else tree_sha(profile_snapshots[ident]),
                                   "location_sha256": sha(str(workspace).encode())}
                actions = workflows[ident][0]
                expectation = arm_settings(arm)
                require(time.monotonic() < deadline, "BUSINESS_DEADLINE")
                with open_native(workspace, arm_profile, doc["host"], launch_deadline=deadline) as native:
                    require(time.monotonic() < deadline, "BUSINESS_DEADLINE")
                    if attached_receipt is not None:
                        attached_receipt["cleanup"] = NOT_OBSERVED
                    sid, observed = native.prepare(expectation, arm_profile, launch_deadline=deadline)
                    require(time.monotonic() < deadline, "BUSINESS_DEADLINE")
                    require(all(sid != a["native"].get("session_id") for a in report["arms"]),
                             "REUSED_ROOT_SESSION_ID")
                    if attached:
                        require(observed == {**attached_settings[ident], "configured_model_ref": expectation["model"]},
                                "ATTACHED_PREFLIGHT_SETTINGS_DRIFT")
                        isolation()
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
                    if attached_receipt is not None and control["control"] == PASS:
                        attached_receipt["cleanup"] = NOT_RUN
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
                    post_settings = None
                    # A prior turn's terminal receipt does not make this arm eligible to proceed.
                    if control["can_continue"]:
                        try:
                            post_settings = native.settings(expectation, sid, arm_profile) == observed
                        except CONTROL_ERRORS:
                            post_settings = False
                event_path = output / (ident + ".events.jsonl")
                check_evidence_directory(output, evidence_root)
                with event_path.open("xb") as stream:
                    for item in rows:
                        stream.write(canonical(item) + b"\n")
                check_evidence_directory(output, evidence_root)
                rec.update(event_file=event_path.name, event_sha256=file_sha(real(event_path, "file")))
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
                if post_settings is False:
                    rec["native"].update(status=NOT_OBSERVED, blocker="POST_RUN_SETTINGS_DRIFT", can_continue=False)
                    raise Blocked("POST_RUN_SETTINGS_DRIFT")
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
    if attached_receipt is not None and attached_receipt["cleanup"] != PASS:
        halt = halt or "ATTACHED_SCRATCH_CLEANUP_UNCONFIRMED"
    coverage = report["session_duration_coverage"]
    coverage["status"] = (NOT_RUN if not coverage["attempted"] else
                          PASS if coverage["measured"] == coverage["attempted"] else NOT_OBSERVED)
    report.update(comparability=PASS if len(report["arms"]) > 1 and
                  all(a["status"] == PASS for a in report["arms"]) and not halt else NOT_OBSERVED,
                  remaining={"seconds": remaining_seconds, "tokens": remaining_tokens},
                  business_seconds=round(time.monotonic() - start, 6), blocker=halt)
    publish(output, cfg, report, evidence_root)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run")
    run.add_argument("manifest", type=Path)
    run.add_argument("output", type=Path, help="new evidence directory")
    run.add_argument("--attached-host", action="store_true",
                     help="use the selected lab host with exclusively allocated random lab paths; "
                          "OpenCode 2.4.3 exact directory matching may miss idle Windows history under alternate "
                          "spellings. Fresh paths limit, but do not eliminate, that risk; live activity, ownership, "
                          "and private mode checks are not relaxed")
    fingerprint = commands.add_parser("fingerprint", help="authoring aid; never starts a run")
    fingerprint.add_argument("path", type=Path)
    preflight = commands.add_parser("preflight", help="model-free lab preparation and native diagnostics")
    preflight.add_argument("--attached-host", action="store_true",
                           help="use an authorized existing lab listener; owned serve is blocked on normal state")
    preflight.add_argument("--ordinary-global-config", metavar="SOURCE",
                           help="exact ordinary global document, for attached lifecycle checks only")
    preflight.add_argument("lab_root", nargs="?", type=Path, help="absolute, existing, owner-authorized lab directory")
    args = parser.parse_args(argv)
    if args.command == "preflight":
        if args.attached_host and args.lab_root is None:
            parser.error("--attached-host requires an absolute lab directory")
        if args.ordinary_global_config is not None and not args.attached_host:
            parser.error("--ordinary-global-config requires --attached-host")
        return preflight_main(args.lab_root, attached=args.attached_host,
                              ordinary_global_config=args.ordinary_global_config)
    try:
        if args.command == "fingerprint":
            path = args.path
            print(tree_sha(tree(path.absolute())) if path.is_dir() else file_sha(real(path, "file")))
            return 0
        report = campaign(args.manifest, args.output, attached=args.attached_host)
        return 0 if not report["blocker"] and all(a["status"] == PASS for a in report["arms"]) else 1
    except (Blocked, OSError, KeyError, TypeError, ValueError) as error:
        print(str(error) if isinstance(error, Blocked) else "INVALID_INPUT_OR_EVIDENCE_PATH", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
