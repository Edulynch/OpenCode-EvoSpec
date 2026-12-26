# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Audit CI-built release artifacts and exercise installed wheels outside the checkout."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).parents[1]))

from tests._tempdir import TemporaryDirectory, private_fixture_home
from evospec.version import VERSION_FILE, source_version
from scripts.assemble_release_assets import audit_sdist, audit_wheel, validate_release_assets

_SCRIPTS = ("evospec", "evospec-agent", "evospec-agent-protocol")


@dataclass(frozen=True, slots=True)
class RuntimeContext:
    """Inputs shared by isolated installed-wheel exercises."""

    workspace: Path
    environment: Mapping[str, str]
    expected_version: str


def _artifact_directory() -> Path:
    parser = argparse.ArgumentParser()
    parser.add_argument("--artifacts", required=True, type=Path)
    return parser.parse_args().artifacts.absolute()


def _validate_qualification_inputs(checkout: Path, artifacts: Path) -> str:
    expected_commit = os.environ.get("GITHUB_SHA")
    expected_manifest = os.environ.get("EXPECTED_MANIFEST")
    if not expected_commit or not expected_manifest:
        raise SystemExit("Installed smoke requires GITHUB_SHA and EXPECTED_MANIFEST.")
    commit = subprocess.check_output(("git", "rev-parse", "--verify", "HEAD"), cwd=checkout, text=True).strip()
    if commit != expected_commit:
        raise SystemExit(f"Checkout commit mismatch: expected {expected_commit!r}, got {commit!r}.")

    version = source_version(checkout)
    validate_release_assets(version, artifacts, checkout)
    # Hash the manifest bytes, not Git Bash's rendering of a Windows filename.
    with (artifacts / "SHA256SUMS").open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if digest != expected_manifest:
        raise SystemExit(f"SHA256SUMS digest mismatch: expected {expected_manifest!r}, got {digest!r}.")
    print(f"Installed smoke inputs: commit={commit} manifest-sha256={digest}", flush=True)
    return version


def main() -> None:
    """Audit built wheel and sdist artifacts, then exercise their installed runtime surfaces."""
    checkout = Path(__file__).resolve().parents[1]
    artifacts = _artifact_directory()
    expected_version = _validate_qualification_inputs(checkout, artifacts)
    wheel, = tuple(artifacts.glob("*.whl"))
    sdist, = tuple(artifacts.glob("*.tar.gz"))
    environment = {
        name: value for name, value in os.environ.items()
        if not name.startswith("UV_") and name not in {"PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV"}
    }
    with TemporaryDirectory(prefix="evospec-smoke-") as temporary:
        workspace = Path(temporary)
        fixture_home = str(private_fixture_home(workspace))
        context = RuntimeContext(
            workspace,
            environment | {
                "HOME": fixture_home, "LOCALAPPDATA": fixture_home, "APPDATA": fixture_home,
                "USERPROFILE": fixture_home, "XDG_DATA_HOME": fixture_home,
                "XDG_CONFIG_HOME": fixture_home, "UV_CACHE_DIR": str(workspace / "uv-cache"),
                "UV_PYTHON_INSTALL_DIR": str(workspace / "uv-python"),
            },
            expected_version,
        )
        with tarfile.open(sdist) as archive:
            extracted = _extract_sdist(archive, checkout, expected_version, workspace / "sdist-source")
        rebuilt_wheel = _build_wheel(extracted, workspace / "rebuilt-wheel", context.environment)
        audit_wheel(rebuilt_wheel, checkout, expected_version)
        # An earlier synthetic wheel proves uv switches sources, not v0.6.0 binary compatibility.
        _ = (extracted / VERSION_FILE).write_bytes(b"v0.0.0")
        older_wheel = _build_wheel(extracted, workspace / "older-wheel", context.environment)
        audit_wheel(older_wheel, checkout, "0.0.0")
        _exercise_wheel(wheel, context, older=older_wheel)
        _exercise_wheel(rebuilt_wheel, context)


def _build_wheel(source: Path, output: Path, environment: Mapping[str, str]) -> Path:
    _ = subprocess.run(
        ("uv", "--no-config", "build", "--wheel", "--python", sys.executable, "--no-python-downloads",
         "--no-create-gitignore", "--out-dir", str(output)),
        cwd=source, env=environment, check=True,
    )
    wheel, = tuple(output.iterdir())
    return wheel


