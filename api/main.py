"""The API. Only a health check exists so far."""

from fastapi import FastAPI

app = FastAPI(title="Citecast")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
