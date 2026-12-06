"""Read time traces from text files in columns, strictly and without guessing.

The reader behind every way into phoeniks that starts from a file, the GUI included, so a
script reads a file exactly as the screen did. It is strict on purpose: anything it cannot
read unambiguously is refused with the line that caused it, and being lenient (a unit
suggested from the numbers) is the job of whatever sits in front of it.

A file is optional "#" header lines, optional non-numeric lines such as a column-name row,
then a block of numbers:

    # material = COC
    # role = reference
    # columns = time (s), amplitude (a.u.)
    -7.48945303298659e-11,-2.393401668385997e-07
    ...

Rules:

- Files are UTF-8. A byte-order mark at the start is ignored.
- The decimal is a point. Numbers written with a decimal comma, as a German spreadsheet saves
  them, are read with the comma as a point, but only when no comma can be a separator: the
  data does not read as it stands, and every comma in it sits between two digits. The
  checksum stays that of the text as it was, decimal_comma says so, and a warning is logged:
  a thousands separator, as in "1,000", meets the same rule. Commas that could be either are
  refused.
- nan, in any case, is read as a missing value. A time column cannot hold one.
- The time column runs one way. One that decreases throughout, as from a scan run backwards,
  is read in reverse order, and repeated times keep their first row, both with a warning.
  One that changes direction is refused.
- The separator is found, not configured: comma, semicolon, tab or whitespace, whichever
  splits every data line into the same number (at least 2) of numbers. Mixed separators
  are refused, including a numeric line before the data that would otherwise be skipped.
- Lines of the form "# key = value" are kept verbatim as hints. Only the columns key
  is interpreted.
- Units stand in round brackets, as in "time (ps)". Square brackets are read too.
- The time unit is never guessed. It comes from the column's unit or is passed explicitly.
"""

import hashlib
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .._warn import warn
from .time_axis import ordered

logger = logging.getLogger(__name__)

# Seconds per unit. THz traces are recorded in fs to ns; anything else is a mistake.
TIME_UNITS = {"fs": 1e-15, "ps": 1e-12, "ns": 1e-9, "s": 1.0}

# Meters per unit, for a length stated in a header such as "thickness = 1.518 mm". The micro
# sign (U+00B5) and the Greek mu (U+03BC) look alike and are both typed, "um" is the ASCII form.
LENGTH_UNITS = {"m": 1.0, "cm": 1e-2, "mm": 1e-3,
                "um": 1e-6, "\u00b5m": 1e-6, "\u03bcm": 1e-6}

# Candidate separators, in the order a tie is reported. None means any run of whitespace.
_SEPARATORS = {",": "comma", ";": "semicolon", "\t": "tab", None: "whitespace"}

# nan marks a value that has none, in any case (numpy writes nan, MATLAB NaN). An empty field
# stays refused: it could as well be a missing column.
_NUMBER = re.compile(r"[+-]?([0-9]+\.?[0-9]*|\.[0-9]+)([eE][+-]?[0-9]+)?|(?i:nan)")
_DECIMAL_COMMA = re.compile(r"[+-]?[0-9]+,[0-9]+([eE][+-]?[0-9]+)?")
# A comma between two digits, the only place a decimal comma can be.
_COMMA_BETWEEN_DIGITS = re.compile(r"(?<=[0-9]),(?=[0-9])")
_KEY_VALUE = re.compile(r"#\s*([A-Za-z_][\w-]*)\s*=\s*(.*?)\s*$")
# A name, then a unit in matching round or square brackets: "time (ps)", "z [mm]".
_NAME_UNIT = re.compile(r"(?P<name>.*?)\s*(?:\(\s*(?P<round>[^()\[\]]*?)\s*\)"
                        r"|\[\s*(?P<square>[^()\[\]]*?)\s*\])\s*")


@dataclass(frozen=True)
class TraceOrigin:
    """Where a trace came from: the file, its bytes as read, and how it was read. Carried with the
    trace into load(), so a saved result names the file it was computed from, and holds it."""
    file: str
    data: bytes = field(repr=False)
    sha256: str
    time_column: int  # counted from 1
    amplitude_column: int  # counted from 1
    time_unit: str
    time_unit_source: str  # "file" when the file states it, "user" when it was passed
    material: str | None = None  # what the file's "# material = ..." line names, if it has one


