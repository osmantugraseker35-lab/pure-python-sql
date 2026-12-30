"""Değerler üzerindeki işlemler: üç değerli mantık, aritmetik, karşılaştırma, işlevler."""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from decimal import ROUND_HALF_UP, Decimal
from functools import lru_cache

from .codec import Value
from .errors import ConstraintError, SqlError

INT_MIN, INT_MAX = -(1 << 63), (1 << 63) - 1
Number = int | float


def normalize(value: object) -> Value:
    """Python değerini saklanabilir bir değere çevirir."""
    if value is None or type(value) is str:
        return value
    if isinstance(value, int):
        value = int(value)
        if INT_MIN <= value <= INT_MAX:
            return value
        raise SqlError(f"Tam sayı 64 bite sığmıyor: {value}")
    if isinstance(value, float):
        return None if math.isnan(value) else value
    raise SqlError(f"Bu tür saklanamaz: {type(value).__name__}")


def coerce(value: Value, column_type: str, where: str) -> Value:
    """Sütun türüne uymayan değeri reddeder. Yalnızca kayıpsız sayı dönüşümü yapılır."""
    if value is None:
        return None
    if column_type == "TEXT":
        if isinstance(value, str):
            return value
    elif column_type == "REAL":
        if isinstance(value, (int, float)):
            return float(value)
    elif isinstance(value, int):
        return value
    elif isinstance(value, float) and value.is_integer() and INT_MIN <= value <= INT_MAX:
        return int(value)
    raise ConstraintError(f"{where} {column_type} türünde, {value!r} yazılamaz.")


def truth(value: Value) -> bool | None:
    if value is None:
        return None
    if isinstance(value, str):
        raise SqlError(f"Metin koşul olarak kullanılamaz: {value!r}")
    return value != 0


def sort_key(value: Value) -> tuple[int, Value]:
    """NULL, sonra sayılar, sonra metin."""
    if value is None:
        return (0, 0)
    return (2, value) if isinstance(value, str) else (1, value)


def _less(a: Value, b: Value) -> bool:
    if isinstance(a, str) or isinstance(b, str):
        if isinstance(a, str) and isinstance(b, str):
            return a < b
        return isinstance(b, str)
    return a < b  # type: ignore[operator]


def _null_safe(test: Callable[[Value, Value], bool]) -> Callable[[Value, Value], Value]:
    return lambda a, b: None if a is None or b is None else int(test(a, b))


COMPARE: dict[str, Callable[[Value, Value], Value]] = {
    "=": _null_safe(lambda a, b: a == b),
    "<>": _null_safe(lambda a, b: a != b),
    "<": _null_safe(_less),
    ">": _null_safe(lambda a, b: _less(b, a)),
    "<=": _null_safe(lambda a, b: not _less(b, a)),
    ">=": _null_safe(lambda a, b: not _less(a, b)),
}


def _number(value: Value) -> Number:
    if isinstance(value, str):
        raise SqlError(f"Metinle hesap yapılamaz: {value!r}")
    assert value is not None
    return value


def _fit(value: Number) -> Value:
    if isinstance(value, float):
        return None if math.isnan(value) else value
    return value if INT_MIN <= value <= INT_MAX else float(value)


def _divide(a: Number, b: Number) -> Value:
    if b == 0:
        return None
    if isinstance(a, int) and isinstance(b, int):
        quotient = abs(a) // abs(b)
        return _fit(quotient if (a < 0) == (b < 0) else -quotient)
    return _fit(a / b)


def _modulo(a: Number, b: Number) -> Value:
    x, y = to_integer(a), to_integer(b)
    if y == 0:
        return None
    rest = abs(x) % abs(y)
    rest = -rest if x < 0 else rest
    return rest if isinstance(a, int) and isinstance(b, int) else float(rest)


def _arithmetic(apply: Callable[[Number, Number], Value]) -> Callable[[Value, Value], Value]:
    return lambda a, b: None if a is None or b is None else apply(_number(a), _number(b))


def _concat(a: Value, b: Value) -> Value:
    return None if a is None or b is None else to_text(a) + to_text(b)


ARITHMETIC: dict[str, Callable[[Value, Value], Value]] = {
    "+": _arithmetic(lambda a, b: _fit(a + b)),
    "-": _arithmetic(lambda a, b: _fit(a - b)),
    "*": _arithmetic(lambda a, b: _fit(a * b)),
    "/": _arithmetic(_divide),
    "%": _arithmetic(_modulo),
    "||": _concat,
}


def negate(value: Value) -> Value:
    return None if value is None else _fit(-_number(value))


def to_text(value: str | Number) -> str:
    if isinstance(value, float) and math.isinf(value):
        return "Inf" if value > 0 else "-Inf"
    return str(value)


def to_integer(value: str | Number) -> int:
    if isinstance(value, str):
        match = re.match(r"\s*([+-]?\d+)", value)
        number: Number = int(match[1]) if match else 0
    else:
        number = value
    if isinstance(number, float) and math.isinf(number):
        return INT_MAX if number > 0 else INT_MIN
    return max(INT_MIN, min(INT_MAX, int(number)))


