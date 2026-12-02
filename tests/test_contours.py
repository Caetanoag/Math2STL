from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import numpy as np
from ezdxf import bbox, readfile
from ezdxf.units import MM

from src.contours import CONTOUR_LAYER, ELEVATION_LAYER, surface_contours
from src.dxf_exporter import FITTING_CUT_LAYER
from src.main import export_project_contours
from src.project_settings import FittingOptions, ProjectSettings


class ContourTests(TestCase):
    def test_planar_and_radial_contours_match_known_surfaces(self) -> None:
        plane = ProjectSettings("f(x,y) = x", x_range=(-5, 5), num_points=51)
        curves = surface_contours(plane, 2)
        assert {curve.level for curve in curves} == {-4, -2, 0, 2, 4}
        for curve in curves:
            np.testing.assert_allclose(np.asarray(curve.vertices)[:, 0], curve.level)
        radial = ProjectSettings(
            "f(x,y) = x^2+y^2", x_range=(-3, 3), y_range=(-3, 3), num_points=61
        )
        circle = next(
            curve for curve in surface_contours(radial, 4) if curve.level == 4
        )
        assert circle.vertices[0] == circle.vertices[-1]
        np.testing.assert_allclose(
            np.linalg.norm(circle.vertices, axis=1), 2, atol=0.002
        )

    def test_separate_plate_scales_xy_and_engraves_labels(self) -> None:
        settings = ProjectSettings(
            "f(x,y) = x",
            x_range=(-2, 4),
            y_range=(1, 7),
            scale=(3, 2, 10),
            num_points=30,
        )
        with TemporaryDirectory() as directory:
            path = Path(directory) / "plate.dxf"
            export_project_contours(settings, path, 2, on_base=False, labels=True)
            drawing = readfile(path)
        assert drawing.units == MM
        space = drawing.modelspace()
        cuts = space.query('LWPOLYLINE[layer=="CORTE_EXTERNO"]')
        assert len(cuts) == 1
        bounds = bbox.extents(cuts)
        assert (bounds.size.x, bounds.size.y) == (28, 22)
        curves = space.query(f'LWPOLYLINE[layer=="{CONTOUR_LAYER}"]')
        xs = {round(curve.get_points("xy")[0][0], 6) for curve in curves}
        assert {11, 17} <= xs <= {5, 11, 17, 23}
        assert space.query(f'HATCH[layer=="{ELEVATION_LAYER}"]')
        assert not drawing.audit().has_errors

    def test_base_curves_leave_mounting_holes_clear(self) -> None:
        settings = ProjectSettings(
            "f(x,y) = x",
            x_range=(0, 20),
            y_range=(0, 20),
            num_points=31,
            fittings=FittingOptions(),
        )
        with TemporaryDirectory() as directory:
            path = Path(directory) / "base.dxf"
            export_project_contours(settings, path, 5, on_base=True, labels=False)
            drawing = readfile(path)
        space = drawing.modelspace()
        holes = space.query(f'CIRCLE[layer=="{FITTING_CUT_LAYER}"]')
        assert len(holes) == 4
        curves = space.query(f'LWPOLYLINE[layer=="{CONTOUR_LAYER}"]')
        x_five = [curve for curve in curves if curve.get_points("xy")[0][0] == 17]
        assert len(x_five) == 3
        for curve in x_five:
            values = [y for _, y in curve.get_points("xy")]
            for center in (51, 61):
                assert max(values) < center - 2.1 or min(values) > center + 2.1

    def test_empty_and_invalid_intervals(self) -> None:
        assert not surface_contours(ProjectSettings("f(x,y)=2", num_points=4), 1)
        settings = ProjectSettings("f(x,y)=x+1", x_range=(0, 2), num_points=4)
        assert not surface_contours(settings, 100)
        for interval in (0, float("nan"), 0.0001):
            with self.subTest(interval=interval), np.testing.assert_raises(ValueError):
                surface_contours(settings, interval)
