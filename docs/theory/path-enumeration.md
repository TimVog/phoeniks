# Counting paths through a stack

!!! danger "TODO: this whole page is a placeholder and needs rewriting"

    The wording throughout is scaffolding, kept only so the page renders and the numbers
    can be checked against the code. The page is to be rewritten from scratch along its
    own line of argument. Do not publish in this state.

`PathBuilder` writes the transfer function of a layered sample as a sum over ray paths.
Each path is one sequence of Fresnel transmissions, reflections and propagations from the
entry ambient to the exit ambient, and each contributes one product of factors. Truncating
the sum at some number of internal reflections is what makes the model finite.

That raises a bookkeeping question which turns out to be more interesting than it looks:
**how many paths are there?**

The answer matters in practice. It is the cost model for the builder and it sets the size
of the symbolic expression that gets differentiated for the Gauss-Newton solver. There are
also two reasonable ways to count, they do not agree, and the difference between them is
worth understanding before trusting either.

## The path tree

Paths are built by levels. Level 0 is the direct path, straight through every layer:

```
t01  P1  t12  P2  t23  P3  t34
```

Level 1 paths are made by splicing one echo into the direct path. An echo is written as a
pair of layer indices `(a, b)`: the ray leaves the forward march at layer `a`, travels out
to layer `b`, reflects, comes back, reflects again, and rejoins. For a three-layer stack
there are six such echo types, `(1,1) (2,2) (3,3) (1,2) (2,3) (1,3)`. Level 2 paths are
made by splicing a second echo into a level 1 path, and so on.

Reflections always come in pairs. A ray that turns back has to turn again to carry on
towards the exit, so one excursion costs one reflection on the way out and one on the way
back, however far it reaches and however many interfaces it transmits through in between.
A path with an odd number of reflections is heading the wrong way when it runs out, and
never leaves through the far side at all.

So `max_echoes` counts pairs, not reflections. A path at level `E` carries `2E` of them.
A ray that stays in the stack longer and bounces four or six times is not excluded by
this, it simply sits at level 2 or 3.

## The first count, and why it overcounts

The natural way to count is to count the ways of building. With \(m\) echo types there are
\(m\) choices at every level, so

\[
n_\text{orders}(N, E) = \sum_{k=0}^{E} m^k,
\qquad m = \binom{N+1}{2} = \frac{N(N+1)}{2}
\]

for a stack of \(N\) layers and at most \(E\) echoes. This is exactly right as a count of
**insertion orders**, and it is a useful number: it is the cost of building the tree.

It is not the number of paths. Splicing echoes into disjoint parts of the stack commutes.
Take a three-layer stack, insert the echo `(1,1)` and then the echo `(3,3)`:

```
t01 P1  r12 P1 r10 P1  t12 P2 t23 P3  r34 P3 r32 P3  t34
        └── echo (1,1) ──┘            └── echo (3,3) ──┘
```

Now insert them the other way round, `(3,3)` first and then `(1,1)`:

```
t01 P1  r12 P1 r10 P1  t12 P2 t23 P3  r34 P3 r32 P3  t34
```

The same list. Two build orders, one ray. The ray does not know in which order a program
discovered it. So the formula counts that trajectory twice, and at higher levels many
times over.

!!! note "This only shows up from two layers on"
    A single slab has one echo type, so nothing can commute and the two counts agree
    exactly. That is why the effect is invisible for the standard single-sample geometry
    and appears only for multilayer stacks such as a cuvette.

## The count that is actually wanted

Counting trajectories rather than build orders gives a different and much better behaved
number, and the route to it is ordinary bookkeeping rather than anything exotic.

Ask, for a ray sitting in layer \(j\), in how many ways it can still reach the exit. It has
two options at the interface ahead of it: transmit, which moves it to the neighbouring
layer, or reflect, which turns it round and spends one reflection. Write that question down
once for a ray travelling forwards and once for a ray travelling backwards, and the two
sets of answers refer to each other. Eliminating the backward ones leaves a single relation
that links three neighbouring layers:

\[
F_{j+1} = (2-u)\,F_j - F_{j-1}
\]

where \(u\) is a bookkeeping marker that counts one reflection pair each time it appears.

That shape, each term a fixed multiple of the previous one minus the one before it, is the
same one that generates the Fibonacci numbers, where the multiple happens to be 1. Here the
multiple is \(2-u\) instead, and sequences of this family are known as
[Chebyshev polynomials](https://en.wikipedia.org/wiki/Chebyshev_polynomials). Such a
relation has a standard solution whose coefficients can be read off, and doing so gives
the number of paths \(a_j\) with exactly \(j\) reflection pairs:

\[
a_j = \sum_{k=1}^{\min(j,\,N)} (-1)^{k+1} \binom{N+k}{2k}\, a_{j-k},
\qquad a_0 = 1
\]

`count_paths` is nothing more than this recurrence plus a running total.

Two checks fall out of it. For one layer the sequence is \(1,1,1,\dots\), one path per echo
level, which is the familiar Fabry-Perot series. For two layers it is
\(3, 8, 21, 55, 144, \dots\), every second Fibonacci number, and the Fibonacci connection
above is not a coincidence: this is the classical result for light bouncing between two
glass plates.

## The two counts side by side

Three layers, no amplitude cutoff:

| max echoes | insertion orders | distinct paths | ratio |
|---|---|---|---|
| 1 | 7 | 7 | 1.00 |
| 2 | 43 | 38 | 1.13 |
| 3 | 259 | 195 | 1.33 |
| 4 | 1555 | 988 | 1.57 |
| 5 | 9331 | 4992 | 1.87 |

The gap is not a fixed overhead, it grows. Both counts are geometric in the number of
echoes, but with different bases. The first grows with base \(m = N(N+1)/2\), the second
with

\[
\lambda_N = \frac{1}{4\sin^2\!\big(\pi/(4N+2)\big)}
\]

which is smaller: 2.618 against 3 for two layers, 5.049 against 6 for three, 8.291 against
10 for four. The ratio between the two counts therefore multiplies by \(m/\lambda_N\) with
every extra echo level, without bound.

## Using it

```python
from phoeniks.extraction.path_builder import count_paths

count_paths(n_layers=3, max_echoes=5)   # 4992
```

With both cutoffs disabled this is exactly how many paths `PathBuilder` will emit, which
makes it a useful assertion in tests and a sensible ceiling to draw on a diagnostic plot.
In real use the amplitude and time cutoffs prune the tree well below it.
