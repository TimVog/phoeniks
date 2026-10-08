# The steps

!!! danger "TODO: draft, to be rewritten"

    Written as a first draft so the app's links have a destination. The wording is to be rewritten before publishing.

Each section below belongs to one step in the app's left column. A step runs when you enter
it, and changing one of its fields clears every step after it.

## 1. Load traces { #load }

**One reference and one sample, each a time and an amplitude column.**

Drop a file on its slot, open one, or paste the columns, for example straight from a
spreadsheet. With "one column at a time" you paste the time and the amplitude into two
separate boxes. Every route ends in the same text reader, so a file and its pasted content
give the same trace.

After reading, the slot shows the first rows and which column was taken as time and which as
amplitude. The **time unit** comes from the file's header when it states one. When it does
not, the field pulses until you choose fs, ps, ns or s. The unit is never guessed, because a
wrong factor of a thousand gives a result that looks plausible and is wrong.

A sample file whose header states a thickness fills the entered thickness in the
[thickness step](#thickness) with it.

The two traces keep their own time axes here. Putting them on one grid is the next step.

## 2. Preprocessing { #preprocess }

**Both traces onto one common, equally spaced time grid.**

| Field | Unit | Meaning |
|-------|------|---------|
| highest frequency kept, \(f_\text{max}\) | THz | Data sampled finer than this frequency needs is low-pass filtered and resampled. Default 30 THz. |

A spectrometer's trace usually resolves far more bandwidth than the emitter delivers, so a
coarser grid loses nothing and makes processing in the following steps faster. If your data
reaches less than \(f_\text{max}\), keep the default: the data then stays as measured. Raise
\(f_\text{max}\) when you expect signal above it.

phoeniks reads the noise level from the upper half of the spectrum on the common grid. So
\(f_\text{max}\) should be at least twice the highest frequency with signal. Signal in that
upper half raises the noise level and makes the usable band narrower. Moving \(f_\text{max}\)
close to where the signal ends saves almost no time and spoils this noise estimate.

The pane lists two values, the [sampling](checks.md#preprocess-sampling) and the
[common grid](checks.md#preprocess-grid). The plot shows the amplitude spectra of both traces,
so you can see where the signal ends and the noise floor begins.

## 3. Main pulse { #pulse }

**The pulse the echo search leaves out, and how far it reaches.**

| Field | Unit | Meaning |
|-------|------|---------|
| extent | × FWHM | The sample's main pulse spans its peak ± this many pulse widths. Default 2. |
| lowest index to look for, \(n_\text{min}\) | | Sets the latest time the first echo can arrive. Default 1.3. |
| highest index to look for, \(n_\text{max}\) | | Sets the earliest time the first echo can arrive. Default 8.0. |

The pulse width is the full width at half maximum of the autocorrelation
of the reference's squared envelope. The reference carries no echoes, so its pulse is the
clean one. The pane lists it next to the sample's width, measured the same way. The sample's
main pulse is placed at the sample's peak, and the echo analysis leaves the extent around it
out when it fits the reference to the sample and when it searches for echoes. The same factor
decides when echoes count as too close to the main pulse to be resolved.

The plot has two panes on a time axis that starts at the sample's peak. The top one shows the
sample with the extent shaded and the reference laid over it, moved by the cross-correlation
delay. The bottom one shows the Hilbert envelopes \(|E(t)|\) of both, the magnitude of the
analytic signal, on a log scale, where a tail reaching past the extent stands out. The shading
follows the slider as you move it, and the view stays where it is.

Dispersion and absorption broaden the sample's pulse. When its tail reaches past the extent,
the echo search starts inside it and can take the tail for an echo. Then widen the extent.
An extent wider than needed covers an early echo instead, which matters for thin or
high-index samples whose first echo follows the main pulse closely.

A slab of index \(n\) delays the main pulse by \(\Delta t\) against the reference, and its
first echo arrives \(2n\,\Delta t/(n-1)\) after the main pulse. The dashed band in the plot is
that arrival time for every index between \(n_\text{min}\) and \(n_\text{max}\): the high index
sets its start, the low one its end. A narrow index range around what you expect for the
material narrows the band and keeps the echo search from picking up a spurious peak. A found
echo is marked with a solid line.

The pane states what the echo analysis made of the echoes with this extent:

- **Thin sample.** The first echo would arrive inside the main pulse, so the echoes cannot be
  told apart from it in time. The model then accounts for 5 echoes. The model adds echoes path
  by path, so it needs a finite number, and 5 covers the common cases: without absorption, all
  echoes after the fifth together carry well below 0.01 % of the transmitted pulse at
  \(n = 1.5\), about 0.1 % at \(n = 3.4\) and about 1 % at \(n = 5\). Absorption makes these
  smaller.
- **Found the first echo.** The model accounts for the echoes found.
- **No echo found.** The model does not account for any echoes. With strong absorption or a low
  dynamic range this is the right answer. When the dashed band reaches into the extent, an
  echo can also hide in the main pulse: look at the envelope for a shoulder on the sample that
  the reference does not have.

The checks for this step are [sample pulse broadening](checks.md#pulse-broadening) and
[room for the first echo](checks.md#pulse-clearance), and the pane lists the
[pulse width](checks.md#pulse-width) and the [echoes](checks.md#pulse-echo).

## 4. Signal and echoes { #signal }

**Where the sample's internal reflections sit in time.**

A slab of index \(n\) and thickness \(d\) delays the main pulse by
\(\Delta t = (n-1)\,d/c\) against the reference, and each round trip inside it adds
\(2nd/c\). The echo analysis fits a copy of the reference to the sample's main pulse, shifted,
scaled and broadened by a Gaussian (the sample's absorption smooths the pulse), subtracts it
from the whole sample trace and searches the residual for those echoes.

| Field | Unit | Meaning |
|-------|------|---------|
| reflections searched, \(N\) | | How many echoes are looked for. Default 5. |

The search window follows from the main pulse delay and the index range set in the
[main pulse step](#pulse).

The plot has three panes: the residual on a log scale with the detected echoes numbered, the
sample, and the reference shifted onto the sample by cross-correlation. The pane lists the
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

Echoes inside the window are part of the model in the extraction. An echo cut off by the
window while the model still expects it puts ripples into \(n\) and \(\alpha\).

After windowing, both traces are Fourier transformed and the usable band is detected: the
range where the sample amplitude stands at least three times above the noise floor and the
group delay of \(H\) is smooth. The noise floor is the largest reference amplitude in the upper
half of the computed spectrum, from half the grid's highest frequency up to it. That highest
frequency is the \(f_\text{max}\) of the [preprocessing step](#preprocess), or the trace's own
Nyquist frequency when it is sampled more coarsely. How far the signal stands above that floor
is the spectrometer's dynamic range[^naftaly2009]. \(f_0\) raises the band's lower edge when
the detection starts below it.

!!! note "Keep \(f_\text{max}\) at least twice the highest frequency with signal"

    The upper half of the spectrum holds only noise as long as the grid oversamples the signal
    by a factor of two. With the default 30 THz that holds for photoconductive antennas and
    ZnTe or GaP. A source with signal beyond 15 THz needs a higher \(f_\text{max}\), and a
    lowered one needs care: at 5 THz for a source reaching 4 THz, the noise band from 2.5 to
    5 THz contains signal, the floor comes out too high and the band too narrow.

At the lowest frequencies the wavelength is comparable to the beam and the sample, and the
transfer function there is rarely trustworthy.

The checks for this step are [main pulse inside the window](checks.md#window-main-pulse),
[echoes inside the window](checks.md#window-echoes) and
[room for the roll-off](checks.md#window-rolloff).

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

#### The gates { #quasi-space-gates }

Quasi-space takes the strongest peak of its spectrum as the Fabry-Pérot period, and accepts it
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

Each local algorithm searches near the seed for the thickness at which the extracted optical
constants look most physical. They run in parallel when you press "compute thickness", and
each box shows its answer as it lands.

| Algorithm | What it minimizes | Range \(R\) |
|-----------|-------------------|-------------|
| oe | misfit of an offset exponential, a curve without inflection points, to \(n\) and \(k\) ([offset exponential](../theory/model.md#offset-exponential)) | ± 20 % |
| tv_dorney | total variation of \(n\) and \(k\) over 0.2 to 2.0 THz ([total variation](../theory/model.md#total-variation)) | ± 40 % |
| tv_goumarre | total variation of \(n\) and \(k\), with \(n\) and \(k\) from Goumarre's non-iterative extraction (infinite echo series, optically thick sample, moderate index), over 0.2 to 2.0 THz | ± 40 % |
| tv_pathbuilder | total variation, with \(n\) and \(k\) from the model with every echo in the window | ± 20 % |
| qs_scheller | the Fabry-Pérot peak left in the quasi-space of \(n\), over 0.2 to 2.0 THz ([qs_scheller](../theory/model.md#qs-scheller)) | ± 20 % |

oe, tv_pathbuilder and qs_scheller search the seed ± \(R\). tv_dorney and tv_goumarre are
bounded by the index range instead, and \(R\) only judges where they ended. A result within
5 % of the edge of its range, \(|d/d_\text{seed} - 1| \ge 0.95\,R\), counts as failed, and so
does one that raised or returned no minimum. A search that runs into its wall has not found a
minimum, and its value says nothing about the thickness.

tv_dorney, tv_goumarre and qs_scheller always work on 0.2 to 2.0 THz, whatever the detected
band. Which method suits which sample is summed up under
[thickness methods](../theory/model.md#thickness-methods).

!!! warning "Open: fixed band for three local algorithms"

    The fringe period is \(c/(2 n_g d)\). Below about 55 µm at \(n_g \approx 1.5\) it exceeds the
    1.8 THz the fixed band spans, so these three see less than one fringe and cannot find a
    minimum. Using the detected band, or a warning when fewer than about two fringe periods
    fit, is open.

**qs_scheller's index \(n\)** only places a ±10 % window around the expected round trip delay
\(2nd/c\). It defaults to \(1 + c\,\Delta t/d_\text{seed}\) from the main pulse delay
\(\Delta t\), which is good to the few percent the window needs. A value typed into the field
replaces it.

Below the tree, each algorithm has a pane with every thickness it tried against its cost,
joined from left to right, its answer marked. A clear minimum with the answer at its bottom is
what a good run looks like. A flat curve, or an answer on the edge, means that algorithm could
not tell thicknesses apart on this sample.

### Median and the thickness used { #thickness-median }

The thickness used is the median of the values returned, over the ticked algorithms and the
quasi-space vote when it is ticked. The median ignores one algorithm caught in a wrong basin,
where a mean would be pulled towards it. With one value it is that value ("single value").

The median guards against one algorithm going astray, and only that. All local algorithms
start from the same seed and read the same Fabry-Pérot fringes, so a seed far off, index
bounds that exclude the true index, or a sample without fringe contrast mislead them together,
and the median with them.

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
model transfer function, with every echo inside the window, matches the measured one
([frequency by frequency](../theory/model.md#frequency-by-frequency)). The default solver is
[Gauss-Newton](../theory/model.md#gauss-newton), which needs about two iterations per
frequency.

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
| session name | The zip's name. Default "sample". |
| columns | Frequency and \(n\) always, the absorption coefficient \(\alpha\) by default, the extinction coefficient \(k\) on request. |
| frequency grid | Adapted (default) or full. |

The zip holds:

```
<name>.zip
  <name>/raw/              the reference and the sample exactly as they arrived
  <name>/runs/run-001/     results.csv and log.txt
```

`raw/` keeps both files byte for byte. `results.csv` carries every setting in its header,
including the thickness, how it was found, and the sha256 of both inputs, so a run names the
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