class Trace(tuple):
    """A trace as (time in s, signal), which unpacks like a pair. One taken from a file with
    TraceFile.trace() also carries its origin, None for one built from arrays."""

    def __new__(cls, time, signal, origin: TraceOrigin | None = None):
        trace = super().__new__(cls, (time, signal))
        trace.origin = origin
        return trace

    def __reduce__(self):
        # Pickled whole, as the GUI hands traces to its worker processes
        return (Trace, (self[0], self[1], self.origin))


@dataclass
class Column:
    """One column: its name and unit when the file declares them, and the values."""
    index: int
    name: str | None
    unit: str | None
    values: np.ndarray = field(repr=False)


@dataclass
class TraceFile:
    """What a text file holds, as read. Use trace() to get a time axis in seconds.

    Attributes
    ----------
    name : str
        File name, or the name given to loads().
    header : dict
        The "# key = value" lines, values verbatim.
    comments : tuple of str
        The other "#" lines, without the "#".
    skipped : tuple of str
        Non-numeric lines before the numbers, e.g. a column-name row.
    separator : str
        The separator found: "comma", "semicolon", "tab" or "whitespace".
    columns : tuple of Column
    sha256 : str
        Checksum of the file's bytes (read) or of the UTF-8 text (loads).
    data : bytes
        Those bytes, which a saved result keeps in raw/.
    decimal_comma : bool
        True when the numbers were written with a decimal comma and read with a point.
    """
    name: str
    header: dict[str, str]
    comments: tuple[str, ...]
    skipped: tuple[str, ...]
    separator: str
    columns: tuple[Column, ...]
    sha256: str
    decimal_comma: bool = False
    data: bytes = field(default=b"", repr=False)

    def column(self, key: int | str) -> Column:
        """A column by 0-based position or by declared name."""
        if isinstance(key, int):
            if not 0 <= key < len(self.columns):
                raise ValueError(f"{self.name}: no column {key}, "
                                 f"the file has {len(self.columns)} (counted from 0)")
            return self.columns[key]
        matches = [c for c in self.columns if c.name == key]
        if not matches:
            names = [c.name for c in self.columns if c.name]
            raise ValueError(f"{self.name}: no column named {key!r}, "
                             f"declared names are {names or 'none'}")
        if len(matches) > 1:
            raise ValueError(f"{self.name}: column name {key!r} appears more than once")
        return matches[0]

    def trace(self, time: int | str = 0, signal: int | str = 1,
              time_unit: str | None = None) -> Trace:
        """Time axis in seconds and the signal, ready for phoeniks.load(), with the file it came
        from and how it was read.

        Parameters
        ----------
        time, signal : int or str
            Column by 0-based position or by declared name.
        time_unit : str, optional
            One of fs, ps, ns, s. Overrides the unit the file declares. Required when the
            file declares none: the unit is never guessed from the numbers.
        """
        t_col, s_col = self.column(time), self.column(signal)
        if t_col.index == s_col.index:
            raise ValueError(f"{self.name}: time and signal are the same column")
        unit = time_unit if time_unit is not None else t_col.unit
        if unit is None:
            raise ValueError(f"{self.name}: the unit of the time column is not declared. "
                             f"Pass time_unit= (one of {', '.join(TIME_UNITS)}) or declare it, "
                             f"e.g. '# columns = time (ps), amplitude'")
        if unit not in TIME_UNITS:
            raise ValueError(f"{self.name}: time unit {unit!r} is not one of "
                             f"{', '.join(TIME_UNITS)}")
        t = t_col.values * TIME_UNITS[unit]
        t, s = ordered(t, s_col.values, f"{self.name}: the time column", "data row", 1)
        origin = TraceOrigin(file=self.name, data=self.data, sha256=self.sha256,
                             time_column=t_col.index + 1, amplitude_column=s_col.index + 1,
                             time_unit=unit, time_unit_source="file" if t_col.unit == unit else "user",
                             material=(self.header.get("material") or "").strip() or None)
        return Trace(t, s, origin)


def read(path: str | Path) -> TraceFile:
    """Read a text file in columns. See the module docstring for the rules."""
    path = Path(path)
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"{path.name}: not UTF-8 text (byte {raw[exc.start]:#04x} at position "
                         f"{exc.start}). Save the file as UTF-8") from None
    return _parse(text, path.name, raw)


