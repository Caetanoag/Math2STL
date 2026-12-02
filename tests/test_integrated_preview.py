from concurrent.futures import Future
from contextlib import chdir
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

import numpy as np
import pyvista as pv
from ezdxf import readfile

from src.base_layout import BaseOptions
from src.dxf_exporter import FITTING_CUT_LAYER, load_dxf_for_preview
from src.gui import (
    _export_project,
    _load_analysis_tabs,
    _prepare_preview,
    _wait_for_job,
)
from src.main import FittingOptions, ProjectSettings
from src.viewport import COMPONENTS, AssemblyViewport


class IntegratedPreviewTests(TestCase):
    def test_opening_analysis_tabs_loads_each_initial_scene_only_once(self) -> None:
        notebook = Mock()
        section = Mock(preview_requested=False)
        analysis = Mock(preview_requested=False)
        open_section, open_analysis = Mock(), Mock()
        _load_analysis_tabs(
            notebook, ((section, open_section), (analysis, open_analysis))
        )
        event, callback = notebook.bind.call_args.args
        assert event == "<<NotebookTabChanged>>"

        for selected in (".configuration", str(section), str(analysis), str(section)):
            notebook.select.return_value = selected
            callback(None)

        open_section.assert_called_once_with()
        open_analysis.assert_called_once_with()

    def test_replacing_the_assembly_preserves_viewport_lighting(self) -> None:
        viewport = Mock()
        plotter = viewport._plotter
        plotter.bounds = (0, 1, 0, 1, 0, 1)
        viewport._actors = {}
        viewport._components = COMPONENTS
        viewport._opacities = (1.0, 1.0, 1.0)
        viewport._toggles = {label: Mock() for label, _ in COMPONENTS}
        viewport._visible = {label: Mock() for label, _ in COMPONENTS}
        surface = pv.Sphere()
        meshes = (surface, None, pv.PolyData())

        AssemblyViewport.show_meshes(viewport, meshes)
        AssemblyViewport.show_meshes(viewport, meshes)

        assert plotter.renderer.clear_actors.call_count == 2
        plotter.clear.assert_not_called()
        assert len(viewport._actors) == 1

    def test_preview_is_in_memory_and_export_reuses_the_same_project(self) -> None:
        settings = ProjectSettings(
            equation="f(x,y) = x + 2*y",
            x_range=(3, 11),
            y_range=(-7, -1),
            scale=(3, 4, 2),
            base_options=BaseOptions(margin_mm=8, footer_height_mm=20),
            fittings=FittingOptions(),
            logo_dxf_path=None,
            axis_intervals=(3, 2),
            num_points=8,
        )
        with TemporaryDirectory() as directory, chdir(directory):
            project, preview = _prepare_preview(settings)
            assert not Path("equations").exists()

            assert preview.board is not None
            np.testing.assert_allclose(
                preview.board.bounds, (0, 40, 0, 60, -3, 0), atol=1e-8
            )
            np.testing.assert_allclose(preview.model.bounds[:4], (8, 32, 28, 52))
            assert preview.model.bounds.z_min == -3
            assert preview.engravings.n_lines > 0

            with patch("src.gui.build_project") as build:
                output, measurements = _export_project(settings, (settings, project))
                build.assert_not_called()
            assert measurements == project.measurements
            stl = pv.read(output / project.stl_name)
            np.testing.assert_allclose(stl.bounds, project.model.bounds)
            dxf_path = output / project.dxf_name
            assert (
                len(readfile(dxf_path).query(f'CIRCLE[layer=="{FITTING_CUT_LAYER}"]'))
                == 4
            )
            exported_board, exported_engraving = load_dxf_for_preview(str(dxf_path))
            assert exported_board is not None
            np.testing.assert_allclose(exported_board.points, preview.board.points)
            np.testing.assert_allclose(
                exported_engraving.points, preview.engravings.points
            )

    def test_export_uses_updated_settings_when_form_has_changed(self) -> None:
        settings = ProjectSettings("f(x,y) = x", num_points=4, logo_dxf_path=None)
        with TemporaryDirectory() as directory, chdir(directory):
            project, _ = _prepare_preview(settings)
            new_settings = replace(settings, scale=(2, 1, 1))
            output, _ = _export_project(new_settings, (settings, project))
            assert output != project.output_dir
            mesh = pv.read(next(output.glob("*.stl")))
        assert mesh.bounds.x_max - mesh.bounds.x_min == 100

    def test_preview_failure_recovers_without_saving_or_blocking_tk(self) -> None:
        settings = ProjectSettings("f(x,y) = 1/x", num_points=12)
        root, shown, failed, finished = Mock(), Mock(), Mock(), Mock()
        future = Future()
        _wait_for_job(root, future, shown, failed, finished)
        root.after.assert_called_once()
        shown.assert_not_called()
        finished.assert_not_called()

        with TemporaryDirectory() as directory, chdir(directory):
            try:
                future.set_result(_prepare_preview(settings))
            except ValueError as error:
                future.set_exception(error)
            assert not Path("equations").exists()

        _, callback, *args = root.after.call_args.args
        callback(*args)
        shown.assert_not_called()
        failed.assert_called_once()
        assert isinstance(failed.call_args.args[0], ValueError)
        finished.assert_called_once()
