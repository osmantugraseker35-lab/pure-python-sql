"""Dosya erişimi. Çökme testleri aynı arayüzü sahte bir diskle doldurur."""

from __future__ import annotations

import os
import sys
from typing import Protocol

from .errors import LockedError


class File(Protocol):
    def read(self, offset: int, size: int) -> bytes: ...
    def write(self, offset: int, data: bytes) -> None: ...
    def truncate(self, size: int) -> None: ...
    def sync(self) -> None: ...
    def size(self) -> int: ...
    def close(self) -> None: ...


class FileSystem(Protocol):
    def open(self, path: str) -> File: ...
    def lock(self, path: str) -> File: ...


class DiskFile:
    def __init__(self, path: str):
        flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0)
        self._file = os.fdopen(os.open(path, flags, 0o644), "r+b", buffering=0)

    def read(self, offset: int, size: int) -> bytes:
        self._file.seek(offset)
        chunks = []
        while size > 0 and (chunk := self._file.read(size)):
            chunks.append(chunk)
            size -= len(chunk)
        return b"".join(chunks)

    def write(self, offset: int, data: bytes) -> None:
        self._file.seek(offset)
        view = memoryview(data)
        while view:
            view = view[self._file.write(view) :]

    def truncate(self, size: int) -> None:
        self._file.truncate(size)

    def sync(self) -> None:
        os.fsync(self._file.fileno())

    def size(self) -> int:
        return os.fstat(self._file.fileno()).st_size

    def close(self) -> None:
        self._file.close()

    def acquire(self) -> bool:
        try:
            if sys.platform == "win32":
                import msvcrt

                self._file.seek(0)
                msvcrt.locking(self._file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(self._file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        return True


class Disk:
    def open(self, path: str) -> File:
        return DiskFile(path)

    def lock(self, path: str) -> File:
        """Kilit, dosya kapanınca ya da süreç ölünce işletim sistemi tarafından bırakılır."""
        file = DiskFile(path)
        if not file.acquire():
            file.close()
            raise LockedError("Veritabanı başka bir süreçte açık.")
        return file


class MemoryFile:
    def __init__(self) -> None:
        self.data = bytearray()

    def read(self, offset: int, size: int) -> bytes:
        return bytes(self.data[offset : offset + size])

    def write(self, offset: int, data: bytes) -> None:
        if len(self.data) < offset:
            self.data.extend(bytes(offset - len(self.data)))
        self.data[offset : offset + len(data)] = data

    def truncate(self, size: int) -> None:
        del self.data[size:]

    def sync(self) -> None:
        pass

    def size(self) -> int:
        return len(self.data)

    def close(self) -> None:
        pass


class Memory:
    def __init__(self) -> None:
        self.files: dict[str, MemoryFile] = {}

    def open(self, path: str) -> File:
        return self.files.setdefault(path, MemoryFile())

    def lock(self, path: str) -> File:
        return MemoryFile()
