"""The header of a result file: which keys it holds, and a check that it follows the format.

A result file holds n and alpha (or k) of one material, frequency by frequency, below "# key =
value" lines that record how they were computed. The format is described in the manual's page
on the result file. In short:

- format = 1 comes first, material = <name> second: the material the columns belong to.
- Every result is one transfer function, the sample's spectrum over the reference's, and the
  keys of each input start with its role, reference_ or sample_.
- What the beam passed through in each measurement is a stack of layers in beam order,
  <role>_layerK_material and <role>_layerK_thickness, K counted from 1 because the model counts
  the ambient medium as layer 0. A role without layer keys had only the ambient medium in the
  beam.
- Every layer's material is the file's material or a known material, known_materialJ = <name>
  with either a file (_file, _sha256) or constant n and k (_n, _k). ambient names the ambient
  medium, a known material.

Core keys define the format and keep their meaning for as long as format stays 1. A key that
changes the meaning of the numbers, such as an angle of incidence, raises the format. Record
keys hold the settings of the computation; a later phoeniks may add or drop them without a new
format, and a reader skips record keys it does not know. Notes, note_<name>, are the words of
the person who wrote the file: phoeniks writes them last and never reads them.

Every value is one line of text that reads as it is: no line break of any kind, no control
character, no mark that turns the direction text is shown in, no zero-width space, no space at
either end, at most MAX_VALUE characters.
"""

import math
import re
import unicodedata

import numpy as np

from .text import LENGTH_UNITS, TIME_UNITS

FORMAT = 1

ROLES = ("reference", "sample")

# Where a value came from: typed or chosen in the GUI, read from an input file's header,
# computed by phoeniks, or phoeniks's own default.
SOURCES = ("user", "file", "algorithm", "default")

# The core keys, as patterns. Every key of format 1 that a reader may rely on is listed here.
CORE = tuple(re.compile(pattern) for pattern in (
    r"format",
    r"material",
    r"engine",
    r"created",
    r"dependencies",
    r"(reference|sample)_(file|sha256|time_column|amplitude_column|time_unit"
    r"|time_unit_source|time_offset|time_offset_source)",
    r"(reference|sample)_layer[1-9][0-9]*_(material|thickness|thickness_source|thickness_method"
    r"|thickness_file|thickness_sha256)",
    r"known_material[1-9][0-9]*",
    r"known_material[1-9][0-9]*_(file|sha256|n|k)",
    r"ambient",
    r"columns",
    # A material translated from the user's own file: where it came from and how it was read
    r"source_(file|sha256|frequency_column|frequency_unit|n_column|absorption_column|absorption)",
))

SOURCE_KEYS = ("source_file", "source_sha256", "source_frequency_column", "source_frequency_unit",
               "source_n_column", "source_absorption_column", "source_absorption")

# A key: lowercase letters, digits and _, as every key phoeniks writes
KEY = re.compile(r"[a-z][a-z0-9_]*")
# A note: free text by the person who wrote the file, which phoeniks never reads
NOTE = re.compile(r"note_[a-z0-9_]+")
# The longest value. Enough for a sentence, and a header stays readable.
MAX_VALUE = 1000
# Every character at which str.splitlines ends a line, so at which a reader can
_LINE_BREAKS = frozenset("\n\r\v\f\x1c\x1d\x1e\x85\u2028\u2029")
# Marks that turn the direction text is shown in, so a value would read other than it is
_BIDI = frozenset("\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")
# Characters that show as nothing, so two values could look alike and differ. The joiners
# U+200C and U+200D stay allowed: Persian and Indic text and emoji need them.
_INVISIBLE = frozenset("\u200b\u2060\ufeff")

