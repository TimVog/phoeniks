"""The result file format: what _to_csv writes follows it, and the check names every breach.

The stacks beyond the single slab are written by hand here. No code computes them yet, and the
examples hold the format to what such a file will look like.
"""

import sys
from pathlib import Path

import numpy as np
import pytest

from phoeniks.io.result_header import check
from phoeniks.types import Layer, LayerStack, Material

sys.path.insert(0, str(Path(__file__).parent))
from test_types import _make_full

SHA = "03b00a424dcd3920ea5d27ba915ffcdb7173dce5d7a0cc676ef8ab168da32a4f"

SLAB = f"""\
# format = 1
# material = COC
# engine = phoeniks 2026.12.1 (abc1234)
# created = 2026-12-01T20:00:00Z
# dependencies = python 3.12.11, numpy 2.3.0
# reference_file = raw/reference.csv
# reference_sha256 = {SHA}
# reference_time_column = 1
# reference_amplitude_column = 2
# reference_time_unit = s
# reference_time_unit_source = file
# reference_time_offset = 0.0 s
# reference_time_offset_source = default
# sample_file = raw/sample.csv
# sample_sha256 = {SHA}
# sample_time_column = 1
# sample_amplitude_column = 2
# sample_time_unit = ps
# sample_time_unit_source = user
# sample_time_offset = 0.0 s
# sample_time_offset_source = default
# sample_layer1_material = COC
# sample_layer1_thickness = 1.5177 mm
# sample_layer1_thickness_source = algorithm
# sample_layer1_thickness_method = quasi_space
# known_material1 = air
# known_material1_n = 1.00027
# known_material1_k = 0.0
# ambient = air
# columns = frequency (THz), n, alpha (1/cm)
0.5,1.527,0.3
"""

# The empty cuvette against air gives the window.
CUVETTE_WINDOW = f"""\
# format = 1
# material = quartz
# engine = phoeniks 2027.3.1 (abc1234)
# created = 2027-03-01T20:00:00Z
# reference_file = raw/air.csv
# reference_sha256 = {SHA}
# reference_time_offset = 0.0 s
# reference_time_offset_source = default
# sample_file = raw/empty.csv
# sample_sha256 = {SHA}
# sample_time_offset = 0.0 s
# sample_time_offset_source = default
# sample_layer1_material = quartz
# sample_layer1_thickness = 1.25 mm
# sample_layer1_thickness_source = user
# sample_layer2_material = air
# sample_layer2_thickness = 1.0 mm
# sample_layer2_thickness_source = user
# sample_layer3_material = quartz
# sample_layer3_thickness = 1.25 mm
# sample_layer3_thickness_source = user
# known_material1 = air
# known_material1_n = 1.00027
# known_material1_k = 0.0
# ambient = air
# columns = frequency (THz), n, alpha (1/cm)
"""

# The filled cuvette against the empty one gives the liquid, the window known from the run.
CUVETTE_LIQUID = f"""\
# format = 1
# material = ethanol
# engine = phoeniks 2027.3.1 (abc1234)
# created = 2027-03-01T20:00:00Z
# reference_file = raw/empty.csv
# reference_sha256 = {SHA}
# reference_time_offset = 0.0 s
# reference_time_offset_source = default
# reference_layer1_material = quartz
# reference_layer1_thickness = 1.25 mm
# reference_layer1_thickness_source = user
# reference_layer2_material = air
# reference_layer2_thickness = 1.0 mm
# reference_layer2_thickness_source = user
# reference_layer3_material = quartz
# reference_layer3_thickness = 1.25 mm
# reference_layer3_thickness_source = user
# sample_file = raw/filled.csv
# sample_sha256 = {SHA}
# sample_time_offset = 0.0 s
# sample_time_offset_source = default
# sample_layer1_material = quartz
# sample_layer1_thickness = 1.25 mm
# sample_layer1_thickness_source = user
# sample_layer2_material = ethanol
# sample_layer2_thickness = 1.0 mm
# sample_layer2_thickness_source = user
# sample_layer3_material = quartz
# sample_layer3_thickness = 1.25 mm
# sample_layer3_thickness_source = user
# known_material1 = quartz
# known_material1_file = runs/run-001/quartz.csv
# known_material1_sha256 = {SHA}
# known_material2 = air
# known_material2_n = 1.00027
# known_material2_k = 0.0
# ambient = air
# columns = frequency (THz), n, alpha (1/cm)
"""

