"""save_result: the result with its inputs as one session zip, from which it derives again."""
import hashlib
import sys
import zipfile
from pathlib import Path

import numpy as np
import pytest

from phoeniks import Measurement, Solve, extract, save_result
from phoeniks.io.session import check_name
from phoeniks.io.text import read

sys.path.insert(0, str(Path(__file__).parent))
from replay import assert_rederived

EXAMPLE = Path(__file__).parents[1] / "webapp" / "sample_data" / "coc"


def _members(path):
    with zipfile.ZipFile(path) as archive:
        return {name.split("/", 1)[1]: archive.read(name) for name in archive.namelist()}


def _unpacked(path, into):
    with zipfile.ZipFile(path) as archive:
        archive.extractall(into)
    return into / path.stem


def test_a_slab_is_saved_with_its_inputs_and_derives_again(tmp_path):
    files = {role: read(EXAMPLE / f"{role}.csv") for role in ("reference", "sample")}
    result = extract(files["reference"].trace(), files["sample"].trace(), thickness=1.5177e-3)
    saved = save_result(result, tmp_path / "COC.zip")
    assert saved.run == "run-001"
    members = _members(tmp_path / "COC.zip")
    for role in ("reference", "sample"):
        assert members[f"raw/{role}.csv"] == (EXAMPLE / f"{role}.csv").read_bytes()
    assert set(members) == {"raw/reference.csv", "raw/sample.csv", "runs/run-001/COC.csv",
                            "runs/run-001/log.txt"}
    assert_rederived(_unpacked(tmp_path / "COC.zip", tmp_path / "unpacked") / "runs/run-001/COC.csv",
                     tmp_path / "unpacked" / "COC")
    # Saved again: the next run, the inputs kept once
    assert save_result(result, tmp_path / "COC.zip").run == "run-002"
    members = _members(tmp_path / "COC.zip")
    assert sorted(name for name in members if name.startswith("raw/")) == ["raw/reference.csv", "raw/sample.csv"]
    # A script run again starts afresh
    assert save_result(result, tmp_path / "COC.zip", overwrite=True).run == "run-001"
    assert not any(name.startswith("runs/run-002") for name in _members(tmp_path / "COC.zip"))


def test_a_trace_given_as_arrays_needs_a_name_and_is_kept_at_full_precision(tmp_path):
    ref, sam = (read(EXAMPLE / f"{role}.csv").trace() for role in ("reference", "sample"))
    arrays = (np.asarray(ref[0]), np.asarray(ref[1]))
    result = extract(arrays, sam, thickness=1.5177e-3, material="COC")
    with pytest.raises(ValueError, match="needs a name"):
        save_result(result, tmp_path / "x.zip")
    named = extract(Measurement(arrays, name="air"), sam, thickness=1.5177e-3, material="COC")
    save_result(named, tmp_path / "COC.zip")
    folder = _unpacked(tmp_path / "COC.zip", tmp_path / "unpacked")
    kept = read(folder / "raw" / "air.csv").trace()
    np.testing.assert_array_equal(kept[0], arrays[0])
    np.testing.assert_array_equal(kept[1], arrays[1])
    assert_rederived(folder / "runs/run-001/COC.csv", folder)


def test_a_cuvette_is_one_run_with_both_materials(tmp_path):
    from phoeniks.types import Layer
    from test_extract_solves import D_WINDOW, GAP, VACUUM, _config, _traces
    air_trace, empty_trace, filled_trace = _traces()
    air = Measurement(air_trace, name="air")
    empty = Measurement(empty_trace, name="empty", layers=[Layer("glass", D_WINDOW), Layer("vacuum", GAP, VACUUM),
                                                          Layer("glass", D_WINDOW)])
    filled = Measurement(filled_trace, name="filled", layers=[Layer("glass", D_WINDOW), Layer("liquid", GAP),
                                                             Layer("glass", D_WINDOW)])
    result = extract(Solve("glass", reference=air, sample=empty, config=_config()),
                     Solve("liquid", reference=empty, sample=filled, config=_config(),
                           notes={"temperature": "21.0 °C"}))
    save_result(result, tmp_path / "cuvette.zip")
    members = _members(tmp_path / "cuvette.zip")
    assert sorted(members) == ["raw/air.csv", "raw/empty.csv", "raw/filled.csv", "runs/run-001/glass.csv",
                               "runs/run-001/liquid.csv", "runs/run-001/log.txt"]
    # The windows' file is the one the liquid was computed with, named by its checksum
    assert members["runs/run-001/glass.csv"] == result.files["glass.csv"]
    liquid = members["runs/run-001/liquid.csv"].decode("utf-8")
    sha = hashlib.sha256(members["runs/run-001/glass.csv"]).hexdigest()
    assert f"# known_material1_file = runs/run-001/glass.csv\n# known_material1_sha256 = {sha}\n" in liquid
    assert "# note_temperature = 21.0 °C\n" in liquid
    folder = _unpacked(tmp_path / "cuvette.zip", tmp_path / "unpacked")
    for name in ("glass", "liquid"):
        assert_rederived(folder / f"runs/run-001/{name}.csv", folder)


