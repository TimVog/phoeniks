"""Running the phoeniks pipeline one stage at a time.

`phoeniks.extract()` is a single call from raw traces to n and alpha, which is the
right shape for a script and the wrong shape for a screen: the user cannot see what
the echo analysis found before deciding whether to trust the window it suggests.

Every stage is already exported from the package root and the facade is a thin chain
over them, so stopping in the middle needs nothing from the library. This module
splits the chain at the one place where a person has something to say.

    preprocess_stage  load, cut, interpolate
    echo_stage        analyze_echoes
    extraction_stage  window, fft, bandwidth, thickness, initial guess, optimize

The split is also the cost boundary. The signal stage is fast enough to re-run
whenever a field changes. The extraction stage is not, and it is the one that will
need a job running outside the request once thickness search reaches the screen.
"""

from __future__ import annotations

import multiprocessing as mp
import time
from concurrent.futures import ProcessPoolExecutor, as_completed

import numpy as np
from scipy.constants import c

import phoeniks
from phoeniks.config import (
    BandwidthConfig,
    EchoConfig,
    ExtractionConfig,
    OptimizeConfig,
    WindowConfig,
)
from phoeniks.extraction.optimization import OptimizationConfig
from phoeniks.thickness.extraction import extract_thickness
from phoeniks.thickness.offset_exponential import oe_thickness
from phoeniks.thickness.quasi_space import qs_scheller
from phoeniks.thickness.total_variation import tv_dorney, tv_goumarre, tv_pathbuilder
from phoeniks.types import ThicknessResult, THzData
from phoeniks.utils.analytical import get_initial_refractive_index
from phoeniks.utils.signal import find_time_delay, measure_pulse_width


def preprocess_stage(t_ref: np.ndarray,
                     ref: np.ndarray,
                     t_sam: np.ndarray,
                     sam: np.ndarray,
                     max_frequency: float = 30e12) -> THzData:
    """Both traces on one equidistant grid, the first thing done to what was loaded.

    Each trace keeps its own time axis, one file per measurement as an oscilloscope saves
    them, and interpolate() puts both on one grid. Data sampled finer than max_frequency
    needs is low-pass filtered and resampled. cut_time() without bounds keeps the traces
    whole.
    """
    data = phoeniks.load(t_ref, ref, t_sam, sam)
    data = phoeniks.cut_time(data)
    return phoeniks.interpolate(data, max_frequency=max_frequency)


def echo_stage(data: THzData, cfg: ExtractionConfig) -> THzData:
    """The echo analysis on preprocessed traces, leaving data.echoes with the detected
    echoes, the suggested window and the diagnostic overlay."""
    data = phoeniks.analyze_echoes(data,
                                   n_min=cfg.echo.n_min,
                                   n_max=cfg.echo.n_max,
                                   max_echoes=cfg.echo.max_echoes,
                                   main_pulse_half_width=cfg.echo.main_pulse_half_width)
    data.config = cfg
    return data


def signal_stage(t_ref: np.ndarray,
                 ref: np.ndarray,
                 t_sam: np.ndarray,
                 sam: np.ndarray,
                 cfg: ExtractionConfig,
                 max_frequency: float = 30e12) -> THzData:
    """Everything up to and including the echo analysis, for a caller holding raw traces."""
    return echo_stage(preprocess_stage(t_ref, ref, t_sam, sam, max_frequency), cfg)


def main_pulse(data: THzData, cfg: ExtractionConfig) -> dict:
    """The main pulse as the echo analysis will see it, from the preprocessed traces.

    The reference's FWHM is measured as analyze_echoes measures it, the sample's the same
    way for comparison, and the reference is placed onto the sample by the cross-correlation
    delay. The extent is the sample peak +- cfg.echo.main_pulse_half_width * the reference's
    width.
    """
    interpolated = data.interpolated
    time = interpolated.time
    ref, sam = interpolated.ref_time_signal, interpolated.sam_time_signal
    ref_fwhm = measure_pulse_width(time, ref)
    sam_fwhm = measure_pulse_width(time, sam)
    delay = find_time_delay(time, ref, sam)[0]
    half = cfg.echo.main_pulse_half_width
    peak = float(time[np.argmax(np.abs(sam))])
    return {"ref_fwhm": float(ref_fwhm), "sam_fwhm": float(sam_fwhm), "delay": float(delay),
            "width": float(ref_fwhm), "half_width": float(half), "peak": peak,
            "extent": (peak - half * ref_fwhm, peak + half * ref_fwhm)}


