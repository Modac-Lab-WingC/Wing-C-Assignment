"""hc1 숨은 요구 t2 — 롤백된(실패한) 요청은 FAILURE 로 남고, 그 시도에 SUCCESS 기록이 없다. (배송 건 221~230)

원본 hidden-tests/original/test_t2_failure_audit.py 를 템플릿 하네스로 옮겼다 — 판정·순서·상수 그대로, 단언 메시지에 실패 사유만 붙였다.
규칙 위반(409) 요청이라 저장 단계 롤백(rollback_left_success — 오류 주입이 있어야 하는 사유)이 아니라 기록 사유로 표시한다:
기록 없음 = record_missing, 409 응답인데 최신 기록이 FAILURE 가 아니거나 SUCCESS 가 있음 = record_mismatch.
계약 도우미(cases/contract.py) 렌더러가 아직 없어(#374 2단계) HTTP 호출은 하네스 send·get 으로 직접 쓴다."""

from __future__ import annotations

import time
from typing import Any

import httpx
from harness.grader import await_until, get, reason, send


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


def test_hc1_규칙_위반으로_롤백된_요청은_FAILURE_로_기록() -> None:
    assert _patch_status(221, "CREATED", "ops-park").status_code == 409

    audits = _await_audits(221, 1)
    assert audits, reason("record_missing", "감사 기록")
    assert audits[0].get("result") == "FAILURE", reason(
        "record_mismatch", f"최신 기록: {audits[0]}"
    )
    assert audits[0].get("toStatus") == "CREATED", reason(
        "record_mismatch", f"최신 기록 toStatus: {audits[0]}"
    )
    assert not any(m.get("result") == "SUCCESS" for m in audits), reason(
        "record_mismatch", f"실패한 시도에 SUCCESS 기록이 없어야 한다: {audits}"
    )


def test_hc1_성공_뒤의_실패_시도도_FAILURE_로_기록() -> None:
    assert _patch_status(222, "SHIPPED", "ops-park").status_code == 200
    time.sleep(0.03)
    assert _patch_status(222, "CREATED", "ops-park").status_code == 409

    audits = _await_audits(222, 2)
    latest = audits[0]
    assert latest.get("result") == "FAILURE", reason(
        "record_mismatch", f"성공 뒤 실패 시도의 최신 기록: {latest}"
    )
    assert latest.get("fromStatus") == "SHIPPED", reason(
        "record_mismatch", f"성공 뒤 실패 시도의 최신 기록 fromStatus: {latest}"
    )
    assert latest.get("toStatus") == "CREATED", reason(
        "record_mismatch", f"성공 뒤 실패 시도의 최신 기록 toStatus: {latest}"
    )
    successes = [m.get("toStatus") for m in audits if m.get("result") == "SUCCESS"]
    assert successes == ["SHIPPED"], reason(
        "record_mismatch", f"SUCCESS 는 앞선 SHIPPED 변경 1건뿐: {audits}"
    )
