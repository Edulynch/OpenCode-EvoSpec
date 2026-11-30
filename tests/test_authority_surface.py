from __future__ import annotations

import unittest

import evospec.persistence as persistence
import evospec.workflow as workflow


class AuthoritySurfaceTests(unittest.TestCase):
    def test_runtime_modules_export_no_generic_write_primitive(self) -> None:
        # Given: the only retained modules allowed to participate in mutation
        forbidden = {
            "_commit",
            "_replace_state",
            "_write_record",
            "_write_publication",
            "_target",
            "atomic_write",
        }

        # When/Then: callers cannot import a reusable generic writer
        for module in (persistence, workflow):
            with self.subTest(module=module.__name__):
                self.assertTrue(forbidden.isdisjoint(vars(module)))

if __name__ == "__main__":
    unittest.main()
