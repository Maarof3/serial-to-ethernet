# Copyright (C) 2026 mmaarof
# SPDX-License-Identifier: GPL-3.0-or-later

"""Application entry point."""

from __future__ import annotations

import logging
import sys
import traceback

from . import APP_NAME
from .config import default_config_dir


def _setup_logging() -> None:
    handlers: list[logging.Handler] = []
    try:
        d = default_config_dir()
        d.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(d / "bridge.log", encoding="utf-8"))
    except OSError:
        pass
    if sys.stderr is not None:  # None in a windowed (no console) build
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, handlers=handlers,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def main(argv: list[str] | None = None) -> int:
    _setup_logging()
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(f"{APP_NAME}.1.0")
        except Exception:
            pass

    from PySide6.QtWidgets import QApplication, QMessageBox

    from .gui import MainWindow
    from .icon import build_app_icon
    from .single_instance import SingleInstance

    app = QApplication(sys.argv if argv is None else argv)
    app.setApplicationName(APP_NAME)
    app.setWindowIcon(build_app_icon())

    guard = SingleInstance()
    if guard.notify_existing():
        return 0
    guard.listen()

    def excepthook(etype, value, tb):
        logging.getLogger(APP_NAME).error("Unhandled: %s",
                                          "".join(traceback.format_exception(etype, value, tb)))
        QMessageBox.critical(None, "Unexpected error", f"{etype.__name__}: {value}")

    sys.excepthook = excepthook

    win = MainWindow()
    guard.activated.connect(win.bring_to_front)
    win.show()
    rc = app.exec()
    guard.close()
    return rc


if __name__ == "__main__":
    sys.exit(main())
