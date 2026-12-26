from __future__ import annotations

import json
import unittest
from pathlib import Path
from typing import cast

from evospec.agent_protocol import execute
from evospec.discovery import DiscoveryPolicy
from evospec.explicit_integration import ExplicitProvider
from evospec.integrations import EXPLICIT, IntegrationRegistry
from tests._tempdir import TemporaryDirectory
from evospec.workflow import WorkflowService


def _selected_feature_id(result: dict[str, object]) -> str:
    feature = result.get("selected_feature")
    if type(feature) is not dict or any(type(key) is not str for key in feature):
        raise AssertionError("selected_feature must be a string-keyed mapping")
    feature_id = cast(dict[str, object], feature).get("id")
    if type(feature_id) is not str:
        raise AssertionError("selected_feature.id must be a string")
    return feature_id


class PlatformContractTests(unittest.TestCase):
    def test_unicode_and_space_root_supports_composed_recovery_discovery_protocol_and_installation(
        self,
    ) -> None:
        # Given: a host-native root whose name requires Unicode and space handling
        with TemporaryDirectory() as temporary:
            root = Path(temporary) / "repository cafe\u0301 \u6f22\u5b57"
            root.mkdir()
            _ = (root / "AGENTS.md").write_text("project instructions", encoding="utf-8")
            _ = (root / "README.md").write_text("project documentation", encoding="utf-8")
            workflow = WorkflowService.open(root)
            evidence = DiscoveryPolicy(root).discover()

            # When: every filesystem-facing public surface uses that root
            created = workflow.continuity("specify", 0, "platform-contract-session", {
                "title": "Platform Feature",
                "outcome": "Composed continuity remains inside the selected root.",
                "criteria": [{
                    "description": "The installed-facing protocol reports the Feature.",
                    "check_kind": "python-unittest",
                    "check_target": "tests.test_platform_contracts",
                }],
                "increments": [],
                "tasks": [{
                    "title": "Inspect the Composed projection",
                    "description": "Query the canonical status without a legacy initializer.",
                    "criteria": [0],
                }],
                "plan": "Exercise the Composed write and read paths.",
            })
            recovered = WorkflowService.open(root).continuity(
                "status", None, "platform-contract-recovery",
            )
            installation = IntegrationRegistry([ExplicitProvider(a) for a in EXPLICIT]).initialize(
                root, set(EXPLICIT), dry_run=False)
            protocol = json.loads(execute(root, json.dumps({
                "action": "continuity",
                "operation": "status",
                "session_id": "platform-contract-protocol",
            })))

            # Then: state, discovery, protocol, and installed resources remain root-contained
            self.assertEqual(created["mode"], "COMPOSED")
            self.assertEqual(recovered["mode"], "COMPOSED")
            self.assertEqual(_selected_feature_id(recovered), _selected_feature_id(created))
            self.assertEqual(protocol["continuity"]["mode"], "COMPOSED")
            self.assertEqual(protocol["continuity"]["revision"], created["revision"])
            self.assertEqual(protocol["continuity"]["selected_feature"]["title"], "Platform Feature")
            self.assertEqual(
                tuple(item.path.value for item in evidence), ("AGENTS.md", "README.md")
            )
            guidance = (root / "specs" / "README.md").read_text(encoding="utf-8")
            self.assertEqual(guidance.count("<!-- evospec-index:start -->"), 1)
            self.assertEqual(guidance.count("<!-- evospec-index:end -->"), 1)
            self.assertIn("Platform Feature", guidance)
            self.assertIn(f"`{_selected_feature_id(created)}`", guidance)
            before_legacy_route = {
                path.relative_to(root): path.read_bytes()
                for path in root.rglob("*") if path.is_file()
            }
            legacy_route = json.loads(execute(root, '{"action":"context"}'))
            self.assertIn("error", legacy_route)
            self.assertEqual(
                before_legacy_route,
                {
                    path.relative_to(root): path.read_bytes()
                    for path in root.rglob("*") if path.is_file()
                },
            )
            self.assertEqual(installation.conflicts, ())
            self.assertTrue((root / ".opencode/commands/evospec.status.md").is_file())
            self.assertTrue((root / ".agents/skills/evospec-status/SKILL.md").is_file())
            self.assertTrue((root / EXPLICIT["opencode"]).is_file())
