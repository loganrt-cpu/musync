"""The Party page: create or join a party, and its shared queue."""

from __future__ import annotations

from PyQt6.QtCore import QSize, Qt, pyqtSignal
from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from . import icons, theme
from .config import Config
from .media import Track
from .now_playing import NowPlaying
from .pages import Page, card_box, copy_text, pill
from .party.browser import SITES
from .party.engine import MemberView, PartyView
from .party.matching import Song
from .party.protocol import new_code, parse_code
from .party.queue import MAX_ITEMS
from .theme import Card, Hero, OneLine, SettingRow, Switch, Tile, divider


class Row(QFrame):
    """Picture, two lines of text and whatever goes on the right."""

    def __init__(self, tile: Tile, title: str, detail: str, detail_style: str = "small") -> None:
        super().__init__(objectName="row")
        self.line = QHBoxLayout(self)
        self.line.setContentsMargins(8, 7, 8, 7)
        self.line.setSpacing(12)
        self.line.addWidget(tile)
        texts = QVBoxLayout()
        texts.setSpacing(1)
        texts.addWidget(OneLine(title, objectName="song"))
        texts.addWidget(OneLine(detail, objectName=detail_style))
        self.line.addLayout(texts, 1)


class SongRow(Row):
    def __init__(self, song: Song, detail: str, button: QPushButton, number: int = 0) -> None:
        tile = Tile(song.title + song.artist, 40, cover=song.cover)
        super().__init__(tile, song.title, detail)
        if number:
            label = QLabel(str(number), objectName="small", alignment=Qt.AlignmentFlag.AlignCenter)
            label.setFixedWidth(20)
            self.line.insertWidget(0, label)
        if song.duration:
            self.line.addWidget(QLabel(theme.format_time(song.duration), objectName="small"))
        self.line.addWidget(button)


def fill(layout: QVBoxLayout, rows: list[QWidget]) -> None:
    """Replace everything in a list."""
    while layout.count():
        old = layout.takeAt(0).widget()
        old.hide()  # deleting waits until its click handler is done
        old.deleteLater()
    for row in rows:
        layout.addWidget(row)


