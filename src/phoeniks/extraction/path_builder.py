import logging
from collections.abc import Callable
from dataclasses import dataclass
from itertools import combinations_with_replacement
from math import comb

import numpy as np
import sympy as sp

from ..types import LayerStack, Material, THzData
from ..utils.validation import valued_span
from .path_elements import PathElement, Propagation, Reflection, Transmission, _get_symbol, c_0

logger = logging.getLogger(__name__)

@dataclass
class PathBuilderConfig:
    """Configuration for path building.

    n_bounds and n_expected only matter when the stack contains a layer marked "solve",
    whose index is not known while the tree is built. They stand in for it in the two
    pruning tests, which want different things from an unknown index. See _prepare_layers.
    """
    max_echoes: int = 5
    amplitude_cutoff: float = 1e-4
    time_cutoff: float | None = None  # Latest echo delay behind the direct path in s, None = no limit
    omega_for_pruning: float = 2 * np.pi * 0.3e12  # Low freq = conservative estimate
    n_bounds: tuple[float, float] = (1.3, 8.0)  # Plausible range of the unknown index
    n_expected: float | None = None  # Measured index, sharpens the arrival-time estimate only

@dataclass
class _TrackedPath:
    """Internal: a path with metadata for tree building."""
    elements: list[PathElement]
    echo_level: int

@dataclass
class _LayerInfo:
    """Internal representation of a layer for path building.

    n_estimate feeds the amplitude estimate, n_for_duration the arrival-time estimate.
    They differ only for a layer marked "solve". None means "same as n_estimate".
    """
    n_estimate: float
    k_estimate: float
    thickness: float
    is_solve: bool = False
    n_for_duration: float | None = None
    # A known material given per frequency: (omega in rad/s, n, k), increasing omega
    per_frequency: tuple[np.ndarray, np.ndarray, np.ndarray] | None = None

def _path_key(path: list[PathElement]) -> tuple:
    """Canonical identity of a path: its ordered sequence of interfaces and layers.

    Two paths with the same key are the same trajectory, so one of them is a repeat.
    Built from the element fields rather than repr(), which is a display helper and
    would confuse for example a 1 -> 11 crossing with an 11 -> 1 one.
    """
    key = []
    for element in path:
        if isinstance(element, Propagation):
            key.append(("P", element.layer_index))
        else:
            key.append((type(element).__name__, element.from_layer, element.to_layer))
    return tuple(key)


def count_paths(n_layers: int, max_echoes: int) -> int:
    """Number of distinct ray paths through a stack of n_layers, up to max_echoes echoes.

    A path is one sequence of interface crossings that enters the stack and leaves it on
    the far side. Reflections come in pairs, one to turn the ray back and one to send it
    on again, and max_echoes counts those pairs rather than the reflections themselves.

    With both cutoffs disabled this is exactly how many paths build_paths() emits, which
    makes it usable as a ceiling in diagnostics and as an assertion in tests. The
    derivation is in the documentation, under Theory.

    Parameters
    ----------
    n_layers : int
        Number of layers in the stack, excluding the two ambient half-spaces.
    max_echoes : int
        Highest echo level to include.

    Returns
    -------
    int
        Total number of distinct paths up to and including max_echoes.
    """
    # Paths per echo level obey a linear recurrence, see the Theory page for where the
    # binomial coefficients come from.
    paths_per_level = [1]  # one direct path, no reflections
    for level in range(1, max_echoes + 1):
        total = 0
        for k in range(1, min(level, n_layers) + 1):
            total += (-1) ** (k + 1) * comb(n_layers + k, 2 * k) * paths_per_level[level - k]
        paths_per_level.append(total)
    return sum(paths_per_level)


