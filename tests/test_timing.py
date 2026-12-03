#!/usr/bin/env python3
"""tests/timing.py: a budget scaled by the reference process still catches a real slowdown.

The scaled check must bite: a target 50 ms slower than the reference fails a
10 ms budget on a quiet machine and at the cap of 4, so load can widen a budget
but cannot hide a regression of the cap or more.
"""
import os
import statistics
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import timing  # noqa: E402  pylint: disable=wrong-import-position

QUIET = timing.REFERENCE_QUIET_MS
NO_FACTOR = {k: v for k, v in os.environ.items() if k != "AI_TIMED_FACTOR"}


def slow_target():
    """The reference plus 50 ms: a regression no load may hide."""
    timing.reference_ms()
    time.sleep(0.05)


class TestSlowdown(unittest.TestCase):
    def test_quiet_reference_is_one(self):
        self.assertEqual(timing.slowdown([QUIET] * 5), 1.0)

    def test_fast_machine_never_tightens(self):
        self.assertEqual(timing.slowdown([QUIET / 3] * 5), 1.0)

    def test_scales_with_the_median(self):
        self.assertAlmostEqual(timing.slowdown([QUIET * 2, QUIET * 2, QUIET * 50]), 2.0)

    def test_ten_times_slower_is_clamped_to_the_cap(self):
        self.assertEqual(timing.CAP, 4.0)
        self.assertEqual(timing.slowdown([QUIET * 10] * 5), 4.0)


class TestFactor(unittest.TestCase):
    def test_unparsable_reads_as_one(self):
        with mock.patch.dict(os.environ, {"AI_TIMED_FACTOR": "fast"}):
            self.assertEqual(timing.factor(), 1.0)

    def test_unset_reads_as_one(self):
        with mock.patch.dict(os.environ, NO_FACTOR, clear=True):
            self.assertEqual(timing.factor(), 1.0)

    def test_multiplies_the_budget(self):
        with mock.patch.dict(os.environ, {"AI_TIMED_FACTOR": "2.5"}):
            self.assertAlmostEqual(timing.budget_ms(10, [QUIET * 2] * 3), 50.0)


class TestScaledCheckBites(unittest.TestCase):
    """C2: the slow target fails its 10 ms budget at slowdown 1 and at the cap."""

    def test_interleaved_returns_both_series(self):
        ref, target = timing.interleaved(lambda: None, 3)
        self.assertEqual((len(ref), len(target)), (4, 3))   # a reference run on both sides of each
        self.assertTrue(all(ms > 0 for ms in ref))

    def test_slow_target_fails_at_slowdown_one(self):
        with mock.patch.dict(os.environ, NO_FACTOR, clear=True):
            _, target = timing.interleaved(slow_target, 3)
            self.assertGreater(statistics.median(target), timing.budget_ms(10, [QUIET] * 3))

    def test_slow_target_fails_at_the_cap(self):
        with mock.patch.dict(os.environ, NO_FACTOR, clear=True):
            _, target = timing.interleaved(slow_target, 3)
            self.assertGreater(statistics.median(target), timing.budget_ms(10, [QUIET * 10] * 3))

    def test_slow_target_fails_against_its_own_reference(self):
        """The real loop: whatever the load, the budget stays at most 40 ms."""
        with mock.patch.dict(os.environ, NO_FACTOR, clear=True):
            ref, target = timing.interleaved(slow_target, 5)
            self.assertGreater(statistics.median(target), timing.budget_ms(10, ref))

    def test_scaled_slow_target_still_fails(self):
        """Per run: the 50 ms sleep over a slowdown of at most 4 is still over 10 ms."""
        with mock.patch.dict(os.environ, NO_FACTOR, clear=True):
            ref, target = timing.interleaved(slow_target, 5)
            self.assertGreater(statistics.median(timing.scaled(ref, target)), 10 * timing.factor())


class TestScaled(unittest.TestCase):
    def test_each_run_takes_the_reference_beside_it(self):
        ref = [QUIET, QUIET * 3, QUIET * 3, QUIET]
        self.assertEqual([round(x, 6) for x in timing.scaled(ref, [10, 30, 20])], [5.0, 10.0, 10.0])

    def test_a_ten_times_slower_reference_divides_by_the_cap(self):
        self.assertEqual(timing.scaled([QUIET * 10, QUIET * 10], [100]), [25.0])


if __name__ == "__main__":
    unittest.main()
