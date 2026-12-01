from contextlib import chdir, redirect_stdout
from dataclasses import replace
from io import StringIO
from math import isclose
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import numpy as np
import pyvista as pv
from ezdxf.filemanagement import readfile

from src.dxf_exporter import FITTING_CUT_LAYER, load_dxf_for_preview
from src.main import FittingOptions, generate_project_files

EQUATION = "f(x, y) = x + y"
X_RANGE = (-13.0, 19.0)
Y_RANGE = (7.0, 34.0)


class FittingTests(TestCase):
    def test_pins_align_with_through_holes_without_covering_their_roots(self) -> None:
        with (
            TemporaryDirectory() as directory,
            chdir(directory),
            redirect_stdout(StringIO()),
            patch("src.main.pv.Plotter") as plotter,
        ):
            output = generate_project_files(
                EQUATION,
                x_range=X_RANGE,
                y_range=Y_RANGE,
                num_points=30,
                fittings=FittingOptions(),
                mdf_thickness=4.7,
            )
            dxf = readfile(next(output.glob("*.dxf")))
            holes = list(
                dxf.modelspace().query(f'CIRCLE[layer=="{FITTING_CUT_LAYER}"]')
            )
            stl = pv.read(next(output.glob("*.stl")))

        assert stl.is_manifold
        assert stl.connectivity("largest").n_cells == stl.n_cells
        assert not dxf.audit().has_errors
        assert "CORTE_EXTERNO" in dxf.layers
        assert "GUIA_POSICAO" in dxf.layers
        assert len(holes) == 4
        centers = {(hole.dxf.center.x, hole.dxf.center.y) for hole in holes}
        assert centers == {(17, 51), (17, 68), (39, 51), (39, 68)}

        meshes = [call.args[0] for call in plotter.return_value.add_mesh.call_args_list]
        board, *_, assembled_model = meshes
        assert board.is_manifold
        assert board.bounds.z_max == 0
        assert isclose(board.bounds.z_min, -4.7, abs_tol=1e-5)
        assert isclose(assembled_model.bounds.z_min, -4.7, abs_tol=1e-5)
        assert np.any(assembled_model.points[:, 2] == 0)
        tips = assembled_model.points[np.isclose(assembled_model.points[:, 2], -4.7)]

        for hole in holes:
            with self.subTest(center=hole.dxf.center):
                assert isclose(hole.dxf.radius, 2.1)
                x, y, _ = hole.dxf.center
                radii = np.linalg.norm(tips[:, :2] - (x, y), axis=1)
                pin_radii = radii[radii < hole.dxf.radius]
                assert len(pin_radii) > 0
                np.testing.assert_allclose(pin_radii, 2.0, atol=1e-5)
                # An off-axis ray avoids a circle's triangulation vertices.
                start, end = (x + 0.4, y + 0.2, 100), (x + 0.4, y + 0.2, -10)
                board_hits, _ = board.ray_trace(start, end)
                pin_hits, _ = assembled_model.ray_trace(start, end)
                assert len(board_hits) == 0
                assert len(pin_hits) == 2
                assert isclose(float(pin_hits[-1, 2]), -4.7, abs_tol=1e-5)

        board_hits, _ = board.ray_trace((30, 60, 1), (30, 60, -10))
        np.testing.assert_allclose(board_hits[:, 2], [0, -4.7], atol=1e-6)

    def test_optional_pins_preserve_the_surface_and_allow_a_custom_height(self) -> None:
        with (
            TemporaryDirectory() as directory,
            chdir(directory),
            redirect_stdout(StringIO()),
        ):
            output = generate_project_files(EQUATION, num_points=20, preview=False)
            dxf_path = str(next(output.glob("*.dxf")))
            plain = pv.read(next(output.glob("*.stl")))
            assert FITTING_CUT_LAYER not in readfile(dxf_path).layers
            plain_board, _ = load_dxf_for_preview(dxf_path)
            assert plain_board is not None
            hits, _ = plain_board.ray_trace((17, 51, 1), (17, 51, -4))
            assert len(hits) == 2

            generate_project_files(
                EQUATION,
                num_points=20,
                preview=False,
                fittings=FittingOptions(pin_height=1.5, diametral_clearance=0),
            )
            pinned = pv.read(next(output.glob("*.stl")))

        root_z = plain.bounds.z_min
        assert isclose(pinned.bounds.z_min, root_z - 1.5)
        np.testing.assert_array_equal(
            np.unique(pinned.points[pinned.points[:, 2] > root_z], axis=0),
            np.unique(plain.points[plain.points[:, 2] > root_z], axis=0),
        )

    def test_coarse_surface_can_be_closed_with_custom_pins(self) -> None:
        with (
            TemporaryDirectory() as directory,
            chdir(directory),
            redirect_stdout(StringIO()),
        ):
            output = generate_project_files(
                EQUATION,
                x_range=(13.5, 85.56344770685295),
                y_range=(-23.3, 48.84062882346674),
                num_points=3,
                fittings=FittingOptions(
                    pin_diameter=5.993371916920777,
                    diametral_clearance=1.0034858449749746,
                    edge_offset=5.260807516947789,
                ),
                mdf_thickness=0.9,
                preview=False,
            )
            mesh = pv.read(next(output.glob("*.stl")))
            board, _ = load_dxf_for_preview(str(next(output.glob("*.dxf"))), 0.9)

        assert mesh.is_manifold
        assert board is not None
        assert board.is_manifold

    def test_invalid_dimensions_produce_no_files(self) -> None:
        options = FittingOptions()
        cases = (
            (replace(options, pin_diameter=-1), X_RANGE, 3),
            (replace(options, pin_height=0), X_RANGE, 3),
            (replace(options, diametral_clearance=-0.1), X_RANGE, 3),
            (replace(options, edge_offset=2), X_RANGE, 3),
            (options, (0, 14), 3),
            (options, X_RANGE, float("nan")),
        )
        with TemporaryDirectory() as directory, chdir(directory):
            for fitting, x_range, thickness in cases:
                with (
                    self.subTest(fitting=fitting, x_range=x_range, thickness=thickness),
                    np.testing.assert_raises(ValueError),
                ):
                    generate_project_files(
                        EQUATION,
                        x_range=x_range,
                        preview=False,
                        fittings=fitting,
                        mdf_thickness=thickness,
                    )
            assert not list(Path(directory).iterdir())