class PartyPage(Page):
    create_requested = pyqtSignal(str)
    join_requested = pyqtSignal(str)
    leave_requested = pyqtSignal()
    search_requested = pyqtSignal(str)
    add_requested = pyqtSignal(object)  # Song
    remove_requested = pyqtSignal(str)  # queue item id
    open_page = pyqtSignal(str)

    def __init__(self, config: Config) -> None:
        super().__init__(config, "Party", "One queue. Everyone's own music service. In sync.")
        self._view = PartyView()
        self._shown_queue: list | None = None
        self._shown_members: list | None = None
        self._message = QLabel(objectName="warning", wordWrap=True)
        self.body.addWidget(self._message)
        self._lobby = self._build_lobby()
        self._room = self._build_room()
        self.body.addWidget(self._lobby)
        self.body.addWidget(self._room)
        self.body.addStretch(1)
        self.show_view(self._view)

    # Building

    def _build_lobby(self) -> QWidget:
        lobby = QWidget()
        box = QVBoxLayout(lobby)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(16)

        name = QLineEdit(self.config.party_name, placeholderText="Player", maxLength=24)
        name.setFixedWidth(250)
        name.editingFinished.connect(lambda: self.set_option("party_name", name.text().strip()))
        profile = Card()
        inner = card_box(profile, 8)
        inner.addWidget(SettingRow("Your name", "What others in the party see.", name))
        inner.addWidget(divider())
        self._setup = QPushButton("Set up")
        self._setup.clicked.connect(lambda: self.open_page.emit("connections"))
        row = SettingRow("Your music service", "", self._setup)
        self._service = row.findChildren(QLabel)[1]
        inner.addWidget(row)
        box.addWidget(profile)

        pair = QHBoxLayout()
        pair.setSpacing(16)
        start = Hero()
        inner = card_box(start)
        inner.addWidget(QLabel("Start a party", objectName="heading"))
        inner.addWidget(
            QLabel("Get a code to share. You decide who can skip.", objectName="muted", wordWrap=True)
        )
        inner.addStretch(1)
        create = QPushButton("Create party", objectName="primary")
        create.clicked.connect(lambda: self.create_requested.emit(new_code()))
        inner.addWidget(create)
        pair.addWidget(start, 1)
        join_card = Card()
        inner = card_box(join_card)
        inner.addWidget(QLabel("Join a party", objectName="heading"))
        inner.addWidget(QLabel("Enter the code your friend sent.", objectName="muted"))
        inner.addStretch(1)
        line = QHBoxLayout()
        self._code_input = QLineEdit(placeholderText="XXXX-XXXX-XXXX")
        self._code_input.setAccessibleName("Party code")
        self._code_input.returnPressed.connect(self._join)
        join = QPushButton("Join")
        join.clicked.connect(self._join)
        line.addWidget(self._code_input, 1)
        line.addWidget(join)
        inner.addLayout(line)
        pair.addWidget(join_card, 1)
        box.addLayout(pair)
        return lobby

    def _build_room(self) -> QWidget:
        room = QWidget()
        columns = QHBoxLayout(room)
        columns.setContentsMargins(0, 0, 0, 0)
        columns.setSpacing(16)
        main = QVBoxLayout()
        main.setSpacing(16)
        hero = Hero()
        inner = QVBoxLayout(hero)
        inner.setContentsMargins(18, 16, 20, 16)
        self._now = NowPlaying(92, "nowTitle")
        inner.addWidget(self._now)
        main.addWidget(hero)
        main.addWidget(self._build_queue())
        main.addStretch(1)
        columns.addLayout(main, 1)

        side = QVBoxLayout()
        side.setSpacing(16)
        side.addWidget(self._build_invite())
        side.addWidget(self._build_members())
        side.addStretch(1)
        holder = QWidget()
        holder.setLayout(side)
        side.setContentsMargins(0, 0, 0, 0)
        holder.setFixedWidth(270)
        columns.addWidget(holder)
        return room

    def _build_invite(self) -> Card:
        card = Card()
        box = QVBoxLayout(card)
        box.setContentsMargins(18, 16, 18, 18)
        box.setSpacing(8)
        box.addWidget(QLabel("PARTY CODE", objectName="section"))
        self._code = QLabel(objectName="code")
        self._code.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        box.addWidget(self._code)
        self._connection = QLabel(objectName="small", wordWrap=True)
        box.addWidget(self._connection)
        row = QHBoxLayout()
        copy = QPushButton("Copy code", objectName="primary")
        copy.clicked.connect(lambda: copy_text(copy, self._code.text()))
        leave = QPushButton("Leave", objectName="danger")
        leave.clicked.connect(self.leave_requested)
        row.addWidget(copy, 1)
        row.addWidget(leave)
        box.addLayout(row)
        return card

    def _build_members(self) -> Card:
        card = Card()
        box = QVBoxLayout(card)
        box.setContentsMargins(10, 16, 10, 14)
        box.setSpacing(6)
        self._members_title = QLabel(objectName="section")
        self._members_title.setContentsMargins(8, 0, 0, 0)
        box.addWidget(self._members_title)
        self._members = QVBoxLayout()
        self._members.setSpacing(2)
        box.addLayout(self._members)
        self._host_options = QWidget()
        options = QVBoxLayout(self._host_options)
        options.setContentsMargins(8, 4, 8, 0)
        options.addWidget(divider())
        box_switch = Switch("Shared controls", self.config.party_open_control)
        box_switch.toggled.connect(lambda v: self.set_option("party_open_control", v))
        options.addWidget(
            SettingRow("Shared controls", "Everyone can skip, go back and pause.", box_switch)
        )
        box.addWidget(self._host_options)
        return card

    def _build_queue(self) -> Card:
        card = Card()
        box = QVBoxLayout(card)
        box.setContentsMargins(12, 16, 12, 14)
        box.setSpacing(10)
        row = QHBoxLayout()
        row.setContentsMargins(8, 0, 8, 0)
        self._search = QLineEdit(placeholderText="Add a song: title and artist", maxLength=120)
        self._search.addAction(
            icons.icon("search", "#9aa0ad"), QLineEdit.ActionPosition.LeadingPosition
        )
        self._search.returnPressed.connect(self._start_search)
        self._search_button = QPushButton("Search")
        self._search_button.clicked.connect(self._start_search)
        row.addWidget(self._search, 1)
        row.addWidget(self._search_button)
        box.addLayout(row)
        self._search_message = QLabel(objectName="muted", wordWrap=True, visible=False)
        self._search_message.setContentsMargins(8, 0, 8, 0)
        box.addWidget(self._search_message)

        self._results_title = QWidget(visible=False)
        title = QHBoxLayout(self._results_title)
        title.setContentsMargins(8, 0, 8, 0)
        title.addWidget(QLabel("SEARCH RESULTS", objectName="section"), 1)
        close = QPushButton("Close", objectName="quiet")
        close.setAccessibleName("Close search results")
        close.clicked.connect(lambda: self.show_results([], ""))
        title.addWidget(close)
        box.addWidget(self._results_title)
        self._results = QVBoxLayout()
        self._results.setSpacing(2)
        box.addLayout(self._results)

        self._queue_title = QLabel(objectName="section")
        self._queue_title.setContentsMargins(8, 4, 0, 0)
        box.addWidget(self._queue_title)
        self._up_next = QVBoxLayout()
        self._up_next.setSpacing(2)
        box.addLayout(self._up_next)
        self._empty = self._build_empty()
        box.addWidget(self._empty)
        return card

    @staticmethod
    def _build_empty() -> QWidget:
        empty = QWidget()
        box = QVBoxLayout(empty)
        box.setContentsMargins(0, 18, 0, 22)
        box.setSpacing(4)
        center = Qt.AlignmentFlag.AlignCenter
        picture = QLabel(alignment=center)
        picture.setPixmap(icons.pixmap("music", "#6b7280", 30))
        box.addWidget(picture)
        box.addSpacing(4)
        box.addWidget(QLabel("The queue is empty", objectName="setting", alignment=center))
        box.addWidget(
            QLabel("Search above. Anyone here can add songs.", objectName="small", alignment=center)
        )
        return empty

    # Input

    def _join(self) -> None:
        code = parse_code(self._code_input.text())
        if code is None:
            self._show_message("That code isn't right. It has 12 letters and digits.")
            return
        self.join_requested.emit(code)

    def _start_search(self) -> None:
        text = self._search.text().strip()
        if not text:
            return
        self.show_results([], "Searching...")
        self._search_button.setEnabled(False)
        self.search_requested.emit(text)

    def _add(self, song: Song) -> None:
        self.add_requested.emit(song)
        self._search.clear()
        self.show_results([], "")
        self._search.setFocus()

    # Output

    def _show_message(self, text: str) -> None:
        self._message.setText(text)
        self._message.setVisible(bool(text))

    def set_track(self, track: Track | None, cover: QPixmap | None) -> None:
        self._now.set_track(track, cover)

    def show_results(self, songs: list[Song], message: str) -> None:
        self._search_button.setEnabled(True)
        self._search_message.setText(message)
        self._search_message.setVisible(bool(message))
        self._results_title.setVisible(bool(songs))
        rows = []
        for song in songs:
            button = QPushButton(icons.icon("plus", size=15), "Add")
            button.setAccessibleName(f"Add {song.title} by {song.artist}")
            button.clicked.connect(lambda _=False, s=song: self._add(s))
            rows.append(SongRow(song, song.artist, button))
        fill(self._results, rows)

    def _show_queue(self, view: PartyView) -> None:
        self._now.show_view(view)
        if view.queue == self._shown_queue:
            return  # don't swap buttons out from under the mouse
        self._shown_queue = view.queue
        rows = []
        for number, item in enumerate(view.queue, start=1):
            button = QPushButton(icons.icon("close", "#9aa0ad", 14), "", objectName="quiet")
            button.setIconSize(QSize(14, 14))
            button.setToolTip("Remove from the queue")
            button.setAccessibleName(f"Remove {item.song.title} from the queue")
            button.clicked.connect(lambda _=False, i=item.id: self.remove_requested.emit(i))
            detail = " · ".join(filter(None, (item.song.artist, f"added by {item.by}")))
            rows.append(SongRow(item.song, detail, button, number))
        fill(self._up_next, rows)
        self._empty.setVisible(not rows)

        title = "UP NEXT"
        if rows:
            title += f"  ·  {len(rows)} SONG{'S' if len(rows) > 1 else ''}"
            minutes = round(sum(i.song.duration for i in view.queue) / 60)
            if minutes and all(i.song.duration for i in view.queue):
                title += f"  ·  {minutes} MIN"
            if len(rows) >= MAX_ITEMS:
                title += "  ·  FULL"
        self._queue_title.setText(title)

    def _show_members(self, members: list[MemberView]) -> None:
        if members == self._shown_members:
            return
        self._shown_members = members
        rows = []
        for member in members:
            status, ok = member.status, member.ok
            if member.other_version:
                status, ok = "Has a different app version", False
            name = f"{member.name} (you)" if member.me else member.name
            row = Row(
                Tile(member.name, 34, initial=True), name, status, "small" if ok else "warning"
            )
            if member.host:
                row.line.addWidget(pill("HOST", "accent"), 0, Qt.AlignmentFlag.AlignVCenter)
            rows.append(row)
        fill(self._members, rows)
        self._members_title.setText(f"LISTENING  ·  {len(members)}")

    def show_view(self, view: PartyView) -> None:
        self._view = view
        in_party = bool(view.code)
        self._lobby.setVisible(not in_party)
        self._room.setVisible(in_party)
        if in_party:
            self._show_queue(view)
            self._show_members(view.members)
        else:
            self.show_results([], "")
        self._show_message(view.message)

        services = [SITES[site] for site in view.sites] + (["Spotify"] if view.spotify else [])
        self._service.setText(
            f"Ready: {', '.join(services)}." if services else "Link one to hear and add songs."
        )
        self._setup.setText("Manage" if services else "Set up")

        self._code.setText(view.code)
        self._host_options.setVisible(view.host)
        if not view.online:
            self._connection.setText("Connecting...")
        elif len(view.members) < 2 and not view.host:
            self._connection.setText("Waiting for the host. Check the code if this takes long.")
        else:
            self._connection.setText("Anyone with this code can join.")
