# Changelog

The notes of each release of phoeniks, shown on its release page on GitHub. From the second release
on they list what changed.

## Unreleased

**Fixed**

- Closing phoeniks right after starting a run no longer hangs now and then. This concerned
  Python 3.12 on macOS and Linux.

## 2026.12.12

**Added**

- The preprocessing step shows where the noise is read from, and the log records it.

**Changed**

- A noise start below where the spectrum falls to half its peak gets a warning, in the GUI as
  in a script. The GUI used to refuse it. A narrow spike high up in the spectrum, such as
  electrical pickup, no longer moves this limit.
- `interpolate()` keeps the measured time step by default, as `extract()` and the GUI do. It
  used to resample finer traces to 30 THz.

**Fixed**

- A time axis with very uneven steps, such as one point right after another, no longer puts the
  traces on a grid of millions of points. phoeniks warns, and the default noise start follows the
  typical time step.
- The GUI and a Python script now give the same result from the same settings. Before, moving
  the noise start in the GUI changed the time grid only there, so n and alpha differed slightly
  from a script's. Without a noise start, `extract()` now keeps the measured time step, as the
  GUI does.
- A script now uses the same default noise start as the GUI. Before, a script could read the
  noise from a part of the spectrum that still held signal.

## 2026.12.8

The first release of phoeniks.

**Which file?**

- Windows: `phoeniks-2026.12.8-windows.zip`
- macOS (Apple silicon, macOS 14 or newer): `phoeniks-2026.12.8-macos.zip`
- Linux: `phoeniks-2026.12.8-linux.tar.gz`, runs in your web browser

Download it, unpack it and double-click it. It runs without installation and works fully offline.

**First start:** the program is not signed, so Windows and macOS ask once.

- **Windows:** choose "More info", then "Run anyway".
- **macOS:** double-click phoeniks and click "Done" in the message. Then open System Settings,
  then Privacy & Security, and click "Open Anyway" next to phoeniks. Confirm with "Open Anyway"
  once more and your password.

From then on, phoeniks starts with a double-click.

On Linux, phoeniks opens in your web browser. It still runs entirely on your own computer. The
`quit` button at the top of the page ends it.

With Python: `pip install phoeniks`, see the [README](https://github.com/TimVog/phoeniks#phoeniks-in-your-own-scripts).
