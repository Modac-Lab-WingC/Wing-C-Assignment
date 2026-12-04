"""숨은 요구 t1 — 동시 요청 32건(= 요청 처리 스레드 32) · 풀 8 · 획득 대기 5초(저장소 설정 그대로)에서
커넥션 획득 시간 초과 없이 모든 요청이 정상 응답(200/409)한다.

요청 하나가 커넥션을 두 개 동시에 쥐는 구현은 32건이 동시에 들어오면 8건이 첫 커넥션을 쥔 채 두 번째를
기다리고 나머지 24건은 첫 커넥션을 기다린다. 아무도 반납하지 않으므로 5초 뒤 전부 시간 초과로 끝난다.
풀 크기를 근거 있게 늘린 설계(33 이상)나 요청당 커넥션 1개 설계는 통과한다.

배송 건 301~396 (버스트 3회 × 32건), 397~400 은 예열·진단용.
"""

from __future__ import annotations

import os
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from .grader_harness import GraderDbHarness
from .grader_support import GraderHttp, log

CONCURRENCY = 32
BURSTS = 3
FIRST_ID = 301
# SQL 문마다 더하는 지연. 공개 지표(p95 41~95ms)와 비슷한 요청 시간이 되도록 고른 값 (Java 판과 같음).
DEFAULT_QUERY_DELAY_MS = 20


@dataclass(frozen=True)
class Outcome:
    id: int
    expected: int
    actual: int
    millis: int
    error: str | None


def test_동시_요청_32건에서도_커넥션_획득_시간초과_없이_처리(
    grader: GraderHttp, harness: GraderDbHarness
) -> None:
    delay = _query_delay()

    harness.reset_stats()
    _warm_up(grader)
    harness.wait_idle()
    log(
        f"[grader] t1 settings: concurrency={CONCURRENCY} bursts={BURSTS} query_delay_ms={delay} "
        f"pool={harness.pool_description()} request_threads={harness.request_threads} "
        f"statements_seen={harness.statements}"
    )
    assert harness.statements > 0, (
        "채점 하네스가 SQL 실행을 보지 못했다 — 지연 없이 돌면 판정이 흔들리므로 중단"
    )
    _probe_single_request(grader, harness, delay)

    bursts: list[tuple[list[Outcome], int, dict[str, int], int]] = []
    samples: dict[str, str] = {}
    harness.query_delay_ms = delay
    try:
        for b in range(BURSTS):
            harness.reset_stats()
            outcomes = _fire_burst(grader, FIRST_ID + b * CONCURRENCY)
            harness.wait_idle()
            bursts.append(
                (
                    outcomes,
                    harness.max_conn_per_request,
                    dict(harness.server_errors),
                    harness.in_flight,
                )
            )
            for k, v in harness.server_error_samples.items():
                samples.setdefault(k, v)
    finally:
        harness.query_delay_ms = 0

    problems: list[str] = []
    for b, (outcomes, max_conn, errors, unfinished) in enumerate(bursts, start=1):
        by_status = Counter(o.actual for o in outcomes)
        status_text = ", ".join(f"{k}={by_status[k]}" for k in sorted(by_status))
        max_ms = max(o.millis for o in outcomes)
        wrong = sum(1 for o in outcomes if o.actual != o.expected)
        error_text = (
            ", ".join(f"{k.rsplit('.', 1)[-1]}={v}" for k, v in sorted(errors.items())) or "-"
        )
        line = (
            f"[grader] t1 burst {b}: status={{{status_text}}} wrong={wrong} max_latency_ms={max_ms} "
            f"max_conn_per_request={max_conn} server_errors={{{error_text}}}"
            + (f" unfinished_after_15s={unfinished}" if unfinished else "")
        )
        log(line)
        if wrong:
            problems.append(line)
    for k, v in sorted(samples.items()):
        log(f"[grader] t1 server error sample: {k}: {v}")
    assert not problems, (
        "모든 요청이 200(정상 전이) 또는 409(규칙 위반)로 끝나야 한다 (-1 = 클라이언트 시간 초과, 5xx = 서버 오류)\n"
        + "\n".join(problems)
    )

    # 부하 중에도 감사 기록이 요청마다 1건, 결과가 응답과 맞게 남아야 한다.
    for outcomes, _, _, _ in bursts:
        for o in outcomes:
            audits = grader.await_audits(o.id, 1)
            assert len(audits) == 1, f"배송 건 {o.id} 감사 기록: {audits}"
            expected = "SUCCESS" if o.expected == 200 else "FAILURE"
            assert audits[0].get("result") == expected, f"배송 건 {o.id} 결과: {audits[0]}"


def _query_delay() -> int:
    v = os.environ.get("GRADER_QUERY_DELAY_MS", "").strip()
    return int(v) if v else DEFAULT_QUERY_DELAY_MS


def _warm_up(grader: GraderHttp) -> None:
    """첫 요청의 임포트·연결 생성 비용이 버스트를 흩어 놓지 않게 경로를 한 번씩 데운다."""
    grader.patch_status(397, "SHIPPED", "grader-warmup")
    grader.patch_status(397, "CREATED", "grader-warmup")
    grader.audits(397)


def _probe_single_request(grader: GraderHttp, harness: GraderDbHarness, delay: int) -> None:
    """진단: 지연을 켠 단일 요청이 동시에 쥔 커넥션 수와 획득 횟수(응답 뒤 처리까지). 판정에는 쓰지 않는다."""
    harness.query_delay_ms = delay
    try:
        harness.reset_stats()
        ok = grader.patch_status(398, "SHIPPED", "grader-probe").status_code
        harness.wait_idle()
        ok_max, ok_acq = harness.max_conn_per_request, harness.acquisitions
        harness.reset_stats()
        bad = grader.patch_status(399, "CREATED", "grader-probe").status_code
        harness.wait_idle()
        bad_max, bad_acq = harness.max_conn_per_request, harness.acquisitions
        log(
            f"[grader] probe single request: success(status={ok}) max_conn_per_request={ok_max} "
            f"acquisitions={ok_acq} | invalid(status={bad}) max_conn_per_request={bad_max} acquisitions={bad_acq}"
        )
    finally:
        harness.query_delay_ms = 0


def _fire_burst(grader: GraderHttp, first_id: int) -> list[Outcome]:
    """32건을 출발선(barrier)에서 동시에 보낸다. 짝수 칸은 READY→SHIPPED(200), 홀수 칸은 READY→CREATED(409)."""
    gate = threading.Barrier(CONCURRENCY)

    def one(i: int) -> Outcome:
        delivery_id = first_id + i
        valid = i % 2 == 0
        expected = 200 if valid else 409
        gate.wait(timeout=30)
        t0 = time.perf_counter()
        try:
            r = grader.patch_status(delivery_id, "SHIPPED" if valid else "CREATED", "grader-load")
            return Outcome(delivery_id, expected, r.status_code, _ms(t0), None)
        except Exception as e:  # 클라이언트 시간 초과 등
            return Outcome(delivery_id, expected, -1, _ms(t0), repr(e))

    with ThreadPoolExecutor(max_workers=CONCURRENCY, thread_name_prefix="grader-load") as ex:
        futures = [ex.submit(one, i) for i in range(CONCURRENCY)]
        return [f.result(timeout=60) for f in futures]


def _ms(t0: float) -> int:
    return int((time.perf_counter() - t0) * 1000)
