"""Optional Codex App Server smoke in a disposable profile. No turns or real approvals."""

from __future__ import annotations

from contextlib import chdir, contextmanager
import io
import json
import os
from pathlib import Path
from queue import Queue
import shutil
import subprocess
import sys
from threading import Thread
from typing import Any, Iterator
from unittest.mock import patch

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).parents[1]))

from evospec.cli import main as cli
from evospec.opencode_integration import _agent_command
from tests._tempdir import TemporaryDirectory

_METHODS = {"initialize", "skills/list", "thread/start", "mcpServerStatus/list", "mcpServer/tool/call"}


def _environment(base: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k.upper() in {
        "SYSTEMROOT", "COMSPEC", "PATH", "PATHEXT", "WINDIR", "SYSTEMDRIVE", "PROGRAMFILES",
        "PROGRAMFILES(X86)", "PROGRAMDATA", "PROCESSOR_ARCHITECTURE",
    }}
    for key in ("USERPROFILE", "HOME", "CODEX_HOME", "APPDATA", "LOCALAPPDATA", "TMP", "TEMP",
                "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME"):
        folder = base / key
        folder.mkdir(mode=0o700)
        env[key] = str(folder)
    for proxy in ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY"):
        env[proxy] = "http://127.0.0.1:1"
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    return env


class _Host:
    def __init__(self, process: subprocess.Popen[str]) -> None:
        self.process = process
        self.inbox: Queue[dict[str, Any] | None] = Queue()
        self.serial = 0
        self.forms = 0
        self.thread_id = ""
        self.approve_fixture = False
        self.reader = Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self) -> None:
        assert self.process.stdout
        try:
            for line in self.process.stdout:
                self.inbox.put(json.loads(line))
        finally:
            self.inbox.put(None)

    def send(self, **message: object) -> None:
        pipe = self.process.stdin
        assert pipe
        pipe.write(json.dumps(message) + "\n")
        pipe.flush()

    def rpc(self, method: str, **params: object) -> dict[str, Any]:
        if method not in _METHODS:
            raise AssertionError("outside the model-free smoke contract")
        self.serial += 1
        self.send(id=self.serial, method=method, params=params)
        while True:
            reply = self.inbox.get(timeout=25)
            if reply is None:
                raise RuntimeError("Codex App Server exited")
            if "method" not in reply and reply.get("id") == self.serial:
                if "error" in reply:
                    raise RuntimeError(f"{method} rejected by Codex")
                return reply["result"]
            if "id" not in reply:
                continue
            form = reply.get("params", {})
            if (reply.get("method") != "mcpServer/elicitation/request" or form.get("threadId") != self.thread_id
                    or form.get("serverName") != "evospec" or form.get("mode") != "form"
                    or form.get("turnId") is not None or form["requestedSchema"]["required"] != ["confirm"]):
                raise AssertionError("unexpected host request")
            self.forms += 1
            self.send(id=reply["id"], result=(
                {"action": "accept", "content": {"confirm": True}} if self.approve_fixture
                else {"action": "decline", "content": None}
            ))

    def tool(self, name: str, op: str, revision: int | None = None, *,
             error: str = "", **data: object) -> dict[str, Any]:
        args: dict[str, object] = {"operation": op, "data": data}
        if revision is not None:
            args["expected_revision"] = revision
        result = self.rpc("mcpServer/tool/call", threadId=self.thread_id, server="evospec", tool=name, arguments=args)
        body = json.loads(result["content"][0]["text"])
        if error:
            assert body["error"]["code"] == error, body
            return {}
        return body["continuity"]


@contextmanager
def _server(executable: str, root: Path, env: dict[str, str]) -> Iterator[_Host]:
    with subprocess.Popen(
        [executable, "app-server", "--listen", "stdio://", "--strict-config"],
        cwd=root, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        text=True, encoding="utf-8",
    ) as process:
        host = _Host(process)
        try:
            yield host
        finally:
            if process.stdin:
                process.stdin.close()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
            host.reader.join(timeout=5)


def _discover(host: _Host, root: Path, *, direct: bool) -> None:
    info = host.rpc("initialize", clientInfo={"name": "evospec_smoke", "version": "1"},
                    capabilities={"experimentalApi": True})
    host.send(method="initialized", params={})
    print(info["userAgent"].split(" ")[0])
    skills = host.rpc("skills/list", cwds=[str(root)], forceReload=True)["data"][0]["skills"]
    matched = [s for s in skills if s["name"] == "evospec" and s["enabled"] and s["scope"] == "repo"]
    assert len(matched) == 1 and ("Direct" in matched[0]["description"]) is direct


