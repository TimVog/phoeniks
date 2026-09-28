/* The front door.
 *
 * The server owns every number. This file owns only how things are drawn and when a
 * request goes out. No threshold lives here: each reading arrives with its verdict
 * already decided.
 *
 * A plain script rather than a module, so `node --check` can parse it as part of the
 * suite. Parsing is not running, so the tests also load it against a stub page.
 */

/* global Plotly */

const $ = (id) => document.getElementById(id);
// The glyph is the state and the colour reinforces it, so the column can be scanned
// without relying on either alone. One vocabulary for the idea, because two is how
// they drift: these names are the stylesheet's, not new ones.
const MARKS = { ok: "●", warn: "▲", bad: "■", unknown: "–" };
const STATE_CLASS = { ok: "", warn: "warn", bad: "error", unknown: "absent" };
const STEPS = ["signal", "window", "thickness", "extract"];
const POLL_MS = 300;

const logBox = $("log");

// ------------------------------------------------------------------------------- the log
// It holds what the program did rather than what it drew, because it exists to be pasted
// into a message. Server lines arrive already scrubbed of absolute paths; client lines are
// written here and never contain one.
const lines = [];
let serverLinesShown = 0;

function say(message) {
  lines.push(`${new Date().toTimeString().slice(0, 8)}  ${message}`);
  logBox.textContent = lines.join("\n");
  logBox.scrollTop = logBox.scrollHeight;
}

function takeServerLines(job) {
  for (const line of job.log.slice(serverLinesShown)) lines.push(line);
  serverLinesShown = job.log.length;
  logBox.textContent = lines.join("\n");
  logBox.scrollTop = logBox.scrollHeight;
}

// ------------------------------------------------------------------------------ the form
// One place that reads the screen, so nothing else has to know which control a value
// came from or what it is called on the wire.
function form() {
  const number = (id) => Number($(id).value);
  const chosen = document.querySelector('input[name="thickness_source"]:checked');
  const body = {
    file: $("file").value,
    thickness_mm: number("thickness_mm"),
    echo_n_min: number("echo_n_min"),
    echo_n_max: number("echo_n_max"),
    max_echoes: number("max_echoes"),
    n_min: number("n_min"),
    n_max: number("n_max"),
    t_rolloff_ps: number("t_rolloff_ps"),
    freq_low_floor_thz: $("freq_low_floor_thz").value === "" ? null : number("freq_low_floor_thz"),
    thickness_source: chosen ? chosen.value : "typed",
    thickness_method: $("thickness_method").value,
    window_start_ps: null,
    window_end_ps: null,
  };
  // An override with only one side set is not an override, and the server would fall
  // back to the suggestion without saying so.
  if (windowOverridden) {
    body.window_start_ps = number("window_start_ps");
    body.window_end_ps = number("window_end_ps");
  }
  return body;
}

// ---------------------------------------------------------------------------- the plots
// No scroll zoom: the canvas scrolls, and a wheel over a plot must scroll it rather than
// zoom an axis. Zoom is the box drag, and a double click resets.
const CONFIG = { displaylogo: false, responsive: true, scrollZoom: false,
                 modeBarButtonsToRemove: ["lasso2d", "select2d", "autoScale2d"] };

/* The plots follow the operating system's theme, like the rest of the program.
 *
 * Read from the stylesheet rather than restated here, so a colour has one home and
 * the traces cannot drift away from the shell around them. A plot that stays white
 * inside a dark window is the one thing on screen that did not get the message. */
function theme() {
  const style = getComputedStyle(document.documentElement);
  const of = (name) => style.getPropertyValue(name).trim();
  return {
    ink: of("--ink"), muted: of("--muted"), line: of("--line"), accent: of("--accent"),
    good: of("--good"), bad: of("--bad"), warn: of("--warn"), third: of("--third"),
    panel: of("--panel"),
  };
}

