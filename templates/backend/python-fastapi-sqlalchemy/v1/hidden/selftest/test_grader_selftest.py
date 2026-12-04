"""하네스 자체 점검 (잠긴 하네스). 검증기가 케이스보다 먼저 돌린다 — 여기서 실패하면 결과는 HARNESS_ERR 이고 지원자·참조 구현의
판정을 내지 않는다. 과제 코드와 무관하게 템플릿 뼈대만으로 통과해야 한다.

지원자 앱(app.main)은 하네스가 띄운다 — 이 파일도 app 을 맨 위에서 import 하지 않는다 (운영 조건을 넣기 전에 import 되면 안 된다).
연결 추적·서버 예외 세기는 앱 대신 작은 확인용 앱(같은 app.db 의 Session 을 쓰는)을 같은 하네스 서버로 띄워 본다.
"""

from __future__ import annotations

import re
import threading
import time
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from fastapi import BackgroundTasks, Depends, FastAPI
from harness.grader import (
    REQUEST_TIMEOUT,
    Burst,
    HarnessError,
    count_statements,
    db,
    get,
    params,
    parse_time,
    reason,
    settle,
    statements_not_touching,
    tag,
)
from harness.grader_server import GraderServer, app_server
from sqlalchemy import text
from sqlalchemy.orm import Session

TABLE = "grader_selftest_rollback"


@pytest.fixture(autouse=True)
def _off() -> Iterator[None]:
    yield
    db.reset()


def _engine() -> Any:
    app_server()
    import app.db

    return app.db.engine


def _exec(sql: str) -> list[Any]:
    with _engine().begin() as conn:
        result = conn.execute(text(sql))
        return list(result.all()) if result.returns_rows else []


def _fresh_table() -> None:
    _exec(f"DROP TABLE IF EXISTS {TABLE}")
    _exec(f"CREATE TABLE {TABLE} (id INT PRIMARY KEY, v INT NOT NULL)")


@pytest.fixture(scope="module")
def probe() -> Iterator[GraderServer]:
    """같은 하네스 서버로 띄운 확인용 앱 — 요청 하나가 연결 1개·2개를 쓰는 경로와 응답 뒤 예외."""
    app_server()
    from app.db import SessionLocal, get_db

    probe_app = FastAPI()

    @probe_app.get("/one")
    def one(s: Session = Depends(get_db)) -> dict[str, int]:  # noqa: B008 — FastAPI 의존성 꼴
        return {"v": s.execute(text("SELECT 1")).scalar_one()}

    @probe_app.get("/two")
    def two(s: Session = Depends(get_db)) -> dict[str, int]:  # noqa: B008
        s.execute(text("SELECT 1"))  # 요청 Session 이 연결을 쥔 채로
        with SessionLocal() as other:  # 두 번째 연결
            return {"v": other.execute(text("SELECT 2")).scalar_one()}

    @probe_app.get("/slow")
    def slow() -> dict[str, bool]:
        time.sleep(0.4)
        return {"ok": True}

    def explode() -> None:
        raise RuntimeError("probe background failure")

    @probe_app.get("/after")
    def after(tasks: BackgroundTasks) -> dict[str, bool]:
        tasks.add_task(explode)
        return {"ok": True}

    server = GraderServer(probe_app)
    server.start()
    try:
        yield server
    finally:
        server.stop()


def test_reason_tag_format() -> None:
    assert reason("record_missing", "기록 1건 7") == "[reason:record_missing] 기록 1건 7"
    assert tag("pool_acquire_timeout") == "[reason:pool_acquire_timeout]"


def test_params_fallback_env_override_and_bad_value(monkeypatch: pytest.MonkeyPatch) -> None:
    assert params.int("grader_selftest_없음", 7) == 7 and not params.has("grader_selftest_없음")
    assert (
        params.int_list("grader_selftest_없음") == []
        and params.str("grader_selftest_없음", "a") == "a"
    )
    monkeypatch.setenv("GRADER_GRADER_SELFTEST_X", "1_500")
    assert (
        params.int("grader_selftest_x", 0) == 1500
        and params.float("grader_selftest_x", 0) == 1500.0
    )
    monkeypatch.setenv("GRADER_GRADER_SELFTEST_L", "3, 5")
    assert params.int_list("grader_selftest_l") == [3, 5]
    monkeypatch.setenv("GRADER_GRADER_SELFTEST_X", "많이")
    with pytest.raises(HarnessError):
        params.int("grader_selftest_x", 0)
    assert issubclass(HarnessError, RuntimeError) and HarnessError.__name__ == "HarnessError"


def test_app_server_boots_and_serves_http() -> None:
    r = get("/__grader_selftest__/없는-경로")
    assert 100 <= r.status_code < 600
    server = app_server()
    assert server.asgi.requests >= 1 and server.base_url.startswith("http://127.0.0.1:")
    assert REQUEST_TIMEOUT >= 1


def test_database_is_postgresql_16() -> None:
    version = int(_exec("SHOW server_version_num")[0][0])
    assert 160000 <= version < 170000, version


