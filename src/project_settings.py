from dataclasses import dataclass
from pathlib import Path

from src.adaptive_mesh import AdaptiveOptions
from src.base_layout import BaseOptions
from src.dxf_exporter import DEFAULT_MDF_THICKNESS
from src.stl_exporter import UNIT_SCALE

DEFAULT_BASE = BaseOptions()
DEFAULT_LOGO_PATH = str(Path(__file__).resolve().parents[1] / "assets" / "logo.dxf")


@dataclass(frozen=True)
class FittingOptions:
    """Mounting dimensions in mm. The pin height defaults to the MDF thickness."""

    pin_diameter: float = 4.0
    diametral_clearance: float = 0.2
    pin_height: float | None = None
    edge_offset: float = 5.0

    @property
    def hole_diameter(self) -> float:
        return self.pin_diameter + self.diametral_clearance


@dataclass(frozen=True)
class ProjectSettings:
    equation: str
    x_range: tuple[float, float] = (-25.0, 25.0)
    y_range: tuple[float, float] = (-25.0, 25.0)
    num_points: int = 200
    base_thickness: float = 2.0
    logo_dxf_path: str | None = DEFAULT_LOGO_PATH
    fittings: FittingOptions | None = None
    mdf_thickness: float = DEFAULT_MDF_THICKNESS
    scale: tuple[float, float, float] = UNIT_SCALE
    height_limits: tuple[float, float] | None = None
    axis_intervals: tuple[float, float] | None = None
    base_options: BaseOptions = DEFAULT_BASE
    adaptive: AdaptiveOptions | None = None
