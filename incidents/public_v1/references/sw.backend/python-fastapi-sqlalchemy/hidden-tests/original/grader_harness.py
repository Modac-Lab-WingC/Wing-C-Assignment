"""채점 전용 DB·서버 하네스. 지원자 코드와 설정은 건드리지 않는다.

SQLAlchemy 이벤트를 ``Engine``·``Pool`` **클래스**에 건다. 그래서 이 프로세스의 모든 엔진
(``app.db.engine`` 은 물론 지원자가 따로 만든 엔진까지)에 똑같이 적용된다 — 설계 중립.

- ``query_delay_ms``: SQL 문 실행(``before_cursor_execute``)마다 지연을 더한다. 버스트·진단 중에만 켠다.
  요청이 실제로 겹치게 만드는 여유분이다 (Java 판 ``GraderJdbcHarness`` 와 같은 값·같은 위치 — 커밋에는 더하지 않는다).
- 커넥션 추적(진단, 판정에 쓰지 않음): 요청 하나가 동시에 요구한 커넥션 수(보유 + 대기)의 최댓값과 획득 횟수.
  대기까지 세려고 ``Pool.connect`` 를 감싼다 (Java 판이 DataSource.getConnection 을 감싸는 것과 같은 자리).
  FastAPI 는 요청 하나를 여러 스레드에서 처리한다(의존성 진입·엔드포인트·응답 직렬화·의존성 종료·BackgroundTasks).
  그래서 Java 판처럼 스레드 단위로 세지 않고, 서버 앞단 ASGI 래퍼가 요청마다 심는 contextvar 로 센다
  (anyio 는 스레드 풀 호출에 context 를 복사해 넘긴다).
- 커밋 단계 오류 주입: ``delivery`` 의 UPDATE 에 ``DEFERRABLE INITIALLY DEFERRED`` 제약 트리거를 걸어
  **COMMIT 때** 오류를 낸다 (배송 건 241~250). 어떤 코드 경로로 바꾸든 같은 시점에 실패하므로 설계 중립이다.
"""

from __future__ import annotations

import contextvars
import socket
import threading
import time
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

import anyio
import psycopg
import uvicorn
from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlalchemy.pool import Pool


@dataclass
class RequestConnections:
    demand: int = 0  # 보유 + 획득 대기
    max_demand: int = 0
    acquisitions: int = 0


_CURRENT: contextvars.ContextVar[RequestConnections | None] = contextvars.ContextVar(
    "grader_request", default=None
)
_LOCK = threading.Lock()

FAULT_TRIGGER = "grader_fail_delivery_commit"


