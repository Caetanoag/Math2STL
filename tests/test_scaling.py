from contextlib import chdir, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import numpy as np
import pyvista as pv
from ezdxf.filemanagement import readfile

from src.main import FittingOptions, generate_project_files


class ScalingTests(TestCase):
    def test_scaled_surface_pins_and_board_share_physical_coordinates(self) -> None:
        with (
            TemporaryDirectory() as directory,
            chdir(directory),
            redirect_stdout(StringIO()),
            patch("src.main.pv.Plotter") as plotter,
        ):
            unscaled = generate_project_files(
                "f(x,y) = x + 2*y", num_points=15, preview=False
            )
            output = generate_project_files(
                "f(x,y) = x + 2*y",
                x_range=(-4, 6),
                y_range=(2, 6),
                scale=(3, 5, 2),
                num_points=15,
                fittings=FittingOptions(),
            )
            model = pv.read(next(output.glob("*.stl")))
            dxf = readfile(next(output.glob("*.dxf")))
            assert unscaled != output
            assert next(unscaled.glob("*.stl")).is_file()

        np.testing.assert_allclose(model.bounds, (-12, 18, 10, 30, -5, 36))
        highest_point = model.points[model.points[:, 2].argmax()]
        np.testing.assert_allclose(highest_point, (18, 30, 36))

        holes = dxf.modelspace().query('CIRCLE[layer=="CORTE_ENCAIXES"]')
        centers = {(hole.dxf.center.x, hole.dxf.center.y) for hole in holes}
        assert centers == {(17, 51), (17, 61), (37, 51), (37, 61)}
        board, *_, assembled = [
            call.args[0] for call in plotter.return_value.add_mesh.call_args_list
        ]
        np.testing.assert_allclose(assembled.bounds, (12, 42, 46, 66, -3, 38))
        np.testing.assert_allclose(board.bounds[1:6:2], (54, 78, 0))
        for x, y in centers:
            board_hits, _ = board.ray_trace((x, y, 1), (x, y, -4))
            assert len(board_hits) == 0

    def test_unit_scale_preserves_one_millimeter_per_unit(self) -> None:
        with (
            TemporaryDirectory() as directory,
            chdir(directory),
            redirect_stdout(StringIO()),
        ):
            output = generate_project_files(
                "f(x,y) = x + 2*y",
                x_range=(-4, 6),
                y_range=(2, 6),
                num_points=10,
                preview=False,
            )
            model = pv.read(next(output.glob("*.stl")))

        np.testing.assert_allclose(model.bounds, (-4, 6, 2, 6, -2, 18))

    def test_invalid_scale_does_not_create_output(self) -> None:
        with TemporaryDirectory() as directory, chdir(directory):
            for scale in ((0, 1, 1), (1, -1, 1), (1, 1, float("inf"))):
                with self.subTest(scale=scale), np.testing.assert_raises(ValueError):
                    generate_project_files("f(x,y) = x + y", scale=scale, preview=False)
            assert not Path("equations").exists()
