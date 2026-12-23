"""Bounded observations for trusted, standard-library Python projects."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory, TemporaryFile

from .domain import ContinuityError, continuity_check_descriptor_valid


@dataclass(frozen=True)
class TestScope:
    root: Path
    revision: int
    feature: str
    mandate: str
    task: str
    criterion: str
    target: str
    attempt: int


@dataclass(frozen=True)
class TestObservation:
    scope: TestScope
    inputs: str
    exit_code: int
    output_sha256: str


def snapshot(root: Path, destination: Path | None = None) -> str:
    """Hash exactly the Python source tree supplied to the isolated interpreter."""
    digest = sha256(("unittest-v1:" + sys.version + sys.platform).encode())
    remaining = 8 * 1024 * 1024
    entries = 4096

    def visit(folder: Path, depth: int) -> None:
        nonlocal entries, remaining
        children: list[Path] = []
        for child in folder.iterdir():
            entries -= 1
            if entries < 0 or depth > 24:
                raise ContinuityError("OBSERVATION_UNAVAILABLE", "Python source tree exceeds scope")
            if child.name.startswith(".") or child.name in {"__pycache__", "node_modules", "venv"}:
                continue
            children.append(child)
        for path in sorted(children, key=lambda p: p.name):
            info = path.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 1024:
                raise ContinuityError("OBSERVATION_UNAVAILABLE", "redirected input is outside scope")
            if stat.S_ISDIR(info.st_mode):
                visit(path, depth + 1)
            elif path.suffix.lower() == ".py":
                if not stat.S_ISREG(info.st_mode) or info.st_size > remaining:
                    raise ContinuityError("OBSERVATION_UNAVAILABLE", "unsupported Python input")
                with path.open("rb") as stream:
                    content = stream.read(remaining + 1)
                remaining -= len(content)
                if remaining < 0:
                    raise ContinuityError("OBSERVATION_UNAVAILABLE", "Python inputs exceed 8 MiB")
                relative = path.relative_to(root)
                digest.update(relative.as_posix().encode() + b"\0" + sha256(content).digest())
                if destination is not None:
                    target = destination / relative
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(content)

    try:
        visit(root, 0)
    except (OSError, UnicodeError) as error:
        raise ContinuityError("OBSERVATION_UNAVAILABLE", "Python inputs unreadable") from error
    return digest.hexdigest()


# Only the fixed runner emits a completion record. Silence test diagnostics before importing project code.
_RUNNER = """
import os, sys, unittest
channel = os.dup(1)
os.dup2(2, 1)
sys.path.insert(0, os.getcwd())
suite = unittest.defaultTestLoader.loadTestsFromName(sys.argv[1])
result = unittest.TestResult()
suite.run(result)
if not result.testsRun or result.skipped or result.expectedFailures or result.shouldStop:
    sys.exit(2)
code = int(not result.wasSuccessful())
os.write(channel, f'{result.testsRun}:{code}'.encode())
os.close(channel)
sys.exit(code)
"""


_TIMEOUT_SECONDS = 30


def observe(scope: TestScope) -> TestObservation:
    root, target = scope.root, scope.target
    if not continuity_check_descriptor_valid("python-unittest", target):
        raise ContinuityError("UNSUPPORTED_EVIDENCE_METHOD", "expected a Python unittest module")
    try:
        with TemporaryDirectory(prefix="evospec-check-") as folder, TemporaryFile() as output:
            work = Path(folder).resolve()
            if work.is_relative_to(root):
                raise ContinuityError("OBSERVATION_UNAVAILABLE", "temporary directory must be external")
            inputs = snapshot(root, work)
            if not work.joinpath(*target.split(".")).with_suffix(".py").is_file():
                raise ContinuityError("OBSERVATION_UNAVAILABLE", "test module missing from snapshot")
            env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR") if k in os.environ}
            result = subprocess.run(
                [sys.executable, "-I", "-S", "-B", "-c", _RUNNER, target],
                cwd=work, env=env, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.DEVNULL,
                timeout=_TIMEOUT_SECONDS, check=False,
            )
            output.seek(0)
            record = output.read(64)
            if result.returncode not in (0, 1) or not re.fullmatch(
                rb"[1-9][0-9]{0,8}:" + str(result.returncode).encode(), record,
            ):
                raise ContinuityError("OBSERVATION_UNAVAILABLE", "no complete test result")
            if snapshot(work) != inputs:
                raise ContinuityError("OBSERVATION_UNAVAILABLE", "test modified its Python inputs")
            return TestObservation(scope, inputs, result.returncode, sha256(record).hexdigest())
    except subprocess.TimeoutExpired as error:
        raise ContinuityError("OBSERVATION_UNAVAILABLE", "test timed out") from error
    except OSError as error:
        raise ContinuityError("OBSERVATION_UNAVAILABLE", "test process or workspace unavailable") from error
