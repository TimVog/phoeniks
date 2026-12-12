"""Guards for the front door, including the ones a green Python suite cannot see.

Three of these check JavaScript and markup against each other. That is not
overreach: the defects they catch (a script that never parsed, a handler bound to
markup that no longer exists, a field a reading points at that was renamed) all
leave the Python tests passing, ruff quiet and the endpoint answering 200, while
the page silently does nothing.

    pytest tests/gui -v
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace
from typing import ClassVar

import numpy as np
import pytest
from pydantic import ValidationError
from scipy.constants import c

from phoeniks.gui import bridge, jobs, main, readings, traces, work

# The real check, kept for the test of Linux without a window toolkit
from phoeniks.gui.run import linux_window_missing as real_linux_window_missing
from phoeniks.types import N_AIR

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
GUI = ROOT / "src" / "phoeniks" / "gui"


INDEX = (GUI / "static" / "index.html").read_text(encoding="utf-8")
APP_JS = (GUI / "static" / "app.js").read_text(encoding="utf-8")
READINGS_PY = (GUI / "readings.py").read_text(encoding="utf-8")
STYLE = (GUI / "static" / "style.css").read_text(encoding="utf-8")

SAMPLE_MM = 1.5177          # the caliper thickness of the bundled COC example
SAMPLE_N = 1.527            # its published index near 1 THz


@pytest.fixture(autouse=True)
def webview2_present(monkeypatch):
    """Every test sees a Windows with WebView2, unless it says otherwise. Without it run.main
    takes the browser path with a real message box, which on a machine lacking WebView2
    would stop a test that meant to open a window."""
    from phoeniks.gui import run

    monkeypatch.setattr(run, "webview2_installed", lambda: True)


def measurement(name: str = "coc") -> dict:
    """Both traces of a bundled example, loaded through the Load step's own parser."""
    loaded = main.example(main.ExampleRequest(name=name))
    keys = ("sha256", "time", "signal", "time_unit")
    return {role: {k: preview[k] for k in keys} for role, preview in loaded.items()}


def markup_ids() -> set[str]:
    return set(re.findall(r'id="([^"]+)"', INDEX))


def test_app_js_parses():
    """A script with a syntax error attaches no handlers and fails silently.

    The whole page still renders, every button still highlights on hover, and
    nothing at all happens when one is pressed.
    """
    node = shutil.which("node")
    if node is None:
        pytest.skip("node not installed")
    subprocess.run([node, "--check", str(GUI / "static" / "app.js")], check=True)


def test_element_ids_asked_for_exist():
    """Every id the script reaches for by name is in the markup.

    getElementById on a control that has been renamed returns null, and the next
    line quietly does nothing. This is the guard that replaced the Vue binding check
    when the frontend moved to plain DOM: there is no template compiler to complain,
    so nothing but this notices a rename.
    """
    asked = set(re.findall(r'\$\("([^"]+)"\)', APP_JS))
    asked |= set(re.findall(r'getElementById\("([^"]+)"\)', APP_JS))
    missing = asked - markup_ids()
    assert missing == set(), f"script addresses ids the markup does not define: {sorted(missing)}"


def test_selectors_the_script_uses_exist():
    """Classes and attributes the script queries for are in the markup.

    querySelectorAll over a class that was renamed returns an empty list, which is a
    loop that runs zero times and a page where nothing is wired up.
    """
    classes = set(re.findall(r'querySelector(?:All)?\("\.([\w-]+)"', APP_JS))
    for name in sorted(classes):
        assert f'class="{name}' in INDEX or f' {name}"' in INDEX, \
            f"script queries .{name}, which the markup never uses"

    for step in re.findall(r'data-step="(\w+)"', INDEX):
        assert f'data-panel="{step}"' in INDEX, f"step {step!r} has no panel"
    for panel in re.findall(r'data-panel="(\w+)"', INDEX):
        assert f'data-step="{panel}"' in INDEX, f"panel {panel!r} has no step"


def test_reading_fields_exist_in_markup():
    """Every knob a reading names is a real field the interface can jump to.

    A failed reading is a button whose job is to focus the offending field. If the
    field id is renamed in the markup and not here, the click does nothing at all,
    which is worse than not offering it.
    """
    named = set(re.findall(r'field="([^"]+)"', READINGS_PY))
    assert named, "no reading fields found, has the literal style changed?"
    missing = named - markup_ids()
    assert not missing, f"readings point at fields that do not exist: {sorted(missing)}"


def test_signal_stage_is_fast_and_sane():
    """The first rail step has to be cheap enough to re-run while typing."""
    out = main.signal(main.SignalRequest(**measurement(), thickness_mm=SAMPLE_MM))
    assert out["elapsed_ms"] < 500
    by_id = {r["id"]: r for r in out["readings"]}
    assert by_id["echo.count"]["state"] == "ok"
    assert by_id["echo.count"]["value"] == "2 of up to 5 detected", "the 5 in the check is the number typed into the field"
    assert by_id["echo.separation"]["state"] == "ok"
    json.dumps(out)  # the payload has to survive the trip


def test_payload_carries_the_overlay():
    """The diagnostic overlay is the reason this pane exists, so it must arrive."""
    plot = main.signal(main.SignalRequest(**measurement(), thickness_mm=SAMPLE_MM))["plot"]
    assert plot["search_ps"] is not None
    assert len(plot["echo_times_ps"]) >= 1
    assert plot["rejected"], "the rejected candidate and its reason should be shown"
    assert all(r["reason"] for r in plot["rejected"])
    assert len(plot["time_ps"]) == len(plot["sample"]) == len(plot["reference"])


def test_the_load_step_shows_the_traces_as_read():
    """Each trace on its own axis, in picoseconds, and nothing searched in them yet."""
    plot = main.loaded(main.SignalRequest(**measurement()))["plot"]
    assert set(plot) == {"reference_time_ps", "reference", "sample_time_ps", "sample"}
    assert len(plot["reference_time_ps"]) == len(plot["reference"]) == 4496
    assert plot["sample_time_ps"][0] == pytest.approx(-74.8945, abs=1e-3)


def test_preprocessing_says_what_it_did_and_nothing_more():
    """All readings are always there, green when the grid was kept as measured, and the
    plot carries the traces only, the echo search being the next step's."""
    out = main.preprocess(main.SignalRequest(**measurement()))
    by_id = {r["id"]: r for r in out["readings"]}
    assert set(by_id) == {"preprocess.noise", "preprocess.sampling", "preprocess.grid"}
    assert by_id["preprocess.noise"]["value"] == "f_n = 7.5 THz, the default"
    assert by_id["preprocess.sampling"]["state"] == "ok"
    assert "keep the time step they were measured with" in by_id["preprocess.sampling"]["value"]
    assert by_id["preprocess.grid"]["state"] == "ok"
    assert "already on one common time axis" in by_id["preprocess.grid"]["value"]
    assert set(out["plot"]) == {"time_ps", "reference", "sample"}
    json.dumps(out)


def test_the_spectra_as_loaded_reach_their_own_nyquist_frequency():
    """COC is sampled evenly at 33.3 fs, so it is transformed as it is and reaches 15 THz."""
    plot = main.raw_spectra(main.SignalRequest(**measurement()))["plot"]
    for role in ("reference", "sample"):
        assert plot[role]["interpolated"] is False
        assert plot[role]["nyquist_thz"] == pytest.approx(15.0, rel=1e-4)
        assert plot[role]["freq_thz"][-1] == pytest.approx(15.0, rel=1e-3)
    assert max(v for v in plot["reference"]["db"] if v is not None) == pytest.approx(0.0)
    json.dumps(plot)


def test_the_noise_start_the_screen_offers_is_the_one_a_script_gets():
    """The default f_n, the lowest one and the top come from the library, never from the page.
    The default is the noise start extract() records when a script gives none."""
    import phoeniks
    from phoeniks.io import text
    noise = main.raw_spectra(main.SignalRequest(**measurement()))["plot"]["noise"]
    assert noise["top_thz"] == pytest.approx(15.0, rel=1e-4)
    assert noise["signal_top_thz"] < noise["default_thz"]
    folder = GUI / "sample_data" / "coc"
    result = phoeniks.extract(text.read(folder / "reference.csv").trace(),
                              text.read(folder / "sample.csv").trace(),
                              thickness=SAMPLE_MM * 1e-3)
    assert noise["default_thz"] * 1e12 == pytest.approx(result.windowed.noise_from, rel=1e-12)


def test_uneven_steps_are_splined_onto_the_smallest_one():
    """A trace with uneven steps goes onto its smallest step, which oversamples the rest, and a
    tone inside the band comes out where it was put."""
    from phoeniks.gui import serialize
    rng = np.random.default_rng(0)
    t = np.cumsum(rng.uniform(40e-15, 60e-15, 3000))
    x = np.sin(2 * np.pi * 2e12 * t)
    freq, amplitude, step, uneven = serialize._spectrum(t, x)
    assert uneven
    assert step == pytest.approx(np.min(np.diff(t)))
    assert freq[np.argmax(amplitude)] == pytest.approx(2e12, rel=0.01)


def test_a_lower_frequency_limit_resamples_and_says_so():
    """The COC example is sampled at 33.3 fs, 15 THz. Noise from 5 THz on means a 10 THz grid,
    so it has to filter, resample to 50 fs, and say so, and the echo analysis has to run on
    that grid, not a cached one. What is dropped lies above f_n, noise only, so it is no
    warning."""
    request = main.SignalRequest(**measurement(), noise_from_thz=5.0)
    out = main.preprocess(request)
    by_id = {r["id"]: r for r in out["readings"]}
    assert by_id["preprocess.noise"]["value"] == "f_n = 5 THz, entered"
    sampling = by_id["preprocess.sampling"]
    assert sampling["state"] == "ok"
    assert "low-pass at 10 THz" in sampling["value"] and "50.0 fs" in sampling["value"]
    time_ps = main.signal(request)["plot"]["time_ps"]
    assert time_ps[1] - time_ps[0] == pytest.approx(0.05, rel=1e-3)


def test_the_frequency_limit_is_in_the_result_header():
    """A saved run has to say which limit preprocessing applied and where the noise was read."""
    from phoeniks.io import text
    out = main.extract(main.ExtractRequest(**measurement(), thickness_mm=SAMPLE_MM,
                                           n_min=1.4, n_max=1.7))
    # The default keeps the measured step and reads the noise from the upper half of the
    # spectrum, which ends at 15 THz
    assert "# max_frequency = none\n" in out["csv"]
    header = text.loads(out["csv"], "results.csv").header
    assert float(header["noise_from"].removesuffix(" THz")) == pytest.approx(7.5, rel=1e-5)
    assert header["noise_from_source"] == "default"
    out = main.extract(main.ExtractRequest(**measurement(), thickness_mm=SAMPLE_MM,
                                           n_min=1.4, n_max=1.7, noise_from_thz=7.5))
    assert "# max_frequency = 15.0 THz\n" in out["csv"]
    assert "# noise_from = 7.5 THz\n# noise_from_source = user\n" in out["csv"]


@pytest.mark.parametrize("noise_from_thz", [None, 7.5, 5.0, 2.0])
def test_the_gui_and_a_script_give_the_same_result_file(tmp_path, noise_from_thz):
    """The GUI and phoeniks.extract() with the same settings write the same result file. Only
    the interface line, the time it was written and the names of the input files differ: the
    GUI names an input by its file, a script by what it was given. f_n below 7.5 THz lowers
    the grid of this 15 THz data, which the GUI once did and extract() did not."""
    import zipfile

    import phoeniks
    from phoeniks.config import BandwidthConfig, ExtractionConfig, OptimizeConfig
    from phoeniks.io import text

    gui = main.extract(main.ExtractRequest(**measurement(), thickness_mm=SAMPLE_MM,
                                           n_min=1.4, n_max=1.7,
                                           noise_from_thz=noise_from_thz))["csv"]
    folder = GUI / "sample_data" / "coc"
    noise_start = None if noise_from_thz is None else noise_from_thz * 1e12
    config = ExtractionConfig(bandwidth=BandwidthConfig(noise_start=noise_start),
                              optimize=OptimizeConfig(n_bounds=(1.4, 1.7)))
    result = phoeniks.extract(text.read(folder / "reference.csv").trace(),
                              text.read(folder / "sample.csv").trace(),
                              thickness=SAMPLE_MM * 1e-3, material="COC", config=config)
    with zipfile.ZipFile(phoeniks.save_result(result, tmp_path / "script.zip").path) as archive:
        script = archive.read(next(name for name in archive.namelist()
                                   if "/runs/" in name and name.endswith("COC.csv"))).decode()

    def split(csv):
        lines = csv.splitlines()
        header = {key: value for key, value in text.loads(csv, "results.csv").header.items()
                  if key not in {"interface", "created", "reference_file", "sample_file"}}
        return header, [line for line in lines if not line.startswith("#")]

    gui_header, gui_rows = split(gui)
    script_header, script_rows = split(script)
    assert gui_header == script_header
    assert gui_rows == script_rows


def test_every_gui_stage_takes_the_ambient_medium_from_the_config(monkeypatch):
    """The GUI has no field for the ambient medium, so its stages are handed a config with
    vacuum around the sample. Each answer that depends on the ambient has to move away from
    air's, and n and alpha have to be extract()'s with the same config, bit for bit."""
    import copy
    from dataclasses import replace

    import phoeniks
    from phoeniks.config import AmbientConfig
    from phoeniks.gui import pipeline

    air = pipeline.config_from({"n_min": 1.4, "n_max": 1.7})
    vacuum = replace(air, ambient=AmbientConfig(name="vacuum", n=1.0))
    reference, sample = main._traces(main.SignalRequest(**measurement()))
    d = SAMPLE_MM * 1e-3

    def answers(cfg):
        data = pipeline.signal_stage(reference, sample, cfg)
        return {"echo": data.echoes.d,
                "pulse": pipeline.main_pulse(data, cfg)["n_ambient"],
                "pulse_index": pipeline.pulse_index(data, cfg, d),
                "quasi_space": pipeline.estimate_thickness(copy.deepcopy(data), cfg, "quasi_space")[0],
                "data": pipeline.extraction_stage(copy.deepcopy(data), d, cfg)}

    in_air, in_vacuum = answers(air), answers(vacuum)
    for key in ("echo", "pulse", "pulse_index", "quasi_space"):
        assert in_vacuum[key] != in_air[key], key
    assert in_vacuum["pulse"] == 1.0
    assert np.nanmax(np.abs(in_vacuum["data"].n - in_air["data"].n)) > 1e-4
    script = phoeniks.extract(reference, sample, thickness=d, config=vacuum)
    assert np.array_equal(in_vacuum["data"].n, script.n, equal_nan=True)
    assert np.array_equal(in_vacuum["data"].alpha, script.alpha, equal_nan=True)

    # The local algorithms run in their own processes: what each is handed is checked here
    handed = {}
    monkeypatch.setattr(pipeline, "refine_single", lambda *args, **kwargs: handed.update(kwargs)
                        or phoeniks.types.ThicknessResult(value=d, method="oe", trials=[]))
    pipeline.run_local("oe", in_vacuum["data"], d, 1.5, vacuum)
    assert handed["n_ambient"] == 1.0


