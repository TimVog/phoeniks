# The steps

Each section below belongs to one step in the GUI's step column at the top left. A step runs when it is opened,
and changing one of its fields clears every step after it.

## 1. Geometry { #geometry }

**Select the geometry of the sample. It sets which traces the next step loads.**

| Field | Meaning |
|-------|---------|
| geometry | A single slab, one layer of the material with air on both sides. The reference beam passes through air only. |

To try phoeniks without your own data, choose an example measurement at the top of this step
and press **load example**. The example sets the geometry and the material name. Then press
the blue **next** button at the bottom right to go to step 2, where the traces of the example
are loaded.

phoeniks computes a single plane-parallel slab so far. A cuvette is a liquid between two
windows, and both windows are made of the same material. The cuvette is drawn next to the
slab, but it cannot be chosen yet. A later version will take \(n\) and \(k\) of the windows
from a file, or from a measurement of the empty cuvette.

## 2. Load traces { #load }

**Load one reference and one sample measurement. Each measurement should have a time column and an
amplitude column.**

The example banner of step 1 stands at the top of this step as well. Here **load example**
fills both sections at once.

Each measurement has its own section, headed by a small drawing of what the beam passed
through: air for the reference, the slab for the sample. A section folds to one line once its
trace is read with a known time unit, and for the sample once the material is named. The line
says what was taken. A click opens it again, and a file dropped on the line replaces the trace.

A measurement file, reference or sample, can be loaded in three ways: dropped onto its section,
selected in the file dialog, or pasted as columns, for example straight from a spreadsheet.
With "one column at a time", the time and the amplitude are pasted into two separate boxes.
Every route ends in the same text reader, so a file and its pasted content give the same trace.

