"""The About window: the licenses and the privacy policy, to read in the app."""

from __future__ import annotations

from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QDesktopServices, QGuiApplication, QPainter, QPalette
from PyQt6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from . import __version__, icons, theme, win32
from .paths import APP_DIR

PROJECT = "https://github.com/loganrt-cpu/musync"
LIBRARIES = "licenses/README.md"
TABS = {"License": "LICENSE.txt", "Libraries": LIBRARIES, "Privacy policy": "PRIVACY.md"}


class AboutDialog(QDialog):
    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setWindowTitle("About Musync")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setMinimumSize(560, 460)
        self.resize(760, 680)
        palette = QGuiApplication.palette()  # where Markdown gets the color of links
        palette.setColor(QPalette.ColorRole.Link, theme.accent_of(parent))
        QGuiApplication.setPalette(palette)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 24, 28, 24)
        outer.setSpacing(14)

        top = QHBoxLayout()
        top.setSpacing(14)
        logo = QLabel()
        picture = icons.app_pixmap(104)
        picture.setDevicePixelRatio(2)
        logo.setPixmap(picture)
        top.addWidget(logo)
        names = QVBoxLayout()
        names.setSpacing(0)
        names.addWidget(QLabel("Musync", objectName="title"))
        names.addWidget(QLabel(f"Version {__version__}", objectName="small"))
        top.addLayout(names, 1)
        outer.addLayout(top)
        outer.addWidget(
            QLabel(
                "Copyright © 2026 loganrt-cpu. Musync is free software: you can use, share and "
                "change it under the GNU General Public License, version 3. "
                "It comes with no warranty.",
                objectName="muted",
                wordWrap=True,
            )
        )

        tabs = QHBoxLayout()
        self._tabs = QButtonGroup(self)
        for text, file in TABS.items():
            tab = QPushButton(text, objectName="tab", checkable=True, autoDefault=False)
            tab.clicked.connect(lambda _=False, f=file: self.show_file(f))
            self._tabs.addButton(tab)
            tabs.addWidget(tab)
        tabs.addStretch(1)
        self._back = QPushButton("Back to the list", objectName="quiet", autoDefault=False)
        self._back.clicked.connect(lambda: self.show_file(LIBRARIES))
        tabs.addWidget(self._back)
        outer.addLayout(tabs)
        self.text = QTextBrowser(openLinks=False)
        self.text.anchorClicked.connect(self._follow)
        outer.addWidget(self.text, 1)

        bottom = QHBoxLayout()
        source = QPushButton("Source code on GitHub", autoDefault=False)
        source.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(PROJECT)))
        bottom.addWidget(source)
        bottom.addStretch(1)
        close = QPushButton("Close", default=True)
        close.clicked.connect(self.close)
        bottom.addWidget(close)
        outer.addLayout(bottom)

        self._tabs.buttons()[0].setChecked(True)
        self.show_file(TABS["License"])

    def show_file(self, name: str) -> None:
        try:
            text = (APP_DIR / name).read_text(encoding="utf-8")
        except OSError:
            text = f"This copy of Musync came without this page. You can read it at\n{PROJECT}"
        if name.endswith(".md"):
            theme.set_property(self.text, "kind", "")
            self.text.setMarkdown(text)
        else:
            theme.set_property(self.text, "kind", "code")
            self.text.setPlainText(text)
        self._back.setVisible(name.startswith("licenses/") and name != LIBRARIES)

    def _follow(self, link: QUrl) -> None:
        if link.isRelative():  # from the list of libraries to one of them
            self.show_file("licenses/" + link.path())
        else:
            QDesktopServices.openUrl(link)

    def paintEvent(self, _event) -> None:
        QPainter(self).fillRect(self.rect(), theme.WINDOW)

    def showEvent(self, event) -> None:
        color = theme.WINDOW
        win32.dark_title_bar(int(self.winId()), color.red(), color.green(), color.blue())
        super().showEvent(event)
