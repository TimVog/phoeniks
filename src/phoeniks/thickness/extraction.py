import logging

import numpy as np

from phoeniks.types import THzData, ThicknessResult
from .quasi_space import extract_thickness_quasi_space

logger = logging.getLogger(__name__)


def _is_float(element) -> bool:
    """Simple check to see if an element is convertible to a float."""
    try:
        float(element)
        return True
    except (ValueError, TypeError):
        return False


def extract_thickness(data: THzData,
                      method: str = "auto",
                      manual_thickness: float | None = None,
                      **kwargs) -> THzData:
    """
    Wrapper method to select a thickness extraction method or provide manually a thickness.

    Parameters
    ----------
    data: THzData
        THzData object containing all relevant traces and metadata.
    method: str
        Method to use to determine the thickness. Default is "auto".
    manual_thickness: float | None
        If user provides manual_thickness, other means to determine the thickness will be skipped.
    **kwargs
        Specific parameter which will be forwarded to the thickness extraction algorithms.

    Returns
    -------
    THzData
        THzData object now also containing the retrieved thickness.
    """
    if manual_thickness is not None:
        if _is_float(manual_thickness):
            if float(manual_thickness) <= 0:
                raise ValueError("'manual_thickness' must be larger than 0.")
            else:
                data_thickness = ThicknessResult(value=float(manual_thickness), method = "manual")
                # TODO(replace-migration): use `replace(data, thickness=data_thickness)`.
                # NOTE: this hand-rebuild currently DROPS `echoes` (silent-field-drop bug); replace() fixes it.
                data = THzData(raw=data.raw,
                               cut=data.cut,
                               interpolated=data.interpolated,
                               windowed=data.windowed,
                               thickness=data_thickness,
                               initial=data.initial,
                               optimized=data.optimized,
                               )
                return data
        else:
            raise ValueError("'manual_thickness' must be convertible to a float.")
    if method == "manual" and manual_thickness is None:
        raise ValueError("'manual_thickness' must be provided when method is 'manual'.")
    if method=="quasi_space":
        return extract_thickness_quasi_space(data, **kwargs)
    elif method=="total_variation":
        # TODO: Implement all total_variation methods
        return tv_analytical(data, **kwargs)
    elif method=="auto":
        result = extract_thickness_quasi_space(data, **kwargs)
        if np.isnan(result.thickness.value):
            logger.warning("'quasi_space'-method failed, trying total variation...")
            #result = _total_variation_extraction(data, **kwargs)
            raise NotImplementedError("'total_variation' is not yet implemented.")
        return result
    else:
        raise ValueError("'method' must be 'auto', 'quasi_space', 'total_variation', or 'manual'.")
