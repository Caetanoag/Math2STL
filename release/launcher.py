import sys
import tomllib
from argparse import ArgumentParser
from pathlib import Path


def _handle_utility_command() -> bool:
    args = sys.argv[1:]
    if "--version" in args:
        parser = ArgumentParser(prog="math2stl")
        metadata = Path(sys._MEIPASS) / "pyproject.toml"  # type: ignore[attr-defined]
        with metadata.open("rb") as config:
            version = tomllib.load(config)["project"]["version"]
        parser.add_argument("--version", action="version", version=f"Math2STL {version}")
        parser.parse_args()
        return True

    desktop_flags = {"--install-desktop", "--remove-desktop", "--uninstall-desktop"}
    if not sys.platform.startswith("linux") or not desktop_flags.intersection(args):
        return False

    from src.desktop import configure_launcher

    parser = ArgumentParser(prog="math2stl")
    desktop = parser.add_mutually_exclusive_group(required=True)
    desktop.add_argument("--install-desktop", action="store_true")
    desktop.add_argument("--remove-desktop", "--uninstall-desktop", action="store_true")
    options = parser.parse_args()
    gui = Path(sys.executable).resolve().with_name("math2stl-gui")
    try:
        configure_launcher(gui, remove=options.remove_desktop, bundled=True)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    return True


def main() -> None:
    if Path(sys.executable).stem != "math2stl-gui":
        if _handle_utility_command():
            return

        from src.main import cli

        desktop_gui = None
        if sys.platform.startswith("linux"):
            desktop_gui = Path(sys.executable).resolve().with_name("math2stl-gui")
        cli(desktop_gui=desktop_gui)
        return

    from src.gui import main as gui_main

    if sys.argv[1:] == ["--smoke-gui"]:
        from scripts.smoke_distribution import verify_gui_preview

        verify_gui_preview(gui_main)
    else:
        gui_main()


if __name__ == "__main__":
    main()
