"""Sayfanın Python tarafı. İşçi bu fonksiyonları çağırır, yanıtlar JSON olarak döner."""

import csv
import io
import json
import re
import time
from itertools import islice

from defter import Database, DefterError, Result, SqlError
from defter.files import Memory
from defter.ingilizce import translate
from defter.parser import parse
from defter.schema import index_sql, literal, quote, table_sql

PATH = "sayfa"
SHOWN = 500
#: Bundan büyük tablo sonuna kadar sayılmaz.
COUNTED = 20_000


class Desk:
    """Sayfada açık olan veritabanı."""

    def __init__(self, data: bytes = b""):
        self._disk = Memory()
        self._disk.open(PATH).write(0, data)
        self.db = Database(PATH, self._disk)
        self.last = Result()
        self.tables()

    def data(self) -> bytes:
        self.db._pager.checkpoint()
        return bytes(self._disk.files[PATH].data)

    def tables(self) -> list[dict]:
        found = []
        for table in self.db.catalog.tables.values():
            unique = {index.columns[0] for index in table.indexes if index.automatic}
            columns = [
                {
                    "name": c.name,
                    "sql": quote(c.name),
                    "type": c.type,
                    "key": n == table.rowid_column,
                    "unique": n in unique,
                }
                for n, c in enumerate(table.columns)
            ]
            count = sum(1 for _ in islice(table.tree.scan(), COUNTED + 1))
            found.append(
                {
                    "name": table.name,
                    "sql": quote(table.name),
                    "columns": columns,
                    "count": min(count, COUNTED),
                    "more": count > COUNTED,
                }
            )
        return found

    def run(self, sql: str) -> dict:
        started = time.perf_counter()
        results, error = [], None
        try:
            for statement in parse(sql):
                result = self.db._run(statement, sql, [])
                if result.columns:
                    self.last = result
                results.append(shown(result))
        except DefterError as problem:
            place = problem.position if isinstance(problem, SqlError) else None
            error = {"text": problem.message if isinstance(problem, SqlError) else str(problem), "at": place}
        return {"results": results, "error": error, "ms": (time.perf_counter() - started) * 1000}

    def add_csv(self, name: str, text: str) -> dict:
        lines = text.lstrip("\ufeff")
        first = lines.split("\n", 1)[0]
        delimiter = max(";,\t|", key=first.count)
        rows = [row for row in csv.reader(io.StringIO(lines, newline=""), delimiter=delimiter) if any(row)]
        if len(rows) < 2:
            raise DefterError("Dosyada başlık satırı ve en az bir satır olmalı.")
        head, *body = rows
        columns: list[str] = []
        for n, title in enumerate(head, 1):
            columns.append(free(re.sub(r"\W+", "_", title.strip()).strip("_") or f"sutun_{n}", columns))
        table = free(re.sub(r"\W+", "_", name).strip("_") or "tablo", self.db.catalog.tables)
        width = len(columns)
        cells = list(zip(*((row + [""] * width)[:width] for row in body)))
        typed = [convert([value.strip() for value in column]) for column in cells]
        fields = ", ".join(f"{quote(column)} {kind}" for column, (kind, _) in zip(columns, typed))
        with self.db.transaction():
            self.db.execute(f"CREATE TABLE {quote(table)} ({fields})")
            marks = ", ".join("?" * width)
            self.db.executemany(f"INSERT INTO {quote(table)} VALUES ({marks})", zip(*(values for _, values in typed)))
        return {"table": table, "count": len(body)}

    def csv(self) -> str:
        """Son sonucun tamamı. Türkçe Excel'in çift tıklayınca doğru açtığı biçimde."""
        out = io.StringIO()
        writer = csv.writer(out, delimiter=";")
        writer.writerow(self.last.columns)
        for row in self.last.rows:
            writer.writerow([str(value).replace(".", ",") if isinstance(value, float) else value for value in row])
        return "\ufeff" + out.getvalue()

    def dump(self) -> str:
        lines = ["BEGIN;"]
        for table in self.db.catalog.tables.values():
            lines.append(table_sql(table))
            for row in self.db.execute(f"SELECT * FROM {quote(table.name)}"):
                lines.append(f"INSERT INTO {quote(table.name)} VALUES ({', '.join(map(literal, row))});")
            lines += [index_sql(index, table) for index in table.indexes if not index.automatic]
        return "\n".join([*lines, "COMMIT;", ""])


def free(name: str, taken) -> str:
    used = {each.lower() for each in taken}
    if name[0].isdigit():
        name = f"t_{name}"
    result, n = name, 2
    while result.lower() in used:
        result, n = f"{name}_{n}", n + 1
    return result


def convert(values: list[str]) -> tuple[str, list]:
    """Sütunun türü. Başı sıfırlı numaralar (telefon, posta kodu) metin kalır."""

    def every(pattern: str) -> bool:
        return any(values) and all(re.fullmatch(pattern, value) for value in values if value)

    if every(r"-?(0|[1-9]\d{0,17})"):
        return "INTEGER", [int(value) if value else None for value in values]
    if every(r"-?(0|[1-9]\d*)(\.\d+)?"):
        return "REAL", [float(value) if value else None for value in values]
    if every(r"-?(0|[1-9]\d*|[1-9]\d{0,2}(\.\d{3})+)(,\d+)?"):
        return "REAL", [float(value.replace(".", "").replace(",", ".")) if value else None for value in values]
    return "TEXT", [value or None for value in values]


def shown(result: Result) -> dict:
    rows = result.rows[:SHOWN]
    numeric = [
        any(row[n] is not None for row in rows) and not any(isinstance(row[n], str) for row in rows)
        for n in range(len(result.columns))
    ]
    return {
        "columns": result.columns,
        # Büyük tam sayılar JavaScript'te yuvarlanmasın diye metin olarak gider.
        "rows": [[None if value is None else str(value) for value in row] for row in rows],
        "total": len(result.rows),
        "numeric": numeric,
        "changed": result.changed,
        "plan": result.columns == ["plan"],
    }


desk = Desk()
english = False


def said(text: str) -> str:
    return translate(text) if english else text


def read(data) -> Desk:
    if data is None:
        return Desk()
    data = data.to_bytes()
    if data.startswith(b"SQLite format 3"):
        raise DefterError("Bu bir SQLite dosyası, defter kendi biçimini kullanır. SQL dökümünü alıp onu açabilirsin.")
    fresh = Desk(data)
    fresh.db.check()
    return fresh


def order(kind: str, first=None, second=None) -> str:
    global desk, english
    if kind == "lang":
        english = first == "en"
        return "{}"
    answer: dict = {}
    try:
        if kind == "open":
            desk = read(first)
        elif kind == "look":
            read(first)
        elif kind == "run":
            answer = desk.run(first)
            if answer["error"]:
                answer["error"]["text"] = said(answer["error"]["text"])
        elif kind == "csv":
            answer = desk.add_csv(first, second)
        elif kind == "csv-out":
            answer = {"text": desk.csv()}
        elif kind == "dump":
            answer = {"text": desk.dump()}
    except DefterError as error:
        answer = {"failed": said(str(error))}
    if kind in ("open", "run", "csv"):
        answer |= {"tables": desk.tables(), "busy": desk.db.in_transaction}
    return json.dumps(answer)


def file_data() -> bytes:
    return desk.data()
