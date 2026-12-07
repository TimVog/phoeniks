# What a script uses: extract() and save_result() with their pieces (Solve, Measurement, Layer,
# a material from its file, a cuvette's gap, the configuration), reading a trace, and the
# pipeline stages for a script that runs them one by one. Everything else is importable from its
# module and may change between versions.
#
# Each name is imported on first use, so "import phoeniks" itself loads neither numpy nor scipy.
# The GUI lives in phoeniks.gui and opens its window before those imports, which take seconds
# on a slow machine. The TYPE_CHECKING block repeats the list for editors and type checkers,
# tests/test_top_level.py keeps both lists in step.
from __future__ import annotations

import importlib
import importlib.util
from typing import TYPE_CHECKING, Any

# name -> the module that defines it
_EXPORTS = {
    "AmbientConfig": ".config",
    "BandwidthConfig": ".config",
    "EchoConfig": ".config",
    "ExtractionConfig": ".config",
    "OptimizeConfig": ".config",
    "ThicknessConfig": ".config",
    "WindowConfig": ".config",
    "optimize_refractive_index": ".extraction.optimization",
    "Measurement": ".facade",
    "Result": ".facade",
    "Solve": ".facade",
    "extract": ".facade",
    "load": ".io.loader",
    "load_material": ".io.material",
    "save_result": ".io.session",
    "read": ".io.text",
    "analyze_echoes": ".preprocessing.echo_analysis",
    "calculate_fft": ".preprocessing.freq_data",
    "interpolate": ".preprocessing.interpolating",
    "cut_time": ".preprocessing.time_domain",
    "window": ".preprocessing.windowing",
    "cuvette_gap": ".thickness.cuvette",
    "Layer": ".types",
    "Material": ".types",
    "package_version": ".utils.provenance",
    "provenance": ".utils.provenance",
}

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


def __getattr__(name: str) -> Any:
    """A listed name, __version__, or a submodule such as phoeniks.io, imported when first asked
    for and kept, so the import happens once."""
    if name == "__version__":
        value = __getattr__("package_version")()
    elif name in _EXPORTS:
        value = getattr(importlib.import_module(_EXPORTS[name], __name__), name)
    elif not name.startswith("_") and importlib.util.find_spec(f"{__name__}.{name}") is not None:
        value = importlib.import_module(f"{__name__}.{name}")
    else:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))


if TYPE_CHECKING:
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
    from .utils.provenance import package_version as package_version
    from .utils.provenance import provenance

    __version__: str
