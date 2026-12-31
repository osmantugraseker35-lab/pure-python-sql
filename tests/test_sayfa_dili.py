"""Motora yeni bir hata yazısı eklenip sayfadaki İngilizcesi unutulursa yakalar."""

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "sayfa"))

from ingilizce import ENGLISH, translate  # noqa: E402

ERRORS = {"SqlError", "DefterError", "ConstraintError", "CorruptError", "LockedError"}


def templates(node: ast.expr):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        yield node.value
    elif isinstance(node, ast.JoinedStr):
        yield "".join(part.value if isinstance(part, ast.Constant) else "{}" for part in node.values)
    elif isinstance(node, ast.IfExp):
        yield from templates(node.body)
        yield from templates(node.orelse)


def messages():
    files = [*(ROOT / "src" / "defter").glob("*.py"), ROOT / "sayfa" / "calistir.py"]
    for file in files:
        if file.name == "shell.py":
            continue
        for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and getattr(node.func, "id", None) in ERRORS and node.args:
                yield from templates(node.args[0])
            elif isinstance(node, ast.Assign) and getattr(node.targets[0], "id", None) == "message":
                yield from templates(node.value)


def test_every_message_has_english():
    found = set(messages())
    assert len(found) > 60
    assert sorted(found - set(ENGLISH)) == []


def test_parts_are_translated_too():
    assert translate("tablo adı bekleniyordu, sorgu bitti.") == "Expected a table name, but the query ended."
    assert translate("kitap adında tablo yok.") == "There is no table named kitap."
    assert translate("x adında indeks yok.") == "There is no index named x."
    assert translate("kitap tablosunda ad sütunu yok.") == "Table kitap has no column ad."
