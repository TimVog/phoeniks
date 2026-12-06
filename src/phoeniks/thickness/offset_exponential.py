import logging
from dataclasses import replace

import numpy as np
from matplotlib.ticker import EngFormatter
from scipy.optimize import curve_fit, differential_evolution, minimize

from .._warn import warn
from ..extraction.optimization import OptimizationConfig, _optimize_nk_loop
from ..extraction.path_builder import PathBuilder, PathBuilderConfig
from ..preprocessing.windowing import echo_cutoff, echoes_in_window, windowed_delay
from ..types import N_AIR, Layer, LayerStack, ThicknessResult, THzData
from ..utils.analytical import get_initial_refractive_index
from ..utils.stage_warnings import stage
from .bounds import compute_search_bounds, first_step
from .trials import at_wall, computed, edge, failure, recorded

logger = logging.getLogger(__name__)


def _oe_function(omega: np.ndarray,
                 a: float,
                 b: float,
                 c: float) -> np.ndarray:
    """
    Basic offset-exponential: f(ω) = a * exp(b * ω) + c

    Parameters
    ----------
    omega: np.ndarray
    a: float
    b: float
    c: float

    Returns
    -------
    np.ndarray
        ydata of the function of type float.
    """
    return a * np.exp(b * omega) + c


class OEFitter:
    """Two-stage OE fitter: DE on first call, curve_fit with warm start after.

    Creates a stateful fitter that remembers the previous fit parameters.
    First evaluation uses differential_evolution (robust global search).
    Subsequent evaluations use curve_fit seeded with previous parameters
    (fast local refinement). Falls back to DE if curve_fit fails.
    """

    def __init__(self, fit_k: bool = True):
        self.fit_k = fit_k
        self._params_n: np.ndarray | None = None
        self._params_k: np.ndarray | None = None
        self.de_calls: int = 0
        self.cf_calls: int = 0

    def __call__(self, n: np.ndarray, k: np.ndarray, omega: np.ndarray) -> float:
        """Compute OE fitness (total RMSE) for given n, k, omega."""
        omega_scaled = omega * 1e-12

        self._params_n, rmse_n = self._fit_single(omega_scaled, n, self._params_n)

        if self.fit_k:
            self._params_k, rmse_k = self._fit_single(omega_scaled, k, self._params_k)
            return rmse_n + rmse_k
        return rmse_n

    def _fit_single(self, omega_scaled: np.ndarray, data: np.ndarray,
                    prev_params: np.ndarray | None) -> tuple[np.ndarray, float]:
        """Fit OE to one dataset. DE if no previous params, curve_fit otherwise."""
        bounds_lo = np.array([-10, -5, np.min(data) - 1])
        bounds_hi = np.array([10, 5, np.max(data) + 1])

        if prev_params is not None:
            try:
                p0 = np.clip(prev_params, bounds_lo, bounds_hi)
                params, _ = curve_fit(_oe_function, omega_scaled, data,
                                      p0=p0,
                                      bounds=(bounds_lo, bounds_hi),
                                      maxfev=2000)
                rmse = np.sqrt(np.mean((_oe_function(omega_scaled, *params) - data) ** 2))
                self.cf_calls += 1
                return params, rmse
            except RuntimeError:
                logger.debug("curve_fit failed, falling back to DE")

        def residual(p):
            return np.mean((_oe_function(omega_scaled, *p) - data) ** 2)

        de_bounds = list(zip(bounds_lo, bounds_hi, strict=True))
        result = differential_evolution(residual, bounds=de_bounds,
                                        tol=1e-6, maxiter=500, seed=42)
        params = result.x
        rmse = np.sqrt(result.fun)
        self.de_calls += 1
        logger.debug(f"DE fit: a={params[0]:.4e}, b={params[1]:.4f}, c={params[2]:.6f}")
        return params, rmse

    @property
    def params_n(self) -> np.ndarray | None:
        """Last fit parameters for n: (a, b, c)."""
        return self._params_n

    @property
    def params_k(self) -> np.ndarray | None:
        """Last fit parameters for k: (a, b, c)."""
        return self._params_k


