"""A known material from the user's own file: read with checks, written in phoeniks's format,
loaded back as rows of (frequency, n, k) for a layer."""
import hashlib
import logging

import numpy as np
import pytest
from scipy.constants import c

from phoeniks.io.material import load_material, read_material, write_material
from phoeniks.io.result_header import check

SHA = "03b00a424dcd3920ea5d27ba915ffcdb7173dce5d7a0cc676ef8ab168da32a4f"


def _file(tmp_path, rows, name="window.csv", head="wavenumber,n,alpha\n"):
    path = tmp_path / name
    path.write_text(head + "".join(",".join(repr(v) for v in row) + "\n" for row in rows),
                    encoding="utf-8")
    return path


def test_a_file_in_wavenumbers_and_alpha_reads_as_frequency_and_k(tmp_path, caplog):
    """An FT-IR export: wavenumber running backwards, alpha in 1/cm. Read in increasing
    frequency, alpha turned into k = alpha c / (4 pi f), and the reversal said."""
    rows = [(60.0, 1.96, 3.0), (40.0, 1.955, 2.0), (20.0, 1.95, 1.0)]
    with caplog.at_level(logging.INFO, logger="phoeniks.io.material"):
        material = read_material(_file(tmp_path, rows), frequency_column=1, frequency_unit="1/cm",
                                 n_column=2, absorption_column=3, absorption="alpha (1/cm)")
    frequency = np.array([20.0, 40.0, 60.0]) * 100 * c
    np.testing.assert_allclose(material.frequency, frequency)
    np.testing.assert_allclose(material.n, [1.95, 1.955, 1.96])
    np.testing.assert_allclose(material.k, np.array([1.0, 2.0, 3.0]) * 100 * c / (4 * np.pi * frequency))
    assert "reversed" in caplog.text
    assert material.source["source_sha256"] and material.source["source_frequency_unit"] == "1/cm"


@pytest.mark.parametrize("rows, words", [
    ([(0.2, 1.95, 0.0), (0.6, 1.96, 0.0), (0.4, 1.97, 0.0)], "increase"),
    ([(0.2, 1.95, 0.0), (0.2, 1.96, 0.0), (0.4, 1.97, 0.0)], "increase"),
    ([(0.2, 1.95, 0.0), (0.4, -1.96, 0.0)], "n"),
    ([(0.2, 1.95, 0.0), (0.4, float("nan"), 0.0)], "row 2"),
    ([(0.2, 1.95, 0.0)], "two rows"),
    ([(0.0, 1.95, 0.0), (0.4, 1.96, 0.0)], "frequency"),
], ids=["unsorted", "repeated", "negative n", "not a number", "one row", "zero frequency"])
def test_a_material_file_that_cannot_be_trusted_is_refused(tmp_path, rows, words):
    path = _file(tmp_path, rows, head="f,n,k\n")
    with pytest.raises(ValueError, match=words):
        read_material(path, frequency_column=1, frequency_unit="THz", n_column=2,
                      absorption_column=3, absorption="k")


def test_a_slightly_negative_absorption_is_a_warning(tmp_path, caplog):
    """Measured data dip below 0 within the noise: said, not refused."""
    path = _file(tmp_path, [(0.2, 1.95, -0.001), (0.4, 1.96, 0.002)], head="f,n,k\n")
    with caplog.at_level(logging.WARNING, logger="phoeniks.io.material"):
        read_material(path, frequency_column=1, frequency_unit="THz", n_column=2,
                      absorption_column=3, absorption="k")
    assert "negative" in caplog.text


@pytest.mark.parametrize("kwargs, words", [
    ({"frequency_unit": "cm"}, "frequency_unit"),
    ({"absorption": "alpha"}, "absorption"),
    ({"n_column": 4}, "column 4"),
    ({"n_column": 1}, "same column"),
], ids=["unknown unit", "absorption without unit", "no such column", "same column"])
def test_how_to_read_the_file_is_checked(tmp_path, kwargs, words):
    path = _file(tmp_path, [(0.2, 1.95, 0.0), (0.4, 1.96, 0.0)], head="f,n,k\n")
    options = {"frequency_column": 1, "frequency_unit": "THz", "n_column": 2,
               "absorption_column": 3, "absorption": "k"} | kwargs
    with pytest.raises(ValueError, match=words):
        read_material(path, **options)


