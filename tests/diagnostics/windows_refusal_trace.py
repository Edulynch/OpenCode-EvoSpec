"""Temporary hosted trace for #109; run from the repository root."""

import json
import os
import stat
import subprocess
import sys
import traceback
import unittest
from itertools import islice
from pathlib import Path
from unittest.mock import patch

from tests import test_remote_installers as installers

FOCUSED = "test_latest_and_explicit_version_preserve_prior_runtime_and_commands"
PRECEDING = "test_first_activation_preserves_public_command_created_during_validation"
NAMES = {".cache", ".config", ".dotnet", ".evospec", ".local", ".nuget", ".opencode", ".uv-cache", "__pycache__", "microsoft"}
PATH_KEYS = (
    "APPDATA", "LOCALAPPDATA", "HOME", "USERPROFILE", "TEMP", "TMP", "TMPDIR",
    "PSModuleAnalysisCachePath", "DOTNET_CLI_HOME", "XDG_CACHE_HOME", "UV_CACHE_DIR", "PYTHONPYCACHEPREFIX",
)


def emit(**data):
    print(json.dumps(data, sort_keys=True), flush=True)


def classify(value, roots):
    if not value:
        return "unset"
    path = Path(value)
    if not path.is_absolute():
        return "relative"
    if ".." not in path.parts:
        for name, root in roots:
            if root.is_absolute() and path.is_relative_to(root):
                return name
    return "other"


def snapshot(root, aliases):
    consumer = root / "consumer"
    try:
        for path in (root, consumer):
            info = path.lstat()
            if not stat.S_ISDIR(info.st_mode) or info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                return {"state": "not-a-plain-directory", "paths": []}
        with os.scandir(consumer) as entries:
            names = sorted(entry.name.casefold() for entry in islice(entries, 25))
    except FileNotFoundError:
        return {"state": "absent", "paths": []}
    except OSError:
        return {"state": "unreadable", "paths": []}

    # Only fixed names or per-fixture opaque aliases may leave the runner.
    paths = [name if name in NAMES else aliases.setdefault(name, f"other-{len(aliases) + 1}") for name in names[:24]]
    return {"state": "complete" if len(names) < 25 else "truncated", "paths": paths}


class Result(unittest.TestResult):
    def _report(self, status, error):
        lines = [
            line for frame, line in traceback.walk_tb(error[2])
            if frame.f_code.co_filename == installers.__file__
        ]
        emit(test_result=status, installer_test_lines=lines)

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self._report("failure", err)

    def addError(self, test, err):
        super().addError(test, err)
        self._report("error", err)


def run_case(name):
    test = installers.RemoteInstallerTests(name)
    original_run = subprocess.run
    aliases = {}
    previous = None
    first = None
    invocation = 0

    def observe(phase, moment):
        nonlocal first, previous
        state = snapshot(test.root, aliases)
        if first is None and state["paths"]:
            first = {
                "boundary": phase, "moment": moment, "call": invocation, "paths": state["paths"],
                "previous_was_empty": previous is not None
                and previous["state"] in {"absent", "complete"} and not previous["paths"],
            }
            emit(first_observed=first, attribution="not established")
        previous = state
        return state

    def traced(args, **kwargs):
        nonlocal invocation
        env = kwargs.get("env", {})
        if env.get("FIXTURE_ISOLATE_ROOT") == "1":
            phase = "prepare-acl"
        elif "FIXTURE_INSTALLER" in env:
            phase = "install-explicit" if "FIXTURE_REQUESTED_TAG" in env else "install-latest"
        elif "FIXTURE_ACL_CASE" in env:
            phase = "verify-acl"
        elif args[-1] == installers.PS_EXE:
            phase = "compile-fixture"
        else:
            phase = "check-command"
        invocation += 1
        roots = (("consumer", test.root / "consumer"), ("fixture", test.root), ("fixture-parent", test.root.parent))
        before = observe(phase, "before")
        emit(call=invocation, boundary=phase, before=before, env_paths={k: classify(env.get(k), roots) for k in PATH_KEYS})
        status = {"exit": None, "exception": None}
        try:
            result = original_run(args, **kwargs)
            status["exit"] = result.returncode
            if "FIXTURE_INSTALLER" in env:
                status["refused_downgrade"] = "Refusing to downgrade" in result.stderr
                status["already_current"] = "already current" in result.stdout
            return result
        except subprocess.CalledProcessError as error:
            status.update(exit=error.returncode, exception="process-error")
            raise
        except subprocess.TimeoutExpired:
            status["exception"] = "timeout"
            raise
        except OSError:
            status["exception"] = "os-error"
            raise
        finally:
            emit(call=invocation, boundary=phase, after=observe(phase, "after"), **status)

    emit(test=name)
    result = Result()
    with patch.object(subprocess, "run", traced):
        test.run(result)
    passed = result.wasSuccessful() and result.testsRun == 1 and not result.skipped
    if first is None:
        emit(first_observed=None)
    emit(test=name, passed=passed, skipped=bool(result.skipped))
    # Both tests share compiled bytes; only an observed transition across compilation makes that ordering relevant.
    preceding_justified = (
        passed and first is not None and first["boundary"] == "compile-fixture"
        and first["moment"] == "after" and first["previous_was_empty"]
        and previous == {"state": "complete", "paths": []}
    )
    return passed, preceding_justified


def main():
    if os.name != "nt":
        emit(status="unsupported-platform")
        return 1
    if sys.argv[1:] == ["--preceded"]:
        preceding_ok, _ = run_case(PRECEDING)
        return int(not (preceding_ok and run_case(FOCUSED)[0]))
    if sys.argv[1:]:
        emit(status="unexpected-arguments")
        return 1
    roots = (("runner-temp", Path(os.environ.get("RUNNER_TEMP", ""))),)
    emit(python=list(sys.version_info[:3]), host_cache_paths={k: classify(os.environ.get(k), roots) for k in PATH_KEYS})
    passed, preceding_justified = run_case(FOCUSED)
    if not preceding_justified:
        emit(fallback="no-justified-preceding-context")
        return int(not passed)
    emit(fallback="observed-consumer-transition-across-shared-fixture-compile")
    # A fresh interpreter lets the predecessor populate the unmodified class cache.
    return subprocess.run(
        [sys.executable, "-m", "tests.diagnostics.windows_refusal_trace", "--preceded"], check=False,
    ).returncode


if __name__ == "__main__":
    sys.exit(main())
