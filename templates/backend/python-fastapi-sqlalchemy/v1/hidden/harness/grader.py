"""채점 하네스 — 숨은·공개 테스트가 import 하는 것은 여기뿐이다 (`from harness.grader import …`). 잠긴 하네스, 과제와 무관.

숨은 테스트는 지원자 앱을 **공개 계약(HTTP)으로만** 두드린다. 지원자 모듈(`app…`)은 import 하지 않는다 — 하네스가 운영 조건을 넣은 뒤
같은 프로세스의 uvicorn 으로 앱을 띄우고(`send`·`get` 이 처음 불릴 때), 케이스는 요청·동시 요청(`Burst`)·DB 지연·오류 주입(`db`)·
조절값(`params`)·실패 사유(`reason`)만 쓴다.

- 요청: `send(method, path, headers, body)` · `get(path)` → httpx.Response (`.status_code` · `.json()`).
- 동시 요청: `Burst.rounds(…)` · `Burst.fire(…)` → `Burst.Outcome` 목록, `Burst.failures/mismatches/wrong/summary`.
- DB: `db.query_delay_ms` · `db.fail_statement(verb, table)` · `with db.fail_commit(verb, table, where):` · `db.reset()`.
- 케이스 사이는 하네스가 정리한다 — 새 테스트에서 하네스를 처음 부르면 앞 테스트가 남긴 주입을 지우고 서버가 빌 때까지 기다린다.
"""

from __future__ import annotations

import json
import threading
import time
from collections import Counter
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any, TypeVar

import httpx
from harness.grader_core import (
    AWAIT_TIMEOUT,
    CLIENT_TIMEOUT,
    REQUEST_TIMEOUT,
    HarnessError,
    case_boundary,
    diag,
    on_new_case,
    params,
    reason,
    tag,
)
from harness.grader_db import db, statements_not_touching
from harness.grader_server import GraderServer, app_server, running_server

__all__ = [
    "AWAIT_TIMEOUT",
    "REQUEST_TIMEOUT",
    "Burst",
    "HarnessError",
    "await_until",
    "base_url",
    "count_statements",
    "db",
    "diag",
    "get",
    "params",
    "parse_time",
    "reason",
    "send",
    "server_errors",
    "settle",
    "statements_not_touching",
    "tag",
]

T = TypeVar("T")

# ── 서버가 비었는지 ─────────────────────────────────────────────────────


def _idle(server: GraderServer) -> bool:
    return server.asgi.in_flight == 0 and db.demand == 0


def settle(cap_s: float | None = None) -> bool:
    """서버가 빌 때까지(진행 중 요청 0 · 쥐었거나 기다리는 DB 연결 0 이 50ms 간격으로 3번 연속) 기다린다. 비면 True, cap_s 를 넘기면 False.
    기본 상한 = max(10초, 연결 대기 한도 × 2 + 5초) — 교착한 요청은 연결 대기 한도마다 풀린다. 케이스 사이에는 하네스가 부른다."""
    server = running_server()
    if server is None:  # 아직 서버를 띄우지 않았다
        return True
    cap = cap_s if cap_s is not None else max(10.0, db.pool_timeout_s() * 2 + 5)
    deadline = time.monotonic() + cap
    quiet = 0
    while True:
        quiet = quiet + 1 if _idle(server) else 0
        if quiet >= 3:
            return True
        if time.monotonic() > deadline:
            diag(
                "settle: %.0f초 안에 서버가 비지 않음 (진행 중 요청 %d · DB 연결 %d) — 다음 케이스를 그대로 돌린다",
                cap,
                server.asgi.in_flight,
                db.demand,
            )
            return False
        time.sleep(0.05)


def _server() -> GraderServer:
    return app_server()


def _new_case() -> None:
    db.reset()
    settle()
    db.reset_stats()  # 진단 수치는 케이스마다
    server = running_server()
    if server is not None:
        server.asgi.reset_stats()


on_new_case(_new_case)
db.before_change = case_boundary
db.settle = lambda: settle()


# ── 요청 ────────────────────────────────────────────────────────────────

_CLIENT: list[httpx.Client] = []
_CLIENT_LOCK = threading.Lock()


