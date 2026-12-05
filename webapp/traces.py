"""The Load step: text in, a preview out, and traces by content afterwards.

Every route a trace can take into the program, a file from the dialog, a file dropped in the
browser, pasted text, the bundled example, ends in parse() and therefore in the library's own
strict reader, phoeniks.io.text. A script reading the same file gets the same numbers.

What this module adds on top of the reader is only what a screen needs and a library must not
do on its own:

- Decimal commas from a German spreadsheet. The reader refuses them by name. Here they are
  converted, but only where no comma can be a separator: the strict reading has to fail first,
  and every comma in the numbers has to sit between two digits. The preview says so.
- One column at a time. Pasted time and amplitude columns are put side by side before they
  reach the reader, so a single pasted column needs no rule of its own.

The time unit is taken from the file or chosen by the person, never guessed: a silent factor
of a thousand is the one mistake nobody would see in the plot.

After loading, a trace is named by its content: the sha256 of the bytes that were read, plus
which columns and which time unit. The server holds the one file in each slot, reference and
sample, so a request never carries the data again, and nothing downstream sees a file path.
"""

from __future__ import annotations

import base64
import dataclasses
import hashlib
import re

import numpy as np

from phoeniks.io.text import TIME_UNITS, TraceFile, length, loads

# A comma between two digits, the only place a decimal comma can be.
_DECIMAL_COMMA = re.compile(r"(?<=\d),(?=\d)")

SLOTS = ("reference", "sample")

# How much of a file's start tells text from binary. The page and the open dialog send only
# this much first, so a binary file is refused without reading all of it.
HEAD = 4096
HDF5_SIGNATURE = b"\x89HDF\r\n\x1a\n"


@dataclasses.dataclass
class Loaded:
    """One slot's content: the parsed file, the bytes it came from, and whether it was pasted.

    The bytes are kept so that saving copies exactly what arrived, and their checksum is the
    one the parsed file carries.
    """
    file: TraceFile
    raw: bytes
    pasted: bool
    converted: bool


# The file in each slot. Loading another file into a slot replaces the one before it.
_SLOTS: dict[str, Loaded] = {}


def parse(slot: str, name: str, *, data: str | None = None, text: str | None = None,
          time_text: str | None = None, signal_text: str | None = None) -> dict:
    """Read one slot's input, keep it in that slot and return its preview.

    Exactly one of: data, a file's bytes in base64; text, pasted columns; or time_text with
    signal_text, one pasted column each. A refused input leaves the slot as it was.
    """
    if slot not in SLOTS:
        raise ValueError(f"no such slot: {slot!r}")
    given = [data is not None, text is not None, time_text is not None or signal_text is not None]
    if sum(given) != 1:
        raise ValueError("give a file, pasted columns, or a time and an amplitude column")
    if data is not None:
        raw = base64.b64decode(data)
        text = _decode(raw, name)
    else:
        if time_text is not None or signal_text is not None:
            text = _side_by_side(time_text or "", signal_text or "")
        raw = text.encode("utf-8")

    # Decoding and re-encoding valid UTF-8 is the identity, so loads() gives the checksum of
    # the file's own bytes, the same one phoeniks.io.text.read() would report.
    converted = False
    try:
        tf = loads(text, name)
    except ValueError as strict:
        tf = _with_decimal_commas(text, name)
        if tf is None:
            raise strict from None
        converted = True

    _SLOTS[slot] = Loaded(tf, raw, pasted=data is None, converted=converted)
    return preview(tf, converted) | {"material": _material_of(_SLOTS[slot])}


def trace(spec: dict) -> tuple[np.ndarray, np.ndarray]:
    """Time in seconds and the signal, for a loaded file named by its checksum."""
    return _loaded(spec).file.trace(spec["time"], spec["signal"], spec["time_unit"])


def name_of(spec: dict) -> str:
    loaded = _find(spec)
    return loaded.file.name if loaded is not None else "an unloaded trace"


