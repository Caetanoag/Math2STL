import json
from contextlib import chdir, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import numpy as np
import pyvista as pv

from benchmarks.adaptive_mesh import maximum_error
from src.adaptive_mesh import AdaptiveOptions
from src.main import build_project, main
from src.project_files import load_project_file, save_project_file
from src.project_settings import FittingOptions, ProjectSettings

PEAK = "f(x,y)=5*exp(-(x^2+y^2)/4)"


class AdaptiveMeshTests(TestCase):
    def test_planar_model_collapses_to_twelve_triangles(self) -> None:
        settings = ProjectSettings(
            "f(x,y)=x+2*y", num_points=33, adaptive=AdaptiveOptions(0.01, 5)
        )
        mesh = build_project(settings).model
        assert mesh.n_cells == 12
        assert mesh.n_open_edges == 0

    def test_local_refinement_is_manifold_and_within_sampled_error(self) -> None:
        common = dict(x_range=(-10, 10), y_range=(-10, 10), num_points=65)
        uniform = build_project(ProjectSettings(PEAK, **common)).model
        adaptive = build_project(
            ProjectSettings(PEAK, **common, adaptive=AdaptiveOptions(0.1, 6))
        ).model
        assert adaptive.n_open_edges == 0
        assert adaptive.n_cells < uniform.n_cells / 3
        mesh_error = maximum_error(
            adaptive, lambda x, y: 5 * np.exp(-(x * x + y * y) / 4)
        )
        assert mesh_error <= 0.1

    def test_adaptive_mesh_preserves_pin_and_hole_alignment(self) -> None:
        settings = ProjectSettings(
            PEAK,
            adaptive=AdaptiveOptions(0.1, 6),
            fittings=FittingOptions(),
            scale=(1.5, 2, 3),
        )
        project = build_project(settings)
        scene = project.assembly()
        assert project.model.n_open_edges == 0
        assert scene.board is not None
        assert project.drawing is not None
        holes = project.drawing.modelspace().query('CIRCLE[layer=="CORTE_ENCAIXES"]')
        assert len(holes) == 4
        for hole in holes:
            x, y, _ = hole.dxf.center
            assert not len(scene.board.ray_trace((x, y, -3.1), (x, y, 0.1))[0])
            model = scene.model.ray_trace((x, y, -3.1), (x, y, 0.1))[0]
            np.testing.assert_allclose(model[0, 2], -3.0)

    def test_json_v2_preserves_options_and_v1_defaults_to_uniform(self) -> None:
        settings = ProjectSettings(PEAK, adaptive=AdaptiveOptions(0.15, 5))
        with TemporaryDirectory() as directory:
            path = Path(directory) / "project.json"
            save_project_file(path, settings)
            assert load_project_file(path) == settings
            data = json.loads(path.read_text())
            data["version"] = 1
            del data["settings"]["adaptive"]
            path.write_text(json.dumps(data))
            assert load_project_file(path).adaptive is None

    def test_terminal_can_enable_adaptation_for_a_saved_project(self) -> None:
        args = [
            "math2stl",
            "--project",
            "project.json",
            "--adaptive-error",
            "0.05",
            "--adaptive-depth",
            "3",
            "--no-preview",
        ]
        with (
            TemporaryDirectory() as directory,
            chdir(directory),
            redirect_stdout(StringIO()),
        ):
            save_project_file(Path("project.json"), ProjectSettings("f(x,y)=x"))
            with patch("sys.argv", args):
                main()
            path = next(Path("equations").rglob("*.stl"))
            assert "adaptive-" in str(path)
            assert pv.read(path).n_cells == 12

    def test_invalid_options_are_rejected(self) -> None:
        for error, depth in ((0, 2), (float("nan"), 2), (1, 10)):
            with (
                self.subTest(error=error, depth=depth),
                np.testing.assert_raises(ValueError),
            ):
                AdaptiveOptions(error, depth)
