from contextlib import chdir, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import numpy as np
import pyvista as pv
import sympy as sp

from src.main import FittingOptions, generate_project_files
from src.mesh_geometry import validate_closed_solid
from src.stl_exporter import export_stl_pyvista


def _tetrahedron() -> pv.PolyData:
    points = np.array([(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1)], dtype=float)
    faces = [3, 0, 2, 1, 3, 0, 1, 3, 3, 0, 3, 2, 3, 1, 2, 3]
    return pv.PolyData(points, faces=faces)


class MeshValidationTests(TestCase):
    def test_open_and_non_manifold_edges_have_separate_diagnostics(self) -> None:
        tetrahedron = _tetrahedron()
        non_manifold = pv.PolyData(
            np.vstack((tetrahedron.points, [0, -1, 0])),
            faces=np.append(tetrahedron.faces, [3, 0, 1, 4]),
        )
        with np.testing.assert_raises_regex(ValueError, "2 arestas abertas.*1 aresta"):
            validate_closed_solid(non_manifold, "Malha")

        opened = pv.Plane(i_resolution=1, j_resolution=1).triangulate()
        with np.testing.assert_raises_regex(ValueError, "4 arestas abertas.*0 arestas"):
            validate_closed_solid(opened, "Malha")

    def test_degenerate_triangles_are_rejected_even_for_closed_topology(self) -> None:
        mesh = _tetrahedron()
        points = np.asarray(mesh.points).copy()
        points[2] = (2, 0, 0)
        mesh.points = points
        assert mesh.is_manifold
        with np.testing.assert_raises_regex(ValueError, "triângulos degenerados"):
            validate_closed_solid(mesh, "Malha")

    def test_shells_that_touch_only_at_one_vertex_are_disconnected(self) -> None:
        first = _tetrahedron()
        second = _tetrahedron()
        second.points = -second.points
        touching = pv.merge([first, second], merge_points=True)
        assert touching.n_points == 7
        assert touching.connectivity("largest").n_cells == touching.n_cells
        with np.testing.assert_raises_regex(ValueError, "2 componentes"):
            validate_closed_solid(touching, "Malha")

    def test_inconsistent_and_inward_winding_are_rejected(self) -> None:
        mesh = _tetrahedron()
        np.testing.assert_allclose(validate_closed_solid(mesh, "Malha"), 1 / 6)

        faces = mesh.faces.reshape(-1, 4).copy()
        faces[0, 1:] = faces[0, 1:][::-1]
        mesh.faces = faces.ravel()
        with np.testing.assert_raises_regex(ValueError, "orientação inconsistente"):
            validate_closed_solid(mesh, "Malha")

        mesh = _tetrahedron()
        faces = mesh.faces.reshape(-1, 4).copy()
        faces[:, 1:] = faces[:, 1:][:, ::-1]
        mesh.faces = faces.ravel()
        with np.testing.assert_raises_regex(ValueError, "orientadas para dentro"):
            validate_closed_solid(mesh, "Malha")

    def test_export_does_not_overwrite_a_file_if_geometry_fails_validation(
        self,
    ) -> None:
        with TemporaryDirectory() as directory:
            path = Path(directory) / "model.stl"
            path.write_bytes(b"existing STL")
            opened = pv.Plane().triangulate()
            with (
                patch("src.stl_exporter.pv.merge", return_value=opened),
                np.testing.assert_raises_regex(ValueError, "arestas abertas"),
            ):
                export_stl_pyvista(sp.Integer(0), ["x", "y"], str(path), num_points=4)
            assert path.read_bytes() == b"existing STL"

    def test_report_includes_actual_stl_dimensions_and_pin_volume(self) -> None:
        summaries: list[str] = []
        with (
            TemporaryDirectory() as directory,
            chdir(directory),
            redirect_stdout(StringIO()),
        ):
            output = generate_project_files(
                "f(x,y) = 0",
                x_range=(0, 10),
                y_range=(0, 10),
                scale=(2, 3, 4),
                num_points=15,
                fittings=FittingOptions(),
                preview=False,
                report_measurements=summaries.append,
            )
            saved_mesh = pv.read(next(output.glob("*.stl")))

        assert isinstance(saved_mesh, pv.PolyData)
        volume = validate_closed_solid(saved_mesh, "STL")
        np.testing.assert_allclose(
            volume, 20 * 30 * 2 + 4 * np.pi * 2**2 * 3, rtol=3e-4
        )
        (summary,) = summaries
        assert "20 × 30 × 5 mm" in summary
        assert f"{volume:.4g} mm³" in summary
