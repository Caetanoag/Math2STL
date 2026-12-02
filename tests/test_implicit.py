from contextlib import chdir, redirect_stdout
from dataclasses import replace
from io import StringIO
from math import pi
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import numpy as np

from src.dxf_exporter import FITTING_CUT_LAYER
from src.implicit import ImplicitSurface, build_implicit
from src.main import SurfaceOutputOptions, build_implicit_project, main
from src.project_settings import FittingOptions
from src.stl_exporter import VOLUME_MM3

SPHERE = ImplicitSurface("x^2+y^2+z^2=225", samples=(41, 37, 43))


class ImplicitTests(TestCase):
    def test_sphere_equality_has_expected_bounds_and_scaled_volume(self) -> None:
        result = build_implicit(SPHERE, (2, 1, 1.5))
        assert result.mesh.n_open_edges == 0
        np.testing.assert_allclose(
            result.mesh.bounds, (-30, 30, -15, 15, -22.5, 22.5), atol=0.05
        )
        expected = 4 / 3 * pi * 30 * 15 * 22.5
        assert float(result.mesh.field_data[VOLUME_MM3][0]) / expected > 0.98

    def test_flat_bottom_has_four_matching_mounting_holes(self) -> None:
        box = replace(SPHERE, expression="Max(abs(x)-15,abs(y)-15,abs(z)-6)")
        project = build_implicit_project(
            box, SurfaceOutputOptions(fittings=FittingOptions())
        )
        assert project.drawing is not None
        holes = project.drawing.modelspace().query(
            f'CIRCLE[layer=="{FITTING_CUT_LAYER}"]'
        )
        assert len(holes) == 4
        assert project.model.n_open_edges == 0
        scene = project.assembly()
        assert scene.board is not None
        for hole in holes:
            x, y, _ = hole.dxf.center
            board_hits, _ = scene.board.ray_trace((x, y, -3.1), (x, y, 0.1))
            assert len(board_hits) == 0
            model_hits, _ = scene.model.ray_trace((x, y, -3.1), (x, y, 0.1))
            np.testing.assert_allclose(model_hits[0, 2], -3.0)

    def test_rejects_unbounded_or_invalid_surface(self) -> None:
        for spec, message in (
            (replace(SPHERE, expression="x^2+y^2+z^2+1"), "nível zero"),
            (replace(SPHERE, x_range=(-5, 5)), "limite de amostragem"),
            (replace(SPHERE, x_range=(0, 0)), "domínio X"),
            (replace(SPHERE, samples=(500, 10, 10)), "amostras"),
            (replace(SPHERE, expression="1/(z-0.13)^2"), "descontinuidade"),
        ):
            with (
                self.subTest(spec=spec),
                np.testing.assert_raises_regex(ValueError, message),
            ):
                build_implicit(spec)
        with np.testing.assert_raises_regex(ValueError, "plana"):
            build_implicit(SPHERE, with_base=True)

    def test_cli_exports_closed_implicit_surface(self) -> None:
        args = [
            "math2stl",
            "--implicit",
            SPHERE.expression,
            "--xyz-samples",
            "20",
            "21",
            "22",
            "--no-preview",
        ]
        with TemporaryDirectory() as folder, chdir(folder), redirect_stdout(StringIO()):
            with patch("sys.argv", args):
                main()
            assert len(list(Path("equations").rglob("implicit.stl"))) == 1
            assert not list(Path("equations").rglob("*.dxf"))
