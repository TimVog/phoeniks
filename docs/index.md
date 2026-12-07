# phoeniks

Refractive index and thickness extraction for THz time-domain spectroscopy.

The name stands for **P**ULS **h**ands-**o**n **o**ptimized **e**xtraction **o**f
**n**-**i**·**k**'s. I developed the first version during my PhD in the Photonics and Ultrafast
Laser Science group (PULS) at Ruhr University Bochum, Germany, and released it in 2023. This
version is a complete rewrite.

phoeniks takes a reference trace and a sample trace, builds the transfer function of the
sample geometry, and solves for the complex refractive index frequency by frequency. It
also estimates the sample thickness when that is unknown, which is usually the dominant
error source in a THz-TDS measurement.

## Install

```bash
pip install phoeniks
```

For a development checkout with the test and documentation extras:

```bash
pip install -e ".[dev,docs]"
```

## Contents { #contents }

### Using the GUI

- **[Using the GUI](app/index.md)** walks through the graphical user interface (GUI) step by step:
  choosing the geometry, loading the traces, finding the main pulse and the echoes, choosing
  the window and the band, estimating the thickness, extracting \(n\) and \(\alpha\), and saving
  the result. The [checks](app/checks.md) page explains every check the GUI reports.

### Using phoeniks from Python

- **[Using phoeniks from Python](python/index.md)** shows a script's way through the same steps:
  reading the traces, extracting \(n\) and \(\alpha\) of a slab or a cuvette, an unknown
  thickness, the settings, and saving the result with its inputs.

### Theory

- **[The model behind the numbers](theory/model.md)** derives the physics the extraction rests on:
  the transfer function of a slab with its echoes, the refractive index and the absorption
  coefficient, the phase and the group index, how the solver finds \(n\) and \(k\) at each
  frequency, and how the thickness methods work.
- **[PathBuilder: modeling the transfer function](theory/path-enumeration.md)** explains how
  phoeniks enumerates the paths light takes through a stack of layers, and how many there are.

### Files

- **[The result file](files/result-file.md)** explains what the saved file `<material>.csv`
  contains: the columns with the frequency, \(n\) and \(\alpha\), and the settings written in
  its header.
