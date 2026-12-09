"""Automated tests for the NYC restaurant inspection ETL pipeline.

Most tests use ``tests/fixtures/test_inspections.csv``: 15 hand-written rows
designed so every rule is exercised exactly once or twice:

* Alpha Pizza (10000001): one inspection with 2 violation rows, plus older inspections
* Beta Bagels (10000002): messy whitespace/capitalization, an exact duplicate row,
  and a newer inspection with no letter grade
* Gamma Grill (10000003): one valid row and one row with an invalid date
* Delta Deli, Epsilon Eats, No Id Cafe, Zeta Diner, Eta Tacos: one invalid row each
* Theta Thai (10000008): administrative inspection with no score (allowed)

Run them with ``pytest`` (or ``docker run --rm nyc-inspections-etl pytest``).
"""

import json
from pathlib import Path

import pandas as pd
import pytest

from inspections_etl.config import REQUIRED_COLUMNS
from inspections_etl.extract import extract_csv, normalize_column_names
from inspections_etl.load import load_csv
from inspections_etl.pipeline import main, run_pipeline
from inspections_etl.transform import (
    build_inspections,
    latest_graded_inspections,
    parse_and_validate,
    remove_duplicates,
    standardize_text,
    transform,
)

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures"
TEST_CSV = FIXTURES / "test_inspections.csv"


@pytest.fixture
def raw():
    """The 15 raw fixture rows, as returned by the extract stage."""
    return extract_csv(TEST_CSV)


@pytest.fixture
def valid(raw):
    """Fixture rows after standardizing, de-duplicating and validating."""
    deduped, _ = remove_duplicates(standardize_text(raw))
    valid_rows, _ = parse_and_validate(deduped)
    return valid_rows


def read_csv_as_text(path):
    """Read a CSV with every value as text so comparisons are exact."""
    return pd.read_csv(path, dtype=str, keep_default_na=False)


# --- 1. Extraction ---------------------------------------------------------


def test_extract_known_file_returns_all_rows_and_fields(raw):
    """test_inspections.csv has 15 data rows -> 15 records with the 14 required columns."""
    assert len(raw) == 15
    assert list(raw.columns) == REQUIRED_COLUMNS
    first = raw.iloc[0]
    assert first["camis"] == "10000001"
    assert first["dba"] == "Alpha Pizza"
    assert first["score"] == "12"  # still text: typing happens in transform


def test_extract_keeps_leading_zeros_in_zipcode(raw):
    """ZIP 01201 must stay '01201', not become the number 1201."""
    assert raw.loc[raw["camis"] == "10000002", "zipcode"].iloc[0] == "01201"


def test_extract_missing_column_raises_clear_error(tmp_path):
    """A CSV without a 'score' column -> ValueError naming the missing column."""
    bad = tmp_path / "bad.csv"
    pd.read_csv(TEST_CSV, dtype=str).drop(columns=["score"]).to_csv(bad, index=False)
    with pytest.raises(ValueError, match="score"):
        extract_csv(bad)


def test_normalize_column_names_handles_website_export_headers():
    """'CUISINE DESCRIPTION' (export header) -> 'cuisine_description' (snake_case)."""
    df = pd.DataFrame(columns=["CAMIS", "CUISINE DESCRIPTION", "INSPECTION DATE"])
    assert list(normalize_column_names(df).columns) == ["camis", "cuisine_description", "inspection_date"]


# --- 2. Transformation -----------------------------------------------------


def test_standardize_text_fixes_whitespace_and_capitalization(raw):
    """'  Beta   Bagels ', 'brooklyn ', grade 'b' -> 'Beta Bagels', 'Brooklyn', 'B'."""
    beta = standardize_text(raw).iloc[4]
    assert beta["dba"] == "Beta Bagels"
    assert beta["boro"] == "Brooklyn"
    assert beta["street"] == "FULTON STREET"
    assert beta["grade"] == "B"


def test_standardize_text_repairs_garbled_characters(raw):
    """Cuisine 'CafÃ©/Coffee/Tea' (garbled in the 2017 export) -> 'Café/Coffee/Tea'."""
    one_row = raw.iloc[[0]].copy()
    one_row["cuisine_description"] = "CafÃ©/Coffee/Tea"
    one_row["dba"] = "JOE'S CAFE"  # not garbled -> unchanged
    fixed = standardize_text(one_row).iloc[0]
    assert fixed["cuisine_description"] == "Café/Coffee/Tea"
    assert fixed["dba"] == "JOE'S CAFE"


def test_remove_duplicates_drops_exact_copy(raw):
    """Rows 5 and 6 are identical -> 1 row removed, 14 left."""
    deduped, removed = remove_duplicates(standardize_text(raw))
    assert removed == 1
    assert len(deduped) == 14


def test_parse_converts_types(valid):
    """Score '12' -> integer 12; dates become real dates, including MM/DD/YYYY."""
    alpha = valid[valid["camis"] == "10000001"].iloc[0]
    assert alpha["score"] == 12
    assert alpha["inspection_date"] == pd.Timestamp("2025-01-10")
    theta = valid[valid["camis"] == "10000008"].iloc[0]
    assert theta["inspection_date"] == pd.Timestamp("2025-07-15")  # from '07/15/2025'