# The record keys phoeniks writes today: the settings of the computation, in the order of the
# pipeline. A result file holds every one that applies, also at its default, so that the header
# and the raw files re-derive the result.
RECORD = (
    "interface",
    "time_cut_reference", "time_cut_sample",
    "max_frequency",
    "echo_n_range", "max_echoes", "echo_main_pulse_half_width",
    "window_start", "window_end", "window_source", "window_rolloff",
    "fft_length", "noise_from", "noise_from_source", "freq_min", "band",
    "start_thickness", "start_phase_range", "start_filter_n",
    "error_function", "optimizer", "n_bounds", "k_bounds", "freq_step",
    "model_echoes", "model_paths", "model_reference_paths", "path_amplitude_cutoff",
    "path_amplitude_frequency", "path_time_cutoff",
    "frequency_grid", "frequency_grid_spacing", "frequency_grid_step",
    "alpha",
)

_KEY_VALUE = re.compile(r"#\s*([A-Za-z_][\w-]*)\s*=\s*(.*?)\s*$")
_LAYER = re.compile(r"(reference|sample)_layer([1-9][0-9]*)_(\w+)")
_KNOWN = re.compile(r"known_material([1-9][0-9]*)(?:_(\w+))?")
_NUMBER = re.compile(r"[+-]?([0-9]+\.?[0-9]*|\.[0-9]+)([eE][+-]?[0-9]+)?|[+-]?inf")
_SHA256 = re.compile(r"[0-9a-f]{64}")


def is_core(key: str) -> bool:
    """Whether the key belongs to the format itself."""
    return any(pattern.fullmatch(key) for pattern in CORE)


# What a number written with one of these units is multiplied by to read back in SI units. A
# reader multiplies: dividing by 1000 instead of multiplying by 1e-3 reads some values one bit off.
UNIT_FACTORS = {"s": 1.0, "mm": 1e-3, "THz": 1e12, "GHz": 1e9}


def _decimals(value: float, unit: str):
    """value in unit, as decimals from the shortest to the longest repr gives, each written as
    Python writes the float it reads as."""
    quotient = float(value) / UNIT_FACTORS[unit]
    for digits in range(1, 18):
        yield repr(float(f"{quotient:.{digits}g}"))
    yield repr(quotient)


def exact_number(value: float, unit: str) -> str | None:
    """The shortest number that, times the unit's factor, reads back to value to the last bit.
    None for the few values no number reaches: see writable()."""
    value = float(value)
    return next((text for text in _decimals(value, unit)
                 if float(text) * UNIT_FACTORS[unit] == value), None)


def writable(value: float, unit: str) -> float:
    """value, or where no number in unit reads back to it exactly, the nearest float that one
    does: a few units in the last place away. A quantity that enters the computation is moved
    there first, so that the header states exactly what was computed with."""
    value = float(value)
    if not math.isfinite(value) or exact_number(value, unit) is not None:
        return value
    up = down = value
    while True:
        up, down = math.nextafter(up, math.inf), math.nextafter(down, -math.inf)
        for candidate in (up, down):
            if exact_number(candidate, unit) is not None:
                return candidate


def exact(value: float, unit: str) -> str:
    """value as number and unit that read back to it to the last bit. value has to be writable."""
    number = exact_number(value, unit)
    if number is None:
        raise ValueError(f"{value!r} has no exact number in {unit}, pass it through writable()")
    return f"{number} {unit}"


def shortest(value: float, unit: str) -> str:
    """value for reading only: the shortest number that reads back exactly where one does."""
    return f"{exact_number(value, unit) or repr(float(value) / UNIT_FACTORS[unit])} {unit}"


def selecting(value: float, grid: np.ndarray, unit: str, side: str) -> str:
    """A bound on the frequency grid, written as the shortest number that selects the same grid
    points: side "low" for a bound the selected points lie at or above, "high" at or below.

    The number need not be the bound's float. It lies between the outermost point selected and
    its neighbor outside, so a reader taking every grid point from low to high takes the same
    ones. A bound typed as a short number comes back as that number, or as a shorter one that
    selects the same points: 2.0004 THz can come back as 2.0 THz.
    """
    value = float(value)
    if side == "low":
        inside, outside = grid[grid >= value], grid[grid < value]
        edge = float(inside[0]) if inside.size else value
        beyond = float(outside[-1]) if outside.size else -math.inf
        within = lambda f: beyond < f <= edge  # noqa: E731
    else:
        inside, outside = grid[grid <= value], grid[grid > value]
        edge = float(inside[-1]) if inside.size else value
        beyond = float(outside[0]) if outside.size else math.inf
        within = lambda f: edge <= f < beyond  # noqa: E731
    candidates = [*_decimals(value, unit), *_decimals(edge, unit)]
    text = min((t for t in candidates if within(float(t) * UNIT_FACTORS[unit])), key=len, default=None)
    return f"{text} {unit}" if text is not None else shortest(value, unit)


