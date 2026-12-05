"""The two rail answers, built once and reachable from either transport.

The extraction runs both directly inside a request and inside the worker process,
so it lives here rather than in a route. Nothing in this module imports the web
framework, which is what lets the worker import it.
"""

from __future__ import annotations

import tempfile
import time as timer
from pathlib import Path

import readings as readings_module
import serialize
from pipeline import (
    config_from,
    estimate_thickness,
    extraction_stage,
    main_pulse,
    prepare_spectrum,
    pulse_index,
    refine_side_by_side,
    signal_stage,
    window_override,
)

from phoeniks.thickness import LOCAL_ALGORITHMS


def preprocess_result(data, params: dict) -> dict:
    """The preprocessing step: the traces on their common grid, and the two readings on it."""
    started = timer.perf_counter()
    time = data.interpolated.time
    top = 1 / (2 * (time[1] - time[0]))
    noise_thz = params.get("noise_from_thz")
    if noise_thz is not None and noise_thz * 1e12 >= top:
        raise ValueError(f"f_n = {noise_thz:g} THz leaves no noise to read: it has to lie below "
                         f"{top / 1e12:.3g} THz, the highest frequency these traces hold.")
    return {
        "plot": serialize.trace_payload(data),
        "readings": readings_module.as_dicts(
            readings_module.preprocess_readings(data, max_frequency(params))),
        "elapsed_ms": round(1e3 * (timer.perf_counter() - started), 1),
    }


def pulse_result(data, params: dict, echoes) -> dict:
    """The main pulse step: the pulse's width and extent on the preprocessed traces, the
    reference laid over the sample, the readings on it, and what the echo analysis found
    with this extent."""
    started = timer.perf_counter()
    pulse = main_pulse(data, config_from(params))
    return {
        "plot": serialize.pulse_payload(data, pulse, echoes),
        "readings": readings_module.as_dicts(
            readings_module.pulse_readings(pulse, echoes, params.get("echo_n_max", 8.0))),
        "elapsed_ms": round(1e3 * (timer.perf_counter() - started), 1),
    }


def max_frequency(params: dict) -> float:
    """The highest frequency preprocessing keeps, in Hz: twice where the noise starts, or the
    library's 30 THz when that is not set."""
    noise_thz = params.get("noise_from_thz")
    return 30e12 if noise_thz is None else 2 * noise_thz * 1e12


def signal_result(traces: tuple, params: dict, data=None) -> dict:
    """Rail steps one and two: what the echo analysis found, and the window on it."""
    started = timer.perf_counter()
    cfg = config_from(params)
    if data is None:
        data = signal_stage(*traces, cfg, max_frequency(params))
    data.config = cfg

    override = window_override(params)
    suggested = (data.echoes.window_start_suggestion, data.echoes.window_end_suggestion)
    effective = override if override is not None else suggested
    rolloff = params.get("t_rolloff_ps", 5.0) * 1e-12

    return {
        "plot": serialize.signal_payload(data, window=override, t_rolloff=rolloff),
        "readings": readings_module.as_dicts(
            readings_module.signal_readings(data)),
        "window_readings": readings_module.as_dicts(
            readings_module.window_readings(data, effective[0], effective[1], rolloff)),
        "elapsed_ms": round(1e3 * (timer.perf_counter() - started), 1),
    }


