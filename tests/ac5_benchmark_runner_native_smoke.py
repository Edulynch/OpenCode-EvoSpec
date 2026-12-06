"""One disposable OpenCode V2.4.3 transport/control smoke, not an AC5 arm."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import sys
import threading
import time
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.ac5_benchmark_runner import runner as ac5


EXPECTATION = ac5.LIFECYCLE_SELECTION
PROMPT = ("Use the built-in question tool once to ask whether to continue. Wait for the answer. "
          "Do not edit files, run commands, delegate, or call other tools.")
TOKEN_LIMIT = 10_000
TIME_LIMIT = 300
WALL_TIMEOUT = 124
SMOKE_ERRORS = ac5.PREFLIGHT_ERRORS + (KeyboardInterrupt,)


def reason(error):
    if isinstance(error, KeyboardInterrupt):
        return "OPERATOR_INTERRUPTED"
    return str(error) if isinstance(error, ac5.Blocked) else "DISPOSABLE_SMOKE_PREFLIGHT_OR_IO"


def exercise(native, isolated, *, expectation, run_until, report, before_dispatch=None):
    report["host"] = native.provenance
    sid, settings = native.prepare(expectation, isolated, launch_deadline=run_until)
    report.update(session_id=sid, bootstrap=ac5.PASS)
    if not getattr(native, "ordinary_global", False):
        report["transport_settings"] = settings
    if before_dispatch is not None:
        before_dispatch(settings)
    result, trace = ac5.observe(native, sid, native.workspace, expectation, PROMPT, TIME_LIMIT, TOKEN_LIMIT,
                                "without_cache_read", smoke_interrupt=True, launch_deadline=run_until)
    cancelled = (result["interrupts"].get(sid) is True and result["termination"] == ac5.PASS
                 and result["native_outcome"] == "interrupted"
                 and "NATIVE_INTERRUPT_NOT_ATTRIBUTABLE" not in result["issues"])
    if "cancellation_receipt" in result:
        report["cancellation_receipt"] = result["cancellation_receipt"]
    receipt_ids = set(result["assistant_step_receipt_ids"])
    step_receipts = [{key: row[key] for key in ("message_id", "native_agent", "native_model")}
                     for row in trace if row["message_id"] in receipt_ids]
    report.update(native=result, telemetry=result["usage"],
                  cancellation=ac5.PASS if cancelled else ac5.NOT_OBSERVED,
                  step_model_evidence=step_receipts)
    ac5.require(result["termination"] == ac5.PASS and result["smoke_success"],
                result["blocker"] or "SMOKE_CONTROL_UNOBSERVED")
    ac5.require(step_receipts, "SMOKE_ASSISTANT_STEP_UNOBSERVED")
    ac5.require(native.settings(expectation, sid, isolated) == settings, "POST_RUN_SETTINGS_DRIFT")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--attached-host", action="store_true", help="qualify the explicitly selected lab host")
    mode.add_argument("--disposable-native-only", action="store_true", help="legacy private-process lab smoke")
    parser.add_argument("host_recipe", nargs="?", type=Path, help="legacy private-mode host and settings JSON")
    parser.add_argument("--scratch-root", type=Path, help="legacy private-mode nonexistent disposable directory")
    parser.add_argument("--ordinary-global-config", metavar="SOURCE",
                        help="exact ordinary global document, for attached lifecycle checks only")
    args = parser.parse_args(argv)
    deadline = time.monotonic() + TIME_LIMIT
    if args.attached_host:
        if args.host_recipe is not None or args.scratch_root is not None:
            parser.error("--attached-host does not accept a recipe or scratch root")
        return run_attached(deadline, ordinary_global_config=args.ordinary_global_config)
    if args.ordinary_global_config is not None:
        parser.error("--ordinary-global-config requires --attached-host")
    if args.host_recipe is None or args.scratch_root is None:
        parser.error("private mode requires a host recipe and --scratch-root")
    # If bounded native teardown cannot return, closing the owner's OS handles
    # kills its private Job. Do not manufacture a cleanup receipt on this path.
    watchdog = threading.Timer(TIME_LIMIT, os._exit, args=(WALL_TIMEOUT,))
    watchdog.daemon = True
    watchdog.start()
    try:
        return run(args, deadline)
    finally:
        watchdog.cancel()


def run_attached(deadline, *, ordinary_global_config=None):
    run_until = deadline - 2 * ac5.GRACE - 12
    host = {"version": ac5.VERSION, "tag_commit": ac5.TAG_COMMIT}
    metric = "without_cache_read"
    report: dict[str, Any] = {
        "mode": "attached", "version_pin": ac5.VERSION, "release_tag_commit": ac5.TAG_COMMIT,
        "bootstrap": ac5.NOT_RUN, "telemetry": ac5.NOT_RUN, "cancellation": ac5.NOT_RUN,
        "cancellation_receipt": "SKIPPED",
        "preflight": ac5.NOT_RUN, "permission_ui": ac5.NOT_OBSERVED, "permission_reply_sent": False,
        "cleanup": ac5.NOT_RUN, "wall_seconds_target": TIME_LIMIT,
        "host_shutdown_sent": False, "db_os_isolation": ac5.NOT_OBSERVED, "blocker": None,
    }
    try:
        scratch_parent = os.environ.get("AC5_LAB_ROOT")
        if not scratch_parent:
            raise ac5.Blocked("ATTACHED_SCRATCH_PARENT_REQUIRED")
        connection = ac5.attached_connection()
        lab = ac5.attached_lifecycle_config(ordinary_global_config)
        parent = ac5.attached_staging(Path(scratch_parent), lab)
        open_native = ac5.attached_opener(connection=connection, lab_config=lab)
        with ac5.run_scratch(parent, report) as root:
            reference, workspace = root / "reference", root / "work"
            ac5.allocate_attached_lab(reference)
            ac5.allocate_attached_lab(workspace)
            empty_hash = ac5.tree_sha({})
            # Auto inventory is current model-free evidence, not a release hash or a prior approval.
            # Reference data is never collected from the session on which the prompt will run.
            ac5.same_tree(reference, {})
            with open_native(reference, None, host, launch_deadline=run_until) as native:
                report["host"] = native.provenance
                native.unused_workspace()
                reference_settings = native.settings_inventory({**EXPECTATION, "empty_control": True}, None)
            expectation = {**EXPECTATION, **{k: reference_settings[k]
                           for k in ("config_sha256", "permission_sha256", "plugin_sha256")}}
            ac5.settings_recipe(expectation)
            prompt = PROMPT.encode("utf-8")
            manifest = root / "qualification.json"
            input_ref = {"path": "question.txt", "sha256": ac5.sha(prompt)}
            with (root / input_ref["path"]).open("xb") as stream:
                stream.write(prompt)
            recipe = {"kind": "AC5_ATTACHED_CONTROL_SMOKE", "host": host, "settings": expectation,
                      "workspace_sha256": empty_hash, "input": input_ref, "token_metric": metric,
                      "token_limit": TOKEN_LIMIT}
            ac5.write_json(manifest, recipe)
            raw = ac5.real(manifest, "file").read_bytes()
            manifest_sha = ac5.sha(raw)
            ac5.require(ac5.read_json(raw) == recipe, "SMOKE_MANIFEST_DRIFT")

            def guard():
                ac5.require(ac5.file_sha(ac5.real(manifest, "file")) == manifest_sha, "SMOKE_MANIFEST_DRIFT")
                ac5.pin(input_ref, root, "file")
                ac5.same_tree(reference, {})
                ac5.same_tree(workspace, {})

            def before_dispatch(settings):
                ac5.require(settings == {**reference_settings, "configured_model_ref": expectation["model"]},
                            "ATTACHED_REFERENCE_SETTINGS_DRIFT")
                guard()
                report["preflight"] = ac5.PASS

            guard()
            report["inventory_source"] = "SEPARATE_EMPTY_ROOT_CURRENT_MODEL_FREE"
            if ordinary_global_config is None:
                report.update(qualification_manifest=recipe, qualification_manifest_sha256=manifest_sha)
            with open_native(workspace, None, host, launch_deadline=run_until) as native:
                guard()
                report["cleanup"] = ac5.NOT_OBSERVED
                try:
                    exercise(native, None, expectation={**expectation, "empty_control": True},
                             run_until=run_until, report=report,
                             before_dispatch=before_dispatch)
                finally:
                    if report.get("native", {}).get("control") == ac5.PASS:
                        report["cleanup"] = ac5.NOT_RUN
                guard()
    except SMOKE_ERRORS as error:
        report["blocker"] = reason(error)
    if ordinary_global_config is not None:
        report["config_mode"] = "ordinary_global_lifecycle_only"
        if "retained_scratch_root" in report:
            report["retained_scratch_id"] = Path(report.pop("retained_scratch_root")).name
    if report["cleanup"] == ac5.NOT_OBSERVED:
        report["blocker"] = report["blocker"] or "ATTACHED_SCRATCH_CLEANUP_UNCONFIRMED"
    if time.monotonic() >= deadline:
        report["blocker"] = report["blocker"] or "SMOKE_WALL_TARGET_EXCEEDED"
    print(json.dumps(report, indent=2, sort_keys=True))
    return 1 if report["blocker"] else 0


def run(args, deadline):
    # Leave time for interrupt settlement, final resource reads and Windows Job closure.
    run_until = deadline - 2 * ac5.GRACE - 12
    report: dict[str, Any] = {"version_pin": ac5.VERSION, "release_tag_commit": ac5.TAG_COMMIT,
               "bootstrap": ac5.NOT_RUN, "telemetry": ac5.NOT_RUN, "cancellation": ac5.NOT_RUN,
               "permission_ui": ac5.NOT_OBSERVED, "permission_reply_sent": False,
               "cleanup": ac5.NOT_RUN, "owned_process_stop": ac5.NOT_RUN,
               "wall_seconds_limit": TIME_LIMIT, "blocker": None}
    owned = None
    started = False
    try:
        config = ac5.real(args.host_recipe, "file")
        recipe = ac5.read_json(config.read_bytes())
        host, expectation = recipe["host"], recipe["settings"]
        ac5.require(set(expectation) == {*EXPECTATION, "config_sha256", "permission_sha256", "plugin_sha256"},
                    "SMOKE_SETTINGS_SCOPE_UNAPPROVED")
        ac5.settings_recipe(expectation)
        ac5.require(all(expectation[k] == v for k, v in EXPECTATION.items()), "SMOKE_SELECTION_NOT_AUTHORIZED")
        profile, expected = ac5.host_recipe(host, config.parent, linked_bootstrap_tool=True)
        ac5.require(not expected and host["host_environment"] in ([], ["OPENAI_API_KEY"]),
                    "SMOKE_PROFILE_OR_ENV_UNAPPROVED")
        target = ac5.real(args.scratch_root.absolute().parent, "directory") / ac5.rel(args.scratch_root.name)
        source = ac5.real(host["binary"], "file", linked_tool=True)
        ac5.require(not any(ac5.overlaps(target, item) for item in (config, profile, source)), "SMOKE_SCRATCH_OVERLAPS_INPUT")
        target.mkdir()
        owned = ac5.real(target, "directory")
        report["scratch_root"] = str(owned)
        workspace, isolated, binary = owned / "work", owned / "host", owned / "opencode.exe"
        workspace.mkdir()
        isolated.mkdir()
        snapshot = ac5.tree(workspace)
        with source.open("rb") as src, binary.open("xb") as dest:
            shutil.copyfileobj(src, dest)
        ac5.require(ac5.file_sha(binary) == host["binary_sha256"], "NATIVE_BINARY_PIN_MISMATCH")
        started = True
        with ac5.owned_native(workspace, isolated, {**host, "binary": str(binary)}, launch_deadline=run_until) as native:
            try:
                exercise(native, isolated, expectation=expectation, run_until=run_until, report=report)
            except SMOKE_ERRORS as error:
                report["blocker"] = reason(error)
        report["owned_process_stop"] = ac5.PASS
        ac5.same_tree(workspace, snapshot)
        ac5.same_tree(profile, expected)
    except SMOKE_ERRORS as error:
        report["blocker"] = reason(error)
        if started and report["owned_process_stop"] != ac5.PASS:
            report["owned_process_stop"] = ac5.NOT_OBSERVED
    finally:
        if owned is not None:
            if not started or report["owned_process_stop"] == ac5.PASS:
                try:
                    shutil.rmtree(ac5.real(owned, "directory"))
                    report["cleanup"] = ac5.PASS
                except (OSError, ac5.Blocked):
                    report["blocker"] = report["blocker"] or "SMOKE_CLEANUP_UNCONFIRMED"
                    report["cleanup"] = ac5.NOT_OBSERVED
            else:
                report["cleanup"] = ac5.NOT_OBSERVED
        if time.monotonic() >= deadline:
            report["blocker"] = report["blocker"] or "SMOKE_WALL_TARGET_EXCEEDED"
    print(json.dumps(report, indent=2, sort_keys=True))
    return 1 if report["blocker"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
