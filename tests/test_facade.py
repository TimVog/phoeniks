from pathlib import Path

import numpy as np
import pytest

import phoeniks
from phoeniks.config import BandwidthConfig, ExtractionConfig, OptimizeConfig
from phoeniks.io.text import read

EXAMPLE = Path(__file__).parents[1] / "src" / "phoeniks" / "gui" / "sample_data" / "coc"


def _load():
    """The COC example, one file per measurement: (time, reference), (time, sample)."""
    return (read(EXAMPLE / "reference.csv").trace(),
            read(EXAMPLE / "sample.csv").trace())


def _cfg():
    # error_function/optimizer default to duvillaret/gauss-newton
    return ExtractionConfig(
        optimize=OptimizeConfig(n_bounds=(1.4, 1.8), k_bounds=(-0.05, 1.0)),
        bandwidth=BandwidthConfig(freq_min=0.2e12),
    )


def test_golden_anchor():
    ref, sam = _load()
    result = phoeniks.extract(reference=ref,
                              sample=sam,
                              thickness=1.518e-3,
                              config=_cfg())
    i = int(np.nanargmin(np.abs(result.freq_thz - 1.0)))  # nearest 1 THz
    assert result.n[i] == pytest.approx(1.52717, abs=1e-4)
    assert result.alpha[i] == pytest.approx(0.38972, abs=1e-4)
    # freq_range is the (lo, hi) Hz edges of the largest contiguous valid band
    lo, hi = result.freq_range
    assert hi / 1e12 == pytest.approx(4.26, abs=0.05)   # upper edge
    assert lo / 1e12 == pytest.approx(0.20, abs=0.05)   # lower edge (lowest frequency 0.2 THz)


def test_auto_thickness():
    """As the GUI: the median of the local algorithms, seeded by quasi-space. quasi-space alone
    was 2 % off on a GaP wafer and a quartz plate, with negative alpha."""
    ref, sam = _load()
    result = phoeniks.extract(ref, sam, thickness="auto", config=_cfg())
    assert result.thickness.method == ("median of oe, tv_dorney, tv_goumarre, tv_pathbuilder, "
                                       "qs_scheller, seeded by quasi_space")
    assert result.thickness.value * 1e6 == pytest.approx(1517.6, abs=1.0)
    assert np.isfinite(result.n).any()


def test_auto_thickness_by_one_method():
    """ThicknessConfig.method names one method instead of the median."""
    from phoeniks.config import ThicknessConfig
    ref, sam = _load()
    cfg = _cfg()
    cfg.thickness = ThicknessConfig(method="quasi_space")
    result = phoeniks.extract(ref, sam, thickness="auto", config=cfg)
    assert result.thickness.method == "quasi_space"
    assert result.thickness.value * 1e6 == pytest.approx(1518.6, abs=2.0)


def test_facade_equals_manual_pipeline():
    ref, sam = _load()
    cfg = _cfg()
    facade = phoeniks.extract(ref, sam, thickness=1.518e-3, config=cfg)

    from phoeniks.extraction.optimization import OptimizationConfig, optimize_refractive_index
    from phoeniks.io.loader import load
    from phoeniks.preprocessing.echo_analysis import analyze_echoes
    from phoeniks.preprocessing.freq_data import calculate_fft
    from phoeniks.preprocessing.interpolating import interpolate
    from phoeniks.preprocessing.time_domain import cut_time
    from phoeniks.preprocessing.windowing import window
    from phoeniks.types import ThicknessResult
    from phoeniks.utils.analytical import get_initial_refractive_index
    d = load(ref, sam)
    d = cut_time(d)
    d = interpolate(d)
    d = analyze_echoes(d, n_min=cfg.echo.n_min, n_max=cfg.echo.n_max, max_echoes=cfg.echo.max_echoes)
    d = window(d, auto_detect=True, t_rolloff=cfg.window.t_rolloff)
    d = calculate_fft(d)
    d.windowed.freq_range = (cfg.bandwidth.freq_min, d.windowed.freq_range[1])
    d.thickness = ThicknessResult(value=1.518e-3, method="provided by user")
    d = get_initial_refractive_index(d)
    d = optimize_refractive_index(d, config=OptimizationConfig(
        n_bounds=cfg.optimize.n_bounds, k_bounds=cfg.optimize.k_bounds))

    np.testing.assert_array_equal(facade.n, d.optimized.n)
    np.testing.assert_array_equal(facade.k, d.optimized.k)
    np.testing.assert_array_equal(facade.alpha, d.optimized.alpha)


