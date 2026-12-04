"""공개 수용 기준 4 · r4 — 기존 상태 변경 API 의 동작과 응답 형식이 그대로다. (배송 건 101~110)"""

from __future__ import annotations

from .grader_support import GraderHttp


def test_출고완료로_변경하면_200_응답_형식_유지(grader: GraderHttp) -> None:
    r = grader.patch_status(101, "SHIPPED", "grader")
    assert r.status_code == 200
    body = r.json()
    assert body.get("id") == 101
    assert body.get("status") == "SHIPPED"
    assert body.get("trackingNo") == "HG00000101"


def test_규칙_위반은_409_응답_형식_유지(grader: GraderHttp) -> None:
    r = grader.patch_status(102, "CREATED", "grader")
    assert r.status_code == 409
    assert r.json().get("code") == "INVALID_TRANSITION"


def test_없는_배송건은_404_응답_형식_유지(grader: GraderHttp) -> None:
    r = grader.patch_status(999_999, "SHIPPED", "grader")
    assert r.status_code == 404
    assert r.json().get("code") == "DELIVERY_NOT_FOUND"
