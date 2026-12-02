from contextlib import chdir, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import numpy as np
from ezdxf import bbox
from ezdxf.filemanagement import readfile

from src.axis_engraving import AxisTick, coordinate_ticks
from src.dxf_exporter import (
    AXIS_ENGRAVING_LAYER,
    export_mdf_base_dxf,
    load_dxf_for_preview,
)
from src.main import FittingOptions, generate_project_files


class AxisEngravingTests(TestCase):
    def test_ticks_use_mathematical_values_in_domains_without_zero(self) -> None:
        assert coordinate_ticks((0.1, 0.3), 0.1) == (
            AxisTick(0.0, "0.1"),
            AxisTick(0.5, "0.2"),
            AxisTick(1.0, "0.3"),
        )
        assert coordinate_ticks((-7, -1), 3) == (
            AxisTick(1 / 6, "-6"),
            AxisTick(4 / 6, "-3"),
        )
        assert coordinate_ticks((1, 2), 5) == (AxisTick(0.0, "1"),)

    def test_invalid_and_excessive_intervals_are_rejected(self) -> None:
        for step in (0, -1, float("inf"), float("nan"), 0.001):
            with self.subTest(step=step), np.testing.assert_raises(ValueError):
                coordinate_ticks((-1, 1), step)

    def test_scaled_axes_stay_outside_the_footprint_and_use_vector_labels(self) -> None:
        with (
            TemporaryDirectory() as directory,
            chdir(directory),
            redirect_stdout(StringIO()),
        ):
            project = generate_project_files(
                "f(x,y) = x + y",
                x_range=(2, 10),
                y_range=(-9, -3),
                scale=(3, 4, 1),
                num_points=8,
                fittings=FittingOptions(),
                logo_dxf_path=None,
                axis_intervals=(4, 3),
                preview=False,
            )
            path = next(project.glob("*.dxf"))
            document = readfile(path)
            board, engravings = load_dxf_for_preview(str(path))

        modelspace = document.modelspace()
        lines = modelspace.query(f'LINE[layer=="{AXIS_ENGRAVING_LAYER}"]')
        # Model footprint spans x=12..36 and y=46..70 after scaling.
        np.testing.assert_allclose(
            [(line.dxf.start.x, line.dxf.start.y) for line in lines],
            [
                (12, 72.16),
                (18, 72.16),
                (30, 72.16),
                (9.84, 46),
                (9.84, 46),
                (9.84, 58),
                (9.84, 70),
            ],
        )
        np.testing.assert_allclose(
            [(line.dxf.end.x, line.dxf.end.y) for line in lines],
            [
                (36, 72.16),
                (18, 74.2),
                (30, 74.2),
                (9.84, 70),
                (7.8, 46),
                (7.8, 58),
                (7.8, 70),
            ],
        )
        labels = modelspace.query(f'HATCH[layer=="{AXIS_ENGRAVING_LAYER}"]')
        assert labels
        for label in labels:
            bounds = bbox.extents([label])
            assert 0 < bounds.extmin.x < bounds.extmax.x < 48
            assert 0 < bounds.extmin.y < bounds.extmax.y < 82
            assert bounds.extmin.y > 74.2 or bounds.extmax.x < 7.8
        assert not document.audit().has_errors
        assert board is not None
        assert engravings.n_lines > 0

    def test_default_export_has_no_axis_engraving(self) -> None:
        with (
            TemporaryDirectory() as directory,
            chdir(directory),
            redirect_stdout(StringIO()),
        ):
            project = generate_project_files(
                "f(x,y) = x",
                num_points=4,
                logo_dxf_path=None,
                preview=False,
            )
            document = readfile(next(project.glob("*.dxf")))
        assert AXIS_ENGRAVING_LAYER not in document.layers

    def test_crowded_labels_are_omitted_without_losing_ticks(self) -> None:
        with TemporaryDirectory() as directory:
            path = Path(directory) / "crowded.dxf"
            export_mdf_base_dxf(
                "f(x,y) = x",
                output_path=str(path),
                model_size_mm=(9, 20),
                axis_ticks=(coordinate_ticks((0, 9), 1), ()),
            )
            document = readfile(path)

        modelspace = document.modelspace()
        assert len(modelspace.query(f'LINE[layer=="{AXIS_ENGRAVING_LAYER}"]')) == 12
        labels = modelspace.query(f'HATCH[layer=="{AXIS_ENGRAVING_LAYER}"]')
        assert 1 < len(labels) < 10
        bounds = [bbox.extents([label]) for label in labels]
        assert all(
            a.extmax.x < b.extmin.x for a, b in zip(bounds, bounds[1:], strict=False)
        )
