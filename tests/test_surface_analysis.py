from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import numpy as np
import sympy as sp

from src.main import main
from src.project_files import save_project_file
from src.project_settings import ProjectSettings
from src.surface_analysis import analysis_meshes, analyze_surface


class SurfaceAnalysisTests(TestCase):
    def test_symbolic_gradient_and_classification(self) -> None:
        for equation, classification in (
            ("f(u,v)=(u-2)^2+3*(v+1)^2", "mínimo local"),
            ("f(u,v)=-(u-2)^2-3*(v+1)^2", "máximo local"),
            ("f(u,v)=(u-2)^2-3*(v+1)^2", "sela"),
            ("f(u,v)=(u-2)^4+(v+1)^2", "classificação inconclusiva"),
        ):
            settings = ProjectSettings(equation, x_range=(-5, 5), y_range=(-5, 5))
            result = analyze_surface(settings)
            with self.subTest(equation=equation):
                assert len(result.points) == 1
                critical = result.points[0]
                assert critical.coordinates == (2, -1)
                assert critical.exact
                assert critical.classification == classification
                at_critical = dict(
                    zip(result.variables, critical.coordinates, strict=True)
                )
                assert tuple(part.subs(at_critical) for part in result.gradient) == (
                    0,
                    0,
                )

    def test_tangent_plane_and_preview_honor_spatial_scales(self) -> None:
        settings = ProjectSettings(
            "f(x,y)=x^2+2*y^2",
            num_points=17,
            x_range=(-2, 2),
            y_range=(-2, 2),
            scale=(2, 3, 4),
            height_limits=(0, 0.5),
        )
        result = analyze_surface(settings, (1, 1))
        assert result.tangent is not None
        x, y = result.variables
        assert sp.expand(result.tangent.equation) == 2 * x + 4 * y - 3
        surface, plane, markers = analysis_meshes(settings, result)
        assert plane is not None
        assert surface.bounds.z_max == 48
        px, py, pz = np.asarray(plane.points).T
        np.testing.assert_allclose(pz / 4, px + 4 * py / 3 - 3)
        np.testing.assert_allclose(markers.points, [[0, 0, 0], [2, 3, 12]])

    def test_numerical_search_and_inconclusive_stationary_sets(self) -> None:
        result = analyze_surface(
            ProjectSettings("f(x,y)=sin(x)+sin(y)", x_range=(-2, 2), y_range=(-2, 2))
        )
        assert len(result.points) == 4
        assert all(not point.exact for point in result.points)
        assert {point.classification for point in result.points} == {
            "sela",
            "máximo local",
            "mínimo local",
        }
        continuum = analyze_surface(ProjectSettings("f(x,y)=x^2"))
        assert not continuum.points
        assert "inconclusivo" in continuum.method

    def test_tangent_rejects_nondifferentiability_and_outside_domain(self) -> None:
        settings = ProjectSettings("f(x,y)=abs(x)+y")
        with np.testing.assert_raises_regex(ValueError, "não é definido"):
            analyze_surface(settings, (0, 3))
        with np.testing.assert_raises_regex(ValueError, "domínios"):
            analyze_surface(settings, (33, 3))

    def test_cli_reports_from_a_saved_project(self) -> None:
        with TemporaryDirectory() as directory:
            path = Path(directory) / "test.json"
            save_project_file(path, ProjectSettings("f(x,y)=x^2+y^2"))
            args = [
                "math2stl",
                "--project",
                str(path),
                "--analyze",
                "--tangent-at",
                "1",
                "1",
            ]
            with patch("sys.argv", args), redirect_stdout(StringIO()) as output:
                main()
            assert "mínimo local (exato)" in output.getvalue()
            assert "Plano tangente" in output.getvalue()
