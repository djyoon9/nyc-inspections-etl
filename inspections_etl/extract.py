"""Extract stage: read raw inspection rows from a CSV file."""

from __future__ import annotations

import re
from pathlib import Path

import pandas as pd

from inspections_etl.config import REQUIRED_COLUMNS


def normalize_column_names(df: pd.DataFrame) -> pd.DataFrame:
    """Return a copy of ``df`` with snake_case column names.

    The NYC Open Data export uses headers like ``CUISINE DESCRIPTION``;
    the rest of the pipeline uses ``cuisine_description``.
    """
    renamed = {col: re.sub(r"[^0-9a-z]+", "_", col.strip().lower()).strip("_") for col in df.columns}
    return df.rename(columns=renamed)


def extract_csv(path: str | Path) -> pd.DataFrame:
    """Read an inspection CSV file and keep the columns the pipeline uses.

    Every value is read as text (``dtype=str``) so that IDs and ZIP codes keep
    their leading zeros and nothing is silently converted. Type conversion is
    the transform stage's job. Raises ``FileNotFoundError`` if the file is
    missing and ``ValueError`` if a required column is missing.
    """
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Input file not found: {path}")
    df = normalize_column_names(pd.read_csv(path, dtype=str, keep_default_na=False))
    missing = [col for col in REQUIRED_COLUMNS if col not in df.columns]
    if missing:
        raise ValueError(f"{path} is missing required columns: {', '.join(missing)}")
    return df[REQUIRED_COLUMNS].copy()
