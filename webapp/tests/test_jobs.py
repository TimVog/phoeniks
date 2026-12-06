"""The job runner's bookkeeping, without starting a worker."""

from __future__ import annotations

import sys
from pathlib import Path

WEBAPP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(WEBAPP))

import jobs  # noqa: E402


class Gone:
    """A worker process that has already ended."""
    pid = None
    exitcode = 0

    def is_alive(self) -> bool:
        return False

    def terminate(self) -> None:
        pass


def test_finished_jobs_beyond_the_newest_are_dropped():
    """Every job stayed with its result and its process until the window closed. A running
    job stays, and so does the job holding the result the save step reads, however old."""
    runner = jobs.JobRunner()
    try:
        for i in range(25):
            job = jobs.Job(id=f"e{i}", kind="extraction", status="failed", finished=float(i))
            runner._jobs[job.id], runner._processes[job.id] = job, Gone()
        runner._jobs["e3"].status, runner._jobs["e3"].kept = "done", {"data": None}
        runner._jobs["t"] = jobs.Job(id="t", kind="thickness")
        runner._prune()
        newest = {f"e{i}" for i in range(25 - jobs.KEEP_FINISHED, 25)}
        assert set(runner._jobs) == newest | {"e3", "t"}
        assert set(runner._processes) == set()
    finally:
        runner.shutdown()


def test_a_canceled_job_stays_canceled_when_its_result_arrives():
    """cancel marks the job and then ends the worker. A result already on its way turned the
    canceled job into a finished one."""
    runner = jobs.JobRunner()
    try:
        for message in (("result", {"plot": {}, "kept": {"data": None}}), ("error", "late", "")):
            job = jobs.Job(id="a", kind="extraction")
            runner._jobs["a"], runner._processes["a"] = job, Gone()
            assert runner.cancel("a").status == "canceled"
            assert runner._receive(job, message)
            assert (job.status, job.result, job.kept) == ("canceled", None, None)
    finally:
        runner.shutdown()
