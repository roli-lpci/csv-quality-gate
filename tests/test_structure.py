import json
import re
from pathlib import Path

import pytest

from csv_quality_gate.cli import main
from csv_quality_gate.structure import EXAMPLES

ROOT = Path(__file__).resolve().parents[1]


def test_structure_preserves_company_profile_and_accepts_other_tables(tmp_path, capsys):
    path = tmp_path / "data.csv"
    path.write_bytes(b'\xef\xbb\xbfid,city\r\n\r\n1,"Portland, OR"\r\n2,\r\n')
    assert main(["check", str(path)]) == 2
    assert "missing required column: company" in capsys.readouterr().out
    assert main(["structure", str(path), "--json"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "pass"
    assert result["profile"] == "structure"
    assert result["rows"] == 2


@pytest.mark.parametrize("limit", [0, 1, 5])
def test_widths_and_physical_lines(tmp_path, capsys, limit):
    path = tmp_path / "cities.csv"
    path.write_text('a,b\n"line\nbreak",,\n1\n\n2,3,4\n', encoding="utf-8")
    assert main(["structure", "--max-examples", str(limit), str(path), "--json"]) == 2
    result = json.loads(capsys.readouterr().out)
    assert result["rows"] == 3
    wide, short = result["issues"]
    assert wide["evidence"] == {"column": "*", "total": 2, "rows": [3, 6][:limit]}
    assert short["evidence"] == {"column": "*", "total": 1, "rows": [4][:limit]}


@pytest.mark.parametrize(
    "bad", [b"", b"city\n", b" city,city\nx,y", b",b\nx,y", b"city\n\xff", b'city\n"broken']
)
def test_rejects_invalid_tables(tmp_path, bad, capsys):
    path = tmp_path / "file.csv"
    path.write_bytes(bad)
    assert main(["structure", str(path)]) == 2
    assert "broken" not in capsys.readouterr().out


def test_share_contains_no_user_content_and_examples_replay(tmp_path, capsys):
    secret = "sensitive-fixture"
    path = tmp_path / f"{secret}.csv"
    path.write_text(f"id,{secret}\n1,{secret},3\n2\n", encoding="utf-8")
    missing = tmp_path / "missing.csv"
    assert main(["structure", str(path), "--review", str(missing)]) == 2
    out = capsys.readouterr().out
    assert secret not in out and str(tmp_path) not in out and "missing.csv" not in out
    assert "Files checked 2" in out and "Failed 2" in out and "line(s)" not in out
    commands = re.findall(r"^uvx (\S+) structure --example (\w+)$", out, re.MULTILINE)
    version = re.search(r'^version = "(.+)"', (ROOT / "pyproject.toml").read_text(), re.M)[1]
    assert commands == [(f"csv-quality-gate=={version}", x) for x in ("wide", "short", "valid")]
    for _, name in commands:
        assert main(["structure", "--example", name]) == (0 if name == "valid" else 2)


@pytest.mark.parametrize("name", EXAMPLES)
def test_each_synthetic_example(name, capsys):
    assert main(["structure", "--example", name, "--json"]) == (0 if name == "valid" else 2)
    result = json.loads(capsys.readouterr().out)
    assert result["path"] == f"example/{name}.csv"


def test_batch_continues_after_read_error_and_dash_path(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    Path("--review.csv").write_bytes(b"a,b\n1,2\n")
    assert main(["structure", "--json", "--", ".", "--review.csv"]) == 2
    assert [r["status"] for r in json.loads(capsys.readouterr().out)] == ["fail", "pass"]


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["--json", "--review", "a.csv"],
        ["--example", "wide", "a.csv"],
        ["--max-examples", "-1", "a"],
    ],
)
def test_bad_arguments(args):
    with pytest.raises(SystemExit) as exc:
        main(["structure", *args])
    assert exc.value.code == 2
