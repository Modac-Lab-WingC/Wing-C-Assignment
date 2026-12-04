"""hc3 숨은 요구 t1 — 동시 요청 32건(= 요청 처리 스레드 32) · 풀 8 · 획득 대기 5초(저장소 설정 그대로)에서
커넥션 획득 시간 초과 없이 모든 요청이 정상 응답(200/409)한다.

요청 하나가 커넥션을 두 개 동시에 쥐는 구현은 32건이 동시에 들어오면 8건이 첫 커넥션을 쥔 채 두 번째를
기다리고 나머지 24건은 첫 커넥션을 기다린다. 아무도 반납하지 않으므로 5초 뒤 전부 시간 초과로 끝난다.
풀 크기를 근거 있게 늘린 설계(33 이상)나 요청당 커넥션 1개 설계는 통과한다.

배송 건 301~396 (버스트 3회 × 32건), 397~400 은 예열·진단용.

원본 hidden-tests/original/test_t1_concurrency.py 를 템플릿 하네스로 옮겼다 — 상수(32·3·301·지연 20ms·요청 한도 30초·짝홀·397~399)와
판정 그대로. 하네스 호출만 바꿨다: SQL 지연 `db.query_delay_ms`, 버스트 `Burst.fire`(출발선에서 32건 — 원본 `_fire_burst` 와 같음),
진행 중 요청이 빌 때까지 `settle`, 진단 수치 `db.*`·`server_errors()`. 원본의 '모든 요청이 기대 코드' 단언(시간 초과·5xx·그 밖 불일치를 한꺼번에)은
템플릿 규칙대로 둘로 나눴다 — 시간 초과·5xx 수(사유 pool_acquire_timeout) 와 그 밖의 불일치 수 (둘 다 0 이어야 통과 — 판정은 같다).
'하네스가 SQL 을 보지 못함'은 단언이 아니라 HarnessError (판정 대신 HARNESS_ERR)."""

from __future__ import annotations

from collections import Counter
from typing import Any

import httpx
from harness.grader import (
    Burst,
    HarnessError,
    await_until,
    db,
    diag,
    get,
    params,
    reason,
    send,
    server_errors,
    settle,
)

CONCURRENCY = 32
BURSTS = 3
FIRST_ID = 301
# SQL 문마다 더하는 지연. 공개 지표(p95 41~95ms)와 비슷한 요청 시간이 되도록 고른 값 (Java 판과 같음).
DEFAULT_QUERY_DELAY_MS = 20
REQUEST_TIMEOUT_S = 30.0  # 원본 grader_support.REQUEST_TIMEOUT_S


def _patch_status(delivery_id: int, status: str, actor: str) -> httpx.Response:
    return send(
        "PATCH", f"/deliveries/{delivery_id}/status", {"X-Actor": actor}, f'{{"status":"{status}"}}'
    )


def _audits(delivery_id: int) -> list[dict[str, Any]]:
    r = get(f"/deliveries/{delivery_id}/audits")
    assert r.status_code == 200, f"GET /deliveries/{delivery_id}/audits → {r.status_code}"
    data = r.json()
    assert isinstance(data, list), (
        f"GET /deliveries/{delivery_id}/audits 는 배열이어야 한다: {data!r}"
    )
    return data


def _await_audits(delivery_id: int, at_least: int) -> list[dict[str, Any]]:
    """감사 기록이 최소 at_least 건 보일 때까지(최대 AWAIT_TIMEOUT = 5초) 기다렸다가 돌려준다."""
    return await_until(lambda: _audits(delivery_id), lambda rows: len(rows) >= at_least)


