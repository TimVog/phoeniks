"""A known material's n and k per frequency, from the user's own file or from a phoeniks file.

read_material reads a file the user brings, from a paper for example, with checks: which column
holds what and in which unit is given, never guessed. write_material writes its translation in
phoeniks's format, and its header says where it came from and how it was read. The user's file
itself stays untouched. load_material reads a phoeniks file, a translation or a result, as a
Material carrying the file's checksum, the form a Layer takes and a result can name.
"""
import csv
import logging
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
from scipy.constants import c

from .._warn import warn
from ..types import Material
from ..utils.provenance import provenance
from ..utils.validation import valued_span
from .result_header import FORMAT, check, check_entry
from .text import loads, read

logger = logging.getLogger(__name__)

# The frequency column's unit, to Hz. Wavenumber in 1/cm counts as a frequency: f = 100 c * value.
FREQUENCY_UNITS = {"Hz": 1.0, "GHz": 1e9, "THz": 1e12, "1/cm": 100 * c}
# What the absorption column holds: k, or the power absorption coefficient alpha, to 1/m
ABSORPTION = {"k": None, "alpha (1/cm)": 100.0, "alpha (1/m)": 1.0}


def read_material(path: str | Path, *, frequency_column: int, frequency_unit: str,
                  n_column: int, absorption_column: int, absorption: str) -> Material:
    """Read the user's own file of a material's n and absorption per frequency.

    Columns are counted from 1, as a spreadsheet counts them. frequency_unit is one of Hz, GHz,
    THz or 1/cm (wavenumber). absorption says what its column holds: "k", "alpha (1/cm)" or
    "alpha (1/m)", the power absorption coefficient, turned into k = alpha c / (4 pi f).

    Refused: fewer than two rows, a value that is not a finite number (named by its row), a
    frequency that is not above 0, n not above 0, frequencies that neither increase nor decrease
    throughout or repeat. A file running backwards, as FT-IR exports in wavenumber often do, is
    reversed, and that is said. A negative absorption, measured data dipping below 0 within
    the noise, is a warning.
    """
    if frequency_unit not in FREQUENCY_UNITS:
        raise ValueError(f"frequency_unit {frequency_unit!r} is not one of {', '.join(FREQUENCY_UNITS)}")
    if absorption not in ABSORPTION:
        raise ValueError(f"absorption {absorption!r} is not one of {', '.join(ABSORPTION)}")
    chosen = {"frequency": frequency_column, "n": n_column, "absorption": absorption_column}
    if len(set(chosen.values())) < 3:
        raise ValueError("the frequency, n and absorption have to be read from three different "
                         "columns, two are the same column")
    table = read(path)
    columns = {}
    for what, number in chosen.items():
        if not 1 <= number <= len(table.columns):
            raise ValueError(f"{table.name}: no column {number} for the {what}, the file has "
                             f"{len(table.columns)} (counted from 1)")
        columns[what] = np.asarray(table.columns[number - 1].values, dtype=float)
    value, n, absorbed = columns["frequency"], columns["n"], columns["absorption"]
    if len(value) < 2:
        raise ValueError(f"{table.name}: a material per frequency needs at least two rows")
    for what, values in columns.items():
        bad = np.flatnonzero(~np.isfinite(values))
        if bad.size:
            raise ValueError(f"{table.name}: the {what} in row {bad[0] + 1} of the data is not a "
                             "finite number")
    if np.any(value <= 0):
        raise ValueError(f"{table.name}: a frequency has to be above 0, row "
                         f"{np.flatnonzero(value <= 0)[0] + 1} of the data is not")
    steps = np.diff(value)
    if np.all(steps < 0):
        logger.info(f"{table.name}: the frequency runs backwards, the rows are read reversed")
        value, n, absorbed = value[::-1], n[::-1], absorbed[::-1]
    elif not np.all(steps > 0):
        raise ValueError(f"{table.name}: the frequency has to increase or decrease from row to "
                         "row, without repeating")
    if np.any(n <= 0):
        raise ValueError(f"{table.name}: n has to be above 0")
    if np.any(absorbed < 0):
        warn(logger, f"{table.name}: the absorption is negative in {np.count_nonzero(absorbed < 0)} "
                       f"of {len(absorbed)} rows, down to {absorbed.min()!r}")
    frequency = value * FREQUENCY_UNITS[frequency_unit]
    per_m = ABSORPTION[absorption]
    k = absorbed if per_m is None else absorbed * per_m * c / (4 * np.pi * frequency)
    source = {"source_file": table.name, "source_sha256": table.sha256,
              "source_frequency_column": str(frequency_column),
              "source_frequency_unit": frequency_unit,
              "source_n_column": str(n_column),
              "source_absorption_column": str(absorption_column),
              "source_absorption": absorption}
    return Material(frequency=frequency, n=n, k=k, source=source)