Each file holds one averaged trace. When a measurement is saved as many single traces, for
example in an HDF5 file, average them first with [flamingo](https://github.com/TimVog/flamingo)
or [Correct@TDS](https://github.com/THzbiophotonics/Correct-TDS). Both also correct the small
time shifts between the traces, which a plain mean would smear out.

After reading, the section shows the first rows and which column was taken as time and which as
amplitude. The **time unit** is read from the file's header when the header states one. phoeniks does not
guess the unit: without one in the header the field is required, and it pulses until a unit is
chosen.

The time column has to run in one direction. A time column that decreases throughout, as from a
scan run backwards, is read in reverse order. When a time value repeats, for example because
the delay stage's encoder is coarser than the step, the first row with that time is kept. The
section names both under the file. A time column that changes direction, as in a scan back and
forth, is refused: split or average the two directions first.

A sample file whose header states a thickness fills the entered thickness in the
[thickness step](#thickness) with it.

The two traces keep their own time axes here. Putting them on one grid is the next step.

### The material's name

Once the sample is loaded, its section shows the **material** field, filled from the file: the material its header names, else the file's name. Pasted columns have neither and give "material". A name typed into the field is kept when another sample file is loaded.

| Field | Meaning |
|-------|---------|
| material | The result is saved as `<material>.csv`, and the name is also written to the header of `<material>.csv`. So the name has to be a file name on every system: no characters such as `/`, `:`, `?` or `*`, and no dot at its start. The section says so as the name is typed and offers a name that can, with `_` for each such character, to use with one click. **next** waits until the name can be used. |

The material field asks for the name of a material. "Reference" and "sample" are the names of the two
measurements. A material is what one layer of the sample is made of, and \(n\) and \(k\) are
properties of the material. A single slab is one layer of one material, so for a single slab
the sample name and the material name are the same. A sample with several layers contains
several materials. phoeniks writes one result file, `<material>.csv`, for each material it
extracts.

The cuvette shows why the material name is needed. Two measurements with a cuvette:

- The reference is measured through air, and the sample is the empty cuvette. The result is
  \(n\) and \(k\) of the window material.
- The reference is the empty cuvette, and the sample is the filled cuvette. The result is
  \(n\) and \(k\) of the liquid.

The empty cuvette is the sample in the first measurement and the reference in the second
measurement. The material name says which material the result belongs to.

The [result file](../files/result-file.md) writes the material name in its second line. The
result file also lists the layers of the sample, so a later version can use the same file
format for samples with several layers.

## 3. Preprocessing { #preprocess }

**Both traces onto one common, equally spaced time grid.**

| Field | Unit | Meaning |
|-------|------|---------|
| noise from, \(f_\text{n}\) | THz | Where the noise level is read from, up to the highest frequency the traces hold. Default: halfway up to it, and never below where the spectrum falls to half its peak. |

A trace sampled every \(\delta t\) holds frequencies up to \(1/(2\,\delta t)\), and nothing
above it was measured. Between the end of the signal and that frequency the spectrum holds
only noise, and phoeniks reads the noise level from \(f_\text{n}\) up to there. Both traces go
onto a grid that resolves at most \(2 f_\text{n}\). Data sampled more finely is low-pass
filtered and resampled, which loses nothing and makes processing in the following steps
faster. Data sampled more coarsely stays as measured.

!!! info "Where to set the noise"

    Any \(f_\text{n}\) between the end of the signal and the highest frequency the traces hold
    works, and the default suits most measurements. It is halfway up, and never below where the
    spectrum falls to half its peak. In the plot, the gray band from
    \(f_\text{n}\) upward should show only the flat noise floor. An \(f_\text{n}\) below the end
    of the signal lets signal into the noise band, so the noise level comes out too high and the
    usable band too narrow.

The [main pane](index.md#layout) lists three values, [where the noise is read
from](checks.md#preprocess-noise), the [sampling](checks.md#preprocess-sampling) and the
[common time axis](checks.md#preprocess-grid). The plot shows the amplitude spectra of both traces,
so the end of the signal and the start of the noise floor are visible.

## 4. Main pulse { #pulse }

**The pulse the echo search leaves out, and how far it reaches.**

| Field | Unit | Meaning |
|-------|------|---------|
| main pulse range | × FWHM | The sample's main pulse spans its peak ± this many times the full width at half maximum (FWHM) of the reference pulse. Default ± 2 × FWHM. The step shows the range in ps below the field. |
| lowest index to look for, \(n_\text{min}\) | | Sets the latest time the first echo can arrive. Default 1.3. |
| highest index to look for, \(n_\text{max}\) | | Sets the earliest time the first echo can arrive. Default 8.0. |

The pulse width is the full width at half maximum (FWHM) of the autocorrelation of the
reference's squared envelope. The autocorrelation is symmetric and peaks at zero lag by
construction, so its half-maximum points are well defined even for an asymmetric pulse with
ringing or a shoulder. On its own it is \(\sqrt{2}\) times wider than a Gaussian pulse, and
squaring the envelope first makes a Gaussian \(\sqrt{2}\) narrower, so for a Gaussian pulse the
two cancel and the result equals the FWHM of the envelope. Squaring also suppresses the low
wings of the pulse and the noise floor of the trace. For the reference below, the
autocorrelation of the envelope itself is 1.87 ps wide, almost twice the envelope's FWHM of
0.97 ps, while the autocorrelation of the squared envelope gives 1.07 ps. The reference carries
no echoes, so its pulse is the clean one. The pane
lists it next to the sample's width, measured the same way. The echo analysis fits the
reference to the sample inside the main pulse range around the sample's peak, and leaves that
range out when it searches for echoes. The same factor decides when echoes count as too close to the
main pulse to be resolved.

![A THz pulse, its envelope and the autocorrelation of its squared envelope](../assets/figures/pulse_envelope.svg#only-light)
![A THz pulse, its envelope and the autocorrelation of its squared envelope](../assets/figures/pulse_envelope_dark.svg#only-dark)

The plot has two parts that share a time axis, with zero at the peak of the sample pulse. The
upper part shows the sample trace with the main pulse range shaded. The reference trace is drawn
on top of it, shifted by the delay between the two pulses. The lower part shows the envelopes
\(|E(t)|\) of both traces on a logarithmic scale. On this scale a tail of the main pulse that
reaches beyond the shaded range is easy to see.

![The main pulse step on the COC example](../assets/figures/pulse_step.svg#only-light)
![The main pulse step on the COC example](../assets/figures/pulse_step_dark.svg#only-dark)

Normally, the shaded main pulse range covers the main pulse and nothing else. It should be
widened with the slider when dispersion has broadened the sample's main pulse, and narrowed when
the shade covers an echo. A very thin sample is the exception: its first echo arrives so close
to the main pulse that the two overlap and cannot be separated. phoeniks detects this case from
the delay between reference and sample together with the index range, because the delay fixes
when the first echo arrives for every index. When that time falls inside the main pulse range,
there is nothing to search, and the sample is treated as thin. The echo also spans the main
pulse range, so an echo found less than twice the range's half width after the peak still
overlaps the main pulse, and the sample counts as thin as well. The model then adds the echoes
itself, even though part of them lies inside the range.

![A thin sample: the echoes fall inside the main pulse range](../assets/figures/thin_sample.svg#only-light)
![A thin sample: the echoes fall inside the main pulse range](../assets/figures/thin_sample_dark.svg#only-dark)

The figure shows a synthetic slab of \(n = 3.4\) and 30 µm, searched with the index range 1.5
to 8.0, with the reference laid over it.
Its echoes follow every 0.68 ps, each about 30 % of the one before in field amplitude, and fuse with the main
pulse: they show as the difference between sample and reference right after the peak. The red
lines mark where the echoes are expected, every round trip \(2nd/c\) = 0.68 ps. Each echo adds to the
tail of the main pulse with its own sign, so the bumps of the sum lie elsewhere, and the echoes
cannot be read off the trace. The band
for the first echo lies entirely inside the main pulse range. On such a sample the suggested window is the main pulse range itself, with the roll-off
on either side, and it can be kept as it is.

A sample of index \(n\) delays the main pulse by \(\Delta t\) against the reference, and its
first echo arrives \(2n\,\Delta t/(n-n_0)\) after the main pulse, with \(n_0\) the index of
the surrounding air. The dashed band in the plot is
that arrival time for every index between \(n_\text{min}\) and \(n_\text{max}\): the high index
sets its start, the low one its end. A narrow index range around what you expect for the
material narrows the band and keeps the echo search from picking up a spurious peak. A found
echo is marked with a solid line.

The pane states what the echo analysis made of the echoes with this main pulse range:

- **Thin sample.** A sample counts as thin when its first echo, at the middle of the index
  range, \((n_\text{min} + n_\text{max})/2\), would arrive inside the main pulse range, or
  when the first echo found overlaps with the main pulse: it arrives less than twice the half
  width of the main pulse range after the peak, 4 × FWHM at the default of 2 × FWHM. The echoes
  then cannot be told apart from the main pulse in time, and the model accounts for a
  fixed number of them, the "echoes to look for" of the [signal step](#signal). The model
  adds the echoes path by path, so it needs a finite number in place of the infinite series.
  The default \(N = 5\) comes close to that series, because each echo is weaker than the one
  before by \(r^2\) in field amplitude, with \(r = (n-n_0)/(n+n_0)\). Without absorption, all
  echoes after the fifth together reach about 1 % of the transmitted field amplitude at
  \(n = 5\), about 0.1 % at \(n = 3.4\) and well below 0.01 % at \(n = 1.5\). The transfer
  function compares fields, so the field amplitude is the relevant measure. In terms of power
  the neglected part is much smaller, and absorption in the sample reduces the echoes further.
- **First echo found.** When one or more echoes are found, the model accounts for them.
- **No echo found.** The model does not account for any echoes. With strong absorption or a low
  dynamic range this is the right answer. When the dashed band reaches into the main pulse range, an
  echo can also hide in the main pulse: look at the envelope for a shoulder on the sample that
  the reference does not have.

The checks for this step are [sample pulse broadening](checks.md#pulse-broadening) and
[range for the first echo](checks.md#pulse-clearance), and the pane lists the
[pulse width](checks.md#pulse-width) and the [echoes](checks.md#pulse-echo).

## 5. Signal and echoes { #signal }

**Where the sample's echoes sit in the time domain.**

The sample, modeled as a plane-parallel slab of index \(n\) and thickness \(d\), delays the
main pulse by \(\Delta t = (n-1)\,d/c\) against the reference, and each round trip inside it
adds \(2nd/c\). The echo analysis fits a copy of the reference to the sample's main pulse,
shifted, scaled and broadened by a Gaussian. The Gaussian accounts for the sample's absorption,
which acts like a low-pass filter and broadens the pulse. The fit is subtracted from the whole
sample trace, and the echoes are searched for in the residual.

| Field | Unit | Meaning |
|-------|------|---------|
| echoes to look for | | How many echoes are looked for. Default 5. |

The search window follows from the main pulse delay and the index range set in the
[main pulse step](#pulse).

![Echo search on a sample with two echoes](../assets/figures/echo_search.svg#only-light)
![Echo search on a sample with two echoes](../assets/figures/echo_search_dark.svg#only-dark)

The plot has three panes: the residual on a log scale, the sample with the detected echoes
numbered, and the reference as measured. A thin sample is not searched for echoes, so its
plot shows only the sample and the reference. The reference's window is moved by the main pulse
delay. The step lists the
[index implied by the echo timing](checks.md#echo-index) and the
[thickness and absorption from the first echo](checks.md#echo-estimate). Both are approximate and
serve as cross-checks later.

When the echoes overlap the main pulse, which happens on thin or high-index samples, the
analysis cannot resolve them and says so ([echo resolution](checks.md#echo-resolution)).

## 6. Window and band { #window }

**Which part of the trace becomes the transfer function, and over which frequencies it is
trusted.**

| Field | Unit | Meaning |
|-------|------|---------|
| start, \(t_0\) | ps | Start of the region where the window is fully transmissive (100 %), in the sample's time. |
| end, \(t_1\) | ps | End of the fully transmissive region. Start and end stay at least one FWHM of the reference pulse apart: a slider stops there, and a value typed closer is refused. |
| roll-off, \(t_r\) | ps | Width of the cosine taper on each side of the fully transmissive region. Default \(t_r\) = 5 ps. |
| lowest frequency, \(f_\text{min}\) | THz | The usable band starts no lower than this. Default \(f_\text{min}\) = 0.2 THz. |

The window is a Tukey window: one between \(t_0\) and \(t_1\), tapering to zero over \(t_r\) on
either side. Its Tukey parameter, the tapered fraction of the whole window, follows from the
fields as \(2 t_r/(t_1 - t_0 + 2 t_r)\), so the signal keeps its full level everywhere between
\(t_0\) and \(t_1\). The reference gets the same window moved earlier by the main pulse delay, so
both traces are cut around the same physical event. The echo analysis suggests \(t_0\) at the
start of the sample pulse and \(t_1\) just after the last detected echo. "back to the
suggestion" restores it after an edge was moved.

The model of the transfer function accounts for the detected echoes that lie inside the window.
An echo counts as inside up to the middle of the roll-off, \(t_1 + t_r/2\), where the window
has fallen to half. An echo in the roll-off is damped but not removed, so it
is neither fully inside nor fully outside, and the middle of the roll-off is where phoeniks
draws the line. Such an echo is still only partly in the data, and the model then does not
match the data, which puts ripples into \(n\) and \(\alpha\). So keep each whole echo either before
\(t_1\), where the window is fully transmissive, or after \(t_1 + t_r\), where the window has
reached zero. Leaving echoes out entirely is fine: the model then leaves them out as well.

After windowing, both traces are Fourier transformed and the usable band is detected: the
range where the sample amplitude stands at least three times above the noise floor and the
group delay of \(H\) is smooth. For the noise floor, phoeniks looks at the computed spectrum
from \(f_\text{n}\) of the [preprocessing step](#preprocess) up to its top, and takes the
largest reference amplitude found there. The top of the spectrum is \(2 f_\text{n}\), or the
trace's own highest frequency when it is sampled more coarsely. How far the signal stands above
that floor is the dynamic range of the measurement[^naftaly2009]. phoeniks assumes that the
traces were already corrected, for example against dark traces with
[flamingo](https://github.com/TimVog/flamingo), so that the noise floor is relatively flat. \(f_\text{min}\) raises the band's lower edge when
the detection starts below it.

At the lowest frequencies the wavelength is comparable to the beam and the sample, and the
transfer function there is rarely trustworthy.

The checks for this step are [main pulse coverage](checks.md#window-main-pulse),
[echoes in the window](checks.md#window-echoes) and
[range for the roll-off](checks.md#window-rolloff).

## 7. Thickness { #thickness }

**The thickness the extraction uses.**

The extracted index depends on the thickness directly. A thickness off by \(\delta d\) shifts
the index by roughly \(\delta n \approx -(n-1)\,\delta d/d\), too thick gives too low an
index, while leaving a fit that looks fine
([thickness and index](../theory/model.md#thickness-degeneracy)). Several routes lead to the
thickness: it is found from the data alone, entered as a measured value, or entered and then
refined by local algorithms that start from it.

The step is drawn as a tree, read from left to right: a seed, a router, the local algorithms,
their median, and the thickness used. Wires that carry the thickness are solid, the others
dashed.

### Seed { #thickness-seed }

The starting value, one of three:

- **Quasi-space** (default). Computed when the step opens, typically in well under a second. It
  needs no starting value: it finds the Fabry-Pérot period in the transfer function and the
  group delay, and solves both for \(d\)
  ([quasi-space](../theory/model.md#quasi-space)). It fails when the fringes are too weak, on
  strongly absorbing samples or samples close to the index of air, and on thin samples whose
  fringe period is wider than the band.
- **Echo timing**. Offered when the echo analysis timed an echo, and chosen automatically when
  quasi-space finds no peak. Choosing quasi-space again afterwards sticks. The delay of the main pulse
  and the delay of the first echo give two equations, solved for \(n\) and \(d\). It works
  where quasi-space is weakest: a thin sample with a high index and strong echoes leaves only a
  few fringes in the band, but its echoes stand apart in time.
- **Entered**. A value you measured, for example with a caliper, in µm or mm. The unit
  starts in the one the seed above is shown in, µm below 1 mm and mm above. Switching it
  converts the number.

While quasi-space seeds, the plots below the tree start with its spectrum, the search range
shaded and the detected peak marked.

![Quasi-space spectrum of a COC sample](../assets/figures/quasi_space.svg#only-light)
![Quasi-space spectrum of a COC sample](../assets/figures/quasi_space_dark.svg#only-dark)

#### The gates { #quasi-space-gates }

Quasi-space takes the strongest peak of its spectrum within the search range set by
\(n_\text{min}\) and \(n_\text{max}\) as the Fabry-Pérot period, and accepts it
only through three gates:

1. **Above the floor.** The peak stands at least twice the median of the spectrum.
2. **Inside the search range.** The search range follows from the echo index range of the
   main-pulse step. A peak within 2 % of either end implies an index at the bound, which
   usually means the true peak lies outside.
3. **Clear of competitors.** The peak is at least twice as high as any other peak further than
   ±15 % from it. Peaks closer than that are its own sidelobes and do not count.

The third gate fails when the spectrum offers two comparable answers. That happens with weak
fringes, and on samples whose band holds only a few fringes: the peak is then wide and breaks
into several of similar height. With "no peak passed the gates", seed from the echo timing or
enter a value.

![Quasi-space of a strongly absorbing sample with two comparable peaks](../assets/figures/quasi_space_gate.svg#only-light)
![Quasi-space of a strongly absorbing sample with two comparable peaks](../assets/figures/quasi_space_gate_dark.svg#only-dark)

The figure shows the quasi-space of a synthetic slab, 3 mm thick and strongly absorbing. The
true round trip at 30 ps and a spurious peak at 37 ps reach almost the same height, so the third
gate rejects the strongest peak and quasi-space reports no thickness.

"also in the median" lets the quasi-space value vote in the [median](#thickness-median) as
well, whichever value seeds. Quasi-space is a global method, so its value is an independent
estimate, and its wire runs over the local algorithms directly into the median.

### The router { #thickness-router }

Two outputs:

- **refine** sends the seed into the local algorithms. The thickness used is then their median.
- **bypass** passes the seed straight through as the thickness used.

### Local algorithms { #thickness-local }

Quasi-space needs no seed and is fast, but it pins the thickness to a single peak, and its
formula assumes low to moderate dispersion. The local algorithms extract \(n\) and \(k\) over
the whole band at every trial thickness and fit those full curves, which gives a more precise
thickness. That is why the default lets quasi-space seed the local algorithms.

Each local algorithm searches near the seed for the thickness at which the extracted \(n\) and
\(k\) look most physical. They run in parallel when "compute thickness" is pressed, and each box
shows its answer as it lands.

| Algorithm | What it minimizes | Span \(s\) |
|-----------|-------------------|-------------|
| oe | deviation of an offset exponential, a curve without inflection points, to \(n\) and \(k\) ([offset exponential](../theory/model.md#offset-exponential)) | ± 20 % |
| tv_dorney | total variation of \(n\) and \(k\) ([total variation](../theory/model.md#total-variation)) | ± 40 % |
| tv_goumarre | total variation of \(n\) and \(k\), with \(n\) and \(k\) from Goumarre's non-iterative extraction (infinite echo series, optically thick sample, moderate index) | ± 40 % |
| tv_pathbuilder | total variation, with \(n\) and \(k\) from the model with the found echoes | ± 20 % |
| qs_scheller | the Fabry-Pérot peak left in the quasi-space of \(n\) ([qs_scheller](../theory/model.md#qs-scheller)) | ± 20 % |

oe, tv_pathbuilder and qs_scheller search the seed ± \(s\). For oe and tv_pathbuilder the range
is cut further to the thicknesses the index range allows. tv_dorney and tv_goumarre search
without bounds, the index range only limits where they start, and \(s\) judges where they
ended. A result within 5 % of the edge of its span, \(|d/d_\text{seed} - 1| \ge 0.95\,s\), counts
as failed, and so does one that raised an error or returned no minimum. A search that runs into
its wall has not found a minimum, and its value says nothing about the thickness.

All local algorithms work on the usable band from [step 5](#window). Which method suits which
sample is summed up under [thickness methods](../theory/model.md#thickness-methods).

**qs_scheller's index \(n\)** only places a ±10 % window around the expected round trip delay
\(2nd/c\). It defaults to \(1 + c\,\Delta t/d_\text{seed}\) from the main pulse delay
\(\Delta t\), which is good to the few percent the window needs. A value typed into the field
replaces it.

Below the tree, each algorithm has a pane that plots the cost of every thickness it tried. A
good run shows a clear minimum with the answer at its bottom. A flat curve, or an answer on the
edge, means that algorithm could not tell thicknesses apart on this sample.

![Cost panes of oe on a good and on a failed run](../assets/figures/cost_runs.svg#only-light)
![Cost panes of oe on a good and on a failed run](../assets/figures/cost_runs_dark.svg#only-dark)

On the left, oe on a measured sample: the cost has a clear minimum, and the answer sits at its
bottom. On the right, oe on a synthetic 3 mm slab that absorbs so strongly that no fringes are
left, seeded 10 % too thin. The cost falls steadily towards the edge of the search range, and the
run counts as failed.

### Median and the thickness used { #thickness-median }

The thickness used is the median of the values returned, over the ticked algorithms and the
quasi-space vote when it is ticked. The median is used because it is robust against outliers:
one or two algorithms caught in a wrong basin do not move it, where a mean would be pulled
towards them. With only one value coming in, the box reads "single value" and passes that
number on.

When all algorithms are biased the same way, the median cannot help. All local algorithms start
from the same seed and rely on the echoes to separate \(n\) from \(d\), so a seed far off,
index bounds that exclude the true index, or a sample without fringe contrast mislead them
together.

The median plot shows each answer as a point, the seed dashed and the median solid. The
[spread of the estimates](checks.md#thickness-spread) compares the thicknesses at hand, and the
result file's header records how the thickness came about in
[`sample_layer1_thickness_method`](../files/result-file.md#layers), for example "median of oe,
tv_dorney, tv_goumarre, seeded by quasi_space".

## 8. Extraction { #extract }

**\(n\) and \(\alpha\) frequency by frequency.**

| Field | Unit | Meaning |
|-------|------|---------|
| lowest index allowed, \(n_\text{min}\) | | Lower bound of the solver. Default 1.3. |
| highest index allowed, \(n_\text{max}\) | | Upper bound of the solver. Default 8.0. |

At each frequency in the band the solver finds the complex index \(\tilde n = n - ik\) whose
model transfer function, with the echoes the echo analysis found, matches the measured one
([frequency by frequency](../theory/model.md#frequency-by-frequency)). The default solver is
[Gauss-Newton](../theory/model.md#gauss-newton).

Each frequency starts from the single-pass approximation without echoes, with \(n\) from the
phase[^duvillaret1996] and \(k\) from the amplitude[^withayachumnankul2005]. It lies within the
echo ripple of the answer, so no frequency depends on another
([start values](../theory/model.md#frequency-by-frequency)).

A frequency where the solver does not converge is left as a gap rather than filled with a
number it did not converge to ([optimizer converged](checks.md#optimize-converged)). The plot
shows \(n\) and \(\alpha\) growing while it runs, and the footer counts the frequencies done.

Entering the step compares the [echo's index with the bounds](checks.md#extract-bounds). After
the run, the checks are the [usable band](checks.md#band-extent),
[convergence](checks.md#optimize-converged), [index on a bound](checks.md#optimize-rail),
[absorption below zero](checks.md#alpha-negative) and, on unresolved echoes,
[absorption on a thin sample](checks.md#alpha-thin).

## 9. Save { #save }

**The session as one zip file.**

| Field | Meaning |
|-------|---------|
| folder | Where the zip goes. "change" opens a folder dialog, or type a path. |
| session name | The zip's name. Filled in with the sample file's name, "session" when there is none. |
| columns | Frequency and \(n\) always, the absorption coefficient \(\alpha\) by default, the extinction coefficient \(k\) on request. |
| frequency grid | Adapted (default) or full, see [frequency grid](#save-grid). |

The zip holds:

```
<name>.zip
  <name>/raw/              the reference and the sample exactly as they arrived
  <name>/runs/run-001/     <material>.csv and log.txt
```

Unpacked, the zip is the session folder `<name>/`, where every path in a result header starts.
`raw/` keeps both files byte for byte. The result file is named after the material from
step 2, `<material>.csv`. Its header carries every
setting, including the thickness, how it was found, and where in `raw/` the two input files
are, with a fingerprint of each (their sha256 checksum, which changes when a single byte of the
file changes), so a run names the files it came from and the zip holds them. The
[result file](../files/result-file.md) page describes every key. A later save of the same traces into the same zip
adds `run-002` beside the first. A zip holding other traces refuses the save.

\(\alpha\) is the power absorption coefficient, \(\alpha = 4\pi f k / c\), in 1/cm.

"open folder" shows the saved zip in your file manager.

### Frequency grid { #save-grid }

The frequency grid decides which frequencies the result file lists.

phoeniks adds zeros to the end of both time traces after windowing, before the Fourier
transform. The zeros make
the computed frequencies lie closer together, but they add no information. A trace of length
\(T\) resolves frequencies that are \(1/T\) apart. The points between them come from the added
zeros, and they are not independent measurements.

- **Adapted** (default) writes every \(m\)-th computed frequency. \(m\) is the largest whole
  number for which the spacing of the written frequencies stays within \(1/T\). Each row is
  then close to one independent measurement point, and the file is smaller. Choose it when
  every row should count as one measurement, for example in a fit.
- **Full** writes every computed frequency. The curves look smoother, but neighboring rows are
  not independent. Choose it to keep every point that the extraction computed.

Next to each option, the GUI shows its spacing \(\Delta f\) and how many rows it writes. Both
options write the values as computed. Nothing is interpolated when saving.

## References { #references }

[^naftaly2009]: M. Naftaly, R. Dudley, "Methodologies for determining the dynamic ranges and signal-to-noise ratios of terahertz time-domain spectrometers", *Opt. Lett.* **34**(8), 1213 (2009). [doi:10.1364/OL.34.001213](https://doi.org/10.1364/OL.34.001213)
[^duvillaret1996]: L. Duvillaret, F. Garet, J.-L. Coutaz, "A reliable method for extraction of material parameters in terahertz time-domain spectroscopy", *IEEE J. Sel. Top. Quantum Electron.* **2**(3), 739-746 (1996). [doi:10.1109/2944.571775](https://doi.org/10.1109/2944.571775)
[^withayachumnankul2005]: W. Withayachumnankul, B. Ferguson, T. Rainsford, S. P. Mickan, D. Abbott, "Material parameter extraction for terahertz time-domain spectroscopy using fixed-point iteration", *Proc. SPIE* **5840**, 221 (2005). [doi:10.1117/12.612946](https://doi.org/10.1117/12.612946)
