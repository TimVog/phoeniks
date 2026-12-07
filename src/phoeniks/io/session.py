"""A session: the inputs as they arrived and the results computed from them, saved as one zip.

The session zip holds one folder, the session folder, named after the zip. Its raw/ holds every
input, byte for byte as it arrived, and runs/run-NNN/ the result files of one extract() with a
log.txt of the warnings that qualify them. Every path in a result file's header starts at the
session folder. raw/ is only ever added to: a file in it never changes, the same bytes are kept
once, and a name that already holds other bytes is refused.

save_result is the one way phoeniks writes a result: the zip holds what anyone needs to derive
it again.
"""
import hashlib
import io
import re
import unicodedata
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .result_header import MAX_VALUE, check_entry

# Characters Windows forbids in a file name, and / everywhere. Control characters are refused too.
_FORBIDDEN = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')
# Names Windows reserves for devices, with or without an extension
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
             *(f"LPT{i}" for i in range(1, 10))}
# Room for the folder someone unpacks into, under Windows' traditional 260 characters per path
MAX_NAME = 100


def check_name(name: str) -> str | None:
    """Why name cannot be a file in a session, None when it can: it is kept on Windows, macOS and
    Linux alike, and stands in a result file's header."""
    if not name or name != name.strip():
        return f"{name!r} is empty or starts or ends with a space"
    if len(name) > MAX_NAME:
        return f"{name!r} is {len(name)} characters long, at most {MAX_NAME}"
    if _FORBIDDEN.search(name):
        return f"{name!r} holds a character a file name cannot: < > : \" / \\ | ? * or a control character"
    if name.endswith("."):
        return f"{name!r} ends with a dot, which Windows drops"
    if name.startswith("."):
        return f"{name!r} starts with a dot, which hides it on macOS and Linux"
    if name.split(".")[0].upper() in _RESERVED:
        return f"{name!r} is a name Windows reserves for a device"
    problems = check_entry("name", name[:MAX_VALUE])
    return problems[0].replace("name ", f"{name!r} ", 1) if problems else None


def check_material(material: str) -> None:
    """Refuses a material's name that cannot name its result file, <material>.csv, on Windows,
    macOS and Linux alike. Checked before anything is computed, so no run is lost to it."""
    why = check_name(f"{material}.csv")
    if why is not None:
        raise ValueError(f"the material's name also names its result file, and {why}. Name the "
                         "material otherwise.")


def _check_file_names(materials) -> None:
    """Refuses materials whose result files would be one file, on Windows and macOS alike."""
    seen: dict[str, str] = {}
    for material in materials:
        key = _key(f"{material}.csv")
        if key in seen:
            raise ValueError(f"{seen[key]!r} and {material!r} would be saved as one file, as Windows "
                             "and macOS see no difference in case. Name one of them otherwise.")
        seen[key] = material


def _key(name: str) -> str:
    """name as Windows and macOS compare file names: without case, in one Unicode form."""
    return unicodedata.normalize("NFC", name).casefold()


@dataclass
class Input:
    """One input as raw/ keeps it: its file name, bytes, and how a result file names it."""
    name: str
    data: bytes
    time_column: int
    amplitude_column: int
    time_unit: str
    time_unit_source: str

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.data).hexdigest()

    def keys(self, role: str) -> dict[str, str]:
        """The input keys of a result file, for this input in role."""
        return {f"{role}_file": f"raw/{self.name}", f"{role}_sha256": self.sha256,
                f"{role}_time_column": str(self.time_column),
                f"{role}_amplitude_column": str(self.amplitude_column),
                f"{role}_time_unit": self.time_unit, f"{role}_time_unit_source": self.time_unit_source}


def as_input(trace, name: str | None, role: str | None = None) -> Input:
    """How raw/ keeps a trace: a trace read from a file as that file, byte for byte; one given as
    arrays as a text file of its own, named name, else after its role (reference.csv), time in
    (s) and amplitude at full precision."""
    origin = getattr(trace, "origin", None)
    if origin is not None:
        why = check_name(origin.file)
        if why is not None:
            raise ValueError(f"the input file cannot be kept in a session: {why}. Rename the file.")
        return Input(origin.file, origin.data, origin.time_column, origin.amplitude_column,
                     origin.time_unit, origin.time_unit_source)
    name = name or role
    if name is None:
        raise ValueError("a trace given as arrays needs a name to be kept in raw/: "
                         "Measurement(trace, name=...)")
    file = name if name.lower().endswith((".csv", ".txt")) else f"{name}.csv"
    why = check_name(file)
    if why is not None:
        raise ValueError(f"the trace's name cannot be a file in a session: {why}")
    time, signal = (np.asarray(values, dtype=float).ravel() for values in trace)
    lines = ["# columns = time (s), amplitude"]
    lines += [f"{float(t)!r},{float(s)!r}" for t, s in zip(time, signal, strict=True)]
    return Input(file, ("\n".join(lines) + "\n").encode("utf-8"), 1, 2, "s", "file")


