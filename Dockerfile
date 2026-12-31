# One image for the API, the workers and database changes.
FROM ghcr.io/astral-sh/uv:0.14 AS uv

FROM python:3.13-slim
COPY --from=uv /uv /bin/uv
WORKDIR /app
ENV UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1
COPY pyproject.toml uv.lock ./
# ffmpeg sets the loudness and makes the files that browsers play.
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
# The test tools are left out. The voice packages stay, because the workers speak.
RUN uv sync --locked --no-dev
COPY alembic.ini ./
COPY api api
COPY workers workers
COPY samples samples
RUN useradd --system app && install -d -o app /files
USER app
CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"]
