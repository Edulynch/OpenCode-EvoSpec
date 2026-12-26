"""Partition full Linux unittest discovery for manual CI qualification."""

from __future__ import annotations

import argparse
import unittest
from collections.abc import Iterator

LANES = ("linux", "linux-integration", "linux-mandate")
INTEGRATION = ("tests.test_explicit_integration.", "tests.test_explicit_workflow.")
MANDATE = "tests.test_explicit_workflow.ExplicitWorkflowTests.test_round_trip_and_partial_ownership"


def cases(suite: unittest.TestSuite) -> Iterator[unittest.TestCase]:
    for test in suite:
        if isinstance(test, unittest.TestSuite):
            yield from cases(test)
        else:
            yield test


def partition() -> dict[str, unittest.TestSuite]:
    loader = unittest.TestLoader()
    discovered = loader.discover(".")
    if loader.errors:
        raise RuntimeError(f"Linux discovery failed: {loader.errors}")
    groups = {lane: unittest.TestSuite() for lane in LANES}
    seen: set[str] = set()
    for test in cases(discovered):
        name = test.id()
        if name in seen:
            raise RuntimeError(f"Duplicate test ID: {name}")
        seen.add(name)
        if name == MANDATE:
            lane = "linux-mandate"
        elif name.startswith(INTEGRATION):
            lane = "linux-integration"
        else:
            lane = "linux"
        groups[lane].addTest(test)
    for lane, suite in groups.items():
        if not suite.countTestCases():
            raise RuntimeError(f"Empty Linux test group: {lane}")
    return groups


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("lane", choices=LANES)
    selected = partition()[parser.parse_args().lane]
    result = unittest.TextTestRunner(verbosity=2).run(selected)
    raise SystemExit(0 if result.wasSuccessful() else 1)
