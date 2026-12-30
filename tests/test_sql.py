import pytest

import defter


@pytest.fixture
def db():
    db = defter.connect()
    db.script("""
        CREATE TABLE musteri (id INTEGER PRIMARY KEY, ad TEXT NOT NULL, sehir TEXT);
        CREATE TABLE siparis (id INTEGER PRIMARY KEY, musteri_id INTEGER, tutar REAL, tarih TEXT);
        CREATE INDEX siparis_musteri ON siparis (musteri_id, tarih);
        INSERT INTO musteri (ad, sehir) VALUES ('Ada', 'İzmir'), ('Baran', 'Ankara'), ('Cem', NULL);
        INSERT INTO siparis (musteri_id, tutar, tarih) VALUES
            (1, 10.5, '2026-01-01'), (1, 20, '2026-02-01'), (2, 5, '2026-01-15');
    """)
    return db


def plan(db, sql, parameters=()):
    return [row[0].strip() for row in db.execute("EXPLAIN " + sql, parameters)]


def test_birlestirme_ve_gruplama(db):
    result = db.execute("""
        SELECT m.ad, COUNT(s.id) AS adet, SUM(s.tutar) AS toplam
        FROM musteri m LEFT JOIN siparis s ON s.musteri_id = m.id
        GROUP BY m.id, m.ad ORDER BY toplam DESC
    """)
    assert result.columns == ["ad", "adet", "toplam"]
    assert result.rows == [("Ada", 2, 30.5), ("Baran", 1, 5.0), ("Cem", 0, None)]


def test_parametreler_sql_olarak_yorumlanmaz(db):
    name = "x'); DROP TABLE musteri; --"
    db.execute("INSERT INTO musteri (ad) VALUES (?)", [name])
    assert db.execute("SELECT ad FROM musteri WHERE ad = ?", [name]).one() == (name,)
    assert "musteri" in db.catalog.tables


@pytest.mark.parametrize(
    ("sql", "message"),
    [
        ("SELECT yok FROM musteri", "yok adında sütun yok."),
        ("SELECT * FROM yok", "yok adında tablo yok."),
        ("SELECT id FROM musteri m JOIN siparis s ON 1 = 1", "id birden çok tabloda var"),
        ("SELECT ad, COUNT(*) FROM musteri", "ad ne GROUP BY içinde ne de"),
        ("SELECT ad FROM musteri WHERE COUNT(*) > 1", "COUNT burada kullanılamaz."),
        ("SELECT * FROM musteri WHERE ad", "Metin koşul olarak kullanılamaz"),
        ("SELECT ad + 1 FROM musteri", "Metinle hesap yapılamaz"),
        ("SELECT ad FROM musteri WHERE id IN (SELECT * FROM siparis)", "Alt sorgu tek sütun döndürmeli."),
        ("SELECT DISTINCT ad FROM musteri ORDER BY id", "DISTINCT varken"),
        ("SELECT ad FROM musteri ORDER BY 2", "ORDER BY 2: sonuçta 1 sütun var."),
        ("SELECT ad FROM musteri WHERE id = ?", "1. parametre verilmedi."),
        ("SELECT FOO(1)", "FOO adında işlev yok."),
        ("INSERT INTO musteri (ad) VALUES (1, 2)", "1 sütun için 2 değer verildi."),
        ("CREATE TABLE musteri (x INTEGER)", "musteri tablosu zaten var."),
    ],
)
def test_hatalar(db, sql, message):
    with pytest.raises(defter.SqlError) as error:
        db.execute(sql)
    assert message in str(error.value)


def test_hata_yerini_gosterir(db):
    with pytest.raises(defter.SqlError) as error:
        db.execute("SELECT ad\nFROM musteri\nWHERE sehri = 'İzmir'")
    lines = str(error.value).splitlines()
    assert lines[-2].strip() == "WHERE sehri = 'İzmir'"
    assert lines[-1].index("^") == lines[-2].index("sehri")


