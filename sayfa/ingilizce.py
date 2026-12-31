"""Sayfada gösterilen motor hatalarının İngilizcesi. Komut satırı ve kütüphane Türkçe kalır.

Anahtar motordaki yazıdır, ``{}`` yerleri değişen parçalardır. Parçalar da sözlükten geçer.
"""

import re

ENGLISH = {
    "İndekslenen değer çok uzun: {} bayt, sınır {}.": "Indexed value is too long: {} bytes, the limit is {}.",
    "{}. sayfa ağaç düğümü değil.": "Page {} is not a tree node.",
    "Komşu düğümler aynı seviyede değil.": "Sibling nodes are not at the same level.",
    "Taşma zinciri eksik.": "The overflow chain is incomplete.",
    "{}. sayfa taşma sayfası değil.": "Page {} is not an overflow page.",
    "{} köklü ağacın yaprakları farklı derinlikte.": "The tree rooted at {} has leaves at different depths.",
    "Sahipsiz sayfalar: {}": "Orphaned pages: {}",
    "{}. sayfa iki yerden gösteriliyor.": "Page {} is referenced twice.",
    "{}. sayfanın boyutu tutmuyor.": "Page {} has the wrong size.",
    "{}. sayfanın anahtarları sıralı değil.": "Keys on page {} are out of order.",
    "{}. sayfa üst düğümün sınırları dışında.": "Page {} is outside its parent's bounds.",
    "{}. sayfa boş listede ama boş değil.": "Page {} is on the free list but is not free.",
    "Satır okunamadı.": "A row could not be read.",
    "execute tek komut alır, birden çoğu için script kullan.": "execute takes one statement; use script for more.",
    "{} tablosu zaten var.": "Table {} already exists.",
    "Tek PRIMARY KEY olabilir.": "Only one PRIMARY KEY is allowed.",
    "{} indeksi zaten var.": "Index {} already exists.",
    "Aynı sütun iki kez yazılmış.": "The same column is listed twice.",
    "{} adında {} yok.": "There is no {1} named {0}.",
    "{}.{} = {} zaten var.": "{}.{} = {} already exists.",
    "{} adında tablo yok.": "There is no table named {}.",
    "{} tablosunda {} sütunu yok.": "Table {} has no column {}.",
    "Sorgu çok derin.": "The query is nested too deeply.",
    "Açık bir işlem yok.": "No transaction is open.",
    "{} sütun adı kullanılamaz ya da tekrar ediyor.": "Column name {} is reserved or repeated.",
    "PRIMARY KEY ya da UNIQUE indeksi silinemez.": "A PRIMARY KEY or UNIQUE index cannot be dropped.",
    "{} sütun için {} değer verildi.": "{1} values were given for {0} columns.",
    "{} tablosunda satır numarası kalmadı.": "Table {} has run out of row numbers.",
    "{} boş olamaz.": "{} cannot be null.",
    "{} = {} zaten var.": "{} = {} already exists.",
    "{} indeksi tabloyla uyuşmuyor.": "Index {} does not match its table.",
    "{} ne GROUP BY içinde ne de bir toplama işlevinde geçiyor.": "{} is neither in GROUP BY nor inside an aggregate function.",
    "{} birden çok tabloda var, tablo adıyla yaz.": "{} exists in more than one table; prefix it with the table name.",
    "Alt sorgu tek sütun döndürmeli.": "A subquery must return one column.",
    "{} burada kullanılamaz.": "{} cannot be used here.",
    "{} adında işlev yok.": "There is no function named {}.",
    "{} işlevine yanlış sayıda argüman verildi.": "Wrong number of arguments for {}.",
    "{}. parametre verilmedi.": "Parameter {} was not given.",
    "{} adında sütun yok.": "There is no column named {}.",
    "Veritabanı başka bir süreçte açık.": "The database is open in another process.",
    "Kapanmayan tırnak.": "Unclosed quote.",
    "Beklenmeyen karakter: {}": "Unexpected character: {}",
    "Bu bir defter dosyası değil ya da başlığı bozulmuş.": "This is not a defter file, or its header is damaged.",
    "{}. sayfa dosyada yok.": "Page {} is not in the file.",
    "Zaten açık bir işlem var.": "A transaction is already open.",
    "Boş sayfa listesi bozuk.": "The free page list is damaged.",
    "{}. sayfa bozuk, sağlaması tutmuyor.": "Page {} is damaged: the checksum does not match.",
    "{}. sayfa okunamadı.": "Page {} could not be read.",
    "{} bekleniyordu, {}.": "Expected {}, {}.",
    "sorgu bitti": "but the query ended",
    "{} bulundu": "found {}",
    "tablo adı": "a table name",
    "indeks adı": "an index name",
    "sütun adı": "a column name",
    "ad": "a name",
    "SQL komutu": "an SQL statement",
    "INTEGER, REAL ya da TEXT": "INTEGER, REAL or TEXT",
    "tablo": "table",
    "indeks": "index",
    "İfade çok derin.": "The expression is nested too deeply.",
    "EXPLAIN yalnızca SELECT, UPDATE ve DELETE ile kullanılır.": "EXPLAIN works only with SELECT, UPDATE and DELETE.",
    "{} tam sayı olmalı.": "{} must be an integer.",
    "{} adı iki kez geçiyor.": "The name {} appears twice.",
    "HAVING için GROUP BY ya da toplama işlevi gerekir.": "HAVING needs GROUP BY or an aggregate function.",
    "* için FROM gerekir.": "* needs FROM.",
    "GROUP BY içinde toplama işlevi olmaz.": "Aggregate functions are not allowed in GROUP BY.",
    "{} {}: sonuçta {} sütun var.": "{} {}: the result has {} columns.",
    "DISTINCT varken yalnızca seçilen sütunlara göre sıralanabilir.": "With DISTINCT you can only order by selected columns.",
    "{} tek argüman alır.": "{} takes one argument.",
    "LEFT JOIN koşulunda alt sorgu desteklenmiyor.": "Subqueries are not supported in a LEFT JOIN condition.",
    "{} indeksinin tablosu yok.": "Index {} has no table.",
    "Bu tür saklanamaz: {}": "This type cannot be stored: {}",
    "{} {} türünde, {} yazılamaz.": "{} is {}; {} cannot be stored in it.",
    "Tam sayı 64 bite sığmıyor: {}": "Integer does not fit in 64 bits: {}",
    "Metin koşul olarak kullanılamaz: {}": "Text cannot be used as a condition: {}",
    "Metinle hesap yapılamaz: {}": "Cannot do arithmetic with text: {}",
    "ESCAPE tek karakter olmalı.": "ESCAPE must be a single character.",
    "SUM 64 bitlik tam sayıya sığmıyor.": "SUM does not fit in a 64-bit integer.",
    "Dosyada başlık satırı ve en az bir satır olmalı.": "The file needs a header row and at least one data row.",
    "Bu bir SQLite dosyası, defter kendi biçimini kullanır. SQL dökümünü alıp onu açabilirsin.": "This is an SQLite file; defter uses its own format. Export it as SQL and open that.",
}


# Yalnızca bu parçalar motorun kendi sözleridir. Ötekiler kullanıcının adları, "ad" adlı sütun çevrilmesin.
_WORDS = {"{} bekleniyordu, {}.": (0, 1), "{} adında {} yok.": (1,)}


def _pattern(template: str) -> re.Pattern:
    return re.compile("(.+?)".join(map(re.escape, template.split("{}"))), re.DOTALL)


# Sabit yazısı çok olan önce denenir, yoksa "{} = {} zaten var." daha özel olanı yutar.
_TEMPLATES = sorted(
    ((_pattern(tr), tr, en) for tr, en in ENGLISH.items() if "{}" in tr),
    key=lambda item: len(item[1].replace("{}", "")),
    reverse=True,
)


def translate(text: str) -> str:
    """Tanınmayan yazı olduğu gibi döner."""
    if text in ENGLISH:
        return ENGLISH[text]
    for pattern, template, english in _TEMPLATES:
        found = pattern.fullmatch(text)
        if found:
            parts = [
                translate(part) if n in _WORDS.get(template, ()) else part for n, part in enumerate(found.groups())
            ]
            # "{1} ... {0}" sırayı değiştirir, düz "{}" sırayla dolar.
            return english.format(*parts)
    return text