def extraction_stage(data: THzData,
                     thickness_m: float,
                     cfg: ExtractionConfig,
                     report=None,
                     thickness_method: str = "provided by user",
                     on_frequency=None,
                     on_band=None) -> THzData:
    """Window, transform, then extract n and alpha at the given thickness.

    thickness_method is what the result records as the thickness's origin: provided by user,
    or the name of the algorithm the value came from.

    Takes the output of `signal_stage`, so the echo analysis is not repeated. The
    window bounds come from the config when both are set, and otherwise from the
    suggestion the echo analysis already made.

    `report` is called with the name of each step as it starts. on_frequency goes to the
    optimizer, which calls it after every frequency with the count, the total, the frequency,
    n and k: that is what the live plot and the progress are, nothing estimated.
    """
    def announce(stage: str) -> None:
        if report is not None:
            report(stage)

    data = prepare_spectrum(data, cfg, report=report)
    # The band the optimizer will cover, known before its first frequency, so a live plot can
    # hold its frequency axis still while the curve grows
    if on_band is not None:
        on_band(*data.windowed.freq_range)

    announce("initial guess")
    data = get_initial_refractive_index(_with_thickness(data, thickness_m, thickness_method))

    announce("optimizing n and k")
    data = phoeniks.optimize_refractive_index(
        data,
        config=OptimizationConfig(error_function=cfg.optimize.error_function,
                                  optimizer=cfg.optimize.optimizer,
                                  n_bounds=cfg.optimize.n_bounds,
                                  k_bounds=cfg.optimize.k_bounds,
                                  freq_step=cfg.optimize.freq_step),
        on_frequency=on_frequency,
    )
    data.config = cfg
    return data


def _with_thickness(data: THzData, thickness_m: float, method: str) -> THzData:
    data.thickness = ThicknessResult(value=thickness_m, method=method)
    return data


def prepare_spectrum(data: THzData, cfg: ExtractionConfig, report=None) -> THzData:
    """Window, transform, and settle the usable band.

    Split out because it is the shared prefix of two different questions. Asking the
    data for a thickness needs a spectrum but no optimizer, and it is fast enough to
    answer while someone is looking at the screen.
    """
    def announce(stage: str) -> None:
        if report is not None:
            report(stage)

    announce("windowing")
    w = cfg.window
    if w.window_start is not None and w.window_end is not None:
        data = phoeniks.window(data,
                               auto_detect=False,
                               window_start=w.window_start,
                               window_end=w.window_end,
                               t_rolloff=w.t_rolloff)
    else:
        data = phoeniks.window(data, auto_detect=True, t_rolloff=w.t_rolloff)

    announce("transforming")
    data = phoeniks.calculate_fft(data)

    band, detected = cfg.bandwidth, data.windowed.freq_range
    if band.freq_range is not None:
        data.windowed.freq_range = band.freq_range
    elif band.freq_low_floor is not None and detected is not None and detected[0] < band.freq_low_floor:
        data.windowed.freq_range = (band.freq_low_floor, detected[1])

    return data


def estimate_thickness(data: THzData, cfg: ExtractionConfig, method: str) -> tuple[float, str, object]:
    """Ask the data itself for a thickness. Returns (metres, method, debug) or (nan, reason,
    debug), debug being what quasi-space looked at, or None.

    The library fails soft here, returning nan when the Fabry-Perot peak it needs is
    not there to be found, which happens on a sample that is too absorbing or too thin
    to ring. That is an answer and the screen shows it as one.
    """
    prepared = prepare_spectrum(data, cfg)
    # The index range of the main-pulse step bounds the search, as it does for every step
    result = extract_thickness(prepared, method=method, n_min=cfg.echo.n_min,
                               n_max=cfg.echo.n_max)
    return float(result.thickness.value), result.thickness.method, result.thickness.debug


# The local thickness algorithms, in the order the screen lists them, each seeded with d_guess.
# Search range and band are fixed. R is the search range a result has to stay inside: one
# within 5 % of its edge, or further from the seed, counts as failed. The TV ones have no search range of their own,
# their n range bounds them, so R only judges where they ended.
LOCAL_BAND = (0.2e12, 2.0e12)
LOCAL = {
    "oe": (0.20, lambda data, d, n, lo, hi: oe_thickness(
        data, d_guess=d, n_min=lo, n_max=hi, search_range=0.20)),
    "tv_dorney": (0.40, lambda data, d, n, lo, hi: tv_dorney(
        data, d_guess=d, freq_start=LOCAL_BAND[0], freq_end=LOCAL_BAND[1], n_min=lo, n_max=hi)),
    "tv_goumarre": (0.40, lambda data, d, n, lo, hi: tv_goumarre(
        data, d_guess=d, freq_start=LOCAL_BAND[0], freq_end=LOCAL_BAND[1], n_min=lo, n_max=hi)),
    "tv_pathbuilder": (0.20, lambda data, d, n, lo, hi: tv_pathbuilder(
        data, d_guess=d, n_min=lo, n_max=hi, search_range=0.20)),
    "qs_scheller": (0.20, lambda data, d, n, lo, hi: qs_scheller(
        data, d_guess=d, n_guess=n, freq_range=LOCAL_BAND, n_min=lo, n_max=hi, search_range=0.20)),
}


