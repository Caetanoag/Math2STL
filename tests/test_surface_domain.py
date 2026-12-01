from contextlib import chdir, redirect_stdout
from functools import partial
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import numpy as np
import pyvista as pv

from src.main import generate_project_files
from src.parser import parse_equation


class DomainTests(TestCase):
    def test_invalid_heights_and_discontinuities_prevent_both_exports(self) -> None:
        cases = (
            ("sqrt(u)^2", "domínio real em u=-2"),
            ("u + I", "não real em u=-2"),
            ("exp(1000*u)", "infinito em u="),
            ("zoo", "infinito complexo"),
            ("1 / 0", "divisão por zero"),
            ("u / u", "indefinida.*em u=0"),
            ("1 / (u - 0.13)^2", "Descontinuidade.*entre amostras"),
            ("tan(u)", "Descontinuidade.*entre amostras"),
            ("floor(u)", "cruza uma descontinuidade"),
            ("Piecewise((u, u < 0), (2, True))", "cruza uma descontinuidade"),
        )
        with (
            TemporaryDirectory() as directory,
            chdir(directory),
            redirect_stdout(StringIO()),
        ):
            for expr, message in cases:
                with (
                    self.subTest(expr=expr),
                    np.testing.assert_raises_regex(ValueError, message),
                ):
                    generate_project_files(
                        f"f(u,v) = {expr}",
                        x_range=(-2, 2),
                        y_range=(0, 2),
                        num_points=5,
                        preview=False,
                        height_limits=(-10, 10),
                    )
            assert not list(Path("equations").rglob("*.stl"))
            assert not list(Path("equations").rglob("*.dxf"))

    def test_clip_finite_heights_before_z_scaling(self) -> None:
        with (
            TemporaryDirectory() as directory,
            chdir(directory),
            redirect_stdout(StringIO()),
        ):
            export = partial(
                generate_project_files,
                "f(x,y) = 3x + y",
                x_range=(-2.0, 2.0),
                y_range=(-1.0, 1.0),
                num_points=15,
                scale=(1.0, 1.0, 2.0),
                preview=False,
            )
            original = export()
            clipped = export(height_limits=(-1.5, 2.5))
            assert clipped != original
            assert pv.read(next(original.glob("*.stl"))).bounds.z_max == 14
            mesh = pv.read(next(clipped.glob("*.stl")))

        np.testing.assert_allclose(mesh.bounds, (-2, 2, -1, 1, -5, 5))
        assert mesh.is_manifold

    def test_invalid_limits_and_unrepresentable_base_do_not_save(self) -> None:
        with (
            TemporaryDirectory() as directory,
            chdir(directory),
            redirect_stdout(StringIO()),
        ):
            with np.testing.assert_raises_regex(ValueError, "limites de altura"):
                generate_project_files(
                    "f(x,y) = x", height_limits=(1, 1), preview=False
                )
            with np.testing.assert_raises_regex(ValueError, "precisão"):
                generate_project_files(
                    "f(x,y) = 1e10", base_thickness=1, num_points=4, preview=False
                )
            assert not list(Path("equations").rglob("*.stl"))

    def test_parser_keeps_scalar_math_syntax_and_rejects_other_syntax(self) -> None:
        _, _, _, _, compute = parse_equation("f(x,y) = 2x^2 + cos y + 0.3[3]")
        np.testing.assert_allclose(np.asarray(compute(2, 0)), 8 + 1 + 1 / 3)

        for invalid in ("x.real", "[x, y]", "lambda t: t + 1", "z + x"):
            with self.subTest(expr=invalid), np.testing.assert_raises(ValueError):
                parse_equation(f"f(x,y) = {invalid}")
