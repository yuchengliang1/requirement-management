"""The executable entry point. This is the only place that assembles concrete ports."""

import os
from pathlib import Path
import sys

if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
if "--self-test" in sys.argv:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFontDatabase
from application.projects import Projects
from infrastructure.nifti import NiftiReader
from infrastructure.edf import EdfReader
from infrastructure.projects import LocalProject
from workbench.window import Window


def assemble():
    return Projects(LocalProject, NiftiReader(), EdfReader())


def prepare_app():
    if QApplication.instance() is not None:
        return QApplication.instance()
    app = QApplication([sys.argv[0]])
    app.setStyle("Fusion")
    if app.platformName() == "offscreen":
        fonts = Path(os.environ.get("SystemRoot", "C:/Windows")) / "Fonts"
        for name in [
            "msyh.ttc",
            "msyhbd.ttc",
            "consola.ttf",
            "consolab.ttf",
            "segoeui.ttf",
            "segoeuib.ttf",
        ]:
            if (fonts / name).is_file():
                QFontDatabase.addApplicationFont(str(fonts / name))
    return app


def main():
    app = prepare_app()
    verification = "--self-test" in sys.argv
    window = Window(assemble(), remember=not verification)
    window.show()
    if verification:
        from bootstrap.verify import exercise

        exercise(app, window, assemble)
        return 0
    return app.exec()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        if "--self-test" not in sys.argv or sys.stderr:
            raise
        sys.exit(1)
