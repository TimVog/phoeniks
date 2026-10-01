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
const source = fs.readFileSync(path.join(__dirname, "..", "static", "app.js"), "utf8");

const drawn = [];
const relaidOut = [];
let sandboxObserver = null;
const resized = [];
const sandbox = {
  // Vue stays undefined, which is what keeps the mount guard from firing.
  Plotly: {
    react: function (target, traces, layout) {
      drawn.push({ target: target, traces: traces, layout: layout });
    },
    relayout: function (target, update) {
      relaidOut.push(update);
    },
    Plots: { resize: function (target) { resized.push(target.id); } },
  },
  // The plots read their colours from the stylesheet, so the stub answers with the
  // names rather than values: what matters is that a colour comes from the theme and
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
          classList: { add: function () {}, remove: function () {} },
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
  source + "\n;({timePlot, spectrumPlot, buildShapes, previewWindow, theme, goToField, goTo, mountPlotResize, form, darkIsShowing, applyTheme, toggleTheme, drawChecks, readings, runLog, slots, done, reachable});",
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

// Moving an edge redraws the overlay locally. Waiting for the round trip means
// dragging, letting go, and only then finding out you overshot.
const before = timeLayout.shapes.map(function (s) { return s.x0; });
api.previewWindow([signalPlot.window_ps[0] - 4, signalPlot.window_ps[1] + 4],
                  signalPlot.t_rolloff_ps);
check(relaidOut.length === 1, "moving the window did not redraw the overlay on its own");
if (relaidOut.length) {
  const after = relaidOut[0].shapes.map(function (s) { return s.x0; });
  check(after[0] !== before[0] && after[1] !== before[1],
        "both window edges should have moved: " + JSON.stringify(after.slice(0, 2)));
  check(after.length === before.length + 2,
        "an overridden window has to keep the suggestion drawn beside it");
}

const moved = api.buildShapes(signalPlot, [-30, 30], 5);
check(moved[0].x0 === -30 && moved[1].x0 === 30,
      "buildShapes must honour the window it is given");

// Every colour has to come from the stylesheet, so the plots follow the desktop's
// theme like the rest of the program. A literal here is a plot that stays light
// inside a dark window.
const painted = JSON.stringify([timeLayout, drawn[0].traces, moved]);
const literals = painted.match(/#[0-9a-fA-F]{3,8}\b/g) || [];
check(literals.length === 0,
      "hard-coded colours in the drawing: " + JSON.stringify(literals.slice(0, 5)));
check(painted.indexOf("var--ink") >= 0 && painted.indexOf("var--accent") >= 0,
      "the drawing does not read its colours from the stylesheet");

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
check(api.reachable("preprocess") === true, "preprocessing opens once both traces are in");
check(api.reachable("signal") === false, "the echo step must wait until preprocessing has run");
["preprocess", "signal", "window", "thickness"].forEach(function (s) { api.done.add(s); });
check(api.reachable("extract") === false, "the extraction must wait until a thickness is in force");
// An entered thickness, chosen: the radio is the one checked element the stub page answers.
sandbox.document.getElementById("thickness_mm").value = "1.5177";
const realQuery = sandbox.document.querySelector;
sandbox.document.querySelector = function (selector) {
  return selector.indexOf("thickness_source") >= 0 ? { value: "typed" } : realQuery(selector);
};
check(api.reachable("extract") === true, "the extraction opens once every step before it has run");
check(api.reachable("save") === false, "the save step must wait until there is a result");

api.goTo("load");
const prev = sandbox.document.getElementById("prev");
const next = sandbox.document.getElementById("next");
const run = sandbox.document.getElementById("run");
check(prev.disabled === true, "back should be disabled on the first step");
check(next.hidden !== true, "next should be offered anywhere but the last step");
check(run.hidden === true, "the run button belongs to the extraction step only");

api.goTo("extract");
check(run.hidden === false, "the run button must appear on the extraction step");
check(next.hidden !== true, "next leads on to the save step");
check(next.disabled === true, "next must wait until there is a result to save");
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
      "both plots have to be redrawn: they took their colours when they were drawn and a "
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
  return list.children.map(function (item) { return item.children[0].className; });
}
api.readings.signal = payloads.signal.readings;
api.readings.window = []; api.readings.thickness = []; api.readings.extract = [];
const fromServer = drawnClasses();
check(fromServer.length === payloads.signal.readings.length, "not every reading was drawn");
payloads.signal.readings.forEach(function (r, i) {
  if (r.state === "ok") {
    check(fromServer[i] === "reading", "an ok reading was drawn as " + JSON.stringify(fromServer[i]));
  }
});
api.readings.signal = ["ok", "warn", "bad", "unknown"].map(function (state) {
  return { label: state, value: "", state: state, field: null };
});
check(JSON.stringify(drawnClasses()) ===
      JSON.stringify(["reading", "reading warn", "reading error", "reading absent"]),
      "states map to the wrong classes: " + JSON.stringify(drawnClasses()));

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

if (failures.length) {
  failures.forEach(function (f) { console.error("FAIL " + f); });
  process.exit(1);
}
console.log("  js smoke ok, " + drawn.length + " plots drawn");