def _extract_sdist(archive: tarfile.TarFile, checkout: Path, expected_version: str, source: Path) -> Path:
    """Validate the entire sdist before extracting those same members."""
    members = audit_sdist(archive, checkout, expected_version)
    archive.extractall(source, members=members, filter="data")
    return source / f"evospec-{expected_version}"


def _snapshot_files(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file()
    }


def _continuity_request(
    operation: str,
    *,
    expected_revision: int | None = None,
    data: dict[str, object] | None = None,
) -> dict[str, object]:
    request: dict[str, object] = {
        "action": "continuity",
        "operation": operation,
        "session_id": "installed-artifact-smoke",
    }
    if expected_revision is not None:
        request["expected_revision"] = expected_revision
    if data is not None:
        request["data"] = data
    return request


def _composed_specification_data(title: str) -> dict[str, object]:
    return {
        "title": title,
        "outcome": "The installed protocol persists and recovers Composed authority.",
        "criteria": [{
            "description": "The installed Composed protocol returns the current Feature.",
            "check_kind": "python-unittest",
            "check_target": "tests.test_agent_protocol",
        }],
        "increments": [],
        "tasks": [{
            "title": "Query installed Composed status",
            "description": "Read back the Feature through the provider-neutral protocol.",
            "criteria": [0],
        }],
        "plan": "Use the packaged agent protocol without legacy initialization.",
    }


def _protocol(
    executable: Path,
    root: Path,
    workspace: Path,
    environment: Mapping[str, str],
    request: dict[str, object],
) -> dict[str, object]:
    result = subprocess.run(
        (str(executable), "--root", str(root)),
        capture_output=True,
        check=True,
        cwd=workspace,
        env=environment,
        input=json.dumps(request, ensure_ascii=False),
        text=True,
    )
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as error:
        raise AssertionError(f"{executable.name} returned invalid JSON") from error
    if not isinstance(payload, dict):
        raise AssertionError(f"{executable.name} returned a non-object response")
    return payload


def _assert_protocol_rejected_without_changes(
    executable: Path,
    root: Path,
    workspace: Path,
    environment: Mapping[str, str],
    request: dict[str, object],
) -> None:
    before = _snapshot_files(root)
    response = _protocol(executable, root, workspace, environment, request)
    if not isinstance(response.get("error"), dict):
        raise AssertionError(f"legacy or mixed-authority request was not rejected: {request}")
    if _snapshot_files(root) != before:
        raise AssertionError(f"rejected request changed fixture bytes: {request}")


def _exercise_composed_protocol(
    scripts: Path,
    executable_suffix: str,
    workspace: Path,
    environment: Mapping[str, str],
    root: Path,
) -> dict[str, object]:
    """Use the installed protocol entrypoints for an actual Composed write and read."""
    agent = scripts / f"evospec-agent{executable_suffix}"
    protocol = scripts / f"evospec-agent-protocol{executable_suffix}"
    created = _protocol(
        agent,
        root,
        workspace,
        environment,
        _continuity_request(
            "specify",
            expected_revision=0,
            data=_composed_specification_data("Installed Composed Feature"),
        ),
    )
    if "error" in created or not isinstance(created.get("continuity"), dict):
        raise AssertionError(f"installed agent did not create Composed authority: {created}")
    projection = created["continuity"]
    assert isinstance(projection, dict)
    feature = projection.get("selected_feature")
    if (
        projection.get("mode") != "COMPOSED"
        or projection.get("revision") != 1
        or not isinstance(feature, dict)
        or feature.get("title") != "Installed Composed Feature"
        or len(feature.get("tasks", [])) != 1
    ):
        raise AssertionError("installed agent returned an unexpected Composed mutation")

    before_status = _snapshot_files(root)
    recovered = _protocol(
        protocol, root, workspace, environment, _continuity_request("status"),
    )
    if "error" in recovered or not isinstance(recovered.get("continuity"), dict):
        raise AssertionError(f"installed protocol could not query Composed authority: {recovered}")
    status = recovered["continuity"]
    assert isinstance(status, dict)
    selected = status.get("selected_feature")
    if (
        status.get("mode") != "COMPOSED"
        or status.get("revision") != projection["revision"]
        or not isinstance(selected, dict)
        or selected.get("id") != feature.get("id")
        or "initialization_state" in status
        or "accepted_slice" in status
    ):
        raise AssertionError("installed protocol returned a non-Composed status projection")
    if _snapshot_files(root) != before_status:
        raise AssertionError("installed Composed status query changed fixture bytes")
    for entry in (agent, protocol):
        for operation in ("complete", "review_decision", "approval_policy", "discontinue"):
            _assert_protocol_rejected_without_changes(
                entry, root, workspace, environment,
                _continuity_request(operation, expected_revision=1, data={"feature_id": feature["id"]}),
            )
        for flag in ("--opencode-observed-decision", "--opencode-completion", "--opencode-compact"):
            result = subprocess.run(
                (str(entry), "--root", str(root), flag), cwd=workspace, env=environment,
                input=json.dumps(_continuity_request("status")).encode(), capture_output=True, timeout=30,
            )
            if result.returncode == 0 or _snapshot_files(root) != before_status:
                raise AssertionError(f"{entry.name} accepted a retired host option: {flag}")
    return status


