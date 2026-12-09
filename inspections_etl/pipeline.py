"""Run the full extract -> transform -> load pipeline from the command line."""

from __future__ import annotations

import argparse
import logging
import time
from datetime import datetime, timezone
from pathlib import Path

from inspections_etl import config
from inspections_etl.extract import extract_csv
from inspections_etl.load import load_csv, load_metrics
from inspections_etl.transform import transform

log = logging.getLogger("inspections_etl")


def run_pipeline(
    input_path: str | Path = "data/sample_inspections.csv",
    output_dir: str | Path = "output",
) -> dict:
    """Extract ``input_path``, transform it, and load the results into ``output_dir``.

    Returns the run metrics, which are also saved as ``run_metrics.json``.
    """
    started = time.perf_counter()
    output_dir = Path(output_dir)

    # Extract
    raw = extract_csv(input_path)
    log.info("Extracted %d rows from %s", len(raw), input_path)

    # Transform
    result = transform(raw)
    log.info(
        "Transformed: %d duplicates removed, %d rejected, %d inspections, %d restaurants",
        result.counts["duplicates_removed"],
        result.counts["records_rejected"],
        result.counts["inspections_built"],
        result.counts["restaurants_written"],
    )

    # Load
    outputs = {
        "restaurant_grades": load_csv(result.restaurant_grades, output_dir / config.RESTAURANT_GRADES_FILE),
        "borough_summary": load_csv(result.borough_summary, output_dir / config.BOROUGH_SUMMARY_FILE),
        "rejected_rows": load_csv(result.rejected, output_dir / config.REJECTED_ROWS_FILE),
    }
    metrics = {
        "run_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": str(input_path),
        **result.counts,
        "output_files": {name: str(path) for name, path in outputs.items()},
        "elapsed_seconds": round(time.perf_counter() - started, 3),
    }
    load_metrics(metrics, output_dir / config.METRICS_FILE)
    log.info("Wrote results to %s in %.3f s", output_dir, metrics["elapsed_seconds"])
    return metrics


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse command-line options."""
    parser = argparse.ArgumentParser(description="NYC restaurant inspection ETL pipeline")
    parser.add_argument("--input", default="data/sample_inspections.csv", help="CSV file to read")
    parser.add_argument("--output-dir", default="output", help="Folder for the output files")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point. Returns a process exit code."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    args = parse_args(argv)
    try:
        run_pipeline(input_path=args.input, output_dir=args.output_dir)
    except (FileNotFoundError, ValueError) as error:
        log.error("%s", error)
        return 1
    return 0