def loads(text: str, name: str = "text") -> TraceFile:
    """Read columns from a string, e.g. pasted text. Same rules as read()."""
    return _parse(text, name, text.encode("utf-8"))


def input_keys(role: str, trace_file: TraceFile, time: int | str = 0, signal: int | str = 1,
               time_unit: str | None = None, file: str | None = None) -> dict[str, str]:
    """What a result file says about one input, for THzData._to_csv(header_extra=...).

    role is "reference" or "sample", time, signal and time_unit as for TraceFile.trace(). file is
    where the input is kept, from the session folder, by default its own name. Without these keys
    a header cannot say how the input was read, and the result cannot be derived again from it.
    """
    t_col, s_col = trace_file.column(time), trace_file.column(signal)
    unit = time_unit if time_unit is not None else t_col.unit
    if unit not in TIME_UNITS:
        raise ValueError(f"{trace_file.name}: time unit {unit!r} is not one of {', '.join(TIME_UNITS)}")
    return {
        f"{role}_file": trace_file.name if file is None else file,
        f"{role}_sha256": trace_file.sha256,
        # Counted from 1, as people count columns. The names stand in the file itself.
        f"{role}_time_column": str(t_col.index + 1),
        f"{role}_amplitude_column": str(s_col.index + 1),
        f"{role}_time_unit": unit,
        f"{role}_time_unit_source": "file" if t_col.unit == unit else "user",
    }


def length(text: str) -> float:
    """A length written as a number and a unit, such as "1.518 mm", in meters.

    The unit is required and never guessed. Units are those of LENGTH_UNITS.
    """
    number, _, unit = text.strip().partition(" ")
    unit = unit.strip()
    if not _NUMBER.fullmatch(number) or number.lower() == "nan":
        raise ValueError(f"{text!r} is not a length: expected a number and a unit, "
                         f"such as 1.518 mm")
    if unit not in LENGTH_UNITS:
        raise ValueError(f"{text!r}: length unit {unit!r} is not one of "
                         f"{', '.join(LENGTH_UNITS)}")
    return float(number) * LENGTH_UNITS[unit]


def _parse(text: str, name: str, raw: bytes) -> TraceFile:
    # A byte-order mark, which some Windows programs write, would otherwise glue itself to
    # the first line and turn a header or the first data row into a skipped line.
    lines = text.removeprefix("\ufeff").splitlines()
    header: dict[str, str] = {}
    comments: list[str] = []
    body: list[tuple[int, str]] = []  # (1-based line number, stripped text)
    for number, line in enumerate(lines, start=1):
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("#"):
            match = _KEY_VALUE.match(stripped)
            if match:
                header[match.group(1)] = match.group(2)
            else:
                comments.append(stripped[1:].strip())
            continue
        body.append((number, stripped))
    if not body:
        raise ValueError(f"{name}: no data lines")

    readings, failures = _readings(body, name)
    decimal_comma = False
    if not readings:
        converted = _with_points(body)
        if converted is not None:
            readings, _ = _readings(converted, name)
            # A converted line has to end up in the data. "1.0,2.0" turned into "1.0.2.0"
            # would otherwise be skipped like a column-name row, and its numbers lost.
            if readings and any("," in line for _, line in body[:next(iter(readings.values()))[0]]):
                readings = {}
        if not readings:
            raise _best_refusal(body, failures, name)
        body, decimal_comma = converted, True
        # A thousands separator meets the same rule, "1,000" then reads as 1.0, so it is said
        warn(logger, f"{name}: the numbers are read with their decimal commas as points")

    # At most one reading survives: a token that is a number contains no separator, so a
    # line reads as numbers under one separator only. Tab-separated numbers are the one
    # exception, readable as tab and as whitespace alike, and those two readings agree.
    sep = next(iter(readings))
    start, values = readings[sep]

    skipped = tuple(text_ for _, text_ in body[:start])
    names = _column_names(header, skipped, sep, values.shape[1], name)
    columns = tuple(Column(i, n, u, values[:, i].copy()) for i, (n, u) in enumerate(names))
    return TraceFile(name, header, tuple(comments), skipped, _SEPARATORS[sep], columns,
                     hashlib.sha256(raw).hexdigest(), decimal_comma, raw)