# A film on a substrate against the bare substrate; the reference is padded with air.
THIN_FILM = f"""\
# format = 1
# material = polyimide
# engine = phoeniks 2027.3.1 (abc1234)
# created = 2027-03-01T20:00:00Z
# reference_file = raw/substrate.csv
# reference_sha256 = {SHA}
# reference_time_offset = 0.0 s
# reference_time_offset_source = default
# reference_layer1_material = silicon
# reference_layer1_thickness = 0.5 mm
# reference_layer1_thickness_source = user
# sample_file = raw/film.csv
# sample_sha256 = {SHA}
# sample_time_offset = 0.0 s
# sample_time_offset_source = default
# sample_layer1_material = silicon
# sample_layer1_thickness = 0.5 mm
# sample_layer1_thickness_source = user
# sample_layer2_material = polyimide
# sample_layer2_thickness = 2.0 um
# sample_layer2_thickness_source = user
# known_material1 = silicon
# known_material1_n = 3.4175
# known_material1_k = 0.0
# known_material2 = air
# known_material2_n = 1.00027
# known_material2_k = 0.0
# ambient = air
# columns = frequency (THz), n, alpha (1/cm)
"""


@pytest.mark.parametrize("text", [SLAB, CUVETTE_WINDOW, CUVETTE_LIQUID, THIN_FILM],
                         ids=["slab", "cuvette window", "cuvette liquid", "thin film"])
def test_the_examples_follow_the_format(text):
    assert check(text) == []


def test_what_to_csv_writes_follows_the_format(tmp_path):
    data = _make_full()
    text = data._to_csv(tmp_path / "out.csv", material="COC").read_text(encoding="utf-8")
    assert check(text, known_only=True) == []
    assert text.startswith("# format = 1\n# material = COC\n")
    assert "# sample_layer1_thickness_source = user\n" in text
    assert "sample_layer1_thickness_method" not in text, "a typed thickness has no method"
    assert "# known_material1 = air\n# known_material1_n = 1.00027\n" in text


def test_a_thickness_the_algorithm_found_names_its_method(tmp_path):
    data = _make_full()
    data.thickness.method = "median of oe, tv_dorney, seeded by quasi_space"
    text = data._to_csv(tmp_path / "out.csv", material="COC").read_text(encoding="utf-8")
    assert check(text, known_only=True) == []
    assert ("# sample_layer1_thickness_source = algorithm\n"
            "# sample_layer1_thickness_method = median of oe, tv_dorney, seeded by quasi_space\n"
            in text)


def test_the_caller_says_a_thickness_came_from_the_file(tmp_path):
    data = _make_full()
    text = data._to_csv(tmp_path / "out.csv", material="COC",
                       header_extra={"sample_layer1_thickness_source": "file"}
                       ).read_text(encoding="utf-8")
    assert check(text, known_only=True) == []
    assert text.count("sample_layer1_thickness_source") == 1
    assert "# sample_layer1_thickness_source = file\n" in text


def test_to_csv_refuses_what_it_cannot_describe(tmp_path):
    data = _make_full()
    with pytest.raises(ValueError, match="ambient medium"):
        data._to_csv(tmp_path / "out.csv", material="air")
    with pytest.raises(ValueError, match="needs a name"):
        data._to_csv(tmp_path / "out.csv", material=" ")
    with pytest.raises(ValueError, match="written by _to_csv itself"):
        data._to_csv(tmp_path / "out.csv", header_extra={"known_material2": "quartz"})


def test_the_ambient_index_comes_from_the_stack_and_its_name_has_to_match(tmp_path):
    """The model ran in vacuum, n = 1.0. A header calling that air with n = 1.0 would be wrong
    either way, so the medium is named with its index in the config."""
    from dataclasses import replace

    from phoeniks.config import AmbientConfig, ExtractionConfig
    data = _make_full()
    data.optimized.layer_stack = LayerStack([Layer("COC", 1e-3)], n_ambient=1.0)
    with pytest.raises(ValueError, match=r"computed with n = 1\.0, but air has n = 1\.00027"):
        data._to_csv(tmp_path / "out.csv", material="COC")
    named = replace(data, config=ExtractionConfig(ambient=AmbientConfig("vacuum", 1.0)))
    text = named._to_csv(tmp_path / "out.csv", material="COC").read_text(encoding="utf-8")
    assert "# known_material1 = vacuum\n# known_material1_n = 1.0\n" in text


