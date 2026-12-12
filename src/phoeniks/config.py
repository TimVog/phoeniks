import tomllib
from dataclasses import asdict, dataclass, field

# Refractive index of dry air at 18 °C and 1013.25 hPa, from the dry-air refractivity of
# Thayer. Between 15 and 25 °C it changes by less than 5 ppm. Dry air is nonpolar, so its
# refractivity is the same at radio, THz and optical frequencies (Thayer). Water vapor adds
# tens of ppm at THz frequencies (Yang et al.), which purging removes. Air is the default
# ambient medium, see AmbientConfig.
#
# G. D. Thayer,
# "An improved equation for the radio refractive index of air,"
# Radio Sci. 9, 803-807 (1974). https://doi.org/10.1029/RS009i010p00803
#
# Y. Yang, M. Mandehgar, and D. Grischkowsky,
# "Time domain measurement of the THz refractivity of water vapor,"
# Opt. Express 20, 26208-26218 (2012). https://doi.org/10.1364/OE.20.026208
N_AIR = 1.00027

# Lowest frequency f_min the usable band starts at, in (Hz). Below it the wavelength is comparable to
# the beam and the sample, and the transfer function there is rarely trustworthy.
FREQ_MIN = 0.2e12

_TUPLE_KEYS = {"n_bounds", "k_bounds", "freq_range"}  # the fields stored as tuples. Keep in sync with every tuple-typed field below

@dataclass
class EchoConfig: # -> analyze_echoes(n_min, n_max, max_echoes, main_pulse_half_width)
    n_min: float = 1.3 # A-priori physics: plausible n range for the echo time-search
    n_max: float = 8.0 # Wide search range. Distinct from optimize.n_bounds, which is tight
    max_echoes: int = 5 # How many FP reflections to include in the window
    main_pulse_half_width: float = 2.0 # Main pulse extent: sample peak +- this * reference FWHM

@dataclass
class WindowConfig: # -> window(auto_detect, window_start, window_end, t_rolloff)
    auto_detect: bool = True # If window should automatically be determined
    window_start: float | None = None # If auto fails, can be overridden with window start in (s)
    window_end: float | None = None # Both window_start and window_end must be set to take effect in (s)
    t_rolloff: float = 5e-12 # Roll-off of Tukey window in (s)

@dataclass
class BandwidthConfig: # -> interpolate(max_frequency), calculate_fft(freq_min, noise_start), freq_range applied in facade
    freq_min: float | None = FREQ_MIN # Lowest frequency the band starts at in (Hz). None keeps the detected start
    freq_range: tuple[float, float] | None = None # Manual band override (Hz, Hz). Wins over freq_min and the detection
    noise_start: float | None = None # Noise floor read from here to the top of the spectrum (Hz). None = default_noise_start()
    max_frequency: float | None = None # Highest frequency the common time grid holds (Hz). None = twice noise_start, or the measured step when noise_start is None

    def grid_max_frequency(self) -> float | None:
        """The max_frequency the traces are interpolated with, in (Hz), the GUI's preprocessing
        rule: max_frequency when set, else twice noise_start, the noise read from noise_start up
        to the grid's top. None keeps the measured step: without noise_start the noise is read
        from default_noise_start() of the measured spectrum. Traces sampled finer than the grid needs
        are low-pass filtered and resampled, see interpolate()."""
        if self.max_frequency is not None:
            return self.max_frequency
        return None if self.noise_start is None else 2 * self.noise_start

@dataclass
class OptimizeConfig: # -> OptimizationConfig
    error_function: str = "duvillaret" # "duvillaret" or "zhou"
    optimizer: str = "gauss-newton" # or a scipy method: "TNC", "Nelder-Mead", "L-BFGS-B"
    n_bounds: tuple[float, float] = (1.3, 8.0)
    k_bounds: tuple[float, float] = (-0.1, float("inf"))
    freq_step: int = 1

@dataclass
class ThicknessConfig: # -> only when thickness="auto": refine_thickness, or extract_thickness(method=...)
    method: str = "refine" # The median of the local algorithms from quasi-space's seed, as the GUI. Or one method's name
    min_thickness: float | None = None # Narrows quasi-space's search in (m). None = from the data
    max_thickness: float | None = None # Narrows quasi-space's search in (m). None = from the data

@dataclass
class AmbientConfig: # -> n_ambient of every stage. The ambient medium surrounds the layers and fills the rest of the beam path
    name: str = "air" # Its name in the result file
    n: float = N_AIR # Its refractive index, constant over frequency. N_AIR is dry air, 1.0 vacuum

@dataclass
class ExtractionConfig:
    ambient: AmbientConfig = field(default_factory=AmbientConfig)
    echo: EchoConfig = field(default_factory=EchoConfig)
    window: WindowConfig = field(default_factory=WindowConfig)
    bandwidth: BandwidthConfig = field(default_factory=BandwidthConfig)
    optimize: OptimizeConfig = field(default_factory=OptimizeConfig)
    thickness: ThicknessConfig = field(default_factory=ThicknessConfig)

    def to_dict(self) -> dict:
        d = asdict(self)  # fully nested dict, but tuples stay tuples
        for section in d.values():
            for key, val in section.items():
                if isinstance(val, tuple):
                    section[key] = list(val)  # tuple -> list, so it's TOML-able
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "ExtractionConfig":
        d = {sec: dict(vals) for sec, vals in d.items()}  # shallow copy
        for section in d.values():
            for key, val in section.items():
                if key in _TUPLE_KEYS and isinstance(val, list):
                    section[key] = tuple(val)  # list -> tuple, restores ==
        return cls(
            ambient=AmbientConfig(**d.get("ambient", {})),
            echo=EchoConfig(**d.get("echo", {})),
            window=WindowConfig(**d.get("window", {})),
            bandwidth=BandwidthConfig(**d.get("bandwidth", {})),
            optimize=OptimizeConfig(**d.get("optimize", {})),
            thickness=ThicknessConfig(**d.get("thickness", {})),
        )

    @classmethod
    def from_toml(cls, path: str) -> "ExtractionConfig":
        with open(path, "rb") as f:
            data = tomllib.load(f)
            return cls.from_dict(data)
