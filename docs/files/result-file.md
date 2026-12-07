# The result file

A result file holds the refractive index \(n\) and the absorption coefficient \(\alpha\), or the
extinction coefficient \(k\), of one material, frequency by frequency. Above the numbers, a
header records how they were computed: from which files, through which layers, with which
settings. The [save step](../app/steps.md#save) writes it into the session zip, and
`phoeniks.save_result` writes it from Python, into a session zip as well.

A **session** is a folder: the inputs as they arrived, in `raw/`, and the results computed from
them, in `runs/`. Every path in a header starts at this folder, the **session folder**. The GUI
saves it packed as one zip file, the **session zip**. Unpacked, or built by a script, it is a
plain folder.

This is the COC example as the GUI saves it, with only its first two rows of numbers, and with
`engine` and `created` as a release writes them:

```
# format = 1
# material = COC
# engine = phoeniks 2026.12.1 (6594c91)
# created = 2026-12-01T20:15:04Z
# dependencies = python 3.15.2, numpy 2.5.5, scipy 1.18.1, sympy 1.14.0
# reference_file = raw/reference.csv
# reference_sha256 = 30ab518c7de5e3565adbc8b8176715a3f535b990efe90d386ddbda6e688681e4
# reference_time_column = 1
# reference_amplitude_column = 2
# reference_time_unit = s
# reference_time_unit_source = file
# reference_time_offset = 0.0 s
# reference_time_offset_source = default
# sample_file = raw/sample.csv
# sample_sha256 = f8b35565d1760f1507492ef4d8b897c249b5ff81896d688363eda5e1bed57111
# sample_time_column = 1
# sample_amplitude_column = 2
# sample_time_unit = s
# sample_time_unit_source = file
# sample_time_offset = 0.0 s
# sample_time_offset_source = default
# sample_layer1_material = COC
# sample_layer1_thickness = 1.5177 mm
# sample_layer1_thickness_source = user
# known_material1 = air
# known_material1_n = 1.00027
# known_material1_k = 0.0
# ambient = air
# interface = GUI
# time_cut_reference = -7.48945303298659e-11 to 7.493890430478858e-11 s
# time_cut_sample = -7.48945303298659e-11 to 7.493890430478858e-11 s
# max_frequency = 30.0 THz
# echo_n_range = 1.3 to 8.0
# max_echoes = 5
# echo_main_pulse_half_width = 2.0
# window_start = -2.3261162088403795e-11 s
# window_end = 1.2843069101725128e-11 s
# window_source = algorithm
# window_rolloff = 5e-12 s
# fft_length = 65536
# noise_from = 7.49999 THz
# noise_from_source = default
# freq_min = 0.2 THz
# band = 0.2 to 4.2645235 THz
# start_thickness = 1.5177 mm
# start_phase_range = 0.4265 to 1.279 THz
# start_filter_n = none
# error_function = duvillaret
# optimizer = gauss-newton
# n_bounds = 1.4 to 1.7
# k_bounds = -0.1 to inf
# freq_step = 1
# model_echoes = 2
# model_paths = 3
# path_amplitude_cutoff = 0.0001
# path_amplitude_frequency = 0.3 THz
# path_time_cutoff = 3.647089641449717e-11 s
# frequency_grid = adapted
# frequency_grid_spacing = 6.408687073481627 GHz
# frequency_grid_step = 14
# alpha = power absorption coefficient, alpha = 4 * pi * f * k / c
# columns = frequency (THz), n, alpha (1/cm)
0.20004258936510508,1.5287665950719227,-0.05301235099815229
0.2064512764385867,1.5294275720479718,-0.013244616915632263
```

## How the header is written { #rules }

- Every header line has the form `# key = value`, and each key holds one quantity. A key is
  lowercase letters, digits and `_`.
- A value is one line of text that reads as it is: no line break of any kind, no control
  character, no mark that turns the direction text is shown in, no zero-width space, no space
  at either end, and at most 1000 characters. phoeniks refuses to write anything else.
- A value with a unit is a number, one space and the unit: `1.5177 mm`, `5e-12 s`.
- Numbers are written as Python writes them, with a decimal point on every computer whatever
  its language settings. A value the computation used reads back to it to the last bit when the
  number is multiplied by its unit's factor: 1e-3 for mm, 1e12 for THz, 1 for s. Dividing by
  1000 instead reads some values one bit off. A thickness or `max_frequency` that no number in
  its unit reaches is moved by a bit to one that is, before it is used.
- A key always keeps its unit, mm for thicknesses, THz for frequencies, s for times.
- A frequency that only selects frequencies of the grid, as `band` does, is written as the
  shortest number that selects the same ones: `band = 0.2 to 4.2645235 THz`. A reader takes
  every grid frequency from low to high. The row frequencies and `frequency_grid_spacing` are
  for reading, the shortest number that reads back exactly where there is one.
- A range is written as `low to high`.
- A list holds items of one kind written by phoeniks, separated by a comma and a space, as in
  `dependencies`. Text a person typed, such as a material name, never stands in a list.
- Names that come from people, materials and file names, only ever stand in values. Keys are
  fixed by the format.
- Where a value came from stands in a key of its own that ends in `_source`: `user` when it was
  typed or chosen in the GUI, `file` when it was read from an input file's header, `algorithm`
  when phoeniks computed it, `default` when phoeniks used its own default.
- Numbered keys count from 1 without a gap.

## Conventions { #conventions }

The numbers follow the conventions of the [model](../theory/model.md):

- The complex refractive index is \(\tilde{n} = n - i k\). A positive \(k\) absorbs.
- The absorption coefficient is the power absorption coefficient
  \(\alpha = 4 \pi f k / c\), in 1/cm.
- The first column is the frequency in THz.

## What the file is about { #about }

| Key | Meaning |
|-----|---------|
| `format` | The version of this format, always the first key. |
| `material` | The material the columns describe, always the second key. |
| `engine` | The phoeniks version and commit that computed the numbers. |
| `created` | When the file was written, in UTC. |
| `dependencies` | Python and the libraries the computation ran on, with their versions. |
| `columns` | The columns below the header, with their units. |

## Reference and sample { #inputs }

Every result comes from one transfer function, the spectrum of the sample measurement divided
by the spectrum of the reference measurement. The keys of each input start with its role,
`reference_` or `sample_`.

| Key | Meaning |
|-----|---------|
| `<role>_file` | Where the session keeps the input, as a path from the session folder with forward slashes, such as `raw/reference.csv`. |
| `<role>_sha256` | The sha256 checksum of the input's bytes as they arrived. It identifies the file: a single changed byte changes it. |
| `<role>_time_column`, `<role>_amplitude_column` | Which columns of the input hold the time and the amplitude, counted from 1 as a spreadsheet counts them. The columns' names can be read in the input itself. |
| `<role>_time_unit`, `<role>_time_unit_source` | The unit of the time column, and whether the input's header stated it (`file`) or it was chosen in the GUI (`user`). |
| `<role>_time_offset`, `<role>_time_offset_source` | The time added to the input's time values, with a unit, and where that came from: `default` for 0 s, `user` when a moved delay line was entered, `file` when the input's header stated it. A delay line passed twice by a retroreflector shifts the time by twice its travel over \(c\). Always written, so a file also says that nothing was moved. |

From Python, `phoeniks.save_result` writes these keys from the traces themselves. A trace read
with `phoeniks.io.text.read` carries its file, which `raw/` then keeps byte for byte. A trace
given as arrays is written to `raw/` as a text file, time in s and the amplitude at full
precision, under the name its `Measurement` gives it.

When two inputs share a file name, the session keeps them as `raw/reference_<name>` and
`raw/sample_<name>`, and the header names them there.

An input whose numbers are written with a decimal comma, as a spreadsheet in German saves them,
is read with its commas as points, where no comma can be a separator. phoeniks reads it that
way from Python as well as in the GUI. The checksum stays that of the input as it arrived, so
the reading follows from the input's bytes alone.

## Layers { #layers }

Each measurement's layers are what its beam passed through, in the order the beam meets them.
The ambient medium (key `ambient`) surrounds the layers and fills the rest of the beam path.
The model counts it as layer 0 ([path enumeration](../theory/path-enumeration.md)), so the
layers of the stack count from 1. A measurement without layer keys had only the ambient medium
in its beam, as the usual reference measurement through air.

| Key | Meaning |
|-----|---------|
| `<role>_layer<K>_material` | The material of layer \(K\), the file's `material` or a known material. |
| `<role>_layer<K>_thickness` | Its thickness, with a unit. |
| `<role>_layer<K>_thickness_source` | `user` when typed, `file` when read from that input's header, `algorithm` when phoeniks found it. |
| `<role>_layer<K>_thickness_method` | Only for a thickness phoeniks found: the algorithm, or how several were combined, such as "median of oe, tv_dorney, tv_goumarre, seeded by quasi_space". |
| `<role>_layer<K>_thickness_file`, `<role>_layer<K>_thickness_sha256` | Only for a thickness phoeniks found in another measurement, such as a cuvette's gap from the empty cuvette against air: the result file of that measurement, whose header says how, with its path from the session folder and its checksum. |

Both measurements span the same distance between emitter and detector. Where one stack is
thinner than the other, its beam crosses the ambient medium over the difference.

## Materials { #materials }

The material the file is about is computed. Every other material in the layers, and the
ambient medium, is known beforehand and listed with a number.

| Key | Meaning |
|-----|---------|
| `known_material<J>` | The material's name. |
| `known_material<J>_file`, `known_material<J>_sha256` | A file phoeniks wrote that holds its \(n\) and \(k\) or \(\alpha\): a result, or the [translation](#translated) of the user's own file. With its path from the session folder and its checksum. |
| `known_material<J>_n`, `known_material<J>_k` | Or its \(n\) and \(k\) as two numbers, constant over frequency. |
| `ambient` | The name of the ambient medium, a known material. |

A known material comes either from a file or from two numbers. Air is written with its index
1.00027 and \(k = 0\).

From a file, a known material is read as follows:

- Its columns are `n` and `k`, or `n` and `alpha` in 1/cm, which gives \(k = \alpha c / (4 \pi f)\).
- Between the file's rows, \(n\) and \(k\) are interpolated linearly in frequency.
- Beyond the file's first and last row the model has no value, so the band of the result
  narrows to the rows.
- Rows without a value at either end of the file narrow the band the same way. A row without a
  value between rows that have one is refused.
- A result file holds its rows on the grid it was written on, the adapted grid by default, so a
  known material from a result is known at that spacing.

## A material from the user's own file { #translated }

A known material can come from a file the user brings, n and the absorption per frequency from a
paper for example. The session keeps that file untouched in `raw/`, and the run writes its
translation into phoeniks's format: frequency in THz, \(n\) and \(k\), by increasing
frequency. Its header has no measurements and no layers. It says where the numbers came from
and how they were read, and a result that uses the material names the translation as
`known_material<J>_file`.

| Key | Meaning |
|-----|---------|
| `source_file`, `source_sha256` | The user's file in the session, and its checksum. |
| `source_frequency_column`, `source_frequency_unit` | The column of the frequency, counted from 1, and its unit: Hz, GHz, THz, or 1/cm for a wavenumber. |
| `source_n_column` | The column of \(n\). |
| `source_absorption_column`, `source_absorption` | The column of the absorption and what it holds: `k`, `alpha (1/cm)` or `alpha (1/m)`, the power absorption coefficient, turned into \(k = \alpha c / (4 \pi f)\). |

The absorption column is required. For a window known to absorb too little to matter, a
column of zeros states that.

A file whose frequency runs backwards, as wavenumber exports often do, is read reversed. One
whose frequency neither increases nor decreases throughout, or repeats, is refused, as are
fewer than two rows, a value that is not a number, and \(n\) not above 0.

## Settings { #settings }

These keys record every setting of the computation, also those left at their default, in the
order the pipeline applies them. With them and the raw files, \(n\) and \(\alpha\) at the
stated thickness can be derived again: phoeniks's tests do so, to the last bit, for files from
the GUI and from Python. Bit for bit holds with the same engine and dependencies on the same
kind of computer. Elsewhere the last digits may differ, as numerical libraries round
differently on different processors. A thickness found by an algorithm is recorded as its
value and its method: the header does not hold what is needed to repeat that search.
`phoeniks.save_result` writes all of them from what the data records. The GUI adds only where
`noise_from` and the window came from.

| Key | Meaning |
|-----|---------|
| `interface` | Who wrote the file: `GUI`, or `Python` for `phoeniks.save_result` called from a script. The numbers do not depend on it, the GUI and the library write the same file. |
| `time_cut_reference`, `time_cut_sample` | The span of each trace that was kept. `cut_time` with these bounds keeps exactly these points. |
| `max_frequency` | The highest frequency preprocessing kept: traces sampled finer were resampled to it. `none` when they kept their step. |
| `echo_n_range`, `max_echoes`, `echo_main_pulse_half_width` | The index range the echo search covered, the most echoes it looked for, and the half width of the main pulse's mask in FWHM of the reference pulse. `none` without an echo search. |
| `window_start`, `window_end`, `window_source`, `window_rolloff` | The time window on the sample, on its time axis after the offset, and its roll-off. The reference's window is the same one, shifted by the delay between the two pulses. |
| `fft_length` | How many points the windowed traces were transformed at, zero-padded. |
| `noise_from`, `noise_from_source` | Where the noise level was read from, up to the top of the spectrum. |
| `freq_min` | The lowest frequency the band may start at, `none` for no such limit. |
| `band` | The band the extraction ran in. The rows lie within it. |
| `start_thickness`, `start_phase_range`, `start_filter_n` | The start values of the solver: the thickness they were computed for, the frequencies their phase offset was chosen in (`none` without), and the index whose fringe period filtered them (`none` when unfiltered). |
| `error_function`, `optimizer` | How the [extraction](../app/steps.md#extract) compared model and measurement, and how it searched. |
| `n_bounds`, `k_bounds` | The range the solver searched for \(n\) and \(k\). |
| `freq_step` | The solver computed every `freq_step`-th frequency of the band. |
| `model_echoes` | The highest echo order among the paths the model of the transfer function holds. For a single slab these are the detected echoes inside the window, see the [window step](../app/steps.md#window). |
| `model_paths`, `model_reference_paths` | How many paths through the layers the model sums for the sample, and for the reference stack when there is one. A program that enumerates the paths itself can check its count against them. |
| `path_amplitude_cutoff`, `path_amplitude_frequency`, `path_time_cutoff` | What left a path out of the model: an estimated field amplitude at `path_amplitude_frequency`, relative to the pulse entering the stack, below `path_amplitude_cutoff`, or an arrival more than `path_time_cutoff` after the direct path, at the window's end. |
| `frequency_grid`, `frequency_grid_spacing`, `frequency_grid_step` | `adapted` writes every step-th computed frequency, spaced within the trace's resolution, `full` writes every one. |
| `alpha` | How the absorption coefficient follows from \(k\). |

## Notes { #notes }

Keys `note_<name>` hold free text, such as `note_temperature = 19.15 °C`. From Python they
come from `Solve(notes=...)`, or `extract(..., notes=...)` for a single slab, and they stand last
in the header. A note is the words
of the person who wrote the file. phoeniks does not read it, and where it disagrees with another
key, the other key holds.

## The format number { #format }

Within format 1, every key keeps its meaning. A key that would change what the numbers mean,
such as an angle of incidence or a measurement in reflection, comes with format 2. A program
that knows format 1 then sees that it cannot read such a file. Format 1 describes a
measurement in transmission at normal incidence, through isotropic materials, with the same
ambient medium on both sides of the stack.

A program reading the file takes the columns by their names and skips columns it does not
know. It skips every key it does not know as well. So a later phoeniks may record a new setting
or drop one without a new format, and a key a reader must not skip comes with format 2. The
values of the `_source` keys may grow within format 1. Units may not, since a reader that does
not know a unit cannot read the number.

`phoeniks.io.result_header.check` reads a header and names everything in it that breaks the
format.

## Stacks of several layers { #stacks }

From Python, phoeniks computes stacks of several layers. The GUI computes single slabs. Two
examples show how a stack is written. An empty cuvette, measured against air, gives the
window material. The gap comes from the same measurement, from the fringes of the empty cuvette:

```
# format = 1
# material = quartz
...
# reference_file = raw/air.csv
...
# sample_file = raw/empty.csv
...
# sample_layer1_material = quartz
# sample_layer1_thickness = 1.25 mm
# sample_layer1_thickness_source = user
# sample_layer2_material = air
# sample_layer2_thickness = 1.0 mm
# sample_layer2_thickness_source = algorithm
# sample_layer2_thickness_method = gap fringe in |H| of the empty cuvette against air
# sample_layer3_material = quartz
# sample_layer3_thickness = 1.25 mm
# sample_layer3_thickness_source = user
# known_material1 = air
# known_material1_n = 1.00027
# known_material1_k = 0.0
# ambient = air
...
```

The filled cuvette, measured against the empty one, then gives the liquid, with the window known
from the file before. The gap was found in that measurement, so its layer names the file
of it:

```
# format = 1
# material = ethanol
...
# reference_file = raw/empty.csv
...
# reference_layer1_material = quartz
# reference_layer1_thickness = 1.25 mm
# reference_layer1_thickness_source = user
# reference_layer2_material = air
# reference_layer2_thickness = 1.0 mm
# reference_layer2_thickness_source = algorithm
# reference_layer2_thickness_method = gap fringe in |H| of the empty cuvette against air
# reference_layer2_thickness_file = runs/run-001/quartz.csv
# reference_layer2_thickness_sha256 = ...
# reference_layer3_material = quartz
# reference_layer3_thickness = 1.25 mm
# reference_layer3_thickness_source = user
# sample_file = raw/filled.csv
...
# sample_layer1_material = quartz
# sample_layer1_thickness = 1.25 mm
# sample_layer1_thickness_source = user
# sample_layer2_material = ethanol
# sample_layer2_thickness = 1.0 mm
# sample_layer2_thickness_source = algorithm
# sample_layer2_thickness_method = gap fringe in |H| of the empty cuvette against air
# sample_layer2_thickness_file = runs/run-001/quartz.csv
# sample_layer2_thickness_sha256 = ...
# sample_layer3_material = quartz
# sample_layer3_thickness = 1.25 mm
# sample_layer3_thickness_source = user
# known_material1 = quartz
# known_material1_file = runs/run-001/quartz.csv
# known_material1_sha256 = ...
# known_material2 = air
# known_material2_n = 1.00027
# known_material2_k = 0.0
# ambient = air
...
```
