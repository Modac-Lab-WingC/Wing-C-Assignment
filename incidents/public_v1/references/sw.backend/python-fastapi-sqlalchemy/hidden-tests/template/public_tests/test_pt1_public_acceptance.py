"""pt1 공개 수용 기준 1~3 — 원본 hidden-tests/original/test_public_acceptance.py 를 템플릿 하네스로 옮겼다 (판정·상수 그대로).
실패한 요청의 결과 값(FAILURE)은 공개 기준에 없으므로 여기서 보지 않는다 — t2(hc1)가 본다. (배송 건 201~210)

계약 도우미(public_tests/contract.py) 렌더러가 아직 없어(#374 2단계) HTTP 호출은 하네스 send·get 으로 직접 쓴다."""

from __future__ import annotations

import time
from typing import Any

import httpx
from harness.grader import await_until, get, parse_time, send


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


def test_pt1_성공한_변경_1건은_감사_기록_1건_성공() -> None:
    assert _patch_status(201, "SHIPPED", "ops-lee").status_code == 200

    audits = _await_audits(201, 1)
    assert len(audits) == 1, audits
    a = audits[0]
    assert a.get("actor") == "ops-lee"
    assert a.get("fromStatus") == "READY"
    assert a.get("toStatus") == "SHIPPED"
    assert a.get("result") == "SUCCESS"
    assert a.get("createdAt") is not None
    assert str(a.get("createdAt")).strip() != ""


def test_pt1_규칙_위반으로_실패한_요청_1건도_감사_기록_1건() -> None:
    assert _patch_status(202, "CREATED", "ops-lee").status_code == 409

    audits = _await_audits(202, 1)
    assert len(audits) == 1, audits
    assert audits[0].get("actor") == "ops-lee"
    assert audits[0].get("fromStatus") == "READY"
    assert audits[0].get("toStatus") == "CREATED"


def test_pt1_조회는_배송건_하나의_기록을_최신순으로() -> None:
    assert _patch_status(203, "SHIPPED", "ops-a").status_code == 200
    time.sleep(0.03)
    assert _patch_status(203, "DELIVERED", "ops-b").status_code == 200
    time.sleep(0.03)
    assert _patch_status(203, "CANCELED", "ops-c").status_code == 409
    assert _patch_status(204, "SHIPPED", "ops-other").status_code == 200

    audits = _await_audits(203, 3)
    assert [m.get("toStatus") for m in audits] == ["CANCELED", "DELIVERED", "SHIPPED"]
    assert [m.get("actor") for m in audits] == ["ops-c", "ops-b", "ops-a"]

    times = [parse_time(m.get("createdAt")) for m in audits]
    if all(t is not None for t in times):
        for i in range(1, len(times)):
            assert times[i - 1] >= times[i], f"createdAt 최신순: {times}"  # type: ignore[operator]
