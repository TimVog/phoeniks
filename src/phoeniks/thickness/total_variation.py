import logging

import numpy as np
from scipy.optimize import minimize

from phoeniks.types import THzData, ThicknessResult
from matplotlib.ticker import EngFormatter
from phoeniks.utils.analytical import compute_initial_nk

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
                       n_0: float = 1,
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
        Refractive index of air/vacuum which was before at the sample's position.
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
        logger.warning("Frequency range too narrow for reliable TV calculation")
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