# Changelog

What each release of phoeniks changed. The release page on GitHub shows the same notes.

## Unreleased

The first release of phoeniks as it is today.

- A graphical user interface (GUI) that leads through nine steps, from the sample's geometry
  over the traces, the main pulse, the echoes, the window and the band to the thickness, the
  extraction and the result, and checks each step on the way.
- The manual built into the program, opened from the ⓘ buttons, and online.
- The refractive index and the absorption coefficient of a single slab, frequency by frequency.
- The thickness from the data when it is unknown: a first estimate by quasi-space, refined by
  local algorithms whose median is the result.
- A result file in text that records every setting, so the result can be computed again from it
  and the two measurements, saved with both measurements in one zip file.
- For scripts: `phoeniks.extract()` and `phoeniks.save_result()`, also for a liquid in a
  cuvette.
- A portable program for Windows and macOS, and `pip install phoeniks` with the GUI included.