def _verify_invalid_protocol_version(
    metadata: Path, scripts: Path, suffix: str, workspace: Path, root: Path, context: RuntimeContext,
) -> None:
    payload = json.dumps(_continuity_request(
        "specify", expected_revision=0, data=_composed_specification_data("Must not dispatch"),
    ))
    before = _snapshot_files(root)
    if metadata.is_symlink():
        raise AssertionError("installed metadata fixture must not be linked")
    lines = metadata.read_bytes().splitlines(keepends=True)
    expected = f"Version: {context.expected_version}".encode("ascii")
    match, = [line for line in lines if line.rstrip(b"\r\n") == expected]
    backup = metadata.with_name("METADATA.original-fixture")
    if os.path.lexists(backup):
        raise AssertionError("installed metadata fixture backup is occupied")
    # Move the original rather than overwriting bytes that may be hard-linked to a package cache.
    metadata.rename(backup)
    try:
        for replacement in (b"", b"Version: invalid\n"):
            metadata.write_bytes(b"".join(replacement if line == match else line for line in lines))
            for entrypoint in ("evospec-agent", "evospec-agent-protocol"):
                result = subprocess.run(
                    (str(scripts / f"{entrypoint}{suffix}"), "--root", str(root)),
                    cwd=workspace, env=context.environment, input=payload, capture_output=True, text=True, timeout=45,
                )
                if result.returncode != 2 or json.loads(result.stdout)["error"]["code"] != "INVALID_RUNTIME_IDENTITY":
                    raise AssertionError(f"{entrypoint} accepted invalid installed metadata")
                if _snapshot_files(root) != before:
                    raise AssertionError("invalid installed metadata modified consumer files")
    finally:
        backup.replace(metadata)


