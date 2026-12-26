"""Optional OpenCode V2 skill discovery in disposable projects, without any model turns."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
import json
import re
from pathlib import Path
from queue import Queue
import secrets
import subprocess
from threading import Thread
from typing import Any
Inventory = Callable[[float], dict[str, Any]]


@contextmanager
def _server(executable: str, root: Path, env: dict[str, str], *, method: str = "skill.list") -> Iterator[Inventory]:
    # Use the same private server contract as --standalone, but keep its stdin
    # open across queries. The first skill.list can precede project plugin setup.
    env = {**env, "OPENCODE_PASSWORD": secrets.token_urlsafe(32)}
    with subprocess.Popen(
        [executable, "serve", "--stdio", "--hostname", "127.0.0.1", "--port", "0"],
        # A shared host can have a different working directory from its client.
        cwd=root.parent, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    ) as process:
        stdin, stdout = process.stdin, process.stdout
        assert stdin and stdout
        ready: Queue[bytes] = Queue()

        def drain() -> None:
            ready.put(stdout.readline(1024))
            while stdout.read(65536):
                pass

        reader = Thread(target=drain, daemon=True)
        reader.start()
        try:
            line = ready.get(timeout=15)
            if not line:
                raise RuntimeError("OpenCode exited before reporting its private server address")
            url = json.loads(line)["url"]
            if not re.fullmatch(r"http://127\.0\.0\.1:[0-9]+/?", url):
                raise AssertionError("unexpected private server address")

            def inventory(remaining: float) -> dict[str, Any]:
                reply = subprocess.check_output(
                    [executable, "api", "--server", url, method, "--param", f"location[directory]={root}"],
                    env=env, cwd=root, timeout=remaining,
                )
                return json.loads(reply)

            yield inventory
        finally:
            stdin.close()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
            reader.join(timeout=2)
