# PathBuilder: modeling the transfer function

!!! danger "TODO: draft, to be rewritten"

    Rewritten from the placeholder after the first review. The wording is to be checked before
    publishing.

## The transfer function as a sum over paths

For a single slab the transfer function has a closed form, the
[Fabry-Pérot series](model.md#fabry-perot). For a stack of several layers, for example a liquid
in a cuvette, phoeniks builds it with `PathBuilder`, which writes \(H(f)\) as a sum over the
paths a ray can take through the stack.

The layers are numbered from the entry side. Layer 0 is the ambient in front of the stack, layers
1 to \(N\) are the stack itself, and layer \(N+1\) is the ambient behind it. Each path is a
product of three kinds of factors:

- \(t_{ab}\), the Fresnel transmission of the field from layer \(a\) into layer \(b\),
- \(r_{ab}\), the Fresnel reflection of the field in layer \(a\) at its interface with layer \(b\),
- \(P_j\), the propagation factor for one pass through layer \(j\),
  \(P_j = \exp(-i\,\tilde n_j\,\omega d_j / c)\).

The [transfer function](model.md#transfer-function) section gives the formulas for \(t\), \(r\)
and \(P\). The model transfer function is the sum of all path products, divided by the
propagation through the same distance of ambient that the reference took.

![The direct path and a path with two echoes through a three-layer stack](../assets/figures/path_examples.svg#only-light)
![The direct path and a path with two echoes through a three-layer stack](../assets/figures/path_examples_dark.svg#only-dark)

## Levels of paths

The direct path, level 0, crosses every layer once. For a three-layer stack it is

\[
t_{01}\, P_1\, t_{12}\, P_2\, t_{23}\, P_3\, t_{34} .
\]

A level 1 path contains one echo. An echo is written as a pair of layer indices \((a, b)\): the
ray, on its way forward through layer \(a\), runs on to the far side of layer \(b\), is reflected
there, travels back to the entry face of layer \(a\), is reflected again and then continues
forward. A three-layer stack has six echoes of this kind: \((1,1)\), \((2,2)\), \((3,3)\),
\((1,2)\), \((2,3)\) and \((1,3)\). A level 2 path contains two echoes, and so on.

Reflections always come in pairs. A ray that turns back has to turn again to reach the exit, so
every echo costs two reflections, however far it reaches. A path with an odd number of
reflections leaves the stack on the entry side and never reaches the detector.

So `max_echoes` counts pairs of reflections. A path at level \(E\) carries \(2E\) reflections, and a
ray that bounces four or six times sits at level 2 or 3.

The figure above shows the path with the echoes \((1,1)\) and \((3,3)\) on the right. Written out,
it is

\[
t_{01}\, P_1\, r_{12}\, P_1\, r_{10}\, P_1\, t_{12}\, P_2\, t_{23}\, P_3\, r_{34}\, P_3\, r_{32}\,
P_3\, t_{34} .
\]

## Counting by build order

`PathBuilder` builds the paths level by level: every path of level \(k\) gives new paths of level
\(k+1\), one for each echo that can be inserted. With \(m\) echo types there are \(m\) choices
at every level, so the number of build orders is

\[
n_\text{orders}(N, E) = \sum_{k=0}^{E} m^k,
\qquad m = \binom{N+1}{2} = \frac{N(N+1)}{2}
\]

for a stack of \(N\) layers and at most \(E\) echoes. This is the work of building the tree.

It is not the number of distinct paths. Inserting the echo \((1,1)\) and then \((3,3)\) gives the
same ray as inserting \((3,3)\) first and \((1,1)\) second:

![Two build orders lead to the same path](../assets/figures/path_orders.svg#only-light)
![Two build orders lead to the same path](../assets/figures/path_orders_dark.svg#only-dark)

The ray itself carries no memory of the order in which the two echoes were added, so the build
order count includes it twice, and at higher levels many times over. `PathBuilder` keeps each
distinct path once.

!!! note "This effect appears from two layers on"
    A single slab has only one echo type, \((1,1)\), so no two echoes can be swapped and the two
    counts agree exactly. The difference only appears for stacks of two or more layers.

## Counting distinct paths

The number of distinct paths follows from a simple question: in how many ways can a ray sitting
in layer \(j\) still reach the exit? At the interface ahead of it the ray either transmits into
the neighboring layer or reflects and turns round, which uses up one reflection. Writing this
down once for a ray travelling forward and once for a ray travelling backward gives two sets of
answers that refer to each other. Eliminating the backward ones leaves a single relation between
three neighboring layers,

\[
F_{j+1} = (2-u)\,F_j - F_{j-1},
\]

where \(u\) marks one reflection pair each time it appears.

Each term is a fixed multiple of the previous one minus the one before it. The same shape
generates the Fibonacci numbers, where the multiple is 1. Here the multiple is \(2-u\), and
sequences of this family are known as
[Chebyshev polynomials](https://en.wikipedia.org/wiki/Chebyshev_polynomials). Solving the
relation gives the number of paths \(a_j\) with exactly \(j\) reflection pairs:

\[
a_j = \sum_{k=1}^{\min(j,\,N)} (-1)^{k+1} \binom{N+k}{2k}\, a_{j-k},
\qquad a_0 = 1 .
\]

`count_paths` evaluates this recurrence and adds up the levels.

Two checks follow from it. For one layer the sequence is \(1, 1, 1, \dots\), one path per echo
level, which is the familiar Fabry-Pérot series. For two layers it is \(3, 8, 21, 55, 144, \dots\),
every second Fibonacci number, the classical result for light bouncing between two glass plates.

## Why the difference matters

The number of paths sets how long `PathBuilder` takes and how large the symbolic transfer
function becomes, which phoeniks differentiates for the Gauss-Newton solver. Counting each
distinct path once keeps both small. For three layers, without the amplitude and time cutoffs:

| max echoes | build orders | distinct paths |
|---|---|---|
| 1 | 7 | 7 |
| 2 | 43 | 38 |
| 3 | 259 | 195 |
| 4 | 1555 | 988 |
| 5 | 9331 | 4992 |

At five echoes the build order count is almost twice the number of distinct paths, and the gap
keeps widening with every further echo: the build orders grow by a factor of \(m = N(N+1)/2\)
per level, the distinct paths only by

\[
\lambda_N = \frac{1}{4\sin^2\!\big(\pi/(4N+2)\big)} ,
\]

which is 2.618 against 3 for two layers, 5.049 against 6 for three and 8.291 against 10 for four.

## From the library

```python
from phoeniks.extraction.path_builder import count_paths

count_paths(n_layers=3, max_echoes=5)   # 4992
```

With both cutoffs disabled this is exactly how many paths `PathBuilder` emits. In real use the
amplitude and time cutoffs prune the tree well below it.
