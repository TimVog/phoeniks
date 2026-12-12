"""Long work, out of the request that asked for it.

An extraction is about a second and a thickness search is minutes, so nothing the extraction
does can happen inside an HTTP handler: the window would stop repainting and there would be no
way to stop a run that was started with the wrong bounds. It all goes through here instead.

**A process rather than a thread, and cancellation is the reason.** The work is CPU-bound
numerics, and while numpy releases the interpreter lock for the array operations, the z loop
around them does not. A thread also cannot be stopped from outside, so a run started by
mistake would have to be waited out. A `multiprocessing.Process` can be terminated, which is
what makes the stop button real rather than cosmetic.

**Progress is reported, not estimated.** The extraction moves through a small number of named
stages, so the worker says which one it has reached rather than inventing a fraction from a
loop whose cost it does not know.

The work function runs in a spawned interpreter, which is the start method on both macOS and
Windows, so it has to be importable at module level and its payload and result have to be
picklable. That is why `work.py` takes and returns plain dictionaries.

"""

from __future__ import annotations

import atexit
import importlib
import multiprocessing as mp

# Imported here for its exit handler, so that it is registered before JobRunner's own. Exit
# handlers run newest first, and multiprocessing's waits for every child that is not a
# daemon, which an idle spare is not: registered later, it waited for a spare that the
# runner's handler, never reached, would have ended.
import multiprocessing.util
import os
import signal
import subprocess
import sys
import threading
import time
import traceback
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

# What a traceback would otherwise leak. A Python traceback names every file it passed
# through by absolute path, so a log a user pastes into a message would carry their home
# directory and the layout of their machine. Rewritten in the worker, before the text
# crosses back, so the sensitive form never exists on this side at all. The root is the phoeniks
# package, so the library's frames read as ./extraction/... and the GUI's as ./gui/...
_ROOT = str(Path(__file__).resolve().parents[1])
_HOME = os.path.expanduser("~")


def scrub(text: str) -> str:
    """Absolute paths out, paths relative to the program in.

    The phoeniks package's directory becomes `.` and anything else under the user's home becomes
    `~`. Order matters, since the program usually sits inside the home directory and the
    longer prefix has to win.
    """
    return text.replace(_ROOT, ".").replace(_HOME, "~")

Status = Literal["running", "done", "failed", "canceled"]
# How many finished jobs the runner keeps besides the running ones and the one whose result the
# save step reads. The page follows only its newest job of each kind.
KEEP_FINISHED = 20
Report = Callable[..., None]
Work = Callable[[dict[str, Any], Report], dict[str, Any]]


@dataclass
class Job:
    """One submitted piece of work and everything known about it so far."""

    id: str
    kind: str
    status: Status = "running"
    done: int = 0
    total: int = 0
    note: str = ""
    result: dict[str, Any] | None = None
    error: str = ""
    detail: str = ""
    # What happened, in order, for a user to copy into a message when something goes wrong.
    log: list[str] = field(default_factory=list)
    # What the work has produced so far, by name, each one appended to as blocks land. Named
    # rather than shaped, because a scan extends two curves and a fit will extend a residual
    # history, and this layer has no business knowing which. Only real values ever go in: the
    # gaps a partial curve has are the caller's to draw, and JSON has no NaN to put in them.
    partial: dict[str, list[float]] = field(default_factory=dict)
    # **The other shape a live result comes in: the newest one wins.** A history grows and a
    # current state replaces, and a fit produces both, an error per iteration that extends and
    # a set of curves at the parameters it is standing on that does not. Appending the second
    # kind would make a plot of every curve the optimizer ever tried, which is a picture of
    # the search and not of where it is.
    latest: dict[str, Any] = field(default_factory=dict)
    # What the result leaves on the server for a later request, never sent to the page: the
    # "kept" entry of the result. Only the newest finished job of a kind holds one.
    kept: Any = None
    started: float = field(default_factory=time.monotonic)
    finished: float | None = None

    @property
    def elapsed(self) -> float:
        return (self.finished or time.monotonic()) - self.started

    @property
    def remaining(self) -> float | None:
        """Seconds left, extrapolated from the chunks already done.

        Honest only because the chunks cost the same as each other. `None` until at least one
        has landed, and `None` for work that reports no total, which is how a fit will arrive.
        """
        if self.status != "running" or not self.done or not self.total:
            return None
        return self.elapsed * (self.total - self.done) / self.done

    def as_dict(self) -> dict[str, Any]:
        return {"id": self.id, "kind": self.kind, "status": self.status,
                "done": self.done, "total": self.total, "note": self.note,
                "elapsed": round(self.elapsed, 2),
                "remaining": None if self.remaining is None else round(self.remaining, 1),
                "error": self.error, "detail": self.detail, "result": self.result,
                "log": list(self.log),
                "partial": {name: list(values) for name, values in self.partial.items()},
                "latest": dict(self.latest)}

    def say(self, message: str) -> None:
        self.log.append(f"{time.strftime('%H:%M:%S')}  {message}")


