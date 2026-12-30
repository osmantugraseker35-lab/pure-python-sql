"""Sayfa türleri ve diskteki biçimleri.

Her sayfa 4096 bayttır. İlk baytı türünü söyler, son dört baytı sağlamadır.
Bellekte Python nesnesi olarak durur, diske yazılırken encode() ile bayta çevrilir.
"""

from __future__ import annotations

import struct
import zlib

from .errors import CorruptError

PAGE_SIZE = 4096
#: Sağlamadan geriye kalan yer.
USABLE = PAGE_SIZE - 4

HEADER, LEAF, INNER, OVERFLOW, FREE = 1, 2, 3, 4, 5

_HEADER = struct.Struct(">B7sIIII")
_NODE = struct.Struct(">BH")
_CELL = struct.Struct(">HH")
_CHILD = struct.Struct(">I")
_LINK = struct.Struct(">BIH")

MAGIC = b"defter1"
_IS_OVERFLOW = 0x8000


class Header:
    """0. sayfa: dosyanın kimliği, boyutu ve boş sayfa listesinin başı."""

    __slots__ = ("page_count", "free_head", "catalog_root", "schema_version")

    def __init__(self, page_count: int, free_head: int, catalog_root: int, schema_version: int):
        self.page_count = page_count
        self.free_head = free_head
        self.catalog_root = catalog_root
        self.schema_version = schema_version

    def copy(self) -> Header:
        return Header(self.page_count, self.free_head, self.catalog_root, self.schema_version)

    def encode(self) -> bytes:
        return _HEADER.pack(HEADER, MAGIC, self.page_count, self.free_head, self.catalog_root, self.schema_version)


class Leaf:
    """Sıralı anahtar-değer çiftleri. Taşan değerin yerinde (uzunluk, ilk taşma sayfası) durur."""

    __slots__ = ("keys", "values", "overflow", "size")

    def __init__(self, keys: list[bytes], values: list[bytes], overflow: list[bool]):
        self.keys = keys
        self.values = values
        self.overflow = overflow
        self.size = _NODE.size + sum(map(leaf_cell_size, keys, values))

    def copy(self) -> Leaf:
        twin = Leaf.__new__(Leaf)
        twin.keys = self.keys.copy()
        twin.values = self.values.copy()
        twin.overflow = self.overflow.copy()
        twin.size = self.size
        return twin

    def encode(self) -> bytes:
        parts = [_NODE.pack(LEAF, len(self.keys))]
        for key, value, overflow in zip(self.keys, self.values, self.overflow):
            parts += (_CELL.pack(len(key), len(value) | (_IS_OVERFLOW if overflow else 0)), key, value)
        return b"".join(parts)


class Inner:
    """children[i] altındaki anahtarlar keys[i]'den küçüktür, keys[i] ve sonrası children[i+1]'dedir."""

    __slots__ = ("keys", "children", "size")

    def __init__(self, keys: list[bytes], children: list[int]):
        self.keys = keys
        self.children = children
        self.size = _NODE.size + _CHILD.size + sum(map(inner_cell_size, keys))

    def copy(self) -> Inner:
        twin = Inner.__new__(Inner)
        twin.keys = self.keys.copy()
        twin.children = self.children.copy()
        twin.size = self.size
        return twin

    def encode(self) -> bytes:
        parts = [_NODE.pack(INNER, len(self.keys)), _CHILD.pack(self.children[0])]
        for key, child in zip(self.keys, self.children[1:]):
            parts += (_CELL.pack(len(key), 0), key, _CHILD.pack(child))
        return b"".join(parts)


class Link:
    """Taşma ve boş sayfalar: bir sonrakini gösteren zincir."""

    __slots__ = ("kind", "next", "data")

    CAPACITY = USABLE - _LINK.size

    def __init__(self, kind: int, next_page: int, data: bytes = b""):
        self.kind = kind
        self.next = next_page
        self.data = data

    def copy(self) -> Link:
        return Link(self.kind, self.next, self.data)

    def encode(self) -> bytes:
        return _LINK.pack(self.kind, self.next, len(self.data)) + self.data


Page = Header | Leaf | Inner | Link


def leaf_cell_size(key: bytes, value: bytes) -> int:
    return _CELL.size + len(key) + len(value)


def inner_cell_size(key: bytes) -> int:
    return _CELL.size + _CHILD.size + len(key)


def encode_page(number: int, page: Page) -> bytes:
    data = page.encode()
    if len(data) > USABLE:
        raise AssertionError(f"sayfa taştı: {len(data)} bayt")
    data = data.ljust(USABLE, b"\0")
    return data + _checksum(number, data)


def _checksum(number: int, data: bytes) -> bytes:
    """Sayfa numarası da katılır ki yanlış yere yazılmış sağlam sayfa da belli olsun."""
    return zlib.crc32(data, number).to_bytes(4, "big")


def decode_page(number: int, data: bytes) -> Page:
    if data[USABLE:] != _checksum(number, data[:USABLE]):
        raise CorruptError(f"{number}. sayfa bozuk, sağlaması tutmuyor.")
    try:
        return _decode(data)
    except (struct.error, IndexError, ValueError) as error:
        raise CorruptError(f"{number}. sayfa okunamadı.") from error


def _decode(data: bytes) -> Page:
    kind = data[0]
    if kind == LEAF:
        return _decode_leaf(data)
    if kind == INNER:
        return _decode_inner(data)
    if kind in (OVERFLOW, FREE):
        _, next_page, length = _LINK.unpack_from(data)
        return Link(kind, next_page, data[_LINK.size : _LINK.size + length])
    if kind == HEADER:
        _, magic, *fields = _HEADER.unpack_from(data)
        if magic == MAGIC:
            return Header(*fields)
    raise ValueError("bilinmeyen sayfa türü")


def _decode_leaf(data: bytes) -> Leaf:
    _, count = _NODE.unpack_from(data)
    at = _NODE.size
    keys, values, overflow = [], [], []
    for _ in range(count):
        key_size, value_size = _CELL.unpack_from(data, at)
        at += _CELL.size
        overflow.append(bool(value_size & _IS_OVERFLOW))
        value_size &= ~_IS_OVERFLOW
        keys.append(data[at : at + key_size])
        at += key_size
        values.append(data[at : at + value_size])
        at += value_size
    if at > USABLE:
        raise ValueError("hücreler sayfadan uzun")
    return Leaf(keys, values, overflow)


def _decode_inner(data: bytes) -> Inner:
    _, count = _NODE.unpack_from(data)
    at = _NODE.size
    children = [_CHILD.unpack_from(data, at)[0]]
    at += _CHILD.size
    keys = []
    for _ in range(count):
        key_size, _ = _CELL.unpack_from(data, at)
        at += _CELL.size
        keys.append(data[at : at + key_size])
        at += key_size
        children.append(_CHILD.unpack_from(data, at)[0])
        at += _CHILD.size
    return Inner(keys, children)
