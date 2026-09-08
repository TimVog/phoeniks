"""Guards for the front door, including the ones a green Python suite cannot see.

Three of these check JavaScript and markup against each other. That is not
overreach: the defects they catch (a script that never parsed, a handler bound to
markup that no longer exists, a field a reading points at that was renamed) all
leave the Python tests passing, ruff quiet and the endpoint answering 200, while
the page silently does nothing.

Run from the webapp directory so that `main` and its siblings are importable:

    cd webapp && pytest tests -v
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
WEBAPP = HERE.parent
sys.path.insert(0, str(WEBAPP))

import jobs  # noqa: E402
import main  # noqa: E402
import work  # noqa: E402

INDEX = (WEBAPP / "static" / "index.html").read_text()
APP_JS = (WEBAPP / "static" / "app.js").read_text()
READINGS_PY = (WEBAPP / "readings.py").read_text()
STYLE = (WEBAPP / "static" / "style.css").read_text()

SAMPLE = "COC_ID_80.csv"
SAMPLE_MM = 1.5177          # the header thickness of the bundled COC fixture
SAMPLE_N = 1.527            # its published index near 1 THz


def markup_ids() -> set[str]:
    return set(re.findall(r'id="([^"]+)"', INDEX))


# --- the JavaScript guards -------------------------------------------------
def test_app_js_parses():
    """A script with a syntax error attaches no handlers and fails silently.

    The whole page still renders, every button still highlights on hover, and
    nothing at all happens when one is pressed.
    """
    node = shutil.which("node")
    if node is None:
        pytest.skip("node not installed")
    subprocess.run([node, "--check", str(WEBAPP / "static" / "app.js")], check=True)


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


# --- the pipeline guards ---------------------------------------------------
def test_signal_stage_is_fast_and_sane():
    """The first rail step has to be cheap enough to re-run while typing."""
    out = main.signal(main.SignalRequest(file=SAMPLE, thickness_mm=SAMPLE_MM))
    assert out["elapsed_ms"] < 500
    by_id = {r["id"]: r for r in out["readings"]}
    assert by_id["echo.count"]["state"] == "ok"
    assert by_id["echo.separation"]["state"] == "ok"
    json.dumps(out)  # the payload has to survive the trip


def test_payload_carries_the_overlay():
    """The diagnostic overlay is the reason this pane exists, so it must arrive."""
    plot = main.signal(main.SignalRequest(file=SAMPLE, thickness_mm=SAMPLE_MM))["plot"]
    assert plot["search_ps"] is not None
    assert len(plot["echo_times_ps"]) >= 1
    assert plot["rejected"], "the rejected candidate and its reason should be shown"
    assert all(r["reason"] for r in plot["rejected"])
    assert len(plot["time_ps"]) == len(plot["sample"]) == len(plot["reference"])


def test_index_outside_bounds_is_caught_before_the_expensive_stage():
    """The cheap step catches the (n-1)d trap, and it names the bounds field.

    This is the point of splitting the rail here. Bounds that exclude the true
    index would otherwise only show up after a full extraction.
    """
    out = main.signal(main.SignalRequest(file=SAMPLE, thickness_mm=SAMPLE_MM,
                                         n_min=SAMPLE_N + 0.1, n_max=SAMPLE_N + 0.4))
    reading = next(r for r in out["readings"] if r["id"] == "echo.index")
    assert reading["state"] == "bad"
    assert reading["field"] == "n_min"


def test_wrong_thickness_is_caught():
    """The thickness step owns this, comparing every estimate at once.

    It used to be a pairing in step one, entered against echo timing. Two readings
    saying overlapping things is how people learn to skip both, so the comparison
    lives in one place and shows all the estimates side by side.
    """
    out = main.thickness(main.SignalRequest(file=SAMPLE, thickness_mm=SAMPLE_MM * 1.3))
    reading = next(r for r in out["readings"] if r["id"] == "thickness.spread")
    assert reading["state"] == "bad"
    assert reading["field"] == "thickness_mm"


def test_the_band_floor_reaches_the_thickness_step():
    """The low-frequency floor decides whether the etalon peak is findable at all.

    A regression test. The floor was declared on the extraction request only, so the
    thickness step ran over a different band than the extraction did, and answered
    "no Fabry-Perot peak found" for a sample where there plainly is one. Nothing
    failed, the physics just quietly changed.
    """
    with_floor = main.thickness(main.SignalRequest(file="PEEK_ID_96.csv", thickness_mm=2.538))
    assert with_floor["spectrum_um"] == pytest.approx(2515, abs=5)

    without = main.thickness(main.SignalRequest(file="PEEK_ID_96.csv", thickness_mm=2.538,
                                                freq_low_floor_thz=None))
    assert without["spectrum_um"] is None


def test_a_missing_peak_is_a_reading_and_not_a_crash():
    out = main.thickness(main.SignalRequest(file="PEEK_ID_96.csv", thickness_mm=2.538,
                                            freq_low_floor_thz=None))
    reading = next(r for r in out["readings"] if r["id"] == "thickness.spectrum")
    assert reading["state"] == "warn"
    assert "no Fabry-Perot peak" in reading["value"]
    json.dumps(out)  # nan must never reach the browser as a bare literal


def test_optical_estimates_agreeing_against_a_caliper_is_visible():
    """The reading exists for this case, so it is worth pinning with a real one.

    On the bundled PE-300 trace the two optical estimates agree with each other to
    well under a micrometre and sit 3.5 % from the typed caliper value. Which one is
    right is not a threshold's business, but that they disagree is worth saying.
    """
    out = main.thickness(main.SignalRequest(file="PE-300_ID_44.csv", thickness_mm=3.066))
    reading = next(r for r in out["readings"] if r["id"] == "thickness.spread")
    assert reading["state"] == "warn"
    assert out["spectrum_um"] == pytest.approx(2959, abs=5)


def test_extraction_reaches_the_published_index():
    """End to end, against a value the library's own fixture is known to give."""
    out = main.extract(main.ExtractRequest(file=SAMPLE, thickness_mm=SAMPLE_MM,
                                           n_min=1.4, n_max=1.7))
    plot = out["plot"]
    n = [v for v in plot["n"] if v is not None]
    assert abs(sorted(n)[len(n) // 2] - SAMPLE_N) < 0.01
    by_id = {r["id"]: r for r in out["readings"]}
    assert by_id["optimize.rail"]["state"] == "ok"
    json.dumps(out)


def window_readings(**knobs) -> dict:
    out = main.signal(main.SignalRequest(file=SAMPLE, thickness_mm=SAMPLE_MM, **knobs))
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


def test_a_window_that_drops_an_echo_is_caught():
    by_id = window_readings(window_start_ps=-23.3, window_end_ps=-5.0)
    assert by_id["window.echoes"]["state"] == "warn"
    assert "1 of 2" in by_id["window.echoes"]["value"]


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
        main.extract(main.ExtractRequest(file=SAMPLE, thickness_mm=SAMPLE_MM,
                                         window_start_ps=-70.0, window_end_ps=12.8))
    assert raised.value.status_code == 422
    assert "before time axis" in raised.value.detail


def test_an_override_keeps_the_suggestion_visible():
    """Both windows reach the plot, so a moved edge stays distinguishable."""
    plot = main.signal(main.SignalRequest(file=SAMPLE, thickness_mm=SAMPLE_MM,
                                          window_start_ps=-22.5,
                                          window_end_ps=11.0))["plot"]
    assert plot["window_ps"] == [-22.5, 11.0]
    assert plot["suggested_ps"] != plot["window_ps"]

    untouched = main.signal(main.SignalRequest(file=SAMPLE, thickness_mm=SAMPLE_MM))["plot"]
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
        "signal": main.signal(main.SignalRequest(file=SAMPLE, thickness_mm=SAMPLE_MM)),
        "extraction": main.extract(main.ExtractRequest(file=SAMPLE, thickness_mm=SAMPLE_MM,
                                                       n_min=1.4, n_max=1.7)),
    }
    path = tmp_path / "payloads.json"
    path.write_text(json.dumps(payloads))
    done = subprocess.run([node, str(HERE / "js_smoke.js"), str(path)],
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr


# --- the worker process ----------------------------------------------------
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
    request = main.ExtractRequest(file=SAMPLE, thickness_mm=SAMPLE_MM, n_min=1.4, n_max=1.7)
    in_request = main.extract(request)

    job = wait_for_job(main.submit_job(request)["id"])
    assert job["status"] == "done", job
    assert job["result"]["plot"]["n"] == in_request["plot"]["n"]
    assert ([r["value"] for r in job["result"]["readings"]]
            == [r["value"] for r in in_request["readings"]])


def test_a_job_reports_the_stages_it_passed():
    """Progress is a named stage, not a fraction invented from a loop."""
    request = main.ExtractRequest(file=SAMPLE, thickness_mm=SAMPLE_MM, n_min=1.4, n_max=1.7)
    job = wait_for_job(main.submit_job(request)["id"])
    assert job["done"] == job["total"] == len(work.STAGES)
    assert any("optimizing n and k" in line for line in job["log"])
    assert any("finished in" in line for line in job["log"])


def test_cancelling_terminates_the_work():
    """Cancel has to stop CPU-bound work, which means terminating its process."""
    request = main.ExtractRequest(file=SAMPLE, thickness_mm=SAMPLE_MM, n_min=1.4, n_max=1.7)
    job_id = main.submit_job(request)["id"]
    cancelled = main.cancel_job(job_id)
    assert cancelled["status"] == "canceled"
    assert any("canceled" in line for line in cancelled["log"])

    # Cancelling one job must not stop the next from running.
    assert wait_for_job(main.submit_job(request)["id"])["status"] == "done"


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
    request = main.ExtractRequest(file=SAMPLE, thickness_mm=SAMPLE_MM, n_min=1.4, n_max=1.7)
    job = wait_for_job(main.submit_job(request)["id"])
    assert not any(str(Path.home()) in line for line in job["log"])


# --- the native shell ------------------------------------------------------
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
    """`run.py --no-window` is a whole program, and it has to stop like one.

    The part worth testing is the ending. A daemon child is only cleaned up when the
    interpreter exits normally, so before the signal handler existed a SIGTERM left
    the worker process running with the server already gone.
    """
    import run

    port = run.free_port()
    shell = subprocess.Popen([sys.executable, str(WEBAPP / "run.py"),
                              "--no-window", "--port", str(port)],
                             cwd=WEBAPP, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True)
    try:
        assert wait_for(f"http://127.0.0.1:{port}/api/files"), "the shell never started serving"
        shell.terminate()
        shell.wait(timeout=20)
        assert not wait_for(f"http://127.0.0.1:{port}/api/files", timeout_s=3), "still serving"
        time.sleep(0.5)
        assert not child_pids(shell.pid), "the worker process outlived the server"
    finally:
        if shell.poll() is None:
            shell.kill()


def child_pids(pid: int) -> list[str]:
    """Children of a process, via pgrep, so the test needs no extra dependency."""
    done = subprocess.run(["pgrep", "-P", str(pid)], capture_output=True, text=True)
    return [line.strip() for line in done.stdout.splitlines() if line.strip()]


def test_a_missing_window_toolkit_is_reported_differently_once_frozen(monkeypatch, capsys):
    """The same missing import means two different things, so it says two things.

    From a checkout it is a dependency nobody installed yet, and the way out is the
    headless flag. In a packaged build the toolkit was supposed to be inside the
    executable, so a missing one is a broken package and worth a non-zero exit.

    Driven through sys.modules rather than a subprocess: with pywebview installed,
    taking the real window path in a test would open a window on someone's screen.
    """
    import resources
    import run

    monkeypatch.setitem(sys.modules, "webview", None)  # makes "import webview" raise

    monkeypatch.setattr(sys, "argv", ["run.py", "--port", str(run.free_port())])
    run.main()
    said = capsys.readouterr().out
    assert "pywebview is not installed" in said
    assert "--no-window" in said

    monkeypatch.setattr(resources, "is_frozen", lambda: True)
    monkeypatch.setattr(sys, "argv", ["run.py", "--port", str(run.free_port())])
    with pytest.raises(SystemExit) as raised:
        run.main()
    assert "not assembled correctly" in str(raised.value)


def test_the_window_path_is_taken_and_gets_the_served_url(monkeypatch):
    """Open the window against a stub rather than on someone's desktop.

    What can actually be wrong here is the wiring: the branch not being reached, the
    window being handed an address nothing is listening on, or the server outliving
    the window. A real window would prove the same three things and leave a window
    on the screen.
    """
    import run

    opened = {}

    class FakeWebview:
        @staticmethod
        def create_window(title, url, **kwargs):
            opened["title"] = title
            opened["url"] = url
            opened["kwargs"] = kwargs

        @staticmethod
        def start():
            # The window is up. Prove the server behind it is answering, which is
            # the one thing a stub could otherwise paper over.
            with urllib.request.urlopen(opened["url"] + "/api/files", timeout=5) as answer:
                opened["served"] = answer.status

    port = run.free_port()
    monkeypatch.setitem(sys.modules, "webview", FakeWebview)
    monkeypatch.setattr(sys, "argv", ["run.py", "--port", str(port)])
    run.main()

    assert opened["title"] == "phoeniks"
    assert opened["url"] == f"http://127.0.0.1:{port}"
    assert opened["served"] == 200
    # main() returns only after shutting the server down, so the port is free again.
    assert not wait_for(f"http://127.0.0.1:{port}/api/files", timeout_s=3)


def test_bundled_paths_follow_the_unpack_directory(monkeypatch, tmp_path):
    """Frozen, the data files are wherever PyInstaller put them, not beside the source.

    A path built from __file__ points at nothing inside a bundle, and nothing in a
    test suite that runs from a checkout would ever notice.
    """
    import resources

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
    import pipeline
    import readings as reading_rules


    params = {"thickness_mm": SAMPLE_MM, "n_min": 1.4, "n_max": 1.7}
    cfg = pipeline.config_from(params)
    data = pipeline.signal_stage(*pipeline.load_csv(main._resolve(SAMPLE)), cfg)
    data = pipeline.extraction_stage(data, SAMPLE_MM * 1e-3, cfg)

    assert "alpha.thin" not in {r.id for r in reading_rules.extraction_readings(data)}

    data.echoes.echo_times = np.array([])  # how the library reports "unresolved"
    caveat = next(r for r in reading_rules.extraction_readings(data) if r.id == "alpha.thin")
    assert caveat.state == "warn"
    assert caveat.field is None, "nothing the user can type makes a thin sample thick"


# --- the grids -------------------------------------------------------------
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
    fields, the reading states lose their colours. Only looking at it finds them, and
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