def test_operating_conditions_reach_the_app() -> None:
    """계획의 운영 조건이 앱의 풀·스레드에 들어갔다 (계획에 없는 조건은 보지 않는다)."""
    pool: Any = _engine().pool
    if params.has("pool_size"):
        assert pool.size() == params.int("pool_size", 0), db.pool_description()
        assert pool._max_overflow == 0, db.pool_description()
    if params.has("connection_timeout_ms"):
        assert abs(pool.timeout() - params.int("connection_timeout_ms", 0) / 1000) < 1e-6, (
            db.pool_description()
        )
    if params.has("server_threads"):
        get("/__grader_selftest__/스레드")
        assert app_server().asgi.request_threads == params.int("server_threads", 0)


def test_query_delay_is_added_to_every_statement() -> None:
    _exec("SELECT 1")
    db.reset_stats()
    db.query_delay_ms = 60
    t0 = time.perf_counter()
    _exec("SELECT 1")
    ms = (time.perf_counter() - t0) * 1000
    assert ms >= 50, f"지연 60ms 를 켠 SELECT 1 이 {ms:.0f}ms"
    assert db.statements_seen >= 1


def test_statement_failure_is_injected_as_a_database_error() -> None:
    from sqlalchemy.exc import DBAPIError

    db.fail_statements = re.compile(r"SELECT 2")
    with pytest.raises(DBAPIError, match="injected statement failure"):
        _exec("SELECT 2")
    assert _exec("SELECT 1")[0][0] == 1
    assert db.injected_failures >= 1


def test_fail_statement_matches_only_that_write() -> None:
    from sqlalchemy.exc import DBAPIError

    _fresh_table()
    _exec(f"INSERT INTO {TABLE} VALUES (1, 0)")
    db.fail_statement("update", TABLE)
    with pytest.raises(DBAPIError, match="injected statement failure"):
        _exec(f"UPDATE {TABLE} SET v = 1 WHERE id = 1")
    assert _exec(f"SELECT v FROM {TABLE} WHERE id = 1")[0][0] == 0  # 읽기는 막지 않는다
    _exec(f"INSERT INTO {TABLE} VALUES (2, 0)")  # 다른 종류의 쓰기도
    db.reset()
    _exec(f"UPDATE {TABLE} SET v = 1 WHERE id = 1")


def test_commit_failure_fires_at_commit_and_trigger_is_removed() -> None:
    """지연 제약 트리거 — 문장은 성공하고 COMMIT 이 실패해 변경이 남지 않는다. 조건 밖 행은 커밋된다. 블록이 끝나면 트리거가 없다."""
    from sqlalchemy.exc import DBAPIError

    _fresh_table()
    _exec(f"INSERT INTO {TABLE} VALUES (1, 0), (2, 0)")
    db.reset_stats()
    with db.fail_commit("update", TABLE, where="NEW.id = 1"):
        assert db.triggers_left() == 1
        with pytest.raises(DBAPIError, match="injected commit-time failure"):
            _exec(f"UPDATE {TABLE} SET v = 1 WHERE id = 1")
        _exec(f"UPDATE {TABLE} SET v = 1 WHERE id = 2")
    assert db.triggers_left() == 0
    assert _exec(f"SELECT id, v FROM {TABLE} ORDER BY id") == [(1, 0), (2, 1)]
    assert db.injected_failures == 1
    _exec(f"UPDATE {TABLE} SET v = 1 WHERE id = 1")  # 트리거를 지운 뒤에는 커밋된다
    with db.fail_commit("insert", TABLE):
        with pytest.raises(DBAPIError, match="injected commit-time failure"):
            _exec(f"INSERT INTO {TABLE} VALUES (3, 0)")
    assert db.triggers_left() == 0 and len(_exec(f"SELECT id FROM {TABLE}")) == 2


def test_reset_removes_leftover_commit_trigger() -> None:
    _fresh_table()
    cm = db.fail_commit("delete", TABLE)
    cm.__enter__()
    assert db.triggers_left() == 1
    db.reset()  # 케이스가 with 를 빠져나오지 않아도 (finally 의 db.reset · 다음 케이스의 정리)
    assert db.triggers_left() == 0
    cm.__exit__(None, None, None)  # 이미 지운 트리거 — 다시 지워도 오류 없음
    assert db.triggers_left() == 0


def test_bad_fault_target_is_refused() -> None:
    with pytest.raises(ValueError):
        db.fail_statement("select", TABLE)
    with pytest.raises(ValueError):
        with db.fail_commit("update", "orders; DROP TABLE x"):
            pass


def test_one_request_one_connection_and_nested_session_is_two(probe: GraderServer) -> None:
    with httpx.Client(base_url=probe.base_url, timeout=30) as c:
        db.reset_stats()
        assert c.get("/one").json() == {"v": 1}
        settle()
        assert db.max_conn_per_request == 1 and db.acquisitions >= 1
        db.reset_stats()
        assert c.get("/two").json() == {"v": 2}
        settle()
        assert db.max_conn_per_request == 2


