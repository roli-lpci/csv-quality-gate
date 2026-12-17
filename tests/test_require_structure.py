import json
from pathlib import Path

import pytest

from csv_quality_gate.cli import main
from csv_quality_gate.models import Status
from csv_quality_gate.report import to_dict
from csv_quality_gate.validator import validate_csv

FIXTURES = Path(__file__).parent / "fixtures"


def test_unquoted_comma_is_blocking_only_when_requested(tmp_path, capsys):
    path = tmp_path / "shipping.csv"
    path.write_text("company,city\nAcme,Portland, OR\n", encoding="utf-8")
    assert validate_csv(path).status is Status.PASS
    assert main(["check", str(path)]) == 0
    capsys.readouterr()
    assert main(["check", str(path), "--require-structure"]) == 2
    assert "more fields than the header" in capsys.readouterr().out


@pytest.mark.parametrize(
    "data",
    [
        b"company, company \nAcme,Beacon\n",
        b"company, \nAcme,Beacon\n",
        b"company\n",
        b'company\n"unclosed',
        b"company\n\xff",
        b'company,city\n"Acme\nGroup",Portland, OR\n\nAcme\nAcme,New York, NY\n',
    ],
)
def test_invalid_table_reports_only_structure_issues(tmp_path, capsys, data):
    path = tmp_path / "bad.csv"
    path.write_bytes(data)
    assert main(["structure", str(path), "--json", "--max-examples", "1"]) == 2
    expected = json.loads(capsys.readouterr().out)
    result = validate_csv(path, "outreach", require_structure=True, max_examples=1)
    assert to_dict(result) == {**expected, "profile": "outreach"}


@pytest.mark.parametrize(
    ("filename", "profile", "code"),
    [
        ("clean.csv", "generic", 0),
        ("multiline.csv", "generic", 1),
        ("clean.csv", "outreach", 2),
        ("missing_people.csv", "outreach", 2),
        ("junk_companies.csv", "outreach", 2),
    ],
)
def test_valid_table_preserves_profile_receipt_and_exit(capsys, filename, profile, code):
    path = FIXTURES / filename
    args = ["check", str(path), "--profile", profile, "--json", "--max-examples", "1"]
    assert main([*args, "--require-structure"]) == code
    expected = validate_csv(path, profile, max_examples=1)
    assert json.loads(capsys.readouterr().out) == to_dict(expected)


def test_batch_keeps_custom_profile_and_evidence_limit_per_file(tmp_path, capsys):
    bad = tmp_path / "shifted.csv"
    bad.write_text("email,company\ninvalid,Acme,Inc\ninvalid,Beacon,LLC\n", encoding="utf-8")
    paths = [str(bad), str(FIXTURES / "leads_fail.csv"), str(FIXTURES / "leads_pass.csv")]
    config = str(FIXTURES / "project.json")
    args = ["--config", config, "--profile", "leads", "--json", "--max-examples", "0"]
    assert main(["check", paths[0], "--require-structure", *paths[1:], *args]) == 2
    results = json.loads(capsys.readouterr().out)
    assert [r["path"] for r in results] == paths
    assert [r["status"] for r in results] == ["fail", "fail", "pass"]
    assert all(r["profile"] == "leads" and r["config"] == config for r in results)
    [width] = results[0]["issues"]
    [suspicious] = results[1]["issues"]
    assert width["evidence"] == {"column": "*", "total": 2, "rows": []}
    assert suspicious["evidence"] == {"column": "email", "total": 3, "rows": []}
