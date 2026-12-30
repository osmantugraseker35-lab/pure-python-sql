"""Elektriğin her olası anda kesildiği senaryolar.

Sahte disk, sync edilmemiş yazmaların rastgele bir kısmını kaybeder, bir kısmını
da 512 baytlık sektör sınırında yarım bırakır. Yeniden açılışta veritabanı ya son
işlemin öncesinde ya da sonrasında olmalı, arada bir yerde değil.
"""

import random

import pytest

from defter.engine import Database
from defter.files import MemoryFile

SECTOR = 512
SHARDS = 8


class PowerCut(Exception):
    pass


class FaultyFile(MemoryFile):
    def __init__(self, disk, data=b""):
        super().__init__()
        self.data[:] = data
        self.disk = disk
        self.durable = bytes(data)
        self.pending = []

    def write(self, offset, data):
        self.disk.tick()
        self.pending.append((offset, bytes(data)))
        super().write(offset, data)

    def truncate(self, size):
        self.disk.tick()
        self.pending.append((size, None))
        super().truncate(size)

    def sync(self):
        self.disk.tick()
        self.durable = bytes(self.data)
        self.pending.clear()

    def survivors(self, rng):
        """Kesintiden sonra diskte kalanlar."""
        file = MemoryFile()
        file.data[:] = self.durable
        for offset, data in self.pending:
            fate = rng.random()
            if fate < 0.35:
                continue
            if data is None:
                file.truncate(offset)
            elif fate < 0.65:
                for start in range(0, len(data), SECTOR):
                    if rng.random() < 0.5:
                        file.write(offset + start, data[start : start + SECTOR])
            else:
                file.write(offset, data)
        return bytes(file.data)


class FaultyDisk:
    def __init__(self, contents=None, fail_at=None):
        self.files = {path: FaultyFile(self, data) for path, data in (contents or {}).items()}
        self.operations = 0
        self.fail_at = fail_at

    def tick(self):
        self.operations += 1
        if self.operations == self.fail_at:
            raise PowerCut

    def open(self, path):
        return self.files.setdefault(path, FaultyFile(self))

    def lock(self, path):
        return MemoryFile()

    def after_cut(self, rng):
        return {path: file.survivors(rng) for path, file in self.files.items()}


def open_database(disk):
    # Küçük eşik, taşıma işlemini sık sık çalıştırır.
    return Database("veri", fs=disk, checkpoint_bytes=60_000)


def snapshot(db):
    db.check()
    tables = sorted(db.catalog.tables)
    return {name: sorted(db.execute(f"SELECT rowid, * FROM {name}"), key=repr) for name in tables}


def workload(seed):
    rng = random.Random(seed)
    yield ["CREATE TABLE hesap (id INTEGER PRIMARY KEY, ad TEXT UNIQUE, bakiye INTEGER, notu TEXT)"]
    yield ["CREATE INDEX hesap_bakiye ON hesap (bakiye)"]
    for step in range(40):
        batch = []
        for i in range(rng.randint(1, 6)):
            note = "x" * rng.choice([0, 5, 300, 6000])
            batch.append(f"INSERT INTO hesap VALUES (NULL, 'h{step}_{i}', {rng.randint(0, 50)}, '{note}')")
        if rng.random() < 0.5:
            batch.append(f"UPDATE hesap SET bakiye = bakiye + 1 WHERE bakiye < {rng.randint(0, 40)}")
        if rng.random() < 0.4:
            batch.append(f"DELETE FROM hesap WHERE id % {rng.randint(2, 5)} = 0")
        if step == 12:
            batch.append("CREATE TABLE kayit (metin TEXT)")
        if step > 12:
            batch.append("INSERT INTO kayit SELECT ad FROM hesap WHERE bakiye > 30")
        if step == 19:
            batch.append("DROP TABLE kayit")
            batch.append("CREATE TABLE kayit (metin TEXT)")
        yield batch


def run(disk, transactions):
    """Kesintiye kadar çalıştırır. (tamamlanan işlem sayısı, bitti mi) döndürür."""
    done = 0
    try:
        db = open_database(disk)
        for batch in transactions:
            with db.transaction():
                for sql in batch:
                    db.execute(sql)
            done += 1
        db.close()
    except PowerCut:
        return done, False
    return done, True


@pytest.fixture(scope="module")
def expected():
    """Her işlemden sonra olması gereken durum ve kesintisiz çalışmadaki disk işlemi sayısı."""
    transactions = list(workload(1))
    disk = FaultyDisk()
    db = open_database(disk)
    states = [snapshot(db)]
    for batch in transactions:
        with db.transaction():
            for sql in batch:
                db.execute(sql)
        states.append(snapshot(db))
    db.close()
    return transactions, states, disk.operations


@pytest.mark.parametrize("shard", range(SHARDS))
def test_her_yazma_noktasinda_kesinti(expected, shard):
    transactions, states, operations = expected
    assert operations > 200
    for fail_at in range(1 + shard, operations + 1, SHARDS):
        rng = random.Random(fail_at)
        disk = FaultyDisk(fail_at=fail_at)
        done, finished = run(disk, transactions)
        assert not finished
        contents = disk.after_cut(rng)

        # Kurtarma sırasında bir kez daha kesilebilir.
        second = FaultyDisk(contents, fail_at=rng.randint(1, 6))
        try:
            open_database(second).close()
        except PowerCut:
            pass
        contents = second.after_cut(rng)

        db = open_database(FaultyDisk(contents))
        state = snapshot(db)
        assert state in states[done : done + 2], f"{fail_at}. disk işleminde kesildi, {done} işlem tamamlanmıştı"
        db.execute("CREATE TABLE sonra (x INTEGER)")
        db.check()


def test_sahte_disk_gercekten_veri_kaybettiriyor(expected):
    """sync çağrıları yok sayılırsa testin bunu yakalaması gerekir."""
    transactions, states, operations = expected

    class ForgetfulFile(FaultyFile):
        def sync(self):
            self.disk.tick()

    class ForgetfulDisk(FaultyDisk):
        def open(self, path):
            return self.files.setdefault(path, ForgetfulFile(self))

    broken = 0
    for fail_at in range(operations // 2, operations, 5):
        disk = ForgetfulDisk(fail_at=fail_at)
        done, _ = run(disk, transactions)
        try:
            db = open_database(FaultyDisk(disk.after_cut(random.Random(fail_at))))
            broken += snapshot(db) not in states[done : done + 2]
        except Exception:
            broken += 1
    assert broken > 0
