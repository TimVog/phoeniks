/* Load app.js against a stub page and actually run it.
 *
 * `node --check` parses and never runs, so it cannot see a handler that reads a
 * payload key the server stopped sending, or a function that throws the first
 * time it is called. This driver evaluates the real script with Plotly and the
 * DOM stubbed, then feeds the real server payloads through the plot code and
 * checks that what reaches Plotly is finite numbers rather than undefined.
 *
 *     node tests/js_smoke.js payloads.json
 */

"use strict";

const fs = require("fs");
const path = require("path");
const vm = require("vm");

const payloads = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const source = fs.readFileSync(path.join(__dirname, "..", "..", "src", "phoeniks", "gui", "static", "app.js"), "utf8");

const drawn = [];
const relaidOut = [];
let sandboxObserver = null;
const resized = [];
const sandbox = {
  // Vue stays undefined, which is what keeps the mount guard from firing.
  Plotly: {
    react: function (target, traces, layout, config) {
      drawn.push({ target: target, traces: traces, layout: layout, config: config });
    },
    relayout: function (target, update) {
      relaidOut.push(update);
    },
    Plots: { resize: function (target) { resized.push(target.id); } },
  },
  // The plots read their colors from the stylesheet, so the stub answers with the
  // names rather than values: what matters is that a color comes from the theme and
  // not from a literal buried in the drawing code.
  ResizeObserver: function (callback) {
    this.callback = callback;
    this.watched = [];
    this.observe = function (target) { this.watched.push(target.id); };
    sandboxObserver = this;
  },
  // The desktop's own preference, which the tests move to check the pill follows it.
  window: {
    matchMedia: function () {
      return { matches: sandbox.osPrefersDark, addEventListener: function () {} };
    },
  },
  osPrefersDark: false,
  getComputedStyle: function () {
    return { getPropertyValue: function (name) { return "var" + name; },
             lineHeight: "20px", paddingTop: "8px", paddingBottom: "8px" };
  },
  document: {
    // The theme is one attribute on the html element and the stylesheet reads it,
    // so the stub needs somewhere for it to be written.
    documentElement: { dataset: {} },
    // One element per id, so that the "bind the drag handler once" guard in
    // timePlot is exercised rather than skipped.
    _elements: {},
    getElementById: function (id) {
      if (id === "log") { return null; }   // no log box, so the script does not mount
      if (!this._elements[id]) {
        this._elements[id] = {
          id: id, dataset: {}, offsetWidth: 0, handlers: {}, attributes: {},
          setAttribute: function (name, value) { this.attributes[name] = value; },
          on: function (event, fn) { this.handlers[event] = fn; },
          closest: function () { return { dataset: { step: "3" } }; },
          scrollIntoView: function () {}, focus: function () {},
          classList: { add: function () {}, remove: function () {}, toggle: function () {} },
        };
      }
      return this._elements[id];
    },
    querySelectorAll: function () { return []; },
    querySelector: function () { return null; },
    // Enough of an element for the checks list to be built and read back.
    createElement: function (tag) {
      return {
        tag: tag, children: [], className: "", textContent: "", handlers: {},
        dataset: {}, attributes: {},
        setAttribute: function (name, value) { this.attributes[name] = value; },
        append: function () { this.children.push.apply(this.children, arguments); },
        addEventListener: function (event, fn) { this.handlers[event] = fn; },
      };
    },
  },
  console: console,
  setTimeout: setTimeout,
  clearTimeout: clearTimeout,
  fetch: function () { throw new Error("the smoke test must not reach the network"); },
};

// Top-level const is script-scoped in vm, so the script hands them back explicitly.
// The script mounts itself when it finds its log box, so the stub page deliberately
// has none: the tests drive the drawing directly rather than the whole page.
const api = vm.runInNewContext(
  source + "\n;({timePlot, spectrumPlot, buildShapes, previewWindow, theme, goToField, goTo, mountPlotResize, form, darkIsShowing, applyTheme, toggleTheme, drawChecks, readings, runLog, logHeading, slots, done, reachable, rawSpectrumPlot, tint, liveSpectrum, detailText});",
  sandbox);

const failures = [];
function check(condition, message) {
  if (!condition) { failures.push(message); }
}

