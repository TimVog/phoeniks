import logging

import numpy as np
from matplotlib.ticker import EngFormatter
from scipy.constants import c
from scipy.optimize import minimize

from ..types import THzData, OptimizedResult, LayerStack, Layer
from .error_functions import duvillaret, zhou
from .path_builder import PathBuilder, PathBuilderConfig
from ..utils.validation import validate_layer_stack
from ..utils.signal import detect_frequency_band

logger = logging.getLogger(__name__)

ERROR_FUNCTIONS = {"duvillaret": duvillaret,
                   "zhou": zhou}


def _log_boundary_warning(idx, total, omega_i, name, value, bounds):
    logger.warning(f"Idx: {idx} of {total} ({EngFormatter('Hz')(omega_i / (2 * np.pi))}): "
                   f"Found solution {value:.2f} for {name} is close to boundaries "
                   f"[{bounds[0]:.2f}, {bounds[1]:.2f}].")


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


def optimize_refractive_index(
    data: THzData,
    layer_stack: LayerStack | None = None,
    freq_range: tuple[float, float] | None = None,
    max_echoes: int = 5,
    error_function: str = "duvillaret",
    optimizer: str = "TNC",
    tracking: bool = True,
    n_bounds: tuple[float, float] = (1.3, 5.0),
    k_bounds: tuple[float, float] = (0.0, np.inf),
) -> THzData:
    """
    Uses numerical optimization to find an n and k value for a given frequency
    by minimizing the error between the measured transfer function and the synthetic model one.

    Parameters
    ----------
    data: THzData
        Data object of type THzData.
    layer_stack: LayerStack | None
        Layer stack of layers to optimize. Default is None, then a single layer in the Layer stack will be created.
    freq_range: tuple[float, float] | None
        Frequency range (Hz) to optimize over. Default is None, then auto-detected from signal amplitude.
    max_echoes: int
        Maximum number of echoes for multi-layer mode. Default is 5.
        For single-layer (layer_stack=None), uses data.echoes.n_echoes instead.
    error_function: str
        String of the error function used to calculate difference between H_measured and H_model.
        Default is 'duvillaret'.
    optimizer: str
        Optimization algorithm to find n and k which minimizes error.
        Default is 'TNC'.
    tracking
        Using optimized result from previous frequency as starting value for current optimization.
        Default is True.
    n_bounds
        Boundaries for n for the optimization algorithm.
        Default is (1.3, 5.0).
    k_bounds
        Boundaries for k for the optimization algorithm.
        Default is (0.0, np.inf)

    Returns
    -------
    THzData (THzData object containing 'optimized')
    """
    # Input validation
    if not isinstance(data, THzData):
        raise ValueError("Provided data is not of the type THzData.")
    if data.windowed is None:
        raise ValueError("Data does not contain windowed data. Execute window() first.")
    if data.initial is None:
        raise ValueError("Data does not contain initial refractive indices. Execute compute_initial_nk() first.")
    if data.windowed.circular_frequency is None or data.windowed.measured_transfer_function is None:
        raise ValueError("Windowed data missing frequency domain. Execute fft() and compute_transfer_function() first.")
    if error_function not in ERROR_FUNCTIONS.keys():
        raise NotImplementedError(f"Error function {error_function} not implemented. "
                                  f"Only available: {ERROR_FUNCTIONS.keys()}")

    # Auto-create LayerStack if not provided (single-layer mode)
    if layer_stack is None:
        # These are only required for single-layer auto mode
        if data.thickness is None or np.isnan(data.thickness.value):
            raise ValueError("Data does not contain thickness or it is invalid. Execute extract_thickness() first.")
        if data.echoes is None:
            raise ValueError("Data was not tested for echoes yet. Execute analyze_echoes() first.")
        layer_stack = LayerStack(layers=[
            Layer("sample", thickness=data.thickness.value)
        ])
        n_echoes_to_use = data.echoes.n_echoes
    else:
        # Multi-layer: validate the provided LayerStack
        if not validate_layer_stack(layer_stack):
            raise ValueError("Invalid LayerStack configuration.")
        n_echoes_to_use = max_echoes

    # Build transfer function once
    time_cutoff = data.windowed.time[-1] - data.windowed.time[np.argmax(np.abs(data.windowed.sam_time_signal))]
    config = PathBuilderConfig(max_echoes=n_echoes_to_use,
                               time_cutoff=time_cutoff)
    builder = PathBuilder(layer_stack, config)
    transfer_function = builder.build_transfer_function()

    # Determine frequency range
    if freq_range is None:
        # Auto-detect from signal
        freq_range = detect_frequency_band(
            data.windowed.frequency,
            data.windowed.sam_spectrum
        )

    # Create mask for valid frequencies
    freq = data.windowed.frequency
    freq_mask = (freq >= freq_range[0]) & (freq <= freq_range[1])

    # Only optimize within valid range
    omega = data.windowed.circular_frequency[freq_mask]
    H_measured = data.windowed.measured_transfer_function[freq_mask]
    n_init = data.initial.n[freq_mask]
    k_init = data.initial.k[freq_mask]

    # Correct phase offset using analytical n as anchor
    H_measured, phase_offset = _correct_phase_using_analytical(
        omega, H_measured, n_init, data.thickness.value
    )

    # Retrieve callable function from string
    error_func = ERROR_FUNCTIONS[error_function]

    # Setup arrays for start values
    if tracking:
        n_start = np.full_like(omega, np.nan)
        k_start = np.full_like(omega, np.nan)
        n_start[0], k_start[0] = n_init[0], k_init[0]
    else:
        n_start, k_start = n_init, k_init

    # Setup arrays for saving result
    n_optimal = np.full_like(omega, np.nan)
    k_optimal = np.full_like(omega, np.nan)

    for idx in range(len(omega)):
        # Values at the current iteration
        omega_i = omega[idx]
        H_meas_i = H_measured[idx]

        # Check if tracking is true, reusing previous solution for next start value
        if tracking and idx > 0:
            if n_bounds[0] < result.x[0] < n_bounds[1]:
                n_start[idx] = result.x[0]
            else:
                n_start[idx] = n_init[idx]
                logger.warning(f"Idx: {idx} of {len(omega)} ({EngFormatter('Hz')(omega_i / (2 * np.pi))}): "
                               f"Tracking active but last result n={result.x[0]} was "
                               f"outside boundaries [{n_bounds[0]:.2f}, {n_bounds[1]:.2f}], "
                               f"using instead analytical result {n_init[idx]:.2f} as start value.")

            if k_bounds[0] < result.x[1] < k_bounds[1]:
                k_start[idx] = result.x[1]
            else:
                k_start[idx] = k_init[idx]
                logger.warning(f"Idx: {idx} of {len(omega)} ({EngFormatter('Hz')(omega_i / (2 * np.pi))}): "
                               f"Tracking active but last result k={result.x[1]} was "
                               f"outside boundaries [{k_bounds[0]:.2f}, {k_bounds[1]:.2f}], "
                               f"using instead analytical result {k_init[idx]:.2f} as start value.")

        n_i = n_start[idx]
        k_i = k_start[idx]

        # Ensure initial values are within bounds
        if np.isnan(n_i) or n_i < n_bounds[0] or n_i > n_bounds[1]:
            n_i = 0.5 * (n_bounds[0] + n_bounds[1])  # Midpoint fallback
            logger.debug(f"Idx {idx}: n_init invalid, using fallback {n_i:.2f}")
        if np.isnan(k_i) or k_i < k_bounds[0] or k_i > k_bounds[1]:
            k_i = 0.01  # Small positive fallback
            logger.debug(f"Idx {idx}: k_init invalid, using fallback {k_i:.2f}")

        # In-line objective function to reduce number of parameters
        def objective(x):
            n, k = x
            H_model_i = transfer_function(omega_i, n, k)
            return error_func(H_meas_i, H_model_i)

        # Search for optimal n and k for given parameter (values, error function, algorithm)
        result = minimize(objective,
                          x0=(n_i, k_i),
                          method=optimizer,
                          bounds=((n_bounds[0], n_bounds[1]),
                                  (k_bounds[0], k_bounds[1])))
        n_optimal[idx] = result.x[0]
        k_optimal[idx] = result.x[1]

        if np.isclose(result.x[0], n_bounds[0]) or np.isclose(result.x[0], n_bounds[1]):
            _log_boundary_warning(idx, len(omega), omega_i, "n", result.x[0], n_bounds)
        if np.isclose(result.x[1], k_bounds[0]) or np.isclose(result.x[1], k_bounds[1]):
            _log_boundary_warning(idx, len(omega), omega_i, "k", result.x[1], k_bounds)

    # Store result - full arrays with NaN outside valid range
    n_full = np.full(len(data.windowed.frequency), np.nan)
    k_full = np.full(len(data.windowed.frequency), np.nan)
    n_full[freq_mask] = n_optimal
    k_full[freq_mask] = k_optimal

    data_optimized = OptimizedResult(n=n_full,
                                     k=k_full,
                                     alpha=0.01 * 2 * data.windowed.circular_frequency * k_full / c,
                                     n_echoes=n_echoes_to_use,
                                     error_function=error_function,
                                     optimization_algorithm=optimizer)

    data = THzData(raw=data.raw,
                   cut=data.cut,
                   interpolated=data.interpolated,
                   echoes=data.echoes,
                   windowed=data.windowed,
                   thickness=data.thickness,
                   initial=data.initial,
                   optimized=data_optimized,
                   )
    return data