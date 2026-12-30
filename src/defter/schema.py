"""Tablo ve indeks tanımları. Katalog da 1. sayfada kökü olan sıradan bir B+ ağacıdır."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from .btree import BTree
from .codec import Value, decode_row, encode_row
from .errors import CorruptError, SqlError
from .pager import Pager


@dataclass(slots=True)
class ColumnInfo:
    name: str
    type: str
    not_null: bool = False
    default: Value = None


@dataclass(slots=True)
class Index:
    name: str
    table: str
    columns: tuple[int, ...]
    unique: bool
    tree: BTree
    #: PRIMARY KEY ya da UNIQUE için kendiliğinden açıldı, tek başına silinemez.
    automatic: bool = False


@dataclass(slots=True)
class Table:
    name: str
    columns: list[ColumnInfo]
    tree: BTree
    #: INTEGER PRIMARY KEY sütunu satır numarasının kendisidir, ayrıca indeks istemez.
    rowid_column: int | None = None
    indexes: list[Index] = field(default_factory=list)

    def column(self, name: str) -> int | None:
        lowered = name.lower()
        for i, column in enumerate(self.columns):
            if column.name.lower() == lowered:
                return i
        return None


class Catalog:
    def __init__(self, pager: Pager):
        self._pager = pager
        self._tree = BTree(pager, pager.header.catalog_root)
        self.version = pager.header.schema_version
        self.tables: dict[str, Table] = {}
        self.indexes: dict[str, Index] = {}
        rows = [decode_row(value) for _, value in self._tree.scan()]
        for row in rows:
            if row[0] == "table":
                table = _table_from(row, pager)
                self.tables[table.name.lower()] = table
        for row in rows:
            if row[0] == "index":
                index = _index_from(row, pager)
                self._attach(index)

    def table(self, name: str) -> Table:
        table = self.tables.get(name.lower())
        if table is None:
            raise SqlError(f"{name} adında tablo yok.")
        return table

    def add_table(self, table: Table) -> None:
        self.tables[table.name.lower()] = table
        row: list[Value] = ["table", table.name, table.tree.root, table.rowid_column]
        for column in table.columns:
            row += (column.name, column.type, int(column.not_null), column.default)
        self._tree.put(_key("table", table.name), encode_row(row))
        self._bump()

    def add_index(self, index: Index) -> None:
        self._attach(index)
        row: list[Value] = ["index", index.name, index.table, index.tree.root]
        row += (int(index.unique), int(index.automatic), *index.columns)
        self._tree.put(_key("index", index.name), encode_row(row))
        self._bump()

    def drop_table(self, table: Table) -> None:
        for index in list(table.indexes):
            self.drop_index(index)
        table.tree.drop()
        del self.tables[table.name.lower()]
        self._tree.delete(_key("table", table.name))
        self._bump()

    def drop_index(self, index: Index) -> None:
        index.tree.drop()
        self.table(index.table).indexes.remove(index)
        del self.indexes[index.name.lower()]
        self._tree.delete(_key("index", index.name))
        self._bump()

    def _attach(self, index: Index) -> None:
        table = self.tables.get(index.table.lower())
        if table is None:
            raise CorruptError(f"{index.name} indeksinin tablosu yok.")
        table.indexes.append(index)
        self.indexes[index.name.lower()] = index

    def _bump(self) -> None:
        header = self._pager.write(0)
        header.schema_version += 1  # type: ignore[union-attr]
        self.version = header.schema_version  # type: ignore[union-attr]


def _key(kind: str, name: str) -> bytes:
    return f"{kind}:{name.lower()}".encode()


def _table_from(row: Sequence[Value], pager: Pager) -> Table:
    _, name, root, rowid_column, *rest = row
    columns = [
        ColumnInfo(str(rest[i]), str(rest[i + 1]), bool(rest[i + 2]), rest[i + 3]) for i in range(0, len(rest), 4)
    ]
    assert isinstance(root, int) and (rowid_column is None or isinstance(rowid_column, int))
    return Table(str(name), columns, BTree(pager, root), rowid_column)


def _index_from(row: Sequence[Value], pager: Pager) -> Index:
    _, name, table, root, unique, automatic, *columns = row
    assert isinstance(root, int)
    positions = tuple(c for c in columns if isinstance(c, int))
    return Index(str(name), str(table), positions, bool(unique), BTree(pager, root), bool(automatic))


def table_sql(table: Table) -> str:
    """Tanımı yeniden CREATE TABLE olarak yazar."""
    lines = []
    single = {i.columns[0] for i in table.indexes if i.automatic}
    for n, column in enumerate(table.columns):
        parts = [quote(column.name), column.type]
        if n == table.rowid_column:
            parts.append("PRIMARY KEY")
        elif n in single:
            parts.append("UNIQUE")
        if column.not_null and n != table.rowid_column:
            parts.append("NOT NULL")
        if column.default is not None:
            parts.append(f"DEFAULT {literal(column.default)}")
        lines.append("  " + " ".join(parts))
    return f"CREATE TABLE {quote(table.name)} (\n" + ",\n".join(lines) + "\n);"


def index_sql(index: Index, table: Table) -> str:
    names = ", ".join(quote(table.columns[i].name) for i in index.columns)
    unique = "UNIQUE " if index.unique else ""
    return f"CREATE {unique}INDEX {quote(index.name)} ON {quote(table.name)} ({names});"


def quote(name: str) -> str:
    from .lexer import KEYWORDS

    if name.isidentifier() and name.upper() not in KEYWORDS:
        return name
    return '"' + name.replace('"', '""') + '"'


def literal(value: Value) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, str):
        return "'" + value.replace("'", "''") + "'"
    return repr(value)
