"""The work a job runs, in the spawned interpreter.

Kept apart from everything that knows about the web framework, because the worker
imports this module by name in a fresh interpreter and has no use for a server. The
payload and the result are plain dictionaries for the same reason: they cross a
process boundary and have to pickle.
"""

from __future__ import annotations

import time
from typing import Any

import numpy as np
from scipy.constants import c

from . import results

# The named steps an extraction passes through, in order. Progress is a position in
# this list, and inside the optimizer the count of frequencies done, which it reports itself.
STAGES = ["reading the traces", "windowing", "transforming", "initial guess",
          "optimizing n and k", "done"]

# How often the frequencies done so far go to the page, in seconds. The page polls every
# 300 ms, and one message per frequency would be thousands for nothing.
BATCH_S = 0.1


def point(frequency: float, n: float, k: float) -> tuple[float, float | None, float | None]:
    """One frequency as the live plot gets it: THz, n, and alpha in 1/cm as the library's
    OptimizedResult has it. A value that is not finite goes as None, a gap in the curve: the
    server refuses NaN in JSON, and one would fail every poll after it."""
    def finite(x: float) -> float | None:
        return float(x) if np.isfinite(x) else None
    return frequency / 1e12, finite(n), finite(0.01 * 2 * (2 * np.pi * frequency) * k / c)


def extract(payload: dict[str, Any], report: Any) -> dict[str, Any]:
    """Window, transform and extract n and alpha, saying where it has got to and sending each
    frequency's n and alpha as the optimizer finds them, for the live plot."""
    def announce(stage: str) -> None:
        done = STAGES.index(stage) + 1 if stage in STAGES else 0
        report(done, len(STAGES), stage)

    pending: dict[str, list[float]] = {"freq_thz": [], "n": [], "alpha": []}
    sent = [time.monotonic()]

    def on_frequency(done: int, total: int, frequency: float, n: float, k: float) -> None:
        for name, value in zip(("freq_thz", "n", "alpha"), point(frequency, n, k), strict=True):
            pending[name].append(value)
        if done == total or time.monotonic() - sent[0] >= BATCH_S:
            report(STAGES.index("optimizing n and k") + 1, len(STAGES), "",
                   extend={name: list(values) for name, values in pending.items()},
                   replace={"frequencies_done": done, "frequencies": total})
            for values in pending.values():
                values.clear()
            sent[0] = time.monotonic()

    def on_band(low: float, high: float) -> None:
        report(STAGES.index("transforming") + 1, len(STAGES), "",
               replace={"band_thz": [low / 1e12, high / 1e12]})

    result = results.extraction_result(tuple(payload["traces"]), payload["params"],
                                       report=announce, on_frequency=on_frequency,
                                       on_band=on_band, keep=True)
    # What phoeniks warned of while computing the result goes into the log, so the person reads
    # it and a saved log.txt holds it, as a script's does
    for warning in result["kept"]["data"].warnings:
        report(len(STAGES), len(STAGES), f"phoeniks warns: {warning}")
    return result


def thickness(payload: dict[str, Any], report: Any) -> dict[str, Any]:
    """The local thickness algorithms one after the other, each one's answer sent on as it
    lands, so the tree fills in while the rest still run."""
    def each(done: int, total: int, found: list[dict[str, Any]]) -> None:
        entry = found[-1]
        d = entry["d_m"]
        said = f"{d * 1e3:.4f} mm" if d is not None else entry["reason"]
        report(done, total, f"{entry['name']}: {said} ({entry['seconds']} s)",
               replace={"values": found})

    return results.refine_result(tuple(payload["traces"]), payload["params"], report=each)
