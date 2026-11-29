"""Standalone read, diagnostic, dashboard, and integration commands."""

from __future__ import annotations

import argparse
from importlib import metadata
from pathlib import Path
import sys
import tomllib
from collections.abc import Sequence
from typing import TextIO

from .dashboard import DEFAULT_PORT, serve
from .domain import ContinuityError
from .opencode_integration import (
    IntegrationRegistry,
    OpenCodeIntegrationInspection,
    OpenCodeIntegrationProvider,
)
from .persistence import IntegrationRegistryError, RecoveryError
from .workflow import WorkflowService


class _ArgumentParser(argparse.ArgumentParser):
    version: str = ""


def _tcp_port(value: str) -> int:
    try:
        port = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("port must be an integer from 1 through 65535") from error
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError("port must be an integer from 1 through 65535")
    return port


def _parser() -> _ArgumentParser:
    parser = _ArgumentParser(prog="evospec")
    parser.version = _version()
    parser.add_argument("-v", "--version", action="version", version=parser.version)
    parser.add_argument(
        "--project",
        dest="root",
        default=".",
        metavar="PROJECT",
        help="Project directory (default: current directory)",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status")
    commands.add_parser("doctor")
    ui = commands.add_parser("ui")
    ui.add_argument("--port", type=_tcp_port, default=DEFAULT_PORT, metavar="PORT")
    ui.add_argument("--no-open", action="store_true", help="Do not open the dashboard in a browser")
    integration = commands.add_parser("integrate")
    integration.add_argument("target", choices=("opencode",), nargs="?")
    integration.add_argument("--dry-run", action="store_true")
    integration.add_argument("--remove", action="store_true")
    integration.add_argument("--refresh", action="store_true")
    return parser


def _version() -> str:
    """Return installed package metadata, or the source project's static metadata."""
    try:
        installed_version = metadata.version("evospec")
    except metadata.PackageNotFoundError:
        installed_version = None
    if installed_version is not None:
        return installed_version
    source_metadata = tomllib.loads(
        (Path(__file__).parents[1] / "pyproject.toml").read_text(encoding="utf-8"),
    )
    return source_metadata["project"]["version"]


def main(argv: Sequence[str] | None = None, output: TextIO | None = None) -> int:
    """Run one supported standalone command and return a stable process status."""
    arguments = _parser().parse_args(argv)
    target = output if output is not None else sys.stdout
    if output is None:
        # Keep default CLI output UTF-8 when pipes inherit a legacy Windows codec.
        reconfigure = getattr(target, "reconfigure", None)
        if callable(reconfigure) and getattr(target, "encoding", None) != "utf-8":
            reconfigure(encoding="utf-8")
    if arguments.command == "integrate":
        if arguments.refresh and arguments.target is not None:
            _parser().error("--refresh cannot be combined with an integration provider")
        if arguments.refresh and arguments.remove:
            _parser().error("--refresh cannot be combined with --remove")
        if not arguments.refresh and arguments.target is None:
            _parser().error("an integration provider is required unless --refresh is used")
        registry = IntegrationRegistry((OpenCodeIntegrationProvider(),))
        try:
            if arguments.refresh:
                result = registry.refresh(Path(arguments.root), dry_run=arguments.dry_run)
            else:
                provider_name = arguments.target
                if not isinstance(provider_name, str):
                    _parser().error("an integration provider is required unless --refresh is used")
                result = registry.integrate(
                    Path(arguments.root), provider_name,
                    dry_run=arguments.dry_run, remove=arguments.remove,
                )
        except IntegrationRegistryError as error:
            print(f"ERROR {error}", file=target)
            return 2
        if result.conflicts:
            print(f"ERROR conflicts: {', '.join(result.conflicts)}", file=target)
            return 2
        print(" | ".join(result.changed) if result.changed else "CURRENT", file=target)
        return 0
    if arguments.command == "ui":
        try:
            serve(Path(arguments.root), arguments.port, open_browser=not arguments.no_open)
        except OSError as error:
            print(f"ERROR {error}", file=target)
            return 2
        return 0

    workflow = WorkflowService.open(Path(arguments.root))
    if arguments.command == "status":
        try:
            status = _composed_status(workflow)
        except ContinuityError as error:
            _render_rejected_authority(error, target)
            return 2
        except RecoveryError as error:
            print("Authority: RECOVERY_REQUIRED", file=target)
            print(f"ERROR {error}", file=target)
            return 2
        _render_status(status, target)
        return 0
    if arguments.command == "doctor":
        return _render_doctor(Path(arguments.root), workflow, target)
    raise AssertionError(f"unexpected command {arguments.command}")


_READ_ONLY_SESSION_ID = "evospec:read-only-status"


def _composed_status(workflow: WorkflowService) -> dict[str, object] | None:
    try:
        return workflow.continuity("status", None, _READ_ONLY_SESSION_ID)
    except ContinuityError as error:
        if error.code == "CONTINUITY_NOT_INITIALIZED":
            return None
        raise


def _render_rejected_authority(error: ContinuityError, output: TextIO) -> None:
    print(f"Authority: REJECTED ({error.code})", file=output)
    print(f"ERROR {error}", file=output)


def _render_status(status: dict[str, object] | None, output: TextIO) -> None:
    if status is None:
        print("Authority: UNINITIALIZED", file=output)
        print("Status: no Composed authority exists", file=output)
        return
    if status.get("mode") != "COMPOSED":
        raise ValueError("Composed status projection returned an unexpected mode")
    print(f"Authority: {status.get('status', 'COMPOSED')}", file=output)
    if type(status.get("revision")) is int:
        print(f"Revision: {status['revision']}", file=output)
    feature = status.get("selected_feature")
    if isinstance(feature, dict):
        print(f"Selected Feature: {feature.get('title', feature.get('id', 'unavailable'))}", file=output)
        print(f"Feature status: {feature.get('status', 'unavailable')}", file=output)
        readiness = feature.get("close_readiness")
        if isinstance(readiness, dict):
            print(f"Feature close readiness: {readiness.get('status', 'unavailable')}", file=output)
        acceptance = feature.get("acceptance")
        if isinstance(acceptance, dict):
            print(f"Feature acceptance: {acceptance.get('status', 'unavailable')}", file=output)
        elif acceptance is None and "acceptance" in feature:
            print("Feature acceptance: NOT_RECORDED", file=output)
        criteria = feature.get("criteria")
        if isinstance(criteria, list):
            evidence = ", ".join(
                f"{item.get('id', 'criterion')}={item.get('evidence_status', 'unavailable')}"
                for item in criteria if isinstance(item, dict)
            )
            if evidence:
                print(f"Criterion evidence: {evidence}", file=output)
        tasks = feature.get("tasks")
        if isinstance(tasks, list):
            print(f"Tasks: {len(tasks)}", file=output)


def _render_doctor(root: Path, workflow: WorkflowService, output: TextIO) -> int:
    try:
        target = root.resolve()
    except OSError:
        print(f"Runtime: evospec {_version()}", file=output)
        print("Project: UNUSABLE", file=output)
        return 2
    if not target.is_dir():
        print(f"Runtime: evospec {_version()}", file=output)
        print("Project: UNUSABLE", file=output)
        return 2
    integration = OpenCodeIntegrationProvider().inspect(target)
    print(f"Runtime: evospec {_version()}", file=output)
    print(f"Project: USABLE {target}", file=output)
    try:
        status = _composed_status(workflow)
    except (ContinuityError, RecoveryError) as error:
        if isinstance(error, ContinuityError):
            _render_rejected_authority(error, output)
            error_code = error.code
        else:
            print("Authority: RECOVERY_REQUIRED", file=output)
            print(f"ERROR {error}", file=output)
            error_code = "RECOVERY_REQUIRED"
        print("CLI: BLOCKED", file=output)
        _render_integration(integration, output)
        _render_opencode_readiness(integration, output)
        print(f"Workflow: UNAVAILABLE - Composed authority rejected ({error_code})", file=output)
        print("Readiness: BLOCKED", file=output)
        _render_remediation(integration, output)
        return 2
    if status is None:
        print("Authority: UNINITIALIZED", file=output)
        cli_readiness = "ACTION_REQUIRED"
        print("Workflow: no Composed work", file=output)
    else:
        if status.get("mode") != "COMPOSED":
            print("Authority: REJECTED (unexpected projection mode)", file=output)
            print("CLI: BLOCKED", file=output)
            _render_integration(integration, output)
            _render_opencode_readiness(integration, output)
            print("Workflow: UNAVAILABLE - Composed projection mode is unrecognized", file=output)
            print("Readiness: BLOCKED", file=output)
            _render_remediation(integration, output)
            return 2
        revision = status.get("revision")
        authority = status.get("status", "COMPOSED")
        print(f"Authority: {authority}" + (f" revision {revision}" if type(revision) is int else ""), file=output)
        cli_readiness = "BLOCKED" if "status" in status else "READY"
        _render_doctor_workflow(status, output)
    print(f"CLI: {cli_readiness}", file=output)
    _render_integration(integration, output)
    _render_opencode_readiness(integration, output)
    exit_code = _doctor_exit_code(status, integration)
    readiness = "READY" if exit_code == 0 else "ACTION_REQUIRED" if exit_code == 1 else "BLOCKED"
    print(f"Readiness: {readiness}", file=output)
    _render_remediation(
        integration, output,
        authority_ready=status is not None and "status" not in status,
    )
    return exit_code


def _doctor_exit_code(
    status: dict[str, object] | None,
    integration: OpenCodeIntegrationInspection,
) -> int:
    if integration.state in ("UNREADABLE", "CONFLICT"):
        return 2
    if status is None:
        return 1
    if status.get("mode") != "COMPOSED" or "status" in status:
        return 2
    return 0 if integration.state == "CURRENT" else 1


def _render_doctor_workflow(status: dict[str, object], output: TextIO) -> None:
    feature = status.get("selected_feature")
    if not isinstance(feature, dict):
        print("Workflow: no active work", file=output)
        return
    print(f"Workflow: {feature.get('title', feature.get('id', 'Feature'))} / {feature.get('status', 'unavailable')}", file=output)


def _render_opencode_readiness(inspection: OpenCodeIntegrationInspection, output: TextIO) -> None:
    readiness = "READY" if inspection.state == "CURRENT" else "REFRESH_REQUIRED" if inspection.state in ("STALE", "MISSING") else "BLOCKED"
    print(f"OpenCode readiness: {readiness}", file=output)


def _render_remediation(
    integration: OpenCodeIntegrationInspection,
    output: TextIO,
    *,
    authority_ready: bool = False,
) -> None:
    if integration.state in ("STALE", "MISSING"):
        print("Remediation: evospec integrate --refresh", file=output)
    elif integration.state in ("CONFLICT", "UNREADABLE"):
        print("Remediation: manual review required", file=output)
    elif not authority_ready:
        print("Remediation: create or manually reconcile Composed authority", file=output)


def _render_integration(inspection: OpenCodeIntegrationInspection, output: TextIO) -> None:
    resource_states = ", ".join(
        f"{state}:{sum(1 for _, observed in inspection.resources if observed == state)}"
        for state in (
            "CURRENT", "STALE", "CONFLICT", "UNREADABLE", "MISSING",
            "RETIRED_OWNED", "RETIRED_CONFLICT", "RETIRED_UNREADABLE",
        )
        if any(observed == state for _, observed in inspection.resources)
    )
    summary = f"OpenCode: {inspection.state} registration:{inspection.registration} manifest:{inspection.manifest} resources:{resource_states}"
    print(summary, file=output)
    retired = sorted(
        (path, state) for path, state in inspection.resources
        if state.startswith("RETIRED_")
    )
    if retired:
        details = ", ".join(f"{state} {path}" for path, state in retired)
        print(f"OpenCode retired resources: {details}", file=output)


if __name__ == "__main__":
    raise SystemExit(main())
