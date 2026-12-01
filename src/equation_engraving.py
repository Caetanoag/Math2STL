from typing import cast
from warnings import warn

import numpy as np
import sympy as sp
from ezdxf import path as dxf_path
from ezdxf.math import Matrix44
from matplotlib.font_manager import FontProperties
from matplotlib.path import Path as MatplotlibPath
from matplotlib.textpath import TextToPath
from numpy.typing import NDArray

from src.parser import parse_equation


def _equation_mathtext(equation: str) -> str:
    name, variables, expression, _, _ = parse_equation(equation)
    lhs = sp.Function(name)(*(sp.Symbol(variable) for variable in variables))
    notation = sp.latex(sp.Eq(lhs, expression, evaluate=False), order="none")
    return f"${notation}$"


def _render_outline(equation: str) -> MatplotlibPath:
    engine = TextToPath()
    font = FontProperties(family="DejaVu Sans", math_fontfamily="stix")
    try:
        vertices, codes = engine.get_text_path(
            font, _equation_mathtext(equation), ismath=True
        )
    except (ValueError, RecursionError, NotImplementedError, KeyError):
        warn(
            "Notação matemática incompatível com a gravação. "
            "O DXF usará a equação digitada como texto vetorizado.",
            stacklevel=3,
        )
        try:
            vertices, codes = engine.get_text_path(font, equation, ismath=False)
        except (ValueError, RecursionError) as fallback_error:
            raise ValueError(
                "Não foi possível vetorizar a equação."
            ) from fallback_error
    return MatplotlibPath(vertices, codes, readonly=True)


def fit_equation_paths(
    equation: str,
    center_xy: tuple[float, float],
    max_size_mm: tuple[float, float],
) -> list[dxf_path.Path]:
    """Fit the closed equation contours inside the box with a uniform scale."""
    outline = _render_outline(equation)
    polygons = cast(list[NDArray[np.float64]], outline.to_polygons())
    contours = [
        dxf_path.from_vertices(((float(x), float(y)) for x, y in ring), close=True)
        for ring in polygons
        if len(ring) >= 4
    ]
    bounds = dxf_path.bbox(contours)
    if not bounds.has_data or min(bounds.size.x, bounds.size.y) <= 0:
        raise ValueError("A equação não possui contornos válidos para gravação.")

    scale = min(max_size_mm[0] / bounds.size.x, max_size_mm[1] / bounds.size.y)
    transform = Matrix44.chain(
        Matrix44.translate(-bounds.center.x, -bounds.center.y, 0),
        Matrix44.scale(scale, scale, 1),
        Matrix44.translate(*center_xy, 0),
    )
    return [contour.transform(transform) for contour in contours]
