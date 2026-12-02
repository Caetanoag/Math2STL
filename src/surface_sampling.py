import numpy as np
import sympy as sp
from numpy.typing import NDArray

from src.parser import parse_equation
from src.project_files import MAX_RESOLUTION
from src.project_settings import ProjectSettings
from src.surface_domain import sample_mathematical_heights


def sample_project_surface(
    settings: ProjectSettings,
) -> tuple[NDArray[np.float64], NDArray[np.float64], NDArray[np.float64]]:
    """Sample the top surface in mathematical units, with the project's clipping."""
    _, variables, expression, _, _ = parse_equation(settings.equation)
    if len(variables) != 2:
        raise ValueError("Informe uma equação de duas variáveis.")
    if not 2 <= settings.num_points <= MAX_RESOLUTION:
        raise ValueError(f"A resolução deve estar entre 2 e {MAX_RESOLUTION}.")
    x, y = (sp.Symbol(variable) for variable in variables)
    z = sample_mathematical_heights(
        expression,
        (x, y),
        settings.x_range,
        settings.y_range,
        settings.num_points,
        settings.height_limits,
    )
    return (
        np.linspace(*settings.x_range, settings.num_points),
        np.linspace(*settings.y_range, settings.num_points),
        z,
    )
