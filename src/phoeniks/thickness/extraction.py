import logging
from dataclasses import replace

import numpy as np

from .._warn import warn
from ..types import ThicknessResult, THzData
from ..utils.stage_warnings import stage
from .quasi_space import extract_thickness_quasi_space

logger = logging.getLogger(__name__)


def _is_float(element) -> bool:
    """Simple check to see if an element is convertible to a float."""
    try:
        float(element)
        return True
    except (ValueError, TypeError):
        return False


@stage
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
                data_thickness = ThicknessResult(value=float(manual_thickness),
                                                   method="provided by user")
                return replace(data, thickness=data_thickness)
        else:
            raise ValueError("'manual_thickness' must be convertible to a float.")
    if method == "manual" and manual_thickness is None:
        raise ValueError("'manual_thickness' must be provided when method is 'manual'.")
    if method=="quasi_space":
        return extract_thickness_quasi_space(data, **kwargs)
    elif method=="total_variation":
        raise NotImplementedError(
            "'total_variation' is not wired into this wrapper yet. Call one of "
            "tv_pathbuilder, tv_dorney or tv_goumarre in "
            "phoeniks.thickness.total_variation directly."
        )
    elif method=="auto":
        # quasi_space alone so far: it is the one global method. A thickness it cannot find
        # is returned as nan, as by every other method, and the caller decides what follows.
        result = extract_thickness_quasi_space(data, **kwargs)
        if np.isnan(result.thickness.value):
            warn(logger, "'auto' found no thickness: quasi_space found no Fabry-Perot peak.")
        return result
    else:
        raise ValueError("'method' must be 'auto', 'quasi_space', 'total_variation', or 'manual'.")
