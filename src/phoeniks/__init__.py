__version__ = "1.0.0"

from .io.loader import load
from .extraction.optimization import optimize_refractive_index
from .extraction.error_functions import duvillaret, zhou
from .preprocessing.interpolating import interpolate
from .preprocessing.time_domain import cut_time
from .utils.filtering import butter_filter
from .utils.provenance import provenance
#from .facade import extract
from .config import (ExtractionConfig, EchoConfig, WindowConfig,
                     BandwidthConfig, OptimizeConfig, ThicknessConfig)

__all__ = ["__version__", "optimize_refractive_index", "duvillaret", "zhou", "butter_filter", "cut_time", "interpolate", "load", "provenance", "extract", "ExtractionConfig", "EchoConfig", "WindowConfig", "BandwidthConfig", "OptimizeConfig", "ThicknessConfig"]