def raw_copy(role: str, spec: dict) -> tuple[str, bytes]:
    """The file name to save a slot's input under, and its bytes exactly as they arrived.

    A file keeps its own name. Pasted text has none, so it is named by its role.
    """
    loaded = _loaded(spec)
    name = f"{role}.txt" if loaded.pasted else loaded.file.name.rsplit("/", 1)[-1]
    return name, loaded.raw


def header_lines(role: str, spec: dict) -> dict[str, str]:
    """What a result file says about one input: which file, which columns, which unit."""
    loaded = _loaded(spec)
    tf = loaded.file
    time, signal = tf.columns[spec["time"]], tf.columns[spec["signal"]]
    stated = time.unit in TIME_UNITS and time.unit == spec["time_unit"]
    lines = {
        f"{role}_file": f"{role}.txt (pasted)" if loaded.pasted else tf.name,
        f"{role}_sha256": tf.sha256,
        # Counted from 1, as people count columns. The names stand in the file itself.
        f"{role}_time_column": str(time.index + 1),
        f"{role}_amplitude_column": str(signal.index + 1),
        f"{role}_time_unit": spec["time_unit"],
        f"{role}_time_unit_source": "file" if stated else "user",
    }
    if loaded.converted:
        lines[f"{role}_decimal_comma"] = "converted to points"
    return lines


def material_name(spec: dict) -> str:
    """What the sample is made of, as far as its input says: the material its header names,
    else the file's name without its extension, else "material" for pasted columns."""
    return _material_of(_loaded(spec))


def _material_of(loaded: Loaded) -> str:
    stated = (loaded.file.header.get("material") or "").strip()
    if stated:
        return stated
    if loaded.pasted:
        return "material"
    stem = loaded.file.name.rsplit("/", 1)[-1].rsplit(".", 1)[0].strip()
    return stem or "material"


def _find(spec: dict) -> Loaded | None:
    return next((x for x in _SLOTS.values() if x.file.sha256 == spec["sha256"]), None)


def _loaded(spec: dict) -> Loaded:
    loaded = _find(spec)
    if loaded is None:
        raise LookupError("this trace is no longer loaded, load the file again")
    return loaded


def preview(tf: TraceFile, converted: bool = False) -> dict:
    """What the Load step shows for one file, and what it suggests for the roles."""
    time_col, signal_col = _suggest_roles(tf)
    declared = tf.columns[time_col].unit
    unit_declared = declared in TIME_UNITS
    return {
        "name": tf.name,
        "sha256": tf.sha256,
        "separator": tf.separator,
        "converted": converted,
        "header": tf.header,
        "skipped": list(tf.skipped),
        "rows": len(tf.columns[time_col].values),
        "columns": [{"index": c.index, "name": c.name, "unit": c.unit,
                     "head": [_finite(v) for v in c.values[:5]],
                     # First and last value, so the axis a column would give can be stated
                     "ends": [_finite(c.values[0]), _finite(c.values[-1])],
                     # How the library would read it as time: backwards, repeated values
                     **_as_time(c.values)}
                    for c in tf.columns],
        "time": time_col,
        "signal": signal_col,
        # None when the file states no time unit: the person chooses it
        "time_unit": declared if unit_declared else None,
        "role": tf.header.get("role"),
        "thickness_mm": _thickness_mm(tf.header.get("thickness")),
    }


def _as_time(values: np.ndarray) -> dict:
    """What reading a column as time would do to it, so the Load step can say so: a column
    that decreases throughout is read in reverse order, repeated values keep the first. A column
    that changes direction or holds nan is refused once it is chosen as time."""
    steps = np.diff(values)
    decreasing = bool(np.any(steps < 0) and not np.any(steps > 0))
    return {"decreasing": decreasing, "repeats": int(np.count_nonzero(steps == 0))}


