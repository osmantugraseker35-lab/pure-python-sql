import io
import subprocess
import sys

import pytest

import defter
from defter.shell import Shell, interactive, is_complete, main

SCHEMA = """\
CREATE TABLE kitap (
  id INTEGER PRIMARY KEY,
  ad TEXT UNIQUE NOT NULL,
  "order" REAL DEFAULT 1.5
);
CREATE INDEX kitap_sira ON kitap ("order", ad);
"""


@pytest.fixture
def session():
    out = io.StringIO()
    shell = Shell(defter.connect(), out.write, lang="tr")

    def run(text):
        out.seek(0)
        out.truncate()
        shell.run(text)
        return out.getvalue()

    return run


def test_tablo_bicimi(session):
    session(SCHEMA)
    session("INSERT INTO kitap (ad, \"order\") VALUES ('Tutunamayanlar', 10), ('İnce Memed', NULL)")
    assert session('SELECT id, ad, "order" AS sira FROM kitap ORDER BY id;').splitlines() == [
        "id  ad              sira",
        "--  --------------  ----",
        " 1  Tutunamayanlar  10.0",
        " 2  İnce Memed      NULL",
    ]


def test_sema_geri_calistirilabilir(session):
    session(SCHEMA)
    assert session(".sema") == SCHEMA
    copy = defter.connect()
    copy.script(session(".sema"))
    assert list(copy.catalog.indexes) == ["kitap_ad_tekil", "kitap_sira"]


def test_kabuk_komutlari(session):
    session("CREATE TABLE t (x INTEGER)")
    session("INSERT INTO t VALUES (1), (2)")
    assert session(".tablolar") == "t: 2 satır\n"
    assert session(".agac t").startswith("kök: yaprak, 1 sayfa, 2 anahtar")
    assert session(".kontrol") == "Sorun yok, 2 satır denetlendi.\n"
    with pytest.raises(defter.DefterError, match="diye bir komut yok"):
        session(".yok")


@pytest.mark.parametrize(
    ("text", "complete"),
    [
        ("SELECT 1;", True),
        ("SELECT 1", False),
        ("SELECT ';", False),
        ("SELECT ';'", False),
        ("SELECT 1; -- açıklama", True),
        ("SELECT #", True),
        (".tablolar", True),
    ],
)
def test_komutun_bittigi_anlasilir(text, complete):
    assert is_complete(text) is complete


def test_etkilesimli_kabuk_hatadan_sonra_surer(capsys):
    lines = iter(["SELEC 1;", "", "SELECT 'a", "b' AS metin;", ".cikis"])
    prompts = []

    def read(prompt):
        prompts.append(prompt.strip())
        return next(lines)

    interactive(Shell(defter.connect(), sys.stdout.write), read)
    output = capsys.readouterr().out
    assert "SELEC" in output
    assert "a⏎b" in output
    assert prompts == ["defter>", "defter>", "defter>", "...>", "defter>"]


def test_komut_satiri(tmp_path, capsys):
    path = str(tmp_path / "v.db")
    assert main([path, "-c", "CREATE TABLE t (x TEXT); INSERT INTO t VALUES ('ş')"]) == 0
    assert main([path, "--lang", "tr", "-c", "SELECT * FROM yok"]) == 1
    assert "yok adında tablo yok." in capsys.readouterr().err
    piped = subprocess.run(
        [sys.executable, "-m", "defter", path], input=b"SELECT x FROM t;", capture_output=True, check=True
    )
    assert piped.stdout.decode().split() == ["x", "-", "ş"]


def test_dil(tmp_path, capsys):
    path = str(tmp_path / "v.db")
    assert main([path, "-c", "CREATE TABLE t (x INTEGER); INSERT INTO t VALUES (1)"]) == 0
    assert main([path, "-c", ".tablolar"]) == 0
    assert capsys.readouterr().out.splitlines() == ["t: 1 row"]
    assert main([path, "-c", ".kontrol", "--lang=tr"]) == 0
    assert capsys.readouterr().out.splitlines() == ["Sorun yok, 1 satır denetlendi."]
    assert main([path, "-c", "SELECT * FROM yok"]) == 1
    assert capsys.readouterr().err.splitlines()[:2] == ["There is no table named yok.", "  SELECT * FROM yok"]
    assert main([path, "-c", ".yok", "--dil", "tr"]) == 1
    assert "diye bir komut yok" in capsys.readouterr().err
    for lang, word in (("en", "statement"), ("tr", "çalıştırıp")):
        with pytest.raises(SystemExit):
            main(["--help", "--lang", lang])
        assert word in capsys.readouterr().out