def test_build_inspections_collapses_violation_rows(valid):
    """Alpha Pizza's 2025-01-10 inspection has 2 violation rows -> 1 inspection, 2 violations, 1 critical."""
    inspections = build_inspections(valid)
    alpha = inspections[
        (inspections["camis"] == "10000001") & (inspections["inspection_date"] == "2025-01-10")
    ]
    assert len(alpha) == 1
    assert alpha.iloc[0]["num_violations"] == 2
    assert alpha.iloc[0]["num_critical"] == 1
    assert alpha.iloc[0]["score"] == 12
    assert len(inspections) == 7  # Alpha 3, Beta 2, Gamma 1, Theta 1


def test_latest_graded_skips_newer_ungraded_inspection(valid):
    """Beta Bagels' newest inspection (2025-09-01) has no grade -> keep the 2025-03-05 'B'."""
    latest = latest_graded_inspections(build_inspections(valid))
    beta = latest[latest["camis"] == "10000002"].iloc[0]
    assert beta["grade"] == "B"
    assert beta["inspection_date"] == pd.Timestamp("2025-03-05")
    # Alpha Pizza: the 2025 'A' beats the older 2024 'B'
    assert latest.loc[latest["camis"] == "10000001", "grade"].iloc[0] == "A"
    # Theta Thai has no graded inspection, so it does not appear
    assert "10000008" not in set(latest["camis"])


# --- 3. Invalid or missing data -------------------------------------------


def test_invalid_rows_are_rejected_with_reasons(raw):
    """Each bad fixture row is rejected for the expected reason."""
    deduped, _ = remove_duplicates(standardize_text(raw))
    _, rejected = parse_and_validate(deduped)
    reasons = dict(zip(rejected["dba"], rejected["reject_reason"]))
    assert reasons == {
        "Gamma Grill": "invalid_date",  # 'not-a-date'
        "Delta Deli": "invalid_borough",  # boro '0'
        "Epsilon Eats": "not_yet_inspected",  # 1900-01-01 placeholder
        "No Id Cafe": "missing_camis",  # blank ID
        "Zeta Diner": "invalid_score",  # score 'abc'
        "Eta Tacos": "invalid_score",  # score -5
    }


def test_missing_score_is_allowed(valid):
    """Theta Thai's administrative inspection has no score -> kept, score is missing (not 0)."""
    theta = valid[valid["camis"] == "10000008"]
    assert len(theta) == 1
    assert pd.isna(theta.iloc[0]["score"])


# --- 4. Loading ------------------------------------------------------------


def test_load_csv_writes_expected_fields_and_values(raw, tmp_path):
    """Saved restaurant_grades.csv has the expected header and Alpha Pizza's values."""
    result = transform(raw)
    path = load_csv(result.restaurant_grades, tmp_path / "nested" / "grades.csv")
    saved = read_csv_as_text(path)
    assert list(saved.columns) == [
        "camis", "dba", "boro", "cuisine_description", "inspection_date",
        "inspection_type", "grade", "score", "num_violations", "num_critical",
    ]
    alpha = saved[saved["camis"] == "10000001"].iloc[0]
    assert alpha["inspection_date"] == "2025-01-10"  # written as YYYY-MM-DD
    assert alpha["grade"] == "A"
    assert alpha["score"] == "12"


# --- 5. Complete pipeline --------------------------------------------------


def test_complete_pipeline_on_fixture_matches_expected_files(tmp_path):
    """Extract -> transform -> load on test_inspections.csv produces the expected CSVs and counts."""
    metrics = run_pipeline(input_path=TEST_CSV, output_dir=tmp_path)

    pd.testing.assert_frame_equal(
        read_csv_as_text(tmp_path / "restaurant_grades.csv"),
        read_csv_as_text(FIXTURES / "expected_restaurant_grades.csv"),
    )
    pd.testing.assert_frame_equal(
        read_csv_as_text(tmp_path / "borough_summary.csv"),
        read_csv_as_text(FIXTURES / "expected_borough_summary.csv"),
    )
    assert metrics["records_read"] == 15
    assert metrics["duplicates_removed"] == 1
    assert metrics["records_rejected"] == 6
    assert metrics["records_valid"] == 8
    assert metrics["restaurants_written"] == 3
    saved_metrics = json.loads((tmp_path / "run_metrics.json").read_text())
    assert saved_metrics["records_rejected"] == 6


def test_complete_pipeline_on_sample_matches_expected_output(tmp_path):
    """The real 172-row sample reproduces the committed files in expected_output/."""
    run_pipeline(input_path=ROOT / "data" / "sample_inspections.csv", output_dir=tmp_path)
    for name in ["restaurant_grades.csv", "borough_summary.csv", "rejected_rows.csv"]:
        pd.testing.assert_frame_equal(
            read_csv_as_text(tmp_path / name),
            read_csv_as_text(ROOT / "expected_output" / name),
        )


def test_main_returns_error_code_for_missing_file(tmp_path):
    """Command line with a file that doesn't exist -> exit code 1, no crash."""
    assert main(["--input", str(tmp_path / "nope.csv"), "--output-dir", str(tmp_path)]) == 1