def test_a_noise_start_in_the_strong_signal_is_warned_of_alike_by_the_gui_and_a_script(caplog):
    """COC's spectrum falls to half its peak at 1.04 THz. f_n = 0.9 THz is warned of, with the
    library's own words in the GUI's reading and in a script's log, and computed in both: here
    the noise then holds the main pulse, so neither finds a band."""
    import logging

    import phoeniks
    from phoeniks.config import BandwidthConfig, ExtractionConfig

    out = main.preprocess(main.SignalRequest(**measurement(), noise_from_thz=0.9))
    reading = {r["id"]: r for r in out["readings"]}["preprocess.noise"]
    assert reading["state"] == "warn" and reading["field"] == "noise_from_thz"
    assert reading["value"].startswith("f_n = 0.9 THz lies below 1.04 THz")
    reference, sample = main._traces(main.SignalRequest(**measurement()))
    with caplog.at_level(logging.WARNING), pytest.raises(ValueError, match="No usable frequency band"):
        phoeniks.extract(reference, sample, thickness=SAMPLE_MM * 1e-3,
                         config=ExtractionConfig(bandwidth=BandwidthConfig(noise_start=0.9e12)))
    assert reading["value"] in caplog.messages


def test_noise_from_the_top_of_the_spectrum_is_refused():
    """COC holds frequencies up to 15 THz, so noise read from 15 THz on would be no noise."""
    with pytest.raises(main.HTTPException, match="below 15 THz"):
        main.preprocess(main.SignalRequest(**measurement(), noise_from_thz=15.0))


def test_the_echo_step_states_its_rough_estimates():
    """The first echo's delay and height give n, d and alpha, which the screen shows."""
    by_id = {r["id"]: r for r in main.signal(main.SignalRequest(**measurement()))["readings"]}
    assert "n = 1.5" in by_id["echo.index"]["value"]
    assert "d = 1.5" in by_id["echo.estimate"]["value"]
    assert "cm⁻¹ at 0.5 THz" in by_id["echo.estimate"]["value"]


def test_entering_the_thickness_step_runs_no_method():
    """Only compute asks the spectrum. Before that there is no spectrum reading at all, and a
    value it gave before comes back without the method running again."""
    request = dict(**measurement(), entered_mm=SAMPLE_MM, thickness_source="typed")
    out = main.thickness(main.SignalRequest(**request, compute_spectrum=False))
    assert out["spectrum_um"] is None
    ids = [r["id"] for r in out["readings"]]
    assert "thickness.spectrum" not in ids
    assert "thickness.spread" in ids, "entered against the echo estimate is still compared"
    again = main.thickness(main.SignalRequest(**request, compute_spectrum=False,
                                              spectrum_mm=1.5185))
    assert again["spectrum_um"] == pytest.approx(1518.5)
    assert "thickness.spectrum" in [r["id"] for r in again["readings"]]


def test_index_outside_bounds_is_caught_before_the_expensive_stage():
    """Entering the extraction catches the (n-1)d trap, and it names the bounds field.

    This is the point of checking on entry. Bounds that exclude the true
    index would otherwise only show up after a full extraction.
    """
    request = main.SignalRequest(**measurement(), thickness_mm=SAMPLE_MM,
                                 n_min=SAMPLE_N + 0.1, n_max=SAMPLE_N + 0.4)
    reading = next(r for r in main.bounds(request)["readings"] if r["id"] == "extract.bounds")
    assert reading["state"] == "bad"
    assert reading["field"] == "n_min"
    # The echo step itself states the index and judges nothing: inside its own search range
    # by construction, and the bounds belong to the extraction step.
    echo = next(r for r in main.signal(request)["readings"] if r["id"] == "echo.index")
    assert echo["state"] == "ok" and "bounds" not in echo["value"]


def test_wrong_thickness_is_caught():
    """The thickness step owns this, comparing every estimate at once.

    It used to be a pairing in step one, entered against echo timing. Two readings
    saying overlapping things is how people learn to skip both, so the comparison
    lives in one place and shows all the estimates side by side.
    """
    out = main.thickness(main.SignalRequest(**measurement(), thickness_mm=SAMPLE_MM * 1.3))
    reading = next(r for r in out["readings"] if r["id"] == "thickness.spread")
    assert reading["state"] == "bad"
    assert reading["field"] == "thickness_mm"


def test_the_lowest_frequency_reaches_the_thickness_step():
    """The lowest frequency changes the band the etalon peak is searched in.

    A regression test. The lowest frequency was declared on the extraction request only, so the
    thickness step ran over a different band than the extraction did. Nothing failed,
    the physics just quietly changed.
    """
    raised = main.thickness(main.SignalRequest(**measurement("peek"), thickness_mm=2.538,
                                               freq_min_thz=0.5))
    assert raised["spectrum_um"] == pytest.approx(2479, abs=5)

    without = main.thickness(main.SignalRequest(**measurement("peek"), thickness_mm=2.538,
                                                freq_min_thz=None))
    assert without["spectrum_um"] == pytest.approx(2554, abs=5)


def test_the_echo_timing_seeds_the_tree():
    """The echo analysis's thickness is a seed of its own, and the index qs_scheller is
    started with is taken at it: on COC 1 + c dt / d gives back the echo-derived index."""
    out = main.thickness(main.SignalRequest(**measurement("coc"), thickness_source="echo"))
    # Echo timed by its template, within a few micrometers of the 1517.7 the thickness
    # algorithms agree on
    assert out["echo_um"] == pytest.approx(1519, abs=5)
    assert out["pulse_index"] == pytest.approx(1.529, abs=0.005)


def test_a_missing_peak_is_a_reading_and_not_a_crash():
    # With the lowest frequency at 1 THz, quasi-space finds no peak it accepts on this sample.
    out = main.thickness(main.SignalRequest(**measurement("peek"), thickness_mm=2.538,
                                            freq_min_thz=1.0))
    reading = next(r for r in out["readings"] if r["id"] == "thickness.spectrum")
    assert reading["state"] == "warn"
    assert "no Fabry-Pérot peak" in reading["value"]
    json.dumps(out)  # nan must never reach the browser as a bare literal


def test_optical_estimates_agreeing_against_a_caliper_is_visible():
    """The reading exists for this case, so it is worth pinning with a real one.

    On the bundled PE-300 trace the two optical estimates agree with each other to
    well under a micrometer and sit 3.5 % from the typed caliper value. Which one is
    right is not a threshold's business, but that they disagree is worth saying.
    """
    out = main.thickness(main.SignalRequest(**measurement("pe300"), thickness_mm=3.066))
    reading = next(r for r in out["readings"] if r["id"] == "thickness.spread")
    assert reading["state"] == "warn"
    assert out["spectrum_um"] == pytest.approx(2959, abs=5)


