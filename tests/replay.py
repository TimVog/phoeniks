"""Derive a result again from its header and the raw files alone, as anyone holding them could.

Every value comes from the header. The inputs are read as its input keys say, the known
materials from the files it names. A setting the header does not hold falls back to nothing:
replay() raises instead of taking phoeniks's default.
"""
import hashlib
from pathlib import Path

import numpy as np

from phoeniks import analyze_echoes, calculate_fft, cut_time, interpolate, load, window
from phoeniks.extraction.optimization import OptimizationConfig, optimize_refractive_index
from phoeniks.io.material import load_material
from phoeniks.io.text import TIME_UNITS, TraceFile, length, read
from phoeniks.types import Layer, LayerStack, ThicknessResult, THzData
from phoeniks.utils.analytical import get_initial_refractive_index

_HZ = {"Hz": 1.0, "GHz": 1e9, "THz": 1e12}


def _quantity(value: str) -> float:
    number, unit = value.split(" ")
    return float(number) * (TIME_UNITS | _HZ)[unit]


def _span(value: str) -> tuple[float, float]:
    """"low to high", with an optional unit after high."""
    low, high = value.split(" to ")
    scale = (TIME_UNITS | _HZ)[high.split(" ")[1]] if " " in high else 1.0
    return float(low) * scale, float(high.split(" ")[0]) * scale


def replay(result: Path, session_folder: Path, files: dict[str, Path] | None = None) -> THzData:
    """The result of the file at result, computed again.

    session_folder is where the header's paths start, see the result file doc. files maps a role to its input where the
    input is kept elsewhere."""
    h = read(result).header
    files = files or {}

    def trace(role):
        table = read(files.get(role, session_folder / h[f"{role}_file"]))
        assert table.sha256 == h[f"{role}_sha256"], f"{role}: not the file the header names"
        return table.trace(int(h[f"{role}_time_column"]) - 1,
                           int(h[f"{role}_amplitude_column"]) - 1, h[f"{role}_time_unit"])

    known: dict[str, np.ndarray] = {}
    number = 1
    while f"known_material{number}" in h:
        name = h[f"known_material{number}"]
        if f"known_material{number}_file" in h:
            path = session_folder / h[f"known_material{number}_file"]
            assert hashlib.sha256(path.read_bytes()).hexdigest() == h[f"known_material{number}_sha256"]
            known[name] = load_material(path)
        else:
            known[name] = np.array([[float(h[f"known_material{number}_n"]),
                                     float(h[f"known_material{number}_k"])]])
        number += 1
    n_ambient = float(known[h["ambient"]][0, 0])

    def stack(role):
        layers, number = [], 1
        while f"{role}_layer{number}_material" in h:
            name = h[f"{role}_layer{number}_material"]
            layers.append(Layer(name, length(h[f"{role}_layer{number}_thickness"]),
                                "solve" if name == h["material"] else known[name]))
            number += 1
        return LayerStack(layers=layers, n_ambient=n_ambient) if layers else None

    (t_ref, ref), (t_sam, sam) = trace("reference"), trace("sample")
    data = load((t_ref, ref), (t_sam, sam),
                reference_time_offset=_quantity(h["reference_time_offset"]),
                sample_time_offset=_quantity(h["sample_time_offset"]))
    (start_ref, stop_ref), (start_sam, stop_sam) = (_span(h["time_cut_reference"]),
                                                    _span(h["time_cut_sample"]))
    data = cut_time(data, start_ref=start_ref, stop_ref=stop_ref, start_sam=start_sam,
                    stop_sam=stop_sam)
    if h["max_frequency"] == "none":
        data = interpolate(data, resample=False)
    else:
        data = interpolate(data, max_frequency=_quantity(h["max_frequency"]))
    if h["echo_n_range"] != "none":
        n_min, n_max = _span(h["echo_n_range"])
        data = analyze_echoes(data, n_min=n_min, n_max=n_max, max_echoes=int(h["max_echoes"]),
                              main_pulse_half_width=float(h["echo_main_pulse_half_width"]),
                              n_ambient=n_ambient)
    data = window(data, auto_detect=False, window_start=_quantity(h["window_start"]),
                  window_end=_quantity(h["window_end"]), t_rolloff=_quantity(h["window_rolloff"]))
    data = calculate_fft(data, n=int(h["fft_length"]),
                         noise_start=_quantity(h["noise_from"]),
                         freq_min=None if h["freq_min"] == "none" else _quantity(h["freq_min"]))
    data.windowed.freq_range = _span(h["band"])

    data.thickness = ThicknessResult(value=length(h["start_thickness"]), method="header")
    phase = h["start_phase_range"]
    data = get_initial_refractive_index(data, correct_phase=phase != "none",
                                        correct_phase_range=None if phase == "none" else _span(phase),
                                        n_ambient=n_ambient)
    config = OptimizationConfig(
        error_function=h["error_function"], optimizer=h["optimizer"],
        n_bounds=_span(h["n_bounds"]), k_bounds=_span(h["k_bounds"]),
        freq_step=int(h["freq_step"]), filter_starts=h["start_filter_n"] != "none",
        n_eff=None if h["start_filter_n"] == "none" else float(h["start_filter_n"]))
    # The stacks and the echoes the model held come from the header, for a slab as well
    return optimize_refractive_index(data, layer_stack=stack("sample"), reference_stack=stack("reference"),
                                     config=config, n_ambient=n_ambient,
                                     max_echoes=int(h["model_echoes"]))


def assert_rederived(result: Path, session_folder: Path, files: dict[str, Path] | None = None) -> THzData:
    """Replay the file and check every number of it, bit for bit, and the model it names."""
    data = replay(result, session_folder, files)
    table: TraceFile = read(result)
    h = table.header
    used = data.optimized
    assert used.n_echoes == int(h["model_echoes"])
    assert used.model_paths == int(h["model_paths"])
    assert used.model_reference_paths == (int(h["model_reference_paths"])
                                          if "model_reference_paths" in h else None)
    # replay cannot set these, so the header's have to be the ones phoeniks prunes with
    assert repr(float(used.amplitude_cutoff)) == h["path_amplitude_cutoff"]
    assert _quantity(h["path_amplitude_frequency"]) == used.amplitude_frequency
    assert _quantity(h["path_time_cutoff"]) == used.time_cutoff
    # The frequency column is written for reading, to the shortest number: each row is the grid
    # frequency it names to well within a grid step
    freq_thz = table.column("frequency").values
    rows = np.searchsorted(data.freq_thz, freq_thz * (1 - 1e-12))
    np.testing.assert_allclose(data.freq_thz[rows], freq_thz, rtol=1e-12)
    for column in table.columns[1:]:
        np.testing.assert_array_equal(getattr(data, column.name)[rows], column.values,
                                      err_msg=f"{column.name} of {result.name}")
    return data
