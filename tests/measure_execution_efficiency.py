"""Reproducible, fixture-only Mission C execution-efficiency probe."""

from __future__ import annotations

import contextlib
import io
import json
import os
import platform
import runpy
import sys
import time
import unittest
from collections import Counter
from pathlib import Path
from typing import Any
from unittest.mock import patch


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY_ROOT))

PROFILE_FUNCTIONS = (
    "repository_input_snapshot",
    "_scan_once",
    "_project",
    "continuity_current_checks",
    "continuity_task_status",
    "continuity_task_eligible",
    "continuity_objective_coverage",
)
METRIC_PREFIXES = ("C4_MATCHED_CONTROL ", "COMPOSED_FIXTURE ")


def _profile_counts() -> tuple[Counter[str], Any]:
    counts: Counter[str] = Counter()

    def profile(frame, event, _argument):
        if event == "call" and frame.f_code.co_name in PROFILE_FUNCTIONS:
            counts[frame.f_code.co_name] += 1

    return counts, profile


def _parse_metric_lines(output: str) -> dict[str, Any]:
    parsed: dict[str, Any] = {}
    for line in output.splitlines():
        for prefix in METRIC_PREFIXES:
            if line.startswith(prefix):
                key = prefix.strip().lower().replace(" ", "_")
                parsed[key] = json.loads(line[len(prefix):])
                break
    return parsed


def _run_test(
    test_class: type[unittest.TestCase],
    method: str,
    environment: dict[str, str],
) -> dict[str, Any]:
    previous = {key: os.environ.get(key) for key in environment}
    os.environ.update(environment)
    captured = io.StringIO()
    runner_output = io.StringIO()
    counts, profile = _profile_counts()
    suite = unittest.TestSuite([test_class(method)])
    started = time.perf_counter()
    operation_counts: Counter[str] = Counter()
    module_patch = None
    if method == "test_sequential_feature_acceptance_close_and_stale_recovery":
        test_module = sys.modules[test_class.__module__]
        original_execute = test_module.execute

        def count_execute(*arguments, **keywords):
            operation = (
                arguments[1]
                if len(arguments) > 1
                else keywords.get("operation", "unknown")
            )
            operation_counts[str(operation)] += 1
            return original_execute(*arguments, **keywords)

        module_patch = patch.object(test_module, "execute", count_execute)
        module_patch.start()
    try:
        sys.setprofile(profile)
        with contextlib.redirect_stdout(captured):
            result = unittest.TextTestRunner(
                stream=runner_output,
                verbosity=0,
            ).run(suite)
    finally:
        sys.setprofile(None)
        if module_patch is not None:
            module_patch.stop()
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    elapsed = time.perf_counter() - started
    if not result.wasSuccessful():
        raise RuntimeError(
            f"{test_class.__name__}.{method} failed:\n"
            f"{runner_output.getvalue()}\n{captured.getvalue()}"
        )
    fixture_metrics = _parse_metric_lines(captured.getvalue())
    if method == "test_sequential_feature_acceptance_close_and_stale_recovery":
        fixture_metrics["h7_sequential"] = {
            "flow": "sequential",
            "core_operations": sum(operation_counts.values()),
            "operation_counts": dict(sorted(operation_counts.items())),
            "input_snapshot_operations": operation_counts["input_snapshot"],
            "verification_checks": operation_counts["verify"],
            "explicit_accept_operations": operation_counts["accept"],
            "close_attempts": operation_counts["close"],
            "scenario_assertions": "PASS",
            "node_verification_processes": 0,
            "simulated_permission_assertions": 0,
            "raw_protocol_stdin_bytes": None,
            "raw_protocol_stdout_bytes": None,
            "measurement_boundary": "in-process Core fixture; no adapter/protocol wire",
        }
    return {
        "test": f"{test_class.__module__}.{test_class.__name__}.{method}",
        "result": "PASS",
        "test_wall_seconds": round(elapsed, 3),
        "derived_calls": dict(sorted(counts.items())),
        "fixture_metrics": fixture_metrics,
    }