def _per_frequency(layer) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """A known material per frequency as (frequency in Hz, n, k): rows of (frequency, n, k), or
    an earlier extraction at the frequencies it computed, from its first to its last with n and k
    (see valued_span). Refuses what cannot be placed on a frequency."""
    material = layer.material
    if isinstance(material, Material):
        frequency, n, k = material.frequency, material.n, material.k
    elif isinstance(material, THzData):
        windowed, optimized = material.windowed, material.optimized
        if optimized is None or windowed is None:
            raise ValueError(f"Layer '{layer.name}': an earlier extraction needs optimized n and k.")
        # The band's frequencies, every freq_step-th of them: those in between were skipped on
        # purpose, they are no missing values
        computed = np.arange(len(windowed.frequency))
        if windowed.freq_range is not None:
            low, high = windowed.freq_range
            computed = np.flatnonzero((windowed.frequency >= low) & (windowed.frequency <= high))
        computed = computed[::optimized.freq_step or 1]
        frequency, n, k = windowed.frequency[computed], optimized.n[computed], optimized.k[computed]
        keep = valued_span(frequency, n, k, f"Layer '{layer.name}'")
        frequency, n, k = frequency[keep], n[keep], k[keep]
    elif material.ndim == 2 and material.shape[1] == 3:
        frequency, n, k = (np.asarray(column, dtype=float) for column in material.T)
    else:
        raise ValueError(f"Layer '{layer.name}': a known material is one row [[n, k]], or rows of "
                         f"(frequency in Hz, n, k), got an array of shape {material.shape}.")
    if len(frequency) < 2 or not np.all(np.isfinite([frequency, n, k])) or np.any(np.diff(frequency) <= 0):
        raise ValueError(f"Layer '{layer.name}': n and k per frequency need at least two finite rows "
                         "with increasing frequency.")
    return frequency, n, k


def known_frequency_range(*stacks: "LayerStack | None") -> tuple[float, float] | None:
    """The frequencies, in (Hz), at which every known material given per frequency in the stacks
    is given. None when no layer is given per frequency."""
    ranges = []
    for stack in stacks:
        for layer in (stack.layers if stack is not None else []):
            material = layer.material
            if isinstance(material, Material | THzData) or (isinstance(material, np.ndarray)
                                                            and material.shape != (1, 2)):
                frequency = _per_frequency(layer)[0]
                ranges.append((frequency[0], frequency[-1]))
    if not ranges:
        return None
    return max(r[0] for r in ranges), min(r[1] for r in ranges)


def _with_known(function: Callable, known: list) -> Callable:
    """function with the known layers given per frequency filled in at each omega: their n and k
    interpolated on the frequencies they were given at, NaN outside them (no extrapolation)."""
    if not known:
        return function

    def transfer_function(omega, *args):
        values = [np.interp(omega, grid, n, left=np.nan, right=np.nan)
                  - 1j * np.interp(omega, grid, k, left=np.nan, right=np.nan)
                  for _, grid, n, k in known]
        return function(omega, *args, *values)
    return transfer_function


