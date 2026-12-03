"""Timed-test budgets that scale with the machine's load.

A timed check runs a reference process in the same loop as the process it
measures, so both see the same load. The reference's median over its time on a
quiet machine is the slowdown; the budget is scaled by it, clamped to [1, CAP]:
a fast machine never tightens a budget, and load cannot hide a regression of
CAP times or more. AI_TIMED_FACTOR stays an extra multiplier a human can set.

Not a test module: run_suite.py discovers test_*.py only.
"""
import os
import statistics
import subprocess
import time

# The stdlib the guard loads before it decides (`-X importtime`: guard.common
# imports json, re, subprocess), started the way the hooks start.
REFERENCE = ["python3", "-I", "-S", "-c", "import json, re, subprocess"]

# Measured 2026-12-02 on the development machine (Python 3.14.4, 20 cores),
# load average 0.58: median 17.6 ms of 21 runs (min 16.0, max 20.7) after 3
# warm-up runs. Re-measure only on a quiet machine (load average / nproc < 0.2):
# a value taken under load loosens every budget.
REFERENCE_QUIET_MS = 17.6

CAP = 4.0


def factor():
    """AI_TIMED_FACTOR as a float; unset or unparsable reads as 1."""
    try:
        return float(os.environ.get("AI_TIMED_FACTOR") or 1)
    except ValueError:
        return 1.0


def reference_ms():
    """One run of the reference process, in ms."""
    t0 = time.perf_counter()
    subprocess.run(REFERENCE, capture_output=True, check=False)
    return (time.perf_counter() - t0) * 1000


def slowdown(ref_samples):
    """The reference's median over its quiet time, clamped to [1, CAP]."""
    return min(CAP, max(1.0, statistics.median(ref_samples) / REFERENCE_QUIET_MS))


def budget_ms(base_ms, ref_samples):
    """A budget of base_ms on a quiet machine, scaled by the load and AI_TIMED_FACTOR."""
    return base_ms * slowdown(ref_samples) * factor()


def scaled(ref, measured):
    """Each target run divided by the slowdown of the two reference runs beside it.

    ref comes from interleaved(): ref[i] and ref[i + 1] bracket measured[i], so a
    burst of load is taken out of the run it hit, not averaged over the loop.
    """
    return [ms / slowdown([ref[i], ref[i + 1]]) for i, ms in enumerate(measured)]


def interleaved(target, n):
    """Run target() n times with a reference run on both sides of each one.

    Returns (n + 1 reference ms, n target ms): every target run is bracketed, so a
    burst of load that hits one target run is seen by the reference runs beside it.
    """
    ref, measured = [reference_ms()], []
    for _ in range(n):
        t0 = time.perf_counter()
        target()
        measured.append((time.perf_counter() - t0) * 1000)
        ref.append(reference_ms())
    return ref, measured