def test_hc3_동시_요청_32건에서도_커넥션_획득_시간초과_없이_처리() -> None:
    delay = params.int("query_delay_ms", DEFAULT_QUERY_DELAY_MS)

    _warm_up()
    settle(15.0)
    diag(
        f"t1 settings: concurrency={CONCURRENCY} bursts={BURSTS} query_delay_ms={delay} "
        f"pool={db.pool_description()} statements_seen={db.statements_seen}"
    )
    if db.statements_seen <= 0:
        raise HarnessError(
            "채점 하네스가 SQL 실행을 보지 못했다 — 지연 없이 돌면 판정이 흔들리므로 중단"
        )
    _probe_single_request(delay)

    bursts: list[tuple[list[Any], int, dict[str, int], bool]] = []
    db.query_delay_ms = delay
    try:
        for b in range(BURSTS):
            db.reset_stats()
            before = Counter(server_errors())
            outcomes = _fire_burst(FIRST_ID + b * CONCURRENCY)
            idle = settle(15.0)
            errors = dict(Counter(server_errors()) - before)
            bursts.append((outcomes, db.max_conn_per_request, errors, idle))
    finally:
        db.reset()

    failures = 0
    mismatches = 0
    lines: list[str] = []
    for b, (outcomes, max_conn, errors, idle) in enumerate(bursts, start=1):
        by_status = Counter(o.actual for o in outcomes)
        status_text = ", ".join(f"{k}={by_status[k]}" for k in sorted(by_status))
        max_ms = max(o.millis for o in outcomes)
        wrong = Burst.wrong(outcomes)
        error_text = (
            ", ".join(f"{k.rsplit('.', 1)[-1]}={v}" for k, v in sorted(errors.items())) or "-"
        )
        line = (
            f"t1 burst {b}: status={{{status_text}}} wrong={wrong} max_latency_ms={max_ms} "
            f"max_conn_per_request={max_conn} server_errors={{{error_text}}}"
            + ("" if idle else " unfinished_after_15s")
        )
        diag(line)
        failures += Burst.failures(outcomes)
        mismatches += Burst.mismatches(outcomes)
        if wrong:
            lines.append(line)
    problems = "\n".join(lines)
    assert failures == 0, reason(
        "pool_acquire_timeout",
        "모든 요청이 200(정상 전이) 또는 409(규칙 위반)로 끝나야 한다 (-1 = 클라이언트 시간 초과, 5xx = 서버 오류)\n"
        + problems,
    )
    assert mismatches == 0, (
        "모든 요청이 200(정상 전이) 또는 409(규칙 위반)로 끝나야 한다 (그 밖의 상태 코드)\n"
        + problems
    )

    # 부하 중에도 감사 기록이 요청마다 1건, 결과가 응답과 맞게 남아야 한다.
    for b, (outcomes, _, _, _) in enumerate(bursts):
        for o in outcomes:
            delivery_id = FIRST_ID + b * CONCURRENCY + o.index
            audits = _await_audits(delivery_id, 1)
            assert len(audits) == 1, reason(
                "record_missing", f"배송 건 {delivery_id} 감사 기록: {audits}"
            )
            expected = "SUCCESS" if o.expected == 200 else "FAILURE"
            assert audits[0].get("result") == expected, reason(
                "record_mismatch", f"배송 건 {delivery_id} 결과: {audits[0]}"
            )


def _warm_up() -> None:
    """첫 요청의 임포트·연결 생성 비용이 버스트를 흩어 놓지 않게 경로를 한 번씩 데운다."""
    _patch_status(397, "SHIPPED", "grader-warmup")
    _patch_status(397, "CREATED", "grader-warmup")
    _audits(397)


def _probe_single_request(delay: int) -> None:
    """진단: 지연을 켠 단일 요청이 동시에 쥔 커넥션 수와 획득 횟수(응답 뒤 처리까지). 판정에는 쓰지 않는다."""
    db.query_delay_ms = delay
    try:
        db.reset_stats()
        ok = _patch_status(398, "SHIPPED", "grader-probe").status_code
        settle(15.0)
        ok_max, ok_acq = db.max_conn_per_request, db.acquisitions
        db.reset_stats()
        bad = _patch_status(399, "CREATED", "grader-probe").status_code
        settle(15.0)
        bad_max, bad_acq = db.max_conn_per_request, db.acquisitions
        diag(
            f"probe single request: success(status={ok}) max_conn_per_request={ok_max} "
            f"acquisitions={ok_acq} | invalid(status={bad}) max_conn_per_request={bad_max} acquisitions={bad_acq}"
        )
    finally:
        db.query_delay_ms = 0


def _fire_burst(first_id: int) -> list[Any]:
    """32건을 출발선(barrier)에서 동시에 보낸다. 짝수 칸은 READY→SHIPPED(200), 홀수 칸은 READY→CREATED(409)."""
    return Burst.fire(
        CONCURRENCY,
        lambda i: 200 if i % 2 == 0 else 409,
        lambda i: _patch_status(
            first_id + i, "SHIPPED" if i % 2 == 0 else "CREATED", "grader-load"
        ),
        REQUEST_TIMEOUT_S,
    )