def _suggest_roles(tf: TraceFile) -> tuple[int, int]:
    """Time is the column named time, else the first. The signal is the next one."""
    names = [(c.name or "").lower() for c in tf.columns]
    time_col = names.index("time") if "time" in names else 0
    signal_col = next(c.index for c in tf.columns if c.index != time_col)
    return time_col, signal_col


def refuse_binary(head: bytes, name: str) -> None:
    """Refuse a binary file by its first HEAD bytes, before the rest of it is read.

    A NUL byte never occurs in text. Workbooks, HDF5 and most other binary formats have one
    within their first few bytes, so there is no list of formats to keep up to date. HDF5 is
    the one named, because it usually holds the single traces of a measurement and the step
    before phoeniks is to average them.
    """
    head = head[:HEAD]
    if head.startswith(HDF5_SIGNATURE):
        raise ValueError(f"{name} is an HDF5 file. phoeniks reads one averaged trace per file, "
                         "as text in columns. Average the single traces first, for example "
                         "with flamingo or Correct@TDS, and save the averaged trace as a "
                         ".csv or .txt file")
    if b"\x00" in head:
        raise ValueError(f"binary file detected ({name}), not text. Provide a UTF-8 text file "
                         "in columns, such as .csv or .txt: save it as CSV UTF-8 from the "
                         "program that wrote it, or copy the time and amplitude columns and "
                         "paste them here")


def _decode(raw: bytes, name: str) -> str:
    """The file's text, or a refusal that says what the file is and what to do instead."""
    refuse_binary(raw, name)
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        line = raw[:exc.start].count(b"\n") + 1
        raise ValueError(f"{name}, line {line}: a character that is not UTF-8, so either a "
                         "binary file or text saved with a regional encoding by an older "
                         "program. Provide a UTF-8 text file in columns: save it again as CSV "
                         "UTF-8, or copy the time and amplitude columns and paste them here") from None


def _side_by_side(time_text: str, signal_text: str) -> str:
    """Two pasted columns as one tab-separated text, refused unless the rows match."""
    def rows(text: str) -> list[str]:
        return [line.strip() for line in text.splitlines()
                if line.strip() and not line.strip().startswith("#")]

    times, signals = rows(time_text), rows(signal_text)
    if not times or not signals:
        raise ValueError("paste both columns, time and amplitude")
    if len(times) != len(signals):
        raise ValueError(f"the time column has {len(times)} rows and the amplitude column "
                         f"{len(signals)}, they have to match")
    return "\n".join(f"{a}\t{b}" for a, b in zip(times, signals, strict=True))


def _with_decimal_commas(text: str, name: str) -> TraceFile | None:
    """The file read with its decimal commas as points, or None if that is not what it has.

    Only the data lines change. The header keeps its commas, since "# columns = time (ps),
    amplitude" separates names with one. A comma that is not between two digits means the
    commas are separators after all, and nothing is converted.
    """
    lines = text.removeprefix("\ufeff").splitlines()
    data = [line for line in lines if line.strip() and not line.lstrip().startswith("#")]
    commas = sum(line.count(",") for line in data)
    between_digits = sum(len(_DECIMAL_COMMA.findall(line)) for line in data)
    if commas == 0 or commas != between_digits:
        return None
    fixed = "\n".join(line if not line.strip() or line.lstrip().startswith("#")
                      else _DECIMAL_COMMA.sub(".", line) for line in lines)
    try:
        tf = loads(fixed, name)
    except ValueError:
        return None
    # The checksum stays that of what was read, not of the converted text
    return dataclasses.replace(tf, sha256=hashlib.sha256(text.encode("utf-8")).hexdigest())


def _thickness_mm(stated: str | None) -> float | None:
    if stated is None:
        return None
    try:
        return length(stated) * 1e3
    except ValueError:
        return None


def _finite(value: float) -> float | None:
    return float(value) if np.isfinite(value) else None
