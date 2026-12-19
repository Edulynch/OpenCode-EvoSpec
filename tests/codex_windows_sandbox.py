"""Optional Windows MXC check for Direct. No model, login or installed configuration."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Any
from uuid import uuid4

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).parents[1]))

from evospec.opencode_integration import _agent_command
from tests._tempdir import TemporaryDirectory
from tests.codex_native_smoke import _environment

# Keep the launch directory fixed. Changing the shell's cwd does not grant write access.
_CLI = """
import faulthandler, os, sys
faulthandler.dump_traceback_later(10, exit=True)
sys.path.insert(0, sys.argv.pop(1))
os.chdir(sys.argv.pop(1))
from evospec.cli import main
raise SystemExit(main())
"""


def main() -> None:
    if not __debug__ or not sys.flags.isolated or not sys.dont_write_bytecode:
        raise SystemExit("Use python -I -B tests/codex_windows_sandbox.py without optimization")
    executable = shutil.which("codex.exe")
    if os.name != "nt" or not executable:
        raise SystemExit("This check requires Windows, MXC and codex.exe")
    with TemporaryDirectory(prefix="evospec-mxc-") as folder:
        base = Path(folder).resolve()
        workspace, project = base / "workspace", base / "external project"
        workspace.mkdir()
        project.mkdir()
        env = _environment(base)
        # The disposable profile has no system-created AppContainer temp directory.
        # Give all processes the same writable temp for the normal Core lock.
        env.update(TMPDIR=str(workspace), CODEX_THREAD_ID=str(uuid4()))
        home = Path(env["CODEX_HOME"])
        (home / "config.toml").write_text(
            'check_for_update_on_startup=false\n[permissions.project]\nextends=":workspace"\n'
            f'[permissions.project.workspace_roots]\n{json.dumps(project.as_posix())}=true\n'
            '[permissions.journal]\nextends=":workspace"\n[permissions.journal.filesystem]\n'
            f'{json.dumps((project / ".evospec").as_posix())}="write"\n', encoding="utf-8",
        )
        cli = [sys.executable, "-I", "-B", "-c", _CLI, str(Path(__file__).resolve().parents[1]), str(project)]
        for args in (["opencode"], ["codex", "--direct"]):
            subprocess.run([*cli, "integrate", *args], cwd=workspace, env=env, check=True, timeout=20)

        def direct(*args: str, profile: str = ":workspace", error: str = "") -> dict[str, Any]:
            command = [executable, "-c", "windows.sandbox=mxc", "sandbox", "--include-managed-config",
                       "--permission-profile", profile, "--", *cli, "direct", *args]
            result = subprocess.run(command, env=env, cwd=workspace, capture_output=True, timeout=25)
            assert result.returncode == (2 if error else 0), (result.stderr, result.stdout)
            body = json.loads(result.stdout)
            if error:
                assert body["error"]["code"] == error, body
                return body["error"]
            return body["continuity"]

        def snapshot() -> dict[Path, bytes | None]:
            return {p.relative_to(project): p.read_bytes() if p.is_file() else None for p in project.rglob("*")}

        spec = {"title": "Export", "outcome": "Download a CSV report.",
                "criteria": [{"description": "Document it", "check_kind": "review", "check_target": "README.md"}],
                "tasks": [{"title": "Document export", "criteria": [0]}]}
        feature = direct("write", "specify", "--revision", "0", "--data", json.dumps(spec), profile="project")
        fid = feature["feature"]["id"]
        plan = ["write", "plan", "--revision", "1", "--data", json.dumps({"feature_id": fid, "plan": "Check CSV."})]
        before = snapshot()
        assert direct("read", "list")["revision"] == 1
        direct(*plan, error="WRITE_PERMISSION_DENIED")
        assert snapshot() == before and direct("read", "status")["revision"] == 1
        assert direct(*plan, profile="project")["revision"] == 2

        update = json.dumps({"feature_id": fid, "plan": "Check CSV headers."})
        direct("write", "plan", "--revision", "2", "--data", update, profile="journal", error="RECOVERY_INCOMPLETE")
        pending = direct("read", "status")
        assert pending["status"] == "RECOVERY_REQUIRED" and pending["revision"] == 2
        assert direct("write", "resume", "--revision", "2", profile="project")["revision"] == 3
        request = {"action": "continuity", "operation": "review", "expected_revision": 3,
                   "session_id": "opencode-mxc", "data": {"feature_id": fid}}
        result = subprocess.check_output(_agent_command(), input=json.dumps(request).encode(),
                                         env=env, cwd=project, timeout=20)
        view = json.loads(result)["continuity"]
        assert view["revision"] == 3 and view["review_feature"]["id"] == fid
        assert not list(project.rglob("*.tmp")) and not (home / "auth.json").exists()
    assert not base.exists()
    print("PASS: MXC denial, explicit external root, journal recovery, OpenCode protocol revision 3. Zero turns.")


if __name__ == "__main__":
    main()