function checkTraces(label, expected) {
  const call = drawn[drawn.length - 1];
  check(call !== undefined, label + ": nothing reached Plotly");
  if (!call) { return; }
  check(call.traces.length >= expected,
        label + ": " + call.traces.length + " traces, expected at least " + expected);
  call.traces.forEach(function (trace) {
    const name = label + " trace " + (trace.name || "?");
    check(Array.isArray(trace.x) && trace.x.length > 0, name + ": empty x");
    check(Array.isArray(trace.y) && trace.y.length > 0, name + ": empty y");
    check(trace.x.length === trace.y.length, name + ": x and y lengths differ");
    const finite = trace.y.filter(function (v) { return typeof v === "number" && isFinite(v); });
    check(finite.length > 0, name + ": no finite y values, a payload key probably moved");
  });
  const target = typeof call.target === "string" ? call.target : call.target.id;
  console.log("  " + label + ": " + call.traces.length + " traces on #" + target +
              ", " + call.traces.map(function (t) { return t.name || "unnamed"; }).join(", "));
}

// The Load step draws each trace on its own axis, as read.
api.timePlot(payloads.loaded.plot, null, 0);
checkTraces("loaded traces", 2);

// Preprocessing draws the two traces and nothing else: no echo search, no window.
api.timePlot(payloads.preprocess.plot, null, 0);
checkTraces("preprocessed traces", 2);
check(drawn[drawn.length - 1].traces.length === 2,
      "preprocessing must draw the two traces only");
check(drawn[drawn.length - 1].layout.shapes.length === 0,
      "preprocessing must draw no overlay, the echo search and the window come later");

// A tint has to be a color Plotly can draw: rgba, never a CSS color-mix(), which it draws as
// nothing at all, invisible shading and an empty legend marker.
check(api.tint("#2f6b46", 0.14) === "rgba(47, 107, 70, 0.14)", "tint must give rgba");
check(api.tint("#abc", 0.5) === "rgba(170, 187, 204, 0.5)", "tint must read short hex");

// The spectra as loaded, with where the noise starts over them. COC reaches 15 THz, so noise
// from 7.5 THz (a 15 THz grid) takes nothing away and is read up to 15 THz, and noise from
// 5 THz (a 10 THz grid) takes away what lies above 10 THz.
api.rawSpectrumPlot(payloads.raw_spectra.plot, 7.5);
checkTraces("spectra as loaded", 2);
const names = function () {
  return drawn[drawn.length - 1].layout.shapes.map(function (s) { return s.name; });
};
check(names().indexOf("noise range, which is dropped") < 0, "nothing is dropped above the data's reach");
const noise = drawn[drawn.length - 1].layout.shapes.filter(function (s) {
  return s.name === "noise level evaluated over this range";
})[0];
check(noise && noise.x0 === 7.5 && Math.abs(noise.x1 - 15) < 1e-3,
      "the noise must be read from 7.5 THz up to the data's 15 THz");
check(names().indexOf("noise level evaluated over this range") > names().findIndex(
  function (n) { return n && n.indexOf("start of the noise range") >= 0; }),
      "the legend names the dashed start of the noise range before the range");
api.rawSpectrumPlot(payloads.raw_spectra.plot, 5);
// Every redraw carries a new datarevision. One that stays the same makes Plotly stop comparing
// the data and leave the old curves on screen, as happened to the window and extraction plots.
api.rawSpectrumPlot(payloads.raw_spectra.plot, 5);
check(drawn[drawn.length - 1].layout.datarevision !== drawn[drawn.length - 2].layout.datarevision,
      "each redraw needs its own datarevision, or Plotly keeps the old data on screen");
const cut = drawn[drawn.length - 1].layout.shapes.filter(function (s) {
  return s.name === "noise range, which is dropped";
})[0];
check(cut && cut.x0 === 10 && Math.abs(cut.x1 - 15) < 1e-3,
      "the part above 10 THz up to the data's 15 THz must be marked as dropped");

const signalPlot = payloads.signal.plot;
api.timePlot(signalPlot, signalPlot.window_ps, signalPlot.t_rolloff_ps);
checkTraces("time domain", 3);

const timeLayout = drawn[drawn.length - 1].layout;
check(timeLayout.shapes.length >= 3, "time domain: overlay shapes missing");
check(timeLayout.shapes.every(function (s) { return s.editable !== true; }),
      "no shape may be editable: dragging a line gives corner handles and a rotation");
check(timeLayout.dragmode === "zoom",
      "a drag on the plot must always zoom, never edit: the window has its own sliders");

const timeDiv = sandbox.document.getElementById("time-plot");
check(Object.keys(timeDiv.handlers).length === 0,
      "the plot must bind no interaction handlers, it is read and not edited");