def test_server_error_after_response_is_counted_not_raised(probe: GraderServer) -> None:
    probe.asgi.reset_stats()
    with httpx.Client(base_url=probe.base_url, timeout=30) as c:
        assert c.get("/after").status_code == 200
    deadline = time.monotonic() + 5
    while not probe.asgi.server_errors and time.monotonic() < deadline:
        time.sleep(0.05)
    assert probe.asgi.server_errors == {"builtins.RuntimeError": 1}
    assert "probe background failure" in probe.asgi.server_error_samples["builtins.RuntimeError"]


def test_settle_waits_for_requests_in_flight(probe: GraderServer) -> None:
    app_server()
    probe_settle = probe.asgi

    def fire() -> None:
        with httpx.Client(base_url=probe.base_url, timeout=30) as c:
            c.get("/slow")

    t = threading.Thread(target=fire)
    t.start()
    deadline = time.monotonic() + 5
    while probe_settle.in_flight == 0 and time.monotonic() < deadline:
        time.sleep(0.01)
    assert probe_settle.in_flight == 1
    t.join()
    assert probe_settle.in_flight == 0 and settle(5.0)


def test_burst_sends_concurrency_at_a_time_round_after_round() -> None:
    lock = threading.Lock()
    state = {"now": 0, "max": 0}

    def call(i: int) -> int:
        with lock:
            state["now"] += 1
            state["max"] = max(state["max"], state["now"])
        time.sleep(0.03)
        with lock:
            state["now"] -= 1
        return 200

    outcomes = Burst.rounds(4, 3, lambda i: 200, call, 10.0)
    assert sorted(o.index for o in outcomes) == list(range(12))
    assert state["max"] <= 4 and Burst.wrong(outcomes) == 0


def test_burst_marks_slow_requests_as_failures_instead_of_raising() -> None:
    def call(i: int) -> int:
        if i == 1:
            time.sleep(5)
        return 200

    t0 = time.monotonic()
    outcomes = Burst.fire(2, lambda i: 200, call, 0.1)
    assert time.monotonic() - t0 < 4
    assert outcomes[0].ok and outcomes[1].actual == -1 and Burst.wrong(outcomes) == 1

    def late(i: int) -> int:
        if i == 1:
            time.sleep(0.5)
        return 200

    outcomes = Burst.fire(2, lambda i: 200, late, 0.2)
    assert outcomes[0].ok and outcomes[1].actual == -1
    assert "over request limit" in (outcomes[1].error or "") and Burst.failures(outcomes) == 1


def test_burst_tallies_operating_failures_and_mismatches_apart() -> None:
    Out = Burst.Outcome
    outcomes = [
        Out(0, 200, 200, 1),
        Out(1, 200, 500, 1),
        Out(2, 200, -1, 1, "timeout"),
        Out(3, 200, 400, 1),
        Out(4, 409, 409, 1),
    ]
    assert (
        Burst.wrong(outcomes) == 3
        and Burst.failures(outcomes) == 2
        and Burst.mismatches(outcomes) == 1
    )
    line = Burst.summary("hc1", 1, outcomes)
    assert line.startswith(
        "[grader] hc1 burst 1: status={-1: 1, 200: 1, 400: 1, 409: 1, 500: 1} wrong=3"
    )


def test_burst_accepts_responses_and_reaches_the_app() -> None:
    outcomes = Burst.fire(3, lambda i: 404, lambda i: get(f"/__grader_selftest__/burst/{i}"))
    assert [o.actual for o in outcomes] == [404, 404, 404]


def test_count_statements_collects_window_including_other_threads() -> None:
    def body() -> None:
        _exec("SELECT 1")
        threading.Thread(target=lambda: _exec("SELECT 2")).start()

    got = count_statements(body)
    assert len(got) == 2, got
    assert count_statements(lambda: None) == []


def test_statements_not_touching_matches_table_positions_only() -> None:
    sql = [
        "select r1_0.id from robot_status r1_0",
        "select s1_0.id from session s1_0 where s1_0.session_id=?",
        "UPDATE session SET last_accessed_at=? WHERE id=?",
        "select robot_status_x from other",
    ]
    assert statements_not_touching(sql, "robot_status") == 3
    assert statements_not_touching(sql, "robot_status", "session") == 1
    assert statements_not_touching(sql) == 4
    sql = [
        "select s1_0.id,s1_0.status from session s1_0 where s1_0.token=?",
        "select st1_0.id from status st1_0",
        "select r1_0.id from robot r1_0 join status st1_0 on st1_0.id=r1_0.status_id",
        "update status set name=? where id=?",
        'insert into "status" (id,name) values (?,?)',
        "delete from public.status where id=?",
    ]
    assert statements_not_touching(sql, "status") == 1


def test_parse_time_reads_iso_and_rejects_others() -> None:
    a = parse_time("2026-09-01T10:00:00Z")
    b = parse_time("2026-09-01T19:00:00+09:00")
    c = parse_time("2026-09-01T10:00:00")
    assert a is not None and a == b == c
    assert parse_time("어제") is None and parse_time(None) is None