def test_the_translation_is_a_phoeniks_file_that_loads_back(tmp_path):
    """The user's file stays as it is in raw/. The run writes its translation, which says where
    it came from and how it was read, and which a layer then takes, with the checksum of the file
    it was loaded from."""
    rows = [(60.0, 1.96, 3.0), (40.0, 1.955, 2.0), (20.0, 1.95, 1.0)]
    material = read_material(_file(tmp_path, rows), frequency_column=1, frequency_unit="1/cm",
                             n_column=2, absorption_column=3, absorption="alpha (1/cm)")
    material.source["source_file"] = "raw/window.csv"
    out = write_material(tmp_path / "fused silica.csv", "fused silica", material)
    text = out.read_text(encoding="utf-8")
    assert check(text, known_only=True) == []
    for line in ("# material = fused silica", "# source_file = raw/window.csv",
                 "# source_frequency_column = 1", "# source_frequency_unit = 1/cm",
                 "# source_n_column = 2", "# source_absorption_column = 3",
                 "# source_absorption = alpha (1/cm)"):
        assert line + "\n" in text
    loaded = load_material(out)
    assert loaded.file == "fused silica.csv"
    assert loaded.sha256 == hashlib.sha256(out.read_bytes()).hexdigest()
    rows_back = loaded.rows()
    np.testing.assert_allclose(rows_back[:, 0], material.frequency, rtol=1e-14)
    np.testing.assert_allclose(rows_back[:, 1], material.n, rtol=1e-15)
    np.testing.assert_allclose(rows_back[:, 2], material.k, rtol=1e-12)


def _result(n, alpha, freq_range):
    """A hand-built result at 0.5, 1.0, 1.5 THz, as an earlier extraction of the windows."""
    import sys
    from dataclasses import replace
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).parent))
    from test_types import _make_full
    data = _make_full()
    k = np.asarray(alpha) * 100 * c / (4 * np.pi * data.windowed.frequency)
    return replace(data, windowed=replace(data.windowed, freq_range=freq_range),
                   optimized=replace(data.optimized, n=np.asarray(n), k=k, alpha=np.asarray(alpha)))


def test_a_result_file_loads_as_a_material(tmp_path):
    """The windows measured in the same run are a result file with an alpha column: a layer takes
    them the same way, without the rows outside the band."""
    data = _result([1.527, 1.529, 1.528], [0.30, 0.35, 0.45], (0.5e12, 1.0e12))
    rows = load_material(data._to_csv(tmp_path / "quartz.csv", material="quartz")).rows()
    assert rows.shape == (2, 3)
    np.testing.assert_allclose(rows[0], [0.5e12, 1.527, 0.30 * 100 * c / (4 * np.pi * 0.5e12)])


def test_a_material_without_a_value_inside_its_range_is_refused(tmp_path):
    """A frequency where the extraction failed, between frequencies where it did not: bridging it
    would make up a value, so the file is refused, as is the extraction itself in a layer."""
    from phoeniks.extraction.path_builder import PathBuilder, PathBuilderConfig
    from phoeniks.types import Layer, LayerStack
    data = _result([1.527, np.nan, 1.528], [0.30, np.nan, 0.45], (0.5e12, 1.5e12))
    with pytest.raises(ValueError, match=r"no n and k at 1\.0 THz"):
        load_material(data._to_csv(tmp_path / "quartz.csv", material="quartz"))
    stack = LayerStack(layers=[Layer("sample", thickness=1e-4),
                               Layer("quartz", thickness=1e-3, material=data)])
    with pytest.raises(ValueError, match=r"Layer 'quartz': no n and k at 1\.0 THz"):
        PathBuilder(stack, PathBuilderConfig())


def test_an_extraction_that_skipped_frequencies_on_purpose_is_a_known_material():
    """With freq_step = 2 the frequency between two computed ones is NaN by design. A layer takes
    the computed ones, so the skipped frequency is no gap."""
    from dataclasses import replace

    from phoeniks.extraction.path_builder import PathBuilder, PathBuilderConfig
    from phoeniks.types import Layer, LayerStack
    data = _result([1.527, np.nan, 1.528], [0.30, np.nan, 0.45], (0.5e12, 1.5e12))
    data = replace(data, optimized=replace(data.optimized, freq_step=2))
    stack = LayerStack(layers=[Layer("sample", thickness=1e-4),
                               Layer("quartz", thickness=1e-3, material=data)])
    PathBuilder(stack, PathBuilderConfig())
