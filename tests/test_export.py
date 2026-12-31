import csv
import io
import json

from defter.shell import main


def test_json(capsys):
    assert main(["--bicim", "json", "-c", "select 1 as x, null as x; select 'ç' as y;"]) == 0
    assert json.loads(capsys.readouterr().out) == [
        {"columns": ["x", "x"], "rows": [[1, None]]},
        {"columns": ["y"], "rows": [["ç"]]},
    ]


def test_csv(capsys):
    assert main(["--bicim", "csv", "-c", """select 'a,"b"' as x, null as y;"""]) == 0
    assert list(csv.reader(io.StringIO(capsys.readouterr().out))) == [["x", "y"], ['a,"b"', ""]]


def test_int_alias(capsys):
    query = "create table t (int int); insert into t values (7); select int from t;"
    assert main(["--bicim", "json", "-c", query]) == 0
    assert json.loads(capsys.readouterr().out)[0]["rows"] == [[7]]
