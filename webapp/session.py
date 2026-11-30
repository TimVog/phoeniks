"""The save step: one zip file per session, holding the inputs as they arrived and every run.

    <folder>/<name>.zip
      <name>/raw/              the reference and the sample exactly as they arrived
      <name>/runs/run-001/     <material>.csv, the result with every setting in its header,
                               and log.txt

One file, so that uploading, sharing or mailing a session carries all of it, the inputs with
the runs that name them. Unpacking gives one folder rather than loose files. The text
compresses well, and a file stored in a zip comes back bit for bit, so the checksums hold.

A session is one reference and one sample. The first save writes the zip, every later save
adds a run to it. A zip holding other traces refuses the save rather than mixing runs of
different measurements, which also lets a session be continued after the program was closed:
load the same files, choose the same folder and name, or the zip itself, and the next run
lands beside the others. A run is added to a copy of the zip, which replaces the original
only once it is complete, so a save that fails halfway leaves the last good zip in place.

raw/ is never rewritten: a file keeps its own name and bytes, only pasted text is written as
<role>.txt. Each run's result header names both inputs by their path in the session, from its
root (raw/reference.csv), and by sha256, which is the checksum of the copy in raw/, so a run
names its inputs and the zip proves them. Nothing here reads the files back, that is the
replay reader, which comes with the data model.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import tempfile
from contextlib import contextmanager
from pathlib import Path
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile

# The name used when nothing is typed, a pasted sample having no file name to offer
DEFAULT_NAME = "sample"

_RUN = re.compile(r"[^/]+/runs/run-(\d+)/")
_INPUT_FILE = re.compile(r"^# (reference|sample)_file = .*$", re.MULTILINE)
_MATERIAL = re.compile(r"^# material = (.*)$", re.MULTILINE)


def clean_name(name: str) -> str:
    """A typed session name as a file name: letters, digits, space, underscore and dash."""
    stem = "".join(c for c in name.strip() if c.isalnum() or c in " _-").strip()
    return stem or DEFAULT_NAME


def save_run(folder: str, name: str, inputs: list[tuple[str, str, bytes]], result: str,
             log: str) -> dict:
    """Write one run into its session, creating the session's zip on the first save.

    folder is where the zip goes, or the zip itself. inputs is (role, file name, bytes) per
    trace. Returns the session name, its file, the run and whether the session was new, for
    the screen to report.
    """
    archive = _archive(Path(folder).expanduser(), clean_name(name))
    new = not archive.exists()
    if new:
        top = archive.stem
        run = "run-001"
        stored = {role: f"raw/{file_name}" for role, file_name, _ in _named(inputs)}
    else:
        top, run, held = _next_run(archive, inputs)
        stored = {role: held[hashlib.sha256(data).hexdigest()] for role, _, data in inputs}
    # The header names each input where the session keeps it, which may differ from the
    # name it was loaded under when two inputs share a name
    result = _INPUT_FILE.sub(lambda m: f"# {m.group(1)}_file = {stored[m.group(1)]}", result)
    material = _MATERIAL.search(result)
    result_name = f"{clean_name(material.group(1)) if material else 'material'}.csv"

    with _replacing(archive, copy=not new) as partial, ZipFile(partial, "a", ZIP_DEFLATED) as z:
        if new:
            for _, file_name, data in _named(inputs):
                z.writestr(f"{top}/raw/{file_name}", data)
        z.writestr(f"{top}/runs/{run}/{result_name}", result.encode("utf-8"))
        z.writestr(f"{top}/runs/{run}/log.txt", log.encode("utf-8"))
    return {"session": top, "file": archive.name, "run": run, "new": new, "result": result_name}


def _archive(target: Path, name: str) -> Path:
    """The session's zip: the one chosen, or the one named in the chosen folder."""
    if target.suffix.lower() == ".zip" and target.is_file():
        if target.stem != name:
            raise ValueError(f"the file chosen is the session {target.stem}. Choose the folder it "
                             f"is in to start a session named {name}")
        return target
    if not target.is_dir():
        raise ValueError(f"{str(target)!r} is not a folder on this computer")
    return target / f"{name}.zip"


def _next_run(archive: Path, inputs: list[tuple[str, str, bytes]]
              ) -> tuple[str, str, dict[str, str]]:
    """The folder inside an existing session, its next run, and where raw/ keeps each input
    by checksum, once its raw/ holds exactly these traces. Refuses a zip that is not a
    session, or a session of other traces."""
    try:
        with ZipFile(archive) as z:
            names = z.namelist()
            tops = {n.split("/", 1)[0] for n in names}
            top = next(iter(tops)) if len(tops) == 1 else None
            raw = [n for n in names if top and n.startswith(f"{top}/raw/") and not n.endswith("/")]
            held = {hashlib.sha256(z.read(n)).hexdigest(): n.split("/", 1)[1] for n in raw}
    except BadZipFile:
        top, raw = None, []
    if not top or not raw:
        raise ValueError(f"{archive.name} exists here and is not a phoeniks session. "
                         "Choose another name")
    wanted = {hashlib.sha256(data).hexdigest() for _, _, data in inputs}
    if set(held) != wanted:
        raise ValueError(f"the session {archive.stem} holds other traces than the ones loaded. "
                         "Choose another name for this measurement")
    numbers = [int(m.group(1)) for n in names if (m := _RUN.match(n))]
    return top, f"run-{max(numbers, default=0) + 1:03d}", held


@contextmanager
def _replacing(archive: Path, copy: bool):
    """A scratch zip beside the real one, moved over it only when the block succeeds."""
    handle, scratch = tempfile.mkstemp(dir=archive.parent, prefix=f".{archive.stem}-",
                                       suffix=".zip.part")
    os.close(handle)
    scratch = Path(scratch)
    try:
        if copy:
            shutil.copyfile(archive, scratch)
        else:
            scratch.unlink()  # ZipFile "a" on a missing file starts a new zip
        yield scratch
        os.replace(scratch, archive)
    finally:
        scratch.unlink(missing_ok=True)


def _named(inputs: list[tuple[str, str, bytes]]) -> list[tuple[str, str, bytes]]:
    """The inputs under their own names, the role put in front where two names coincide."""
    names = [file_name for _, file_name, _ in inputs]
    return [(role, f"{role}_{file_name}" if names.count(file_name) > 1 else file_name, data)
            for role, file_name, data in inputs]
