# phoeniks webapp

The front door. A consumer of the phoeniks library: it imports the pipeline stages,
serves their results as JSON, and lets the browser draw them. The library never
depends on this folder.

## What it is

A rail of steps in the order the work is done, not a form with a submit button.

1. **Signal and echoes.** Load, cut, interpolate, run echo analysis. Answers with the
   time domain view and the diagnostic overlay: where the detector was allowed to
   look, what it excluded as main pulse, what it accepted, and what it rejected with
   the reason attached. Costs tens of milliseconds, so it re-runs while fields are
   typed.
2. **Window and band.** Confirm or move the flat region, and set the roll-off and the
   low-frequency floor. These three are one pipeline stage, windowing, transforming
   and settling the usable band, which is why they share a step. The window
   suggestion from the echo analysis is in force until the radio is switched to "by
   hand", and then both edges can be dragged on the plot or typed into the fields.
   The suggestion stays drawn as a ghost so a moved edge is distinguishable from a
   proposed one, and the fields say whether they are showing something suggested,
   typed or dragged.
3. **Thickness.** Either the measured value, typed, or one asked of the data. The
   data route writes its answer into the same field the extraction reads, rather
   than becoming a second place the thickness lives, and the field says where its
   number came from. The reading puts every available estimate side by side: typed,
   from echo timing, and from the spectrum. On the bundled PE-300 trace the two
   optical estimates agree with each other to well under a micrometre and sit 3.5 %
   away from the caliper value, which is the kind of thing worth seeing rather than
   averaging away. Which one is right is not a threshold's business.
4. **Extraction.** Extract n and alpha at the thickness in force. Costs about a
   second, so it runs on a button, in the worker process.

The window readings are worth calling out. One of them measures the same margin that
makes `phoeniks.window` raise when the reference window would start before the time
axis. Raising is right for a library and useless on a screen, so the margin is
reported live while an edge is being dragged, before anything is windowed.

Each step carries its own readings underneath it. A reading that fires is a button,
and clicking it jumps to the field it names and pulses it.

## Readings and thresholds

The library reports quantities. This folder decides what they cost. Every threshold
lives in `readings.py` and none of them is in phoeniks, because what a reading costs
depends on the measurement it is part of: low-index thin foils and thick absorbing
slabs both lose Fabry-Perot contrast, for opposite reasons and at opposite
thresholds. A threshold frozen into the library would be policy with no way to fail.

A reading names one knob and never a cause. Every one of them depends on several
fields at once, so naming the cause would be guessing.

## Run it

```bash
pip install -e .                          # the library, from the repo root
pip install -r webapp/requirements.txt    # starlette, pydantic and uvicorn

cd webapp
python run.py                             # a native window, needs pywebview
python run.py --no-window                 # the same app, in a browser
uvicorn main:app --reload                 # while working on the server itself
```

`run.py` picks a free port unless given `--port`, and without pywebview installed it
says so and points at `--no-window` rather than failing. Your own traces are loaded in
the first step, one reference and one sample file (or pasted columns), each a text file
in columns with a time and an amplitude column.

## Packaging

```bash
pip install pyinstaller
cd webapp && pyinstaller phoeniks.spec
```

Produces `dist/phoeniks/`, and `dist/phoeniks.app` on macOS.

`pyinstaller phoeniks.spec -- --onefile` builds `dist/phoeniks-onefile.exe` instead, to
measure a single-file start on Windows against the folder build. The folder build is the
one that ships. A single file sounds tidier and is not: it is the
same program carrying a 126 MB archive that it unpacks into a fresh temporary
directory on every start. Measured on macOS, past the first run of a new binary, this
folder build answers in 1 second every time and a single-file build took between 22
and 45 seconds on every launch. A single thing to download is an installer or an
archive around this folder, and on macOS the `.app` is already a folder the system
presents as one item.

Anything read from disk at runtime, which means the frontend, its vendored libraries
and the example traces, is found through `resources.bundled` and never through
`__file__`. A path built from `__file__` points at nothing inside a bundle, and a test
suite that runs from a checkout would never notice.

On Windows the built program also needs the Edge WebView2 runtime, which ships with
current Windows and otherwise installs from Microsoft. That is a property of the
machine, not something the bundle can carry.

## The worker process

The extraction runs in a warm child process, not in the request and not in a thread.

A thread cannot be stopped from outside, and this work is a tight numerical loop, so
cancelling has to mean terminating a process. The process is long-lived because a
freshly spawned interpreter has to import numpy, scipy and sympy before it can do
anything, which costs more than the extraction it was started for. It is warmed when
the server starts, so the import happens while the user is still choosing a file.
Cancelling kills it and warms a replacement, and that restart is the real price of a
cancel button.

One job at a time. A second submission is refused with 409 rather than queued,
because one person is in front of this and a refusal is a clearer contract.

Extraction takes about a second today, which does not need any of this. A thickness
search is an outer optimizer wrapped around the whole per-frequency loop and runs for
minutes, and the difference between those two must not be a change of architecture.

`POST /api/extract` runs the identical function inside the request, which is the
honest way to call it from a script. A test asserts the two transports agree
exactly, so neither becomes the special one.

## Tests

```bash
cd webapp && pytest tests -v
```

Four of them check the JavaScript and the markup against each other, because the
defects they catch leave the Python tests passing, ruff quiet and the endpoint
answering 200 while the page silently does nothing: a script that never parsed, an
element id the script asks for that no longer exists, a template calling a method
that was renamed, and a reading pointing at a field that is gone. A fifth loads the
script in node and drives the plot code with the real server payloads, because
`node --check` parses and never runs.

Each guard was proved by re-introducing the defect it claims to catch. Do that again
before trusting any new one: the first version of the template test here passed
while catching nothing, because its pattern only matched handlers written with
parentheses.

`node` is optional. Those tests skip without it.

## Layout

| file | what it holds |
|---|---|
| `main.py` | routes, request models, the flat form to nested config mapping |
| `pipeline.py` | the phoeniks pipeline split into the two stages the rail shows |
| `readings.py` | named readings and, in one place, every threshold |
| `serialize.py` | `THzData` to JSON. Data crosses, never figures |
| `static/app.js` | the Vue app and the Plotly drawing |
| `static/vendor/` | pinned local copies of Plotly and Vue, refreshed by `tools/fetch_vendor.py` |

matplotlib has not gone away. It stays in `phoeniks.plot` for export and archive
figures, and both it and the browser are renderers over the same dataclasses.

Read `static/vendor/README.md` before debugging a plot that does not appear. The
Plotly bundle here is the basic one, and growing it is a deliberate step.

## The manual

The in-app manual is built from the docs/ folder with mkdocs, run from the repository root
with the documentation extras installed:

```bash
mkdocs build
```

It writes the site into webapp/static/manual, where the GUI serves it. Until it is built, the
GUI draws no "?" marks.
