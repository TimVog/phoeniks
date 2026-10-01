"""Turning `THzData` into the JSON the browser plots.

What crosses this boundary is data, never a figure. matplotlib stays in
`phoeniks.plot` for export and archive figures, the browser draws the interactive
version, and both are renderers over the same dataclasses. That is what keeps the
library free of any knowledge that this webapp exists.

Nothing here decides how anything looks. Colours, axes and layout are the frontend's
business, and a reader of this module should not be able to tell what the plot looks
like.
"""

from __future__ import annotations

import numpy as np

from phoeniks.types import THzData

PS = 1e12   # seconds to picoseconds
THZ = 1e12  # hertz to terahertz


def _series(x: np.ndarray, significant: int = 6) -> list:
    """A float array as JSON, with NaN and inf sent as null.

    Plotly reads null as a gap in the line, which is what an out-of-band or failed
    frequency point actually is. Passing a raw NaN through would be invalid JSON.

    Rounding is to significant digits rather than decimal places, because the unit
    of an incoming trace is whatever the instrument wrote. Volts and nanoamps are
    both plausible, and a fixed number of decimals would quietly flatten one of them
    to a constant.
    """
    x = np.asarray(x, dtype=float)
    finite = x[np.isfinite(x)]
    scale = np.max(np.abs(finite)) if finite.size and np.max(np.abs(finite)) > 0 else 1.0
    decimals = significant - 1 - int(np.floor(np.log10(scale)))
    x = np.round(x, decimals)
    return [None if not np.isfinite(v) else float(v) for v in x]


def loaded_payload(t_ref: np.ndarray, ref: np.ndarray, t_sam: np.ndarray,
                   sam: np.ndarray) -> dict:
    """The two traces as they were loaded, each on its own time axis, nothing done to them."""
    return {
        "reference_time_ps": _series(t_ref * PS),
        "reference": _series(ref),
        "sample_time_ps": _series(t_sam * PS),
        "sample": _series(sam),
    }


def trace_payload(data: THzData) -> dict:
    """The two traces on their common grid, before anything is searched in them."""
    interpolated = data.interpolated
    return {
        "time_ps": _series(interpolated.time * PS),
        "reference": _series(interpolated.ref_time_signal),
        "sample": _series(interpolated.sam_time_signal),
    }


def signal_payload(data: THzData,
                   window: tuple[float, float] | None = None,
                   t_rolloff: float = 5e-12) -> dict:
    """The time domain view: traces, what the echo search did, and what it found.

    The overlay is the whole point of the pane. The search bounds say where the
    detector was allowed to look, the mask says what it excluded, and the rejected
    peaks say what it found and threw away, with the reason attached. On a static
    figure none of that is worth drawing, because it needs a zoom to read.

    The window is sent twice when it has been overridden: `window_ps` is the one in
    force and `suggested_ps` is what the echo analysis proposed. Drawing both is
    what keeps an input distinguishable from an output once the user has moved an
    edge by hand.
    """
    interpolated = data.interpolated
    echoes = data.echoes
    debug = echoes.debug
    suggested = (echoes.window_start_suggestion, echoes.window_end_suggestion)
    effective = window if window is not None else suggested

    time_ps = interpolated.time * PS
    payload = {
        "time_ps": _series(time_ps),
        "reference": _series(interpolated.ref_time_signal),
        "sample": _series(interpolated.sam_time_signal),
        "echo_times_ps": _series(echoes.echo_times * PS),
        "echo_amplitudes": _series(echoes.echo_amplitudes),
        "window_ps": [float(effective[0] * PS), float(effective[1] * PS)],
        "suggested_ps": [float(suggested[0] * PS), float(suggested[1] * PS)],
        "t_rolloff_ps": float(t_rolloff * PS),
        "main_pulse_ps": [
            float((debug.sam_peak_time - 2.0 * debug.pulse_width) * PS),
            float((debug.sam_peak_time + 2.0 * debug.pulse_width) * PS),
        ],
        "pulse_width_ps": float(debug.pulse_width * PS),
        "rejected": [],
        "search_ps": None,
        "residual": None,
    }

    if debug.search_start is not None:
        payload["search_ps"] = {
            "start": float(debug.search_start * PS),
            "end_first": float(debug.search_end_first * PS),
            "end_full": float(debug.search_end_full * PS),
        }

    if debug.residual is not None:
        payload["residual"] = _series(debug.residual)

    for peak in debug.rejected_peaks or []:
        payload["rejected"].append({
            "echo_num": peak["echo_num"],
            "expected_ps": float(peak["expected_time"] * PS),
            "time_ps": None if peak["time"] is None else float(peak["time"] * PS),
            "amplitude": None if peak["amplitude"] is None else float(peak["amplitude"]),
            "reason": peak["reason"],
        })

    return payload


def extraction_payload(data: THzData) -> dict:
    """The frequency domain view: n and alpha over the usable band.

    Points outside the band are sent as null rather than dropped, so the frequency
    axis stays the same array as the in-band one and the gap is visible as a gap.
    """
    lo, hi = data.freq_range
    freq = data.frequency
    band = (freq >= lo) & (freq <= hi)

    n = np.where(band, data.n, np.nan)
    alpha = np.where(band, data.alpha, np.nan)

    return {
        "freq_thz": _series(freq / THZ),
        "n": _series(n),
        "alpha": _series(alpha),
        "band_thz": [float(lo / THZ), float(hi / THZ)],
        "thickness_um": float(data.thickness_m * 1e6),
    }