def _compute_oe_fitness(n: np.ndarray,
                        k: np.ndarray,
                        omega: np.ndarray,
                        fit_k: bool=True) -> float:
    """
    Fit n (and optionally k) to OE function, return total RMSE.

    Parameters
    ----------
    n: np.ndarray
        Real part of the refractive index (already masked).
    k: np.ndarray
        Imaginary part of the refractive index (already masked).
    omega: np.ndarray
        Circular frequency in (rad/s) - already masked.
    fit_k: bool
        If the imaginary refractive index should also be evaluated for RMSE.
        Set to False if material contains absorption peak in evaluated frequency range. Default is True.

    Returns
    -------
    float
        root mean square error between fit and data.

    Notes
    -----
    Stateless convenience wrapper around OEFitter (always uses DE).
    For repeated evaluations, use OEFitter directly for warm-start acceleration.
    """
    fitter = OEFitter(fit_k=fit_k)
    return fitter(n, k, omega)

@stage
def oe_thickness(data: THzData,
                 d_guess: float,
                 tolerance: float = 1e-7,
                 n_min: float = 1.3,
                 n_max: float = 8.0,
                 search_range: float = 0.20,
                 rhobeg_frac: float = 0.02,
                 fit_k: bool = True,
                 freq_start: float | None = None,
                 freq_end: float | None = None,
                 config: OptimizationConfig | None = None,
                 n_ambient: float = N_AIR,
                 ) -> THzData:
    """
    Offset-exponential-based thickness extraction. Wrong thicknesses lead to inflection points in n and k,
    which are not present in typical refractive indices. By fitting an offset-exponential function,
    which does not contain inflection points, to the extracted data and optimize for the lowest
    root mean square error (RMSE), we can find the optimal thickness.

    Uses the PathBuilder transfer function with a per-frequency n,k solve (Gauss-Newton by
    default, any scipy optimizer selectable via `config`) at each trial thickness. The
    echo-aware model provides sharp d-sensitivity within the search range.

    Parameters
    ----------
    data: THzData
        Data with windowed field populated (needs FFT results and echo analysis).
    d_guess: float
        Initial thickness guess in (m).
    tolerance: float
        COBYLA convergence tolerance (final trust region radius) in (m). Default 0.1 µm.
    n_min: float
        Minimum expected refractive index. Default 1.3.
    n_max: float
        Maximum expected refractive index. Default 8.0.
    search_range: float
        Fractional search range around d_guess. COBYLA searches d_guess * (1 +- search_range).
        Default 0.20 (+-20%).
    rhobeg_frac: float
        COBYLA's first step as a fraction of d_guess, capped for thick samples at a quarter of
        the spacing between neighboring cost minima (see thickness.bounds.first_step). Default
        0.02. It sets only the first step: COBYLA grows its step while the cost keeps falling.
    fit_k: bool
        If the imaginary refractive index should also be evaluated for RMSE.
        Set to False if material contains absorption peak in evaluated frequency range. Default is True.
    freq_start: float | None
        Start frequency for OE fitness evaluation in (Hz). Default None uses data.windowed.freq_range.
    freq_end: float | None
        End frequency for OE fitness evaluation in (Hz). Default None uses data.windowed.freq_range.
    n_ambient: float
        Refractive index of the ambient medium, which the sample replaces in the beam
        path. Default N_AIR, dry air.

    Returns
    -------
    THzData
        Data with thickness field populated

    Citation
    --------
    Chen et al.
    "A Sensitive and Versatile Thickness Determination Method Based on Non-Inflection Terahertz Property Fitting"
    Sensors 2019, 19(19), 4118; (2019)
    https://doi.org/10.3390/s19194118
    """
    # Validate input
    if data.windowed is None or data.windowed.measured_transfer_function is None:
        raise ValueError("Data must have FFT computed. Run calculate_fft() first.")
    if data.echoes is None:
        raise ValueError("Data missing echo analysis. Run analyze_echoes() first.")
    if data.windowed.freq_range is None:
        raise ValueError("Data missing freq_range. Run calculate_fft() first.")

    if freq_start is None:
        freq_start = data.windowed.freq_range[0]
    if freq_end is None:
        freq_end = data.windowed.freq_range[1]

    frequency = data.windowed.frequency
    delta_time = windowed_delay(data)

    # Unified search bounds (echo-aware when available, fallback otherwise)
    echoes_n = data.echoes.n if data.echoes is not None else None
    bounds = compute_search_bounds(
        delta_time, frequency, d_guess,
        echoes_n=echoes_n, search_range=search_range,
        n_min=n_min, n_max=n_max, n_ambient=n_ambient,
    )
    d_min, d_max, d_guess = bounds.d_min, bounds.d_max, bounds.d_guess
    rhobeg = first_step(d_guess, delta_time, freq_end, rhobeg_frac)
    logger.info(f"First step: {EngFormatter('m')(rhobeg)}.")
    if config is None:
        opt_config = OptimizationConfig(
            optimizer="gauss-newton",  # analytic-Jacobian GN (~5.5x faster than TNC numerical optimizer)
            freq_step=bounds.freq_step,
            filter_starts=True,
            n_eff=echoes_n,
            n_bounds=(n_min, n_max),
        )
    else:
        opt_config = config

    # Build PathBuilder with thickness=None (d_solve mode)
    layer_stack = LayerStack(layers=[Layer("sample", thickness=None, material="solve")],
                             n_ambient=n_ambient)
    n_echoes = echoes_in_window(data)
    time_cutoff = echo_cutoff(data)
    builder = PathBuilder(layer_stack,
                          PathBuilderConfig(max_echoes=n_echoes, time_cutoff=time_cutoff,
                                            n_bounds=opt_config.n_bounds,
                                            n_expected=echoes_n))
    builder.build_paths()
    transfer_function, transfer_function_dn = builder.build_transfer_function_with_derivatives()

    # OE objective: per-frequency n,k solve (GN by default) at each trial d, then OE fit of the result
    freq_all = data.windowed.frequency
    omega_all = data.windowed.circular_frequency

    # One fitter for the whole search: a global fit in the first trial, every later trial starts
    # from the previous trial's fit
    fitter = OEFitter(fit_k=fit_k)

    def objective(d):
        d = float(np.ravel(d)[0])
        # Recompute analytical initial n,k at trial d (correct 2π phase branch)
        data_at_d = THzData(
            raw=data.raw, cut=data.cut, interpolated=data.interpolated,
            echoes=data.echoes, windowed=data.windowed,
            thickness=ThicknessResult(value=d, method="trial"),
        )
        data_at_d = get_initial_refractive_index(data_at_d, n_ambient=n_ambient)
        n_opt, k_opt, tnc_mask = _optimize_nk_loop(
            data_at_d, transfer_function, d=d, config=opt_config,
            transfer_function_dn=transfer_function_dn
        )
        freq_tnc = freq_all[tnc_mask]
        omega_tnc = omega_all[tnc_mask]
        oe_mask = (freq_tnc >= freq_start) & (freq_tnc <= freq_end)
        valid = oe_mask & ~np.isnan(n_opt) & ~np.isnan(k_opt)
        if np.sum(valid) < 10:
            return np.inf
        return fitter(n_opt[valid], k_opt[valid], omega_tnc[valid])

    constraints = [
        {"type": "ineq", "fun": lambda x: x[0] - d_min},
        {"type": "ineq", "fun": lambda x: d_max - x[0]},
    ]
    trials = []
    result = minimize(recorded(objective, trials), x0=np.array([d_guess]),
                      method="COBYLA", constraints=constraints,
                      options={"rhobeg": rhobeg, "maxiter": 100, "tol": tolerance})
    # The range is narrowed by the echo index when there is one, so its walls can lie closer
    # to the seed than the caller's search range. A search resting on one found no minimum.
    if computed(result) and not at_wall(result.x[0], d_min, d_max):
        d_final = result.x[0]
        logger.info(f"Found solution with offset_exponential. "
                    f"Initial: {EngFormatter('m')(d_guess)}, Optimized: {EngFormatter('m')(d_final)}")
        thickness_result = ThicknessResult(value=d_final, method="offset_exponential",
                                           trials=trials)
    else:
        reason = failure(result) if not computed(result) else edge(result.x[0])
        warn(logger, f"Finding thickness with offset_exponential failed ({reason}). "
                       f"Initial guess was: {EngFormatter('m')(d_guess)}")
        thickness_result = ThicknessResult(value=np.nan, method="offset_exponential",
                                           trials=trials, reason=reason)
    return replace(data, thickness=thickness_result)
