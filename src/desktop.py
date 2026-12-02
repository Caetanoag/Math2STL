import sys
from argparse import ArgumentParser
from os import X_OK, access, environ
from pathlib import Path
from tempfile import NamedTemporaryFile

_MANAGED = "X-Math2STL-Managed=true"
_TEMPLATE = Path(__file__).with_name("assets") / "math2stl.desktop.in"


def _launcher_path() -> Path:
    datadir = Path(environ.get("XDG_DATA_HOME", ""))
    if not datadir.is_absolute():
        datadir = Path.home() / ".local" / "share"
    return datadir / "applications" / "io.github.Caetanoag.Math2STL.desktop"


def _entry_value(value: str) -> str:
    if any(char in value for char in ("\n", "\r", "\0")):
        raise ValueError("O caminho contém caracteres incompatíveis com o lançador.")
    return value.replace("\\", "\\\\").replace("\t", "\\t")


def _exec_path(executable: Path) -> str:
    path = str(executable)
    if "=" in path:
        raise ValueError(
            "O caminho do executável não pode conter '=' para uso no lançador."
        )
    quoted = "".join(
        f"\\{char}" if char in '\\"$`' else char for char in path.replace("%", "%%")
    )
    return _entry_value(f'"{quoted}"')


def install_launcher(
    path: Path, executable: Path, workdir: Path, *, bundled: bool = False
) -> None:
    _check_owned(path)
    exec_line = _exec_path(executable)
    if "%" in str(executable):
        # Desktop launchers may look up Exec's first token before expanding %%.
        exec_line = f"/usr/bin/env {exec_line}"
    if not bundled:
        exec_line += " -m src.gui"
    entry = _TEMPLATE.read_text(encoding="utf-8").format(
        exec_line=exec_line,
        workdir=_entry_value(str(workdir)),
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, delete=False
    ) as file:
        temporary = Path(file.name)
    try:
        temporary.write_text(entry, encoding="utf-8")
        temporary.chmod(0o644)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _check_owned(path: Path) -> None:
    if path.is_symlink() or (
        path.exists() and _MANAGED not in path.read_text(encoding="utf-8").splitlines()
    ):
        raise ValueError(f"Já existe um lançador de outro aplicativo em {path}.")


def configure_launcher(
    executable: Path, *, remove: bool, bundled: bool = False
) -> None:
    path = _launcher_path()
    if remove:
        _check_owned(path)
        path.unlink(missing_ok=True)
        print(f"Lançador removido de {path}")
        return

    if bundled and (not executable.is_file() or not access(executable, X_OK)):
        raise ValueError(f"Executável da interface gráfica indisponível: {executable}")
    install_launcher(path, executable, Path.home(), bundled=bundled)
    print(f"Lançador instalado em {path}")


def main() -> None:
    parser = ArgumentParser(
        description="Instala ou remove o lançador Linux do Math2STL."
    )
    parser.add_argument("--remove", action="store_true")
    args = parser.parse_args()
    if not sys.platform.startswith("linux"):
        parser.error("A integração com o menu de aplicativos requer Linux.")
    try:
        # Keep the virtualenv interpreter instead of resolving to the base Python.
        configure_launcher(Path(sys.executable).absolute(), remove=args.remove)
    except (OSError, ValueError) as error:
        parser.error(str(error))