def write_material(path: str | Path, material_name: str, material: Material) -> Path:
    """Write a material in phoeniks's format: frequency (THz), n and k, its header saying where
    it came from and how it was read. material.source["source_file"] is the path the session
    keeps the user's file at, such as raw/window.csv."""
    material_name = material_name.strip()
    if not material_name:
        raise ValueError("the material needs a name")
    prov = provenance()
    head = {"format": str(FORMAT), "material": material_name, "engine": prov["summary"],
            "created": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "dependencies": ", ".join(f"{name} {version}"
                                      for name, version in prov["dependencies"].items())}
    entries = head | material.source | {"columns": "frequency (THz), n, k"}
    for key, value in entries.items():
        problems = check_entry(key, value)
        if problems:
            raise ValueError(problems[0])
    lines = [f"{key} = {value}" for key, value in entries.items()]
    problems = check("\n".join(f"# {line}" for line in lines), known_only=True)
    if problems:
        raise ValueError("the header does not follow the result file format: " + "; ".join(problems))
    with open(path, "w", encoding="utf-8", newline="") as handle:
        for line in lines:
            handle.write(f"# {line}\n")
        writer = csv.writer(handle, lineterminator="\n")
        for f, n, k in zip(material.frequency / 1e12, material.n, material.k, strict=True):
            writer.writerow([repr(float(f)), repr(float(n)), repr(float(k))])
    return Path(path)


def load_material(path: str | Path, member: str | None = None) -> Material:
    """A known material from a phoeniks file: a material's translation, or a result with an
    alpha or k column. It carries the file's name and the checksum of its bytes, which a result
    computed with it names.

    path is the file, or a session zip with member the file's path inside the session folder,
    such as "runs/run-001/fused silica.csv".

    Rows without a value at either end, outside a result's band, are left out, so the material
    is known over a narrower range. A row without a value between rows with one is refused:
    bridging it would make up values the file does not hold."""
    if member is not None:
        with zipfile.ZipFile(path) as archive:
            # The session zip holds one folder, the session folder, and the member inside it
            found = [name for name in archive.namelist() if name.split("/", 1)[-1] == member]
            if len(found) != 1:
                raise ValueError(f"{Path(path).name} holds no {member} in its session folder")
            return load_material_bytes(archive.read(found[0]), member)
    return _material(read(path))


def load_material_bytes(content: bytes, name: str) -> Material:
    """load_material for a file's bytes in memory, named name."""
    return _material(loads(content.decode("utf-8"), name))


def _material(table) -> Material:
    by_name = {column.name: column for column in table.columns}
    if "frequency" not in by_name or by_name["frequency"].unit != "THz" or "n" not in by_name:
        raise ValueError(f"{table.name}: not a phoeniks file, its columns are not frequency (THz), n, ...")
    frequency = np.asarray(by_name["frequency"].values, dtype=float) * 1e12
    n = np.asarray(by_name["n"].values, dtype=float)
    if "k" in by_name:
        k = np.asarray(by_name["k"].values, dtype=float)
    elif "alpha" in by_name and by_name["alpha"].unit == "1/cm":
        k = np.asarray(by_name["alpha"].values, dtype=float) * 100 * c / (4 * np.pi * frequency)
    else:
        raise ValueError(f"{table.name}: neither a k column nor an alpha (1/cm) column")
    keep = valued_span(frequency, n, k, table.name)
    return Material(frequency=frequency[keep], n=n[keep], k=k[keep], file=table.name,
                    sha256=table.sha256, data=table.data)
