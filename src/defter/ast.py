"""Ayrıştırıcının ürettiği ağaç. Düğümler değişmez, böylece ayrıştırılmış sorgu saklanabilir."""

from __future__ import annotations

from dataclasses import dataclass, field

from .codec import Value


@dataclass(frozen=True, slots=True)
class Expr:
    """Hata iletilerinde yer gösterebilmek için her ifade konumunu taşır, eşitlikte konuma bakılmaz."""

    position: int = field(default=0, compare=False, kw_only=True)


@dataclass(frozen=True, slots=True)
class Literal(Expr):
    value: Value


@dataclass(frozen=True, slots=True)
class Parameter(Expr):
    index: int


@dataclass(frozen=True, slots=True)
class Column(Expr):
    table: str | None
    name: str


@dataclass(frozen=True, slots=True)
class Unary(Expr):
    op: str
    operand: Expr


@dataclass(frozen=True, slots=True)
class Binary(Expr):
    op: str
    left: Expr
    right: Expr


@dataclass(frozen=True, slots=True)
class IsNull(Expr):
    operand: Expr
    negated: bool


@dataclass(frozen=True, slots=True)
class Like(Expr):
    operand: Expr
    pattern: Expr
    escape: Expr | None
    negated: bool


@dataclass(frozen=True, slots=True)
class InList(Expr):
    operand: Expr
    items: tuple[Expr, ...]
    negated: bool


@dataclass(frozen=True, slots=True)
class InSelect(Expr):
    operand: Expr
    select: Select
    negated: bool


@dataclass(frozen=True, slots=True)
class Exists(Expr):
    select: Select


@dataclass(frozen=True, slots=True)
class Subquery(Expr):
    select: Select


@dataclass(frozen=True, slots=True)
class Case(Expr):
    whens: tuple[tuple[Expr, Expr], ...]
    otherwise: Expr | None


@dataclass(frozen=True, slots=True)
class Cast(Expr):
    operand: Expr
    type: str


@dataclass(frozen=True, slots=True)
class Call(Expr):
    name: str
    args: tuple[Expr, ...]
    distinct: bool = False
    star: bool = False


@dataclass(frozen=True, slots=True)
class ResultColumn:
    """expr boşsa yıldızdır: * ya da tablo.*"""

    expr: Expr | None
    alias: str | None
    table: str | None = None
    text: str = ""


@dataclass(frozen=True, slots=True)
class TableRef:
    name: str
    alias: str
    position: int


@dataclass(frozen=True, slots=True)
class Join:
    table: TableRef
    left: bool
    on: Expr | None


@dataclass(frozen=True, slots=True)
class OrderTerm:
    expr: Expr
    descending: bool


@dataclass(frozen=True, slots=True)
class Select:
    columns: tuple[ResultColumn, ...]
    distinct: bool = False
    joins: tuple[Join, ...] = ()
    where: Expr | None = None
    group_by: tuple[Expr, ...] = ()
    having: Expr | None = None
    order_by: tuple[OrderTerm, ...] = ()
    limit: Expr | None = None
    offset: Expr | None = None


@dataclass(frozen=True, slots=True)
class ColumnDef:
    name: str
    type: str
    primary_key: bool = False
    not_null: bool = False
    unique: bool = False
    default: Expr | None = None


@dataclass(frozen=True, slots=True)
class CreateTable:
    name: str
    columns: tuple[ColumnDef, ...]
    if_not_exists: bool
    position: int


@dataclass(frozen=True, slots=True)
class CreateIndex:
    name: str
    table: str
    columns: tuple[str, ...]
    unique: bool
    if_not_exists: bool
    position: int


@dataclass(frozen=True, slots=True)
class Drop:
    kind: str  # TABLE ya da INDEX
    name: str
    if_exists: bool
    position: int


@dataclass(frozen=True, slots=True)
class Insert:
    table: str
    columns: tuple[str, ...] | None
    rows: tuple[tuple[Expr, ...], ...] | Select
    position: int


@dataclass(frozen=True, slots=True)
class Update:
    table: str
    assignments: tuple[tuple[str, Expr], ...]
    where: Expr | None
    position: int


@dataclass(frozen=True, slots=True)
class Delete:
    table: str
    where: Expr | None
    position: int


@dataclass(frozen=True, slots=True)
class Transaction:
    action: str  # BEGIN, COMMIT, ROLLBACK


@dataclass(frozen=True, slots=True)
class Explain:
    statement: Select | Update | Delete


Statement = Select | CreateTable | CreateIndex | Drop | Insert | Update | Delete | Transaction | Explain
