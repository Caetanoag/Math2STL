from dataclasses import dataclass
from math import hypot, isfinite

from ezdxf.math import BoundingBox2d


@dataclass(frozen=True)
class BaseOptions:
    """Board dimensions and engraving centers in millimeters from the DXF origin."""

    margin_mm: float = 12.0
    footer_height_mm: float = 34.0
    corner_radius_mm: float = 4.0
    equation_center_mm: tuple[float, float] | None = None
    logo_center_mm: tuple[float, float] | None = None
    draw_equation: bool = True
    draw_ranges: bool = True
    draw_logo: bool = True
    draw_model_guide: bool = True


@dataclass(frozen=True)
class BoardOutline:
    width: float
    height: float
    radius: float

    def __post_init__(self) -> None:
        if not all(
            isfinite(value) and value > 0 for value in (self.width, self.height)
        ):
            raise ValueError("As dimensões da base MDF devem ser positivas e finitas.")
        if not 0 <= self.radius <= min(self.width, self.height) / 2:
            raise ValueError(
                "O raio dos cantos deve estar entre zero e meia largura/altura."
            )

    def clearance(self, x: float, y: float) -> float:
        """Signed distance inside the rounded cut outline."""
        dx = abs(x - self.width / 2) - (self.width / 2 - self.radius)
        dy = abs(y - self.height / 2) - (self.height / 2 - self.radius)
        return self.radius - hypot(max(dx, 0), max(dy, 0)) - min(max(dx, dy), 0)

    def contains(self, bounds: BoundingBox2d, clearance: float = 0.0) -> bool:
        return all(
            self.clearance(vertex.x, vertex.y) >= clearance
            for vertex in bounds.rect_vertices()
        )


def engraving_bounds(
    label: str,
    bounds: BoundingBox2d,
    outline: BoardOutline,
    openings: tuple[tuple[float, float], ...],
    hole_radius: float,
) -> None:
    if not bounds.has_data or not outline.contains(bounds, 1e-6):
        raise ValueError(f"{label} deve ficar dentro do contorno de corte da base.")

    # Compare the circle against the closest point of the engraving bounds.
    for x, y in openings:
        dx = max(bounds.extmin.x - x, 0, x - bounds.extmax.x)
        dy = max(bounds.extmin.y - y, 0, y - bounds.extmax.y)
        if hypot(dx, dy) <= hole_radius:
            raise ValueError(f"{label} interfere com um furo de montagem.")