def _readings(body: list[tuple[int, str]], name: str) -> tuple[dict, list[ValueError]]:
    """The data block under each separator that reads it, and why the others failed."""
    readings, failures = {}, []
    for sep in _SEPARATORS:
        try:
            block = _read_block(body, sep, name)
        except ValueError as exc:
            failures.append(exc)
            continue
        if block is not None:
            readings[sep] = block
    return readings, failures


def _with_points(body: list[tuple[int, str]]) -> list[tuple[int, str]] | None:
    """The lines with their decimal commas as points, or None where a comma could separate.

    Only lines outside the header reach here, so "# columns = time (ps), amplitude" keeps
    its comma. A single comma that is not between two digits, in a column-name row as
    well, means the commas are separators after all, and nothing is converted.
    """
    commas = sum(line.count(",") for _, line in body)
    between_digits = sum(len(_COMMA_BETWEEN_DIGITS.findall(line)) for _, line in body)
    if commas == 0 or commas != between_digits:
        return None
    return [(number, _COMMA_BETWEEN_DIGITS.sub(".", line)) for number, line in body]


def _split(line: str, sep: str | None) -> list[str]:
    return [token.strip() for token in (line.split(sep) if sep else line.split())]


def _numeric(tokens: list[str]) -> bool:
    return len(tokens) >= 2 and all(_NUMBER.fullmatch(t) for t in tokens)


def _read_block(body: list[tuple[int, str]], sep: str | None,
                name: str) -> tuple[int, np.ndarray] | None:
    """Index of the first data line in body and the numbers.

    None when no line reads as numbers with this separator, ValueError when the data
    starts but breaks further down.
    """
    start = next((i for i, (_, line) in enumerate(body) if _numeric(_split(line, sep))), None)
    if start is None:
        return None
    # A line skipped before the data that is itself numbers would be data lost silently.
    for number, line in body[:start]:
        other = next((s for s in _SEPARATORS if _numeric(_split(line, s))), False)
        if other is not False:
            raise ValueError(f"{name}, line {number}: reads as numbers split by "
                             f"{_SEPARATORS[other]}, but the data below is split by "
                             f"{_SEPARATORS[sep]}. Use one separator throughout")
    width = len(_split(body[start][1], sep))
    rows = []
    for number, line in body[start:]:
        tokens = _split(line, sep)
        if len(tokens) != width:
            raise ValueError(f"{name}, line {number}: {len(tokens)} fields where the data "
                             f"started with {width} ({_SEPARATORS[sep]} separated)")
        if not all(_NUMBER.fullmatch(t) for t in tokens):
            bad = next(t for t in tokens if not _NUMBER.fullmatch(t))
            raise ValueError(f"{name}, line {number}: {bad!r} is not a number")
        rows.append([float(t) for t in tokens])
    return start, np.array(rows)


def _best_refusal(body, failures, name) -> ValueError:
    """The most useful reason why no separator worked."""
    for _, line in body[:50]:
        for sep in (";", "\t", None):
            comma = next((t for t in _split(line, sep) if _DECIMAL_COMMA.fullmatch(t)), None)
            if comma is not None:
                return ValueError(f"{name}: the commas could be decimal commas (e.g. {comma!r}) "
                                  f"or separators, and neither reading fits every line. Use one "
                                  f"decimal sign and one separator throughout")
    # A separator that found the start of the data failed inside it, at a line worth naming.
    if failures:
        return failures[0]
    return ValueError(f"{name}: no line reads as numbers in two or more columns")


def _column_names(header, skipped, sep, width, name) -> list[tuple[str | None, str | None]]:
    """Names and units from "# columns = ...", else from a column-name row, else none."""
    if "columns" in header:
        entries = [e.strip() for e in header["columns"].split(",")]
        if len(entries) != width:
            raise ValueError(f"{name}: '# columns' names {len(entries)} columns, "
                             f"the data has {width}")
        return [_name_unit(e) for e in entries]
    if skipped:
        tokens = _split(skipped[-1], sep)
        if len(tokens) == width:
            return [_name_unit(t) for t in tokens]
    return [(None, None)] * width


def _name_unit(entry: str) -> tuple[str | None, str | None]:
    match = _NAME_UNIT.fullmatch(entry)
    if match is None:
        return (entry or None), None
    return (match["name"] or None), (match["round"] or match["square"] or None)
