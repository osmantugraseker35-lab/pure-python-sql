"""İfadeleri Python işlevlerine derler.

Çalışma sırasında satır, düz bir demettir. İç içe sorgularda dıştaki satır
içtekinin önüne eklenir, bu yüzden dış sütuna erişmek de sıradan bir indeks erişimidir.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from operator import itemgetter
from typing import TYPE_CHECKING, Protocol

from . import ast, values
from .codec import Value
from .errors import SqlError
from .schema import Table, literal, quote

if TYPE_CHECKING:
    from .plan import Query

Row = tuple[Value, ...]
Compiled = Callable[[Row], Value]


@dataclass(frozen=True, slots=True)
class Slot(ast.Expr):
    """Satırdaki yeri belli olmuş sütun."""

    index: int


class Source:
    """FROM içindeki bir tablo. offset, birleştirme sırası belli olunca atanır."""

    def __init__(self, table: Table, alias: str):
        self.table = table
        self.alias = alias
        self.offset = -1
        # Sonda gizli satır numarası bulunur.
        self.width = len(table.columns) + 1

    def column(self, name: str) -> int | None:
        i = self.table.column(name)
        if i is None and name.lower() == "rowid":
            return self.width - 1
        return i


class Scope(Protocol):
    @property
    def width(self) -> int: ...
    def resolve(self, column: ast.Column) -> int | None: ...
    def replacement(self, expr: ast.Expr) -> int | None: ...


class TableScope:
    def __init__(self, sources: Sequence[Source], parent: Scope | None = None):
        self.sources = sources
        self.parent = parent
        self.uses_outer = False
        self.base = parent.width if parent else 0

    @property
    def width(self) -> int:
        return self.base + sum(s.width for s in self.sources)

    def find(self, column: ast.Column) -> tuple[Source, int] | None:
        found = []
        for source in self.sources:
            if column.table is None or column.table.lower() == source.alias.lower():
                i = source.column(column.name)
                if i is not None:
                    found.append((source, i))
        if len(found) > 1:
            raise SqlError(f"{column.name} birden çok tabloda var, tablo adıyla yaz.", position=column.position)
        return found[0] if found else None

    def resolve(self, column: ast.Column) -> int | None:
        found = self.find(column)
        if found:
            source, i = found
            return source.offset + i
        outer = self.parent.resolve(column) if self.parent else None
        self.uses_outer |= outer is not None
        return outer

    def replacement(self, expr: ast.Expr) -> int | None:
        return None

    def bind(self, expr: ast.Expr) -> ast.Expr:
        """Adları satırdaki yere çevirir ki x ile tablo.x aynı sütunsa aynı ifade sayılsın."""

        def change(node: ast.Expr) -> ast.Expr:
            if isinstance(node, ast.Column):
                index = self.resolve(node)
                if index is not None:
                    return Slot(index)
            return node

        return rewrite(expr, change)


class GroupScope:
    """GROUP BY sonrası: yalnızca grup ifadeleri ve toplama işlevleri görünür."""

    def __init__(self, inner: TableScope, groups: Sequence[ast.Expr]):
        self.inner = inner
        self.base = inner.base
        self.items: list[ast.Expr] = [inner.bind(g) for g in groups]

    @property
    def width(self) -> int:
        return self.base + len(self.items)

    def resolve(self, column: ast.Column) -> int | None:
        index = self.inner.resolve(column)
        if index is None or index < self.base:
            return index
        if Slot(index) in self.items:
            return self.base + self.items.index(Slot(index))
        name = column.name if column.table is None else f"{column.table}.{column.name}"
        raise SqlError(f"{name} ne GROUP BY içinde ne de bir toplama işlevinde geçiyor.", position=column.position)

    def replacement(self, expr: ast.Expr) -> int | None:
        if isinstance(expr, ast.Literal):
            return None
        bound = self.inner.bind(expr)
        return self.base + self.items.index(bound) if bound in self.items else None


_FIELD_NAMES: dict[type, tuple[str, ...]] = {}


def _field_names(expr: ast.Expr) -> tuple[str, ...]:
    names = _FIELD_NAMES.get(type(expr))
    if names is None:
        names = tuple(f.name for f in dataclasses.fields(expr) if f.name != "position")
        _FIELD_NAMES[type(expr)] = names
    return names


def children(expr: ast.Expr) -> Iterator[ast.Expr]:
    """Doğrudan alt ifadeler. Alt sorguların içine girmez."""
    for name in _field_names(expr):
        value = getattr(expr, name)
        if isinstance(value, ast.Expr):
            yield value
        elif isinstance(value, tuple):
            for item in value:
                if isinstance(item, ast.Expr):
                    yield item
                elif isinstance(item, tuple):
                    yield from (x for x in item if isinstance(x, ast.Expr))


def walk(expr: ast.Expr) -> Iterator[ast.Expr]:
    yield expr
    for child in children(expr):
        yield from walk(child)


def rewrite(expr: ast.Expr, change: Callable[[ast.Expr], ast.Expr]) -> ast.Expr:
    def visit(value: object) -> object:
        if isinstance(value, ast.Expr):
            return rewrite(value, change)
        if isinstance(value, tuple):
            return tuple(visit(v) for v in value)
        return value

    updates = {name: visit(getattr(expr, name)) for name in _field_names(expr)}
    return change(dataclasses.replace(expr, **updates))  # type: ignore[arg-type]


def has_subquery(expr: ast.Expr) -> bool:
    return any(isinstance(e, (ast.Subquery, ast.Exists, ast.InSelect)) for e in walk(expr))


def is_aggregate(expr: ast.Expr) -> bool:
    return isinstance(expr, ast.Call) and expr.name in values.AGGREGATES


def conjuncts(expr: ast.Expr | None) -> list[ast.Expr]:
    """a AND b AND c koşulunu parçalarına ayırır."""
    if expr is None:
        return []
    if isinstance(expr, ast.Binary) and expr.op == "AND":
        return conjuncts(expr.left) + conjuncts(expr.right)
    return [expr]


class Compiler:
    def __init__(self, parameters: Sequence[Value], plan_query: Callable[[ast.Select, Scope], Query]):
        self.parameters = parameters
        self._plan_query = plan_query

    def predicate(self, exprs: Sequence[ast.Expr], scope: Scope) -> Callable[[Row], bool]:
        """Bütün koşullar kesin doğruysa True. NULL, bilinmiyor demektir ve satırı geçirmez."""
        tests = [self.compile(e, scope) for e in exprs]
        truth = values.truth
        if len(tests) == 1:
            test = tests[0]
            return lambda row: truth(test(row)) is True
        return lambda row: all(truth(test(row)) is True for test in tests)

    def constant(self, expr: ast.Expr) -> Value:
        return self.compile(expr, TableScope([]))(())

    def compile(self, expr: ast.Expr, scope: Scope) -> Compiled:
        replaced = scope.replacement(expr)
        if replaced is not None:
            return itemgetter(replaced)
        match expr:
            case ast.Literal(value=value):
                if isinstance(value, int) and not values.INT_MIN <= value <= values.INT_MAX:
                    value = float(value)
                return _constant(value)
            case ast.Parameter(index=index):
                if index >= len(self.parameters):
                    raise SqlError(f"{index + 1}. parametre verilmedi.", position=expr.position)
                return _constant(self.parameters[index])
            case ast.Column():
                slot = scope.resolve(expr)
                if slot is None:
                    name = expr.name if expr.table is None else f"{expr.table}.{expr.name}"
                    raise SqlError(f"{name} adında sütun yok.", position=expr.position)
                return itemgetter(slot)
            case ast.Unary(op="NOT"):
                operand = self.compile(expr.operand, scope)
                return lambda row: None if (t := values.truth(operand(row))) is None else int(not t)
            case ast.Unary():
                operand = self.compile(expr.operand, scope)
                return lambda row: values.negate(operand(row))
            case ast.Binary(op="AND"):
                return _and(self.compile(expr.left, scope), self.compile(expr.right, scope))
            case ast.Binary(op="OR"):
                return _or(self.compile(expr.left, scope), self.compile(expr.right, scope))
            case ast.Binary():
                apply = values.COMPARE.get(expr.op) or values.ARITHMETIC[expr.op]
                left, right = self.compile(expr.left, scope), self.compile(expr.right, scope)
                return lambda row: apply(left(row), right(row))
            case ast.IsNull(negated=negated):
                operand = self.compile(expr.operand, scope)
                return lambda row: int((operand(row) is None) != negated)
            case ast.Like(negated=negated):
                operand = self.compile(expr.operand, scope)
                pattern = self.compile(expr.pattern, scope)
                escape = self.compile(expr.escape, scope) if expr.escape else _constant(None)
                return _maybe_not(lambda row: values.like(operand(row), pattern(row), escape(row)), negated)
            case ast.InList():
                return self._in_list(expr, scope)
            case ast.InSelect():
                return self._in_select(expr, scope)
            case ast.Exists(select=select):
                rows = self._subquery(select, scope, limit=1)
                return lambda row: int(bool(rows(row)))
            case ast.Subquery(select=select):
                rows = self._subquery(select, scope, limit=1, single=True, position=expr.position)
                return lambda row: found[0][0] if (found := rows(row)) else None
            case ast.Case():
                return self._case(expr, scope)
            case ast.Cast(type=target):
                operand = self.compile(expr.operand, scope)
                return lambda row: values.cast(operand(row), target)
            case ast.Call():
                return self._call(expr, scope)
        raise AssertionError(f"derlenemeyen ifade: {expr!r}")

    def _in_list(self, expr: ast.InList, scope: Scope) -> Compiled:
        operand = self.compile(expr.operand, scope)
        items = [self.compile(item, scope) for item in expr.items]
        if all(isinstance(item, (ast.Literal, ast.Parameter)) for item in expr.items):
            known = [item(()) for item in items]
            return _maybe_not(_member(operand, lambda row: known), expr.negated)
        return _maybe_not(_member(operand, lambda row: [item(row) for item in items]), expr.negated)

    def _in_select(self, expr: ast.InSelect, scope: Scope) -> Compiled:
        operand = self.compile(expr.operand, scope)
        rows = self._subquery(expr.select, scope, single=True, position=expr.position)
        last: list[object] = [None, frozenset()]

        def items(row: Row) -> frozenset[Value]:
            found = rows(row)
            # Dış satıra bağlı olmayan sorgu hep aynı listeyi döndürür, küme bir kez kurulur.
            if last[0] is not found:
                last[0], last[1] = found, frozenset(r[0] for r in found)
            return last[1]  # type: ignore[return-value]

        return _maybe_not(_member(operand, items), expr.negated)

    def _subquery(
        self,
        select: ast.Select,
        scope: Scope,
        limit: int | None = None,
        single: bool = False,
        position: int = 0,
    ) -> Callable[[Row], list[Row]]:
        query = self._plan_query(select, scope)
        if single and len(query.columns) != 1:
            raise SqlError("Alt sorgu tek sütun döndürmeli.", position=position)

        def run(row: Row) -> list[Row]:
            rows = query.rows(row)
            return [r for r, _ in zip(rows, range(limit))] if limit is not None else list(rows)

        if query.correlated:
            return run
        cache: list[list[Row]] = []

        def once(row: Row) -> list[Row]:
            if not cache:
                cache.append(run(row))
            return cache[0]

        return once

    def _case(self, expr: ast.Case, scope: Scope) -> Compiled:
        whens = [(self.compile(c, scope), self.compile(r, scope)) for c, r in expr.whens]
        otherwise = self.compile(expr.otherwise, scope) if expr.otherwise else _constant(None)

        def run(row: Row) -> Value:
            for condition, result in whens:
                if values.truth(condition(row)):
                    return result(row)
            return otherwise(row)

        return run

    def _call(self, expr: ast.Call, scope: Scope) -> Compiled:
        if expr.name in values.AGGREGATES:
            raise SqlError(f"{expr.name} burada kullanılamaz.", position=expr.position)
        if expr.name not in values.FUNCTIONS:
            raise SqlError(f"{expr.name} adında işlev yok.", position=expr.position)
        function, least, most = values.FUNCTIONS[expr.name]
        if expr.star or expr.distinct or not least <= len(expr.args) <= most:
            raise SqlError(f"{expr.name} işlevine yanlış sayıda argüman verildi.", position=expr.position)
        args = [self.compile(a, scope) for a in expr.args]
        return lambda row: function(*[a(row) for a in args])


def _constant(value: Value) -> Compiled:
    return lambda row: value


def _and(left: Compiled, right: Compiled) -> Compiled:
    def run(row: Row) -> Value:
        a = values.truth(left(row))
        if a is False:
            return 0
        b = values.truth(right(row))
        if b is False:
            return 0
        return None if a is None or b is None else 1

    return run


def _or(left: Compiled, right: Compiled) -> Compiled:
    def run(row: Row) -> Value:
        a = values.truth(left(row))
        if a:
            return 1
        b = values.truth(right(row))
        if b:
            return 1
        return None if a is None or b is None else 0

    return run


def _maybe_not(test: Compiled, negated: bool) -> Compiled:
    if not negated:
        return test
    return lambda row: None if (value := test(row)) is None else int(not value)


def _member(operand: Compiled, items: Callable[[Row], Sequence[Value] | frozenset[Value]]) -> Compiled:
    def run(row: Row) -> Value:
        candidates = items(row)
        if not candidates:
            return 0
        value = operand(row)
        if value is None:
            return None
        if value in candidates:
            return 1
        # NULL bilinmeyen değerdir, aranan o olabilir. Bu yüzden "yok" denemez.
        return None if None in candidates else 0

    return run


def show(expr: ast.Expr) -> str:
    """EXPLAIN çıktısı için ifadeyi SQL olarak yazar."""
    match expr:
        case ast.Literal(value=value):
            return literal(value)
        case ast.Parameter():
            return "?"
        case ast.Column(table=table, name=name):
            return quote(name) if table is None else f"{quote(table)}.{quote(name)}"
        case ast.Unary(op=op, operand=operand):
            return f"{op} {show(operand)}" if op == "NOT" else f"{op}{show(operand)}"
        case ast.Binary(op=op, left=left, right=right):
            if op in ("AND", "OR"):
                return f"({show(left)} {op} {show(right)})"
            return f"{show(left)} {op} {show(right)}"
        case ast.IsNull(operand=operand, negated=negated):
            return f"{show(operand)} IS {'NOT ' if negated else ''}NULL"
        case ast.Like(operand=operand, pattern=pattern, negated=negated):
            return f"{show(operand)} {'NOT ' if negated else ''}LIKE {show(pattern)}"
        case ast.InList(operand=operand, items=items, negated=negated):
            return f"{show(operand)} {'NOT ' if negated else ''}IN ({', '.join(map(show, items))})"
        case ast.InSelect(operand=operand, negated=negated):
            return f"{show(operand)} {'NOT ' if negated else ''}IN (alt sorgu)"
        case ast.Exists():
            return "EXISTS (alt sorgu)"
        case ast.Subquery():
            return "(alt sorgu)"
        case ast.Case():
            return "CASE ... END"
        case ast.Cast(operand=operand, type=target):
            return f"CAST({show(operand)} AS {target})"
        case ast.Call(name=name, args=args, distinct=distinct, star=star):
            inner = "*" if star else ("DISTINCT " if distinct else "") + ", ".join(map(show, args))
            return f"{name}({inner})"
    return "?"
