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


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY_ROOT))

H7_TEST_METHOD = "test_sequential_feature_acceptance_close_and_stale_recovery"
H7_FLOW_PREFIX = "H7_PAIRED_FLOW "
H7_FLOWS = {"interleaved", "sequential"}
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
C4_MEASUREMENT_SCOPE = (
    "current-check counts include only calls intercepted at the patched "
    "evospec.lifecycle.continuity_current_checks symbol; calls through imported "
    "aliases are not counted"
)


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


def _validate_h7_metric(metric: Any, expected_flow: str) -> dict[str, Any]:
    if not isinstance(expected_flow, str) or expected_flow not in H7_FLOWS:
        raise RuntimeError(f"unknown requested H7 flow: {expected_flow!r}")
    if not isinstance(metric, dict):
        raise RuntimeError("H7_PAIRED_FLOW marker must contain a JSON object")
    observed_flow = metric.get("flow")
    if not isinstance(observed_flow, str) or observed_flow not in H7_FLOWS:
        raise RuntimeError(f"H7_PAIRED_FLOW has unknown flow: {observed_flow!r}")
    if observed_flow != expected_flow:
        raise RuntimeError(
            f"H7_PAIRED_FLOW observed flow {observed_flow!r} does not match "
            f"requested flow {expected_flow!r}"
        )
    return metric


def _parse_h7_metric(output: str, expected_flow: str) -> dict[str, Any]:
    markers = [
        line[len(H7_FLOW_PREFIX):]
        for line in output.splitlines()
        if line.startswith(H7_FLOW_PREFIX)
    ]
    if not markers:
        raise RuntimeError("H7_PAIRED_FLOW marker is missing")
    if len(markers) != 1:
        raise RuntimeError(
            f"conflicting H7_PAIRED_FLOW markers: expected one, found {len(markers)}"
        )
    try:
        metric = json.loads(markers[0])
    except json.JSONDecodeError as error:
        raise RuntimeError("H7_PAIRED_FLOW marker contains malformed JSON") from error
    return _validate_h7_metric(metric, expected_flow)


def _run_test(
    test_class: type[unittest.TestCase],
    method: str,
    environment: dict[str, str],
    *,
    expected_h7_flow: str | None = None,
) -> dict[str, Any]:
    previous = {key: os.environ.get(key) for key in environment}
    os.environ.update(environment)
    captured = io.StringIO()
    runner_output = io.StringIO()
    counts, profile = _profile_counts()
    suite = unittest.TestSuite([test_class(method)])
    started = time.perf_counter()
    try:
        sys.setprofile(profile)
        with contextlib.redirect_stdout(captured):
            result = unittest.TextTestRunner(
                stream=runner_output,
                verbosity=0,
            ).run(suite)
    finally:
        sys.setprofile(None)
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
    if method == H7_TEST_METHOD:
        if expected_h7_flow is None:
            raise RuntimeError("H7 fixture requires an explicitly requested flow")
        fixture_metrics["h7_paired_flow"] = _parse_h7_metric(
            captured.getvalue(),
            expected_h7_flow,
        )
    elif expected_h7_flow is not None:
        raise RuntimeError("expected_h7_flow is only valid for the H7 fixture")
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

    h7 = _run_test(
        ContinuityTests,
        H7_TEST_METHOD,
        {"EVOSPEC_EXECUTION_EFFICIENCY_FLOW": "sequential"},
        expected_h7_flow="sequential",
    )
    c4 = _run_test(
        ContinuityTests,
        "test_project_reuses_global_checks_without_changing_task_scoped_checks",
        {},
    )
    c4_metric = c4["fixture_metrics"].get("c4_matched_control")
    if not isinstance(c4_metric, dict):
        raise RuntimeError("C4 matched control did not emit its measurement record")
    c4_metric["current_check_measurement_scope"] = C4_MEASUREMENT_SCOPE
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
    h7_metric = _validate_h7_metric(
        h7["fixture_metrics"].get("h7_paired_flow"),
        "sequential",
    )

    report = {
        "schema": "evospec.execution-efficiency.v1",
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "fixture_temp": str(temp_root),
            "instrumentation": "sys.setprofile + raw Core protocol stdio; instrumented timings",
        },
        f"h7_{h7_metric['flow']}_fixture": h7,
        "c4_same_flow_control": c4,
        "composed_core_plugin_fixture": composed,
        "limits": [
            "fixture permission.assert counts are simulated, not native dialogs",
            "no model tokens, host turns, or native OpenCode behavior are measured",
            "H7 direct Core fixture has no adapter wire bytes, Node process, or permission boundary",
            "composed-fixture profile is current candidate evidence, not a matched C1 rerun",
            "the standalone driver emits one requested H7 flow; the paired H7 comparison is a separate focused fixture run",
        ],
    }
    print(json.dumps(report, sort_keys=True, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