@pytest.mark.parametrize(
    ("sql", "message"),
    [
        ("INSERT INTO musteri (id, ad) VALUES (2, 'x')", "musteri.id = 2 zaten var."),
        ("INSERT INTO musteri (ad) VALUES (NULL)", "musteri.ad boş olamaz."),
        ("INSERT INTO musteri (ad) VALUES (5)", "musteri.ad TEXT türünde, 5 yazılamaz."),
        ("UPDATE siparis SET musteri_id = 1.5", "siparis.musteri_id INTEGER türünde"),
    ],
)
def test_kisitlar(db, sql, message):
    before = db.execute("SELECT * FROM musteri").rows, db.execute("SELECT * FROM siparis").rows
    with pytest.raises(defter.ConstraintError, match=message.replace(".", r"\.")):
        db.execute(sql)
    assert before == (db.execute("SELECT * FROM musteri").rows, db.execute("SELECT * FROM siparis").rows)


def test_yarida_kalan_komut_islemin_oncekilerini_bozmaz(db):
    db.execute("BEGIN")
    db.execute("INSERT INTO musteri (ad) VALUES ('Derya')")
    with pytest.raises(defter.ConstraintError):
        db.execute("INSERT INTO musteri (id, ad) VALUES (10, 'Ece'), (11, 'Fikret'), (1, 'çakışır')")
    db.execute("COMMIT")
    assert db.execute("SELECT ad FROM musteri ORDER BY id").rows == [("Ada",), ("Baran",), ("Cem",), ("Derya",)]
    db.check()


def test_rollback_tabloyu_da_geri_alir(db):
    db.execute("BEGIN")
    db.execute("DROP TABLE siparis")
    db.execute("CREATE TABLE siparis (x TEXT)")
    db.execute("INSERT INTO siparis VALUES ('a')")
    db.execute("ROLLBACK")
    assert db.execute("SELECT COUNT(*) FROM siparis WHERE tutar > 0").one() == (3,)
    db.check()


def test_transaction_blogu(db):
    with pytest.raises(ZeroDivisionError), db.transaction():
        db.execute("DELETE FROM musteri")
        raise ZeroDivisionError
    assert db.execute("SELECT COUNT(*) FROM musteri").one() == (3,)


def test_birincil_anahtar_topluca_kaydirilabilir(db):
    assert db.execute("UPDATE musteri SET id = id + 1").changed == 3
    assert db.execute("SELECT id FROM musteri").rows == [(2,), (3,), (4,)]
    db.check()


def test_tekil_indeks_nulla_izin_verir(db):
    db.execute("CREATE UNIQUE INDEX m_sehir ON musteri (sehir)")
    db.execute("INSERT INTO musteri (ad, sehir) VALUES ('Derya', NULL)")
    with pytest.raises(defter.ConstraintError, match="musteri.sehir = 'Ankara' zaten var"):
        db.execute("INSERT INTO musteri (ad, sehir) VALUES ('Ece', 'Ankara')")


def test_var_olan_tekrar_yuzunden_tekil_indeks_kurulamaz(db):
    with pytest.raises(defter.ConstraintError):
        db.execute("CREATE UNIQUE INDEX tek ON siparis (musteri_id)")
    assert "tek" not in db.catalog.indexes
    db.check()


def test_yuvarlama(db):
    row = db.execute("SELECT ROUND(2.5), ROUND(-2.5), ROUND(0.25, 1), ROUND(1.15, 1), ROUND(1234.5678, 2)").one()
    assert row == (3.0, -3.0, 0.3, 1.1, 1234.57)


# Planlar


def test_birincil_anahtarla_arama(db):
    assert plan(db, "SELECT * FROM musteri WHERE id = ?", [2]) == ["ARA musteri: birincil anahtar (id = ?), süz id = ?"]


def test_birlestirme_sirasini_planlayici_secer(db):
    """Yazılış sırasına bakılmaz, az satır veren tablodan başlanır."""
    for joined in ("musteri m JOIN siparis s", "siparis s JOIN musteri m"):
        lines = plan(db, f"SELECT * FROM {joined} ON s.musteri_id = m.id WHERE m.id = 1")
        assert lines[0].startswith("ARA musteri m: birincil anahtar")
        assert lines[1].startswith("ARA siparis s: indeks siparis_musteri (s.musteri_id = m.id)")


def test_suzulen_tablodan_baslanir(db):
    lines = plan(db, "SELECT * FROM siparis s JOIN musteri m ON s.musteri_id = m.id WHERE m.sehir = 'İzmir'")
    assert lines[0].startswith("TARA musteri m")
    assert lines[1].startswith("ARA siparis s: indeks siparis_musteri")


