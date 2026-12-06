import logging
from dataclasses import replace

import numpy as np
from matplotlib.ticker import EngFormatter
from scipy.constants import c
from scipy.optimize import minimize

from ..extraction.optimization import OptimizationConfig, _optimize_nk_loop
from ..extraction.path_builder import PathBuilder, PathBuilderConfig
from ..preprocessing.windowing import echo_cutoff, echoes_in_window
from ..types import N_AIR, Layer, LayerStack, ThicknessResult, THzData
from ..utils.analytical import get_initial_refractive_index
from ..utils.signal import find_time_delay
from .bounds import compute_search_bounds
from .trials import at_wall, computed, edge, failure, recorded

logger = logging.getLogger(__name__)


def _compute_total_variation(n: np.ndarray,
                             k: np.ndarray,
                             freq_mask: np.ndarray,
                             order: int = 1) -> float:
    """
    Calculates the total variation over a given (masked) frequency range.

    Parameters
    ----------
    n: np.ndarray
        Real part of the refractive index.
    k: np.ndarray
        Imaginary part of the refractive index.
    freq_mask: np.ndarray
        Bool array masking the frequency range where the total variation should be calculated.
    order: int
        1 for standard TV (Dorney TV1), 2 for variation-of-variation (Dorney TV2).

    Returns
    -------
    float
        Total variation value.
    """
    n_masked = n[freq_mask]
    k_masked = k[freq_mask]
    D = np.abs(np.diff(n_masked)) + np.abs(np.diff(k_masked))

    if order == 1:
        return np.sum(D)
    elif order == 2:
        return np.sum(np.abs(np.diff(D)))
    else:
        raise ValueError(f"order must be 1 or 2, got {order}")


