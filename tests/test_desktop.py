from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import numpy as np

from src.desktop import _launcher_path, install_launcher
from src.main import main


class DesktopLauncherTests(TestCase):
    def test_bundled_cli_updates_and_removes_the_shortcut(self) -> None:
        with (
            TemporaryDirectory() as directory,
            patch.dict("os.environ", {"XDG_DATA_HOME": directory}),
        ):
            path = _launcher_path()
            original = Path(directory) / "math2stl-gui"
            original.touch(mode=0o700)
            moved = Path(directory) / "folder with spaces and 10%"
            moved.mkdir()
            executable = moved / original.name
            with patch("sys.argv", ["math2stl", "--install-desktop"]):
                main(desktop_gui=original)
                assert f'Exec="{original}"' in path.read_text().splitlines()
                original.rename(executable)
                main(desktop_gui=executable)
                exec_line = f'Exec=/usr/bin/env "{str(executable).replace("%", "%%")}"'
                assert exec_line in path.read_text().splitlines()
            with patch("sys.argv", ["math2stl", "--remove-desktop"]):
                main(desktop_gui=original)
                main(desktop_gui=original)
                assert not path.exists()
                path.write_text("unmanaged", encoding="utf-8")
                with np.testing.assert_raises(SystemExit):
                    main(desktop_gui=executable)
                assert path.read_text() == "unmanaged"

    def test_bundled_cli_rejects_missing_gui_and_combined_arguments(self) -> None:
        with (
            TemporaryDirectory() as directory,
            patch.dict("os.environ", {"XDG_DATA_HOME": directory}),
        ):
            gui = Path(directory) / "math2stl-gui"
            with (
                patch("sys.argv", ["math2stl", "--install-desktop"]),
                np.testing.assert_raises(SystemExit),
            ):
                main(desktop_gui=gui)
            gui.touch(mode=0o700)
            with (
                patch("sys.argv", ["math2stl", "--install-desktop", "--no-preview"]),
                np.testing.assert_raises(SystemExit),
            ):
                main(desktop_gui=gui)
            assert not _launcher_path().exists()

    def test_writes_managed_launcher_for_virtualenv_and_xdg_home(self) -> None:
        with (
            TemporaryDirectory() as directory,
            patch.dict("os.environ", {"XDG_DATA_HOME": directory}),
        ):
            path = _launcher_path()
            assert path.parent == Path(directory) / "applications"
            application = Path(directory) / "space and 10% path" / "bin" / "python"
            workdir = Path(directory) / "Project folders"
            install_launcher(path, application, workdir)
            text = path.read_text(encoding="utf-8")
            escaped = str(application).replace("%", "%%")
            assert f'Exec=/usr/bin/env "{escaped}" -m src.gui' in text
            assert f"Path={workdir}" in text
            assert "Terminal=false" in text
            install_launcher(path, application, workdir)
            assert path.read_text(encoding="utf-8") == text

    def test_preserves_an_unmanaged_launcher_and_rejects_multiline_paths(self) -> None:
        with TemporaryDirectory() as directory:
            path = Path(directory) / "launcher.desktop"
            path.write_text("unmanaged", encoding="utf-8")
            with np.testing.assert_raises_regex(ValueError, "outro aplicativo"):
                install_launcher(path, Path("/bin/python"), Path(directory))
            assert path.read_text(encoding="utf-8") == "unmanaged"
            with np.testing.assert_raises_regex(ValueError, "caracteres"):
                install_launcher(
                    Path(directory) / "new",
                    Path(directory) / "new\nline",
                    Path(directory),
                )