def _client() -> httpx.Client:
    if _CLIENT:
        return _CLIENT[0]
    with _CLIENT_LOCK:
        if not _CLIENT:
            _CLIENT.append(
                httpx.Client(
                    base_url=_server().base_url,
                    timeout=httpx.Timeout(CLIENT_TIMEOUT, connect=5.0),
                    limits=httpx.Limits(max_connections=1024, max_keepalive_connections=128),
                )
            )
    return _CLIENT[0]


def base_url() -> str:
    """앱 주소 (http://127.0.0.1:<포트>) — 서버를 띄운다."""
    return _server().base_url


def send(
    method: str,
    path: str,
    headers: Mapping[str, str] | None = None,
    body: Any = None,
) -> httpx.Response:
    """공개 계약대로 요청 하나. body 가 None 이면 본문 없음, str·bytes 면 그대로(JSON 글), 그 밖(dict·list)은 JSON 으로 바꿔 보낸다.
    본문이 있으면 Content-Type: application/json. 시간 초과·연결 오류는 httpx 예외 — 시간 한도를 잴 때는 Burst 로 보낸다."""
    case_boundary()
    hdrs = dict(headers or {})
    content: bytes | str | None = None
    if body is not None:
        content = body if isinstance(body, str | bytes) else json.dumps(body, ensure_ascii=False)
        hdrs.setdefault("Content-Type", "application/json")
    return _client().request(method.upper(), path, headers=hdrs, content=content)


def get(path: str, headers: Mapping[str, str] | None = None) -> httpx.Response:
    return send("GET", path, headers)


def await_until(poll: Callable[[], T], done: Callable[[T], bool]) -> T:
    """done 이 참이 될 때까지(최대 AWAIT_TIMEOUT 초) poll 을 다시 부른다 — 마지막 값을 돌려준다 (비동기 설계를 공정하게)."""
    deadline = time.monotonic() + AWAIT_TIMEOUT
    value = poll()
    while not done(value) and time.monotonic() < deadline:
        time.sleep(0.05)
        value = poll()
    return value


def parse_time(value: Any) -> datetime | None:
    """시각 글을 비교용으로 읽는다 (ISO 8601 — 끝의 Z·오프셋 허용, 시간대가 없으면 UTC). 알 수 없는 형식이면 None (예외 아님)."""
    if value is None:
        return None
    text = str(value).strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        t = datetime.fromisoformat(text)
    except ValueError:
        return None
    return t if t.tzinfo is not None else t.replace(tzinfo=UTC)


def server_errors() -> dict[str, int]:
    """응답을 보낸 뒤 앱에서 다시 던져진 예외 종류별 수 — 이 케이스에서 (진단, 판정에 쓰지 않음). 예: {'sqlalchemy.exc.TimeoutError': 26}."""
    return dict(_server().asgi.server_errors)


# ── 동시 요청 ───────────────────────────────────────────────────────────


@dataclass(frozen=True)
class _Outcome:
    """요청 하나의 결과 — actual 은 HTTP 상태 코드, -1 = 요청 한도(wait) 초과·클라이언트 시간 초과·연결 오류."""

    index: int
    expected: int
    actual: int
    millis: int
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.actual == self.expected


