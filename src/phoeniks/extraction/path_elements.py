import numpy as np
import sympy as sp
from scipy.constants import c as c_0

# Symbol registry to ensure consistent symbol objects across the module
_symbols: dict[str, sp.Symbol] = {}

def _get_symbol(name: str) -> sp.Symbol:
    """Get or create a SymPy symbol. Ensures same name gives same object."""
    if name not in _symbols:
        _symbols[name] = sp.Symbol(name)
    return _symbols[name]

class PathElement:
    """Base class for transfer function path elements (T, R, Propagation)."""
    amplitude: float
    duration: float

    def __init__(self):
        self.amplitude = 1.0
        self.duration = 0.0

    def __mul__(self, other: "PathElement | tuple[float, float]") -> tuple[float, float]:
        if isinstance(other, tuple):
            return self.amplitude * other[0], self.duration + other[1]
        else:
            return self.amplitude * other.amplitude, self.duration + other.duration

    def __rmul__(self, other):
        return self.__mul__(other)

    def get_equation(self) -> sp.Expr:
        """Return SymPy expression for this element."""
        raise NotImplementedError


class Transmission(PathElement):
    """Fresnel transmission coefficient at an interface."""

    def __init__(self, from_layer: int, to_layer: int, n_from: complex, n_to: complex):
        super().__init__()
        self.from_layer = from_layer
        self.to_layer = to_layer
        self.amplitude = np.abs(2 * n_from / (n_from + n_to))
        self.duration = 0.0

    def get_equation(self) -> sp.Expr:
        n_from = _get_symbol(f"n_{self.from_layer}")
        n_to = _get_symbol(f"n_{self.to_layer}")
        return 2 * n_from / (n_from + n_to)

    def __repr__(self):
        return f"t{self.from_layer}{self.to_layer}"


class Reflection(PathElement):
    """Fresnel reflection coefficient at an interface."""

    def __init__(self, from_layer: int, to_layer: int, n_from: complex, n_to: complex):
        super().__init__()
        self.from_layer = from_layer
        self.to_layer = to_layer
        self.amplitude = np.abs((n_from - n_to) / (n_from + n_to))
        self.duration = 0.0

    def get_equation(self) -> sp.Expr:
        n_from = _get_symbol(f"n_{self.from_layer}")
        n_to = _get_symbol(f"n_{self.to_layer}")
        return (n_from - n_to) / (n_from + n_to)

    def __repr__(self):
        return f"r{self.from_layer}{self.to_layer}"


class Propagation(PathElement):
    """Propagation through a layer."""

    def __init__(self, layer_index: int, n: complex, thickness: float | None,
                 omega_for_pruning: float, n_duration: float | None = None):
        """n sets the amplitude estimate, n_duration the arrival-time estimate.

        The two are separate because for an unknown layer they want different stand-ins:
        the amplitude test is an approximation control and wants the index that keeps the
        most paths, while the arrival time says whether an echo fits in the recorded
        window and wants the best available estimate. n_duration=None uses n.real.
        """
        super().__init__()
        self.layer_index = layer_index
        self.thickness = thickness
        # Unknown thickness: skip amplitude/time pruning for this layer
        if thickness is None:
            self.amplitude = 1.0
            self.duration = 0.0
        else:
            self.amplitude = np.abs(np.exp(-1j * omega_for_pruning * thickness * n / c_0))
            n_delay = n.real if n_duration is None else n_duration
            self.duration = n_delay * thickness / c_0

    def get_equation(self) -> sp.Expr:
        omega = _get_symbol("omega")
        d = _get_symbol(f"d_{self.layer_index}")
        n = _get_symbol(f"n_{self.layer_index}")
        c = _get_symbol("c")  # symbolic for clean expressions
        return sp.exp(-sp.I * omega * d * n / c)

    def __repr__(self):
        return f"P{self.layer_index}"
