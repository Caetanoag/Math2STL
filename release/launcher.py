import sys
from pathlib import Path


def main() -> None:
    if Path(sys.executable).stem != "math2stl-gui":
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
