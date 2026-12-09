"""Shared constants for the NYC restaurant inspection ETL pipeline."""

# Columns the pipeline needs from the source. Extra columns are ignored.
REQUIRED_COLUMNS = [
    "camis",
    "dba",
    "boro",
    "building",
    "street",
    "zipcode",
    "cuisine_description",
    "inspection_date",
    "violation_code",
    "critical_flag",
    "score",
    "grade",
    "grade_date",
    "inspection_type",
]

# The five boroughs. The raw data uses "0" when the borough is unknown.
VALID_BOROUGHS = {"Bronx", "Brooklyn", "Manhattan", "Queens", "Staten Island"}

# Letter grades posted on restaurant windows. Z, N and P mean "pending" or
# "not yet graded", so they are not treated as a final grade.
OFFICIAL_GRADES = ("A", "B", "C")

# DOHMH uses 1900-01-01 for restaurants that have not been inspected yet.
PLACEHOLDER_DATE = "1900-01-01"

# Output file names written to the output directory.
RESTAURANT_GRADES_FILE = "restaurant_grades.csv"
BOROUGH_SUMMARY_FILE = "borough_summary.csv"
REJECTED_ROWS_FILE = "rejected_rows.csv"
METRICS_FILE = "run_metrics.json"
