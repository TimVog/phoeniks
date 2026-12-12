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
// The glyph is the state and the color reinforces it, so the column can be scanned
// without relying on either alone. One vocabulary for the idea, because two is how
// they drift: these names are the stylesheet's, not new ones.
const MARKS = { ok: "●", warn: "▲", bad: "■", unknown: "–" };
const STATE_CLASS = { ok: "", warn: "warn", bad: "error", unknown: "absent" };
const STEPS = ["geometry", "load", "preprocess", "pulse", "signal", "window", "thickness", "extract", "save"];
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

// The first line of a saved log. The lines carry the local clock time and no date, so the file
// says which day it was saved and which zone the clock was in, without converting anything.
function logHeading(date = new Date()) {
  const two = (value) => String(value).padStart(2, "0");
  const day = `${date.getFullYear()}-${two(date.getMonth() + 1)}-${two(date.getDate())}`;
  const east = -date.getTimezoneOffset();
  const zone = `UTC${east < 0 ? "-" : "+"}${two(Math.floor(Math.abs(east) / 60))}:${two(Math.abs(east) % 60)}`;
  return `saved ${day} ${date.toTimeString().slice(0, 8)}, times are local time (${zone})`;
}

// A reading's value continues a log line after its label, so a sentence that starts it loses
// its capital there. A name like "COC" or "PTFE" keeps its own.
function inLine(text) {
  return /^[A-Z][a-z]/.test(text) ? text[0].toLowerCase() + text.slice(1) : text;
}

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
      : refineOn() || source() === "spectrum" ? "spectrum"
      : source() === "echo" ? "echo"
      : enteredFromHeader ? "sample file header" : "entered",
    entered_mm: enteredMm(),
    spectrum_mm: computedMm,
    compute_spectrum: false,
    echo_n_min: number("echo_n_min"),
    echo_n_max: number("echo_n_max"),
    max_echoes: number("max_echoes"),
    // The default goes as none and the library sets it, as for a script with no noise_start
    // given, and the result file says it was the default
    noise_from_thz: $("noise_from_thz").value.trim() === "" || noiseFromAtDefault() ? null
      : number("noise_from_thz"),
    main_pulse_half_width: number("main_pulse_half_width"),
    n_min: number("n_min"),
    n_max: number("n_max"),
    t_rolloff_ps: number("t_rolloff_ps"),
    freq_min_thz: $("freq_min_thz").value === "" ? null : number("freq_min_thz"),
    thickness_source: source(),
    thickness_method: "quasi_space",
    material: materialName(),
    thickness_refine: refineOn(),
    thickness_algorithms: ALGORITHMS.filter((name) => $(`alg-${name}`).checked),
    n_guess: $("n_guess").value.trim() === "" ? null : number("n_guess"),
    quasi_space_in_median: qsVotes(),
    thickness_chain: refineOn() && treeResult ? treeResult.chain : null,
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
// zoom an axis. Zoom is the box drag, and a double click resets. No camera button: the
// native window opens Plotly's image download as a page instead of saving it, and a figure
// worth keeping is drawn by the person's own script from the saved result file.
// A double click counts within 500 ms, the default of macOS and Windows: Plotly's own 300 ms
// missed a calm double click that every other program on the computer takes.
const CONFIG = { displaylogo: false, responsive: true, scrollZoom: false, doubleClickDelay: 500,
                 modeBarButtonsToRemove: ["lasso2d", "select2d", "autoScale2d", "toImage",
                                          // Zooming around the middle on both axes at once
                                          // squeezed a trace flat: a box and home remain
                                          "zoomIn2d", "zoomOut2d"] };

/* The plots follow the operating system's theme, like the rest of the program.
 *
 * Read from the stylesheet rather than restated here, so a color has one home and
 * the traces cannot drift away from the shell around them. A plot that stays white
 * inside a dark window is the one thing on screen that did not get the message. */
function theme() {
  const style = getComputedStyle(document.documentElement);
  const of = (name) => style.getPropertyValue(name).trim();
  return {
    ink: of("--ink"), muted: of("--muted"), line: of("--line"), accent: of("--accent"),
    good: of("--good"), bad: of("--bad"), warn: of("--warn"), third: of("--third"),
    panel: of("--panel"), bg: of("--bg"),
  };
}

function axis(colors, extra) {
  return Object.assign({
    showline: true, mirror: true, ticks: "outside", zeroline: false,
    linecolor: colors.line, gridcolor: colors.line, tickfont: { color: colors.muted },
  }, extra || {});
}

// What a zoom belongs to. Plotly keeps a zoom across redraws while uirevision stays the
// same, so it changes only when the traces themselves do: other files, another grid, a new
// run. Moving the window, the theme or an echo field redraws without losing the zoom.
let tracesRevision = 0;
let runRevision = 0;

// Legends as large as the axis titles, which Plotly draws at 1.2 x its base font (16 px at 13):
// a legend names what is drawn and reads like the text around the plot
const LEGEND_SIZE = 16;

function base(colors, revision) {
  return {
    uirevision: revision,
    // A pixel below the page's 14 px, so axes and legends read as part of the same text
    font: { family: "system-ui, sans-serif", size: 13, color: colors.ink },
    // The paper transparent, so the pane behind it decides. The plot area the page's own
    // ground, not transparent: Plotly outlines the hover spike line in the plot and paper
    // colors combined, and two transparent ones combine onto white, a white border round
    // the dashed line in a dark window.
    paper_bgcolor: "rgba(0,0,0,0)",
    plot_bgcolor: colors.bg,
    // Furniture Plotly draws for itself. Both of these take their color from the
    // paper when they are not told one, and the paper here is transparent, so both
    // fall back to assuming white. The hover label is the one that bites: it is
    // drawn only when someone hovers, so it is the last place anyone looks, and in
    // a dark window it arrives as dark text on a pale box.
    hoverlabel: { bgcolor: colors.panel, bordercolor: colors.line,
                  font: { color: colors.ink } },
    modebar: { color: colors.muted, activecolor: colors.accent, bgcolor: "rgba(0,0,0,0)" },
    legend: { font: { size: LEGEND_SIZE } },
  };
}

// A shaded stretch of time over one pane, named in the legend so it does not have to be
// guessed. yref "y2 domain" is the middle pane's full height.
// Plotly.react redraws a shape that comes or goes, but not the legend entry it brings. A
// changed datarevision makes it redraw the legend as well. It has to change on every call:
// with a datarevision that stays the same, Plotly stops comparing the data arrays and
// leaves the old curves on screen, as it did for the window slider and the extraction.
let plotRevision = 0;

function react(div, traces, layout, config) {
  plotRevision += 1;
  return Plotly.react(div, traces, Object.assign({ datarevision: plotRevision }, layout),
                      config);
}

function band(x0, x1, color, name, yref = "paper") {
  return { type: "rect", xref: "x", yref, x0, x1, y0: 0, y1: 1, fillcolor: color,
           line: { width: 0 }, layer: "below", editable: false, name, showlegend: Boolean(name) };
}

// The overlay tints have to work on either ground, so they are the theme's own colors
// at low alpha rather than fixed grays that only read on white. As rgba, because Plotly
// does not read CSS color-mix() and draws such a fill as nothing at all.
function tint(color, alpha) {
  const hex = /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.exec(color.trim());
  if (!hex) return color;
  const digits = hex[1].length === 3 ? [...hex[1]].map((d) => d + d).join("") : hex[1];
  const [r, g, b] = [0, 2, 4].map((i) => parseInt(digits.slice(i, i + 2), 16));
  return `rgba(${r}, ${g}, ${b}, ${alpha})`;
}

function marker(x, color, dash, name, yref = "paper") {
  return { type: "line", xref: "x", yref, x0: x, x1: x, y0: 0, y1: 1, editable: false,
           line: { color, width: 1, dash: dash || "dot" }, name, showlegend: Boolean(name) };
}

/* What the echo search did, drawn quietly: a faint background where it looked, the end of
 * the first-echo search dashed over the residual and the sample, and a muted line at each
 * echo found, through the panes but not into the legends above them. */
const PANES_TOP = 0.92;

function buildShapes(p) {
  const c = theme();
  if (!p.main_pulse_ps) return [];
  const shapes = [];
  if (p.search_ps) {
    // Up to where it searched: the library stops at the end of the trace, the full range can
    // reach past it
    const traceEnd = p.time_ps[p.time_ps.length - 1];
    shapes.push(band(p.search_ps.start, Math.min(p.search_ps.end_full, traceEnd),
                     tint(c.good, 0.14), null,
                     "y domain"));
    shapes.push(Object.assign(marker(p.search_ps.end_first, c.accent, "dash",
                                     "first-echo search end", "y domain"), { legend: "legend" }));
    shapes.push(marker(p.search_ps.end_first, c.accent, "dash", null, "y2 domain"));
  }
  for (const t of p.echo_times_ps) {
    shapes.push(Object.assign(marker(t, tint(c.muted, 0.5), "solid", null),
                              { y1: PANES_TOP, layer: "below" }));
  }
  return shapes;
}

// Each echo's number beside its line, near the top of the sample pane, where nothing else is
// drawn at an echo's time: the sample there is small, and the markers sit in the pane above.
function echoNumbers(p) {
  const c = theme();
  return p.echo_times_ps.map((t, i) => ({
    x: t, xref: "x", y: 0.95, yref: "y2 domain", text: String(i + 1), showarrow: false,
    xanchor: "left", xshift: 3, font: { color: tint(c.muted, 0.8), size: 11 },
  }));
}

/* The window phoeniks applies: flat between the two edges, a cosine roll-off of the given
 * length outside each, zero beyond. The same Tukey shape phoeniks.window() builds. */
function tukey(time, start, end, rolloff) {
  return time.map((t) => {
    if (t === null || t <= start - rolloff || t >= end + rolloff) return 0;
    if (t >= start && t <= end) return 1;
    const into = t < start ? t - (start - rolloff) : end + rolloff - t;
    return 0.5 * (1 - Math.cos(Math.PI * into / rolloff));
  });
}

let lastTimePayload = null;

// Moving a slider redraws at once, while the readings behind it catch up on the debounce.
// Waiting for a round trip to see where an edge landed means dragging, letting go, and only
// then finding out you overshot.
function previewWindow(windowPs, rolloffPs) {
  if (!lastTimePayload || !lastTimePayload.main_pulse_ps) return;
  timePlot(lastTimePayload, windowPs, rolloffPs);
}