def _session_members(path: Path) -> tuple[str, dict[str, bytes], dict[str, tuple]]:
    """The session folder of an existing zip and its files, by their path in that folder. Refuses
    a zip that is not a session: one folder holding everything, raw/ or runs/ in it. Also each
    file's stored date, which a save keeps."""
    refusal = (f"{path.name} exists and is not a phoeniks session: one folder with raw/ and runs/ "
               "in it. Save to another file, this one stays as it is.")
    try:
        with zipfile.ZipFile(path) as archive:
            names = [name for name in archive.namelist() if not name.endswith("/")]
            folders = {name.partition("/")[0] for name in names}
            if len(folders) != 1 or any("/" not in name for name in names):
                raise ValueError(refusal)
            folder = folders.pop()
            members = {name.partition("/")[2]: archive.read(name) for name in names}
            dates = {info.filename.partition("/")[2]: info.date_time for info in archive.infolist()}
    except zipfile.BadZipFile:
        raise ValueError(refusal) from None
    if not any(inner.startswith(("raw/", "runs/")) for inner in members):
        raise ValueError(refusal)
    return folder, members, dates


@dataclass
class Saved:
    """What save_result wrote: the zip, the run, and each file's path in the session folder."""
    path: Path
    run: str
    files: list[str] = field(default_factory=list)