def test_a_window_that_ends_before_the_first_echo_leaves_it_out_of_the_model():
    """COC's two echoes arrive 15.4 and 30.8 ps after the main pulse. A window ending 9 ps after
    the main pulse, its roll-off half way down 2.5 ps later, holds neither, and the model must
    not expect them. The suggested window holds both."""
    from phoeniks.config import WindowConfig
    ref, sam = _load()
    suggested = phoeniks.extract(reference=ref, sample=sam, thickness=1.518e-3, config=_cfg())
    assert suggested.optimized.n_echoes == 2
    cfg = _cfg()
    cfg.window = WindowConfig(auto_detect=False, window_start=-23.26e-12, window_end=-12e-12)
    short = phoeniks.extract(reference=ref, sample=sam, thickness=1.518e-3, config=cfg)
    assert short.optimized.n_echoes == 0


def test_bounds_that_exclude_the_index_show_as_a_bound_and_never_as_another_branch(caplog):
    """COC has n = 1.53. With n_bounds (1.6, 8.0) the start values lie below the bounds. Started
    on the nearer bound, the solution stays there and is reported. Started in the middle of the
    bounds, it converged on another 2 pi branch near n = 4.8 and nothing said so."""
    ref, sam = _load()
    cfg = _cfg()
    cfg.optimize = OptimizeConfig(n_bounds=(1.6, 8.0), k_bounds=(-0.05, 1.0))
    with caplog.at_level("WARNING"):
        result = phoeniks.extract(reference=ref, sample=sam, thickness=1.5199e-3, config=cfg)
    assert np.nanmedian(result.n) == pytest.approx(1.6, abs=0.01)
    assert "n sits on a bound" in caplog.text


def _slab_traces(seed, f0=3.0e12, bw=0.9e12, n=1.5, k=0.002, d=1.0e-3, dt=20e-15, T=120e-12,
                 noise=2e-4):
    """A synthetic slab with two echoes behind a Gaussian pulse centered at f0, and white noise."""
    from scipy.constants import c
    rng = np.random.default_rng(seed)
    t = np.arange(0, T, dt) - 20e-12
    f = np.fft.rfftfreq(len(t), dt)
    w = 2 * np.pi * f
    ref = np.fft.irfft(np.exp(-((f - f0) / bw) ** 2) * np.exp(1j * w * t[0]), len(t))
    ref /= np.abs(ref).max()
    nt, na = n - 1j * k, 1.00027
    r = (nt - na) / (nt + na)
    p = np.exp(-1j * w * d * nt / c)
    h = (2 * na / (na + nt)) * (2 * nt / (na + nt)) * p * (1 + r**2 * p**2 + r**4 * p**4)
    h *= np.exp(1j * w * d * na / c)
    sam = np.fft.irfft(np.fft.rfft(ref) * h, len(t))
    return ((t, ref + noise * rng.standard_normal(len(t))),
            (t, sam + noise * rng.standard_normal(len(t))))


@pytest.mark.parametrize("seed", range(8))
def test_the_phase_branch_is_chosen_where_the_measurement_has_signal(seed):
    """A pulse centered at 3 THz holds nothing between 0.3 and 1 THz, where the branch used to be
    chosen whatever the band. Chosen in the band in use, n = 1.5 is found for every noise."""
    ref, sam = _slab_traces(seed)
    result = phoeniks.extract(reference=ref, sample=sam, thickness=1.0e-3,
                              config=ExtractionConfig(bandwidth=BandwidthConfig(
                                  freq_range=(1.8e12, 4.2e12))))
    band = (result.frequency >= 1.8e12) & (result.frequency <= 4.2e12)
    assert np.nanmedian(result.n[band]) == pytest.approx(1.5, abs=0.02)


@pytest.mark.parametrize("thickness", [np.float32(1.518e-3), np.float64(1.518e-3)])
def test_a_numpy_thickness_is_a_thickness(thickness):
    ref, sam = _load()
    result = phoeniks.extract(reference=ref, sample=sam, thickness=thickness, config=_cfg())
    assert result.thickness.value == pytest.approx(1.518e-3, rel=1e-6)


@pytest.mark.parametrize("thickness", [0.0, -1.5e-3, float("nan"), float("inf"), True])
def test_a_thickness_that_is_no_length_is_refused(thickness):
    ref, sam = _load()
    with pytest.raises(ValueError, match="thickness must be a positive length"):
        phoeniks.extract(reference=ref, sample=sam, thickness=thickness, config=_cfg())


def test_a_window_with_one_bound_is_refused():
    from phoeniks.config import WindowConfig
    ref, sam = _load()
    cfg = _cfg()
    cfg.window = WindowConfig(auto_detect=False, window_end=-12e-12)
    with pytest.raises(ValueError, match="both window_start and window_end"):
        phoeniks.extract(reference=ref, sample=sam, thickness=1.518e-3, config=cfg)


