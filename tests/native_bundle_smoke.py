# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Exercise a copied host-native bundle without a Python runtime on its environment path."""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from hashlib import sha256
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))

from tests._tempdir import TemporaryDirectory
from evospec.version import source_version

from scripts.build_native_bundle import (
    PLATFORMS,
    executable_suffix,
    host_platform,
    validate_public_layout,
)


def main() -> int:
    """Copy the bundle outside the checkout and exercise every public executable."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--bundle", required=True, type=Path)
    parser.add_argument("--platform", choices=sorted(PLATFORMS))
    arguments = parser.parse_args()
    bundle = arguments.bundle.resolve()
    target = host_platform(platform.system(), platform.machine())
    if arguments.platform is not None and arguments.platform != target:
        raise ValueError(f"native smoke target {arguments.platform} does not match host {target}")
    suffix = executable_suffix(target)
    with TemporaryDirectory(prefix="evospec-native-smoke-") as temporary:
        copied_bundle = Path(temporary) / "bundle"
        shutil.copytree(bundle, copied_bundle)
        pythonless_path = copied_bundle.parent / "pythonless-path"
        pythonless_path.mkdir()
        _verify_layout(copied_bundle, target)
        _verify_version(copied_bundle / f"evospec{suffix}", copied_bundle, pythonless_path)
        _verify_dashboard_resources(copied_bundle)
        workspace = copied_bundle.parent / "workspace"
        workspace.mkdir()
        _verify_integration(copied_bundle, workspace, pythonless_path, suffix)
        _verify_composed_protocols(copied_bundle, workspace, pythonless_path, suffix)
        _verify_protocol_identity_rejection(copied_bundle, workspace, pythonless_path, suffix)
        _verify_relocated_integration(copied_bundle, workspace, pythonless_path, suffix)
    return 0


def _native_environment(pythonless_path: Path) -> dict[str, str]:
    environment = {
        name: value
        for name, value in os.environ.items()
        if name.upper() not in {"PATH", "PYTHONHOME", "PYTHONPATH"}
    }
    environment["PATH"] = str(pythonless_path)
    aliases = ("python", "pip", "python3", "pip3", *(("py",) if os.name == "nt" else ()))
    for alias in aliases:
        resolved = shutil.which(alias, path=environment["PATH"])
        if resolved is not None:
            raise AssertionError(f"native child PATH resolves {alias} to {resolved}")
    return environment


def _verify_layout(bundle: Path, target: str) -> None:
    try:
        _ = validate_public_layout(bundle, target)
    except ValueError as error:
        raise AssertionError(str(error)) from error


def _verify_version(executable: Path, cwd: Path, pythonless_path: Path) -> None:
    expected = source_version(Path(__file__).resolve().parents[1]) + "\n"
    for option in ("version", "--version", "-v"):
        result = subprocess.run(
            (str(executable), option), check=True, capture_output=True, cwd=cwd,
            env=_native_environment(pythonless_path), text=True,
        )
        if result.stdout != expected or result.stderr:
            raise AssertionError(f"native evospec {option} disagrees with source identity")


def _verify_dashboard_resources(bundle: Path) -> None:
    resources = bundle / "_internal" / "evospec" / "resources" / "dashboard"
    missing = tuple(name for name in ("index.html", "dashboard.css", "dashboard.js") if not (resources / name).is_file())
    if missing:
        raise AssertionError(f"native bundle omitted dashboard resources: {missing}")


def _snapshot_files(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file()
    }


def _verify_protocol_identity_rejection(bundle: Path, workspace: Path, pythonless_path: Path, suffix: str) -> None:
    authority = bundle / "_internal/.project-version"
    saved = authority.with_name(".project-version-original")
    before = _snapshot_files(workspace)
    authority.rename(saved)
    try:
        for corrupt in (False, True):
            if corrupt:
                authority.write_bytes(b"malformed\n")
            for entrypoint in ("evospec-agent", "evospec-agent-protocol"):
                result = subprocess.run(
                    (str(bundle / f"{entrypoint}{suffix}"), "--root", str(workspace)),
                    capture_output=True, cwd=workspace, env=_native_environment(pythonless_path),
                    input=json.dumps(_composed_request("status")), text=True, timeout=45,
                )
                if result.returncode != 2 or json.loads(result.stdout)["error"]["code"] != "INVALID_RUNTIME_IDENTITY":
                    raise AssertionError(f"{entrypoint} accepted an invalid embedded version")
                if _snapshot_files(workspace) != before:
                    raise AssertionError("invalid embedded version modified consumer files")
    finally:
        saved.replace(authority)


def _composed_request(
    operation: str,
    *,
    expected_revision: int | None = None,
    data: dict[str, object] | None = None,
) -> dict[str, object]:
    request: dict[str, object] = {
        "action": "continuity",
        "operation": operation,
        "session_id": "native-bundle-smoke",
    }
    if expected_revision is not None:
        request["expected_revision"] = expected_revision
    if data is not None:
        request["data"] = data
    return request


def _invoke_native_protocol(
    executable: Path,
    root: Path,
    cwd: Path,
    environment: dict[str, str],
    request: dict[str, object],
) -> dict[str, object]:
    result = subprocess.run(
        (str(executable), "--root", str(root)),
        check=True,
        capture_output=True,
        cwd=cwd,
        env=environment,
        input=json.dumps(request, ensure_ascii=False),
        text=True,
    )
    payload = json.loads(result.stdout)
    if not isinstance(payload, dict):
        raise AssertionError(f"{executable.name} returned a non-object response")
    return payload


def _assert_native_rejection_preserves_bytes(
    executable: Path,
    root: Path,
    cwd: Path,
    environment: dict[str, str],
    request: dict[str, object],
) -> None:
    before = _snapshot_files(root)
    response = _invoke_native_protocol(executable, root, cwd, environment, request)
    if not isinstance(response.get("error"), dict):
        raise AssertionError(f"retired or mixed-authority request was not rejected: {request}")
    if _snapshot_files(root) != before:
        raise AssertionError(f"rejected native protocol request changed fixture bytes: {request}")


def _verify_composed_protocols(
    bundle: Path, workspace: Path, pythonless_path: Path, suffix: str,
) -> None:
    """Exercise the bundled Composed writer/read path without a Python PATH or model."""
    environment = _native_environment(pythonless_path)
    agent = bundle / f"evospec-agent{suffix}"
    protocol = bundle / f"evospec-agent-protocol{suffix}"
    specification = _composed_request(
        "specify",
        expected_revision=0,
        data={
            "title": "Native Composed Feature",
            "outcome": "The bundled protocol persists and recovers Composed authority.",
            "criteria": [{
                "description": "The native Composed query returns this Feature.",
                "check_kind": "python-unittest",
                "check_target": "tests.test_agent_protocol",
            }],
            "increments": [],
            "tasks": [{
                "title": "Read bundled Composed status",
                "description": "Use the provider-neutral native protocol.",
                "criteria": [0],
            }],
            "plan": "Exercise the native Composed writer and reader.",
        },
    )
    created = _invoke_native_protocol(agent, workspace, workspace.parent, environment, specification)
    if "error" in created or not isinstance(created.get("continuity"), dict):
        raise AssertionError(f"native agent did not create Composed authority: {created}")
    projection = created["continuity"]
    assert isinstance(projection, dict)
    feature = projection.get("selected_feature")
    if (
        projection.get("mode") != "COMPOSED"
        or projection.get("revision") != 1
        or not isinstance(feature, dict)
        or feature.get("title") != "Native Composed Feature"
    ):
        raise AssertionError("native agent returned an unexpected Composed mutation")

    before_status = _snapshot_files(workspace)
    status_response = _invoke_native_protocol(
        protocol, workspace, workspace.parent, environment, _composed_request("status"),
    )
    if "error" in status_response or not isinstance(status_response.get("continuity"), dict):
        raise AssertionError(f"native protocol could not query Composed authority: {status_response}")
    status = status_response["continuity"]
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
        raise AssertionError("native protocol returned a non-Composed status projection")
    if _snapshot_files(workspace) != before_status:
        raise AssertionError("native Composed status query changed fixture bytes")

    legacy_route = workspace.parent / "legacy-route"
    legacy_route.mkdir()
    for action in ("context", "init"):
        _assert_native_rejection_preserves_bytes(
            protocol, legacy_route, workspace.parent, environment, {"action": action},
        )

    legacy_root = workspace.parent / "legacy-marker"
    marker = legacy_root / ".evospec" / "state.json"
    marker.parent.mkdir(parents=True)
    marker_bytes = b"\x00native legacy authority\xff"
    marker.write_bytes(marker_bytes)
    _assert_native_rejection_preserves_bytes(
        protocol, legacy_root, workspace.parent, environment, _composed_request("status"),
    )
    _assert_native_rejection_preserves_bytes(
        protocol, legacy_root, workspace.parent, environment, specification,
    )
    if marker.read_bytes() != marker_bytes:
        raise AssertionError("native Composed query altered legacy authority bytes")

    mixed_root = workspace.parent / "mixed-authority"
    mixed_root.mkdir()
    mixed = _invoke_native_protocol(agent, mixed_root, workspace.parent, environment, specification)
    if "error" in mixed or not isinstance(mixed.get("continuity"), dict):
        raise AssertionError("native mixed-authority fixture could not be initialized before marker insertion")
    mixed_projection = mixed["continuity"]
    assert isinstance(mixed_projection, dict)
    mixed_revision = mixed_projection.get("revision")
    if type(mixed_revision) is not int:
        raise AssertionError("native Composed projection omitted its integer revision")
    mixed_marker = mixed_root / ".evospec" / "state.json"
    mixed_marker_bytes = b"native mixed legacy bytes"
    mixed_marker.write_bytes(mixed_marker_bytes)
    for request in (
        _composed_request("status"),
        _composed_request("plan", expected_revision=mixed_revision, data={"plan": "must be rejected"}),
    ):
        _assert_native_rejection_preserves_bytes(
            protocol, mixed_root, workspace.parent, environment, request,
        )
    if mixed_marker.read_bytes() != mixed_marker_bytes:
        raise AssertionError("native Composed query or mutation altered mixed legacy bytes")

    legacy_cli = subprocess.run(
        (str(bundle / f"evospec{suffix}"), "--project", str(legacy_route), "init"),
        check=False,
        capture_output=True,
        cwd=workspace.parent,
        env=environment,
        text=True,
    )
    if legacy_cli.returncode == 0 or _snapshot_files(legacy_route):
        raise AssertionError("native CLI accepted or persisted the retired legacy init writer")


def verify_native_commands(plugin: str, bundle: Path, suffix: str) -> str:
    if "CLI_COMMAND" in plugin:
        raise AssertionError("Composed plugin must not carry a legacy CLI command adapter")
    match = re.search(r"const AGENT_COMMAND = (\[[^\n]+\])", plugin)
    if match is None:
        raise AssertionError("generated V2 plugin does not declare AGENT_COMMAND as JSON")
    agent_command = json.loads(match.group(1))
    if (
        not isinstance(agent_command, list)
        or len(agent_command) != 1
        or not isinstance(agent_command[0], str)
        or not agent_command[0]
    ):
        raise AssertionError("generated AGENT_COMMAND must contain exactly one nonempty string")
    generated_agent = Path(agent_command[0])
    expected_agent = bundle / f"evospec-agent{suffix}"
    if not generated_agent.exists():
        raise AssertionError("generated V2 plugin references a missing native agent")
    if generated_agent.name != expected_agent.name:
        raise AssertionError("generated V2 plugin references the wrong native agent basename")
    if not os.path.samefile(generated_agent, expected_agent):
        raise AssertionError("generated V2 plugin does not reference the sibling native agent")
    return match.group(1)


def _verify_integration(bundle: Path, workspace: Path, pythonless_path: Path, suffix: str) -> None:
    subprocess.run(
        (str(bundle / f"evospec{suffix}"), "--project", str(workspace), "integrate", "opencode"),
        check=True,
        cwd=workspace.parent,
        env=_native_environment(pythonless_path),
    )
    plugin_path = workspace / ".opencode" / "plugins" / "evospec" / "index.ts"
    plugin = plugin_path.read_text(encoding="utf-8")
    manifest = json.loads((workspace / ".evospec" / "opencode-resources.json").read_text(encoding="utf-8"))
    _ = verify_native_commands(plugin, bundle, suffix)
    if any(
        marker in plugin
        for marker in (
            "continuation.mjs", "evospec_context", "StateStore",
            "evospec_accepted_task_progress", "evospec_criterion_test",
        )
    ):
        raise AssertionError("native plugin contains a retired protocol or legacy route")
    expected_resources = {
        ".opencode/plugins/evospec/index.ts",
        ".opencode/skills/evospec/SKILL.md",
        ".opencode/skills/evospec/IMPLEMENTATION.md",
        ".opencode/commands/evospec.constitution.md",
        ".opencode/commands/evospec.adopt.md",
        ".opencode/commands/evospec.specify.md",
        ".opencode/commands/evospec.plan.md",
        ".opencode/commands/evospec.tasks.md",
        ".opencode/commands/evospec.implement.md",
        ".opencode/commands/evospec.use.md",
        ".opencode/commands/evospec.change.md",
        ".opencode/commands/evospec.verify.md",
        ".opencode/commands/evospec.pause.md",
        ".opencode/commands/evospec.resume.md",
        ".opencode/commands/evospec.close.md",
        *(f".opencode/commands/evospec.{name}.md" for name in (
            "clarify", "status",
        )),
    }
    if set(manifest["resources"]) != expected_resources:
        raise AssertionError("native integration manifest omitted or added an unexpected resource")


def _verify_relocated_integration(bundle: Path, project: Path, pythonless_path: Path, suffix: str) -> None:
    """A manual move leaves the project alone; explicit refresh rebinds only owned bytes."""
    plugin_key = ".opencode/plugins/evospec/index.ts"
    manifest_key = ".evospec/opencode-resources.json"
    plugin = project / plugin_key
    foreign = project / ".opencode/commands/local-note.md"
    _ = foreign.write_bytes(b"# Unowned command\n")
    before = _snapshot_files(project)
    original = before[plugin_key]
    old_binding = verify_native_commands(original.decode("utf-8"), bundle, suffix)
    relocated = bundle.rename(bundle.with_name("relocated bundle"))
    if _snapshot_files(project) != before:
        raise AssertionError("manual bundle relocation changed project files")
    refresh = (str(relocated / f"evospec{suffix}"), "--project", str(project), "integrate", "--refresh")
    environment = _native_environment(pythonless_path)
    edited = original + b"\n// User change\n"
    _ = plugin.write_bytes(edited)
    conflict = subprocess.run(refresh, cwd=project.parent, env=environment, capture_output=True, timeout=60)
    if (conflict.returncode != 2 or conflict.stdout.splitlines() != [f"ERROR conflicts: {plugin_key}".encode()]
            or _snapshot_files(project) != (before | {plugin_key: edited})):
        raise AssertionError("native refresh did not preserve the conflicting project")
    _ = plugin.write_bytes(original)
    _ = subprocess.run(refresh, cwd=project.parent, env=environment, check=True, timeout=60)
    after = _snapshot_files(project)
    new_binding = verify_native_commands(after[plugin_key].decode("utf-8"), relocated, suffix)
    expected = original.replace(old_binding.encode(), new_binding.encode(), 1)
    ownership = json.loads(before[manifest_key])
    ownership["resources"][plugin_key] = sha256(expected).hexdigest()
    if (old_binding == new_binding or after[plugin_key] != expected or json.loads(after[manifest_key]) != ownership
            or after != (before | {plugin_key: expected, manifest_key: after[manifest_key]})):
        raise AssertionError("native refresh changed files or ownership other than the agent binding")


if __name__ == "__main__":
    raise SystemExit(main())