function axis(colors, extra) {
  return Object.assign({
    showline: true, mirror: true, ticks: "outside", zeroline: false,
    linecolor: colors.line, gridcolor: colors.line, tickfont: { color: colors.muted },
  }, extra || {});
}

function base(colors) {
  return {
    font: { family: "system-ui, sans-serif", size: 12, color: colors.ink },
    // Transparent rather than a colour of its own, so the pane behind it is what
    // decides, and there is one fewer thing to keep in step with the theme.
    paper_bgcolor: "rgba(0,0,0,0)",
    plot_bgcolor: "rgba(0,0,0,0)",
    // Furniture Plotly draws for itself. Both of these take their colour from the
    // paper when they are not told one, and the paper here is transparent, so both
    // fall back to assuming white. The hover label is the one that bites: it is
    // drawn only when someone hovers, so it is the last place anyone looks, and in
    // a dark window it arrives as dark text on a pale box.
    hoverlabel: { bgcolor: colors.panel, bordercolor: colors.line,
                  font: { color: colors.ink } },
    modebar: { color: colors.muted, activecolor: colors.accent, bgcolor: "rgba(0,0,0,0)" },
  };
}

function band(x0, x1, color) {
  return { type: "rect", xref: "x", yref: "paper", x0, x1, y0: 0, y1: 1,
           fillcolor: color, line: { width: 0 }, layer: "below", editable: false };
}

// The overlay tints have to work on either ground, so they are the theme's own ink
// and accent at low alpha rather than two fixed greys that only read on white.
function tint(color, alpha) {
  return `color-mix(in srgb, ${color} ${Math.round(alpha * 100)}%, transparent)`;
}

function marker(x, color, dash, strong) {
  return { type: "line", xref: "x", yref: "paper", x0: x, x1: x, y0: 0, y1: 1,
           line: { color, width: strong ? 2 : 1, dash: dash || "dot" } };
}

/* The overlay, built from a payload and whatever window is in force.
 *
 * Its own function because the window moves far more often than the traces do. Moving
 * a slider redraws these locally and at once, while the readings behind them catch up
 * on the debounce. Waiting for a round trip to see where an edge landed means
 * dragging, letting go, and only then finding out you overshot. */
function buildShapes(p, windowPs, rolloffPs) {
  const c = theme();
  const shapes = [marker(windowPs[0], c.ink, "solid", true),
                  marker(windowPs[1], c.ink, "solid", true)];
  if (p.search_ps) {
    shapes.push(band(p.search_ps.start, p.search_ps.end_full, tint(c.accent, 0.07)));
    shapes.push(marker(p.search_ps.end_first, c.accent, "dash"));
  }
  shapes.push(band(p.main_pulse_ps[0], p.main_pulse_ps[1], tint(c.muted, 0.22)));
  // The roll-off shoulders sit outside the flat region, so what the window keeps in
  // full is the gap between the two shaded strips, not the gap between the edges.
  shapes.push(band(windowPs[0] - rolloffPs, windowPs[0], tint(c.ink, 0.09)));
  shapes.push(band(windowPs[1], windowPs[1] + rolloffPs, tint(c.ink, 0.09)));
  // An overridden window keeps the suggestion drawn, so what the echo analysis
  // produced stays distinguishable from what a person set.
  if (p.suggested_ps[0] !== windowPs[0] || p.suggested_ps[1] !== windowPs[1]) {
    shapes.push(marker(p.suggested_ps[0], c.muted, "dashdot"));
    shapes.push(marker(p.suggested_ps[1], c.muted, "dashdot"));
  }
  return shapes;
}

let lastTimePayload = null;

function previewWindow(windowPs, rolloffPs) {
  if (!lastTimePayload) return;
  Plotly.relayout($("time-plot"), { shapes: buildShapes(lastTimePayload, windowPs, rolloffPs) });
}