// Three panes on one time axis: the sample, the residual the echo search reads on a log
// axis, and the reference. Every trace is named, so nothing in the legend is guessed.
const named = function (call, name) {
  return call.traces.filter(function (t) { return t.name === name; })[0];
};
const echoCall = drawn[drawn.length - 1];
check(echoCall.layout.yaxis.type === "log", "the residual pane, on top, must be on a log axis");
check(named(echoCall, "sample").yaxis === "y2" && named(echoCall, "reference").yaxis === "y3",
      "the sample in the middle and the reference at the bottom");
check(named(echoCall, "sample").legend === "legend2" && named(echoCall, "reference").legend
      === "legend3" && echoCall.layout.legend3, "each pane needs a legend of its own");
check(echoCall.traces.every(function (t) { return t.name; }), "every trace needs a legend name");
check(echoCall.layout.shapes.every(function (s) { return !s.showlegend || s.name; }),
      "every shape in the legend needs a name");

// Each echo found gets a quiet line and its number.
const echoLines = echoCall.layout.shapes.filter(function (s) {
  return signalPlot.echo_times_ps.indexOf(s.x0) >= 0 && s.type === "line";
});
check(echoLines.length === signalPlot.echo_times_ps.length, "one line per echo found");
const traceEnd = signalPlot.time_ps[signalPlot.time_ps.length - 1];
check(echoCall.layout.shapes.every(function (s) { return s.type !== "rect" || s.x1 <= traceEnd; }),
      "the search background must stop where the trace ends, as the search does");
check(echoLines.every(function (s) { return s.y1 <= echoCall.layout.legend.y; }),
      "the echo lines must stop below the legend above the top pane");
check(JSON.stringify(echoCall.layout.annotations.map(function (a) { return a.text; })) ===
      JSON.stringify(signalPlot.echo_times_ps.map(function (_, i) { return String(i + 1); })),
      "the echoes must be numbered 1, 2, ... in order");

// The window is a Tukey curve per trace: one inside its flat region, zero well outside it,
// and the reference's moved earlier by the delay between the pulses.
const win = signalPlot.window_ps;
const sampleWindow = named(echoCall, "sample window");
const referenceWindow = named(echoCall, "reference window");
check(sampleWindow && referenceWindow, "both windows must be drawn from the window step on");
if (sampleWindow && referenceWindow) {
  const at = function (curve, t) {
    let best = 0;
    signalPlot.time_ps.forEach(function (x, i) {
      if (Math.abs(x - t) < Math.abs(signalPlot.time_ps[best] - t)) best = i;
    });
    return curve.y[best];
  };
  const middle = (win[0] + win[1]) / 2;
  check(at(sampleWindow, middle) === 1, "the window must be flat inside its region");
  check(at(sampleWindow, win[0] - signalPlot.t_rolloff_ps - 1) === 0,
        "the window must be zero before its roll-off");
  const shift = signalPlot.ref_window_shift_ps;
  check(shift > 0 && at(referenceWindow, win[0] - shift + 0.1) === 1
        && at(sampleWindow, win[0] - shift + 0.1) < 1,
        "the reference window must sit earlier by the delay between the pulses");
}

// The echo step itself draws no window: it is the next step's.
api.timePlot(signalPlot, null, signalPlot.t_rolloff_ps);
check(!named(drawn[drawn.length - 1], "sample window"), "no window before the window step");

// Moving an edge redraws at once. Waiting for the round trip means dragging, letting go,
// and only then finding out you overshot.
const drawnBefore = drawn.length;
api.previewWindow([win[0] - 4, win[1] + 4], signalPlot.t_rolloff_ps);
check(drawn.length === drawnBefore + 1, "moving the window did not redraw on its own");
const moved = drawn[drawn.length - 1];
check(moved.layout.uirevision !== undefined && moved.layout.uirevision === echoCall.layout.uirevision,
      "moving the window must keep the zoom: the same uirevision as the plot before");
check(named(moved, "suggested window"),
      "an overridden window has to keep the suggestion drawn beside it");

