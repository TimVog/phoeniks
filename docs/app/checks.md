# Checks

The checks help to judge whether the settings make physical sense, and point out settings that
are likely wrong so they can be fixed. Below they are grouped by the step that makes them,
each with its thresholds. Some readings are values without a verdict. They appear in their
step's pane, outside the checks pane, and are marked as such below.

Each check links to the field that most directly moves it. Most checks depend on several inputs
at once, and that field is the first one to try.

## Preprocessing { #checks-preprocess }

### Noise from { #preprocess-noise }

A value, shown in the preprocessing pane.

The frequency \(f_\text{n}\) the noise level is read from, up to the highest frequency the
traces hold, and whether it was entered or is the default. The default is halfway up, and never
below where the spectrum falls to half its peak. The result file records the same value as
`noise_from`.

An \(f_\text{n}\) below where the spectrum falls to half its peak turns the reading into a
warning: the noise level is then read partly from the signal, so it comes out too high and the
usable band too narrow. A script gets the same warning. A narrow spike high up in the spectrum,
such as electrical pickup, does not move this limit, and neither does an absorption line.

### Sampling { #preprocess-sampling }

A value, shown in the preprocessing pane.

The time step \(\delta t\) sets the highest frequency of the spectrum, the Nyquist frequency
\(1/(2\,\delta t)\). Finer time steps allow higher frequencies, but they also mean more points
to process. Resampling onto larger time steps reduces the number of points and makes
processing faster. Larger steps hold only lower frequencies, so before resampling a low-pass
filter has to remove everything they cannot hold, or it would fold back (aliasing) onto the
lower frequencies. This is why the [preprocessing step](steps.md#preprocess) asks for
\(f_\text{n}\), where the noise begins. Above \(f_\text{n}\) the spectrum holds only noise, so
phoeniks removes the frequencies beyond \(2 f_\text{n}\) with a low-pass filter and resamples to
time steps that hold frequencies up to \(2 f_\text{n}\). The signal is not affected. Traces
whose Nyquist frequency lies below \(2 f_\text{n}\) stay as measured. The reading shows the
measured time step and (after resampling) the new time step.

### Common time axis { #preprocess-grid }

A value, shown in the preprocessing pane.

Both traces on one common time axis: its number of points and its span. "already on one common time axis" means both
files were sampled at exactly the same times, so nothing was changed. Otherwise both were
interpolated onto one common time axis with cubic splines, and a trace that does not cover the whole span is filled with
zeros where it has no data.

## Main pulse { #checks-pulse }

### Pulse width { #pulse-width }

A value, shown in the main-pulse pane. The FWHM of the reference pulse, measured as the full width at half
maximum of the autocorrelation of its squared envelope. The sample's width, measured the same
way, stands beside it.

### Sample pulse broadening { #pulse-broadening }

The sample's pulse width divided by the reference's. Two effects broaden the sample pulse:
dispersion, which delays some frequencies more than others, and absorption that grows with
frequency, which narrows the spectrum and so lengthens the pulse. The main pulse range is
built from the reference's width, so on a broadened sample pulse it may end before the pulse's
tail does. The check therefore warns from a ratio of 1.5. The main pulse range can then be
widened in the [main pulse step](steps.md#pulse).

### Echoes { #pulse-echo }

A value, shown in the main-pulse pane: whether the first echo was found, none was found, or the
sample counts as thin, and what the model accounts for in each case. The [main pulse step](steps.md#pulse) explains the
three.

### Range for the first echo { #pulse-clearance }

The time between the end of the main pulse range and the arrival of an echo at the highest index the
echo search allows, \(2 n_\text{max}\,\Delta t / (n_\text{max} - n_0)\) after the main pulse
with \(\Delta t\) the delay between the pulses. Warns when that echo would arrive inside the
main pulse range and the echo search found none: an echo could then be hidden in the main pulse. Look at
the envelope in the [main pulse step](steps.md#pulse) for a shoulder on the sample, narrow the
main pulse range, or lower \(n_\text{max}\) when the material's index is known to be lower.

## Signal and echoes { #checks-signal }

### Echoes found { #echo-count }

How many of the [echoes searched for](steps.md#signal) were found above the noise. Finding
none carries no verdict (a gray mark): thick or strongly absorbing samples and measurements with
a low dynamic range can have echoes too weak to find, and the analysis then continues without
them. Without an echo there is nothing to time, and the window has no echo to place. Widen the
index range, \(n_\text{min}\) and \(n_\text{max}\), if you expect echoes the search window misses.

### Echo resolution { #echo-resolution }

Shown instead of the echo count when the sample is too thin for its echoes to separate from
the main pulse. The analysis detects that echoes are present but cannot place them in time,
and assumes the number of echoes searched for. A thin sample is fine to measure, so this
reading carries no verdict (a gray mark). Everything that depends on echo timing, the
[echo index](#echo-index) and the window suggestion, is weaker on such a sample, and the absorption tends to come out high ([absorption on an unresolved-echo
sample](#alpha-thin)).

### Echo separation { #echo-separation }

The smallest spacing between two detected echoes, in ps and in multiples of the FWHM, the full
width at half maximum of the reference pulse. Below 3 × FWHM it is a warning:
neighboring echoes overlap, and their times and heights become less reliable.

### Index implied by echo timing { #echo-index }

A value, shown in the signal pane.

From the main pulse delay \(\Delta t = (n_g-n_0)\,d/c\) and the first echo's delay
\(\tau = 2 n_g d/c\) after the main pulse, the thickness cancels and leaves

\[
n_g = \frac{n_0\,\tau}{\tau - 2\Delta t} ,
\]

with \(n_0\) the index of the surrounding air ([model](../theory/model.md)). Both delays belong to a pulse, so this is the group index \(n_g\), not the phase index \(n\)
the extraction returns ([phase and group index](../theory/model.md#phase-and-group-index)). The
echo is only searched where the index range puts it, so this index always lies inside
\(n_\text{min}\) to \(n_\text{max}\). Without a resolved echo there is no index, and the
reading says so.

The [extraction step](#extract-bounds) compares this index with the optimizer's bounds.

### Thickness and absorption from the first echo { #echo-estimate }

A value, shown in the signal pane.

The same two delays also give \(d = c\,\Delta t/(n_g - n_0)\). The absorption comes from two
parts, given at the main pulse's spectral peak \(f_p\) (rounded to 0.1 THz).

The echo analysis fits the reference to the sample's main pulse with a Gaussian broadening of
variance \(v\) (see the [signal step](steps.md#signal)). On the field that is a factor
\(e^{-2\pi^2 f^2 v}\) per pass, an absorption growing as \(f^2\):
\(\alpha(f) = 4\pi^2 f^2 v / d\) in power.

The first echo has made one extra round trip and two internal reflections, each with the field
reflection coefficient \(r = (n-n_0)/(n+n_0)\), using the echo index for \(n\). It is compared
with the main pulse broadened by the extra path, variance \(2v\). What it lost beyond \(r^2\)
and that broadening is absorption flat in frequency:

\[
\alpha(f_p) = -\frac{1}{d}\,\ln\!\left(\frac{E_\text{echo}}{r^2\,E_\text{main,2v}}\right)
  + \frac{4\pi^2 f_p^2\, v}{d},
\]

with \(E\) the envelope peaks. Without broadening it is the plain ratio of echo to main pulse.
\(\alpha\) is the power absorption coefficient of the extraction,
\(\alpha = 4\pi f k/c\) ([refractive index and absorption](../theory/model.md#optical-constants)).

A rough estimate, from one echo at one time. On a sample with little absorption and a low
index the first term is dominated by the uncertainty of \(r^2\): \(r\) needs the phase index,
the echo timing gives the group index. The [thickness step](#thickness-spread) compares the
\(d\) from here with the other estimates of \(d\).

## Window and band { #checks-window }

### Main pulse coverage { #window-main-pulse }

The main pulse is taken to extend over the main pulse range set in the
[main pulse step](steps.md#pulse), by default 2 × FWHM either side of its peak. This
check states how far a window edge cuts into that range, in ps. Above 0.25 × FWHM is a warning,
above 1 × FWHM is bad. A clipped main pulse changes what is extracted rather than adding noise to it. Move the
edge named in the reading, \(t_0\) or \(t_1\), outwards.

### Echoes in the window { #window-echoes }

How many of the detected echoes the model includes: those up to the middle of the roll-off,
\(t_1 + t_r/2\), see the [window step](steps.md#window). Echoes the window leaves out entirely
are left out of the model as well. Whether that was intended only the person knows, so the
check then carries a gray dot, no verdict. An echo
inside the roll-off, between \(t_1\) and \(t_1 + t_r\), is a warning: it is only partly in the
data and leaves a ripple in \(n\) and \(\alpha\). Move \(t_1\) past the whole of the last echo
you want, or so far before an echo that the whole roll-off ends before it. With no resolved
echo there is nothing to place, and the reading carries no verdict.

### Range for the roll-off { #window-rolloff }

The window's tapers reach \(t_r\) beyond \(t_0\) and \(t_1\), and the reference's window is the
same shape moved earlier by the main pulse delay. Both have to fit inside the recorded trace.
The reading gives the margin before the start of the trace, for the reference's window, and
after its end. Under 2 ps is a warning, a negative margin is bad, and the window cannot be
applied. Shorten the roll-off \(t_r\), or move the edge away from the end of the trace.

### Usable band { #band-extent }

Checked after the extraction, shown with its results.

The frequency range the extraction covers, detected from where the sample amplitude stands
clear of the noise and the group delay is smooth, and starting no lower than the
[lowest frequency](steps.md#window). Narrower than 0.5 THz is bad: too little is left to read
a dispersion or a thickness from. A very narrow band usually means the sample absorbs most of
the signal, or the window clips the main pulse. The lowest frequency \(f_\text{min}\) is the field that moves
the lower edge.

## Thickness { #checks-thickness }

### Thickness from the spectrum { #thickness-spectrum }

A value, shown in the thickness tree as the quasi-space seed.

The thickness [quasi-space](steps.md#thickness-seed) found when the step opened. When
quasi-space finds no Fabry-Pérot peak, the reading says so with a warning mark. The etalon
fringes were then too weak to stand out, which happens on strongly absorbing samples, on
samples whose index is close to that of the surrounding air, and on thin ones whose fringe period is
wider than the band. The seed then switches to the thickness from the echo timing when the echo
analysis timed an echo. Otherwise enter a thickness, or widen the band with the lowest
frequency.

### Estimates of the thickness { #thickness-spread }

How far apart the thickness estimates at hand sit, relative to the thickness in force: the
echo estimate, quasi-space, and the entered value while it is the seed. From 2 % it is a
warning, from 5 % bad.

A large spread says the estimates disagree. Which one is right takes a closer look: a caliper
and an optical method measure different things, and a rough surface, a wedge or a misplaced
caliper spot all give honest differences. Look at the cost panes of the local algorithms and at
the echo estimate before trusting any single value.

## Extraction { #checks-extract }

### Echo index within the bounds { #extract-bounds }

Checked when the extraction step opens, before anything is fitted.

Whether the [index implied by the echo timing](#echo-index) lies between the optimizer bounds
\(n_\text{min}\) and \(n_\text{max}\). An echo index outside the bounds is bad.

The echo timing gives the group index. Under normal dispersion it lies somewhat above the phase
index the optimizer solves for, so an echo index just above \(n_\text{max}\) does not prove the
bounds wrong. An echo index far outside the bounds does. Bounds that exclude the true index
force the fit into a wrong pair of \(n\) and thickness that can fit the data just as well
([thickness and index](../theory/model.md#thickness-degeneracy)), and that would only show after
the extraction. Widen the bounds to include the echo's index.

### Optimizer converged { #optimize-converged }

The number of frequencies in the band at which the solver did not converge. Those
frequencies are left as gaps in \(n\) and \(\alpha\). The scipy solvers report convergence
themselves, the default [Gauss-Newton solver](../theory/model.md#gauss-newton) counts a
frequency as solved when its error is below \(10^{-10}\). A solution held at a bound is no gap,
it is the value on the bound, see [Index on a bound](#optimize-rail). A single gap already gives
a warning, and when the gaps cover more than 10 % of the band the check turns bad. Gaps cluster
at the band edges, where the signal is weakest, and near frequencies
where the transfer function is distorted, for example by an echo cut by the window.

### Index on a bound { #optimize-rail }

The share of the band where \(n\) sits on \(n_\text{min}\) or \(n_\text{max}\), within 0.001. From
1 % it is a warning, from 10 % bad. At those frequencies the optimizer ran into the edge of the
search range, and the index shown is the bound itself. This often happens at the band edges
where the signal is weak, and then it is acceptable: extracting a little into the noise is
better than cutting the band too narrow. When it happens inside the band, widen the bounds and
check the thickness, because a thickness that is far off pushes \(n\) towards a bound.

### Absorption on an unresolved-echo sample { #alpha-thin }

Shown when the echo analysis found echoes it could not separate from the main pulse, which
marks a thin sample. A thin sample is perfectly fine to measure, so this reading carries no
verdict (a gray mark) and names no field.

The absorption comes from the amplitude of the transfer function. An amplitude error
\(\delta\) that the model does not contain, from scattering, a wedge, the beam displaced by the
sample or a reference that drifted between the two measurements, turns into an absorption error
of about \(2\delta/d\). The same error therefore weighs more the thinner the sample: 1 % of
amplitude is about 2 cm⁻¹ at 100 µm, but only 0.2 cm⁻¹ at 1 mm. Most of these effects lose
signal, so on a thin sample the absorption tends to come out too high[^withayachumnankul2008b]
[^withayachumnankul2014]. The index is affected much less, since it comes from the phase. For a
better absorption measurement, a thicker sample helps
([choosing the sample thickness](../theory/model.md#sample-thickness-choice)).

### Absorption below zero { #alpha-negative }

The share of the band where \(\alpha < 0\). From 5 % it is a warning, from 25 % bad.

On a sample with little absorption, \(\alpha\) is small and the amplitude noise of the
measurement dominates it, so the values scatter above and below zero. That is expected, and a
thin low-loss sample can show a lot of it. To measure such a small absorption more accurately,
use a thicker sample ([choosing the sample thickness](../theory/model.md#sample-thickness-choice)).
When the sample should absorb clearly, negative values mean it transmits more than the model
allows at that index: a wrong thickness, a reference measured under different conditions than
the sample, or a sample that is not a flat slab.

## References { #references }

[^withayachumnankul2008b]: W. Withayachumnankul, B. M. Fischer, D. Abbott, "Material thickness optimization for transmission-mode terahertz time-domain spectroscopy", *Opt. Express* **16**(10), 7382 (2008). [doi:10.1364/OE.16.007382](https://doi.org/10.1364/OE.16.007382)
[^withayachumnankul2014]: W. Withayachumnankul, J. F. O'Hara, W. Cao, I. Al-Naib, W. Zhang, "Limitation in thin-film sensing with transmission-mode terahertz time-domain spectroscopy", *Opt. Express* **22**(1), 972 (2014). [doi:10.1364/OE.22.000972](https://doi.org/10.1364/OE.22.000972)