/* The plot is read and never edited. Two attempts at editing it were both worse:
 * Plotly's editable shapes give a line corner handles it can be tilted by, and a
 * sweep to set the window is modal, so a drag meant different things at different
 * moments. The window has its own sliders, and a drag here always zooms. */
function timePlot(p, windowPs, rolloffPs) {
  lastTimePayload = p;
  lastWindow = [windowPs, rolloffPs];
  const c = theme();
  const traces = [
    { x: p.time_ps, y: p.reference, name: "reference", mode: "lines",
      line: { color: c.muted, width: 1.2 } },
    { x: p.time_ps, y: p.sample, name: "sample", mode: "lines",
      line: { color: c.accent, width: 1.4 } },
  ];
  if (p.residual) {
    traces.push({ x: p.time_ps, y: p.residual, name: "residual", mode: "lines",
                  line: { color: c.third, width: 1, dash: "dot" }, visible: "legendonly" });
  }
  if (p.echo_times_ps.length) {
    traces.push({ x: p.echo_times_ps, y: p.echo_amplitudes, name: "echo found",
                  mode: "markers", marker: { color: c.good, size: 10, symbol: "diamond" } });
  }
  const rejected = p.rejected.filter((r) => r.time_ps !== null);
  if (rejected.length) {
    traces.push({ x: rejected.map((r) => r.time_ps), y: rejected.map((r) => r.amplitude),
                  name: "echo rejected", mode: "markers",
                  marker: { color: c.bad, size: 11, symbol: "x" },
                  text: rejected.map((r) => r.reason),
                  hovertemplate: "%{x:.2f} ps<br>%{text}<extra></extra>" });
  }
  Plotly.react($("time-plot"), traces, Object.assign(base(c), {
    margin: { l: 55, r: 15, t: 28, b: 42 },
    xaxis: axis(c, { title: { text: "light time (ps)" } }),
    yaxis: axis(c, { title: { text: "signal (V)" } }),
    legend: { orientation: "h", y: 1.14, x: 0 },
    shapes: buildShapes(p, windowPs, rolloffPs),
    hovermode: "closest",
    dragmode: "zoom",
  }), CONFIG);
}

function spectrumPlot(p) {
  lastSpectrum = p;
  // Unhide before drawing, so the first draw already knows how much room it has.
  $("spectrum-plot").hidden = false;
  const c = theme();
  Plotly.react($("spectrum-plot"), [
    { x: p.freq_thz, y: p.n, name: "n", mode: "lines", line: { color: c.accent, width: 1.4 } },
    { x: p.freq_thz, y: p.alpha, name: "α", mode: "lines", yaxis: "y2",
      line: { color: c.warn, width: 1.4 } },
  ], Object.assign(base(c), {
    margin: { l: 60, r: 15, t: 20, b: 42 },
    // Both panes on one frequency axis, drawn once under the lower pane, so zooming one
    // zooms the other and no tick labels sit between them.
    grid: { rows: 2, columns: 1, pattern: "coupled", roworder: "top to bottom", ygap: 0.12 },
    xaxis: axis(c, { title: { text: "frequency (THz)" }, range: p.band_thz }),
    yaxis: axis(c, { title: { text: "n" } }),
    yaxis2: axis(c, { title: { text: "α (cm<sup>-1</sup>)" } }),
    showlegend: false,
    hovermode: "x unified",
  }), CONFIG);
}

let lastWindow = null;
let lastSpectrum = null;

// The desktop can change theme while the program is open, which on a machine that
// switches at dusk happens in the middle of a session rather than between them.
function redrawForTheme() {
  if (lastTimePayload && lastWindow) timePlot(lastTimePayload, lastWindow[0], lastWindow[1]);
  if (lastSpectrum) spectrumPlot(lastSpectrum);
}