def test_extraction_reaches_the_published_index():
    """End to end, against a value the library's own fixture is known to give."""
    out = main.extract(main.ExtractRequest(**measurement(), thickness_mm=SAMPLE_MM,
                                           n_min=1.4, n_max=1.7))
    plot = out["plot"]
    n = [v for v in plot["n"] if v is not None]
    assert abs(sorted(n)[len(n) // 2] - SAMPLE_N) < 0.01
    by_id = {r["id"]: r for r in out["readings"]}
    assert by_id["optimize.rail"]["state"] == "ok"
    json.dumps(out)


def window_readings(**knobs) -> dict:
    out = main.signal(main.SignalRequest(**measurement(), thickness_mm=SAMPLE_MM, **knobs))
    return {r["id"]: r for r in out["window_readings"]}


def test_the_suggested_window_does_not_cry_wolf():
    """Every window reading is quiet on the window the echo analysis proposes.

    This one is a regression test. The first version compared the window edge to
    the main pulse extent exactly, and the suggestion overshoots its own ideal edge
    by a fraction of a sample because it lands on the time grid. A reading that
    fires on the default teaches the reader to ignore all of them.
    """
    for reading in window_readings().values():
        assert reading["state"] in ("ok", "unknown"), reading


def test_an_edge_inside_the_main_pulse_is_caught():
    by_id = window_readings(window_start_ps=-22.0, window_end_ps=12.8)
    assert by_id["window.main_pulse"]["state"] == "bad"
    assert by_id["window.main_pulse"]["field"] == "window_start_ps"


def test_an_echo_left_out_entirely_is_named_and_one_in_the_roll_off_is_caught():
    """COC's echoes sit at -5.76 and 9.68 ps. Ending the window at -5 ps leaves the second out
    entirely, which the model then leaves out too: named, without a verdict. Ending it at -8 ps
    puts the first in the roll-off, only partly in the data: a warning."""
    by_id = window_readings(window_start_ps=-23.3, window_end_ps=-5.0)
    assert by_id["window.echoes"]["state"] == "unknown"
    assert by_id["window.echoes"]["value"] == "1 of 2 echoes in the window"
    by_id = window_readings(window_start_ps=-23.3, window_end_ps=-8.0)
    assert by_id["window.echoes"]["state"] == "warn"
    assert "in the roll-off" in by_id["window.echoes"]["value"]


def test_the_rolloff_margin_pre_empts_the_library_error():
    """The reading has to fire while dragging, not as a stack trace afterwards.

    phoeniks raises when the reference window would start before the time axis.
    That is correct for a library and useless on a screen, so the reading measures
    the same margin and reports it before anything is windowed.
    """
    by_id = window_readings(window_start_ps=-70.0, window_end_ps=12.8)
    assert by_id["window.rolloff"]["state"] == "bad"
    assert by_id["window.rolloff"]["field"] == "t_rolloff_ps"

    with pytest.raises(Exception) as raised:
        main.extract(main.ExtractRequest(**measurement(), thickness_mm=SAMPLE_MM,
                                         window_start_ps=-70.0, window_end_ps=12.8))
    assert raised.value.status_code == 422
    assert "before time axis" in raised.value.detail


def test_an_override_keeps_the_suggestion_visible():
    """Both windows reach the plot, so a moved edge stays distinguishable."""
    plot = main.signal(main.SignalRequest(**measurement(), thickness_mm=SAMPLE_MM,
                                          window_start_ps=-22.5,
                                          window_end_ps=11.0))["plot"]
    assert plot["window_ps"] == [-22.5, 11.0]
    assert plot["suggested_ps"] != plot["window_ps"]

    untouched = main.signal(main.SignalRequest(**measurement(), thickness_mm=SAMPLE_MM))["plot"]
    assert untouched["window_ps"] == untouched["suggested_ps"]


def test_javascript_runs_against_the_real_payloads(tmp_path):
    """Load the script in node and drive it with what the server actually sends.

    Parsing is not running. This is the guard that notices when a payload key is
    renamed on the Python side and the plot code quietly draws nothing.
    """
    node = shutil.which("node")
    if node is None:
        pytest.skip("node not installed")
    payloads = {
        "loaded": main.loaded(main.SignalRequest(**measurement())),
        "preprocess": main.preprocess(main.SignalRequest(**measurement())),
        "raw_spectra": main.raw_spectra(main.SignalRequest(**measurement())),
        "signal": main.signal(main.SignalRequest(**measurement(), thickness_mm=SAMPLE_MM)),
        "extraction": main.extract(main.ExtractRequest(**measurement(), thickness_mm=SAMPLE_MM,
                                                       n_min=1.4, n_max=1.7)),
    }
    path = tmp_path / "payloads.json"
    path.write_text(json.dumps(payloads), encoding="utf-8")
    done = subprocess.run([node, str(HERE / "js_smoke.js"), str(path)],
                          capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0, done.stdout + done.stderr


def wait_for_job(job_id: str, timeout_s: float = 90.0) -> dict:
    """Poll a job to completion, the way the screen does."""
    deadline = time.perf_counter() + timeout_s
    while time.perf_counter() < deadline:
        job = main.job_status(job_id)
        if job["status"] != "running":
            return job
        time.sleep(0.05)
    raise AssertionError("the job never finished")


def test_both_transports_give_the_same_answer():
    """The job and the request are the same function, so they must agree exactly.

    This is the test that keeps the two paths from drifting. The screen uses the job,
    a script uses the request, and neither should be the special one.
    """
    request = main.ExtractRequest(**measurement(), thickness_mm=SAMPLE_MM, n_min=1.4, n_max=1.7)
    in_request = main.extract(request)

    job = wait_for_job(main.submit_job(request)["id"])
    assert job["status"] == "done", job
    assert job["result"]["plot"]["n"] == in_request["plot"]["n"]
    assert ([r["value"] for r in job["result"]["readings"]]
            == [r["value"] for r in in_request["readings"]])


def test_a_job_reports_the_stages_it_passed():
    """Progress is a named stage, not a fraction invented from a loop."""
    request = main.ExtractRequest(**measurement(), thickness_mm=SAMPLE_MM, n_min=1.4, n_max=1.7)
    job = wait_for_job(main.submit_job(request)["id"])
    assert job["done"] == job["total"] == len(work.STAGES)
    assert any("optimizing n and k" in line for line in job["log"])
    assert any("finished in" in line for line in job["log"])


def test_a_job_streams_every_frequency_it_solves():
    """The live plot is the optimizer's own report: every frequency once, the count reaching
    the total, and n and alpha the same as in the finished result."""
    request = main.ExtractRequest(**measurement(), thickness_mm=SAMPLE_MM, n_min=1.4, n_max=1.7)
    job = wait_for_job(main.submit_job(request)["id"])
    partial, latest = job["partial"], job["latest"]
    assert latest["frequencies_done"] == latest["frequencies"] == len(partial["n"])
    lo, hi = latest["band_thz"]
    assert lo <= min(partial["freq_thz"]) and max(partial["freq_thz"]) <= hi, \
        "the band sent ahead must hold every frequency, so the axis can stand still"
    assert len(set(partial["freq_thz"])) == len(partial["freq_thz"]), "each frequency once"
    # The plot payload rounds to six significant digits, so the two are compared in frequency
    # order rather than looked up by an exact frequency.
    final = job["result"]["plot"]
    kept = [i for i, n in enumerate(final["n"]) if n is not None]
    order = np.argsort(partial["freq_thz"])
    assert len(order) == len(kept)
    for i, j in zip(order, kept, strict=True):
        assert partial["freq_thz"][i] == pytest.approx(final["freq_thz"][j], abs=1e-4)
        assert partial["n"][i] == pytest.approx(final["n"][j], rel=1e-5)
        assert partial["alpha"][i] == pytest.approx(final["alpha"][j], rel=1e-4, abs=1e-4)
    # The log keeps its named stages only, not a line per batch of frequencies
    assert sum("optimizing" in line for line in job["log"]) == 1


def test_entering_the_extraction_step_sends_the_band_the_fit_covers():
    """The empty plot is drawn over the band before the fit, so its axis must be the run's."""
    request = main.ExtractRequest(**measurement(), thickness_mm=SAMPLE_MM, n_min=1.4, n_max=1.7)
    ahead = main.bounds(main.SignalRequest(**measurement(), n_min=1.4, n_max=1.7))["band_thz"]
    job = wait_for_job(main.submit_job(request)["id"])
    assert ahead == job["latest"]["band_thz"]


def test_an_optimizer_that_returns_nan_breaks_neither_the_live_plot_nor_the_result(
        monkeypatch):
    """Where the optimizer gives NaN, the live points, the plot and the readings carry a gap
    and the file says nan. Nothing reaches the browser as a NaN, which the server refuses."""
    import phoeniks.extraction.optimization as optimization
    real = optimization._gauss_newton
    calls = [0]

    # Every 47th frequency: a prime, so the gaps land on every row of the file's thinned grid
    def sometimes_nan(*args, **kwargs):
        calls[0] += 1
        n, k, stop = real(*args, **kwargs)
        return n, k, "the iteration limit" if calls[0] % 47 == 0 else stop
    monkeypatch.setattr(optimization, "_gauss_newton", sometimes_nan)

    request = main.ExtractRequest(**measurement(), thickness_mm=SAMPLE_MM, n_min=1.4, n_max=1.7)
    messages = []
    result = work.extract({"traces": main._traces(request), "params": request.model_dump()},
                          lambda *message, **extra: messages.append((message, extra)))
    streamed = [extra.get("extend") for _, extra in messages if extra.get("extend")]
    json.dumps(streamed, allow_nan=False)
    assert any(None in batch["n"] for batch in streamed), "a NaN must arrive as a gap"
    result.pop("kept")  # stays on the server, as the job runner takes it off
    json.dumps(result, allow_nan=False)
    plot = result["plot"]
    lo, hi = plot["band_thz"]
    in_band = [n for f, n in zip(plot["freq_thz"], plot["n"], strict=True) if lo < f < hi]
    assert in_band.count(None) >= len(in_band) // 60, "the NaN frequencies must be gaps in band"
    assert "nan" in result["csv"].lower()
    converged = next(r for r in result["readings"] if r["id"] == "optimize.converged")
    assert converged["state"] == "warn" and "left as gaps" in converged["value"]


def test_what_phoeniks_warns_of_reaches_the_log(monkeypatch, tmp_path):
    """A warning the library keeps for the result goes into the job's log, which the screen
    shows and the save step writes as log.txt."""
    import phoeniks.extraction.optimization as optimization
    from phoeniks._warn import warn
    real = optimization._gauss_newton
    warned = []

    def warning_once(*args, **kwargs):
        if not warned:
            warned.append(True)
            warn(optimization.logger, "a warning for the test")
        return real(*args, **kwargs)
    monkeypatch.setattr(optimization, "_gauss_newton", warning_once)
    request = main.ExtractRequest(**measurement(), thickness_mm=SAMPLE_MM, n_min=1.4, n_max=1.7)
    notes = []
    result = work.extract({"traces": main._traces(request), "params": request.model_dump()},
                          lambda done, total, note, **extra: notes.append(note))
    kept = result["kept"]["data"].warnings
    assert len(kept) == 1 and kept[0].endswith("a warning for the test")
    assert f"phoeniks warns: {kept[0]}" in notes


def test_a_result_the_gui_wrote_is_derived_again_from_its_header(tmp_path):
    """The header and the two raw files re-derive every number, as phoeniks's own tests do for a
    file written from Python (tests/replay.py)."""
    from tests.replay import assert_rederived
    request = main.ExtractRequest(**measurement(), thickness_mm=SAMPLE_MM, n_min=1.4, n_max=1.7)
    job = wait_for_job(main.submit_job(request)["id"])
    result = tmp_path / "COC.csv"
    result.write_text(main.result_file(main.ResultFileRequest(job=job["id"]))["csv"], encoding="utf-8")
    example = GUI / "sample_data" / "coc"
    assert_rederived(result, tmp_path, files={role: example / f"{role}.csv"
                                              for role in ("reference", "sample")})


def test_the_gui_and_the_library_save_the_same_session(tmp_path):
    """One measurement with the same settings, saved by the GUI and by a script with
    phoeniks.extract() and save_result(): the same raw/ bytes under the same names, the same
    result file apart from who wrote it and when, and every warning phoeniks gave in both logs."""
    from phoeniks import extract, save_result
    from phoeniks.config import ExtractionConfig, OptimizeConfig
    from phoeniks.io.text import read
    job = finished_job()
    (tmp_path / "gui").mkdir()
    # The log the screen shows, which the page sends with the save
    screen_log = "\n".join(main.job_status(job)["log"])
    main.save(main.SaveRequest(job=job, folder=str(tmp_path / "gui"), name="COC", log=screen_log))
    gui = zipped(tmp_path / "gui" / "COC.zip")

    example = GUI / "sample_data" / "coc"
    # Under the names the GUI loads the example with, as a person's own files keep theirs
    files = {}
    for role in ("reference", "sample"):
        named = tmp_path / f"coc_{role}.csv"
        named.write_bytes((example / f"{role}.csv").read_bytes())
        files[role] = read(named)
    result = extract(files["reference"].trace(), files["sample"].trace(), thickness=SAMPLE_MM * 1e-3,
                     material="COC", config=ExtractionConfig(optimize=OptimizeConfig(n_bounds=(1.4, 1.7))))
    save_result(result, tmp_path / "script" / "COC.zip")
    library = zipped(tmp_path / "script" / "COC.zip")

    def raw(held):
        return {n: b for n, b in held.items() if "/raw/" in n}
    assert raw(gui) == raw(library) and len(raw(gui)) == 2
    gui_file, library_file = (held["COC/runs/run-001/COC.csv"].decode() for held in (gui, library))
    assert without(gui_file, "created", "interface") == without(library_file, "created", "interface")
    assert "# interface = GUI\n" in gui_file and "# interface = Python\n" in library_file
    gui_log = gui["COC/runs/run-001/log.txt"].decode()
    for warning in result.warnings:
        assert warning in gui_log
    assert "phoeniks warns" in gui_log or not result.warnings


def test_the_save_step_writes_the_chosen_columns_on_the_chosen_grid():
    """The finished job keeps its result on the server, so the file can be written with the
    columns and the grid chosen in the save step. Only the newest job keeps one."""
    from phoeniks.io import text
    request = main.ExtractRequest(**measurement(), thickness_mm=SAMPLE_MM, n_min=1.4, n_max=1.7)
    first = wait_for_job(main.submit_job(request)["id"])
    assert "kept" not in first["result"], "what stays on the server must not reach the page"
    grid = first["result"]["grid"]
    assert grid["step"] > 1 and grid["adapted_rows"] < grid["full_rows"]

    default = text.loads(main.result_file(main.ResultFileRequest(job=first["id"]))["csv"],
                         "results.csv")
    assert [c.name for c in default.columns] == ["frequency", "n", "alpha"]
    assert len(default.columns[0].values) == grid["adapted_rows"]

    full = text.loads(main.result_file(main.ResultFileRequest(
        job=first["id"], columns=["k", "alpha"], full_grid=True))["csv"], "results.csv")
    assert [c.name for c in full.columns] == ["frequency", "n", "alpha", "k"]
    assert len(full.columns[0].values) == grid["full_rows"]

    # A name changed after the run heads the file without running again
    renamed = text.loads(main.result_file(main.ResultFileRequest(
        job=first["id"], material="Topas 6017"))["csv"], "results.csv")
    assert renamed.header["material"] == renamed.header["sample_layer1_material"] == "Topas 6017"

    second = wait_for_job(main.submit_job(request)["id"])
    with pytest.raises(main.HTTPException) as refused:
        main.result_file(main.ResultFileRequest(job=first["id"]))
    assert refused.value.status_code == 409
    assert main.result_file(main.ResultFileRequest(job=second["id"]))["csv"]


def test_the_thickness_tree_refines_the_seed_and_takes_the_median():
    """Quasi-space on entering the step, the chosen local algorithms from that seed in a job,
    each answer arriving as it lands, the median of those that returned one in force, and the
    chain named in the result file."""
    from phoeniks.io import text
    entry = main.thickness(main.SignalRequest(**measurement(), thickness_source="spectrum"))
    seed_mm = entry["spectrum_um"] / 1e3
    assert entry["pulse_index"] == pytest.approx(1.527, abs=0.01), "1 + c dt / d at the seed"

    request = main.SignalRequest(**measurement(), thickness_source="spectrum",
                                 spectrum_mm=seed_mm, thickness_algorithms=["tv_dorney", "oe"])
    job = wait_for_job(main.submit_thickness_job(request)["id"])
    assert job["status"] == "done", job
    out = job["result"]
    assert [v["name"] for v in out["values"]] == ["oe", "tv_dorney"], "the screen's order"
    found = [v["d_m"] for v in out["values"] if v["d_m"] is not None]
    assert found and out["median_m"] == pytest.approx(float(np.median(found)))
    assert abs(out["median_m"] / (seed_mm * 1e-3) - 1) < 0.01
    assert out["n_guess_origin"] == "pulse delay"
    assert out["chain"].endswith("seeded by quasi_space")
    live = sorted(job["latest"]["values"], key=lambda v: v["name"])
    assert live == out["values"], "each answer arrives as it lands"
    assert all(v["trials"] for v in out["values"]), "every algorithm shows the path it took"

    extract = main.ExtractRequest(**measurement(), thickness_mm=out["median_m"] * 1e3,
                                  thickness_origin="spectrum", thickness_chain=out["chain"],
                                  n_min=1.4, n_max=1.7)
    header = text.loads(main.extract(extract)["csv"], "results.csv").header
    assert header["sample_layer1_thickness_method"] == out["chain"]


def test_quasi_space_votes_in_the_median_of_an_entered_seed():
    """The paper's chain: the caliper value seeds, quasi-space joins the median as a vote."""
    entry = main.thickness(main.SignalRequest(**measurement(), thickness_source="spectrum"))
    qs_mm = entry["spectrum_um"] / 1e3
    request = main.SignalRequest(**measurement(), thickness_source="typed", entered_mm=1.52,
                                 spectrum_mm=qs_mm, thickness_algorithms=["oe"],
                                 quasi_space_in_median=True)
    job = wait_for_job(main.submit_thickness_job(request)["id"])
    assert job["status"] == "done", job
    out = job["result"]
    assert [v["name"] for v in out["values"]] == ["quasi_space", "oe"], "the vote comes first"
    assert out["values"][0]["d_m"] == pytest.approx(qs_mm * 1e-3)
    found = [v["d_m"] for v in out["values"] if v["d_m"] is not None]
    assert out["median_m"] == pytest.approx(float(np.median(found)))
    assert out["chain"] == "median of quasi_space, oe, seeded by entered value"

    # Quasi-space alone in the median: its value, no seed named, no local algorithm run
    alone = main.SignalRequest(**measurement(), thickness_source="typed", entered_mm=1.52,
                               spectrum_mm=qs_mm, thickness_algorithms=[],
                               quasi_space_in_median=True)
    job = wait_for_job(main.submit_thickness_job(alone)["id"])
    assert job["status"] == "done", job
    assert job["result"]["median_m"] == pytest.approx(qs_mm * 1e-3)
    assert job["result"]["chain"] == "quasi_space"


def test_an_entered_thickness_is_compared_only_while_it_is_the_seed():
    """Quasi-space chosen, an entered value left in its field takes no part in the checks."""
    def spread(source):
        out = main.thickness(main.SignalRequest(**measurement(), thickness_source=source,
                                                entered_mm=2.0))
        return next((r for r in out["readings"] if r["id"] == "thickness.spread"), None)
    assert "entered" not in spread("spectrum")["value"]
    assert "entered" in spread("typed")["value"]


def test_a_live_point_never_carries_nan():
    assert work.point(1e12, float("nan"), float("inf"))[1:] == (None, None)
    freq, n, alpha = work.point(1e12, 1.5, 0.01)
    assert (freq, n) == (1.0, 1.5) and alpha == pytest.approx(0.01 * 2 * 2 * np.pi * 1e12 * 0.01
                                                             / c)


def test_cancelling_terminates_the_work():
    """Cancel has to stop CPU-bound work, which means terminating its process."""
    request = main.ExtractRequest(**measurement(), thickness_mm=SAMPLE_MM, n_min=1.4, n_max=1.7)
    job_id = main.submit_job(request)["id"]
    canceled = main.cancel_job(job_id)
    assert canceled["status"] == "canceled"
    assert any("canceled" in line for line in canceled["log"])

    # Cancelling one job must not stop the next from running.
    assert wait_for_job(main.submit_job(request)["id"])["status"] == "done"


def pool_that_waits(_payload, report):
    """Work that owns a pool, as a thickness run does, and names the pool's worker."""
    import multiprocessing as mp
    from concurrent.futures import ProcessPoolExecutor

    pool = ProcessPoolExecutor(max_workers=1, mp_context=mp.get_context("spawn"))
    report(0, 1, note=str(pool.submit(os.getpid).result()))
    pool.submit(time.sleep, 600).result()
    return {}


def running(pid: int) -> bool:
    """Whether a process exists, without signaling it: os.kill(pid, 0) ends it on Windows."""
    if sys.platform == "win32":
        done = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH", "/FO", "CSV"],
                              capture_output=True, text=True, encoding="utf-8",
                              errors="replace")
        return f'"{pid}"' in done.stdout
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


@pytest.mark.parametrize("how", ["cancel", "shutdown"])
def test_a_stopped_job_takes_its_pool_down(how):
    """Stopping a job, or closing the program, ends the pool the job started as well.

    On Windows terminate is a hard kill that runs no handler, and the pool of a stopped
    thickness run outlived the program until the runner ended the whole process tree.
    """
    runner = jobs.JobRunner()
    try:
        job = runner.submit("thickness", pool_that_waits, {})
        deadline = time.perf_counter() + 60
        while not job.note and job.status == "running" and time.perf_counter() < deadline:
            time.sleep(0.05)
        assert job.note, (job.status, job.error)
        pool_pid = int(job.note)
        assert running(pool_pid)
        if how == "cancel":
            assert runner.cancel(job.id).status == "canceled"
        else:
            runner.shutdown()
        deadline = time.perf_counter() + 15
        while running(pool_pid) and time.perf_counter() < deadline:
            time.sleep(0.2)
        assert not running(pool_pid), "the pool worker outlived its job"
        if how == "cancel":
            time.sleep(0.5)  # the reader thread notices the process gone
            assert job.status == "canceled", job.error
    finally:
        runner.shutdown()


def test_the_build_stamp_is_the_library_provenance():
    """The masthead and the first log line state what the output files state."""
    from phoeniks.utils.provenance import provenance
    assert f"phoeniks {main.build()['build']}" == provenance()["summary"]
    assert 'id="build"' in INDEX


def spare_of(runner, timeout_s: float = 60.0):
    """The runner's ready spare, once it has started."""
    deadline = time.perf_counter() + timeout_s
    while time.perf_counter() < deadline:
        if runner._spare is not None:
            return runner._spare[0]
        time.sleep(0.05)
    raise AssertionError("no spare was started")


def test_a_spare_worker_takes_the_next_job_and_is_replaced():
    """A worker started ahead, with the imports done, takes the next job, gives the same
    answer as the request, and the runner starts the next spare. Stop and shutdown still
    terminate what they should."""
    from phoeniks.gui import jobs, work

    request = main.ExtractRequest(**measurement(), thickness_mm=SAMPLE_MM, n_min=1.4, n_max=1.7)
    payload = {"traces": main._traces(request), "params": request.model_dump()}
    runner = jobs.JobRunner(warm=("phoeniks.gui.work",))
    try:
        runner.warm_up()
        spare = spare_of(runner)
        job = runner.submit("extraction", work.extract, payload)
        assert runner._processes[job.id] is spare, "the job ran in the spare"
        deadline = time.perf_counter() + 90
        while job.status == "running" and time.perf_counter() < deadline:
            time.sleep(0.05)
        assert job.status == "done", job.error
        assert job.result["plot"]["n"] == main.extract(request)["plot"]["n"]

        following = spare_of(runner)
        assert following is not spare, "a new spare replaces the one taken"
        stopped = runner.submit("extraction", work.extract, payload)
        assert runner._processes[stopped.id] is following
        assert runner.cancel(stopped.id).status == "canceled"
        last = spare_of(runner)
    finally:
        runner.shutdown()
    last.join(timeout=10)
    assert not last.is_alive(), "shutdown takes the idle spare down"


def test_no_animation_is_named_after_a_keyword_of_the_shorthand():
    """A keyframes name that is also a value of the animation shorthand, such as running or
    infinite, is read as that value, and the rule names no animation at all. The pulse of
    the running boxes was silently off that way."""
    keywords = {"none", "running", "paused", "infinite", "normal", "reverse", "alternate",
                "alternate-reverse", "forwards", "backwards", "both", "linear", "ease",
                "ease-in", "ease-out", "ease-in-out", "step-start", "step-end", "initial",
                "inherit", "unset", "revert", "auto"}
    css = (GUI / "static" / "style.css").read_text(encoding="utf-8")
    names = set(re.findall(r"@keyframes\s+([\w-]+)", css))
    assert names, "the stylesheet has keyframes"
    assert not names & keywords, names & keywords


def test_a_program_with_an_idle_spare_still_exits():
    """An idle spare is not a daemon, so multiprocessing waits for it at exit unless the
    runner ends it first. That has to hold without anyone calling shutdown, as in a script
    or this test run, which hung at exit when the order of the exit handlers was wrong."""
    script = ("import sys, time\n"
              "from phoeniks.gui import jobs\n"
              "runner = jobs.JobRunner(warm=('phoeniks.gui.work',))\n"
              "runner.warm_up()\n"
              "while runner._spare is None:\n"
              "    time.sleep(0.05)\n"
              # Long enough that the spare has its imports and waits for work
              "time.sleep(3)\n")
    finished = subprocess.run([sys.executable, "-c", script], timeout=30, capture_output=True)
    assert finished.returncode == 0, finished.stderr.decode()[-2000:]


def test_a_program_that_stopped_a_job_at_once_still_exits():
    """A job stopped before the spare had read all of it left the thread that hands it over
    waiting, and multiprocessing waited for that thread at exit."""
    script = ("import sys, time\n"
              "import numpy as np\n"
              "from phoeniks.gui import jobs, work\n"
              "runner = jobs.JobRunner(warm=('phoeniks.gui.work',))\n"
              "runner.warm_up()\n"
              "while runner._spare is None:\n"
              "    time.sleep(0.05)\n"
              "time.sleep(3)\n"
              # More than a pipe holds, so the spare reads it in pieces
              "job = runner.submit('extraction', work.extract, {'traces': [np.zeros(200_000)]})\n"
              "runner.cancel(job.id)\n")
    finished = subprocess.run([sys.executable, "-c", script], timeout=30, capture_output=True)
    assert finished.returncode == 0, finished.stderr.decode()[-2000:]


@pytest.mark.skipif(sys.platform == "win32", reason="holds up the start used on macOS and Linux")
def test_a_program_that_ends_while_a_spare_is_starting_still_exits():
    """Taking a job starts the next spare. A program that ended in the middle of that start
    waited forever for a spare that waited for the rest of its start data. The start is held up
    here right after the spare's process exists, which a busy machine does now and then."""
    script = ("import threading, time\n"
              "import multiprocessing.util as util\n"
              "from phoeniks.gui import jobs\n"
              "spawn, spawned = util.spawnv_passfds, threading.Event()\n"
              "def held_up(path, args, passfds):\n"
              "    pid = spawn(path, args, passfds)\n"
              # Python's resource tracker starts the same way, before the spare
              "    if '--multiprocessing-fork' in args:\n"
              "        spawned.set()\n"
              "        time.sleep(1)\n"
              "    return pid\n"
              "util.spawnv_passfds = held_up\n"
              "jobs.JobRunner(warm=('phoeniks.gui.work',)).warm_up()\n"
              "assert spawned.wait(20)\n")
    finished = subprocess.run([sys.executable, "-c", script], timeout=30, capture_output=True)
    assert finished.returncode == 0, finished.stderr.decode()[-2000:]


def test_an_unknown_job_is_a_404():
    with pytest.raises(Exception) as raised:
        main.job_status("nosuchjob")
    assert raised.value.status_code == 404


def test_the_log_carries_no_absolute_paths():
    """A log written to be pasted into a message must not carry someone's home.

    The worker rewrites paths before the text crosses back, so the sensitive form
    never exists on this side at all.
    """
    assert jobs.scrub(f"File \"{Path.home()}/secret/thing.py\", line 3") == \
        'File "~/secret/thing.py", line 3'
    request = main.ExtractRequest(**measurement(), thickness_mm=SAMPLE_MM, n_min=1.4, n_max=1.7)
    job = wait_for_job(main.submit_job(request)["id"])
    assert not any(str(Path.home()) in line for line in job["log"])


def wait_for(url: str, timeout_s: float = 30.0) -> bool:
    deadline = time.perf_counter() + timeout_s
    while time.perf_counter() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1):
                return True
        except Exception:
            time.sleep(0.2)  # not up yet is the normal case here
    return False


def test_the_shell_serves_and_leaves_nothing_behind():
    """`phoeniks-gui --no-window` is a whole program, and it has to stop like one.

    The part worth testing is the ending. A daemon child is only cleaned up when the
    interpreter exits normally, so before the signal handler existed a SIGTERM left
    the worker process running with the server already gone.
    """
    from phoeniks.gui import run

    port = run.free_port()
    shell = subprocess.Popen([sys.executable, "-m", "phoeniks.gui",
                              "--no-window", "--port", str(port)],
                             cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True, encoding="utf-8")
    try:
        assert wait_for(f"http://127.0.0.1:{port}/api/build"), "the shell never started serving"
        shell.terminate()
        shell.wait(timeout=20)
        assert not wait_for(f"http://127.0.0.1:{port}/api/build", timeout_s=3), "still serving"
        # On Windows terminate ends the shell outright, and its idle worker only learns of it
        # from its pipe closing, once its imports are done. So the children get some seconds.
        deadline = time.perf_counter() + 15
        while child_pids(shell.pid) and time.perf_counter() < deadline:
            time.sleep(0.5)
        assert not child_pids(shell.pid), "the worker process outlived the server"
    finally:
        if shell.poll() is None:
            shell.kill()


def child_pids(pid: int) -> list[str]:
    """Children of a process, with what the system has, so the test needs no extra
    dependency: pgrep on macOS and Linux, PowerShell on Windows."""
    if sys.platform == "win32":
        ask = ["powershell", "-NoProfile", "-Command",
               f"(Get-CimInstance Win32_Process -Filter 'ParentProcessId={pid}').ProcessId"]
    else:
        ask = ["pgrep", "-P", str(pid)]
    done = subprocess.run(ask, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return [line.strip() for line in done.stdout.splitlines() if line.strip()]


def test_a_missing_window_toolkit_is_reported_differently_once_frozen(monkeypatch, capsys):
    """The same missing import means two different things, so it says two things.

    From a checkout it is a dependency nobody installed yet, and the same pages open in the
    browser instead. In a packaged build the toolkit was supposed to be inside the
    executable, so a missing one is a broken package and worth a non-zero exit.

    Driven through sys.modules rather than a subprocess: with pywebview installed,
    taking the real window path in a test would open a window on someone's screen.
    """
    import threading
    import webbrowser

    from phoeniks.gui import resources, run

    monkeypatch.setitem(sys.modules, "webview", None)  # makes "import webview" raise
    opened = []
    monkeypatch.setattr(webbrowser, "open", opened.append)
    stopped = threading.Event()
    stopped.set()  # as if Ctrl+C came right away, so the serving loop returns
    monkeypatch.setattr(run, "stop_on_signal", lambda: stopped)

    port = run.free_port()
    monkeypatch.setattr(sys, "argv", ["run.py", "--port", str(port)])
    run.main()
    said = capsys.readouterr().out
    assert "pywebview is not installed" in said
    assert opened == [f"http://127.0.0.1:{port}"], "the browser takes over from the window"

    # A build that brings its window toolkit, as the Windows and macOS ones do. The Linux one
    # brings none and runs in the browser, see the test of the portable program on Linux.
    pretend_platform(monkeypatch, "darwin")
    monkeypatch.setattr(resources, "is_frozen", lambda: True)
    monkeypatch.setattr(sys, "argv", ["run.py", "--port", str(run.free_port())])
    with pytest.raises(SystemExit) as raised:
        run.main()
    assert "not assembled correctly" in str(raised.value)



class _PlatformFor:
    """sys as the start code sees it, with another platform. Only run.py looks: uvicorn, which
    the start code launches, keeps the real platform and with it an event loop that exists."""

    def __init__(self, platform: str):
        self.platform = platform

    def __getattr__(self, name):
        return getattr(sys, name)


def pretend_platform(monkeypatch, platform: str) -> None:
    from phoeniks.gui import run

    monkeypatch.setattr(run, "sys", _PlatformFor(platform))


def fake_webview(opened: dict):
    """A stand-in for pywebview that records what the program asks of the window. A page
    loads at once, and loaded fires for it, as it does for the real one."""

    class FakeEvent:
        def __init__(self):
            self.handlers = []

        def __iadd__(self, handler):
            self.handlers.append(handler)
            return self

        def fire(self):
            for handler in self.handlers:
                handler()

    class FakeWindow:
        def __init__(self):
            self.events = type("Events", (), {"shown": FakeEvent(), "loaded": FakeEvent(),
                                              "closed": FakeEvent()})()
            self.destroyed = False

        def destroy(self):
            self.destroyed = True

        def show(self):
            opened["shows"] = opened.get("shows", 0) + 1

        def load_url(self, url):
            opened["url"] = url
            # The program is in the window now. Prove the server behind it is answering,
            # which is the one thing a stub could otherwise paper over.
            with urllib.request.urlopen(url + "/api/build", timeout=5) as answer:
                opened["served"] = answer.status
            self.events.loaded.fire()
            self.events.loaded.fire()  # a reload

        def load_html(self, page):
            opened["page"] = page
            self.events.loaded.fire()

    class FakeWebview:
        windows: ClassVar[list] = []  # a new class per call, so per test
        window_type = FakeWindow

        @staticmethod
        def create_window(title, **kwargs):
            opened["title"] = title
            opened["kwargs"] = kwargs
            opened["window"] = window = FakeWindow()
            FakeWebview.windows.append(window)
            return window

        @staticmethod
        def start(func, icon=None):
            opened["icon"] = icon
            window = opened["window"]
            if not opened["kwargs"].get("hidden"):
                window.events.shown.fire()
            window.events.loaded.fire()  # the start line
            func()  # the real one runs it in a thread of its own once the window is up

    return FakeWebview


def test_the_window_path_is_taken_and_gets_the_served_url(monkeypatch):
    """Open the window against a stub rather than on someone's desktop.

    What can actually be wrong here is the wiring: the branch not being reached, the
    window being handed an address nothing is listening on, or the server outliving
    the window. A real window would prove the same three things and leave a window
    on the screen.
    """
    from phoeniks.gui import run

    opened = {}
    port = run.free_port()
    monkeypatch.setitem(sys.modules, "webview", fake_webview(opened))
    monkeypatch.setattr(sys, "argv", ["run.py", "--port", str(port)])
    run.main()

    assert opened["title"] == "phoeniks"
    # Up at once with a line on the desktop's ground, visible while the server starts
    assert "phoeniks is starting" in opened["kwargs"]["html"]
    assert opened["kwargs"]["background_color"] in opened["kwargs"]["html"]
    assert not opened["kwargs"].get("hidden")
    assert opened["url"] == f"http://127.0.0.1:{port}"
    assert opened["served"] == 200
    # From a checkout the Dock or the taskbar shows the program's icon, not Python's
    assert opened["icon"] and Path(opened["icon"]).is_file()
    # main() returns only after shutting the server down, so the port is free again.
    assert not wait_for(f"http://127.0.0.1:{port}/api/build", timeout_s=3)


def fake_splash(opened: dict):
    class FakeSplash:
        alive = True

        @classmethod
        def is_alive(cls):
            return cls.alive

        @classmethod
        def close(cls):
            assert cls.alive, "closed once"
            opened["program_there_at_close"] = "url" in opened or "page" in opened
            opened["shows_at_close"] = opened.get("shows", 0)
            cls.alive = False

    return FakeSplash


def test_behind_a_splash_the_window_waits_for_the_program(monkeypatch):
    """A Windows build shows a splash before Python runs, which already says the program is
    starting. The window stays hidden until the program has loaded, so the start is announced
    once, and then the window shows and the splash closes together. The worker processes,
    which start the same executable, must not show the splash again."""
    from phoeniks.gui import run

    opened = {}
    splash = fake_splash(opened)
    monkeypatch.setitem(sys.modules, "pyi_splash", splash)
    monkeypatch.setitem(sys.modules, "webview", fake_webview(opened))
    monkeypatch.setattr(sys, "argv", ["run.py", "--port", str(run.free_port())])
    run.main()

    assert opened["kwargs"]["hidden"] is True
    assert opened["program_there_at_close"], "the start line alone must not end the splash"
    assert opened["shows_at_close"] == 1 and opened["shows"] == 1, "shown once, despite a reload"
    assert not splash.alive
    source = (GUI / "run.py").read_text(encoding="utf-8")
    assert 'os.environ["PYINSTALLER_SUPPRESS_SPLASH_SCREEN"] = "1"' in source


def test_behind_a_splash_a_failed_start_is_shown_too(monkeypatch):
    from phoeniks.gui import run

    def broken(_port):
        raise RuntimeError("no server today")

    opened = {}
    splash = fake_splash(opened)
    monkeypatch.setattr(run, "serve", broken)
    monkeypatch.setitem(sys.modules, "pyi_splash", splash)
    monkeypatch.setitem(sys.modules, "webview", fake_webview(opened))
    monkeypatch.setattr(sys, "argv", ["run.py", "--port", str(run.free_port())])
    run.main()

    assert "phoeniks could not start" in opened["page"]
    assert opened["shows"] == 1 and not splash.alive


class NoWindow:
    """pywebview that must not be used: the browser path never builds a window."""

    @staticmethod
    def create_window(*_args, **_kwargs):
        raise AssertionError("the browser path built a window")


def opened_in_browser(monkeypatch) -> list:
    """webbrowser.open recorded, with proof that the server answers the address it is given."""
    import webbrowser

    opened = []

    def record(url):
        with urllib.request.urlopen(url + "/api/build", timeout=5) as answer:
            opened.append((url, answer.status))

    monkeypatch.setattr(webbrowser, "open", record)
    return opened


def test_browser_flag_serves_to_the_browser_without_a_window(monkeypatch, capsys):
    """The path with a terminal, as on macOS and Linux. Windows shows a message box instead,
    which the test after this one covers with the box stood in for."""
    from phoeniks.gui import run

    pretend_platform(monkeypatch, "linux")
    opened = opened_in_browser(monkeypatch)
    stopped = threading.Event()
    stopped.set()  # as if Ctrl+C came right away, so the serving loop returns
    monkeypatch.setattr(run, "stop_on_signal", lambda: stopped)
    monkeypatch.setitem(sys.modules, "webview", NoWindow)
    port = run.free_port()
    monkeypatch.setattr(sys, "argv", ["run.py", "--browser", "--port", str(port)])
    run.main()

    assert opened == [(f"http://127.0.0.1:{port}", 200)]
    assert "open in your browser" in capsys.readouterr().out
    assert not wait_for(f"http://127.0.0.1:{port}/api/build", timeout_s=3)


def test_windows_without_webview2_goes_to_the_browser_with_a_box(monkeypatch):
    """Without WebView2, pywebview would fall back to the Internet Explorer engine, which cannot
    run the page. The browser gets it instead, and a message box keeps the program in sight:
    Yes opens the tab again, No quits."""
    from phoeniks.gui import run

    answers = [True, False]
    asked = []

    def ask(url, missing):
        asked.append(missing)
        return answers.pop(0)

    opened = opened_in_browser(monkeypatch)
    pretend_platform(monkeypatch, "win32")
    monkeypatch.setattr(run, "webview2_installed", lambda: False)
    monkeypatch.setattr(run, "ask_to_open_again", ask)
    monkeypatch.setitem(sys.modules, "webview", NoWindow)
    port = run.free_port()
    monkeypatch.setattr(sys, "argv", ["run.py", "--port", str(port)])
    run.main()

    assert len(opened) == 2, "opened, then once more for the Yes"
    assert asked == [True, True]
    assert not wait_for(f"http://127.0.0.1:{port}/api/build", timeout_s=3), "No quits"


def test_the_box_names_webview2_only_when_it_is_missing():
    from phoeniks.gui import run

    url = "http://127.0.0.1:8765"
    assert "WebView2" in run.browser_note(url, missing_webview2=True)
    assert "WebView2" not in run.browser_note(url, missing_webview2=False)
    assert url in run.browser_note(url, missing_webview2=False)
    assert run.browser_note(url, False).endswith("No quits phoeniks.")


def test_a_port_in_use_is_named_in_the_window(monkeypatch):
    """--port on a port another program holds: the window says which port and what to do,
    rather than that a server thread stopped."""
    import socket

    from phoeniks.gui import run

    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        other.listen()
        port = other.getsockname()[1]
        opened = {}
        monkeypatch.setitem(sys.modules, "webview", fake_webview(opened))
        monkeypatch.setattr(sys, "argv", ["run.py", "--port", str(port)])
        run.main()
        assert "url" not in opened
        assert (f"phoeniks could not start: port {port} is in use by another program"
                in opened["page"])
        assert "Error" not in opened["page"], "no exception type in a message for a person"

        monkeypatch.setattr(sys, "argv", ["run.py", "--no-window", "--port", str(port)])
        with pytest.raises(SystemExit, match=f"port {port} is in use"):
            run.main()
    assert run.port_free(port), "free again once the other program let go"


def test_a_server_that_cannot_start_says_so_in_the_window(monkeypatch):
    """A windowed build has no console, so the window is the only place left to say it."""
    from phoeniks.gui import run

    def broken(_port):
        raise RuntimeError("no server today")

    opened = {}
    monkeypatch.setattr(run, "serve", broken)
    monkeypatch.setitem(sys.modules, "webview", fake_webview(opened))
    monkeypatch.setattr(sys, "argv", ["run.py", "--port", str(run.free_port())])
    run.main()

    assert "url" not in opened
    assert "phoeniks could not start: RuntimeError: no server today" in opened["page"]


def test_bundled_paths_follow_the_unpack_directory(monkeypatch, tmp_path):
    """Frozen, the data files are wherever PyInstaller put them, not beside the source.

    A path built from __file__ points at nothing inside a bundle, and nothing in a
    test suite that runs from a checkout would ever notice.
    """
    from phoeniks.gui import resources

    assert not resources.is_frozen()
    assert resources.bundled("static").is_dir()

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    assert resources.is_frozen()
    assert resources.bundled("static") == tmp_path / "static"


def test_an_unresolved_echo_sample_gets_an_absorption_caveat():
    """A thin sample's absorption is an overestimate and nothing else says so.

    Checked on a real trace with its echo list emptied, which is exactly what the
    library reports for a sample whose echoes cannot be separated from the main
    pulse. On a bundled thin foil the extraction returns about 9 /cm where the
    material is nearer 0.3, and every other reading is content.
    """
    import numpy as np

    from phoeniks.gui import pipeline
    from phoeniks.gui import readings as reading_rules


    params = {"thickness_mm": SAMPLE_MM, "n_min": 1.4, "n_max": 1.7}
    cfg = pipeline.config_from(params)
    data = pipeline.signal_stage(*main._traces(main.SignalRequest(**measurement())), cfg)
    data = pipeline.extraction_stage(data, SAMPLE_MM * 1e-3, cfg)

    assert "alpha.thin" not in {r.id for r in reading_rules.extraction_readings(data)}

    data.echoes.echo_times = np.array([])  # how the library reports "unresolved"
    caveat = next(r for r in reading_rules.extraction_readings(data) if r.id == "alpha.thin")
    assert caveat.state == "unknown", "a thin sample is fine to measure, so no verdict"
    assert caveat.field is None, "nothing the user can type makes a thin sample thick"


class Children(HTMLParser):
    """Direct element children of the first element carrying a given class."""

    def __init__(self, wanted: str) -> None:
        super().__init__()
        self.wanted = wanted
        self.names: list[str] = []
        self._depth: int | None = None
        self._stack = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("br", "img", "input", "meta", "link", "hr"):
            return
        classes = dict(attrs).get("class", "").split()
        self._stack += 1
        if self._depth is None and self.wanted in classes:
            self._depth = self._stack
        elif self._depth is not None and self._stack == self._depth + 1:
            self.names.append(dict(attrs).get("class", tag))

    def handle_endtag(self, tag):
        if tag in ("br", "img", "input", "meta", "link", "hr"):
            return
        if self._depth is not None and self._stack == self._depth:
            self._depth = -1  # closed; ignore anything after
        self._stack -= 1


def grid_rows(selector: str) -> list[str]:
    """The tracks declared for a selector's grid-template-rows."""
    block = re.search(rf"^{re.escape(selector)} \{{(.*?)\}}", STYLE, re.S | re.M)
    assert block, f"no rule for {selector}"
    declared = re.search(r"grid-template-rows:([^;]+);", block.group(1))
    assert declared, f"{selector} declares no grid-template-rows"

    tracks, depth, current = [], 0, ""
    for char in declared.group(1).strip():
        depth += char == "("
        depth -= char == ")"
        if char.isspace() and depth == 0:
            if current:
                tracks.append(current)
            current = ""
        else:
            current += char
    if current:
        tracks.append(current)
    return tracks


@pytest.mark.parametrize("selector", [".canvas", ".rail"])
def test_every_grid_child_has_a_row(selector):
    """One row per child, counted.

    A row missing or one too many shifts every child after it, and the symptom is
    never where the mistake is. It has now gone wrong in both grids of this program:
    the rail's readings landed on a fixed row where their overflow could never
    engage, and the canvas grew a fifth child so the grip inherited the log's height
    and became the thing being dragged.
    """
    parser = Children(selector.lstrip("."))
    parser.feed(INDEX)
    assert parser.names, f"no element with class {selector}"
    rows = grid_rows(selector)
    assert len(rows) == len(parser.names), (
        f"{selector} has {len(parser.names)} children {parser.names} "
        f"but declares {len(rows)} rows {rows}")


def test_the_form_row_grid_survives():
    """Every input row is an invisible four column table: name, symbol, value, unit.

    A regression test. Pruning the other program's own screens out of the lifted stylesheet took
    this rule with them, and the failure is quiet: without it each span becomes its
    own grid row, so the symbol loses its gap and the unit drops below the field.
    Nothing errors and no test that looks only at markup can see it.
    """
    assert "--form-cols:" in STYLE, "the form column template is gone"
    assert "grid-template-columns: var(--form-cols)" in STYLE, \
        "no rule lays an input row out on the form columns"

    columns = re.search(r"--form-cols:([^;]+);", STYLE).group(1)
    assert len(re.findall(r"minmax\([^)]*\)|[\d.]+rem|auto|1fr", columns)) == 4, \
        f"the form is a four column table, this declares {columns.strip()!r}"

    for name in ("name", "var", "unit"):
        assert re.search(rf"^\.{name}[ ,{{]", STYLE, re.M), f"no rule for the {name} column"
        assert f'class="{name}"' in INDEX, f"nothing on screen uses the {name} column"


def test_every_class_the_program_uses_is_styled():
    """A class with no rule is a silent defect, and this has now happened three times.

    Lifting a stylesheet and pruning the parts belonging to the program it came from
    is exactly the operation that drops a rule something still depends on. Nothing
    errors: the form row loses its columns, the radios take the sizing meant for text
    fields, the reading states lose their colors. Only looking at it finds them, and
    only if you look at the right screen.
    """
    markup = set()
    for value in re.findall(r'class="([^"]+)"', INDEX):
        markup |= set(value.split())
    # Classes the script attaches at runtime are just as load-bearing as written ones.
    runtime = set(re.findall(r'classList\.(?:add|toggle)\("([\w-]+)"', APP_JS))
    states = re.search(r"const STATE_CLASS = \{(.*?)\};", APP_JS, re.S)
    if states:
        runtime |= {name for name in re.findall(r'"([\w-]+)"', states.group(1)) if name}

    without_comments = re.sub(r"/\*.*?\*/", "", STYLE, flags=re.S)
    styled = set(re.findall(r"\.([a-zA-Z][\w-]*)", without_comments))

    missing = (markup | runtime) - styled
    assert missing == set(), f"used but never styled: {sorted(missing)}"


@pytest.mark.parametrize("kind", ["radio", "range"])
def test_inputs_that_are_not_text_fields_are_exempted(kind):
    """A radio and a slider must not take the sizing meant for a text field.

    The stylesheet gives `input, select` a width and a height so a unit select lines
    up with the field beside it. That rule reaches every input element, so a radio
    inherits it and renders enormous, and a slider grows a border and a ground. Both
    need an explicit exemption, and neither shows up as a missing class: the classes
    around them are still styled, only the rule that mattered is gone.
    """
    if f'type="{kind}"' not in INDEX:
        pytest.skip(f"nothing on screen uses an input of type {kind}")
    sized = re.search(r"^input, select \{([^}]*)\}", STYLE, re.M)
    assert sized and ("height" in sized.group(1) or "width" in sized.group(1)), \
        "the generic input rule no longer sizes anything, so this guard is moot"
    assert re.search(rf'input\[type="{kind}"\]', STYLE), \
        f"an input of type {kind} is on screen with nothing exempting it from the field sizing"


# A display switch looks like the least consequential thing in the program, and the
# ways it goes wrong are all quiet ones: a palette whose two halves drifted apart, a
# page pinned light on a dark desktop that keeps the dark scrollbar, a decoration
# buried under the part that moves. None of them raises anything.
def _block(selector: str) -> str:
    """The declarations of one rule, by exact selector."""
    match = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", STYLE)
    assert match, f"no rule for {selector!r}"
    return match.group(1)


def _px(block: str, prop: str) -> int:
    match = re.search(rf"(?<![\w-]){prop}:\s*(-?\d+)px", block)
    assert match, f"no {prop} in {block!r}"
    return int(match.group(1))


def _tokens(block: str) -> dict[str, str]:
    return dict(re.findall(r"(--[\w-]+):\s*([^;]+);", block))


def test_the_two_dark_palettes_agree():
    """The dark values are written twice and have to stay the same twice.

    Plain CSS cannot share declarations between a media query and an attribute rule,
    so the dark palette appears once for "the desktop is dark" and once for "the
    person asked for dark". Change a color in one and the program becomes two
    slightly different dark themes depending on how you arrived at it, which is not
    something anyone would think to go looking for.
    """
    followed = re.search(
        r'@media \(prefers-color-scheme: dark\) \{\s*'
        r':root:not\(\[data-theme="light"\]\) \{([^}]*)\}', STYLE)
    assert followed, "the dark media query no longer exempts a page overridden to light"
    pinned = _block(':root[data-theme="dark"]')

    assert _tokens(followed.group(1)) == _tokens(pinned), \
        "the followed and the chosen dark palettes have drifted apart"
    assert "color-scheme: dark" in followed.group(1) and "color-scheme: dark" in pinned, \
        "a dark palette that does not say so leaves the browser dressing the window light"


def test_a_page_overridden_to_light_still_tells_the_browser_so():
    """The mirror case: a machine set to dark, showing a page switched to light.

    No color changes, so it is easy to conclude there is nothing to declare. The
    browser paints the scrollbar and the form controls from `color-scheme`, and left
    at the value that follows the desktop it dresses a light page in dark furniture.
    """
    assert "color-scheme: light" in _block(':root[data-theme="light"]')


def test_the_moon_is_shown_only_while_it_has_something_to_offer():
    """The crescent marks the light state, offers the dark one, and then goes away.

    Two things are checked and the second is the one that will outlive whoever reads
    this. First, that the moon is clear of the resting knob, so the offer is legible,
    and that a rule takes it away once the offer has been accepted: a ::after is a later
    box than the knob is a child, so without that rule it does not slip behind the
    arriving knob, it smears across it.

    Second, the arithmetic that makes hiding the only option rather than a preference.
    The strip no knob ever occupies is the travel less the knob width, and a moon wider
    than that strip cannot be placed anywhere that survives both states. Widen the track
    and that stops being true, at which point keeping the moon lit becomes possible and
    somebody should be made to notice rather than inheriting a hide with no reason left
    behind it. So this fails on a wider track, deliberately.
    """
    track, knob = _block(".toggle .track"), _block(".toggle .knob")
    moon = _block(".toggle .track::after")
    checked = _block('.toggle[aria-checked="true"] .knob')

    # Before any arithmetic about where it sits: that it is drawn at all. Finding the
    # rule by its selector says nothing about whether the rule paints, and both of the
    # declarations below are load-bearing in a way that leaves no trace when removed.
    # A ::after without content generates no box, and this crescent has no background,
    # only the offset inset shadow, so without either one there is simply no moon and
    # every measurement below goes on passing.
    assert re.search(r'content:\s*""', moon), \
        "a ::after with no content generates no box, so there is nothing to position"
    assert "box-shadow: inset" in moon, \
        "the crescent is drawn entirely by the offset inset shadow, so without it the " \
        "circle is invisible and the shape is gone rather than merely uncolored"

    inside = _px(track, "width") - 2 * _px(track, "border")   # the padding box
    travel = int(re.search(r"translateX\((\d+)px\)", checked).group(1))
    knob_off = (_px(knob, "left"), _px(knob, "left") + _px(knob, "width"))
    knob_on = (knob_off[0] + travel, knob_off[1] + travel)
    moon_at = (inside - _px(moon, "right") - _px(moon, "width"), inside - _px(moon, "right"))

    assert knob_on[1] <= inside, \
        f"the knob travels to {knob_on[1]} and the track is only {inside} wide inside"
    assert moon_at[0] >= knob_off[1], \
        f"the moon at {moon_at} is under the resting knob at {knob_off}, so the offer is hidden"
    assert re.search(r'\.toggle\[aria-checked="true"\] \.track::after \{[^}]*display:\s*none',
                     STYLE), \
        "nothing takes the moon away once dark is on, so it smears across the arriving knob"

    uncovered = travel - _px(knob, "width")
    assert uncovered < _px(moon, "width"), (
        f"the track now leaves {uncovered}px no knob covers, which fits the "
        f"{_px(moon, 'width')}px moon. Hiding it is no longer forced, so decide whether "
        "it should stay lit once dark is on rather than inheriting this rule")


def test_the_pill_is_a_switch_and_says_so_in_a_word():
    """A switch, announced as one, with its name in a word rather than in a shape.

    role and aria-checked are what make this a switch to a screen reader rather than a
    button that does something unnamed. The word beside it is the name of the setting
    and does not change: a moon on its own never says which way is on, and among a
    panel of controls it reads as an instruction to sleep.
    """
    pill = re.search(r"<button[^>]*id=\"theme-toggle\"[^>]*>(.*?)</button>", INDEX, re.S)
    assert pill, "no theme pill in the masthead"
    assert 'role="switch"' in pill.group(0) and "aria-checked=" in pill.group(0)
    assert re.search(r">\s*Dark\s*<", pill.group(1)), "the switch has no word beside it"
    assert 'setAttribute("aria-checked"' in APP_JS, "nothing keeps aria-checked true"
    # Markup that is a switch in every respect except that pressing it does nothing.
    # The smoke test calls the handler directly, which is the right way to test what the
    # handler does and is blind to whether anything ever calls it.
    assert re.search(r'\$\("theme-toggle"\)\.addEventListener\("click"', APP_JS), \
        "the pill is bound to nothing, so it is a switch that cannot be switched"


def test_the_theme_follows_the_desktop_until_it_is_overridden():
    """Nothing is applied on load, and nothing is remembered after the window closes.

    Both halves of that are what keep this free of the flash every restored theme has
    to work around: a page that starts by following the desktop is already correct at
    the first paint, because the media query is what painted it. Restoring a choice
    from anywhere the script can reach means applying it after that paint, which is
    the white frame on the way to dark. If this is ever to be remembered, the value
    has to reach the markup before it is sent, not the script after.
    """
    assert "data-theme" not in INDEX, \
        "the served markup pins a theme, so the page no longer starts by following the desktop"
    assert not re.search(r'fetch\([^)]*theme', APP_JS), \
        "the choice is being sent somewhere, which is persistence without the anti-flash half"
    assert "prefers-color-scheme: dark" in APP_JS, \
        "nothing asks the desktop what it wants, so the pill cannot start in the right state"


def parsed(**body) -> dict:
    return main.parse(main.ParseRequest(slot="sample", name="pasted", **body))


def test_a_file_is_read_by_the_library_with_its_own_checksum():
    """The server decodes the bytes itself, so the checksum is the file's, as read() says."""
    import base64

    from phoeniks.io.text import read
    path = GUI / "sample_data" / "coc" / "sample.csv"
    preview = main.parse(main.ParseRequest(
        slot="sample", name="sample.csv", data=base64.b64encode(path.read_bytes()).decode("ascii")))
    assert preview["sha256"] == read(path).sha256
    assert preview["time_unit"] == "s"


def test_text_that_is_not_utf8_is_refused_rather_than_misread():
    import base64
    with pytest.raises(Exception) as raised:
        main.parse(main.ParseRequest(slot="sample", name="latin.csv",
                                     data=base64.b64encode("0,1\n1,\xb52\n".encode("latin-1"))
                                     .decode("ascii")))
    assert raised.value.status_code == 422
    assert "line 2" in raised.value.detail and "CSV UTF-8" in raised.value.detail
    assert "binary" in raised.value.detail


def test_a_file_name_the_result_cannot_hold_is_refused_at_load():
    """The name stands in the result file's header. Found only when the result is written, it
    would cost the finished run."""
    import base64
    for name in (" sample.csv", "sample\u202ecsv.exe"):
        with pytest.raises(Exception) as raised:
            main.parse(main.ParseRequest(slot="sample", name=name,
                                         data=base64.b64encode(b"0.0,1.0\n1.0,2.0\n").decode("ascii")))
        assert raised.value.status_code == 422 and "Rename the file" in raised.value.detail


@pytest.mark.parametrize("magic", [b"PK\x03\x04", b"\xd0\xcf\x11\xe0"])
def test_a_binary_file_is_said_to_be_one_rather_than_bad_text(magic):
    """An xlsx is not text in the wrong encoding, so the message says binary and names it."""
    import base64
    with pytest.raises(Exception) as raised:
        main.parse(main.ParseRequest(slot="sample", name="measurement.xlsx",
                                     data=base64.b64encode(magic + b"\x00" * 40).decode("ascii")))
    assert "binary file detected (measurement.xlsx)" in raised.value.detail
    assert "UTF-8 text file" in raised.value.detail


def test_an_hdf5_file_is_named_and_the_averaging_step_pointed_to():
    """HDF5 usually holds the single traces of a measurement, so saving it as text is not the
    step that helps. Averaging is."""
    import base64
    with pytest.raises(Exception) as raised:
        main.parse(main.ParseRequest(
            slot="sample", name="run.h5",
            data=base64.b64encode(traces.HDF5_SIGNATURE + b"\x00" * 40).decode("ascii")))
    assert "run.h5 is an HDF5 file" in raised.value.detail
    assert "Average the single traces first" in raised.value.detail


def test_the_start_of_a_file_is_enough_to_refuse_it():
    """The page sends only the start first. A binary start is refused, a text start passes."""
    import base64
    start = base64.b64encode(traces.HDF5_SIGNATURE + bytes(traces.HEAD)).decode("ascii")
    with pytest.raises(Exception) as raised:
        main.head(main.HeadRequest(name="run.h5", head=start))
    assert raised.value.status_code == 422
    assert "HDF5" in raised.value.detail
    text = (GUI / "sample_data" / "coc" / "sample.csv").read_bytes()[:traces.HEAD]
    assert main.head(main.HeadRequest(name="sample.csv",
                                      head=base64.b64encode(text).decode("ascii"))) == {}


@pytest.mark.parametrize("binary", [True, False])
def test_the_open_dialog_reads_a_binary_file_no_further_than_its_start(monkeypatch, tmp_path,
                                                                         binary):
    import base64

    path = tmp_path / ("run.h5" if binary else "sample.csv")
    path.write_bytes(traces.HDF5_SIGNATURE + bytes(100) if binary
                     else (GUI / "sample_data" / "coc" / "sample.csv").read_bytes())
    window = type("Window", (), {"create_file_dialog": lambda self, *a, **k: (str(path),)})()
    fake = type("Webview", (), {"windows": [window],
                                "FileDialog": type("FileDialog", (), {"OPEN": 10})})
    monkeypatch.setitem(sys.modules, "webview", fake)
    if binary:
        def read_in_full(self):
            raise AssertionError("read in full")
        monkeypatch.setattr(Path, "read_bytes", read_in_full)

    chosen = bridge.Bridge().open_text()

    assert chosen["name"] == path.name
    if binary:
        assert "data" not in chosen and "HDF5 file" in chosen["refused"]
    else:
        assert "refused" not in chosen
        assert base64.b64decode(chosen["data"]) == path.read_bytes()


def test_decimal_commas_from_a_spreadsheet_are_read_and_said():
    preview = parsed(text="Zeit\tSignal\n0,0\t1,5\n0,1\t-2,5e-3\n0,2\t3\n")
    assert preview["converted"]
    assert preview["separator"] == "tab"
    assert preview["columns"][1]["head"] == [1.5, -0.0025, 3.0]


def test_commas_that_could_be_separators_are_not_converted():
    """"1,5,2" is three numbers or one and a half and two, so it is refused, not guessed."""
    with pytest.raises(Exception) as raised:
        parsed(text="1,5,2\n3,4\n")
    assert raised.value.status_code == 422


def test_one_column_at_a_time_needs_matching_rows():
    preview = parsed(time_text="0,0\n0,1\n0,2", signal_text="1,5\n2,5\n3,5")
    assert preview["columns"][0]["head"] == [0.0, 0.1, 0.2]
    with pytest.raises(Exception) as raised:
        parsed(time_text="0\n1\n2", signal_text="1\n2")
    assert "3 rows" in raised.value.detail and "2" in raised.value.detail


def test_a_time_unit_the_file_does_not_state_is_left_to_the_person():
    preview = parsed(text="0\t1\n100\t2\n")
    assert preview["time_unit"] is None


def test_a_stated_thickness_becomes_the_measured_one():
    preview = parsed(text="# thickness = 1.518 mm\n# columns = time (ps), amplitude\n0,1\n1,2\n")
    assert preview["thickness_mm"] == pytest.approx(1.518)


def test_an_example_name_cannot_reach_outside_the_folder():
    with pytest.raises(Exception) as raised:
        main.example(main.ExampleRequest(name="../tests"))
    assert raised.value.status_code == 404


def test_a_trace_the_server_forgot_asks_to_be_loaded_again():
    request = main.SignalRequest(**measurement())
    request.sample.sha256 = "0" * 64
    with pytest.raises(Exception) as raised:
        main.signal(request)
    assert raised.value.status_code == 409


def test_a_slot_holds_one_file_and_forgets_the_one_it_replaces():
    from phoeniks.gui import traces
    spec = measurement()["sample"]
    parsed(text="# columns = time (ps), amplitude\n0,1\n1,2\n")
    with pytest.raises(LookupError):
        traces.trace(spec)


def test_nothing_typed_is_a_valid_state_until_the_extraction():
    out = main.thickness(main.SignalRequest(**measurement()))
    assert out["spectrum_um"] == pytest.approx(1518.9, abs=1)
    with pytest.raises(Exception) as raised:
        main.submit_job(main.ExtractRequest(**measurement()))
    assert raised.value.status_code == 422
    assert "no thickness" in raised.value.detail


# The save step
@pytest.fixture(scope="module")
def coc_result() -> tuple[dict, str, float]:
    """The COC pair extracted at the thickness the spectrum gives, as the screen would ask."""
    specs = measurement()
    spectrum_mm = main.thickness(main.SignalRequest(**specs))["spectrum_um"] / 1e3
    request = main.ExtractRequest(**specs, thickness_mm=spectrum_mm, thickness_origin="spectrum")
    return specs, main.extract(request)["csv"], spectrum_mm


def test_the_result_file_says_where_everything_came_from(coc_result):
    from phoeniks.io import result_header, text
    specs, csv, spectrum_mm = coc_result
    assert result_header.check(csv, known_only=True) == []
    result = text.loads(csv, "results.csv")
    header = result.header
    # The COC example's header names its material
    assert header["material"] == header["sample_layer1_material"] == "COC"
    # Unrounded: the header carries the spectrum's own value, not the field's four decimals.
    # Equal to float precision, the value goes through um, mm and m on its way
    assert text.length(header["sample_layer1_thickness"]) * 1e3 == pytest.approx(
        spectrum_mm, rel=1e-12)
    assert header["sample_layer1_thickness_source"] == "algorithm"
    assert header["sample_layer1_thickness_method"] == "quasi_space"
    for role in ("reference", "sample"):
        assert header[f"{role}_sha256"] == specs[role]["sha256"]
        assert header[f"{role}_time_unit"] == "s"
        assert header[f"{role}_time_unit_source"] == "file"
        # The example files hold time in their first column and amplitude in their second
        assert (header[f"{role}_time_column"], header[f"{role}_amplitude_column"]) == ("1", "2")
    assert header["window_source"] == "algorithm"
    # A plain number and its unit, which a NumPy scalar's repr would not be
    assert float(header["window_start"].removesuffix(" s")) < float(
        header["window_end"].removesuffix(" s"))
    assert [c.name for c in result.columns] == ["frequency", "n", "alpha"]


def test_a_provided_thickness_says_where_it_came_from():
    """Typed by the user or read from the sample file's header. Only a thickness an algorithm
    found names a method."""
    from phoeniks.io import result_header, text
    for origin, source in (("entered", "user"), ("sample file header", "file")):
        request = main.ExtractRequest(**measurement(), thickness_mm=1.518, thickness_origin=origin)
        csv = main.extract(request)["csv"]
        assert result_header.check(csv, known_only=True) == []
        header = text.loads(csv, "results.csv").header
        assert header["sample_layer1_thickness_source"] == source
        assert "sample_layer1_thickness_method" not in header


def test_the_material_comes_from_the_request_or_else_the_sample_input():
    """A name given wins. Without one, the sample header's material, else its file name."""
    from phoeniks.io import text
    specs = measurement()
    named = main.ExtractRequest(**specs, thickness_mm=1.518, material="Topas 6017")
    assert text.loads(main.extract(named)["csv"], "r.csv").header["material"] == "Topas 6017"
    import base64
    columns = b"# columns = time (ps), amplitude\n0,1\n1,2\n2,1\n"
    reference = traces.parse("reference", "day1/trace.csv",
                             data=base64.b64encode(columns).decode())
    assert traces.material_name({"sha256": reference["sha256"]}) == "trace"
    pasted = traces.parse("reference", "pasted", text="0,1\n1,2\n2,1\n")
    assert traces.material_name({"sha256": pasted["sha256"]}) == "material"
    measurement()  # the example back in the slots, for the tests after this one


LOG = "12:00:00  a log line\n"


def finished_job(**fields) -> str:
    """An extraction of whatever the slots hold, run as the screen runs it, its result kept."""
    request = main.ExtractRequest(**fields.pop("specs", None) or measurement(),
                                  thickness_mm=SAMPLE_MM, n_min=1.4, n_max=1.7, **fields)
    job = wait_for_job(main.submit_job(request)["id"])
    assert job["status"] == "done", job
    return job["id"]


def save_request(folder, name, job, **fields) -> main.SaveRequest:
    return main.SaveRequest(job=job, folder=str(folder), name=name, log=LOG, **fields)


def zipped(archive) -> dict[str, bytes]:
    from zipfile import ZipFile
    with ZipFile(archive) as z:
        return {n: z.read(n) for n in z.namelist()}


def without(text: str, *keys: str) -> list[str]:
    return [line for line in text.splitlines()
            if not any(line.startswith(f"# {key} = ") for key in keys)]


def test_the_first_save_writes_the_zip_and_later_ones_add_runs(tmp_path):
    """One zip per session, one folder inside it, raw/ byte for byte, and a run per save, the
    result as the save step's file shows it and the screen's log."""
    job = finished_job()
    first = main.save(save_request(tmp_path, "COC 80", job))
    assert first == {"name": "COC 80", "session": "COC 80", "file": "COC 80.zip", "run": "run-001",
                     "new": True, "result": "COC.csv"}
    held = zipped(tmp_path / "COC 80.zip")
    assert {n.split("/", 1)[0] for n in held} == {"COC 80"}, "unpacking must give one folder"
    for role in ("reference", "sample"):
        original = GUI / "sample_data" / "coc" / f"{role}.csv"
        assert held[f"COC 80/raw/coc_{role}.csv"] == original.read_bytes()
    # The result is named after its material, and names each input where raw/ keeps it
    saved = held["COC 80/runs/run-001/COC.csv"].decode()
    assert "# reference_file = raw/coc_reference.csv\n" in saved
    assert "# sample_file = raw/coc_sample.csv\n" in saved
    shown = main.result_file(main.ResultFileRequest(job=job))["csv"]
    assert without(saved, "created") == without(shown, "created")
    assert held["COC 80/runs/run-001/log.txt"] == LOG.encode() + b"\n"

    second = main.save(save_request(tmp_path, "COC 80", job, columns=["k", "alpha"]))
    assert second["run"] == "run-002" and second["new"] is False
    held = zipped(tmp_path / "COC 80.zip")
    assert "COC 80/runs/run-001/COC.csv" in held, "an added run must keep the ones before"
    assert "# columns = frequency (THz), n, alpha (1/cm), k\n" in held[
        "COC 80/runs/run-002/COC.csv"].decode()
    assert sorted(n for n in held if "/raw/" in n) == ["COC 80/raw/coc_reference.csv",
                                                       "COC 80/raw/coc_sample.csv"]
    assert [p.name for p in tmp_path.iterdir()] == ["COC 80.zip"], "no scratch file left behind"


def test_the_geometry_step_offers_the_slab_and_shows_the_cuvette_to_come():
    """The single slab is chosen, the cuvette is drawn and cannot be chosen yet, and the
    material's name is filled from the sample once it is loaded."""
    assert re.search(r'<input type="radio" name="geometry" id="geometry-slab" value="slab" checked>',
                     INDEX)
    assert re.search(r'<input type="radio" name="geometry" id="geometry-cuvette" value="cuvette" '
                     r'disabled>', INDEX)
    assert main.example(main.ExampleRequest(name="coc"))["sample"]["material"] == "COC"


def test_the_examples_are_listed_by_their_material():
    listed = {e["name"]: e["label"] for e in main.examples()["examples"]}
    assert listed == {"coc": "COC", "pe300": "PE-300", "peek": "PEEK"}


def test_inputs_of_the_same_name_are_named_by_their_place_in_the_session(tmp_path):
    """Two files called trace.csv from two folders: raw/ keeps the first under its name, the
    second with its role in front, and every run's header names them there."""
    import base64
    example = GUI / "sample_data" / "coc"
    specs = {}
    for role in ("reference", "sample"):
        loaded = traces.parse(role, "trace.csv", data=base64.b64encode(
            (example / f"{role}.csv").read_bytes()).decode())
        specs[role] = {k: loaded[k] for k in ("sha256", "time", "signal", "time_unit")}
    job = finished_job(specs=specs, material="COC")
    runs = [main.save(save_request(tmp_path, "pe", job))["run"] for _ in range(2)]
    held = zipped(tmp_path / "pe.zip")
    assert held["pe/raw/trace.csv"] == (example / "reference.csv").read_bytes()
    assert held["pe/raw/sample_trace.csv"] == (example / "sample.csv").read_bytes()
    for run in runs:
        saved = held[f"pe/runs/{run}/COC.csv"].decode()
        assert "# reference_file = raw/trace.csv\n" in saved
        assert "# sample_file = raw/sample_trace.csv\n" in saved
    measurement()  # the example back in the slots, for the tests after this one


def test_choosing_the_zip_itself_adds_a_run_to_it(tmp_path):
    """Choosing the session's own zip continues it. Under another name it is refused, with
    the way out."""
    job = finished_job()
    main.save(save_request(tmp_path, "coc_sample", job))
    archive = tmp_path / "coc_sample.zip"
    again = main.save(save_request(archive, "coc_sample", job))
    assert again["run"] == "run-002" and again["new"] is False
    with pytest.raises(main.HTTPException, match="Choose the folder it is in"):
        main.save(save_request(archive, "other", job))


def test_a_session_of_other_traces_refuses_the_save(tmp_path):
    """The GUI keeps one measurement per session, and leaves any other zip alone."""
    from zipfile import ZipFile
    job = finished_job()
    with ZipFile(tmp_path / "taken.zip", "w") as z:
        z.writestr("taken/raw/other.csv", "0,1\n")
        z.writestr("taken/runs/run-001/log.txt", "")
    before = (tmp_path / "taken.zip").read_bytes()
    with pytest.raises(main.HTTPException, match="holds other traces"):
        main.save(save_request(tmp_path, "taken", job))
    assert (tmp_path / "taken.zip").read_bytes() == before, "a refused save must touch nothing"
    (tmp_path / "plain.zip").write_bytes(b"not a zip")
    with pytest.raises(main.HTTPException, match="is not a phoeniks session"):
        main.save(save_request(tmp_path, "plain", job))


def test_a_suggested_name_taken_by_other_traces_moves_on_and_reruns_find_it(tmp_path):
    """Many setups name every sample file alike, so the suggested name of a second measurement
    is often taken. It moves on to the next free name, a rerun of these traces lands there as
    the next run, and a typed name is still refused."""
    from zipfile import ZipFile
    job = finished_job()
    with ZipFile(tmp_path / "coc_sample.zip", "w") as z:
        z.writestr("coc_sample/raw/other.csv", "0,1\n")
    first = main.save(save_request(tmp_path, "coc_sample", job, suggested=True))
    assert (first["name"], first["file"], first["run"]) == ("coc_sample (2)", "coc_sample (2).zip", "run-001")
    # The field reset to the plain suggestion: the search finds the session of these traces
    again = main.save(save_request(tmp_path, "coc_sample", job, suggested=True))
    assert (again["file"], again["run"]) == ("coc_sample (2).zip", "run-002")
    with pytest.raises(main.HTTPException, match="holds other traces"):
        main.save(save_request(tmp_path, "coc_sample", job))


def test_a_save_that_fails_halfway_leaves_the_last_good_zip(tmp_path, monkeypatch):
    import pathlib
    job = finished_job()
    main.save(save_request(tmp_path, "coc", job))
    before = (tmp_path / "coc.zip").read_bytes()

    def broken(*args, **kwargs):
        raise OSError("disk full")
    monkeypatch.setattr(pathlib.Path, "replace", broken)
    with pytest.raises(main.HTTPException, match="disk full"):
        main.save(save_request(tmp_path, "coc", job))
    assert (tmp_path / "coc.zip").read_bytes() == before
    assert [p.name for p in tmp_path.iterdir()] == ["coc.zip"]


def test_an_empty_name_saves_as_session_and_a_paste_is_kept_by_its_role(tmp_path):
    """A session name left empty saves as "session". A session's or a material's name that cannot
    be a file is refused. Pasted text has no file name, so raw/ keeps it as <role>.txt."""
    job = finished_job()
    with pytest.raises(main.HTTPException, match="cannot be a file name"):
        main.save(save_request(tmp_path, "../etc", job))
    assert list(tmp_path.iterdir()) == []
    # The material's name names its file: refused when renamed at save, and before a run starts
    with pytest.raises(main.HTTPException, match="also names its result file"):
        main.save(save_request(tmp_path, "blend", job, material="PE/PP"))
    request = main.ExtractRequest(**measurement(), thickness_mm=SAMPLE_MM, material="PE/PP")
    with pytest.raises(main.HTTPException, match="also names its result file"):
        main.submit_job(request)
    assert list(tmp_path.iterdir()) == []
    assert main.save(save_request(tmp_path, "  ", job))["file"] == "session.zip"

    text = (GUI / "sample_data" / "coc" / "reference.csv").read_text(encoding="utf-8")
    specs = measurement()
    pasted = traces.parse("reference", "pasted reference", text=text)
    specs["reference"] = {k: pasted[k] for k in ("sha256", "time", "signal", "time_unit")}
    main.save(save_request(tmp_path, "pasted", finished_job(specs=specs)))
    held = zipped(tmp_path / "pasted.zip")
    assert held["pasted/raw/reference.txt"] == text.encode("utf-8")
    assert "# reference_file = raw/reference.txt\n" in held["pasted/runs/run-001/COC.csv"].decode()
    measurement()  # the example back in the slots, for the tests after this one


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node to run the page's check")
def test_the_page_refuses_a_material_name_as_the_library_does():
    """The page says it as the name is typed, the library refuses it when the run starts: both
    must agree, or the run waits for nothing or starts to be refused."""
    from phoeniks.io.session import check_name
    source = (GUI / "static" / "app.js").read_text(encoding="utf-8")
    start = source.index("const RESERVED")
    check = source[start:source.index("function drawMaterialCheck", start)]
    names = ["COC", "PTFE 0.5 mm", "Äquator (100)", "Si <100>", "PE/PP", "a:b", "what?", 'say "x"',
             "a|b", "a*b", "back\\slash", ".hidden", "CON", "lpt1.x", "com10", "x" * 96, "x" * 97,
             "tab\there"]
    script = check + f"for (const n of {json.dumps(names)}) console.log(materialProblem(n) === null);"
    page = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
    said = [line == "true" for line in page.stdout.split()]
    assert said == [check_name(f"{n}.csv") is None for n in names]
    # The name the button offers is one the library takes
    start = source.index("function materialCompatible")
    offer = source[start:source.index("function drawMaterialCheck", start)]
    script = check + offer + f"console.log(JSON.stringify({json.dumps(names)}.map(materialCompatible)));"
    offered = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True,
                                        check=True).stdout)
    assert offered[names.index("PE/PP")] == "PE_PP" and offered[names.index("CON")] == "CON_"
    assert all(check_name(f"{n}.csv") is None for n in offered), offered


