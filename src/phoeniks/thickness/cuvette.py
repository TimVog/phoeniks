"""The gap of a cuvette, from the empty cuvette measured against the ambient medium (air, nitrogen, ...).

A cuvette here is any two windows with a gap between them, of equal or different thickness.

The gap between the windows rings as a Fabry-Perot fringe in the transfer function's magnitude,
with a period of c / (2 gap). The magnitude does not change when the time zero moves between the
two measurements, a moved delay line for example, which the phase would carry. So the gap is
fitted to |H| alone: for each trial gap, PathBuilder models the cuvette with the echoes the trace
holds, and the windows' n and k (k rising in proportion to frequency) are fitted to log|H|.

The windows' n found on the way is less reliable than the gap: in a focused beam, thick windows
shift the focus and change what reaches the detector, which the magnitude takes for Fresnel
losses. The gap sits in the fringe's period, which that leaves alone.
"""
import logging
from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import least_squares, minimize_scalar

from .._warn import warn
from ..config import ExtractionConfig
from ..extraction.path_builder import PathBuilder, PathBuilderConfig
from ..preprocessing.windowing import echo_cutoff
from ..types import FoundThickness, Layer, LayerStack

logger = logging.getLogger(__name__)


@dataclass
class CuvetteGap:
    """What cuvette_gap found.

    Attributes
    ----------
    value : float
        The gap in (m), NaN when none was found.
    n_window : float
        The windows' index fitted at that gap, constant over frequency.
    k_window_slope : float
        The windows' k per THz, k = k_window_slope * f / (1 THz).
    misfit : float
        The rms of log|H_model| - log|H| over the band at that gap.
    trials : list of (gap in m, misfit)
        Every gap tried, for a plot of the misfit against the gap.
    reason : str
        Why no gap was found, empty when one was.
    thickness : FoundThickness | None
        The gap as a Layer takes it: value, with how it was found and from which two traces, which
        a saved result states. None when no gap was found.
    """
    value: float
    n_window: float
    k_window_slope: float
    misfit: float
    trials: list[tuple[float, float]] = field(default_factory=list)
    reason: str = ""
    thickness: FoundThickness | None = None


