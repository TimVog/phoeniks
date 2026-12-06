"""Every argument of the pipeline is either written into the result file or cannot change its
numbers.

A result file and its raw files derive the result again (test_replay.py). That holds only while
every setting that changes the numbers stands in the header. A new argument, or a new field of a
configuration, fails here until it is entered below: with the header keys that record it, or
with the reason it changes nothing.
"""
import dataclasses
import inspect

from phoeniks import analyze_echoes, calculate_fft, cut_time, interpolate, load, window
from phoeniks.extraction.optimization import OptimizationConfig, optimize_refractive_index
from phoeniks.extraction.path_builder import PathBuilderConfig
from phoeniks.io.result_header import RECORD, is_core
from phoeniks.utils.analytical import get_initial_refractive_index

THE_DATA = "the data, recorded by the keys of the stages before"
INPUTS = "the input's values, from the file named by <role>_file with <role>_sha256"

RECORDED = {
    load: {
        "reference_light_time": INPUTS, "reference_signal": INPUTS,
        "sample_light_time": INPUTS, "sample_signal": INPUTS,
        "reference_time_offset": ["reference_time_offset"],
        "sample_time_offset": ["sample_time_offset"],
    },
    cut_time: {
        "data": THE_DATA,
        **{name: ["time_cut_reference", "time_cut_sample"]
           for name in ("start", "stop", "start_ref", "stop_ref", "start_sam", "stop_sam")},
    },
    interpolate: {"data": THE_DATA, "max_frequency": ["max_frequency"],
                  "resample": ["max_frequency"]},
    analyze_echoes: {
        "data": THE_DATA, "n_min": ["echo_n_range"], "n_max": ["echo_n_range"],
        "max_echoes": ["max_echoes"], "main_pulse_half_width": ["echo_main_pulse_half_width"],
        "n_ambient": ["ambient"],
    },
    window: {
        "data": THE_DATA, "auto_detect": ["window_source"],
        "window_start": ["window_start"], "window_end": ["window_end"],
        "t_rolloff": ["window_rolloff"],
        "kwargs": "passed on to analyze_echoes, recorded by its keys",
    },
    calculate_fft: {"data": THE_DATA, "n": ["fft_length"], "noise_start": ["noise_from"],
                    "freq_min": ["freq_min"]},
    get_initial_refractive_index: {
        "data": THE_DATA, "correct_phase": ["start_phase_range"],
        "correct_phase_range": ["start_phase_range"], "n_ambient": ["ambient"],
    },
    optimize_refractive_index: {
        "data": THE_DATA, "layer_stack": ["sample_layer1_material"],
        "reference_stack": ["reference_layer1_material"],
        "max_echoes": ["model_echoes"], "config": "its fields, see OptimizationConfig",
        "on_frequency": "reports each frequency as it is solved, changes nothing",
        "n_ambient": ["ambient"],
    },
    OptimizationConfig: {
        "error_function": ["error_function"], "optimizer": ["optimizer"],
        "filter_starts": ["start_filter_n"], "n_eff": ["start_filter_n"],
        "n_bounds": ["n_bounds"], "k_bounds": ["k_bounds"], "freq_step": ["freq_step"],
    },
    PathBuilderConfig: {
        "max_echoes": ["model_echoes"], "amplitude_cutoff": ["path_amplitude_cutoff"],
        "time_cutoff": ["path_time_cutoff"], "omega_for_pruning": ["path_amplitude_frequency"],
        "n_bounds": ["n_bounds"],
        "n_expected": "the echo index, derived again from the echo keys",
    },
}


def _names(target):
    if dataclasses.is_dataclass(target):
        return [field.name for field in dataclasses.fields(target)]
    return list(inspect.signature(target).parameters)


def test_every_argument_is_recorded_or_changes_nothing():
    for target, recorded in RECORDED.items():
        assert set(_names(target)) == set(recorded), (
            f"{target.__name__}: enter each new argument here, with the header keys that record it "
            f"or why it changes nothing")


def test_the_keys_named_are_keys_of_the_format():
    for recorded in RECORDED.values():
        for keys in recorded.values():
            if isinstance(keys, list):
                for key in keys:
                    assert key in RECORD or is_core(key), key
