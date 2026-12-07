"""The stages before the extraction: cutting, interpolating, echoes, windowing, the FFT."""

from .._lazy import submodule


def __getattr__(name: str):
    """A submodule, imported when first asked for, see phoeniks/_lazy.py."""
    return submodule(__name__, name)
