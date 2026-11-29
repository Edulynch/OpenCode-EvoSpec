from __future__ import annotations

import unittest

from evospec.domain import DomainError, RepositoryPath


class DomainTests(unittest.TestCase):
    def test_repository_path_rejects_nonportable_or_escaping_references(self) -> None:
        # Given/When/Then: persisted paths have one portable representation
        for value in ("/absolute", "../escape", "a\\b", "C:/root", "//server/share"):
            with self.assertRaises(DomainError):
                RepositoryPath(value)
