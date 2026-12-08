# Using the GUI

The graphical user interface (GUI) is a desktop program for phoeniks. It takes one reference
and one sample trace through the same pipeline the library runs, one step at a time, and shows
at every step what the data says about itself.

## Starting the GUI { #start }

Open the phoeniks program like any other program on your computer. It opens in a window of its
own, and closing that window ends it. On Linux, the portable program opens in your web browser
instead, and so does a Python installation of phoeniks that lacks the window component. There,
the quit button at the top of the page ends phoeniks.

Everything runs on your machine. The GUI starts a local server on a free port and the window
talks to it, so no data leaves the computer and no network is needed.

## The window { #layout }

The window is divided into areas called panes. Below the header, which shows the program name
and its version, the top left pane lists the steps, and the top right pane, the main pane, shows
the current step. Below the steps, the checks pane grows with every step completed. The log at
the bottom right can be made taller or shorter by dragging the line above it. Its buttons copy
the log, save it to a file, or clear it.

To zoom into a plot, drag a box over it with the mouse. To zoom only one axis, drag a line along
that axis. A double-click on the plot shows all of it again. The house at the plot's top right
does the same.

## The steps { #rail }

The steps pane at the top left lists the nine steps of an extraction:

1. [geometry](steps.md#geometry)
2. [load traces](steps.md#load)
3. [preprocessing](steps.md#preprocess)
4. [main pulse](steps.md#pulse)
5. [signal and echoes](steps.md#signal)
6. [window and band](steps.md#window)
7. [thickness](steps.md#thickness)
8. [extraction](steps.md#extract)
9. [save](steps.md#save)

Each step is evaluated when it is opened, with the inputs as they are at that moment, and
shows its results right away. The log records a step once it is left, with the settings and
results it was left with. Actions such as computing the thickness or saving are recorded as they
start. So the log shows the settings each step was run with, in order, without every position
of a slider. A slider moves the plot while it is dragged, and the step runs again once it is
let go.

Changing an input clears every later step, because their results were computed from the old
value. Any earlier step can be opened again at any time, and the steps after it run again when
they are reached.

The footer holds **back** and **next**, always in the same place. A step's own action, such as
"compute thickness", "extract n and alpha" or "save", sits in the step's pane, below its
fields. The one thing to do next glows: the action until it has run, then **next**. While a
computation runs, **cancel** takes the action's place. On the last step **next** reads
**finish**. It cannot be pressed, and it turns green once the result is saved.

## The checks pane { #checks }

Below the steps, the checks pane lists what each step found about the data. Every check has
one of four states:

| Mark | State | Meaning |
|------|-------|---------|
| <span class="mark-ok">●</span> green | ok | The quantity is inside the range the check accepts. |
| <span class="mark-warn">▲</span> amber | warn | Worth a look before you trust the result. |
| <span class="mark-bad">■</span> red | bad | The result is likely wrong in a way this check can see. |
| <span class="mark-none">–</span> gray | no verdict | Nothing to judge, for example no resolved echo to measure. |

The mark and the color both show the state.

The phoeniks library reports quantities such as the echo spacing or the fraction of the band
sitting on a bound. The GUI compares them with its own thresholds to decide whether a check
passes. A script that calls the library directly gets the same quantities and sets its own
limits. Each check is described, with its numbers, on the [checks page](checks.md).

Clicking a check takes you to the field that moves it, or to its step when no single field
does. Hovering shows the full value and the direction that makes it better.

A passed check certifies only the quantity it looks at. A green column means that none of these
particular failures were seen, and the result can still be wrong in a way no check covers. The
checks are made for common situations. A check in a warning state can also be fine when its
reason does not apply to the measurement at hand.

## This manual { #manual }

The "i" in a circle next to a step or a check opens this manual beside the GUI, at the section that
explains it. The manual opens in its own window, and later clicks move that window to the new
section.
