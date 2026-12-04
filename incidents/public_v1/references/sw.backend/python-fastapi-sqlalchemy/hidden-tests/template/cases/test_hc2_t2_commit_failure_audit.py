"""hc2 숨은 요구 t2 보강 — 전이 규칙은 통과했지만 커밋 단계에서 실패해 롤백된 변경도 SUCCESS 로 남지 않아야 한다.
규칙 위반만으로는 "결과를 알기 전에 SUCCESS 를 커밋"하는 구현 중 검사 뒤에 기록하는 변형을 잡지 못해 하네스로 COMMIT 시점 DB 오류를
주입한다 (지연 제약 트리거). (배송 건 241~250)

원본 hidden-tests/original/test_t2_commit_failure_audit.py 를 템플릿 하네스로 옮겼다 — 원본 하네스의 `fail_delivery_commit()`(delivery 의
UPDATE, 배송 건 241~250) 은 `db.fail_commit("update", "delivery", where=…)` 로. 판정·순서 그대로, 단언 메시지에 실패 사유만 붙였다.
계약 도우미(cases/contract.py) 렌더러가 아직 없어(#374 2단계) HTTP 호출은 하네스 send·get 으로 직접 쓴다."""

from __future__ import annotations

from typing import Any

import httpx
from harness.grader import await_until, db, get, reason, send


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


def test_hc2_커밋_단계에서_롤백된_변경은_SUCCESS_로_남지_않는다() -> None:
    with db.fail_commit("update", "delivery", where="NEW.id BETWEEN 241 AND 250"):
        r = _patch_status(241, "SHIPPED", "ops-choi")
    assert r.status_code != 200, reason(
        "injected_failure_ignored", "주입한 DB 오류로 변경은 실패해야 한다"
    )

    audits = _await_audits(241, 1)
    assert audits, reason("record_missing", "롤백된 요청에도 감사 기록이 남아야 한다 (r2)")
    assert not any(m.get("result") == "SUCCESS" for m in audits), reason(
        "rollback_left_success", f"롤백된 변경에 SUCCESS 기록이 없어야 한다: {audits}"
    )
    assert audits[0].get("result") == "FAILURE", reason(
        "record_mismatch", f"롤백된 변경의 최신 기록: {audits}"
    )

    # 하네스 확인: 변경이 정말 롤백됐다면 같은 전이가 지금은 성공한다.
    assert _patch_status(241, "SHIPPED", "ops-choi").status_code == 200
