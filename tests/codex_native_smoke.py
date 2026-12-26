"""Optional Codex App Server smoke in a disposable profile. No turns or real approvals."""

from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
from queue import Queue
import subprocess
from threading import Thread
from typing import Any, Iterator

_METHODS = {"initialize", "skills/list"}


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
            raise AssertionError("unexpected host request")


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
