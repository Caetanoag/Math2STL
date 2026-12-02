from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from warnings import catch_warnings, simplefilter

import numpy as np
from ezdxf import bbox
from ezdxf import path as dxf_path
from ezdxf.entities.hatch import Hatch
from ezdxf.entities.lwpolyline import LWPolyline
from ezdxf.filemanagement import readfile
from matplotlib import rc_context

from src.dxf_exporter import (
    FITTING_CUT_LAYER,
    export_mdf_base_dxf,
    load_dxf_for_preview,
)
from src.equation_engraving import _equation_mathtext, fit_equation_paths
from src.project_settings import DEFAULT_LOGO_PATH

EQUATION = "f(theta, phi) = sqrt(theta^2 + phi^2)/8 + pi"
LOGO = Path(DEFAULT_LOGO_PATH)


class EquationEngravingTests(TestCase):
    def test_conventional_notation_is_rendered_without_external_tex(self) -> None:
        notation = _equation_mathtext(EQUATION)
        for item in (r"\frac", r"\sqrt", "^{2}", r"\theta", r"\phi", r"\pi"):
            assert item in notation

        with (
            rc_context({"text.usetex": True}),
            patch("matplotlib.textpath.TextToPath.get_glyphs_tex") as tex,
        ):
            for equation in (EQUATION, "f(θ, φ) = sqrt(θ^2 + φ^2)/8 + pi"):
                contours = fit_equation_paths(equation, (0, 0), (80, 10))
                assert contours
                assert all(contour.is_closed for contour in contours)
            tex.assert_not_called()

    def test_fitting_keeps_the_center_and_aspect_ratio_on_either_axis(self) -> None:
        reference = dxf_path.bbox(fit_equation_paths(EQUATION, (0, 0), (80, 20)))
        aspect_ratio = reference.size.x / reference.size.y
        for width, height in ((6, 20), (80, 1.2)):
            with self.subTest(width=width, height=height):
                bounds = dxf_path.bbox(
                    fit_equation_paths(EQUATION, (18, 10), (width, height))
                )
                np.testing.assert_allclose((bounds.center.x, bounds.center.y), (18, 10))
                assert bounds.size.x <= width + 1e-9
                assert bounds.size.y <= height + 1e-9
                np.testing.assert_allclose(bounds.size.x / bounds.size.y, aspect_ratio)

    def test_dxf_preserves_cuts_and_fits_above_existing_footer_engraving(self) -> None:
        with TemporaryDirectory() as directory:
            output = Path(directory) / "plate.dxf"
            export_mdf_base_dxf(
                EQUATION,
                output_path=str(output),
                model_size_mm=(23, 24),
                margin_mm=4,
                footer_height_mm=10,
                ranges_text="x: [-5, 5] y: [-5, 5]",
                logo_dxf_path=str(LOGO),
                hole_centers=((5, 5), (5, 19), (18, 5), (18, 19)),
                hole_diameter=4.2,
            )
            document = readfile(output)
            board, preview = load_dxf_for_preview(str(output))

        assert not document.audit().has_errors
        assert board is not None
        assert preview.n_lines > 0
        msp = document.modelspace()
        assert len(msp.query('LWPOLYLINE[layer=="CORTE_EXTERNO"]')) == 1
        assert len(msp.query('LWPOLYLINE[layer=="GUIA_POSICAO"]')) == 1
        assert len(msp.query(f'CIRCLE[layer=="{FITTING_CUT_LAYER}"]')) == 4
        logo = msp.query('INSERT[layer=="GRAVACAO_LOGO"]')
        assert len(logo) == 1
        assert not msp.query("TEXT MTEXT")

        text_paths = [
            entity
            for entity in msp.query('LWPOLYLINE[layer=="GRAVACAO_TEXTO"]')
            if isinstance(entity, LWPolyline)
        ]
        equation_paths = [outline for outline in text_paths if outline.closed]
        range_paths = [outline for outline in text_paths if not outline.closed]
        assert equation_paths
        assert range_paths
        equation_bounds = bbox.extents(equation_paths)
        assert equation_bounds.extmin.y > bbox.extents((*range_paths, *logo)).extmax.y
        assert equation_bounds.extmax.y < 14.0
        assert equation_bounds.size.x <= 31 * 0.85 + 1e-9
        np.testing.assert_allclose(equation_bounds.center.x, 15.5)

        hatches = msp.query('HATCH[layer=="GRAVACAO_TEXTO"]')
        math_hatches = [
            hatch
            for hatch in hatches
            if isinstance(hatch, Hatch)
            and bbox.extents([hatch]).extmin.y >= equation_bounds.extmin.y - 1e-9
        ]
        assert any(len(hatch.paths) > 1 for hatch in math_hatches)

    def test_unsupported_mathtext_warns_and_keeps_vector_engraving(self) -> None:
        with TemporaryDirectory() as directory, catch_warnings(record=True) as emitted:
            simplefilter("always")
            output = Path(directory) / "plate.dxf"
            export_mdf_base_dxf(
                "f(x,y) = Piecewise((x, x < 0), (y, True))", output_path=str(output)
            )
            document = readfile(output)

        assert any("texto vetorizado" in str(event.message) for event in emitted)
        assert document.modelspace().query('LWPOLYLINE[layer=="GRAVACAO_TEXTO"]')
        assert document.modelspace().query('HATCH[layer=="GRAVACAO_TEXTO"]')
        assert not document.modelspace().query("TEXT MTEXT")
