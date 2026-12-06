import logging

import numpy as np

from ..types import LayerStack, Material, THzData

logger = logging.getLogger(__name__)

def validate_layer_stack(layer_stack: LayerStack) -> bool:
    if isinstance(layer_stack, LayerStack) and isinstance(layer_stack.layers, list):
        if len(layer_stack.layers) < 1:
            logger.error("Layer must contain >= 1 layers.")
            return False
        # Independent of amount of layers, the following rules have to be fulfilled
        solve_names = []
        for layer in layer_stack.layers:
            # If np.ndarray is given, it must be of the right size
            if isinstance(layer.material, np.ndarray):
                if layer.material.ndim != 2:
                    logger.error(f"Layer '{layer.name}': material array must be 2D, got {layer.material.ndim}D.")
                    return False
                if layer.material.shape != (1, 2) and layer.material.shape[1] != 3:
                    logger.error(f"Layer '{layer.name}' must be one row [[n, k]] or rows of "
                                 "(frequency in Hz, n, k).")
                    return False
                if layer.material.shape[0] < 1:
                    logger.error(f"Layer '{layer.name}' must have at least 1 sample.")
                    return False
            elif isinstance(layer.material, Material):
                if len(layer.material.frequency) < 2:
                    logger.error(f"Layer '{layer.name}': a material per frequency needs two rows.")
                    return False
            # If THzData is given, 'optimized' must be populated
            elif isinstance(layer.material, THzData):
                if layer.material.optimized is None:
                    logger.error(f"Layer '{layer.name}' of type 'THzData' must have 'optimized' attribute filled.")
                    return False
            elif isinstance(layer.material, str) and layer.material == "solve":
                solve_names.append(layer.name)
            else:
                logger.error(f"Layer '{layer.name}' must have the following objects for material: str('solve') | Material | THzData | np.ndarray.")
                return False
        if len(solve_names) == 0:
            logger.error("At least one layer must be marked as 'solve'.")
            return False
        # Special rules apply for LayerStack with more than 1 layer
        if len(layer_stack.layers) > 1:
            for layer in layer_stack.layers:
                if layer.thickness is None or layer.thickness <= 0:
                    logger.error(f"Layer '{layer.name}' must have a defined thickness (required for multi-layer).")
                    return False
            if len(set(solve_names)) > 1:
                logger.error("Only one material can be marked as 'solve' (but it can span multiple layers).")
                return False
        return True
    else:
        logger.error(f"Given object is of type {type(layer_stack)} and not a LayerStack or does not contain layers.")
        return False


def valued_span(frequency: np.ndarray, n: np.ndarray, k: np.ndarray, name: str) -> slice:
    """The rows of a known material per frequency that are used: from the first row with n and
    k to the last. Rows without a value at the ends narrow the range. One between rows with
    values is refused, since bridging it would make up values the material does not have."""
    valued = np.flatnonzero(np.isfinite(n) & np.isfinite(k))
    if valued.size < 2:
        raise ValueError(f"{name}: a material per frequency needs at least two rows with n and k")
    first, last = valued[0], valued[-1]
    if valued.size != last - first + 1:
        gap = np.setdiff1d(np.arange(first, last + 1), valued)[0]
        raise ValueError(f"{name}: no n and k at {float(frequency[gap]) / 1e12!r} THz, between frequencies "
                         f"that have them. A known material is used where it has values throughout")
    return slice(first, last + 1)
