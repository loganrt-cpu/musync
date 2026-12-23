"""Small song covers from the music services, for the queue and search results."""

from __future__ import annotations


from PyQt6.QtCore import QObject, QSize, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QImage, QPixmap
from PyQt6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest


SIZE = 120  # enough for the largest list picture on a high-resolution screen
MAX_KEPT = 200
MAX_BYTES = 3_000_000
TIMEOUT_MS = 15_000


class Covers(QObject):
    loaded = pyqtSignal(str)

    def __init__(self) -> None:
        super().__init__()
        self._network = QNetworkAccessManager(self)
        self._network.setRedirectPolicy(QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        self._kept: dict[str, QPixmap] = {}
        self._loading: set[str] = set()

    def get(self, url: str) -> QPixmap | None:
        return self._kept.get(url)

    def load(self, url: str) -> None:
        """Fetch a cover unless it's here already; `loaded` tells when it is."""
        if not url or url in self._kept or url in self._loading:
            return
        self._loading.add(url)
        request = QNetworkRequest(QUrl(url))
        request.setTransferTimeout(TIMEOUT_MS)
        reply = self._network.get(request)
        reply.downloadProgress.connect(lambda got, _: got > MAX_BYTES and reply.abort())
        reply.finished.connect(lambda: self._finish(url, reply))

    def _finish(self, url: str, reply: QNetworkReply) -> None:
        self._loading.discard(url)
        reply.deleteLater()
        if reply.error() != QNetworkReply.NetworkError.NoError:
            return  # the coloured tile stays; tried again when the list is next drawn
        self.keep(url, QImage.fromData(reply.readAll()))

    def keep(self, url: str, image: QImage) -> None:
        if image.isNull():
            return
        image = image.scaled(
            QSize(SIZE, SIZE),
            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        )
        while len(self._kept) >= MAX_KEPT:
            del self._kept[next(iter(self._kept))]  # oldest
        self._kept[url] = QPixmap.fromImage(image)
        self.loaded.emit(url)


_covers: Covers | None = None


def covers() -> Covers:
    """The app's one cover store. Needs a running QApplication."""
    global _covers
    if _covers is None:
        _covers = Covers()
    return _covers
