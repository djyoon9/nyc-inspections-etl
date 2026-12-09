"""Load stage: save results to CSV files and a JSON metrics file."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd


def load_csv(df: pd.DataFrame, path: str | Path) -> Path:
    """Write ``df`` to ``path`` as CSV (dates as YYYY-MM-DD), creating folders if needed."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False, date_format="%Y-%m-%d")
    return path


def load_metrics(metrics: dict, path: str | Path) -> Path:
    """Write the run metrics dictionary to ``path`` as pretty-printed JSON."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")
    return path
