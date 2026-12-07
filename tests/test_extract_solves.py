"""extract() with Solves: several materials, one after the other, each known to the next.

A cuvette computed from a model: air, the empty cuvette, and the cuvette filled with a liquid.
Two Solves give the windows and then the liquid, with the windows known from the first.
"""
import numpy as np
import pytest

from phoeniks import Measurement, Solve, extract
from phoeniks.config import (
    AmbientConfig,
    BandwidthConfig,
    ExtractionConfig,
    OptimizeConfig,
    WindowConfig,
)
from phoeniks.extraction.path_builder import PathBuilder, PathBuilderConfig
from phoeniks.types import Layer, LayerStack

D_WINDOW, GAP = 1e-3, 300e-6
N_WINDOW, N_LIQUID, K_LIQUID = 1.95, 2.0, 0.05
VACUUM = np.array([[1.0, 0.0]])


def _traces():
    """Air, the empty and the filled cuvette, as a spectrometer in vacuum would record them."""
    dt, size = 20e-15, 4096
    t = np.arange(size) * dt
    t0, tau = 10e-12, 0.25e-12
    air = -(t - t0) / tau * np.exp(-((t - t0) / tau) ** 2)
    f = np.fft.rfftfreq(size, dt)
    omega = 2 * np.pi * f
    inside = (f >= 0.05e12) & (f <= 6e12)
    window = np.array([[N_WINDOW, 0.0]])

    def through(middle):
        cuvette = LayerStack([Layer("window", D_WINDOW, window), Layer("gap", GAP, middle),
                              Layer("window", D_WINDOW, window)], n_ambient=1.0)
        h = PathBuilder(cuvette, PathBuilderConfig(max_echoes=3, amplitude_cutoff=1e-6)).build_transfer_function()
        spectrum = np.zeros_like(omega, dtype=complex)
        spectrum[inside] = np.fft.rfft(air)[inside] * h(omega[inside], 1.0, 0.0)
        return t, np.fft.irfft(spectrum, size)
    return (t, air), through(VACUUM), through(np.array([[N_LIQUID, K_LIQUID]]))


def _config():
    return ExtractionConfig(ambient=AmbientConfig("vacuum", 1.0),
                            window=WindowConfig(window_start=8e-12, window_end=75e-12, t_rolloff=1e-12),
                            bandwidth=BandwidthConfig(freq_range=(0.3e12, 2.5e12)),
                            optimize=OptimizeConfig(n_bounds=(1.3, 5.0)))


def test_a_cuvette_gives_its_windows_and_then_its_liquid():
    air_trace, empty_trace, filled_trace = _traces()
    air = Measurement(air_trace, name="air")
    empty = Measurement(empty_trace, name="empty", layers=[Layer("glass", D_WINDOW), Layer("vacuum", GAP, VACUUM),
                                                          Layer("glass", D_WINDOW)])
    filled = Measurement(filled_trace, name="filled", layers=[Layer("glass", D_WINDOW), Layer("liquid", GAP),
                                                             Layer("glass", D_WINDOW)])
    result = extract(Solve("glass", reference=air, sample=empty, config=_config()),
                     Solve("liquid", reference=empty, sample=filled, config=_config()))
    assert result.materials == ["glass", "liquid"]
    for material, n in (("glass", N_WINDOW), ("liquid", N_LIQUID)):
        data = result[material]
        band = (data.frequency >= 0.5e12) & (data.frequency <= 2.0e12)
        # The liquid inherits the small deviation of the windows it was computed with
        assert np.nanmedian(np.abs(data.n[band] - n)) < 1e-3, material
        # Off by more only near 0.7 THz, where the gap's interference leaves little signal
        assert np.nanmean(np.abs(data.n[band] - n) > 2e-3) < 0.1, material
    band = (result["liquid"].frequency >= 0.5e12) & (result["liquid"].frequency <= 2.0e12)
    assert np.nanmedian(np.abs(result["liquid"].k[band] - K_LIQUID)) < 1e-3
    # The windows were written on the full grid and read back from those bytes
    assert list(result.files) == ["glass.csv"]
    assert result["liquid"].optimized.layer_stack.layers[0].material.sha256 is not None
    with pytest.raises(AttributeError, match=r"holds glass, liquid: take one by name, result\['liquid'\]\.n"):
        _ = result.n


def test_a_layer_nobody_solved_or_gave_is_refused_by_name():
    air_trace, _, filled_trace = _traces()
    air = Measurement(air_trace, name="air")
    filled = Measurement(filled_trace, name="filled", layers=[Layer("glas", D_WINDOW), Layer("liquid", GAP),
                                                              Layer("glas", D_WINDOW)])
    with pytest.raises(ValueError, match="glas is not known"):
        extract(Solve("liquid", reference=air, sample=filled, config=_config()))
    slab = Measurement(filled_trace, name="slab", layers=[Layer("liquid", 2 * D_WINDOW + GAP, np.array([[2.0, 0.0]]))])
    with pytest.raises(ValueError, match="no layer of the sample is called water"):
        extract(Solve("water", reference=air, sample=slab, config=_config()))


