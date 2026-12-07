"""Helpers shared by the stages."""

from .._lazy import submodule


def __getattr__(name: str):
    """A submodule, imported when first asked for, see phoeniks/_lazy.py."""
    return submodule(__name__, name)