def cast(value: Value, target: str) -> Value:
    if value is None:
        return None
    if target == "TEXT":
        return to_text(value)
    if target == "INTEGER":
        return to_integer(value)
    if isinstance(value, str):
        match = re.match(r"\s*([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)", value)
        return float(match[1]) if match else 0.0
    return float(value)


@lru_cache(maxsize=256)
def _like_pattern(pattern: str, escape: str | None) -> re.Pattern[str]:
    parts = []
    characters = iter(pattern)
    for c in characters:
        if c == escape:
            parts.append(re.escape(next(characters, "")))
        elif c == "%":
            parts.append(".*")
        elif c == "_":
            parts.append(".")
        else:
            parts.append(re.escape(c))
    return re.compile("".join(parts), re.IGNORECASE | re.ASCII | re.DOTALL)


def like(value: Value, pattern: Value, escape: Value = None) -> Value:
    if value is None or pattern is None:
        return None
    if escape is not None and (not isinstance(escape, str) or len(escape) != 1):
        raise SqlError("ESCAPE tek karakter olmalı.")
    return int(_like_pattern(to_text(pattern), escape).fullmatch(to_text(value)) is not None)


# İşlevler


def _round(value: Value, digits: Value = 0) -> Value:
    if value is None or digits is None:
        return None
    number = float(_number(value))
    if math.isinf(number) or abs(number) >= 2**52:
        return number
    step = Decimal(1).scaleb(-min(30, max(0, to_integer(digits))))
    # Yarımlar sıfırdan uzağa yuvarlanır, Python'un round() işlevi çift sayıya yuvarlar.
    # Sayının ikilik tam değerine bakılır: 1.15 aslında 1.1499... olduğu için 1.1 olur.
    return float(Decimal(number).quantize(step, ROUND_HALF_UP))


def _substr(value: Value, start: Value, length: Value = INT_MAX) -> Value:
    if value is None or start is None or length is None:
        return None
    text = to_text(value)
    first, count = to_integer(start), to_integer(length)
    # Konum 1'den başlar, eksi konum sondan sayılır, eksi uzunluk geriye doğru alır.
    begin = first - 1 if first > 0 else len(text) + first if first < 0 else -1
    end = begin + count
    if count < 0:
        begin, end = end, begin
    return text[max(0, begin) : max(0, end)]


def _text_function(apply: Callable[[str], Value]) -> Callable[[Value], Value]:
    return lambda value: None if value is None else apply(to_text(value))


def _coalesce(*values: Value) -> Value:
    return next((v for v in values if v is not None), None)


def _replace(value: Value, old: Value, new: Value) -> Value:
    if value is None or old is None or new is None:
        return None
    return to_text(value).replace(to_text(old), to_text(new)) if old != "" else to_text(value)


def _absolute(value: Value) -> Value:
    return None if value is None else _fit(abs(_number(value)))


def _type_of(value: Value) -> Value:
    if value is None:
        return "null"
    return {int: "integer", float: "real", str: "text"}[type(value)]


#: ad -> (işlev, en az, en çok argüman)
FUNCTIONS: dict[str, tuple[Callable[..., Value], int, int]] = {
    "ABS": (_absolute, 1, 1),
    "COALESCE": (_coalesce, 2, 100),
    "IFNULL": (_coalesce, 2, 2),
    "LENGTH": (_text_function(len), 1, 1),
    "LOWER": (_text_function(str.lower), 1, 1),
    "NULLIF": (lambda a, b: None if a is not None and a == b else a, 2, 2),
    "REPLACE": (_replace, 3, 3),
    "ROUND": (_round, 1, 2),
    "SUBSTR": (_substr, 2, 3),
    "TRIM": (_text_function(lambda s: s.strip(" ")), 1, 1),
    "TYPEOF": (_type_of, 1, 1),
    "UPPER": (_text_function(str.upper), 1, 1),
}


class Aggregate:
    def __init__(self, name: str, distinct: bool):
        self._name = name
        self._count = 0
        self._sum: Number = 0
        self._best: Value = None
        self._seen: set[Value] | None = set() if distinct else None

    def add(self, value: Value) -> None:
        if value is None:
            return
        if self._seen is not None:
            if value in self._seen:
                return
            self._seen.add(value)
        self._count += 1
        if self._name in ("SUM", "AVG"):
            self._sum += _number(value)
        elif self._name == "MIN":
            if self._best is None or _less(value, self._best):
                self._best = value
        elif self._name == "MAX" and (self._best is None or _less(self._best, value)):
            self._best = value

    def result(self) -> Value:
        if self._name == "COUNT":
            return self._count
        if self._count == 0:
            return None
        if self._name == "AVG":
            return self._sum / self._count
        if self._name == "SUM":
            if isinstance(self._sum, int) and not INT_MIN <= self._sum <= INT_MAX:
                raise SqlError("SUM 64 bitlik tam sayıya sığmıyor.")
            return self._sum
        return self._best


AGGREGATES = frozenset({"COUNT", "SUM", "AVG", "MIN", "MAX"})
