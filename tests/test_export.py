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