def test_the_footer_holds_back_and_next_and_each_action_sits_in_its_step():
    """Back and next stay in their places on every step. A step's own action sits in its panel,
    where the action is, so next is never replaced by something else."""
    foot = INDEX[INDEX.index('<div class="foot">'):]
    foot = foot[:foot.index("</div>")]
    assert re.findall(r'<button type="button" id="([^"]+)"', foot) == ["prev", "next"]
    for step, actions in (("thickness", ["compute"]), ("extract", ["run", "stop"]),
                          ("save", ["save", "reveal"])):
        panel = INDEX[INDEX.index(f'data-panel="{step}"'):]
        panel = panel[:panel.index("</section>")]
        block = panel[panel.index(f'data-actions="{step}"'):]
        block = block[:block.index("</p>")]
        assert re.findall(r'<button type="button" id="([^"]+)"', block) == actions


def test_every_animation_the_stylesheet_names_is_defined():
    """A keyframes block deleted by accident leaves its animation silently doing nothing."""
    used = set(re.findall(r"animation:\s*([a-z-]+)\s", STYLE)) - {"none"}
    defined = set(re.findall(r"@keyframes\s+([a-z-]+)", STYLE))
    assert used <= defined, f"animations without keyframes: {sorted(used - defined)}"


def test_no_label_sits_inside_a_name_column():
    """Every label is laid out as a four column form row, so one inside a row's name column
    squeezes its text into a sliver, one letter per line."""
    names = re.findall(r'<span class="name">(.*?)</span>', INDEX, flags=re.S)
    assert not [n for n in names if "<label" in n and "for=" in n and "<input" not in n]


