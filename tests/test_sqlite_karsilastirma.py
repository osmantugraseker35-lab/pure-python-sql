"""Aynı rastgele komutları defter'e ve SQLite'a verip sonuçların aynı olduğuna bakar."""

import sqlite3

import pytest
from uretici import Generator

import defter


def rounded(row):
    # + 0.0, -0.0 ile 0.0 arasındaki farkı siler.
    return tuple(float(f"{v:.9g}") + 0.0 if isinstance(v, float) else v for v in row)


def shape(row):
    return tuple((type(v).__name__, v) for v in rounded(row))


def ordered(rows):
    return sorted(map(shape, rows), key=repr)


def run_both(ours, theirs, sql, suffix=""):
    """İkisi de başarılı olmalı ya da ikisi de reddetmeli."""
    failure = None
    try:
        theirs.execute(sql + suffix)
    except sqlite3.IntegrityError as error:
        failure = error
    if failure is None:
        ours.execute(sql)
        return
    with pytest.raises(defter.ConstraintError):
        ours.execute(sql)


def same_tables(ours, theirs, tables):
    for table in tables:
        sql = f"SELECT rowid, * FROM {table.name}"
        assert ordered(ours.execute(sql)) == ordered(theirs.execute(sql)), table.name


@pytest.mark.parametrize("seed", range(60))
def test_sorgular(seed):
    generator = Generator(seed)
    ours, theirs = defter.connect(), sqlite3.connect(":memory:", isolation_level=None)
    for sql, suffix in generator.schema():
        run_both(ours, theirs, sql, suffix)
    for table in generator.tables:
        for _ in range(12):
            run_both(ours, theirs, generator.insert(table))
    same_tables(ours, theirs, generator.tables)

    for _ in range(120):
        sql, exact = generator.query() if generator.chance(0.75) else generator.ordered_scan()
        expected = theirs.execute(sql).fetchall()
        got = ours.execute(sql).rows
        if exact:
            assert list(map(shape, got)) == list(map(shape, expected)), sql
        else:
            assert ordered(got) == ordered(expected), sql


@pytest.mark.parametrize("seed", range(1000, 1040))
def test_degisiklikler(seed):
    generator = Generator(seed)
    ours, theirs = defter.connect(), sqlite3.connect(":memory:", isolation_level=None)
    for sql, suffix in generator.schema():
        run_both(ours, theirs, sql, suffix)
    for step in range(150):
        sql = generator.change()
        try:
            run_both(ours, theirs, sql)
        except BaseException:
            print(sql)
            raise
        if step % 15 == 14:
            same_tables(ours, theirs, generator.tables)
            ours.check()
