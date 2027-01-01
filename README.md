# Pure Python SQL

A small single-file SQL database written from scratch in Python.

**[Open in the browser](https://osmantugraseker35-lab.github.io/pure-python-sql/?lang=en)** · **[Download for Windows](https://github.com/osmantugraseker35-lab/pure-python-sql/releases/latest/download/pure-python-sql.exe)**

English · [Türkçe](#defter)

![Pure Python SQL](docs/screenshot-en.webp)

[![test](https://github.com/osmantugraseker35-lab/pure-python-sql/actions/workflows/ci.yml/badge.svg)](https://github.com/osmantugraseker35-lab/pure-python-sql/actions/workflows/ci.yml)

A small SQL database that works in a single file. It is written from scratch in Python: the file format, B+ tree, write-ahead log, SQL parser and query planner are all in this repository. It needs no other package. In Turkish the app is called defter.

In the browser demo you create tables without installing anything, load a CSV from Excel and query with SQL. There are ready buttons for those who do not know how to type commands. Your database is kept in the browser and can also be downloaded and opened as a file.

The aim is not to replace SQLite but to show in readable code what goes on inside a database. Even so, its results are tested against real SQLite and it survives power cuts.

The interface opens in English; the button next to the theme button switches to Turkish. The command line writes in English; add `--lang tr` for Turkish. The Python library raises errors in Turkish; the page and the command line translate them.

## Download

For Windows: [pure-python-sql.exe](https://github.com/osmantugraseker35-lab/pure-python-sql/releases/latest/download/pure-python-sql.exe). Download and double-click; no installation, works offline. The file is unsigned, so Windows warns on first run: choose "More info", then "Run anyway". It needs Microsoft Edge WebView2, which Windows 11 includes. It checks GitHub for a new version at startup and updates itself.

If you still have `defter.exe`, download `pure-python-sql.exe` once by hand; the old file cannot update itself. Your saved work stays.

## VS Code and Visual Studio

Open a .sql file. Each run creates an empty database. Results are written to the terminal. Needs Node.js 24+ and Python 3.12+.

- **VS Code**: [download the VSIX package](https://github.com/osmantugraseker35-lab/editor-tools/releases/latest/download/Editor-Araclari.vsix). Install it with **Install from VSIX** in the Extensions menu. Right-click in the file and choose **Defter: SQL dosyasını bellekte çalıştır** (run the SQL file in memory).
- **Visual Studio 2022 or 2026**: [download the ZIP package](https://github.com/osmantugraseker35-lab/editor-tools/releases/latest/download/VisualStudio.zip) and unpack it into a permanent folder. Add the Defter command under **Tools → External Tools** with the settings in the [setup guide](https://github.com/osmantugraseker35-lab/editor-tools#readme) (in Turkish). Save the file and run it with **Tools → Defter**.

## Installation

Needs Python 3.11 or newer.

```
pip install git+https://github.com/osmantugraseker35-lab/pure-python-sql
```

## Usage

```python
import defter

with defter.connect("library.db") as db:
    db.execute("CREATE TABLE book (id INTEGER PRIMARY KEY, title TEXT NOT NULL, pages INTEGER)")
    db.executemany(
        "INSERT INTO book (title, pages) VALUES (?, ?)", [("Memed, My Hawk", 436), ("The Disconnected", 724)]
    )

    for title, pages in db.execute("SELECT title, pages FROM book WHERE pages > ?", [500]):
        print(title, pages)

    with db.transaction():  # both are rolled back on an error
        db.execute("UPDATE book SET pages = pages + 1")
        db.execute("DELETE FROM book WHERE title LIKE 'the dis%'")
```

From the command line:

```
defter library.db                       # interactive shell
defter library.db -c "SELECT * FROM book"
defter library.db < backup.sql
```

Errors point at the place. The library message is in Turkish ("there is no column named yazar"):

```
yazar adında sütun yok.
  SELECT ad FROM kitap WHERE yazar = 2;
                             ^
```

## What is there

- `SELECT`: `JOIN`, `LEFT JOIN`, `WHERE`, `GROUP BY`, `HAVING`, `DISTINCT`, `ORDER BY`, `LIMIT`/`OFFSET`
- Subqueries: `IN`, `EXISTS`, scalar; correlated ones work too
- `INSERT` (also from `SELECT`), `UPDATE`, `DELETE`, `CREATE`/`DROP TABLE` and `INDEX`
- `PRIMARY KEY`, `UNIQUE`, `NOT NULL`, `DEFAULT`, multi-column indexes
- `BEGIN`, `COMMIT`, `ROLLBACK`. Creating and dropping tables can be rolled back too
- `EXPLAIN` to see how a query will run

Types are `INTEGER`, `REAL` and `TEXT`. A value of the wrong type is rejected; text does not turn into a number on its own.

## How it works

```
SQL text ─ lexer ─ parser ─ plan ─ expr ─┐
                                         ├─ access ─ btree ─ pager ─ wal ─ file
                             engine ─────┘
```

**The file.** It is made of 4 KB pages ([pages.py](src/defter/pages.py)). Every table and every index is a B+ tree ([btree.py](src/defter/btree.py)), and so is the catalog holding the table definitions. Long values that do not fit are chained into overflow pages. Each page ends with a checksum, so a single bit flipped on disk is noticed on reading.

**Keys.** Values are encoded so that byte order equals SQL order ([codec.py](src/defter/codec.py)). So the tree does not need to know the types, and a multi-column index like `(author_id, year)` is searched with plain byte comparison.

**Transactions.** Changed pages are written to the log first and moved to the main file later ([wal.py](src/defter/wal.py)). The checksum of each log record depends on the previous one. If the machine stops in the middle of writing, the chain breaks there and the half transaction is ignored on opening.

**Planner.** It estimates the table size from the branches of the tree and picks the join order and access path by the number of rows to be read ([plan.py](src/defter/plan.py)). With 200 authors (`yazar`) and 4000 books (`kitap`):

```
EXPLAIN SELECT y.ad, COUNT(*) AS kitap, MAX(k.sayfa) AS en_uzun
FROM kitap k JOIN yazar y ON y.id = k.yazar_id
WHERE y.dogum < 1940 AND k.yil >= 1960
GROUP BY y.id, y.ad HAVING COUNT(*) > 1 ORDER BY en_uzun DESC LIMIT 3;

SINIRLA ilk 3
  SIRALA MAX(k.sayfa) DESC
    SÜZ COUNT(*) > 1
      GRUPLA y.id, y.ad
        TARA yazar y: tüm tablo, süz y.dogum < 1940
        ARA kitap k: indeks kitap_yazar (y.id = k.yazar_id AND k.yil >= 1960), süz k.yil >= 1960 AND y.id = k.yazar_id
```

Although `kitap` is written first in the query, it starts from the filtered `yazar` and finds the books through the index.

## Correctness

Most of the tests are not hand-written examples:

- **Comparison with SQLite.** Random schemas, data and queries are generated and given to both; the results must be equal. Each run tries 7,200 queries and 6,000 modifying statements ([test_sqlite_karsilastirma.py](tests/test_sqlite_karsilastirma.py)).
- **Power cuts.** A fake disk is cut at every write point in turn. A random part of the writes not yet `fsync`ed is lost, some are left half done at 512 bytes, and it is cut once more during recovery. Every time the file must be either before or after the last transaction ([test_cokme.py](tests/test_cokme.py)).
- **Integrity check.** The `.check` command and the tests verify that every page is referenced from exactly one place, that the trees are ordered and balanced, and that the indexes agree with the table ([check.py](src/defter/check.py)).

Writing these tests turned up three real bugs: pages had no checksum, `ROUND(1.15, 1)` rounded the wrong way, and sequential inserts left the leaves half empty.

It departs from SQLite on purpose in two places. `UPDATE t SET id = id + 1` is not a conflict, because uniqueness is checked when the statement ends. A subquery inside `UPDATE` sees the table as it was before the statement, not half updated.

## Speed

50,000 rows, i5-11400F, Windows 11, Python 3.12. Operations per second, median of three runs:

| | this database | SQLite |
|---|---:|---:|
| Insert in one transaction (rows) | 26,219 | 736,129 |
| Primary key lookup (queries) | 13,852 | 220,572 |
| Index lookup, 50 rows (queries) | 3,082 | 24,935 |
| Full scan (rows) | 375,760 | 25,754,610 |
| Grouping (rows) | 343,533 | 4,147,072 |
| One transaction per row, with fsync (transactions) | 512 | 572 |

SQLite, written in C, is 8 to 69 times faster. When every row is written to disk in its own transaction the gap closes, because the disk decides the time. `uv run python olcum.py` repeats the measurement.

## Limits

- One connection at a time. A second one gets `LockedError`.
- An indexed value is at most 900 bytes.
- `LIKE` treats upper and lower case as equal only in ASCII; `İ` and `i` differ.
- Pages changed by a transaction stay in memory until it ends.
- No `ALTER TABLE`, `UNION`, window functions, views, triggers or foreign keys.
- The planner knows nothing about the distribution of columns; it looks only at table size and the kind of condition.

## Development

```
uv sync
uv run pytest -n auto
uv run ruff check . && uv run mypy
```

License: [MIT](LICENSE)

## Exporting SQL results

`defter school.db --format csv -c "SELECT * FROM lesson;" > lesson.csv` produces CSV with a header. NULL becomes an empty cell. Several queries write consecutive tables with headers. `--format json` gives an array with `columns` and `rows` for each result. Columns with the same name and NULL are preserved. These options are for `-c` and piped SQL. Dot commands write text and work in piped input too: `.help`, `.tables`, `.schema`, `.tree`, `.check`, `.read`, `.quit`. The Turkish names (`--bicim`, `.tablolar` and the rest) still work. Messages are in English; `--lang tr` switches to Turkish.

## Disclaimer

Software and documents may contain errors. Verify results and back up your data before important operations. To the extent permitted by applicable law, I accept no liability for wrong calculations, incomplete or incorrect results, data loss, user mistakes or other damage that may arise from using this material.

---

# defter

Python'la sıfırdan yazılmış, tek dosyada çalışan küçük bir SQL veritabanı.

**[Tarayıcıda aç](https://osmantugraseker35-lab.github.io/pure-python-sql/?lang=tr)** · **[Windows için indir](https://github.com/osmantugraseker35-lab/pure-python-sql/releases/latest/download/pure-python-sql.exe)**

[English](#pure-python-sql) · Türkçe

![Pure Python SQL, Türkçe arayüz](docs/screenshot-tr.webp)

[![test](https://github.com/osmantugraseker35-lab/pure-python-sql/actions/workflows/ci.yml/badge.svg)](https://github.com/osmantugraseker35-lab/pure-python-sql/actions/workflows/ci.yml)

Tek dosyada çalışan küçük bir SQL veritabanı. Python'la sıfırdan yazıldı: dosya biçimi, B+ ağacı,
işlem günlüğü, SQL ayrıştırıcı ve sorgu planlayıcı bu depoda. Başka bir pakete ihtiyacı yok.

**[Tarayıcıda dene](https://osmantugraseker35-lab.github.io/pure-python-sql/)**: kurmadan tablo açar, Excel'den CSV yükler, SQL ile
sorarsın. Komut yazmayı bilmeyen için hazır düğmeler var. Veritabanın tarayıcıda saklanır, dosya olarak da inip açılır.

Amaç SQLite'ın yerini almak değil, bir veritabanının içinde ne döndüğünü okunabilir kodla göstermek.
Yine de sonuçlarının doğruluğu gerçek SQLite'a karşı sınanıyor ve elektrik kesintisine dayanıyor.

## İndir

Windows için [pure-python-sql.exe](https://github.com/osmantugraseker35-lab/pure-python-sql/releases/latest/download/pure-python-sql.exe): indirip çift tıkla, kurulum istemez, internetsiz çalışır. Dosya imzalı olmadığı için Windows ilk açılışta uyarır; "Ek bilgi", sonra "Yine de çalıştır" de. Microsoft Edge WebView2 gerekir, Windows 11'de hazır gelir. Program her açılışta yeni sürüm var mı diye GitHub'a bakar ve kendini günceller.

Eski `defter.exe` sende duruyorsa `pure-python-sql.exe` dosyasını bir kez elle indir; eskisi kendini güncelleyemez. Kayıtların durur.

## VS Code ve Visual Studio

Bir .sql dosyası aç. Her çalıştırmada boş bir veritabanı kurulur. Sonuçlar terminale yazılır. Node.js 24+ ve Python 3.12+ gerekir.

- **VS Code** için [VSIX paketini indir](https://github.com/osmantugraseker35-lab/editor-tools/releases/latest/download/Editor-Araclari.vsix). Eklentiler menüsünde **Install from VSIX** ile kur. Dosyada sağ tıkla ve **Defter: SQL dosyasını bellekte çalıştır** komutunu seç.
- **Visual Studio 2022 veya 2026** için [ZIP paketini indir](https://github.com/osmantugraseker35-lab/editor-tools/releases/latest/download/VisualStudio.zip) ve sabit bir klasöre çıkar. **Araçlar → Harici Araçlar** altında Defter komutunu [kurulum kılavuzundaki](https://github.com/osmantugraseker35-lab/editor-tools#readme) ayarlarla ekle. Dosyayı kaydedip **Araçlar → Defter** ile çalıştır.

## Kurulum

Python 3.11 ya da üstü gerekir.

```
pip install git+https://github.com/osmantugraseker35-lab/pure-python-sql
```

## Kullanım

```python
import defter

with defter.connect("kitaplik.db") as db:
    db.execute("CREATE TABLE kitap (id INTEGER PRIMARY KEY, ad TEXT NOT NULL, sayfa INTEGER)")
    db.executemany("INSERT INTO kitap (ad, sayfa) VALUES (?, ?)", [("İnce Memed", 436), ("Tutunamayanlar", 724)])

    for ad, sayfa in db.execute("SELECT ad, sayfa FROM kitap WHERE sayfa > ?", [500]):
        print(ad, sayfa)

    with db.transaction():  # hata çıkarsa ikisi de geri alınır
        db.execute("UPDATE kitap SET sayfa = sayfa + 1")
        db.execute("DELETE FROM kitap WHERE ad LIKE 'tutun%'")
```

Komut satırından:

```
defter kitaplik.db                       # etkileşimli kabuk
defter kitaplik.db -c "SELECT * FROM kitap"
defter kitaplik.db < yedek.sql
```

Hatalar yerini gösterir:

```
yazar adında sütun yok.
  SELECT ad FROM kitap WHERE yazar = 2;
                             ^
```

## Neler var

- `SELECT`: `JOIN`, `LEFT JOIN`, `WHERE`, `GROUP BY`, `HAVING`, `DISTINCT`, `ORDER BY`, `LIMIT`/`OFFSET`
- Alt sorgular: `IN`, `EXISTS`, tek değerli; dıştaki satıra bağlı olanlar da çalışır
- `INSERT` (`SELECT`'ten de), `UPDATE`, `DELETE`, `CREATE`/`DROP TABLE` ve `INDEX`
- `PRIMARY KEY`, `UNIQUE`, `NOT NULL`, `DEFAULT`, çok sütunlu indeks
- `BEGIN`, `COMMIT`, `ROLLBACK`. Tablo açıp silmek de geri alınabilir
- `EXPLAIN` ile sorgunun nasıl çalışacağını görmek

Türler `INTEGER`, `REAL` ve `TEXT`. Türü tutmayan değer kabul edilmez, metin kendiliğinden sayıya dönmez.

## Nasıl çalışıyor

```
SQL metni ─ lexer ─ parser ─ plan ─ expr ─┐
                                          ├─ access ─ btree ─ pager ─ wal ─ dosya
                              engine ─────┘
```

**Dosya.** 4 KB'lık sayfalardan oluşur ([pages.py](src/defter/pages.py)). Her tablo ve her indeks bir B+ ağacıdır
([btree.py](src/defter/btree.py)); tablo tanımlarının durduğu katalog da öyle. Sığmayan uzun değerler taşma
sayfalarına zincirlenir. Her sayfanın sonunda sağlaması vardır, diskte tek bit değişse okunurken anlaşılır.

**Anahtarlar.** Değerler, bayt sırası SQL sırasıyla aynı olacak biçimde kodlanır ([codec.py](src/defter/codec.py)).
Böylece ağaç türleri bilmek zorunda kalmaz ve `(yazar_id, yil)` gibi çok sütunlu bir indeks düz bayt
karşılaştırmasıyla aranır.

**İşlemler.** Değişen sayfalar önce günlüğe yazılır, asıl dosyaya sonra taşınır ([wal.py](src/defter/wal.py)).
Günlükteki her kaydın özeti bir öncekine bağlıdır. Makine yazmanın ortasında kapanırsa zincir orada kopar ve
yarım işlem açılışta yok sayılır.

**Planlayıcı.** Tablo büyüklüğünü ağacın dallarından kestirir, olası birleştirme sırasını ve erişim yolunu okunacak
satır sayısına göre seçer ([plan.py](src/defter/plan.py)). 200 yazar ve 4000 kitapla:

```
EXPLAIN SELECT y.ad, COUNT(*) AS kitap, MAX(k.sayfa) AS en_uzun
FROM kitap k JOIN yazar y ON y.id = k.yazar_id
WHERE y.dogum < 1940 AND k.yil >= 1960
GROUP BY y.id, y.ad HAVING COUNT(*) > 1 ORDER BY en_uzun DESC LIMIT 3;

SINIRLA ilk 3
  SIRALA MAX(k.sayfa) DESC
    SÜZ COUNT(*) > 1
      GRUPLA y.id, y.ad
        TARA yazar y: tüm tablo, süz y.dogum < 1940
        ARA kitap k: indeks kitap_yazar (y.id = k.yazar_id AND k.yil >= 1960), süz k.yil >= 1960 AND y.id = k.yazar_id
```

Sorguda `kitap` önce yazılmış olsa da süzülen `yazar`dan başlıyor, kitapları indeksle buluyor.

## Doğruluk

Testlerin çoğu elle yazılmış örnek değil:

- **SQLite ile karşılaştırma.** Rastgele şema, veri ve sorgu üretilip ikisine birden verilir, sonuçlar aynı
  olmalıdır. Her çalıştırmada 7.200 sorgu ve 6.000 değişiklik komutu denenir
  ([test_sqlite_karsilastirma.py](tests/test_sqlite_karsilastirma.py)).
- **Elektrik kesintisi.** Sahte bir disk, her yazma noktasında sırayla kesilir. `fsync` edilmemiş yazmaların rastgele
  bir kısmı kaybolur, bir kısmı 512 baytta yarım kalır, kurtarma sırasında bir kez daha kesilir. Dosya her
  seferinde son işlemin ya öncesinde ya sonrasında olmalıdır ([test_cokme.py](tests/test_cokme.py)).
- **Bütünlük denetimi.** `.kontrol` komutu ve testler, her sayfanın tam bir yerden gösterildiğine, ağaçların sıralı ve
  dengeli olduğuna, indekslerin tabloyla uyuştuğuna bakar ([check.py](src/defter/check.py)).

Bu testler yazılırken üç gerçek hata buldu: sayfalarda sağlama yoktu, `ROUND(1.15, 1)` yanlış yöne
yuvarlıyordu, sırayla eklemede yapraklar yarı boş kalıyordu.

SQLite'tan bilerek ayrıldığı iki yer var. `UPDATE t SET id = id + 1` çakışma saymaz, çünkü tekillik komut bitince
denetlenir. `UPDATE` içindeki alt sorgu da tablonun yarı güncellenmiş hâlini değil, komuttan önceki hâlini görür.

## Hız

50.000 satır, i5-11400F, Windows 11, Python 3.12. Saniyedeki işlem sayısı, üç çalıştırmanın ortancası:

| | defter | SQLite |
|---|---:|---:|
| Tek işlemde ekleme (satır) | 26.219 | 736.129 |
| Birincil anahtarla arama (sorgu) | 13.852 | 220.572 |
| İndeksle arama, 50 satır (sorgu) | 3.082 | 24.935 |
| Tam tarama (satır) | 375.760 | 25.754.610 |
| Gruplama (satır) | 343.533 | 4.147.072 |
| Satır başına bir işlem, fsync'li (işlem) | 512 | 572 |

C ile yazılmış SQLite 8 ile 69 kat arası hızlı. Her satırı ayrı işlemde diske yazınca fark kapanıyor, çünkü orada
süreyi disk belirliyor. Ölçümü `uv run python olcum.py` tekrarlar.

## Sınırlar

- Aynı anda tek bağlantı. İkincisi `LockedError` alır.
- İndekslenen değer en çok 900 bayt.
- `LIKE` büyük küçük harfi yalnızca ASCII'de eşit sayar, `İ` ile `i` ayrıdır.
- Bir işlemin değiştirdiği sayfalar bitene kadar bellekte durur.
- `ALTER TABLE`, `UNION`, pencere işlevleri, görünümler, tetikleyiciler, yabancı anahtar yok.
- Planlayıcı sütunların dağılımını bilmez, yalnızca tablo büyüklüğüne ve koşulun türüne bakar.

## Geliştirme

```
uv sync
uv run pytest -n auto
uv run ruff check . && uv run mypy
```

Lisans: [MIT](LICENSE)

## SQL sonucunu dışa aktarma

`defter okul.db --bicim csv -c "SELECT * FROM ders;" > ders.csv` başlıklı CSV üretir. NULL boş hücreye dönüşür. Birden fazla sorgu ardışık başlıklı tablolar yazar.
`--bicim json` her sonuç için `columns` ve `rows` içeren bir dizi verir. Aynı adlı sütunlar ve NULL korunur. Bu seçenekler -c ve borudan gelen SQL içindir. Nokta komutları metin yazar, borudan gelen girdide de çalışır; İngilizce adları da var (`.help`, `.tables`, `.schema`, `.tree`, `.check`, `.read`, `.quit`, `--format`). İletiler İngilizcedir, `--lang tr` Türkçe yazar.

## Sorumluluk reddi

Yazılım ve belgeler hata içerebilir. Önemli işlemlerden önce sonuçları doğrulayın ve verilerinizi yedekleyin. Hatalı hesaplama, eksik veya yanlış sonuç, veri kaybı, kullanım hatası ya da bu içeriklerin kullanımından doğabilecek diğer zararlar için yürürlükteki hukukun izin verdiği ölçüde hiçbir sorumluluk kabul etmiyorum.