// ------------------------------------------------------------------------------ the theme
/* Light or dark, and which of them is on screen.
 *
 * The choice is one attribute, `data-theme` on the html element, and the stylesheet
 * reads it. Absent means the operating system decides, which is where the program
 * starts, where it stays until the pill is pressed, and where the next run starts
 * again: the override lasts as long as the window and is not written down anywhere.
 *
 * That is deliberate rather than unfinished. Nothing is applied here on load, so the
 * first paint is whatever the desktop asked for and is already correct. A program that
 * restored a saved choice would have to get it into the markup before that paint,
 * because a page that renders light and corrects itself a frame later shows the white
 * flash that a person who chooses dark is trying to get away from. */
function darkIsShowing() {
  const chosen = document.documentElement.dataset.theme;
  if (chosen) return chosen === "dark";
  const query = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)");
  return Boolean(query && query.matches);
}

function applyTheme() {
  const button = $("theme-toggle");
  if (button) button.setAttribute("aria-checked", String(darkIsShowing()));
}

function toggleTheme() {
  document.documentElement.dataset.theme = darkIsShowing() ? "light" : "dark";
  applyTheme();
  // The plots took their colours from the stylesheet when they were drawn, and
  // changing the variables does not reach a drawing that already exists.
  redrawForTheme();
}

// ----------------------------------------------------------------------------- the checks
// Every reading, from every step, in the rail at once, so choosing a step can never
// close over a problem. A reading that is not "ok" is a button, and the button is the
// remedy: it goes to the step, focuses the field the reading names and pulses it.
const readings = { signal: [], window: [], thickness: [], extract: [] };
const STEP_OF_FIELD = {};

function drawChecks() {
  const list = $("check-list");
  list.textContent = "";
  for (const step of STEPS) {
    for (const r of readings[step]) {
      const item = document.createElement("li");
      const button = document.createElement("button");
      button.type = "button";
      button.className = `reading ${STATE_CLASS[r.state] ?? "absent"}`.trim();
      if (r.worse) button.title = `Worse with ${r.worse}`;
      button.disabled = !r.field;
      if (r.field) {
        STEP_OF_FIELD[r.field] = step;
        button.addEventListener("click", () => goToField(r.field, r.state));
      }
      const mark = document.createElement("span");
      mark.className = "mark";
      mark.textContent = MARKS[r.state] || MARKS.unknown;
      const body = document.createElement("span");
      body.className = "what2";
      const label = document.createElement("span");
      label.textContent = r.label;
      const value = document.createElement("span");
      value.className = "val";
      value.textContent = r.value;
      body.append(label, value);
      if (r.worse && (r.state === "warn" || r.state === "bad")) {
        const worse = document.createElement("span");
        worse.className = "worse";
        worse.textContent = `worse with ${r.worse}`;
        body.append(worse);
      }
      button.append(mark, body);
      item.append(button);
      list.append(item);
    }
  }
}

// Where a flagged reading sends you. The field is focused when it arrives, so the
// focus ring is already there and a second ring on top of it reads as a smear. The
// ring itself alternates instead and ends on the focus colour, so it is one mark
// changing rather than two competing.
function goToField(field, state) {
  const step = STEP_OF_FIELD[field];
  if (step) goTo(step);
  const el = $(field);
  if (!el) return;
  el.scrollIntoView({ behavior: "smooth", block: "center" });
  el.classList.remove("glow", "is-bad");
  void el.offsetWidth;
  el.classList.add("glow");
  if (state === "bad") el.classList.add("is-bad");
  el.focus({ preventScroll: true });
}

// ---------------------------------------------------------------------------- the steps
let current = "signal";

function goTo(step) {
  current = step;
  for (const button of document.querySelectorAll(".step")) {
    button.classList.toggle("is-on", button.dataset.step === step);
  }
  for (const panel of document.querySelectorAll(".panel")) {
    panel.classList.toggle("is-on", panel.dataset.panel === step);
  }
  // On the last step there is no next, and the run button is what takes its place,
  // so the primary action stays where it was rather than sitting beside a dead one.
  // Back stays visible and disabled on the first step, so nothing shifts sideways.
  const at = STEPS.indexOf(step);
  $("prev").disabled = at === 0;
  $("next").hidden = at === STEPS.length - 1;
  $("run").hidden = at !== STEPS.length - 1;
  $("foot-where").textContent = `step ${at + 1} of ${STEPS.length}`;
}

