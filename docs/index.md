# phoeniks

Refractive index and thickness extraction for THz time-domain spectroscopy.

phoeniks takes a reference and a sample waveform, builds the transfer function of the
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

## Where to start

- **Theory** collects the derivations behind the parts of the library that are not obvious
  from the code. It is written for someone who wants to check the physics or the
  bookkeeping, not just call the functions.
