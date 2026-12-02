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
from src.main import SurfaceOutputOptions, build_parametric_project, main
from src.parametric import ParametricSurface, build_parametric
from src.project_settings import FittingOptions
from src.stl_exporter import VOLUME_MM3

SPHERE = ParametricSurface(
    ("20*sin(u)*cos(v)", "20*sin(u)*sin(v)", "20*cos(u)"), samples=(17, 41)
)
DISK = ParametricSurface(
    ("20*u*cos(v)", "20*u*sin(v)", "5*u"), u_range=(0, 1), samples=(12, 41), thickness=2
)


class ParametricTests(TestCase):
    def test_sphere_poles_and_periodic_seam_make_one_scaled_solid(self) -> None:
        result = build_parametric(SPHERE, (2, 1, 3))
        assert result.mesh.n_open_edges == 0
        assert result.mesh.n_points == 15 * 40 + 2
        np.testing.assert_allclose(result.mesh.bounds, (-40, 40, -20, 20, -60, 60))
        expected = 4 / 3 * pi * 40 * 20 * 60
        assert float(result.mesh.field_data[VOLUME_MM3][0]) / expected > 0.97

    def test_torus_has_two_periodic_boundaries(self) -> None:
        torus = ParametricSurface(
            ("(20+5*cos(u))*cos(v)", "(20+5*cos(u))*sin(v)", "5*sin(u)"),
            u_range=(0, 2 * pi),
            samples=(21, 33),
            periodic=(True, True),
        )
        mesh = build_parametric(torus).mesh
        assert mesh.n_open_edges == 0
        assert mesh.n_points == 20 * 32

    def test_disk_keeps_nonrectangular_guide_and_matching_holes(self) -> None:
        project = build_parametric_project(
            DISK, SurfaceOutputOptions(fittings=FittingOptions())
        )
        assert project.drawing is not None
        assert project.model.n_open_edges == 0
        space = project.drawing.modelspace()
        guide = space.query('LWPOLYLINE[layer=="GUIA_POSICAO"]').first
        assert guide is not None
        assert len(guide) == 40
        assembly = project.assembly()
        assert assembly.board is not None
        holes = space.query(f'CIRCLE[layer=="{FITTING_CUT_LAYER}"]')
        assert len(holes) == 4
        for hole in holes:
            x, y, _ = hole.dxf.center
            intersections, _ = assembly.board.ray_trace((x, y, 0.1), (x, y, -3.1))
            assert len(intersections) == 0
            model_hits, _ = assembly.model.ray_trace((x, y, -3.1), (x, y, 0.1))
            np.testing.assert_allclose(model_hits[0, 2], -3.0)

    def test_invalid_seam_open_surface_and_nonreal_coordinate(self) -> None:
        errors = (
            (replace(SPHERE, v_range=(0, pi)), "costura"),
            (replace(DISK, thickness=None), "espessura"),
            (replace(SPHERE, coordinates=("sqrt(-u)", "v", "u")), "domínio real"),
        )
        for spec, error in errors:
            with (
                self.subTest(spec=spec),
                np.testing.assert_raises_regex(ValueError, error),
            ):
                build_parametric(spec)

    def test_cli_exports_without_interactive_prompts(self) -> None:
        args = [
            "math2stl",
            "--parametric",
            *SPHERE.coordinates,
            "--periodic-v",
            "--uv-samples",
            "17",
            "41",
            "--no-preview",
        ]
        with TemporaryDirectory() as folder, chdir(folder), redirect_stdout(StringIO()):
            with patch("sys.argv", args):
                main()
            assert len(list(Path("equations").rglob("parametric.stl"))) == 1
