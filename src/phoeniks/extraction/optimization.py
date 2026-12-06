import logging
import math
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, replace
from types import SimpleNamespace

import numpy as np
from matplotlib.ticker import EngFormatter
from scipy.constants import c
from scipy.optimize import differential_evolution, minimize

from .._warn import warn
from ..io.result_header import writable
from ..preprocessing.windowing import echo_cutoff, echoes_in_window, windowed_delay
from ..types import N_AIR, FoundThickness, Layer, LayerStack, OptimizedResult, THzData
from ..utils.stage_warnings import stage
from ..utils.validation import validate_layer_stack
from .error_functions import duvillaret, duvillaret_grad, zhou
from .path_builder import PathBuilder, PathBuilderConfig, _per_frequency, known_frequency_range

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
# A frequency whose analytic start value is NaN, so the optimizer is not started there
NO_START = "had no start value"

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
    filter_starts : bool
        Lowpass-filter analytical n,k to remove FP wiggles before optimization.
        Requires n_eff and d. Default False.
    n_eff : float | None
        Effective refractive index for FSR calculation when filter_starts=True.
    n_bounds : tuple[float, float]
        Bounds for refractive index n. Default (1.3, 8.0).
    k_bounds : tuple[float, float]
        Bounds for extinction coefficient k. Default (-0.1, inf).
    """
    error_function: str = "duvillaret"
    optimizer: str = "gauss-newton"
    filter_starts: bool = False
    n_eff: float | None = None
    n_bounds: tuple[float, float] = (1.3, 8.0)
    k_bounds: tuple[float, float] = (-0.1, np.inf)
    freq_step: int = 1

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


def _close(a, b):
    """np.isclose with its default tolerances, for two single numbers.

    math.isclose replaces np.isclose for speed. The bound checks run once per frequency, and on
    single numbers np.isclose took about half of a qs_scheller run.
    """
    return math.isclose(a, b, rel_tol=1e-5, abs_tol=1e-8)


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
    at_bound = (_close(n, n_bounds[0]) or _close(n, n_bounds[1])
                or _close(k, k_bounds[0]) or _close(k, k_bounds[1]))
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
        in Hz, n, k), from the lowest frequency up.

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
    n_init = data.initial.n[freq_mask]
    k_init = data.initial.k[freq_mask]

    # Get error function
    error_func = ERROR_FUNCTIONS[config.error_function]

    # Guard: gauss-newton needs BOTH an analytic-gradient error function and the dH/dn callable.
    # Without them the loop would fall through to _run_inner_optimizer, which does not recognize
    # "gauss-newton" and raises a misleading "Unknown optimizer" error. Fail clearly and early here.
    if config.optimizer == "gauss-newton" and not (
            transfer_function_dn is not None and config.error_function in ERROR_GRADIENTS):
        raise ValueError(
            f"optimizer='gauss-newton' requires an analytic-gradient error function "
            f"(currently supported: {sorted(ERROR_GRADIENTS)}) and a transfer_function_dn callable, "
            f"but got error_function='{config.error_function}'. "
            f"Use a supported error function, or select one of the scipy optimizers instead.")

    # Start values: the analytic approximation, low-pass filtered on request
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
        logger.info(f"Filtered-analytical start: FSR={fsr_hz/1e9:.1f} GHz, "
                    f"highcut={highcut:.4f}")
    else:
        n_start = n_init
        k_start = k_init

    # Output arrays
    n_optimal = np.full_like(omega, np.nan)
    k_optimal = np.full_like(omega, np.nan)

    unconverged = 0
    stops = Counter()
    n_on_bound = 0
    k_on_bound = 0

    # Each frequency starts from the analytic approximation, which is within the echo ripple
    # r^2 * c / (omega d) of its root, so no frequency depends on another
    for idx, omega_i in enumerate(omega):
        n_i, k_i = n_start[idx], k_start[idx]

        # A start outside the bounds starts on the nearer bound. The phase is wrapped, so every
        # 2 pi branch of n is a root, and the optimizer converges on the branch nearest its
        # start: from the bound that is the true one when the bounds hold it, and otherwise
        # the solution stays on the bound, where the count below reports it. A start far
        # inside, such as the middle of the bounds, would land on another branch unreported.
        # Without a start value there is no branch to pick, and the frequency is left as NaN.
        if not np.isnan(n_i):
            n_i = min(max(n_i, config.n_bounds[0]), config.n_bounds[1])
        if np.isnan(k_i) or not (config.k_bounds[0] < k_i < config.k_bounds[1]):
            k_i = 0.01
            logger.debug(f"Idx {idx}: k_start invalid, using fallback {k_i:.4f}")

        have_grad = (transfer_function_dn is not None
                     and config.error_function in ERROR_GRADIENTS)

        if np.isnan(n_i):
            unconverged += 1
            stops[NO_START] += 1
            result = SimpleNamespace(x=np.array([np.nan, np.nan]))
        elif config.optimizer == "gauss-newton" and have_grad:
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
            # This frequency's values bound as defaults, so each closure keeps its own
            def objective(x, omega_i=omega_i, H_meas_i=H_measured[idx]):
                if d is None:
                    H_model_i = transfer_function(omega_i, x[0], x[1])
                else:
                    H_model_i = transfer_function(omega_i, x[0], x[1], d)
                return error_func(H_meas_i, H_model_i)

            jac = None
            if have_grad and config.optimizer in ("TNC", "L-BFGS-B"):
                def jac(x, omega_i=omega_i, H_meas_i=H_measured[idx],
                        grad_func=ERROR_GRADIENTS[config.error_function]):
                    if d is None:
                        H_i = transfer_function(omega_i, x[0], x[1])
                        dH_i = transfer_function_dn(omega_i, x[0], x[1])
                    else:
                        H_i = transfer_function(omega_i, x[0], x[1], d)
                        dH_i = transfer_function_dn(omega_i, x[0], x[1], d)
                    return grad_func(H_meas_i, H_i, dH_i)

            result = _run_inner_optimizer(objective, n_i, k_i, config, jac=jac)
            # A minimizer that did not converge hands back where it stopped, often the start
            # value, which would pass for a result. It is no result, so it is left as NaN.
            if not result.success:
                unconverged += 1
                stops[config.optimizer] += 1
                result = SimpleNamespace(x=np.array([np.nan, np.nan]))
        n_optimal[idx], k_optimal[idx] = result.x
        if on_frequency is not None:
            on_frequency(idx + 1, len(omega), omega_i / (2 * np.pi), *result.x)

        # Solutions on a bound, counted for one line at the end. n at either bound is
        # concerning. k at its upper bound is, k = 0 at the lower is normal for a
        # transparent material.
        if _close(result.x[0], config.n_bounds[0]) or _close(result.x[0], config.n_bounds[1]):
            n_on_bound += 1
        if _close(result.x[1], config.k_bounds[1]) and not np.isinf(config.k_bounds[1]):
            k_on_bound += 1

    # One line for all of them: a hard band can fail at a thousand frequencies, and a warning
    # each would bury the log.
    if unconverged:
        why = ", ".join(f"{count} stopped at {stop}" if stop in GN_STOPS
                        else f"{count} {stop}" if stop == NO_START
                        else f"{count} failed in {stop}" for stop, count in stops.most_common())
        warn(logger, f"The optimizer did not converge at {unconverged} of {len(omega)} "
                       f"frequencies, which are left as NaN ({why}).")
    if n_on_bound:
        warn(logger, f"n sits on a bound of [{config.n_bounds[0]:.2f}, {config.n_bounds[1]:.2f}] "
                       f"at {n_on_bound} of {len(omega)} frequencies.")
    if k_on_bound:
        warn(logger, f"k sits on its upper bound {config.k_bounds[1]:.2f} "
                       f"at {k_on_bound} of {len(omega)} frequencies.")

    return n_optimal, k_optimal, freq_mask


def _check_delay(data: THzData, sample: LayerStack, reference: LayerStack | None,
                 n_bounds: tuple[float, float]) -> None:
    """Warn when the sample's pulse arrives earlier or later behind the reference's than the
    layers allow, with the solved layers anywhere in n_bounds.

    Too early is a layer not in the beam as the stack says, a cuvette not filled where the beam
    passes for example, or a moved time zero. Too late is a moved time zero: a delay line moved
    between the measurements, a filter in the probe beam, a change in purging. The margin, a
    twentieth of the range and 20 fs, leaves room for a group index a little off the bounds."""
    def excess(stack: LayerStack | None, n_solve: float) -> float:
        """Optical path over the ambient medium, sum of (n - n_ambient) d, in (m)."""
        total = 0.0
        for layer in (stack.layers if stack is not None else []):
            if isinstance(layer.material, str):
                n = n_solve
            elif isinstance(layer.material, np.ndarray) and layer.material.shape == (1, 2):
                n = float(layer.material[0, 0])
            else:
                n = float(np.median(_per_frequency(layer)[1]))
            total += (n - sample.n_ambient) * float(layer.thickness or 0.0)
        return total

    n_low, n_high = min(n_bounds), max(n_bounds)
    shortest = (excess(sample, n_low) - excess(reference, n_low)) / c
    longest = (excess(sample, n_high) - excess(reference, n_high)) / c
    margin = (longest - shortest) / 20 + 20e-15
    delay = windowed_delay(data)
    fmt = EngFormatter("s")
    moved = ("did the time zero move between the two measurements: a moved delay line (a time "
             "offset in load), a filter in the probe beam, a change in purging?")
    if delay < shortest - margin:
        warn(logger, f"The sample's pulse arrives {fmt(delay)} behind the reference's, less than "
                       f"the {fmt(shortest)} the layers allow with n >= {n_low}. Is every layer in the "
                       f"beam as the stack says, a cuvette filled where the beam passes? Or {moved}")
    elif delay > longest + margin:
        warn(logger, f"The sample's pulse arrives {fmt(delay)} behind the reference's, more than "
                       f"the {fmt(longest)} the layers allow with n <= {n_high}. Or {moved}")


def _writable_thickness(thickness: float) -> float:
    """thickness as the result file can state it, a found one keeping how it was found."""
    moved = writable(thickness, "mm")
    return thickness.moved_to(moved) if isinstance(thickness, FoundThickness) else moved


@stage
def optimize_refractive_index(
    data: THzData,
    layer_stack: LayerStack | None = None,
    max_echoes: int = 5,
    config: OptimizationConfig | None = None,
    on_frequency: Callable[[int, int, float, float, float], None] | None = None,
    n_ambient: float = N_AIR,
    reference_stack: LayerStack | None = None,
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
    n_ambient : float
        Refractive index of the ambient medium, which the sample replaces in the beam
        path. Default N_AIR, dry air.
    reference_stack : LayerStack | None
        The known layers the reference was measured through, for example the empty cuvette for a
        liquid in a cuvette. Default None, the reference is the ambient medium over the sample's
        thickness.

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
            Layer("sample", thickness=writable(data.thickness.value, "mm"))
        ], n_ambient=n_ambient)
        n_echoes_to_use = echoes_in_window(data)
    else:
        if not validate_layer_stack(layer_stack):
            raise ValueError("Invalid LayerStack configuration.")
        n_echoes_to_use = max_echoes
    # Each thickness as the result file can state it, a few units in the last place at most
    layer_stack, reference_stack = (
        None if stack is None else replace(stack, layers=[
            replace(layer, thickness=None if layer.thickness is None else _writable_thickness(layer.thickness))
            for layer in stack.layers])
        for stack in (layer_stack, reference_stack))

    # Build transfer function
    time_cutoff = echo_cutoff(data)
    # The solve layer has no index yet: the search range prunes on amplitude, and the
    # measured echo index, when there is one, sharpens the arrival-time estimate.
    builder_config = PathBuilderConfig(
        max_echoes=n_echoes_to_use, time_cutoff=time_cutoff, n_bounds=config.n_bounds,
        n_expected=data.echoes.n if data.echoes is not None else None)
    builder = PathBuilder(layer_stack, builder_config, reference_stack=reference_stack)
    builder.build_paths()
    # The echoes the model holds, fewer than asked for when the later ones arrive past the window
    n_echoes_to_use = max(path.echo_level for path in builder.paths)
    # Build H and its analytic derivative dH/dn (enables gauss-newton and jac for scipy TNC/L-BFGS-B)
    transfer_function, transfer_function_dn = builder.build_transfer_function_with_derivatives()

    _check_delay(data, layer_stack, reference_stack, config.n_bounds)

    # A known material given per frequency has no model outside the frequencies it is given at:
    # the band is narrowed to them rather than failing at every frequency outside. The result
    # carries the narrowed band, so it is what a result file and its rows say.
    band_data = data
    known = known_frequency_range(layer_stack, reference_stack)
    if known is not None:
        low, high = data.windowed.freq_range
        narrowed = (max(low, known[0]), min(high, known[1]))
        if narrowed[0] >= narrowed[1]:
            raise ValueError(f"The known materials are given from {EngFormatter('Hz')(known[0])} to "
                             f"{EngFormatter('Hz')(known[1])}, outside the band.")
        if narrowed != (low, high):
            warn(logger, f"The known materials are given from {EngFormatter('Hz')(known[0])} to "
                           f"{EngFormatter('Hz')(known[1])}: the extraction runs from "
                           f"{EngFormatter('Hz')(narrowed[0])} to {EngFormatter('Hz')(narrowed[1])}.")
            band_data = replace(data, windowed=replace(data.windowed, freq_range=narrowed))

    # Run optimization loop
    n_optimal, k_optimal, freq_mask = _optimize_nk_loop(
        band_data, transfer_function, d=None, config=config, transfer_function_dn=transfer_function_dn,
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
        optimization_algorithm=config.optimizer,
        layer_stack=layer_stack,
        reference_stack=reference_stack,
        n_bounds=tuple(config.n_bounds),
        k_bounds=tuple(config.k_bounds),
        freq_step=config.freq_step,
        model_paths=len(builder.paths),
        model_reference_paths=builder.reference_paths,
        start_filter_n=config.n_eff if config.filter_starts and config.n_eff is not None else None,
        amplitude_cutoff=builder_config.amplitude_cutoff,
        amplitude_frequency=builder_config.omega_for_pruning / (2 * np.pi),
        time_cutoff=builder_config.time_cutoff,
    )

    return replace(band_data, optimized=data_optimized)
