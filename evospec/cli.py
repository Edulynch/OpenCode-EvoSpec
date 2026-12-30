"""Terminal commands and explicit project integrations."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
from collections.abc import Sequence
from typing import TextIO

from . import cli_workflow
from .action_catalog import ACTIONS, instructions
from .domain import ContinuityError
from .integrations import (
    EXPLICIT, IntegrationRegistry, IntegrationInspection, check_indexed_project, project_directory_id,
    record_integration_project,
)
from .persistence import IntegrationRegistryError, RecoveryError, load_integration_index, load_approval_index, set_approval, set_reviewer, REVIEWERS
from .update import check_update
from .version import runtime_version as _version
from .workflow import WorkflowService


class _ArgumentParser(argparse.ArgumentParser):
    version: str = ""


_GUIDE = (
    "Use an exact Feature code or ID from list and task, mandate and criterion IDs from status or review. "
    "Open a local handle with evospec session open. Keep --session HANDLE before the command. "
    "Writes require --revision N from the same project. Supply one UTF-8 JSON object (up to 1 MiB) "
    "through --data - on stdin where supported. Use --json for JSON v1. "
    "Exit codes: 0 success, 1 action required or cancelled, 2 rejected or failed. "
    "On permission denial stop and request scoped access. On stale revision or interrupted publication, "
    "read status again and reconcile before retrying. Never change clients to bypass denial."
)


def _parser() -> _ArgumentParser:
    parser = _ArgumentParser(prog="evospec", allow_abbrev=False, epilog=_GUIDE)
    parser.version = _version()
    parser.add_argument("-v", "--version", action="version", version=parser.version)
    parser.add_argument(
        "--project",
        dest="root",
        metavar="PROJECT",
        help="Project directory (default: current directory)",
    )
    parser.add_argument("--client", action="append", choices=("codex", "opencode"), help="Use the registered host at its project root")
    parser.add_argument("--session", action="append", help="Terminal or OpenCode handle returned by session open")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("version")
    help_command = commands.add_parser("help", help="Show CLI guidance or an explicit host action")
    help_command.add_argument("topic", nargs="?", choices=[a.name for a in ACTIONS], help="Host action")
    for name in cli_workflow.COMMANDS:
        query = commands.add_parser(name, allow_abbrev=False, help=cli_workflow.COMMANDS[name],
                                    description=cli_workflow.COMMANDS[name], epilog=_GUIDE)
        query.add_argument("--json", action="store_true", help="Print one JSON v1 result")
        if name == "session":
            query.add_argument("action", choices=("open",))
        else:
            query.add_argument("--revision", action="append", type=int, help="Pin an exact project revision")
        if name == "review":
            query.add_argument("feature", help="Exact Feature code or ID")
            query.add_argument("--view", action="append", choices=cli_workflow.VIEWS, help="Complete rows at --revision")
            query.add_argument("--offset", action="append", type=int, help="Page cursor from the same revision")
            query.add_argument("--approve-all", action="store_true", help="Confirm pending reports interactively")
            query.add_argument("--close", action="store_true", help="Confirm acceptance and closure interactively")
            query.add_argument("--propose", action="append", metavar="SCOPE",
                               help="Preview all, comma-separated criterion IDs or evidence references, close or cancel. "
                                    "Requires a registered --client and --json.")
            query.add_argument("--reason", action="append", help="Required only for --propose cancel.")
        if name == "delegation":
            query.add_argument("--propose", action="append", metavar="SCOPE",
                               help="Preview project permissions (review,accept,close or a subset) until revoked, "
                                    "or use revoke. Requires a registered --client and --json.")
        if name in ("review", "delegation"):
            query.add_argument("--relay", action="append", metavar="PROPOSAL_ID",
                               help="Record an explicit reply to the same --propose scope at --revision N. "
                                    "The agent reports consent. Core cannot authenticate the user.")
        if name in cli_workflow.DATA_COMMANDS:
            query.add_argument("--data", action="append", required=name not in ("tasks", "verify", "delegation"),
                               metavar="JSON", help="One JSON object or - for UTF-8 stdin")
        if name in ("tasks", "use"):
            query.add_argument("feature", nargs="?", help="Exact code or ID (default: current selection)")
        if name in cli_workflow.CHAT_DECISIONS:
            confirm = query.add_mutually_exclusive_group()
            confirm.add_argument("--auto", action="append", metavar="ID", help="Apply this exact automatic preview")
            confirm.add_argument("--relay", action="append", metavar="ID", help="Relay explicit chat consent to this preview")
            if name in ("adopt", "constitution"):
                query.add_argument("--history", action="store_true", help="Read history at --revision")
            proposals = query.add_mutually_exclusive_group(required=name in ("clarify", "policy", "discontinue"))
            proposals.add_argument("--preview", metavar="JSON", action="append",
                                   help="Preview a proposal at --revision (inline JSON or - for stdin)")
            if name == "adopt":
                proposals.add_argument("--discover", metavar="JSON", action="append",
                                       help="Inspect selected paths in a sources array (inline JSON or - for stdin)")
        if name == "verify":
            query.add_argument("--preflight", action="store_true", help="Inspect only, without execution")
            query.add_argument("feature", nargs="?", help="Exact Feature code or ID")
            query.add_argument("--task", action="append")
            query.add_argument("--criterion", action="append")
            query.add_argument("--mandate", action="append")
    init = commands.add_parser("init", allow_abbrev=False, help="Install explicit project commands or skills",
                               description="Select integrations for an empty or existing directory. "
                               "No workflow, adoption or Feature is created. Use /evospec.adopt or "
                               "$evospec-adopt separately to request adoption.",
                               epilog="Repeat --agent for both. Refresh with integrate --refresh. "
                               "Remove with integrate AGENT --remove. Disconnect retired integrations with their original runtime.")
    init.add_argument("--agent", choices=tuple(EXPLICIT), action="append", help="Select a host (repeatable)")
    init.add_argument("--dry-run", action="store_true", help="Show changes without writing")
    commands.add_parser("doctor", help="Inspect the project and its installed integrations")
    _ = commands.add_parser("update", help="Check for a newer stable release; show manual install and indexed integration refresh commands")
    integration = commands.add_parser("integrate", allow_abbrev=False,
        help="Refresh, list, update or remove installed actions",
        description="Use init to install. Use integrate AGENT --remove to disconnect.")
    integration.add_argument("target", choices=("opencode", "codex", "list", "update"), nargs="?")
    policy = integration.add_mutually_exclusive_group()
    policy.add_argument("--reviewer", choices=(*REVIEWERS, "inherit"), help="Set independent review policy")
    policy.add_argument("--approval", choices=("auto", "manual", "inherit"),
                             help="Set project approval or inherit the user default")
    integration.add_argument("--global", dest="user_default", action="store_true",
                             help="Set the default approval or reviewer for this user")
    integration.add_argument("--dry-run", action="store_true")
    integration.add_argument("--remove", action="store_true")
    integration.add_argument("--refresh", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None, output: TextIO | None = None) -> int:
    """Run one supported standalone command and return a stable process status."""
    target = output if output is not None else sys.stdout
    try:
        parser = _parser()
    except (OSError, ValueError) as error:
        print(f"ERROR {error}", file=target)
        return 2
    arguments = parser.parse_args(argv)
    if output is None:
        # Keep default CLI output UTF-8 when pipes inherit a legacy Windows codec.
        reconfigure = getattr(target, "reconfigure", None)
        if callable(reconfigure) and getattr(target, "encoding", None) != "utf-8":
            reconfigure(encoding="utf-8")
    if arguments.client:
        if len(arguments.client) != 1:
            parser.error("select one client")
        arguments.client = arguments.client[0]
    context = arguments.client is not None or arguments.session is not None
    if context and arguments.command not in cli_workflow.COMMANDS:
        parser.error("--client and --session require a universal workflow command")
    if arguments.command in cli_workflow.COMMANDS:
        plain = not (arguments.json or context or getattr(arguments, "revision", None))
        if (arguments.command == "review" and plain and not arguments.view and arguments.offset is None
                and not arguments.propose and not arguments.relay and not arguments.reason):
            from .terminal_review import run

            return run(Path(arguments.root or "."), arguments.feature, arguments.approve_all, arguments.close, target)
        if arguments.command != "status" or not plain:
            return cli_workflow.run(arguments, target)
    if arguments.command == "help":
        if arguments.topic is None:
            parser.print_help(file=target)
        else:
            action = next(a for a in ACTIONS if a.name == arguments.topic)
            print(f"/evospec.{action.name} or $evospec-{action.name} - {action.help}", file=target)
            print(instructions(action), file=target)
            print(_GUIDE, file=target)
        return 0
    if arguments.command == "version":
        print(parser.version, file=target)
        return 0
    if arguments.command == "init":
        return _run_init(parser, arguments, target)
    if arguments.command == "integrate":
        return _run_integration(parser, arguments, target)
    if arguments.command == "update":
        if arguments.root is not None:
            parser.error("update does not accept --project")
        return check_update(parser.version, target)
    root = Path(arguments.root or ".")
    if arguments.command == "doctor" and arguments.root is None:
        try:
            project = _nearest_project()
        except (OSError, RuntimeError) as error:
            print(f"Runtime: evospec {parser.version}", file=target)
            print(f"Project: UNUSABLE ({error}; select a root with --project)", file=target)
            return 2
        if project is None:
            print(f"Runtime: evospec {parser.version}", file=target)
            print("Project: not selected (runtime only; use --project for project diagnostics)", file=target)
            return 0
        root = project
    workflow = WorkflowService.open(root)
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
        return _render_doctor(root, workflow, parser.version, target)
    raise AssertionError(f"unexpected command {arguments.command}")


def _nearest_project() -> Path | None:
    current = Path.cwd().resolve(strict=True)
    home = Path.home().resolve()
    for directory in (current, *current.parents):
        if directory == home or directory == directory.parent:
            break
        # An ancestor's OpenCode configuration may belong to the host, not a project.
        markers = (".git", ".evospec", ".opencode") if directory == current else (".git", ".evospec")
        for marker in markers:
            try:
                _ = (directory / marker).lstat()
            except FileNotFoundError:
                continue
            return directory
    return None


def _hosts():
    from .explicit_integration import ExplicitProvider

    return {"OpenCode actions": ExplicitProvider("opencode"), "Codex actions": ExplicitProvider("codex")}


def _inspect_hosts(root: Path, output: TextIO, *, indexed: bool = False) -> dict[str, IntegrationInspection]:
    hosts = _hosts()
    try:
        active = IntegrationRegistry(hosts.values()).active(root, indexed=indexed)
    except (OSError, IntegrationRegistryError):
        if indexed:
            raise
        active = {provider.name for provider in hosts.values()}
    inspections: dict[str, IntegrationInspection] = {}
    for name, provider in hosts.items():
        if provider.name in (active or {"opencode-actions", "codex-actions"}):
            try:
                inspections[name] = provider.inspect(root)
            except (OSError, IntegrationRegistryError) as error:
                print(f"{name} binding: UNAVAILABLE ({error})", file=output)
                inspections[name] = IntegrationInspection("UNREADABLE", "UNREADABLE", ())
    return inspections


def _run_init(parser: _ArgumentParser, arguments: argparse.Namespace, output: TextIO) -> int:
    from .explicit_integration import ExplicitProvider

    agents = arguments.agent
    if not agents:
        if not sys.stdin.isatty():
            parser.error("select --agent opencode or --agent codex (repeat for both)")
        print("Select integrations (opencode, codex or both): ", end="", file=output, flush=True)
        choice = sys.stdin.readline().strip().lower()
        if choice not in (*EXPLICIT, "both"):
            parser.error("select opencode, codex or both")
        agents = list(EXPLICIT) if choice == "both" else [choice]
    try:
        root = Path(arguments.root or ".").expanduser().absolute()
        directory_id = project_directory_id(root)
        registry = IntegrationRegistry(ExplicitProvider(agent) for agent in EXPLICIT)
        new_project = not any((root / ".evospec" / name).exists() for name in ("integrations.json", "continuity.json"))
        result = registry.initialize(root, set(agents), dry_run=arguments.dry_run)
    except (IntegrationRegistryError, OSError, RecoveryError, RuntimeError) as error:
        print(f"ERROR {error}", file=output)
        return 2
    if result.conflicts:
        print(f"ERROR conflicts: {', '.join(result.conflicts)}. Inspect evospec doctor before changing modes.", file=output)
        return 2
    changes = result.changed
    if changes and not arguments.dry_run:
        changes = tuple(f"{name}: explicit actions installed" for name in sorted(set(agents)))
    return _finish_integration(root, directory_id, changes, arguments.dry_run, False, output, new_project=new_project)


def _run_integration(parser: _ArgumentParser, arguments: argparse.Namespace, output: TextIO) -> int:
    listing = arguments.target == "list"
    batch = arguments.target == "update"
    if arguments.user_default or arguments.approval or arguments.reviewer:
        label = "reviewer" if arguments.reviewer else "approval"
        choice = arguments.reviewer or arguments.approval
        configure = set_reviewer if arguments.reviewer else set_approval
        if arguments.target or arguments.refresh or arguments.remove or arguments.dry_run:
            parser.error("set policy separately from integration operations")
        if arguments.user_default and (arguments.root is not None or choice in (None, "inherit")):
            parser.error("use --global --approval auto|manual or --reviewer POLICY without --project")
        try:
            if arguments.user_default:
                configure(choice)
                print(f"Global {label}: {choice}", file=output)
            else:
                project = Path(arguments.root or ".").expanduser().resolve(strict=True)
                identity = load_integration_index().get(project)
                if identity is None:
                    raise IntegrationRegistryError("initialize the project before setting policy")
                check_indexed_project(project, identity)
                configure(choice, project, identity)
                index = load_approval_index()
                mode, origin = index.reviewer(project) if arguments.reviewer else index.approval(project)
                print(f"{project}: {label} {mode} ({origin})", file=output)
            return 0
        except (IntegrationRegistryError, OSError, RecoveryError, RuntimeError) as error:
            print(f"ERROR {error}", file=output)
            return 2
    if arguments.refresh and arguments.target is not None:
        parser.error("--refresh cannot be combined with an integration target")
    if arguments.refresh and arguments.remove:
        parser.error("--refresh cannot be combined with --remove")
    if (listing or batch) and arguments.root is not None:
        parser.error("--project cannot be combined with integrate list or update")
    if batch and arguments.remove:
        parser.error("integrate update does not accept --remove")
    if listing and (arguments.remove or arguments.dry_run):
        parser.error("integrate list is read-only and does not accept --remove or --dry-run")
    try:
        if listing or batch:
            return _indexed_integrations(output, listing=listing, dry_run=arguments.dry_run)
        root = Path(arguments.root or ".").expanduser().resolve()
        directory_id = project_directory_id(root)
        registry = IntegrationRegistry(_hosts().values())
        if arguments.refresh:
            result = registry.refresh(root, dry_run=arguments.dry_run)
        else:
            if arguments.target is None:
                parser.error("an integration target is required unless --refresh is used")
            if not arguments.remove:
                parser.error("use init --agent AGENT to install actions")
            result = registry.remove(root, arguments.target, dry_run=arguments.dry_run)
        if result.conflicts:
            print(f"ERROR conflicts: {', '.join(result.conflicts)}", file=output)
            return 2
    except (IntegrationRegistryError, OSError, RecoveryError, RuntimeError) as error:
        print(f"ERROR {error}", file=output)
        return 2
    return _finish_integration(root, directory_id, result.changed, arguments.dry_run, arguments.remove, output)


def _finish_integration(root: Path, directory_id: tuple[int, int], changed: tuple[str, ...],
                        dry_run: bool, remove: bool, output: TextIO, *, new_project: bool = False) -> int:
    if not dry_run:
        try:
            record_integration_project(root, directory_id, remove=remove, new_project=new_project)
        except (IntegrationRegistryError, OSError, RecoveryError) as error:
            print(f"WARNING project operation completed; inventory not confirmed: {error}", file=output)
    print(" | ".join(changed) if changed else "CURRENT", file=output)
    return 0


def _indexed_integrations(output: TextIO, *, listing: bool, dry_run: bool) -> int:
    index = load_approval_index()
    entries = index.projects
    if listing:
        print(f"Global approval: {index.default_approval}", file=output)
        print(f"Global reviewer: {index.default_reviewer}", file=output)
    if not entries:
        print("No indexed integrations.", file=output)
    skipped = False
    for root, identity in sorted(entries.items()):
        try:
            if listing:
                check_indexed_project(root, identity)
                mode, origin = index.approval(root)
                hosts = _inspect_hosts(root, output, indexed=True)
                label = " | ".join(f"{name}: {inspection.label}" for name, inspection in hosts.items())
                label += f" | approval: {mode} ({origin})"
                policy, source = index.reviewer(root)
                label += f" | reviewer: {policy} ({source})"
            else:
                result = IntegrationRegistry(_hosts().values()).refresh(root, dry_run=dry_run, indexed=identity)
                if result.conflicts:
                    raise IntegrationRegistryError(f"unsafe or missing resources: {', '.join(result.conflicts)}")
                label = ("WOULD REFRESH" if dry_run else "REFRESHED") if result.changed else "UP TO DATE"
        except (IntegrationRegistryError, OSError, RecoveryError) as error:
            label = f"{'UNABLE TO VERIFY' if listing else 'SKIPPED'} ({error})"
            skipped = True
        print(f"{root}: {label}", file=output)
    return 2 if skipped and not listing else 0


_READ_ONLY_SESSION_ID = cli_workflow.READ_SESSION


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


def _render_doctor(root: Path, workflow: WorkflowService, version: str, output: TextIO) -> int:
    print(f"Runtime: evospec {version}", file=output)
    try:
        target = root.resolve()
    except OSError:
        print("Project: UNUSABLE", file=output)
        return 2
    if not target.is_dir():
        print("Project: UNUSABLE", file=output)
        return 2
    print(f"Project: USABLE {target}", file=output)
    hosts = _inspect_hosts(target, output)

    def render_hosts() -> None:
        for name, inspection in hosts.items():
            _render_integration(name, inspection, output)
            _render_host_readiness(name, inspection, output)

    def remediation(*, authority_ready: bool = False) -> None:
        for name, inspection in hosts.items():
            _render_remediation(name, inspection, output, authority_ready=authority_ready)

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
        render_hosts()
        print(f"Workflow: UNAVAILABLE - Composed authority rejected ({error_code})", file=output)
        print("Readiness: BLOCKED", file=output)
        remediation()
        return 2
    if status is None:
        print("Authority: UNINITIALIZED", file=output)
        cli_readiness = "READY"
        start = " or ".join("/evospec.specify" if name.startswith("OpenCode") else
                            "$evospec-specify" for name in hosts)
        print(f"Workflow: not started - use {start} when ready", file=output)
    else:
        if status.get("mode") != "COMPOSED":
            print("Authority: REJECTED (unexpected projection mode)", file=output)
            print("CLI: BLOCKED", file=output)
            render_hosts()
            print("Workflow: UNAVAILABLE - Composed projection mode is unrecognized", file=output)
            print("Readiness: BLOCKED", file=output)
            remediation()
            return 2
        revision = status.get("revision")
        authority = status.get("status", "COMPOSED")
        print(f"Authority: {authority}" + (f" revision {revision}" if type(revision) is int else ""), file=output)
        cli_readiness = "BLOCKED" if "status" in status else "READY"
        _render_doctor_workflow(status, output)
    print(f"CLI: {cli_readiness}", file=output)
    render_hosts()
    exit_code = max(_doctor_exit_code(status, inspection) for inspection in hosts.values())
    readiness = "READY" if exit_code == 0 else "ACTION_REQUIRED" if exit_code == 1 else "BLOCKED"
    print(f"Readiness: {readiness}", file=output)
    remediation(authority_ready=status is None or "status" not in status)
    return exit_code


def _doctor_exit_code(
    status: dict[str, object] | None,
    integration: IntegrationInspection,
) -> int:
    if integration.state in ("UNREADABLE", "CONFLICT"):
        return 2
    if status is None:
        return 0 if integration.state == "CURRENT" else 1
    if status.get("mode") != "COMPOSED" or "status" in status:
        return 2
    return 0 if integration.state == "CURRENT" else 1


def _render_doctor_workflow(status: dict[str, object], output: TextIO) -> None:
    feature = status.get("selected_feature")
    if not isinstance(feature, dict):
        print("Workflow: no active work", file=output)
        return
    print(f"Workflow: {feature.get('title', feature.get('id', 'Feature'))} / {feature.get('status', 'unavailable')}", file=output)


def _render_host_readiness(name: str, inspection: IntegrationInspection, output: TextIO) -> None:
    readiness = "READY" if inspection.state == "CURRENT" else "REFRESH_REQUIRED" if inspection.state in ("STALE", "MISSING") else "BLOCKED"
    print(f"{name} readiness: {readiness}", file=output)


def _render_remediation(
    name: str,
    integration: IntegrationInspection,
    output: TextIO,
    *,
    authority_ready: bool = False,
) -> None:
    if integration.label == "OUTDATED":
        print("Your project's EvoSpec integration is outdated. Update it to use the installed EvoSpec version.", file=output)
        print("Remediation: evospec integrate --refresh", file=output)
    elif integration.label == "NOT INTEGRATED":
        print(f"Remediation: evospec init --agent {name.split()[0].lower()}", file=output)
    elif integration.state in ("CONFLICT", "UNREADABLE"):
        print("Remediation: manual review required", file=output)
    elif not authority_ready:
        print("Remediation: create or manually reconcile Composed authority", file=output)


def _render_integration(name: str, inspection: IntegrationInspection, output: TextIO) -> None:
    resource_states = ", ".join(
        f"{state}:{sum(1 for _, observed in inspection.resources if observed == state)}"
        for state in (
            "CURRENT", "STALE", "CONFLICT", "UNREADABLE", "MISSING",
        )
        if any(observed == state for _, observed in inspection.resources)
    )
    summary = f"{name}: {inspection.label} registration:{inspection.registration} manifest:{inspection.manifest} resources:{resource_states}"
    print(summary, file=output)


if __name__ == "__main__":
    raise SystemExit(main())
