"""Writes the app's logo as a Windows .ico: python make_icon.py OUTPUT"""

import struct
import sys
from pathlib import Path

from PyQt6.QtCore import QBuffer
from PyQt6.QtGui import QGuiApplication

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from rl_music_overlay.icons import app_pixmap  # noqa: E402

app = QGuiApplication(["", "-platform", "offscreen"])
images = []
for size in (16, 20, 24, 32, 40, 48, 64, 128, 256):
    buffer = QBuffer()
    buffer.open(QBuffer.OpenModeFlag.WriteOnly)
    app_pixmap(size).save(buffer, "PNG")
    images.append((size, bytes(buffer.data())))

header, body = struct.pack("<HHH", 0, 1, len(images)), b""
offset = len(header) + 16 * len(images)
for size, data in images:
    side = size % 256  # 0 means 256
    header += struct.pack("<BBBBHHII", side, side, 0, 0, 1, 32, len(data), offset + len(body))
    body += data
Path(sys.argv[1]).write_bytes(header + body)
