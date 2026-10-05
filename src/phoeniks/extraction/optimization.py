import logging
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, replace
from types import SimpleNamespace

import numpy as np
from matplotlib.ticker import EngFormatter
from scipy.constants import c
from scipy.optimize import differential_evolution, minimize

from ..types import Layer, LayerStack, OptimizedResult, THzData
from ..utils.validation import validate_layer_stack
from .error_functions import duvillaret, duvillaret_grad, zhou
from .path_builder import PathBuilder, PathBuilderConfig

logger = logging.getLogger(__name__)

ERROR_FUNCTIONS = {"duvillaret": duvillaret,
                   "zhou": zhou}

# Analytic gradients of the error functions (for jac / Gauss-Newton). An error function without an
# entry falls back to scipy finite differences, so e.g. "zhou" still works unchanged.
ERROR_GRADIENTS = {"duvillaret": duvillaret_grad}

# Gauss-Newton counts a frequency as solved below this error E = drho^2 + dphi^2. Two residuals
# and two unknowns: where the model can reach the measured H the error goes to the iteration's
# stop at 1e-12, where it cannot it stays at 1e-8 and above (COC example, 2026-10-05).
# sqrt(1e-10) = 1e-5 rad, far below the phase noise of a measurement.
GN_CONVERGED = 1e-10
GN_STOPS = ("the damping cap", "the iteration limit", "a flat derivative")

@dataclass
class OptimizationConfig:
    """Configuration for n,k optimization loop.

    Attributes
    ----------
    error_function : str
        Error function for comparing H_measured vs. H_model. Default "duvillaret".
    optimizer : str
        "gauss-newton" (default), a damped Gauss-Newton step on the complex residual with the
        analytic derivative of H, or a scipy method such as "TNC", "Nelder-Mead", "L-BFGS-B".
    tracking : bool
        Use previous frequency result as starting point for next. Default True.
    filter_starts : bool
        Lowpass-filter analytical n,k to remove FP wiggles before optimization.
        When True, tracking is implicitly disabled. Requires n_eff and d. Default False.
    n_eff : float | None
        Effective refractive index for FSR calculation when filter_starts=True.
    n_bounds : tuple[float, float]
        Bounds for refractive index n. Default (1.3, 8.0).
    k_bounds : tuple[float, float]
        Bounds for extinction coefficient k. Default (-0.1, inf).
    """
    error_function: str = "duvillaret"
    optimizer: str = "gauss-newton"
    tracking: bool = True
    filter_starts: bool = False
    n_eff: float | None = None
    n_bounds: tuple[float, float] = (1.3, 8.0)
    k_bounds: tuple[float, float] = (-0.1, np.inf)
    freq_step: int = 1

def _correct_phase_offset_linear(omega: np.ndarray,
                                  H_measured: np.ndarray) -> tuple[np.ndarray, int]:
    """
    Fit linear function to phase, extrapolate to omega=0,
    find 2pi offset that brings extrapolated phase closest to 0.

    When optimization starts at a frequency > 0 (due to freq_range restriction),
    the phase has an unknown 2pi*N offset. This function estimates N by:
    1. Fitting a line to the unwrapped phase: phase = slope * omega + intercept
    2. The intercept is the extrapolated phase at omega=0
    3. Find N such that (intercept + N*2pi) is closest to 0

    Parameters
    ----------
    omega : np.ndarray
        Angular frequency array (rad/s), should be the valid frequency range
    H_measured : np.ndarray
        Complex transfer function

    Returns
    -------
    tuple[np.ndarray, int]
        - Corrected transfer function with phase offset applied
        - Number of 2pi offsets applied (for logging/debugging)

    Notes
    -----
    This is a fallback method. Prefer _correct_phase_using_analytical when
    valid analytical n values are available.
    """
    # Unwrap phase in valid range
    phase = np.unwrap(np.angle(H_measured))

    # Linear fit: phase = slope * omega + intercept
    # slope should be approximately -d*(n-1)/c for a simple slab
    coeffs = np.polyfit(omega, phase, deg=1)
    slope, intercept = coeffs

    # Extrapolated phase at omega=0
    phase_at_zero = intercept

    # How many 2pi to add to bring phase_at_zero closest to 0?
    # phase_at_zero + offset * 2pi should be closest to 0
    # offset = -phase_at_zero / (2pi), rounded to nearest integer
    offset = -int(np.round(phase_at_zero / (2 * np.pi)))

    logger.info(f"Phase linear fit (fallback): slope={slope:.6e} rad/(rad/s), intercept={intercept:.2f} rad")
    logger.info(f"Extrapolated phase at omega=0: {phase_at_zero:.2f} rad ({phase_at_zero / (2 * np.pi):.1f} x 2pi)")
    logger.info(f"Phase offset correction: {offset} x 2pi")

    # Apply correction by multiplying with exp(1j * offset * 2pi)
    H_corrected = H_measured * np.exp(1j * offset * 2 * np.pi)

    return H_corrected, offset


