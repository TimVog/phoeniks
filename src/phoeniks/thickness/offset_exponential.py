import logging

import numpy as np
from scipy.optimize import minimize_scalar, differential_evolution, curve_fit
from scipy.constants import c
from matplotlib.ticker import EngFormatter


from ..types import THzData, ThicknessResult, Layer, LayerStack
from ..utils.analytical import get_initial_refractive_index
from ..extraction.optimization import _optimize_nk_loop, OptimizationConfig
from ..extraction.path_builder import PathBuilder, PathBuilderConfig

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

        de_bounds = list(zip(bounds_lo, bounds_hi))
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

def oe_thickness(data: THzData,
                 d_guess: float,
                 tolerance: float = 1e-7,
                 n_min: float = 1.3,
                 n_max: float = 5.0,
                 search_range: float = 0.10,
                 fit_k: bool = True,
                 freq_start: float | None = None,
                 freq_end: float | None = None,
                 ) -> THzData:
    """
    Offset-exponential-based thickness extraction. Wrong thicknesses lead to inflection points in n and k,
    which are not present in typical refractive indices. By fitting an offset-exponential function,
    which does not contain inflection points, to the extracted data and optimize for the lowest
    root mean square error (RMSE), we can find the optimal thickness.

    Uses PathBuilder transfer function with TNC optimization to extract n,k at each trial
    thickness. The echo-aware model provides sharp d-sensitivity within the search range.

    Parameters
    ----------
    data: THzData
        Data with windowed field populated (needs FFT results and echo analysis).
    d_guess: float
        Initial thickness guess in (m).
    tolerance: float
        Convergence tolerance in (m). Default 0.1 µm.
    n_min: float
        Minimum expected refractive index. Default 1.3.
    n_max: float
        Maximum expected refractive index. Default 5.0.
    search_range: float
        Fractional search range around d_guess. Brent searches d_guess * (1 +- search_range).
        Default 0.10 (+-10%).
    fit_k: bool
        If the imaginary refractive index should also be evaluated for RMSE.
        Set to False if material contains absorption peak in evaluated frequency range. Default is True.
    freq_start: float | None
        Start frequency for OE fitness evaluation in (Hz). Default None uses data.windowed.freq_range.
    freq_end: float | None
        End frequency for OE fitness evaluation in (Hz). Default None uses data.windowed.freq_range.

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

    time = data.windowed.time
    frequency = data.windowed.frequency
    delta_time = np.abs(time[np.argmax(np.abs(data.windowed.ref_time_signal))] -
                        time[np.argmax(np.abs(data.windowed.sam_time_signal))])

    # Compute thickness bounds: search_range around d_guess, clamped to physical limits
    d_phys_min = delta_time * c / (n_max - 1)
    d_phys_max = delta_time * c / (n_min - 1)
    d_min = max(d_phys_min, d_guess * (1 - search_range))
    d_max = min(d_phys_max, d_guess * (1 + search_range))
    if not d_min <= d_guess <= d_max:
        logger.warning(f"Guessed thickness d={EngFormatter('m')(d_guess)} outside physical boundaries "
                       f"[{EngFormatter('m')(d_phys_min)}, {EngFormatter('m')(d_phys_max)}], "
                       f"clamping to nearest bound.")
        d_guess = np.clip(d_guess, d_phys_min, d_phys_max)
        d_min = max(d_phys_min, d_guess * (1 - search_range))
        d_max = min(d_phys_max, d_guess * (1 + search_range))

    # Compute initial n,k at d_guess (TNC starting values)
    data_with_initial = THzData(
        raw=data.raw, cut=data.cut, interpolated=data.interpolated,
        echoes=data.echoes, windowed=data.windowed,
        thickness=ThicknessResult(value=d_guess, method="guess"),
    )
    data_with_initial = get_initial_refractive_index(data_with_initial)

    # Build PathBuilder with thickness=None (d_solve mode)
    layer_stack = LayerStack(layers=[Layer("sample", thickness=None, material="solve")])
    n_echoes = data.echoes.n_echoes
    time_cutoff = time[-1] - time[np.argmax(np.abs(data.windowed.sam_time_signal))]
    builder = PathBuilder(layer_stack, PathBuilderConfig(max_echoes=n_echoes, time_cutoff=time_cutoff))
    builder.build_paths()
    transfer_function = builder.build_transfer_function()

    # Physics-informed frequency decimation
    nd_max = n_min / (n_min - 1) * delta_time * c
    fp_period_hz = c / (2 * nd_max)
    df = frequency[1] - frequency[0]
    freq_step = max(1, int(fp_period_hz / df / 5))
    opt_config = OptimizationConfig(freq_step=freq_step)

    # OE objective using PathBuilder + TNC
    freq_all = data.windowed.frequency
    omega_all = data.windowed.circular_frequency
    fitter = OEFitter(fit_k=fit_k)

    def objective(d):
        n_opt, k_opt, tnc_mask = _optimize_nk_loop(
            data_with_initial, transfer_function, d=d, config=opt_config
        )
        freq_tnc = freq_all[tnc_mask]
        omega_tnc = omega_all[tnc_mask]
        oe_mask = (freq_tnc >= freq_start) & (freq_tnc <= freq_end)
        valid = oe_mask & ~np.isnan(n_opt) & ~np.isnan(k_opt)
        if np.sum(valid) < 10:
            return np.inf
        return fitter(n_opt[valid], k_opt[valid], omega_tnc[valid])

    result = minimize_scalar(objective, bounds=(d_min, d_max),
                             method="bounded", options={"xatol": tolerance})
    if result.success:
        d_final = result.x
        logger.info(f"Found solution with offset_exponential. "
                    f"Initial: {EngFormatter('m')(d_guess)}, Optimized: {EngFormatter('m')(d_final)}")
        thickness_result = ThicknessResult(value=d_final, method="offset_exponential")
        return THzData(
            raw=data.raw,
            cut=data.cut,
            interpolated=data.interpolated,
            echoes=data.echoes,
            windowed=data.windowed,
            thickness=thickness_result,
            initial=data.initial,
            optimized=data.optimized,
        )
    else:
        logger.warning(f"Finding thickness with offset_exponential failed. "
                       f"Initial guess was: {EngFormatter('m')(d_guess)}")
        thickness_result = ThicknessResult(value=np.nan, method="offset_exponential")
        return THzData(
            raw=data.raw,
            cut=data.cut,
            interpolated=data.interpolated,
            echoes=data.echoes,
            windowed=data.windowed,
            thickness=thickness_result,
            initial=data.initial,
            optimized=data.optimized,
        )