def test_a_saved_session_is_shown_selected_in_the_file_manager(tmp_path, monkeypatch):
    """Open folder: the zip selected on macOS and Windows, its folder on Linux, and
    nothing started for a zip that is not there."""
    archive = tmp_path / "coc.zip"
    assert bridge.reveal_command(archive, "darwin") == ["open", "-R", str(archive)]
    assert bridge.reveal_command(archive, "win32") == ["explorer", f"/select,{archive}"]
    assert bridge.reveal_command(archive, "linux") == ["xdg-open", str(tmp_path)]

    started = []
    monkeypatch.setattr(bridge.subprocess, "Popen", started.append)
    assert bridge.Bridge().reveal(str(tmp_path), "coc.zip") is False
    archive.write_bytes(b"")
    assert bridge.Bridge().reveal(str(tmp_path), "coc.zip") is True
    assert bridge.Bridge().reveal(str(archive), "coc.zip") is True, "the zip itself was chosen"
    # The command of the platform the test runs on, the folder on Linux
    assert started == [bridge.reveal_command(archive, sys.platform)] * 2


@pytest.mark.parametrize("n_min, n_max, field", [(1.0, 8.0, "echo_n_min"),
                                                  (3.0, 2.0, "echo_n_max")])
def test_an_echo_index_range_that_cannot_place_an_echo_is_refused(n_min, n_max, field):
    """An echo arrives 2 n delay / (n - 1) after the main pulse: both indices above 1, and
    the range ascending."""
    with pytest.raises(ValidationError) as refused:
        main.SignalRequest(**measurement(), echo_n_min=n_min, echo_n_max=n_max)
    assert [e["loc"] for e in refused.value.errors()] == [(field,)]