def tv_pathbuilder(
    data: THzData,
    d_guess: float,
    tolerance: float = 1e-7,
    n_min: float = 1.3,
    n_max: float = 8.0,
    search_range: float = 0.20,
    rhobeg_frac: float = 0.02,
    freq_start: float | None = None,
    freq_end: float | None = None,
    config: OptimizationConfig | None = None,
    n_ambient: float = N_AIR,
) -> THzData:
    """TV thickness extraction using FP-aware transfer function with COBYLA optimization.

    Uses PathBuilder transfer function with the n,k optimizer to extract n,k at each trial
    thickness, then minimizes total variation (TV) over d using COBYLA starting from d_guess.
    The echo-aware model provides sharp d-sensitivity within the search range.

    Parameters
    ----------
    data : THzData
        Must have windowed (with freq_range) and echoes populated.
    d_guess : float
        Initial thickness guess in (m).
    tolerance : float
        COBYLA convergence tolerance (final trust region radius) in (m). Default 0.1 um.
    n_min : float
        Minimum expected refractive index. Default 1.3.
    n_max : float
        Maximum expected refractive index. Default 8.0.
    search_range : float
        Fractional search range around d_guess. COBYLA searches d_guess * (1 +- search_range).
        Default 0.20 (+-20%).
    rhobeg_frac : float
        COBYLA's first step as a fraction of d_guess. Default 0.02. It sets only the first step:
        COBYLA grows its step while the cost keeps falling, out to the walls of the search range.
    freq_start : float | None
        Start frequency for TV evaluation in (Hz). Default None uses data.windowed.freq_range.
    freq_end : float | None
        End frequency for TV evaluation in (Hz). Default None uses data.windowed.freq_range.
    config : OptimizationConfig | None
        Optimization settings for n,k extraction. If None, uses defaults with physics-informed
        freq_step computed from FP period.
    n_ambient : float
        Refractive index of the medium around the sample, which the sample replaces in the
        beam path. Default N_AIR, dry air.

    Returns
    -------
    THzData
        Data with thickness field populated.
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

    # Unified search bounds (echo-aware when available, fallback otherwise)
    echoes_n = data.echoes.n if data.echoes is not None else None
    bounds = compute_search_bounds(
        delta_time, frequency, d_guess,
        echoes_n=echoes_n, search_range=search_range,
        n_min=n_min, n_max=n_max, n_ambient=n_ambient,
    )
    d_min, d_max, d_guess = bounds.d_min, bounds.d_max, bounds.d_guess
    if config is None:
        opt_config = OptimizationConfig(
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

    # TV objective using PathBuilder + the n,k optimizer
    freq_all = data.windowed.frequency

    logger.info(f"Starting tv_pathbuilder: d_guess={EngFormatter('m')(d_guess)}, "
                f"bounds=[{EngFormatter('m')(d_min)}, {EngFormatter('m')(d_max)}], "
                f"freq_step={opt_config.freq_step}")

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
        tv_mask = (freq_tnc >= freq_start) & (freq_tnc <= freq_end)
        valid = tv_mask & ~np.isnan(n_opt) & ~np.isnan(k_opt)
        if np.sum(valid) < 10:
            return np.inf
        return _compute_total_variation(n_opt[valid], k_opt[valid], np.ones(np.sum(valid), dtype=bool))

    constraints = [
        {"type": "ineq", "fun": lambda x: x[0] - d_min},
        {"type": "ineq", "fun": lambda x: d_max - x[0]},
    ]
    trials = []
    result = minimize(recorded(objective, trials), x0=np.array([d_guess]),
                      method="COBYLA", constraints=constraints,
                      options={"rhobeg": rhobeg_frac * d_guess, "maxiter": 100, "tol": tolerance})

    # The range is narrowed by the echo index when there is one, so its walls can lie closer
    # to the seed than the caller's search range. A search resting on one found no minimum.
    if computed(result) and not at_wall(result.x[0], d_min, d_max):
        d_final = result.x[0]
        logger.info(f"Found solution with tv_pathbuilder. "
                    f"Initial: {EngFormatter('m')(d_guess)}, Optimized: {EngFormatter('m')(d_final)}")
        thickness_result = ThicknessResult(value=d_final, method="tv_pathbuilder", trials=trials)
    else:
        reason = failure(result) if not computed(result) else edge(result.x[0])
        logger.warning(f"Finding thickness with tv_pathbuilder failed ({reason}). "
                       f"Initial guess was: {EngFormatter('m')(d_guess)}")
        thickness_result = ThicknessResult(value=np.nan, method="tv_pathbuilder", trials=trials,
                                           reason=reason)

    return replace(data, thickness=thickness_result)


def _dorney_initialize_nk(time: np.ndarray,
                          ref: np.ndarray,
                          sam: np.ndarray,
                          omega: np.ndarray,
                          H: np.ndarray,
                          n_echoes: int | str,
                          d_guess: float,
                          n_ambient: float = N_AIR,
                          k_max: float = 0.5) -> tuple[float, float, float]:
    """Returns estimate on the average refractive index by checking for the peak of the impulse response in time domain.

    Parameters
    ----------
    time: np.ndarray
        Time array of windowed data in (s).
    omega: np.ndarray
        Circular frequency array in (rad/s).
    H: np.ndarray
        Measured transfer function in frequency domain.
    n_echoes: int | str
        Number of echoes in the sample array. "infinite" for infinite echoes.
    d_guess: float
        Guess on sample thickness in (m).
    n_ambient: float
        Refractive index of the surrounding medium. Default N_AIR, dry air.
    k_max: float
        Maximum imaginary refractive index.

    Returns
    -------
    tuple[float, float, float]
        n_initial (Initial real part of the refractive index)
        k_initial (Initial imaginary part of the refractive index)
        delta_time (Time difference of main pulse in ref and sam, derived from impulse response in (s).)
    """
    K_STEP = 0.01
    # Delta time from impulse response (somehow) did now work, use classic way in time domain
    # We have to specify the number of points used for the FFT to recover the original time axis,
    # otherwise the time axis would be longer due to the added zero-padding,
    # which is not bringing any benefit for finding the peak in the impulse response
    # H_time_domain = np.fft.irfft(H, n=len(time))
    # Create proper time axis for irfft output (starts at 0!)
    # dt = time[1] - time[0]
    # t_irfft = np.arange(len(H_time_domain)) * dt
    # delta_time = t_irfft[np.argmax(np.abs(H_time_domain))]
    delta_time, _, _ = find_time_delay(time, ref, sam)
    n_initial = (delta_time * c / d_guess) + n_ambient

    # Build transfer function using PathBuilder
    if n_echoes == "infinite":
        max_echoes = 10  # Approximate infinite with high count
    else:
        max_echoes = int(n_echoes)

    layer_stack = LayerStack([Layer("sample", thickness=d_guess)], n_ambient=n_ambient)
    config = PathBuilderConfig(max_echoes=max_echoes)
    builder = PathBuilder(layer_stack, config)
    builder.build_paths()
    H_model_func = builder.build_transfer_function()
    k_initial = 0.0
    H_model_abs = np.abs(H_model_func(omega, n_initial, k_initial))
    while np.all(H_model_abs >= np.abs(H)) and k_initial < k_max:
        k_initial += K_STEP
        H_model_abs = np.abs(H_model_func(omega, n_initial, k_initial))
    return n_initial, k_initial, delta_time

def _dorney_gradient_descent(omega: np.ndarray,
                             H_meas: np.ndarray,
                             d_guess: float,
                             n_initial: float,
                             k_initial: float,
                             n_echoes: int | str,
                             n_ambient: float = N_AIR,
                             gain: float = 1.0,
                             x_tolerance: float = 1e-8,
                             max_iter: int = 100) -> tuple[np.ndarray, np.ndarray]:
    """
    Iterative gradient descent to find n(omega) and k(omega).
    Works on full arrays, with the phase error wrapped per frequency. Each frequency keeps its
    own step and stops on its own.

    Parameters
    ----------
    omega: np.ndarray
        Circular frequency in (rad/s).
    H_meas: np.ndarray
        Measured transfer function.
    d_guess: float
        Guessed thickness of sample in (m).
    n_initial: float
        Initial (constant) value of the real part of the refractive index.
    k_initial: float
        Initial (constant) value of the imaginary part of the refractive index.
    n_echoes: int | str
        Number of detected echoes.
    n_ambient: float
        Refractive index of the surrounding medium. Default N_AIR, dry air.
    gain: float = 1.0
        Dimensionless initial step. The step at each frequency starts at
        gain * c / (omega * d_guess) and is halved whenever it does not lower the error there.
    x_tolerance: float = 1e-8
        A frequency is converged once its update changes n and k by less than this.
    max_iter: int = 100
        Number of max. iterations for iterative gradient descend algorithm.

    Returns
    -------
        tuple[np.ndarray, np.ndarray]
            Optimized n(omega) and k(omega) arrays.
    """
    # Build transfer function using PathBuilder
    if n_echoes == "infinite":
        max_echoes = 10
    else:
        max_echoes = int(n_echoes)

    layer_stack = LayerStack([Layer("sample", thickness=d_guess)], n_ambient=n_ambient)
    config = PathBuilderConfig(max_echoes=max_echoes)
    builder = PathBuilder(layer_stack, config)
    builder.build_paths()
    H_model_func = builder.build_transfer_function()

    # Pre-compute measured quantities
    H_meas_abs = np.abs(H_meas)
    phase_meas = np.angle(H_meas)

    def errors(i, n, k):
        """Log-magnitude and phase error at the frequencies i. The phase is wrapped into
        [-pi, pi] at each frequency (Duvillaret's phase residual), so the error at one
        frequency does not depend on its neighbors, where with strong echoes model phases
        can differ by more than pi."""
        H_model = H_model_func(omega[i], n, k)
        magnitude = np.log(H_meas_abs[i]) - np.log(np.abs(H_model))
        phase = np.mod(phase_meas[i] - np.angle(H_model) + np.pi, 2 * np.pi) - np.pi
        return magnitude, phase

    # Start from constant n, k
    n = np.full_like(omega, n_initial, dtype=float)
    k = np.full_like(omega, k_initial, dtype=float)
    everywhere = np.arange(len(omega))
    magnitude_error, phase_error = errors(everywhere, n, k)
    error = np.abs(magnitude_error) + np.abs(phase_error)

    # Deviates from Dorney: step c / (omega * d) per frequency, halved where it raised that frequency's error
    step = gain * c / (omega * d_guess)
    active = np.ones(len(omega), dtype=bool)
    for iteration in range(max_iter):
        i = np.flatnonzero(active)
        # Update the active frequencies from their last accepted point
        dn = -step[i] * phase_error[i]
        dk = -step[i] * magnitude_error[i]
        n_try = np.maximum(n[i] + dn, 1.001)  # n > 1, physical for most materials
        k_try = k[i] + dk
        m_try, p_try = errors(i, n_try, k_try)
        e_try = np.abs(m_try) + np.abs(p_try)

        # Dorney's monotonic criterion, per frequency: keep an update only if it lowered the error
        better = e_try < error[i]
        kept = i[better]
        n[kept], k[kept], error[kept] = n_try[better], k_try[better], e_try[better]
        magnitude_error[kept], phase_error[kept] = m_try[better], p_try[better]
        step[i[~better]] /= 2

        # A frequency is done once its update no longer moves n and k, or its step has collapsed
        settled = better & (np.abs(dn) < x_tolerance) & (np.abs(dk) < x_tolerance)
        collapsed = step[i] < 1e-9 * c / (omega[i] * d_guess)
        active[i[settled | collapsed]] = False
        logger.debug(f"i:{iteration:3d}	Total error: {np.sum(error):.3E}	active: {active.sum()}")
        if not active.any():
            break
    else:
        logger.warning(f"Exhausted max_iter={max_iter} during gradient descent, "
                       f"{active.sum()} of {len(omega)} frequencies not converged.")

    return n, k


def tv_dorney(data: THzData,
            d_guess: float,
            freq_start: float | None = None,
            freq_end: float | None = None,
            n_min: float = 1.2,
            n_max: float = 8.0,
            tolerance: float = 1e-7,
            n_ambient: float = N_AIR,
            k_max: float = 0.5) -> THzData:
    """
    tv_dorney is a local thickness extraction algorithm from THz-TDS data.
    By measuring the introduced oscillation when providing the wrong thickness,
    one can vary the thickness to minimize these artifacts, leading to the true thickness of the sample.

    Original implementation of Dorney's total variation method.
    Uses time delta of main peak of ref and sam to initialize (constant) refractive index,
    afterward goes through frequency array and makes iterative downhill optimization of n and k to retrieve thickness.

    Parameters
    ----------
    data: THzData
        Data with windowed field populated (needs FFT results)
    d_guess: float
        User provided initial thickness in (m). Must be provided since this is a local optimization algorithm.
    freq_start: float | None
        Start frequency of the range to measure total variation in (Hz). Default None uses data.windowed.freq_range.
    freq_end: float | None
        End frequency of the range to measure total variation in (Hz). Default None uses data.windowed.freq_range.
    n_min: float
        Min. expected refractive index, which restricts possible thickness values for the sample. Default is 1.2.
    n_max: float
        Max. expected refractive index, which restricts possible thickness values for the sample. Default is 8.0.
    tolerance: float
        Tolerance of the optimization algorithm (stop condition) in (m). Default is 100 nm.
    n_ambient: float
        Refractive index of the medium the sample replaces, around it and in the reference path. Default N_AIR, dry air.
    k_max: float
        Maximum imaginary refractive index.

    Returns
    -------
        THzData
            Data with thickness field populated.

    Citation
    --------
    Dorney et al.
    "Material parameter estimation with terahertz time-domain spectroscopy,"
    J. Opt. Soc. Am. A 18, 1562-1571 (2001)
    https://doi.org/10.1364/JOSAA.18.001562
    """
    # Validate input
    if data.echoes is None or data.echoes.n_echoes is None:
        raise ValueError("Data must have potential echoes analyzed. Run echo_analysis() first.")
    if data.windowed is None or data.windowed.measured_transfer_function is None:
        raise ValueError("Data must have FFT computed. Run calculate_fft() first.")
    if data.windowed.freq_range is None:
        raise ValueError("Data missing freq_range. Run calculate_fft() first.")
    if d_guess <= 0:
        raise ValueError("Guessed thickness must be larger than 0.")
    if freq_start is None:
        freq_start = data.windowed.freq_range[0]
    if freq_end is None:
        freq_end = data.windowed.freq_range[1]
    # Read-out relevant data
    time = data.windowed.time
    frequency = data.windowed.frequency
    omega = data.windowed.circular_frequency
    H = data.windowed.measured_transfer_function
    n_echoes = echoes_in_window(data)
    n_initial, k_initial, delta_time = _dorney_initialize_nk(time, data.windowed.ref_time_signal, data.windowed.sam_time_signal, omega, H, n_echoes, d_guess, n_ambient, k_max)
    # Compute thickness bounds
    d_min = delta_time * c / (n_max - n_ambient)
    d_max = delta_time * c / (n_min - n_ambient)
    if not d_min <= d_guess <= d_max:
        if d_min > d_guess:
            logger.warning(f"Guessed thickness d={EngFormatter('m')(d_guess)} outside boundaries, "
                           f"set to d={EngFormatter('m')(d_min)}.")
            d_guess = d_min
        elif d_guess > d_max:
            logger.warning(f"Guessed thickness d={EngFormatter('m')(d_guess)} outside boundaries, "
                           f"set to d={EngFormatter('m')(d_max)}.")
            d_guess = d_max
        n_initial, k_initial, delta_time = _dorney_initialize_nk(time, data.windowed.ref_time_signal, data.windowed.sam_time_signal, omega, H, n_echoes, d_guess, n_ambient,
                                                                 k_max)
    logger.info(f"Initial values for d={EngFormatter('m')(d_guess)}: n={n_initial:.2f}, k={k_initial:.2f}.")
    # Construct frequency mask
    freq_mask = (frequency >= freq_start) & (frequency <= freq_end)
    if np.sum(freq_mask) < 10:
        logger.warning("Frequency range too narrow for reliable TV calculation.")
    H_mask = H[freq_mask]
    omega_mask = omega[freq_mask]

    # Optimize thickness
    def objective(d):
        n, k = _dorney_gradient_descent(omega_mask, H_mask, d[0], n_initial, k_initial, n_echoes, n_ambient)
        logger.info(f"Optimizing thickness:\t{EngFormatter('m')(d[0])}\t"
                    f"n_mean={np.mean(n):.2f}\tk_mean={np.mean(k):.2f}")
        return _compute_total_variation(n, k, np.ones(len(n), dtype=bool))
    trials = []
    result = minimize(recorded(objective, trials),
                      x0=np.array([d_guess]),
                      options={"initial_simplex": np.array([[d_guess], [d_guess + 5e-6]])},
                      method="Nelder-Mead",
                      tol=tolerance)
    if computed(result):
        d_final = result.x[0]
        logger.info(f"Found solution with tv_dorney. "
                    f"Initial: {EngFormatter('m')(d_guess)}, Optimized: {EngFormatter('m')(d_final)}")
        thickness_result = ThicknessResult(value=d_final, method="tv_dorney", trials=trials)
    else:
        logger.warning(f"Finding thickness with tv_dorney failed ({failure(result)}). "
                       f"Initial guess was: {EngFormatter('m')(d_guess)}")
        thickness_result = ThicknessResult(value=np.nan, method="tv_dorney", trials=trials,
                                           reason=failure(result))
    return replace(data, thickness=thickness_result)


def _goumarre_extract_nk(omega: np.ndarray,
                         H_meas: np.ndarray,
                         d: float,
                         n_min: float = 1.2,
                         n_max: float = 8.0,
                         iterations: int = 40,
                         n_ambient: float = N_AIR) -> tuple[np.ndarray, np.ndarray]:
    """
    Extract n and k at every frequency at once using Goumarre's method.

    The root of DeltaPhi(n) = 0 is found by bisection on all frequencies together, as numpy
    arrays. One brentq call per frequency did the same and took about 15 times as long.
    40 halvings narrow [n_min, n_max] to below 1e-10, brentq's former xtol.

    Parameters
    ----------
    omega: np.ndarray
        Angular frequencies in (rad/s).
    H_meas: np.ndarray
        Measured transfer function at these frequencies.
    d: float
        Sample thickness in (m).
    n_min: float
        Lower end of the search interval for n. Default is 1.2.
    n_max: float
        Upper end of the search interval for n. Default is 8.0.
    iterations: int
        Number of bisection steps. Default is 40.
    n_ambient: float
        Refractive index of the medium around the sample, which the sample replaces in the
        beam path. Default N_AIR, dry air.

    Returns
    -------
    tuple[np.ndarray, np.ndarray]
        (n, k) per frequency, nan where DeltaPhi does not change sign in [n_min, n_max]
    """
    # Unwrap phase across the full spectrum before solving
    phase_H = np.unwrap(np.angle(H_meas))
    # Precompute constants
    H_abs = np.abs(H_meas)
    optical_delay = omega * d / c  # "optical length in delay" appears everywhere

    # 1. Compute phase bounds for n (Eq. 16-17)
    # DOES NOT WORK due to wrapped phase
    # n_min = n_ambient + (phase_H - np.pi) / optical_delay
    # n_max = n_ambient + (phase_H + np.pi) / optical_delay

    # Ensure n_min < n_max and physical (n > 1)
    if n_min > n_max:
        n_min, n_max = n_max, n_min
    n_min = max(n_min, n_ambient)

    # 2. Helper: compute X(n) = exp(-2 * k * omega * d / c) via quadratic (Eq. 11-14)
    def compute_X(n):
        # Fresnel coefficients (Eq. 9), with the ambient index
        T_as = 2 * n_ambient / (n + n_ambient)
        T_sa = 2 * n / (n + n_ambient)
        R_sa = -(n - n_ambient) / (n + n_ambient)

        # Quadratic: R_sa^4 * X^2 - B * X + 1 = 0
        phase_term = 2 * n * optical_delay
        B = (T_as * T_sa)**2 / H_abs**2 + 2 * R_sa**2 * np.cos(phase_term)

        # Discriminant (Eq. 12)
        discriminant = B**2 - 4 * R_sa**4

        # Minus solution satisfies X <= 1 (Eq. 13-14), fallback for negative discriminant (Eq. 14).
        # np.where computes both branches for every frequency, so np.maximum keeps the square
        # root from warning about negative discriminants in the branch that is not used.
        X = np.where(discriminant >= 0,
                     (B - np.sqrt(np.maximum(discriminant, 0))) / (2 * R_sa**4),
                     1 / R_sa**2)
        return X, R_sa

    # 3. Phase difference function DeltaPhi(n) (Eq. 15)
    def delta_phi(n):
        X, R_sa = compute_X(n)
        phase_term = 2 * n * optical_delay

        # atan2 term from Fabry-Perot
        atan2_y = R_sa**2 * X * np.sin(phase_term)
        atan2_x = 1 - R_sa**2 * X * np.cos(phase_term)

        # Earlier error (wrong sign!): phase_H - (n - n_ambient) * optical_delay - np.arctan2(...)
        return phase_H + (n - n_ambient) * optical_delay - np.arctan2(atan2_y, atan2_x)

    # 4. Root-find: solve delta_phi(n) = 0 by bisection, where the sign changes in the interval
    low = np.full(len(omega), n_min, dtype=float)
    high = np.full(len(omega), n_max, dtype=float)
    f_low = delta_phi(low)
    bracketed = f_low * delta_phi(high) < 0
    for _ in range(iterations):
        mid = 0.5 * (low + high)
        f_mid = delta_phi(mid)
        # The root lies in the half where the sign changes
        in_lower = f_low * f_mid <= 0
        high = np.where(in_lower, mid, high)
        low = np.where(in_lower, low, mid)
        f_low = np.where(in_lower, f_low, f_mid)
    n = np.where(bracketed, 0.5 * (low + high), np.nan)

    # 5. Back-calculate k (Eq. 18)
    X, _ = compute_X(n)
    with np.errstate(invalid="ignore", divide="ignore"):
        k = np.where(X > 0, -np.log(np.where(X > 0, X, 1.0)) / (2 * optical_delay), np.nan)
    return n, k

def tv_goumarre(data: THzData,
    d_guess: float,
    freq_start: float | None = None,
    freq_end: float | None = None,
    n_min: float = 1.2,
    n_max: float = 8.0,
    tolerance: float = 1e-7,
    n_ambient: float = N_AIR) -> THzData:
    """
    tv_goumarre is a local thickness extraction algorithm from THz-TDS data.
    By measuring the introduced oscillation when providing the wrong thickness,
    one can vary the thickness to minimize these artifacts, leading to the true thickness of the sample.

    Improved implementation from Goumarre of Dorney's total variation method.

    Parameters
    ----------
    data: THzData
        Data with windowed field populated (needs FFT results)
    d_guess: float
        User provided initial thickness in (m). Must be provided since this is a local optimization algorithm.
    freq_start: float | None
        Start frequency of the range to measure total variation in (Hz). Default None uses data.windowed.freq_range.
    freq_end: float | None
        End frequency of the range to measure total variation in (Hz). Default None uses data.windowed.freq_range.
    n_min: float
        Min. expected refractive index, which restricts possible thickness values for the sample. Default is 1.2.
    n_max: float
        Max. expected refractive index, which restricts possible thickness values for the sample. Default is 8.0.
    tolerance: float
        Tolerance of the optimization algorithm (stop condition) in (m). Default is 100 nm.
    n_ambient: float
        Refractive index of the medium around the sample, which the sample replaces in the
        beam path. Default N_AIR, dry air.

    Returns
    -------
        THzData
            Data with thickness field populated.

    Note
    ----
    This method implicitly assumes infinite Fabry-Perot echoes in the transfer function model.
    For samples where echoes have been windowed out during preprocessing, consider using tv_dorney()
    which supports finite echo models.

    Citation
    --------
    Goumarre et al.
    "Methods for fast and accurate material properties estimate with terahertz time-domain spectroscopy
    in transmission and reflection with optically thick materials"
    arXiv (2024)
    https://doi.org/10.48550/arXiv.2403.18531
    """
    # Validate input
    if data.windowed is None or data.windowed.measured_transfer_function is None:
        raise ValueError("Data must have FFT computed. Run calculate_fft() first.")
    if data.windowed.freq_range is None:
        raise ValueError("Data missing freq_range. Run calculate_fft() first.")
    if d_guess <= 0:
        raise ValueError("Guessed thickness must be larger than 0.")
    if freq_start is None:
        freq_start = data.windowed.freq_range[0]
    if freq_end is None:
        freq_end = data.windowed.freq_range[1]
    # Read-out relevant data
    time = data.windowed.time
    frequency = data.windowed.frequency
    omega = data.windowed.circular_frequency
    H = data.windowed.measured_transfer_function
    delta_time = np.abs(time[np.argmax(np.abs(data.windowed.ref_time_signal))] -
                        time[np.argmax(np.abs(data.windowed.sam_time_signal))])
    # Compute thickness bounds
    d_min = delta_time * c / (n_max - n_ambient)
    d_max = delta_time * c / (n_min - n_ambient)
    if not d_min <= d_guess <= d_max:
        if d_min > d_guess:
            logger.warning(f"Guessed thickness d={EngFormatter('m')(d_guess)} outside boundaries, "
                           f"set to d={EngFormatter('m')(d_min)}.")
            d_guess = d_min
        elif d_guess > d_max:
            logger.warning(f"Guessed thickness d={EngFormatter('m')(d_guess)} outside boundaries, "
                           f"set to d={EngFormatter('m')(d_max)}.")
            d_guess = d_max
    # Construct frequency mask
    freq_mask = (frequency >= freq_start) & (frequency <= freq_end)
    if np.sum(freq_mask) < 10:
        logger.warning("Frequency range too narrow for reliable TV calculation.")
    H_mask = H[freq_mask]
    omega_mask = omega[freq_mask]
    # Track failures across iterations (for final summary)
    _iteration_count = [0]  # Using list to allow mutation in nested function
    _last_nan_count = [0]

    def objective(d):
        _iteration_count[0] += 1
        n, k = _goumarre_extract_nk(omega_mask, H_mask, d[0], n_min, n_max,
                                    n_ambient=n_ambient)
        valid = ~(np.isnan(n) | np.isnan(k))
        nan_count = np.sum(~valid)
        _last_nan_count[0] = nan_count

        if np.sum(valid) < 10:
            # Only log first occurrence at DEBUG level
            if _iteration_count[0] <= 3:
                logger.debug(
                    f"Iteration {_iteration_count[0]}: {nan_count}/{len(n)} NaN values at d={d[0] * 1e3:.4f} mm")
            return np.inf

        return _compute_total_variation(n[valid], k[valid], np.ones(np.sum(valid), dtype=bool))

    trials = []
    result = minimize(recorded(objective, trials),
                      x0=np.array([d_guess]),
                      options={"initial_simplex": np.array([[d_guess], [d_guess + 5e-6]])},
                      method="Nelder-Mead",
                      tol=tolerance)
    # Log summary after optimization completes
    if _last_nan_count[0] > len(omega_mask) * 0.5:
        logger.warning(f"tv_goumarre: High NaN rate ({_last_nan_count[0]}/{len(omega_mask)}) - "
                      f"likely phase unwrapping issue for this thickness range.")
    if computed(result):
        d_final = result.x[0]
        logger.info(f"Found solution with tv_goumarre. "
                    f"Initial: {EngFormatter('m')(d_guess)}, Optimized: {EngFormatter('m')(d_final)}")
        thickness_result = ThicknessResult(value=d_final, method="tv_goumarre", trials=trials)
    else:
        logger.warning(f"Finding thickness with tv_goumarre failed ({failure(result)}). "
                       f"Initial guess was: {EngFormatter('m')(d_guess)}")
        thickness_result = ThicknessResult(value=np.nan, method="tv_goumarre", trials=trials,
                                           reason=failure(result))
    return replace(data, thickness=thickness_result)
