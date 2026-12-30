"""Önden yazmalı günlük (write-ahead log).

Bir işlemin değiştirdiği sayfalar veritabanı dosyasına değil, önce günlüğün
sonuna yazılır. Son kayıtta "işlem tamam" işareti vardır. Makine yazmanın
ortasında kapanırsa işareti olmayan kayıtlar açılışta yok sayılır, böylece işlem
ya bütünüyle vardır ya hiç yoktur.

Her kaydın özeti (crc32) bir öncekinin özetini de içerir. Bozuk bir kayıttan
sonrası, tek başına doğru görünse bile zincire uymadığı için okunmaz.
"""

from __future__ import annotations

import os
import struct
import zlib

from .files import File
from .pages import PAGE_SIZE

_HEADER = struct.Struct(">8s8sI")
_FRAME = struct.Struct(">III")
_FRAME_SIZE = _FRAME.size + PAGE_SIZE
MAGIC = b"defterwl"


class Wal:
    def __init__(self, file: File):
        self._file = file
        self._offsets: dict[int, int] = {}
        self._end = 0
        self._crc = 0
        self._recover()

    @property
    def size(self) -> int:
        return self._end

    def pages(self) -> list[int]:
        return sorted(self._offsets)

    def read(self, page: int) -> bytes | None:
        offset = self._offsets.get(page)
        return None if offset is None else self._file.read(offset, PAGE_SIZE)

    def commit(self, pages: list[tuple[int, bytes]]) -> None:
        if self._end == 0:
            self._start()
        crc = self._crc
        offsets = {}
        frames = bytearray()
        for i, (number, data) in enumerate(pages):
            last = i == len(pages) - 1
            crc = _checksum(crc, number, last, data)
            offsets[number] = self._end + len(frames) + _FRAME.size
            frames += _FRAME.pack(number, last, crc)
            frames += data
        self._file.write(self._end, bytes(frames))
        self._file.sync()
        self._offsets.update(offsets)
        self._end += len(frames)
        self._crc = crc

    def reset(self) -> None:
        """Sayfalar asıl dosyaya geçtikten sonra günlüğü boşaltır."""
        self._file.truncate(0)
        self._file.sync()
        self._offsets.clear()
        self._end = 0

    def close(self) -> None:
        self._file.close()

    def _start(self) -> None:
        # Tuz her seferinde değişir ki eski günlükten kalan kayıtlar yenisine uymasın.
        salt = os.urandom(8)
        crc = zlib.crc32(MAGIC + salt)
        self._file.write(0, _HEADER.pack(MAGIC, salt, crc))
        self._end = _HEADER.size
        self._crc = crc

    def _recover(self) -> None:
        header = self._file.read(0, _HEADER.size)
        if len(header) < _HEADER.size:
            return
        magic, salt, crc = _HEADER.unpack(header)
        if magic != MAGIC or crc != zlib.crc32(MAGIC + salt):
            return
        self._end = _HEADER.size
        self._crc = crc
        offset = _HEADER.size
        pending: dict[int, int] = {}
        while len(frame := self._file.read(offset, _FRAME_SIZE)) == _FRAME_SIZE:
            number, last, expected = _FRAME.unpack_from(frame)
            crc = _checksum(crc, number, last, frame[_FRAME.size :])
            if crc != expected:
                break
            pending[number] = offset + _FRAME.size
            offset += _FRAME_SIZE
            if last:
                self._offsets.update(pending)
                pending.clear()
                self._end = offset
                self._crc = crc


def _checksum(previous: int, number: int, last: int, data: bytes) -> int:
    return zlib.crc32(data, zlib.crc32(_FRAME.pack(number, last, previous)))