@pytest.mark.parametrize("echo_times, has_echo, verdict, clearance", [
    ([], True, "Thin sample", "ok"),
    ([1.5e-12], True, "Found the first echo at 1.50 ps", "ok"),
    ([], False, "No echo found", "warn"),
])
def test_the_main_pulse_step_says_what_the_model_does_with_the_echoes(echo_times, has_echo,
                                                                       verdict, clearance):
    """Three verdicts, and the hidden-echo warning only when nothing was found while an echo
    at n_max would arrive inside the extent."""
    pulse = {"ref_fwhm": 0.8e-12, "sam_fwhm": 0.8e-12, "delay": 0.2e-12, "peak": 0.0,
             "extent": (-1.6e-12, 1.6e-12), "n_ambient": N_AIR}
    echoes = SimpleNamespace(echo_times=np.array(echo_times), has_echo=has_echo)
    out = {r.id: r for r in readings.pulse_readings(pulse, echoes, n_max=8.0)}
    assert out["pulse.echo"].value.startswith(verdict)
    assert out["pulse.clearance"].state == clearance


def test_the_main_pulse_step_measures_the_width_and_sets_the_extent():
    """The width measured on the reference, the extent the peak +- that many widths, and the
    same factor reaches the echo analysis."""
    measured = main.pulse(main.SignalRequest(**measurement()))
    plot = measured["plot"]
    lo, hi = plot["extent_ps"]
    assert hi - lo == pytest.approx(4 * plot["width_ps"])
    assert lo < 0 < hi, "the time axis starts at the sample's peak"
    assert {r["id"] for r in measured["readings"]} == {"pulse.width", "pulse.echo",
                                                       "pulse.broadening", "pulse.clearance"}
    json.dumps(measured, allow_nan=False)

    request = main.SignalRequest(**measurement(), main_pulse_half_width=3)
    lo, hi = main.pulse(request)["plot"]["extent_ps"]
    assert hi - lo == pytest.approx(6 * plot["width_ps"])
    debug = main._signal_stage(request).echoes.debug
    time = main._signal_stage(request).interpolated.time
    width = time[debug.sam_right_idx] - time[debug.sam_left_idx]
    assert width == pytest.approx(6 * debug.pulse_width, abs=2 * (time[1] - time[0]))


