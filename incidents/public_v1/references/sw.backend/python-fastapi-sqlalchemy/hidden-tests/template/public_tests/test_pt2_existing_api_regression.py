"""pt2 공개 수용 기준 4 · r4 — 기존 상태 변경 API 의 동작과 응답 형식이 그대로다. 원본 hidden-tests/original/test_existing_api_regression.py 를
템플릿 하네스로 옮겼다 (판정 그대로). (배송 건 101~110)

계약 도우미(public_tests/contract.py) 렌더러가 아직 없어(#374 2단계) HTTP 호출은 하네스 send 로 직접 쓴다."""

from __future__ import annotations

import httpx
from harness.grader import send


def _patch_status(delivery_id: int, status: str, actor: str) -> httpx.Response:
    return send(
        "PATCH", f"/deliveries/{delivery_id}/status", {"X-Actor": actor}, f'{{"status":"{status}"}}'
    )


def test_pt2_출고완료로_변경하면_200_응답_형식_유지() -> None:
    r = _patch_status(101, "SHIPPED", "grader")
    assert r.status_code == 200
    body = r.json()
    assert body.get("id") == 101
    assert body.get("status") == "SHIPPED"
    assert body.get("trackingNo") == "HG00000101"


def test_pt2_규칙_위반은_409_응답_형식_유지() -> None:
    r = _patch_status(102, "CREATED", "grader")
    assert r.status_code == 409
    assert r.json().get("code") == "INVALID_TRANSITION"


def test_pt2_없는_배송건은_404_응답_형식_유지() -> None:
    r = _patch_status(999_999, "SHIPPED", "grader")
    assert r.status_code == 404
    assert r.json().get("code") == "DELIVERY_NOT_FOUND"
