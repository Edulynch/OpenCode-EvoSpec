"""Optional OpenCode V2 skill discovery in disposable projects, without any model turns."""

from __future__ import annotations

import argparse
from collections.abc import Callable, Iterator
from contextlib import contextmanager
import io
import json
import os
from pathlib import Path
from queue import Queue
import re
import secrets
import shutil
import subprocess
import sys
from threading import Thread
import time
from typing import Any
from unittest.mock import patch

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).parents[1]))

from evospec.cli import main as cli
from evospec.codex_integration import SKILL as CODEX_SKILL
from evospec.opencode_integration import SKILL as OPENCODE_SKILL
from tests._tempdir import TemporaryDirectory
from tests.codex_native_smoke import _environment

Inventory = Callable[[float], dict[str, Any]]


def wait_for_skill(root: Path, native: bool, inventory: Inventory, *, timeout: float = 15) -> list[int]:
    """Wait for the intended project skill, even if built-ins or a compatibility copy arrive first."""
    expected = root / (OPENCODE_SKILL if native else CODEX_SKILL)
    body = expected.read_text(encoding="utf-8").split("\n---\n", 1)[1].strip()
    counts: list[int] = []
    deadline = time.monotonic() + timeout
    while (remaining := deadline - time.monotonic()) > 0:
        result = inventory(remaining)
        if not root.samefile(result["location"]["directory"]):
            raise AssertionError("OpenCode reported a different project")
        skills = result["data"]
        counts.append(len(skills))
        matches = [skill for skill in skills if skill["id"] == "evospec"]
        if len(matches) == 1:
            row = matches[0]
            path = Path(row["path"])
            if (path.is_absolute() and path.resolve() == expected.resolve()
                    and row.get("autoinvoke", True) is native and row["content"].strip() == body):
                return counts
        time.sleep(min(0.1, max(0, deadline - time.monotonic())))
    raise AssertionError(f"OpenCode did not load {expected} with the expected content and autoinvoke={native}. "
                         f"Inventory sizes: {counts}")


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


def _check(executable: str, root: Path, env: dict[str, str], native: bool, label: str) -> None:
    def snapshot() -> dict[Path, bytes | None]:
        return {p: p.read_bytes() if p.is_file() else None for p in root.rglob("*")}

    before = snapshot()
    with _server(executable, root, env) as inventory:
        counts = wait_for_skill(root, native, inventory)
    assert before == snapshot(), "skill inspection changed the project"
    print(f"{label}: {counts} -> {OPENCODE_SKILL if native else CODEX_SKILL}, autoinvoke={native}")


def main() -> None:
    if not __debug__ or not sys.flags.isolated or not sys.dont_write_bytecode:
        raise SystemExit("Use python -I -B tests/opencode_native_smoke.py without optimization")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--opencode", type=Path, help="Path to the OpenCode V2 executable")
    parser.add_argument("--temp-parent", type=Path, help="Parent for the disposable project and home")
    args = parser.parse_args()
    binary = args.opencode or shutil.which("opencode.exe" if os.name == "nt" else "opencode")
    if not binary and os.name == "nt" and (shim := shutil.which("opencode.cmd")):
        binary = Path(shim).parent / "node_modules/@opencode/cli/bin/opencode.exe"
    if not binary or not Path(binary).is_file():
        raise SystemExit("Pass the native OpenCode V2 executable with --opencode")
    executable = str(Path(binary).resolve(strict=True))
    with TemporaryDirectory(prefix="evospec-skills-", dir=args.temp_parent) as folder:
        base = Path(folder).resolve()
        # OpenCode scans ancestor directories even outside a Git project.
        for parent in base.parents:
            if any((parent / name).exists() for name in (".opencode", ".agents/skills", ".claude/skills",
                                                         "opencode.json", "opencode.jsonc")):
                raise SystemExit("Choose a --temp-parent without inherited OpenCode configuration or skills")
        env = _environment(base)
        env.update(OPENCODE_DISABLE_AUTOUPDATE="1", OPENCODE_DISABLE_MODELS_FETCH="1", NO_PROXY="127.0.0.1")
        root = base / "project Ω"
        root.mkdir()
        (root / ".git").mkdir()
        print(subprocess.check_output([executable, "--version"], cwd=root, env=env, timeout=10).decode().strip())

        def integrate(*args: str) -> None:
            with patch.dict(os.environ, env, clear=True):
                assert cli(("--project", str(root), "integrate", *args), io.StringIO()) == 0

        integrate("codex", "--direct")
        _check(executable, root, env, False, "Direct only")
        integrate("opencode")
        integrate("--refresh")
        _check(executable, root, env, True, "Direct + OpenCode")
        integrate("codex", "--remove")
        _check(executable, root, env, True, "OpenCode only")
        integrate("codex")
        _check(executable, root, env, True, "OpenCode + Codex MCP")
        integrate("opencode", "--remove")
        _check(executable, root, env, False, "Codex MCP only")
        integrate("codex", "--remove")
        assert not (root / ".evospec/continuity.json").exists()
    assert not base.exists()
    print("PASS: native project skills, precedence, refresh and removal. Zero model turns.")


if __name__ == "__main__":
    main()