class GraderDbHarness:
    def __init__(self) -> None:
        self.query_delay_ms = 0
        self.statements = 0
        self.acquisitions = 0
        self.max_conn_per_request = 0
        self.server_errors: Counter[str] = Counter()
        self.server_error_samples: dict[str, str] = {}
        self.in_flight = 0
        self.request_threads: int | None = None
        self.engine: Engine | None = None
        self._installed = False
        self._orig_pool_connect: Any = None

    # ── 설치 ────────────────────────────────────────────────────────────
    def install(self) -> None:
        if self._installed:
            return
        event.listen(Engine, "before_cursor_execute", self._before_cursor_execute)
        event.listen(Pool, "checkout", self._on_checkout)
        event.listen(Pool, "checkin", self._on_checkin)
        self._orig_pool_connect = Pool.connect
        orig = self._orig_pool_connect

        def connect(pool: Any) -> Any:
            req = _CURRENT.get()
            if req is not None:
                with _LOCK:
                    req.demand += 1
                    req.max_demand = max(req.max_demand, req.demand)
                    self.max_conn_per_request = max(self.max_conn_per_request, req.demand)
            try:
                return orig(pool)
            except BaseException:
                if req is not None:
                    with _LOCK:
                        req.demand -= 1
                raise

        Pool.connect = connect  # type: ignore[method-assign]
        self._installed = True

    def uninstall(self) -> None:
        if not self._installed:
            return
        event.remove(Engine, "before_cursor_execute", self._before_cursor_execute)
        event.remove(Pool, "checkout", self._on_checkout)
        event.remove(Pool, "checkin", self._on_checkin)
        Pool.connect = self._orig_pool_connect  # type: ignore[method-assign]
        self._installed = False

    def bind_engine(self, engine: Any) -> None:
        if not isinstance(engine, Engine):
            raise AssertionError(f"app.db.engine 이 SQLAlchemy Engine 이 아니다: {type(engine)!r}")
        self.engine = engine

    # ── 이벤트 ──────────────────────────────────────────────────────────
    def _before_cursor_execute(
        self,
        conn: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        with _LOCK:
            self.statements += 1
        ms = self.query_delay_ms
        if ms > 0:
            time.sleep(ms / 1000)

    def _on_checkout(self, dbapi_connection: Any, record: Any, proxy: Any) -> None:
        req = _CURRENT.get()
        with _LOCK:
            self.acquisitions += 1
            if req is not None:
                req.acquisitions += 1
        record.info["grader_request"] = req

    def _on_checkin(self, dbapi_connection: Any, record: Any) -> None:
        req = record.info.pop("grader_request", None)
        if req is not None:
            with _LOCK:
                req.demand -= 1

    # ── 통계 ────────────────────────────────────────────────────────────
    def reset_stats(self) -> None:
        with _LOCK:
            self.statements = 0
            self.acquisitions = 0
            self.max_conn_per_request = 0
            self.server_errors.clear()
            self.server_error_samples.clear()

    def record_server_error(self, e: BaseException) -> None:
        with _LOCK:
            key = f"{type(e).__module__}.{type(e).__qualname__}"
            self.server_errors[key] += 1
            self.server_error_samples.setdefault(key, " ".join(str(e).split())[:200])

    def wait_idle(self, timeout_s: float = 15.0) -> bool:
        """응답을 보낸 뒤에도 도는 일(의존성 종료·BackgroundTasks)까지 끝날 때까지 기다린다."""
        deadline = time.monotonic() + timeout_s
        while self.in_flight > 0 and time.monotonic() < deadline:
            time.sleep(0.02)
        return self.in_flight == 0

    def pool_description(self) -> str:
        if self.engine is None:
            return "unbound"
        pool = self.engine.pool
        size = getattr(pool, "size", lambda: "?")()
        return (
            f"{type(pool).__name__}(size={size}, max_overflow={getattr(pool, '_max_overflow', '?')}, "
            f"timeout={getattr(pool, '_timeout', '?')})"
        )

    # ── 커밋 단계 오류 주입 ─────────────────────────────────────────────
    def _dsn(self) -> str:
        assert self.engine is not None
        return self.engine.url.set(drivername="postgresql").render_as_string(hide_password=False)

    @contextmanager
    def fail_delivery_commit(self, first_id: int = 241, last_id: int = 250) -> Iterator[None]:
        with psycopg.connect(self._dsn(), autocommit=True) as c:
            c.execute("SET lock_timeout = '10s'")
            c.execute(
                f"CREATE OR REPLACE FUNCTION {FAULT_TRIGGER}() RETURNS trigger LANGUAGE plpgsql AS $$ "
                "BEGIN RAISE EXCEPTION 'grader: injected commit-time failure on delivery %', NEW.id; END $$"
            )
            c.execute(f"DROP TRIGGER IF EXISTS {FAULT_TRIGGER} ON delivery")
            c.execute(
                f"CREATE CONSTRAINT TRIGGER {FAULT_TRIGGER} AFTER UPDATE ON delivery "
                "DEFERRABLE INITIALLY DEFERRED FOR EACH ROW "
                f"WHEN (NEW.id BETWEEN {int(first_id)} AND {int(last_id)}) EXECUTE FUNCTION {FAULT_TRIGGER}()"
            )
        try:
            yield
        finally:
            self.wait_idle()
            with psycopg.connect(self._dsn(), autocommit=True) as c:
                c.execute("SET lock_timeout = '10s'")
                c.execute(f"DROP TRIGGER IF EXISTS {FAULT_TRIGGER} ON delivery")
                c.execute(f"DROP FUNCTION IF EXISTS {FAULT_TRIGGER}()")


class GraderASGI:
    """서버 앞단 래퍼: 요청마다 커넥션 카운터(contextvar)를 심고, 응답 뒤까지 포함한 진행 중 요청 수를 센다."""

    def __init__(self, app: Any, harness: GraderDbHarness) -> None:
        self.app = app
        self.harness = harness

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        if self.harness.request_threads is None:
            self.harness.request_threads = int(
                anyio.to_thread.current_default_thread_limiter().total_tokens
            )
        token = _CURRENT.set(RequestConnections())
        self.harness.in_flight += 1
        started = False

        async def send_wrapper(message: dict[str, Any]) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except Exception as e:  # 응답을 이미 보낸 뒤 다시 던진 예외(500)는 세기만 한다
            self.harness.record_server_error(e)
            if not started:
                raise
        finally:
            _CURRENT.reset(token)
            self.harness.in_flight -= 1


class GraderServer:
    """지원자 앱(``app.main:app``)을 같은 프로세스의 uvicorn 스레드로 띄운다 (빈 포트, 실제 HTTP)."""

    def __init__(self, app: Any, harness: GraderDbHarness) -> None:
        self.asgi = GraderASGI(app, harness)
        self.port = 0
        self._server: uvicorn.Server | None = None
        self._thread: threading.Thread | None = None

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self, timeout_s: float = 60.0) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", 0))
        self.port = sock.getsockname()[1]
        config = uvicorn.Config(
            self.asgi,
            host="127.0.0.1",
            port=self.port,
            lifespan="on",
            log_level="warning",
            access_log=False,
            timeout_keep_alive=120,
            backlog=2048,
        )
        self._server = uvicorn.Server(config)
        self._thread = threading.Thread(
            target=self._server.run, kwargs={"sockets": [sock]}, name="grader-uvicorn", daemon=True
        )
        self._thread.start()
        deadline = time.monotonic() + timeout_s
        while not self._server.started:
            if not self._thread.is_alive():
                raise RuntimeError("앱이 시작되지 않았다 (lifespan 오류 — 위 로그 참고)")
            if time.monotonic() > deadline:
                raise RuntimeError("앱 시작 시간 초과")
            time.sleep(0.05)

    def stop(self) -> None:
        if self._server is not None:
            self._server.should_exit = True
        if self._thread is not None:
            self._thread.join(timeout=20)
