import matplotlib.pyplot as plt
import numpy as np
from matplotlib.ticker import EngFormatter

from phoeniks.types import THzData


def overview(data: THzData, figsize: tuple[float, float] | None = None) -> tuple[plt.Figure, plt.Axes]:
    if figsize is None:
        figsize = (6, 6)
    fig, axs = plt.subplots(nrows=2, ncols=1, figsize=figsize, sharex=True, constrained_layout=True)
    ax = axs[0]
    ax.plot(data.interpolated.time, data.interpolated.ref_time_signal, label="Reference")
    ax.plot(data.interpolated.time, data.interpolated.sam_time_signal, label="Sample")

    ref_start = data.echoes.window_start_suggestion - data.echoes.debug.delta_time
    ref_end = data.echoes.window_end_suggestion - data.echoes.debug.delta_time
    ax.axvspan(ref_start,
               ref_end,
               alpha=0.3, color="tab:blue", label="Reference window range")
    ax.axvspan(data.echoes.window_start_suggestion,
               data.echoes.window_end_suggestion,
               alpha=0.3, color="tab:orange", label="Sample window range")
    ax.set_ylabel("Amplitude")
    ax.yaxis.set_major_formatter(EngFormatter(unit='V'))
    ax.grid(True)
    ax.legend()

    ax = axs[1]
    ax.semilogy(data.interpolated.time, data.echoes.debug.sam_envelope, color="tab:orange", label="Sample envelope")
    ax.axvspan(data.interpolated.time[data.echoes.debug.sam_left_idx],
               data.interpolated.time[data.echoes.debug.sam_right_idx],
               alpha=0.3, color="gold", label="Detected main pulse")
    if data.echoes.debug.search_start is not None:
        ax.axvspan(data.echoes.debug.search_start,
                   data.echoes.debug.search_end_first,
                   alpha=0.3, color="tab:green", label="Search window, 1st echo")
        if data.echoes.debug.search_end_full < max(data.interpolated.time):
            ax.axvline(data.echoes.debug.search_end_full, alpha=0.5,
                       linestyle="--", color="tab:green", label="Max. search for all echoes")
    for echo_position in data.echoes.echo_times:
        ax.axvline(echo_position, alpha=0.7, color="black", linestyle="--")
    if len(data.echoes.echo_times) > 0:
        ax.axvline(np.nan, alpha=0.7, color="black", linestyle="--", label="Echoes")
    ax.grid(True)
    ax.set_xlabel("Time")
    ax.xaxis.set_major_formatter(EngFormatter(unit='s'))
    ax.legend(loc="upper right")
    ax.set_ylabel("Envelope")
    ax.yaxis.set_major_formatter(EngFormatter(unit='V'))
    ax.set_ylim(bottom=np.percentile(data.echoes.debug.sam_envelope, 0.95))
    fig.align_ylabels(axs)
    return fig, axs

def zoom_main(data: THzData, figsize: tuple[float, float] | None =None) -> tuple[plt.Figure, plt.Axes]:
    if figsize is None:
        figsize = (6, 6)
    time_left = data.interpolated.time[int(data.echoes.debug.sam_left_idx)]
    time_right = data.interpolated.time[int(data.echoes.debug.sam_right_idx)]
    time_margin = 0.2 * abs(time_right - time_left)
    mask = (data.interpolated.time > time_left - time_margin) & (data.interpolated.time < time_right + time_margin)

    fig, axs = plt.subplots(nrows=3, ncols=1, figsize=figsize, sharex=True, constrained_layout=True)
    ax = axs[0]
    ax.axvspan(data.interpolated.time[data.echoes.debug.sam_left_idx],
               data.interpolated.time[data.echoes.debug.sam_right_idx],
               alpha=0.3, color="gold", label="Detected main pulse")
    ax.plot(data.interpolated.time[mask], data.interpolated.sam_time_signal[mask], color="tab:orange", label="Sample")
    ax.set_ylabel("Amplitude")
    ax.yaxis.set_major_formatter(EngFormatter(unit='V'))
    ax.grid(True)
    ax.legend()

    ax = axs[1]
    ax.axvspan(data.interpolated.time[data.echoes.debug.sam_left_idx],
               data.interpolated.time[data.echoes.debug.sam_right_idx],
               alpha=0.3, color="gold")
    ax.semilogy(data.interpolated.time[mask], data.echoes.debug.sam_envelope[mask], color="tab:orange", label="Sample envelope")
    ax.grid(True)
    ax.set_xlabel("Time")
    ax.xaxis.set_major_formatter(EngFormatter(unit='s'))
    ax.legend(loc="upper right")
    ax.set_ylabel("Envelope")
    ax.yaxis.set_major_formatter(EngFormatter(unit='V'))

    ax = axs[2]
    ax.axvspan(data.interpolated.time[data.echoes.debug.sam_left_idx],
               data.interpolated.time[data.echoes.debug.sam_right_idx],
               alpha=0.3, color="gold")
    ax.semilogy(data.interpolated.time[mask], data.echoes.debug.sam_slope[mask], color="tab:orange",
                label="Slope of sample envelope")
    ax.axhline(data.echoes.debug.sam_slope_threshold, alpha=0.7, color="tab:red", linestyle="--", label="Slope threshold")
    ax.axhline(data.echoes.debug.sam_slope_noise_floor, alpha=0.7, color="tab:purple", linestyle="--", label="3 x Median")
    ax.grid(True)
    ax.set_xlabel("Time")
    ax.xaxis.set_major_formatter(EngFormatter(unit='s'))
    ax.legend(loc="lower right")
    ax.set_ylabel("|Slope of envelope|")
    ax.yaxis.set_major_formatter(EngFormatter(unit='V'))

    fig.align_ylabels(axs)
    ax.set_xlim(time_left - time_margin, time_right + time_margin)
    return fig, axs
