"""채점 전용 DB 하네스 (잠긴 하네스 — 과제와 무관). 지원자 코드·설정은 건드리지 않는다.

SQLAlchemy 이벤트를 `Engine`·`Pool` **클래스**에 건다 — 이 프로세스의 모든 엔진(`app.db.engine` 은 물론 지원자가 따로 만든 엔진까지)에
똑같이 적용된다 (설계 중립). 손 예시(FastAPI 판, git 밖)의 하네스를 과제와 무관하게 일반화했다.

- 지연 `query_delay_ms`: SQL 문 실행(`before_cursor_execute`)마다 더한다. 커밋에는 더하지 않는다 (Java 템플릿과 같은 자리).
- 실행 오류 주입 `fail_statements`(정규식) · `fail_statement(verb, table)`: 맞는 SQL 문을 보내기 전에 DB 오류로 실패시킨다.
- 커밋 오류 주입 `fail_commit(verb, table, where)`: PostgreSQL 지연 제약 트리거 — 그 표의 그 행 변경이 **COMMIT 때** 실패한다
  (ORM flush 시점·코드 경로와 무관). with 블록이 끝나면 트리거를 지운다.
- 연결 추적 (진단 — 판정에 쓰지 않음): 요청 하나가 동시에 요구한 연결 수(보유 + 획득 대기)의 최댓값과 획득 횟수. FastAPI 는 요청 하나를
  여러 스레드에서 처리하므로(의존성 진입·엔드포인트·응답 만들기·의존성 종료·BackgroundTasks) 스레드가 아니라 서버 앞단이 요청마다 심는
  contextvar 로 센다 (anyio 는 스레드 풀 호출에 context 를 복사해 넘긴다). 대기까지 세려고 `Pool.connect` 를 감싼다.
- 세기 `counting`: 측정 구간의 SQL 문을 모은다 (요청 스레드든 다른 스레드든 — 비동기로 넘긴 DB 작업까지).
"""

from __future__ import annotations

import contextvars
import itertools
import re
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

import psycopg
from harness.grader_core import HarnessError
from psycopg import sql
from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlalchemy.pool import Pool

INJECTED_STATEMENT = "grader: injected statement failure"
INJECTED_COMMIT = "grader: injected commit-time failure"
_FAULT_FUNCTION = "grader_fail_commit"
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)?$")
_VERBS = {"insert": "INSERT", "update": "UPDATE", "delete": "DELETE"}
_VERB_SQL = {"insert": r"insert\s+into", "update": r"update", "delete": r"delete\s+from"}


@dataclass
class RequestConnections:
    """요청 하나의 연결 요구 — 서버 앞단(GraderASGI)이 요청마다 하나 만들어 contextvar 로 심는다."""

    demand: int = 0  # 지금 쥐었거나 기다리는 연결
    max_demand: int = 0
    acquisitions: int = 0


CURRENT_REQUEST: contextvars.ContextVar[RequestConnections | None] = contextvars.ContextVar(
    "grader_request", default=None
)


