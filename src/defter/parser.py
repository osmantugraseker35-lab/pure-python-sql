"""Özyinelemeli inişli SQL ayrıştırıcısı. İfadelerde işleç önceliği Pratt yöntemiyle çözülür."""

from __future__ import annotations

from collections.abc import Callable
from functools import lru_cache
from typing import TypeVar

from . import ast
from .errors import SqlError
from .lexer import Token, tokenize

T = TypeVar("T")

_PRECEDENCE = {
    "OR": 1,
    "AND": 2,
    # NOT 3
    "=": 4, "==": 4, "<>": 4, "!=": 4, "IS": 4, "IN": 4, "LIKE": 4, "BETWEEN": 4,
    "<": 5, "<=": 5, ">": 5, ">=": 5,
    "+": 6, "-": 6,
    "*": 7, "/": 7, "%": 7,
    "||": 8,
}  # fmt: skip
_NOT = 3
_UNARY = 9
_ALIASES = {"==": "=", "!=": "<>"}
MAX_DEPTH = 200


@lru_cache(maxsize=256)
def parse(sql: str) -> tuple[ast.Statement, ...]:
    return Parser(sql).script()


class Parser:
    def __init__(self, sql: str):
        self._sql = sql
        self._tokens = tokenize(sql)
        self._at = 0
        self._parameters = 0
        self._depth = 0

    def script(self) -> tuple[ast.Statement, ...]:
        statements = []
        while self._peek().kind != "end":
            if self._accept(";"):
                continue
            statements.append(self._statement())
            self._parameters = 0
            if self._peek().kind != "end":
                self._expect(";")
        return tuple(statements)

    # Belirteçler

    def _peek(self, ahead: int = 0) -> Token:
        return self._tokens[min(self._at + ahead, len(self._tokens) - 1)]

    def _next(self) -> Token:
        token = self._peek()
        self._at += 1
        return token

    def _is(self, *texts: str) -> bool:
        token = self._peek()
        return token.kind in ("keyword", "op") and token.text in texts

    def _accept(self, *texts: str) -> bool:
        if self._is(*texts):
            self._at += 1
            return True
        return False

    def _accept_all(self, *texts: str) -> bool:
        for i, text in enumerate(texts):
            token = self._peek(i)
            if token.kind not in ("keyword", "op") or token.text != text:
                return False
        self._at += len(texts)
        return True

    def _expect(self, *texts: str) -> None:
        for text in texts:
            if not self._accept(text):
                raise self._unexpected(text)

    def _unexpected(self, expected: str) -> SqlError:
        token = self._peek()
        found = "sorgu bitti" if token.kind == "end" else f"{token.text!r} bulundu"
        return SqlError(f"{expected} bekleniyordu, {found}.", self._sql, token.position)

    def _name(self, what: str) -> str:
        token = self._peek()
        if token.kind != "name":
            raise self._unexpected(what)
        self._at += 1
        return token.text

    def _list(self, item: Callable[[], T]) -> tuple[T, ...]:
        items = [item()]
        while self._accept(","):
            items.append(item())
        return tuple(items)

    # Komutlar

    def _statement(self) -> ast.Statement:
        if self._is("SELECT"):
            return self._select()
        if self._accept("INSERT"):
            return self._insert()
        if self._accept("UPDATE"):
            return self._update()
        if self._accept("DELETE"):
            return self._delete()
        if self._accept("CREATE"):
            return self._create()
        if self._accept("DROP"):
            return self._drop()
        if self._accept("EXPLAIN"):
            position = self._peek().position
            statement = self._statement()
            if not isinstance(statement, (ast.Select, ast.Update, ast.Delete)):
                message = "EXPLAIN yalnızca SELECT, UPDATE ve DELETE ile kullanılır."
                raise SqlError(message, self._sql, position)
            return ast.Explain(statement)
        for action in ("BEGIN", "COMMIT", "ROLLBACK"):
            if self._accept(action):
                self._accept("TRANSACTION")
                return ast.Transaction(action)
        raise self._unexpected("SQL komutu")

    def _create(self) -> ast.Statement:
        if self._accept("TABLE"):
            if_not_exists = self._accept_all("IF", "NOT", "EXISTS")
            position = self._peek().position
            name = self._name("tablo adı")
            self._expect("(")
            columns = self._list(self._column_def)
            self._expect(")")
            return ast.CreateTable(name, columns, if_not_exists, position)
        unique = self._accept("UNIQUE")
        self._expect("INDEX")
        if_not_exists = self._accept_all("IF", "NOT", "EXISTS")
        position = self._peek().position
        name = self._name("indeks adı")
        self._expect("ON")
        table = self._name("tablo adı")
        self._expect("(")
        names = self._list(lambda: self._name("sütun adı"))
        self._expect(")")
        return ast.CreateIndex(name, table, names, unique, if_not_exists, position)

    def _column_def(self) -> ast.ColumnDef:
        name = self._name("sütun adı")
        type_name = self._type()
        primary_key = not_null = unique = False
        default = None
        while True:
            if self._accept("PRIMARY"):
                self._expect("KEY")
                primary_key = True
            elif self._accept("NOT"):
                self._expect("NULL")
                not_null = True
            elif self._accept("UNIQUE"):
                unique = True
            elif self._accept("DEFAULT"):
                default = self._primary()
            else:
                return ast.ColumnDef(name, type_name, primary_key, not_null, unique, default)

    def _type(self) -> str:
        # INT bir sütun adı olarak da kullanılabilir.
        if self._peek().kind == "name" and self._peek().text.upper() == "INT":
            self._at += 1
            return "INTEGER"
        for name in ("INTEGER", "REAL", "TEXT"):
            if self._accept(name):
                return name
        raise self._unexpected("INTEGER, REAL ya da TEXT")

    def _drop(self) -> ast.Drop:
        kind = "TABLE" if self._accept("TABLE") else "INDEX"
        if kind == "INDEX":
            self._expect("INDEX")
        if_exists = self._accept_all("IF", "EXISTS")
        position = self._peek().position
        return ast.Drop(kind, self._name("ad"), if_exists, position)

    def _insert(self) -> ast.Insert:
        self._expect("INTO")
        position = self._peek().position
        table = self._name("tablo adı")
        columns = None
        if self._accept("("):
            columns = self._list(lambda: self._name("sütun adı"))
            self._expect(")")
        if self._is("SELECT"):
            return ast.Insert(table, columns, self._select(), position)
        self._expect("VALUES")
        return ast.Insert(table, columns, self._list(self._row), position)

    def _row(self) -> tuple[ast.Expr, ...]:
        self._expect("(")
        values = self._list(self._expr)
        self._expect(")")
        return values

    def _update(self) -> ast.Update:
        position = self._peek().position
        table = self._name("tablo adı")
        self._expect("SET")
        assignments = self._list(self._assignment)
        return ast.Update(table, assignments, self._where(), position)

    def _assignment(self) -> tuple[str, ast.Expr]:
        name = self._name("sütun adı")
        self._expect("=")
        return name, self._expr()

    def _delete(self) -> ast.Delete:
        self._expect("FROM")
        position = self._peek().position
        return ast.Delete(self._name("tablo adı"), self._where(), position)

    def _where(self) -> ast.Expr | None:
        return self._expr() if self._accept("WHERE") else None

    # SELECT

    def _select(self) -> ast.Select:
        self._expect("SELECT")
        distinct = self._accept("DISTINCT")
        if not distinct:
            self._accept("ALL")
        columns = self._list(self._result_column)
        joins = self._from() if self._accept("FROM") else ()
        where = self._where()
        group_by: tuple[ast.Expr, ...] = ()
        if self._accept("GROUP"):
            self._expect("BY")
            group_by = self._list(self._expr)
        having = self._expr() if self._accept("HAVING") else None
        order_by: tuple[ast.OrderTerm, ...] = ()
        if self._accept("ORDER"):
            self._expect("BY")
            order_by = self._list(self._order_term)
        limit = self._expr() if self._accept("LIMIT") else None
        offset = self._expr() if limit is not None and self._accept("OFFSET") else None
        return ast.Select(columns, distinct, joins, where, group_by, having, order_by, limit, offset)

    def _result_column(self) -> ast.ResultColumn:
        if self._accept("*"):
            return ast.ResultColumn(None, None)
        if self._peek().kind == "name" and self._peek(1).text == "." and self._peek(2).text == "*":
            table = self._next().text
            self._at += 2
            return ast.ResultColumn(None, None, table)
        start = self._peek().position
        expr = self._expr()
        previous = self._tokens[self._at - 1]
        end = self._peek().position if previous.kind == "text" else previous.position + len(previous.text)
        return ast.ResultColumn(expr, self._alias(), text=self._sql[start:end].strip())

    def _alias(self) -> str | None:
        if self._accept("AS"):
            return self._name("takma ad")
        return self._next().text if self._peek().kind == "name" else None

    def _from(self) -> tuple[ast.Join, ...]:
        joins = [ast.Join(self._table_ref(), False, None)]
        while True:
            if self._accept(",") or self._accept_all("CROSS", "JOIN"):
                joins.append(ast.Join(self._table_ref(), False, None))
                continue
            left = self._accept("LEFT")
            if left:
                self._accept("OUTER")
                self._expect("JOIN")
            elif self._accept("INNER"):
                self._expect("JOIN")
            elif not self._accept("JOIN"):
                return tuple(joins)
            table = self._table_ref()
            self._expect("ON")
            joins.append(ast.Join(table, left, self._expr()))

    def _table_ref(self) -> ast.TableRef:
        position = self._peek().position
        name = self._name("tablo adı")
        return ast.TableRef(name, self._alias() or name, position)

    def _order_term(self) -> ast.OrderTerm:
        expr = self._expr()
        descending = self._accept("DESC")
        if not descending:
            self._accept("ASC")
        return ast.OrderTerm(expr, descending)

    # İfadeler

    def _expr(self, minimum: int = 1) -> ast.Expr:
        self._depth += 1
        if self._depth > MAX_DEPTH:
            raise SqlError("İfade çok derin.", self._sql, self._peek().position)
        left = self._prefix()
        while True:
            token = self._peek()
            negated = token.text == "NOT" and self._peek(1).text in ("IN", "LIKE", "BETWEEN")
            op = self._peek(1).text if negated else token.text
            power = _PRECEDENCE.get(op, 0) if token.kind in ("keyword", "op") else 0
            if power < minimum:
                self._depth -= 1
                return left
            self._at += 2 if negated else 1
            left = self._infix(op, power, negated, left, token.position)

    def _infix(self, op: str, power: int, negated: bool, left: ast.Expr, position: int) -> ast.Expr:
        if op == "IS":
            negated = self._accept("NOT")
            self._expect("NULL")
            return ast.IsNull(left, negated, position=position)
        if op == "IN":
            return self._in(left, negated, position)
        if op == "LIKE":
            pattern = self._expr(power + 1)
            escape = self._expr(power + 1) if self._accept("ESCAPE") else None
            return ast.Like(left, pattern, escape, negated, position=position)
        if op == "BETWEEN":
            low = self._expr(power + 1)
            self._expect("AND")
            high = self._expr(power + 1)
            inside = ast.Binary(
                "AND",
                ast.Binary(">=", left, low, position=position),
                ast.Binary("<=", left, high, position=position),
                position=position,
            )
            return ast.Unary("NOT", inside, position=position) if negated else inside
        return ast.Binary(_ALIASES.get(op, op), left, self._expr(power + 1), position=position)

    def _in(self, left: ast.Expr, negated: bool, position: int) -> ast.Expr:
        self._expect("(")
        expr: ast.Expr
        if self._is("SELECT"):
            expr = ast.InSelect(left, self._select(), negated, position=position)
        elif self._is(")"):
            expr = ast.InList(left, (), negated, position=position)
        else:
            expr = ast.InList(left, self._list(self._expr), negated, position=position)
        self._expect(")")
        return expr

    def _prefix(self) -> ast.Expr:
        position = self._peek().position
        if self._accept("NOT"):
            return ast.Unary("NOT", self._expr(_NOT), position=position)
        if self._accept("-"):
            operand = self._expr(_UNARY)
            # -9223372036854775808 artısı 64 bite sığmadığı için burada tek sayı olur.
            if isinstance(operand, ast.Literal) and isinstance(operand.value, (int, float)):
                return ast.Literal(-operand.value, position=position)
            return ast.Unary("-", operand, position=position)
        if self._accept("+"):
            return self._expr(_UNARY)
        return self._primary()

    def _primary(self) -> ast.Expr:
        token = self._next()
        position = token.position
        if token.kind == "int":
            return ast.Literal(int(token.text), position=position)
        if token.kind == "real":
            return ast.Literal(float(token.text), position=position)
        if token.kind == "text":
            return ast.Literal(token.text, position=position)
        if token.kind == "name":
            if self._is("("):
                return self._call(token)
            if self._accept("."):
                return ast.Column(token.text, self._name("sütun adı"), position=position)
            return ast.Column(None, token.text, position=position)
        if token.kind == "op":
            if token.text == "?":
                self._parameters += 1
                return ast.Parameter(self._parameters - 1, position=position)
            if token.text == "-" and self._peek().kind in ("int", "real"):
                self._at -= 1
                return self._prefix()
            if token.text == "(":
                expr = ast.Subquery(self._select(), position=position) if self._is("SELECT") else self._expr()
                self._expect(")")
                return expr
        if token.kind == "keyword":
            if token.text in ("NULL", "TRUE", "FALSE"):
                return ast.Literal({"NULL": None, "TRUE": 1, "FALSE": 0}[token.text], position=position)
            if token.text == "CASE":
                return self._case(position)
            if token.text == "CAST":
                self._expect("(")
                operand = self._expr()
                self._expect("AS")
                type_name = self._type()
                self._expect(")")
                return ast.Cast(operand, type_name, position=position)
            if token.text == "EXISTS":
                self._expect("(")
                select = self._select()
                self._expect(")")
                return ast.Exists(select, position=position)
        self._at -= 1
        raise self._unexpected("ifade")

    def _call(self, name: Token) -> ast.Expr:
        self._expect("(")
        upper = name.text.upper()
        if self._accept("*"):
            self._expect(")")
            return ast.Call(upper, (), star=True, position=name.position)
        if self._accept(")"):
            return ast.Call(upper, (), position=name.position)
        distinct = self._accept("DISTINCT")
        args = self._list(self._expr)
        self._expect(")")
        return ast.Call(upper, args, distinct, position=name.position)

    def _case(self, position: int) -> ast.Expr:
        subject = None if self._is("WHEN") else self._expr()
        whens = []
        while self._accept("WHEN"):
            condition = self._expr()
            if subject is not None:
                condition = ast.Binary("=", subject, condition, position=condition.position)
            self._expect("THEN")
            whens.append((condition, self._expr()))
        if not whens:
            raise self._unexpected("WHEN")
        otherwise = self._expr() if self._accept("ELSE") else None
        self._expect("END")
        return ast.Case(tuple(whens), otherwise, position=position)
