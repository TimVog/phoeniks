import logging

import numpy as np

from ..types import LayerStack, THzData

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
            # If THzData is given, 'optimized' must be populated
            elif isinstance(layer.material, THzData):
                if layer.material.optimized is None:
                    logger.error(f"Layer '{layer.name}' of type 'THzData' must have 'optimized' attribute filled.")
                    return False
            elif isinstance(layer.material, str) and layer.material == "solve":
                solve_names.append(layer.name)
            else:
                logger.error(f"Layer '{layer.name}' must have the following objects for material: str('solve') | THzData | np.ndarray.")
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
