"""Transform stage: clean, validate, and reshape raw inspection rows.

The raw data has one row per *violation*, so a single inspection with four
violations appears as four rows. The transform stage:

1. standardizes text (whitespace, garbled characters, capitalization,
   blanks become missing),
2. removes exact duplicate rows,
3. converts types and rejects invalid rows, recording a reason for each,
4. collapses violation rows into one row per inspection,
5. keeps each restaurant's most recent inspection with a letter grade (A/B/C),
6. summarizes grades and scores by borough.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from inspections_etl.config import OFFICIAL_GRADES, PLACEHOLDER_DATE, VALID_BOROUGHS

TEXT_COLUMNS_TO_COLLAPSE = ["dba", "building", "street", "cuisine_description", "inspection_type"]


@dataclass
class TransformResult:
    """Everything the transform stage produces."""

    restaurant_grades: pd.DataFrame
    borough_summary: pd.DataFrame
    rejected: pd.DataFrame
    counts: dict = field(default_factory=dict)


def fix_garbled_text(value):
    """Repair text that was decoded with the wrong encoding ("mojibake").

    The 2017 export contains values like ``CafÃ©/Coffee/Tea``: UTF-8 bytes
    that were read as Windows-1252. Re-encoding as Windows-1252 and decoding
    as UTF-8 restores ``Café/Coffee/Tea``. Values that are not garbled, or
    that can't be repaired, are returned unchanged.
    """
    if not isinstance(value, str) or ("Ã" not in value and "Â" not in value):
        return value
    try:
        return value.encode("cp1252").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return value


def standardize_text(df: pd.DataFrame) -> pd.DataFrame:
    """Trim whitespace, collapse repeated spaces, repair garbled characters,
    and fix capitalization.

    Blank strings become missing values (``pd.NA``) so later steps can test
    for missing data in one consistent way.
    """
    out = df.copy()
    for col in out.columns:
        out[col] = out[col].astype("string").str.strip()
    for col in TEXT_COLUMNS_TO_COLLAPSE:
        out[col] = out[col].map(fix_garbled_text, na_action="ignore").astype("string")
        out[col] = out[col].str.replace(r"\s+", " ", regex=True)
    out = out.replace("", pd.NA)
    out["boro"] = out["boro"].str.title()
    out["grade"] = out["grade"].str.upper()
    return out


def remove_duplicates(df: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    """Drop rows that are exact copies of an earlier row.

    Returns the de-duplicated frame and how many rows were removed.
    """
    deduped = df.drop_duplicates(keep="first").reset_index(drop=True)
    return deduped, len(df) - len(deduped)


def _parse_dates(values: pd.Series) -> pd.Series:
    """Parse MM/DD/YYYY or ISO (YYYY-MM-DD) dates; bad values become NaT."""
    return pd.to_datetime(values, errors="coerce", format="mixed")


def parse_and_validate(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Convert column types and split rows into valid and rejected.

    A row is rejected (with the first matching reason) when:

    * ``missing_camis``: it has no restaurant ID,
    * ``invalid_date``: the inspection date is missing or not a date,
    * ``not_yet_inspected``: the date is the 1900-01-01 placeholder,
    * ``invalid_borough``: the borough is not one of the five boroughs,
    * ``invalid_score``: the score is present but not a number, or negative.

    A *missing* score is allowed: administrative inspections have no score.

    Returns ``(valid, rejected)``. ``valid`` has typed columns;
    ``rejected`` keeps the original text plus a ``reject_reason`` column.
    """
    inspection_date = _parse_dates(df["inspection_date"])
    score = pd.to_numeric(df["score"], errors="coerce")

    reason = pd.Series(pd.NA, index=df.index, dtype="string")
    checks = [
        ("missing_camis", df["camis"].isna()),
        ("invalid_date", inspection_date.isna()),
        ("not_yet_inspected", inspection_date == pd.Timestamp(PLACEHOLDER_DATE)),
        ("invalid_borough", ~df["boro"].isin(VALID_BOROUGHS)),
        ("invalid_score", (df["score"].notna() & score.isna()) | (score < 0)),
    ]
    for name, failed in checks:
        reason = reason.mask(reason.isna() & failed.fillna(False), name)

    is_rejected = reason.notna()
    rejected = df[is_rejected].assign(reject_reason=reason[is_rejected]).reset_index(drop=True)

    valid = df[~is_rejected].copy()
    valid["inspection_date"] = inspection_date[~is_rejected]
    valid["grade_date"] = _parse_dates(valid["grade_date"])
    valid["score"] = score[~is_rejected].astype("Int64")
    return valid.reset_index(drop=True), rejected


