# The result file

A result file holds the refractive index \(n\) and the absorption coefficient \(\alpha\) of one
material, frequency by frequency. Above the numbers, a header records how they were computed:
from which files, through which layers, with which settings. The [save step](../app/steps.md#save)
writes it into the session's zip, and `THzData.to_csv` writes it from Python.

This is the COC example as the GUI saves it, with only its first two rows of numbers, and with
`engine` and `created` as a release writes them:

```
# format = 1
# material = COC
# engine = phoeniks 2026.12.1 (6594c91)
# created = 2026-12-01T20:15:04Z
# dependencies = python 3.15.2, numpy 2.5.5, scipy 1.18.1, sympy 1.14.0
# reference_file = raw/reference.csv
# reference_sha256 = 03b00a424dcd3920ea5d27ba915ffcdb7173dce5d7a0cc676ef8ab168da32a4f
# reference_time_column = 1
# reference_amplitude_column = 2
# reference_time_unit = s
# reference_time_unit_source = file
# reference_time_offset = 0.0 s
# reference_time_offset_source = default
# sample_file = raw/sample.csv
# sample_sha256 = 5f0ccf81a9fd1e3090d3e49c47653cc4a0c357f19b84c14550ff19aa0840e91f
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
# error_function = duvillaret
# optimizer = gauss-newton
# n_bounds = 1.4 to 1.7
# k_bounds = -0.1 to inf
# model_echoes = 2
# max_frequency = 30.0 THz
# noise_from = 7.499994929423069 THz
# noise_from_source = default
# echo_n_range = 1.3 to 8.0
# max_echoes = 5
# window_start = -2.3261162088403795e-11 s
# window_end = 1.2843070454947354e-11 s
# window_source = algorithm
# window_rolloff = 5e-12 s
# freq_min = 0.2 THz
# frequency_grid = adapted
# frequency_grid_spacing = 6.408687073481627 GHz
# frequency_grid_step = 14
# alpha = power absorption coefficient, alpha = 4 * pi * f * k / c
# columns = frequency (THz), n, alpha (1/cm)
0.20004258936510508,1.5287665940373107,-0.05301243607405427
0.2064512764385867,1.5294275724087545,-0.013244705878656138
```

## How the header is written { #rules }

- Every header line has the form `# key = value`, and each key holds one quantity.
- A value with a unit is a number, one space and the unit: `1.5177 mm`, `5e-12 s`.
- Numbers are written as Python writes them, with a decimal point on every computer whatever
  its language settings, and with every digit, so that they read back to the same value.
- A range is written as `low to high`.
- A list holds items of one kind written by phoeniks, separated by a comma and a space, as in
  `dependencies`. Text a person typed, such as a material name, never stands in a list.
- Names that come from people, materials and file names, only ever stand in values. Keys are
  fixed by the format.
- Where a value came from stands in a key of its own that ends in `_source`: `user` when it was
  typed or chosen in the GUI, `file` when it was read from an input file's header, `algorithm`
  when phoeniks computed it, `default` when phoeniks used its own default.
- Numbered keys count from 1 without a gap.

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
| `<role>_file` | Where the session keeps the input, as a path from the session's root folder with forward slashes, such as `raw/reference.csv`. |
| `<role>_sha256` | The sha256 checksum of the input's bytes as they arrived. It identifies the file: a single changed byte changes it. |
| `<role>_time_column`, `<role>_amplitude_column` | Which columns of the input hold the time and the amplitude, counted from 1 as a spreadsheet counts them. The columns' names can be read in the input itself. |
| `<role>_time_unit`, `<role>_time_unit_source` | The unit of the time column, and whether the input's header stated it (`file`) or it was chosen in the GUI (`user`). |
| `<role>_time_offset`, `<role>_time_offset_source` | How far the input's time axis was shifted, with a unit, and where that came from: `default` for 0 s, `user` when a moved delay line was entered. A delay line passed twice by a retroreflector shifts the time by twice its travel over \(c\). Always written, so a file also says that nothing was moved. |

When two inputs share a file name, the session keeps them as `raw/reference_<name>` and
`raw/sample_<name>`, and the header names them there.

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
| `<role>_layer<K>_thickness_source` | `user` when typed, `file` when read from the sample input's header, `algorithm` when phoeniks found it. |
| `<role>_layer<K>_thickness_method` | Only for a thickness phoeniks found: the algorithm, or how several were combined, such as "median of oe, tv_dorney, tv_goumarre, seeded by quasi_space". |

Both measurements span the same distance between emitter and detector. Where one stack is
thinner than the other, its beam crosses the ambient medium over the difference.

## Materials { #materials }

The material the file is about is computed. Every other material in the layers, and the
ambient medium, is known beforehand and listed with a number.

| Key | Meaning |
|-----|---------|
| `known_material<J>` | The material's name. |
| `known_material<J>_file`, `known_material<J>_sha256` | A result file holding its \(n\) and \(k\), with its path from the session's root and its checksum. |
| `known_material<J>_n`, `known_material<J>_k` | Or its \(n\) and \(k\) as two numbers, constant over frequency. |
| `ambient` | The name of the ambient medium, the known material around the stack. |

A known material comes either from a file or from two numbers. Air is written with its index
1.00027 and \(k = 0\).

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

A file whose frequency runs backwards, as wavenumber exports often do, is read reversed. One
whose frequency neither increases nor decreases throughout, or repeats, is refused, as are
fewer than two rows, a value that is not a number, and \(n\) not above 0.

## Settings { #settings }

These keys record the settings of the computation.

| Key | Meaning |
|-----|---------|
| `error_function`, `optimizer` | How the [extraction](../app/steps.md#extract) compared model and measurement, and how it searched. |
| `n_bounds`, `k_bounds` | The range the solver searched for \(n\) and \(k\). |
| `max_frequency` | The highest frequency preprocessing kept. |
| `noise_from`, `noise_from_source` | Where the noise level was read from, up to the top of the spectrum. |
| `echo_n_range`, `max_echoes` | The index range the echo search covered, and the most echoes it looked for. |
| `model_echoes` | How many echoes the model of the transfer function holds: the detected echoes inside the window, see the [window step](../app/steps.md#window). |
| `window_start`, `window_end`, `window_source`, `window_rolloff` | The time window on the sample and its roll-off. The reference's window is the same one, shifted by the delay between the two pulses. |
| `freq_min` | The lowest frequency the band may start at. |
| `frequency_grid`, `frequency_grid_spacing`, `frequency_grid_step` | `adapted` writes every step-th computed frequency, spaced within the trace's resolution, `full` writes every one. |
| `alpha` | How the absorption coefficient follows from \(k\). |

## The format number { #format }

Within format 1, every key keeps its meaning. A key that would change what the numbers mean,
such as an angle of incidence or a measurement in reflection, comes with format 2. A program
that knows format 1 then sees that it cannot read such a file. Format 1 describes a
measurement in transmission at normal incidence, through isotropic materials, with the same
ambient medium on both sides of the stack.

Settings are different: a later phoeniks may record a new setting or drop one without a new
format, and a program reading the file skips settings it does not know.

`phoeniks.io.result_header.check` reads a header and names everything in it that breaks the
format.

## Stacks of several layers { #stacks }

phoeniks computes single slabs so far. The format already describes stacks of several layers,
and two examples show how. A cuvette's empty cell, measured against air, gives the window
material:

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
# sample_layer2_thickness_source = user
# sample_layer3_material = quartz
# sample_layer3_thickness = 1.25 mm
# sample_layer3_thickness_source = user
# known_material1 = air
# known_material1_n = 1.00027
# known_material1_k = 0.0
# ambient = air
```

The filled cell, measured against the empty one, then gives the liquid, with the window known
from the file before:

```
# format = 1
# material = ethanol
...
# reference_file = raw/empty.csv
...
# reference_layer1_material = quartz
# reference_layer2_material = air
# reference_layer3_material = quartz
...
# sample_file = raw/filled.csv
...
# sample_layer1_material = quartz
# sample_layer2_material = ethanol
# sample_layer3_material = quartz
...
# known_material1 = quartz
# known_material1_file = runs/run-001/quartz.csv
# known_material1_sha256 = ...
# known_material2 = air
# known_material2_n = 1.00027
# known_material2_k = 0.0
# ambient = air
```
