from __future__ import annotations

import contextlib
import io
import json
import os
import tempfile
import unittest
from typing import Any
from unittest.mock import patch

from tests import measure_execution_efficiency as measurement


class ExecutionEfficiencyReportTests(unittest.TestCase):
    def test_report_uses_observed_h7_marker_and_overrides_inherited_flow(self) -> None:
        with tempfile.TemporaryDirectory(prefix="evospec-efficiency-") as temp_root:
            original_run_test = measurement._run_test
            calls: list[tuple[str, dict[str, str], str | None]] = []
            composed_method = (
                "test_composed_all_plugin_executes_one_mandate_through_protocol_and_core"
            )

            def run_test(
                test_class: type[unittest.TestCase],
                method: str,
                environment: dict[str, str],
                *,
                expected_h7_flow: str | None = None,
            ) -> dict[str, Any]:
                calls.append((method, environment, expected_h7_flow))
                if method == composed_method:
                    return {
                        "test": method,
                        "result": "PASS",
                        "fixture_metrics": {
                            "composed_fixture": {
                                "profile_rows": 0,
                                "raw_protocol_stdin_bytes": 0,
                                "raw_protocol_stdout_bytes": 0,
                                "derived_call_counts": {},
                            },
                        },
                    }
                return original_run_test(
                    test_class,
                    method,
                    environment,
                    expected_h7_flow=expected_h7_flow,
                )

            with (
                patch.dict(
                    os.environ,
                    {
                        "EVOSPEC_AC0_TEST_TMPDIR": temp_root,
                        "EVOSPEC_EXECUTION_EFFICIENCY_FLOW": "interleaved",
                    },
                ),
                patch.object(measurement, "_run_test", side_effect=run_test),
            ):
                captured = io.StringIO()
                with contextlib.redirect_stdout(captured):
                    self.assertEqual(measurement.main(), 0)
                self.assertEqual(
                    os.environ["EVOSPEC_EXECUTION_EFFICIENCY_FLOW"],
                    "interleaved",
                )

            self.assertEqual(
                calls[0],
                (
                    measurement.H7_TEST_METHOD,
                    {"EVOSPEC_EXECUTION_EFFICIENCY_FLOW": "sequential"},
                    "sequential",
                ),
            )
            report = json.loads(captured.getvalue())
            h7 = report["h7_sequential_fixture"]
            metric = h7["fixture_metrics"]["h7_paired_flow"]
            self.assertEqual(metric["flow"], "sequential")
            self.assertNotIn("h7_interleaved_fixture", report)
            self.assertEqual(h7["result"], "PASS")
            # Each Feature: specify, start, begin, report, verify, accept, close.
            self.assertEqual(metric["core_operation_calls"], 14)
            self.assertEqual(
                metric["core_operation_calls"],
                sum(metric["core_operation_counts"].values()),
            )
            self.assertEqual(
                metric["core_operation_calls"],
                metric["direct_core_caller_requests"],
            )
            self.assertEqual(metric["verification_checks"], 2)
            self.assertEqual(metric["acceptance_receipts"], 2)
            self.assertEqual(metric["closure_receipts"], 2)
            self.assertTrue(metric["both_features_closed"])
            self.assertFalse(metric["stale_f1_close_rejected"])

            c4 = report["c4_same_flow_control"]["fixture_metrics"]["c4_matched_control"]
            self.assertTrue(c4["projection_equal"])
            self.assertTrue(c4["persistent_state_unchanged"])
            # Two task coverage checks and two mandate checks; the control
            # adds one close-blocker check when it discards the reused checks.
            self.assertEqual(c4["lifecycle_current_check_calls_with_reuse"], 4)
            self.assertEqual(c4["lifecycle_current_check_calls_without_reuse"], 5)
            self.assertIn("patched evospec.lifecycle.continuity_current_checks", c4[
                "current_check_measurement_scope"
            ])
            self.assertIn("imported aliases are not counted", c4[
                "current_check_measurement_scope"
            ])
            self.assertGreaterEqual(len(c4["blockers"]), 2)

    def test_h7_marker_rejects_missing_conflicting_malformed_unknown_and_mismatched_data(
        self,
    ) -> None:
        marker = 'H7_PAIRED_FLOW {"flow":"sequential"}'
        cases = (
            ("missing", "", "marker is missing"),
            (
                "conflicting",
                marker + "\nH7_PAIRED_FLOW {\"flow\":\"interleaved\"}",
                "conflicting H7_PAIRED_FLOW markers",
            ),
            (
                "malformed",
                "H7_PAIRED_FLOW {not-json}",
                "malformed JSON",
            ),
            (
                "unknown",
                'H7_PAIRED_FLOW {"flow":"parallel"}',
                "unknown flow",
            ),
            (
                "mismatched",
                'H7_PAIRED_FLOW {"flow":"interleaved"}',
                "does not match requested flow",
            ),
        )
        for name, output, expected_error in cases:
            with self.subTest(name=name), self.assertRaisesRegex(
                RuntimeError,
                expected_error,
            ):
                measurement._parse_h7_metric(output, "sequential")


if __name__ == "__main__":
    unittest.main()
