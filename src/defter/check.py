"""Dosya bütünlüğü denetimi: her sayfa tam bir yerden gösterilmeli, ağaçlar sıralı olmalı."""

from __future__ import annotations

import struct

from .btree import BTree
from .errors import CorruptError
from .pager import Pager
from .pages import FREE, USABLE, Inner, Leaf, Link


class PageAudit:
    def __init__(self, pager: Pager):
        self._pager = pager
        self._seen = {0}

    def tree(self, tree: BTree) -> int:
        """Ağacı gezer, kayıt sayısını döndürür."""
        depths: set[int] = set()
        count = self._node(tree.root, None, None, 0, depths)
        if len(depths) > 1:
            raise CorruptError(f"{tree.root} köklü ağacın yaprakları farklı derinlikte.")
        return count

    def finish(self) -> None:
        """Boş listeyi de sayar ve sahipsiz sayfa kalmadığını doğrular."""
        number = self._pager.header.free_head
        while number:
            page = self._visit(number)
            if not isinstance(page, Link) or page.kind != FREE:
                raise CorruptError(f"{number}. sayfa boş listede ama boş değil.")
            number = page.next
        missing = set(range(self._pager.header.page_count)) - self._seen
        if missing:
            raise CorruptError(f"Sahipsiz sayfalar: {sorted(missing)[:10]}")

    def _visit(self, number: int) -> object:
        if number in self._seen:
            raise CorruptError(f"{number}. sayfa iki yerden gösteriliyor.")
        self._seen.add(number)
        return self._pager.read(number)

    def _node(self, number: int, low: bytes | None, high: bytes | None, depth: int, depths: set[int]) -> int:
        node = self._visit(number)
        if not isinstance(node, (Leaf, Inner)):
            raise CorruptError(f"{number}. sayfa ağaç düğümü değil.")
        if node.size != len(node.encode()) or node.size > USABLE:
            raise CorruptError(f"{number}. sayfanın boyutu tutmuyor.")
        keys = node.keys
        if any(a >= b for a, b in zip(keys, keys[1:])):
            raise CorruptError(f"{number}. sayfanın anahtarları sıralı değil.")
        if keys and ((low is not None and keys[0] < low) or (high is not None and keys[-1] >= high)):
            raise CorruptError(f"{number}. sayfa üst düğümün sınırları dışında.")
        if isinstance(node, Leaf):
            depths.add(depth)
            for value, overflow in zip(node.values, node.overflow):
                link = struct.unpack(">II", value)[1] if overflow else 0
                while link:
                    page = self._visit(link)
                    if not isinstance(page, Link):
                        raise CorruptError(f"{link}. sayfa taşma sayfası değil.")
                    link = page.next
            return len(keys)
        bounds = [low, *keys, high]
        return sum(
            self._node(child, bounds[i], bounds[i + 1], depth + 1, depths) for i, child in enumerate(node.children)
        )
