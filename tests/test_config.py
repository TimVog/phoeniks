import pytest

from phoeniks.config import (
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
                           bandwidth=BandwidthConfig(freq_low_floor=0.3e12, freq_range=(0.5e12, 2.5e12)),
                           optimize=OptimizeConfig(error_function="zhou", optimizer="TNC", n_bounds=(1.5, 2.5), k_bounds=(-0.2,10), freq_step=2),
                           thickness=ThicknessConfig(method="quasi_space", min_thickness=1e-3, max_thickness=5e-3, start_thickness=2e-3))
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
