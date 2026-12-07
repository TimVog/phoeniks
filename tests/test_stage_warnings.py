"""The warnings phoeniks gives while it computes a result travel with the result, once each."""
from pathlib import Path

import numpy as np

from phoeniks import cut_time, extract, interpolate, load
from phoeniks.io.text import read

EXAMPLE = Path(__file__).parents[1] / "src" / "phoeniks" / "gui" / "sample_data" / "coc"


def _backwards():
    """The COC traces, the sample's scan run backwards: load() turns it and warns."""
    ref, sam = (read(EXAMPLE / f"{role}.csv").trace() for role in ("reference", "sample"))
    return ref, (sam[0][::-1], sam[1][::-1])


def test_a_warning_travels_from_stage_to_stage():
    ref, sam = _backwards()
    data = load(ref, sam)
    assert len(data.warnings) == 1 and data.warnings[0].startswith("load: ")
    later = interpolate(cut_time(data))
    assert later.warnings == data.warnings


def test_a_stage_called_by_another_keeps_each_warning_once():
    ref, sam = _backwards()
    result = extract(ref, sam, thickness=1.5177e-3)
    assert sum("backwards" in line for line in result.warnings) == 1
    assert all(line.startswith("extract: ") for line in result.warnings)
    assert np.isfinite(result.n).sum() > 100


def test_a_warning_is_kept_also_when_the_script_quiets_phoeniks():
    """The console may be quiet, the result still says what qualifies it."""
    import logging
    ref, sam = _backwards()
    logger = logging.getLogger("phoeniks")
    level = logger.level
    logger.setLevel(logging.ERROR)
    try:
        data = load(ref, sam)
    finally:
        logger.setLevel(level)
    assert any("backwards" in line for line in data.warnings)


def test_stages_in_several_threads_keep_their_own_warnings():
    """The GUI's server runs requests side by side: no warning lands on another result."""
    from concurrent.futures import ThreadPoolExecutor
    ref, sam = _backwards()
    forwards = read(EXAMPLE / "sample.csv").trace()
    jobs = [(ref, sam) if i % 2 else (ref, forwards) for i in range(40)]
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda pair: load(*pair), jobs))
    for i, data in enumerate(results):
        assert len(data.warnings) == (1 if i % 2 else 0)
