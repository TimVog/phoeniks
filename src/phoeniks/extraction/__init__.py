from .._lazy import submodule
from .error_functions import duvillaret, zhou
from .optimization import optimize_refractive_index

__all__ = ["duvillaret", "optimize_refractive_index", "zhou"]


def __getattr__(name: str):
    """A submodule, imported when first asked for, see phoeniks/_lazy.py."""
    return submodule(__name__, name)