def selecting_span(low: float, high: float, grid: np.ndarray, unit: str) -> str:
    """A range on the frequency grid as "low to high unit", see selecting()."""
    return (f"{selecting(low, grid, unit, 'low').split(' ')[0]} to "
            f"{selecting(high, grid, unit, 'high')}")


def check_entry(key: str, value: str) -> list[str]:
    """What is wrong with one key = value line before it is written. Empty when nothing is.

    A writer calls it for every line: a value that breaks the line would put a line of its
    own choosing into the header, and a space at an end would not read back."""
    if not KEY.fullmatch(key):
        return [f"{key!r} is no key, a key is lowercase letters, digits and _"]
    if len(value) > MAX_VALUE:
        return [f"{key} is {len(value)} characters long, at most {MAX_VALUE}"]
    if any(ch in _LINE_BREAKS for ch in value):
        return [f"{key} breaks the line, a value is one line"]
    if any(unicodedata.category(ch) == "Cc" for ch in value):
        return [f"{key} holds a control character"]
    if any(ch in _BIDI for ch in value):
        return [f"{key} holds a mark that turns the direction text is shown in"]
    if any(ch in _INVISIBLE for ch in value):
        return [f"{key} holds a character that shows as nothing"]
    if value != value.strip():
        return [f"{key} starts or ends with a space, which a reader drops"]
    return []


def check(text: str, *, known_only: bool = False) -> list[str]:
    """What is wrong with a result file's header, one sentence per problem. Empty when it
    follows the format.

    text is the whole file or its header. known_only also refuses record keys that phoeniks
    does not write and _source values it does not write, which is how phoeniks's own tests make
    every new key and value a decision about the format. A reader leaves it off: it skips
    unknown record keys and takes any _source value.
    """
    problems: list[str] = []
    keys: dict[str, str] = {}
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("#"):
            continue
        match = _KEY_VALUE.match(stripped)
        if not match:
            continue
        key, value = match.group(1), match.group(2)
        if key in keys:
            problems.append(f"{key} appears twice")
        keys[key] = value
        problems += check_entry(key, value)

    order = list(keys)
    if order[:2] != ["format", "material"]:
        problems.append("the header has to start with format, then material")
    if keys.get("format") != str(FORMAT):
        problems.append(f"format is {keys.get('format')!r}, this check knows format {FORMAT}")
    if "source_file" in keys:
        return problems + _check_translation(keys, known_only)
    for key in ("material", "engine", "created", "columns", "ambient"):
        if not keys.get(key):
            problems.append(f"{key} is missing or empty")
    for key in keys:
        if key.startswith("note_"):
            if not keys[key]:
                problems.append(f"{key} is empty")
        elif not is_core(key) and known_only and key not in RECORD:
            problems.append(f"{key} is neither a core key nor a record key phoeniks writes")

    problems += _check_inputs(keys, known_only)
    layer_materials = _check_layers(keys, problems, known_only)
    known = _check_known(keys, problems)

    material = keys.get("material", "")
    if material and material in known.values():
        problems.append(f"{material} is the file's material and a known material at once")
    if material and material not in layer_materials.get("sample", set()):
        problems.append(f"the material {material} is in no layer of the sample")
    ambient = keys.get("ambient")
    if ambient and ambient not in known.values():
        problems.append(f"the ambient medium {ambient} is not a known material")
    for role, names in layer_materials.items():
        for name in sorted(names - set(known.values()) - {material}):
            problems.append(f"{role}: layer material {name} is neither the file's material "
                            "nor a known material")
    return problems


