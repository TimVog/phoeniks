__version__ = "1.0.0"

from .io.loader import load
from .preprocessing.time_domain import cut_time
from .preprocessing.interpolating import interpolate

__all__ = [
    "__version__",
    "load",
    "cut_time",
    "interpolate",
]
