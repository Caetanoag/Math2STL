import argparse
import os
import shutil
import subprocess  # noqa: S404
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
        _verify_bundle(work / "Math2STL", output)
    print("Bundled CLI export, DXF logo, and GUI preview passed.")


def _verify_bundle(bundle: Path, output: Path) -> None:
    suffix = ".exe" if os.name == "nt" else ""
    cli = bundle / f"math2stl{suffix}"
    gui = bundle / f"math2stl-gui{suffix}"
    env = os.environ.copy()
    for variable in ("LD_LIBRARY_PATH", "PYTHONHOME", "PYTHONPATH"):
        env.pop(variable, None)
    subprocess.run(  # noqa: S603 - run the executable freshly built by CI
        [str(cli), "--no-preview"],
        input="\n" * 5,
        encoding="utf-8",
        env={**env, "PYTHONIOENCODING": "utf-8"},
        cwd=output,
        check=True,
        timeout=90,
    )
    generated = output / "equations"
    if not list(generated.rglob("*.stl")):
        raise RuntimeError("The bundled CLI did not generate an STL.")
    drawing = readfile(next(generated.rglob("*.dxf")))
    if drawing.audit().has_errors or not drawing.modelspace().query(
        'INSERT[layer=="GRAVACAO_LOGO"]'
    ):
        raise RuntimeError("The bundled CLI did not export a valid DXF with its logo.")
    subprocess.run(  # noqa: S603 - run the executable freshly built by CI
        [str(gui), "--smoke-gui"],
        env=env,
        cwd=output,
        check=True,
        timeout=90,
    )


if __name__ == "__main__":
    main()
