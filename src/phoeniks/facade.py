from dataclasses import replace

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
from .types import ThicknessResult, THzData
from .utils.analytical import get_initial_refractive_index


def _run_window(data: THzData, cfg: ExtractionConfig) -> THzData:
    w = cfg.window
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
    b, fr = cfg.bandwidth, data.windowed.freq_range
    if b.freq_range is not None:
        data.windowed.freq_range = b.freq_range
    elif b.freq_low_floor is not None and fr is not None and fr[0] < b.freq_low_floor:
        data.windowed.freq_range = (b.freq_low_floor, fr[1])

def _set_thickness(data: THzData, thickness: float | str | None, cfg: ExtractionConfig) -> THzData:
    if isinstance(thickness, (int, float)) and not isinstance(thickness, bool):
        return replace(data, thickness=ThicknessResult(value=float(thickness), method="provided by user"))
    elif thickness == "auto":
        return extract_thickness(data, method=cfg.thickness.method)
    else:
        raise ValueError(f"thickness must be a float in metres or 'auto', got {thickness!r}.")

def _to_opt_config(cfg: ExtractionConfig) -> OptimizationConfig:
    return OptimizationConfig(error_function=cfg.optimize.error_function,
                             optimizer=cfg.optimize.optimizer,
                             n_bounds=cfg.optimize.n_bounds,
                             k_bounds=cfg.optimize.k_bounds,
                             freq_step=cfg.optimize.freq_step)

def extract(
    reference: tuple[np.ndarray, np.ndarray],
    sample: tuple[np.ndarray, np.ndarray],
    thickness: float | str,
    *,
    config: ExtractionConfig | None = None,
) -> THzData:
    if config is None:
        cfg = ExtractionConfig()
    else:
        cfg = config
    ref_t, ref_s = reference
    sam_t, sam_s = sample

    data = load(ref_t, ref_s, sam_t, sam_s)
    data = cut_time(data)
    data = interpolate(data)
    data = analyze_echoes(data,
                          n_min=cfg.echo.n_min,
                          n_max=cfg.echo.n_max,
                          max_echoes=cfg.echo.max_echoes,
                          main_pulse_half_width=cfg.echo.main_pulse_half_width)
    data = _run_window(data, cfg)
    data = calculate_fft(data, noise_start=cfg.bandwidth.noise_start)

    _apply_bandwidth(data, cfg)

    data = _set_thickness(data, thickness, cfg)

    data = get_initial_refractive_index(data)
    data = optimize_refractive_index(data, config=_to_opt_config(cfg))

    data.config = cfg
    return data
