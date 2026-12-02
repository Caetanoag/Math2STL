from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import numpy as np

from src.desktop import _launcher_path, install_launcher


class DesktopLauncherTests(TestCase):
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
            assert f'Exec="{str(application).replace("%", "%%")}" -m src.gui' in text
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