def test_a_found_gap_says_how_it_was_found():
    """A gap that cuvette_gap found is a number with how it was found: the result file says so,
    without the script writing it."""
    from phoeniks.types import FoundThickness
    air_trace, empty_trace, filled_trace = _traces()
    gap = FoundThickness(GAP, "gap fringe in |H| of the empty cuvette against vacuum", air_trace, empty_trace)
    glass = np.array([[N_WINDOW, 0.0]])
    filled = Measurement(filled_trace, name="filled", layers=[Layer("glass", D_WINDOW, glass), Layer("liquid", gap),
                                                              Layer("glass", D_WINDOW, glass)])
    empty = Measurement(empty_trace, name="empty", layers=[Layer("glass", D_WINDOW, glass),
                                                          Layer("vacuum", gap, VACUUM), Layer("glass", D_WINDOW, glass)])
    result = extract(Solve("liquid", reference=empty, sample=filled, config=_config()))
    text = result._to_csv(None, material="liquid").decode("utf-8")
    assert ("# reference_layer2_thickness_source = algorithm\n"
            "# reference_layer2_thickness_method = gap fringe in |H| of the empty cuvette against vacuum\n") in text
    assert ("# sample_layer2_thickness_source = algorithm\n"
            "# sample_layer2_thickness_method = gap fringe in |H| of the empty cuvette against vacuum\n") in text


def test_a_layer_named_like_the_ambient_medium_takes_its_values():
    """The empty cuvette's gap holds the ambient medium: a layer named like it needs no values."""
    air_trace, empty_trace, _ = _traces()
    air = Measurement(air_trace, name="air")
    def solved(gap_layer):
        empty = Measurement(empty_trace, name="empty",
                            layers=[Layer("glass", D_WINDOW), gap_layer, Layer("glass", D_WINDOW)])
        return extract(Solve("glass", reference=air, sample=empty, config=_config())).n
    np.testing.assert_array_equal(solved(Layer("vacuum", GAP)), solved(Layer("vacuum", GAP, VACUUM)))


def test_a_result_stays_as_it_was_computed():
    """Another setting is another extract(): assigning to a Result is refused."""
    air_trace, empty_trace, _ = _traces()
    empty = Measurement(empty_trace, name="empty", layers=[Layer("glass", D_WINDOW), Layer("vacuum", GAP),
                                                          Layer("glass", D_WINDOW)])
    result = extract(Solve("glass", reference=Measurement(air_trace, name="air"), sample=empty,
                           config=_config()))
    with pytest.raises(AttributeError, match="stays as extract"):
        result.n = np.zeros(3)


def test_the_ambient_medium_is_refused_as_a_material_or_with_other_values_before_computing(monkeypatch):
    """A layer named like the ambient takes its values, so other values for it, or solving it,
    contradict the ambient and are refused before anything is computed."""
    import phoeniks.facade as facade
    monkeypatch.setattr(facade, "load", lambda *a, **k: pytest.fail("computed"))
    air_trace, empty_trace, _ = _traces()
    air = Measurement(air_trace, name="air")
    def empty(gap_layer):
        return Measurement(empty_trace, name="empty",
                           layers=[Layer("glass", D_WINDOW), gap_layer, Layer("glass", D_WINDOW)])
    with pytest.raises(ValueError, match="ambient medium"):
        extract(Solve("glass", reference=air, sample=empty(Layer("vacuum", GAP, np.array([[1.0003, 0.0]]))),
                      config=_config()))
    with pytest.raises(ValueError, match="ambient medium"):
        Solve("vacuum", reference=air, sample=empty(Layer("vacuum", GAP)), config=_config())


def test_solves_with_traces_given_as_arrays_need_names_before_computing(monkeypatch):
    """reference and sample name the measurements of a single slab only. With Solves, a trace
    given as arrays needs its own name, asked for before anything is computed."""
    import phoeniks.facade as facade
    monkeypatch.setattr(facade, "load", lambda *a, **k: pytest.fail("computed"))
    air_trace, empty_trace, _ = _traces()
    empty = Measurement(empty_trace, name="empty", layers=[Layer("glass", D_WINDOW), Layer("vacuum", GAP),
                                                          Layer("glass", D_WINDOW)])
    with pytest.raises(ValueError, match=r"Measurement\(trace, name="):
        extract(Solve("glass", reference=air_trace, sample=empty, config=_config()))
