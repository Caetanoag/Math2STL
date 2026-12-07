import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules, copy_metadata

root = Path(SPECPATH).parent
analysis = Analysis(
    [str(root / "release" / "launcher.py")],
    pathex=[str(root)],
    datas=[
        (str(root / "src" / "assets" / "logo.dxf"), "src/assets"),
        (str(root / "src" / "assets" / "math2stl.desktop.in"), "src/assets"),
        *copy_metadata("pyvista"),
    ],
    hiddenimports=collect_submodules("vtkmodules"),
)
# Host Mesa, XWayland and Fontconfig must use compatible system libraries.
if sys.platform.startswith("linux"):
    host_libraries = ("libfontconfig.so.1", "libstdc++.so.6", "libX11.so.6")
    analysis.binaries = [
        entry for entry in analysis.binaries
        if not Path(entry[0]).name.startswith(host_libraries)
    ]
    analysis.datas = [
        entry for entry in analysis.datas
        if not Path(entry[0]).name.startswith(host_libraries)
    ]
modules = PYZ(analysis.pure)
cli = EXE(
    modules, analysis.scripts, [],
    exclude_binaries=True, name="math2stl", console=True, upx=False,
)
gui = EXE(
    modules, analysis.scripts, [],
    exclude_binaries=True, name="math2stl-gui", console=False, upx=False,
)
bundle = COLLECT(
    cli, gui, analysis.binaries, analysis.datas, name="Math2STL", upx=False,
)