class Burst:
    """동시 요청 실행기. call(i) 는 i 번째 요청을 보내고 상태 코드(int)나 httpx.Response 를 돌려준다.
    expected(i) 는 i 번째 요청의 기대 상태 코드. wait 는 요청 하나의 시간 한도(초) — 보통 REQUEST_TIMEOUT."""

    Outcome = _Outcome
    GRACE = 2.0  # 출발선 대기·스레드 시작 몫 — 결과를 모으는 쪽의 여유 (초)

    @staticmethod
    def fire(
        n: int,
        expected: Callable[[int], int],
        call: Callable[[int], Any],
        wait: float = REQUEST_TIMEOUT,
    ) -> list[_Outcome]:
        """n 건을 출발선(barrier)에서 한꺼번에 보낸다. 한도를 넘긴 요청은 예외가 아니라 actual=-1."""
        case_boundary()
        _server()
        gate = threading.Barrier(n)

        def one(i: int) -> _Outcome:
            want = expected(i)
            gate.wait(timeout=30)
            t0 = time.perf_counter()
            try:
                r = call(i)
            except Exception as e:  # 클라이언트 시간 초과·연결 오류
                return _Outcome(i, want, -1, _ms(t0), repr(e)[:300])
            ms = _ms(t0)
            status = r if isinstance(r, int) else int(r.status_code)
            if ms > wait * 1000:  # 응답은 왔지만 요청 한도를 넘김 — 시간 초과로 센다
                return _Outcome(
                    i,
                    want,
                    -1,
                    ms,
                    f"over request limit: {ms}ms > {wait * 1000:.0f}ms (HTTP {status})",
                )
            return _Outcome(i, want, status, ms)

        pool = ThreadPoolExecutor(max_workers=n, thread_name_prefix="grader-burst")
        try:
            futures = [pool.submit(one, i) for i in range(n)]
            # 버스트 전체에 마감 하나 — 넘기면 예외 대신 -1 (교착한 요청을 기다리다 테스트 자체가 오류로 끝나지 않게)
            deadline = time.monotonic() + wait + Burst.GRACE
            out: list[_Outcome] = []
            for i, f in enumerate(futures):
                try:
                    out.append(f.result(timeout=max(0.0, deadline - time.monotonic())))
                except FutureTimeout:
                    out.append(
                        _Outcome(
                            i,
                            expected(i),
                            -1,
                            int((wait + Burst.GRACE) * 1000),
                            "grader wait: timeout",
                        )
                    )
            return out
        finally:
            pool.shutdown(wait=False, cancel_futures=True)

    @staticmethod
    def rounds(
        concurrency: int,
        rounds: int,
        expected: Callable[[int], int],
        call: Callable[[int], Any],
        wait: float = REQUEST_TIMEOUT,
    ) -> list[_Outcome]:
        """운영 피크 재현 — concurrency 건씩 한꺼번에, rounds 번 차례로. index 는 회차를 이어 0 ~ concurrency × rounds - 1
        (버스트마다 다른 행은 FIRST_ID + index). concurrency × rounds 건을 한 번에 보내지 않는다."""
        out: list[_Outcome] = []
        for r in range(rounds):
            base = r * concurrency
            for o in Burst.fire(
                concurrency, lambda i, b=base: expected(b + i), lambda i, b=base: call(b + i), wait
            ):
                out.append(replace(o, index=base + o.index))
        return out

    @staticmethod
    def failures(outcomes: list[_Outcome]) -> int:
        """시간 초과(-1)·서버 오류(5xx) 수 — 연결 고갈·교착 같은 운영 조건 실패. 운영 조건 사유는 이 수에 붙인다."""
        return sum(1 for o in outcomes if o.actual == -1 or o.actual >= 500)

    @staticmethod
    def mismatches(outcomes: list[_Outcome]) -> int:
        """그 밖의 기대와 다른 응답 수 (예: 200 기대에 400·404) — 규칙·계약 불일치. 운영 조건 사유를 붙이지 않는다."""
        return sum(1 for o in outcomes if not o.ok and o.actual != -1 and o.actual < 500)

    @staticmethod
    def wrong(outcomes: list[_Outcome]) -> int:
        """기대와 다른 응답 수 전부 (failures + mismatches) — 사유를 붙이지 않는다 (어떤 실패든 같은 사유로 보인다)."""
        return sum(1 for o in outcomes if not o.ok)

    @staticmethod
    def summary(label: str, n: int, outcomes: list[_Outcome]) -> str:
        """진단 줄 — `[grader] <label> burst <n>: status={200: 16, 409: 16} wrong=0 max_latency_ms=412`."""
        by_status = dict(sorted(Counter(o.actual for o in outcomes).items()))
        max_ms = max((o.millis for o in outcomes), default=0)
        return f"[grader] {label} burst {n}: status={by_status} wrong={Burst.wrong(outcomes)} max_latency_ms={max_ms}"


def _ms(t0: float) -> int:
    return int((time.perf_counter() - t0) * 1000)


# ── 요청당 DB 사용 세기 ─────────────────────────────────────────────────


def count_statements(body: Callable[[], Any]) -> list[str]:
    """body 를 실행하는 동안 실행된 SQL 문 (측정 구간 전체 — 다른 스레드로 넘긴 DB 작업도. 끝내기 전에 0.3초 기다린 뒤 서버가 빌 때까지
    최대 5초 기다린다). 업무 표를 뺀 수는 statements_not_touching(문 목록, 표…). 케이스는 계약 도우미의 세기 함수를 쓴다."""
    case_boundary()
    _server()
    db.start_counting()
    try:
        body()
        time.sleep(0.3)
        settle(5.0)
    finally:
        counted = db.stop_counting()
    return counted
