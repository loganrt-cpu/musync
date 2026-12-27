"""Shows the licenses and the privacy policy, and asks to accept the policy."""

from __future__ import annotations

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication, QPainter, QPalette
from PySide6.QtWidgets import (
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
PRIVACY = "PRIVACY.md"
TABS = {"License": "LICENSE.txt", "Libraries": LIBRARIES, "Privacy policy": PRIVACY}
POLICY = "2026-12-26"  # the date in PRIVACY.md. A new one has to be accepted again.


class TextDialog(QDialog):
    """A title next to the logo, and `text` to show what came with the app."""

    def __init__(self, parent: QWidget | None, title: str, detail: str) -> None:
        super().__init__(parent)
        palette = QGuiApplication.palette()  # where Markdown gets the color of links
        palette.setColor(QPalette.ColorRole.Link, theme.accent_of(parent or self))
        QGuiApplication.setPalette(palette)
        self.outer = QVBoxLayout(self)
        self.outer.setContentsMargins(28, 24, 28, 24)
        self.outer.setSpacing(14)

        top = QHBoxLayout()
        top.setSpacing(14)
        logo = QLabel()
        picture = icons.app_pixmap(104)
        picture.setDevicePixelRatio(2)
        logo.setPixmap(picture)
        top.addWidget(logo)
        names = QVBoxLayout()
        names.setSpacing(0)
        names.addWidget(QLabel(title, objectName="title"))
        names.addWidget(QLabel(detail, objectName="small", wordWrap=True))
        top.addLayout(names, 1)
        self.outer.addLayout(top)

        self.text = QTextBrowser(openLinks=False)
        self.text.anchorClicked.connect(self.follow)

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

    def follow(self, link: QUrl) -> None:
        QDesktopServices.openUrl(link)

    def paintEvent(self, _event) -> None:
        QPainter(self).fillRect(self.rect(), theme.WINDOW)

    def showEvent(self, event) -> None:
        color = theme.WINDOW
        win32.dark_title_bar(int(self.winId()), color.red(), color.green(), color.blue())
        super().showEvent(event)


class AboutDialog(TextDialog):
    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent, "Musync", f"Version {__version__}")
        self.setWindowTitle("About Musync")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setMinimumSize(560, 460)
        self.resize(760, 680)
        self.outer.addWidget(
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
        self.outer.addLayout(tabs)
        self.outer.addWidget(self.text, 1)

        bottom = QHBoxLayout()
        source = QPushButton("Source code on GitHub", autoDefault=False)
        source.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(PROJECT)))
        bottom.addWidget(source)
        bottom.addStretch(1)
        close = QPushButton("Close", default=True)
        close.clicked.connect(self.close)
        bottom.addWidget(close)
        self.outer.addLayout(bottom)

        self._tabs.buttons()[0].setChecked(True)
        self.show_file(TABS["License"])

    def show_file(self, name: str) -> None:
        super().show_file(name)
        self._back.setVisible(name.startswith("licenses/") and name != LIBRARIES)

    def follow(self, link: QUrl) -> None:
        if link.isRelative():  # from the list of libraries to one of them
            self.show_file("licenses/" + link.path())
        else:
            super().follow(link)


class PolicyDialog(TextDialog):
    """Asks to accept the privacy policy. Closing the window means no."""

    def __init__(self, changed: bool = False) -> None:
        """`changed`: they accepted an earlier one."""
        title = "The privacy policy has changed" if changed else "Before you start"
        ask = (
            "To keep using Musync, please accept the new one."
            if changed
            else "To use Musync, please accept its privacy policy."
        )
        super().__init__(None, title, f"{ask} You can read it again any time under About.")
        self.setWindowTitle("Musync")
        self.setStyleSheet(theme.stylesheet(theme.DEFAULT_ACCENT))
        self.setMinimumSize(520, 420)
        room = self.screen().availableSize()  # the buttons must be on screen
        self.resize(min(700, room.width() - 40), min(640, room.height() - 80))
        self.outer.addWidget(self.text, 1)
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        # Neither is the default one, so a stray Enter doesn't answer.
        for text, name, answer in (
            ("Quit", "", self.reject),
            ("Accept", "primary", self.accept),
        ):
            button = QPushButton(text, objectName=name, autoDefault=False)
            button.clicked.connect(answer)
            bottom.addWidget(button)
        self.outer.addLayout(bottom)
        self.show_file(PRIVACY)
        self.text.setFocus()

    def come_forward(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def keyPressEvent(self, event) -> None:
        button = self.focusWidget()
        enter = event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
        if enter and isinstance(button, QPushButton):  # reached with Tab
            button.click()
        else:
            super().keyPressEvent(event)