def _check_translation(keys: dict[str, str], known_only: bool) -> list[str]:
    """A material translated from the user's file: no measurements, no stacks, its source."""
    problems = []
    for key in ("material", "engine", "created", "columns"):
        if not keys.get(key):
            problems.append(f"{key} is missing or empty")
    for key in SOURCE_KEYS:
        if not keys.get(key):
            problems.append(f"{key} is missing or empty")
    for key in keys:
        if key.startswith(("reference_", "sample_", "known_material")) or key == "ambient":
            problems.append(f"{key} has no place in a material translated from a file")
        elif not is_core(key) and known_only and key not in RECORD:
            problems.append(f"{key} is neither a core key nor a record key phoeniks writes")
    if keys.get("source_file"):
        problems += _path("source_file", keys["source_file"])
    if keys.get("source_sha256") and not _SHA256.fullmatch(keys["source_sha256"]):
        problems.append("source_sha256 has to be the 64 hexadecimal digits of sha256")
    for key in ("source_frequency_column", "source_n_column", "source_absorption_column"):
        value = keys.get(key)
        if value and not (value.isdigit() and int(value) >= 1):
            problems.append(f"{key} is {value!r}, a column counted from 1")
    if keys.get("source_frequency_unit") not in (None, "", "Hz", "GHz", "THz", "1/cm"):
        problems.append(f"source_frequency_unit {keys['source_frequency_unit']!r} is not one of "
                        "Hz, GHz, THz, 1/cm")
    if keys.get("source_absorption") not in (None, "", "k", "alpha (1/cm)", "alpha (1/m)"):
        problems.append(f"source_absorption {keys['source_absorption']!r} is not one of k, "
                        "alpha (1/cm), alpha (1/m)")
    return problems


def _source(key: str, value: str | None, values: tuple[str, ...], known_only: bool) -> list[str]:
    """Where a value came from: present, and one phoeniks writes where known_only asks for it.
    The values of a _source key may grow within format 1, so a reader takes any other."""
    if not value:
        return [f"{key} is missing or empty"]
    if known_only and value not in values:
        return [f"{key} is {value!r}, phoeniks writes {', '.join(values)}"]
    return []


def _check_inputs(keys: dict[str, str], known_only: bool) -> list[str]:
    problems = []
    for role in ROLES:
        if f"{role}_file" in keys:
            problems += _path(f"{role}_file", keys[f"{role}_file"])
            if not _SHA256.fullmatch(keys.get(f"{role}_sha256", "")):
                problems.append(f"{role}_sha256 has to be the 64 hexadecimal digits of sha256")
        for column in ("time_column", "amplitude_column"):
            value = keys.get(f"{role}_{column}")
            if value is not None and not (value.isdigit() and int(value) >= 1):
                problems.append(f"{role}_{column} is {value!r}, a column counted from 1")
        unit = keys.get(f"{role}_time_unit")
        if unit is not None and unit not in TIME_UNITS:
            problems.append(f"{role}_time_unit {unit!r} is not one of {', '.join(TIME_UNITS)}")
        if f"{role}_time_unit_source" in keys:
            problems += _source(f"{role}_time_unit_source", keys[f"{role}_time_unit_source"],
                                ("user", "file"), known_only)
        # How far the input's time axis was shifted, 0 s unless a delay line moved between the
        # measurements. Always written, so a file says that nothing was moved.
        offset = keys.get(f"{role}_time_offset")
        if offset is None:
            problems.append(f"{role}_time_offset is missing")
        else:
            number, _, unit = offset.partition(" ")
            if not _NUMBER.fullmatch(number) or unit not in TIME_UNITS:
                problems.append(f"{role}_time_offset is {offset!r}, a number and one of "
                                f"{', '.join(TIME_UNITS)}")
            problems += _source(f"{role}_time_offset_source", keys.get(f"{role}_time_offset_source"),
                                ("user", "file", "default"), known_only)
    return problems


