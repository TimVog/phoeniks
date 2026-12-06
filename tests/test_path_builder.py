"""Path enumeration in PathBuilder.

The guard that matters here is the count identity: with both cutoffs disabled the builder
must emit exactly count_paths(n_layers, max_echoes) paths, each one only once. An earlier
version reached the same path through several insertion orders and summed it twice, which
biased the transfer function without changing its shape.
"""
import numpy as np
import pytest
from scipy.constants import c as c_0

from phoeniks.extraction.path_builder import PathBuilder, PathBuilderConfig, _path_key, count_paths
from phoeniks.types import Layer, LayerStack


def _stack(n_values, thickness=1e-3):
    """Stack of len(n_values) lossless layers with the given refractive indices."""
    return LayerStack(layers=[Layer(f"L{i}", thickness=thickness,
                                    material=np.array([[n, 0.0]]))
                              for i, n in enumerate(n_values)])


def _build(n_values, max_echoes, amplitude_cutoff=1e-30):
    builder = PathBuilder(_stack(n_values),
                          PathBuilderConfig(max_echoes=max_echoes,
                                            amplitude_cutoff=amplitude_cutoff))
    builder.build_paths()
    return builder


def _transfer_matrix_reference(n_values, thickness, omega, n_ambient):
    """Closed-form transfer function of the stack, relative to an ambient reference.

    Coherent transfer-matrix product in the same convention as the path sum: propagation
    exp(-i*omega*d*n/c) and Fresnel coefficients t = 2*n_i/(n_i+n_j), r = (n_i-n_j)/(n_i+n_j).
    thickness is one value for every layer or one per layer.
    """
    thicknesses = np.broadcast_to(thickness, (len(n_values),))
    full = [n_ambient, *n_values, n_ambient]
    matrix = np.eye(2, dtype=complex)
    for i in range(len(full) - 1):
        n_i, n_j = full[i], full[i + 1]
        r = (n_i - n_j) / (n_i + n_j)
        matrix = matrix @ (np.array([[1, r], [r, 1]], dtype=complex)
                           / (2 * n_i / (n_i + n_j)))
        if i + 1 <= len(n_values):
            phase = omega * full[i + 1] * thicknesses[i] / c_0
            matrix = matrix @ np.array([[np.exp(1j * phase), 0],
                                        [0, np.exp(-1j * phase)]], dtype=complex)
    total = float(np.sum(thicknesses))
    return (1.0 / matrix[0, 0]) * np.exp(1j * omega * total * n_ambient / c_0)


N_VALUES = {1: [2.1], 2: [2.1, 1.5], 3: [1.5, 2.6, 1.9], 4: [1.5, 2.2, 1.7, 2.4]}


@pytest.mark.parametrize("n_layers", [1, 2, 3, 4])
@pytest.mark.parametrize("max_echoes", [1, 2, 3])
def test_builder_emits_exactly_the_distinct_paths(n_layers, max_echoes):
    """With cutoffs off the builder must reproduce the analytic path count."""
    builder = _build(N_VALUES[n_layers], max_echoes)
    assert len(builder.paths) == count_paths(n_layers, max_echoes)


@pytest.mark.parametrize("n_layers", [2, 3, 4])
def test_no_path_is_emitted_twice(n_layers):
    """Echoes over disjoint layer ranges commute, so repeats have to be filtered out."""
    builder = _build(N_VALUES[n_layers], max_echoes=4)
    keys = [_path_key(path.elements) for path in builder.paths]
    assert len(keys) == len(set(keys))


def test_count_paths_known_values():
    """Single slab gives one path per echo level. Two layers give every second Fibonacci."""
    assert [count_paths(1, e) for e in range(5)] == [1, 2, 3, 4, 5]
    assert [count_paths(2, e) for e in range(6)] == [1, 4, 12, 33, 88, 232]
    assert [count_paths(3, e) for e in range(5)] == [1, 7, 38, 195, 988]


