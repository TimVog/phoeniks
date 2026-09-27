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

def duvillaret_grad(H_meas: complex, H_model: complex, dH_dn: complex) -> np.ndarray:
    """Analytic gradient [dE/dn, dE/dk] of the duvillaret error at one frequency.

    E = drho^2 + dphi^2. With L = ln(H_model) and Ln = dL/dn = dH_dn / H_model:
      dE/dn = 2*drho*Re(Ln) + 2*dphi*Im(Ln)
      dE/dk = 2*drho*Im(Ln) - 2*dphi*Re(Ln)
    (dH/dk = -1j*dH/dn since H depends only on ñ = n - i*k, so d/dk uses -1j*Ln, and
    Re(-1j*z)=Im(z), Im(-1j*z)=-Re(z)). dH_dn is dH/dñ from PathBuilder.

    Parameters
    ----------
    H_meas, H_model : complex
        Measured and modeled transfer function at this frequency.
    dH_dn : complex
        Derivative dH_model/dn (= dH/dñ) at this frequency.

    Returns
    -------
    np.ndarray
        [dE/dn, dE/dk].
    """
    Ln = dH_dn / H_model
    drho = np.log(np.abs(H_model)) - np.log(np.abs(H_meas))
    dphi = np.angle(H_model) - np.angle(H_meas)
    dphi = np.mod(dphi + np.pi, 2*np.pi) - np.pi
    return np.array([2*drho*Ln.real + 2*dphi*Ln.imag,
                     2*drho*Ln.imag - 2*dphi*Ln.real])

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
