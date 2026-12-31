"""Komut satırı: etkileşimli kabuk, tek komut (-c) ya da borudan gelen SQL."""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import sys
import time
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path

from . import __version__
from .btree import BTree
from .codec import Value
from .engine import Database, Result, connect
from .errors import DefterError, SqlError
from .lexer import tokenize
from .pages import USABLE, Inner
from .schema import index_sql, table_sql

HELP = """\
SQL komutları noktalı virgülle biter. Kabuk komutları:
  .tablolar          tabloları ve satır sayılarını yazar
  .sema [tablo]      CREATE komutlarını yazar
  .agac <ad>         tablonun ya da indeksin B+ ağacını özetler
  .kontrol           dosyanın tutarlılığını denetler
  .oku <dosya>       dosyadaki SQL'i çalıştırır
  .cikis             çıkar"""


class Shell:
    def __init__(self, db: Database, write: Callable[[str], object], timing: bool = False, mode: str = "tablo"):
        self._db = db
        self._write = write
        self._timing = timing
        self._mode = mode
        self._commands: dict[str, Callable[[str], None]] = {
            ".yardim": lambda _: self._print(HELP),
            ".tablolar": self._tables,
            ".sema": self._schema,
            ".agac": self._tree,
            ".kontrol": self._check,
            ".oku": lambda path: self.sql(Path(path).read_text(encoding="utf-8")),
        }

    def run(self, text: str) -> None:
        if not text.startswith("."):
            self.sql(text)
            return
        name, _, argument = text.partition(" ")
        command = self._commands.get(name.lower())
        if command is None:
            raise DefterError(f"{name} diye bir komut yok, .yardim listeyi gösterir.")
        command(argument.strip())

    def sql(self, sql: str) -> None:
        started = time.perf_counter()
        results = self._db.script(sql)
        elapsed = (time.perf_counter() - started) * 1000
        if self._mode != "tablo":
            tables = [item for item in results if item.columns]
            if self._mode == "json":
                data = [{"columns": t.columns, "rows": t.rows} for t in tables]
                self._print(json.dumps(data, ensure_ascii=False, allow_nan=False))
            else:
                for table in tables:
                    buf = io.StringIO(newline="")
                    writer = csv.writer(buf)
                    writer.writerow(table.columns)
                    writer.writerows(table.rows)
                    self._write(buf.getvalue())
            return
        for result in results:
            if result.columns == ["plan"]:
                for row in result.rows:
                    self._print(str(row[0]))
            elif result.columns:
                self._print(format_table(result))
        if self._timing:
            last = results[-1] if results else Result()
            count = f"{len(last.rows)} satır" if last.columns else f"{last.changed} satır değişti"
            self._print(f"({count}, {elapsed:.1f} ms)".replace(".", ","))

    def _print(self, text: str) -> None:
        self._write(text + "\n")

    def _tables(self, _: str) -> None:
        for table in self._db.catalog.tables.values():
            count = sum(1 for _ in table.tree.scan())
            self._print(f"{table.name}: {count} satır")

    def _schema(self, name: str) -> None:
        tables = [self._db.catalog.table(name)] if name else self._db.catalog.tables.values()
        for table in tables:
            self._print(table_sql(table))
            for index in table.indexes:
                if not index.automatic:
                    self._print(index_sql(index, table))

    def _tree(self, name: str) -> None:
        catalog = self._db.catalog
        found = catalog.tables.get(name.lower()) or catalog.indexes.get(name.lower())
        if found is None:
            raise DefterError(f"{name or 'Boş ad'} için tablo ya da indeks yok.")
        self._print(describe_tree(found.tree))

    def _check(self, _: str) -> None:
        self._print(f"Sorun yok, {self._db.check()} satır denetlendi.")