class PathBuilder:
    """Builds transfer function from LayerStack by enumerating ray paths.

    The transfer function is the sample stack's against the reference stack's, H = TF_sample /
    TF_reference, each a sum over its own paths. Without a reference stack the reference is
    the ambient medium over the sample's thickness. A reference stack, for example the empty
    cuvette for a liquid in a cuvette, holds known layers only. Where the two stacks differ in
    thickness, the thinner one is made up with ambient medium.
    """

    def __init__(self, layer_stack: LayerStack, config: PathBuilderConfig | None = None,
                 reference_stack: LayerStack | None = None):
        self.layer_stack = layer_stack
        self.config = config or PathBuilderConfig()
        self.reference_stack = reference_stack
        if reference_stack is not None:
            self._check_reference(reference_stack)
        # Names the symbols of known layers given per frequency, distinct for the reference
        self._known_prefix = "known"

        # Internal representation: list where index 0 = ambient medium at the entry,
        # 1..N = layers, N+1 = ambient medium at the exit
        self._layers: list[_LayerInfo] = []
        self._prepare_layers()

        # Paths storage: list of lists of PathElement
        self.paths: list[_TrackedPath] = []
        # Set by build_paths, the time cutoff counts from the end of the direct path
        self._direct_duration = 0.0
        # Set by the transfer function: how many paths the reference stack's model sums
        self.reference_paths: int | None = None

    def _check_reference(self, reference: LayerStack) -> None:
        """The reference is measured on known layers in the same ambient medium."""
        for layer in reference.layers:
            if isinstance(layer.material, str):
                raise ValueError(f"The reference stack's layer '{layer.name}' is unknown: a "
                                 "reference holds known layers only.")
            if layer.thickness is None or layer.thickness <= 0:
                raise ValueError(f"The reference stack's layer '{layer.name}' needs a thickness.")
        if reference.n_ambient != self.layer_stack.n_ambient:
            raise ValueError(f"The reference stack's ambient medium (n = {reference.n_ambient}) "
                             f"differs from the sample's (n = {self.layer_stack.n_ambient}).")

    def _T(self, from_layer: int, to_layer: int) -> Transmission:
        """Factory for Transmission elements."""
        return Transmission(from_layer, to_layer,
                            self._get_n_complex(from_layer),
                            self._get_n_complex(to_layer))

    def _R(self, from_layer: int, to_layer: int) -> Reflection:
        """Factory for Reflection elements."""
        return Reflection(from_layer, to_layer,
                          self._get_n_complex(from_layer),
                          self._get_n_complex(to_layer))

    def _P(self, layer_index: int) -> Propagation:
        """Factory for Propagation elements."""
        return Propagation(layer_index,
                           self._get_n_complex(layer_index),
                           self._layers[layer_index].thickness,
                           self.config.omega_for_pruning,
                           n_duration=self._layers[layer_index].n_for_duration)

    def _prepare_layers(self) -> None:
        """Convert LayerStack to internal list of _LayerInfo.

        A layer marked "solve" has no index yet, so the two pruning tests get different
        stand-ins for it, because they are not the same kind of test.

        The amplitude cutoff is approximation control: dropping a weak path is a modeling
        choice, and keeping one too many only costs time. So it takes the top of n_bounds,
        since reflection grows with index contrast and the strongest echoes come from the
        highest plausible index. k=0 serves the same purpose, absorption only ever weakens
        an echo.

        The time cutoff asks whether an echo still falls inside the recorded window. Delay
        is proportional to n, so it takes the bottom of n_bounds: the shortest plausible
        round trip is the one that keeps the most echoes. It is the opposite end from the
        amplitude test, but for the same reason, keep rather than drop when in doubt.

        This matters because the time cutoff is only a secondary guard. The echo level is
        already capped by max_echoes, which upstream comes from counting the echoes that
        are actually visible in the trace, so it encodes what the window holds better than
        any assumed index can. A high stand-in here can only overrule that measured count
        downwards, which is how a real echo gets lost. A low one leaves it to the data.

        n_expected sharpens the arrival-time index when a measured estimate is available,
        which the library supplies from the echo analysis. It is used only if it is finite
        and inside n_bounds, since an estimate that contradicts the declared range is more
        likely to be a misread echo than a real index. Otherwise the low bound stands. It
        never touches the amplitude estimate: too generous there only costs time, too tight
        drops real echoes, and the echo index is least reliable exactly where that hurts.
        """
        n_layers = len(self.layer_stack.layers)
        self._layers = [None] * (n_layers + 2)

        # Ambient medium at the entry (index 0)
        self._layers[0] = _LayerInfo(n_estimate=self.layer_stack.n_ambient,
                                     k_estimate=0,
                                     thickness=0)
        # Actual layers (index 1 to N)
        for i, layer in enumerate(self.layer_stack.layers):
            # A known material enters as one constant n and k, or per frequency: rows of
            # (frequency in Hz, n, k), or an earlier extraction. Rows of n, k without their
            # frequencies are refused rather than averaged, which would give wrong numbers.
            if isinstance(layer.material, np.ndarray) and layer.material.shape == (1, 2):
                self._layers[i + 1] = _LayerInfo(n_estimate=float(layer.material[0, 0]),
                                                 k_estimate=float(layer.material[0, 1]),
                                                 thickness=layer.thickness)
            elif isinstance(layer.material, np.ndarray | Material | THzData):
                frequency, n, k = _per_frequency(layer)
                # Pruning estimates: the median index, no absorption (it only weakens an echo)
                self._layers[i + 1] = _LayerInfo(n_estimate=float(np.median(n)), k_estimate=0.0,
                                                 thickness=layer.thickness,
                                                 per_frequency=(2 * np.pi * frequency, n, k))
            elif isinstance(layer.material, str) and layer.material == "solve":
                n_low, n_high = min(self.config.n_bounds), max(self.config.n_bounds)
                n_expected = self.config.n_expected
                if n_expected is None or not np.isfinite(n_expected):
                    n_expected = n_low
                elif not (n_low <= n_expected <= n_high):
                    logger.debug(f"n_expected={n_expected:.3f} outside n_bounds "
                                 f"[{n_low}, {n_high}], falling back to the low bound "
                                 f"for the arrival-time estimate.")
                    n_expected = n_low
                self._layers[i + 1] = _LayerInfo(n_estimate=n_high,
                                                 k_estimate=0.0,
                                                 thickness=layer.thickness,
                                                 is_solve=True,
                                                 n_for_duration=n_expected)
            else:
                raise NotImplementedError(f"Unknown material type: {type(layer.material)}")

        # Ambient medium at the exit (index N+1)
        self._layers[-1] = _LayerInfo(n_estimate=self.layer_stack.n_ambient,
                                      k_estimate=0,
                                      thickness=0)

    def _get_n_complex(self, layer_index: int) -> complex:
        """Get complex refractive index for a layer (for amplitude estimation)."""
        return self._layers[layer_index].n_estimate - 1j * self._layers[layer_index].k_estimate

    def _build_direct_path(self) -> list[PathElement]:
        """Build the direct transmission path (no internal reflections)."""
        n_layers = len(self.layer_stack.layers)
        direct_path = [self._T(0, 1)]
        for i in range(1, n_layers + 1):
            direct_path.extend([self._P(i), self._T(i, i + 1)])
        return direct_path

    def _get_echo_combinations(self) -> list[tuple[int, int]]:
        """Get all possible echo interface pairs."""
        n_layers = len(self.layer_stack.layers)
        echoes = list(combinations_with_replacement(range(1, n_layers + 1), 2))
        # Sort combinations of distance for each tuple (over how many media the echo is reflected)
        echoes.sort(key=lambda k: abs(k[0] - k[1]))
        return echoes

    def _add_echo_to_path(self, base_path: list[PathElement], echo: tuple[int, int]) -> list[PathElement]:
        """Create new path by adding an echo reflection to an existing path."""
        a, b = echo
        insert_idx = None
        for i, element in enumerate(base_path):
            if (isinstance(element, Transmission)
                    and element.from_layer == a - 1 and element.to_layer == a):
                insert_idx = i + 2  # After T and P
                break
        if insert_idx is None:
            raise ValueError(f"Could not find insertion point for echo {echo}")
        if a == b:
            # Reflect inside single layer
            echo_block = [self._R(a, a + 1), self._P(a), self._R(a, a - 1), self._P(a)]
        elif b > a:
            # Reflect over multiple layer
            echo_block = []
            for i in range(a, b):
                echo_block.extend([self._T(i, i + 1), self._P(i + 1)])
            echo_block.extend([self._R(b, b + 1), self._P(b)])
            for i in range(b, a, -1):
                echo_block.extend([self._T(i, i - 1), self._P(i - 1)])
            echo_block.extend([self._R(a, a - 1), self._P(a)])
        else:
            raise ValueError(f"a must be smaller or equal to b, but a={a} > {b}=b")

        return base_path[:insert_idx] + echo_block + base_path[insert_idx:]

    def _evaluate_path(self, path: list[PathElement]) -> tuple[float, float]:
        """Evaluate total amplitude and duration of a path.

        Works because PathElement.__mul__ and __rmul__ handle both
        PathElement and tuple operands, chaining (amplitude, duration).
        """
        return np.prod(path)

    def _check_path_validity(self, path: list[PathElement]) -> tuple[bool, str | None]:
        """Check if path passes amplitude and time cutoffs.

        Returns
        -------
        tuple[bool, str | None]
            (is_valid, rejection_reason)
            rejection_reason is None if valid, otherwise "amplitude" or "time"
        """
        amplitude, duration = self._evaluate_path(path)
        if amplitude < self.config.amplitude_cutoff:
            return False, "amplitude"
        # The cutoff counts from the main pulse, which has already crossed the stack once, so
        # an echo is judged by its delay behind the direct path
        if (self.config.time_cutoff is not None
                and duration - self._direct_duration > self.config.time_cutoff):
            return False, "time"
        return True, None

    def build_paths(self) -> None:
        """Build all valid paths up to max_echoes."""
        direct_path = self._build_direct_path()
        self.paths.append(_TrackedPath(elements=direct_path, echo_level=0))
        # The same ray can be built in more than one order. Adding a bounce in layer 1 and
        # then one in layer 3 ends up with the identical element list as doing it the other
        # way round, so without this check that ray would be counted twice. Keep the first.
        considered = {_path_key(direct_path)}

        # Log direct path info for diagnostics
        direct_amp, direct_dur = self._evaluate_path(direct_path)
        self._direct_duration = direct_dur
        tc_str = f"{self.config.time_cutoff*1e12:.1f} ps" if self.config.time_cutoff is not None else "None"
        logger.debug(f"Direct path: amplitude={direct_amp:.3e}, duration={direct_dur*1e12:.1f} ps, "
                     f"time_cutoff={tc_str}")
        possible_echoes = self._get_echo_combinations()

        # Statistics
        total_rejected_amplitude = 0
        total_rejected_time = 0
        total_repeats = 0

        for echo_level in range(1, self.config.max_echoes + 1):
            base_paths = [p for p in self.paths if p.echo_level == echo_level - 1]

            if not base_paths:
                logger.debug(f"Echo level {echo_level}: no base paths from level {echo_level - 1}, stopping.")
                break

            paths_added = 0
            rejected_amplitude = 0
            rejected_time = 0
            repeats = 0

            for tracked_path in base_paths:
                for echo in possible_echoes:
                    new_elements = self._add_echo_to_path(tracked_path.elements, echo)
                    key = _path_key(new_elements)
                    if key in considered:
                        repeats += 1
                        continue
                    considered.add(key)
                    valid, reason = self._check_path_validity(new_elements)
                    if valid:
                        self.paths.append(_TrackedPath(elements=new_elements, echo_level=echo_level))
                        paths_added += 1
                    elif reason == "amplitude":
                        rejected_amplitude += 1
                    elif reason == "time":
                        rejected_time += 1

            total_rejected_amplitude += rejected_amplitude
            total_rejected_time += rejected_time
            total_repeats += repeats

            logger.debug(f"Echo level {echo_level}: added {paths_added}, "
                         f"rejected {rejected_amplitude} (amplitude), {rejected_time} (time), "
                         f"{repeats} repeats")

            if paths_added == 0:
                logger.debug(f"Echo level {echo_level}: all paths invalid, stopping.")
                break

        logger.info(f"Path building complete: {len(self.paths)} valid paths, "
                    f"total rejected: {total_rejected_amplitude} (amplitude), "
                    f"{total_rejected_time} (time), {total_repeats} repeats")

    def get_symbolic_expression(self) -> sp.Expr:
        """Combine all paths into single SymPy expression."""
        if not self.paths:
            self.build_paths()
        total = sp.Integer(0)
        for tracked_path in self.paths:
            # Product of all elements in this path
            path_expr = sp.Integer(1)
            for element in tracked_path.elements:
                path_expr = path_expr * element.get_equation()
            total = total + path_expr
        return total

    def build_transfer_function(self) -> Callable:
        """Build and return callable transfer function.

        Returns function with signature:
            f(omega, n_solve, k_solve) -> H(omega)
        where n_solve and k_solve are the real/imag parts of the unknown material.

        The returned transfer function is relative to the reference, H = E_sample / E_reference,
        which is what THz-TDS measures. The reference is the reference stack, or without one a
        pulse that traveled through ambient medium (n_ambient) over the total sample thickness.
        """
        expr, args, known = self._build_substituted_expr()
        logger.debug(f"After substitution, free symbols: {expr.free_symbols}")
        return _with_known(sp.lambdify(args + [s for s, *_ in known], expr, modules='numpy'), known)

    def _build_substituted_expr(self):
        """Single source of truth: fully-substituted symbolic transfer function + its lambdify args.

        Used by both build_transfer_function() and build_transfer_function_with_derivatives().
        Returns (expr, args) where args = [omega, n_solve, k_solve] (+ d_solve if thickness is
        parametric). The solve layer's index enters only through ñ = n_solve - 1j*k_solve.
        """
        expr = self.get_symbolic_expression()
        expr = expr.subs(_get_symbol("c"), c_0)
        d_total = self._total_thickness()
        known = []

        omega_sym = _get_symbol("omega")
        n_ambient = self.layer_stack.n_ambient
        if self.reference_stack is None:
            # Absolute -> relative transfer function: H_rel = H_abs * exp(+i*omega*d_total*n_ambient/c)
            expr = expr * sp.exp(sp.I * omega_sym * d_total * n_ambient / c_0)
        else:
            # H_rel = H_abs / H_abs,reference, the thinner stack made up with ambient medium. The
            # reference is substituted with its own indices first, as both trees name their
            # layers n_1, d_1, ... by position.
            reference = PathBuilder(self.reference_stack, self.config)
            reference._known_prefix = "known_reference"
            reference_expr = reference._substitute_layers(
                reference.get_symbolic_expression().subs(_get_symbol("c"), c_0))
            self.reference_paths = len(reference.paths)
            known.extend(reference._known_layers())
            expr = expr / reference_expr * sp.exp(
                sp.I * omega_sym * (d_total - reference._total_thickness()) * n_ambient / c_0)

        expr = self._substitute_layers(expr)
        n_solve = _get_symbol("n_solve")
        k_solve = _get_symbol("k_solve")
        d_solve = _get_symbol("d_solve")
        args = [omega_sym, n_solve, k_solve] + ([d_solve] if d_solve in expr.free_symbols else [])
        known = self._known_layers() + known
        return expr, args, known

    def _total_thickness(self):
        """Thickness of the stack in (m), the symbol d_solve when the solve layer's is unknown."""
        d_total = 0
        for layer in self._layers:
            if layer.is_solve and layer.thickness is None:
                return _get_symbol("d_solve")
            if layer.thickness is not None and layer.thickness > 0:
                d_total += layer.thickness
        return d_total

    def _substitute_layers(self, expr: sp.Expr) -> sp.Expr:
        """Put each layer's index and thickness into expr. The solve layer's index enters as
        n_solve - i*k_solve, its thickness as d_solve when it is not given."""
        n_solve = _get_symbol("n_solve")
        k_solve = _get_symbol("k_solve")
        for i, layer in enumerate(self._layers):
            if layer.is_solve:
                expr = expr.subs(_get_symbol(f"n_{i}"), n_solve - 1j * k_solve)
                expr = expr.subs(_get_symbol(f"d_{i}"),
                                 layer.thickness if layer.thickness is not None else _get_symbol("d_solve"))
            elif layer.per_frequency is not None:
                expr = expr.subs(_get_symbol(f"n_{i}"), _get_symbol(f"{self._known_prefix}_{i}"))
                expr = expr.subs(_get_symbol(f"d_{i}"), layer.thickness)
            else:
                expr = expr.subs(_get_symbol(f"n_{i}"), layer.n_estimate - 1j * layer.k_estimate)
                expr = expr.subs(_get_symbol(f"d_{i}"), layer.thickness)
        return expr

    def _known_layers(self) -> list:
        """The symbols of the known layers given per frequency, with their (omega, n, k)."""
        return [(_get_symbol(f"{self._known_prefix}_{i}"), *layer.per_frequency)
                for i, layer in enumerate(self._layers) if layer.per_frequency is not None]

    def build_transfer_function_with_derivatives(self):
        """Return (H, dH_dn) as lambdified callables with the same signature as
        build_transfer_function(). dH_dn = dH/dñ; note dH/dk = -1j * dH_dn because H depends
        on the solve layer only through ñ = n_solve - 1j*k_solve. Used for the analytic
        Duvillaret gradient / Gauss-Newton solver.
        """
        expr, args, known = self._build_substituted_expr()
        n_solve = _get_symbol("n_solve")
        full = args + [s for s, *_ in known]
        H = _with_known(sp.lambdify(full, expr, modules='numpy'), known)
        dH_dn = _with_known(sp.lambdify(full, sp.diff(expr, n_solve), modules='numpy'), known)
        return H, dH_dn

