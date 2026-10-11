# The steps

!!! danger "TODO: draft, to be rewritten"

    Written as a first draft so the GUI's links have a destination. The wording is to be rewritten before publishing.

Each section below belongs to one step in the GUI's step column at the top left. A step runs when you enter
it, and changing one of its fields clears every step after it.

## 1. Load traces { #load }

**One reference and one sample, each a time and an amplitude column.**

Drop a file on its slot, open one, or paste the columns, for example straight from a
spreadsheet. With "one column at a time" you paste the time and the amplitude into two
separate boxes. Every route ends in the same text reader, so a file and its pasted content
give the same trace.

After reading, the slot shows the first rows and which column was taken as time and which as
amplitude. The **time unit** comes from the file's header when it states one. When it does
not, the field pulses until you choose one.

A sample file whose header states a thickness fills the entered thickness in the
[thickness step](#thickness) with it.

The two traces keep their own time axes here. Putting them on one grid is the next step.

## 2. Preprocessing { #preprocess }

**Both traces onto one common, equally spaced time grid.**

| Field | Unit | Meaning |
|-------|------|---------|
| highest frequency with signal, \(f_\text{s}\) | THz | Where the signal in the spectrum ends. The grid resolves up to \(2 f_\text{s}\). Default 15 THz. |

Set \(f_\text{s}\) to where the signal in the plot meets the noise floor. phoeniks puts both
traces on a grid that resolves frequencies up to \(2 f_\text{s}\), and reads the noise level
from the band between \(f_\text{s}\) and \(2 f_\text{s}\), which holds no signal. Time-domain
data is often sampled much more finely than that, and a coarser grid loses nothing and makes
processing in the following steps faster. Data sampled more coarsely stays as measured.

The default of 15 THz suits photoconductive antennas and ZnTe or GaP. A source with signal
beyond 15 THz needs a higher \(f_\text{s}\). Set below the true end of the signal, it lets signal
into the noise band, and the noise level comes out too high and the usable band too narrow.

The pane (a part of the GUI window) lists two values, the [sampling](checks.md#preprocess-sampling) and the
[common grid](checks.md#preprocess-grid). The plot shows the amplitude spectra of both traces,
so you can see where the signal ends and the noise floor begins.

## 3. Main pulse { #pulse }

**The pulse the echo search leaves out, and how far it reaches.**

| Field | Unit | Meaning |
|-------|------|---------|
| extent | × FWHM | The sample's main pulse spans its peak ± this many pulse widths. Default 2. |
| lowest index to look for, \(n_\text{min}\) | | Sets the latest time the first echo can arrive. Default 1.3. |
| highest index to look for, \(n_\text{max}\) | | Sets the earliest time the first echo can arrive. Default 8.0. |

The pulse width is the full width at half maximum of the autocorrelation of the reference's
squared envelope. The reference carries no echoes, so its pulse is the clean one. The pane
lists it next to the sample's width, measured the same way. The echo analysis fits the
reference to the sample inside the extent around the sample's peak, and leaves the extent out
when it searches for echoes. The same factor decides when echoes count as too close to the
main pulse to be resolved.

![A THz pulse and its envelope](../assets/figures/pulse_envelope.svg#only-light)
![A THz pulse and its envelope](../assets/figures/pulse_envelope_dark.svg#only-dark)

The plot has two panes on a time axis that starts at the sample's peak. The top one shows the
sample with the extent shaded and the reference laid over it, moved by the cross-correlation
delay. The bottom one shows the Hilbert envelopes \(|E(t)|\) of both, the magnitude of the
analytic signal, on a log scale, where a tail reaching past the extent stands out.

The shaded extent should cover the main pulse and nothing else. Widen it with the slider when
dispersion has broadened the sample's main pulse, and narrow it when the shade covers an echo.
When an echo sits so close that the two cannot be separated, phoeniks treats the sample as
thin and accounts for the fused echoes on its own.

A slab of index \(n\) delays the main pulse by \(\Delta t\) against the reference, and its
first echo arrives \(2n\,\Delta t/(n-1)\) after the main pulse. The dashed band in the plot is
that arrival time for every index between \(n_\text{min}\) and \(n_\text{max}\): the high index
sets its start, the low one its end. A narrow index range around what you expect for the
material narrows the band and keeps the echo search from picking up a spurious peak. A found
echo is marked with a solid line.

![The main pulse step on the COC example](../assets/figures/pulse_step.png#only-light)
![The main pulse step on the COC example](../assets/figures/pulse_step_dark.png#only-dark)

The pane states what the echo analysis made of the echoes with this extent:

- **Thin sample.** At the middle of the index range, \((n_\text{min} + n_\text{max})/2\), the
  first echo would arrive inside the extent, so the echoes cannot be told apart from the main
  pulse in time. The model then accounts for \(N\) echoes, the "reflections searched" of the
  [signal step](#signal), 5 by default. The model adds echoes path by path, so it needs a finite
  number, and 5 echoes come close to the infinite series. Each echo is weaker than the one
  before by \(r^2\) in field amplitude, with \(r = (n-1)/(n+1)\). Without absorption, all
  echoes after the fifth together reach about 1 % of the transmitted field amplitude at
  \(n = 5\), about 0.1 % at \(n = 3.4\) and well below 0.01 % at \(n = 1.5\). Field amplitude is
  the measure that counts here, because the transfer function compares fields. In power the
  missing part is far smaller still, and absorption weakens the echoes further.
- **Found the first echo.** When one or more echoes are found, the model accounts for them.
- **No echo found.** The model does not account for any echoes. With strong absorption or a low
  dynamic range this is the right answer. When the dashed band reaches into the extent, an
  echo can also hide in the main pulse: look at the envelope for a shoulder on the sample that
  the reference does not have.

The checks for this step are [sample pulse broadening](checks.md#pulse-broadening) and
[range for the first echo](checks.md#pulse-clearance), and the pane lists the
[pulse width](checks.md#pulse-width) and the [echoes](checks.md#pulse-echo).

## 4. Signal and echoes { #signal }

**Where the sample's internal reflections sit in the time domain.**

A slab of index \(n\) and thickness \(d\) delays the main pulse by
\(\Delta t = (n-1)\,d/c\) against the reference, and each round trip inside it adds
\(2nd/c\). The echo analysis fits a copy of the reference to the sample's main pulse, shifted,
scaled and broadened by a Gaussian (the sample's absorption acts like a low-pass filter and
broadens the pulse), subtracts it from the whole sample trace and searches the residual for
those echoes.

| Field | Unit | Meaning |
|-------|------|---------|
| reflections searched, \(N\) | | How many echoes are looked for. Default 5. |

The search window follows from the main pulse delay and the index range set in the
[main pulse step](#pulse).

![Echo search on a sample with two echoes](../assets/figures/echo_search.svg#only-light)
![Echo search on a sample with two echoes](../assets/figures/echo_search_dark.svg#only-dark)

The plot has three panes: the residual on a log scale, the sample with the detected echoes
numbered, and the reference as measured. The reference's window is moved by the main pulse
delay. The step lists the
[index implied by the echo timing](checks.md#echo-index) and the
[thickness and absorption from the first echo](checks.md#echo-estimate). Both are rough and
serve as cross-checks later.

When the echoes overlap the main pulse, which happens on thin or high-index samples, the
analysis cannot resolve them and says so ([echo resolution](checks.md#echo-resolution)).

## 5. Window and band { #window }

**Which part of the trace becomes the transfer function, and over which frequencies it is
trusted.**

| Field | Unit | Meaning |
|-------|------|---------|
| start, \(t_0\) | ps | Start of the flat region, in the sample's time. |
| end, \(t_1\) | ps | End of the flat region. |
| roll-off, \(t_r\) | ps | Width of the cosine taper on each side of the flat region. Default 5 ps. |
| low frequency floor, \(f_0\) | THz | The usable band starts no lower than this. Default 0.2 THz. |

The window is a Tukey window: one between \(t_0\) and \(t_1\), tapering to zero over \(t_r\) on
either side. The reference gets the same window moved earlier by the main pulse delay, so
both traces are cut around the same physical event. The echo analysis suggests \(t_0\) at the
start of the sample pulse and \(t_1\) just after the last detected echo. "back to the
suggestion" restores it after you moved an edge.

The model in the extraction accounts for the echoes the echo analysis found. Moving the window
does not change that number, so keep every found echo inside the window: an echo cut off by
the window while the model still expects it puts ripples into \(n\) and \(\alpha\).

After windowing, both traces are Fourier transformed and the usable band is detected: the
range where the sample amplitude stands at least three times above the noise floor and the
group delay of \(H\) is smooth. For the noise floor, phoeniks looks at the upper half of the
computed spectrum, which holds no signal, and takes the largest reference amplitude found there.
The top of the spectrum is \(2 f_\text{s}\) from the [preprocessing step](#preprocess), or the
trace's own highest frequency when it is sampled more coarsely. How far the signal stands above
that floor is the dynamic range of the measurement[^naftaly2009]. \(f_0\) raises the band's lower edge when
the detection starts below it.

At the lowest frequencies the wavelength is comparable to the beam and the sample, and the
transfer function there is rarely trustworthy.

The checks for this step are [main pulse inside the window](checks.md#window-main-pulse),
[echoes inside the window](checks.md#window-echoes) and
[range for the roll-off](checks.md#window-rolloff).

## 6. Thickness { #thickness }

**The thickness the extraction uses.**

The extracted index depends on the thickness directly. A thickness off by \(\delta d\) shifts
the index by roughly \(\delta n \approx -(n-1)\,\delta d/d\), too thick gives too low an
index, while leaving a fit that looks fine
([thickness and index](../theory/model.md#thickness-degeneracy)). This step finds the thickness
from the data, from a value you enter, or from both.

The step is drawn as a tree, read from left to right: a seed, a router, the local algorithms,
their median, and the thickness used. Wires that carry the thickness are solid, the others
dashed.

### Seed { #thickness-seed }

The starting value, one of three:

- **Quasi-space** (default). Computed when you enter the step, in well under a second. It
  needs no starting value: it finds the Fabry-Pérot period in the transfer function and the
  group delay, and solves both for \(d\)
  ([quasi-space](../theory/model.md#quasi-space)). It fails when the fringes are too weak, on
  strongly absorbing samples or samples close to the index of air, and on thin samples whose
  fringe period is wider than the band.
- **Echo timing**. Offered when the echo analysis timed an echo, and chosen for you when
  quasi-space finds no peak. Choosing quasi-space again afterwards sticks. The delay of the main pulse
  and the delay of the first echo give two equations, solved for \(n\) and \(d\). It works
  where quasi-space is weakest: a thin sample with a high index and strong echoes leaves only a
  few fringes in the band, but its echoes stand apart in time.
- **Entered**. A value you measured, for example with a caliper, in mm.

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
3. **Clear of competitors.** The peak stands at least 3 times above any other peak further than
   ±15 % from it. Peaks closer than that are its own sidelobes and do not count.

The third gate fails when the spectrum offers two comparable answers. That happens with weak
fringes, and on samples whose band holds only a few fringes: the peak is then wide and breaks
into several of similar height. With "no peak passed the gates", seed from the echo timing or
enter a value.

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
\(k\) look most physical. They run in parallel when you press "compute thickness", and each box
shows its answer as it lands.

| Algorithm | What it minimizes | Span \(s\) |
|-----------|-------------------|-------------|
| oe | misfit of an offset exponential, a curve without inflection points, to \(n\) and \(k\) ([offset exponential](../theory/model.md#offset-exponential)) | ± 20 % |
| tv_dorney | total variation of \(n\) and \(k\) over 0.2 to 2.0 THz ([total variation](../theory/model.md#total-variation)) | ± 40 % |
| tv_goumarre | total variation of \(n\) and \(k\), with \(n\) and \(k\) from Goumarre's non-iterative extraction (infinite echo series, optically thick sample, moderate index), over 0.2 to 2.0 THz | ± 40 % |
| tv_pathbuilder | total variation, with \(n\) and \(k\) from the model with the found echoes | ± 20 % |
| qs_scheller | the Fabry-Pérot peak left in the quasi-space of \(n\), over 0.2 to 2.0 THz within the detected band ([qs_scheller](../theory/model.md#qs-scheller)) | ± 20 % |

oe, tv_pathbuilder and qs_scheller search the seed ± \(s\). For oe and tv_pathbuilder the range
is cut further to the thicknesses the index range allows. tv_dorney and tv_goumarre search
without bounds, the index range only limits where they start, and \(s\) judges where they
ended. A result within 5 % of the edge of its span, \(|d/d_\text{seed} - 1| \ge 0.95\,s\), counts
as failed, and so does one that raised an error or returned no minimum. A search that runs into
its wall has not found a minimum, and its value says nothing about the thickness.

tv_dorney and tv_goumarre always work on 0.2 to 2.0 THz, whatever the detected band. Which method suits which sample is summed up under
[thickness methods](../theory/model.md#thickness-methods).

!!! warning "Open: fixed band for two local algorithms"

    The fringe period is \(c/(2 n_g d)\). Below about 55 µm at \(n_g \approx 1.5\) it exceeds the
    1.8 THz the fixed band spans, so these two see less than one fringe and cannot find a
    minimum. Using the detected band, or a warning when fewer than about two fringe periods
    fit, is open.

**qs_scheller's index \(n\)** only places a ±10 % window around the expected round trip delay
\(2nd/c\). It defaults to \(1 + c\,\Delta t/d_\text{seed}\) from the main pulse delay
\(\Delta t\), which is good to the few percent the window needs. A value typed into the field
replaces it.

Below the tree, each algorithm has a pane that plots the cost of every thickness it tried. A
good run shows a clear minimum with the answer at its bottom. A flat curve, or an answer on the
edge, means that algorithm could not tell thicknesses apart on this sample.

### Median and the thickness used { #thickness-median }

The thickness used is the median of the values returned, over the ticked algorithms and the
quasi-space vote when it is ticked. The median ignores one algorithm caught in a wrong basin,
where a mean would be pulled towards it. With only one value coming in, the box reads "single
value" and passes that number on.

The median guards against one algorithm going astray, and only that. All local algorithms
start from the same seed and rely on the echoes to separate \(n\) from \(d\), so a seed far off,
index bounds that exclude the true index, or a sample without fringe contrast mislead them
together, and the median with them.

The median plot shows each answer as a point, the seed dashed and the median solid. The
[spread of the estimates](checks.md#thickness-spread) compares the thicknesses at hand, and the
result file's header records how the thickness came about in `thickness_method`, for example
"median of oe, tv_dorney, tv_goumarre, seeded by quasi_space".

## 7. Extraction { #extract }

**\(n\) and \(\alpha\) frequency by frequency.**

| Field | Unit | Meaning |
|-------|------|---------|
| lowest index allowed, \(n_\text{min}\) | | Lower bound of the solver. Default 1.3. |
| highest index allowed, \(n_\text{max}\) | | Upper bound of the solver. Default 8.0. |

At each frequency in the band the solver finds the complex index \(\tilde n = n - ik\) whose
model transfer function, with the echoes the echo analysis found, matches the measured one
([frequency by frequency](../theory/model.md#frequency-by-frequency)). The default solver is
[Gauss-Newton](../theory/model.md#gauss-newton).

Each frequency starts from the single-pass approximation without echoes, which lies within the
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

## 8. Save { #save }

**The session as one zip file.**

| Field | Meaning |
|-------|---------|
| folder | Where the zip goes. "change" opens a folder dialog, or type a path. |
| session name | The zip's name. Filled in with the sample file's name, "sample" when there is none. |
| columns | Frequency and \(n\) always, the absorption coefficient \(\alpha\) by default, the extinction coefficient \(k\) on request. |
| frequency grid | Adapted (default) or full. |

The zip holds:

```
<name>.zip
  <name>/raw/              the reference and the sample exactly as they arrived
  <name>/runs/run-001/     results.csv and log.txt
```

`raw/` keeps both files byte for byte. `results.csv` carries every setting in its header,
including the thickness, how it was found, and a fingerprint of both input files (their
sha256 checksum, which changes when a single byte of the file changes), so a run names the
files it came from and the zip holds them. A later save of the same traces into the same zip
adds `run-002` beside the first. A zip holding other traces refuses the save.

The **adapted grid** keeps every \(m\)-th computed frequency, with \(m\) the largest whole number
for which the spacing stays within the resolution \(1/T\) of the trace of length \(T\). The
extraction runs on a denser zero-padded grid, and its points in between are not independent
measurements. The **full grid** writes every computed frequency. Either way the values are
written as computed, nothing is interpolated. \(\alpha\) is the power absorption coefficient,
\(\alpha = 4\pi f k / c\), in 1/cm.

"open folder" shows the saved zip in your file manager.

## References { #references }

[^naftaly2009]: M. Naftaly, R. Dudley, "Methodologies for determining the dynamic ranges and signal-to-noise ratios of terahertz time-domain spectrometers", *Opt. Lett.* **34**(8), 1213 (2009). [doi:10.1364/OL.34.001213](https://doi.org/10.1364/OL.34.001213)
