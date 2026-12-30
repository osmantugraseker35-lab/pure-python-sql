from __future__ import annotations

import re
from dataclasses import dataclass

from .errors import SqlError

KEYWORDS = frozenset(
    """
    ALL AND AS ASC BEGIN BETWEEN BY CASE CAST CHECK COMMIT CREATE CROSS DEFAULT DELETE DESC DISTINCT DROP
    ELSE END ESCAPE EXISTS EXPLAIN FALSE FROM GROUP HAVING IF IN INDEX INNER INSERT INTEGER INTO IS JOIN KEY
    LEFT LIKE LIMIT NOT NULL OFFSET ON OR ORDER OUTER PRIMARY REAL ROLLBACK SELECT SET TABLE TEXT THEN
    TRANSACTION TRUE UNIQUE UPDATE VALUES WHEN WHERE
    """.split()
)

_TOKEN = re.compile(
    r"""
    (?P<space>\s+|--[^\n]*|/\*.*?\*/)
  | (?P<real>\d+\.\d*(?:[eE][+-]?\d+)?|\.\d+(?:[eE][+-]?\d+)?|\d+[eE][+-]?\d+)
  | (?P<int>\d+)
  | (?P<text>'(?:[^']|'')*')
  | (?P<quoted>"(?:[^"]|"")+")
  | (?P<name>[^\W\d]\w*)
  | (?P<op><=|>=|<>|!=|==|\|\||[-+*/%=<>(),.;?])
    """,
    re.VERBOSE | re.DOTALL,
)


@dataclass(frozen=True, slots=True)
class Token:
    kind: str  # keyword, name, int, real, text, op, end
    text: str
    position: int


def tokenize(sql: str) -> list[Token]:
    tokens = []
    at = 0
    while at < len(sql):
        match = _TOKEN.match(sql, at)
        if not match:
            message = "Kapanmayan tırnak." if sql[at] in "'\"" else f"Beklenmeyen karakter: {sql[at]!r}"
            raise SqlError(message, sql, at)
        kind = match.lastgroup or ""
        text = match.group()
        if kind == "text":
            tokens.append(Token("text", text[1:-1].replace("''", "'"), at))
        elif kind == "quoted":
            tokens.append(Token("name", text[1:-1].replace('""', '"'), at))
        elif kind == "name" and text.upper() in KEYWORDS:
            tokens.append(Token("keyword", text.upper(), at))
        elif kind != "space":
            tokens.append(Token(kind, text, at))
        at = match.end()
    tokens.append(Token("end", "", len(sql)))
    return tokens