def extraction_result(traces: tuple, params: dict, data=None, report=None,
                      header: dict | None = None, on_frequency=None, on_band=None,
                      keep: bool = False) -> dict:
    """The extraction step: n and alpha at the given thickness, and the file to save.

    traces is (reference time, reference, sample time, sample), used when data is not
    given. A thickness has to be in force, typed or taken from the data. header holds what
    the result file says about the inputs, which only the server knows. The file is written
    here, right after the fit, so what is saved is always the result on the screen.

    `report` is called with a stage name as the work moves through the pipeline. In
    a request there is nobody to tell, and in the worker it goes down the queue.

    keep adds "kept", what result_file needs to write the file again with other columns or
    on the full grid. A job holds it on the server, it never reaches the page.
    """
    def announce(stage: str) -> None:
        if report is not None:
            report(stage)

    if params.get("thickness_mm") is None:
        raise ValueError("no thickness in force: type the measured one, or take it from the data")
    started = timer.perf_counter()
    cfg = config_from(params)
    if data is None:
        announce("reading the traces")
        data = signal_stage(*traces, cfg, max_frequency(params))

    origin = params.get("thickness_origin")
    method = params.get("thickness_chain") or (
        params.get("thickness_method", "quasi_space") if origin == "spectrum"
        else "analyze_echoes" if origin == "echo"
        else "provided by user")
    data = extraction_stage(data, params["thickness_mm"] * 1e-3, cfg, report=report,
                            thickness_method=method, on_frequency=on_frequency,
                            on_band=on_band)

    announce("done")
    out = {
        "plot": serialize.extraction_payload(data),
        "csv": result_file(data, params, header or {}),
        "grid": grid_summary(data),
        "readings": readings_module.as_dicts(readings_module.extraction_readings(data)),
        "elapsed_ms": round(1e3 * (timer.perf_counter() - started), 1),
    }
    if keep:
        out["kept"] = {"data": data, "params": params, "header": header or {}}
    return out


