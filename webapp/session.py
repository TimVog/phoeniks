"""The save step: one zip file per session, written by phoeniks.save_result as a script writes it.

    <folder>/<name>.zip
      <name>/raw/              the reference and the sample exactly as they arrived
      <name>/runs/run-001/     <material>.csv, the result with every setting in its header,
                               and log.txt, the screen's log

The first save writes the zip, every later save adds a run to it. The library lets a session
hold any number of measurements. The GUI keeps one per session, one reference and one sample:
a zip holding other traces refuses the save rather than mixing runs of different measurements.
That also lets a session be continued after the program was closed: load the same files, choose
the same folder and name, or the zip itself, and the next run lands beside the others.

A name phoeniks suggested, from the sample's file name, is not the person's choice. When its zip
holds other traces, the save goes on to "<name> (2)", "<name> (3)" and so on, and lands in the
first that holds these traces or does not exist yet. Many setups name every sample file alike,
so the second measurement of a day would otherwise be refused. A typed name is kept, and refused.
"""

from __future__ import annotations

import hashlib
from pathlib import Path, PurePosixPath
from zipfile import BadZipFile, ZipFile

from phoeniks import save_result
from phoeniks.io.session import check_name

# The session's name when none is typed, a pasted sample having no file name to offer
DEFAULT_NAME = "session"


def save(folder: str, name: str, data, material: str, columns: tuple[str, ...],
         full_grid: bool, extra: dict[str, str], log: str, suggested: bool = False) -> dict:
    """Save one run of data into its session, creating the session's zip on the first save.

    folder is where the zip goes, or the zip itself. suggested says the name is phoeniks's
    suggestion, which moves on to the next free name rather than being refused. Returns the
    session's name and folder, its file, the run, whether the session was new and the result
    file's name, for the screen to report.
    """
    name = name.strip() or DEFAULT_NAME
    why = check_name(name)
    if why is not None:
        raise ValueError(f"the session's name cannot be a file name: {why}")
    target = Path(folder).expanduser()
    chosen = name
    for number in range(2, 1000):
        archive = _archive(target, name)
        new = not archive.exists()
        try:
            top = archive.stem if new else _same_measurement(archive, data)
            break
        except ValueError:
            # A zip chosen itself, or a name the person typed, is theirs: refused as it is
            if not suggested or archive == target:
                raise
            name = f"{chosen} ({number})"
    else:
        raise ValueError(f"{chosen} (2) to {chosen} (999) are all taken here. Type another name")
    saved = save_result(data, archive, material=material, columns=columns, full_grid=full_grid,
                        _extra=extra, _log=log)
    result = next(file for file in saved.files if file.endswith(".csv"))
    return {"name": name, "session": top, "file": archive.name, "run": saved.run, "new": new,
            "result": PurePosixPath(result).name}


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


def _same_measurement(archive: Path, data) -> str:
    """The folder inside an existing session, once its raw/ holds exactly the traces data was
    computed from. Refuses a zip that is not a session, or a session of other traces."""
    try:
        with ZipFile(archive) as z:
            names = [n for n in z.namelist() if not n.endswith("/")]
            tops = {n.split("/", 1)[0] for n in names}
            top = next(iter(tops)) if len(tops) == 1 else None
            held = {hashlib.sha256(z.read(n)).hexdigest() for n in names
                    if top and n.startswith(f"{top}/raw/")}
    except BadZipFile:
        top, held = None, set()
    if not top or not held:
        raise ValueError(f"{archive.name} exists here and is not a phoeniks session. "
                         "Choose another name")
    if held != {trace.origin.sha256 for trace in (data.raw.ref_given, data.raw.sam_given)}:
        raise ValueError(f"the session {archive.stem} holds other traces than the ones loaded. "
                         "Choose another name for this measurement")
    return top
