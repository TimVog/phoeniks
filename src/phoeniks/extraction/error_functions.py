import numpy as np

def duvillaret(H_meas: complex, H_model: complex) -> float:
    """Log-amplitude + wrapped phase, L2 norm.

    Parameters
    ----------
    H_meas: complex
        Transfer function value for a given frequency, derived from measurement data.
    H_model: complex
        Transfer function value for a given frequency, derived from synthetic model.

    Returns
    -------
    float
        Error value capturing the difference between measurement and model.

    Citation
    --------
    Based on the paper from Duvillaret et al.
    "A reliable method for extraction of material parameters in terahertz time-domain spectroscopy"
    IEEE Journal of Selected Topics in Quantum Electronics, vol. 2, no. 3, pp. 739-746, (1996)
    https://doi.org/10.1109/2944.571775
    Equation (4a) and (4b)
    """
    drho = np.log(np.abs(H_model)) - np.log(np.abs(H_meas))
    dphi = np.angle(H_model) - np.angle(H_meas)
    dphi = np.mod(dphi + np.pi, 2*np.pi) - np.pi  # wrap to [-pi, pi]
    return drho**2 + dphi**2

def zhou(H_meas: complex, H_model: complex) -> float:
    """L1 norm on complex difference.

    Parameters
    ----------
    H_meas: complex
        Transfer function value for a given frequency, derived from measurement data.
    H_model: complex
        Transfer function value for a given frequency, derived from synthetic model.

    Returns
    -------
    float
        Error value capturing the difference between measurement and model.

    Citation
    --------
    Zhou et al.
    Determination of complex refractive index of thin metal films from terahertz time-domain spectroscopy
    J. Appl. Phys. 104, 053110 (2008)
    https://doi.org/10.1063/1.2970161
    Equivalent to the W(x,y) function in their paper
    """
    diff = H_model - H_meas
    return np.abs(diff.real) + np.abs(diff.imag)