def describe_tree(tree: BTree) -> str:
    lines: list[str] = []
    level = [tree.root]
    while level:
        nodes = [tree.node(number) for number in level]
        keys = sum(len(node.keys) for node in nodes)
        fill = 100 * sum(node.size for node in nodes) // (USABLE * len(nodes))
        name = "kök" if not lines else f"{len(lines) + 1}. kat"
        kind = "yaprak, " if not isinstance(nodes[0], Inner) else ""
        lines.append(f"{name}: {kind}{len(nodes)} sayfa, {keys} anahtar, %{fill} dolu")
        level = [child for node in nodes if isinstance(node, Inner) for child in node.children]
    return "\n".join(lines)


def format_value(value: Value) -> str:
    if value is None:
        return "NULL"
    # Satır sonu tabloyu bozmasın.
    return value.replace("\n", "⏎") if isinstance(value, str) else str(value)


def format_table(result: Result) -> str:
    cells = [[format_value(v) for v in row] for row in result.rows]
    widths = [max(map(len, column)) for column in zip(result.columns, *cells)]
    numeric = [
        any(row[i] is not None for row in result.rows) and not any(isinstance(row[i], str) for row in result.rows)
        for i in range(len(widths))
    ]

    def line(values: Sequence[str]) -> str:
        parts = (v.rjust(w) if n else v.ljust(w) for v, w, n in zip(values, widths, numeric))
        return "  ".join(parts).rstrip()

    return "\n".join([line(result.columns), "  ".join("-" * w for w in widths), *map(line, cells)])


def is_complete(text: str) -> bool:
    """Komut bitti mi, yoksa devam satırı mı beklenmeli?"""
    if text.startswith("."):
        return True
    try:
        tokens = tokenize(text)
    except SqlError as error:
        return not error.message.startswith("Kapanmayan")
    return len(tokens) == 1 or (tokens[-2].kind, tokens[-2].text) == ("op", ";")


def interactive(shell: Shell, lines: Callable[[str], str] = input) -> None:
    buffer = ""
    while True:
        try:
            buffer += lines("   ...> " if buffer else "defter> ")
        except EOFError:
            print()
            return
        except KeyboardInterrupt:
            print()
            buffer = ""
            continue
        text = buffer.strip()
        if text.lower() == ".cikis":
            return
        if not text or not is_complete(text):
            buffer = buffer + "\n" if text else ""
            continue
        buffer = ""
        try:
            shell.run(text)
        except (DefterError, OSError) as error:
            print(error)
        except KeyboardInterrupt:
            print("Durduruldu.")


def main(arguments: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="defter", description="Küçük bir SQL veritabanı.")
    parser.add_argument("dosya", nargs="?", default=":memory:", help="yoksa oluşturulur, verilmezse bellekte çalışır")
    parser.add_argument("-c", metavar="SQL", dest="sql", help="komutu çalıştırıp çıkar")
    parser.add_argument("--version", action="version", version=f"defter {__version__}")
    parser.add_argument("--bicim", choices=("tablo", "json", "csv"), default="tablo", help="SQL çıktı biçimi")
    options = parser.parse_args(None if arguments is None else list(arguments))

    typing = options.sql is None and sys.stdin.isatty()
    if typing and options.bicim != "tablo":
        parser.error("--bicim için -c ya da standart girdiden SQL verin")
    if not typing and sys.platform == "win32":
        # Boruya yazarken Windows'un eski kod sayfası Türkçe harfleri bozuyor.
        for stream in (sys.stdin, sys.stdout, sys.stderr):
            if isinstance(stream, io.TextIOWrapper) and not stream.isatty():
                stream.reconfigure(
                    encoding="utf-8", newline="" if stream is sys.stdout and options.bicim == "csv" else None
                )
    try:
        with connect(options.dosya) as db:
            shell = Shell(db, sys.stdout.write, timing=typing, mode=options.bicim)
            if typing:
                if os.name != "nt":
                    import readline  # noqa: F401
                print(f"defter {__version__}, .yardim komutları listeler")
                interactive(shell)
            else:
                shell.run(options.sql if options.sql is not None else sys.stdin.read())
    except (DefterError, OSError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0