if __name__ == "__main__":
    from ..types import Layer, LayerStack

    # 3-layer test
    stack = LayerStack(layers=[
        Layer("layer1", thickness=1e-3, material=np.array([[1.5, 0.01]])),
        Layer("layer2", thickness=0.5e-3, ),
        Layer("layer3", thickness=1e-3, material=np.array([[1.5, 0.01]])),
    ])
    builder = PathBuilder(stack)
    path = builder._build_direct_path()
    print("Direct path:", path)
    amplitude, duration = builder._evaluate_path(path)
    print(f"Amplitude: {amplitude:.2e}, Duration: {duration * 1e12:.2f} ps")
    echoes = builder._get_echo_combinations()
    print("Echo combinations:", echoes)
    path = builder._build_direct_path()
    echo_path = builder._add_echo_to_path(path, (1, 1))
    print("Echo (1,1):", echo_path)
    echo_path_12 = builder._add_echo_to_path(path, (1, 2))
    print("Echo (1,2):", echo_path_12)
    builder = PathBuilder(stack)
    path = builder._build_direct_path()
    builder.build_paths()
    expr = builder.get_symbolic_expression()
    print("Symbolic expression:")
    print(expr)
    print("\nFree symbols:", expr.free_symbols)
    # Build the transfer function
    tf = builder.build_transfer_function()

    # Test evaluation
    omega_test = 2 * np.pi * 1e12  # 1 THz
    n_test = 2.0
    k_test = 0.1

    H = tf(omega_test, n_test, k_test)
    print(f"H(1 THz, n=2.0, k=0.1) = {H}")
    print(f"|H| = {np.abs(H):.4f}, phase = {np.angle(H):.4f} rad")

    H1 = tf(omega_test, 2.0, 0.1)
    H2 = tf(omega_test, 2.5, 0.2)
    H3 = tf(omega_test, 1.5, 0.05)

    print(f"H(n=2.0, k=0.1): |H|={np.abs(H1):.4f}")
    print(f"H(n=2.5, k=0.2): |H|={np.abs(H2):.4f}")
    print(f"H(n=1.5, k=0.05): |H|={np.abs(H3):.4f}")

    omega_array = 2 * np.pi * np.linspace(0.3e12, 2e12, 100)
    H_array = tf(omega_array, 2.0, 0.1)
    print(f"Shape: {H_array.shape}, dtype: {H_array.dtype}")
    # Expected: [t01, P1, t12, P2, t23, P3, t34]