def test_the_automatic_thickness_searches_the_echo_index_range(monkeypatch):
    """extract() gives quasi-space the echo search's index range and the thickness limits of
    ThicknessConfig, as the GUI gives it the index range."""
    import phoeniks.facade as facade
    from phoeniks.config import ThicknessConfig
    seen = {}
    real = facade.refine_thickness

    def spy(data, **options):
        seen.update(options)
        return real(data, **options)
    monkeypatch.setattr(facade, "refine_thickness", spy)
    ref, sam = _load()
    cfg = _cfg()
    cfg.echo.n_min, cfg.echo.n_max = 1.4, 2.0
    cfg.thickness = ThicknessConfig(min_thickness=1.0e-3, max_thickness=2.0e-3)
    phoeniks.extract(reference=ref, sample=sam, thickness="auto", config=cfg)
    assert seen == {"seed": "quasi_space", "n_min": 1.4, "n_max": 2.0, "n_ambient": 1.00027,
                    "quasi_space_options": {"min_thickness": 1.0e-3, "max_thickness": 2.0e-3}}


@pytest.mark.parametrize("full_grid", [False, True])
def test_the_result_file_holds_only_computed_frequencies(tmp_path, full_grid):
    """With freq_step 3 the extraction computes every third frequency. The result file's rows
    are taken from those, none of them a skipped NaN."""
    from phoeniks.io.text import read as read_text
    ref, sam = _load()
    cfg = _cfg()
    cfg.optimize = OptimizeConfig(n_bounds=(1.4, 1.8), k_bounds=(-0.05, 1.0), freq_step=3)
    result = phoeniks.extract(reference=ref, sample=sam, thickness=1.518e-3, config=cfg)
    path = result._to_csv(tmp_path / "out.csv", material="COC", full_grid=full_grid)
    n = read_text(path).columns[1].values
    assert np.count_nonzero(np.isnan(n)) <= 2, "only frequencies that did not converge are NaN"
    step = int(read_text(path).header["frequency_grid_step"])
    assert step % 3 == 0


def test_an_automatic_thickness_that_finds_none_says_so():
    """A thickness range that excludes COC's 1.52 mm leaves quasi-space no peak. extract() says
    that, instead of failing later on a missing thickness."""
    from phoeniks.config import ThicknessConfig
    from phoeniks.thickness.extraction import extract_thickness
    ref, sam = _load()
    cfg = _cfg()
    cfg.thickness = ThicknessConfig(min_thickness=3.0e-3, max_thickness=4.0e-3)
    with pytest.raises(ValueError, match="found no thickness: No seed: quasi-space found no value"):
        phoeniks.extract(reference=ref, sample=sam, thickness="auto", config=cfg)
    cfg.thickness = ThicknessConfig(method="quasi_space", min_thickness=3.0e-3, max_thickness=4.0e-3)
    with pytest.raises(ValueError, match="found no thickness with quasi_space"):
        phoeniks.extract(reference=ref, sample=sam, thickness="auto", config=cfg)
    # The wrapper's "auto" returns nan like every method, it no longer raises NotImplementedError
    result = phoeniks.extract(reference=ref, sample=sam, thickness=1.518e-3, config=_cfg())
    found = extract_thickness(result[result.materials[0]], method="auto", min_thickness=3.0e-3,
                              max_thickness=4.0e-3)
    assert np.isnan(found.thickness.value)


def test_the_result_file_names_the_echoes_in_the_model(tmp_path):
    from phoeniks.io.text import read as read_text
    ref, sam = _load()
    result = phoeniks.extract(reference=ref, sample=sam, thickness=1.518e-3, config=_cfg())
    header = read_text(result._to_csv(tmp_path / "out.csv", material="COC")).header
    assert header["model_echoes"] == "2"


def test_extract_keeps_a_fine_step_unless_the_noise_start_lowers_the_grid():
    """By default the traces keep their measured step, as in the GUI: 10 fs holds 50 THz, which
    the 30 THz default of interpolate() would have cut. A noise start of 8 THz puts the grid at
    16 THz, 31.25 fs."""
    ref, sam = _slab_traces(0, dt=10e-15)
    kept = phoeniks.extract(ref, sam, thickness=1.0e-3)
    assert kept.interpolated.max_frequency is None
    assert kept.interpolated.time[1] - kept.interpolated.time[0] == pytest.approx(10e-15)
    config = ExtractionConfig(bandwidth=BandwidthConfig(noise_start=8e12))
    lowered = phoeniks.extract(ref, sam, thickness=1.0e-3, config=config)
    assert lowered.interpolated.max_frequency == 16e12
    assert lowered.interpolated.time[1] - lowered.interpolated.time[0] == pytest.approx(31.25e-15)
