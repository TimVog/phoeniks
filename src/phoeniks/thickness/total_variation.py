import logging

import numpy as np
from scipy.optimize import minimize
from scipy.constants import c
from matplotlib.ticker import EngFormatter

from ..types import THzData, ThicknessResult
from ..utils.analytical import compute_initial_nk
from ..extraction.transfer_function import transfer_function

logger = logging.getLogger(__name__)

def _compute_total_variation(n: np.ndarray,
                             k: np.ndarray,
                             freq_mask: np.ndarray) -> float:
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

    Returns
    -------
        float
            Amount of total variation in n and k for masked frequency range.
    """
    n_masked = n[freq_mask]
    k_masked = k[freq_mask]
    return np.sum(np.abs(n_masked[:-1] - n_masked[1:]) + np.abs(k_masked[:-1] - k_masked[1:]))

def tv_analytical(data: THzData,
                       d_initial: float,
                       freq_start: float = 0.24e12,
                       freq_end: float = 1.4e12,
                       tolerance: float = 1e-7,
                       n_0: float = 1.00027,
                       correct_phase: bool = True) -> THzData:
    """
    tv_analytical is a local thickness extraction algorithm from THz-TDS data.
    By measuring the introduced oscillation when providing the wrong thickness,
    one can vary the thickness to minimize these artifacts, leading to the true thickness of the sample.

    Analytical implementation of Dorney's total variation method, constructed during the development of phoeniks.
    Uses internal analytical formula for phase extraction, makes iterative downhill optimization no longer necessary.
    Uses Nelder-Mead optimization algorithm, only few different thicknesses have to be tried before finding local solution.

    Parameters
    ----------
    data: THzData
        Data with windowed field populated (needs FFT results)
    d_initial: float
        User provided initial thickness in (m). Must be provided since this is a local optimization algorithm.
    freq_start: float
        Start frequency of the evaluate frequency range to measure total variation in (Hz). Default is 0.24 THz.
    freq_end: float
        End frequency of the evaluate frequency range to measure total variation in (Hz). Default is 1.4 THz.
    tolerance: float
        Tolerance of the optimization algorithm (stop condition) in (m). Default is 100 nm.
    n_0: float
        Refractive index of air/vacuum which was before at the sample's position. Default is 1.00027.
    correct_phase: bool
        Especially for large optical thickness, the extracted phase can show 1/x behavior.
        When true, this gets automatically corrected. Default is true.


    Returns
    -------
        THzData
            Data with thickness field populated.
    """
    # Validate input
    if data.windowed is None or data.windowed.measured_transfer_function is None:
        raise ValueError("Data must have FFT computed. Run calculate_fft() first.")
    omega = data.windowed.circular_frequency
    frequency = data.windowed.frequency
    freq_mask = (frequency >= freq_start) & (frequency <= freq_end)
    if np.sum(freq_mask) < 10:
        logger.warning("Frequency range too narrow for reliable TV calculation.")
    H = data.windowed.measured_transfer_function
    def objective(d):
        n, k, _ = compute_initial_nk(omega, d[0], H, n_0, correct_phase, (freq_start, freq_end))
        return _compute_total_variation(n, k, freq_mask)
    result = minimize(objective,
                      x0=np.array([d_initial]),
                      options={"initial_simplex": np.array([[d_initial], [d_initial + 5e-6]])},
                      method="Nelder-Mead",
                      tol=tolerance)
    if result.success:
        d_final = result.x[0]
        logger.info(f"Found solution with tv_analytical. "
                    f"Initial: {EngFormatter('m')(d_initial)}, Optimized: {EngFormatter('m')(d_final)}")
        thickness_result = ThicknessResult(value=d_final, method="tv_analytical")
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
        logger.warning(f"Finding thickness with tv_analytical failed. "
                       f"Initial guess was: {EngFormatter('m')(d_initial)}")
        thickness_result = ThicknessResult(value=np.nan, method="tv_analytical")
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


def _dorney_initialize_nk(time: np.ndarray,
                          omega: np.ndarray,
                          H: np.ndarray,
                          n_echoes: int | str,
                          d_guess: float,
                          n_0: float = 1.00027,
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
    n_0: float
        Refractive index of the surrounding medium. Default is 1.00027 (for air/vacuum).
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
    # We have to specify the number of points used for the FFT to recover the original time axis,
    # otherwise the time axis would be longer due to the added zero-padding,
    # which is not bringing any benefit for finding the peak in the impulse response
    H_time_domain = np.fft.irfft(H, n=len(time))
    delta_time = time[np.argmax(np.abs(H_time_domain))]
    n_initial = (delta_time * c / d_guess) + n_0

    k_initial = 0.0
    H_model_abs = np.abs(transfer_function(n_initial, k_initial, d_guess, omega, n_echoes, n_0))
    while np.all(H_model_abs >= np.abs(H)) and k_initial < k_max:
        k_initial += K_STEP
        H_model_abs = np.abs(transfer_function(n_initial, k_initial, d_guess, omega, n_echoes, n_0))
    return n_initial, k_initial, delta_time

def _dorney_gradient_descent(omega: np.ndarray,
                             H_meas: np.ndarray,
                             d_guess: float,
                             n_initial: float,
                             k_initial: float,
                             n_echoes: int | str,
                             n_0: float = 1.00027,
                             epsilon: float = 0.01,
                             max_iter: int = 100) -> tuple[np.ndarray, np.ndarray]:
    """
    Iterative gradient descent to find n(omega) and k(omega).
    Works on full arrays, with phase unwrapping done each iteration.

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
    n_0: float
        Refractive index of the surrounding medium. Default is 1.00027 for air.
    epsilon: float = 0.01
        Weighting factor for error evaluation.
    max_iter: int = 100
        Number of max. iterations for iterative gradient descend algorithm.

    Returns
    -------
        tuple[np.ndarray, np.ndarray]
            Optimized n(omega) and k(omega) arrays.
    """
    # Initialize n, k as constant arrays
    n = np.full_like(omega, n_initial, dtype=float)
    k = np.full_like(omega, k_initial, dtype=float)

    # Pre-compute measured quantities (unwrap once)
    H_meas_abs = np.abs(H_meas)
    phase_meas = np.unwrap(np.angle(H_meas))

    prev_error = np.inf
    for iteration in range(max_iter):
        # Compute model for current n(omega), k(omega)
        H_model = transfer_function(n, k, d_guess, omega, n_echoes, n_0)
        phase_model = np.unwrap(np.angle(H_model))
        # Errors
        magnitude_error = H_meas_abs - np.abs(H_model)
        phase_error = phase_meas - phase_model
        # Total error for convergence
        total_error = np.sum(np.abs(magnitude_error) + np.abs(phase_error))
        logger.debug(f"i:{iteration:3d}\tTotal error: {total_error:.3E}")

        # Dorney's monotonic stopping criterion
        if total_error >= prev_error:
            logger.debug(f"Monotonic stopping criterion reached at {iteration}/{max_iter}.")
            break
        prev_error = total_error

        # Update (for each frequency in the array)
        n = n + epsilon * phase_error
        k = k + epsilon * magnitude_error
    if iteration == max_iter - 1:
        logger.warning(f"Exhausted max_itr={max_iter} during gradient descent.")

    return n, k


def tv_dorney(data: THzData,
            d_guess: float,
            freq_start: float = 0.24e12,
            freq_end: float = 1.4e12,
            n_min: float = 1.2,
            n_max: float = 8.0,
            tolerance: float = 1e-7,
            n_0: float = 1.00027,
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
    freq_start: float
        Start frequency of the evaluate frequency range to measure total variation in (Hz). Default is 0.24 THz.
    freq_end: float
        End frequency of the evaluate frequency range to measure total variation in (Hz). Default is 1.4 THz.
    n_min: float
        Min. expected refractive index, which restricts possible thickness values for the sample. Default is 1.2.
    n_max: float
        Max. expected refractive index, which restricts possible thickness values for the sample. Default is 8.0.
    tolerance: float
        Tolerance of the optimization algorithm (stop condition) in (m). Default is 100 nm.
    n_0: float
        Refractive index of air which was before at the sample's position. Default is 1.00027.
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
    if d_guess <= 0:
        raise ValueError("Guessed thickness must be larger than 0.")
    # Read-out relevant data
    time = data.windowed.time
    frequency = data.windowed.frequency
    omega = data.windowed.circular_frequency
    H = data.windowed.measured_transfer_function
    n_echoes = data.echoes.n_echoes
    n_initial, k_initial, delta_time = _dorney_initialize_nk(time, omega, H, n_echoes, d_guess, n_0, k_max)
    # Compute thickness bounds
    d_min = delta_time * c / (n_max - n_0)
    d_max = delta_time * c / (n_min - n_0)
    if not d_min <= d_guess <= d_max:
        if d_min > d_guess:
            logger.warning(f"Guessed thickness d={EngFormatter('m')(d_guess)} outside boundaries, "
                           f"set to d={EngFormatter('m')(d_min)}.")
            d_guess = d_min
        elif d_guess > d_max:
            logger.warning(f"Guessed thickness d={EngFormatter('m')(d_guess)} outside boundaries, "
                           f"set to d={EngFormatter('m')(d_max)}.")
            d_guess = d_max
        n_initial, k_initial, delta_time = _dorney_initialize_nk(time, omega, H, n_echoes, d_guess, n_0,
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
        n, k = _dorney_gradient_descent(omega_mask, H_mask, d[0], n_initial, k_initial, n_echoes, n_0)
        logger.info(f"Optimizing thickness:\t{EngFormatter('m')(d[0])}\t"
                    f"n_mean={np.mean(n):.2f}\tk_mean={np.mean(k):.2f}")
        return _compute_total_variation(n, k, np.ones(len(n), dtype=bool))
    result = minimize(objective,
                      x0=np.array([d_guess]),
                      options={"initial_simplex": np.array([[d_guess], [d_guess + 5e-6]])},
                      method="Nelder-Mead",
                      tol=tolerance)
    if result.success:
        d_final = result.x[0]
        logger.info(f"Found solution with tv_dorney. "
                    f"Initial: {EngFormatter('m')(d_guess)}, Optimized: {EngFormatter('m')(d_final)}")
        thickness_result = ThicknessResult(value=d_final, method="tv_dorney")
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
        logger.warning(f"Finding thickness with tv_dorney failed. "
                       f"Initial guess was: {EngFormatter('m')(d_guess)}")
        thickness_result = ThicknessResult(value=np.nan, method="tv_dorney")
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