// ---------------------------------------------------------------------------- the window
let windowOverridden = false;
let suggestedWindow = [null, null];
let traceSpan = null;

function setWindowOrigin(what) {
  $("window-origin").textContent = `showing a value that is ${what}`;
  $("window-auto").hidden = !windowOverridden;
}

function showWindow(windowPs) {
  $("window_start_ps").value = windowPs[0].toFixed(2);
  $("window_end_ps").value = windowPs[1].toFixed(2);
  $("window_start_slide").value = windowPs[0];
  $("window_end_slide").value = windowPs[1];
}

// Moving either control is what takes the window off the suggestion. A control that
// has to be unlocked before it answers is a control that looks broken.
function windowChanged(from) {
  windowOverridden = true;
  const start = Number(from === "slide" ? $("window_start_slide").value : $("window_start_ps").value);
  const end = Number(from === "slide" ? $("window_end_slide").value : $("window_end_ps").value);
  showWindow([start, end]);
  setWindowOrigin("set by hand");
  previewWindow([start, end], Number($("t_rolloff_ps").value));
  schedule();
}

function useSuggestedWindow() {
  windowOverridden = false;
  showWindow(suggestedWindow);
  setWindowOrigin("suggested");
  previewWindow(suggestedWindow, Number($("t_rolloff_ps").value));
  schedule();
}

// ------------------------------------------------------------------------------- the wire
async function call(method, url, body) {
  const options = { method };
  if (body !== undefined) {
    options.headers = { "Content-Type": "application/json" };
    options.body = JSON.stringify(body);
  }
  const response = await fetch(url, options);
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.detail || response.statusText);
  return payload;
}

function fail(message) {
  const box = $("error");
  box.textContent = message;
  box.hidden = false;
  say(message);
}

function clearFailure() {
  $("error").hidden = true;
}

let debounce = null;

function schedule() {
  clearTimeout(debounce);
  debounce = setTimeout(refresh, 250);
}

async function refresh() {
  await runSignal();
  await runThickness();
  drawChecks();
}

async function runSignal() {
  if (!$("file").value) return;
  try {
    const out = await call("POST", "/api/signal", form());
    clearFailure();
    readings.signal = out.readings;
    readings.window = out.window_readings;
    suggestedWindow = out.plot.suggested_ps;
    traceSpan = [out.plot.time_ps[0], out.plot.time_ps[out.plot.time_ps.length - 1]];
    for (const id of ["window_start_slide", "window_end_slide"]) {
      $(id).min = traceSpan[0];
      $(id).max = traceSpan[1];
      $(id).step = 0.05;
    }
    if (!windowOverridden) showWindow(out.plot.window_ps);
    setWindowOrigin(windowOverridden ? "set by hand" : "suggested");
    say(`signal and echoes: ${out.elapsed_ms} ms`);
    timePlot(out.plot, out.plot.window_ps, out.plot.t_rolloff_ps);
  } catch (error) {
    readings.signal = [];
    readings.window = [];
    fail(String(error.message || error));
  }
}

async function runThickness() {
  if (!$("file").value) return;
  try {
    const out = await call("POST", "/api/thickness", form());
    readings.thickness = out.readings;
    if (form().thickness_source === "spectrum" && out.spectrum_um !== null) {
      $("thickness_mm").value = (out.spectrum_um / 1e3).toFixed(4);
      $("thickness-origin").textContent = "showing a value that is from the spectrum";
    } else {
      $("thickness-origin").textContent = "showing a value that is measured";
    }
  } catch (error) {
    readings.thickness = [];
    fail(String(error.message || error));
  }
}