def build_inspections(valid: pd.DataFrame) -> pd.DataFrame:
    """Collapse violation-level rows into one row per inspection.

    An inspection is identified by restaurant, date, and inspection type.
    ``num_violations`` counts rows with a violation code and
    ``num_critical`` counts rows flagged "Critical".
    """
    keys = ["camis", "inspection_date", "inspection_type"]
    work = valid.assign(
        has_violation=valid["violation_code"].notna(),
        is_critical=valid["critical_flag"].eq("Critical").fillna(False),
    )
    inspections = (
        work.groupby(keys, dropna=False, sort=True)
        .agg(
            dba=("dba", "first"),
            boro=("boro", "first"),
            cuisine_description=("cuisine_description", "first"),
            score=("score", "max"),
            grade=("grade", "first"),  # "first" skips missing values
            num_violations=("has_violation", "sum"),
            num_critical=("is_critical", "sum"),
        )
        .reset_index()
    )
    inspections["num_violations"] = inspections["num_violations"].astype(int)
    inspections["num_critical"] = inspections["num_critical"].astype(int)
    return inspections


def latest_graded_inspections(inspections: pd.DataFrame) -> pd.DataFrame:
    """Return each restaurant's most recent inspection that received an A, B or C.

    Newer inspections without a letter grade (for example an initial
    inspection awaiting re-inspection) are skipped, which matches the grade
    actually posted in the restaurant's window.
    """
    graded = inspections[inspections["grade"].isin(OFFICIAL_GRADES)]
    latest = (
        graded.sort_values(["camis", "inspection_date"])
        .groupby("camis", as_index=False)
        .tail(1)
    )
    columns = [
        "camis",
        "dba",
        "boro",
        "cuisine_description",
        "inspection_date",
        "inspection_type",
        "grade",
        "score",
        "num_violations",
        "num_critical",
    ]
    return latest[columns].sort_values("camis").reset_index(drop=True)


def summarize_by_borough(latest: pd.DataFrame) -> pd.DataFrame:
    """Summarize current grades by borough.

    Columns: restaurant count, count of each grade, percent graded A,
    average score (lower is better), and average critical violations.
    """
    summary = (
        latest.assign(
            is_a=latest["grade"].eq("A"),
            is_b=latest["grade"].eq("B"),
            is_c=latest["grade"].eq("C"),
        )
        .groupby("boro", sort=True)
        .agg(
            restaurants=("camis", "count"),
            grade_a=("is_a", "sum"),
            grade_b=("is_b", "sum"),
            grade_c=("is_c", "sum"),
            avg_score=("score", "mean"),
            avg_critical_violations=("num_critical", "mean"),
        )
        .reset_index()
    )
    summary["pct_grade_a"] = (100 * summary["grade_a"] / summary["restaurants"]).round(1)
    summary["avg_score"] = summary["avg_score"].astype(float).round(1)
    summary["avg_critical_violations"] = summary["avg_critical_violations"].astype(float).round(2)
    return summary[
        [
            "boro",
            "restaurants",
            "grade_a",
            "grade_b",
            "grade_c",
            "pct_grade_a",
            "avg_score",
            "avg_critical_violations",
        ]
    ]


def transform(raw: pd.DataFrame) -> TransformResult:
    """Run every transform step in order and collect row counts for the run metrics."""
    standardized = standardize_text(raw)
    deduped, duplicates_removed = remove_duplicates(standardized)
    valid, rejected = parse_and_validate(deduped)
    inspections = build_inspections(valid)
    latest = latest_graded_inspections(inspections)
    summary = summarize_by_borough(latest)

    counts = {
        "records_read": len(raw),
        "duplicates_removed": duplicates_removed,
        "records_rejected": len(rejected),
        "rejected_by_reason": {k: int(v) for k, v in rejected["reject_reason"].value_counts().sort_index().items()},
        "records_valid": len(valid),
        "inspections_built": len(inspections),
        "restaurants_written": len(latest),
        "boroughs_written": len(summary),
    }
    return TransformResult(latest, summary, rejected, counts)