def _terminate_children(signum: int, _frame: Any) -> None:
    """Take this worker's own children down with it, then die of the original signal.

    `cancel` terminates the worker, and a worker that owns a pool of its own would otherwise
    leave that pool running: the default action for `SIGTERM` ends the process without
    unwinding, so no `with` block closes and no `atexit` fires. A fit holds such a pool, the
    conditions of one residual being independent, so a canceled fit used to be the shape of
    bug that leaves processes holding memory for hours.

    **Re-raising rather than exiting is what keeps the status honest.** `_finish_if_dead`
    reads a negative exit code as canceled and anything else as a failure, so calling
    `sys.exit` here would turn every cancellation into "the worker exited with code 1".
    Restoring the default handler and signaling ourselves again leaves that reading intact.

    Harmless for work that spawns nothing, `active_children` then being empty.
    """
    for child in mp.active_children():
        child.terminate()
    signal.signal(signum, signal.SIG_DFL)
    os.kill(os.getpid(), signum)


def _end(process: mp.process.BaseProcess) -> None:
    """End a worker together with every process it started.

    On macOS and Linux terminate sends SIGTERM, and _terminate_children takes the worker's own
    pool down with it. On Windows terminate is TerminateProcess, which runs no handler, so the
    pool of a stopped thickness run kept running, about 130 MB per algorithm, and outlived
    the program. taskkill /T ends the tree from outside instead. terminate stays as the
    fallback for a worker that is already gone or a taskkill that cannot run.
    """
    if sys.platform == "win32" and process.pid is not None and process.is_alive():
        taskkill = Path(os.environ.get("SYSTEMROOT", r"C:\Windows"), "System32", "taskkill.exe")
        try:
            done = subprocess.run([str(taskkill), "/T", "/F", "/PID", str(process.pid)],
                                  capture_output=True, timeout=10,
                                  creationflags=subprocess.CREATE_NO_WINDOW)
        except (OSError, subprocess.TimeoutExpired):
            pass
        else:
            if done.returncode == 0:
                return
    process.terminate()


def _run(work: Work, payload: dict[str, Any], channel: Any) -> None:
    """The worker side, in the spawned interpreter. channel is the sending end of a pipe to
    the runner, see JobRunner._make_spare for why not a queue."""
    signal.signal(signal.SIGTERM, _terminate_children)

    def report(done: int, total: int, note: str = "",
               extend: dict[str, list[float]] | None = None,
               replace: dict[str, Any] | None = None) -> None:
        channel.send(("progress", done, total, note, extend, replace))

    try:
        channel.send(("result", work(payload, report)))
    except Exception as exc:
        channel.send(("error", scrub(f"{type(exc).__name__}: {exc}"),
                     scrub(traceback.format_exc())))


def _standby(modules: Sequence[str], inbox: Any, channel: Any) -> None:
    """A worker started before its job: the imports done ahead, then waiting for the work.

    A fresh interpreter spends seconds importing numpy, scipy and the library before it can
    compute, about two seconds on a modest Windows machine, and on Windows the program also
    waited that long to hand a job its data. Done while nobody is waiting, the job starts at
    once. Still one process per job, so stopping one is still terminating its process.
    """
    for name in modules:
        importlib.import_module(name)
    try:
        work, payload = inbox.recv()
    except EOFError:
        return  # the runner let it go without a job
    _run(work, payload, channel)


def _duration(seconds: float) -> str:
    """A wait, with as many digits as it can distinguish.

    Two decimals on a hundred and seventy seconds claims a precision nobody measured. The
    page spells it the same way; both are read by the same person in the same window.
    """
    if seconds >= 60:
        return f"{int(seconds // 60)} min {round(seconds % 60)} s"
    return f"{round(seconds)} s" if seconds >= 10 else f"{seconds:.1f} s"


