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

def zoom_echoes(data: THzData, figsize: tuple[float, float] | None =None) -> tuple[plt.Figure, plt.Axes]:
    if figsize is None:
        figsize = (6, 6)
    fig, axs = plt.subplots(nrows=2, ncols=1, figsize=figsize, sharex=True)
    # pass
    return fig, axs

def plot_echo_detection(envelope, time, sam_peak_time, delta_t, pulse_width,
                        first_echo_time, first_echo_amp,
                        expected_spacing, echo_times, echo_amplitudes):
    """Visualize echo detection with gated search windows."""

    fig, ax = plt.subplots(figsize=(14, 6), constrained_layout=True)

    # Plot envelope
    ax.plot(time * 1e12, envelope, color='tab:blue', linewidth=0.8, label='Envelope')

    # Highlight first echo search window (n=1.3 to n=5)
    first_window_start = sam_peak_time + 2.5 * abs(delta_t)
    first_window_end = sam_peak_time + 9.0 * abs(delta_t)
    ax.axvspan(first_window_start * 1e12, first_window_end * 1e12,
               alpha=0.2, color='green', label='First echo window')

    # Highlight subsequent echo search windows
    for i, echo_t in enumerate(echo_times[:-1]):  # Don't draw window after last echo
        next_expected = echo_t + expected_spacing
        window_start = next_expected - pulse_width
        window_end = next_expected + pulse_width
        ax.axvspan(window_start * 1e12, window_end * 1e12,
                   alpha=0.2, color='orange',
                   label='Echo search window' if i == 0 else None)

    # Mark detected echoes
    ax.scatter(echo_times * 1e12, echo_amplitudes,
               color='red', s=100, zorder=5, marker='v', label='Detected echoes')

    # Annotate echoes
    for i, (t, a) in enumerate(zip(echo_times, echo_amplitudes)):
        ax.annotate(f'Echo {i + 1}\n{t * 1e12:.1f} ps',
                    xy=(t * 1e12, a), xytext=(5, 10),
                    textcoords='offset points', fontsize=9,
                    ha='left', va='bottom')

    # Mark main pulse position
    ax.axvline(sam_peak_time * 1e12, color='purple', linestyle='--',
               alpha=0.7, label='Sample main pulse')

    # Noise floor
    noise_floor = np.median(envelope)
    ax.axhline(noise_floor, color='gray', linestyle=':', alpha=0.7, label=f'Noise floor ({noise_floor:.4f})')

    ax.set_xlabel('Time (ps)')
    ax.set_ylabel('Amplitude (V)')
    ax.set_title('Echo Detection with Search Windows')
    ax.legend(loc='upper right')
    ax.grid(True, alpha=0.3)
    ax.set_yscale('log')
