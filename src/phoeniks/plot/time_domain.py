import matplotlib.pyplot as plt
from matplotlib.ticker import EngFormatter

from phoeniks.types import THzData


def raw(data: THzData, figsize: tuple[float, float] | None =None) -> tuple[plt.Figure, plt.Axes]:
    if figsize is None:
        figsize = (6, 3)
    fig, ax = plt.subplots(figsize=figsize, sharex=True, constrained_layout=True)
    ax.plot(data.raw.ref_time, data.raw.ref_signal, label="Reference")
    ax.plot(data.raw.sam_time, data.raw.sam_signal, label="Sample")
    ax.grid(True)
    ax.set_xlabel("Time")
    ax.xaxis.set_major_formatter(EngFormatter(unit='s'))
    ax.set_ylabel("Amplitude")
    ax.yaxis.set_major_formatter(EngFormatter(unit='V'))
    ax.legend()
    return fig, ax
