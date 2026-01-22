import logging

import numpy as np
from scipy.constants import c

logger = logging.getLogger(__name__)


def transfer_function(
        n_real: float | np.ndarray,
        k_imag: float | np.ndarray,
        d: float,
        omega: float | np.ndarray,
        n_echoes: int | str = "infinite",
        n_0: float = 1.0,
) -> complex | np.ndarray:
    """
    Calculate theoretical transfer function for single-slab geometry.

    Parameters
    ----------
    n_real: float or np.ndarray
        Real part of refractive index
    k_imag: float or np.ndarray
        Extinction coefficient. Positive values indicate absorption.
        Complex refractive index is formed as n_complex = n - 1j*k internally.
    d: float
        Sample thickness in (m)
    omega: float or np.ndarray
        Angular frequency in (rad/s)
    n_echoes: int or str
        Number of Fabry-Perot echoes: 0, 1, 2, ... or "infinite"
    n_0: float
        Refractive index of surrounding medium. Default 1.0 (air).

    Returns
    -------
    complex or np.ndarray
        Complex transfer function H(ω)
    """
    # Track if input was scalar
    scalar_input = np.isscalar(omega)
    # Convert and normalize inputs
    n_real = np.atleast_1d(np.asarray(n_real)).ravel()
    k_imag = np.atleast_1d(np.asarray(k_imag)).ravel()
    omega = np.atleast_1d(np.asarray(omega)).ravel()
    # Validate lengths
    if not (len(n_real) == len(k_imag) == len(omega)):
        raise ValueError(
            f"n_real, k_imag, omega must have same length. Got {len(n_real)}, {len(k_imag)}, {len(omega)}."
        )
    n = n_real - 1j * k_imag
    result = 4 * n * n_0 / (n + n_0) ** 2
    if n_echoes == "infinite":
        # Using analytical formula for infinite echoes
        result *= np.exp(-1j * (n - n_0) * omega * d / c)
        result /= 1 - (((n - n_0) / (n + n_0)) * np.exp(-1j * n * omega * d / c)) ** 2
    elif n_echoes >= 0:
        if not isinstance(n_echoes, int):
            logger.info(f"n_echoes must be an integer, automatically converted {n_echoes} to {int(n_echoes)}.")
            n_echoes = int(n_echoes)
        result = result * np.exp(-1j * omega * d * (n - n_0) / c)
        echoes = np.ones_like(n, dtype=complex)
        for i in range(1, n_echoes + 1):
            echoes += (((n - n_0) / (n_0 + n)) * np.exp(-1j * n * omega * d / c)) ** (2 * i)
        result *= echoes
    else:
        raise ValueError("'n_echoes': Only the string 'infinite' or an integer greater or equal to 0 is allowed. ")
    if scalar_input:
        return result[0]
    return result