// ------------------------------------------------------------------------------ the run
let currentJob = null;

async function run() {
  $("run").disabled = true;
  $("stop").disabled = false;
  clearFailure();
  try {
    const started = await call("POST", "/api/jobs", form());
    currentJob = started.id;
    let job;
    do {
      await new Promise((resolve) => setTimeout(resolve, POLL_MS));
      job = await call("GET", `/api/jobs/${currentJob}`);
      takeServerLines(job);
    } while (job.status === "running");

    if (job.status === "done") {
      readings.extract = job.result.readings;
      spectrumPlot(job.result.plot);
      drawChecks();
    } else if (job.status === "failed") {
      readings.extract = [];
      fail(job.error);
    }
  } catch (error) {
    fail(String(error.message || error));
  } finally {
    currentJob = null;
    $("run").disabled = false;
    $("stop").disabled = true;
  }
}

// ------------------------------------------------------------------------------ the shell
// Resizing the log by its own border. The floor is five lines measured from the box
// rather than a number picked to look about right, so it cannot collapse to one line
// on a different font or zoom.
/* Plotly draws at the size the box was when it drew, and `responsive` only watches
   the window. Every other thing that changes the box is invisible to it: dragging the
   log taller, the spectrum appearing beside the traces, the panel above growing a row.
   The symptom is not a small plot, it is an oversized one painting over the footer and
   the log, which is why it read as those being transparent. */
function mountPlotResize() {
  if (typeof ResizeObserver === "undefined") return;
  const observer = new ResizeObserver((entries) => {
    for (const entry of entries) {
      if (entry.target.offsetParent !== null) Plotly.Plots.resize(entry.target);
    }
  });
  for (const id of ["time-plot", "spectrum-plot"]) observer.observe($(id));
}

function mountGrip() {
  const canvas = document.querySelector(".canvas");
  const grip = $("grip");
  const head = document.querySelector(".console-head");
  if (!canvas || !grip || !head) return;

  const floor = () => {
    const style = getComputedStyle(logBox);
    const line = parseFloat(style.lineHeight) || 20;
    const pad = parseFloat(style.paddingTop) + parseFloat(style.paddingBottom);
    return 5 * line + pad + head.offsetHeight;
  };
  const apply = (height) => {
    const ceiling = Math.max(floor(), canvas.clientHeight * 0.7);
    canvas.style.setProperty("--log-h", `${Math.min(Math.max(height, floor()), ceiling)}px`);
  };

  let startY = 0;
  let startHeight = 0;
  grip.addEventListener("pointerdown", (event) => {
    startY = event.clientY;
    startHeight = document.querySelector(".console").offsetHeight;
    grip.setPointerCapture(event.pointerId);
    grip.classList.add("dragging");
    document.body.classList.add("resizing");
  });
  grip.addEventListener("pointermove", (event) => {
    if (!grip.hasPointerCapture(event.pointerId)) return;
    apply(startHeight - (event.clientY - startY));   // dragging up makes it taller
  });
  const stop = (event) => {
    if (grip.hasPointerCapture(event.pointerId)) grip.releasePointerCapture(event.pointerId);
    grip.classList.remove("dragging");
    document.body.classList.remove("resizing");
  };
  grip.addEventListener("pointerup", stop);
  grip.addEventListener("pointercancel", stop);
}

// What produced this, in the masthead and as the first line of the log. A log is pasted into
// a bug report, so the build travels with it, and it is written again after a clear so a
// copied log is never anonymous.
let buildId = "";

async function stamp() {
  try {
    buildId = (await call("GET", "/api/build")).build;
  } catch {
    buildId = "build unknown";
  }
  $("build").textContent = buildId;
  say(`phoeniks ${buildId}`);
}