class _Session:
    """A session zip being added to: what raw/ and runs/ hold, and what this save adds."""

    def __init__(self, path: Path, overwrite: bool):
        self.path = path
        self.folder = path.stem
        why = check_name(self.folder)
        if why is not None:
            raise ValueError(f"the zip's name cannot name a session folder: {why}")
        self.existing: dict[str, bytes] = {}
        self.dates: dict[str, tuple] = {}
        if path.exists():
            # Read even when overwritten: only a session is ever replaced, never another zip
            folder, existing, dates = _session_members(path)
            if not overwrite:
                self.folder, self.existing, self.dates = folder, existing, dates
        runs = [int(name.split("/")[1][4:]) for name in self.existing
                if name.startswith("runs/run-") and name.split("/")[1][4:].isdigit()]
        self.run = f"run-{max(runs, default=0) + 1:03d}"
        self.added: dict[str, bytes] = {}

    def keep_raw(self, name: str, data: bytes, role: str = "") -> str:
        """The path in raw/ for these bytes: where the same bytes are kept already, else name, else
        name with the role in front. A name that holds other bytes is never changed."""
        files = {**self.existing, **self.added}
        for path, content in files.items():
            if path.startswith("raw/") and content == data:
                return path
        for candidate in (name, f"{role}_{name}" if role else None):
            if candidate is None:
                continue
            taken = [path for path in files if path.startswith("raw/") and _key(path) == _key(f"raw/{candidate}")]
            if not taken:
                self.added[f"raw/{candidate}"] = data
                return f"raw/{candidate}"
        raise ValueError(f"raw/{name} already holds other bytes. Give this input another name.")

    def path_of(self, data: bytes) -> str | None:
        """Where the session already keeps these bytes, if it does."""
        return next((path for path, content in {**self.existing, **self.added}.items() if content == data), None)

    def write(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            for inner, content in {**self.existing, **self.added}.items():
                # What the zip held keeps its stored date, what this save adds gets today's
                if inner in self.dates:
                    info = zipfile.ZipInfo(f"{self.folder}/{inner}", self.dates[inner])
                    info.compress_type = zipfile.ZIP_DEFLATED
                    archive.writestr(info, content)
                else:
                    archive.writestr(f"{self.folder}/{inner}", content)
        # Written beside the zip and moved over it complete, so a save that fails halfway leaves
        # the last good zip, and no partial file
        partial = self.path.with_name(self.path.name + ".partial")
        try:
            partial.write_bytes(buffer.getvalue())
            partial.replace(self.path)
        finally:
            partial.unlink(missing_ok=True)


def save_result(result, path: str | Path, *, material: str | None = None,
                columns: tuple[str, ...] = ("alpha",), full_grid: bool = False,
                overwrite: bool = False) -> Saved:
    """Save a result with its inputs as a session zip, from which anyone can derive it again.

    result is what phoeniks.extract() returned. The zip at path is created, or, when it exists,
    gets the next runs/run-NNN with this result: the inputs go into raw/, byte for byte, the result
    files and a log.txt of the warnings that qualify them into the run. overwrite=True starts the
    zip afresh instead, for a script run again. An existing zip that is not a session is refused.
    Each result file is named after its material, <material>.csv.

    columns adds "alpha" (default) and "k" to frequency and n; full_grid writes every computed
    frequency instead of the adapted grid. A material a later Solve of the same extract() read
    keeps the file that Solve read, on the full grid.

    Returns
    -------
    Saved
        The zip, the run, and each file's path in the session folder.
    """
    return write_session(result, path, material=material, columns=columns, full_grid=full_grid,
                         overwrite=overwrite)


def write_session(result, path: str | Path, *, material: str | None = None,
                  columns: tuple[str, ...] = ("alpha",), full_grid: bool = False,
                  overwrite: bool = False, extra: dict[str, str] | None = None,
                  log: str | None = None) -> Saved:
    """save_result for an interface that adds keys of its own to the result file (extra, such as
    who wrote it) and writes its own log. phoeniks's warnings are added to that log where it
    lacks them, so log.txt holds them whoever wrote the rest."""
    from ..facade import Measurement, Result
    from ..types import FoundThickness, Material, THzData
    path = Path(path)
    if path.suffix.lower() != ".zip":
        raise ValueError(f"a session is saved as a zip, got {path.name}")
    if isinstance(result, THzData):
        name = material or "material"
        check_material(name)
        raw = result.raw
        entries = [(name, result, Measurement(raw.ref_given), Measurement(raw.sam_given), None, None)]
    elif isinstance(result, Result):
        if material is not None:
            raise ValueError("a Result names its materials itself, material= is for a single THzData")
        entries = [(solve.material, result[solve.material], solve.reference, solve.sample,
                    result.files.get(f"{solve.material}.csv"), solve.notes)
                   for solve in result.solves]
    else:
        raise ValueError(f"save_result takes what extract() returned, got {type(result).__name__}")
    _check_file_names(name for name, *_ in entries)
    session = _Session(path, overwrite)
    run = f"runs/{session.run}"
    saved = Saved(path, session.run)
    written: list[tuple[tuple[str, str], str, bytes]] = []  # (input checksums, path, bytes)
    warnings: list[str] = []  # each with the result file it qualifies
    for name, data, reference, sample, fixed, notes in entries:
        inputs = {role: as_input(measurement.trace, measurement.name, role)
                  for role, measurement in (("reference", reference), ("sample", sample))}
        keys = dict(extra or {})
        for role, given in inputs.items():
            stored = session.keep_raw(given.name, given.data, role)
            given.name = stored.removeprefix("raw/")
            keys |= given.keys(role)
        pair = (inputs["reference"].sha256, inputs["sample"].sha256)
        known_files: dict[str, str] = {}
        stacks = [s for s in (data.optimized.layer_stack, data.optimized.reference_stack) if s is not None]
        for role, stack in zip(("sample", "reference"), stacks, strict=False):
            for number, layer in enumerate(stack.layers, start=1):
                if isinstance(layer.material, Material) and layer.material.sha256 is not None:
                    content = next((b for _, _, b in written if hashlib.sha256(b).hexdigest()
                                    == layer.material.sha256), None)
                    where = next((p for _, p, b in written if b == content), None) if content else None
                    where = where or session.path_of(layer.material.data) \
                        or session.keep_raw(layer.material.file, layer.material.data)
                    known_files[layer.name] = where
                if isinstance(layer.thickness, FoundThickness):
                    # The checksums raw/ keeps the two traces under, as written for arrays
                    found = tuple(as_input(t, "trace").sha256
                                  for t in (layer.thickness.reference, layer.thickness.sample))
                    source = next(((p, b) for done, p, b in written if done == found and done != pair), None)
                    if source is not None:
                        keys[f"{role}_layer{number}_thickness_file"] = source[0]
                        keys[f"{role}_layer{number}_thickness_sha256"] = hashlib.sha256(source[1]).hexdigest()
        file_name = f"{name}.csv"
        file = f"{run}/{file_name}"
        if fixed is not None:
            # Read by a later Solve, so its bytes are fixed: they must name the inputs as kept here
            from .text import loads
            header = loads(fixed.decode("utf-8"), name).header
            differ = [key for key, value in keys.items() if key.startswith(("reference_", "sample_"))
                      and "_layer" not in key and header.get(key) != value]
            if differ:
                raise ValueError(f"{file_name} was fixed when a later Solve read it, and names its inputs "
                                 f"otherwise than this zip would keep them ({', '.join(differ)}). Name "
                                 "every trace (Measurement(name=...)) before extract(), and save to a "
                                 "zip whose raw/ holds no other file of that name.")
            content = fixed
        else:
            content = data._to_csv(None, material=name, columns=columns, full_grid=full_grid,
                                  header_extra=keys, known_files=known_files, notes=notes)
        session.added[file] = content
        written.append((pair, file, content))
        saved.files.append(file)
        warnings += [f"{file_name}: {line}" for line in data.warnings]
    if log is None:
        lines = warnings or ["phoeniks gave no warning."]
    else:
        # The interface's own log, and each warning it does not already hold
        lines = [log] + [line for line in warnings if line.partition(": ")[2] not in log]
    session.added[f"{run}/log.txt"] = ("\n".join(lines) + "\n").encode("utf-8")
    saved.files.append(f"{run}/log.txt")
    session.write()
    return saved