def _correct_phase_using_analytical(omega: np.ndarray,
                                     H_measured: np.ndarray,
                                     n_analytical: np.ndarray,
                                     thickness: float,
                                     n_ambient: float = 1.0) -> tuple[np.ndarray, int]:
    """
    Use analytical n to determine the correct phase offset.

    The analytical solution (from get_initial_refractive_index) already found
    the correct phase branch via its own optimization. We use that known-good
    result to anchor the phase correction for the numerical optimization.

    Parameters
    ----------
    omega : np.ndarray
        Angular frequency array (rad/s), the valid frequency range
    H_measured : np.ndarray
        Complex transfer function (same length as omega)
    n_analytical : np.ndarray
        Analytical refractive index (same length as omega)
    thickness : float
        Sample thickness in (m)
    n_ambient : float
        Refractive index of surrounding medium (default: 1.0 for air)

    Returns
    -------
    tuple[np.ndarray, int]
        - Corrected transfer function with phase offset applied
        - Number of 2pi offsets applied (for logging/debugging)
    """
    # Find first valid analytical n value
    valid = (~np.isnan(n_analytical) &
             (n_analytical > 1.0) &
             (n_analytical < 10.0))

    if not np.any(valid):
        logger.warning("No valid analytical n values, falling back to linear extrapolation")
        return _correct_phase_offset_linear(omega, H_measured)

    first_valid = np.where(valid)[0][0]
    omega_ref = omega[first_valid]
    n_ref = n_analytical[first_valid]

    # Expected phase at reference frequency (simplified slab model, no echoes)
    # For transmission: H = T * exp(-i * omega * d * (n - n_ambient) / c)
    # phase(H) = -omega * d * (n - n_ambient) / c  (plus Fresnel term, small)
    phase_expected = -omega_ref * thickness * (n_ref - n_ambient) / c

    # Measured phase (unwrapped from start of array)
    phase_unwrapped = np.unwrap(np.angle(H_measured))
    phase_measured = phase_unwrapped[first_valid]

    # The difference tells us how many 2pi cycles we're off
    offset_rad = phase_measured - phase_expected
    offset_cycles = int(np.round(offset_rad / (2 * np.pi)))

    logger.info(f"Phase anchor at {omega_ref / (2 * np.pi * 1e12):.3f} THz using analytical n={n_ref:.4f}")
    logger.info(f"  Expected phase: {phase_expected:.1f} rad ({phase_expected / (2 * np.pi):.1f} x 2pi)")
    logger.info(f"  Measured phase: {phase_measured:.1f} rad ({phase_measured / (2 * np.pi):.1f} x 2pi)")
    logger.info(f"  Phase offset correction: {-offset_cycles} x 2pi")

    H_corrected = H_measured * np.exp(-1j * offset_cycles * 2 * np.pi)
    return H_corrected, -offset_cycles


