"""One-off generator for the webapp's example data.

phoeniks' real input is a single averaged reference trace and a single averaged
sample trace. The _corrected.h5 files in scratch/ hold the hundreds of individual
(already dark and drift corrected) traces plus a shared time axis in picoseconds.
This script averages those traces with a simple mean, converts the time axis to
seconds, and writes one CSV per sample in the same format as the test fixture
(time_s, ref_signal, sam_signal). Run it once to populate webapp/sample_data/.

    python webapp/make_sample_data.py
"""

from __future__ import annotations

from pathlib import Path

import h5py
import numpy as np

HERE = Path(__file__).parent
OUT = HERE / "sample_data"
SCRATCH = HERE.parent / "scratch"

# (output name, material, reference h5, sample h5, thickness in metres)
SAMPLES = [
    ("PE-300_ID_44", "PE-300", "PE-300/ID_44_reference_corrected.h5",
     "PE-300/ID_44_sample_corrected.h5", 3.066e-3),
    ("PEEK_ID_96", "PEEK", "PEEK/ID_96_reference_corrected.h5",
     "PEEK/ID_96_sample_corrected.h5", 2.54e-3),
]


def _average_trace(path: Path) -> tuple[np.ndarray, np.ndarray]:
    """Return (time_s, mean_signal) from a _corrected.h5 of individual traces."""
    with h5py.File(path, "r") as f:
        time_ps = f["timeaxis"][:]
        traces = [f[k][:] for k in f if k != "timeaxis"]
    signal = np.mean(np.vstack(traces), axis=0)

    time_s = time_ps * 1e-12                       # the axis is stored in ps
    span_ps = (time_s[-1] - time_s[0]) * 1e12
    dt_fs = (time_s[1] - time_s[0]) * 1e15
    assert 50 < span_ps < 1000, f"unexpected time span {span_ps:.1f} ps in {path.name}"
    assert 1 < dt_fs < 1000, f"unexpected sample step {dt_fs:.1f} fs in {path.name}"
    return time_s, signal


def main() -> None:
    OUT.mkdir(exist_ok=True)
    for name, material, ref_rel, sam_rel, thickness_m in SAMPLES:
        t_ref, ref = _average_trace(SCRATCH / ref_rel)
        t_sam, sam = _average_trace(SCRATCH / sam_rel)
        assert np.array_equal(t_ref, t_sam), f"{name}: ref and sample time axes differ"

        out_path = OUT / f"{name}.csv"
        header = (
            f"# sample={name}, material={material}, thickness_m={thickness_m:g}\n"
            f"# simple-mean of corrected traces; shared time axis (s)\n"
            f"time_s,ref_signal,sam_signal"
        )
        rows = np.column_stack([t_ref, ref, sam])
        np.savetxt(out_path, rows, delimiter=",", header=header, comments="")
        print(f"wrote {out_path}  ({rows.shape[0]} rows, thickness {thickness_m * 1e3:g} mm)")


if __name__ == "__main__":
    main()
