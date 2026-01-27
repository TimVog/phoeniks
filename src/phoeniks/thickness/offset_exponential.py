import logging

import numpy as np
from scipy.optimize import minimize, curve_fit
from scipy.constants import c
from matplotlib.ticker import EngFormatter


from ..types import THzData, ThicknessResult
from ..utils.analytical import compute_initial_nk

logger = logging.getLogger(__name__)


def _estimate_oe_initial_params(omega_scaled: np.ndarray,
                                data: np.ndarray)-> tuple[float, float, float]:
    """Estimate initial parameters for OE function: f(ω) = a * exp(b * ω) + c

    Parameters
    ----------
    omega_scaled : np.ndarray
        Angular frequency array (already scaled for numerical stability)
    data : np.ndarray
        Data to fit (n or k values)

    Returns
    -------
    tuple[float, float, float]
        Initial guesses for (a, b, c)
    """
    # c: offset, slightly below minimum to give exponential room
    data_min = np.min(data)
    data_range = np.max(data) - data_min
    c_init = data_min - 0.01 * data_min

    # a: amplitude of variation above offset
    a_init = np.mean(data) - c_init
    if np.abs(a_init) < 1e-10:
        a_init = 0.1  # Fallback for nearly constant data

    # b: rate, scaled so exp(b * omega_max) doesn't explode
    omega_range = omega_scaled[-1] - omega_scaled[0]
    if omega_range > 0:
        b_init = 1.0 / omega_range
    else:
        b_init = 0.0

    return a_init, b_init, c_init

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
    """
    # Scale omega for numerical stability in curve_fit
    omega_scaled = omega * 1e-12
    try:
        p0_n = _estimate_oe_initial_params(omega_scaled, n)
        popt_n, _ = curve_fit(_oe_function, omega_scaled, n, p0=p0_n)
        rmse_n = np.sqrt(np.mean((_oe_function(omega_scaled, *popt_n) - n) ** 2))
    except RuntimeError:
        logger.debug("OE fit failed for n, returning inf")
        return np.inf
    if fit_k:
        try:
            p0_k = _estimate_oe_initial_params(omega_scaled, k)
            popt_k, _ = curve_fit(_oe_function, omega_scaled, k, p0=p0_k)
            rmse_k = np.sqrt(np.mean((_oe_function(omega_scaled, *popt_k) - k) ** 2))
        except RuntimeError:
            logger.debug("OE fit failed for k, returning inf")
            return np.inf
        rmse = rmse_n + rmse_k
    else:
        rmse = rmse_n
    return rmse

def oe_thickness(data: THzData,
                 d_guess: float,
                 tolerance:float = 1e-7,
                 n_min: float = 1.3,
                 n_max: float = 5.0,
                 fit_k: bool = True,
                 freq_start: float = 0.24e12,
                 freq_end: float = 1.4e12,
                 n_0: float = 1.00027,
                 correct_phase: bool = True,
                 ) -> THzData:
    """
    Offset-exponential-based thickness extraction. Wrong thicknesses lead to inflection points in n and k,
    which are not present in typical refractive indices. By fitting an offset-exponential function,
    which does not contain inflection points, to the extracted data and optimize for the lowest
    root mean square error (RMSE), we can find the optimal thickness.

    Parameters
    ----------
    data: THzData
        Data with windowed field populated (needs FFT results).
    d_guess: float
        Initial thickness guess in (m).
    tolerance: float
        Convergence tolerance in (m). Default 0.1 µm.
    n_min: float
        Minimum expected refractive index. Default 1.3.
    n_max: float
        Maximum expected refractive index. Default 5.0.
    fit_k: bool
        If the imaginary refractive index should also be evaluated for RMSE.
        Set to False if material contains absorption peak in evaluated frequency range. Default is True.
    freq_start: float
        Start frequency for offset_exponential fitness evaluation in (Hz). Default is 0.24 THz.
    freq_end: float
        End frequency for offset_exponential fitness evaluation in (Hz). Default is 1.4 THz.
    n_0: float
        Refractive index of air which was before at the sample's position. Default is 1.00027.
    correct_phase: bool
        Especially for large optical thickness, the extracted phase can show 1/x behavior.
        When true, this gets automatically corrected. Default is true.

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
    time = data.windowed.time
    omega = data.windowed.circular_frequency
    frequency = data.windowed.frequency
    freq_mask = (frequency >= freq_start) & (frequency <= freq_end)
    if np.sum(freq_mask) < 10:
        logger.warning("Frequency range too narrow for reliable offset_exponential calculation.")
    H = data.windowed.measured_transfer_function
    delta_time = np.abs(time[np.argmax(np.abs(data.windowed.ref_time_signal))] -
                        time[np.argmax(np.abs(data.windowed.sam_time_signal))])
    # Compute thickness bounds
    d_min = delta_time * c / (n_max - 1)
    d_max = delta_time * c / (n_min - 1)
    if not d_min <= d_guess <= d_max:
        if d_min > d_guess:
            logger.warning(f"Guessed thickness d={EngFormatter('m')(d_guess)} outside boundaries, "
                           f"set to d={EngFormatter('m')(d_min)}.")
            d_guess = d_min
        elif d_guess > d_max:
            logger.warning(f"Guessed thickness d={EngFormatter('m')(d_guess)} outside boundaries, "
                           f"set to d={EngFormatter('m')(d_max)}.")
            d_guess = d_max

    def objective(d):
        n, k, _ = compute_initial_nk(omega, d[0], H, n_0, correct_phase, (freq_start, freq_end))
        return _compute_oe_fitness(n[freq_mask], k[freq_mask], omega[freq_mask], fit_k)

    result = minimize(objective,
                      x0=np.array([d_guess]),
                      options={"initial_simplex": np.array([[d_guess], [d_guess + 5e-6]])},
                      method="Nelder-Mead",
                      tol=tolerance)
    if result.success:
        d_final = result.x[0]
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