def test_az_satir_veren_uctan_baslanir(db):
    db.execute("CREATE TABLE olay (kod INTEGER, ad TEXT)")
    db.executemany("INSERT INTO olay VALUES (?, 'x')", [(i % 7,) for i in range(3000)])
    db.execute("CREATE INDEX olay_kod ON olay (kod)")
    lines = plan(db, "SELECT * FROM olay o JOIN musteri m ON o.kod = m.id WHERE m.id < 3")
    assert lines[0].startswith("ARA musteri m: birincil anahtar aralığı (m.id < 3)")
    assert lines[1].startswith("ARA olay o: indeks olay_kod")


def test_cok_tablolu_birlestirme(db):
    names = [f"m{i}" for i in range(8)]
    joined = " ".join(f"JOIN musteri {name} ON {name}.id = {names[i]}.id" for i, name in enumerate(names[1:]))
    sql = f"SELECT m0.ad, m7.ad FROM musteri m0 {joined} WHERE m7.ad = 'Cem'"
    assert plan(db, sql)[0].startswith("TARA musteri m7")
    assert db.execute(sql).rows == [("Cem", "Cem")]


def test_indeks_sirasi_siralamayi_gereksiz_kilar(db):
    lines = plan(db, "SELECT * FROM siparis WHERE musteri_id = 1 ORDER BY tarih DESC LIMIT 5")
    assert not any(line.startswith("SIRALA") for line in lines)
    assert "tersten" in lines[-1]


def test_indeks_yoksa_karma_tablo_kurulur(db):
    lines = plan(db, "SELECT * FROM musteri m JOIN siparis s ON s.tarih = m.sehir")
    assert any("karma tablo" in line for line in lines)


def test_bagimsiz_alt_sorgu_bir_kez_calisir(db):
    assert "ALT SORGU, bir kez çalışır" in plan(
        db, "SELECT ad FROM musteri WHERE id IN (SELECT musteri_id FROM siparis)"
    )
    assert "ALT SORGU, her satırda çalışır" in plan(
        db, "SELECT ad FROM musteri m WHERE EXISTS (SELECT 1 FROM siparis WHERE musteri_id = m.id)"
    )


# Dosya


def test_kapatip_acinca_veri_durur(tmp_path):
    path = tmp_path / "veri.db"
    with defter.connect(path) as db:
        db.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, metin TEXT UNIQUE DEFAULT 'yok', sayi REAL NOT NULL)")
        db.executemany("INSERT INTO t (metin, sayi) VALUES (?, ?)", [(f"satır {i}", i / 2) for i in range(2000)])
    with defter.connect(path) as db:
        assert db.check() == 2000
        assert db.execute("SELECT id, sayi FROM t WHERE metin = 'satır 1234'").rows == [(1235, 617.0)]
        with pytest.raises(defter.ConstraintError):
            db.execute("INSERT INTO t (metin, sayi) VALUES ('satır 5', 1)")
        db.execute("INSERT INTO t (sayi) VALUES (1)")
        assert db.execute("SELECT metin FROM t WHERE id = 2001").one() == ("yok",)


def test_ikinci_baglanti_kilitlenir(tmp_path):
    path = tmp_path / "veri.db"
    with defter.connect(path), pytest.raises(defter.LockedError):
        defter.connect(path)
    defter.connect(path).close()


def test_baska_dosya_acilmaz(tmp_path):
    path = tmp_path / "not.txt"
    path.write_bytes(b"bu bir veritabani degil" * 400)
    with pytest.raises(defter.CorruptError):
        defter.connect(path)
    assert path.read_bytes() == b"bu bir veritabani degil" * 400


def test_bozulan_sayfa_fark_edilir(tmp_path):
    path = tmp_path / "veri.db"
    with defter.connect(path) as db:
        db.execute("CREATE TABLE t (metin TEXT)")
        db.executemany("INSERT INTO t VALUES (?)", [("deneme" * 20,) for _ in range(500)])
    data = bytearray(path.read_bytes())
    data[5 * 4096 + 2000] ^= 1
    path.write_bytes(data)
    with defter.connect(path) as db, pytest.raises(defter.CorruptError):
        db.check()
