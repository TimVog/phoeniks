"""Tests for the strict text reader, phoeniks.io.text."""

import hashlib
from pathlib import Path

import numpy as np
import pytest

from phoeniks.io.text import length, loads, read

EXAMPLE = Path(__file__).parents[1] / "src" / "phoeniks" / "gui" / "sample_data" / "coc"


@pytest.mark.parametrize("sep, label", [(",", "comma"), (";", "semicolon"),
                                        ("\t", "tab"), ("   ", "whitespace")])
def test_separator_is_found(sep, label):
    text = f"0.0{sep}1.5\n1.0{sep}-2.5e-3\n2.0{sep}3\n"
    tf = loads(text)
    assert tf.separator == label
    np.testing.assert_array_equal(tf.columns[1].values, [1.5, -2.5e-3, 3.0])


def test_spaces_after_comma_are_fine():
    tf = loads("0.0, 1.0\n1.0, 2.0\n")
    assert tf.separator == "comma"


def test_decimal_commas_under_semicolons_are_read_as_points():
    text = "# columns = time (ps), amplitude\n-12,0;0,998\n-11,5;0,997e-3\n"
    tf = loads(text)
    assert tf.decimal_comma and tf.separator == "semicolon"
    assert tf.columns[1].values.tolist() == [0.998, 0.997e-3]
    assert [c.name for c in tf.columns] == ["time", "amplitude"]
    # The checksum is that of the text as it was, so a saved copy matches it
    assert tf.sha256 == hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_decimal_commas_under_tabs_and_a_name_row_are_read_as_points(caplog):
    """A thousands separator would meet the same rule, so the conversion is said."""
    with caplog.at_level("WARNING", logger="phoeniks.io.text"):
        tf = loads("Zeit\tSignal\n0,5\t1,25\n1,5\t2,25\n")
    assert "read with their decimal commas as points" in caplog.text
    assert tf.decimal_comma and tf.separator == "tab"
    assert tf.columns[0].values.tolist() == [0.5, 1.5]
    assert tf.skipped == ("Zeit\tSignal",)


def test_commas_that_could_be_separators_are_refused():
    """"1,5,2" is three numbers or one and a half and two: refused, not guessed."""
    for text in ("1,5,2\n3,4\n", "time, amplitude\n0,5\t1,25\n1,5\t2,25\n"):
        with pytest.raises(ValueError, match="decimal commas"):
            loads(text)


def test_plain_comma_data_is_not_mistaken_for_decimal_comma():
    tf = loads("0.0,1.0,1.0\n1.0,2.0,2.0\n")
    assert tf.separator == "comma" and len(tf.columns) == 3 and not tf.decimal_comma


def test_ragged_row_is_refused_with_its_line():
    with pytest.raises(ValueError, match="line 3: 3 fields"):
        loads("0.0,1.0\n1.0,2.0\n2.0,3.0,4.0\n")


def test_mixed_separators_never_skip_data_lines():
    with pytest.raises(ValueError, match="line 3: 1 fields"):
        loads("1.0,2.0\n3.0,4.0\n5.0 6.0\n7.0 8.0\n")


def test_tab_data_reads_as_tab():
    assert loads("0.0\t1.0\n1.0\t2.0\n").separator == "tab"


def test_text_inside_the_data_is_refused_with_its_line():
    with pytest.raises(ValueError, match="line 3: 'n/a' is not a number"):
        loads("0.0,1.0\n1.0,2.0\n2.0,n/a\n")


def test_single_column_is_refused():
    with pytest.raises(ValueError, match="no line reads as numbers"):
        loads("1.0\n2.0\n")


def test_header_is_kept_and_columns_line_names_the_columns():
    tf = loads("# material = COC\n# a free comment\n"
               "# columns = time (ps), amplitude (a.u.)\n0.0,1.0\n1.0,2.0\n")
    assert tf.header["material"] == "COC"
    assert tf.comments == ("a free comment",)
    assert [(c.name, c.unit) for c in tf.columns] == [("time", "ps"), ("amplitude", "a.u.")]


