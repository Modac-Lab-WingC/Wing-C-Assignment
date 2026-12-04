"""테스트 공통 — 잠긴 파일.

- DB: DATABASE_URL 환경 변수가 없으면 일회용 PostgreSQL 을 띄워 넣고 끝나면 지운다 (tests/local_postgres.py — PostgreSQL 16 실행 파일 필요).
  DATABASE_URL 을 주면 그 DB 를 쓴다 — 앱이 시작할 때 그 DB 의 public 스키마를 비우고 db/schema.sql·seed.sql 을 다시 적용한다.
- `client`: 앱을 띄운 TestClient (세션 하나 동안 같은 앱·같은 DB). `app` 은 DATABASE_URL 을 넣은 뒤에 import 한다.
"""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from tests.local_postgres import LocalPostgres

_LOCAL: list[LocalPostgres] = []


def pytest_configure(config: pytest.Config) -> None:
    if os.environ.get("DATABASE_URL") or _LOCAL:
        return
    pg = LocalPostgres()
    os.environ["DATABASE_URL"] = pg.start()
    _LOCAL.append(pg)


def pytest_unconfigure(config: pytest.Config) -> None:
    while _LOCAL:
        _LOCAL.pop().stop()
        os.environ.pop("DATABASE_URL", None)


@pytest.fixture(scope="session")
def client() -> Iterator[TestClient]:
    from app.main import app

    with TestClient(app) as c:
        yield c