class GraderDb:
    """하네스 DB 상태 하나 (`db`). 케이스는 `db.query_delay_ms = …`·`db.fail_statement(…)`·`with db.fail_commit(…)` 를 쓰고
    끝나면 `db.reset()` (finally) — 하네스도 다음 케이스에서 처음 부를 때 남은 주입을 지운다."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._query_delay_ms = 0
        self._fail_statements: re.Pattern[str] | None = None
        self._triggers: list[tuple[str, str]] = []  # (트리거, 표)
        self._names = itertools.count(1)
        self._installed = False
        self._orig_pool_connect: Any = None
        self._counted: list[str] | None = None
        self.engine: Engine | None = None
        # 케이스 경계에서 부르는 정리 (grader 가 채운다) — 서버가 빌 때까지 기다리기
        self.settle: Callable[[], bool] = lambda: True
        self.before_change: Callable[[], None] = lambda: None
        # 진단 (판정에 쓰지 않음)
        self.statements_seen = 0
        self.acquisitions = 0
        self.max_conn_per_request = 0
        self.injected_failures = 0
        self.demand = 0  # 모든 풀에서 지금 쥐었거나 기다리는 연결 — 서버가 비었는지 볼 때

    # ── 케이스가 바꾸는 값 ──────────────────────────────────────────────
    @property
    def query_delay_ms(self) -> int:
        return self._query_delay_ms

    @query_delay_ms.setter
    def query_delay_ms(self, ms: int) -> None:
        self.before_change()
        self._query_delay_ms = max(0, int(ms))

    @property
    def fail_statements(self) -> re.Pattern[str] | None:
        return self._fail_statements

    @fail_statements.setter
    def fail_statements(self, pattern: re.Pattern[str] | str | None) -> None:
        self.before_change()
        self._fail_statements = re.compile(pattern) if isinstance(pattern, str) else pattern

    def fail_statement(self, verb: str, table: str) -> None:
        """그 표의 insert·update·delete 문 실행을 실패시킨다 — `^\\s*update\\s+<표>\\b` 꼴 정규식을 `fail_statements` 에 넣는다.
        읽기·다른 표의 기록(실패 기록 등)은 막지 않는다."""
        v = verb.strip().lower()
        if v not in _VERB_SQL or not _IDENT.match(table):
            raise ValueError(
                f"fail_statement(verb, table): verb 는 insert·update·delete, table 은 계약의 테이블 이름 — {verb!r}, {table!r}"
            )
        self.fail_statements = re.compile(
            rf'^\s*{_VERB_SQL[v]}\s+"?{re.escape(table)}"?(?![\w])', re.I
        )

    def reset(self) -> None:
        """지연·실행 오류 주입을 끄고 남은 커밋 오류 트리거를 지운다. 케이스는 finally 에서 부른다."""
        self._query_delay_ms = 0
        self._fail_statements = None
        self._counted = None
        if self._triggers:
            self.settle()
            self._drop_triggers(list(self._triggers))

    def reset_stats(self) -> None:
        with self._lock:
            self.statements_seen = 0
            self.acquisitions = 0
            self.max_conn_per_request = 0
            self.injected_failures = 0

    # ── 설치 ────────────────────────────────────────────────────────────
    def install(self) -> None:
        if self._installed:
            return
        event.listen(Engine, "before_cursor_execute", self._before_cursor_execute)
        event.listen(Engine, "handle_error", self._handle_error)
        event.listen(Pool, "checkout", self._on_checkout)
        event.listen(Pool, "checkin", self._on_checkin)
        self._orig_pool_connect = Pool.connect
        orig = self._orig_pool_connect
        harness = self

        def connect(pool: Any) -> Any:
            req = CURRENT_REQUEST.get()
            with harness._lock:
                harness.demand += 1
                if req is not None:
                    req.demand += 1
                    req.max_demand = max(req.max_demand, req.demand)
                    harness.max_conn_per_request = max(harness.max_conn_per_request, req.demand)
            try:
                return orig(pool)
            except BaseException:
                with harness._lock:
                    harness.demand -= 1
                    if req is not None:
                        req.demand -= 1
                raise

        Pool.connect = connect  # type: ignore[method-assign]
        self._installed = True

    def bind(self, engine: Any) -> None:
        """앱의 엔진 (`app.db.engine`) — 커밋 오류 트리거를 걸 DB·풀 설명에 쓴다."""
        if not isinstance(engine, Engine):
            raise HarnessError(f"app.db.engine 이 SQLAlchemy Engine 이 아님: {type(engine)!r}")
        self.engine = engine

    def pool_description(self) -> str:
        if self.engine is None:
            return "unbound"
        pool: Any = self.engine.pool
        size = pool.size() if hasattr(pool, "size") else "?"
        overflow = getattr(pool, "_max_overflow", "?")
        timeout = pool.timeout() if hasattr(pool, "timeout") else "?"
        return f"{type(pool).__name__}(size={size}, max_overflow={overflow}, timeout={timeout})"

    def pool_timeout_s(self) -> float:
        pool: Any = self.engine.pool if self.engine is not None else None
        try:
            return float(pool.timeout())
        except (AttributeError, TypeError, ValueError):
            return 30.0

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
        with self._lock:
            self.statements_seen += 1
            if self._counted is not None:
                self._counted.append(statement)
        fail = self._fail_statements
        if fail is not None and fail.search(statement):
            with self._lock:
                self.injected_failures += 1
            # DB 오류처럼 — SQLAlchemy 가 DBAPIError(DatabaseError)로 감싼다. 문장은 DB 에 가지 않는다
            raise psycopg.DatabaseError(INJECTED_STATEMENT)
        ms = self._query_delay_ms
        if ms > 0:
            time.sleep(ms / 1000)

    def _handle_error(self, ctx: Any) -> None:
        if INJECTED_COMMIT in str(ctx.original_exception):
            with self._lock:
                self.injected_failures += 1

    def _on_checkout(self, dbapi_connection: Any, record: Any, proxy: Any) -> None:
        req = CURRENT_REQUEST.get()
        with self._lock:
            self.acquisitions += 1
            if req is not None:
                req.acquisitions += 1
        record.info["grader_held"] = req if req is not None else True

    def _on_checkin(self, dbapi_connection: Any, record: Any) -> None:
        held = record.info.pop("grader_held", None)
        if held is None:
            return
        with self._lock:
            self.demand = max(0, self.demand - 1)
            if isinstance(held, RequestConnections):
                held.demand -= 1

    # ── 세기 ────────────────────────────────────────────────────────────
    def start_counting(self) -> None:
        with self._lock:
            self._counted = []

    def stop_counting(self) -> list[str]:
        with self._lock:
            out, self._counted = list(self._counted or []), None
        return out

    # ── 커밋 오류 주입 ──────────────────────────────────────────────────
    def _admin(self) -> psycopg.Connection[Any]:
        """앱 풀 밖의 관리 연결 (지연·주입·세기에 잡히지 않는다)."""
        if self.engine is None:
            raise HarnessError("앱 엔진이 묶이지 않음 — 서버를 먼저 띄운다 (send·get 이 띄운다)")
        cargs, cparams = self.engine.dialect.create_connect_args(self.engine.url)
        conn = psycopg.connect(*cargs, **cparams, autocommit=True)
        conn.execute("SET lock_timeout = '10s'")
        return conn

    @contextmanager
    def fail_commit(self, verb: str, table: str, where: str | None = None) -> Iterator[None]:
        """with 블록 동안 그 표의 insert·update·delete 를 쓴 트랜잭션이 **COMMIT 때** 실패한다 (지연 제약 트리거).
        where: 실패시킬 행 조건 SQL (insert·update 는 NEW, delete 는 OLD — 예: "NEW.id BETWEEN 241 AND 250"). 없으면 그 표의 모든 행.
        블록이 끝나면 서버가 빌 때까지 기다린 뒤 트리거를 지운다."""
        self.before_change()
        v = verb.strip().lower()
        if v not in _VERBS or not _IDENT.match(table):
            raise ValueError(
                f"fail_commit(verb, table): verb 는 insert·update·delete, table 은 계약의 테이블 이름 — {verb!r}, {table!r}"
            )
        name = f"grader_fail_commit_{next(self._names)}"
        when = sql.SQL(f"WHEN ({where}) ") if where else sql.SQL("")
        try:
            with self._admin() as c:
                c.execute(
                    f"CREATE OR REPLACE FUNCTION {_FAULT_FUNCTION}() RETURNS trigger LANGUAGE plpgsql AS $$ "
                    f"BEGIN RAISE EXCEPTION '{INJECTED_COMMIT} (% on %)', TG_OP, TG_TABLE_NAME; END $$"
                )
                c.execute(
                    sql.SQL(
                        "CREATE CONSTRAINT TRIGGER {} AFTER {} ON {} DEFERRABLE INITIALLY DEFERRED "
                        "FOR EACH ROW {}EXECUTE FUNCTION {}()"
                    ).format(
                        sql.Identifier(name),
                        sql.SQL(_VERBS[v]),
                        sql.Identifier(*table.split(".")),
                        when,
                        sql.Identifier(_FAULT_FUNCTION),
                    )
                )
        except psycopg.Error as e:
            raise HarnessError(f"커밋 오류 트리거를 걸지 못함 ({table}, {verb}): {e}") from e
        self._triggers.append((name, table))
        try:
            yield
        finally:
            self.settle()
            self._drop_triggers([(name, table)])

    def _drop_triggers(self, triggers: list[tuple[str, str]]) -> None:
        try:
            with self._admin() as c:
                for name, table in triggers:
                    c.execute(
                        sql.SQL("DROP TRIGGER IF EXISTS {} ON {}").format(
                            sql.Identifier(name), sql.Identifier(*table.split("."))
                        )
                    )
        except psycopg.Error as e:
            raise HarnessError(f"커밋 오류 트리거를 지우지 못함: {e}") from e
        finally:
            for t in triggers:
                if t in self._triggers:
                    self._triggers.remove(t)

    def triggers_left(self) -> int:
        """DB 에 남은 하네스 트리거 수 (자체 점검용)."""
        with self._admin() as c:
            row = c.execute(
                "SELECT count(*) FROM pg_trigger WHERE tgname LIKE 'grader\\_fail\\_commit\\_%'"
            ).fetchone()
        return int(row[0]) if row else 0


db = GraderDb()


def statements_not_touching(statements: list[str], *tables: str) -> int:
    """표(tables)를 하나도 건드리지 않은 SQL 문 수 — 표 이름은 표 자리(from·join·update·into 뒤, 스키마 접두어·따옴표 허용)에서만,
    대소문자 없이 대조한다. 같은 이름의 칼럼(s.status 와 업무 표 status)은 업무 표로 보지 않는다 (Java 템플릿 v7 과 같은 규칙)."""
    if not tables:
        return len(statements)
    names = "|".join(re.escape(t) for t in tables)
    touching = re.compile(
        rf'\b(?:from|join|update|into)\s+(?:["`]?\w+["`]?\.)?["`]?(?:{names})["`]?(?!\w)', re.I
    )
    return sum(1 for s in statements if not touching.search(s))