def _check_layers(keys: dict[str, str], problems: list[str],
                  known_only: bool) -> dict[str, set[str]]:
    """The material names of each role's layers, after checking the layer keys."""
    layers: dict[str, dict[int, dict[str, str]]] = {role: {} for role in ROLES}
    for key, value in keys.items():
        match = _LAYER.fullmatch(key)
        if match:
            role, number, field = match.group(1), int(match.group(2)), match.group(3)
            layers[role].setdefault(number, {})[field] = value

    materials: dict[str, set[str]] = {}
    for role, numbered in layers.items():
        if not numbered:
            continue
        if sorted(numbered) != list(range(1, len(numbered) + 1)):
            problems.append(f"{role}: layers are numbered {sorted(numbered)}, they have to run "
                            "from 1 without a gap")
        for number, fields in sorted(numbered.items()):
            name = f"{role}_layer{number}"
            if not fields.get("material"):
                problems.append(f"{name}_material is missing or empty")
            if "thickness" not in fields:
                problems.append(f"{name}_thickness is missing")
            else:
                problems += _length(f"{name}_thickness", fields["thickness"])
            source = fields.get("thickness_source")
            problems += _source(f"{name}_thickness_source", source, ("user", "file", "algorithm"),
                                known_only)
            if (source == "algorithm") != ("thickness_method" in fields):
                problems.append(f"{name}_thickness_method belongs to a thickness the algorithm "
                                "found, and only there")
            # A thickness found in another measurement, such as a cuvette's gap from the empty
            # cuvette: the result file whose header says how
            if "thickness_file" in fields or "thickness_sha256" in fields:
                if source != "algorithm":
                    problems.append(f"{name}_thickness_file belongs to a thickness the algorithm "
                                    "found, and only there")
                problems += _path(f"{name}_thickness_file", fields.get("thickness_file", ""))
                if not _SHA256.fullmatch(fields.get("thickness_sha256", "")):
                    problems.append(f"{name}_thickness_sha256 has to be the 64 hexadecimal digits "
                                    "of sha256")
        materials[role] = {fields["material"] for fields in numbered.values()
                           if fields.get("material")}
    return materials


def _check_known(keys: dict[str, str], problems: list[str]) -> dict[int, str]:
    """The known materials by number, after checking their keys."""
    known: dict[int, dict[str, str]] = {}
    for key, value in keys.items():
        match = _KNOWN.fullmatch(key)
        if match:
            known.setdefault(int(match.group(1)), {})[match.group(2) or "name"] = value
    if sorted(known) != list(range(1, len(known) + 1)):
        problems.append(f"known materials are numbered {sorted(known)}, they have to run from "
                        "1 without a gap")
    names: dict[int, str] = {}
    for number, fields in sorted(known.items()):
        name = f"known_material{number}"
        if not fields.get("name"):
            problems.append(f"{name} is missing or empty")
            continue
        if fields["name"] in names.values():
            problems.append(f"{fields['name']} is known twice")
        names[number] = fields["name"]
        from_file = "file" in fields or "sha256" in fields
        inline = "n" in fields or "k" in fields
        if from_file == inline:
            problems.append(f"{name} needs either _file and _sha256, or _n and _k")
        elif from_file:
            problems += _path(f"{name}_file", fields.get("file", ""))
            if not _SHA256.fullmatch(fields.get("sha256", "")):
                problems.append(f"{name}_sha256 has to be the 64 hexadecimal digits of sha256")
        else:
            for part in ("n", "k"):
                if not _NUMBER.fullmatch(fields.get(part, "")):
                    problems.append(f"{name}_{part} is {fields.get(part)!r}, a number written "
                                    "with a decimal point")
    return names


def _path(key: str, value: str) -> list[str]:
    """A path inside the session, from the session folder, written with forward slashes."""
    if not value:
        return [f"{key} is empty"]
    if value.startswith("/") or "\\" in value or ".." in value.split("/"):
        return [f"{key} is {value!r}, a path from the session folder with forward slashes"]
    return []


def _length(key: str, value: str) -> list[str]:
    number, _, unit = value.partition(" ")
    if not _NUMBER.fullmatch(number) or "," in number:
        return [f"{key} is {value!r}, a number with a decimal point, a space and a unit"]
    if unit not in LENGTH_UNITS:
        return [f"{key} has the unit {unit!r}, one of {', '.join(LENGTH_UNITS)}"]
    return []
