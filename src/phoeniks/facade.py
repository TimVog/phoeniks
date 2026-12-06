from dataclasses import replace
from numbers import Real

import numpy as np

from .config import ExtractionConfig
from .extraction.optimization import OptimizationConfig, optimize_refractive_index
from .io.loader import load
from .preprocessing.echo_analysis import analyze_echoes
from .preprocessing.freq_data import calculate_fft
from .preprocessing.interpolating import interpolate
from .preprocessing.time_domain import cut_time
from .preprocessing.windowing import window
from .thickness.extraction import extract_thickness
from .thickness.refine import refine_thickness
from .types import ThicknessResult, THzData
from .utils.analytical import get_initial_refractive_index
from .utils.stage_warnings import stage


def _run_window(data: THzData, cfg: ExtractionConfig) -> THzData:
    w = cfg.window
    if (w.window_start is None) != (w.window_end is None):
        raise ValueError("WindowConfig needs both window_start and window_end, or neither for "
                         "the automatic window.")
    if w.window_start is not None and w.window_end is not None:
        return window(data,
                      auto_detect=False,
                      window_start=w.window_start,
                      window_end=w.window_end,
                      t_rolloff=w.t_rolloff)
    return window(data,
                  auto_detect=w.auto_detect,
                  t_rolloff=w.t_rolloff)

def _apply_bandwidth(data: THzData, cfg: ExtractionConfig) -> None:
    if cfg.bandwidth.freq_range is not None:
        data.windowed.freq_range = cfg.bandwidth.freq_range

def _set_thickness(data: THzData, thickness: float | str | None, cfg: ExtractionConfig) -> THzData:
    # Any real number, NumPy's included. A bool is an int to Python and no thickness.
    if isinstance(thickness, Real) and not isinstance(thickness, (bool, np.bool_)):
        if not np.isfinite(thickness) or thickness <= 0:
            raise ValueError(f"thickness must be a positive length in meters, got {thickness!r}.")
        return replace(data, thickness=ThicknessResult(value=float(thickness), method="provided by user"))
    elif isinstance(thickness, str) and thickness == "auto" and cfg.thickness.method == "refine":
        # As the GUI: the local algorithms from quasi-space's seed, and their median. The index
        # range of the echo search bounds the search.
        try:
            found = refine_thickness(data, seed="quasi_space", n_min=cfg.echo.n_min,
                                     n_max=cfg.echo.n_max, n_ambient=cfg.ambient.n,
                                     quasi_space_options={"min_thickness": cfg.thickness.min_thickness,
                                                          "max_thickness": cfg.thickness.max_thickness})
        except ValueError as exc:
            raise ValueError(f"thickness='auto' found no thickness: {exc}") from exc
        if not np.isfinite(found.thickness.value):
            why = f": {found.thickness.reason}" if found.thickness.reason else ""
            raise ValueError(f"thickness='auto' found no thickness{why}. Give the thickness in meters.")
        return found
    elif isinstance(thickness, str) and thickness == "auto":
        # The index range of the echo search bounds the search, as in the GUI
        options = {}
        if cfg.thickness.method == "quasi_space":
            options = {"n_min": cfg.echo.n_min, "n_max": cfg.echo.n_max,
                       "n_ambient": cfg.ambient.n,
                       "min_thickness": cfg.thickness.min_thickness,
                       "max_thickness": cfg.thickness.max_thickness}
        found = extract_thickness(data, method=cfg.thickness.method, **options)
        if not np.isfinite(found.thickness.value):
            why = f": {found.thickness.reason}" if found.thickness.reason else ""
            raise ValueError(f"thickness='auto' found no thickness with "
                             f"{cfg.thickness.method}{why}. Give the thickness in meters.")
        return found
    else:
        raise ValueError(f"thickness must be a positive length in meters or 'auto', "
                         f"got {thickness!r}.")

def _to_opt_config(cfg: ExtractionConfig) -> OptimizationConfig:
    return OptimizationConfig(error_function=cfg.optimize.error_function,
                             optimizer=cfg.optimize.optimizer,
                             n_bounds=cfg.optimize.n_bounds,
                             k_bounds=cfg.optimize.k_bounds,
                             freq_step=cfg.optimize.freq_step)

@stage
def extract(
    reference: tuple[np.ndarray, np.ndarray],
    sample: tuple[np.ndarray, np.ndarray],
    thickness: float | str,
    *,
    config: ExtractionConfig | None = None,
) -> THzData:
    """The refractive index and absorption of a sample from one reference and one sample trace.

    Runs the whole pipeline: load, echo analysis, window, Fourier transform and band, the
    thickness, the analytic start values and the extraction of n and k frequency by frequency.

    Parameters
    ----------
    reference, sample : tuple[np.ndarray, np.ndarray]
        Each trace as (time in (s), amplitude in any unit). The time may run backwards, see
        phoeniks.load. phoeniks.io.text.read(path).trace() gives this pair from a file.
    thickness : float | str
        The sample's thickness in (m), or "auto" to find it with config.thickness.method.
    config : ExtractionConfig | None
        Every setting of the pipeline. Default None uses ExtractionConfig().

    Returns
    -------
    THzData
        Every stage's result. result.n, result.alpha, result.k and result.frequency hold the
        extraction, result.thickness the thickness used, result.to_csv writes the result file.
    """
    if config is None:
        cfg = ExtractionConfig()
    else:
        cfg = config
    ref_t, ref_s = reference
    sam_t, sam_s = sample

    data = load((ref_t, ref_s), (sam_t, sam_s))
    data = cut_time(data)
    data = interpolate(data)
    data = analyze_echoes(data,
                          n_min=cfg.echo.n_min,
                          n_max=cfg.echo.n_max,
                          max_echoes=cfg.echo.max_echoes,
                          main_pulse_half_width=cfg.echo.main_pulse_half_width,
                          n_ambient=cfg.ambient.n)
    data = _run_window(data, cfg)
    data = calculate_fft(data, noise_start=cfg.bandwidth.noise_start,
                         freq_min=cfg.bandwidth.freq_min)

    _apply_bandwidth(data, cfg)

    data = _set_thickness(data, thickness, cfg)

    data = get_initial_refractive_index(data, n_ambient=cfg.ambient.n)
    data = optimize_refractive_index(data, config=_to_opt_config(cfg), n_ambient=cfg.ambient.n)

    data.config = cfg
    return data