// Every color has to come from the stylesheet, so the plots follow the desktop's
// theme like the rest of the program. A literal here is a plot that stays light
// inside a dark window.
const painted = JSON.stringify([timeLayout, echoCall.traces, moved.traces]);
const literals = painted.match(/#[0-9a-fA-F]{3,8}\b/g) || [];
check(literals.length === 0,
      "hard-coded colors in the drawing: " + JSON.stringify(literals.slice(0, 5)));
check(painted.indexOf("var--ink") >= 0 && painted.indexOf("var--accent") >= 0,
      "the drawing does not read its colors from the stylesheet");
// Plotly outlines the hover spike line in plot and paper color combined, and two transparent
// ones combine onto white, so the plot area has to carry the page's own ground.
check(echoCall.layout.plot_bgcolor === "var--bg", "the plot area must carry the page's ground");
check(echoCall.config && echoCall.config.modeBarButtonsToRemove.indexOf("toImage") >= 0,
      "no camera button: the native window opens the image download as a page");

// The live points arrive up from the peak and then down, and are drawn in frequency order
const live = api.liveSpectrum({ freq_thz: [1.0, 1.1, 1.2, 0.9, 0.8], n: [5, 6, 7, 4, 3],
                                alpha: [0.5, 0.6, 0.7, 0.4, 0.3] });
check(JSON.stringify(live.freq_thz) === JSON.stringify([0.8, 0.9, 1.0, 1.1, 1.2])
      && JSON.stringify(live.n) === JSON.stringify([3, 4, 5, 6, 7]),
      "live points must be sorted by frequency, each n staying with its frequency");

// Before a run the panes are drawn empty, axes and titles only, so it is clear what comes
api.spectrumPlot(null);
const emptySpectrum = drawn[drawn.length - 1];
check(emptySpectrum.traces.every(function (t) { return t.x.length === 0; }),
      "the empty spectrum must hold no data");
check(JSON.stringify(emptySpectrum.layout.annotations.map(function (a) { return a.text; }))
      === JSON.stringify(["Refractive index", "Absorption"]), "each pane needs its title");

api.spectrumPlot(payloads.extraction.plot);
checkTraces("spectrum", 2);
check(drawn[drawn.length - 1].layout.grid.pattern === "coupled",
      "spectrum: the frequency axis is not coupled between the panes");

// The footer keeps one primary action in one place. A disabled "next" left standing
// beside the run button is two things claiming to be what to do next.
// Plotly draws at the size the box had when it drew, and `responsive` watches only
// the window. Without an observer, dragging the log taller or revealing the spectrum
// leaves an oversized drawing painting across the footer.
api.mountPlotResize();
check(sandboxObserver !== null, "no resize observer, so a plot never learns its box changed");
if (sandboxObserver) {
  check(sandboxObserver.watched.indexOf("time-plot") >= 0
        && sandboxObserver.watched.indexOf("spectrum-plot") >= 0,
        "both plots must be watched: " + JSON.stringify(sandboxObserver.watched));
  const div = sandbox.document.getElementById("time-plot");
  div.offsetParent = {};
  sandboxObserver.callback([{ target: div }]);
  check(resized.indexOf("time-plot") >= 0, "a box that changed size did not get redrawn");
}

// The rail opens a step once every step before it has run, so the footer is checked with
// both traces in and the steps up to the extraction marked as run.
const confirmed = { preview: {}, time: 0, signal: 1, unit: "ps", confirmed: true };
check(api.reachable("signal") === false, "no step past loading may open before the traces are in");
api.slots.reference = confirmed;
api.slots.sample = confirmed;
// The sample's material names the result file: nothing ahead without a usable one
check(api.reachable("preprocess") === false, "no step past loading may open without a material name");
sandbox.document.getElementById("material").value = "PE/PP";
check(api.reachable("preprocess") === false, "no step past loading may open with a name no file can carry");
sandbox.document.getElementById("material").value = "COC";
check(api.reachable("preprocess") === true, "preprocessing opens once both traces are in");
check(api.reachable("signal") === false, "the echo step must wait until preprocessing has run");
["preprocess", "pulse", "signal", "window", "thickness"].forEach(function (s) { api.done.add(s); });
check(api.reachable("extract") === false, "the extraction must wait until a thickness is in force");
// An entered thickness, chosen: the radio is the one checked element the stub page answers.
sandbox.document.getElementById("thickness_mm").value = "1.5177";
const realQuery = sandbox.document.querySelector;
sandbox.document.querySelector = function (selector) {
  return selector.indexOf("thickness_source") >= 0 ? { value: "typed" } : realQuery(selector);
};
check(api.reachable("extract") === true, "the extraction opens once every step before it has run");
check(api.reachable("save") === false, "the save step must wait until there is a result");

// Refining the seed, compute is the step's action and next stays shut until the local
// algorithms ran, and the extraction waits for their median. Passing the seed through, next is
// the way on.
let chosenSource = "typed";
sandbox.document.querySelector = function (selector) {
  return selector.indexOf("thickness_source") >= 0 ? { value: chosenSource } : realQuery(selector);
};
const refine = sandbox.document.getElementById("route-refine");
refine.checked = true;
api.goTo("thickness");
const computeButton = sandbox.document.getElementById("compute");
const nextButton = sandbox.document.getElementById("next");
check(computeButton.hidden === false && nextButton.disabled === true && nextButton.hidden !== true,
      "refining, compute is the action and next stays shut before the local algorithms ran");
check(api.reachable("extract") === false, "refining, the extraction waits for the median");
refine.checked = false;
api.goTo("thickness");
check(computeButton.hidden === true && nextButton.disabled === false,
      "passing the seed through, next is the way on");
check(api.reachable("extract") === true, "a seed passed through is the thickness in force");

api.goTo("geometry");
const prev = sandbox.document.getElementById("prev");
const next = sandbox.document.getElementById("next");
const run = sandbox.document.getElementById("run");
check(prev.disabled === true, "back should be disabled on the first step");
check(next.hidden !== true, "next should be offered anywhere but the last step");
check(next.disabled === false, "the geometry step needs nothing before the traces are loaded");
api.goTo("load");
check(prev.disabled === false, "back leads from loading to the geometry");

api.goTo("extract");
check(run.hidden === false, "the run button must appear on the extraction step");
check(next.hidden !== true && next.disabled === true,
      "next stays in its place on the extraction, shut until there is a result: run is the action");
check(prev.disabled === false, "back should work once past the first step");

// The theme switch redraws whatever is drawn, so the time plot is drawn again first: the
// steps above cleared it, having no payload of their own.
api.timePlot(signalPlot, signalPlot.window_ps, signalPlot.t_rolloff_ps);

// The theme switch. It follows the desktop until it is pressed, and then it is the
// attribute that decides. Nothing is saved, so there is no load path to check: the
// first paint is whatever the media query painted.
sandbox.document.documentElement.dataset = {};
sandbox.osPrefersDark = false;
check(api.darkIsShowing() === false, "with a light desktop and no override, dark is not showing");
sandbox.osPrefersDark = true;
check(api.darkIsShowing() === true, "with a dark desktop and no override, dark is showing");

api.applyTheme();
const pill = sandbox.document.getElementById("theme-toggle");
check(pill.attributes["aria-checked"] === "true",
      "the pill has to start in the state the desktop is already in, not at its markup default");

// Pressing it while the desktop is dark has to mean light, or the first press does
// nothing visible and reads as a broken control.
const beforeToggle = drawn.length;
api.toggleTheme();
check(sandbox.document.documentElement.dataset.theme === "light",
      "the first press on a dark desktop must switch to light, got "
      + JSON.stringify(sandbox.document.documentElement.dataset.theme));
check(api.darkIsShowing() === false, "the override has to win over the desktop");
check(pill.attributes["aria-checked"] === "false", "the pill did not follow the switch");
check(drawn.length === beforeToggle + 2,
      "both plots have to be redrawn: they took their colors when they were drawn and a "
      + "changed variable does not reach a drawing that already exists");

api.toggleTheme();
check(sandbox.document.documentElement.dataset.theme === "dark", "the switch does not go back");
check(pill.attributes["aria-checked"] === "true", "the pill did not follow the switch back");

// Each state has to reach the stylesheet as its own class. "ok" once mapped to an empty
// string, and a "|| fallback" turned that into "absent", so every passing check was drawn
// in the gray of a reading nobody can judge.
const list = sandbox.document.getElementById("check-list");
list.append = function () { this.children.push.apply(this.children, arguments); };
function drawnClasses() {
  list.children = [];
  api.drawChecks();
  return list.children.map(function (item) {
    return item.className === "step-divider" ? "|" : item.children[0].className;
  });
}
// The column holds the current step's checks, never its values, which go to the step's pane
api.goTo("signal");
api.readings.signal = payloads.signal.readings;
api.readings.window = []; api.readings.thickness = []; api.readings.extract = [];
const checksOnly = payloads.signal.readings.filter(function (r) { return r.kind !== "value"; });
check(checksOnly.length < payloads.signal.readings.length,
      "the echo step reports values as well as checks");
const fromServer = drawnClasses();
check(fromServer.length === checksOnly.length, "the column must hold the step's checks only");
checksOnly.forEach(function (r, i) {
  if (r.state === "ok") {
    check(fromServer[i] === "reading", "an ok reading was drawn as " + JSON.stringify(fromServer[i]));
  }
});
const states = ["ok", "warn", "bad", "unknown"].map(function (state) {
  return { label: state, value: "", state: state, field: null, kind: "check" };
});
api.readings.signal = states;
check(JSON.stringify(drawnClasses()) ===
      JSON.stringify(["reading", "reading warn", "reading error", "reading absent"]),
      "states map to the wrong classes: " + JSON.stringify(drawnClasses()));
// Another step's checks stay, every one of them, after a line that marks the step change
api.readings.preprocess = [{ label: "p", value: "", state: "ok", field: null, kind: "check" }];
api.goTo("preprocess");
check(JSON.stringify(drawnClasses()) ===
      JSON.stringify(["reading", "|", "reading", "reading warn", "reading error", "reading absent"]),
      "checks from other steps must stay, divided by step: " + JSON.stringify(drawnClasses()));
check(list.children.every(function (item) {
  return item.className === "step-divider" || typeof item.children[0].handlers.click === "function";
}), "every check in the column must lead somewhere when clicked");
api.readings.preprocess = [];
api.readings.signal = [];

// A rejected field reads as a sentence, never as [object Object]
const refused = api.detailText([{ loc: ["body", "max_frequency_thz"], msg: "Input should be greater than 0" }]);
check(refused === "max frequency thz must be greater than 0", "a refusal read " + JSON.stringify(refused));
check(api.detailText("plain text") === "plain text", "a plain refusal must pass through");

// A saved run carries its own part of the log: the build line, how the pair was loaded,
// and what happened since the last save. Two saves share nothing else, and a cut says so.
function marks(pairFrom, loadEnd, savedUpTo, savedRuns) {
  return { pairFrom: pairFrom, loadEnd: loadEnd, savedUpTo: savedUpTo, savedRuns: savedRuns };
}
const sitting = ["build", "load ref", "load sample", "run 1", "saved 1", "run 2", "saved 2",
                 "new measurement", "load other", "run 3"];
const first = api.runLog(sitting.slice(0, 4), marks(0, 3, 0, [])).trim().split("\n");
check(JSON.stringify(first) === JSON.stringify(["build", "load ref", "load sample", "run 1"]),
      "the first save must carry the whole pair: " + JSON.stringify(first));
const second = api.runLog(sitting.slice(0, 6), marks(0, 3, 5, ["s/runs/run-001"]))
  .trim().split("\n");
check(second[0] === "build" && second[1] === "load ref" && second[2] === "load sample",
      "a later save must keep the build line and the load block: " + JSON.stringify(second));
check(second.indexOf("run 1") < 0 && second.indexOf("saved 1") < 0,
      "a later save must not repeat what the save before holds: " + JSON.stringify(second));
check(second[3].indexOf("run-001") >= 0 && second[4] === "run 2",
      "a cut must name the run that holds it: " + JSON.stringify(second));
const other = api.runLog(sitting, marks(7, 9, 0, [])).trim().split("\n");
check(JSON.stringify(other) === JSON.stringify(["build", "new measurement", "load other", "run 3"]),
      "a new pair must carry nothing from the pair before: " + JSON.stringify(other));
// After "clear log" every mark is 0 and line 0 is the build line again.
const cleared = api.runLog(["build", "run 4"], marks(0, 0, 0, ["s/runs/run-001"]))
  .trim().split("\n");
check(cleared[0] === "build" && cleared[cleared.length - 1] === "run 4"
      && cleared.filter(function (l) { return l === "build"; }).length === 1,
      "a save after clearing the log must still be whole: " + JSON.stringify(cleared));

// A saved log names the day and the zone of its clock times, the lines themselves stay as shown
const heading = api.logHeading(new Date(2026, 10, 5, 22, 53, 44));
check(/^saved 2026-11-05 22:53:44, times are local time \(UTC[+-]\d\d:\d\d\)$/.test(heading),
      "the log heading must give the date, the time and the zone: " + JSON.stringify(heading));

if (failures.length) {
  failures.forEach(function (f) { console.error("FAIL " + f); });
  process.exit(1);
}
console.log("  js smoke ok, " + drawn.length + " plots drawn");
