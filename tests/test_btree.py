import random

import pytest

from defter.btree import BTree
from defter.check import PageAudit
from defter.files import Memory
from defter.pager import Pager


@pytest.fixture
def pager():
    pager = Pager(Memory(), "test")
    pager.begin()
    pager.begin_statement()
    return pager


def audit(pager, tree):
    pages = PageAudit(pager)
    pages.tree(BTree(pager, pager.header.catalog_root))
    count = pages.tree(tree)
    pages.finish()
    return count


@pytest.mark.parametrize("seed", range(12))
def test_rastgele_islemlerde_sozlukle_ayni_kalir(pager, seed):
    rng = random.Random(seed)
    tree = BTree.create(pager)
    model = {}
    longest_key = rng.choice([8, 60, 900])
    longest_value = rng.choice([20, 300, 9000])
    for step in range(3000):
        # Önce büyüsün, sonra küçülsün ki bölünme de birleşme de sınansın.
        if model and rng.random() < (0.3 if step < 1500 else 0.75):
            key = rng.choice(list(model))
            assert tree.delete(key)
            del model[key]
        else:
            key = rng.randbytes(rng.randint(1, longest_key))
            value = rng.randbytes(rng.randint(0, longest_value))
            tree.put(key, value)
            model[key] = value
        if step % 500 == 0:
            assert audit(pager, tree) == len(model)
    ordered = sorted(model.items())
    assert list(tree.scan()) == ordered
    assert list(tree.scan_back()) == ordered[::-1]
    for _ in range(100):
        low, high = sorted(rng.randbytes(rng.randint(1, 3)) for _ in range(2))
        expected = [(k, v) for k, v in ordered if low <= k < high]
        assert list(tree.scan(low, high)) == expected
        assert list(tree.scan_back(low, high)) == expected[::-1]
    for key in list(model):
        assert tree.delete(key)
    assert audit(pager, tree) == 0


def test_olmayan_anahtar(pager):
    tree = BTree.create(pager)
    tree.put(b"b", b"1")
    assert tree.get(b"a") is None
    assert not tree.delete(b"a")
    assert tree.get(b"b") == b"1"


def test_sirali_ekleme_sayfalari_dolu_birakir(pager):
    tree = BTree.create(pager)
    for i in range(20_000):
        tree.put(i.to_bytes(8, "big"), b"x" * 40)
    ideal = 20_000 * 52 / 4096
    assert pager.header.page_count < ideal * 1.05


def test_silinen_agacin_sayfalari_yeniden_kullanilir(pager):
    tree = BTree.create(pager)
    for i in range(2000):
        tree.put(i.to_bytes(8, "big"), b"x" * 5000)
    before = pager.header.page_count
    tree.drop()
    tree = BTree.create(pager)
    for i in range(2000):
        tree.put(i.to_bytes(8, "big"), b"y" * 5000)
    assert pager.header.page_count == before


def test_komut_geri_alininca_onceki_hali_kalir(pager):
    tree = BTree.create(pager)
    for i in range(500):
        tree.put(i.to_bytes(4, "big"), b"ilk")
    pager.end_statement()
    pager.begin_statement()
    for i in range(1000):
        tree.put(i.to_bytes(4, "big"), b"ikinci" * 100)
    for i in range(0, 1000, 3):
        tree.delete(i.to_bytes(4, "big"))
    pager.rollback_statement()
    assert list(tree.scan()) == [(i.to_bytes(4, "big"), b"ilk") for i in range(500)]
    assert audit(pager, tree) == 500


def test_kayit_sayisi_kestirimi(pager):
    tree = BTree.create(pager)
    assert tree.estimate() == 0
    for i in range(20_000):
        tree.put(i.to_bytes(8, "big"), b"deger")
    assert 10_000 < tree.estimate() < 40_000