@pytest.mark.parametrize("n_layers", [1, 2, 3])
def test_transfer_function_converges_to_the_closed_form(n_layers):
    """Truncating the path sum must approach the transfer-matrix result, not plateau."""
    n_values, thickness, omega = N_VALUES[n_layers], 1e-3, 2 * np.pi * 1e12
    stack = _stack(n_values, thickness)
    reference = _transfer_matrix_reference([complex(n) for n in n_values], thickness,
                                           omega, stack.n_ambient)
    errors = []
    for max_echoes in (2, 3, 4):
        builder = PathBuilder(stack, PathBuilderConfig(max_echoes=max_echoes,
                                                       amplitude_cutoff=1e-14))
        transfer_function = builder.build_transfer_function()
        errors.append(abs(transfer_function(omega, 2.0, 0.0) - reference) / abs(reference))
    assert errors[1] < errors[0] / 5
    assert errors[2] < errors[1] / 5
    assert errors[2] < 1e-3


def test_an_echo_counts_by_its_delay_behind_the_direct_path():
    """n = 3.42, d = 0.5 mm: one transit takes 5.70 ps, and echo k arrives 2k * 5.70 ps after
    the main pulse. With 12 ps after the main pulse the first echo, 11.4 ps behind it, is kept
    and the second, 22.8 ps behind it, is not."""
    stack = LayerStack(layers=[Layer("sample", thickness=0.5e-3,
                                     material=np.array([[3.42, 0.0]]))])
    builder = PathBuilder(stack, PathBuilderConfig(max_echoes=5, time_cutoff=12e-12,
                                                   amplitude_cutoff=1e-30))
    builder.build_paths()
    assert max(path.echo_level for path in builder.paths) == 1


def test_a_material_without_frequencies_is_refused_rather_than_averaged():
    """Rows of n, k without their frequencies cannot be placed on the measured grid, and
    averaging them would hand the model a material that was never measured."""
    from phoeniks.types import THzData
    no_frequencies = np.array([[1.5, 0.0], [1.6, 0.0], [1.7, 0.0]])
    no_result = THzData(raw=None)
    for material in (no_frequencies, no_result):
        stack = LayerStack(layers=[Layer("film", thickness=1e-4),
                                   Layer("substrate", thickness=1e-3, material=material)])
        with pytest.raises(ValueError, match="substrate"):
            PathBuilder(stack, PathBuilderConfig())


QUARTZ = np.array([[1.95, 0.0]])


def _cell(middle, n_ambient=1.0):
    """Two 1 mm quartz windows around a 100 um layer."""
    return LayerStack(layers=[Layer("quartz", thickness=1e-3, material=QUARTZ),
                              Layer("middle", thickness=100e-6, material=middle),
                              Layer("quartz", thickness=1e-3, material=QUARTZ)],
                      n_ambient=n_ambient)


def test_an_ambient_reference_stack_is_the_default_reference():
    """No reference stack means the pulse crossed ambient medium over the sample's thickness.
    The same written out as a stack must give the same transfer function."""
    sample = _stack([2.1])
    ambient = LayerStack(layers=[Layer("air", thickness=1e-3, material=np.array([[1.00027, 0.0]]))])
    config = PathBuilderConfig(max_echoes=3, amplitude_cutoff=1e-14)
    default = PathBuilder(sample, config).build_transfer_function()
    written = PathBuilder(sample, config, reference_stack=ambient).build_transfer_function()
    omega = 2 * np.pi * np.linspace(0.2e12, 3e12, 7)
    for n, k in ((2.1, 0.0), (1.6, 0.05)):
        assert np.allclose(written(omega, n, k), default(omega, n, k), rtol=1e-12, atol=0)


def test_a_cell_is_referenced_to_the_empty_cell():
    """Water in a cuvette measured against the empty cuvette: H = TF(filled) / TF(empty). The
    windows and their echoes divide out only in part, so the model needs both stacks. Checked
    against the transfer-matrix result of the two cuvettes."""
    omega = 2 * np.pi * 1e12
    water = complex(2.2, -0.6)
    filled = _transfer_matrix_reference([1.95, water, 1.95], [1e-3, 100e-6, 1e-3], omega, 1.0)
    empty = _transfer_matrix_reference([1.95, 1.0, 1.95], [1e-3, 100e-6, 1e-3], omega, 1.0)
    config = PathBuilderConfig(max_echoes=3, amplitude_cutoff=1e-6)
    model = PathBuilder(_cell("solve"), config,
                        reference_stack=_cell(np.array([[1.0, 0.0]]))).build_transfer_function()
    # Three echoes leave 6e-4 of the infinite sum. Against air the windows alone would be off
    # by tens of percent.
    assert model(omega, 2.2, 0.6) == pytest.approx(filled / empty, rel=1e-3)


