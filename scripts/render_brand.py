import struct
import sys
from pathlib import Path

from PyQt6.QtCore import QBuffer, QIODevice

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from ui.brand import SIZES, mark


def export(directory):
    directory.mkdir(exist_ok=True, parents=True)
    header = bytearray(struct.pack('<HHH', 0, 1, len(SIZES)))
    images = bytearray()
    for size in SIZES:
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        if not mark(size).save(buffer, 'PNG'):
            raise RuntimeError('图标渲染失败')
        data = bytes(buffer.data())
        offset = 6 + 16 * len(SIZES) + len(images)
        header.extend(struct.pack('<BBBBHHII', size % 256, size % 256, 0, 0, 1, 32, len(data), offset))
        images.extend(data)
    (directory / 'clipora.ico').write_bytes(header + images)
    (directory / 'clipora.png').write_bytes(data)


if __name__ == '__main__':
    export(ROOT / 'assets')
