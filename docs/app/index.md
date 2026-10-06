# Using the app

!!! danger "TODO: draft, to be rewritten"

    Written as a first draft so the app's links have a destination. The wording is to be rewritten before publishing.

The app is a desktop front end to phoeniks. It takes one reference and one sample trace
through the same pipeline the library runs, one step at a time, and shows at every step what
the data says about itself.

## Starting the app { #start }

From the repository root, with phoeniks and the app's requirements installed:

```bash
cd webapp
python run.py              # a native window
python run.py --no-window  # the same app, in your browser
```

The window needs pywebview. Without it, `run.py` says so and points you to `--no-window`.

Everything runs on your machine. The app starts a local server on a free port and the window
talks to it, so no data leaves the computer and no network is needed.

## The steps { #rail }

The column on the left lists the eight steps of an extraction:

1. [load traces](steps.md#load)
2. [preprocessing](steps.md#preprocess)
3. [main pulse](steps.md#pulse)
4. [signal and echoes](steps.md#signal)
5. [window and band](steps.md#window)
6. [thickness](steps.md#thickness)
7. [extraction](steps.md#extract)
8. [save](steps.md#save)

A step runs when you enter it, on the inputs as they are at that moment. Nothing is computed
ahead of time, so the log shows what the program did and in which order.

Changing an input clears every later step, because their results were computed from the old
value. You can go back to any earlier step at any time, and the steps after it run again when
you reach them.

The step's action, such as "compute thickness", "extract n and alpha" or "save", sits in the
footer at the right, with "back" to its left.

## The checks column { #checks }

Below the steps, the checks column lists what each step found about the data, divided by step
with a line. Every check has one of four states:

| Mark | State | Meaning |
|------|-------|---------|
| <span class="mark-ok">●</span> green | ok | The quantity is inside the range the check accepts. |
| <span class="mark-warn">▲</span> amber | warn | Worth a look before you trust the result. |
| <span class="mark-bad">■</span> red | bad | The result is likely wrong in a way this check can see. |
| <span class="mark-none">–</span> grey | no verdict | Nothing to judge, for example no resolved echo to measure. |

The mark is the state and the colour repeats it, so the column reads without relying on
colour.

The thresholds are set by this app. The phoeniks library reports quantities such as the echo
spacing or the fraction of the band sitting on a bound, and the app compares them with its
thresholds to decide what counts as too much. A script that calls the library directly gets
the same quantities and sets its own limits. Each check is described, with its numbers, on the [checks page](checks.md).

Clicking a check takes you to the field that moves it, or to its step when no single field
does. Hovering shows the full value and the direction that makes it worse.

A passed check certifies only the quantity it looks at. A green column means none of these
particular failures were seen, not that the result is right.

## This manual { #manual }

The "?" next to a step or a check opens this manual beside the app, at the section that
explains it. The manual opens in its own window, and later clicks move that window to the new
section.

The manual is built from the `docs/` folder of the repository:

```bash
mkdocs build
```

run from the repository root, with the documentation extras installed. It writes the site into
`webapp/static/manual`, where the app serves it. Until it is built, the app draws no "?" marks.