@pytest.mark.parametrize("change, problem", [
    (("# format = 1\n", "# format = 2\n"), "format is '2'"),
    (("# material = COC\n", ""), "start with format, then material"),
    (("# ambient = air\n", "# ambient = air\n# ambient = air\n"), "ambient appears twice"),
    (("# known_material1 = air\n", "# sample_layer3_material = COC\n"
      "# sample_layer3_thickness = 1.0 mm\n# sample_layer3_thickness_source = user\n"
      "# known_material1 = air\n"), "without a gap"),
    (("1.5177 mm", "1,5177 mm"), "decimal point"),
    (("1.5177 mm", "1.5177 inch"), "the unit 'inch'"),
    (("# sample_layer1_thickness_method = quasi_space\n", ""), "thickness_method"),
    (("# sample_layer1_thickness_source = algorithm\n",
      "# sample_layer1_thickness_source = \n"), "thickness_source is missing or empty"),
    (("# known_material1_n = 1.00027\n# known_material1_k = 0.0\n",
      f"# known_material1_file = raw/air.csv\n# known_material1_sha256 = {SHA}\n"
      "# known_material1_n = 1.00027\n"), "either _file and _sha256"),
    (("# known_material1_n = 1.00027\n", "# known_material1_n = 1,00027\n"), "decimal point"),
    (("# ambient = air\n", "# ambient = water\n"), "not a known material"),
    (("# sample_layer1_material = COC\n", "# sample_layer1_material = PEEK\n"),
     "neither the file's material nor a known material"),
    (("raw/sample.csv", "/raw/sample.csv"), "from the session folder"),
    (("raw/sample.csv", "..\\raw\\sample.csv"), "forward slashes"),
    (("# sample_time_column = 1\n", "# sample_time_column = 0\n"), "counted from 1"),
    (("# sample_time_unit = ps\n", "# sample_time_unit = minutes\n"), "not one of"),
])
def test_the_check_names_each_breach(change, problem):
    old, new = change
    assert old in SLAB
    problems = check(SLAB.replace(old, new, 1))
    assert any(problem in p for p in problems), problems


def test_a_new_source_is_a_decision_for_phoeniks_and_read_by_readers():
    """The values of the _source keys may grow within format 1: a reader takes one it does not
    know, phoeniks's own tests make each new one a decision."""
    text = SLAB.replace("# sample_time_offset_source = default\n",
                        "# sample_time_offset_source = instrument\n")
    assert "instrument" in text
    assert check(text) == []
    assert check(text, known_only=True) == [
        "sample_time_offset_source is 'instrument', phoeniks writes user, file, default"]


def test_an_unknown_record_key_is_a_decision_for_phoeniks_and_skipped_by_readers():
    text = SLAB.replace("# columns", "# polish = 3\n# columns")
    assert check(text) == []
    assert check(text, known_only=True) == [
        "polish is neither a core key nor a record key phoeniks writes"]


# The window per frequency, as load_material gives it: with the checksum of its file
QUARTZ_PER_FREQUENCY = Material(frequency=np.array([0.2e12, 2.0e12]), n=np.array([1.95, 1.96]),
                                k=np.array([0.0, 0.01]), file="quartz.csv", sha256=SHA)
INPUTS = {"reference_file": "raw/empty.csv", "reference_sha256": SHA,
          "sample_file": "raw/filled.csv", "sample_sha256": SHA}


def _cell(middle, name):
    return LayerStack([Layer("quartz", 1.25e-3, QUARTZ_PER_FREQUENCY), Layer(name, 1e-3, middle),
                       Layer("quartz", 1.25e-3, QUARTZ_PER_FREQUENCY)])


def _block(text, first, last):
    """The header lines from the one starting with first to the one starting with last."""
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(first))
    end = next(i for i, line in enumerate(lines) if line.startswith(last))
    return lines[start:end + 1]


def test_to_csv_writes_a_liquid_against_the_empty_cell(tmp_path):
    """The stacks of both measurements, the window from the run's own file, air as a constant:
    the same lines as the format's hand-written example."""
    data = _make_full()
    data.optimized.layer_stack = _cell("solve", "ethanol")
    data.optimized.reference_stack = _cell(np.array([[1.00027, 0.0]]), "air")
    text = data._to_csv(tmp_path / "ethanol.csv", material="ethanol", header_extra=INPUTS,
                       known_files={"quartz": "runs/run-001/quartz.csv"}
                       ).read_text(encoding="utf-8")
    assert check(text, known_only=True) == []
    assert (_block(text, "# reference_file", "# ambient")
            == _block(CUVETTE_LIQUID, "# reference_file", "# ambient"))


