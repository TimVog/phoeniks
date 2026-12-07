"""Numbers with an SI prefix read as they did with matplotlib's EngFormatter."""

import numpy as np
import pytest

from phoeniks.utils.units import eng

VALUES = [0.0, -0.0, 1.0, -1.0, 1.5e-12, -2.041e-12, 999.9999, 999.9995e-9, 0.9999995,
          1e-31, 3e33, 123456789.0, 7.0e14, 4.5e-4, -1.2345678e-6, 1e-15, 33e-15, 2.5e12,
          np.float64(1.5177e-3), np.float32(0.25)]


def test_examples():
    assert eng("s", 1.5e-12) == "1.5 ps"
    assert eng("Hz", 8.7e11) == "870 GHz"
    assert eng("m", 1.5177e-3) == "1.5177 mm"
    assert eng("s", -2e-12) == "\N{MINUS SIGN}2 ps"
    assert eng("m", 4.5e-6) == "4.5 \N{MICRO SIGN}m"
    assert eng("Hz", 0) == "0 Hz"
    assert eng("s", 999.9999e-15) == "1 ps"


def test_a_number_that_is_not_finite_still_reads():
    assert eng("m", float("nan")) == "nan m"
    assert eng("s", float("inf")) == "inf s"


@pytest.mark.parametrize("unit", ["s", "Hz", "m", ""])
def test_the_same_as_matplotlib(unit):
    ticker = pytest.importorskip("matplotlib.ticker")
    rng = np.random.default_rng(0)
    values = VALUES + list(10.0 ** rng.uniform(-20, 20, 400) * rng.choice([-1, 1], 400))
    formatter = ticker.EngFormatter(unit)
    for value in values:
        assert eng(unit, value) == formatter(value), value