@pytest.mark.parametrize("name, words", [
    ("CON.csv", "reserves"), ("lpt3", "reserves"), ("a:b.csv", "character"), ("a/b.csv", "character"),
    (" air.csv", "space"), ("air.", "dot"), (".air", "dot"), ("a" * 101, "at most 100"),
    ("air‮.csv", "direction"),
])
def test_a_name_no_system_keeps_is_refused(name, words):
    assert words in check_name(name)


def test_usual_names_are_fine():
    for name in ("air.csv", "Äquator 2026-12-07.txt", "empty cuvette (n22).csv", "COM10.csv"):
        assert check_name(name) is None, name


def _coc():
    files = {role: read(EXAMPLE / f"{role}.csv") for role in ("reference", "sample")}
    return extract(files["reference"].trace(), files["sample"].trace(), thickness=1.5177e-3,
                   material="COC")


@pytest.mark.parametrize("members", [
    {"readme.txt": "", "2024/a.dat": "1", "2025/b.dat": "2"},  # no single folder
    {"COC/a.dat": "1"},  # one folder, but neither raw/ nor runs/
])
@pytest.mark.parametrize("overwrite", [False, True])
def test_a_zip_that_is_no_session_is_left_alone(tmp_path, members, overwrite):
    """Saving into someone's other zip, or overwriting it, would lose what it holds."""
    path = tmp_path / "COC.zip"
    with zipfile.ZipFile(path, "w") as archive:
        for name, text in members.items():
            archive.writestr(name, text)
    before = path.read_bytes()
    with pytest.raises(ValueError, match="not a phoeniks session"):
        save_result(_coc(), path, overwrite=overwrite)
    assert path.read_bytes() == before
    path.write_bytes(b"not a zip")
    with pytest.raises(ValueError, match="not a phoeniks session"):
        save_result(_coc(), path, overwrite=overwrite)


@pytest.mark.parametrize("material, file", [
    ("COC", "COC.csv"), ("Si <100>", "Si _100_.csv"), ("PE/PP blend", "PE_PP blend.csv"),
    ("COC: Topas 6017", "COC_ Topas 6017.csv"), ("what?", "what_.csv"), ("CON", "CON_.csv"),
    (".hidden", "_hidden.csv"), ("ends with a dot.", "ends with a dot_.csv"),
])
def test_a_material_is_saved_under_its_name_with_what_a_file_cannot_hold_replaced(material, file):
    from phoeniks.io.session import result_file_name
    assert result_file_name(material) == file
    assert check_name(file) is None


def test_the_header_keeps_the_material_as_written_and_the_log_says_how_the_file_is_named(tmp_path):
    files = {role: read(EXAMPLE / f"{role}.csv") for role in ("reference", "sample")}
    result = extract(files["reference"].trace(), files["sample"].trace(), thickness=1.5177e-3,
                     material="PE/PP blend")
    saved = save_result(result, tmp_path / "x.zip")
    assert saved.files[0] == "runs/run-001/PE_PP blend.csv"
    members = _members(tmp_path / "x.zip")
    assert "# material = PE/PP blend\n" in members["runs/run-001/PE_PP blend.csv"].decode()
    assert "PE_PP blend.csv" in members["runs/run-001/log.txt"].decode()


def test_two_materials_that_would_share_a_file_are_refused(tmp_path):
    from phoeniks.io.session import _check_file_names
    with pytest.raises(ValueError, match="same file"):
        _check_file_names(["PE/PP", "PE:PP"])
