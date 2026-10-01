"""The work a job runs, in the spawned interpreter.

Kept apart from everything that knows about the web framework, because the worker
imports this module by name in a fresh interpreter and has no use for a server. The
payload and the result are plain dictionaries for the same reason: they cross a
process boundary and have to pickle.
"""

from __future__ import annotations

from typing import Any

import results

# The named steps an extraction passes through, in order. Progress is a position in
# this list rather than a fraction: the optimizer's per-frequency loop is not
# instrumented, and a fraction invented from it would be a guess wearing a number.
STAGES = ["reading the traces", "windowing", "transforming", "initial guess",
          "optimizing n and k", "done"]


def extract(payload: dict[str, Any], report: Any) -> dict[str, Any]:
    """Window, transform and extract n and alpha, saying where it has got to."""
    def announce(stage: str) -> None:
        done = STAGES.index(stage) + 1 if stage in STAGES else 0
        report(done, len(STAGES), stage)

    return results.extraction_result(tuple(payload["traces"]), payload["params"],
                                     report=announce, header=payload.get("header"))