def _exercise_explicit_clients(cli: Path, root: Path, context: RuntimeContext) -> None:
    """Launch the installed wheel with synthetic sessions and no host process."""
    env = dict(context.environment)
    _ = env.pop("CODEX_THREAD_ID", None)

    def run(*args: str, data: dict[str, object] | None = None, rejected: bool = False) -> bytes:
        child = env.copy()
        if args[:2] == ("--client", "codex"):
            child["CODEX_THREAD_ID"] = "01234567-1234-1234-1234-123456789abc"
        result = subprocess.run(
            (str(cli), *args), input=json.dumps(data).encode() if data is not None else b"",
            capture_output=True, cwd=root, env=child, timeout=60,
        )
        if result.returncode != (2 if rejected else 0):
            raise AssertionError((args, result.returncode, result.stdout[:300], result.stderr[:300]))
        return result.stdout

    def query(*args: str, data: dict[str, object] | None = None) -> dict[str, object]:
        reply = json.loads(run(*args, "--json", data=data))
        if reply["schema_version"] != 1 or not isinstance(reply["continuity"], dict):
            raise AssertionError("expected a CLI v1 workflow response")
        return reply["continuity"]

    config = root / ".codex/config.toml"
    config.parent.mkdir()
    _ = config.write_bytes(b'[mcp_servers.other]\ncommand = "other"\n')
    note = root / ".opencode/commands/user.md"
    _ = note.write_bytes(b"preserve this command")
    handle = run("--client", "opencode", "session", "open").decode().strip()
    oc = ("--client", "opencode", "--session", handle)
    cx = ("--client", "codex")
    draft = _composed_specification_data("Shared wheel fixture")
    draft["criteria"] = [{"description": "Check export", "check_kind": "review", "check_target": "export"}]
    created = query(*oc, "specify", "--revision", "0", "--data", "-", data=draft)
    feature = created["feature"]
    if created["revision"] != 1 or not isinstance(feature, dict):
        raise AssertionError("missing installed Feature")
    fid = str(feature["id"])
    changed = query(*cx, "change", "--revision", "1", "--data", "-",
                 data={"feature_id": fid, "outcome": "Read back the revised scope."})
    if changed["revision"] != 2:
        raise AssertionError("Codex did not advance the same project")
    before = _snapshot_files(root)
    for client in (oc, cx, ()):
        review = query(*client, "review", fid, "--revision", "2")
        target = review["review_feature"]
        if not isinstance(target, dict) or target["id"] != fid or target["status"] != "OPEN":
            raise AssertionError("clients disagree about the open Feature")
        for flag in ("--approve-all", "--close"):
            reply = json.loads(run(*client, "review", fid, flag, "--json", rejected=True))
            if reply["error"]["code"] != "INVALID_REQUEST":
                raise AssertionError("unexpected decision route")
    _ = run("direct", "read", "status", rejected=True)
    _ = run("integrate", "codex", "--direct", rejected=True)
    if before != _snapshot_files(root):
        raise AssertionError("inspection or refused command changed the project")
    started = query(*cx, "implement", "--revision", "2", "--data", "-",
                    data={"feature_id": fid, "phase": "start", "mode": "ALL", "close_feature": False})
    current = started["feature"]
    if not isinstance(current, dict):
        raise AssertionError("missing implementation scope")
    scope = {"feature_id": fid, "mandate_id": current["mandate"]["id"], "task_id": current["tasks"][0]["id"]}
    _ = query(*cx, "implement", "--revision", "3", "--data", "-", data={**scope, "phase": "begin"})
    _ = query(*cx, "implement", "--revision", "4", "--data", "-",
              data={**scope, "phase": "report", "result": "SUCCEEDED", "report": "Fixture export."})
    _ = query(*cx, "verify", "--revision", "5", "--data", "-",
              data={**scope, "criterion_id": current["criteria"][0]["id"], "report": "Ready to review."})
    for client, action, revision, status in ((oc, "all", 6, "OPEN"), (cx, "close", 7, "CLOSED")):
        args = (*client, "review", fid, "--propose", action)
        preview = query(*args)["proposal"]
        if not isinstance(preview, dict) or preview["revision"] != revision:
            raise AssertionError("missing installed chat proposal")
        confirmed = query(*args, "--revision", str(revision), "--relay", preview["proposal_id"])
        receipt = confirmed["receipt"]
        if (not isinstance(receipt, dict) or receipt["source"] != "AGENT_RELAYED"
                or confirmed["status"] != status or confirmed["revision"] != revision + 1):
            raise AssertionError("installed chat decision did not match the proposal")
    before = _snapshot_files(root)
    for agent in ("opencode", "codex"):
        _ = run("integrate", agent, "--remove")
        if agent == "opencode" and query(*cx, "status")["revision"] != 8:
            raise AssertionError("removing OpenCode disrupted Codex")
    after = _snapshot_files(root)
    owned = {".evospec/integrations.json", ".evospec/codex-actions.json", ".evospec/opencode-actions.json"}
    for agent in ("opencode", "codex"):
        owned.update(json.loads(before[f".evospec/{agent}-actions.json"])["resources"])
    expected = {path: content for path, content in before.items() if path not in owned}
    if json.loads(after.pop(".evospec/integrations.json"))["providers"] or after != expected:
        raise AssertionError("removal changed history or unowned files, or left owned resources")
    for agent in ("opencode", "codex"):
        marker = root / f".evospec/{agent}-resources.json"
        _ = marker.write_bytes(b"preserve original registration")
        blocked = _snapshot_files(root)
        for args in (("init", "--agent", agent), ("integrate", "--refresh"), ("integrate", agent, "--remove")):
            if b"retired integration" not in run(*args, rejected=True) or _snapshot_files(root) != blocked:
                raise AssertionError("obsolete registration was not preserved")
        marker.unlink()
    print("Installed CLI passed shared revision 8, chat relay, protected refusals, removal and old registrations")


