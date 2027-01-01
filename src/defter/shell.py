"""Komut satırı: etkileşimli kabuk, tek komut (-c) ya da borudan gelen SQL."""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import sys
import time
from collections.abc import Callable, Iterable, Iterator, Sequence
from pathlib import Path

from . import __version__
from .btree import BTree
from .codec import Value
from .engine import Database, Result, connect
from .errors import DefterError, SqlError
from .ingilizce import translate
from .lexer import tokenize
from .pages import USABLE, Inner
from .schema import index_sql, table_sql
from .turkce import TurkishParser

TEXTS = {
    "en": {
        "help": """\
SQL statements end with a semicolon. Shell commands:
  .tables            list tables and their row counts
  .schema [table]    print the CREATE statements
  .tree <name>       summarise the B+ tree of a table or index
  .check             check the file for consistency
  .read <file>       run the SQL in a file
  .quit              quit""",
        "unknown": "There is no command {}, .help lists them.",
        "row": "{} row",
        "rows": "{} rows",
        "changed_one": "{} row changed",
        "changed": "{} rows changed",
        "no_tree": "There is no table or index named {}.",
        "empty": "(empty)",
        "root": "root",
        "level": "level {}",
        "leaf": "leaf, ",
        "node": "{}: {}pages: {}, keys: {}, {}% full",
        "checked": "No problems, rows checked: {}.",
        "welcome": "defter {}, .help lists the commands",
        "stopped": "Interrupted.",
        "description": "A small SQL database.",
        "file": "FILE",
        "file_help": "created if missing, in memory if not given",
        "sql_help": "run the statement and quit",
        "format_help": "output format of SQL results (table is a text table)",
        "lang_help": "language of the messages (en)",
        "needs_sql": "--format needs SQL from -c or standard input",
    },
    "tr": {
        "help": """\
SQL komutları noktalı virgülle biter. Kabuk komutları:
  .tablolar          tabloları ve satır sayılarını yazar
  .sema [tablo]      CREATE komutlarını yazar
  .agac <ad>         tablonun ya da indeksin B+ ağacını özetler
  .kontrol           dosyanın tutarlılığını denetler
  .oku <dosya>       dosyadaki SQL'i çalıştırır
  .cikis             çıkar""",
        "unknown": "{} diye bir komut yok, .yardim listeyi gösterir.",
        "row": "{} satır",
        "rows": "{} satır",
        "changed_one": "{} satır değişti",
        "changed": "{} satır değişti",
        "no_tree": "{} için tablo ya da indeks yok.",
        "empty": "Boş ad",
        "root": "kök",
        "level": "{}. kat",
        "leaf": "yaprak, ",
        "node": "{}: {}{} sayfa, {} anahtar, %{} dolu",
        "checked": "Sorun yok, {} satır denetlendi.",
        "welcome": "defter {}, .yardim komutları listeler",
        "stopped": "Durduruldu.",
        "description": "Küçük bir SQL veritabanı.",
        "file": "DOSYA",
        "file_help": "yoksa oluşturulur, verilmezse bellekte çalışır",
        "sql_help": "komutu çalıştırıp çıkar",
        "format_help": "SQL çıktı biçimi",
        "lang_help": "yazıların dili (en)",
        "needs_sql": "--bicim için -c ya da standart girdiden SQL verin",
    },
}


QUIT = (".quit", ".cikis")


def rows_text(t: dict[str, str], count: int) -> str:
    return t["row" if count == 1 else "rows"].format(count)


def said(error: Exception, lang: str) -> str:
    """Motor Türkçe konuşur, İngilizce istenince sözlükten geçer."""
    if lang == "tr" or not isinstance(error, DefterError):
        return str(error)
    if isinstance(error, SqlError):
        return str(SqlError(translate(error.message), error.sql, error.position))
    return translate(str(error))


def language(arguments: Sequence[str]) -> str:
    """Yardım da seçilen dilde olsun diye ayrıştırmadan önce bakılır."""
    rest = iter(arguments)
    for argument in rest:
        name, _, value = argument.partition("=")
        if name in ("--lang", "--dil"):
            return "tr" if (value or next(rest, "")) == "tr" else "en"
        if argument in ("-c", "--format", "--bicim"):
            next(rest, None)
    return "en"


