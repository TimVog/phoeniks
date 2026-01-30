import logging

import numpy as np
from ..types import THzData, OptimizedResult, LayerStack

logger = logging.getLogger(__name__)

def validate_layer_stack(layer_stack: LayerStack) -> bool:
    if isinstance(layer_stack, LayerStack):
        if len(layer_stack.layers) < 1:
            logger.warning(f"Layer must contain >= 1 layers.")
            return False
        if len(layer_stack.layers) > 1:
            for layer in layer_stack.layers:
                if not (isinstance(layer, float) and layer.thickness > 0):
                    logger.warning(f"If more than 1 layer is provided, all layers must have a defined thickness.")
                    return False
            material_names = set()
            for layer in layer_stack.layers:
                if isinstance(layer.material, str) and layer.material == "solve":
                    material_names.add(layer.material)
            if len(material_names) > 1:
                logger.warning(f"Only one material (can be 1 or more layers) can be marked as 'solve'.")

    else:
        logger.warning(f"Given object is {type(layer_stack)} and not a LayerStack.")
        return False