def _core_worker(arguments: list[str]) -> int:
    if not arguments or arguments[0] != "--core-worker":
        return -1
    profile_path = os.environ.get("EVOSPEC_EXECUTION_EFFICIENCY_PROFILE")
    if not profile_path:
        raise RuntimeError("core worker requires a fixture-owned profile path")

    raw_input = sys.stdin.buffer.read()
    try:
        request = json.loads(raw_input)
    except (UnicodeDecodeError, json.JSONDecodeError):
        request = {}
    input_stream = io.TextIOWrapper(io.BytesIO(raw_input), encoding="utf-8")
    output_buffer = io.BytesIO()
    output_stream = io.TextIOWrapper(output_buffer, encoding="utf-8")
    original_stdin, original_stdout, original_argv = sys.stdin, sys.stdout, sys.argv
    counts, profile = _profile_counts()
    status = 0
    try:
        sys.stdin = input_stream
        sys.stdout = output_stream
        sys.argv = ["evospec.agent_protocol", *arguments[1:]]
        sys.setprofile(profile)
        try:
            runpy.run_module("evospec.agent_protocol", run_name="__main__")
        except SystemExit as error:
            status = error.code if isinstance(error.code, int) else 1
    finally:
        sys.setprofile(None)
        output_stream.flush()
        raw_output = output_buffer.getvalue()
        sys.stdin, sys.stdout, sys.argv = original_stdin, original_stdout, original_argv
        original_stdout.buffer.write(raw_output)
        original_stdout.flush()

    row = {
        "operation": request.get("operation") or request.get("action"),
        "stdin_bytes": len(raw_input),
        "stdout_bytes": len(raw_output),
        "derived_calls": dict(sorted(counts.items())),
    }
    with Path(profile_path).open("a", encoding="utf-8") as profile_file:
        profile_file.write(json.dumps(row, sort_keys=True) + "\n")
    return status


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] == "--core-worker":
        return _core_worker(sys.argv[1:])

    if os.name == "nt":
        default_temp = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Temp" / "opencode"
    else:
        default_temp = Path(os.environ.get("TMPDIR", "/tmp"))
    temp_root = Path(os.environ.get("EVOSPEC_AC0_TEST_TMPDIR", default_temp))
    if not temp_root.is_dir():
        raise RuntimeError(f"fixture temp directory is unavailable: {temp_root}")
    os.environ["EVOSPEC_AC0_TEST_TMPDIR"] = str(temp_root)
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    os.environ["EVOSPEC_EXECUTION_EFFICIENCY_METRICS"] = "1"

    from tests.test_continuity import ContinuityTests
    from tests.test_opencode_integration import OpenCodeIntegrationTests

    h7_sequential = _run_test(
        ContinuityTests,
        "test_sequential_feature_acceptance_close_and_stale_recovery",
        {},
    )
    c4 = _run_test(
        ContinuityTests,
        "test_project_reuses_global_checks_without_changing_task_scoped_checks",
        {},
    )
    composed = _run_test(
        OpenCodeIntegrationTests,
        "test_composed_all_plugin_executes_one_mandate_through_protocol_and_core",
        {},
    )
    composed_metric = composed["fixture_metrics"].get("composed_fixture", {})
    composed["core_profile"] = {
        "core_processes": composed_metric.get("profile_rows"),
        "raw_protocol_stdin_bytes": composed_metric.get("raw_protocol_stdin_bytes"),
        "raw_protocol_stdout_bytes": composed_metric.get("raw_protocol_stdout_bytes"),
        "derived_call_counts": composed_metric.get("derived_call_counts", {}),
    }

    report = {
        "schema": "evospec.execution-efficiency.v1",
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "fixture_temp": str(temp_root),
            "instrumentation": "sys.setprofile + raw Core protocol stdio; instrumented timings",
        },
        "h7_sequential_fixture": h7_sequential,
        "c4_same_flow_control": c4,
        "composed_core_plugin_fixture": composed,
        "limits": [
            "fixture permission.assert counts are simulated, not native dialogs",
            "no model tokens, host turns, or native OpenCode behavior are measured",
            "H7 direct Core fixture has no adapter wire bytes, Node process, or permission boundary",
            "composed-fixture profile is current candidate evidence, not a matched C1 rerun",
            "matched interleaved-versus-sequential H7 comparison remains pending",
        ],
    }
    print(json.dumps(report, sort_keys=True, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
