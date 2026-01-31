import pytest
import numpy as np

from phoeniks.types import Layer, LayerStack
from phoeniks.utils.validation import validate_layer_stack
from phoeniks.preprocessing.interpolating import interpolate
from phoeniks.preprocessing.time_domain import cut_time
from phoeniks.io.loader import load

class TestValidateLayerStack:
    """Tests for validate_layer_stack function."""

    # Valid cases

    def test_single_layer_solve(self):
        """Single layer with material='solve' should be valid."""
        stack = LayerStack(layers=[Layer("sample")])
        assert validate_layer_stack(stack) is True

    def test_single_layer_solve_with_thickness(self):
        """Single layer with thickness provided should be valid."""
        stack = LayerStack(layers=[Layer("sample", thickness=1e-3)])
        assert validate_layer_stack(stack) is True

    def test_multi_layer_valid(self):
        """Multi-layer with one solve material and all thicknesses should be valid."""
        fake_optical_data = np.array([[2, 0.1]])
        stack = LayerStack(layers=[Layer("film", thickness=1e-4),
                                   Layer("substrate", thickness=1e-3, material=fake_optical_data)])
        assert validate_layer_stack(stack) is True

    def test_multi_layer_same_name_solve(self):
        """Two layers with same name both marked solve should be valid."""
        fake_optical_data = np.array([[2, 0.1]])
        stack = LayerStack(layers=[Layer("quartz", thickness=2e-3, material=fake_optical_data),
                                   Layer("liquid", thickness=1e-2),
                                   Layer("quartz", thickness=2e-3, material=fake_optical_data)])
        assert validate_layer_stack(stack) is True

    # Invalid: Empty or wrong type

    def test_empty_layers(self):
        """Empty layer list should fail."""
        stack = LayerStack(layers=[])
        assert validate_layer_stack(stack) is False

    def test_not_a_layer_stack(self):
        """Non-LayerStack input should fail."""
        assert validate_layer_stack("not a stack") is False
        assert validate_layer_stack(None) is False

    # Invalid: Material issue

    def test_no_solve_material(self):
        """LayerStack with no material to solve should fail."""
        fake_optical_data = np.array([[2, 0.1]])
        stack = LayerStack(layers=[Layer("quartz", thickness=2e-3, material=fake_optical_data),
                                   Layer("liquid", thickness=1e-2, material=fake_optical_data),
                                   Layer("quartz", thickness=2e-3, material=fake_optical_data)])
        assert validate_layer_stack(stack) is False

    def test_invalid_material_type(self):
        """Invalid material type should fail."""
        stack = LayerStack(layers=[Layer("sample", material=42)])  # int is not valid
        assert validate_layer_stack(stack) is False

    def test_ndarray_wrong_dimensions_1d(self):
        """1D array should fail."""
        stack = LayerStack(layers=[Layer("sample", material=np.array([1.5, 0.01]))])
        assert validate_layer_stack(stack) is False

    def test_ndarray_wrong_columns(self):
        """Array with wrong number of columns should fail."""
        stack = LayerStack(layers=[Layer("sample", material=np.array([[1.5, 0.01, 0.5]]))])
        assert validate_layer_stack(stack) is False

    def test_thzdata_without_optimized(self):
        """THzData without optimized result should fail."""
        reference_light_time = np.linspace(0, 15e-12, 128)
        reference_signal = np.zeros(len(reference_light_time))
        sample_light_time = np.linspace(0, 15e-12, 128)
        sample_signal = np.zeros(len(sample_light_time))
        data = load(reference_light_time, reference_signal, sample_light_time, sample_signal)
        data = cut_time(data)
        data = interpolate(data)
        # Did not reach optimized step
        stack = LayerStack(layers=[Layer("film", thickness=1e-4),
                                   Layer("substrate", thickness=1e-3, material=data)])
        assert validate_layer_stack(stack) is False

    # === Invalid: Multi-layer specific ===

    def test_multi_layer_missing_thickness(self):
        """Multi-layer with missing thickness should fail."""
        fake_optical_data = np.array([[2, 0.1]])
        stack = LayerStack(layers=[Layer("film", thickness=1e-4),
                                   Layer("substrate", material=fake_optical_data)])
        assert validate_layer_stack(stack) is False

    def test_multi_layer_different_solve_names(self):
        """Multi-layer with two different materials both marked solve should fail."""
        # If material is not specified, it is set to solve, hence both are marked as 'solve'
        stack = LayerStack(layers=[Layer("film", thickness=1e-4),
                                   Layer("substrate", thickness=1e-3)])
        assert validate_layer_stack(stack) is False