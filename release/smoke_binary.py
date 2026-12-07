import argparse
import os
import platform
import shutil
import subprocess  # noqa: S404
import sys
import tomllib
from pathlib import Path
from tempfile import TemporaryDirectory

from ezdxf.filemanagement import readfile


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Smoke-test an extracted binary archive."
    )
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    archive: Path = args.archive
    with TemporaryDirectory() as temporary:
        work = Path(temporary)
        shutil.unpack_archive(
            archive, work, filter=None if archive.suffix == ".zip" else "data"
        )
        output = work / "output"
        output.mkdir()
        bundle = work / "Math2STL"
        if sys.platform.startswith("linux"):
            bundle = bundle.rename(work / "Math2STL portable 10%")
        _verify_bundle(bundle, output)
    print("Bundled CLI export, DXF logo, and GUI preview passed.")


def _verify_bundle(bundle: Path, output: Path) -> None:
    suffix = ".exe" if os.name == "nt" else ""
    cli = bundle / f"math2stl{suffix}"
    gui = bundle / f"math2stl-gui{suffix}"
    env = os.environ.copy()
    for variable in ("LD_LIBRARY_PATH", "LD_PRELOAD", "PYTHONHOME", "PYTHONPATH"):
        env.pop(variable, None)
    _verify_version(cli, output, env)
    if sys.platform.startswith("linux"):
        _verify_linux_libraries(bundle)
        _verify_desktop_launcher(cli, gui, output, env)
    cli_result = subprocess.run(  # noqa: S603 - freshly built executable
        [str(cli), "--no-preview"],
        input="\n" * 5,
        encoding="utf-8",
        env={**env, "PYTHONIOENCODING": "utf-8"},
        cwd=output,
        check=True,
        timeout=90,
        stderr=subprocess.PIPE,
    )
    _verify_startup_stderr(cli_result.stderr)
    generated = output / "equations"
    if not list(generated.rglob("*.stl")):
        raise RuntimeError("The bundled CLI did not generate an STL.")
    drawing = readfile(next(generated.rglob("*.dxf")))
    if drawing.audit().has_errors or not drawing.modelspace().query(
        'INSERT[layer=="GRAVACAO_LOGO"]'
    ):
        raise RuntimeError("The bundled CLI did not export a valid DXF with its logo.")
    gui_result = subprocess.run(  # noqa: S603 - freshly built executable
        [str(gui), "--smoke-gui"],
        env=env,
        cwd=output,
        check=True,
        timeout=90,
        stderr=subprocess.PIPE,
        encoding="utf-8",
        errors="replace",
    )
    _verify_startup_stderr(gui_result.stderr)


def _verify_linux_libraries(bundle: Path) -> None:
    names = ["libfontconfig.so.1", "libX11.so.6"]
    if platform.machine() == "x86_64":
        names.append("libstdc++.so.6")
    for name in names:
        if any(bundle.rglob(name)):
            raise RuntimeError(f"The archive must use the system {name}.")


def _verify_startup_stderr(stderr: str) -> None:
    if stderr:
        print(stderr, file=sys.stderr, end="")
    if sys.platform.startswith("linux") and any(
        error in stderr
        for error in (
            "FcConfigSetWarningFlags",
            "Fontconfig error:",
            "Could not find a decent config",
            "Failed to initialize OpenGL functions",
            "Xlib is not thread-safe",
        )
    ):
        raise RuntimeError("The bundled application reported a graphics startup error.")


def _verify_version(cli: Path, output: Path, env: dict[str, str]) -> None:
    with (Path(__file__).resolve().parents[1] / "pyproject.toml").open("rb") as config:
        version = tomllib.load(config)["project"]["version"]
    result = subprocess.run(  # noqa: S603 - run the executable freshly built by CI
        [str(cli), "--version"],
        cwd=output,
        env=env,
        check=True,
        timeout=30,
        capture_output=True,
        encoding="utf-8",
    )
    if result.stdout.strip() != f"Math2STL {version}":
        raise RuntimeError("The packaged executable reports an incorrect version.")


def _verify_desktop_launcher(
    cli: Path, gui: Path, output: Path, env: dict[str, str]
) -> None:
    data = output / "desktop-data"
    env = {**env, "XDG_DATA_HOME": str(data)}
    entry = data / "applications" / "io.github.Caetanoag.Math2STL.desktop"
    subprocess.run(  # noqa: S603 - run the executable freshly built by CI
        [str(cli), "--install-desktop"], cwd=output, env=env, check=True, timeout=30
    )
    expected = f'Exec=/usr/bin/env "{str(gui).replace("%", "%%")}"'
    if expected not in entry.read_text(encoding="utf-8").splitlines():
        raise RuntimeError("The desktop shortcut did not point to the bundled GUI.")
    validator = shutil.which("desktop-file-validate")
    if validator is None:
        raise RuntimeError("Install desktop-file-utils to validate the Linux shortcut.")
    subprocess.run(  # noqa: S603 - use the CI-installed desktop entry validator
        [validator, str(entry)], check=True, timeout=30
    )
    subprocess.run(  # noqa: S603 - run the executable freshly built by CI
        [str(cli), "--remove-desktop"], cwd=output, env=env, check=True, timeout=30
    )
    if entry.exists():
        raise RuntimeError("The bundled CLI did not remove the shortcut.")
    subprocess.run(  # noqa: S603 - run the executable freshly built by CI
        [str(cli), "--install-desktop"], cwd=output, env=env, check=True, timeout=30
    )
    subprocess.run(  # noqa: S603 - verify removal alias
        [str(cli), "--uninstall-desktop"], cwd=output, env=env, check=True, timeout=30
    )
    if entry.exists():
        raise RuntimeError("The uninstall alias did not remove the shortcut.")
    print("Bundled Linux desktop shortcut installation and removal passed.")


if __name__ == "__main__":
    main()
