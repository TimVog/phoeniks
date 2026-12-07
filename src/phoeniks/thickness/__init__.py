from .._lazy import submodule
from .extraction import extract_thickness
from .offset_exponential import oe_thickness
from .quasi_space import extract_thickness_quasi_space, qs_scheller
from .refine import LOCAL_ALGORITHMS, median_thickness, pulse_index, refine_single, refine_thickness
from .total_variation import tv_dorney, tv_goumarre, tv_pathbuilder

__all__ = [
    "LOCAL_ALGORITHMS",
    "extract_thickness",
    "extract_thickness_quasi_space",
    "median_thickness",
    "oe_thickness",
    "pulse_index",
    "qs_scheller",
    "refine_single",
    "refine_thickness",
    "tv_dorney",
    "tv_goumarre",
    "tv_pathbuilder",
]


def __getattr__(name: str):
    """A submodule, imported when first asked for, see phoeniks/_lazy.py."""
    return submodule(__name__, name)
