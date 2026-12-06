import logging

import numpy as np
from scipy.constants import c
from scipy.optimize import minimize

from phoeniks.io.result_header import writable
from phoeniks.types import N_AIR, InitialResult, THzData

from .stage_warnings import stage

logger = logging.getLogger(__name__)

def _calc_phase_std(x: float,
                    n: np.ndarray,
                    ω: np.ndarray,
                    d: float,
                    correct_phase_range: tuple[float, float]) -> float:
    """
    Calculates the standard deviation of the phase over specified frequency range.
    The 1/x behavior when the phase is wrongly unwrapped leads to large standard deviation,
    which is used as a proxy to find the right phase offset (Multiples of 2pi).

    Parameters
    ----------
    x: float
        Optimization parameter. Since Nelder-Mead algorithm provides floats,
        but we want to test multiple of 2pi, we have to turn the offset into an int.
    n: np.ndarray
        Initial refractive index.
    ω: np.ndarray
        Circular frequency in (rad/s).
    d: float
        Thickness in (m)
    correct_phase_range: tuple[float, float]
        Over which frequency range the standard deviation should be calculated.

    Returns
    -------
    float (Error which will be optimized for)
    """
    x = int(np.ravel(x)[0])
    # Zero frequency left out, where n has no value, also when the band starts at 0 Hz
    sel_freq = ((ω > 0) & (ω >= 2 * np.pi * correct_phase_range[0])
                & (ω <= 2 * np.pi * correct_phase_range[1]))
    n_new = n[sel_freq] - x * 2 * np.pi * c / (ω[sel_freq] * d)
    std_value = np.nanstd(n_new)
    logger.debug(f"x: {x} \tSTD: {std_value:.3f}")
    return std_value

def compute_initial_nk(ω: np.ndarray,
                       d: float,
                       H: np.ndarray,
                       n_0: float,
                       correct_phase: bool,
                       correct_phase_range: tuple[float, float]) -> tuple[np.ndarray, np.ndarray, int | None]:
    """
    Low-level function:
    Calculates the initial complex refractive index with an analytical formula which is an approximation.

    Parameters
    ----------
    ω: np.ndarray
        Circular frequency in (rad/s).
    d: float
        Thickness in (m).
    H: np.ndarray
        Complex transfer function.
    n_0: float
        Refractive index of the air which was before at the sample's position.
    correct_phase: bool
        Large optical thickness show during extraction 1/x behavior, which is an artifact.
        If True, the phase gets automatically corrected to counteract this effect.
    correct_phase_range: tuple[float, float]
        If correct_phase=True, over which frequency range should the optimization algorithm work.
        (Outside of phonon resonances)

    Returns
    -------
    tuple[float, float, int | None]
        - Initial refractive index n, real part
        - Initial refractive index k, imag part
        - Phase offset (if correct_phase is True) in multiples of 2pi
    """
    if ω[0] == 0:
        n = n_0 - (c / (ω[1:] * d)) * np.unwrap(np.angle(H[1:]))
        n = np.hstack((n[0], n))
    else:
        n = n_0 - (c / (ω * d)) * np.unwrap(np.angle(H))
    if correct_phase:
        res = minimize(_calc_phase_std, x0=0, args=(n, ω, d, correct_phase_range),
                       method='Nelder-Mead', options={"initial_simplex": np.array([[0], [5]])}, tol=0.1)
        phase_offset = res.x[0]
        logger.debug(f"Phase correction applied: {phase_offset} x 2pi offset.")
        if ω[0] == 0:
            n[1:] = n[1:] - int(res.x[0]) * 2 * np.pi * c / (ω[1:] * d)
            n[0] = n[1]
        else:
            n = n - int(res.x[0]) * 2 * np.pi * c / (ω * d)
    # Pre-check log argument to avoid RuntimeWarning and set NaN for unphysical values
    if ω[0] == 0:
        log_arg = 4 * n_0 * n[1:] / (np.abs(H[1:]) * (n_0 + n[1:]) ** 2)
        k = np.full_like(ω, np.nan)
        valid_mask = log_arg > 0
        if np.any(valid_mask):
            valid_indices = np.where(valid_mask)[0] + 1  # Offset by 1 for ω[0] case
            k[valid_indices] = np.log(log_arg[valid_mask]) * c / (ω[valid_indices] * d)
            k[0] = k[valid_indices[0]] if len(valid_indices) > 0 else np.nan
        else:
            k[0] = np.nan
    else:
        log_arg = 4 * n_0 * n / (np.abs(H) * (n_0 + n) ** 2)
        k = np.full_like(ω, np.nan)
        valid_mask = log_arg > 0
        if np.any(valid_mask):
            k[valid_mask] = np.log(log_arg[valid_mask]) * c / (ω[valid_mask] * d)
    if correct_phase:
        phase_offset = int(res.x[0])
    else:
        phase_offset = None
    return n, k, phase_offset

@stage
def get_initial_refractive_index(data: THzData,
                                 correct_phase: bool = True,
                                 correct_phase_range: tuple[float, float] | None = None,
                                 n_ambient: float = N_AIR) -> THzData:
    """Retrieves the initial, complex refractive index for the given dataset.
    'calculate_fft(data)' has to be executed before this function.

    Parameters
    ----------
    data: THzData
        The dataset to retrieve the initial refractive index for.
    correct_phase: bool
        Especially for large optical thickness, the extracted phase can show 1/x behavior.
        When true, this gets automatically corrected.
    correct_phase_range: tuple[float, float] | None
        The frequency range in (Hz) where the phase offset is chosen. Default None takes the
        lower part of the band in use, data.windowed.freq_range: from f_1 up to 3 * f_1, f_1 the
        band's lower edge but at least a tenth of its upper edge, which keeps a band that starts
        at 0 Hz from leaving no range at all. A wrong offset adds m * 2 * pi * c / (omega * d) to
        n, which stands out most at low frequencies, where the true n also varies least. And the
        range has to hold signal, which a fixed range need not.
    n_ambient: float
        Refractive index of the ambient medium, which the sample replaces in the beam
        path. Default N_AIR, dry air.

    Returns
    -------
    THzData
        Updates 'windowed' dataset with initial refractive index and absorption coefficient.
    """
    if data.windowed is None or data.windowed.circular_frequency is None:
        raise ValueError("Circular frequency not available. Please execute first 'calculate_fft(data)'.")
    if data.thickness is None or data.thickness.value is None:
        raise ValueError("Thickness not available...") # TODO
    ω = data.windowed.circular_frequency
    H = data.windowed.measured_transfer_function

    # As the result file can state it, a few units in the last place at most
    d = writable(data.thickness.value, "mm")
    if correct_phase_range is None:
        if data.windowed.freq_range is None:
            raise ValueError("No band to choose the phase offset in. Run calculate_fft() first, "
                             "or pass correct_phase_range.")
        f_low, f_high = data.windowed.freq_range
        f_1 = max(f_low, f_high / 10)
        correct_phase_range = (f_1, min(f_high, 3 * f_1))
    n, k, phase_offset = compute_initial_nk(ω, d, H, n_ambient, correct_phase, correct_phase_range)
    initial_data = InitialResult(
        n=n,
        k=k,
        alpha=0.01 * 2 * ω * k / c,
        phase_offset=phase_offset,
        thickness=float(d),
        phase_range=tuple(float(f) for f in correct_phase_range) if correct_phase else None,
    )
    return THzData(raw=data.raw,
                   cut=data.cut,
                   interpolated=data.interpolated,
                   echoes=data.echoes,
                   windowed=data.windowed,
                   thickness=data.thickness,
                   initial=initial_data,
                   )
