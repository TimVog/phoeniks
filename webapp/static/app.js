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
const STEPS = ["load", "preprocess", "signal", "window", "thickness", "extract", "save"];
const SLOTS = ["reference", "sample"];
// Picoseconds per unit, for stating an axis the way the plots show it.
const PS_PER = { fs: 1e-3, ps: 1, ns: 1e3, s: 1e12 };
const POLL_MS = 300;

const logBox = $("log");

// It holds what the program did rather than what it drew, because it exists to be pasted
// into a message. Server lines arrive already scrubbed of absolute paths; client lines are
// written here and never contain one.
const lines = [];
let serverLinesShown = 0;

function say(message) {
  lines.push(`${new Date().toTimeString().slice(0, 8)}  ${message}`);
  if (!logBox) return;   // the stub page in the tests has none
  logBox.textContent = lines.join("\n");
  logBox.scrollTop = logBox.scrollHeight;
}

// Where the current pair of traces sits in the log, so a saved run carries its own part
// and not the whole sitting. Indices into lines, which only grows until "clear log".
// pairFrom: the first line of this pair. loadEnd: where its first run began, null before
// one. savedUpTo: the end of the last save. savedRuns: what was saved from this pair.
const logMarks = { pairFrom: 0, loadEnd: null, savedUpTo: 0, savedRuns: [] };

// The log a run is saved with: the build line, how this pair was loaded, a note naming the
// runs saved before it, and everything since the last save. Line 0 is the build line.
function runLog(lines, marks) {
  const load = lines.slice(Math.max(marks.pairFrom, 1), marks.loadEnd ?? lines.length);
  const recent = lines.slice(Math.max(marks.loadEnd ?? lines.length, marks.savedUpTo, 1));
  const note = marks.savedRuns.length
    ? [`(the runs before, ${marks.savedRuns.join(", ")}, hold their own part of this log)`]
    : [];
  return [...lines.slice(0, 1), ...load, ...note, ...recent].join("\n") + "\n";
}

function takeServerLines(job) {
  for (const line of job.log.slice(serverLinesShown)) lines.push(line);
  serverLinesShown = job.log.length;
  logBox.textContent = lines.join("\n");
  logBox.scrollTop = logBox.scrollHeight;
}