def _run_inner_optimizer(objective, n_i, k_i, config, jac=None):
    """Dispatch single-frequency (n,k) optimization based on config.optimizer.

    Supports 'TNC', 'L-BFGS-B' (bounded minimize, uses analytic jac if provided),
    'Nelder-Mead' (simplex, derivative-free), and 'differential_evolution' (global search).
    ('gauss-newton' is handled directly in _optimize_nk_loop, not here.)
    """
    method = config.optimizer
    n_bounds = config.n_bounds
    k_bounds = config.k_bounds

    if method in ("TNC", "L-BFGS-B"):
        return minimize(objective, x0=(n_i, k_i), method=method,
                        bounds=(n_bounds, k_bounds), jac=jac)

    elif method == "Nelder-Mead":
        # 2D simplex: triangle around (n_i, k_i)
        simplex = np.array([
            [n_i, k_i],
            [n_i + 0.05, k_i],
            [n_i, k_i + 0.005],
        ])
        result = minimize(objective, x0=(n_i, k_i), method="Nelder-Mead",
                          options={"initial_simplex": simplex, "xatol": 1e-5,
                                   "fatol": 1e-8})
        # Enforce bounds manually (Nelder-Mead doesn't support them)
        result.x[0] = np.clip(result.x[0], n_bounds[0], n_bounds[1])
        result.x[1] = np.clip(result.x[1], k_bounds[0],
                               k_bounds[1] if not np.isinf(k_bounds[1]) else 1e6)
        return result

    elif method == "differential_evolution":
        k_upper = k_bounds[1] if not np.isinf(k_bounds[1]) else 2.0
        de_bounds = [n_bounds, (k_bounds[0], k_upper)]
        result = differential_evolution(objective, bounds=de_bounds,
                                        x0=(n_i, k_i), tol=1e-4,
                                        maxiter=100, polish=True, seed=42)
        return result

    else:
        raise ValueError(f"Unknown optimizer '{method}'. "
                         f"Use 'TNC', 'L-BFGS-B', 'Nelder-Mead', or 'differential_evolution'.")


def _gauss_newton(omega_i, H_meas, transfer_function, transfer_function_dn, n0, k0,
                  n_bounds, k_bounds, d=None, max_iter=60, tol=1e-12):
    """LM-damped Gauss-Newton solve for (n,k) at one frequency using the analytic Jacobian.

    Returns n, k and why it did not converge, None when the error is below GN_CONVERGED or
    the solution is held at a bound. A bound is returned as the solution, as scipy's bounded
    minimizers do, and the caller counts it.

    Duvillaret residual r=[drho, dphi]; H depends only on ñ = n - i*k, so the 2x2 residual
    Jacobian is J=[[a,b],[b,-a]] with a=Re(dH/dn / H), b=Im(dH/dn / H), giving J^T J = (a^2+b^2) I and a
    closed-form step. Levenberg-Marquardt damping scales the step by 1/(1+lam), lam adapted by
    accept/reject -> robust at phase-wrap / ill-conditioned frequencies. (Only valid for the
    duvillaret error. the caller guards on that.)
    """
    def _H(n, k):
        return transfer_function(omega_i, n, k) if d is None else transfer_function(omega_i, n, k, d)

    def _dH(n, k):
        return transfer_function_dn(omega_i, n, k) if d is None else transfer_function_dn(omega_i, n, k, d)

    log_Hm = np.log(np.abs(H_meas))
    ang_Hm = np.angle(H_meas)

    def _res(n, k):
        H = _H(n, k)
        drho = np.log(np.abs(H)) - log_Hm
        dphi = np.mod(np.angle(H) - ang_Hm + np.pi, 2 * np.pi) - np.pi
        return drho, dphi, H

    n, k = n0, k0
    drho, dphi, H = _res(n, k)
    err = drho * drho + dphi * dphi
    lam = 1e-3
    stop = "the iteration limit"
    for _ in range(max_iter):
        Ln = _dH(n, k) / H
        a, b = Ln.real, Ln.imag
        s = a * a + b * b
        if s < 1e-30:
            stop = "a flat derivative"
            break
        step_n = -(a * drho + b * dphi) / s
        step_k = -(b * drho - a * dphi) / s
        n_try = min(max(n + step_n / (1 + lam), n_bounds[0]), n_bounds[1])
        k_try = min(max(k + step_k / (1 + lam), k_bounds[0]), k_bounds[1])
        drho2, dphi2, H2 = _res(n_try, k_try)
        err2 = drho2 * drho2 + dphi2 * dphi2
        if err2 < err: # accept, reduce damping
            n, k, H, drho, dphi, err = n_try, k_try, H2, drho2, dphi2, err2
            lam = max(lam * 0.5, 1e-6)
        else:          # reject, increase damping (shrink step)
            lam = lam * 4.0 + 0.1
        if err < tol:
            break
        if lam > 1e8:
            stop = "the damping cap"
            break
    # A step clipped to a bound cannot lower the error, so there the damping grows until the
    # cap. That is the bounded minimum, not a failure.
    at_bound = (np.isclose(n, n_bounds[0]) or np.isclose(n, n_bounds[1])
                or np.isclose(k, k_bounds[0]) or np.isclose(k, k_bounds[1]))
    if err < GN_CONVERGED or at_bound:
        return n, k, None
    return n, k, stop


