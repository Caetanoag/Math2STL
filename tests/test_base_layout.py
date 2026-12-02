from contextlib import chdir, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import numpy as np
from ezdxf import bbox, new, readfile

from src.base_layout import BaseOptions
from src.dxf_exporter import (
    FITTING_CUT_LAYER,
    LOGO_LAYER,
    TEXT_LAYER,
    export_mdf_base_dxf,
)
from src.main import FittingOptions, generate_project_files

EQUATION = "f(x,y) = x + y"


class BaseLayoutTests(TestCase):
    def test_custom_board_aligns_preview_holes_and_engraving(self) -> None:
        with (
            TemporaryDirectory() as directory,
            chdir(directory),
            redirect_stdout(StringIO()),
            patch("src.main.pv.Plotter") as plotter,
        ):
            logo = new()
            logo.layers.add("CORTE_EXTERNO")
            source = logo.blocks.new("Artwork")
            source.add_circle((0, 0), 2, dxfattribs={"layer": "CORTE_EXTERNO"})
            logo.modelspace().add_blockref("Artwork", (12, 5))
            logo.saveas("custom.dxf")

            output = generate_project_files(
                EQUATION,
                x_range=(-5, 5),
                y_range=(2, 12),
                scale=(2, 3, 1),
                num_points=8,
                fittings=FittingOptions(),
                logo_dxf_path="custom.dxf",
                base_options=BaseOptions(
                    margin_mm=8,
                    footer_height_mm=24,
                    corner_radius_mm=6,
                    equation_center_mm=(15, 24),
                    logo_center_mm=(24, 10),
                    draw_ranges=False,
                    draw_model_guide=False,
                ),
            )
            document = readfile(next(output.glob("*.dxf")))

        space = document.modelspace()
        outline = space.query('LWPOLYLINE[layer=="CORTE_EXTERNO"]').first
        bounds = bbox.extents([outline])
        np.testing.assert_allclose((bounds.size.x, bounds.size.y), (36, 70))
        np.testing.assert_allclose(outline.get_points("xy")[0], (6, 0))
        assert not space.query('*[layer=="GUIA_POSICAO"]')

        holes = space.query(f'CIRCLE[layer=="{FITTING_CUT_LAYER}"]')
        assert {(hole.dxf.center.x, hole.dxf.center.y) for hole in holes} == {
            (13, 37),
            (13, 57),
            (23, 37),
            (23, 57),
        }
        engravings = space.query(f'*[layer=="{TEXT_LAYER}"]')
        equation_bounds = bbox.extents(engravings)
        np.testing.assert_allclose(tuple(equation_bounds.center), (15, 24, 0))

        insert = space.query(f'INSERT[layer=="{LOGO_LAYER}"]').first
        assert tuple(insert.dxf.insert) == (24, 10, 0)
        assert {entity.dxf.layer for entity in insert.block()} == {"0"}
        assert not document.audit().has_errors

        board, engraved_lines, model = [
            call.args[0] for call in plotter.return_value.add_mesh.call_args_list
        ]
        np.testing.assert_allclose(board.bounds, (0, 36, 0, 70, -3, 0), atol=1e-5)
        np.testing.assert_allclose(model.bounds[:4], (8, 28, 32, 62))
        assert engraved_lines.n_lines > 0

    def test_disabling_engraving_does_not_remove_holes_and_allows_zero_footer(
        self,
    ) -> None:
        with (
            TemporaryDirectory() as directory,
            chdir(directory),
            redirect_stdout(StringIO()),
        ):
            output = generate_project_files(
                EQUATION,
                num_points=8,
                preview=False,
                fittings=FittingOptions(),
                logo_dxf_path="disabled.dxf",
                base_options=BaseOptions(
                    margin_mm=0,
                    corner_radius_mm=0,
                    footer_height_mm=0,
                    draw_equation=False,
                    draw_ranges=False,
                    draw_logo=False,
                    draw_model_guide=False,
                ),
            )
            document = readfile(next(output.glob("*.dxf")))
        assert {entity.dxf.layer for entity in document.modelspace()} == {
            "CORTE_EXTERNO",
            FITTING_CUT_LAYER,
        }

    def test_invalid_dimensions_or_missing_logo_leave_no_project_files(self) -> None:
        with TemporaryDirectory() as directory, chdir(directory):
            for field, value in (
                ("margin_mm", -1),
                ("footer_height_mm", float("nan")),
                ("corner_radius_mm", 1000),
            ):
                options = BaseOptions(**{field: value})
                with self.subTest(field=field), np.testing.assert_raises(ValueError):
                    generate_project_files(
                        EQUATION, base_options=options, preview=False
                    )
            with np.testing.assert_raises_regex(ValueError, "DXF da logo"):
                generate_project_files(
                    EQUATION, logo_dxf_path="missing.dxf", preview=False
                )
            assert not Path("equations").exists()

    def test_engraving_intersecting_hole_or_cut_preserves_existing_file(self) -> None:
        with TemporaryDirectory() as directory:
            path = Path(directory) / "invalid.dxf"
            path.write_bytes(b"existing file")
            for center, message in (
                ((17, 51), "furo de montagem"),
                ((3, 3), "contorno de corte"),
            ):
                with (
                    self.subTest(center=center),
                    np.testing.assert_raises_regex(ValueError, message),
                ):
                    export_mdf_base_dxf(
                        EQUATION,
                        output_path=str(path),
                        model_size_mm=(50, 50),
                        corner_radius_mm=20,
                        equation_center_mm=center,
                        hole_centers=((5, 5),),
                        hole_diameter=4,
                    )
                assert path.read_bytes() == b"existing file"

    def test_logo_can_intersect_a_rounded_corner_inside_board_bounds(self) -> None:
        with TemporaryDirectory() as directory:
            logo_path = Path(directory) / "square.dxf"
            logo = new()
            logo.modelspace().add_lwpolyline(
                [(0, 0), (2, 0), (2, 2), (0, 2)], close=True
            )
            logo.saveas(logo_path)
            with np.testing.assert_raises_regex(ValueError, "contorno de corte"):
                export_mdf_base_dxf(
                    EQUATION,
                    output_path=None,
                    corner_radius_mm=20,
                    logo_dxf_path=str(logo_path),
                    logo_scale=1,
                    logo_center_mm=(4, 4),
                    draw_equation=False,
                )

    def test_default_dimensions_and_footer_elements_are_preserved(self) -> None:
        with (
            TemporaryDirectory() as directory,
            chdir(directory),
            redirect_stdout(StringIO()),
        ):
            output = generate_project_files(EQUATION, num_points=8, preview=False)
            document = readfile(next(output.glob("*.dxf")))
        space = document.modelspace()
        assert space.query(f'INSERT[layer=="{LOGO_LAYER}"]')
        assert space.query(f'HATCH[layer=="{TEXT_LAYER}"]')
        assert space.query('LWPOLYLINE[layer=="GUIA_POSICAO"]')
        bounds = bbox.extents(space.query('LWPOLYLINE[layer=="CORTE_EXTERNO"]'))
        np.testing.assert_allclose((bounds.size.x, bounds.size.y), (74, 108))
