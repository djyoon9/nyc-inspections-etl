# NYC restaurant inspection ETL pipeline
FROM python:3.12-slim

# uv installs the exact package versions pinned in uv.lock
RUN pip install --no-cache-dir uv==0.13.13

WORKDIR /app

# Put the project's virtual environment first on PATH so `python` and
# `pytest` use the installed dependencies.
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

# Install dependencies first so Docker can cache this layer
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-install-project

# Copy the pipeline code, tests and the fixed sample data
COPY inspections_etl/ inspections_etl/
COPY tests/ tests/
COPY data/ data/
COPY expected_output/ expected_output/

# /app/output should be mounted from the host so results persist
RUN mkdir -p /app/output

# Default command: run the full pipeline on the sample data
CMD ["python", "-m", "inspections_etl", "--input", "data/sample_inspections.csv", "--output-dir", "output"]
