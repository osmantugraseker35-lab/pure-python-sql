"""Bir tablonun satırlarına ulaşma yolları: tam tarama, birincil anahtar, indeks, karma tablo.

Yol yalnızca okunacak satırları azaltır. Koşullar bulunan satırlarda ayrıca
sınandığı için sınırların biraz geniş tutulması sonucu bozmaz.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from itertools import product
from typing import Protocol

from .codec import Value, after_prefix, decode_row, decode_rowid, encode_key, encode_rowid
from .expr import Compiled, Row
from .schema import Index, Table
from .values import INT_MAX, INT_MIN


class NoRows(Exception):
    """Koşul hiçbir satırda doğru olamaz."""


@dataclass(slots=True)
class Range:
    """Tek sütun üzerindeki sınırlar. Her biri (işleç, değer işlevi)."""

    low: tuple[str, Compiled] | None = None
    high: tuple[str, Compiled] | None = None


class Access(Protocol):
    reverse: bool

    def fetch(self, row: Row) -> Iterator[Row]: ...
    def describe(self) -> str: ...


def table_row(table: Table, rowid: int, data: bytes) -> Row:
    row = decode_row(data)
    i = table.rowid_column
    if i is None:
        return (*row, rowid)
    return (*row[:i], rowid, *row[i + 1 :], rowid)


@dataclass(slots=True)
class FullScan:
    table: Table
    reverse: bool = False

    def fetch(self, row: Row) -> Iterator[Row]:
        scan = self.table.tree.scan_back if self.reverse else self.table.tree.scan
        for key, data in scan():
            yield table_row(self.table, decode_rowid(key), data)

    def describe(self) -> str:
        return "tüm tablo"


@dataclass(slots=True)
class RowidLookup:
    table: Table
    values: Sequence[Compiled]
    text: str
    reverse: bool = False

    def fetch(self, row: Row) -> Iterator[Row]:
        rowids = {exact(value(row), "INTEGER") for value in self.values} - {None}
        for rowid in sorted(rowids, reverse=self.reverse):  # type: ignore[type-var]
            assert isinstance(rowid, int)
            data = self.table.tree.get(encode_rowid(rowid))
            if data is not None:
                yield table_row(self.table, rowid, data)

    def describe(self) -> str:
        return f"birincil anahtar ({self.text})"


@dataclass(slots=True)
class RowidRange:
    table: Table
    range: Range
    text: str
    reverse: bool = False

    def fetch(self, row: Row) -> Iterator[Row]:
        try:
            low, high = key_range(b"", self.range, "INTEGER", row, _encode_rowid)
        except NoRows:
            return
        scan = self.table.tree.scan_back if self.reverse else self.table.tree.scan
        for key, data in scan(low, high):
            yield table_row(self.table, decode_rowid(key), data)

    def describe(self) -> str:
        return f"birincil anahtar aralığı ({self.text})"


@dataclass(slots=True)
class IndexScan:
    table: Table
    index: Index
    #: Baştaki sütunların her biri için eşit olabileceği değerler.
    equals: Sequence[Sequence[Compiled]]
    range: Range | None
    text: str
    reverse: bool = False

    def fetch(self, row: Row) -> Iterator[Row]:
        columns = [self.table.columns[i] for i in self.index.columns]
        choices = []
        for values, column in zip(self.equals, columns):
            choices.append({exact(value(row), column.type) for value in values} - {None})
        scan = self.index.tree.scan_back if self.reverse else self.index.tree.scan
        for prefix in sorted(map(encode_key, product(*choices)), reverse=self.reverse):
            low: bytes = prefix
            high = after_prefix(prefix)
            if self.range is not None:
                try:
                    low, high = key_range(prefix, self.range, columns[len(choices)].type, row, _encode_one)
                except NoRows:
                    return
            for key, _ in scan(low, high):
                rowid = decode_rowid(key)
                data = self.table.tree.get(encode_rowid(rowid))
                assert data is not None, "indeks olmayan satırı gösteriyor"
                yield table_row(self.table, rowid, data)

    def describe(self) -> str:
        return f"indeks {self.index.name} ({self.text})" if self.text else f"indeks {self.index.name}, sıralı"


@dataclass(slots=True)
class HashLookup:
    """Tabloyu bir kez okuyup eşitlik sütunlarına göre bellekte gruplar."""

    table: Table
    columns: Sequence[int]
    values: Sequence[Compiled]
    text: str
    reverse: bool = False
    _buckets: dict[Row, list[Row]] | None = None

    def fetch(self, row: Row) -> Iterator[Row]:
        if self._buckets is None:
            self._buckets = {}
            for inner in FullScan(self.table).fetch(()):
                key = tuple(inner[i] for i in self.columns)
                if None not in key:
                    self._buckets.setdefault(key, []).append(inner)
        return iter(self._buckets.get(tuple(value(row) for value in self.values), ()))

    def describe(self) -> str:
        return f"karma tablo ({self.text})"


def exact(value: Value, column_type: str) -> Value:
    """Değerin sütun türündeki tam karşılığı, yoksa None. None hiçbir şeye eşit değildir."""
    if column_type == "TEXT":
        return value if isinstance(value, str) else None
    if value is None or isinstance(value, str):
        return None
    if column_type == "REAL":
        return float(value) if float(value) == value else None
    if isinstance(value, float):
        return int(value) if value.is_integer() and INT_MIN <= value <= INT_MAX else None
    return value


def _encode_one(value: Value) -> bytes:
    return encode_key((value,))


def _encode_rowid(value: Value) -> bytes:
    assert isinstance(value, int)
    return encode_rowid(value)


def key_range(
    prefix: bytes, bounds: Range, column_type: str, row: Row, encode: Callable[[Value], bytes]
) -> tuple[bytes, bytes | None]:
    low = prefix
    high = after_prefix(prefix)
    if bounds.low:
        op, value = bounds.low
        bound = _adapt(op, value(row), column_type)
        if bound:
            key = prefix + encode(bound[1])
            low = key if bound[0] == ">=" else after_prefix(key) or low
    if bounds.high:
        op, value = bounds.high
        bound = _adapt(op, value(row), column_type)
        if bound:
            key = prefix + encode(bound[1])
            high = key if bound[0] == "<" else after_prefix(key)
    return low, high


def _adapt(op: str, value: Value, column_type: str) -> tuple[str, Value] | None:
    """Sınırı sütun türüne çevirir. None, sınır yok demektir."""
    if value is None:
        raise NoRows
    upward = op in (">", ">=")
    if isinstance(value, str) != (column_type == "TEXT"):
        # Sayılar metinlerden önce sıralanır.
        if upward == (column_type == "TEXT"):
            return None
        raise NoRows
    if isinstance(value, str):
        return op, value
    if column_type == "REAL":
        number = float(value)
        if number == value:
            return op, number
        return (">=", math.nextafter(number, -math.inf)) if upward else ("<=", math.nextafter(number, math.inf))
    if value > INT_MAX or value < INT_MIN:
        if (value > 0) == upward:
            raise NoRows
        return None
    if isinstance(value, float) and not value.is_integer():
        return (">=", math.ceil(value)) if upward else ("<=", math.floor(value))
    return op, int(value)