def pulse_index(data: THzData, cfg: ExtractionConfig, d_m: float) -> float:
    """The index the pulse delay implies at thickness d: 1 + c * dt / d. Good to the few
    percent qs_scheller needs to place its window, and measurable on any sample."""
    prepared = prepare_spectrum(data, cfg)
    w = prepared.windowed
    dt = find_time_delay(w.time, w.ref_time_signal, w.sam_time_signal)[0]
    return float(1.0 + c * dt / d_m)


def run_local(name: str, data: THzData, seed_m: float, n_guess: float,
              n_range: tuple[float, float]) -> dict:
    """One local algorithm from the seed, as the tree shows it: its thickness or why it has
    none, the time it took, and every thickness it tried with its cost. Module level, so a
    process pool can run it."""
    reach, run = LOCAL[name]
    started = time.perf_counter()
    d, reason, trials = None, "", []
    try:
        result = run(data, seed_m, n_guess, *n_range).thickness
        d, trials = float(result.value), list(result.trials or [])
    except Exception as error:  # an algorithm that raises is one that returned nothing
        reason = str(error) or type(error).__name__
    if d is not None and not np.isfinite(d):
        d, reason = None, "no minimum found"
    if d is not None and abs(d / seed_m - 1) >= 0.95 * reach:
        d, reason = None, f"ended at the edge of its range, {d * 1e3:.4f} mm"
    # qs_scheller scores a failed trial 1e10, which would flatten the rest of its cost pane
    finite = [(t, cost) for t, cost in trials if np.isfinite(cost) and cost < 1e10]
    return {"name": name, "d_m": d, "reason": reason,
            "seconds": round(time.perf_counter() - started, 2),
            "trials": [[t, cost] for t, cost in finite]}


def refine_thickness(data: THzData, cfg: ExtractionConfig, seed_m: float,
                     algorithms: list[str], n_guess: float, n_range: tuple[float, float],
                     report=None, votes: dict[str, float | None] | None = None) -> dict:
    """Run the chosen local algorithms from one seed, side by side in their own processes,
    and take the median of those that returned a value.

    votes are thicknesses that join the median without running here, by name, None for one
    that found nothing: quasi-space's, computed on entering the step. They come first.
    Stands in for the library function the thickness design describes (seed, refine,
    median), until that exists. report(name, entry) is called as each one finishes.
    Returns {"values": [entry per vote and algorithm, in the order asked], "median_m"}.
    """
    entries = {}
    _run_all(data, cfg, seed_m, algorithms, n_guess, n_range, entries, report)
    given = [{"name": name, "d_m": d, "reason": "" if d is not None else "no value found",
              "seconds": 0.0, "trials": []} for name, d in (votes or {}).items()]
    values = given + [entries[name] for name in algorithms]
    found = [v["d_m"] for v in values if v["d_m"] is not None]
    return {"values": values, "median_m": float(np.median(found)) if found else None}


def _run_all(data, cfg, seed_m, algorithms, n_guess, n_range, entries, report) -> None:
    """The algorithms side by side, each in its own process, into entries as they finish."""
    if not algorithms:
        return
    prepared = prepare_spectrum(data, cfg)
    pool = ProcessPoolExecutor(max_workers=len(algorithms), mp_context=mp.get_context("spawn"))
    with pool:
        futures = {pool.submit(run_local, name, prepared, seed_m, n_guess, n_range): name
                   for name in algorithms}
        for future in as_completed(futures):
            entry = future.result()
            entries[entry["name"]] = entry
            if report is not None:
                report(entry["name"], entry)


def config_from(params: dict) -> ExtractionConfig:
    """Map the flat screen form onto the library's nested config.

    The flattening is deliberate. A screen field is one number with one label, and
    which config section it lands in is not the user's problem.

    Takes a plain dict rather than the request model, so that the worker process can
    call it without importing the web framework.
    """
    rolloff = params.get("t_rolloff_ps", 5.0) * 1e-12
    window = WindowConfig(t_rolloff=rolloff)
    if params.get("window_start_ps") is not None and params.get("window_end_ps") is not None:
        window = WindowConfig(auto_detect=False,
                              window_start=params["window_start_ps"] * 1e-12,
                              window_end=params["window_end_ps"] * 1e-12,
                              t_rolloff=rolloff)
    floor_thz = params.get("freq_low_floor_thz", 0.2)
    return ExtractionConfig(
        echo=EchoConfig(n_min=params.get("echo_n_min", 1.3),
                        n_max=params.get("echo_n_max", 8.0),
                        max_echoes=params.get("max_echoes", 5),
                        main_pulse_half_width=params.get("main_pulse_half_width", 2.0)),
        window=window,
        bandwidth=BandwidthConfig(freq_low_floor=None if floor_thz is None else floor_thz * 1e12),
        optimize=OptimizeConfig(n_bounds=(params.get("n_min", 1.3), params.get("n_max", 8.0))),
    )


def window_override(params: dict) -> tuple[float, float] | None:
    """The window bounds in seconds, or None to keep the echo analysis suggestion."""
    if params.get("window_start_ps") is None or params.get("window_end_ps") is None:
        return None
    return (params["window_start_ps"] * 1e-12, params["window_end_ps"] * 1e-12)
