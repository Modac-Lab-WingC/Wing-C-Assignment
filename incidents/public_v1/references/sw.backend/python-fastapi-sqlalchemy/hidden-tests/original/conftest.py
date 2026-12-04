"""채점 전용 fixture. 이 폴더(grading/)를 제출물 tests/ 아래에 복사해 pytest 로 실행한다.

지원자 앱은 README 의 실행 진입점 ``app.main:app`` 을, 하네스는 ``app.db.engine`` 을 쓴다.
설정(config.py·환경 변수)은 제출물 그대로다.
"""

from __future__ import annotations

import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from .grader_harness import GraderDbHarness, GraderServer  # noqa: E402
from .grader_support import GraderHttp  # noqa: E402


@pytest.fixture(scope="session")
def harness() -> Iterator[GraderDbHarness]:
    h = GraderDbHarness()
    h.install()
    yield h
    h.uninstall()


@pytest.fixture(scope="session")
def grader(harness: GraderDbHarness) -> Iterator[GraderHttp]:
    import app.db
    import app.main

    harness.bind_engine(app.db.engine)
    server = GraderServer(app.main.app, harness)
    server.start()
    http = GraderHttp(server.base_url)
    try:
        yield http
    finally:
        http.close()
        harness.wait_idle(timeout_s=5)
        server.stop()
