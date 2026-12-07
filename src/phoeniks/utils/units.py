"""Numbers with an SI prefix, for messages and the log: "1.5 ps", "870 GHz".

Written as matplotlib's EngFormatter wrote them before, which was phoeniks's only use of
matplotlib: up to six significant digits, the prefix that puts the number between 1 and 1000,
and a minus sign as U+2212. tests/test_units.py compares both where matplotlib is installed.
"""

import math

_PREFIXES = {-30: "q", -27: "r", -24: "y", -21: "z", -18: "a", -15: "f", -12: "p", -9: "n",
             -6: "\N{MICRO SIGN}", -3: "m", 0: "", 3: "k", 6: "M", 9: "G", 12: "T", 15: "P",
             18: "E", 21: "Z", 24: "Y", 27: "R", 30: "Q"}


def eng(unit: str, value: float) -> str:
    """value in unit with its SI prefix, eng("s", 1.5e-12) -> "1.5 ps"."""
    value = float(value)
    if not math.isfinite(value):
        return f"{value:g} {unit}".rstrip()
    magnitude = abs(value)
    power = 0 if magnitude == 0 else math.floor(math.log10(magnitude) / 3) * 3
    power = min(max(power, -30), 30)
    mantissa = (value if value != 0 else 0.0) / 10.0**power
    # 999.9999 would print as 1000 without the next prefix up
    if abs(float(f"{mantissa:g}")) >= 1000 and power < 30:
        mantissa /= 1000
        power += 3
    prefix = _PREFIXES[power]
    text = f"{mantissa:g} {prefix}{unit}" if unit or prefix else f"{mantissa:g}"
    return text.replace("-", "\N{MINUS SIGN}")