async function loadFiles() {
  const payload = await call("GET", "/api/files");
  const select = $("file");
  for (const file of payload.files) {
    const option = document.createElement("option");
    option.value = file.name;
    option.textContent = file.name;
    option.dataset.thickness = file.thickness_m === null ? "" : file.thickness_m;
    select.append(option);
  }
  if (!payload.files.length) return;
  adoptFileThickness();
}

function adoptFileThickness() {
  const option = $("file").selectedOptions[0];
  if (option && option.dataset.thickness) {
    $("thickness_mm").value = (Number(option.dataset.thickness) * 1e3).toFixed(4);
  }
}

function mount() {
  for (const button of document.querySelectorAll(".step")) {
    button.addEventListener("click", () => goTo(button.dataset.step));
  }
  $("prev").addEventListener("click", () => goTo(STEPS[Math.max(0, STEPS.indexOf(current) - 1)]));
  $("next").addEventListener("click",
    () => goTo(STEPS[Math.min(STEPS.length - 1, STEPS.indexOf(current) + 1)]));
  $("run").addEventListener("click", run);
  $("stop").addEventListener("click", () => {
    if (currentJob) call("DELETE", `/api/jobs/${currentJob}`);
  });

  $("file").addEventListener("change", () => {
    windowOverridden = false;
    adoptFileThickness();
    schedule();
  });
  for (const id of ["echo_n_min", "echo_n_max", "max_echoes", "thickness_mm",
                    "t_rolloff_ps", "freq_low_floor_thz", "n_min", "n_max"]) {
    $(id).addEventListener("input", schedule);
  }
  $("thickness_method").addEventListener("change", schedule);
  for (const radio of document.querySelectorAll('input[name="thickness_source"]')) {
    radio.addEventListener("change", schedule);
  }
  for (const id of ["window_start_ps", "window_end_ps"]) {
    $(id).addEventListener("input", () => windowChanged("field"));
  }
  for (const id of ["window_start_slide", "window_end_slide"]) {
    $(id).addEventListener("input", () => windowChanged("slide"));
  }
  $("window-auto").addEventListener("click", useSuggestedWindow);

  $("copy-log").addEventListener("click", async () => {
    await navigator.clipboard.writeText(lines.join("\n"));
    say("log copied");
  });

  // A real save dialog when there is a window to ask, and a browser download when
  // there is not. The OS webview opens a blob URL inline instead of offering to save
  // it, so the two cases genuinely need different code.
  $("save-log").addEventListener("click", async () => {
    const stamp = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19);
    const name = `phoeniks-${stamp}.log`;
    const text = `${lines.join("\n")}\n`;
    const api = window.pywebview && window.pywebview.api;
    if (api && api.save_text) {
      const saved = await api.save_text(name, text);
      say(saved ? `log saved as ${saved}` : "save canceled");
      return;
    }
    const link = Object.assign(document.createElement("a"), {
      href: URL.createObjectURL(new Blob([text], { type: "text/plain" })),
      download: name,
    });
    link.click();
    URL.revokeObjectURL(link.href);
    say(`log saved as ${name}`);
  });

  $("clear-log").addEventListener("click", () => {
    lines.length = 0;
    logBox.textContent = "";
    say(`phoeniks ${buildId}`);
  });

  mountGrip();
  mountPlotResize();
  $("theme-toggle").addEventListener("click", toggleTheme);
  applyTheme();

  const dark = window.matchMedia("(prefers-color-scheme: dark)");
  // addEventListener rather than the deprecated addListener, and guarded because a
  // stub page in the tests has neither.
  if (dark && dark.addEventListener) {
    dark.addEventListener("change", () => {
      // Only while nothing is pinned. With a choice in force the stylesheet does not
      // move when the desktop does, so neither the pill nor the plots should either.
      if (document.documentElement.dataset.theme) return;
      applyTheme();
      redrawForTheme();
    });
  }
  goTo("signal");
  stamp().then(loadFiles).then(refresh);
}

if (typeof document !== "undefined" && document.getElementById("log")) mount();