def test_square_brackets_are_read_too():
    tf = loads("# columns = z [mm], signal [V]\n0.0 1.0\n1.0 2.0\n")
    assert [(c.name, c.unit) for c in tf.columns] == [("z", "mm"), ("signal", "V")]


def test_mixed_brackets_are_not_a_unit():
    tf = loads("# columns = time (ps], a\n0.0,1.0\n1.0,2.0\n")
    assert (tf.columns[0].name, tf.columns[0].unit) == ("time (ps]", None)


@pytest.mark.parametrize("entry, expected", [("time (ps)", ("time", "ps")),
                                             ("z [ mm ]", ("z", "mm")),
                                             ("(ps)", (None, "ps")),
                                             ("time ()", ("time", None)),
                                             ("time_s", ("time_s", None))])
def test_name_and_unit(entry, expected):
    tf = loads(f"# columns = {entry}, a\n0.0,1.0\n1.0,2.0\n")
    assert (tf.columns[0].name, tf.columns[0].unit) == expected


def test_columns_line_that_disagrees_with_the_data_is_refused():
    with pytest.raises(ValueError, match="names 3 columns, the data has 2"):
        loads("# columns = time (ps), ref, sam\n0.0,1.0\n1.0,2.0\n")


def test_column_name_row_is_skipped_and_used():
    tf = loads("time (ps),amplitude\n0.0,1.0\n1.0,2.0\n")
    assert tf.skipped == ("time (ps),amplitude",)
    assert tf.columns[0].unit == "ps"


def test_no_names_at_all_is_fine():
    tf = loads("0.0 1.0\n1.0 2.0\n")
    assert [c.name for c in tf.columns] == [None, None]


def test_trace_converts_the_declared_unit_to_seconds():
    t, s = loads("# columns = time (ps), amplitude\n0.0,1.0\n1.5,2.0\n").trace()
    np.testing.assert_allclose(t, [0.0, 1.5e-12])
    np.testing.assert_array_equal(s, [1.0, 2.0])


def test_undeclared_time_unit_is_never_guessed():
    tf = loads("0.0,1.0\n1.0,2.0\n")
    with pytest.raises(ValueError, match="not declared"):
        tf.trace()
    t, _ = tf.trace(time_unit="fs")
    np.testing.assert_allclose(t, [0.0, 1e-15])


def test_unknown_time_unit_is_refused():
    with pytest.raises(ValueError, match="'min' is not one of"):
        loads("# columns = time (min), a\n0.0,1.0\n1.0,2.0\n").trace()


def test_columns_by_name_select_the_roles_in_one_file():
    tf = loads("# columns = time (s), reference, sample\n0,1,5\n1,2,6\n")
    _, ref = tf.trace(signal="reference")
    _, sam = tf.trace(signal="sample")
    np.testing.assert_array_equal(ref, [1, 2])
    np.testing.assert_array_equal(sam, [5, 6])


def test_time_that_changes_direction_is_refused():
    with pytest.raises(ValueError, match="changes direction at data row 3"):
        loads("# columns = time (ps), a\n0,1\n2,2\n1,3\n").trace()


def test_time_that_decreases_throughout_is_read_in_reverse(caplog):
    """A scan run backwards: the same trace, in increasing time, with a warning."""
    with caplog.at_level("WARNING"):
        t, s = loads("# columns = time (ps), a\n3,1\n2,2\n1,3\n").trace()
    np.testing.assert_array_equal(t, [1e-12, 2e-12, 3e-12])
    np.testing.assert_array_equal(s, [3, 2, 1])
    assert "decreases throughout" in caplog.text


def test_a_repeated_time_keeps_its_first_row(caplog):
    with caplog.at_level("WARNING"):
        t, s = loads("# columns = time (ps), a\n0,1\n1,2\n1,9\n2,3\n").trace()
    np.testing.assert_array_equal(t, [0, 1e-12, 2e-12])
    np.testing.assert_array_equal(s, [1, 2, 3])
    assert "repeats 1 time values, the first at data row 3" in caplog.text