// The time plot shows what the steps up to the one on screen have found: the traces from
// preprocessing on, the echo search from the echo step on, the window from its own step on.
function drawTime() {
  const at = STEPS.indexOf(current);
  // The geometry comes before any trace, preprocessing is about the spectrum, and the
  // extraction and the save about the result, n and alpha, so the traces step aside there.
  // They are shown on loading and come back with the echo search.
  $("time-plot").hidden = current === "geometry"
    || current === "preprocess" || current === "pulse"
    || current === "thickness"
    || at >= STEPS.indexOf("extract");
  drawRawSpectrum();
  drawPulse();
  drawSpectrum();
  drawThicknessPlots();
  // Three panes from the echo step on need the taller plot, the loaded traces are one
  const panes = Boolean(lastEchoPayload && at >= STEPS.indexOf("signal"));
  $("time-plot").classList.toggle("panes", panes);
  if (panes) {
    // From the window step on, whenever its fields hold a window, also while it is being
    // moved and its step is running again.
    const withWindow = at >= STEPS.indexOf("window") && $("window_start_ps").value !== "";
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
  if (p.main_pulse_ps) {
    echoPlot(p, windowPs, rolloffPs, c);
    return;
  }
  // As loaded, each trace has its own time axis. From preprocessing on they share one.
  const traces = [
    { x: p.reference_time_ps || p.time_ps, y: p.reference, name: "reference", mode: "lines",
      line: { color: c.muted, width: 1.2 } },
    { x: p.sample_time_ps || p.time_ps, y: p.sample, name: "sample", mode: "lines",
      line: { color: c.accent, width: 1.4 } },
  ];
  const kind = p.reference_time_ps ? "loaded" : "traces";
  react($("time-plot"), traces, Object.assign(base(c, `${kind} ${tracesRevision}`), {
    margin: { l: 60, r: 15, t: 28, b: 66 },
    xaxis: axis(c, { title: { text: "Light time (ps)" },
                     unifiedhovertitle: { text: "%{x:.3f} ps" } }),
    yaxis: axis(c, { title: { text: "Amplitude (a.u.)" } }),
    legend: { orientation: "h", x: 0, y: 1.02, yanchor: "bottom", font: { size: LEGEND_SIZE } },
    shapes: [],
    hovermode: "x unified",
    dragmode: "zoom",
  }), CONFIG);
}

/* From the echo step on, three panes on one time axis, so a zoom moves all three, each with
 * its own legend. On top what the echo search reads, the ranges a person may want to change:
 * the sample minus the shifted and scaled reference, on a log axis, with the envelope it
 * searched and what it found and threw away. Then the sample, whose echoes must not be cut,
 * and the reference. From the window step on, the sample and the reference get their own
 * window on a right axis, the reference's moved earlier by the delay between the two
 * pulses, as phoeniks.window() does. */
function echoPlot(p, windowPs, rolloffPs, c) {
  const magnitude = (values) => values.map((v) => (v === null || v === 0 ? null : Math.abs(v)));
  const traces = [];
  if (p.residual) {
    traces.push({ x: p.time_ps, y: magnitude(p.residual), name: "residual",
                  mode: "lines", yaxis: "y", legend: "legend",
                  line: { color: tint(c.muted, 0.45), width: 0.7 } });
  }
  if (p.envelope) {
    traces.push({ x: p.envelope_time_ps, y: magnitude(p.envelope), name: "envelope",
                  mode: "lines", yaxis: "y", legend: "legend",
                  line: { color: c.third, width: 1.9 } });
  }
  if (p.echo_times_ps.length) {
    traces.push({ x: p.echo_times_ps, y: p.echo_amplitudes, name: "echo found", yaxis: "y",
                  legend: "legend", mode: "markers",
                  marker: { color: c.good, size: 10, symbol: "diamond" } });
  }
  const rejected = p.rejected.filter((r) => r.time_ps !== null && r.amplitude);
  if (rejected.length) {
    traces.push({ x: rejected.map((r) => r.time_ps), y: rejected.map((r) => r.amplitude),
                  name: "echo rejected", yaxis: "y", legend: "legend", mode: "markers",
                  marker: { color: c.bad, size: 11, symbol: "x" },
                  text: rejected.map((r) => r.reason),
                  hovertemplate: "%{x:.2f} ps<br>%{text}<extra></extra>" });
  }
  traces.push({ x: p.time_ps, y: p.sample, name: "sample", mode: "lines", yaxis: "y2",
                legend: "legend2", line: { color: c.accent, width: 1.3 } });
  traces.push({ x: p.time_ps, y: p.reference, name: "reference", mode: "lines", yaxis: "y3",
                legend: "legend3", line: { color: c.ink, width: 1.1 } });
  if (windowPs) {
    const shift = p.ref_window_shift_ps || 0;
    traces.push({ x: p.time_ps, y: tukey(p.time_ps, windowPs[0], windowPs[1], rolloffPs),
                  name: "sample window", yaxis: "y4", legend: "legend2", mode: "lines",
                  line: { color: c.warn, width: 1.4 } });
    // An overridden window keeps the suggestion drawn, so what the echo analysis produced
    // stays distinguishable from what a person set, and how far it was moved.
    const [s0, s1] = p.suggested_ps;
    if (s0 !== windowPs[0] || s1 !== windowPs[1]) {
      traces.push({ x: p.time_ps, y: tukey(p.time_ps, s0, s1, rolloffPs),
                    name: "suggested window", yaxis: "y4", legend: "legend2", mode: "lines",
                    line: { color: c.muted, width: 1, dash: "dot" } });
    }
    traces.push({ x: p.time_ps,
                  y: tukey(p.time_ps, windowPs[0] - shift, windowPs[1] - shift, rolloffPs),
                  name: "reference window", yaxis: "y5", legend: "legend3", mode: "lines",
                  line: { color: c.warn, width: 1.4, dash: "dash" } });
  }
  const pane = (domain, title, extra) => axis(c, Object.assign(
    { domain, title: { text: title } }, extra || {}));
  const windowAxis = (over) => axis(c, {
    overlaying: over, side: "right", range: [0, 1.05], showgrid: false,
    tickvals: [0, 1], title: { text: "Window" }, mirror: false,
  });
  // A legend sits just above the pane it names
  const legendAbove = (top) => ({ orientation: "h", x: 0, y: top + 0.005, yanchor: "bottom",
                                  bgcolor: "rgba(0,0,0,0)", font: { size: LEGEND_SIZE } });
  // A thin sample is never searched, so it has no residual pane and the other two take its room
  const searched = Boolean(p.residual || p.envelope);
  const [sampleDomain, referenceDomain] = searched
    ? [[0.35, 0.6], [0, 0.27]] : [[0.55, PANES_TOP], [0, 0.45]];
  react($("time-plot"), traces, Object.assign(base(c, `echo ${tracesRevision}`), {
    margin: { l: 70, r: windowPs ? 55 : 15, t: 8, b: 66 },
    xaxis: axis(c, { title: { text: "Light time (ps)" }, anchor: "y3" }),
    yaxis: pane([0.68, PANES_TOP], "Residual (a.u.)", { type: "log", exponentformat: "power",
                                                         visible: searched }),
    yaxis2: pane(sampleDomain, "Sample (a.u.)"),
    yaxis3: pane(referenceDomain, "Reference (a.u.)"),
    yaxis4: windowAxis("y2"),
    yaxis5: windowAxis("y3"),
    legend: legendAbove(PANES_TOP),
    legend2: legendAbove(sampleDomain[1]),
    legend3: legendAbove(referenceDomain[1]),
    shapes: buildShapes(p),
    annotations: echoNumbers(p),
    hovermode: "closest",
    dragmode: "zoom",
  }), CONFIG);
}

/* The preprocessing step's spectrum: each trace as loaded, in dB below the reference's
 * peak, with where the noise starts over it. From there to the top of the grid, twice it at
 * most, is the band the noise level is read from. Above twice it the low-pass drops what is
 * left before resampling, noise only, tinted in a dark red because it is gone. The spectra are computed once per pair, the lines
 * move here without asking the server. */
function rawSpectrumPlot(p, fnoise) {
  const fmax = 2 * fnoise;
  const c = theme();
  const roles = [["reference", c.ink, 1.1], ["sample", c.accent, 1.3]];
  const traces = roles.map(([role, color, width]) => ({
    x: p[role].freq_thz, y: p[role].db, mode: "lines", line: { color, width },
    hovertemplate: "%{y:.1f} dB",
    name: p[role].interpolated ? `${role}, uneven steps, spline onto its smallest` : role,
  }));
  const nyquist = rawTop(p);
  // The dashed line first, then the range it opens, so the legend reads in the same order
  const shapes = [
    marker(signalTop(p), c.muted, "dot",
           "lowest <i>f</i><sub>n</sub>, where the spectrum falls to half its peak"),
    marker(fnoise, c.warn, "dash", "<i>f</i><sub>n</sub>, start of the noise range"),
    band(fnoise, Math.min(fmax, nyquist), tint(c.muted, 0.10),
         "noise level evaluated over this range"),
  ];
  if (nyquist > fmax) {
    shapes.push(band(fmax, nyquist, tint(c.bad, 0.12), "noise range, which is dropped"));
  }
  $("raw-spectrum-plot").hidden = false;
  react($("raw-spectrum-plot"), traces, Object.assign(base(c, `raw ${tracesRevision}`), {
    margin: { l: 70, r: 15, t: 28, b: 66 },
    xaxis: axis(c, { title: { text: "Frequency (THz)" }, range: [0, Math.max(nyquist, fmax)],
                     unifiedhovertitle: { text: "%{x:.3f} THz" } }),
    yaxis: axis(c, { title: { text: "Amplitude (dB)" } }),
    legend: { orientation: "h", x: 0, y: 1.02, yanchor: "bottom", font: { size: LEGEND_SIZE } },
    shapes,
    hovermode: "x unified",
    dragmode: "zoom",
  }), CONFIG);
}

// Shown on the preprocessing step only, the one it is about
function drawRawSpectrum() {
  const show = current === "preprocess" && lastRawSpectra !== null;
  $("raw-spectrum-plot").hidden = !show;
  if (show) rawSpectrumPlot(lastRawSpectra, Number($("noise_from_thz").value));
}

// The highest frequency the traces hold in THz, the finer of the two
function rawTop(p) {
  return p.noise.top_thz;
}

// A frequency in THz as the fields show it, three significant digits without trailing zeros
function thz(value) {
  return String(Number(value.toPrecision(3)));
}

// Whether the noise is read from somewhere inside the spectrum, above the strong signal
function noiseFromValid() {
  const field = ($("noise_from_thz").value || "").trim();
  const value = field === "" ? NaN : Number(field);
  return lastRawSpectra === null
    || noiseFromAtDefault()
    || (value >= signalTop(lastRawSpectra) && value < rawTop(lastRawSpectra));
}

// The highest frequency where a spectrum is still above half its own peak, -6 dB in amplitude,
// the higher of the two traces, as the library reads it. Up to there the signal is certainly
// strong, so f_n cannot lie below it. No claim where the signal ends: the person chooses f_n
// above it.
function signalTop(p) {
  return p.noise.signal_top_thz;
}

// The field red and a sentence under it while f_n lies in the strong signal
function drawNoiseFloor() {
  if (lastRawSpectra === null) return;
  const floor = signalTop(lastRawSpectra);
  const value = Number($("noise_from_thz").value);
  const below = ($("noise_from_thz").value || "").trim() !== "" && value < floor
    && !noiseFromAtDefault();
  $("noise-floor-say").hidden = !below;
  $("noise-floor-say").textContent = below ? `Below ${thz(floor)} THz the spectrum is still `
    + "above half its peak, so the noise cannot be read there. Please choose a higher value." : "";
  $("noise_from_thz").classList.toggle("is-refused", below);
}

// f_n set by hand, which a new pair of traces does not override
let noiseFromTyped = false;

// The library's default, unless set by hand, and the top named in the step's text. The slider
// spans the spectrum, short of its top by one step.
function noiseFromDefault() {
  const top = rawTop(lastRawSpectra);
  $("noise-top").textContent = `${thz(top)} THz`;
  const floor = signalTop(lastRawSpectra);
  $("noise_from_slide").min = String(Math.ceil(floor * 10) / 10);
  $("noise_from_slide").max = String(Math.floor(top * 10 - 1) / 10);
  if (!noiseFromTyped || !noiseFromValid()) {
    noiseFromTyped = false;
    $("noise_from_thz").value = thz(lastRawSpectra.noise.default_thz);
  }
  $("noise_from_slide").value = $("noise_from_thz").value;
  showNoiseOrigin();
  drawNoiseFloor();
}

// f_n at the library's default, whether typed or not. The field shows it to three digits.
function noiseFromAtDefault() {
  return lastRawSpectra !== null
    && Number($("noise_from_thz").value) === Number(thz(lastRawSpectra.noise.default_thz));
}

// f_n moved away from the library's default
function noiseFromChosen() {
  return noiseFromTyped && lastRawSpectra !== null && !noiseFromAtDefault();
}

function showNoiseOrigin() {
  const off = noiseFromChosen();
  $("noise-from-tag").hidden = off;
  $("noise-auto").hidden = !off;
}

function noiseFromChanged(from) {
  noiseFromTyped = true;
  if (from === "slide") $("noise_from_thz").value = thz(Number($("noise_from_slide").value));
  else $("noise_from_slide").value = $("noise_from_thz").value;
  showNoiseOrigin();
  drawNoiseFloor();
  updateRail();
  // The traces are the same, only the noise range moves: a zoom and traces hidden in the legend
  // stay as the person left them
  onFrame(drawRawSpectrum);
  if (from !== "slide" && noiseFromValid()) changed("preprocess");
}

function useNoiseDefault() {
  noiseFromTyped = false;
  noiseFromDefault();
  drawRawSpectrum();
  changed("preprocess");
}

/* n and alpha over the usable band. Drawn empty, axes and titles only, as soon as the
 * extraction step opens, so it is clear what the run will fill in. */
function spectrumPlot(p) {
  lastSpectrum = p;
  // Unhide before drawing, so the first draw already knows how much room it has.
  $("spectrum-plot").hidden = false;
  const c = theme();
  const empty = { freq_thz: [], n: [], alpha: [], band_thz: extractBand };
  const all = p || empty;
  // Only the band's points: outside it the values are empty, and a double click autoscales over
  // every x it is given, empty or not
  const [low, high] = all.band_thz || [-Infinity, Infinity];
  const inBand = all.freq_thz.map((f, i) => (f >= low && f <= high ? i : -1)).filter((i) => i >= 0);
  const q = { band_thz: all.band_thz, freq_thz: inBand.map((i) => all.freq_thz[i]),
              n: inBand.map((i) => all.n[i]), alpha: inBand.map((i) => all.alpha[i]) };
  const title = (text, yref) => ({ text, xref: "paper", x: 0, xanchor: "left", yref, y: 1,
                                   yanchor: "bottom", yshift: 4, showarrow: false,
                                   font: { color: c.ink, size: 13 } });
  react($("spectrum-plot"), [
    { x: q.freq_thz, y: q.n, name: "n", mode: "lines", line: { color: c.accent, width: 1.4 },
      hovertemplate: "%{y:.4f}" },
    { x: q.freq_thz, y: q.alpha, name: "α", mode: "lines", yaxis: "y2",
      line: { color: c.warn, width: 1.4 }, hovertemplate: "%{y:.2f} cm<sup>-1</sup>" },
  ], Object.assign(base(c, `run ${runRevision}`), {
    margin: { l: 60, r: 15, t: 30, b: 66 },
    // Both panes on one frequency axis, drawn once under the lower pane, so zooming one
    // zooms the other and no tick labels sit between them.
    grid: { rows: 2, columns: 1, pattern: "coupled", roworder: "top to bottom", ygap: 0.16 },
    xaxis: axis(c, { title: { text: "Frequency (THz)" }, range: q.band_thz,
                     unifiedhovertitle: { text: "%{x:.3f} THz" } }),
    yaxis: axis(c, { title: { text: "n" } }),
    yaxis2: axis(c, { title: { text: "α (cm<sup>-1</sup>)" } }),
    annotations: [title("Refractive index", "y domain"), title("Absorption", "y2 domain")],
    showlegend: false,
    hovermode: "x unified",
  }), CONFIG);
}

/* The thickness step's plots, one row per layer of the tree. The seed: the quasi-space
 * spectrum, its search range shaded and the peak marked. The local algorithms: one pane each,
 * every thickness tried against its cost, the answer marked,
 * drawn with axes before the run and filled as each lands. The median: each answer, the seed
 * dashed, the median solid. */
function drawThicknessPlots() {
  const group = $("thickness-plots");
  const show = current === "thickness";
  group.hidden = !show;
  if (!show) return;
  const refine = refineOn();
  const qs = source() === "spectrum" && lastQs !== null;
  $("row-seed").hidden = !qs;
  $("row-algs").hidden = !refine;
  $("row-median").hidden = !refine;
  const c = theme();
  if (qs) quasiSpacePlot(c);
  if (!refine) return;
  const values = treeResult ? treeResult.values : treeLive;
  for (const name of ALGORITHMS) {
    const div = $(`plot-${name}`);
    div.hidden = !$(`alg-${name}`).checked;
    if (!div.hidden) costPlot(div, name, values.find((v) => v.name === name), c);
  }
  medianPlot(values, c);
}

function smallLayout(c, revision, extra) {
  return Object.assign(base(c, revision), {
    margin: { l: 60, r: 15, t: 30, b: 74 }, showlegend: false, hovermode: "closest",
  }, extra);
}

function plotTitle(text, c) {
  return { text, xref: "paper", yref: "paper", x: 0, y: 1, xanchor: "left", yanchor: "bottom",
           yshift: 4, showarrow: false, font: { color: c.ink, size: 12 } };
}

function quasiSpacePlot(c) {
  const q = lastQs;
  const shapes = [band(q.search_ps[0], q.search_ps[1], tint(c.good, 0.12), "")];
  const notes = [];
  if (q.peak_ps !== null) {
    shapes.push(marker(q.peak_ps, c.accent, "solid", ""));
    notes.push({ text: `peak ${q.peak_ps.toFixed(3)} ps`, x: q.peak_ps, y: 1, xref: "x",
                 yref: "paper", xanchor: "left", yanchor: "top", xshift: 4, showarrow: false,
                 font: { color: c.accent, size: 11 } });
  } else {
    notes.push({ text: "no peak passed the gates", x: 0.5, y: 0.5, xref: "paper",
                 yref: "paper", showarrow: false, font: { color: c.warn } });
  }
  react($("plot-quasi-space"), [{
    x: q.time_ps, y: q.amplitude, mode: "lines", line: { color: c.ink, width: 1 },
    hovertemplate: "%{x:.3f} ps<br>%{y:.3g}<extra></extra>",
  }], smallLayout(c, `qs ${tracesRevision}`, {
    xaxis: axis(c, { title: { text: "Quasi-time (ps)" }, automargin: true }),
    yaxis: axis(c, { title: { text: "Amplitude (a.u.)" }, exponentformat: "power",
                     automargin: true }),
    shapes, annotations: notes,
  }), CONFIG);
}

function costPlot(div, name, entry, c) {
  const um = (m) => m * 1e6;
  const notes = [plotTitle(name, c)];
  const shapes = [];
  const traces = [];
  if (entry && entry.trials.length) {
    // Joined from left to right, whatever order the optimizer tried them in, so the line
    // traces the cost landscape between the thicknesses it evaluated
    const sorted = [...entry.trials].sort((a, b) => a[0] - b[0]);
    traces.push({
      x: sorted.map((t) => um(t[0])), y: sorted.map((t) => t[1]),
      mode: "lines+markers", line: { color: c.line, width: 1 },
      marker: { size: 7, color: c.accent },
      hovertemplate: "%{x:.2f} µm<br>cost %{y:.4g}<extra></extra>",
    });
  }
  if (entry && entry.d_m !== null) shapes.push(marker(um(entry.d_m), c.good, "solid", ""));
  const state = !entry ? (treeJob ? "running" : "") : entry.d_m === null ? "failed" : "";
  if (state) {
    notes.push({ text: state, xref: "paper", yref: "paper", x: 0.5, y: 0.5, showarrow: false,
                 font: { color: state === "failed" ? c.warn : c.muted, size: 13 } });
  }
  react(div, traces, smallLayout(c, `cost ${name} ${tracesRevision}`, {
    xaxis: axis(c, { title: { text: "d (µm)" }, nticks: 6, automargin: true }),
    yaxis: axis(c, { title: { text: "Cost", standoff: 8 }, exponentformat: "power", nticks: 6,
                     automargin: true }),
    shapes, annotations: notes,
  }), CONFIG);
}

function medianPlot(values, c) {
  const um = (m) => m * 1e6;
  const names = medianNames();
  const found = values.filter((v) => v.d_m !== null && names.includes(v.name));
  const seed = seedMm();
  const shapes = [];
  const notes = [];
  const level = (y, color, dash, label) => {
    shapes.push({ type: "line", xref: "paper", yref: "y", x0: 0, x1: 1, y0: y, y1: y,
                  line: { color, width: 1.2, dash } });
    notes.push({ text: label, xref: "paper", yref: "y", x: 1, y, xanchor: "right",
                 yanchor: "bottom", showarrow: false, font: { color, size: 11 } });
  };
  if (seed !== null) level(seed * 1e3, c.muted, "dash", "seed");
  if (treeResult && treeResult.median_m !== null) {
    level(um(treeResult.median_m), c.good, "solid", "median");
  }
  react($("plot-median"), [{
    x: found.map((v) => v.name), y: found.map((v) => um(v.d_m)), mode: "markers",
    marker: { color: c.accent, size: 10 }, hovertemplate: "%{y:.2f} µm<extra>%{x}</extra>",
  }], smallLayout(c, `median ${tracesRevision}`, {
    xaxis: axis(c, { type: "category", categoryarray: names, categoryorder: "array",
                     range: [-0.5, names.length - 0.5] }),
    yaxis: axis(c, { title: { text: "Thickness (µm)" }, automargin: true }),
    shapes, annotations: notes,
  }), CONFIG);
}

// On the extraction and the save step, empty until there is a result
function drawSpectrum() {
  const show = STEPS.indexOf(current) >= STEPS.indexOf("extract");
  if (show) spectrumPlot(lastSpectrum);
  else $("spectrum-plot").hidden = true;
}

let lastWindow = null;
let lastSpectrum = null;

// The desktop can change theme while the program is open, which on a machine that
// switches at dusk happens in the middle of a session rather than between them.
function redrawForTheme() {
  if (lastTimePayload && lastWindow) timePlot(lastTimePayload, lastWindow[0], lastWindow[1]);
  if (!$("spectrum-plot").hidden) spectrumPlot(lastSpectrum);
  drawThicknessPlots();
  drawRawSpectrum();
  drawPulse();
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
  themeTitleBar();
}

// The window's native title bar in the same theme, the header's ground and ink where the
// system colors the bar itself. Nothing to do in a browser.
function themeTitleBar() {
  const api = window.pywebview && window.pywebview.api;
  if (!api || !api.title_bar) return;
  const header = document.querySelector("header") || document.body;
  const style = getComputedStyle(header);
  api.title_bar(document.documentElement.dataset.theme || "auto", darkIsShowing(),
                hexColor(style.backgroundColor), hexColor(style.color)).catch(() => {});
}

function toggleTheme() {
  document.documentElement.dataset.theme = darkIsShowing() ? "light" : "dark";
  applyTheme();
  // The plots took their colors from the stylesheet when they were drawn, and
  // changing the variables does not reach a drawing that already exists.
  redrawForTheme();
}

// The readings of the steps that have run. A reading is a
// check, a verdict against a threshold, or a value, what a step found. The checks column
// holds every check that has run, in step order, one short value each with the rest on hover,
// and a line between the steps. Values go to their step's own pane. Every row is a button: one
// that names a field goes there, focuses it and pulses it, the others go to their step.
const readings = { geometry: [], load: [], preprocess: [], pulse: [], signal: [], window: [], thickness: [], extract: [],
                   save: [] };
const STEP_OF_FIELD = {};

function readingRow(r, short, clickable) {
  const row = document.createElement(clickable ? "button" : "div");
  if (clickable) {
    row.type = "button";
    row.dataset.jump = "";
  }
  row.className = `reading ${STATE_CLASS[r.state] ?? "absent"}`.trim();
  row.title = [r.value, r.better ? `better with ${r.better}` : ""].filter(Boolean).join("\n");
  const mark = document.createElement("span");
  mark.className = "mark";
  mark.textContent = MARKS[r.state] || MARKS.unknown;
  const body = document.createElement("span");
  body.className = "what2";
  const label = document.createElement("span");
  label.textContent = r.label;
  const value = document.createElement("span");
  value.className = "val";
  value.textContent = short && r.short ? r.short : r.value;
  body.append(label, value);
  row.append(mark, body);
  return row;
}

function drawChecks() {
  const list = $("check-list");
  list.textContent = "";
  let newest = null;
  for (const step of STEPS) {
    let first = true;
    for (const r of readings[step]) {
      if (r.field) STEP_OF_FIELD[r.field] = step;
      if (r.kind === "value") continue;
      if (first && list.children.length) {
        const line = document.createElement("li");
        line.className = "step-divider";
        line.setAttribute("aria-hidden", "true");
        list.append(line);
      }
      first = false;
      const row = readingRow(r, true, true);
      row.addEventListener("click", () => (r.field ? goToField(r.field, r.state) : goTo(step)));
      const item = document.createElement("li");
      item.append(row);
      const help = manualButton(`check.${r.id}`);
      if (help) item.append(help);
      list.append(item);
      if (step === current) newest = item;
    }
  }
  showInRail(newest);
  drawValues();
}

// The current step's last check, scrolled up into a rail too short to hold the column
function showInRail(item) {
  const box = document.querySelector(".readings");
  if (!box || !item) return;
  const below = item.getBoundingClientRect().bottom - box.getBoundingClientRect().bottom;
  if (below > 0) box.scrollTop += below + parseFloat(getComputedStyle(box).paddingBottom);
}

// What a step found, in its own pane, as a short list under its fields
function drawValues() {
  for (const box of document.querySelectorAll("[data-values]")) {
    box.textContent = "";
    for (const r of readings[box.dataset.values] || []) {
      if (r.kind !== "value") continue;
      const item = document.createElement("li");
      const row = readingRow(r, false, false);
      const help = manualButton(`check.${r.id}`);
      // Right after the label, where the question is about
      if (help) row.querySelector(".what2 > span").append(help);
      item.append(row);
      box.append(item);
    }
  }
}

// Where a flagged reading sends you. The field is focused when it arrives, so the
// focus ring is already there and a second ring on top of it reads as a smear. The
// ring itself alternates instead and ends on the focus color, so it is one mark
// changing rather than two competing.
function goToField(field, state) {
  const panel = $(field) && $(field).closest("[data-panel]");
  const step = panel ? panel.dataset.panel : STEP_OF_FIELD[field];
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

let current = "geometry";
// The first step is complete as it opens, so next asks to be pressed until the person first
// leaves it, by next or by the step column.
let beckonNext = true;

// The steps that have run on the inputs as they are now. A step runs when it is entered, so
// nothing is computed, or written to the log, before the person gets there. Changing an
// input of a step takes every later step out of here again, and its results off the screen.
const done = new Set();
const ENTER = {
  preprocess: () => runPreprocess(),
  pulse: () => runPulse(),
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
  if (later.includes("pulse")) lastPulse = null;
  if (later.includes("signal")) lastEchoPayload = null;
  if (later.includes("thickness")) forgetComputed();
  if (later.includes("extract")) {
    lastResult = null;
    lastSpectrum = null;
  }
  drawChecks();
  drawTime();
  updateRail();
}

// A step can be chosen once every step before it has run, and the save step once there is
// a result to save.
function reachable(step) {
  if (step === "geometry" || step === "load") return true;
  if (!loaded()) return false;
  // The material's name names the result file: nothing ahead while it cannot
  if (!materialName() || materialProblem() !== null) return false;
  // f_n in the strong signal: nothing after preprocessing until it is moved up
  if (STEPS.indexOf(step) > STEPS.indexOf("preprocess") && !noiseFromValid()) return false;
  // A flat region narrower than one FWHM: nothing after the window until it is widened
  if (STEPS.indexOf(step) > STEPS.indexOf("window") && !windowFieldsValid()) return false;
  if (step === "save" && !lastResult) return false;
  if (STEPS.indexOf(step) > STEPS.indexOf("thickness") && thicknessInForce() === null) return false;
  return STEPS.slice(STEPS.indexOf("preprocess"), STEPS.indexOf(step)).every((s) => done.has(s));
}

function goTo(step) {
  if (!reachable(step)) return;
  if (step !== current) flushLog(current);
  current = step;
  if (step !== "geometry") beckonNext = false;
  for (const button of document.querySelectorAll(".step")) {
    button.classList.toggle("is-on", button.dataset.step === step);
  }
  for (const panel of document.querySelectorAll(".panel")) {
    panel.classList.toggle("is-on", panel.dataset.panel === step);
  }
  // Once the load step is on screen, so the slots can measure what they show
  if (step !== "geometry") adoptPendingExample();
  // The run button stands beside next on the extraction step, and next opens once there is
  // a result to save. The save step has its own button in the panel, so the footer there
  // only goes back. Back stays visible and disabled on the first step, so nothing shifts.
  const at = STEPS.indexOf(step);
  $("prev").disabled = at === 0;
  // A new step starts at its top, where its fields are, not where the last one was scrolled to
  const body = document.querySelector(".canvas-body");
  if (body) body.scrollTop = 0;
  updateRail();
  $("foot-where").textContent = `step ${at + 1} of ${STEPS.length}`;
  drawChecks();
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
  const last = following === undefined;
  if (current === "save") drawSave();
  // cancel stands in the panel of the step that runs, in place of its action
  const slot = document.querySelector(`.panel[data-panel="${current}"] .actions`);
  if (slot && $("stop").parentNode !== slot) slot.append($("stop"));
  $("stop").hidden = !running || !slot;
  // The extraction's action until there is a result. Changing a bound, or anything in a step
  // before, clears the result and brings it back. It waits while the material's name cannot
  // name the result file.
  $("run").hidden = running || Boolean(lastResult);
  $("run").disabled = materialProblem() !== null;
  $("run").classList.toggle("beckon", current === "extract" && !$("run").hidden && !$("run").disabled);
  // With the data to say the thickness, computing it is the step's action. Once it ran, next
  // opens, and stays shut if it found nothing until a value is entered.
  const toCompute = current === "thickness" && refineOn() && !treeResult && !running
    && seedMm() !== null;
  $("compute").hidden = !toCompute;
  $("compute").classList.toggle("beckon", toCompute);
  // How to zoom, said over the first plot a person meets
  $("plot-hint").hidden = !(current === "load" && loaded());
  $("next").disabled = last || !reachable(following)
    || (!["geometry", "load", "extract"].includes(current) && !done.has(current))
    || toCompute || (current === "extract" && !lastResult);
  // On the last step next reads finish. It cannot be pressed, and shows the sitting is done
  // once the result is saved.
  $("next").textContent = last ? "finish" : "next";
  const saved = Boolean(lastResult && lastResult.savedAs);
  $("next").classList.toggle("finished", last && saved);
  // With the traces loaded and the material's name empty, or one no file can carry, next is
  // plain and shut: the step is not answered yet. Finish stays plain.
  const unnamed = current === "load" && loaded() && (!materialName() || materialProblem() !== null);
  $("next").classList.toggle("primary", !unnamed && !last);
  // One thing glows at a time: the step's action until it ran, then next. On the load step,
  // next once both traces are in and the material named: nothing is left to do there.
  const actionDone = (current === "thickness" && Boolean(treeResult))
    || (current === "extract" && Boolean(lastResult))
    || (current === "load" && SLOTS.every(slotAnswered));
  $("next").classList.toggle("beckon", !$("next").disabled && !running
    && ((current === "geometry" && beckonNext) || actionDone));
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

// settle false leaves loadChanged to the caller, for a pair adopted together: with one slot
// adopted, the pair would be the new trace and the old one, which the server no longer holds.
function adopt(role, preview, fromFile, settle = true) {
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
    suggestMaterial(preview.material);
    takeStatedThickness(preview);
    suggestSessionName(fromFile ? preview.name : "");
  }
  sayAxis(role);
  if (settle) loadChanged();
}

// The thickness step's two sources. The entered value is typed, or taken from the sample
// file's header until someone types over it. The computed one is what the chosen method gave
// when it was asked, in mm, and null before that.
let enteredFromHeader = false;
let headerMm = null;
let computedMm = null;
// The thickness the echo analysis derived from the echo timing, null without a timed echo
let echoMm = null;
// Whether the echo timing already took over the seed from a quasi-space that found nothing
let echoTookOver = false;

// A thickness as a person reads it: mm, or µm below 1 mm, to 1 µm. What is sent and saved
// stays unrounded.
function length(mm) {
  return mm < 1 ? `${Math.round(mm * 1e3)} µm` : `${mm.toFixed(3)} mm`;
}

function source() {
  const chosen = document.querySelector('input[name="thickness_source"]:checked');
  return chosen ? chosen.value : "spectrum";
}

// The entered value unrounded when it came from the header, which the field shows rounded.
function enteredMm() {
  const text = $("thickness_mm").value.trim();
  if (text === "") return null;
  return enteredFromHeader ? headerMm : Number(text) * MM_PER[$("thickness_unit").value];
}

// The entered thickness is typed in the unit it is shown in everywhere else, µm below 1 mm.
// The unit follows the seed shown above it until someone picks one, and switching it
// converts the number, so the thickness stays what it was.
const MM_PER = { um: 1e-3, mm: 1 };
let unitPicked = false;

function unitFor(mm) {
  return mm < 1 ? "um" : "mm";
}

// A thickness written into the field in its unit: to 1 µm, as length() shows it
function showEntered(mm, unit) {
  $("thickness_unit").value = unit;
  $("thickness_mm").value = unit === "um" ? (mm * 1e3).toFixed(0) : mm.toFixed(3);
}

function unitChanged() {
  unitPicked = true;
  const field = $("thickness_mm");
  const was = $("thickness_unit").value === "um" ? "mm" : "um";
  const text = field.value.trim();
  if (text !== "" && Number.isFinite(Number(text))) {
    const mm = enteredFromHeader ? headerMm : Number(text) * MM_PER[was];
    // Twelve digits drop the float noise of the conversion: 304.5 µm reads 0.3045 mm
    field.value = String(Number((mm / MM_PER[$("thickness_unit").value]).toPrecision(12)));
  }
  treeChanged();
}

function unitText() {
  return $("thickness_unit").value === "um" ? "µm" : "mm";
}

// The seed: what quasi-space found, what the echo timing gave, or the entered value
function seedMm() {
  const from = source();
  return from === "spectrum" ? computedMm : from === "echo" ? echoMm : enteredMm();
}

// The seed passed through, or the median of the local algorithms once they ran
function thicknessInForce() {
  if (!refineOn()) return seedMm();
  return treeResult && treeResult.median_m !== null ? treeResult.median_m * 1e3 : null;
}

const ALGORITHMS = ["oe", "tv_dorney", "tv_goumarre", "tv_pathbuilder", "qs_scheller"];

function refineOn() {
  return $("route-refine").checked;
}

// Quasi-space's value as one more vote in the median, whichever value seeds
function qsVotes() {
  return $("qs-median").checked;
}

// The names the median is taken over, in the order the screen lists them
function medianNames() {
  const names = ALGORITHMS.filter((name) => $(`alg-${name}`).checked);
  return qsVotes() ? ["quasi_space", ...names] : names;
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
    say(`sample: the file states ${length(stated)}, the typed ${field.value} ${unitText()} is kept`);
    return;
  }
  showEntered(stated, unitFor(stated));
  enteredFromHeader = true;
  headerMm = stated;
  $("thickness-note").textContent = "extracted from the file header";
  say(`thickness ${length(stated)}, from the sample file`);
}

// The time axis as the program understood it, in the log. A unit read wrongly shows up here
// as a span or a step that cannot be right, before anything is computed from it.
function sayAxis(role) {
  if (!slotReady(role)) return;
  const s = slots[role];
  const column = s.preview.columns[s.time];
  // As the library reads it: increasing, the repeated values left out
  const [first, last] = column.ends.map((v) => v * PS_PER[s.unit]).sort((a, b) => a - b);
  const points = s.preview.rows - column.repeats;
  const step = (last - first) / (points - 1);
  say(`${role}: time axis ${first.toFixed(2)} to ${last.toFixed(2)} ps, ` +
      `${points} points, step ${step.toPrecision(3)} ps`);
  if (column.decreasing) say(`${role}: the time decreases throughout, read in reverse order`);
  if (column.repeats) {
    say(`${role}: ${column.repeats} repeated time values, the first of each kept`);
  }
}

function loadChanged() {
  tracesRevision += 1;
  windowOverridden = false;
  lastLoadedPayload = null;
  lastRawSpectra = null;
  lastTracePayload = null;
  // Nothing entered means the data has to say, so that is where the thickness step starts.
  if ($("thickness_mm").value.trim() === "") $("thickness_from_data").checked = true;
  clearAfter("load");
  if (loaded()) showLoaded();
}

// One section per measurement, in beam order. A section folds to its head once it is answered:
// the trace read, its columns and time unit said, and for the sample a usable material name.
// The head then says what was taken. The next section still to answer opens by itself, so the
// open one is the one that asks for something. A section is folded only as it becomes answered,
// so one the person opened again stays open.
const answeredBefore = {};

function slotAnswered(role) {
  return slotReady(role) && (role !== "sample" || (materialName() !== null && materialProblem() === null));
}

function drawFolds() {
  let opened = false;
  for (const role of SLOTS) {
    const answered = slotAnswered(role);
    const s = slots[role];
    const summary = $(`${role}-summary`);
    if (summary) {
      summary.textContent = "";
      if (s) {
        const parts = [s.preview.name, `${s.preview.rows} rows`];
        if (s.confirmed) parts.push(`time in ${s.unit}`);
        if (role === "sample" && materialName()) parts.push(`material ${materialName()}`);
        summary.append(parts.join(" · "));
        if (answered) {
          const mark = document.createElement("span");
          mark.className = "done";
          mark.textContent = " ✓";
          summary.append(mark);
        }
      }
    }
    const section = $(`${role}-slot`);
    // Never while someone types in it: the section folds once the field is left
    const typing = section && section.contains && section.contains(document.activeElement)
      && document.activeElement.tagName === "INPUT";
    if (typing) continue;
    if (section && answered && !answeredBefore[role]) section.open = false;
    if (section && !answered && !opened) {
      section.open = true;
      opened = true;
    }
    answeredBefore[role] = answered;
  }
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
  const timeColumn = s.time === null ? null : p.columns[s.time];
  if (timeColumn && timeColumn.decreasing) {
    note("time decreases throughout, as from a scan run backwards: read in reverse order");
  }
  if (timeColumn && timeColumn.repeats) {
    note(`${timeColumn.repeats} repeated time values, the first of each kept`);
  }
  for (const line of p.skipped) note(`skipped: ${line}`);
  for (const [key, value] of Object.entries(p.header)) {
    if (key !== "columns") note(`${key} = ${value}`);
  }

  // One dropdown above each column, the column's own name and unit under it, then its first
  // values, so a column is recognized by its numbers and not only by whoever named it.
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
      cell.textContent = value === undefined ? "" : value === null ? "nan" : previewNumber(value);
      row.append(cell);
    }
    head.append(row);
  }

  const unit = $(`${role}-unit`);
  unit.value = s.unit;
  unit.classList.toggle("wants-answer", !s.confirmed);
  $(`${role}-unit-say`).textContent = !s.confirmed ? "not stated in the file, please choose"
    : p.time_unit === s.unit ? "as the file states" : "confirmed";
  drawFolds();
}

