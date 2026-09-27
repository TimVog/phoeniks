"""Tests for the strict text reader, phoeniks.io.text."""

from pathlib import Path

import numpy as np
import pytest

from phoeniks.io.text import loads, read

DATA = Path(__file__).parent / "data"
EXAMPLE = Path(__file__).parents[1] / "webapp" / "sample_data" / "coc"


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


def test_comma_decimal_under_semicolon_is_refused_by_name():
    with pytest.raises(ValueError, match="decimal comma"):
        loads("-12,0;0,998\n-11,5;0,997\n")


def test_decimal_comma_under_whitespace_is_refused_by_name():
    with pytest.raises(ValueError, match="decimal comma"):
        loads("0,5\t1,25\n1,5\t2,25\n")


def test_plain_comma_data_is_not_mistaken_for_decimal_comma():
    tf = loads("0.0,1.0,1.0\n1.0,2.0,2.0\n")
    assert tf.separator == "comma" and len(tf.columns) == 3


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


def test_time_that_does_not_increase_is_refused():
    with pytest.raises(ValueError, match="does not increase strictly"):
        loads("# columns = time (ps), a\n0,1\n2,2\n1,3\n").trace()


def test_example_pair_reads_to_the_fixture_values():
    fixture = np.loadtxt(DATA / "polymer_sample.csv", delimiter=",", skiprows=3)
    t_ref, ref = read(EXAMPLE / "reference.csv").trace()
    t_sam, sam = read(EXAMPLE / "sample.csv").trace()
    np.testing.assert_array_equal(t_ref, fixture[:, 0])
    np.testing.assert_array_equal(ref, fixture[:, 1])
    np.testing.assert_array_equal(t_sam, fixture[:, 0])
    np.testing.assert_array_equal(sam, fixture[:, 2])


def test_three_column_fixture_reads_with_explicit_unit():
    tf = read(DATA / "polymer_sample.csv")
    assert tf.skipped == ("time_s,ref_signal,sam_signal",)
    assert [c.name for c in tf.columns] == ["time_s", "ref_signal", "sam_signal"]
    t, _ = tf.trace(signal="sam_signal", time_unit="s")
    assert len(t) == 4496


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