def test_the_window_opens_within_a_small_screen():
    """A 14 inch laptop at 150 % scaling offers 1280 x 720: the window fits below its title
    bar and above its taskbar. A large screen keeps the usual size, a tiny one the minimum."""
    from phoeniks.gui import run

    laptop = run.window_size([SimpleNamespace(width=1280, height=720)])
    assert laptop[0] <= 1280 and laptop[1] <= 720 - 79
    assert run.window_size([SimpleNamespace(width=2560, height=1440)]) == run.WINDOW
    assert run.window_size([SimpleNamespace(width=800, height=600)]) == run.MIN_WINDOW
    assert run.window_size([]) == run.WINDOW


def test_a_backwards_scan_and_repeated_times_are_named_in_the_preview():
    """The Load step says what the library will do with the time column: a column that decreases
    throughout is read in reverse, repeated values keep their first row."""
    from phoeniks.gui import traces
    backwards = traces.parse("sample", "back.csv",
                             text="# columns = time (ps), a\n3,1\n2,2\n2,5\n1,3\n")
    column = backwards["columns"][backwards["time"]]
    assert column["decreasing"] is True and column["repeats"] == 1
    increasing = traces.parse("sample", "fine.csv",
                              text="# columns = time (ps), a\n1,1\n2,2\n3,3\n")
    assert increasing["columns"][0]["decreasing"] is False
    assert increasing["columns"][0]["repeats"] == 0


