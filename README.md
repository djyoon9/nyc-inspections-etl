# NYC Restaurant Inspections ETL Pipeline

A containerized ETL pipeline that turns raw NYC restaurant inspection records into
each restaurant's current letter grade and a borough-level grade summary.

The raw data has one row per *violation*. A single inspection with eight violations
shows up as eight rows, and newer inspections often have no grade yet. The pipeline
cleans and validates those rows, rebuilds one row per inspection, and keeps the grade
that is actually posted in each restaurant's window.

![Architecture diagram](assets/architecture.png)

## Data Source

- **Dataset:** [DOHMH New York City Restaurant Inspection Results](https://data.cityofnewyork.us/Health/DOHMH-New-York-City-Restaurant-Inspection-Results/43nn-pn8j)
  from the NYC Department of Health and Mental Hygiene, published on NYC Open Data.
- **Sample:** `data/sample_inspections.csv` is a subset of 172 rows copied from the main dataset. It holds the
  complete inspection history of 20 restaurants, chosen so that every data problem below appears at
  least once: exact duplicate rows, negative scores, `01/01/1900` "not yet inspected" placeholders, a
  `Missing` borough, pending grades (`Not Yet Graded`, `P`), a C grade, and garbled characters
  (`CafÃ©`). Normal restaurants from all five boroughs are included too.
- No account or API key is needed.

## Project Layout

```
.
├── Dockerfile                 # builds the image (Python 3.12 + locked dependencies)
├── pyproject.toml             # dependencies
├── uv.lock                    # exact pinned versions
├── inspections_etl/  
│   ├── config.py              # Constants: required columns, boroughs, file names
│   ├── extract.py             # Extract: read CSV 
│   ├── transform.py           # Transform: clean, validate, reshape, summarize
│   ├── load.py                # Load: write CSV and JSON files
│   ├── pipeline.py            # Runs extract -> transform -> load + metrics
│   └── __main__.py            # Enables `python -m inspections_etl`
├── data/sample_inspections.csv
├── expected_output/           # What a run on the sample produces
├── tests/
│   ├── test_pipeline.py       # Automated tests (pytest)
│   └── fixtures/              # Small hand-made input + expected results
├── output/                    # Results are located here (mounted into the container)
└── assets/architecture.png    # Diagram (source: architecture.png)
```

## How to Build, Run, and Test

Requires only [Docker](https://www.docker.com/products/docker-desktop/). Run every command from the
project folder.

**1. Build the image**

```bash
docker build -t nyc-inspections-etl .
```

**2. Run the full pipeline on the sample data** (one command)

macOS / Linux:

```bash
docker run --rm -v "$(pwd)/output:/app/output" nyc-inspections-etl
```

Windows PowerShell:

```powershell
docker run --rm -v "${PWD}/output:/app/output" nyc-inspections-etl
```

The `-v` flag mounts your local `output/` folder at `/app/output` inside the container, so the results
stay on your computer after the container exits.

**3. Run the automated tests**

```bash
docker run --rm nyc-inspections-etl pytest
```

pytest prints `PASSED` / `FAILED` for each test and exits with a non-zero status if any test fails.


## Configuration

| Setting | Where | Default | Purpose |
|---|---|---|---|
| `--input` | command line | `data/sample_inspections.csv` | CSV file to read |
| `--output-dir` | command line | `output` | folder for results |


## Output

Written to `output/` (`/app/output` in the container). A copy of a sample run is in
[`expected_output/`](expected_output/).

| File | Contents |
|---|---|
| `restaurant_grades.csv` | One row per restaurant: latest A/B/C inspection, score, violation counts |
| `borough_summary.csv` | Per borough: restaurants, grade counts, % graded A, average score, average critical violations |
| `rejected_rows.csv` | Every rejected input row with a `reject_reason` |
| `run_metrics.json` | Rows read, duplicates removed, rejected (by reason), written, elapsed time |

Expected `borough_summary.csv` for the sample:

| boro | restaurants | grade_a | grade_b | grade_c | pct_grade_a | avg_score | avg_critical_violations |
|---|---|---|---|---|---|---|---|
| Bronx | 4 | 4 | 0 | 0 | 100.0 | 9.5 | 1.25 |
| Brooklyn | 3 | 2 | 0 | 1 | 66.7 | 19.7 | 2.0 |
| Manhattan | 3 | 3 | 0 | 0 | 100.0 | 7.3 | 1.0 |
| Queens | 2 | 2 | 0 | 0 | 100.0 | 9.5 | 1.0 |
| Staten Island | 1 | 1 | 0 | 0 | 100.0 | 2.0 | 0.0 |

On the sample, the run metrics report 172 rows read, 2 duplicates removed, 6 rejected (3
`invalid_score`, 3 `not_yet_inspected`), 70 inspections built and 13 restaurants written. Seven
of the 20 restaurants have no A/B/C grade yet, so they don't appear in the output.

(Lower inspection scores are better: 0–13 points earns an A.)

## Transformations

1. **Standardize text:** trim and collapse whitespace (`EAST   13 STREET` → `EAST 13 STREET`),
   repair garbled characters (`CafÃ©/Coffee/Tea` → `Café/Coffee/Tea`, which affects about 15,700 rows
   in the 2017 export), title-case boroughs (`STATEN ISLAND` → `Staten Island`), upper-case grades,
   and turn blanks into missing values.
2. **Remove duplicates:** drop rows that are exact copies of another row.
3. **Convert types and validate:** parse dates and scores, then reject rows with a recorded reason:

   | Reason | Rule |
   |---|---|
   | `missing_camis` | no restaurant ID |
   | `invalid_date` | inspection date missing or not a date |
   | `not_yet_inspected` | date is the `1900-01-01` placeholder |
   | `invalid_borough` | not one of the five boroughs (e.g. `0`) |
   | `invalid_score` | score is not a number, or is negative (the data has `-1` and `-2`) |

   A *missing* score is allowed, because administrative inspections have no score.
4. **Violation rows → inspections:** group by restaurant, date, and inspection type, then count
   violations and critical violations.
5. **Current grade:** keep each restaurant's most recent inspection graded **A, B, or C**, skipping
   newer inspections that are still pending (no grade, `Z`, `N`, or `P`).
6. **Borough summary:** grade counts, percent graded A, average score, and average critical violations.

## Tests

`tests/test_pipeline.py` has 16 tests. Most use `tests/fixtures/test_inspections.csv`, a 15-row
hand-made file in which each row exercises one rule.

| Required case | Tests |
|---|---|
| Extraction | `test_extract_known_file_returns_all_rows_and_fields`, `test_extract_keeps_leading_zeros_in_zipcode`, `test_extract_missing_column_raises_clear_error` |
| Transformation | `test_standardize_text_...` (2 tests), `test_remove_duplicates_drops_exact_copy`, `test_build_inspections_collapses_violation_rows`, `test_latest_graded_skips_newer_ungraded_inspection` |
| Invalid / missing data | `test_invalid_rows_are_rejected_with_reasons`, `test_missing_score_is_allowed` |
| Loading | `test_load_csv_writes_expected_fields_and_values` |
| Complete pipeline | `test_complete_pipeline_on_fixture_matches_expected_files`, `test_complete_pipeline_on_sample_matches_expected_output` |

## Credits

- Data: NYC Department of Health and Mental Hygiene (DOHMH), via
  [NYC Open Data](https://opendata.cityofnewyork.us/), subject to the NYC Open Data
  [Terms of Use](https://www.nyc.gov/home/terms-of-use.page).
- Libraries: [pandas](https://pandas.pydata.org/), [pytest](https://pytest.org/),
  [uv](https://github.com/astral-sh/uv).

## License

Code is released under the [MIT License](LICENSE).
