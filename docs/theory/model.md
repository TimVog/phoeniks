# The model behind the numbers

This page collects the physics phoeniks uses, one short section per idea, so that a link from
the GUI lands on the part you asked about. Each section stands on its own.

## Sign convention { #sign-convention }

A field oscillates as \(e^{+i\omega t}\). With this choice a wave travelling a distance \(z\)
through a material picks up the factor \(e^{-i\tilde{n}\omega z/c}\), and the complex refractive
index is written

\[
\tilde{n} = n - i k ,
\]

with \(n\) the refractive index and \(k\) the extinction coefficient. Absorption makes \(k\)
positive, so the field decays as \(e^{-k\omega z/c}\). This is the engineering convention. Papers
written with \(e^{-i\omega t}\) use \(\tilde{n} = n + ik\) for the same material, and their phase
has the opposite sign.

## Phase index and group index { #phase-and-group-index }

Two different indices appear in THz-TDS, and phoeniks reports both in different places.

- The **phase index** \(n(\omega)\) sets the phase a single frequency accumulates. It is what the
  frequency-by-frequency extraction returns.
- The **group index** \(n_g = n + \omega\,\mathrm{d}n/\mathrm{d}\omega\) sets how fast a pulse
  envelope travels. Every delay read from the time trace is a group delay: the delay of the main
  pulse against the reference, the spacing of the echoes, and the fringe period in the spectrum.

With normal dispersion \(n_g > n\). For a material with little dispersion over the band the two
are close, and the difference matters mainly when an index from the echo timing is compared
with the extracted \(n\), or with bounds set on \(n\).

## Transfer function { #transfer-function }

THz-TDS measures two traces, a reference \(E_\text{ref}(t)\) through air and a sample
\(E_\text{sam}(t)\) through the sample. After windowing, a Fourier transform of each trace gives
its spectrum, \(S_\text{ref}(\omega)\) and \(S_\text{sam}(\omega)\), and their ratio is the
measured transfer function

\[
H_\text{meas}(\omega) = \frac{S_\text{sam}(\omega)}{S_\text{ref}(\omega)} .
\]

The model writes the same ratio for a sample of thickness \(d\) in an ambient medium of index
\(n_0\), the medium that surrounds the layers and fills the rest of the beam path.
phoeniks takes \(n_0 = 1.00027\), the index of dry air at 18 °C and 1013.25 hPa
[^thayer1974]. Dry air is nonpolar, so its index is the same at radio, THz and optical
frequencies. Nitrogen at laboratory conditions lies within \(1\cdot10^{-5}\) of it
[^essenfroome1951] [^bradleygebbie1971]. In Python, `AmbientConfig` sets another value, for
example 1 for vacuum. Every formula below uses the same \(n_0\).
At an interface from medium \(a\) to medium \(b\) the field is transmitted and reflected with the
Fresnel coefficients at normal incidence,

\[
t_{ab} = \frac{2\tilde{n}_a}{\tilde{n}_a + \tilde{n}_b}, \qquad
r_{ab} = \frac{\tilde{n}_a - \tilde{n}_b}{\tilde{n}_a + \tilde{n}_b},
\]

and crossing a layer of thickness \(d\) multiplies it by the propagation factor

\[
P(\omega) = \exp\!\left(-i\,\tilde{n}\,\frac{\omega d}{c}\right).
\]

The direct path through a single slab is \(t_{01}\,P\,t_{10}\). The reference crossed the same
distance in the ambient medium, so the model is divided by \(\exp(-i n_0 \omega d / c)\):

\[
H_\text{model}(\omega) = t_{01}\, t_{10}\,
\exp\!\left(-i(\tilde{n} - n_0)\frac{\omega d}{c}\right) \, \mathrm{FP}(\omega) .
\]

For a stack of several layers phoeniks builds the same expression as a sum over ray paths, one
product of \(t\), \(r\) and \(P\) per path, see
[PathBuilder: modeling the transfer function](path-enumeration.md).

## Fabry-Pérot echoes { #fabry-perot }

Part of the pulse is reflected twice inside the slab and leaves it one round trip later. Each
round trip adds the factor \(r_{10}^2 P^2\), so the echoes form a geometric series

\[
\mathrm{FP}(\omega) = \sum_{m=0}^{M} \left( r_{10}^2\, P^2 \right)^m ,
\]

