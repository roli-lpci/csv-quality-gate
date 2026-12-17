from pathlib import Path

from csv_quality_gate.models import Status
from csv_quality_gate.validator import validate_csv

FIXTURES = Path(__file__).parent / "fixtures"


def test_generic_pass():
    result = validate_csv(FIXTURES / "clean.csv")
    assert result.status is Status.PASS


def test_generic_warn_duplicate_rate():
    result = validate_csv(FIXTURES / "duplicates.csv")
    assert result.status is Status.WARN
    assert any("duplicate rate" in issue.message for issue in result.issues)


def test_outreach_fail_missing_people():
    result = validate_csv(FIXTURES / "missing_people.csv", profile_name="outreach")
    assert result.status is Status.FAIL
    assert any("empty rate for person_name" in issue.message for issue in result.issues)


def test_outreach_fail_suspicious_company_values():
    result = validate_csv(FIXTURES / "junk_companies.csv", profile_name="outreach")
    assert result.status is Status.FAIL
    assert any("suspicious company rate" in issue.message for issue in result.issues)


def test_zero_warning_threshold_means_any_occurrence_not_always(tmp_path):
    from dataclasses import replace

    from csv_quality_gate.profiles import PROFILES

    profile = replace(PROFILES["generic"], name="strict", duplicate_warning_rate=0.0)
    clean = tmp_path / "clean.csv"
    clean.write_text("company\nAcme\nBeacon\n")
    assert validate_csv(clean, profile=profile).status is Status.PASS
    dup = tmp_path / "dup.csv"
    dup.write_text("company\nAcme\nacme\nBeacon\nCarbon\nDelta\nEcho\nFoxtrot\nGolf\nHotel\nIndia\n")
    result = validate_csv(dup, profile=profile)
    assert result.status is Status.WARN
    assert result.issues[0].message == "duplicate rate 10% exceeds warning threshold 0%"


def test_invalid_utf8_is_a_fail_receipt_not_a_crash(tmp_path):
    path = tmp_path / "latin1.csv"
    path.write_bytes(b"company\nAcm\xe9\n")
    result = validate_csv(path)
    assert result.status is Status.FAIL
    assert [issue.message for issue in result.issues] == ["csv is not valid UTF-8"]
    assert result.row_count == 0


def test_padded_header_is_matched_and_read(tmp_path):
    path = tmp_path / "padded.csv"
    path.write_text("company \nAcme\nBeacon\nCarbon\nDelta\n")
    result = validate_csv(path)
    assert result.status is Status.PASS, result.issues


def test_header_only_file_reports_no_rows_without_false_missing_column(tmp_path):
    path = tmp_path / "header_only.csv"
    path.write_text("company\n")
    result = validate_csv(path)
    assert result.status is Status.FAIL
    assert [issue.message for issue in result.issues] == ["csv has no data rows"]


def test_empty_file_reports_missing_column_and_no_rows(tmp_path):
    path = tmp_path / "empty.csv"
    path.write_text("")
    result = validate_csv(path)
    assert [issue.message for issue in result.issues] == [
        "missing required column: company",
        "csv has no data rows",
    ]


def test_builtin_messages_unchanged_for_v0_2_fixtures():
    assert [i.message for i in validate_csv(FIXTURES / "duplicates.csv").issues] == [
        "duplicate rate 12% exceeds warning threshold 10%"
    ]
    assert [
        i.message
        for i in validate_csv(FIXTURES / "missing_people.csv", profile_name="outreach").issues
    ] == ["empty rate for person_name is 75%, exceeds fail threshold 70%"]
    assert [
        i.message
        for i in validate_csv(FIXTURES / "junk_companies.csv", profile_name="outreach").issues
    ] == ["suspicious company rate is 100%"]


def test_small_rates_and_inclusive_thresholds(tmp_path):
    from dataclasses import replace

    from csv_quality_gate.profiles import PROFILES

    path = tmp_path / "shipments.csv"
    path.write_text(
        "company,city\n" + "".join(f"{i},City\n" for i in range(999)) + "0,\n"
    )
    profile = replace(
        PROFILES["generic"], critical_columns=("city",), empty_warning_rate=0.0,
        duplicate_warning_rate=0.0009, duplicate_fail_rate=0.001,
        suspicious_column="company", suspicious_patterns=("^998$",),
        suspicious_warning_rate=0.0,
    )
    result = validate_csv(path, profile=profile, require_structure=True)
    assert result.status == Status.FAIL
    assert [issue.message for issue in result.issues] == [
        "empty rate for city is 0.1%, exceeds warning threshold 0%",
        "duplicate rate 0.1% meets fail threshold 0.1%",
        "suspicious company rate is 0.1%",
    ]
    just_below = replace(profile, duplicate_fail_rate=0.00101)
    result = validate_csv(path, profile=just_below)
    assert result.status == Status.WARN
    assert result.issues[1].message == "duplicate rate 0.1% exceeds warning threshold 0.09%"


def test_default_python_caller_can_still_handle_missing_paths(tmp_path):
    import pytest

    path = tmp_path / "missing.csv"
    with pytest.raises(FileNotFoundError):
        validate_csv(path)
    assert validate_csv(path, require_structure=True).status == Status.FAIL


def test_warning_does_not_round_up_to_the_fail_threshold(tmp_path):
    path = tmp_path / "near-boundary.csv"
    path.write_text("company\n" + "Acme\n" * 250 + "".join(f"{i}\n" for i in range(750)))
    result = validate_csv(path)
    assert result.status is Status.WARN
    assert result.issues[0].message == "duplicate rate 24.9% exceeds warning threshold 10%"