def test_to_csv_writes_the_window_from_the_empty_cell_against_air(tmp_path):
    """Both windows are the computed material, the gap of air a known one, the reference air."""
    data = _make_full()
    data.optimized.layer_stack = LayerStack([Layer("quartz", 1.25e-3, "solve"),
                                             Layer("air", 1e-3, np.array([[1.00027, 0.0]])),
                                             Layer("quartz", 1.25e-3, "solve")])
    extra = {"reference_file": "raw/air.csv", "reference_sha256": SHA,
             "sample_file": "raw/empty.csv", "sample_sha256": SHA}
    text = data._to_csv(tmp_path / "quartz.csv", material="quartz", header_extra=extra
                       ).read_text(encoding="utf-8")
    assert check(text, known_only=True) == []
    assert (_block(text, "# reference_file", "# ambient")
            == _block(CUVETTE_WINDOW, "# reference_file", "# ambient"))


def test_a_known_material_per_frequency_needs_its_file(tmp_path):
    """The checksum comes with the material loaded from its file, where the file is kept in the
    session folder only the caller knows. A material from memory has no file to name."""
    data = _make_full()
    data.optimized.layer_stack = _cell("solve", "ethanol")
    with pytest.raises(ValueError, match=r"say where quartz's file quartz\.csv is kept"):
        data._to_csv(tmp_path / "ethanol.csv", material="ethanol", header_extra=INPUTS)
    rows = QUARTZ_PER_FREQUENCY.rows()
    unsaved = Material(QUARTZ_PER_FREQUENCY.frequency, QUARTZ_PER_FREQUENCY.n, QUARTZ_PER_FREQUENCY.k)
    for from_memory in (rows, unsaved):
        data.optimized.layer_stack = LayerStack([Layer("quartz", 1.25e-3, from_memory),
                                                 Layer("ethanol", 1e-3, "solve")])
        with pytest.raises(ValueError, match="load it from its file with load_material"):
            data._to_csv(tmp_path / "ethanol.csv", material="ethanol", header_extra=INPUTS,
                        known_files={"quartz": "runs/run-001/quartz.csv"})


def test_a_layer_says_where_its_thickness_came_from(tmp_path):
    """The gap from the empty cuvette's fringe, found in another measurement: the result file of
    that measurement says how. The windows typed."""
    data = _make_full()
    data.optimized.layer_stack = _cell("solve", "ethanol")
    data.optimized.reference_stack = _cell(np.array([[1.00027, 0.0]]), "air")
    extra = INPUTS | {f"{role}_layer2_thickness_source": "algorithm" for role in ("reference", "sample")}
    extra |= {f"{role}_layer2_thickness_method": "gap fringe in |H| of the empty cuvette against air"
              for role in ("reference", "sample")}
    extra |= {f"{role}_layer2_thickness_{field}": value for role in ("reference", "sample")
              for field, value in (("file", "runs/run-001/quartz.csv"), ("sha256", SHA))}
    text = data._to_csv(tmp_path / "ethanol.csv", material="ethanol", header_extra=extra,
                       known_files={"quartz": "runs/run-001/quartz.csv"}
                       ).read_text(encoding="utf-8")
    assert check(text, known_only=True) == []
    assert ("# sample_layer2_thickness_source = algorithm\n"
            "# sample_layer2_thickness_method = gap fringe in |H| of the empty cuvette against air\n"
            "# sample_layer2_thickness_file = runs/run-001/quartz.csv\n"
            f"# sample_layer2_thickness_sha256 = {SHA}\n"
            "# sample_layer3_material = quartz\n") in text, "a layer's keys stay together"
    typed = text.replace("# sample_layer2_thickness_source = algorithm\n# sample_layer2_thickness_method"
                         " = gap fringe in |H| of the empty cuvette against air\n",
                         "# sample_layer2_thickness_source = user\n")
    assert any("sample_layer2_thickness_file belongs" in p for p in check(typed))
    short = text.replace(f"# sample_layer2_thickness_sha256 = {SHA}\n", "")
    assert any("sample_layer2_thickness_sha256" in p for p in check(short))
    assert "# sample_layer1_thickness_source = user\n" in text
    with pytest.raises(ValueError, match="layer4"):
        data._to_csv(tmp_path / "x.csv", material="ethanol",
                    header_extra=INPUTS | {"sample_layer4_thickness_source": "user"},
                    known_files={"quartz": "runs/run-001/quartz.csv"})


