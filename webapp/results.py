"""The two rail answers, built once and reachable from either transport.

The extraction runs both directly inside a request and inside the worker process,
so it lives here rather than in a route. Nothing in this module imports the web
framework, which is what lets the worker import it.
"""

from __future__ import annotations

import time as timer

import readings as readings_module
import serialize
from pipeline import (
    config_from,
    estimate_thickness,
    extraction_stage,
    signal_stage,
    window_override,
)


def signal_result(traces: tuple, params: dict, data=None) -> dict:
    """Rail steps one and two: what the echo analysis found, and the window on it."""
    started = timer.perf_counter()
    cfg = config_from(params)
    if data is None:
        data = signal_stage(*traces, cfg)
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


def extraction_result(traces: tuple, params: dict, data=None, report=None) -> dict:
    """Rail step three: n and alpha at the given thickness.

    traces is (reference time, reference, sample time, sample), used when data is not
    given. A thickness has to be in force, typed or taken from the data.

    `report` is called with a stage name as the work moves through the pipeline. In
    a request there is nobody to tell, and in the worker it goes down the queue.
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
        data = signal_stage(*traces, cfg)

    data = extraction_stage(data, params["thickness_mm"] * 1e-3, cfg, report=report)

    announce("done")
    return {
        "plot": serialize.extraction_payload(data),
        "readings": readings_module.as_dicts(readings_module.extraction_readings(data)),
        "elapsed_ms": round(1e3 * (timer.perf_counter() - started), 1),
    }


def thickness_result(traces: tuple, params: dict, data=None) -> dict:
    """What the data says its own thickness is, next to the other estimates.

    Cheap enough to answer inside a request: windowing, transforming and the
    quasi-space peak together cost well under a second, because none of it runs the
    per-frequency optimizer.
    """
    started = timer.perf_counter()
    cfg = config_from(params)
    if data is None:
        data = signal_stage(*traces, cfg)
    data.config = cfg

    value, method = estimate_thickness(data, cfg, params.get("thickness_method", "quasi_space"))
    spectrum = None if value != value else value  # nan is how the library says "not found"

    # Nothing typed is a valid state: the thickness then has to come from the data.
    typed = None if params.get("thickness_mm") is None else params["thickness_mm"] * 1e-3
    estimates = {"typed": typed, "echo": data.echoes.d, "spectrum": spectrum}
    live = spectrum if (params.get("thickness_source") == "spectrum" and spectrum) else typed
    # Only the scale the spread between the estimates is measured against. The thickness the
    # extraction uses is never filled in here: nothing in force means it refuses to run.
    if live is None:
        live = spectrum

    return {
        "spectrum_um": None if spectrum is None else spectrum * 1e6,
        "method": method,
        "readings": readings_module.as_dicts(readings_module.thickness_readings(estimates, live)),
        "elapsed_ms": round(1e3 * (timer.perf_counter() - started), 1),
    }
