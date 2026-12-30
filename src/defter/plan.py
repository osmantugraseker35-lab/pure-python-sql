"""Sorgu planlayıcı ve yürütücü.

Her plan düğümü rows() ile satır üretir ve satırı bir sonrakine tek tek geçirir.
Düğüm, aldığı dış satırın sonuna kendi sütunlarını ekler. Birleştirme de iç içe
sorgu da aynı yolla çalışır.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from operator import itemgetter
from typing import Protocol

from . import ast, values
from .access import Access, FullScan, HashLookup, IndexScan, Range, RowidLookup, RowidRange
from .codec import Value
from .errors import SqlError
from .expr import (
    Compiled,
    Compiler,
    GroupScope,
    Row,
    Scope,
    Source,
    TableScope,
    conjuncts,
    has_subquery,
    is_aggregate,
    rewrite,
    show,
    walk,
)
from .schema import Catalog, Index, quote

Predicate = Callable[[Row], bool]


class Node(Protocol):
    def rows(self, outer: Row) -> Iterator[Row]: ...
    def explain(self) -> list[str]: ...


class OneRow:
    def rows(self, outer: Row) -> Iterator[Row]:
        yield outer

    def explain(self) -> list[str]:
        return []


@dataclass(slots=True)
class Filter:
    child: Node
    test: Predicate
    text: str

    def rows(self, outer: Row) -> Iterator[Row]:
        return filter(self.test, self.child.rows(outer))

    def explain(self) -> list[str]:
        return [f"SÜZ {self.text}", *_indent(self.child.explain())]


@dataclass(slots=True)
class Join:
    """Soldan gelen her satır için sağ tablodan uyanları getirir."""

    child: Node
    source: Source
    access: Access
    test: Predicate | None
    left: bool
    text: str

    def rows(self, outer: Row) -> Iterator[Row]:
        test, fetch = self.test, self.access.fetch
        missing = (None,) * self.source.width
        for row in self.child.rows(outer):
            matched = False
            for inner in fetch(row):
                joined = row + inner
                if test is None or test(joined):
                    matched = True
                    yield joined
            if self.left and not matched:
                yield row + missing

    def explain(self) -> list[str]:
        table = quote(self.source.table.name)
        name = table if self.source.alias == self.source.table.name else f"{table} {quote(self.source.alias)}"
        kind = "TARA" if isinstance(self.access, FullScan) else "ARA"
        order = ", tersten" if self.access.reverse else ""
        line = f"{kind} {name}: {self.access.describe()}{order}"
        if self.left:
            line += ", eşi olmayan da kalır"
        if self.text:
            line += f", süz {self.text}"
        return [*self.child.explain(), line]


@dataclass(slots=True)
class Group:
    child: Node
    keys: Sequence[Compiled]
    aggregates: Sequence[tuple[str, bool, Compiled]]
    text: str

    def rows(self, outer: Row) -> Iterator[Row]:
        groups: dict[Row, tuple[Row, list[values.Aggregate]]] = {}
        for row in self.child.rows(outer):
            key = tuple(k(row) for k in self.keys)
            found = groups.get(key)
            if found is None:
                found = groups[key] = (key, self._start())
            for state, (_, _, argument) in zip(found[1], self.aggregates):
                state.add(argument(row))
        if not groups and not self.keys:
            # Grupsuz toplama boş tabloda da tek satır verir: COUNT 0, ötekiler NULL.
            groups[()] = ((), self._start())
        for key, states in groups.values():
            yield (*outer, *key, *(s.result() for s in states))

    def _start(self) -> list[values.Aggregate]:
        return [values.Aggregate(name, distinct) for name, distinct, _ in self.aggregates]

    def explain(self) -> list[str]:
        return [f"GRUPLA {self.text}".rstrip(), *_indent(self.child.explain())]


@dataclass(slots=True)
class Query:
    child: Node
    columns: list[str]
    outputs: Sequence[Compiled]
    distinct: bool
    order: Sequence[tuple[Compiled, bool]]
    #: DISTINCT varken sıralama dıştaki satıra değil çıktıya bakar.
    order_on_output: bool
    order_text: str
    limit: int | None
    offset: int
    correlated: bool = False

    def rows(self, outer: Row) -> Iterator[Row]:
        pairs: Iterable[tuple[Row, Row]] = (
            (row, tuple(o(row) for o in self.outputs)) for row in self.child.rows(outer)
        )
        if self.distinct:
            pairs = _distinct(pairs)
        if self.order:
            pairs = self._sorted(pairs)
        stop = None if self.limit is None else self.offset + self.limit
        for i, (_, output) in enumerate(pairs):
            if stop is not None and i >= stop:
                return
            if i >= self.offset:
                yield output

    def _sorted(self, pairs: Iterable[tuple[Row, Row]]) -> list[tuple[Row, Row]]:
        keep = None if self.limit is None else self.offset + self.limit
        which = 1 if self.order_on_output else 0
        buffer: list[tuple[Row, Row]] = []

        def arrange() -> None:
            # Sıralama kararlı olduğu için sondaki ölçütten başlanıp tek tek uygulanır.
            for key, descending in reversed(self.order):
                buffer.sort(key=lambda p, key=key: values.sort_key(key(p[which])), reverse=descending)  # type: ignore[misc]
            if keep is not None:
                del buffer[keep:]

        for pair in pairs:
            buffer.append(pair)
            # LIMIT varsa bütün satırları tutmaya gerek yok, arada bir fazlası atılır.
            if keep is not None and len(buffer) >= 2 * keep + 1000:
                arrange()
        arrange()
        return buffer

    def explain(self) -> list[str]:
        lines = self.child.explain() or ["TEK SATIR"]
        if self.distinct:
            lines = ["TEKİLLEŞTİR", *_indent(lines)]
        if self.order:
            lines = [f"SIRALA {self.order_text}", *_indent(lines)]
        if self.limit is not None or self.offset:
            first = "hepsi" if self.limit is None else f"ilk {self.limit}"
            skip = f", {self.offset} atla" if self.offset else ""
            lines = [f"SINIRLA {first}{skip}", *_indent(lines)]
        return lines


def _indent(lines: list[str]) -> list[str]:
    return ["  " + line for line in lines]


def _distinct(pairs: Iterable[tuple[Row, Row]]) -> Iterator[tuple[Row, Row]]:
    seen = set()
    for pair in pairs:
        if pair[1] not in seen:
            seen.add(pair[1])
            yield pair


@dataclass(slots=True)
class Candidate:
    """Henüz derlenmemiş erişim yolu ve okuyacağı kestirilen satır sayısı."""

    build: Callable[[], Access]
    per_row: float
    once: float = 0

    def cost(self, outer_rows: float) -> float:
        return self.once + outer_rows * self.per_row


#: Eşitlik ve tek taraflı aralık koşullarının geçirdiği varsayılan satır oranı.
EQUAL_SHARE, RANGE_SHARE = 0.1, 0.35
#: Boş tablo her yolu bedava göstermesin.
MIN_ROWS = 10
#: Bundan çok tablo varsa bütün sıralar denenmez, her adımda en ucuzu alınır.
FULL_SEARCH = 5

_FLIP = {"=": "=", "<": ">", "<=": ">=", ">": "<", ">=": "<="}


class Planner:
    def __init__(self, catalog: Catalog, parameters: Sequence[Value]):
        self._catalog = catalog
        self.compiler = Compiler(parameters, self._nested)
        self.subqueries: list[Query] = []

    def _nested(self, select: ast.Select, scope: Scope) -> Query:
        query = self.select(select, scope)
        self.subqueries.append(query)
        return query

    # SELECT

    def select(self, select: ast.Select, parent: Scope | None = None) -> Query:
        sources: list[Source] = []
        for join in select.joins:
            table = self._catalog.tables.get(join.table.name.lower())
            if table is None:
                raise SqlError(f"{join.table.name} adında tablo yok.", position=join.table.position)
            if any(s.alias.lower() == join.table.alias.lower() for s in sources):
                raise SqlError(f"{join.table.alias} adı iki kez geçiyor.", position=join.table.position)
            sources.append(Source(table, join.table.alias))
        scope = TableScope(sources, parent)
        node, first = self._joins(select.joins, select.where, scope)

        columns, exprs = self._outputs(select, scope)
        aliases = {c.alias.lower(): c.expr for c in select.columns if c.alias and c.expr}
        order = [ast.OrderTerm(self._order_expr(t.expr, exprs, aliases), t.descending) for t in select.order_by]
        having = self._expand(select.having, aliases, scope)
        groups = [self._group_expr(g, exprs, aliases, scope) for g in select.group_by]

        final: Scope = scope
        after = [*exprs, *(t.expr for t in order), *([having] if having else [])]
        if groups or any(is_aggregate(e) for expr in after for e in walk(expr)):
            node, final = self._group(node, scope, groups, after)
        if having is not None:
            if final is scope:
                raise SqlError("HAVING için GROUP BY ya da toplama işlevi gerekir.", position=having.position)
            node = Filter(node, self.compiler.predicate([having], final), show(having))
        elif first and final is scope and not select.distinct and self._presorted(first, order, scope, select):
            order = []

        limit = self._count(select.limit, "LIMIT")
        outputs = [self.compiler.compile(e, final) for e in exprs]
        query = Query(
            child=node,
            columns=columns,
            outputs=outputs,
            distinct=select.distinct,
            order=self._order(order, exprs, final, scope, select.distinct),
            order_on_output=select.distinct,
            order_text=", ".join(show(t.expr) + (" DESC" if t.descending else "") for t in order),
            limit=limit if limit is None or limit >= 0 else None,
            offset=max(0, self._count(select.offset, "OFFSET") or 0),
        )
        query.correlated = scope.uses_outer
        return query

    def _outputs(self, select: ast.Select, scope: TableScope) -> tuple[list[str], list[ast.Expr]]:
        columns: list[str] = []
        exprs: list[ast.Expr] = []
        for column in select.columns:
            if column.expr is not None:
                bare = column.expr.name if isinstance(column.expr, ast.Column) else column.text
                columns.append(column.alias or bare)
                exprs.append(column.expr)
                continue
            wanted = [s for s in scope.sources if column.table is None or s.alias.lower() == column.table.lower()]
            if not wanted:
                raise SqlError("* için FROM gerekir." if column.table is None else f"{column.table} adında tablo yok.")
            for source in wanted:
                for info in source.table.columns:
                    columns.append(info.name)
                    exprs.append(ast.Column(source.alias, info.name))
        return columns, exprs

    def _order_expr(self, expr: ast.Expr, exprs: list[ast.Expr], aliases: dict[str, ast.Expr]) -> ast.Expr:
        if isinstance(expr, ast.Column) and expr.table is None and expr.name.lower() in aliases:
            return aliases[expr.name.lower()]
        return self._ordinal(expr, exprs, "ORDER BY")

    def _group_expr(
        self, expr: ast.Expr, exprs: list[ast.Expr], aliases: dict[str, ast.Expr], scope: TableScope
    ) -> ast.Expr:
        expanded = self._expand(self._ordinal(expr, exprs, "GROUP BY"), aliases, scope)
        assert expanded is not None
        for inner in walk(expanded):
            if is_aggregate(inner):
                raise SqlError("GROUP BY içinde toplama işlevi olmaz.", position=inner.position)
        return expanded

    @staticmethod
    def _ordinal(expr: ast.Expr, exprs: list[ast.Expr], clause: str) -> ast.Expr:
        """ORDER BY 2 gibi sütun sırası verilmişse o sütunun ifadesi."""
        if isinstance(expr, ast.Literal) and isinstance(expr.value, int):
            if not 1 <= expr.value <= len(exprs):
                raise SqlError(f"{clause} {expr.value}: sonuçta {len(exprs)} sütun var.", position=expr.position)
            return exprs[expr.value - 1]
        return expr

    @staticmethod
    def _expand(expr: ast.Expr | None, aliases: dict[str, ast.Expr], scope: TableScope) -> ast.Expr | None:
        """Tabloda karşılığı olmayan adları SELECT'teki takma adla değiştirir."""

        def change(node: ast.Expr) -> ast.Expr:
            if isinstance(node, ast.Column) and node.table is None and not scope.find(node):
                return aliases.get(node.name.lower(), node)
            return node

        return rewrite(expr, change) if expr is not None else None

    def _order(
        self, terms: list[ast.OrderTerm], exprs: list[ast.Expr], final: Scope, scope: TableScope, distinct: bool
    ) -> list[tuple[Compiled, bool]]:
        if not distinct:
            return [(self.compiler.compile(t.expr, final), t.descending) for t in terms]
        order: list[tuple[Compiled, bool]] = []
        outputs = [scope.bind(e) for e in exprs]
        for term in terms:
            bound = scope.bind(term.expr)
            if bound not in outputs:
                message = "DISTINCT varken yalnızca seçilen sütunlara göre sıralanabilir."
                raise SqlError(message, position=term.expr.position)
            order.append((itemgetter(outputs.index(bound)), term.descending))
        return order

    def _count(self, expr: ast.Expr | None, clause: str) -> int | None:
        if expr is None:
            return None
        value = self.compiler.constant(expr)
        if not isinstance(value, int):
            raise SqlError(f"{clause} tam sayı olmalı.", position=expr.position)
        return value

    def _group(
        self, node: Node, scope: TableScope, groups: list[ast.Expr], after: list[ast.Expr]
    ) -> tuple[Node, GroupScope]:
        keys = [self.compiler.compile(g, scope) for g in groups]
        final = GroupScope(scope, groups)
        aggregates = []
        for call in (e for expr in after for e in walk(expr)):
            if not isinstance(call, ast.Call) or not is_aggregate(call):
                continue
            bound = scope.bind(call)
            if bound in final.items:
                continue
            if call.star and call.name == "COUNT":
                argument: Compiled = lambda row: 1  # noqa: E731
            elif len(call.args) == 1:
                argument = self.compiler.compile(call.args[0], scope)
            else:
                raise SqlError(f"{call.name} tek argüman alır.", position=call.position)
            final.items.append(bound)
            aggregates.append((call.name, call.distinct, argument))
        return Group(node, keys, aggregates, ", ".join(map(show, groups))), final

    # FROM ve WHERE

    def target(self, table_name: str, where: ast.Expr | None, position: int) -> tuple[Node, TableScope]:
        """UPDATE ve DELETE'in dokunacağı satırlar."""
        table = self._catalog.tables.get(table_name.lower())
        if table is None:
            raise SqlError(f"{table_name} adında tablo yok.", position=position)
        scope = TableScope([Source(table, table.name)])
        joins = (ast.Join(ast.TableRef(table.name, table.name, position), False, None),)
        return self._joins(joins, where, scope)[0], scope

    def _joins(self, joins: Sequence[ast.Join], where: ast.Expr | None, scope: TableScope) -> tuple[Node, Join | None]:
        waiting = conjuncts(where)
        for join in joins:
            if not join.left:
                waiting += conjuncts(join.on)
            elif join.on and has_subquery(join.on):
                raise SqlError("LEFT JOIN koşulunda alt sorgu desteklenmiyor.", position=join.on.position)

        node: Node = OneRow()
        first: Join | None = None
        done: set[Source] = set()
        offset = scope.base
        for i, candidate in self._join_order(joins, waiting, scope):
            source, join = scope.sources[i], joins[i]
            source.offset = offset
            offset += source.width
            access = candidate.build()
            done.add(source)

            ready = [c for c in waiting if self._sources_of(c, scope) <= done]
            waiting = [c for c in waiting if c not in ready]
            tests = conjuncts(join.on) if join.left else ready
            test = self.compiler.predicate(tests, scope) if tests else None
            node = Join(node, source, access, test, join.left, " AND ".join(map(show, tests)))
            first = first or node
            if join.left and ready:
                node = Filter(node, self.compiler.predicate(ready, scope), " AND ".join(map(show, ready)))
        if waiting:
            node = Filter(node, self.compiler.predicate(waiting, scope), " AND ".join(map(show, waiting)))
        return node, first

    def _join_order(
        self, joins: Sequence[ast.Join], conditions: list[ast.Expr], scope: TableScope
    ) -> list[tuple[int, Candidate]]:
        """Toplam maliyeti en düşük birleştirme sırasını arar.

        Maliyet, okunacağı kestirilen satır sayısıdır. LEFT JOIN yer değiştiremez,
        o yüzden varsa yazılış sırası korunur.
        """
        sources = scope.sources
        fixed = any(join.left for join in joins)
        needs = [(c, self._sources_of(c, scope)) for c in conditions]
        sizes = {source: float(max(MIN_ROWS, source.table.tree.estimate())) for source in sources}
        best: tuple[float, list[tuple[int, Candidate]]] = (float("inf"), [])

        def visit(steps: list[tuple[int, Candidate]], done: set[Source], rows: float, cost: float) -> None:
            nonlocal best
            if cost >= best[0]:
                return
            if len(steps) == len(sources):
                best = cost, steps
                return
            options = []
            for i, source in enumerate(sources):
                if source in done:
                    continue
                now = done | {source}
                fresh = [c for c, wanted in needs if wanted <= now and not wanted <= done]
                usable = conjuncts(joins[i].on) if joins[i].left else fresh
                candidate = self._access(source, usable, done, scope, rows, sizes[source])
                kept = rows * sizes[source]
                for condition in usable if len(now) < len(sources) else ():
                    kept *= self._selectivity(condition, sizes, scope)
                if joins[i].left:
                    kept = max(kept, rows)
                options.append((candidate.cost(rows), kept, i, candidate, now))
                if fixed:
                    break
            options.sort(key=lambda option: option[:3])
            if len(sources) > FULL_SEARCH:
                del options[1:]
            for step, kept, i, candidate, now in options:
                visit([*steps, (i, candidate)], now, kept, cost + step)

        visit([], set(), 1.0, 0.0)
        return best[1]

    @staticmethod
    def _sources_of(expr: ast.Expr, scope: TableScope) -> set[Source]:
        if has_subquery(expr):
            # Alt sorgu herhangi bir tabloya bakabilir, bütün satır hazır olunca çalışır.
            return set(scope.sources)
        found = (scope.find(e) for e in walk(expr) if isinstance(e, ast.Column))
        return {f[0] for f in found if f}

    @staticmethod
    def _selectivity(condition: ast.Expr, sizes: dict[Source, float], scope: TableScope) -> float:
        """Koşulun satırların kaçta kaçını geçireceği. Sütun istatistiği tutulmadığı için kaba bir kestirim."""
        if not isinstance(condition, ast.Binary) or condition.op not in _FLIP:
            return 0.1 if isinstance(condition, ast.InList) and not condition.negated else 0.5
        if condition.op != "=":
            return RANGE_SHARE
        share = EQUAL_SHARE
        for side in (condition.left, condition.right):
            found = scope.find(side) if isinstance(side, ast.Column) else None
            if found and _is_unique(*found):
                share = min(share, 1 / sizes[found[0]])
        return share

    def _access(
        self,
        source: Source,
        conditions: list[ast.Expr],
        known: set[Source],
        scope: TableScope,
        outer_rows: float,
        size: float,
    ) -> Candidate:
        """Koşullara bakıp en az satır okutan erişim yolunu seçer."""
        table = source.table
        equals: dict[int, tuple[Sequence[ast.Expr], ast.Expr]] = {}
        lows: dict[int, tuple[str, ast.Expr, ast.Expr]] = {}
        highs: dict[int, tuple[str, ast.Expr, ast.Expr]] = {}
        linked: list[int] = []
        rowid = source.width - 1

        def own_column(expr: ast.Expr) -> int | None:
            found = scope.find(expr) if isinstance(expr, ast.Column) else None
            if not found or found[0] is not source:
                return None
            return rowid if found[1] == table.rowid_column else found[1]

        def is_known(expr: ast.Expr) -> bool:
            return not has_subquery(expr) and self._sources_of(expr, scope) <= known

        for condition in conditions:
            if isinstance(condition, ast.InList) and not condition.negated:
                column = own_column(condition.operand)
                if column is not None and all(map(is_known, condition.items)):
                    equals.setdefault(column, (condition.items, condition))
                continue
            if not isinstance(condition, ast.Binary) or condition.op not in _FLIP:
                continue
            for mine, other, op in (
                (condition.left, condition.right, condition.op),
                (condition.right, condition.left, _FLIP[condition.op]),
            ):
                column = own_column(mine)
                if column is None or not is_known(other):
                    continue
                if op == "=":
                    equals[column] = ((other,), condition)
                    if self._sources_of(other, scope):
                        linked.append(column)
                elif op in (">", ">="):
                    lows.setdefault(column, (op, other, condition))
                else:
                    highs.setdefault(column, (op, other, condition))
                break

        def compiled(exprs: Sequence[ast.Expr]) -> list[Compiled]:
            return [self.compiler.compile(e, scope) for e in exprs]

        def bounds(column: int) -> Range:
            low, high = lows.get(column), highs.get(column)
            return Range(
                (low[0], self.compiler.compile(low[1], scope)) if low else None,
                (high[0], self.compiler.compile(high[1], scope)) if high else None,
            )

        def text(columns: Sequence[int], ranged: int | None = None) -> str:
            parts = [show(equals[c][1]) for c in columns]
            parts += [show(side[ranged][2]) for side in (lows, highs) if ranged is not None and ranged in side]
            return " AND ".join(dict.fromkeys(parts))

        def range_share(column: int) -> float:
            return RANGE_SHARE ** ((column in lows) + (column in highs))

        def index_option(index: Index) -> Candidate | None:
            prefix = []
            for column in index.columns:
                if column not in equals:
                    break
                prefix.append(column)
            ranged = index.columns[len(prefix)] if len(prefix) < len(index.columns) else None
            if ranged not in lows and ranged not in highs:
                ranged = None
            if not prefix and ranged is None:
                return None
            fetched = size if ranged is None else size * range_share(ranged)
            for column in prefix:
                fetched *= EQUAL_SHARE * len(equals[column][0])
            if index.unique and len(prefix) == len(index.columns):
                fetched = 1

            def build() -> Access:
                values = [compiled(equals[c][0]) for c in prefix]
                limits = bounds(ranged) if ranged is not None else None
                return IndexScan(table, index, values, limits, text(prefix, ranged))

            # İndeksten bulunan her satır için tabloya bir kez daha inilir.
            return Candidate(build, per_row=1 + 2 * fetched)

        options = [Candidate(lambda: FullScan(table), per_row=size)]
        if rowid in equals:
            choices = equals[rowid][0]
            options.append(
                Candidate(lambda: RowidLookup(table, compiled(choices), text([rowid])), per_row=float(len(choices)))
            )
        elif rowid in lows or rowid in highs:
            options.append(
                Candidate(
                    lambda: RowidRange(table, bounds(rowid), text([], rowid)), per_row=1 + size * range_share(rowid)
                )
            )
        options += filter(None, map(index_option, table.indexes))
        if linked:
            columns = list(dict.fromkeys(linked))

            def build_hash() -> Access:
                return HashLookup(table, columns, compiled([equals[c][0][0] for c in columns]), text(columns))

            options.append(Candidate(build_hash, once=1.5 * size, per_row=1 + size * EQUAL_SHARE ** len(columns)))
        return min(options, key=lambda option: option.cost(outer_rows))

    def _presorted(self, first: Join, order: list[ast.OrderTerm], scope: TableScope, select: ast.Select) -> bool:
        """İlk tablo zaten istenen sırada okunabiliyorsa yönünü ayarlar ve sıralamayı gereksiz kılar."""
        if not order or len({t.descending for t in order}) != 1:
            return False
        source = first.source
        wanted = []
        for term in order:
            found = scope.find(term.expr) if isinstance(term.expr, ast.Column) else None
            if not found or found[0] is not source:
                return False
            wanted.append(source.width - 1 if found[1] == source.table.rowid_column else found[1])
        rowid = source.width - 1
        access = first.access
        given: list[int]
        if isinstance(access, (FullScan, RowidRange, RowidLookup)):
            given = [rowid]
        elif isinstance(access, IndexScan):
            if any(len(choices) > 1 for choices in access.equals):
                return False
            fixed = set(access.index.columns[: len(access.equals)])
            given = [*access.index.columns[len(access.equals) :], rowid]
            wanted = [c for c in wanted if c not in fixed]
        else:
            return False
        if wanted != given[: len(wanted)] and not (given[0] == rowid and wanted[:1] == [rowid]):
            # Az satır istenecekse tabloyu baştan sona okumak yerine indeks sırasını izlemek kârlı olur.
            if not isinstance(access, FullScan) or select.limit is None:
                return False
            for index in source.table.indexes:
                if wanted == [*index.columns, rowid][: len(wanted)]:
                    first.access = IndexScan(source.table, index, [], None, "", order[0].descending)
                    return True
            return False
        access.reverse = order[0].descending
        return True


def _is_unique(source: Source, column: int) -> bool:
    if column in (source.width - 1, source.table.rowid_column):
        return True
    return any(index.unique and index.columns == (column,) for index in source.table.indexes)


def explain(query: Query, subqueries: Sequence[Query]) -> list[str]:
    lines = query.explain()
    for nested in subqueries:
        how = "her satırda" if nested.correlated else "bir kez"
        lines += [f"ALT SORGU, {how} çalışır", *_indent(nested.explain())]
    return lines