def cuvette_gap(reference, sample, front: float, back: float, gap_range: tuple[float, float], *,
                config: ExtractionConfig | None = None, n_bounds: tuple[float, float] = (1.3, 5.0),
                points: int = 200, coarse: int = 16, max_echoes: int = 3) -> CuvetteGap:
    """The gap of a cuvette from |H| of the empty cuvette (sample) against the ambient medium alone
    (reference), which also fills the gap. Found before the measurements are described with their
    layers, which need it: Layer("air", gap.thickness), the ambient medium filling the gap.

    Parameters
    ----------
    reference, sample : Measurement | Trace
        The measurement through the ambient medium, and through the empty cuvette, with their
        time offsets and cuts. Their layers, if any, are not used.
    config : ExtractionConfig | None
        How the two are prepared and the ambient medium, as for extract(). Its window has to be
        given (config.window.window_start and window_end): the search reads |H| alone and runs
        no echo analysis to suggest one.
    front, back : float
        The thickness of the front and the back window in (m).
    gap_range : (float, float)
        The gaps searched in (m), around the spacer's nominal value. It has to hold the gap: in a
        range without it, the fringe still fits some gap best, at a misfit well above the true
        one's (plot trials). A minimum on its edge counts as no gap.
    n_bounds : (float, float)
        The windows' index range. Default (1.3, 5.0).
    points : int
        About how many frequencies of the band the fit takes. Default 200.
    coarse : int
        Gaps tried evenly over gap_range before the minimum is refined. Default 16.
    max_echoes : int
        Echo levels the model holds, those inside the trace. Default 3.
    """
    from ..facade import Measurement, prepare
    cfg = config if config is not None else ExtractionConfig()
    if cfg.window.window_start is None or cfg.window.window_end is None:
        raise ValueError("cuvette_gap needs the window in config: window_start and window_end.")
    n_ambient = cfg.ambient.n
    # |H| alone: no echo timing, so a moved time zero, which would turn the delay negative, is
    # no obstacle. The window comes from config.
    data = prepare(reference, sample, cfg, echoes=False)
    low, high = gap_range
    if not 0 < low < high:
        raise ValueError(f"gap_range must be two increasing positive lengths, got {gap_range!r}.")
    w = data.windowed
    band = np.flatnonzero((w.frequency >= w.freq_range[0]) & (w.frequency <= w.freq_range[1]))
    band = band[::max(1, len(band) // points)]
    omega, h = w.circular_frequency[band], w.measured_transfer_function[band]
    f_thz = w.frequency[band] / 1e12
    cutoff = echo_cutoff(data)
    trials: list[tuple[float, float]] = []
    fits: dict[float, np.ndarray] = {}
    start = [float(np.mean(n_bounds)), 0.005]

    n_expected: list[float | None] = [None]

    def misfit(gap: float) -> float:
        cuvette = LayerStack([Layer("window", front, "solve"),
                           Layer("gap", gap, np.array([[n_ambient, 0.0]])),
                           Layer("window", back, "solve")], n_ambient=n_ambient)
        model = PathBuilder(cuvette, PathBuilderConfig(max_echoes=max_echoes, time_cutoff=cutoff, n_bounds=n_bounds,
                                                    n_expected=n_expected[0],
                                                    amplitude_cutoff=1e-4)).build_transfer_function()

        def residual(p):
            return np.log(np.abs(model(omega, p[0], p[1] * f_thz))) - np.log(np.abs(h))
        # The windows' own echoes, when the trace holds them, make |H| ring in n with a period of
        # about c / (2 f d): a fit started anywhere ends in a side minimum. n is scanned first,
        # in steps well below that period, and the best point refined.
        n_grid = np.arange(min(n_bounds), max(n_bounds), 0.002)[:, None]
        scan = np.log(np.abs(model(omega[None, :], n_grid, start[1] * f_thz[None, :]))) - np.log(np.abs(h))
        start[0] = float(n_grid[int(np.argmin(np.mean(scan ** 2, axis=1))), 0])
        fit = least_squares(residual, x0=start, bounds=([min(n_bounds), -0.05], [max(n_bounds), 0.5]))
        start[1] = float(fit.x[1])
        value = float(np.sqrt(np.mean(fit.fun ** 2)))
        trials.append((float(gap), value))
        fits[float(gap)] = fit.x
        return value

    # Which echoes the trace holds depends on the windows' index: unknown, the model keeps every
    # echo the lowest index in n_bounds would bring inside, and may hold one the trace does not.
    # A second scan times the echoes with the index the first one found.
    grid = np.linspace(low, high, coarse)
    rms = np.array([misfit(g) for g in grid])
    n_expected[0] = float(fits[float(grid[int(np.argmin(rms))])][0])
    trials.clear()
    rms = np.array([misfit(g) for g in grid])
    best = int(np.argmin(rms))
    if best in (0, len(grid) - 1):
        reason = f"ended at the edge of its range, {grid[best] * 1e6:.1f} um"
        warn(logger, f"cuvette_gap found no gap: {reason}")
        return CuvetteGap(np.nan, np.nan, np.nan, float(rms[best]), sorted(trials), reason)
    refined = minimize_scalar(misfit, bounds=(grid[best - 1], grid[best + 1]), method="bounded",
                              options={"xatol": 0.1e-6})
    gap = float(refined.x)
    if gap not in fits:
        misfit(gap)
    n_window, slope = fits[gap]
    logger.info(f"cuvette_gap: {gap * 1e6:.1f} um, windows n {n_window:.4f}, k {slope:.4f} f/THz")
    traces = [value.trace if isinstance(value, Measurement) else value for value in (reference, sample)]
    found = FoundThickness(gap, f"gap fringe in |H| of the empty cuvette against {cfg.ambient.name}",
                           *traces)
    return CuvetteGap(gap, float(n_window), float(slope), float(refined.fun), sorted(trials),
                      thickness=found)
