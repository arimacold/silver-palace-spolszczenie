"""Generuje assets/ikona.ico (7 rozmiarów) z tej samej grafiki, której używa okno.   python tools/make_icon.py"""
import os
import struct
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))

from PySide6.QtCore import QBuffer, QIODevice, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from sppl.scene import make_icon  # noqa: E402

app = QApplication([])
assets = root / "assets"
assets.mkdir(exist_ok=True)
big = make_icon(512)
big.scaled(256, 256, Qt.KeepAspectRatio, Qt.SmoothTransformation).save(str(assets / "ikona.png"))
sizes, images = (16, 24, 32, 48, 64, 128, 256), []
for size in sizes:
    buffer = QBuffer()
    buffer.open(QIODevice.WriteOnly)
    big.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation).save(buffer, "PNG")
    images.append(bytes(buffer.data()))
head, body, offset = struct.pack("<HHH", 0, 1, len(sizes)), b"", 6 + 16 * len(sizes)
for size, blob in zip(sizes, images):
    head += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(blob), offset + len(body))
    body += blob
(assets / "ikona.ico").write_bytes(head + body)
print("Zapisano", assets / "ikona.ico")
