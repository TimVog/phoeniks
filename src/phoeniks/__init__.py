# What a script uses: extract() and save_result() with their pieces (Solve, Measurement, Layer,
# a material from its file, a cuvette's gap, the configuration), reading a trace, and the
# pipeline stages for a script that runs them one by one. Everything else is importable from its
# module and may change between versions.
from .config import (
    AmbientConfig,
    BandwidthConfig,
    EchoConfig,
    ExtractionConfig,
    OptimizeConfig,
    ThicknessConfig,
    WindowConfig,
)
from .extraction.optimization import optimize_refractive_index
from .facade import Measurement, Result, Solve, extract
from .io.loader import load
from .io.material import load_material
from .io.session import save_result
from .io.text import read
from .preprocessing.echo_analysis import analyze_echoes
from .preprocessing.freq_data import calculate_fft
from .preprocessing.interpolating import interpolate
from .preprocessing.time_domain import cut_time
from .preprocessing.windowing import window
from .thickness.cuvette import cuvette_gap
from .types import Layer, Material
from .utils.provenance import package_version, provenance

__version__ = package_version()

__all__ = [
    "AmbientConfig",
    "BandwidthConfig",
    "EchoConfig",
    "ExtractionConfig",
    "Layer",
    "Material",
    "Measurement",
    "OptimizeConfig",
    "Result",
    "Solve",
    "ThicknessConfig",
    "WindowConfig",
    "__version__",
    "analyze_echoes",
    "calculate_fft",
    "cut_time",
    "cuvette_gap",
    "extract",
    "interpolate",
    "load",
    "load_material",
    "optimize_refractive_index",
    "provenance",
    "read",
    "save_result",
    "window",
]