class Shell:
    def __init__(
        self, db: Database, write: Callable[[str], object], timing: bool = False, mode: str = "tablo", lang: str = "en"
    ):
        self._db = db
        self._write = write
        self._timing = timing
        self._mode = mode
        self.lang = lang
        self._t = TEXTS[lang]
        self._commands: dict[str, Callable[[str], None]] = {
            ".help": lambda _: self._print(self._t["help"]),
            ".tables": self._tables,
            ".schema": self._schema,
            ".tree": self._tree,
            ".check": self._check,
            ".read": lambda path: self.sql(Path(path).read_text(encoding="utf-8")),
        }
        turkish = {".yardim": ".help", ".tablolar": ".tables", ".sema": ".schema", ".agac": ".tree"}
        turkish |= {".kontrol": ".check", ".oku": ".read"}
        self._commands |= {old: self._commands[new] for old, new in turkish.items()}

    def script(self, text: str) -> None:
        """Borudan ya da ``-c`` ile gelen girdi: SQL ve nokta komutları karışık olabilir."""
        chunks = list(split(text)) or [""]
        for chunk in chunks:
            if chunk.lower() in QUIT:
                return
            self.run(chunk)

    def run(self, text: str) -> None:
        if not text.startswith("."):
            self.sql(text)
            return
        name, _, argument = text.partition(" ")
        command = self._commands.get(name.lower())
        if command is None:
            raise DefterError(self._t["unknown"].format(name))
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
            changed = self._t["changed_one" if last.changed == 1 else "changed"].format(last.changed)
            count = rows_text(self._t, len(last.rows)) if last.columns else changed
            took = f"{elapsed:.1f}"
            if self.lang == "tr":
                took = took.replace(".", ",")
            self._print(f"({count}, {took} ms)")

    def _print(self, text: str) -> None:
        self._write(text + "\n")

    def _tables(self, _: str) -> None:
        for table in self._db.catalog.tables.values():
            count = sum(1 for _ in table.tree.scan())
            self._print(f"{table.name}: {rows_text(self._t, count)}")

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
            raise DefterError(self._t["no_tree"].format(name or self._t["empty"]))
        self._print(describe_tree(found.tree, self.lang))

    def _check(self, _: str) -> None:
        self._print(self._t["checked"].format(self._db.check()))


def describe_tree(tree: BTree, lang: str = "en") -> str:
    t = TEXTS[lang]
    lines: list[str] = []
    level = [tree.root]
    while level:
        nodes = [tree.node(number) for number in level]
        keys = sum(len(node.keys) for node in nodes)
        fill = 100 * sum(node.size for node in nodes) // (USABLE * len(nodes))
        name = t["root"] if not lines else t["level"].format(len(lines) + 1)
        kind = t["leaf"] if not isinstance(nodes[0], Inner) else ""
        lines.append(t["node"].format(name, kind, len(nodes), keys, fill))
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


def split(text: str) -> Iterator[str]:
    """Nokta komutu tek satırdır. Aradaki SQL bölünmeden kalır, tırnak içindeki nokta komut sayılmaz."""
    sql = ""
    for line in text.splitlines(keepends=True):
        if line.lstrip().startswith(".") and (not sql.strip() or is_complete(sql.strip())):
            if sql.strip():
                yield sql
            sql = ""
            yield line.strip()
        else:
            sql += line
    if sql.strip():
        yield sql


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
        if text.lower() in QUIT:
            return
        if not text or not is_complete(text):
            buffer = buffer + "\n" if text else ""
            continue
        buffer = ""
        try:
            shell.run(text)
        except (DefterError, OSError) as error:
            print(said(error, shell.lang))
        except KeyboardInterrupt:
            print(TEXTS[shell.lang]["stopped"])


def main(arguments: Iterable[str] | None = None) -> int:
    given = sys.argv[1:] if arguments is None else list(arguments)
    t = TEXTS[language(given)]
    lang = language(given)
    maker = TurkishParser if lang == "tr" else argparse.ArgumentParser
    parser = maker(prog="defter", description=t["description"])
    parser.add_argument("dosya", metavar=t["file"], nargs="?", default=":memory:", help=t["file_help"])
    parser.add_argument("-c", metavar="SQL", dest="sql", help=t["sql_help"])
    parser.add_argument("--version", action="version", version=f"defter {__version__}")
    # Yardımda seçilen dilin adı görünür, öteki de çalışır.
    name, other, table = ("--bicim", "--format", "tablo") if lang == "tr" else ("--format", "--bicim", "table")
    formats = ("table", "tablo", "json", "csv")
    shown = f"{{{table},json,csv}}"
    parser.add_argument(name, dest="bicim", choices=formats, default="tablo", metavar=shown, help=t["format_help"])
    parser.add_argument(other, dest="bicim", choices=formats, help=argparse.SUPPRESS)
    parser.add_argument("--lang", "--dil", choices=tuple(TEXTS), default="en", help=t["lang_help"])
    options = parser.parse_args(given)
    options.bicim = options.bicim.replace("table", "tablo")

    typing = options.sql is None and sys.stdin.isatty()
    if typing and options.bicim != "tablo":
        parser.error(t["needs_sql"])
    if not typing and sys.platform == "win32":
        # Boruya yazarken Windows'un eski kod sayfası Türkçe harfleri bozuyor.
        for stream in (sys.stdin, sys.stdout, sys.stderr):
            if isinstance(stream, io.TextIOWrapper) and not stream.isatty():
                stream.reconfigure(
                    encoding="utf-8", newline="" if stream is sys.stdout and options.bicim == "csv" else None
                )
    try:
        with connect(options.dosya) as db:
            shell = Shell(db, sys.stdout.write, timing=typing, mode=options.bicim, lang=options.lang)
            if typing:
                if os.name != "nt":
                    import readline  # noqa: F401
                print(TEXTS[options.lang]["welcome"].format(__version__))
                interactive(shell)
            else:
                shell.script(options.sql if options.sql is not None else sys.stdin.read())
    except (DefterError, OSError) as error:
        print(said(error, options.lang), file=sys.stderr)
        return 1
    return 0
