"""Submodules imported on first attribute access, for the packages' __init__ files.

"import phoeniks" imports nothing heavy (see phoeniks/__init__.py), so a chain such as
phoeniks.io.text.read only works if every package along it imports the next submodule when it
is first asked for. Each package's __getattr__ calls submodule().
"""

import importlib
import importlib.util
from types import ModuleType


def submodule(package: str, name: str) -> ModuleType:
    """package.name imported and returned, or the AttributeError Python gives for a missing
    attribute. A name that cannot be a module, such as "a.b", is missing without a search."""
    if (name.isidentifier() and not name.startswith("__")
            and importlib.util.find_spec(f"{package}.{name}") is not None):
        return importlib.import_module(f"{package}.{name}")
    raise AttributeError(f"module {package!r} has no attribute {name!r}")
