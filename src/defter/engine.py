"""Veritabanı: komutları çalıştırır, tabloyu ve indeksleri birlikte günceller."""

from __future__ import annotations

import os
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field

from . import ast
from .access import FullScan
from .btree import BTree
from .check import PageAudit
from .codec import Value, after_prefix, decode_rowid, encode_key, encode_row, encode_rowid
from .errors import ConstraintError, CorruptError, DefterError, SqlError
from .expr import Row, TableScope
from .files import Disk, FileSystem, Memory
from .pager import CHECKPOINT_BYTES, Pager
from .parser import parse
from .plan import Planner, explain
from .schema import Catalog, ColumnInfo, Index, Table
from .values import INT_MAX, coerce, normalize


@dataclass(slots=True)
class Result:
    columns: list[str] = field(default_factory=list)
    rows: list[Row] = field(default_factory=list)
    #: INSERT, UPDATE ve DELETE'in dokunduğu satır sayısı.
    changed: int = 0
    last_rowid: int | None = None

    def __iter__(self) -> Iterator[Row]:
        return iter(self.rows)

    def one(self) -> Row | None:
        return self.rows[0] if self.rows else None


class Database:
    def __init__(self, path: str, fs: FileSystem | None = None, checkpoint_bytes: int = CHECKPOINT_BYTES):
        if fs is None:
            fs = Memory() if path == ":memory:" else Disk()
        self._pager = Pager(fs, path, checkpoint_bytes)
        self._catalog: Catalog | None = None

    def __enter__(self) -> Database:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        self._pager.close()

    @property
    def catalog(self) -> Catalog:
        if self._catalog is None:
            self._catalog = Catalog(self._pager)
        return self._catalog

    @property
    def in_transaction(self) -> bool:
        return self._pager.in_transaction

    def execute(self, sql: str, parameters: Sequence[object] = ()) -> Result:
        """Tek komut çalıştırır. ? işaretlerinin yerine sırayla parametreler geçer."""
        statements = parse(sql)
        if len(statements) != 1:
            raise SqlError("execute tek komut alır, birden çoğu için script kullan.")
        return self._run(statements[0], sql, [normalize(p) for p in parameters])

    def executemany(self, sql: str, rows: Iterable[Sequence[object]]) -> int:
        """Aynı komutu her satır için tek işlem içinde çalıştırır."""
        with self.transaction():
            return sum(self.execute(sql, row).changed for row in rows)

    def script(self, sql: str) -> list[Result]:
        return [self._run(statement, sql, []) for statement in parse(sql)]

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """Blok hatasız biterse kaydeder, hata çıkarsa hepsini geri alır. Açık işlem varsa ona katılır."""
        if self.in_transaction:
            yield
            return
        self._pager.begin()
        try:
            yield
        except BaseException:
            self._rollback()
            raise
        self._pager.commit()

    def check(self) -> int:
        """Dosyanın tutarlılığını denetler, toplam satır sayısını döndürür. Sorun varsa CorruptError."""
        audit = PageAudit(self._pager)
        audit.tree(BTree(self._pager, self._pager.header.catalog_root))
        total = 0
        for table in self.catalog.tables.values():
            total += audit.tree(table.tree)
            rows = {row[-1]: row for row in self._scan(table)}
            for index in table.indexes:
                audit.tree(index.tree)
                expected = {self._index_key(index, row) for row in rows.values()}
                if {key for key, _ in index.tree.scan()} != expected:
                    raise CorruptError(f"{index.name} indeksi tabloyla uyuşmuyor.")
        audit.finish()
        return total

    # Komutlar

    def _run(self, statement: ast.Statement, sql: str, parameters: list[Value]) -> Result:
        try:
            if isinstance(statement, ast.Transaction):
                return self._transaction_command(statement.action)
            if isinstance(statement, ast.Explain):
                return self._explain(statement.statement, parameters)
            if isinstance(statement, ast.Select):
                query = Planner(self.catalog, parameters).select(statement)
                return Result(query.columns, list(query.rows(())))
            with self._atomic():
                return self._change(statement, parameters)
        except SqlError as error:
            error.sql = error.sql or sql
            raise
        except RecursionError:
            raise SqlError("Sorgu çok derin.") from None

    @contextmanager
    def _atomic(self) -> Iterator[None]:
        """Komut ya bütünüyle uygulanır ya hiç. İşlem açık değilse komut kendi başına bir işlemdir."""
        own = not self.in_transaction
        if own:
            self._pager.begin()
        self._pager.begin_statement()
        try:
            yield
        except BaseException:
            self._pager.rollback_statement()
            self._catalog = None
            if own:
                self._rollback()
            raise
        self._pager.end_statement()
        if own:
            try:
                self._pager.commit()
            except BaseException:
                self._rollback()
                raise

    def _rollback(self) -> None:
        if self.in_transaction:
            self._pager.rollback()
        self._catalog = None

    def _transaction_command(self, action: str) -> Result:
        if action == "BEGIN":
            self._pager.begin()
        elif not self.in_transaction:
            raise DefterError("Açık bir işlem yok.")
        elif action == "COMMIT":
            self._pager.commit()
        else:
            self._rollback()
        return Result()

    def _change(self, statement: ast.Statement, parameters: list[Value]) -> Result:
        match statement:
            case ast.Insert():
                return self._insert(statement, parameters)
            case ast.Update():
                return self._update(statement, parameters)
            case ast.Delete():
                return self._delete(statement, parameters)
            case ast.CreateTable():
                self._create_table(statement, parameters)
            case ast.CreateIndex():
                self._create_index(statement)
            case ast.Drop():
                self._drop(statement)
        return Result()

    def _explain(self, statement: ast.Select | ast.Update | ast.Delete, parameters: list[Value]) -> Result:
        planner = Planner(self.catalog, parameters)
        if isinstance(statement, ast.Select):
            lines = explain(planner.select(statement), planner.subqueries)
        else:
            node, _ = planner.target(statement.table, statement.where, statement.position)
            lines = node.explain()
        return Result(["plan"], [(line,) for line in lines])

    # Tanımlar

    def _create_table(self, statement: ast.CreateTable, parameters: list[Value]) -> None:
        if statement.name.lower() in self.catalog.tables:
            if statement.if_not_exists:
                return
            raise SqlError(f"{statement.name} tablosu zaten var.", position=statement.position)
        names = [c.name.lower() for c in statement.columns]
        for name in names:
            if names.count(name) > 1 or name == "rowid":
                raise SqlError(f"{name} sütun adı kullanılamaz ya da tekrar ediyor.", position=statement.position)
        if sum(c.primary_key for c in statement.columns) > 1:
            raise SqlError("Tek PRIMARY KEY olabilir.", position=statement.position)

        compiler = Planner(self.catalog, parameters).compiler
        columns = []
        rowid_column = None
        for i, column in enumerate(statement.columns):
            default = compiler.constant(column.default) if column.default else None
            where = f"{statement.name}.{column.name}"
            not_null = column.not_null or column.primary_key
            columns.append(ColumnInfo(column.name, column.type, not_null, coerce(default, column.type, where)))
            if column.primary_key and column.type == "INTEGER":
                rowid_column = i
        table = Table(statement.name, columns, BTree.create(self._pager), rowid_column)
        self.catalog.add_table(table)
        for i, column in enumerate(statement.columns):
            if (column.unique or column.primary_key) and i != rowid_column:
                name = f"{table.name}_{column.name}_tekil"
                tree = BTree.create(self._pager)
                self.catalog.add_index(Index(name, table.name, (i,), True, tree, automatic=True))

    def _create_index(self, statement: ast.CreateIndex) -> None:
        if statement.name.lower() in self.catalog.indexes:
            if statement.if_not_exists:
                return
            raise SqlError(f"{statement.name} indeksi zaten var.", position=statement.position)
        table = self._table(statement.table, statement.position)
        columns = tuple(self._column(table, name, statement.position) for name in statement.columns)
        if len(set(columns)) != len(columns):
            raise SqlError("Aynı sütun iki kez yazılmış.", position=statement.position)
        index = Index(statement.name, table.name, columns, statement.unique, BTree.create(self._pager))
        for row in self._scan(table):
            self._index_put(table, index, row)
        self.catalog.add_index(index)

    def _drop(self, statement: ast.Drop) -> None:
        name = statement.name.lower()
        found: Table | Index | None
        found = self.catalog.tables.get(name) if statement.kind == "TABLE" else self.catalog.indexes.get(name)
        if found is None:
            if statement.if_exists:
                return
            kind = "tablo" if statement.kind == "TABLE" else "indeks"
            raise SqlError(f"{statement.name} adında {kind} yok.", position=statement.position)
        if isinstance(found, Table):
            self.catalog.drop_table(found)
        elif found.automatic:
            raise SqlError("PRIMARY KEY ya da UNIQUE indeksi silinemez.", position=statement.position)
        else:
            self.catalog.drop_index(found)

    # Satırlar

    def _insert(self, statement: ast.Insert, parameters: list[Value]) -> Result:
        table = self._table(statement.table, statement.position)
        if statement.columns is None:
            targets = list(range(len(table.columns)))
        else:
            targets = [self._column(table, name, statement.position) for name in statement.columns]
            if len(set(targets)) != len(targets):
                raise SqlError("Aynı sütun iki kez yazılmış.", position=statement.position)

        planner = Planner(self.catalog, parameters)
        rows: Iterable[Row]
        if isinstance(statement.rows, ast.Select):
            # Aynı tablodan okuyup aynı tabloya yazılabilir, bu yüzden önce hepsi okunur.
            rows = list(planner.select(statement.rows).rows(()))
        else:
            empty = TableScope([])
            rows = [tuple(planner.compiler.compile(e, empty)(()) for e in row) for row in statement.rows]

        changed = 0
        rowid = None
        for given in rows:
            if len(given) != len(targets):
                message = f"{len(targets)} sütun için {len(given)} değer verildi."
                raise SqlError(message, position=statement.position)
            values = [column.default for column in table.columns]
            for i, value in zip(targets, given):
                values[i] = value
            rowid = self._insert_row(table, values)
            changed += 1
        return Result(changed=changed, last_rowid=rowid)

    def _insert_row(self, table: Table, values: list[Value]) -> int:
        rowid = values[table.rowid_column] if table.rowid_column is not None else None
        if rowid is None:
            last = table.tree.last_key()
            rowid = decode_rowid(last) + 1 if last else 1
            if rowid > INT_MAX:
                raise ConstraintError(f"{table.name} tablosunda satır numarası kalmadı.")
            if table.rowid_column is not None:
                values[table.rowid_column] = rowid
        row = self._checked(table, values, rowid)
        self._put_row(table, row)
        return int(row[-1])  # type: ignore[arg-type]

    def _checked(self, table: Table, values: Sequence[Value], rowid: Value) -> Row:
        row = []
        for column, value in zip(table.columns, values):
            where = f"{table.name}.{column.name}"
            if value is None and column.not_null:
                raise ConstraintError(f"{where} boş olamaz.")
            row.append(coerce(value, column.type, where))
        return (*row, rowid if table.rowid_column is None else row[table.rowid_column])

    def _put_row(self, table: Table, row: Row) -> None:
        rowid = row[-1]
        assert isinstance(rowid, int)
        key = encode_rowid(rowid)
        if table.tree.get(key) is not None:
            name = table.columns[table.rowid_column].name if table.rowid_column is not None else "rowid"
            raise ConstraintError(f"{table.name}.{name} = {rowid} zaten var.")
        for index in table.indexes:
            self._index_put(table, index, row)
        stored = list(row[:-1])
        if table.rowid_column is not None:
            # Anahtarın kendisi zaten satır numarası, satırda ikinci kez yer tutmasın.
            stored[table.rowid_column] = None
        table.tree.put(key, encode_row(stored))

    def _remove_row(self, table: Table, row: Row) -> None:
        for index in table.indexes:
            index.tree.delete(self._index_key(index, row))
        rowid = row[-1]
        assert isinstance(rowid, int)
        table.tree.delete(encode_rowid(rowid))

    @staticmethod
    def _index_key(index: Index, row: Row) -> bytes:
        rowid = row[-1]
        assert isinstance(rowid, int)
        return encode_key([row[i] for i in index.columns]) + encode_rowid(rowid)

    def _index_put(self, table: Table, index: Index, row: Row) -> None:
        values = [row[i] for i in index.columns]
        if index.unique and None not in values:
            prefix = encode_key(values)
            if next(index.tree.scan(prefix, after_prefix(prefix)), None) is not None:
                names = ", ".join(f"{table.name}.{table.columns[i].name}" for i in index.columns)
                shown = ", ".join(map(repr, values))
                raise ConstraintError(f"{names} = {shown} zaten var.")
        index.tree.put(self._index_key(index, row), b"")

    def _update(self, statement: ast.Update, parameters: list[Value]) -> Result:
        table = self._table(statement.table, statement.position)
        planner = Planner(self.catalog, parameters)
        node, scope = planner.target(statement.table, statement.where, statement.position)
        assignments = [
            (self._column(table, name, statement.position), planner.compiler.compile(expr, scope))
            for name, expr in statement.assignments
        ]
        changes = []
        for old in node.rows(()):
            values = list(old[:-1])
            for i, value in assignments:
                values[i] = value(old)
            changes.append((old, self._checked(table, values, old[-1])))
        # Önce eskilerin hepsi silinir. Böylece id = id + 1 gibi bir değişiklik
        # henüz taşınmamış komşusuna takılmaz.
        for old, _ in changes:
            self._remove_row(table, old)
        for _, new in changes:
            self._put_row(table, new)
        return Result(changed=len(changes))

    def _delete(self, statement: ast.Delete, parameters: list[Value]) -> Result:
        table = self._table(statement.table, statement.position)
        node, _ = Planner(self.catalog, parameters).target(statement.table, statement.where, statement.position)
        rows = list(node.rows(()))
        for row in rows:
            self._remove_row(table, row)
        return Result(changed=len(rows))

    @staticmethod
    def _scan(table: Table) -> Iterator[Row]:
        return FullScan(table).fetch(())

    def _table(self, name: str, position: int) -> Table:
        table = self.catalog.tables.get(name.lower())
        if table is None:
            raise SqlError(f"{name} adında tablo yok.", position=position)
        return table

    @staticmethod
    def _column(table: Table, name: str, position: int) -> int:
        i = table.column(name)
        if i is None:
            raise SqlError(f"{table.name} tablosunda {name} sütunu yok.", position=position)
        return i


def connect(path: str | os.PathLike[str] = ":memory:") -> Database:
    """Veritabanını açar, dosya yoksa oluşturur. Yol verilmezse yalnızca bellekte çalışır."""
    return Database(os.fspath(path))
