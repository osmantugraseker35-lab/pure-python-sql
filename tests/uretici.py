"""Rastgele şema, veri ve sorgu üretir. Üretilen SQL hem defter'de hem SQLite'ta geçerlidir."""

import random
from dataclasses import dataclass

INTS = [None, -3, -1, 0, 1, 2, 3, 5, 8]
REALS = [None, -2.5, -0.25, 0.0, 0.5, 1.0, 1.25, 3.0, 7.75]
TEXTS = [None, "", "a", "A", "ab", "abc", "b", "Ba", "c%", "x_y"]
DOMAIN = {"INTEGER": INTS, "REAL": REALS, "TEXT": TEXTS}


@dataclass
class Table:
    name: str
    columns: list[tuple[str, str]]
    has_id: bool
    unique: set[str]


@dataclass
class Column:
    sql: str
    type: str


def literal(value):
    if value is None:
        return "NULL"
    return "'" + value.replace("'", "''") + "'" if isinstance(value, str) else repr(value)


class Generator:
    def __init__(self, seed):
        self.rng = random.Random(seed)
        self.tables = []
        self.aliases = 0
        self.hidden = None

    def chance(self, p):
        return self.rng.random() < p

    # Şema ve veri

    def schema(self):
        rng = self.rng
        for t in range(3):
            table = Table(f"t{t}", [], self.chance(0.8), set())
            parts = []
            if table.has_id:
                table.columns.append(("id", "INTEGER"))
                parts.append("id INTEGER PRIMARY KEY")
            for name, kind in [("a", "INTEGER"), ("b", "TEXT"), ("c", "REAL"), ("d", rng.choice(list(DOMAIN)))]:
                table.columns.append((name, kind))
                extra = ""
                if self.chance(0.12):
                    extra = " UNIQUE"
                    table.unique.add(name)
                elif self.chance(0.1):
                    extra = f" DEFAULT {literal(rng.choice(DOMAIN[kind][1:]))}"
                parts.append(f"{name} {kind}{extra}")
            self.tables.append(table)
            yield f"CREATE TABLE {table.name} ({', '.join(parts)})", " STRICT"
            for i in range(rng.randrange(3)):
                names = rng.sample([c for c, _ in table.columns], rng.randint(1, 3))
                yield f"CREATE INDEX {table.name}_i{i} ON {table.name} ({', '.join(names)})", ""

    def insert(self, table):
        rng = self.rng
        columns = [c for c in table.columns if c[0] != "id" or self.chance(0.3)]
        if self.chance(0.3):
            columns = rng.sample(columns, rng.randint(1, len(columns)))
        rows = []
        for _ in range(rng.randint(1, 4)):
            rows.append([rng.randint(-5, 60) if n == "id" else rng.choice(DOMAIN[k]) for n, k in columns])
        names = ", ".join(n for n, _ in columns)
        values = ", ".join("(" + ", ".join(map(literal, row)) + ")" for row in rows)
        return f"INSERT INTO {table.name} ({names}) VALUES {values}"

    def change(self):
        rng = self.rng
        table = rng.choice(self.tables)
        scope = [Column(f"{table.name}.{n}", k) for n, k in table.columns]
        kind = rng.random()
        if kind < 0.5:
            return self.insert(table)
        if kind < 0.6:
            columns = [c for c in table.columns if c[0] != "id"]
            other = rng.choice(self.tables)
            inner = [Column(f"{other.name}.{n}", k) for n, k in other.columns]
            exprs = ", ".join(self.scalar(k, inner, 1) for _, k in columns)
            names = ", ".join(n for n, _ in columns)
            # Satır numaraları okuma sırasına göre dağıtılır, sıra belli olsun.
            order = ", ".join(str(i + 1) for i in range(len(columns)))
            where = f"{other.name}.a = {rng.choice(INTS[1:])}"
            return f"INSERT INTO {table.name} ({names}) SELECT {exprs} FROM {other.name} WHERE {where} ORDER BY {order}"
        if kind < 0.75:
            return f"DELETE FROM {table.name} WHERE {self.condition(scope, 2)} AND a = {rng.choice(INTS[1:])}"
        # Tekil sütunda toplu değişikliği SQLite satır satır denetler, defter komut sonunda. O yüzden dışarıda.
        free = [c for c in table.columns if c[0] not in table.unique and c[0] != "id"]
        chosen = rng.sample(free, rng.randint(1, min(2, len(free))))
        # Türü tutmayan sayı iki motorda da hata verir.
        # SQLite'ta alt sorgu yarı güncellenmiş tabloyu görebiliyor, defter hep komuttan önceki hâlini gösterir.
        self.hidden = table
        updates = ", ".join(f"{n} = {self.scalar(k, scope, 2)}" for n, k in chosen)
        sql = f"UPDATE {table.name} SET {updates} WHERE {self.condition(scope, 2)}"
        self.hidden = None
        return sql

    # İfadeler

    def columns(self, scope, kind):
        return [c.sql for c in scope if c.type == kind]

    def scalar(self, kind, scope, depth):
        rng = self.rng
        found = self.columns(scope, kind)
        if depth <= 0 or self.chance(0.35):
            return rng.choice(found) if found and self.chance(0.75) else literal(rng.choice(DOMAIN[kind]))
        sub = depth - 1
        shared = rng.random()
        if shared < 0.1:
            return f"COALESCE({self.scalar(kind, scope, sub)}, {self.scalar(kind, scope, sub)})"
        if shared < 0.2:
            return (
                f"CASE WHEN {self.condition(scope, sub)} THEN {self.scalar(kind, scope, sub)}"
                f" ELSE {self.scalar(kind, scope, sub)} END"
            )
        if shared < 0.27:
            return self.scalar_subquery(kind, scope, sub)
        a, b = self.scalar(kind, scope, sub), self.scalar(kind, scope, sub)
        if kind == "TEXT":
            text = [f"({a} || {b})", f"UPPER({a})", f"LOWER({a})", f"REPLACE({a}, 'a', {b})", f"NULLIF({a}, {b})"]
            text.append(f"SUBSTR({a}, {rng.randint(-3, 3)}, {rng.randint(-2, 3)})")
            text.append(f"CAST({self.scalar('INTEGER', scope, sub)} AS TEXT)")
            return rng.choice(text)
        numbers = [f"({a} {rng.choice('+-*/%')} {b})", f"(-{self.wrapped(a)})", f"ABS({a})"]
        if kind == "INTEGER":
            numbers.append(f"LENGTH({self.scalar('TEXT', scope, sub)})")
            numbers.append(f"CAST({self.scalar('REAL', scope, sub)} AS INTEGER)")
        else:
            numbers.append(f"ROUND({a}, {rng.randint(0, 2)})")
            numbers.append(f"CAST({self.scalar('INTEGER', scope, sub)} AS REAL)")
            numbers.append(f"({a} * {self.scalar('INTEGER', scope, sub)})")
        return rng.choice(numbers)

    @staticmethod
    def wrapped(sql):
        # "--" yorum başlatır.
        return f"({sql})" if sql.startswith("-") else sql

    def condition(self, scope, depth):
        rng = self.rng
        kind = rng.choice(["INTEGER", "INTEGER", "REAL", "TEXT"])
        sub = depth - 1
        roll = rng.random()
        if depth > 0 and roll < 0.3:
            return f"({self.condition(scope, sub)} {rng.choice(['AND', 'OR'])} {self.condition(scope, sub)})"
        if depth > 0 and roll < 0.37:
            return f"(NOT {self.condition(scope, sub)})"
        if depth > 0 and roll < 0.43:
            return self.exists(scope, sub)
        if depth > 0 and roll < 0.49:
            query, _ = self.simple_select([kind], scope, sub)
            return f"({self.scalar(kind, scope, sub)} {rng.choice(['IN', 'NOT IN'])} ({query}))"
        value = self.scalar(kind, scope, sub)
        if roll < 0.57:
            return f"({value} IS {rng.choice(['', 'NOT '])}NULL)"
        if roll < 0.65:
            items = ", ".join(literal(rng.choice(DOMAIN[kind])) for _ in range(rng.randint(1, 3)))
            return f"({value} {rng.choice(['IN', 'NOT IN'])} ({items}))"
        if roll < 0.7:
            return f"({value} BETWEEN {self.scalar(kind, scope, 0)} AND {self.scalar(kind, scope, 0)})"
        if kind == "TEXT" and roll < 0.85:
            pattern = rng.choice(["a%", "%b", "%A%", "_", "_b%", "%\\%%", "x\\_y", ""])
            return f"({value} {rng.choice(['', 'NOT '])}LIKE '{pattern}' ESCAPE '\\')"
        other = rng.choice(["INTEGER", "REAL"]) if kind != "TEXT" else kind
        return f"({value} {rng.choice(['=', '=', '<', '<=', '>', '>=', '<>'])} {self.scalar(other, scope, sub)})"

    # Sorgular

    def source(self):
        table = self.rng.choice([t for t in self.tables if t is not self.hidden])
        self.aliases += 1
        alias = f"x{self.aliases}"
        return f"{table.name} {alias}", [Column(f"{alias}.{n}", k) for n, k in table.columns]

    def simple_select(self, kinds, outer, depth):
        """Dış sorgunun sütunlarını da görebilen tek tablolu sorgu."""
        name, own = self.source()
        scope = own + (outer if self.chance(0.6) else [])
        exprs = ", ".join(self.scalar(k, own, 1) for k in kinds)
        where = f" WHERE {self.condition(scope, depth)}" if self.chance(0.8) else ""
        return f"SELECT {exprs} FROM {name}{where}", own

    def exists(self, scope, depth):
        query, _ = self.simple_select(["INTEGER"], scope, depth)
        return f"({self.rng.choice(['', 'NOT '])}EXISTS ({query}))"

    def scalar_subquery(self, kind, scope, depth):
        name, own = self.source()
        column = self.rng.choice(self.columns(own, kind) or ["NULL"])
        visible = own + (scope if self.chance(0.6) else [])
        function = self.rng.choice(["MIN", "MAX"])
        return f"(SELECT {function}({column}) FROM {name} WHERE {self.condition(visible, depth)})"

    def aggregate(self, scope):
        rng = self.rng
        kind = rng.choice(["INTEGER", "REAL"])
        column = rng.choice(self.columns(scope, kind))
        distinct = rng.choice(["", "", "DISTINCT "])
        name = rng.choice(["COUNT", "SUM", "AVG", "MIN", "MAX"])
        return rng.choice(["COUNT(*)", f"{name}({distinct}{column})", f"COALESCE(SUM({column}), 0)"])

    def query(self):
        """(sql, sıra kesin mi) döndürür."""
        rng = self.rng
        name, scope = self.source()
        joins = name
        for _ in range(rng.choice([0, 0, 1, 1, 2])):
            name, own = self.source()
            left = rng.choice(own)
            right = rng.choice([c for c in scope if (c.type == "TEXT") == (left.type == "TEXT")])
            on = f"{left.sql} = {right.sql}"
            if self.chance(0.4):
                # LEFT JOIN koşulunda alt sorgu yok.
                on += f" AND {rng.choice(own).sql} IS NOT NULL"
            joins += f" {rng.choice(['JOIN', 'JOIN', 'LEFT JOIN'])} {name} ON {on}"
            scope = scope + own
        where = f" WHERE {self.condition(scope, 3)}" if self.chance(0.75) else ""
        kinds = [rng.choice(list(DOMAIN)) for _ in range(rng.randint(1, 3))]

        if self.chance(0.3):
            groups = [c.sql for c in rng.sample(scope, rng.randint(0, 2))]
            outputs = groups + [self.aggregate(scope) for _ in range(rng.randint(1, 2))]
            sql = f"SELECT {', '.join(outputs)} FROM {joins}{where}"
            if groups:
                sql += f" GROUP BY {', '.join(groups)}"
                if self.chance(0.4):
                    sql += f" HAVING {self.aggregate(scope)} {rng.choice(['>', '<=', '='])} {rng.randint(0, 3)}"
        else:
            outputs = [self.scalar(k, scope, 2) for k in kinds]
            sql = f"SELECT {'DISTINCT ' if self.chance(0.25) else ''}{', '.join(outputs)} FROM {joins}{where}"
        if self.chance(0.5):
            return sql, False
        # Bütün çıktı sütunlarına göre sıralanınca eşit satırlar zaten aynıdır, sonuç tek olur.
        order = [f"{i + 1}{rng.choice(['', ' DESC'])}" for i in rng.sample(range(len(outputs)), len(outputs))]
        sql += f" ORDER BY {', '.join(order)}"
        if self.chance(0.6):
            sql += f" LIMIT {rng.randint(0, 6)}" + (f" OFFSET {rng.randint(0, 4)}" if self.chance(0.4) else "")
        return sql, True

    def ordered_scan(self):
        """İndeks sırasından yararlanılabilecek sorgular. Son ölçüt id olduğu için sıra kesindir."""
        rng = self.rng
        table = rng.choice([t for t in self.tables if t.has_id] or [None])
        if table is None:
            return self.query()
        names = [n for n, _ in table.columns if n != "id"]
        direction = rng.choice(["", " DESC"])
        order = [*rng.sample(names, rng.randint(0, 2)), "id"]
        scope = [Column(n, k) for n, k in table.columns]
        where = f" WHERE {self.condition(scope, 1)}" if self.chance(0.6) else ""
        limit = f" LIMIT {rng.randint(1, 8)}" if self.chance(0.7) else ""
        return f"SELECT * FROM {table.name}{where} ORDER BY {', '.join(n + direction for n in order)}{limit}", True