@pytest.mark.parametrize("spelling", ["nan", "NaN", "NAN"])
def test_nan_is_a_missing_value(spelling):
    tf = loads(f"# columns = f (THz), n\n0.5,1.5\n1.0,{spelling}\n")
    np.testing.assert_array_equal(tf.columns[1].values, [1.5, np.nan])


@pytest.mark.parametrize("missing", ["", "NA", "N/A"])
def test_other_missing_markers_are_refused(missing):
    with pytest.raises(ValueError):
        loads(f"0.5,1.5\n1.0,{missing}\n")


def test_nan_in_the_time_column_is_refused():
    with pytest.raises(ValueError, match="holds nan at data row 2"):
        loads("# columns = time (ps), a\n0,1\nnan,2\n").trace()


def test_example_pair_shares_one_time_axis():
    t_ref, ref = read(EXAMPLE / "reference.csv").trace()
    t_sam, sam = read(EXAMPLE / "sample.csv").trace()
    np.testing.assert_array_equal(t_ref, t_sam)
    assert len(ref) == len(sam) == 4496


def test_several_amplitude_columns_are_picked_by_name():
    text = "time_s,ref_signal,sam_signal\n0.0,1.0,5.0\n1e-12,2.0,6.0\n"
    tf = loads(text)
    assert tf.skipped == ("time_s,ref_signal,sam_signal",)
    assert [c.name for c in tf.columns] == ["time_s", "ref_signal", "sam_signal"]
    _, sam = tf.trace(signal="sam_signal", time_unit="s")
    np.testing.assert_array_equal(sam, [5.0, 6.0])


def test_sha256_of_a_file_is_that_of_its_bytes():
    import hashlib
    path = EXAMPLE / "reference.csv"
    assert read(path).sha256 == hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.mark.parametrize("text", ["# columns = time (ps), a\n0.0,1.0\n1.0,2.0\n",
                                  "0.0,1.0\n1.0,2.0\n"])
def test_byte_order_mark_is_ignored_on_both_doors(tmp_path, text):
    path = tmp_path / "bom.csv"
    path.write_text("\ufeff" + text, encoding="utf-8")
    for tf in (read(path), loads("\ufeff" + text)):
        assert tf.skipped == ()
        assert len(tf.columns[0].values) == 2


def test_file_that_is_not_utf8_is_refused_by_name(tmp_path):
    path = tmp_path / "ansi.csv"
    path.write_bytes("# stage = 20 \xb0C\n0.0,1.0\n1.0,2.0\n".encode("cp1252"))
    with pytest.raises(ValueError, match="not UTF-8 text"):
        read(path)


@pytest.mark.parametrize("text, meters", [("1.518e-3 m", 1.518e-3), ("0.1518 cm", 1.518e-3),
                                          ("1.518 mm", 1.518e-3), ("1518 um", 1.518e-3),
                                          ("1518 \u00b5m", 1.518e-3), ("1518 \u03bcm", 1.518e-3),
                                          (" 1518   um ", 1.518e-3)])
def test_a_length_reads_in_metres(text, meters):
    assert length(text) == pytest.approx(meters, rel=1e-15)


@pytest.mark.parametrize("text", ["1.518", "1.518 in", "mm 1.518", "nan mm", "NaN mm", "1,518 mm"])
def test_a_length_without_a_known_unit_is_refused(text):
    with pytest.raises(ValueError):
        length(text)


def test_an_exported_thickness_reads_back_exactly(tmp_path):
    import sys
    sys.path.insert(0, str(Path(__file__).parent))
    from test_types import _make_full
    data = _make_full()
    data.thickness.value = np.float64(1.5188897123456789e-3)   # as an optimizer returns it
    tf = read(data._to_csv(tmp_path / "out.csv"))
    written = tf.header["sample_layer1_thickness"]
    assert written.endswith(" mm")
    # The mm conversion may move the last bit, 2e-16 relative, nothing physical
    assert length(written) == pytest.approx(data.thickness_m, rel=1e-15)
