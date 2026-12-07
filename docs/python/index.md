# Using phoeniks from Python

Everything the GUI does, a script can do with two calls: `phoeniks.extract()` computes \(n\) and
\(\alpha\), and `phoeniks.save_result()` writes the result with its inputs into a session zip. The
zip is the same one the GUI saves, described in [the result file](../files/result-file.md).

The examples on this page run as they are, with the measurement files in the working folder.
The test suite runs them: the slab with the COC example that comes with phoeniks, the cuvette
with a computed one.

## A slab from two files { #slab }

```python
import phoeniks

reference = phoeniks.read("reference.csv").trace()
sample = phoeniks.read("sample.csv").trace()
result = phoeniks.extract(reference, sample, thickness=1.5177e-3, material="COC")
phoeniks.save_result(result, "COC.zip")
```

`read()` reads a text file in columns by the same rules as the GUI. It takes the time unit from
the file's header. A file that states none needs it named, for example
`phoeniks.read("sample.csv").trace(time_unit="ps")`. phoeniks never guesses the unit from the
numbers. The thickness is in meters.

The result holds the frequency in Hz, \(n\), \(\alpha\) in 1/cm and \(k\), one value per frequency:

```python
import numpy as np

band = (result.frequency >= 0.5e12) & (result.frequency <= 1.0e12)
print(f"n = {np.nanmean(result.n[band]):.4f} between 0.5 and 1 THz")
```

`save_result()` writes `COC.zip`. Its `raw/` folder holds both files byte for byte, and
`runs/run-001/` the result file `COC.csv` and the log. Saving again into the same zip adds
`run-002`. `overwrite=True` starts the zip afresh, for a script that runs again. A zip that is not
a phoeniks session is left alone, and the save is refused.

## An unknown thickness { #thickness }

```python
result = phoeniks.extract(reference, sample, thickness="auto", material="COC")
print(f"d = {result.thickness.value * 1e3:.4f} mm, {result.thickness.method}")
```

`"auto"` finds the thickness as the GUI's thickness step does: quasi-space gives a seed, and the
local algorithms refine it, their median is the thickness. The result file records the value
and how it was found. A replay from the file uses the recorded value. It does not search again.

## Traces you read yourself { #arrays }

A trace can also be a pair of arrays, time in seconds and the signal:

```python
time, signal = np.loadtxt("sample.csv", delimiter=",", unpack=True)
sample_arrays = (time, signal)  # this file is in seconds, times in ps need * 1e-12
result = phoeniks.extract(reference, sample_arrays, thickness=1.5177e-3, material="COC")
phoeniks.save_result(result, "COC from arrays.zip")
```

A trace given as arrays is kept in the zip as `raw/reference.csv` or `raw/sample.csv`, at full
precision. To name it, wrap it in a `Measurement`:
`phoeniks.Measurement(sample_arrays, name="PTFE 2 mm")`. With `Solve`s, as for a cuvette, a trace
given as arrays needs a name: reference and sample name the two measurements of a single slab. A time axis spanning more than 1 µs is
refused: that is times in ps or fs, or a delay in mm, read as seconds.

## Settings { #settings }

`ExtractionConfig` holds every setting of the computation, in sections named like the GUI's
steps. Anything not given keeps the GUI's default:

```python
config = phoeniks.ExtractionConfig(optimize=phoeniks.OptimizeConfig(n_bounds=(1.4, 1.7)))
result = phoeniks.extract(reference, sample, thickness=1.5177e-3, material="COC",
                          config=config, notes={"temperature": "293 K"})
phoeniks.save_result(result, "COC.zip")
```

`notes` are your own words for the result file, written as `note_temperature = 293 K`. phoeniks
never reads them.

## A cuvette { #cuvette }

A liquid between two windows is two materials, solved one after the other. Three measurements:
through air, through the empty cuvette, and through the filled one. `cuvette_gap()` finds the
gap between the windows from the empty cuvette first. A `Measurement` binds a trace to what the
beam passed through, in beam order. A `Solve` names the material it solves and its two
measurements.

```python
config = phoeniks.ExtractionConfig(window=phoeniks.WindowConfig(window_start=-20e-12, window_end=60e-12))
air = phoeniks.read("air.csv").trace()
empty_trace = phoeniks.read("empty.csv").trace()
filled_trace = phoeniks.read("filled.csv").trace()

gap = phoeniks.cuvette_gap(air, empty_trace, front=1.25e-3, back=1.25e-3,
                           gap_range=(80e-6, 120e-6), config=config)
empty = phoeniks.Measurement(empty_trace, layers=[
    phoeniks.Layer("fused silica", 1.25e-3), phoeniks.Layer("air", gap.thickness),
    phoeniks.Layer("fused silica", 1.25e-3)])
filled = phoeniks.Measurement(filled_trace, layers=[
    phoeniks.Layer("fused silica", 1.25e-3), phoeniks.Layer("water", gap.thickness),
    phoeniks.Layer("fused silica", 1.25e-3)])
result = phoeniks.extract(
    phoeniks.Solve("fused silica", reference=air, sample=empty, config=config),
    phoeniks.Solve("water", reference=empty, sample=filled, config=config))
phoeniks.save_result(result, "water.zip")
print(result["water"].n)
```

The windows are solved first, and the liquid with them known. Both result files land in one
run. A layer named after the material a `Solve` names is solved. A layer named like the ambient
medium, air unless the configuration names another, takes its values: the air in the empty gap.
Every other layer has values, or was solved by an earlier `Solve`.

Windows solved before are given by their result file, from the session that holds it, and one
`Solve` is enough. Both measurements through the cuvette name the windows with these values:

```python
silica = phoeniks.load_material("water.zip", "runs/run-001/fused silica.csv")
window = phoeniks.Layer("fused silica", 1.25e-3, silica)
empty = phoeniks.Measurement(empty_trace, layers=[window, phoeniks.Layer("air", gap.thickness), window])
filled = phoeniks.Measurement(filled_trace, layers=[window, phoeniks.Layer("water", gap.thickness), window])
result = phoeniks.extract(phoeniks.Solve("water", reference=empty, sample=filled, config=config))
```

## Limits { #limits }

- Two `Solve`s can follow one another, a third that needs the second's material is refused for
  now.
- A reference measurement holds known layers only. Every material solved is in the sample.
- A saved result derives again bit for bit from its zip on the same machine. On another
  processor the numbers may differ in the last digits, by less than \(10^{-14}\).
- The pipeline's stages, from `phoeniks.load()` to `phoeniks.optimize_refractive_index()`, are
  importable one by one for a script that needs to look in between. `extract()` runs them in
  the order the GUI does.
