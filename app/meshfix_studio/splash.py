"""The start of MeshFix Studio: a small window with a progress bar comes
first, then the heavy imports (VTK, pyvista, foamview) and the main window.

This module imports only PySide6 and meshfix.i18n, so the start window
comes in less than a second. The settings, the language and the icon of
the program are here too, because the start window needs them before
meshfix_studio.window is imported; window.py imports them from here.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from . import _compat  # noqa: F401  — first (six + PySide6 fix)

from PySide6 import QtCore, QtGui, QtWidgets

from meshfix import i18n as fs_i18n
from meshfix.i18n import tr

from . import __version__

APP_NAME = "MeshFix Studio"
SETTINGS_ORG = "MeshFix Studio"
SETTINGS_APP = "ui"
DEFAULT_LANGUAGE = "en"
I18N_DIR = Path(__file__).resolve().with_name("i18n")
ICON_DIR = Path(__file__).resolve().with_name("icons")
APP_USER_MODEL_ID = "MeshFixStudio.MeshFixStudio"


def app_icon() -> QtGui.QIcon:
    """The logo in each size of meshfix_studio/icons/ (packaging/icons/
    make_icons.py writes them). An empty icon when the files are missing."""
    icon = QtGui.QIcon()
    for path in sorted(ICON_DIR.glob("meshfix-studio-*.png")):
        icon.addFile(str(path))
    return icon


def own_taskbar_button() -> None:
    """Windows, a start with python(w).exe: without an own app id, the
    taskbar shows the button of Python with the icon of Python. The frozen
    program has the icon in its exe, and the shortcuts of the installer have
    no app id: there an id would make a second taskbar button."""
    if sys.platform != "win32" or getattr(sys, "frozen", False):
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            APP_USER_MODEL_ID)
    except (AttributeError, OSError):
        pass


def open_settings() -> QtCore.QSettings:
    """The settings of the program. MESHFIX_SETTINGS_DIR (the tests, a
    portable copy) puts them in an INI file in that folder; else the
    usual place of the system (the registry on Windows)."""
    folder = os.environ.get("MESHFIX_SETTINGS_DIR")
    if folder:
        return QtCore.QSettings(os.path.join(folder, "meshfix-studio.ini"),
                                QtCore.QSettings.IniFormat)
    return QtCore.QSettings(SETTINGS_ORG, SETTINGS_APP)


def start_language(store: QtCore.QSettings | None = None) -> str:
    """FS_LANG, else the setting of this program, else English."""
    store = store or open_settings()
    fs_i18n.add_catalogue_dir(I18N_DIR)
    lang = fs_i18n.env_language() or str(store.value("language", "") or "")
    lang = lang if lang in fs_i18n.LANGUAGES else DEFAULT_LANGUAGE
    fs_i18n.set_language(lang)
    return lang


def make_app(argv: list[str]) -> QtWidgets.QApplication:
    """The QApplication of the program (one per process)."""
    own_taskbar_button()
    QtCore.QCoreApplication.setAttribute(QtCore.Qt.AA_ShareOpenGLContexts)
    app = QtWidgets.QApplication(argv)
    app.setStyle("Fusion")
    app.setApplicationName(APP_NAME)
    app.setWindowIcon(app_icon())
    return app


class Splash(QtWidgets.QWidget):
    """The start window: the logo, the name, the version, what loads now
    and a progress bar. It closes when the main window is shown."""

    def __init__(self):
        super().__init__(None, QtCore.Qt.SplashScreen
                         | QtCore.Qt.FramelessWindowHint
                         | QtCore.Qt.WindowStaysOnTopHint)
        self.setObjectName("splash")
        self.setAttribute(QtCore.Qt.WA_DeleteOnClose, False)
        self.setStyleSheet(
            "#splash { background:#22262b; border:1px solid #3a4149; }"
            "QLabel { color:#d8dee6; }"
            "QProgressBar { background:#3a4149; border:none; height:6px; }"
            "QProgressBar::chunk { background:#33d1ff; }")
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 18)
        lay.setSpacing(8)
        top = QtWidgets.QHBoxLayout()
        top.setSpacing(14)
        logo = QtWidgets.QLabel()
        pix = app_icon().pixmap(48, 48)
        if not pix.isNull():
            logo.setPixmap(pix)
        top.addWidget(logo)
        name = QtWidgets.QLabel(
            f"<span style='font-size:15pt; font-weight:bold'>{APP_NAME}"
            f"</span><br><span style='color:#aab4bf'>{__version__}</span>")
        top.addWidget(name, 1)
        lay.addLayout(top)
        self.text = QtWidgets.QLabel("")
        self.text.setStyleSheet("color:#aab4bf;")
        lay.addWidget(self.text)
        self.bar = QtWidgets.QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        lay.addWidget(self.bar)
        self.setFixedSize(380, 130)

    def step(self, text: str, percent: int) -> None:
        """Show `text` and `percent`, and draw the window now (the next
        step blocks the event loop)."""
        self.text.setText(text)
        self.bar.setValue(percent)
        app = QtWidgets.QApplication.instance()
        if app is not None:
            app.processEvents(QtCore.QEventLoop.ExcludeUserInputEvents)
        self.repaint()


def start(argv: list[str] | None = None) -> None:
    """The start of the program (python -m meshfix_studio and the frozen
    program): the start window first, then meshfix_studio.window.main."""
    argv = list(sys.argv if argv is None else argv)
    if argv[1:2] == ["--foamview-probe"]:
        # A probe child process of foamview.level: no window.
        from foamview import level
        sys.exit(level.probe_main(argv[2:]))
    app = make_app(argv)
    start_language()
    splash = None
    if argv[1:2] != ["--smoke-test"]:
        splash = Splash()
        splash.show()
        splash.step(tr("Loading the program…"), 10)
    from . import window
    window.main(argv, app=app, splash=splash)