class JobRunner:
    """Submits work, keeps what is known about it, and can stop it.

    One reader thread per job drains the worker's channel. The thread ends when the worker
    posts a terminal message or the process goes away, so a terminated job does not leave a
    reader behind waiting on a pipe nobody will write to.
    """

    def __init__(self, warm: Sequence[str] = ()) -> None:
        """warm names the modules the work imports. With it, warm_up keeps one worker
        ready with them imported, see _standby, and every job taken starts the next one."""
        self._jobs: dict[str, Job] = {}
        self._processes: dict[str, mp.process.BaseProcess] = {}
        self._lock = threading.Lock()
        self._context = mp.get_context("spawn")
        self._warm = tuple(warm)
        self._spare: tuple[mp.process.BaseProcess, Any, Any] | None = None
        self._warming = False
        self._warmer: threading.Thread | None = None
        self._closed = False
        # An idle spare is not daemonic, since the job it takes may own a pool, so
        # multiprocessing would wait for it at exit. Registered after multiprocessing's own
        # handler (see the import of multiprocessing.util), so it runs first.
        atexit.register(self.shutdown)

    def warm_up(self) -> None:
        """Start a spare worker in the background, when this runner keeps one and none is
        ready or on its way."""
        with self._lock:
            if not self._warm or self._closed or self._warming or self._spare is not None:
                return
            self._warming = True
            self._warmer = threading.Thread(target=self._make_spare, daemon=True)
            self._warmer.start()

    def _make_spare(self) -> None:
        """A spare caught starting while the runner shuts down is ended once it has started,
        here, since shutdown cannot know it yet."""
        # Pipes, not multiprocessing queues, here and in submit. With queues, a worker started
        # beside the spare sometimes died at once, unable to open its queue's semaphores, and
        # a job stopped right after the hand-over left the queue's writer thread holding the
        # program open at exit. A pipe has neither semaphores nor a writer thread.
        inbox_out, inbox = self._context.Pipe(duplex=False)
        channel, channel_in = self._context.Pipe(duplex=False)
        process = self._context.Process(target=_standby, args=(self._warm, inbox_out, channel_in))
        process.start()
        # The child's ends are the child's: closed here, a worker that dies is an end of file
        inbox_out.close()
        channel_in.close()
        with self._lock:
            self._warming = False
            keep = not self._closed and self._spare is None
            if keep:
                self._spare = (process, inbox, channel)
        if not keep:
            _end(process)
            inbox.close()
            channel.close()

    def _take_spare(self) -> tuple[mp.process.BaseProcess, Any, Any] | None:
        with self._lock:
            spare, self._spare = self._spare, None
        if spare is not None and not spare[0].is_alive():
            return None
        return spare

    def _drop_spare(self) -> None:
        spare = self._take_spare()
        if spare is not None:
            _end(spare[0])

    def submit(self, kind: str, work: Work, payload: dict[str, Any],
               preamble: Sequence[str] = ()) -> Job:
        """Start the work, with anything the caller already knows said into its log first.

        `preamble` is for what is settled before the work begins, such as the conditions a
        fit was asked for. It is written here rather than by the caller after this returns
        because the drain thread starts appending the worker's own lines immediately, and two
        writers to one list with no order between them is a log that reads differently on
        different days.
        """
        self._prune()
        job = Job(id=uuid.uuid4().hex[:12], kind=kind)
        job.say(f"{kind} started")
        for line in preamble:
            job.say(line)
        spare = self._take_spare()
        if spare is not None:
            process, inbox, channel = spare
            try:
                inbox.send((work, payload))
            except OSError:
                # Gone between the check and the hand-over: it takes no job, a fresh one does
                _end(process)
                channel.close()
            else:
                with self._lock:
                    self._jobs[job.id] = job
                    self._processes[job.id] = process
                threading.Thread(target=self._drain, args=(job, process, channel),
                                 daemon=True).start()
                self.warm_up()
                return job
            finally:
                inbox.close()
        channel, channel_in = self._context.Pipe(duplex=False)
        # **Not daemonic, because a fit owns a pool and a daemonic process may not have
        # children**: `multiprocessing` refuses outright, so the parallel path failed with
        # "daemonic processes are not allowed to have children" rather than merely running
        # serially. What the flag bought was a backstop at interpreter exit, and `shutdown`
        # already does that job from a `finally` on both of the program's exit paths, with
        # `_terminate_children` carrying it one level further down. Neither the flag nor
        # `shutdown` survives a `SIGKILL`, so nothing is lost that was there before.
        process = self._context.Process(target=_run, args=(work, payload, channel_in))
        with self._lock:
            self._jobs[job.id] = job
            self._processes[job.id] = process
        process.start()
        channel_in.close()
        threading.Thread(target=self._drain, args=(job, process, channel), daemon=True).start()
        self.warm_up()
        return job

    def _prune(self) -> None:
        """Drop what no request can reach anymore: the processes of ended jobs, and finished
        jobs beyond the newest KEEP_FINISHED. Running jobs stay, and so does every job that
        holds a kept result, which the save step reads."""
        with self._lock:
            for job_id, process in list(self._processes.items()):
                if self._jobs[job_id].status != "running" and not process.is_alive():
                    del self._processes[job_id]
            finished = sorted((job for job in self._jobs.values()
                               if job.status != "running" and job.kept is None),
                              key=lambda job: job.finished or 0.0)
            for job in finished[:max(0, len(finished) - KEEP_FINISHED)]:
                del self._jobs[job.id]
                self._processes.pop(job.id, None)

    def _drain(self, job: Job, process: mp.process.BaseProcess, channel: Any) -> None:
        try:
            self._read(job, process, channel)
        finally:
            channel.close()

    def _read(self, job: Job, process: mp.process.BaseProcess, channel: Any) -> None:
        while True:
            try:
                message = channel.recv() if channel.poll(0.2) else None
            except (EOFError, OSError):
                # The worker's end closed with no result: it ended or was ended
                process.join(timeout=5)
                self._finish_if_dead(job, process)
                return
            if message is None:
                if not process.is_alive():
                    self._finish_if_dead(job, process)
                    return
                continue
            if self._receive(job, message):
                return

    def _receive(self, job: Job, message: tuple) -> bool:
        """Take one message from the worker into the job. True when the job has ended.

        A result or an error for a job that is no longer running is dropped: cancel marked
        it, and the worker sent its answer before it was ended.
        """
        kind = message[0]
        if kind == "progress":
            job.done, job.total = message[1], message[2]
            for name, values in (message[4] or {}).items():
                job.partial.setdefault(name, []).extend(values)
            # A shorter message is a work function that reports no current state, which
            # is every one of them until a fit needed to show where it was standing.
            current = message[5] if len(message) > 5 else None
            for name, value in (current or {}).items():
                job.latest[name] = value
            # **An empty note is not nothing to report, it is nothing to say.** Work that
            # reports every position sends a few hundred progress messages, and the count
            # and the partial curve should follow every one of them while the log should
            # not: it exists to be pasted into a message. So the worker decides what is
            # worth a line, and silence here leaves the last one standing.
            if message[3]:
                job.note = message[3]
                job.say(job.note)
            return False
        if kind == "result":
            result = dict(message[1])
            kept = result.pop("kept", None)
            with self._lock:
                if job.status != "running":
                    return True
                if kept is not None:
                    for other in self._jobs.values():
                        if other.kind == job.kind:
                            other.kept = None
                    job.kept = kept
                job.result, job.status, job.finished = result, "done", time.monotonic()
            job.say(f"{job.kind} finished in {_duration(job.elapsed)}")
            return True
        if kind == "error":
            with self._lock:
                if job.status != "running":
                    return True
                job.error, job.detail = message[1], message[2]
                job.status, job.finished = "failed", time.monotonic()
            job.say(f"{job.kind} failed: {job.error}")
            return True
        return False

    def _finish_if_dead(self, job: Job, process: mp.process.BaseProcess) -> None:
        """A worker that vanished without posting anything.

        Either it was terminated by `cancel`, or it died in a way no `except` could catch: a
        segfault in a native library, or the operating system reclaiming memory. The exit code
        distinguishes them only weakly, so the message says what is actually known.
        """
        with self._lock:
            if job.status != "running":
                return
            job.finished = time.monotonic()
            if process.exitcode is not None and process.exitcode < 0:
                job.status = "canceled"
                # The reason, not the status again: this branch is the watcher noticing a
                # process that a signal ended, which is what `cancel` does to it.
                job.error = "terminated"
            else:
                job.status = "failed"
                job.error = f"the worker exited with code {process.exitcode} and no result"
        job.say(f"{job.kind} {job.status}: {job.error}")

    def cancel(self, job_id: str) -> Job | None:
        with self._lock:
            job, process = self._jobs.get(job_id), self._processes.get(job_id)
            if job is None or process is None or job.status != "running":
                return job
            # Marked first, under the lock the reader takes for a result: taskkill takes a
            # moment and leaves exit code 1, which the reader thread, seeing the process gone
            # while the job still runs, would call a failure
            job.status, job.error = "canceled", "canceled"
            job.finished = time.monotonic()
        job.say(f"{job.kind} canceled after {_duration(job.elapsed)}")
        _end(process)
        return job

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def shutdown(self) -> None:
        """Stop everything still running, and the spare, for when the window closes.

        A spare just starting is waited for, a moment, and ended by its own thread. Left
        alone, the program's exit froze that thread halfway through the start, and the spare
        waited for the rest of its start data while the program waited for the spare.
        """
        with self._lock:
            self._closed = True
            processes = list(self._processes.values())
            warmer = self._warmer
        if warmer is not None:
            warmer.join()
        self._drop_spare()
        for process in processes:
            if process.is_alive():
                _end(process)