// A value in the column preview, to six significant digits, with an exponent when the number
// is very small or very large. One rule for every column, so a column's values read alike
// whatever their size. Only the preview is rounded: the file is read at full precision.
function previewNumber(x) {
  const size = Math.abs(x);
  if (size !== 0 && (size < 1e-3 || size >= 1e5)) return x.toExponential(5);
  return String(Number(x.toPrecision(6)));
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
// The file's start goes first, the size of traces.HEAD on the server, so a binary file is
// refused without being read and sent in full.
const HEAD = 4096;

async function readFile(role, file) {
  reading(role, file.name);
  try {
    slotError(role, "");
    try {
      const head = toBase64(await file.slice(0, HEAD).arrayBuffer());
      await call("POST", "/api/head", { name: file.name, head });
    } catch (error) {
      slotError(role, String(error.message || error));
      return;
    }
    await readInto(role, { name: file.name, data: toBase64(await file.arrayBuffer()) });
  } finally {
    reading(role, "");
  }
}

// While a file is read and sent, its slot says so, so a large file does not look like a
// program that stopped answering
function reading(role, name) {
  const drop = $(`${role}-drop`);
  const say = drop.querySelector(".drop-say");
  drop.dataset.say ??= say.textContent;
  say.textContent = name ? `reading ${name}` : drop.dataset.say;
  drop.classList.toggle("reading", Boolean(name));
  if (name) pulseTogether();
}

// A real open dialog in the window. In a browser the file input stands in for it.
async function openFile(role) {
  const api = window.pywebview && window.pywebview.api;
  if (api && api.open_text) {
    const chosen = await api.open_text();
    if (!chosen) return;
    if (chosen.refused) {
      slotError(role, chosen.refused);
      return;
    }
    reading(role, chosen.name);
    try {
      await readInto(role, chosen);
    } finally {
      reading(role, "");
    }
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

// The example banner stands on the first two steps, and both show the same choice
const EXAMPLE_PICKERS = [["example", "load-example"], ["example-load", "load-example-load"]];

async function loadExamples() {
  const payload = await call("GET", "/api/examples");
  for (const [pick, go] of EXAMPLE_PICKERS) {
    const select = $(pick);
    for (const example of payload.examples) {
      const option = document.createElement("option");
      option.value = example.name;
      option.textContent = example.label;
      select.append(option);
    }
    $(go).disabled = !payload.examples.length;
  }
}

// An example chosen on the first step goes into the sections, and the log, once the load step
// is entered, as nothing is loaded before its step. Chosen on the load step, it goes in at once.
// Its material's name replaces a typed one: the example is a measurement of that material.
let pendingExample = null;

async function loadExample(pick) {
  try {
    pendingExample = await call("POST", "/api/example", { name: $(pick).value });
    materialFrom = null;
    if (current === "load") adoptPendingExample();
  } catch (error) {
    fail(String(error.message || error));
  }
}

function adoptPendingExample() {
  if (!pendingExample) return;
  const both = pendingExample;
  pendingExample = null;
  for (const role of SLOTS) {
    slotError(role, "");
    adopt(role, both[role], true, false);
  }
  loadChanged();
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

    // The drop field, and the section's head, so a file dropped on a folded section replaces it
    for (const drop of [$(`${role}-drop`), document.querySelector(`#${role}-slot > .slot-head`)]) {
      if (!drop) continue;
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
  }
  $("file-input").addEventListener("change", () => {
    const file = $("file-input").files[0];
    if (file) readFile($("file-input").dataset.slot, file);
  });
  for (const [pick, go] of EXAMPLE_PICKERS) {
    $(go).addEventListener("click", () => loadExample(pick));
    // Both banners show the same choice
    $(pick).addEventListener("change", () => {
      for (const [other] of EXAMPLE_PICKERS) $(other).value = $(pick).value;
    });
  }
  updateRail();
}

let windowOverridden = false;
let suggestedWindow = [null, null];
let traceSpan = null;

// The bounds say they are the suggestion while they are, and going back is offered once
// they are not.
function showWindowOrigin() {
  $("window-tag").hidden = windowOverridden;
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
// The flat region holds at least one FWHM of the reference pulse, the narrowest that can hold a
// pulse. A slider stops there, before the other one. A typed value closer than that is refused
// at the field, and the steps after wait.
function windowGap() {
  return lastEchoPayload ? lastEchoPayload.pulse_width_ps : 0;
}

function windowFieldsValid() {
  const start = Number($("window_start_ps").value);
  const end = Number($("window_end_ps").value);
  return !lastEchoPayload || end - start >= windowGap() - 1e-9;
}

function drawWindowGap() {
  const ok = windowFieldsValid();
  $("window-gap-say").hidden = ok;
  $("window-gap-say").textContent = ok ? "" : `The flat region needs at least `
    + `${windowGap().toFixed(2)} ps, one FWHM of the reference pulse. Please move start or end apart.`;
  for (const id of ["window_start_ps", "window_end_ps"]) $(id).classList.toggle("is-refused", !ok);
}

// which is "start" or "end", the bound moved
function windowChanged(from, which) {
  windowOverridden = true;
  // The bound not moved keeps its field's exact value: a slider snaps to its steps
  const slid = (bound) => from === "slide" && which === bound;
  let start = Number(slid("start") ? $("window_start_slide").value : $("window_start_ps").value);
  let end = Number(slid("end") ? $("window_end_slide").value : $("window_end_ps").value);
  if (from === "slide") {
    // The slider moved stops one FWHM before the other
    if (which === "start") start = Math.min(start, end - windowGap());
    else end = Math.max(end, start + windowGap());
    showWindow([start, end]);
  } else {
    // A typed value stays as typed, the other bound's slider follows the fields
    $("window_start_slide").value = start;
    $("window_end_slide").value = end;
  }
  showWindowOrigin();
  drawWindowGap();
  updateRail();
  if (!windowFieldsValid()) return;
  onFrame(() => previewWindow([Number($("window_start_ps").value), Number($("window_end_ps").value)],
                              Number($("t_rolloff_ps").value)));
  if (from !== "slide") changed("window");
}

function useSuggestedWindow() {
  windowOverridden = false;
  showWindow(suggestedWindow);
  showWindowOrigin();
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
  if (!response.ok) throw new Error(detailText(payload.detail) || response.statusText);
  return payload;
}

// The server's refusal as a sentence. A rejected field arrives as a list of objects, one per
// field, named here by the label it has on screen.
function detailText(detail) {
  if (!Array.isArray(detail)) return detail;
  return detail.map((e) => {
    const id = e.loc ? e.loc[e.loc.length - 1] : "";
    const label = document.getElementById(id)?.closest?.("label")?.querySelector?.(".name");
    const name = label ? label.textContent : String(id).replaceAll("_", " ");
    const msg = String(e.msg || "");
    if (msg.startsWith("Input should be ")) return `${name} must be ${msg.slice(16)}`;
    // A check of the app's own arrives as "Value error, <what is wrong>"
    if (msg.startsWith("Value error, ")) return `${name} ${msg.slice(13)}`;
    return `${name}: ${msg.toLowerCase()}`;
  }).join(", ");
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
// The traces' spectra as loaded, fetched once per pair for the preprocessing step
let lastRawSpectra = null;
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

// A step's findings go into the log once, as the step is left: the state the person moved on
// with. While a value is being adjusted the step runs again and again, and the log would fill
// with every intermediate answer. Actions a person starts (compute, extract, save) log at once.
const pendingLog = {};

function logOnLeaving(step, lines) {
  pendingLog[step] = lines;
}

function flushLog(step) {
  for (const line of pendingLog[step] || []) say(line);
  delete pendingLog[step];
}

// One redraw per frame while a slider is dragged, however many positions it reports
const frameQueued = new Set();
function onFrame(draw) {
  if (frameQueued.has(draw)) return;
  frameQueued.add(draw);
  const later = typeof requestAnimationFrame === "function" ? requestAnimationFrame : setTimeout;
  later(() => {
    frameQueued.delete(draw);
    draw();
  });
}

function runPreprocess() {
  return attempt(async () => {
    readings.preprocess = [];
    if (lastRawSpectra === null) {
      lastRawSpectra = (await call("POST", "/api/raw_spectra", form())).plot;
      noiseFromDefault();
    }
    const out = await call("POST", "/api/preprocess", form());
    readings.preprocess = out.readings;
    lastTracePayload = out.plot;
    logOnLeaving("preprocess", [
      ...out.readings.map((r) => `preprocessing, ${r.label.toLowerCase()}: ${inLine(r.value)}`),
      `preprocessing computed in ${out.elapsed_ms} ms`]);
  });
}

/* The main pulse step. The width is measured on the reference, the extent is the sample peak
 * +- this many widths. Moving the extent redraws the shading at once, the checks follow from
 * the server when it settles. */
let lastPulse = null;

function runPulse() {
  return attempt(async () => {
    readings.pulse = [];
    const out = await call("POST", "/api/pulse", form());
    readings.pulse = out.readings;
    lastPulse = out.plot;
    showPulseOrigin();
    drawPulsePs();
    logOnLeaving("pulse", [
      `main pulse range ± ${$("main_pulse_half_width").value} × FWHM`,
      ...out.readings.map((r) => `main pulse, ${r.label.toLowerCase()}: ${inLine(r.value)}`),
      `main pulse computed in ${out.elapsed_ms} ms`]);
  });
}

// The range in ps, for reading against the plot's time axis, to the precision of the pulse width
function drawPulsePs() {
  const half = Number($("main_pulse_half_width").value);
  const known = lastPulse && half > 0;
  $("pulse-ps-say").textContent = known
    ? `corresponds to ± ${(half * lastPulse.width_ps).toFixed(3)} ps` : "";
}

function showPulseOrigin() {
  const off = Number($("main_pulse_half_width").value) !== 2;
  $("half-width-tag").hidden = off;
  $("pulse-auto").hidden = !off;
}

// Dragging the slider moves the shading and the range in ps at once, here. The step runs again
// once the slider is let go, or as a typed value settles.
function pulseChanged(from) {
  if (from === "slide") $("main_pulse_half_width").value = Number($("half_width_slide").value).toFixed(1);
  else $("half_width_slide").value = $("main_pulse_half_width").value;
  const half = Number($("main_pulse_half_width").value);
  if (lastPulse && half > 0) {
    lastPulse.half_width = half;
    lastPulse.extent_ps = [-half * lastPulse.width_ps, half * lastPulse.width_ps];
    onFrame(drawPulse);
  }
  showPulseOrigin();
  drawPulsePs();
  if (from !== "slide" && pulseFieldsValid()) changed("pulse");
}

// The main pulse step's fields hold values the server can take: an extent above 0 and an
// index range above 1 that ascends
function pulseFieldsValid() {
  const value = (id) => ($(id).value.trim() === "" ? NaN : Number($(id).value));
  const half = value("main_pulse_half_width");
  const lo = value("echo_n_min");
  const hi = value("echo_n_max");
  return half > 0 && lo > 1 && hi > lo;
}

function usePulseDefault() {
  $("main_pulse_half_width").value = "2";
  pulseChanged("field");
}

/* Two panes on a time axis that starts at the sample's peak: the sample with the reference
 * laid over it by the cross-correlation delay, and both Hilbert envelopes |E| on a log scale,
 * the extent shaded in both. The view is set once from the measured width and stays while the
 * extent moves. */
function drawPulse() {
  const div = $("pulse-plot");
  const show = current === "pulse" && lastPulse !== null;
  div.hidden = !show;
  if (!show) return;
  const p = lastPulse;
  const c = theme();
  const [lo, hi] = p.extent_ps;
  const shade = (yref) => ({ type: "rect", xref: "x", yref, x0: lo, x1: hi, y0: 0, y1: 1,
                             fillcolor: tint(c.accent, 0.12), line: { width: 0 }, layer: "below" });
  // Where the first echo can arrive, 2 n delay / (n - n_ambient) after the peak, from n_max (earliest)
  // to n_min (latest). The library's first_echo_delay() in echo_analysis.py, repeated here only
  // because the range follows the fields while typing, without a request per key.
  const shapes = [shade("y domain"), shade("y2 domain")];
  const nLo = Number($("echo_n_min").value);
  const nHi = Number($("echo_n_max").value);
  if (p.delay_ps > 0 && nLo > p.n_ambient && nHi > nLo) {
    const at = (n) => 2 * n * p.delay_ps / (n - p.n_ambient);
    for (const yref of ["y domain", "y2 domain"]) {
      shapes.push({ type: "rect", xref: "x", yref, x0: at(nHi), x1: at(nLo), y0: 0, y1: 1,
                    fillcolor: tint(c.muted, 0.06), layer: "below",
                    line: { color: c.muted, width: 1, dash: "dash" } });
    }
  }
  if (p.first_echo_ps !== null) {
    shapes.push({ type: "line", xref: "x", yref: "paper", x0: p.first_echo_ps,
                  x1: p.first_echo_ps, y0: 0, y1: 1, line: { color: c.accent, width: 1.5 } });
  }
  const ps = (name) => `%{x:.3f} ps<br>%{y:.3g}<extra>${name}</extra>`;
  react(div, [
    { x: p.time_ps, y: p.reference, name: "reference, moved by the delay", mode: "lines",
      line: { color: c.muted, width: 1 }, hovertemplate: ps("reference") },
    { x: p.time_ps, y: p.sample, name: "sample", mode: "lines",
      line: { color: c.ink, width: 1.2 }, hovertemplate: ps("sample") },
    { x: p.time_ps, y: p.reference_envelope, yaxis: "y2", mode: "lines", showlegend: false,
      line: { color: c.muted, width: 1 }, hovertemplate: ps("reference |E|") },
    { x: p.time_ps, y: p.sample_envelope, yaxis: "y2", mode: "lines", showlegend: false,
      line: { color: c.ink, width: 1.2 }, hovertemplate: ps("sample |E|") },
  ], Object.assign(base(c, `pulse ${tracesRevision}`), {
    margin: { l: 70, r: 20, t: 30, b: 66 }, hovermode: "closest",
    legend: { orientation: "h", x: 0, y: 1.02, yanchor: "bottom", font: { size: LEGEND_SIZE } },
    xaxis: axis(c, { anchor: "y2", range: [-p.view_ps, p.view_right_ps ?? p.view_ps],
                     title: { text: "Time from the sample peak (ps)" } }),
    yaxis: axis(c, { domain: [0.55, 1], title: { text: "Amplitude (a.u.)" }, exponentformat: "power" }),
    yaxis2: axis(c, { domain: [0, 0.45], type: "log", title: { text: "Envelope (a.u.)" },
                      exponentformat: "power", anchor: "x" }),
    shapes,
  }), CONFIG);
}

function runSignal() {
  return attempt(async () => {
    readings.signal = [];
    const out = await call("POST", "/api/signal", form());
    readings.signal = out.readings;
    lastEchoPayload = out.plot;
    const found = out.readings.find((r) => r.id === "echo.count" || r.id === "echo.resolution");
    // What the first echo implies, the rough values the later steps are compared against
    logOnLeaving("signal", [
      `echo analysis: ${found ? found.value : "done"} (computed in ${out.elapsed_ms} ms)`,
      ...out.readings.filter((x) => x.id === "echo.index" || x.id === "echo.estimate")
        .map((r) => `echo analysis, ${r.label.toLowerCase()}: ${inLine(r.value)}`)]);
  });
}

// The window is the echo analysis's suggestion until a person moves it. The same request as
// the echo step, which the server answers from its cache, with the window in force.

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
    showWindowOrigin();
    const [start, end] = out.plot.window_ps;
    const line = `window ${start.toFixed(2)} to ${end.toFixed(2)} ps, ${origin}, roll-off ` +
                 `${out.plot.t_rolloff_ps} ps, lowest frequency ${$("freq_min_thz").value} THz`;
    logOnLeaving("window", [line]);
  });
}

// Entering the step runs quasi-space, under a second, and compares the estimates. The local
// algorithms take seconds each, they run from the footer. Typing a thickness sends one request
// per pause, and only the newest answer is shown: an older one arriving late would show the
// index of a value no longer in the field.
let thicknessAsked = 0;

function runThickness() {
  const asked = ++thicknessAsked;
  // Until its first answer the quasi-space box says it is running, as the algorithm boxes do
  qsWaiting = !qsTried;
  drawTree();
  return attempt(async () => {
    readings.thickness = [];
    let out;
    try {
      out = await call("POST", "/api/thickness", { ...form(), compute_spectrum: true });
    } finally {
      // Answered or refused, the newest request ends the waiting
      if (asked === thicknessAsked && qsWaiting) {
        qsWaiting = false;
        drawTree();
      }
    }
    if (asked !== thicknessAsked) return;
    readings.thickness = out.readings;
    computedMm = out.spectrum_um === null ? null : out.spectrum_um / 1e3;
    echoMm = out.echo_um === null ? null : out.echo_um / 1e3;
    pulseIndex = out.pulse_index;
    lastQs = out.quasi_space;
    qsTried = true;
    sayThickness(computedMm === null
      ? `quasi-space: no Fabry-Pérot peak found (${out.method})`
      : `quasi-space: ${length(computedMm)}`);
    const shown = computedMm !== null ? computedMm : echoMm;
    if (!unitPicked && $("thickness_mm").value.trim() === "" && shown !== null) {
      $("thickness_unit").value = unitFor(shown);
    }
    // Quasi-space seeds unless it found nothing: the echo timing takes over then, once per
    // set of inputs, so choosing quasi-space again afterwards sticks
    if (computedMm === null && echoMm !== null && source() === "spectrum" && !echoTookOver) {
      echoTookOver = true;
      $("thickness_from_echo").checked = true;
      say(`seed: echo timing, ${length(echoMm)}, as quasi-space found no peak`);
      treeChanged();
    }
    drawTree();
  });
}

// What quasi-space found on entry, the index the pulse delay implies at the seed, and what
// the local algorithms gave, null until they ran on the inputs as they are
let qsTried = false;
let qsWaiting = false;
let pulseIndex = null;
let lastQs = null;
let treeResult = null;
let treeLive = [];

function forgetComputed() {
  computedMm = null;
  echoMm = null;
  echoTookOver = false;
  qsTried = false;
  pulseIndex = null;
  lastQs = null;
  forgetTree();
  lastThicknessLine = null;
}

function forgetTree() {
  treeResult = null;
  treeLive = [];
  drawTree();
}

// A seed, a tick or the index changed: the local algorithms' answers go, quasi-space runs again
function treeChanged() {
  forgetTree();
  changed("thickness");
}

// Every box still running pulses in step: each pulse started when its box began to run, so
// they are set to one start on the page's clock, which a pulse that joins later shares
function pulseTogether() {
  if (!document.getAnimations) return;
  for (const pulse of document.getAnimations()) {
    if (pulse.animationName === "busy" || pulse.animationName === "busy-frame") pulse.startTime = 0;
  }
}

function drawTree(plots = true) {
  if (!$("seed-qs")) return;
  const refine = refineOn();
  // The echo seed is offered only when the echo analysis timed an echo
  $("node-echo").hidden = echoMm === null;
  if (echoMm === null && $("thickness_from_echo").checked) $("thickness_from_data").checked = true;
  const from = source();
  $("seed-qs").classList.toggle("running", qsWaiting);
  $("node-qs").classList.toggle("busy", qsWaiting);
  $("seed-qs").textContent = qsWaiting ? "running" : computedMm !== null ? length(computedMm)
    : qsTried ? "no peak found" : "";
  $("seed-echo").textContent = echoMm === null ? "" : length(echoMm);
  $("node-qs").classList.toggle("on", from === "spectrum");
  $("node-echo").classList.toggle("on", from === "echo");
  $("node-entered").classList.toggle("on", from === "typed");
  const values = treeResult ? treeResult.values : treeLive;
  for (const name of ALGORITHMS) {
    const ticked = $(`alg-${name}`).checked;
    const box = $(`val-${name}`);
    const entry = values.find((v) => v.name === name);
    const pending = treeJob && ticked && !entry;
    box.classList.toggle("failed", Boolean(entry && entry.d_m === null));
    box.classList.toggle("running", pending);
    $(`node-${name}`).classList.toggle("busy", pending);
    box.textContent = pending ? "running" : !entry ? "" : entry.d_m === null ? "failed"
      : length(entry.d_m * 1e3);
    box.title = entry ? (entry.reason || `${entry.seconds} s`) : "";
    $(`node-${name}`).classList.toggle("idle", !refine || !ticked);
    $(`node-${name}`).classList.toggle("on", refine && Boolean(entry && entry.d_m !== null));
  }
  pulseTogether();
  $("n_guess").placeholder = pulseIndex === null ? "" : pulseIndex.toFixed(3);
  $("n_guess").title = pulseIndex === null ? ""
    : `${pulseIndex.toFixed(3)} from the pulse delay at the seed, type one to replace it`;
  const found = values.filter((v) => v.d_m !== null).length;
  $("node-route").classList.toggle("on", seedMm() !== null);
  $("qs-median").disabled = !refine;
  $("combine").textContent = !refine ? "bypassed" : found === 1 ? "single value" : "median";
  $("node-combine").classList.toggle("idle", !refine);
  $("node-combine").classList.toggle("on", refine && found > 0);
  const used = thicknessInForce();
  $("thickness-used").textContent = used === null ? "" : length(used);
  $("node-used").classList.toggle("on", used !== null);
  $("thickness-computed").textContent = !refine || !treeResult ? ""
    : treeResult.chain ? `result file: ${treeResult.chain}` : "no local algorithm returned a value";
  if (treeJob) {
    const ticked = ALGORITHMS.filter((name) => $(`alg-${name}`).checked).length;
    $("foot-where").textContent = `local algorithms: ${values.length} of ${ticked} done`;
  }
  drawWires();
  if (plots) drawThicknessPlots();
}

/* The wires between the nodes, from where the nodes sit on screen. A wire that carries the
 * thickness is solid in the accent, one that does not is dashed: the unticked algorithms,
 * and either the refinement or the bypass over the top, whichever is not in use. */
function drawWires() {
  const svg = $("tree-wires");
  const tree = $("tree");
  if (!svg || !tree || !tree.getBoundingClientRect) return;
  const box = tree.getBoundingClientRect();
  if (!box.width) return;
  const at = (id) => {
    const r = $(id).getBoundingClientRect();
    return { left: r.left - box.left, right: r.right - box.left, top: r.top - box.top,
             bottom: r.bottom - box.top, mid: r.top - box.top + r.height / 2 };
  };
  const curve = (a, b) => {
    const bend = (b.x - a.x) / 2;
    return `M${a.x},${a.y} C${a.x + bend},${a.y} ${b.x - bend},${b.y} ${b.x},${b.y}`;
  };
  const refine = refineOn();
  const from = source();
  const route = at("node-route");
  const bypass = at("port-bypass");
  const into = at("port-refine");
  const combine = at("node-combine");
  const used = at("node-used");
  const values = treeResult ? treeResult.values : treeLive;
  const paths = [];
  const wire = (d, on) => paths.push(`<path class="wire ${on ? "on" : "off"}" d="${d}"/>`);
  for (const [id, value] of [["node-qs", "spectrum"], ["node-echo", "echo"],
                             ["node-entered", "typed"]]) {
    if ($(id).hidden) continue;
    const seed = at(id);
    const chosen = from === value;
    wire(curve({ x: seed.right, y: seed.mid }, { x: route.left, y: route.mid }), chosen);
  }
  for (const name of ALGORITHMS) {
    const node = at(`node-${name}`);
    const ticked = $(`alg-${name}`).checked;
    const entry = values.find((v) => v.name === name);
    wire(curve({ x: into.right, y: into.mid }, { x: node.left, y: node.mid }), refine && ticked);
    wire(curve({ x: node.right, y: node.mid }, { x: combine.left, y: combine.mid }),
         refine && ticked && Boolean(entry && entry.d_m !== null));
  }
  wire(curve({ x: combine.right, y: combine.mid }, { x: used.left, y: used.mid }), refine);
  // Quasi-space's vote, up into the lane over the algorithms and down into the median from
  // the left, the bypass's counterpart. It carries a value only while refining, and only once
  // quasi-space found one.
  if (qsVotes()) {
    const qs = at("node-qs");
    const top = at("node-oe").top - 14;
    const xs = qs.right;
    const xe = combine.left;
    wire(`M${xs},${qs.mid} C${xs + 25},${qs.mid} ${xs + 25},${top} ${xs + 50},${top} `
         + `L${xe - 50},${top} C${xe - 25},${top} ${xe - 25},${combine.mid} ${xe},${combine.mid}`,
         refine && computedMm !== null);
  }
  // The bypass, from its port down into the lane under the algorithms and up into the end
  const lane = at("node-qs_scheller").bottom + 22;
  const x0 = bypass.right;
  const x1 = used.left;
  wire(`M${x0},${bypass.mid} C${x0 + 25},${bypass.mid} ${x0 + 25},${lane} ${x0 + 50},${lane} `
       + `L${x1 - 50},${lane} C${x1 - 25},${lane} ${x1 - 25},${used.mid} ${x1},${used.mid}`,
       !refine);
  svg.innerHTML = paths.join("");
}

let treeJob = false;

async function computeThickness() {
  clearAfter("thickness");
  forgetTree();
  running = true;
  treeJob = true;
  drawTree();
  updateRail();
  clearFailure();
  try {
    const started = await call("POST", "/api/thickness_jobs", form());
    currentJob = started.id;
    serverLinesShown = 0;
    let job;
    do {
      await new Promise((resolve) => setTimeout(resolve, POLL_MS));
      job = await call("GET", `/api/jobs/${currentJob}`);
      takeServerLines(job);
      // The tree on every poll, the plots only when another algorithm has landed
      const latest = (job.latest || {}).values || [];
      const landed = latest.length !== treeLive.length;
      treeLive = latest;
      drawTree(landed);
    } while (job.status === "running");
    $("foot-where").textContent = `step ${STEPS.indexOf(current) + 1} of ${STEPS.length}`;
    if (job.status === "done") {
      treeResult = job.result;
      // The index qs_scheller actually ran with, so the field's hint matches the run
      if (treeResult.n_guess_origin === "pulse delay") pulseIndex = treeResult.n_guess;
      const used = thicknessInForce();
      say(used === null ? "thickness: no local algorithm returned a value"
        : `thickness ${length(used)}, ${treeResult.chain}`);
    } else if (job.status === "failed") {
      fail(job.error);
    }
  } catch (error) {
    fail(String(error.message || error));
  } finally {
    currentJob = null;
    running = false;
    treeJob = false;
    drawTree();
    updateRail();
  }
}

// Entering the extraction: the optimizer bounds against the echo's index, before any fit.
// Kept apart from what a run reports, which joins them below.
let boundsReadings = [];
// The band the extraction will cover, known on entering its step, before the fit
let extractBand;

function runBounds() {
  return attempt(async () => {
    boundsReadings = [];
    readings.extract = [];
    extractBand = undefined;
    const answer = await call("POST", "/api/bounds", form());
    boundsReadings = answer.readings;
    extractBand = answer.band_thz;
    readings.extract = [...boundsReadings];
    if (lastSpectrum === null) drawSpectrum();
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

// The material's name, in the sample's slot. The sample's input suggests one: the material
// its header names, else its file name, "material" for a paste. A typed name is kept, and a
// field left empty takes the suggestion back, as a result file needs a name for its columns.
let materialFrom = null;
let materialSuggested = "";

function suggestMaterial(name) {
  materialSuggested = name || "";
  if (materialFrom === "user") return;
  $("material").value = materialSuggested;
  materialFrom = materialSuggested ? "input" : null;
  drawMaterialCheck();
  updateRail();
}

function materialName() {
  return ($("material").value || "").trim() || null;
}

// The material's name also names its result file, <material>.csv, so it has to be a file name on
// Windows, macOS and Linux, as phoeniks.io.session.check_name says. Said as the name is typed,
// and the run waits, so no run is lost to it. The server checks again when the run starts.
const RESERVED = /^(con|prn|aux|nul|com[1-9]|lpt[1-9])$/i;

function materialProblem(name = ($("material").value || "").trim()) {
  const forbidden = name.match(/[<>:"/\\|?*\x00-\x1f\x7f]/);
  if (forbidden) {
    const shown = forbidden[0] < " " || forbidden[0] === "\x7f" ? "a control character" : `"${forbidden[0]}"`;
    return `A file name cannot hold ${shown}, and the result file is named after the material. `
      + "Please give a material name without this symbol.";
  }
  if (name.startsWith(".")) {
    return "A file name starting with a dot is hidden on macOS and Linux, and the result file is "
      + "named after the material. Please give a material name that does not start with a dot.";
  }
  if (RESERVED.test(name.split(".")[0])) {
    return `Windows keeps ${name.split(".")[0]} for a device, and the result file is named after `
      + "the material. Please give another material name.";
  }
  if (name.length > 96) {
    return "A file name holds 100 characters at most, and the result file is named after the "
      + "material. Please give a material name of 96 characters at most.";
  }
  return null;
}

// The name the button offers: each symbol a file name cannot hold replaced by "_", a leading dot
// as well, a device name of Windows with "_" after it, cut to 96 characters. Offered, never put
// in by itself: the person decides what the material is called.
function materialCompatible(name) {
  let fixed = name.replace(/[<>:"/\\|?*\x00-\x1f\x7f]/g, "_").replace(/^\./, "_");
  if (RESERVED.test(fixed.split(".")[0])) fixed = fixed.replace(/^[^.]*/, (stem) => `${stem}_`);
  return fixed.slice(0, 96).trim();
}

function drawMaterialCheck() {
  drawFolds();
  const problem = materialProblem();
  $("material-file").hidden = problem === null;
  $("material-file").textContent = problem || "";
  $("material").classList.toggle("is-refused", problem !== null);
  const offer = problem === null ? "" : materialCompatible($("material").value.trim());
  $("material-fix").hidden = !offer || materialProblem(offer) !== null;
  $("material-fix").textContent = `use "${offer}"`;
}

function useCompatibleMaterial() {
  $("material").value = materialCompatible($("material").value.trim());
  materialFrom = "user";
  drawMaterialCheck();
  updateRail();
  drawSave();
}

// The sample file's name without its extension, "coc_sample.csv" giving "coc_sample". A
// paste has no name to offer, and the field stays empty.
function suggestSessionName(fileName) {
  if (nameFrom === "user") return;
  $("save-name").value = fileName.replace(/\.[^./]*$/, "").replaceAll("/", "_");
  nameFrom = fileName ? "file" : null;
}

// Save is the step's action, in its panel. It waits for a folder: the folder row's button reads
// select folder and glows until one is chosen, change after. A run saved once is not saved
// twice.
function drawSave() {
  const folder = $("save-folder").value.trim();
  const same = savedSession !== null && savedSession.folder === folder
    && savedSession.name === $("save-name").value;
  // Another choice of columns or grid is another file, which can be saved as a run of its own
  const done = lastResult && lastResult.savedAs && lastResult.savedWith === fileChoice();
  $("save").disabled = !lastResult || Boolean(done) || !folder;
  $("save").textContent = done ? "saved" : same ? "save this run" : "save";
  const onSave = current === "save";
  // The intro names the result files this save writes, one per material, as files are shown
  drawResultFiles([materialName() || "material"]);
  // A browser has no folder dialog: there the path is typed. Asked here, as the window's bridge
  // to the dialog is ready only after the page loaded.
  $("save-folder").placeholder = hasBridge("pick_folder") ? "no folder selected"
    : "type the folder's path";
  $("select-folder").textContent = folder ? "change" : "select folder";
  $("select-folder").classList.toggle("beckon", onSave && !folder);
  // Once saved, the native window offers the zip in the file manager where save stood
  const shown = Boolean(done) && Boolean(lastResult.savedFile) && hasBridge("reveal");
  $("save").hidden = shown;
  $("save").classList.toggle("beckon", onSave && !$("save").disabled);
  $("reveal").hidden = !shown;
  drawGrid();
}

function drawResultFiles(materials) {
  const out = $("save-result-files");
  out.textContent = materials.length > 1 ? "the result files " : "the result file ";
  materials.forEach((material, i) => {
    if (i > 0) out.append(i === materials.length - 1 ? " and " : ", ");
    const code = document.createElement("code");
    code.textContent = `${material}.csv`;
    out.append(code);
  });
}

// The columns and the grid chosen for the result file, the same for every run of a sitting until
// changed
function fileOptions() {
  return { columns: [["alpha", "save-alpha"], ["k", "save-k"]]
             .filter(([, id]) => $(id).checked).map(([name]) => name),
           full_grid: $("save-grid-full").checked, material: materialName() };
}

function fileChoice() {
  return JSON.stringify(fileOptions());
}

function ordinal(n) {
  const tens = n % 100;
  const suffix = tens >= 11 && tens <= 13 ? "th" : ({ 1: "st", 2: "nd", 3: "rd" })[n % 10] || "th";
  return `${n}${suffix}`;
}

// What each grid writes, from the finished run
function drawGrid() {
  const g = lastResult && lastResult.grid;
  if (!g) return;
  const ghz = (x) => `${Number(x.toPrecision(3))} GHz`;
  // Numbers only, so markup for the italic variable is safe here
  $("grid-adapted").innerHTML = `every ${ordinal(g.step)} computed frequency, `
    + `Δ<i>f</i> = ${ghz(g.adapted_ghz)}, ${g.adapted_rows} rows`;
  $("grid-full").innerHTML = `all computed frequencies, Δ<i>f</i> = ${ghz(g.full_ghz)}, `
    + `${g.full_rows} rows`;
}

function hasBridge(name) {
  const api = window.pywebview && window.pywebview.api;
  return Boolean(api && api[name]);
}

async function reveal() {
  const shown = await window.pywebview.api.reveal(lastResult.savedFolder, lastResult.savedFile);
  if (!shown) say(`not shown: ${lastResult.savedFile} is no longer where it was saved`);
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
  const choice = fileChoice();
  try {
    // The server holds the finished result with the files it was computed from, and writes them
    // A name phoeniks suggested, or none, moves on to a free one when its zip holds other traces
    const suggested = nameFrom !== "user" || name.trim() === "";
    const out = await call("POST", "/api/save", Object.assign({
      job: lastResult.job, folder, name, suggested,
      log: `${logHeading()}\n${runLog(lines, logMarks)}`,
    }, fileOptions()));
    if (out.name !== name.trim()) {
      $("save-name").value = out.name;
      if (name.trim()) say(`${name.trim()}.zip holds other traces, saved as ${out.name}.zip instead`);
    }
    lastResult.savedWith = choice;
    lastResult.savedAs = `${out.session}/runs/${out.run}`;
    Object.assign(lastResult, { savedFolder: folder, savedFile: out.file });
    logMarks.savedRuns.push(lastResult.savedAs);
    savedSession = { folder, name: out.name };
    try { localStorage.setItem(FOLDER_KEY, folder); } catch { /* remembered or not */ }
    // The session name only. The folder was chosen by a person and the log is written to be
    // pasted into a message.
    const wrote = out.new ? `new session ${out.file}, with raw/ and runs/${out.run}`
      : `runs/${out.run} added to ${out.file}`;
    const opts = fileOptions();
    say(`saved: ${wrote}, ${out.result} with ${["n", ...opts.columns].join(", ")} on the `
        + `${opts.full_grid ? "full" : "adapted"} grid`);
    logMarks.savedUpTo = lines.length;
    $("save-report").textContent = `saved: ${wrote}`;
  } catch (error) {
    const message = String(error.message || error);
    say(`not saved: ${message}`);
    $("save-report").textContent = `not saved: ${message}`;
  }
  updateRail();
}

let currentJob = null;

let running = false;

// The optimizer reports every frequency it has solved, so the panes fill in as it goes, from
// the peak of |H| up and then down, and the count is the progress, nothing estimated.
function showProgress(job) {
  const partial = job.partial || {};
  if (!partial.n || !partial.n.length) return;
  spectrumPlot(liveSpectrum(partial, (job.latest || {}).band_thz));
  const { frequencies_done: done, frequencies: total } = job.latest || {};
  if (total) $("foot-where").textContent = `optimizing: ${done} of ${total} frequencies`;
}

// The points in frequency order, the sweep having found them up from the peak and then down,
// over the band the optimizer covers, so the axis stands still while the curve grows
function liveSpectrum(partial, band) {
  const order = partial.freq_thz.map((_, i) => i).sort((a, b) => partial.freq_thz[a]
                                                                 - partial.freq_thz[b]);
  return { freq_thz: order.map((i) => partial.freq_thz[i]), n: order.map((i) => partial.n[i]),
           alpha: order.map((i) => partial.alpha[i]), band_thz: band };
}

async function run() {
  running = true;
  runRevision += 1;
  updateRail();
  clearFailure();
  try {
    const request = form();
    if (logMarks.loadEnd === null) logMarks.loadEnd = lines.length;
    const started = await call("POST", "/api/jobs", request);
    currentJob = started.id;
    serverLinesShown = 0;
    let job;
    do {
      await new Promise((resolve) => setTimeout(resolve, POLL_MS));
      job = await call("GET", `/api/jobs/${currentJob}`);
      takeServerLines(job);
      showProgress(job);
    } while (job.status === "running");
    $("foot-where").textContent = `step ${STEPS.indexOf(current) + 1} of ${STEPS.length}`;

    if (job.status === "done") {
      readings.extract = [...boundsReadings, ...job.result.readings];
      done.add("extract");
      spectrumPlot(job.result.plot);
      drawChecks();
      lastResult = { job: currentJob, grid: job.result.grid, reference: request.reference,
                     sample: request.sample, savedAs: null };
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
    running = false;
    updateRail();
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
// The footer's shadow says the step goes on below the window. Checked on a scroll, and
// whenever the step area or anything in it changes size: a panel shown, a plot drawn.
function mountMoreBelow() {
  const body = document.querySelector(".canvas-body");
  if (!body) return;
  const mark = () => $("next").closest(".foot").classList.toggle(
    "more-below", body.scrollTop + body.clientHeight < body.scrollHeight - 2);
  body.addEventListener("scroll", mark, { passive: true });
  if (typeof ResizeObserver === "undefined") return;
  const observer = new ResizeObserver(mark);
  observer.observe(body);
  for (const child of body.children) observer.observe(child);
}

function mountPlotResize() {
  if (typeof ResizeObserver === "undefined") return;
  const observer = new ResizeObserver((entries) => {
    for (const entry of entries) {
      if (entry.target.id === "tree") drawWires();
      else if (entry.target.offsetParent !== null) Plotly.Plots.resize(entry.target);
    }
  });
  for (const id of ["time-plot", "raw-spectrum-plot", "pulse-plot", "spectrum-plot",
                    "plot-quasi-space",
                    "plot-median", ...ALGORITHMS.map((name) => `plot-${name}`)]) {
    observer.observe($(id));
  }
  // The wires follow the nodes: a window resized, or the step shown, moves them
  observer.observe($("tree"));
}

function mountGrip() {
  const canvas = document.querySelector(".canvas");
  const grip = $("grip");
  const head = document.querySelector(".console-head");
  if (!canvas || !grip || !head) return;

  const floor = () => {
    const style = getComputedStyle(logBox);
    const line = parseFloat(style.lineHeight) || 20;
    const pad = parseFloat(style.marginTop) + parseFloat(style.marginBottom);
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

/* The manual. The page holds topic names, the server says once at load which page and anchor
 * each one is and whether the manual is built. A mark is drawn only where a topic has a
 * destination, so none offers an explanation it cannot open. */
let manualTopics = {};
let manualBuilt = false;
let manualNote = "";

async function loadManual() {
  try {
    const reply = await call("GET", "/api/manual");
    manualBuilt = reply.built === true;
    manualNote = reply.note || "";
    manualTopics = reply.topics || {};
  } catch {
    manualBuilt = false;
    manualTopics = {};
  }
  if (!manualBuilt && manualNote) say(manualNote);
  for (const mark of document.querySelectorAll("[data-manual]")) {
    mark.hidden = !manualUrl(mark.dataset.manual);
  }
  drawChecks();
}

function manualUrl(topic) {
  if (!topic || !manualBuilt) return null;
  return manualTopics[topic] || null;
}

// The mark for a topic, an "i" in a circle, or null when the manual has nothing behind it. Its
// own target beside the row: clicking a check goes to the field that moves it, the mark explains
// it.
function manualButton(topic) {
  if (!manualUrl(topic)) return null;
  const button = document.createElement("button");
  button.type = "button";
  button.className = "manual";
  button.dataset.manual = topic;
  button.title = "What this means";
  button.setAttribute("aria-label", "explain this in the manual");
  button.textContent = "i";
  return button;
}

// The page's ground as #rrggbb, the only spelling the window layer takes for a background
function hexGround() {
  return hexColor(getComputedStyle(document.body).backgroundColor);
}

// A computed color as #rrggbb, white when it is transparent or cannot be read
function hexColor(value) {
  const parts = (value || "").match(/[\d.]+/g);
  if (!parts || parts.length < 3 || Number(parts[3] ?? 1) === 0) return "#ffffff";
  return "#" + parts.slice(0, 3)
    .map((v) => Math.min(255, Math.max(0, Math.round(Number(v)))).toString(16).padStart(2, "0"))
    .join("");
}

// A native window loads only absolute addresses, so the topic's path is resolved against the
// page's own address first. The theme goes along, so the manual and the about page wear the
// one in force here:
// light or dark when pinned, auto while following the desktop.
function pageHref(url) {
  try {
    const href = new URL(url, window.location.href);
    href.searchParams.set("theme", document.documentElement.dataset.theme || "auto");
    return href.href;
  } catch {
    return url;
  }
}

async function openManual(topic) {
  const url = manualUrl(topic);
  if (!url) {
    if (manualNote) say(manualNote);
    return;
  }
  const href = pageHref(url);
  const api = window.pywebview && window.pywebview.api;
  if (api && api.open_manual) {
    try {
      if (await api.open_manual(href, hexGround())) return;
    } catch (error) {
      say(`manual window: ${error.message || error}`);
    }
  }
  // In a browser, one named tab that every later i button reuses
  window.open(href, "phoeniks-manual");
}

// Ends the program where it runs in the browser. The tab cannot close itself, so it says that
// phoeniks has stopped, and anything not saved is gone with it.
async function quitProgram() {
  if (!window.confirm("Quit phoeniks? Anything not saved is lost.")) return;
  try {
    // An empty JSON body: the server takes a POST only as JSON, which no other page can send
    await call("POST", "/api/quit", {});
  } catch (error) {
    say(`quit: ${error.message || error}`);
    return;
  }
  document.body.replaceChildren();
  const note = document.createElement("p");
  note.className = "stopped";
  note.textContent = "phoeniks has stopped. You can close this tab.";
  document.body.append(note);
}

// The about page in its own window, reused like the manual's, with the theme in force here
async function openAbout() {
  const href = pageHref("/static/about.html");
  const api = window.pywebview && window.pywebview.api;
  if (api && api.open_about) {
    try {
      if (await api.open_about(href, hexGround())) return;
    } catch (error) {
      say(`about window: ${error.message || error}`);
    }
  }
  window.open(href, "phoeniks-about");
}

// What produced this, in the masthead and as the first line of the log. A log is pasted into
// a bug report, so the build travels with it, and it is written again after a clear so a
// copied log is never anonymous.
let buildId = "";

async function stamp() {
  try {
    const build = await call("GET", "/api/build");
    buildId = build.build;
    $("quit").hidden = !build.quit;
  } catch {
    buildId = "build unknown";
  }
  $("build").textContent = shownBuild();
  say(`phoeniks ${shownBuild()}`);
}

// The version as a person reads it: "v2026.12.8 (a3ed13e)". A bare date-shaped number beside the
// name reads as a date. The number itself, in files and the package, stays without the v.
function shownBuild() {
  return /^\d/.test(buildId) ? `v${buildId}` : buildId;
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
  // A decimal comma becomes a point as it is typed, so 1,3 reads as 1.3 wherever the
  // keyboard puts a comma. Capturing, so the field holds the point before its own listener runs.
  document.addEventListener("input", (event) => {
    const el = event.target;
    if (!el.matches || !el.matches("input[inputmode]") || !el.value.includes(",")) return;
    const caret = el.selectionStart;
    el.value = el.value.replaceAll(",", ".");
    el.setSelectionRange(caret, caret);
  }, true);
  // Each field belongs to one step.
  // A value on its way, 1 before 12, waits; one left behind invalid goes to the server, which
  // says what is wrong with it.
  $("noise_from_thz").addEventListener("input", () => noiseFromChanged("field"));
  $("noise_from_thz").addEventListener("change", () => {
    if (!noiseFromValid()) changed("preprocess");
  });
  $("noise_from_slide").addEventListener("input", () => noiseFromChanged("slide"));
  $("noise_from_slide").addEventListener("change", () => {
    if (noiseFromValid()) changed("preprocess");
  });
  $("noise-auto").addEventListener("click", useNoiseDefault);
  for (const id of ["n_min", "n_max"]) {
    $(id).addEventListener("input", () => {
      lastResult = null;
      lastSpectrum = null;
      drawSpectrum();
      changed("extract");
    });
  }
  // The index range moves the echo band at once, the verdict follows from the server. A
  // value on its way, 1 before 1.4, waits; one left behind invalid goes to the server, which
  // says what is wrong with it.
  for (const id of ["echo_n_min", "echo_n_max"]) {
    $(id).addEventListener("input", () => {
      drawPulse();
      if (pulseFieldsValid()) changed("pulse");
    });
    $(id).addEventListener("change", () => {
      if (!pulseFieldsValid()) changed("pulse");
    });
  }
  $("max_echoes").addEventListener("input", () => changed("signal"));
  for (const id of ["t_rolloff_ps", "freq_min_thz"]) {
    $(id).addEventListener("input", () => changed("window"));
  }
  $("select-folder").addEventListener("click", pickFolder);
  $("save").addEventListener("click", save);
  $("reveal").addEventListener("click", reveal);
  $("save-folder").addEventListener("input", drawSave);
  for (const id of ["save-alpha", "save-k", "save-grid-adapted", "save-grid-full"]) {
    $(id).addEventListener("change", drawSave);
  }
  $("save-name").addEventListener("input", () => {
    nameFrom = "user";
    drawSave();
  });
  $("material-fix").addEventListener("click", useCompatibleMaterial);
  $("material").addEventListener("input", () => {
    materialFrom = "user";
    drawMaterialCheck();
    updateRail();
    drawSave();
  });
  $("material").addEventListener("change", () => {
    drawFolds();
    if ($("material").value.trim() !== "") return;
    materialFrom = null;
    suggestMaterial(materialSuggested);
    drawSave();
  });
  try { $("save-folder").value = localStorage.getItem(FOLDER_KEY) || ""; } catch { /* none */ }
  // Clicking into the field is choosing it, whether to fill it or to type over the header's.
  $("thickness_mm").addEventListener("focus", () => {
    if ($("thickness_typed").checked) return;
    $("thickness_typed").checked = true;
    treeChanged();
  });
  $("thickness_unit").addEventListener("focus", () => {
    if ($("thickness_typed").checked) return;
    $("thickness_typed").checked = true;
    treeChanged();
  });
  $("thickness_unit").addEventListener("change", unitChanged);
  $("thickness_mm").addEventListener("input", () => {
    enteredFromHeader = false;
    $("thickness-note").textContent = "";
    treeChanged();
  });
  $("compute").addEventListener("click", computeThickness);
  for (const radio of document.querySelectorAll('input[name="thickness_source"]')) {
    radio.addEventListener("change", treeChanged);
  }
  for (const id of ["route-refine", "route-bypass", "qs-median",
                    ...ALGORITHMS.map((name) => `alg-${name}`)]) {
    $(id).addEventListener("change", treeChanged);
  }
  $("n_guess").addEventListener("input", treeChanged);
  for (const [id, which] of [["window_start_ps", "start"], ["window_end_ps", "end"]]) {
    $(id).addEventListener("input", () => windowChanged("field", which));
  }
  $("main_pulse_half_width").addEventListener("input", () => pulseChanged("field"));
  $("main_pulse_half_width").addEventListener("change", () => {
    if (!pulseFieldsValid()) changed("pulse");
  });
  $("half_width_slide").addEventListener("input", () => pulseChanged("slide"));
  $("half_width_slide").addEventListener("change", () => {
    if (pulseFieldsValid()) changed("pulse");
  });
  $("pulse-auto").addEventListener("click", usePulseDefault);
  for (const [id, which] of [["window_start_slide", "start"], ["window_end_slide", "end"]]) {
    $(id).addEventListener("input", () => windowChanged("slide", which));
    $(id).addEventListener("change", () => changed("window"));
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
    const text = `${logHeading()}\n${lines.join("\n")}\n`;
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
    say(`phoeniks ${shownBuild()}`);
  });

  mountGrip();
  mountPlotResize();
  mountMoreBelow();
  $("theme-toggle").addEventListener("click", toggleTheme);
  $("about-open").addEventListener("click", openAbout);
  $("quit").addEventListener("click", quitProgram);
  // When the window opens on Windows, WebView2 hands the keyboard focus to the first control,
  // which rang the about link and showed its hover text before anyone had touched the page.
  // Focus that arrives before the first click or key press is let go, later focus is left alone.
  let touched = false;
  const touch = () => { touched = true; };
  window.addEventListener("pointerdown", touch, { capture: true, once: true });
  window.addEventListener("keydown", touch, { capture: true, once: true });
  document.addEventListener("focusin", (event) => {
    if (!touched && event.target instanceof HTMLElement) event.target.blur();
  }, { capture: true });
  if (document.activeElement instanceof HTMLElement && document.activeElement !== document.body) {
    document.activeElement.blur();
  }
  applyTheme();
  // The window's api arrives after the page has run, so the title bar is themed again then
  window.addEventListener("pywebviewready", themeTitleBar);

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
  // Delegated, the marks on checks are drawn after this runs. Stopped here so the row's own
  // jump to a field does not fire as well.
  document.addEventListener("click", (event) => {
    const mark = event.target.closest && event.target.closest("[data-manual]");
    if (!mark) return;
    event.preventDefault();
    event.stopPropagation();
    openManual(mark.dataset.manual);
  });
  goTo("geometry");
  stamp().then(loadManual).then(loadExamples);
}

if (typeof document !== "undefined" && document.getElementById("log")) mount();