def test_every_input_records_its_time_offset(tmp_path):
    """The delay line moved between air and the empty cuvette: the sample's time axis read shifted.
    Every input records its offset, 0 s by default, so a file says that nothing was moved."""
    data = _make_full()
    extra = {"reference_file": "raw/air.csv", "reference_sha256": SHA,
             "sample_file": "raw/empty.csv", "sample_sha256": SHA,
             "sample_time_offset": "1.6678204759907602e-11 s", "sample_time_offset_source": "user"}
    text = data._to_csv(tmp_path / "out.csv", material="COC", header_extra=extra).read_text(encoding="utf-8")
    assert check(text, known_only=True) == []
    assert "# reference_time_offset = 0.0 s\n# reference_time_offset_source = default\n" in text
    assert "# sample_time_offset = 1.6678204759907602e-11 s\n" in text
    assert any("sample_time_offset" in problem for problem in check(text.replace("1.6678204759907602e-11 s", "16.7 mm")))
    assert any("reference_time_offset" in problem
               for problem in check(text.replace("# reference_time_offset = 0.0 s\n", "")))


def test_a_converted_decimal_comma_is_no_header_key():
    """Turning decimal commas into points is how the GUI reads, nothing a user chose."""
    from phoeniks.io.result_header import is_core
    assert not is_core("sample_decimal_comma")


@pytest.mark.parametrize("extra, words", [
    ({"sample_foo": "bar"}, "sample_foo"),
    ({"my_note": "measured on a Friday"}, "my_note"),
    ({"sample_time_unit": "minutes"}, "sample_time_unit"),
    ({"sample_time_offset": "16.7 mm", "sample_time_offset_source": "user"}, "sample_time_offset"),
], ids=["unknown input key", "unknown setting", "unknown unit", "offset not a time"])
def test_to_csv_writes_only_what_the_format_knows(tmp_path, extra, words):
    """header_extra passes what only the caller knows, and cannot add keys or values the format
    does not have: _to_csv checks its own header before writing."""
    data = _make_full()
    path = tmp_path / "out.csv"
    with pytest.raises(ValueError, match=words):
        data._to_csv(path, material="COC", header_extra=extra)
    assert not path.exists()


def test_notes_are_written_last_and_never_read(tmp_path):
    """The person's own words, such as the liquid's temperature, stand after everything phoeniks
    wrote. The check lets them through and asks only that each is one line."""
    data = _make_full()
    text = data._to_csv(tmp_path / "out.csv", material="COC",
                       notes={"temperature": "19.15 °C", "cell": "the 200 um one, cleaned"}
                       ).read_text(encoding="utf-8")
    header = [line for line in text.splitlines() if line.startswith("#")]
    assert header[-2:] == ["# note_temperature = 19.15 °C", "# note_cell = the 200 um one, cleaned"]
    assert check(text, known_only=True) == []
    for notes, words in (({"Temperature": "19 °C"}, "lowercase"), ({"t": ""}, "note_t is empty"),
                         ({"t": "19 °C\n# format = 2"}, "breaks the line")):
        with pytest.raises(ValueError, match=words):
            data._to_csv(tmp_path / "x.csv", material="COC", notes=notes)
    with pytest.raises(ValueError, match="notes are given in notes"):
        data._to_csv(tmp_path / "x.csv", material="COC", header_extra={"note_t": "19 °C"})


@pytest.mark.parametrize("value, words", [
    ("water\r# format = 2", "breaks the line"),
    ("water\u2028# format = 2", "breaks the line"),
    ("water\x85x", "breaks the line"),
    ("wa\x00ter", "control character"),
    ("water\x1b[2J", "control character"),
    ("wa\tter", "control character"),
    ("\u202eretaw", "direction"),
    ("wa\u200bter", "shows as nothing"),
    (" water", "space"),
    ("w" * 1001, "at most 1000"),
], ids=["carriage return", "line separator", "next line", "nul", "escape", "tab", "bidi override",
        "zero-width space",
        "leading space", "too long"])
def test_a_value_that_would_not_read_as_it_is_is_refused(tmp_path, value, words):
    """A value could otherwise put a line of its own choosing into the header, or show other
    than it is in a terminal or an editor."""
    data = _make_full()
    with pytest.raises(ValueError, match=words):
        data._to_csv(tmp_path / "x.csv", material="COC", notes={"cell": value})
    if not value.startswith(" "):  # a reader strips the ends, so only the writer sees those
        with pytest.raises(ValueError, match=words):
            data._to_csv(tmp_path / "x.csv", material=value)


def test_a_key_the_format_cannot_hold_is_refused(tmp_path):
    """A key with a space would not read as a key at all, and the line would pass as a comment."""
    with pytest.raises(ValueError, match="is no key"):
        _make_full()._to_csv(tmp_path / "x.csv", material="COC", header_extra={"window source": "user"})
