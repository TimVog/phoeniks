"""The save step: a session folder holding the inputs as they arrived and one folder per run.

    <folder>/<name>/
      raw/              the reference and the sample exactly as they arrived, never rewritten
      runs/run-001/     nkalpha.csv, the result with every setting in its header, and log.txt

A session is one reference and one sample. The first save lays down raw/ and the first run,
every later save adds a run. A session whose raw/ holds other traces refuses the save rather
than mixing runs of different measurements, which also lets a session be continued after the
program was closed: load the same files, choose the same folder and name, and the next run
lands beside the others.

raw/ is never rewritten: a file keeps its own name and bytes, only pasted text is written as
<role>.txt. Each run's result header names both inputs by sha256, which is the checksum of
the copy in raw/, so a run names its inputs and the folder proves them. Nothing here reads
the files back, that is the replay reader, which comes with the data model.
"""

from __future__ import annotations

import hashlib
from itertools import count
from pathlib import Path

# The name used when nothing is typed, a pasted sample having no file name to offer
DEFAULT_NAME = "sample"


def clean_name(name: str) -> str:
    """A typed session name as a folder name: letters, digits, space, underscore and dash."""
    stem = "".join(c for c in name.strip() if c.isalnum() or c in " _-").strip()
    return stem or DEFAULT_NAME


def save_run(folder: str, name: str, inputs: list[tuple[str, str, bytes]], result: str,
             log: str) -> dict:
    """Write one run into its session, creating the session on the first save.

    inputs is (role, file name, bytes) per trace. Returns the session name, the run and
    whether the session was new, for the screen to report.
    """
    root = Path(folder).expanduser()
    if not root.is_dir():
        raise ValueError(f"{folder!r} is not a folder on this computer")
    session = root / clean_name(name)
    raw, runs = session / "raw", session / "runs"

    new = not session.exists()
    if new:
        raw.mkdir(parents=True)
        runs.mkdir()
        for _, file_name, data in _named(inputs):
            (raw / file_name).write_bytes(data)
    else:
        _check_same_measurement(session, inputs)

    run = next(runs / f"run-{n:03d}" for n in count(1) if not (runs / f"run-{n:03d}").exists())
    run.mkdir()
    (run / "nkalpha.csv").write_text(result, encoding="utf-8", newline="")
    (run / "log.txt").write_text(log, encoding="utf-8", newline="")
    return {"session": session.name, "run": run.name, "new": new}


def _named(inputs: list[tuple[str, str, bytes]]) -> list[tuple[str, str, bytes]]:
    """The inputs under their own names, the role put in front where two names coincide."""
    names = [file_name for _, file_name, _ in inputs]
    return [(role, f"{role}_{file_name}" if names.count(file_name) > 1 else file_name, data)
            for role, file_name, data in inputs]


def _check_same_measurement(session: Path, inputs: list[tuple[str, str, bytes]]) -> None:
    """Refuse a save into a session whose raw/ does not hold exactly these traces."""
    raw = session / "raw"
    if not raw.is_dir() or not (session / "runs").is_dir():
        raise ValueError(f"{session.name} exists here and is not a phoeniks session. "
                         "Choose another name")
    held = {hashlib.sha256(p.read_bytes()).hexdigest() for p in raw.iterdir() if p.is_file()}
    wanted = {hashlib.sha256(data).hexdigest() for _, _, data in inputs}
    if held != wanted:
        raise ValueError(f"the session {session.name} holds other traces than the ones loaded. "
                         "Choose another name for this measurement")
