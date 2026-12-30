"""Sayfa yöneticisi: önbellek, işlemler ve boş sayfa listesi."""

from __future__ import annotations

from collections import OrderedDict
from typing import TypeVar

from .errors import CorruptError, DefterError
from .files import FileSystem
from .pages import FREE, PAGE_SIZE, Header, Leaf, Link, Page, decode_page, encode_page
from .wal import Wal

P = TypeVar("P", Header, Leaf, Link, Page)

CACHE_PAGES = 2000
CHECKPOINT_BYTES = 4 * 1024 * 1024


class Pager:
    def __init__(self, fs: FileSystem, path: str, checkpoint_bytes: int = CHECKPOINT_BYTES):
        self._lock = fs.lock(path + "-lock")
        try:
            self._file = fs.open(path)
            self._wal = Wal(fs.open(path + "-wal"))
            self._checkpoint_bytes = checkpoint_bytes
            self._cache: OrderedDict[int, Page] = OrderedDict()
            self._dirty: dict[int, Page] = {}
            self._undo: dict[int, Page | None] | None = None
            self._owned: set[int] = set()
            self.in_transaction = False
            if self._file.size() == 0 and not self._wal.pages():
                self._create()
            else:
                self._check_header()
        except BaseException:
            self._lock.close()
            raise

    def _create(self) -> None:
        self.begin()
        self._dirty[0] = Header(page_count=2, free_head=0, catalog_root=1, schema_version=0)
        self._dirty[1] = Leaf([], [], [])
        self.commit()

    def _check_header(self) -> None:
        try:
            if isinstance(self.read(0), Header):
                return
        except CorruptError:
            pass
        raise CorruptError("Bu bir defter dosyası değil ya da başlığı bozulmuş.")

    @property
    def header(self) -> Header:
        page = self.read(0)
        assert isinstance(page, Header)
        return page

    def read(self, number: int) -> Page:
        """Sayfayı okumak için verir. Değiştirmek için write() kullanılmalı."""
        page = self._dirty.get(number) or self._cache.get(number)
        if page is not None:
            if number in self._cache:
                self._cache.move_to_end(number)
            return page
        data = self._wal.read(number) or self._file.read(number * PAGE_SIZE, PAGE_SIZE)
        if len(data) != PAGE_SIZE:
            raise CorruptError(f"{number}. sayfa dosyada yok.")
        page = decode_page(number, data)
        self._remember(number, page)
        return page

    def write(self, number: int) -> Page:
        """Sayfanın bu komuta ait, değiştirilebilir kopyasını verir."""
        if not self.in_transaction:
            raise AssertionError("işlem dışında yazma")
        if number in self._owned:
            return self._dirty[number]
        page = self.read(number).copy()
        self._put(number, page)
        return page

    def replace(self, number: int, page: Page) -> None:
        self._put(number, page)

    def allocate(self, page: Page) -> int:
        header = self.write(0)
        assert isinstance(header, Header)
        if header.free_head:
            number = header.free_head
            free = self.read(number)
            if not isinstance(free, Link) or free.kind != FREE:
                raise CorruptError("Boş sayfa listesi bozuk.")
            header.free_head = free.next
        else:
            number = header.page_count
            header.page_count += 1
        self._put(number, page)
        return number

    def free(self, number: int) -> None:
        header = self.write(0)
        assert isinstance(header, Header)
        self._put(number, Link(FREE, header.free_head))
        header.free_head = number

    def _put(self, number: int, page: Page) -> None:
        if self._undo is not None and number not in self._undo:
            self._undo[number] = self._dirty.get(number)
        self._dirty[number] = page
        self._owned.add(number)

    # İşlemler

    def begin(self) -> None:
        if self.in_transaction:
            raise DefterError("Zaten açık bir işlem var.")
        self.in_transaction = True

    def commit(self) -> None:
        if self._dirty:
            self._wal.commit([(n, encode_page(n, page)) for n, page in sorted(self._dirty.items())])
            for number, page in self._dirty.items():
                self._remember(number, page)
        self._end_transaction()
        if self._wal.size > self._checkpoint_bytes:
            self.checkpoint()

    def rollback(self) -> None:
        self._end_transaction()

    def _end_transaction(self) -> None:
        self._dirty = {}
        self._undo = None
        self._owned.clear()
        self.in_transaction = False

    def begin_statement(self) -> None:
        """Komut yarıda hata verirse yalnızca onu geri almak için iz tutmaya başlar."""
        self._undo = {}
        self._owned.clear()

    def rollback_statement(self) -> None:
        for number, page in (self._undo or {}).items():
            if page is None:
                self._dirty.pop(number, None)
            else:
                self._dirty[number] = page
        self.end_statement()

    def end_statement(self) -> None:
        self._undo = None
        self._owned.clear()

    def checkpoint(self) -> None:
        """Günlükteki sayfaları asıl dosyaya taşır. Yarıda kalırsa günlük durduğu için tekrarlanır."""
        pages = self._wal.pages()
        if not pages:
            return
        for number in pages:
            data = self._wal.read(number)
            assert data is not None
            self._file.write(number * PAGE_SIZE, data)
        self._file.sync()
        self._wal.reset()

    def close(self) -> None:
        if self.in_transaction:
            self.rollback()
        self.checkpoint()
        self._wal.close()
        self._file.close()
        self._lock.close()

    def _remember(self, number: int, page: Page) -> None:
        self._cache[number] = page
        self._cache.move_to_end(number)
        if len(self._cache) > CACHE_PAGES:
            self._cache.popitem(last=False)
