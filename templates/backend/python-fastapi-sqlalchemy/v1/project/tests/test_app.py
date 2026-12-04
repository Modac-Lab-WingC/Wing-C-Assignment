from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy import text


def test_앱이_뜨고_DB_가_응답한다(client: TestClient) -> None:
    from app.db import SessionLocal

    assert client.get("/openapi.json").status_code == 200
    with SessionLocal() as db:
        assert db.execute(text("SELECT 1")).scalar_one() == 1
