"""README'deki ölçümler: python olcum.py"""

import random
import sqlite3
import statistics
import tempfile
import time
from pathlib import Path

import defter

ROWS = 50_000
SCHEMA = [
    "CREATE TABLE kisi (id INTEGER PRIMARY KEY, grup INTEGER, ad TEXT, puan REAL)",
    "CREATE INDEX kisi_grup ON kisi (grup)",
]
INSERT = "INSERT INTO kisi (grup, ad, puan) VALUES (?, ?, ?)"


def measure(db, fetch):
    """Her adım için saniyedeki işlem sayısı."""
    rng = random.Random(1)
    rows = [(rng.randrange(1000), f"kişi {i}", rng.random() * 100) for i in range(ROWS)]
    for sql in SCHEMA:
        db.execute(sql)
    results = {}

    def step(name, count, action):
        started = time.perf_counter()
        action()
        results[name] = count / (time.perf_counter() - started)

    def insert():
        db.execute("BEGIN")
        db.executemany(INSERT, rows)
        db.execute("COMMIT")

    ids = [rng.randrange(1, ROWS) for _ in range(5000)]
    step("Tek işlemde ekleme (satır)", ROWS, insert)
    step(
        "Birincil anahtarla arama (sorgu)", 5000, lambda: [fetch("SELECT ad FROM kisi WHERE id = ?", [i]) for i in ids]
    )
    step(
        "İndeksle arama, 50 satır (sorgu)",
        500,
        lambda: [fetch("SELECT ad FROM kisi WHERE grup = ?", [i]) for i in range(500)],
    )
    step("Tam tarama (satır)", ROWS, lambda: fetch("SELECT COUNT(*) FROM kisi WHERE puan > 50", []))
    step(
        "Gruplama (satır)",
        ROWS,
        lambda: fetch("SELECT grup, AVG(puan) FROM kisi GROUP BY grup ORDER BY 2 DESC LIMIT 5", []),
    )
    step(
        "Satır başına bir işlem, fsync'li (işlem)", 200, lambda: [db.execute(INSERT, (1, "x", 1.0)) for _ in range(200)]
    )
    return results


def median(runs):
    return {name: statistics.median(run[name] for run in runs) for name in runs[0]}


def run(folder, number):
    ours = defter.connect(Path(folder) / f"{number}.defter")
    first = measure(ours, lambda sql, args: ours.execute(sql, args).rows)
    ours.close()
    theirs = sqlite3.connect(Path(folder) / f"{number}.sqlite", isolation_level=None)
    theirs.execute("PRAGMA journal_mode = WAL")
    theirs.execute("PRAGMA synchronous = FULL")
    second = measure(theirs, lambda sql, args: theirs.execute(sql, args).fetchall())
    theirs.close()
    return first, second


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        runs = [run(folder, i) for i in range(3)]
    ours, theirs = (median([r[i] for r in runs]) for i in (0, 1))
    print(f"{'':42}{'defter':>12}{'SQLite':>12}")
    for name in ours:
        numbers = f"{ours[name]:>12,.0f}{theirs[name]:>12,.0f}".replace(",", ".")
        print(f"{name:42}{numbers}")