which tends to \(1/(1 - r_{10}^2 P^2)\) for \(M \to \infty\). For a single slab phoeniks keeps
the number of echoes the echo analysis found in the trace, or the number of reflections searched
when the echoes overlap the main pulse, so \(M\) is finite and follows the measurement.

In the time domain each echo arrives a round trip \(2 n_g d / c\) after the one before it. In the
spectrum the echoes interfere and make \(|H|\) and the phase of \(H\) oscillate with the fringe
period, the free spectral range

\[
\mathrm{FSR} = \frac{c}{2 n_g d} .
\]

These oscillations are what every thickness method described below measures, and three different
things limit them:

- **The index** sets the strength of an echo. Each one is weaker than the one before by
  \(r_{10}^2 = \left((n-n_0)/(n+n_0)\right)^2\) in field, so a low index gives weak fringes at any
  thickness.
- **Absorption** over the round trip \(2d\) damps each echo further. A thick, absorbing sample
  loses its echoes entirely.
- **Thinness** costs fringe periods, not echo strength. A thin sample has the strongest echoes,
  since the least is absorbed, but its fringe period grows as \(1/d\) until only one or none fits
  in the measured band.

![|H| of a lossless slab at two thicknesses](../assets/figures/thickness_fringes.svg#only-light)
![|H| of a lossless slab at two thicknesses](../assets/figures/thickness_fringes_dark.svg#only-dark)

## Refractive index and absorption { #optical-constants }

phoeniks reports, at each frequency \(f = \omega / 2\pi\):

- \(n\), the refractive index, the real part of \(\tilde{n}\),
- \(k\), the extinction coefficient, minus the imaginary part of \(\tilde{n}\),
- \(\alpha\), the power absorption coefficient,

\[
\alpha = \frac{4\pi f k}{c} = \frac{2\omega k}{c} .
\]

The field decays as \(e^{-\alpha z / 2}\) and the power as \(e^{-\alpha z}\). The result file
gives \(\alpha\) in \(\mathrm{cm}^{-1}\) and states this definition in its header.

## Frequency by frequency { #frequency-by-frequency }

With the thickness fixed, \(n\) and \(k\) are fitted at each frequency separately, so no shape
of \(n(f)\) is assumed. The cost at one frequency compares the logarithm of the amplitude and the
phase of model and measurement, as introduced by Duvillaret et al. [^duvillaret1996]:

\[
E(n, k) = \Delta\rho^2 + \Delta\varphi^2, \qquad
\Delta\rho = \ln|H_\text{model}| - \ln|H_\text{meas}|, \quad
\Delta\varphi = \arg H_\text{model} - \arg H_\text{meas},
\]

with the phase difference wrapped into \([-\pi, \pi]\). \(n\) and \(k\) are kept inside their
bounds. The solver is described in [the next section](#gauss-newton).

**Start values.** The first guess comes from the single-pass approximation without echoes. The
index follows from the phase as in Duvillaret et al. (Eq. 11 [^duvillaret1996]), the extinction
coefficient from the amplitude with the Fresnel losses of both faces as in Withayachumnankul et
al. (Eq. 9 [^withayachumnankul2005]):

\[
n \approx n_0 - \frac{c}{\omega d}\,\varphi(\omega), \qquad
k \approx \frac{c}{\omega d}\,
\ln\!\left( \frac{4 n_0 n}{|H|\,(n_0 + n)^2} \right),
\]

with \(\varphi\) the unwrapped phase of \(H_\text{meas}\). Every frequency starts from this
approximation, so no frequency depends on another. The approximation leaves out only the echoes,
which add a ripple at the Fabry-Pérot period of size about \(r^2\,c/(\omega d)\) in \(n\), with
\(r = (n-n_0)/(n+n_0)\) the amplitude reflection coefficient of a face. That is about 0.003 for a
1.5 mm polymer and 0.05 for 0.5 mm sapphire at 0.5 THz, well inside the region from which the
solver reaches the root. Only for a thin sample of high index does the ripple grow to the size
of \(n\) itself.

**Frequencies without a result.** A frequency where the solver does not converge is left as
NaN, and the log counts them with the cause. A scipy optimizer reports this itself. The
Gauss-Newton solver counts a frequency as solved when \(E < 10^{-10}\), see below. A value at
the start point of a failed fit would look like a result and is no result.

## The solver: Gauss-Newton on one complex equation { #gauss-newton }

The default solver in phoeniks is a damped Gauss-Newton iteration. TNC, Nelder-Mead and
L-BFGS-B from scipy remain available as alternatives.

**The idea.** The transfer function depends on \(n\) and \(k\) only through the single complex
number \(\tilde{n} = n - ik\): the Fresnel coefficients are rational in \(\tilde{n}\) and the
propagation is an exponential of it. So \(H\) is an analytic function of one complex variable,
and its derivative \(H'(\tilde{n})\) gives both real derivatives at once,

\[
\frac{\partial H}{\partial n} = H'(\tilde{n}), \qquad
\frac{\partial H}{\partial k} = -i\,H'(\tilde{n}) .
\]

phoeniks builds the transfer function symbolically, so \(H'\) is the exact derivative of the
same expression, with no finite differences.

The cost has the same structure. The complex logarithm \(L = \ln H = \ln|H| + i\arg H\) holds
exactly the two parts the cost compares, so the two residuals are the real and imaginary part of
one complex number and the cost is its squared modulus,

\[
E = \left| L(\tilde{n}) - L_\text{meas} \right|^2 = \Delta\rho^2 + \Delta\varphi^2 .
\]

Two real residuals and two real unknowns form a square system, so the minimum of \(E\) is zero
and fitting \(n\) and \(k\) is a root search for one complex equation, \(L(\tilde{n}) =
L_\text{meas}\). Noise moves the position of the root, it leaves no residual. Newton's method on
that equation reads

\[
\tilde{n}_{j+1} = \tilde{n}_j - \frac{L(\tilde{n}_j) - L_\text{meas}}{L'(\tilde{n}_j)},
\qquad L' = \frac{H'}{H},
\]

and updates \(n\) and \(k\) together, as the real and imaginary part of \(\tilde{n}\). Near the
root the error of a Newton step squares, so a few iterations suffice from the analytic start
value.

**The same step as a least-squares problem.** Write the residual as a vector
\(\mathbf{r} = (\Delta\rho, \Delta\varphi)\) and the unknowns as \((n, k)\). With
\(L' = a + ib\), the Jacobian of the residual is

\[
J = \begin{pmatrix}
\partial \Delta\rho / \partial n & \partial \Delta\rho / \partial k \\
\partial \Delta\varphi / \partial n & \partial \Delta\varphi / \partial k
\end{pmatrix}
= \begin{pmatrix} a & b \\ b & -a \end{pmatrix},
\]

where the second column follows from \(\partial/\partial k = -i\,\partial/\partial n\). Its normal
matrix is a multiple of the identity,

\[
J^\mathsf{T} J = (a^2 + b^2)\, \mathbb{1} = |L'|^2\, \mathbb{1},
\]

so the Gauss-Newton step

\[
\Delta\mathbf{x} = -\left(J^\mathsf{T}J\right)^{-1} J^\mathsf{T}\mathbf{r}
\]

needs no matrix inversion and equals the complex division above. Multiplying by a complex number is a
rotation and a scaling, which is why the two-parameter problem collapses this way.

**Damping.** Far from the root a full Newton step can overshoot. A Levenberg-Marquardt safeguard
[^levenberg1944] [^marquardt1963] adds \(\lambda\,\mathrm{diag}(J^\mathsf{T}J)\) to the normal
matrix, which here only shortens the step by the factor \(1/(1+\lambda)\). \(\lambda\) starts
small, is halved after a step that lowered \(E\) and raised after one that did not. The iteration
stops when \(E < 10^{-12}\), and the result is kept inside the bounds on \(n\) and \(k\).

**Converged or not.** Because the minimum of \(E\) is zero, the remaining error says whether the
root was found. A frequency counts as solved when \(E < 10^{-10}\), a phase residual of about
\(10^{-5}\) rad, far below the phase noise of a measurement. On the COC example the solved
frequencies end at \(E \le 10^{-12}\), while frequencies whose root lies outside the bounds stay
at \(10^{-8}\) and above, so the threshold sits in a wide gap. A solution held at a bound is
returned as the value on the bound, as scipy's bounded minimizers do, and the log counts them.
A very transparent sample meets this at \(k = 0\) when \(k\) is bounded there: noise moves the
root to a slightly negative \(k\). Any other frequency that ends above the threshold is left as
NaN, with the cause in the log: the damping cap, the iteration limit (60 steps) or a vanishing
derivative. A solved frequency is solved for the thickness given. A wrong
thickness has its own root, so this test does not judge the thickness.

**When it applies.** The shortcut needs two things. First, the cost must be the log-amplitude
and phase residual above: the complex logarithm turns these two residuals into one analytic
function. Second, there must be exactly one unknown complex index per frequency. A single slab
meets both, and so does a stack with only one unknown layer. A stack with several unknown layers
has one complex index per layer, but the measurement still gives only one amplitude and one
phase per frequency, so the problem is underdetermined.

The analytic derivative of the transfer function was used before by Krüger et al. for a root
search based on the argument principle and for propagating measurement uncertainty
[^kruger2011]. phoeniks uses it as the per-frequency solver itself.

## Ambiguity of the absolute phase { #phase-ambiguity }

The measured phase is known only up to multiples of \(2\pi\), and the extraction needs the
absolute phase. Choosing the multiple, the branch of \(\ln(H)\), is the same operation as
unwrapping the phase from low frequencies upwards. A branch error of \(2\pi\) shifts the
extracted index by

\[
\delta n = \frac{2\pi c}{\omega d} = \frac{c}{f d},
\]

which grows towards low frequencies and is large for thin samples. The unwrapping therefore
needs a reliable start at the low end of the band, where the signal is weakest. A wrong branch
shows as an index that bends away towards low frequencies, as Jepsen describes in his tutorial
on phase retrieval [^jepsen2019]. phoeniks unwraps the measured phase for the start values, and
the solver keeps each frequency on the branch its start value sets. Krüger et al. discuss this
ambiguity and its consequences in detail [^kruger2011].

## Thickness and index trade off { #thickness-degeneracy }

The phase of \(H\) is dominated by the single-pass delay,

\[
\varphi(\omega) \approx -(n - n_0)\frac{\omega d}{c} ,
\]

so the phase fixes the product \((n - n_0)\,d\) much better than either factor. A thickness that is
off by \(\delta d\) is compensated by an index off by

\[
\delta n \approx -(n - n_0)\,\frac{\delta d}{d},
\]

and the fit at every frequency still looks good.

The time trace holds two independent observables:

- the delay of the main pulse against the reference, \(\Delta t = (n_g - n_0)\, d / c\),
- the round trip of an echo, \(\tau = 2\, n_g d / c\).

They are linearly independent in \(n_g\) and \(d\), so together they fix both. In the spectrum the
same information sits in the Fabry-Pérot fringes. With a wrong \(d\) the model puts the fringes
at the wrong place, and the extracted \(n(f)\) and \(k(f)\) inherit an oscillation at the fringe
period whose amplitude grows with \(|\delta d / d|\). The right thickness is the one that leaves
the smoothest material. This is the idea of Duvillaret et al. [^duvillaret1999], and every
thickness method below uses it in some form. Each needs Fabry-Pérot contrast in the data.

A bound on \(n\) that excludes the true index pushes the solution into the wrong pair of
\(n\) and \(d\). Bounds that are too narrow are a common cause of a wrong thickness.

## Thickness methods at a glance { #thickness-methods }

All thickness methods in phoeniks read the Fabry-Pérot fringes, following the joint
determination of index and thickness by Duvillaret et al. [^duvillaret1999]. They differ in
whether they need a starting value and in what they assume about the material. Mukherjee et al.
review the numerical methods for thickness determination [^mukherjee2021].

| Method | Starting value | Needs | Breaks down when |
|------|-----|--------|----------|
| quasi-space | none | fringe contrast, one or better two fringe periods in the band | the fringe period varies strongly across the band |
| oe (offset exponential) | yes, within its search range | monotonic \(n\) and \(k\) without inflection points | an absorption band in or near the band |
| tv_dorney, tv_goumarre, tv_pathbuilder | yes | smooth \(n\) and \(k\) | sharp spectral features in the material |
| qs_scheller | yes, within its search range | at least one fringe period in the band | too few fringe periods |

None of them works without fringes, on a thick absorbing sample or on a sample whose index matches
that of the ambient medium. The entered thickness is then the only source.

**Thinnest and thickest sample.** At least one fringe period has to fit into the usable band
\(B\) (Scheller, Jansen and Koch [^scheller2009]),

\[
d \gtrsim \frac{c}{2 n_g B} .
\]

At the other end the first echo has to arrive inside the recorded trace. With \(T\) the time
recorded after the main pulse,

\[
d \lesssim \frac{c\, T}{2 n_g} ,
\]

and absorption over the round trip has to leave the echo above the noise.

## Quasi-space { #quasi-space }

Quasi-space finds the thickness without a starting value. The echoes make \(|H(f)|\) oscillate
with the fringe period. After removing the slowly varying baseline of \(|H|\) with a band-pass
filter, a Fourier transform over frequency turns that oscillation into a peak at the quasi-time

\[
\tau_\text{FP} = \frac{1}{\mathrm{FSR}} = \frac{2 n_g d}{c} .
\]

The position of that peak gives the optical thickness \(n_g d\) (Scheller [^scheller2014], Sanjuan
et al. [^sanjuan2014]). The
peak is searched only where the bounds on the index allow it. The pulse delay
\(\Delta t = (n_g - n_0) d / c\) between reference and sample, measured by cross-correlation, gives
the window

\[
\frac{2 n_\max \Delta t}{n_\max - n_0} \le \tau_\text{FP} \le \frac{2 n_\min \Delta t}{n_\min - n_0} .
\]

A peak is accepted only if it stands clearly above every competing peak in that window and
away from its edges. The thickness then follows in closed form from the peak and the delay,

\[
d = \frac{1}{n_0}\left(\frac{c\,\tau_\text{FP}}{2} - c\,\Delta t\right) ,
\]

because \(c\tau_\text{FP}/2 = n_g d\) and \(c\Delta t = (n_g - n_0) d\). Both observables are group
quantities, so the group index cancels exactly and no index has to be assumed. That the main
pulse delay and the echo delay are independent in index and thickness was stated by Scheller and
Koch [^schellerkoch2009], who resolved them with a seeded fit of the time-domain waveform, and the subtraction of the two delays to get the thickness independently
of the material parameters goes back to Huang et al. [^huang2004], who used a temporally resolved
echo. Quasi-space reads both delays from positions, a peak in quasi-space and a cross-correlation
maximum, so it needs neither a resolved echo nor phase unwrapping. The combination of the
quasi-space peak with the main pulse delay in closed form is the contribution of phoeniks
(T. Vogel et al., in preparation): it
gives \(d\) and \(n_g\) without a starting value, without extracting \(n\) or \(\alpha\), and
without an echo resolved in time.

**Limitation.** Quasi-space condenses the whole band, with all the fringe periods it holds,
into the position of a single peak. In a dispersive material the fringe period changes across the band. The peak then
broadens, its position is a band average, and \(d\) is biased by how far that average differs
from the group index the pulse delay sees.

## Total variation { #total-variation }

The total variation methods search the thickness that makes the extracted material smoothest
(Dorney et al. [^dorney2001]). At each trial thickness they extract \(n(f)\) and \(k(f)\) and sum
the steps between neighboring frequencies, over both \(n\) and \(k\),

\[
\mathrm{TV}(d) = \sum_j \left( |n_{j+1} - n_j| + |k_{j+1} - k_j| \right) .
\]

A wrong thickness adds the Fabry-Pérot oscillation to \(n\) and \(k\) and raises
\(\mathrm{TV}\). The minimum over \(d\) is the thickness. phoeniks has three variants, all local
searches from a starting value, which differ in how \(n\) and \(k\) are extracted at each trial:

- **tv_dorney** follows Dorney et al., a downhill fit of \(n\) and \(k\) per frequency with the
  number of echoes measured in the trace. Dorney et al. bracket the thickness from the pulse delay
  and wide index bounds, a search that can also end without a result. phoeniks starts it from a
  seed and searches locally around it.
- **tv_goumarre** keeps the total variation of Dorney et al. unchanged and extracts \(n\) and
  \(k\) with the non-iterative scheme of Goumarre et al. [^goumarre2024]: the attenuation is
  written as a function of \(n\), and a single-variable root solve matches the unwrapped phase.
  Their model is the infinite echo series with real Fresnel coefficients, which assumes an
  optically thick sample with temporally separated reflections and a moderate index. Only with
  the closed form of this series can \(n\) be separated from \(\alpha\). A windowed trace
  holds a finite number of echoes, so tv_goumarre is best used on samples whose echo train fades
  within the window: thin samples with low absorption and an index that is not too low, whose
  echoes are strong and close together. On thick, low-loss samples the window holds only a few
  of their echoes, and the total variation can have its lowest minimum at a wrong thickness.
- **tv_pathbuilder** uses the full Fabry-Pérot transfer function and the same per-frequency fit as
  the final extraction. Pupeza et al. combined the total variation of Dorney et al. with this
  kind of fit, a per-frequency search on the full echo model [^pupeza2007].

## Offset exponential { #offset-exponential }

The offset exponential method of Chen and Pickwell-MacPherson [^chen2019] assumes that \(n\) and
\(k\) are monotonic and free of inflection points within the band. A wrong thickness adds the
fringe oscillation and with it inflection points. At each trial thickness the method fits

\[
y(\omega) = a\, e^{b\omega} + c_0
\]

to \(n\) and to \(k\) separately, and sums the root mean square errors of the two fits. The
function has no inflection point, so the error measures how much oscillation the trial thickness
left behind, and the thickness with the smallest error wins.

![n of a COC sample at a wrong and at the right thickness, each with its offset-exponential fit](../assets/figures/oe_fit.svg#only-light)
![n of a COC sample at a wrong and at the right thickness, each with its offset-exponential fit](../assets/figures/oe_fit_dark.svg#only-dark) For a material whose \(n\) or \(k\)
is not monotonic, Chen and Pickwell-MacPherson add a linear term,
\(y = a\,e^{b\omega} + c_0\,\omega + c_1\).

An absorption band inside the measured range breaks the assumption for \(k\), and the
dispersion of \(n\) near such a band breaks it for \(n\) as well, also when the band itself lies
just outside the measured range.

## qs_scheller { #qs-scheller }

This method of Scheller, Jansen and Koch [^scheller2009] combines quasi-space with a trial
thickness. At each trial \(d\) it extracts \(n(f)\), removes a linear trend and transforms the rest
into quasi-space. A wrong thickness leaves a residual Fabry-Pérot oscillation in \(n(f)\), which
shows up as a peak near

\[
\tau_\text{FP} = \frac{2\, n_\text{guess}\, d}{c} .
\]

The amplitude of that peak, read within \(\pm 10\,\%\) of \(\tau_\text{FP}\), is the cost, and
the right thickness minimizes it. \(n_\text{guess}\) only places this window, and the pulse delay
provides it without any literature value:

\[
n_\text{guess} = n_0 + \frac{c\,\Delta t}{d_\text{seed}} .
\]

This is a group index, which is the right one: the residual oscillation repeats with the fringe
period, so its peak sits at \(2 n_g d / c\). A literature value would be a phase index.

The refractive index is the default observable because it is less sensitive to amplitude
fluctuations than \(k\) or \(\alpha\), as the uncertainty analysis of Withayachumnankul et al.
shows [^withayachumnankul2008a]. A minimum on the edge of the search range counts as no result.

## Median { #median }

Several thickness methods run from one seed, and each returns a value or none. The thickness used
is the median of the returned values.

The methods fail in a particular way. A method either finds the right minimum, close to the
others, or it lands in a wrong basin, far away. A mean is pulled by every wrong basin in proportion
to how far off it is. The median follows the majority and ignores a single outlier entirely. A
minimum or a maximum would select exactly the outlier.

The median protects against one method falling into a wrong basin. It does not protect against a
failure the methods share: they start from the same seed, use the same bounds on the index and
read the same Fabry-Pérot fringes. A bad seed, bounds that exclude the true index, or a sample
without fringe contrast mislead all of them together, and their agreement then means little.

With one value the median is that value. With none, the thickness step has no result and the
extraction waits for a thickness.

## Choosing the sample thickness { #sample-thickness-choice }

If you can choose the thickness, choose it for the absorption you want to measure. The
uncertainty of \(\alpha\) is smallest near

\[
d_\text{opt} = \frac{2}{\alpha}
\]

(Withayachumnankul, Fischer and Abbott [^withayachumnankul2008b]). A thinner sample absorbs
little, so \(\alpha d\) is small and any amplitude error, a drift of the reference, scattering or
a slightly displaced beam, is divided by a small \(d\) and attributed to absorption. These losses
are mostly one-signed, so a thin sample tends to overestimate \(\alpha\). Withayachumnankul et
al. discuss this limit for thin films [^withayachumnankul2014]. A thicker sample absorbs the
signal into the noise and reaches the ceiling of the next section.

## The absorption ceiling { #absorption-ceiling }

The largest absorption a measurement can show is set by its dynamic range, the ratio of the
reference spectrum to the noise floor at each frequency (Naftaly and Dudley [^naftaly2009]). Once
the sample attenuates the signal down to the noise floor, the extracted absorption stops rising.
For a slab in transmission the ceiling is (Jepsen and Fischer [^jepsen2005])

\[
\alpha_\text{max} \approx \frac{2}{d}\,
\ln\!\left( \mathrm{DR}\,\frac{4n}{(n+1)^2} \right) ,
\]

with \(\mathrm{DR}\) the dynamic range at that frequency. Above it the extracted \(\alpha\)
plateaus at the noise floor and is a lower bound, not a measurement. This is the most common
misreading of the high-frequency absorption of a thick or strongly absorbing sample.

## References { #references }

[^thayer1974]: G. D. Thayer, "An improved equation for the radio refractive index of air", *Radio Sci.* **9**(10), 803-807 (1974). [doi:10.1029/RS009i010p00803](https://doi.org/10.1029/RS009i010p00803)
[^essenfroome1951]: L. Essen, K. D. Froome, "The refractive indices and dielectric constants of air and its principal constituents at 24,000 Mc/s", *Proc. Phys. Soc. B* **64**(10), 862-875 (1951). [doi:10.1088/0370-1301/64/10/303](https://doi.org/10.1088/0370-1301/64/10/303)
[^bradleygebbie1971]: C. C. Bradley, H. A. Gebbie, "Refractive index of nitrogen, water vapor, and their mixtures at submillimeter wavelengths", *Appl. Opt.* **10**(4), 755-758 (1971). [doi:10.1364/AO.10.000755](https://doi.org/10.1364/AO.10.000755)
[^duvillaret1996]: L. Duvillaret, F. Garet, J.-L. Coutaz, "A reliable method for extraction of material parameters in terahertz time-domain spectroscopy", *IEEE J. Sel. Top. Quantum Electron.* **2**(3), 739-746 (1996). [doi:10.1109/2944.571775](https://doi.org/10.1109/2944.571775)
[^withayachumnankul2005]: W. Withayachumnankul, B. Ferguson, T. Rainsford, S. P. Mickan, D. Abbott, "Material parameter extraction for terahertz time-domain spectroscopy using fixed-point iteration", *Proc. SPIE* **5840**, 221 (2005). [doi:10.1117/12.612946](https://doi.org/10.1117/12.612946)
[^levenberg1944]: K. Levenberg, "A method for the solution of certain non-linear problems in least squares", *Q. Appl. Math.* **2**(2), 164-168 (1944). [doi:10.1090/qam/10666](https://doi.org/10.1090/qam/10666)
[^marquardt1963]: D. W. Marquardt, "An Algorithm for Least-Squares Estimation of Nonlinear Parameters", *J. Soc. Ind. Appl. Math.* **11**(2), 431-441 (1963). [doi:10.1137/0111030](https://doi.org/10.1137/0111030)
[^kruger2011]: M. Krüger, S. Funkner, E. Bründermann, M. Havenith, "Uncertainty and Ambiguity in Terahertz Parameter Extraction and Data Analysis", *J. Infrared Millim. Terahertz Waves* **32**(5), 699-715 (2011). [doi:10.1007/s10762-010-9669-1](https://doi.org/10.1007/s10762-010-9669-1)
[^jepsen2019]: P. U. Jepsen, "Phase retrieval in terahertz time-domain measurements: a 'how to' tutorial", *J. Infrared Millim. Terahertz Waves* **40**(4), 395-411 (2019). [doi:10.1007/s10762-019-00578-0](https://doi.org/10.1007/s10762-019-00578-0)
[^duvillaret1999]: L. Duvillaret, F. Garet, J.-L. Coutaz, "Highly precise determination of optical constants and sample thickness in terahertz time-domain spectroscopy", *Appl. Opt.* **38**(2), 409 (1999). [doi:10.1364/AO.38.000409](https://doi.org/10.1364/AO.38.000409)
[^mukherjee2021]: S. Mukherjee, N. M. A. Kumar, P. C. Upadhya, N. Kamaraju, "A review on numerical methods for thickness determination in terahertz time-domain spectroscopy", *Eur. Phys. J. Spec. Top.* **230**(23), 4099-4111 (2021). [doi:10.1140/epjs/s11734-021-00215-9](https://doi.org/10.1140/epjs/s11734-021-00215-9)
[^scheller2009]: M. Scheller, C. Jansen, M. Koch, "Analyzing sub-100-μm samples with transmission terahertz time domain spectroscopy", *Opt. Commun.* **282**(7), 1304-1306 (2009). [doi:10.1016/j.optcom.2008.12.061](https://doi.org/10.1016/j.optcom.2008.12.061)
[^scheller2014]: M. Scheller, "Data Extraction from Terahertz Time Domain Spectroscopy Measurements", *J. Infrared Millim. Terahertz Waves* **35**(8), 638-648 (2014). [doi:10.1007/s10762-014-0053-4](https://doi.org/10.1007/s10762-014-0053-4)
[^sanjuan2014]: F. Sanjuan, A. Bockelt, B. Vidal, "Determination of refractive index and thickness of a multilayer structure with a single terahertz time domain spectroscopy measurement", *Appl. Opt.* **53**(22), 4910 (2014). [doi:10.1364/AO.53.004910](https://doi.org/10.1364/AO.53.004910)
[^schellerkoch2009]: M. Scheller, M. Koch, "Fast and Accurate Thickness Determination of Unknown Materials using Terahertz Time Domain Spectroscopy", *J. Infrared Millim. Terahertz Waves* **30**(7), 762-769 (2009). [doi:10.1007/s10762-009-9494-6](https://doi.org/10.1007/s10762-009-9494-6)
[^huang2004]: F. Huang, J. F. Federici, D. Gary, "Determining thickness independently from optical constants by use of ultrafast light", *Opt. Lett.* **29**(20), 2435 (2004). [doi:10.1364/OL.29.002435](https://doi.org/10.1364/OL.29.002435)
[^dorney2001]: T. D. Dorney, R. G. Baraniuk, D. M. Mittleman, "Material parameter estimation with terahertz time-domain spectroscopy", *J. Opt. Soc. Am. A* **18**(7), 1562 (2001). [doi:10.1364/JOSAA.18.001562](https://doi.org/10.1364/JOSAA.18.001562)
[^goumarre2024]: V. Goumarre, Y. Amarasinghe, M. L. Henriksen, M. Hinge, P. Klarskov, "Methods for fast and accurate material properties estimate with terahertz time-domain spectroscopy in transmission and reflection with optically thick materials", preprint, arXiv:2403.18531 (2024). [doi:10.48550/arXiv.2403.18531](https://doi.org/10.48550/arXiv.2403.18531)
[^pupeza2007]: I. Pupeza, R. Wilk, M. Koch, "Highly accurate optical material parameter determination with THz time-domain spectroscopy", *Opt. Express* **15**(7), 4335 (2007). [doi:10.1364/OE.15.004335](https://doi.org/10.1364/OE.15.004335)
[^chen2019]: X. Chen, E. Pickwell-MacPherson, "A Sensitive and Versatile Thickness Determination Method Based on Non-Inflection Terahertz Property Fitting", *Sensors* **19**(19), 4118 (2019). [doi:10.3390/s19194118](https://doi.org/10.3390/s19194118)
[^withayachumnankul2008a]: W. Withayachumnankul, B. M. Fischer, H. Lin, D. Abbott, "Uncertainty in terahertz time-domain spectroscopy measurement", *J. Opt. Soc. Am. B* **25**(6), 1059 (2008). [doi:10.1364/JOSAB.25.001059](https://doi.org/10.1364/JOSAB.25.001059)
[^withayachumnankul2008b]: W. Withayachumnankul, B. M. Fischer, D. Abbott, "Material thickness optimization for transmission-mode terahertz time-domain spectroscopy", *Opt. Express* **16**(10), 7382 (2008). [doi:10.1364/OE.16.007382](https://doi.org/10.1364/OE.16.007382)
[^withayachumnankul2014]: W. Withayachumnankul, J. F. O'Hara, W. Cao, I. Al-Naib, W. Zhang, "Limitation in thin-film sensing with transmission-mode terahertz time-domain spectroscopy", *Opt. Express* **22**(1), 972 (2014). [doi:10.1364/OE.22.000972](https://doi.org/10.1364/OE.22.000972)
[^naftaly2009]: M. Naftaly, R. Dudley, "Methodologies for determining the dynamic ranges and signal-to-noise ratios of terahertz time-domain spectrometers", *Opt. Lett.* **34**(8), 1213 (2009). [doi:10.1364/OL.34.001213](https://doi.org/10.1364/OL.34.001213)
[^jepsen2005]: P. U. Jepsen, B. M. Fischer, "Dynamic range in terahertz time-domain transmission and reflection spectroscopy", *Opt. Lett.* **30**(1), 29 (2005). [doi:10.1364/OL.30.000029](https://doi.org/10.1364/OL.30.000029)
