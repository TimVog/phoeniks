import pytest

from phoeniks.config import (
    AmbientConfig,
    BandwidthConfig,
    EchoConfig,
    ExtractionConfig,
    OptimizeConfig,
    ThicknessConfig,
    WindowConfig,
)


def test_default_round_trip():
    cfg = ExtractionConfig()
    assert ExtractionConfig.from_dict(cfg.to_dict()) == cfg

def test_non_default_round_trip():
    cfg = ExtractionConfig(echo=EchoConfig(n_min = 1.5, n_max = 2.5, max_echoes = 3 ),
                           window=WindowConfig(auto_detect = False, window_start = 1e-12, window_end = 42e-12, t_rolloff = 6e-12),
                           bandwidth=BandwidthConfig(freq_min=0.3e12, freq_range=(0.5e12, 2.5e12)),
                           optimize=OptimizeConfig(error_function="zhou", optimizer="TNC", n_bounds=(1.5, 2.5), k_bounds=(-0.2,10), freq_step=2),
                           thickness=ThicknessConfig(method="quasi_space", min_thickness=1e-3, max_thickness=5e-3))
    assert ExtractionConfig.from_dict(cfg.to_dict()) == cfg

def test_partial_dict_fills_defaults():
    cfg = ExtractionConfig.from_dict({"optimize": {"n_bounds": [1.2, 1.6]}})
    assert cfg.optimize.n_bounds == (1.2, 1.6)
    assert cfg.echo == EchoConfig()


def test_from_toml_reads_file(tmp_path):
    p = tmp_path / "cfg.toml"
    p.write_text(
      "[optimize]\n"
      "n_bounds = [1.2, 1.6]\n"
      "k_bounds = [-0.05, inf]\n",
      encoding="utf-8",
    )
    cfg = ExtractionConfig.from_toml(p)
    assert isinstance(cfg, ExtractionConfig)
    assert cfg.optimize.n_bounds == (1.2, 1.6)
    assert ExtractionConfig.from_dict(cfg.to_dict()) == cfg

def test_unknown_key_raises():
    with pytest.raises(TypeError):
        ExtractionConfig.from_dict({"optimize": {"not_a_real_parameter": 1}})


def test_ambient_and_max_frequency_survive_the_round_trip():
    cfg = ExtractionConfig(ambient=AmbientConfig(name="nitrogen", n=1.0003),
                           bandwidth=BandwidthConfig(noise_start=5e12, max_frequency=12e12))
    assert ExtractionConfig.from_dict(cfg.to_dict()) == cfg


@pytest.mark.parametrize(("noise_start", "max_frequency", "grid"),
                         [(None, None, None), (5e12, None, 10e12), (5e12, 12e12, 12e12),
                          (None, 12e12, 12e12)])
def test_the_grid_resolves_twice_the_noise_start_unless_set(noise_start, max_frequency, grid):
    """The GUI's preprocessing rule, which extract() follows: the grid holds frequencies up to
    twice where the noise starts. Without either, the traces keep their measured step."""
    bandwidth = BandwidthConfig(noise_start=noise_start, max_frequency=max_frequency)
    assert bandwidth.grid_max_frequency() == grid