def grid_summary(data) -> dict:
    """The two grids the result file can be written on, as the save step offers them."""
    step, spacing = data.adapted_grid
    low, high = data.freq_range
    rows = int(((data.frequency >= low) & (data.frequency <= high)).sum())
    return {"step": step, "adapted_ghz": spacing / 1e9, "adapted_rows": -(-rows // step),
            "full_ghz": float(data.frequency[1] - data.frequency[0]) / 1e9, "full_rows": rows}


def result_file(data, params: dict, header: dict, columns: tuple[str, ...] = ("alpha",),
                full_grid: bool = False) -> str:
    """The result as phoeniks.THzData.to_csv writes it, with what the screen knows added."""
    override = window_override(params)
    # float(), because the repr of a NumPy scalar is np.float64(...), not a number
    start, end = (float(t) for t in override or (data.echoes.window_start_suggestion,
                                                  data.echoes.window_end_suggestion))
    # The library says user for a provided thickness and algorithm for one it found. Only a
    # value read from the sample file's header needs saying here.
    extra = ({"sample_layer1_thickness_source": "file"}
             if params.get("thickness_origin") == "sample file header" else {}) | header
    noise = params.get("noise_from_thz")
    extra |= {
        "max_frequency": f"{max_frequency(params) / 1e12!r} THz",
        # The library's default reads the noise from the upper half of the spectrum
        "noise_from": f"{float(data.frequency[-1]) / 2e12 if noise is None else noise!r} THz",
        "noise_from_source": ("default" if noise is None or params.get("noise_from_default")
                              else "user"),
        "echo_n_range": f"{params.get('echo_n_min', 1.3)!r} to {params.get('echo_n_max', 8.0)!r}",
        "max_echoes": str(params.get("max_echoes", 5)),
        # The flat region on the sample. The reference's window is the same one shifted by
        # the delay between the two pulses.
        "window_start": f"{start!r} s",
        "window_end": f"{end!r} s",
        "window_source": "user" if override else "algorithm",
        "window_rolloff": f"{float(data.config.window.t_rolloff)!r} s",
    }
    if params.get("freq_low_floor_thz") is not None:
        extra["band_floor"] = f"{params['freq_low_floor_thz']!r} THz"
    with tempfile.TemporaryDirectory() as folder:
        path = data.to_csv(Path(folder) / "results.csv", material=params.get("material")
                           or "material", columns=columns, full_grid=full_grid,
                           header_extra=extra)
        return path.read_text(encoding="utf-8")


def thickness_result(traces: tuple, params: dict, data=None) -> dict:
    """What the data says its own thickness is, next to the other estimates.

    Cheap enough to answer inside a request: windowing, transforming and the
    quasi-space peak together cost well under a second, because none of it runs the
    per-frequency optimizer.
    """
    started = timer.perf_counter()
    cfg = config_from(params)
    if data is None:
        data = signal_stage(*traces, cfg, max_frequency(params))
    data.config = cfg

    # The spectrum is asked only when the person asks for it. A value it gave before comes
    # back with the request, so the readings keep it without running the method again.
    method = params.get("thickness_method", "quasi_space")
    computed = params.get("compute_spectrum", True)
    debug = None
    if computed:
        value, method, debug = estimate_thickness(data, cfg, method)
        spectrum = None if value != value else value  # nan is how the library says "not found"
    else:
        spectrum = None if params.get("spectrum_mm") is None else params["spectrum_mm"] * 1e-3
        computed = spectrum is not None

    # The entered value, from the person or the file header, whichever route is in force.
    # Nothing entered is a valid state: the thickness then has to come from the data.
    # A caller that sends only thickness_mm with the typed route means that value.
    source = params.get("thickness_source")
    entered = params.get("entered_mm")
    typed = source not in ("spectrum", "echo")
    if entered is None and typed:
        entered = params.get("thickness_mm")
    entered = None if entered is None else entered * 1e-3
    echo = data.echoes.d
    # The entered value is compared only while it is the seed in force
    estimates = {"entered": entered if typed else None, "echo": echo, "spectrum": spectrum}
    seed = {"spectrum": spectrum, "echo": echo}.get(source, entered)
    # Only the scale the spread between the estimates is measured against. The thickness the
    # extraction uses is never filled in here: nothing in force means it refuses to run.
    live = seed or entered or spectrum or echo

    # The index qs_scheller would place its window with is taken at the seed in force
    return {
        "spectrum_um": None if spectrum is None else spectrum * 1e6,
        "echo_um": None if echo is None else echo * 1e6,
        "pulse_index": None if not seed else pulse_index(data, cfg, seed),
        "quasi_space": None if debug is None else serialize.quasi_space_payload(debug),
        "method": method,
        "readings": readings_module.as_dicts(
            readings_module.thickness_readings(estimates, live, spectrum_asked=computed)),
        "elapsed_ms": round(1e3 * (timer.perf_counter() - started), 1),
    }


def refine_result(traces: tuple, params: dict, data=None, report=None) -> dict:
    """The thickness step's second layer: the chosen local algorithms from the seed in force,
    and the median of those that returned a value, quasi-space's among them when asked.

    The seed is the quasi-space value the step computed on entry, the echo analysis's, or the
    entered one.
    qs_scheller places its window with the typed index, or the one the pulse delay implies
    at the seed. report(done, total, entry) is called after each algorithm.
    """
    cfg = config_from(params)
    if data is None:
        data = signal_stage(*traces, cfg, max_frequency(params))
    data.config = cfg
    source = params.get("thickness_source")
    if source == "echo":
        seed = data.echoes.d
        if not seed:
            raise ValueError("no seed: the echo analysis found no echo to time, "
                             "take another seed")
    else:
        seed_mm = params.get("spectrum_mm") if source == "spectrum" else params.get("entered_mm")
        if not seed_mm:
            raise ValueError("no seed: quasi-space found no value, enter a thickness instead")
        seed = seed_mm * 1e-3
    # Windowed and transformed once, for the index below and for every algorithm
    prepared = prepare_spectrum(data, cfg)
    typed = params.get("n_guess")
    n_guess = typed if typed else pulse_index(data, cfg, seed, prepared)
    algorithms = [name for name in LOCAL_ALGORITHMS if name in params.get("thickness_algorithms", [])]
    voting = bool(params.get("quasi_space_in_median"))
    if not algorithms and not voting:
        raise ValueError("nothing in the median: tick a local algorithm or quasi-space, "
                         "or bypass the refinement")
    done = []

    def each(name, entry):
        done.append(entry)
        if report is not None:
            report(len(done), len(algorithms), list(done))

    votes = None
    if voting:
        qs_mm = params.get("spectrum_mm")
        votes = {"quasi_space": qs_mm * 1e-3 if qs_mm else None}
    seeded_by = {"spectrum": "quasi_space", "echo": "analyze_echoes"}.get(source, "entered value")
    out = refine_side_by_side(prepared, seed, algorithms, n_guess,
                              (params.get("echo_n_min", 1.3), params.get("echo_n_max", 8.0)),
                              seeded_by, report=each, votes=votes)
    return out | {"seed_m": seed, "n_guess": n_guess,
                  "n_guess_origin": "entered" if typed else "pulse delay"}