def test_a_reference_stack_that_cannot_be_known_is_refused():
    """The reference is a measurement of known layers in the same ambient medium."""
    config = PathBuilderConfig()
    unknown = LayerStack(layers=[Layer("film", thickness=1e-4)])
    no_thickness = LayerStack(layers=[Layer("glass", thickness=None, material=QUARTZ)])
    other_medium = LayerStack(layers=[Layer("glass", thickness=1e-3, material=QUARTZ)],
                              n_ambient=1.0)
    for reference, words in ((unknown, "unknown"), (no_thickness, "thickness"),
                             (other_medium, "ambient medium")):
        with pytest.raises(ValueError, match=words):
            PathBuilder(_stack([2.1]), config, reference_stack=reference)


def _window_per_frequency(n_of_f, k_of_f, f=np.linspace(0.1e12, 3.0e12, 59)):
    """A known material given per frequency: rows of (frequency in Hz, n, k)."""
    return np.column_stack([f, n_of_f(f), k_of_f(f)])


def test_a_material_per_frequency_that_is_constant_is_the_constant_material():
    constant = _cell(np.array([[1.0, 0.0]]))
    per_frequency = LayerStack(
        layers=[Layer("quartz", 1e-3, _window_per_frequency(lambda f: 1.95 + 0 * f, lambda f: 0 * f)),
                Layer("middle", 100e-6, np.array([[1.0, 0.0]])),
                Layer("quartz", 1e-3, _window_per_frequency(lambda f: 1.95 + 0 * f, lambda f: 0 * f))],
        n_ambient=1.0)
    sample = _cell("solve")
    config = PathBuilderConfig(max_echoes=2, amplitude_cutoff=1e-6)
    omega = 2 * np.pi * np.array([0.3e12, 1.0e12, 2.0e12])
    a = PathBuilder(sample, config, reference_stack=constant).build_transfer_function()
    b = PathBuilder(sample, config, reference_stack=per_frequency).build_transfer_function()
    assert np.allclose(a(omega, 2.2, 0.6), b(omega, 2.2, 0.6), rtol=1e-12, atol=0)


def test_a_material_per_frequency_enters_at_each_frequency():
    """At every frequency the model takes the material's n and k there: the same as a constant
    material with those values."""
    n_of_f = lambda f: 1.95 + 0.02 * f / 1e12  # noqa: E731
    k_of_f = lambda f: 0.004 * f / 1e12  # noqa: E731
    stack = LayerStack(layers=[Layer("window", 1e-3, _window_per_frequency(n_of_f, k_of_f)),
                               Layer("film", 100e-6, "solve")], n_ambient=1.0)
    config = PathBuilderConfig(max_echoes=2, amplitude_cutoff=1e-6)
    h = PathBuilder(stack, config).build_transfer_function()
    for f in (0.5e12, 1.5e12):
        fixed = LayerStack(layers=[Layer("window", 1e-3, np.array([[n_of_f(f), k_of_f(f)]])),
                                   Layer("film", 100e-6, "solve")], n_ambient=1.0)
        expected = PathBuilder(fixed, config).build_transfer_function()(2 * np.pi * f, 2.2, 0.6)
        assert h(2 * np.pi * f, 2.2, 0.6) == pytest.approx(expected, rel=1e-12)


def test_outside_a_material_per_frequency_the_model_is_nan():
    """No extrapolation: a frequency the material was not given at has no model."""
    stack = LayerStack(layers=[Layer("window", 1e-3, _window_per_frequency(lambda f: 1.95 + 0 * f,
                                                                          lambda f: 0 * f)),
                               Layer("film", 100e-6, "solve")], n_ambient=1.0)
    h = PathBuilder(stack, PathBuilderConfig(max_echoes=1)).build_transfer_function()
    values = h(2 * np.pi * np.array([0.05e12, 1.0e12, 3.5e12]), 2.2, 0.6)
    assert np.isnan(values[0]) and np.isfinite(values[1]) and np.isnan(values[2])
