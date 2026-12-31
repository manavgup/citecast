"""What the documents page does, with nothing but the public API."""

from typing import Any
from urllib.parse import quote

from fastapi.testclient import TestClient
from sqlalchemy import Engine

from api.tests.listening import drain


class Desk:
    def __init__(self, http: TestClient, engine: Engine) -> None:
        self.http, self.engine = http, engine
        self.id = http.get("/collections").json()["collections"][0]["id"]

    def add(self, name: str, data: bytes) -> Any:
        address = f"/collections/{self.id}/documents"
        return self.http.post(address, content=data, headers={"X-File-Name": quote(name)})

    def read(self) -> list[dict[str, Any]]:
        drain(self.engine, "background")
        return self.documents()

    def documents(self) -> list[dict[str, Any]]:
        return self.http.get(f"/collections/{self.id}").json()["documents"]

    def find(self, words: str) -> list[str]:
        answer = self.http.post(f"/collections/{self.id}/search", json={"text": words})
        assert answer.status_code == 200, answer.text
        return [passage["text"] for passage in answer.json()["passages"]]
