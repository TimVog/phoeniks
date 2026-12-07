<img src="https://raw.githubusercontent.com/TimVog/phoeniks/main/src/phoeniks/gui/icons/phoeniks.png"
     alt="The phoeniks logo" width="128" align="right">

# phoeniks

phoeniks extracts the refractive index and the absorption coefficient from measurements taken
with a terahertz time-domain spectroscopy (THz-TDS) setup. It also estimates the sample
thickness when that is unknown, which is usually the largest source of error in a THz-TDS
measurement. A graphical user interface (GUI) leads through each step and checks it on the
way, and a Python script reaches the same steps with two calls.

<!-- The screenshot file is added to main right after the release tag (the masthead shows the
version): the main pulse step with the COC example, light theme, window tall enough for the time
axis label. PyPI keeps the README of the upload, so the link has to be in it already. -->
<img src="https://raw.githubusercontent.com/TimVog/phoeniks/main/docs/assets/gui-main-pulse.png"
     alt="The phoeniks GUI at its main pulse step, with an example measurement loaded">

## Get phoeniks

phoeniks is free and open-source software. It comes as a portable program for Windows, macOS
(Apple silicon) and Linux, on the [release page](https://github.com/TimVog/phoeniks/releases):
download it and double-click it. It runs without installation and works fully offline. Its
manual is built in and opens from the ⓘ buttons beside every step and check.

phoeniks reads one averaged trace per file. It takes two text files, a reference and a sample
measurement, each with a time column and an amplitude column, as it is also described in the
[manual](https://timvog.github.io/phoeniks/app/steps.html#load). Example measurements are built
in, so you can try phoeniks before you use your own.

The program is not signed, so Windows and macOS ask once on the first start:

**Windows:** choose "More info", then "Run anyway".

**macOS:** double-click phoeniks once and close the message. Then open System Settings, then
Privacy & Security, and choose "Open Anyway".

From then on, phoeniks starts with a double-click.

<!-- Linux: what the single file needs from the system (WebKitGTK, run permission) is settled
in release step A3.3, then one sentence here. With pip, without WebKitGTK the GUI runs in the
web browser, still entirely on the own computer. -->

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

## Documentation

The manual comes with the program and is online at
[timvog.github.io/phoeniks](https://timvog.github.io/phoeniks). It explains every step of the
GUI, every check it reports, the model behind the extraction, and the files phoeniks reads and
writes.

## Versions

A phoeniks version is the date of its release, as year.month.day in Coordinated Universal Time
(UTC): a release on 14 March 2027, for example, is version 2027.3.14. There is at most one
release a day. So the number alone says how old a copy is, which helps when you compare results
with a colleague or come back to an old measurement. The GUI shows the version at the top of
its window, and every result file records the version it was computed with.

## How to cite

If you use phoeniks in your research, please cite it as given in
[CITATION.cff](https://github.com/TimVog/phoeniks/blob/main/CITATION.cff).

<!-- Add the Zenodo DOI after the first release, and the paper once it is published. -->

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
2027.3.14.post3 for three commits after the release 2027.3.14, and +dirty with uncommitted
changes, so it never passes for a release.