// One place that reads the screen, so nothing else has to know which control a value
// came from or what it is called on the wire.
function form() {
  const number = (id) => Number($(id).value);
  const body = {
    reference: spec("reference"),
    sample: spec("sample"),
    // The thickness in force, null while there is none, and where it came from.
    thickness_mm: thicknessInForce(),
    thickness_origin: thicknessInForce() === null ? null
      : source() === "spectrum" ? "spectrum" : enteredFromHeader ? "sample file header" : "typed",
    entered_mm: enteredMm(),
    spectrum_mm: computedMm,
    compute_spectrum: false,
    echo_n_min: number("echo_n_min"),
    echo_n_max: number("echo_n_max"),
    max_echoes: number("max_echoes"),
    max_frequency_thz: number("max_frequency_thz"),
    n_min: number("n_min"),
    n_max: number("n_max"),
    t_rolloff_ps: number("t_rolloff_ps"),
    freq_low_floor_thz: $("freq_low_floor_thz").value === "" ? null : number("freq_low_floor_thz"),
    thickness_source: source(),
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
  if (!p.main_pulse_ps) return [];
  const shapes = windowPs ? [marker(windowPs[0], c.ink, "solid", true),
                             marker(windowPs[1], c.ink, "solid", true)] : [];
  if (p.search_ps) {
    shapes.push(band(p.search_ps.start, p.search_ps.end_full, tint(c.accent, 0.07)));
    shapes.push(marker(p.search_ps.end_first, c.accent, "dash"));
  }
  shapes.push(band(p.main_pulse_ps[0], p.main_pulse_ps[1], tint(c.muted, 0.22)));
  if (!windowPs) return shapes;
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
  if (!lastTimePayload || !lastTimePayload.echo_times_ps) return;
  Plotly.relayout($("time-plot"), { shapes: buildShapes(lastTimePayload, windowPs, rolloffPs) });
}

// The time plot shows what the steps up to the one on screen have found: the traces from
// preprocessing on, the echo search from the echo step on, the window from its own step on.
function drawTime() {
  const at = STEPS.indexOf(current);
  if (lastEchoPayload && at >= STEPS.indexOf("signal")) {
    const withWindow = at >= STEPS.indexOf("window") && done.has("window");
    const windowPs = withWindow
      ? [Number($("window_start_ps").value), Number($("window_end_ps").value)] : null;
    timePlot(lastEchoPayload, windowPs, Number($("t_rolloff_ps").value));
  } else if (lastTracePayload && at >= STEPS.indexOf("preprocess")) {
    timePlot(lastTracePayload, null, 0);
  } else if (lastLoadedPayload) {
    timePlot(lastLoadedPayload, null, 0);
  } else if (lastTimePayload) {
    lastTimePayload = null;
    if (Plotly.purge) Plotly.purge($("time-plot"));
  }
}

/* The plot is read and never edited. Two attempts at editing it were both worse:
 * Plotly's editable shapes give a line corner handles it can be tilted by, and a
 * sweep to set the window is modal, so a drag meant different things at different
 * moments. The window has its own sliders, and a drag here always zooms. */
function timePlot(p, windowPs, rolloffPs) {
  lastTimePayload = p;
  lastWindow = [windowPs, rolloffPs];
  const c = theme();
  // As loaded, each trace has its own time axis. From preprocessing on they share one.
  const traces = [
    { x: p.reference_time_ps || p.time_ps, y: p.reference, name: "reference", mode: "lines",
      line: { color: c.muted, width: 1.2 } },
    { x: p.sample_time_ps || p.time_ps, y: p.sample, name: "sample", mode: "lines",
      line: { color: c.accent, width: 1.4 } },
  ];
  if (p.residual) {
    traces.push({ x: p.time_ps, y: p.residual, name: "residual", mode: "lines",
                  line: { color: c.third, width: 1, dash: "dot" }, visible: "legendonly" });
  }
  if (p.echo_times_ps && p.echo_times_ps.length) {
    traces.push({ x: p.echo_times_ps, y: p.echo_amplitudes, name: "echo found",
                  mode: "markers", marker: { color: c.good, size: 10, symbol: "diamond" } });
  }
  const rejected = (p.rejected || []).filter((r) => r.time_ps !== null);
  if (rejected.length) {
    traces.push({ x: rejected.map((r) => r.time_ps), y: rejected.map((r) => r.amplitude),
                  name: "echo rejected", mode: "markers",
                  marker: { color: c.bad, size: 11, symbol: "x" },
                  text: rejected.map((r) => r.reason),
                  hovertemplate: "%{x:.2f} ps<br>%{text}<extra></extra>" });
  }
  Plotly.react($("time-plot"), traces, Object.assign(base(c), {
    margin: { l: 55, r: 15, t: 28, b: 42 },
    xaxis: axis(c, { title: { text: "Light time (ps)" } }),
    yaxis: axis(c, { title: { text: "Signal (V)" } }),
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
    xaxis: axis(c, { title: { text: "Frequency (THz)" }, range: p.band_thz }),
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

// The readings of every step that has run, in the rail at once, so choosing a step can never
// close over a problem. A step that has not run has none: what was not checked is not
// listed. A reading that is not "ok" is a button, and the button is the remedy: it goes to
// the step, focuses the field the reading names and pulses it.
const readings = { load: [], preprocess: [], signal: [], window: [], thickness: [], extract: [],
                   save: [] };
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

let current = "load";

// The steps that have run on the inputs as they are now. A step runs when it is entered, so
// nothing is computed, or written to the log, before the person gets there. Changing an
// input of a step takes every later step out of here again, and its results off the screen.
const done = new Set();
const ENTER = {
  preprocess: () => runPreprocess(),
  signal: () => runSignal(),
  window: () => runWindow(),
  thickness: () => runThickness(),
  extract: () => runBounds(),
};

// A step being entered, so a second click while it runs does not run it, and log it, twice.
const entering = {};

async function enter(step) {
  if (done.has(step)) return;
  if (!entering[step]) {
    entering[step] = (async () => {
      if (!ENTER[step] || await ENTER[step]()) done.add(step);
    })().finally(() => { delete entering[step]; });
  }
  await entering[step];
  updateRail();
}

function clearAfter(step) {
  const later = STEPS.slice(STEPS.indexOf(step) + 1);
  for (const s of later) {
    done.delete(s);
    readings[s] = [];
  }
  if (later.includes("signal")) lastEchoPayload = null;
  if (later.includes("window")) lastWindowLine = null;
  if (later.includes("thickness")) forgetComputed();
  if (later.includes("extract")) {
    lastResult = null;
    lastSpectrum = null;
    $("spectrum-plot").hidden = true;
  }
  drawChecks();
  drawTime();
  updateRail();
}

// A step can be chosen once every step before it has run, and the save step once there is
// a result to save.
function reachable(step) {
  if (step === "load") return true;
  if (!loaded()) return false;
  if (step === "save" && !lastResult) return false;
  if (STEPS.indexOf(step) > STEPS.indexOf("thickness") && thicknessInForce() === null) return false;
  return STEPS.slice(1, STEPS.indexOf(step)).every((s) => done.has(s));
}

function goTo(step) {
  if (!reachable(step)) return;
  current = step;
  for (const button of document.querySelectorAll(".step")) {
    button.classList.toggle("is-on", button.dataset.step === step);
  }
  for (const panel of document.querySelectorAll(".panel")) {
    panel.classList.toggle("is-on", panel.dataset.panel === step);
  }
  // The run button stands beside next on the extraction step, and next opens once there is
  // a result to save. The save step has its own button in the panel, so the footer there
  // only goes back. Back stays visible and disabled on the first step, so nothing shifts.
  const at = STEPS.indexOf(step);
  $("prev").disabled = at === 0;
  $("next").hidden = at === STEPS.length - 1;
  $("run").hidden = step !== "extract";
  updateRail();
  $("foot-where").textContent = `step ${at + 1} of ${STEPS.length}`;
  drawTime();
  enter(step).then(drawTime);
}

// One slot per trace. What the server said about the file, and what the person chose from
// it: which column is time, which is the amplitude, and the time unit, confirmed.
const slots = { reference: null, sample: null };

function spec(role) {
  const s = slots[role];
  if (!s) return null;
  return { sha256: s.preview.sha256, time: s.time, signal: s.signal, time_unit: s.unit };
}

function slotReady(role) {
  const s = slots[role];
  return Boolean(s && s.time !== null && s.signal !== null && s.confirmed);
}

function loaded() {
  return SLOTS.every(slotReady);
}

function updateRail() {
  for (const button of document.querySelectorAll(".step")) {
    button.disabled = !reachable(button.dataset.step);
  }
  const following = STEPS[STEPS.indexOf(current) + 1];
  $("next").disabled = following === undefined || !reachable(following)
    || (current !== "load" && current !== "extract" && !done.has(current));
}

// Shown in the slot it belongs to, and written to the log as well, because a log pasted
// into a message is often all there is to go on.
function slotError(role, message) {
  $(`${role}-error`).textContent = message;
  $(`${role}-error`).hidden = !message;
  if (message) say(`${role}: ${message}`);
}

async function readInto(role, body) {
  slotError(role, "");
  try {
    adopt(role, await call("POST", "/api/parse", { slot: role, ...body }), "data" in body);
  } catch (error) {
    slotError(role, String(error.message || error));
  }
}

function adopt(role, preview, fromFile) {
  // A file loaded after a run on the pair before starts a new measurement in the log.
  if (logMarks.loadEnd !== null) {
    say("new measurement, the log of its saved runs starts here");
    Object.assign(logMarks, { pairFrom: lines.length - 1, loadEnd: null, savedUpTo: 0,
                              savedRuns: [] });
  }
  // A time unit the file does not state stays empty until the person chooses one.
  const declared = preview.time_unit !== null;
  slots[role] = { preview, time: preview.time, signal: preview.signal,
                  unit: declared ? preview.time_unit : "", confirmed: declared };
  $(`${role}-paste`).hidden = true;
  drawSlot(role);
  say(`${role}: ${preview.name}, ${preview.rows} rows`);
  if (declared) say(`${role}: time unit ${preview.time_unit}, from the file`);
  if (role === "sample") {
    takeStatedThickness(preview);
    suggestSessionName(fromFile ? preview.name : "");
  }
  sayAxis(role);
  loadChanged();
}

// The thickness step's two sources. The entered value is typed, or taken from the sample
// file's header until someone types over it. The computed one is what the chosen method gave
// when it was asked, in mm, and null before that.
let enteredFromHeader = false;
let headerMm = null;
let computedMm = null;

function source() {
  const chosen = document.querySelector('input[name="thickness_source"]:checked');
  return chosen ? chosen.value : "spectrum";
}

// The entered value unrounded when it came from the header, which the field shows rounded.
function enteredMm() {
  const text = $("thickness_mm").value.trim();
  if (text === "") return null;
  return enteredFromHeader ? headerMm : Number(text);
}

function thicknessInForce() {
  return source() === "spectrum" ? computedMm : enteredMm();
}

function takeStatedThickness(preview) {
  const field = $("thickness_mm");
  const stated = preview.thickness_mm;
  if (stated === null) {
    // A thickness stated by the previous sample file does not belong to this one
    if (enteredFromHeader) {
      field.value = "";
      enteredFromHeader = false;
      headerMm = null;
      $("thickness-note").textContent = "";
      say("thickness cleared: this sample file states none");
    }
    return;
  }
  if (!enteredFromHeader && field.value.trim() !== "") {
    say(`sample: the file states ${stated.toFixed(4)} mm, the typed ${field.value} mm is kept`);
    return;
  }
  field.value = stated.toFixed(4);
  enteredFromHeader = true;
  headerMm = stated;
  $("thickness-note").textContent = "extracted from the file header";
  say(`thickness ${field.value} mm, from the sample file`);
}

// The time axis as the program understood it, in the log. A unit read wrongly shows up here
// as a span or a step that cannot be right, before anything is computed from it.
function sayAxis(role) {
  if (!slotReady(role)) return;
  const s = slots[role];
  const column = s.preview.columns[s.time];
  const [first, last] = column.ends.map((v) => v * PS_PER[s.unit]);
  const step = (last - first) / (s.preview.rows - 1);
  say(`${role}: time axis ${first.toFixed(2)} to ${last.toFixed(2)} ps, ` +
      `${s.preview.rows} points, step ${step.toPrecision(3)} ps`);
}

function loadChanged() {
  windowOverridden = false;
  lastLoadedPayload = null;
  lastTracePayload = null;
  // Nothing entered means the data has to say, so that is where the thickness step starts.
  if ($("thickness_mm").value.trim() === "") $("thickness_from_data").checked = true;
  clearAfter("load");
  if (loaded()) showLoaded();
}

function drawSlot(role) {
  const s = slots[role];
  const p = s.preview;
  $(`${role}-loaded`).hidden = false;
  $(`${role}-name`).textContent = p.name;
  $(`${role}-about`).textContent = `${p.rows} rows, ${p.separator} separated`;

  const notes = $(`${role}-notes`);
  notes.textContent = "";
  const note = (text) => {
    const item = document.createElement("li");
    item.textContent = text;
    notes.append(item);
  };
  if (p.converted) note("decimal commas read as points");
  for (const line of p.skipped) note(`skipped: ${line}`);
  for (const [key, value] of Object.entries(p.header)) {
    if (key !== "columns") note(`${key} = ${value}`);
  }

  // One dropdown above each column, the column's own name and unit under it, then its first
  // values, so a column is recognised by its numbers and not only by whoever named it.
  const roles = $(`${role}-roles`);
  const names = $(`${role}-colnames`);
  const head = $(`${role}-head`);
  roles.textContent = "";
  names.textContent = "";
  head.textContent = "";
  for (const column of p.columns) {
    const cell = document.createElement("th");
    const select = document.createElement("select");
    for (const choice of ["time", "amplitude", "ignore"]) {
      const option = document.createElement("option");
      option.value = choice;
      option.textContent = choice;
      select.append(option);
    }
    select.value = column.index === s.time ? "time"
      : column.index === s.signal ? "amplitude" : "ignore";
    select.addEventListener("change", () => chooseRole(role, column.index, select.value));
    cell.append(select);
    roles.append(cell);

    const name = document.createElement("th");
    name.textContent = column.name ? (column.unit ? `${column.name} (${column.unit})` : column.name)
      : "";
    names.append(name);
  }
  const rows = Math.max(...p.columns.map((c) => c.head.length));
  for (let i = 0; i < rows; i += 1) {
    const row = document.createElement("tr");
    for (const column of p.columns) {
      const cell = document.createElement("td");
      const value = column.head[i];
      cell.textContent = value === undefined ? "" : value === null ? "nan" : String(value);
      row.append(cell);
    }
    head.append(row);
  }

  const unit = $(`${role}-unit`);
  unit.value = s.unit;
  unit.classList.toggle("wants-answer", !s.confirmed);
  $(`${role}-unit-say`).textContent = !s.confirmed ? "not stated in the file, please choose"
    : p.time_unit === s.unit ? "as the file states" : "confirmed";
}

// A role taken by one column is given up by the column that had it, so there is always at
// most one time and one amplitude, and "ignore" is what the rest are.
function chooseRole(role, index, choice) {
  const s = slots[role];
  if (s.time === index) s.time = null;
  if (s.signal === index) s.signal = null;
  if (choice === "time") s.time = index;
  if (choice === "amplitude") s.signal = index;
  drawSlot(role);
  if (choice === "time") sayAxis(role);
  loadChanged();
}

function confirmUnit(role) {
  const s = slots[role];
  if (!s) return;
  s.unit = $(`${role}-unit`).value;
  s.confirmed = s.unit !== "";
  drawSlot(role);
  say(`${role}: time unit ${s.unit}, confirmed by user`);
  sayAxis(role);
  loadChanged();
}

function toBase64(buffer) {
  const bytes = new Uint8Array(buffer);
  let binary = "";
  for (let i = 0; i < bytes.length; i += 0x8000) {
    binary += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
  }
  return btoa(binary);
}

// The bytes go to the server undecoded, so it decodes them with the library's own rule and
// the checksum is that of the file. A FileReader decoding text would replace what it cannot
// read, and a file that is not UTF-8 would be misread instead of refused.
async function readFile(role, file) {
  await readInto(role, { name: file.name, data: toBase64(await file.arrayBuffer()) });
}

// A real open dialog in the window. In a browser the file input stands in for it.
async function openFile(role) {
  const api = window.pywebview && window.pywebview.api;
  if (api && api.open_text) {
    const chosen = await api.open_text();
    if (chosen) await readInto(role, chosen);
    return;
  }
  const input = $("file-input");
  input.dataset.slot = role;
  input.value = "";
  input.click();
}

function readPasted(role) {
  if ($(`${role}-one-column`).checked) {
    readInto(role, { name: `pasted ${role}`, time_text: $(`${role}-time-text`).value,
                     signal_text: $(`${role}-signal-text`).value });
  } else {
    readInto(role, { name: `pasted ${role}`, text: $(`${role}-text`).value });
  }
}

async function loadExamples() {
  const payload = await call("GET", "/api/examples");
  const select = $("example");
  for (const name of payload.examples) {
    const option = document.createElement("option");
    option.value = name;
    option.textContent = name;
    select.append(option);
  }
  $("load-example").disabled = !payload.examples.length;
}

async function loadExample() {
  try {
    const both = await call("POST", "/api/example", { name: $("example").value });
    for (const role of SLOTS) {
      slotError(role, "");
      adopt(role, both[role], true);
    }
  } catch (error) {
    fail(String(error.message || error));
  }
}

function mountLoad() {
  for (const role of SLOTS) {
    $(`${role}-open`).addEventListener("click", () => openFile(role));
    $(`${role}-paste-toggle`).addEventListener("click", () => {
      $(`${role}-paste`).hidden = !$(`${role}-paste`).hidden;
    });
    $(`${role}-one-column`).addEventListener("change", () => {
      const one = $(`${role}-one-column`).checked;
      $(`${role}-pair`).hidden = !one;
      $(`${role}-text`).hidden = one;
    });
    $(`${role}-read`).addEventListener("click", () => readPasted(role));
    $(`${role}-unit`).addEventListener("change", () => confirmUnit(role));

    const drop = $(`${role}-drop`);
    drop.addEventListener("dragover", (event) => {
      event.preventDefault();
      drop.classList.add("over");
    });
    drop.addEventListener("dragleave", () => drop.classList.remove("over"));
    drop.addEventListener("drop", (event) => {
      event.preventDefault();
      drop.classList.remove("over");
      const file = event.dataTransfer.files[0];
      if (file) readFile(role, file);
    });
  }
  $("file-input").addEventListener("change", () => {
    const file = $("file-input").files[0];
    if (file) readFile($("file-input").dataset.slot, file);
  });
  $("load-example").addEventListener("click", loadExample);
  updateRail();
}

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
  changed("window");
}

function useSuggestedWindow() {
  windowOverridden = false;
  showWindow(suggestedWindow);
  setWindowOrigin("suggested");
  previewWindow(suggestedWindow, Number($("t_rolloff_ps").value));
  changed("window");
}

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

// An input of a step changed: every later step's result goes, and the step itself runs again
// once the typing stops. Its fields are on its own panel, so it is the step on screen.
function changed(step) {
  clearAfter(step);
  done.delete(step);
  clearTimeout(debounce);
  debounce = setTimeout(() => enter(step).then(drawTime), 250);
}

async function attempt(work) {
  try {
    await work();
    clearFailure();
    drawChecks();
    return true;
  } catch (error) {
    fail(String(error.message || error));
    return false;
  }
}

// The traces as preprocessing left them, and the echo search on them. Kept apart because
// each step draws only what has been found up to it.
let lastLoadedPayload = null;
let lastTracePayload = null;
let lastEchoPayload = null;

// The traces as they were read, for the Load step's plot. Loading was logged line by line
// already, and this computes nothing, so it writes nothing to the log.
async function showLoaded() {
  try {
    lastLoadedPayload = (await call("POST", "/api/loaded", form())).plot;
    drawTime();
  } catch (error) {
    fail(String(error.message || error));
  }
}

function runPreprocess() {
  return attempt(async () => {
    readings.preprocess = [];
    const out = await call("POST", "/api/preprocess", form());
    readings.preprocess = out.readings;
    lastTracePayload = out.plot;
    for (const r of out.readings) say(`preprocessing, ${r.label.toLowerCase()}: ${r.value}`);
    say(`preprocessing computed in ${out.elapsed_ms} ms`);
  });
}

function runSignal() {
  return attempt(async () => {
    readings.signal = [];
    const out = await call("POST", "/api/signal", form());
    readings.signal = out.readings;
    lastEchoPayload = out.plot;
    const found = out.readings.find((r) => r.id === "echo.count" || r.id === "echo.resolution");
    say(`echo analysis: ${found ? found.value : "done"} (computed in ${out.elapsed_ms} ms)`);
    // What the first echo implies, the rough values the later steps are compared against
    for (const r of out.readings.filter((x) => x.id === "echo.index" || x.id === "echo.estimate")) {
      say(`echo analysis, ${r.label.toLowerCase()}: ${r.value}`);
    }
  });
}

// The window is the echo analysis's suggestion until a person moves it. The same request as
// the echo step, which the server answers from its cache, with the window in force.
let lastWindowLine = null;

function runWindow() {
  return attempt(async () => {
    readings.window = [];
    const out = await call("POST", "/api/signal", form());
    readings.window = out.window_readings;
    lastEchoPayload = out.plot;
    suggestedWindow = out.plot.suggested_ps;
    traceSpan = [out.plot.time_ps[0], out.plot.time_ps[out.plot.time_ps.length - 1]];
    for (const id of ["window_start_slide", "window_end_slide"]) {
      $(id).min = traceSpan[0];
      $(id).max = traceSpan[1];
      $(id).step = 0.05;
    }
    if (!windowOverridden) showWindow(out.plot.window_ps);
    const origin = windowOverridden ? "set by hand" : "suggested";
    setWindowOrigin(origin);
    const [start, end] = out.plot.window_ps;
    const line = `window ${start.toFixed(2)} to ${end.toFixed(2)} ps, ${origin}, roll-off ` +
                 `${out.plot.t_rolloff_ps} ps, band floor ${$("freq_low_floor_thz").value} THz`;
    if (line !== lastWindowLine) say(line);
    lastWindowLine = line;
  });
}

// Entering the step compares what is there, the entered value against the echo's estimate.
// The method runs only when compute is pressed.
function runThickness(compute = false) {
  return attempt(async () => {
    readings.thickness = [];
    const out = await call("POST", "/api/thickness", { ...form(), compute_spectrum: compute });
    readings.thickness = out.readings;
    if (!compute) return;
    computedMm = out.spectrum_um === null ? null : out.spectrum_um / 1e3;
    $("thickness-computed").textContent = computedMm === null
      ? `no Fabry-Perot peak found (${out.method})`
      : `${computedMm.toFixed(4)} mm, ${out.method}`;
    sayThickness(computedMm === null
      ? `thickness from the spectrum: no Fabry-Perot peak found (${out.method})`
      : `thickness ${computedMm.toFixed(4)} mm, from the spectrum (${out.method})`);
  });
}

function forgetComputed() {
  computedMm = null;
  lastThicknessLine = null;
  $("thickness-computed").textContent = "";
}

async function computeThickness() {
  $("thickness_from_data").checked = true;
  clearAfter("thickness");
  forgetComputed();
  if (await runThickness(true)) done.add("thickness");
  updateRail();
}

// Entering the extraction: the optimizer bounds against the echo's index, before any fit.
// Kept apart from what a run reports, which joins them below.
let boundsReadings = [];

function runBounds() {
  return attempt(async () => {
    boundsReadings = [];
    readings.extract = [];
    boundsReadings = (await call("POST", "/api/bounds", form())).readings;
    readings.extract = [...boundsReadings];
  });
}

// Each thickness line once, not on every refresh that arrives at the same answer.
let lastThicknessLine = null;

function sayThickness(line) {
  if (line !== lastThicknessLine) say(line);
  lastThicknessLine = line;
}

// The last extraction: the result file, the traces it was computed from, and the run it
// was saved as, if it was.
let lastResult = null;
// The session this sitting last saved into, so the button can say it adds a run to it.
let savedSession = null;
// Where the name field's value came from: "file", "user" or null. A typed name is kept.
let nameFrom = null;
const FOLDER_KEY = "phoeniks.save.folder";

// The sample file's name without its extension, "coc/sample.csv" giving "coc_sample". A
// paste has no name to offer, and the field stays empty.
function suggestSessionName(fileName) {
  if (nameFrom === "user") return;
  $("save-name").value = fileName.replace(/\.[^./]*$/, "").replaceAll("/", "_");
  nameFrom = fileName ? "file" : null;
}

function drawSave() {
  const same = savedSession !== null && savedSession.folder === $("save-folder").value.trim()
    && savedSession.name === $("save-name").value;
  const done = lastResult && lastResult.savedAs;
  $("save").disabled = !lastResult || Boolean(done);
  $("save").textContent = done ? `saved as ${lastResult.savedAs}`
    : same ? "save this run" : "save";
}

async function pickFolder() {
  // The native window has a folder dialog. A browser has none, and there the path is typed.
  const api = window.pywebview && window.pywebview.api;
  const chosen = api && api.pick_folder ? await api.pick_folder() : null;
  if (chosen) $("save-folder").value = chosen;
  else if (!api) say("no folder dialog in a browser, type the path");
  drawSave();
}

async function save() {
  if (!lastResult) return;
  const folder = $("save-folder").value.trim();
  if (!folder) {
    $("save-report").textContent = "choose a folder first";
    return;
  }
  const name = $("save-name").value;
  try {
    const out = await call("POST", "/api/save", {
      folder, name, reference: lastResult.reference, sample: lastResult.sample,
      result: lastResult.csv, log: runLog(lines, logMarks),
    });
    lastResult.savedAs = `${out.session}/runs/${out.run}`;
    logMarks.savedRuns.push(lastResult.savedAs);
    savedSession = { folder, name };
    try { localStorage.setItem(FOLDER_KEY, folder); } catch { /* remembered or not */ }
    // The session name only. The folder was chosen by a person and the log is written to be
    // pasted into a message.
    const wrote = out.new ? `new session ${out.session}, raw/ and runs/${out.run}`
      : `runs/${out.run} in ${out.session}`;
    say(`saved: ${wrote}`);
    logMarks.savedUpTo = lines.length;
    $("save-report").textContent = `saved: ${wrote}`;
  } catch (error) {
    const message = String(error.message || error);
    say(`not saved: ${message}`);
    $("save-report").textContent = `not saved: ${message}`;
  }
  drawSave();
}

let currentJob = null;

async function run() {
  $("run").disabled = true;
  $("stop").disabled = false;
  clearFailure();
  try {
    const request = form();
    if (logMarks.loadEnd === null) logMarks.loadEnd = lines.length;
    const started = await call("POST", "/api/jobs", request);
    currentJob = started.id;
    let job;
    do {
      await new Promise((resolve) => setTimeout(resolve, POLL_MS));
      job = await call("GET", `/api/jobs/${currentJob}`);
      takeServerLines(job);
    } while (job.status === "running");

    if (job.status === "done") {
      readings.extract = [...boundsReadings, ...job.result.readings];
      done.add("extract");
      spectrumPlot(job.result.plot);
      drawChecks();
      lastResult = { csv: job.result.csv, reference: request.reference, sample: request.sample,
                     savedAs: null };
      $("save-report").textContent = "";
      drawSave();
      updateRail();
      say("result not saved yet, the save step writes it");
    } else if (job.status === "failed") {
      readings.extract = [...boundsReadings];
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

// Resizing the log by its own border. The floor is two lines measured from the box rather
// than a number picked to look about right, so it stays two lines on any font or zoom. The
// log starts at that floor, leaving the height to the plots.
const LOG_LINES = 2;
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
    return LOG_LINES * line + pad + head.offsetHeight;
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

  apply(floor());
  // The window can be resized smaller than the log, so the floor is re-applied rather than
  // only checked while dragging.
  window.addEventListener("resize", () => apply(document.querySelector(".console").offsetHeight));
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

  mountLoad();
  // Each field belongs to one step.
  $("max_frequency_thz").addEventListener("input", () => changed("preprocess"));
  for (const id of ["n_min", "n_max"]) {
    $(id).addEventListener("input", () => changed("extract"));
  }
  for (const id of ["echo_n_min", "echo_n_max", "max_echoes"]) {
    $(id).addEventListener("input", () => changed("signal"));
  }
  for (const id of ["t_rolloff_ps", "freq_low_floor_thz"]) {
    $(id).addEventListener("input", () => changed("window"));
  }
  $("browse").addEventListener("click", pickFolder);
  $("save").addEventListener("click", save);
  $("save-folder").addEventListener("input", drawSave);
  $("save-name").addEventListener("input", () => {
    nameFrom = "user";
    drawSave();
  });
  try { $("save-folder").value = localStorage.getItem(FOLDER_KEY) || ""; } catch { /* none */ }
  // Clicking into the field is choosing it, whether to fill it or to type over the header's.
  $("thickness_mm").addEventListener("focus", () => {
    if ($("thickness_typed").checked) return;
    $("thickness_typed").checked = true;
    changed("thickness");
  });
  $("thickness_mm").addEventListener("input", () => {
    enteredFromHeader = false;
    $("thickness-note").textContent = "";
    changed("thickness");
  });
  $("thickness_method").addEventListener("change", () => {
    forgetComputed();
    changed("thickness");
  });
  $("thickness-compute").addEventListener("click", computeThickness);
  for (const radio of document.querySelectorAll('input[name="thickness_source"]')) {
    radio.addEventListener("change", () => changed("thickness"));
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
    // The marks pointed into the lines just dropped. What is left of this pair starts at 0.
    Object.assign(logMarks, { pairFrom: 0, savedUpTo: 0,
                              loadEnd: logMarks.loadEnd === null ? null : 0 });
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
  goTo("load");
  stamp().then(loadExamples);
}

if (typeof document !== "undefined" && document.getElementById("log")) mount();
