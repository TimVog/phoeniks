# phoeniks

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.24988389.svg)](https://doi.org/10.5281/zenodo.24988389)

phoeniks extracts the refractive index and the absorption coefficient from measurements taken
with a terahertz time-domain spectroscopy (THz-TDS) setup. It also estimates the sample
thickness when that is unknown, which is usually the largest source of error in a THz-TDS
measurement. A graphical user interface (GUI) leads through each step and checks it on the
way, and a Python script reaches the same steps with two calls.

<img src="https://raw.githubusercontent.com/TimVog/phoeniks/main/docs/assets/readme_overview.png"
     alt="Two text files, a reference and a sample measurement, go into phoeniks. Out comes a result file with the thickness, the refractive index and the absorption coefficient per frequency, saved with both measurements in one zip.">

## Get phoeniks

phoeniks is free and open-source software, a portable program for Windows, macOS (Apple
silicon, macOS 14 or newer) and Linux:

1. Download it from the [release page](https://github.com/TimVog/phoeniks/releases).
2. Unpack it.
3. Double-click it.

It runs without installation and works fully offline. Its manual is built in and opens from the
ⓘ buttons beside every step and check.

<!-- The screenshot is taken from a released version, since its masthead shows the version: the main
pulse step with the COC example, light theme, window tall enough for the time axis label. -->
<a href="https://raw.githubusercontent.com/TimVog/phoeniks/main/docs/assets/gui-main-pulse.png"><img src="https://raw.githubusercontent.com/TimVog/phoeniks/main/docs/assets/gui-main-pulse.png"
     alt="The phoeniks GUI at its main pulse step, with an example measurement loaded"></a>

### First start

The program is not signed, so Windows and macOS ask once:

- **Windows:** choose "More info", then "Run anyway".
- **macOS:** double-click phoeniks and click "Done" in the message. Then open System Settings,
  then Privacy & Security, and click "Open Anyway" next to phoeniks. Confirm with "Open Anyway"
  once more and your password.

From then on, phoeniks starts with a double-click.

On Linux, phoeniks opens in your web browser. It still runs entirely on your own computer. The
`quit` button at the top of the page ends it.

### Your measurements

phoeniks reads one averaged trace per file. It takes two text files, a reference and a sample
measurement, each with a time column and an amplitude column. The
[manual](https://timvog.github.io/phoeniks/app/steps.html#load) describes the details. Example
measurements are built in, so you can try phoeniks before you use your own.

---

## phoeniks in your own scripts

If you program and want to use phoeniks in your own scripts, install it with

```bash
pip install phoeniks
```

This installs the library and the GUI, which starts with `phoeniks-gui`. phoeniks needs Python
3.12 or newer.

A slab of known thickness, from a reference and a sample measurement:

```python
import phoeniks

reference = phoeniks.read("reference.csv").trace()
sample = phoeniks.read("sample.csv").trace()
result = phoeniks.extract(reference, sample, thickness=1.5177e-3, material="COC")  # in meters
phoeniks.save_result(result, "COC.zip")
```

reference.csv and sample.csv stand for your two measurement files. `result.frequency` in Hz,
`result.n` and `result.alpha` in 1/cm hold the values, one per frequency. `save_result()`
writes the result together with both measurements into one zip file, the same one the GUI
saves. The manual's page
[Using phoeniks from Python](https://timvog.github.io/phoeniks/python/index.html) goes through
an unknown thickness, a liquid in a cuvette, and the settings.

Behind the GUI and the library sits a fully symbolic path builder. It writes the transfer
function of a stack of layers with every reflection at every interface, the Fresnel losses and
the echoes included. The library already uses it for a liquid in a cuvette. The GUI offers the
single slab for now, the cuvette follows soon.

## Documentation

The manual comes with the program and is online at
[timvog.github.io/phoeniks](https://timvog.github.io/phoeniks). It explains every step of the
GUI, every check it reports, the model behind the extraction, and the files phoeniks reads and
writes.

## Versions

A phoeniks version is the date of its release, as year.month.day in Coordinated Universal Time
(UTC): the first release, 2026.12.8, came out on 8 December 2026. There is at most one release
a day. So the number alone says how old a copy is, which helps when you compare results with a
colleague or come back to an old measurement. The GUI shows the version at the top of its
window, and every result file records the version it was computed with.

## How to cite

If you use phoeniks in your research, please cite it with its DOI,
[10.5281/zenodo.24988389](https://doi.org/10.5281/zenodo.24988389), and name the version you
used. The full reference is in
[CITATION.cff](https://github.com/TimVog/phoeniks/blob/main/CITATION.cff).

<!-- Add the paper once it is published. -->

## License

phoeniks is free software under the
[GNU General Public License v3.0 or later](https://github.com/TimVog/phoeniks/blob/main/LICENSE).

## Problems and suggestions

Please open an issue in the [issue tracker](https://github.com/TimVog/phoeniks/issues), where
others with the same question find the answer too.

## Working on phoeniks

From a clone of the repository:

```bash
pip install -e ".[dev,docs]"   # phoeniks with the test and documentation tools
pytest                         # the tests, the GUI's included
mkdocs build                   # the manual, into the GUI
```

A copy built from code between two releases carries a suffix to its version, for example
2026.12.8.post3 for three commits after the release 2026.12.8, and +dirty with uncommitted
changes, so it never passes for a release.
