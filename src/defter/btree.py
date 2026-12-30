"""B+ ağacı: bayt dizisi anahtarları sıralı tutar.

Bütün değerler yapraklardadır. Kökün sayfa numarası hiç değişmez: kök dolunca
içeriği yeni bir sayfaya iner, tek çocuğu kalınca çocuğun içeriği köke çıkar.
"""

from __future__ import annotations

import struct
from bisect import bisect_left, bisect_right
from collections.abc import Iterator

from .errors import ConstraintError, CorruptError
from .pager import Pager
from .pages import OVERFLOW, USABLE, Inner, Leaf, Link, inner_cell_size, leaf_cell_size

# Bölünen her düğümün iki yarısı da sayfaya sığsın diye hücre, sayfanın dörtte birini geçmez.
MAX_KEY = 900
MAX_INLINE = 100
MIN_FILL = USABLE // 4

_POINTER = struct.Struct(">II")

Node = Leaf | Inner


class BTree:
    def __init__(self, pager: Pager, root: int):
        self._pager = pager
        self.root = root

    @staticmethod
    def create(pager: Pager) -> BTree:
        return BTree(pager, pager.allocate(Leaf([], [], [])))

    # Okuma

    def estimate(self) -> int:
        """Yaklaşık kayıt sayısı. Kökten tek bir yol izler, ağacı dolaşmaz."""
        node = self.node(self.root)
        count = 1
        while isinstance(node, Inner):
            count *= len(node.children)
            node = self.node(node.children[len(node.children) // 2])
        return count * len(node.keys)

    def get(self, key: bytes) -> bytes | None:
        node = self.node(self.root)
        while isinstance(node, Inner):
            node = self.node(node.children[bisect_right(node.keys, key)])
        i = bisect_left(node.keys, key)
        if i < len(node.keys) and node.keys[i] == key:
            return self._load(node, i)
        return None

    def scan(self, low: bytes = b"", high: bytes | None = None) -> Iterator[tuple[bytes, bytes]]:
        """low <= anahtar < high aralığını artan sırada gezer."""
        stack: list[tuple[Inner, int]] = []
        node = self.node(self.root)
        while True:
            while isinstance(node, Inner):
                i = bisect_right(node.keys, low)
                stack.append((node, i + 1))
                node = self.node(node.children[i])
            start = bisect_left(node.keys, low)
            stop = len(node.keys) if high is None else bisect_left(node.keys, high)
            for i in range(start, stop):
                yield node.keys[i], self._load(node, i)
            if stop < len(node.keys):
                return
            while stack:
                parent, i = stack.pop()
                if i < len(parent.children):
                    if high is not None and parent.keys[i - 1] >= high:
                        return
                    stack.append((parent, i + 1))
                    node = self.node(parent.children[i])
                    break
            else:
                return

    def scan_back(self, low: bytes = b"", high: bytes | None = None) -> Iterator[tuple[bytes, bytes]]:
        """Aynı aralığı azalan sırada gezer."""
        stack: list[tuple[Inner, int]] = []
        node = self.node(self.root)
        while True:
            while isinstance(node, Inner):
                i = len(node.keys) if high is None else bisect_left(node.keys, high)
                stack.append((node, i - 1))
                node = self.node(node.children[i])
            start = bisect_left(node.keys, low)
            stop = len(node.keys) if high is None else bisect_left(node.keys, high)
            for i in range(stop - 1, start - 1, -1):
                yield node.keys[i], self._load(node, i)
            if start > 0:
                return
            while stack:
                parent, i = stack.pop()
                if i >= 0:
                    if parent.keys[i] <= low:
                        return
                    stack.append((parent, i - 1))
                    node = self.node(parent.children[i])
                    break
            else:
                return

    def last_key(self) -> bytes | None:
        node = self.node(self.root)
        while isinstance(node, Inner):
            node = self.node(node.children[-1])
        return node.keys[-1] if node.keys else None

    # Yazma

    def put(self, key: bytes, value: bytes) -> None:
        if len(key) > MAX_KEY:
            raise ConstraintError(f"İndekslenen değer çok uzun: {len(key)} bayt, sınır {MAX_KEY}.")
        overflow = len(value) > MAX_INLINE and leaf_cell_size(key, value) > USABLE // 4
        if overflow:
            value = self._store_overflow(value)
        path = self._path(key)
        number, _ = path[-1]
        leaf = self._pager.write(number)
        assert isinstance(leaf, Leaf)
        i = bisect_left(leaf.keys, key)
        if i < len(leaf.keys) and leaf.keys[i] == key:
            if leaf.overflow[i]:
                self._free_overflow(leaf.values[i])
            leaf.size += len(value) - len(leaf.values[i])
            leaf.values[i] = value
            leaf.overflow[i] = overflow
        else:
            leaf.keys.insert(i, key)
            leaf.values.insert(i, value)
            leaf.overflow.insert(i, overflow)
            leaf.size += leaf_cell_size(key, value)
        self._repair(path, at_end=i == len(leaf.keys) - 1 and self._is_last(path))

    def delete(self, key: bytes) -> bool:
        path = self._path(key)
        leaf = self.node(path[-1][0])
        i = bisect_left(leaf.keys, key)
        if i == len(leaf.keys) or leaf.keys[i] != key:
            return False
        page = self._pager.write(path[-1][0])
        assert isinstance(page, Leaf)
        leaf = page
        if leaf.overflow[i]:
            self._free_overflow(leaf.values[i])
        leaf.size -= leaf_cell_size(key, leaf.values[i])
        del leaf.keys[i], leaf.values[i], leaf.overflow[i]
        self._repair(path, deleted=True)
        return True

    def drop(self) -> None:
        self._drop(self.root)

    def _drop(self, number: int) -> None:
        node = self.node(number)
        if isinstance(node, Inner):
            for child in node.children:
                self._drop(child)
        else:
            for value, overflow in zip(node.values, node.overflow):
                if overflow:
                    self._free_overflow(value)
        self._pager.free(number)

    def node(self, number: int) -> Node:
        page = self._pager.read(number)
        if not isinstance(page, (Leaf, Inner)):
            raise CorruptError(f"{number}. sayfa ağaç düğümü değil.")
        return page

    def _path(self, key: bytes) -> list[tuple[int, int]]:
        """Kökten yaprağa (sayfa, üst düğümdeki sıra) listesi."""
        path = [(self.root, 0)]
        node = self.node(self.root)
        while isinstance(node, Inner):
            i = bisect_right(node.keys, key)
            path.append((node.children[i], i))
            node = self.node(node.children[i])
        return path

    def _is_last(self, path: list[tuple[int, int]]) -> bool:
        return all(
            isinstance(parent := self.node(number), Inner) and i == len(parent.children) - 1
            for (number, _), (_, i) in zip(path, path[1:])
        )

    def _repair(self, path: list[tuple[int, int]], at_end: bool = False, deleted: bool = False) -> None:
        """Yapraktan köke çıkarak taşan düğümü böler, boşalanı komşusuyla birleştirir."""
        for depth in range(len(path) - 1, 0, -1):
            number, i = path[depth]
            node = self.node(number)
            parent = path[depth - 1][0]
            if node.size > USABLE:
                self._split(parent, i, at_end)
            elif deleted and node.size < MIN_FILL:
                self._refill(parent, i)
            else:
                # Ayırıcı anahtar değişmediyse yukarıda yapılacak iş yoktur.
                return
        root = self.node(self.root)
        if root.size > USABLE:
            child = self._pager.allocate(root.copy())
            self._pager.replace(self.root, Inner([], [child]))
            self._split(self.root, 0, at_end)
        elif isinstance(root, Inner) and not root.keys:
            child = root.children[0]
            self._pager.replace(self.root, self.node(child).copy())
            self._pager.free(child)

    def _split(self, parent_number: int, i: int, at_end: bool = False) -> None:
        # Sıralı eklemede sol yarı bir daha dolmaz, o yüzden dolu bırakılır.
        parent = self._pager.write(parent_number)
        assert isinstance(parent, Inner)
        node = self._pager.write(parent.children[i])
        if isinstance(node, Leaf):
            sizes = [leaf_cell_size(k, v) for k, v in zip(node.keys, node.values)]
            at = len(sizes) - 1 if at_end else _split_point(sizes)
            right: Node = Leaf(node.keys[at:], node.values[at:], node.overflow[at:])
            separator = _shortest_between(node.keys[at - 1], node.keys[at])
            left: Node = Leaf(node.keys[:at], node.values[:at], node.overflow[:at])
        else:
            assert isinstance(node, Inner)
            last = len(node.keys) - 2
            at = last if at_end else min(_split_point([inner_cell_size(k) for k in node.keys]), last)
            separator = node.keys[at]
            right = Inner(node.keys[at + 1 :], node.children[at + 1 :])
            left = Inner(node.keys[:at], node.children[: at + 1])
        self._pager.replace(parent.children[i], left)
        parent.children.insert(i + 1, self._pager.allocate(right))
        parent.keys.insert(i, separator)
        parent.size += inner_cell_size(separator)

    def _refill(self, parent_number: int, i: int) -> None:
        parent = self._pager.write(parent_number)
        assert isinstance(parent, Inner)
        if len(parent.children) == 1:
            return
        i = i - 1 if i > 0 else 0
        left_number, right_number = parent.children[i], parent.children[i + 1]
        merged = _join(self.node(left_number), parent.keys[i], self.node(right_number))
        self._pager.replace(left_number, merged)
        self._pager.free(right_number)
        parent.size -= inner_cell_size(parent.keys[i])
        del parent.keys[i], parent.children[i + 1]
        if merged.size > USABLE:
            self._split(parent_number, i)

    # Taşma zinciri

    def _load(self, leaf: Leaf, i: int) -> bytes:
        if not leaf.overflow[i]:
            return leaf.values[i]
        size, number = _POINTER.unpack(leaf.values[i])
        chunks = []
        while number:
            page = self._pager.read(number)
            if not isinstance(page, Link) or page.kind != OVERFLOW:
                raise CorruptError(f"{number}. sayfa taşma sayfası değil.")
            chunks.append(page.data)
            number = page.next
        value = b"".join(chunks)
        if len(value) != size:
            raise CorruptError("Taşma zinciri eksik.")
        return value

    def _store_overflow(self, value: bytes) -> bytes:
        number = 0
        for start in reversed(range(0, len(value), Link.CAPACITY)):
            number = self._pager.allocate(Link(OVERFLOW, number, value[start : start + Link.CAPACITY]))
        return _POINTER.pack(len(value), number)

    def _free_overflow(self, pointer: bytes) -> None:
        _, number = _POINTER.unpack(pointer)
        while number:
            page = self._pager.read(number)
            assert isinstance(page, Link)
            self._pager.free(number)
            number = page.next


def _split_point(sizes: list[int]) -> int:
    """Hücreleri bayt olarak iki eşit yarıya bölen sıra. İki yan da boş kalmaz."""
    half = sum(sizes) / 2
    total = 0
    for i, size in enumerate(sizes):
        total += size
        if total >= half:
            # Sınırdaki hücre hangi yana daha dengeli düşüyorsa oraya gider.
            i += total - half <= size / 2
            return min(max(i, 1), len(sizes) - 1)
    return len(sizes) - 1


def _shortest_between(left: bytes, right: bytes) -> bytes:
    """left < s <= right olan en kısa s. Üst düğümlere uzun anahtar taşımamak için."""
    for i, byte in enumerate(right):
        if i >= len(left) or left[i] != byte:
            return right[: i + 1]
    raise AssertionError("anahtarlar sıralı değil")


def _join(left: Node, separator: bytes, right: Node) -> Node:
    if isinstance(left, Leaf) and isinstance(right, Leaf):
        return Leaf(left.keys + right.keys, left.values + right.values, left.overflow + right.overflow)
    if isinstance(left, Inner) and isinstance(right, Inner):
        return Inner([*left.keys, separator, *right.keys], left.children + right.children)
    raise CorruptError("Komşu düğümler aynı seviyede değil.")