def _optimize_nk_loop(
    data: THzData,
    transfer_function: Callable,
    d: float | None = None,
    config: OptimizationConfig | None = None,
    transfer_function_dn: Callable | None = None,
    on_frequency: Callable[[int, int, float, float, float], None] | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Core optimization loop for n,k extraction.

    Parameters
    ----------
    data : THzData
        Must have windowed (with freq_range) and initial populated.
    transfer_function : Callable
        H(omega, n, k) if d is None, or H(omega, n, k, d) if d is provided.
    d : float | None
        Thickness in (m). If provided, passed as 4th argument to transfer_function.
    config : OptimizationConfig | None
        Optimization settings. Uses defaults if None.
    transfer_function_dn : Callable | None
        dH/dn with the same signature as transfer_function. Enables the analytic-Jacobian
        Gauss-Newton solver (config.optimizer="gauss-newton") and jac for scipy TNC/L-BFGS-B.
    on_frequency : Callable | None
        Called after each frequency with (frequencies done, frequencies in total, frequency
        in Hz, n, k), in the order of the sweep: from the peak of |H| up, then from below the
        peak down.

    Returns
    -------
    tuple[np.ndarray, np.ndarray]
        (n_optimal, k_optimal) arrays over the valid frequency range.
    """
    if config is None:
        config = OptimizationConfig()

    # Build frequency mask from stored range
    freq_range = data.windowed.freq_range
    freq = data.windowed.frequency
    freq_mask = (freq >= freq_range[0]) & (freq <= freq_range[1])

    # Frequency decimation (e.g. for OE thickness where full resolution isn't needed)
    if config.freq_step > 1:
        n_full = int(np.sum(freq_mask))
        true_indices = np.where(freq_mask)[0][::config.freq_step]
        freq_mask = np.zeros_like(freq_mask, dtype=bool)
        freq_mask[true_indices] = True
        logger.info(f"Frequency decimation: step={config.freq_step}, "
                    f"{n_full} -> {len(true_indices)} points")

    # Extract masked arrays
    omega = data.windowed.circular_frequency[freq_mask]
    H_measured = data.windowed.measured_transfer_function[freq_mask]
    sam_amplitude = np.abs(data.windowed.sam_spectrum[freq_mask])
    n_init = data.initial.n[freq_mask]
    k_init = data.initial.k[freq_mask]

    # Get error function
    error_func = ERROR_FUNCTIONS[config.error_function]

    # Guard: gauss-newton needs BOTH an analytic-gradient error function and the dH/dn callable.
    # Without them the loop would fall through to _run_inner_optimizer, which does not recognise
    # "gauss-newton" and raises a misleading "Unknown optimizer" error. Fail clearly and early here.
    if config.optimizer == "gauss-newton" and not (
            transfer_function_dn is not None and config.error_function in ERROR_GRADIENTS):
        raise ValueError(
            f"optimizer='gauss-newton' requires an analytic-gradient error function "
            f"(currently supported: {sorted(ERROR_GRADIENTS)}) and a transfer_function_dn callable, "
            f"but got error_function='{config.error_function}'. "
            f"Use a supported error function, or select one of the scipy optimizers instead.")

    # Setup start values: filtered-analytical or raw analytical
    filter_d = d
    if filter_d is None and data.thickness is not None:
        filter_d = data.thickness.value
    if config.filter_starts and config.n_eff is not None and filter_d is not None:
        from ..utils.filtering import butter_filter
        fsr_hz = c / (2.0 * config.n_eff * filter_d)
        df = (omega[1] - omega[0]) / (2 * np.pi)
        sampling_freq = 1.0 / df
        highcut = 1.0 / (2.0 * fsr_hz)
        n_start = butter_filter(n_init, sampling_freq, highcut=highcut, order=3)
        k_start = butter_filter(np.nan_to_num(k_init, nan=0.01),
                                sampling_freq, highcut=highcut, order=3)
        k_start = np.maximum(k_start, 0.0)
        use_tracking = False
        logger.info(f"Filtered-analytical start: FSR={fsr_hz/1e9:.1f} GHz, "
                    f"highcut={highcut:.4f}, tracking disabled")
    else:
        n_start = np.copy(n_init)
        k_start = np.copy(k_init)
        use_tracking = config.tracking

    # Output arrays
    n_optimal = np.full_like(omega, np.nan)
    k_optimal = np.full_like(omega, np.nan)

    # Bidirectional sweep: start at the sample's spectral peak (least noisy H), sweep outward
    peak_idx = int(np.argmax(sam_amplitude))
    sweep_up = list(range(peak_idx, len(omega)))
    sweep_down = list(range(peak_idx - 1, -1, -1))
    logger.info(f"Bidirectional sweep: peak at idx {peak_idx} "
                f"({EngFormatter('Hz')(omega[peak_idx] / (2 * np.pi))}), "
                f"{len(omega)} total points")

    prev_result = None
    peak_result = None
    done = 0
    unconverged = 0
    stops = Counter()
    n_on_bound = 0
    k_on_bound = 0

    for phase, indices in enumerate([sweep_up, sweep_down]):
        if phase == 1 and peak_result is not None:
            prev_result = peak_result  # seed downward from peak

        for idx in indices:
            omega_i = omega[idx]

            # Tracking: update start from previous result in sweep direction
            if use_tracking and prev_result is not None:
                if config.n_bounds[0] <= prev_result.x[0] <= config.n_bounds[1]:
                    n_start[idx] = prev_result.x[0]
                else:
                    logger.debug(f"Idx: {idx} of {len(omega)} ({EngFormatter('Hz')(omega_i / (2 * np.pi))}): "
                                  f"Tracking active but last result n={prev_result.x[0]:.2f} was outside bounds, "
                                  f"using analytical value {n_init[idx]:.2f}.")
                if config.k_bounds[0] <= prev_result.x[1] <= config.k_bounds[1]:
                    k_start[idx] = prev_result.x[1]
                else:
                    logger.debug(f"Idx: {idx} of {len(omega)} ({EngFormatter('Hz')(omega_i / (2 * np.pi))}): "
                                  f"Tracking active but last result k={prev_result.x[1]:.4f} was outside bounds, "
                                  f"using analytical value {k_init[idx]:.4f}.")

            n_i, k_i = n_start[idx], k_start[idx]

            # Fallback for invalid values
            if np.isnan(n_i) or not (config.n_bounds[0] < n_i < config.n_bounds[1]):
                n_i = 0.5 * (config.n_bounds[0] + config.n_bounds[1])
                logger.debug(f"Idx {idx}: n_start invalid, using midpoint fallback {n_i:.2f}")
            if np.isnan(k_i) or not (config.k_bounds[0] < k_i < config.k_bounds[1]):
                k_i = 0.01
                logger.debug(f"Idx {idx}: k_start invalid, using fallback {k_i:.4f}")

            have_grad = (transfer_function_dn is not None
                         and config.error_function in ERROR_GRADIENTS)

            if config.optimizer == "gauss-newton" and have_grad:
                # analytic-Jacobian Gauss-Newton (seeded from n_i,k_i = tracked prev frequency)
                n_val, k_val, stop = _gauss_newton(omega_i, H_measured[idx], transfer_function,
                                                   transfer_function_dn, n_i, k_i,
                                                   config.n_bounds, config.k_bounds, d=d)
                result = SimpleNamespace(x=np.array([n_val, k_val]))
                # Same as for a scipy minimizer below: where it stopped is no result
                if stop is not None:
                    unconverged += 1
                    stops[stop] += 1
                    result = SimpleNamespace(x=np.array([np.nan, np.nan]))
            else:
                def objective(x):
                    if d is None:
                        H_model_i = transfer_function(omega_i, x[0], x[1])
                    else:
                        H_model_i = transfer_function(omega_i, x[0], x[1], d)
                    return error_func(H_measured[idx], H_model_i)

                jac = None
                if have_grad and config.optimizer in ("TNC", "L-BFGS-B"):
                    grad_func = ERROR_GRADIENTS[config.error_function]

                    def jac(x):
                        if d is None:
                            H_i = transfer_function(omega_i, x[0], x[1])
                            dH_i = transfer_function_dn(omega_i, x[0], x[1])
                        else:
                            H_i = transfer_function(omega_i, x[0], x[1], d)
                            dH_i = transfer_function_dn(omega_i, x[0], x[1], d)
                        return grad_func(H_measured[idx], H_i, dH_i)

                result = _run_inner_optimizer(objective, n_i, k_i, config, jac=jac)
                # A minimizer that did not converge hands back where it stopped, often the start
                # value, which would pass for a result. It is no result, so it is left as NaN,
                # and the tracking falls back to the analytical start for the next frequency.
                if not result.success:
                    unconverged += 1
                    stops[config.optimizer] += 1
                    result = SimpleNamespace(x=np.array([np.nan, np.nan]))
            n_optimal[idx], k_optimal[idx] = result.x
            prev_result = result
            done += 1
            if on_frequency is not None:
                on_frequency(done, len(omega), omega_i / (2 * np.pi), *result.x)

            if idx == peak_idx:
                peak_result = result

            # Solutions on a bound, counted for one line at the end. n at either bound is
            # concerning. k at its upper bound is, k = 0 at the lower is normal for a
            # transparent material.
            if np.isclose(result.x[0], config.n_bounds[0]) or np.isclose(result.x[0], config.n_bounds[1]):
                n_on_bound += 1
            if np.isclose(result.x[1], config.k_bounds[1]) and not np.isinf(config.k_bounds[1]):
                k_on_bound += 1

    # One line for all of them: a hard band can fail at a thousand frequencies, and a warning
    # each would bury the log.
    if unconverged:
        why = ", ".join(f"{count} stopped at {stop}" if stop in GN_STOPS
                        else f"{count} failed in {stop}" for stop, count in stops.most_common())
        logger.warning(f"The optimizer did not converge at {unconverged} of {len(omega)} "
                       f"frequencies, which are left as NaN ({why}).")
    if n_on_bound:
        logger.warning(f"n sits on a bound of [{config.n_bounds[0]:.2f}, {config.n_bounds[1]:.2f}] "
                       f"at {n_on_bound} of {len(omega)} frequencies.")
    if k_on_bound:
        logger.warning(f"k sits on its upper bound {config.k_bounds[1]:.2f} "
                       f"at {k_on_bound} of {len(omega)} frequencies.")

    return n_optimal, k_optimal, freq_mask


def optimize_refractive_index(
    data: THzData,
    layer_stack: LayerStack | None = None,
    max_echoes: int = 5,
    config: OptimizationConfig | None = None,
    on_frequency: Callable[[int, int, float, float, float], None] | None = None,
) -> THzData:
    """
    Uses numerical optimization to find n and k values across frequency range
    by minimizing the error between measured and modeled transfer function.

    Parameters
    ----------
    data : THzData
        Data object. Must have windowed (with freq_range) and initial populated.
    layer_stack : LayerStack | None
        Layer stack to optimize. Default None creates single-layer from data.thickness.
    max_echoes : int
        Maximum echoes for multi-layer mode. For single-layer, uses data.echoes.n_echoes.
    config : OptimizationConfig | None
        Optimization settings. Uses defaults if None.
    on_frequency : Callable | None
        Called after each frequency with (frequencies done, frequencies in total, frequency
        in Hz, n, k), for progress and live display. See _optimize_nk_loop.

    Returns
    -------
    THzData
        Data with optimized field populated.
    """
    if config is None:
        config = OptimizationConfig()

    # Input validation
    if not isinstance(data, THzData):
        raise ValueError("Provided data is not of the type THzData.")
    if data.windowed is None or data.windowed.freq_range is None:
        raise ValueError("Data missing windowed data with freq_range. Run window() and calculate_fft() first.")
    if data.initial is None:
        raise ValueError("Data missing initial values. Run get_initial_refractive_index() first.")
    if config.error_function not in ERROR_FUNCTIONS:
        raise ValueError(f"Unknown error function '{config.error_function}'. "
                         f"Available: {list(ERROR_FUNCTIONS.keys())}")

    # Auto-create LayerStack if not provided (single-layer mode)
    if layer_stack is None:
        if data.thickness is None or np.isnan(data.thickness.value):
            raise ValueError("Data missing thickness. Run extract_thickness() first.")
        if data.echoes is None:
            raise ValueError("Data missing echo analysis. Run analyze_echoes() first.")
        layer_stack = LayerStack(layers=[
            Layer("sample", thickness=data.thickness.value)
        ])
        n_echoes_to_use = data.echoes.n_echoes
    else:
        if not validate_layer_stack(layer_stack):
            raise ValueError("Invalid LayerStack configuration.")
        n_echoes_to_use = max_echoes

    # Build transfer function
    time_cutoff = data.windowed.time[-1] - data.windowed.time[np.argmax(np.abs(data.windowed.sam_time_signal))]
    # The solve layer has no index yet: the search range prunes on amplitude, and the
    # measured echo index, when there is one, sharpens the arrival-time estimate.
    builder_config = PathBuilderConfig(
        max_echoes=n_echoes_to_use, time_cutoff=time_cutoff, n_bounds=config.n_bounds,
        n_expected=data.echoes.n if data.echoes is not None else None)
    builder = PathBuilder(layer_stack, builder_config)
    builder.build_paths()
    # Build H and its analytic derivative dH/dn (enables gauss-newton and jac for scipy TNC/L-BFGS-B)
    transfer_function, transfer_function_dn = builder.build_transfer_function_with_derivatives()

    # Run optimization loop
    n_optimal, k_optimal, freq_mask = _optimize_nk_loop(
        data, transfer_function, d=None, config=config, transfer_function_dn=transfer_function_dn,
        on_frequency=on_frequency)

    # Store result - full arrays with NaN outside valid range
    n_full = np.full(len(data.windowed.frequency), np.nan)
    k_full = np.full(len(data.windowed.frequency), np.nan)
    n_full[freq_mask] = n_optimal
    k_full[freq_mask] = k_optimal

    data_optimized = OptimizedResult(
        n=n_full,
        k=k_full,
        alpha=0.01 * 2 * data.windowed.circular_frequency * k_full / c,
        n_echoes=n_echoes_to_use,
        error_function=config.error_function,
        optimization_algorithm=config.optimizer
    )

    return replace(data, optimized=data_optimized)