@pytest.mark.parametrize("half", [1.5, 3.0])
def test_the_main_pulse_is_drawn_where_the_echo_search_masked_it(half):
    """The marker was drawn at +-2 widths whatever the main pulse step set."""
    plot = main.signal(main.SignalRequest(**measurement(), main_pulse_half_width=half))["plot"]
    start, end = plot["main_pulse_ps"]
    step = plot["time_ps"][1] - plot["time_ps"][0]
    assert abs((end - start) - 2 * half * plot["pulse_width_ps"]) <= 2 * step


def test_the_spectrum_of_an_uneven_trace_reaches_its_last_point():
    """np.arange(t[0], t[-1], step) left the last point off the even grid."""
    from phoeniks.gui import serialize
    t = np.r_[np.arange(10.0), 11.0]                # 0 to 11 with one double step
    frequency, _, step, uneven = serialize._spectrum(t, np.sin(t))
    assert uneven and step == 1.0
    assert len(frequency) == len(np.fft.rfftfreq(12, 1.0))   # 12 points, 0 to 11


def test_linux_without_a_window_toolkit_goes_to_the_browser(monkeypatch, capsys):
    """pywebview installs on Linux without GTK's bindings, so the program asks before making a
    window, and runs in the browser with the packages to install where there is none."""
    import threading
    import types
    import webbrowser

    from phoeniks.gui import run

    monkeypatch.setattr(run, "linux_window_missing", real_linux_window_missing)
    pretend_platform(monkeypatch, "linux")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    assert run.linux_window_missing() == run.NO_DISPLAY_NOTE, "no display, no window"

    def missing():
        raise RuntimeError("You must have either QT or GTK with Python extensions installed")

    monkeypatch.setenv("DISPLAY", ":0")
    guilib = types.SimpleNamespace(initialize=missing)
    monkeypatch.setitem(sys.modules, "webview.guilib", guilib)
    assert run.linux_window_missing() == run.LINUX_NOTE
    guilib.initialize = lambda: None
    assert run.linux_window_missing() == ""

    guilib.initialize = missing
    monkeypatch.setitem(sys.modules, "webview", types.SimpleNamespace())
    opened = []
    monkeypatch.setattr(webbrowser, "open", opened.append)
    stopped = threading.Event()
    stopped.set()
    monkeypatch.setattr(run, "stop_on_signal", lambda: stopped)
    port = run.free_port()
    monkeypatch.setattr(sys, "argv", ["phoeniks-gui", "--port", str(port)])
    run.main()
    said = capsys.readouterr().out
    assert "gir1.2-webkit2-4.1" in said and "open in your browser" in said
    assert opened == [f"http://127.0.0.1:{port}"]


def test_the_window_keeps_pythons_own_ctrl_c(monkeypatch):
    """The window's toolkit stops on Ctrl+C through Python's own handler. Replaced by the
    handler of the serving loops, the window on Linux ignored Ctrl+C."""
    from phoeniks.gui import run

    def replaced():
        raise AssertionError("the window path replaced the signal handlers")

    monkeypatch.setattr(run, "stop_on_signal", replaced)
    opened = {}
    monkeypatch.setitem(sys.modules, "webview", fake_webview(opened))
    monkeypatch.setattr(sys, "argv", ["phoeniks-gui", "--port", str(run.free_port())])
    run.main()
    assert opened["title"] == "phoeniks"


def test_closing_the_program_closes_its_manual(monkeypatch):
    """The program ends with its own window, also while the manual or the about window is open.
    Before, it ran on for them."""
    from phoeniks.gui import run

    opened = {}
    webview = fake_webview(opened)
    monkeypatch.setitem(sys.modules, "webview", webview)
    monkeypatch.setattr(sys, "argv", ["phoeniks-gui", "--port", str(run.free_port())])
    run.main()
    manual = webview.window_type()
    webview.windows.append(manual)
    opened["window"].events.closed.fire()
    assert manual.destroyed
    assert not opened["window"].destroyed, "the closing window is left to the toolkit"



@pytest.fixture(autouse=True)
def a_window_toolkit_is_there(monkeypatch):
    """The tests of the window path run on any machine as on a desktop with a window toolkit. A
    Linux machine without a display, like the CI runners, would otherwise go to the browser and
    wait there for a quit that no test sends."""
    from phoeniks.gui import run

    monkeypatch.setattr(run, "linux_window_missing", lambda: "")


@pytest.fixture(autouse=True)
def no_quit_left_over(monkeypatch):
    """The page's quit is the program's state, set by the browser path. Each test starts without."""
    monkeypatch.setattr(main, "_quit", [])


def test_a_program_in_the_browser_can_be_quit_from_its_page():
    """Started by double-click into the browser, nothing else ends it. The page offers to quit
    only there."""
    assert main.build()["quit"] is False
    with pytest.raises(Exception) as refused:
        main.quit_program()
    assert refused.value.status_code == 404
    stop = threading.Event()
    main.allow_quit(stop.set)
    assert main.build()["quit"] is True
    assert main.quit_program() == {"stopping": True}
    assert stop.is_set()
    assert 'id="quit"' in INDEX and "hidden>quit</button>" in INDEX


def test_the_portable_program_on_linux_runs_in_the_browser(monkeypatch, capsys):
    """It brings no window toolkit, so it goes to the browser at once, with no advice to install
    packages, which would not help a portable file, and with a way to quit on the page."""
    import webbrowser

    from phoeniks.gui import resources, run

    pretend_platform(monkeypatch, "linux")
    monkeypatch.setattr(resources, "is_frozen", lambda: True)
    monkeypatch.setitem(sys.modules, "webview", None)  # never asked for
    opened = []
    monkeypatch.setattr(webbrowser, "open", opened.append)
    stopped = threading.Event()
    stopped.set()
    monkeypatch.setattr(run, "stop_on_signal", lambda: stopped)
    port = run.free_port()
    monkeypatch.setattr(sys, "argv", ["phoeniks", "--port", str(port)])
    run.main()
    said = capsys.readouterr().out
    assert opened == [f"http://127.0.0.1:{port}"]
    assert "apt install" not in said
    assert main.build()["quit"] is True
