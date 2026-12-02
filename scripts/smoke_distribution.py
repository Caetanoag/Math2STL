"""Smoke-test the installed CLI, bundled assets, and the GUI preview on Linux."""

import runpy
import sys
import tkinter as tk
from collections.abc import Callable
from contextlib import chdir
from functools import partial
from pathlib import Path
from sysconfig import get_path
from tempfile import TemporaryDirectory
from time import monotonic
from tkinter import ttk
from typing import cast
from unittest.mock import patch

from ezdxf.filemanagement import readfile

from src.project_files import save_project_file
from src.project_settings import ProjectSettings
from src.viewport import AssemblyViewport


def _entry(name: str, *args: str) -> None:
    entry = Path(get_path("scripts")) / name
    with patch.object(sys, "argv", [str(entry), *args]):
        try:
            runpy.run_path(str(entry), run_name="__main__")
        except SystemExit as exit:
            if exit.code not in (0, None):
                raise


def _launcher_and_cli(directory: Path) -> None:
    save_project_file(Path("model.json"), ProjectSettings("f(x,y)=x+y", num_points=12))
    _entry("math2stl", "--project", "model.json", "--no-preview")
    if not list(Path("equations").rglob("*.stl")):
        raise RuntimeError("The installed CLI did not create an STL.")
    drawing = readfile(next(Path("equations").rglob("*.dxf")))
    if not drawing.modelspace().query('INSERT[layer=="GRAVACAO_LOGO"]'):
        raise RuntimeError("The installed package did not engrave its bundled logo.")

    with patch.dict("os.environ", {"XDG_DATA_HOME": str(directory)}):
        _entry("math2stl-desktop")
        launcher = next((directory / "applications").glob("*.desktop"))
        if "Exec=" not in launcher.read_text(encoding="utf-8"):
            raise RuntimeError("The installed package did not create a valid launcher.")
        _entry("math2stl-desktop", "--remove")
        if launcher.exists():
            raise RuntimeError("The launcher was not removed.")


def _preview_button(root: tk.Tk) -> ttk.Button:
    for frame in root.winfo_children():
        for widget in frame.winfo_children():
            if (
                isinstance(widget, ttk.Button)
                and widget.cget("text") == "Pré-visualizar"
            ):
                return widget
    raise RuntimeError("The installed desktop preview control was missing.")


def verify_gui_preview(launch: Callable[[], None]) -> None:
    root = tk.Tk()
    deadline = monotonic() + 45
    errors: list[BaseException] = []

    def close_window() -> None:
        root.tk.call(root.protocol("WM_DELETE_WINDOW"))

    def check_preview() -> None:
        notebook = next(w for w in root.winfo_children() if isinstance(w, ttk.Notebook))
        view = root.nametowidget(str(cast(Callable[[], object], notebook.select)()))
        if isinstance(view, AssemblyViewport) and view._image is not None:
            close_window()
            return
        if monotonic() >= deadline:
            errors.append(RuntimeError("The installed desktop preview timed out."))
            close_window()
            return
        root.after(50, check_preview)

    def start_preview() -> None:
        _preview_button(root).invoke()
        root.after(50, check_preview)

    def callback_error(_kind: object, error: BaseException, _trace: object) -> None:
        errors.append(error)
        close_window()

    with (
        patch.object(root, "report_callback_exception", new=callback_error),
        patch("src.gui.tk.Tk", return_value=root),
        patch("src.gui.messagebox.showerror", side_effect=RuntimeError),
    ):
        root.after(100, start_preview)
        launch()
    if errors:
        raise errors[0]


def main() -> None:
    with TemporaryDirectory() as temporary, chdir(temporary):
        _launcher_and_cli(Path(temporary))
        verify_gui_preview(partial(_entry, "math2stl-gui"))
    print("Installed CLI, logo, Linux launcher, and Tkinter preview passed.")


if __name__ == "__main__":
    main()
