from __future__ import annotations

import unittest
from pathlib import Path

import evospec.domain as domain
import evospec.persistence as persistence
import evospec.services as services


class AcceptanceTests(unittest.TestCase):
    def test_runtime_surface_is_limited_to_planned_standard_library_modules(self) -> None:
        # Given: the implemented package shape
        package = Path("evospec")

        # When: runtime modules are enumerated
        actual = {item.name for item in package.glob("*.py")}

        # Then: the workflow remains local with only the provider-neutral adapter boundary
        self.assertEqual(
            actual,
            {
                "__init__.py",
                "agent_protocol.py",
                "agent_protocol_schema.py",
                "cli.py",
                "continuity.py",
                "continuity_documents.py",
                "opencode_integration.py",
                "dashboard.py",
                "discovery.py",
                "domain.py",
                "input_fingerprint.py",
                "lifecycle.py",
                "persistence.py",
                "services.py",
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
                name for name in vars(services.CoreService)
                if not name.startswith("_")
            },
            {"open", "composed_continuity"},
        )
