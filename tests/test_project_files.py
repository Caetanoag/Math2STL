import json
from contextlib import chdir, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import numpy as np
from ezdxf import new, readfile

from src.base_layout import BaseOptions
from src.dxf_exporter import AXIS_ENGRAVING_LAYER, FITTING_CUT_LAYER, LOGO_LAYER
from src.main import main
from src.project_files import load_project_file, save_project_file
from src.project_settings import FittingOptions, ProjectSettings


class ProjectFileTests(TestCase):
    def test_round_trip_preserves_settings_and_regenerates_both_files(self) -> None:
        with TemporaryDirectory() as directory, chdir(directory):
            logo = new()
            logo.modelspace().add_circle((0, 0), 2)
            logo.saveas("art.dxf")
            settings = ProjectSettings(
                equation="f(x,y) = x + 2*y",
                x_range=(1, 11),
                y_range=(-8, 2),
                num_points=8,
                scale=(3, 2, 1.5),
                base_thickness=2.5,
                mdf_thickness=4,
                height_limits=(-6, 10),
                axis_intervals=(3, 2),
                fittings=FittingOptions(pin_height=3.5, edge_offset=4),
                base_options=BaseOptions(
                    margin_mm=9,
                    footer_height_mm=26,
                    logo_center_mm=(20, 15),
                    equation_center_mm=(23, 29),
                    draw_ranges=False,
                    draw_model_guide=False,
                ),
                logo_dxf_path=str(Path("art.dxf").resolve()),
            )
            save_project_file(Path("model.json"), settings)
            serialized = json.loads(Path("model.json").read_text())
            assert serialized["version"] == 2
            assert serialized["settings"]["logo_dxf_path"] == {"file": "art.dxf"}
            assert load_project_file(Path("model.json")) == settings
            with (
                patch(
                    "sys.argv", ["math2stl", "--project", "model.json", "--no-preview"]
                ),
                redirect_stdout(StringIO()),
            ):
                main()
            assert len(list(Path("equations").rglob("*.stl"))) == 1
            dxf = readfile(next(Path("equations").rglob("*.dxf"))).modelspace()
            assert len(dxf.query(f'CIRCLE[layer=="{FITTING_CUT_LAYER}"]')) == 4
            assert dxf.query(f'LINE[layer=="{AXIS_ENGRAVING_LAYER}"]')
            assert dxf.query(f'INSERT[layer=="{LOGO_LAYER}"]')
            assert not dxf.query('*[layer=="GUIA_POSICAO"]')

    def test_invalid_json_versions_and_field_values_are_rejected(self) -> None:
        with TemporaryDirectory() as directory:
            path = Path(directory) / "model.json"
            path.write_text("{")
            with np.testing.assert_raises_regex(ValueError, "abrir o projeto"):
                load_project_file(path)
            save_project_file(path, ProjectSettings("f(x,y) = x"))
            data = json.loads(path.read_text())
            for field, value, error in (
                ("num_points", True, "resolução"),
                ("num_points", 1000000, "resolução"),
                ("scale", [1, 0, 1], "escalas"),
                ("y_range", [0, float("inf")], "y_range"),
                ("equation", "f(x) = x", "duas variáveis"),
            ):
                with self.subTest(field=field, value=value):
                    settings = {**data["settings"], field: value}
                    path.write_text(json.dumps({**data, "settings": settings}))
                    with np.testing.assert_raises_regex(ValueError, error):
                        load_project_file(path)
            path.write_text(json.dumps({**data, "version": 99}))
            with np.testing.assert_raises_regex(ValueError, "não suportada"):
                load_project_file(path)

    def test_missing_logo_is_reported_and_invalid_save_preserves_existing_file(
        self,
    ) -> None:
        with TemporaryDirectory() as directory:
            path = Path(directory) / "model.json"
            save_project_file(path, ProjectSettings("f(x,y) = x"))
            original = path.read_text()
            data = json.loads(original)
            data["settings"]["logo_dxf_path"] = {"file": "missing.dxf"}
            path.write_text(json.dumps(data))
            with np.testing.assert_raises_regex(ValueError, "não encontrada"):
                load_project_file(path)
            data["settings"]["base_options"]["draw_logo"] = False
            path.write_text(json.dumps(data))
            assert load_project_file(path).logo_dxf_path == str(
                path.parent / "missing.dxf"
            )
            path.write_text(original)
            with np.testing.assert_raises_regex(ValueError, "resolução"):
                save_project_file(path, ProjectSettings("f(x,y) = x", num_points=1))
            assert path.read_text() == original
