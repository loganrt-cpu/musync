"""Walks the player through adding the browser extension.

Browsers don't let programs add extensions by themselves, or even open the
extensions page. So this does what it can, says what's left to click, and
notices when it has worked.
"""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QColor, QGuiApplication, QPainter
from PyQt6.QtWidgets import (
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from . import browsers, icons, theme, win32
from .pages import card_box, copy_text, pill, set_property
from .paths import EXTENSION_DIR
from .theme import Card, Dropdown, divider


class SetupDialog(QDialog):
    never_again = pyqtSignal()

    def __init__(self, parent: QWidget, offered: bool = False) -> None:
        """`offered`: the app brought it up itself, rather than the player."""
        super().__init__(parent)
        self.setWindowTitle("Musync")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setFixedWidth(600)
        self._linked = False
        self._browsers = browsers.installed()

        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 24, 28, 24)
        outer.setSpacing(14)
        top = QHBoxLayout()
        self._title = QLabel("Add Musync to your browser", objectName="title")
        top.addWidget(self._title, 1)
        self._pill = pill("NOT LINKED")
        top.addWidget(self._pill, 0, Qt.AlignmentFlag.AlignVCenter)
        outer.addLayout(top)
        self._intro = QLabel(
            "A small extension lets Musync recognize YouTube Music, SoundCloud and Apple Music "
            "in your browser, and play a party's songs there. "
            "Browsers only let you add it yourself, but Musync gets everything ready.",
            objectName="muted",
            wordWrap=True,
        )
        outer.addWidget(self._intro)
        self._steps = self._build_steps()
        outer.addWidget(self._steps)
        self._waiting = QLabel(
            "Musync notices by itself when it's added. Already did this? Just open your browser.",
            objectName="small",
            wordWrap=True,
        )
        outer.addWidget(self._waiting)

        bottom = QHBoxLayout()
        self._never = QPushButton("Don't ask again", objectName="quiet", visible=offered)
        self._never.clicked.connect(self.never_again)
        self._never.clicked.connect(self.close)
        bottom.addWidget(self._never)
        bottom.addStretch(1)
        self._close = QPushButton("Not now")
        self._close.clicked.connect(self.close)
        bottom.addWidget(self._close)
        outer.addLayout(bottom)

    @property
    def accent(self) -> QColor:
        return theme.accent_of(self.parentWidget())

    def _build_steps(self) -> Card:
        card = Card()
        box = card_box(card, 12)
        self._choice = Dropdown()
        for browser in self._browsers:
            self._choice.addItem(browser.name, browser)
        self._choice.setAccessibleName("Browser")
        self._choice.currentIndexChanged.connect(self._name_browser)
        if len(self._browsers) > 1:
            line = QHBoxLayout()
            line.addWidget(QLabel("Your browser", objectName="setting"), 1)
            self._choice.setFixedWidth(170)
            line.addWidget(self._choice)
            box.addLayout(line)
            box.addWidget(divider())

        self._open = QPushButton(objectName="primary")
        self._open.clicked.connect(self._open_browser)
        self._copy = QPushButton(icons.icon("copy", size=16), " Copy folder")
        self._copy.clicked.connect(lambda: copy_text(self._copy, str(EXTENSION_DIR)))
        self._name_browser()
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(16)
        grid.setColumnStretch(1, 1)
        for i, (title, detail, button) in enumerate(
            (
                (
                    "Go to the extensions page",
                    "This copies its address. Press Ctrl+V in the browser's address bar, "
                    "then Enter.",
                    self._open,
                ),
                ("Turn on Developer mode", "The switch is on that page.", None),
                (
                    "Click Load unpacked",
                    "Copy the folder, press Ctrl+V in the Folder box, then click Select Folder.",
                    self._copy,
                ),
            )
        ):
            number = QLabel(
                str(i + 1), objectName="step", alignment=Qt.AlignmentFlag.AlignCenter
            )
            number.setFixedSize(22, 22)
            grid.addWidget(number, i, 0, Qt.AlignmentFlag.AlignTop)
            texts = QVBoxLayout()
            texts.setSpacing(2)
            texts.addWidget(QLabel(title, objectName="setting"))
            texts.addWidget(QLabel(detail, objectName="small", wordWrap=True))
            grid.addLayout(texts, i, 1)
            if button:
                button.setFixedWidth(150)
                grid.addWidget(button, i, 2, Qt.AlignmentFlag.AlignVCenter)
        box.addLayout(grid)
        return card

    def _name_browser(self) -> None:
        browser = self._choice.currentData()
        self._open.setText(f"Open {browser.name}" if browser else "Copy address")

    def _open_browser(self) -> None:
        browser = self._choice.currentData()
        QGuiApplication.clipboard().setText(browser.page if browser else "chrome://extensions")
        if browser:
            browser.open()

    def set_linked(self, linked: bool) -> None:
        """The extension connected. Later disconnects don't undo that."""
        if self._linked or not linked:
            return
        self._linked = True
        self._title.setText("Your browser is linked")
        self._intro.setText(
            "Open YouTube Music, SoundCloud or Apple Music in a tab and press play once. "
            "Then you're ready for parties."
        )
        self._pill.setText("LINKED")
        set_property(self._pill, "kind", "good")
        for widget in (self._steps, self._waiting, self._never):
            widget.hide()
        self._close.setText("Done")
        self.adjustSize()

    def paintEvent(self, _event) -> None:
        QPainter(self).fillRect(self.rect(), theme.WINDOW)

    def showEvent(self, event) -> None:
        color = theme.WINDOW
        win32.dark_title_bar(int(self.winId()), color.red(), color.green(), color.blue())
        super().showEvent(event)
