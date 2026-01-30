import logging

import numpy as np
from matplotlib.ticker import EngFormatter
from scipy.constants import c
from scipy.optimize import minimize

from ..types import THzData, OptimizedResult, LayerStack
from .error_functions import duvillaret, zhou
from .transfer_function import transfer_function

logger = logging.getLogger(__name__)

ERROR_FUNCTIONS = {"duvillaret": duvillaret,
                   "zhou": zhou}

def _log_boundary_warning(idx, total, omega_i, name, value, bounds):
    logger.warning(f"Idx: {idx} of {total} ({EngFormatter('Hz')(omega_i / (2 * np.pi))}): "
                   f"Found solution {value:.2f} for {name} is close to boundaries "
                   f"[{bounds[0]:.2f}, {bounds[1]:.2f}].")

def optimize_refractive_index(
    data: THzData,
    layer_stack: LayerStack | None = None,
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
        Layer stack of layers to optimize.
    error_function: str
        String of the error function used to calculate difference between H_measured and H_model.
        Default is 'duvillaret'.
    optimizer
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
        raise ValueError("Provided data is not of the type 'THzData'.")
    if data.windowed is None:
        raise ValueError("Data does not contain windowed data. Execute window() first.")
    if data.initial is None:
        raise ValueError("Data does not contain initial refractive indices. Execute compute_initial_nk() first.")
    if data.thickness is None or np.isnan(data.thickness.value):
        raise ValueError("Data does not contain thickness or it is invalid. Execute extract_thickness() first.")
    if data.echoes is None:
        raise ValueError("Data was not tested for echoes yet. Execute analyze_echoes() first.")
    if error_function not in ERROR_FUNCTIONS.keys():
        raise NotImplementedError(f"Error function {error_function} not implemented. "
                                  f"Only available: {ERROR_FUNCTIONS.keys()}")
    # Setup arrays
    omega = data.windowed.circular_frequency
    H_measured = data.windowed.measured_transfer_function
    n_init = data.initial.n
    k_init = data.initial.k
    thickness = data.thickness.value
    n_echoes = data.echoes.n_echoes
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
        # In-line objective function to reduce number of parameters
        def objective(x):
            n, k = x
            H_model_i = transfer_function(n, k, thickness, omega_i, n_echoes)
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
    # Store result
    data_optimized = OptimizedResult(n=n_optimal,
                                     k=k_optimal,
                                     alpha=0.01 * 2 * omega * k_optimal / c,
                                     n_echoes=n_echoes,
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