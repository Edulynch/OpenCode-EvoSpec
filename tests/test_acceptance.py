from __future__ import annotations

import unittest
from pathlib import Path
from unittest.mock import patch

import evospec.domain as domain
import evospec.persistence as persistence
import evospec.workflow as workflow


class AcceptanceTests(unittest.TestCase):
    def test_runtime_surface_is_limited_to_planned_standard_library_modules(self) -> None:
        # Given: the implemented package shape
        package = Path("evospec")

        # When: runtime modules are enumerated
        actual = {item.name for item in package.glob("*.py")}

        # Then: only the planned workflow, adapter, and release-check modules ship
        self.assertEqual(
            actual,
            {
                "__init__.py",
                "_direct_window.py",
                "_private_desktop.py",
                "action_catalog.py",
                "adoption.py",
                "agent_protocol.py",
                "agent_protocol_schema.py",
                "bounded_check.py",
                "cli.py",
                "cli_workflow.py",
                "terminal_review.py",
                "codex_direct.py",
                "codex_integration.py",
                "codex_mcp.py",
                "codex_tools.py",
                "continuity.py",
                "continuity_documents.py",
                "continuity_status.py",
                "direct_confirmation.py",
                "opencode_integration.py",
                "discovery.py",
                "domain.py",
                "integrations.py",
                "explicit_integration.py",
                "lifecycle.py",
                "persistence.py",
                "update.py",
                "version.py",
                "workflow.py",
            },
        )

    def test_legacy_state_authority_and_writers_are_not_importable(self) -> None:
        for name in (
            "State",
            "StateValidationError",
            "validate_state",
            "ReviewInspection",
            "WorkingContext",
        ):
            with self.subTest(name=name):
                self.assertFalse(hasattr(domain, name))

        for name in (
            "StateStore",
            "_StateStore",
            "_recover_state_with_schema",
            "_recover_state",
            "_state_bytes",
        ):
            with self.subTest(name=name):
                self.assertFalse(hasattr(persistence, name))

        self.assertEqual(
            {
                name for name in vars(workflow.WorkflowService)
                if not name.startswith("_")
            },
            {"open", "continuity"},
        )

    def test_workflow_facade_preserves_root_operations_and_per_call_data(self) -> None:
        root = Path(".")
        operations = persistence.FileOperations()
        supplied_data: dict[str, object] = {"unchanged": []}
        calls: list[tuple[object, ...]] = []

        with patch.object(
            workflow, "execute_continuity",
            side_effect=lambda *args, opencode_observed: (
                calls.append((*args, opencode_observed)) or {}
            ),
        ):
            service = workflow.WorkflowService.open(root, operations)
            service.continuity("status", None, "session", supplied_data)
            service.continuity("status", None, "session")
            service.continuity("status", None, "session", opencode_observed=True)

        self.assertEqual(len(calls), 3)
        self.assertEqual([call[6] for call in calls], [False, False, True])
        self.assertEqual(calls[0][0], root.resolve())
        self.assertIs(calls[0][4], supplied_data)
        self.assertIs(calls[0][5], operations)
        self.assertEqual(calls[1][4], {})
        self.assertEqual(calls[2][4], {})
        self.assertIsNot(calls[1][4], calls[2][4])
