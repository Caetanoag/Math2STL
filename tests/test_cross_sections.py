from contextlib import chdir, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import numpy as np
from ezdxf.filemanagement import readfile
from ezdxf.units import MM

from src.cross_sections import CONTACT_LAYER, PROFILE_LAYER, SectionPlane, cross_section
from src.main import main
from src.project_files import save_project_file
from src.project_settings import ProjectSettings


class CrossSectionTests(TestCase):
    def test_vertical_section_matches_scaled_analytical_profile(self) -> None:
        settings = ProjectSettings(
            "f(x,y)=2*y",
            x_range=(-2, 2),
            y_range=(-3, 3),
            scale=(2, 3, 4),
            num_points=15,
        )
        section = cross_section(settings, SectionPlane(1, 0, 0, 0.25))
        assert len(section.paths) == 1
        profile = section.paths[0]
        np.testing.assert_allclose(profile[:, 0], 0.5, atol=1e-8)
        np.testing.assert_allclose(profile[:, 2], profile[:, 1] * 8 / 3, atol=1e-6)
        np.testing.assert_allclose([profile[:, 1].min(), profile[:, 1].max()], [-9, 9])
        assert section.plane is not None
        assert section.profile_mesh.n_lines == 1
        assert section.profile_mesh.n_verts == 0
        drawing = section.drawing()
        assert drawing.units == MM
        path = drawing.modelspace().query(f'LWPOLYLINE[layer=="{PROFILE_LAYER}"]').first
        assert path is not None
        np.testing.assert_allclose(path.get_points("xy"), profile[:, 1:], atol=1e-6)

    def test_oblique_math_plane_maps_to_physical_coordinates(self) -> None:
        settings = ProjectSettings(
            "f(x,y)=x+y",
            x_range=(-2, 2),
            y_range=(-2, 2),
            scale=(2, 3, 4),
            num_points=12,
        )
        section = cross_section(settings, SectionPlane(1, 1, 1, 2))
        assert len(section.paths) == 1
        profile = section.paths[0]
        np.testing.assert_allclose(profile @ (0.5, 1 / 3, 0.25), 2, atol=1e-7)
        assert section.plane is not None
        np.testing.assert_allclose(
            section.plane.points @ (0.5, 1 / 3, 0.25), 2, atol=1e-6
        )

    def test_tangent_empty_and_disconnected_profiles(self) -> None:
        bowl = ProjectSettings(
            "f(x,y)=x^2+y^2+0.1", x_range=(-2, 2), y_range=(-2, 2), num_points=9
        )
        tangent = cross_section(bowl, SectionPlane(0, 0, 1, 0.1))
        assert not tangent.paths
        np.testing.assert_allclose(tangent.contacts, [[0, 0, 0.1]])
        assert tangent.profile_mesh.n_verts == 1
        assert tangent.drawing().modelspace().query(f'POINT[layer=="{CONTACT_LAYER}"]')
        empty = cross_section(bowl, SectionPlane(0, 0, 1, -70))
        assert not empty.paths
        assert len(empty.contacts) == 0
        assert empty.profile_mesh.n_points == 0
        assert not len(empty.drawing().modelspace())
        trough = ProjectSettings(
            "f(x,y)=x^2", x_range=(-2, 2), y_range=(-2, 2), num_points=9
        )
        separate = cross_section(trough, SectionPlane(0, 0, 1, 1))
        assert len(separate.paths) == 2
        assert {path[0, 0] for path in separate.paths} == {-1, 1}

    def test_coplanar_region_exports_only_its_boundary(self) -> None:
        flat = ProjectSettings(
            "f(x,y)=0", x_range=(-2, 2), y_range=(-2, 2), num_points=9
        )
        section = cross_section(flat, SectionPlane(0, 0, 1, 0))
        assert len(section.paths) == 1
        boundary = section.paths[0]
        np.testing.assert_array_equal(boundary[0], boundary[-1])
        np.testing.assert_array_equal(np.abs(boundary[:, :2]).max(axis=1), 2)
        profile = section.drawing().modelspace().query("LWPOLYLINE").first
        assert profile is not None
        assert profile.closed

    def test_cli_exports_a_section_from_a_saved_project(self) -> None:
        settings = ProjectSettings("f(x,y)=x+y", num_points=9)
        with TemporaryDirectory() as directory, chdir(directory):
            save_project_file(Path("project.json"), settings)
            args = [
                "math2stl",
                "--project",
                "project.json",
                "--section",
                "profile.dxf",
                "--section-plane",
                "1",
                "0",
                "0",
                "2",
            ]
            with patch("sys.argv", args), redirect_stdout(StringIO()):
                main()
            drawing = readfile("profile.dxf")
            assert not drawing.audit().has_errors
            assert drawing.modelspace().query(f'LWPOLYLINE[layer=="{PROFILE_LAYER}"]')
            assert not Path("equations").exists()

    def test_rejects_invalid_plane_coefficients(self) -> None:
        for plane in (SectionPlane(0, 0, 0, 1), SectionPlane(1, 0, 0, float("inf"))):
            with self.subTest(plane=plane), np.testing.assert_raises(ValueError):
                plane.normalized()