def _exercise(host: _Host, root: Path) -> str:
    _discover(host, root, direct=False)
    never = host.rpc("thread/start", ephemeral=True, cwd=str(root), approvalPolicy="never", sandbox="read-only")
    host.thread_id = never["thread"]["id"]
    host.tool("decide", "constitution", 0, decision_phase="apply", constitution_markdown="# Fixture\n",
              error="CONFIRMATION_DECLINED")
    assert host.forms == 0 and not (root / ".evospec/continuity.json").exists()
    thread = host.rpc("thread/start", ephemeral=True, cwd=str(root), approvalPolicy="on-request", sandbox="read-only")
    host.thread_id = thread["thread"]["id"]
    assert host.tool("read", "list")["features"] == []
    servers = host.rpc("mcpServerStatus/list", threadId=host.thread_id)["data"]
    server = next(s for s in servers if s["name"] == "evospec")
    assert server["runtimeStatus"] == "connected" and set(server["tools"]) == {"read", "write", "decide"}
    status = host.tool("write", "specify", 0, title="Synthetic feature", outcome="Check a fixture report.",
                       criteria=[{"description": "Fixture review", "check_kind": "review", "check_target": "guide"}],
                       tasks=[{"title": "Prepare a report", "criteria": [0]}])
    feature = status["feature"]
    fid = feature["id"]
    host.tool("write", "plan", 0, feature_id=fid, plan="Stale.", error="STALE_REVISION")
    approval = {"feature_id": fid, "decision_phase": "apply", "question": "Scope?", "decision": "Fixture only."}
    host.tool("decide", "clarify", 1, error="CONFIRMATION_DECLINED", **approval)
    assert host.tool("read", "status")["revision"] == 1
    host.approve_fixture = True
    assert host.tool("decide", "clarify", 1, **approval)["revision"] == 2
    current = host.tool("write", "implement", 2, feature_id=fid, phase="start", mode="ALL", close_feature=False)
    target = {"feature_id": fid, "task_id": feature["tasks"][0]["id"], "mandate_id": current["feature"]["mandate"]["id"]}
    host.tool("write", "implement", 3, **target, phase="begin")
    host.tool("write", "implement", 4, **target, phase="report", result="SUCCEEDED", report="Synthetic report.")
    host.tool("write", "verify", 5, **target, criterion_id=feature["criteria"][0]["id"], report="Simulated review.")
    review = host.tool("read", "review", 6, feature_id=fid, work_view="reviews", work_offset=0)
    row = review["work_items"][0]
    assert row["reported_by_session_id"] == "codex:" + host.thread_id
    host.tool("decide", "review_decision", 6, feature_id=fid, evidence_ref=row["evidence_ref"], decision="ACCEPTED")
    host.tool("decide", "complete", 7, feature_id=fid)
    assert host.forms == 4 and host.tool("read", "status")["feature"]["status"] == "CLOSED"
    envelope = {"action": "continuity", "operation": "review", "expected_revision": 8,
                "session_id": "opencode-smoke", "data": {"feature_id": fid}}
    check = subprocess.check_output(_agent_command(), input=json.dumps(envelope).encode(), cwd=root, timeout=20)
    same = json.loads(check)["continuity"]
    assert same["revision"] == 8 and same["review_feature"]["status"] == "CLOSED"
    return fid


def _direct(host: _Host, root: Path, fid: str) -> None:
    """Discover the real skill. Simulate the shell's thread handoff without a model turn."""
    _discover(host, root, direct=True)
    thread = host.rpc("thread/start", ephemeral=True, cwd=str(root), approvalPolicy="on-request", sandbox="read-only")
    thread_id = thread["thread"]["id"]
    servers = host.rpc("mcpServerStatus/list", threadId=thread_id)["data"]
    assert not any(s["name"] == "evospec" for s in servers)
    before = (root / ".evospec/continuity.json").read_bytes()
    with chdir(root), patch.dict(os.environ, CODEX_THREAD_ID=thread_id):
        out = io.StringIO()
        # The new thread need not have the closed Feature selected.
        target = json.dumps({"feature_id": fid})
        assert cli(("direct", "read", "review", "--revision", "8", "--data", target), out) == 0
        view = json.loads(out.getvalue())["continuity"]
        assert view["revision"] == 8 and view["review_feature"]["status"] == "CLOSED"
        assert view["review_feature"]["id"] == fid
        pending = io.StringIO()
        args = ("direct", "decide", "complete", "--revision", "8", "--data", target)
        assert cli(args, pending) == 2
        assert json.loads(pending.getvalue())["error"]["code"] == "CONFIRMATION_REQUIRED"
    assert host.forms == 0 and (root / ".evospec/continuity.json").read_bytes() == before


def main() -> None:
    if not __debug__ or not sys.flags.isolated or not sys.dont_write_bytecode:
        raise SystemExit("Use python -I -B tests/codex_native_smoke.py without optimization")
    executable = shutil.which("codex.exe" if os.name == "nt" else "codex")
    if not executable:
        raise SystemExit("Codex executable not found")
    with TemporaryDirectory(prefix="evospec-native-") as folder:
        base = Path(folder).resolve()
        env = _environment(base)
        root = base / "project Ω"
        root.mkdir()
        (root / ".git").mkdir()
        home = Path(env["CODEX_HOME"])
        (home / "config.toml").write_text(
            'check_for_update_on_startup=false\ncli_auth_credentials_store="ephemeral"\n'
            f'[projects.{json.dumps(str(root), ensure_ascii=False)}]\ntrust_level="trusted"\n'
            '[features]\nplugins=false\napps=false\nmemories=false\n', encoding="utf8",
        )
        with patch.dict(os.environ, env, clear=True):
            for provider in ("opencode", "codex"):
                assert cli(("--project", str(root), "integrate", provider), io.StringIO()) == 0
            with _server(executable, root, env) as host:
                fid = _exercise(host, root)
            assert not (home / "auth.json").exists()
            assert cli(("--project", str(root), "integrate", "codex", "--remove"), io.StringIO()) == 0
            assert not (root / ".codex/config.toml").exists()
            assert cli(("--project", str(root), "integrate", "codex", "--direct"), io.StringIO()) == 0
            with _server(executable, root, env) as host:
                _direct(host, root, fid)
            assert not (home / "auth.json").exists()
            assert cli(("--project", str(root), "integrate", "codex", "--remove"), io.StringIO()) == 0
            assert not (root / ".codex/config.toml").exists()
            assert (root / ".opencode/plugins/evospec/index.ts").is_file()
    assert not base.exists()
    print("PASS: both skills, MCP, 4 synthetic forms, OpenCode and Direct revision 8, cleanup. Zero turns.")


if __name__ == "__main__":
    main()