def _exercise_wheel(wheel: Path, context: RuntimeContext, older: Path | None = None) -> None:
    """Use real uv tool commands and launchers outside the checkout without user state."""
    runtime_root = context.workspace / f"{wheel.parent.name}-{wheel.stem}"
    workspace = runtime_root / "work"
    workspace.mkdir(parents=True)
    tool_dir = runtime_root / "tools"
    scripts = runtime_root / "bin"
    environment = dict(context.environment) | {
        "UV_TOOL_DIR": str(tool_dir), "UV_TOOL_BIN_DIR": str(scripts),
        "PATH": str(scripts) + os.pathsep + context.environment.get("PATH", ""),
    }
    context = RuntimeContext(workspace, environment, context.expected_version)
    executable_suffix = ".exe" if os.name == "nt" else ""
    cli = scripts / f"evospec{executable_suffix}"
    environment_directory = tool_dir / "evospec"
    python = environment_directory / ("Scripts" if os.name == "nt" else "bin") / f"python{executable_suffix}"
    uv = ("uv", "--no-config", "--offline", "tool")
    install = (*uv, "install", "--no-index", "--python", sys.executable, "--no-python-downloads")
    existing = runtime_root / "existing-project"
    existing_before = None
    if older is not None:
        _ = subprocess.run((*install, older.as_uri()), cwd=workspace, env=environment, check=True)
        existing.mkdir()
        _ = subprocess.run(
            (str(cli), "--project", str(existing), "init", "--agent", "opencode"),
            cwd=workspace, env=environment, check=True,
        )
        _ = _exercise_composed_protocol(scripts, executable_suffix, workspace, environment, existing)
        _ = (existing / ".opencode" / "user-resource.txt").write_bytes(b"unowned")
        existing_before = _snapshot_files(existing)
        pinned = subprocess.run(
            (*uv, "upgrade", "evospec", "--no-index", "--no-python-downloads"),
            cwd=workspace, env=environment, capture_output=True, text=True, check=True,
        )
        print(pinned.stdout + pinned.stderr, end="")
        observed = subprocess.check_output((str(cli), "--version"), cwd=workspace, env=environment, text=True)
        if observed != "0.0.0\n":
            raise AssertionError("plain uv upgrade changed the fixed wheel version")
    _ = subprocess.run((*install, wheel.as_uri()), cwd=workspace, env=environment, check=True)
    if existing_before is not None and _snapshot_files(existing) != existing_before:
        raise AssertionError("switching the uv wheel source changed existing project files")
    for name in _SCRIPTS:
        entry = scripts / f"{name}{executable_suffix}"
        discovered = shutil.which(name, path=environment["PATH"])
        if discovered is None or Path(discovered).resolve() != entry.resolve(strict=True):
            raise AssertionError(f"{name} was not discovered in the isolated uv tool bin")
    outside_before = _snapshot_files(workspace)
    doctor = subprocess.run(
        (str(cli), "doctor"), cwd=workspace, env=environment, text=True, capture_output=True, check=False,
    )
    if (
        doctor.returncode != 0 or f"Runtime: evospec {context.expected_version}\n" not in doctor.stdout
        or "Project: not selected" not in doctor.stdout
    ):
        raise AssertionError(f"installed runtime-only doctor failed: exit={doctor.returncode}, output={doctor.stdout!r}")
    if _snapshot_files(workspace) != outside_before or list(workspace.iterdir()):
        raise AssertionError("runtime doctor wrote to its working directory")

    module = subprocess.run(
        (str(python), "-c", "import evospec; print(evospec.__file__)"),
        capture_output=True,
        check=True,
        cwd=workspace,
        env=context.environment,
        text=True,
    )
    installed_module = Path(module.stdout.strip()).resolve()
    if not installed_module.is_relative_to(environment_directory.resolve()):
        raise AssertionError("wheel runtime did not import from its isolated environment")
    _ = subprocess.run(
        (
            str(python),
            "-c",
            "from evospec import persistence\n"
            "assert not hasattr(persistence, 'StateStore'), 'legacy StateStore writer was packaged'\n"
            "assert not hasattr(persistence, '_StateStore'), 'legacy private StateStore writer was packaged'\n",
        ),
        capture_output=True,
        check=True,
        cwd=workspace,
        env=context.environment,
        text=True,
    )
    for alias in ("version", "--version", "-v"):
        version = subprocess.run(
            (str(scripts / f"evospec{executable_suffix}"), alias), capture_output=True,
            check=True, cwd=workspace, env=context.environment, text=True,
        )
        if version.stdout != context.expected_version + "\n" or version.stderr:
            raise AssertionError(f"installed console alias {alias} does not match artifact metadata")

    root = workspace / "repository cafe\u0301 \u6f22\u5b57"
    root.mkdir()
    metadata, = installed_module.parents[1].glob("evospec-*.dist-info/METADATA")
    _verify_invalid_protocol_version(metadata, scripts, executable_suffix, workspace, root, context)
    _ = subprocess.run(
        (str(scripts / f"evospec{executable_suffix}"), "--project", str(root), "init", "--agent", "opencode"),
        check=True,
        cwd=workspace,
        env=context.environment,
    )
    package = installed_module.parent / "resources"
    for retired in ("codex_mcp.py", "codex_direct.py", "codex_tools.py", "direct_confirmation.py",
                    "opencode_integration.py", "codex_integration.py", "_private_desktop.py", "_direct_window.py",
                    "resources/opencode/plugins", "resources/opencode/skills",
                    "resources/codex/SKILL.md", "resources/codex/DIRECT.md"):
        if (installed_module.parent / retired).exists():
            raise AssertionError(f"wheel includes retired adapter: {retired}")
    commands = {p.stem.removeprefix("evospec.") for p in (package / "opencode/commands").glob("evospec.*.md")}
    skills = package / "codex/skills"
    if len(commands) != 17 or commands != {p.name.removeprefix("evospec-") for p in skills.glob("evospec-*")}:
        raise AssertionError("installed wheel lacks matching explicit actions")
    for action in commands:
        folder = skills / f"evospec-{action}"
        if not (folder / "SKILL.md").is_file() or not (folder / "agents/openai.yaml").is_file():
            raise AssertionError(f"incomplete explicit skill: {action}")
    if (root / "opencode.json").exists() or (root / ".opencode" / "package.json").exists():
        raise AssertionError("OpenCode integration created an unrelated dependency or config file")
    status = _exercise_composed_protocol(scripts, executable_suffix, workspace, context.environment, root)
    if status.get("mode") != "COMPOSED":
        raise AssertionError("installed protocol did not preserve Composed authority")

    explicit_root = workspace / "explicit-project"
    explicit_root.mkdir()
    for args in (("init", "--agent", "opencode", "--agent", "codex"), ("integrate", "--refresh"), ("doctor",)):
        _ = subprocess.run((str(cli), "--project", str(explicit_root), *args), cwd=workspace,
                           env=context.environment, capture_output=True, check=True, timeout=60)
    if (len(list((explicit_root / ".opencode/commands").glob("evospec.*.md"))) != 17
            or len(list((explicit_root / ".agents/skills").glob("evospec-*/SKILL.md"))) != 17
            or any((explicit_root / name).exists() for name in (".evospec/continuity.json", ".opencode/plugins",
                                                                  ".codex/config.toml"))):
        raise AssertionError("unexpected explicit installation footprint")

    _exercise_explicit_clients(cli, explicit_root, context)

    legacy_protocol_root = workspace / "legacy-protocol-root"
    legacy_protocol_root.mkdir()
    legacy_executable = scripts / f"evospec-agent-protocol{executable_suffix}"
    for action in ("context", "init"):
        _assert_protocol_rejected_without_changes(
            legacy_executable,
            legacy_protocol_root,
            workspace,
            context.environment,
            {"action": action},
        )

    legacy_marker_root = workspace / "legacy-marker-root"
    legacy_marker = legacy_marker_root / ".evospec" / "state.json"
    legacy_marker.parent.mkdir(parents=True)
    legacy_marker_bytes = b"\x00legacy StateStore authority\xff"
    legacy_marker.write_bytes(legacy_marker_bytes)
    _assert_protocol_rejected_without_changes(
        legacy_executable,
        legacy_marker_root,
        workspace,
        context.environment,
        _continuity_request("status"),
    )
    _assert_protocol_rejected_without_changes(
        legacy_executable,
        legacy_marker_root,
        workspace,
        context.environment,
        _continuity_request(
            "specify", expected_revision=0,
            data=_composed_specification_data("Must not overwrite legacy authority"),
        ),
    )
    if legacy_marker.read_bytes() != legacy_marker_bytes:
        raise AssertionError("Composed query altered legacy authority bytes")

    mixed_root = workspace / "mixed-authority-root"
    mixed_root.mkdir()
    mixed_status = _exercise_composed_protocol(scripts, executable_suffix, workspace, context.environment, mixed_root)
    mixed_revision = mixed_status.get("revision")
    if type(mixed_revision) is not int:
        raise AssertionError("installed Composed status omitted its integer revision")
    mixed_marker = mixed_root / ".evospec" / "state.json"
    mixed_marker_bytes = b"legacy bytes must remain untouched"
    mixed_marker.write_bytes(mixed_marker_bytes)
    for request in (
        _continuity_request("status"),
        _continuity_request("plan", expected_revision=mixed_revision, data={"plan": "must be rejected"}),
    ):
        _assert_protocol_rejected_without_changes(
            legacy_executable, mixed_root, workspace, context.environment, request,
        )
    if mixed_marker.read_bytes() != mixed_marker_bytes:
        raise AssertionError("Composed read or mutation altered mixed legacy bytes")

    cli_help = subprocess.run(
        (str(cli), "--help"),
        capture_output=True,
        check=False,
        cwd=workspace,
        env=context.environment,
        text=True,
    )
    if cli_help.returncode != 0 or "doctor" not in cli_help.stdout:
        raise AssertionError("installed console CLI did not expose doctor")
    legacy_environment = dict(context.environment)
    _ = legacy_environment.pop("PYTHONUTF8", None)
    legacy_environment["PYTHONIOENCODING"] = "cp1252"
    legacy_encoding = subprocess.run(
        (str(python), "-c", "import sys; print(sys.stdout.encoding)"),
        capture_output=True,
        check=False,
        cwd=workspace,
        env=legacy_environment,
    )
    if legacy_encoding.returncode != 0 or legacy_encoding.stdout.splitlines() != [b"cp1252"]:
        raise AssertionError(
            f"installed Python did not use cp1252 stdout: returncode={legacy_encoding.returncode}, stdout={legacy_encoding.stdout!r}, stderr={legacy_encoding.stderr!r}"
        )
    doctor_before = _snapshot_files(root)
    doctor = subprocess.run(
        (str(cli), "--project", str(root), "doctor"),
        capture_output=True,
        check=False,
        cwd=workspace,
        env=legacy_environment,
    )
    doctor_after = _snapshot_files(root)
    if doctor_after != doctor_before:
        raise AssertionError("installed Composed doctor changed fixture files")
    doctor_output = doctor.stdout.decode("utf-8", errors="backslashreplace")
    expected_project = f"Project: USABLE {root.resolve()}"
    if (
        doctor.returncode != 0
        or expected_project not in doctor_output.splitlines()
        or "Authority: COMPOSED" not in doctor_output
    ):
        raise AssertionError(
            f"installed Composed doctor smoke failed under cp1252: returncode={doctor.returncode}, stdout={doctor.stdout!r}, stderr={doctor.stderr!r}, expected_project={ascii(expected_project)}"
        )

    unrelated = root / ".opencode" / "unrelated.txt"
    _ = unrelated.write_bytes(b"unowned OpenCode resource")
    project_before = _snapshot_files(root)
    _ = subprocess.run(
        (str(cli), "--project", str(root), "integrate", "--refresh"),
        cwd=workspace, env=environment, check=True,
    )
    if _snapshot_files(root) != project_before:
        raise AssertionError("explicit refresh of the current integration changed resource or authority bytes")
    _ = subprocess.run((*uv, "uninstall", "evospec"), cwd=workspace, env=environment, check=True)
    if environment_directory.exists() or any((scripts / f"{name}{executable_suffix}").exists() for name in _SCRIPTS):
        raise AssertionError("uv uninstall did not remove the isolated runtime and its launchers")
    if _snapshot_files(root) != project_before:
        raise AssertionError("uv uninstall changed project resources or workflow authority")
    if existing_before is not None and _snapshot_files(existing) != existing_before:
        raise AssertionError("uv runtime lifecycle changed existing project files")


if __name__ == "__main__":
    main()
