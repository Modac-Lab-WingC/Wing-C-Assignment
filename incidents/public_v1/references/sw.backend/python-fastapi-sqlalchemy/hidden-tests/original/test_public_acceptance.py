"""공개 수용 기준 1~3. 실패한 요청의 결과 값(FAILURE)은 공개 기준에 없으므로 여기서 보지 않는다 — t2 가 본다.
(배송 건 201~210)"""

from __future__ import annotations

import time

from .grader_support import GraderHttp, parse_time


def test_성공한_변경_1건은_감사_기록_1건_성공(grader: GraderHttp) -> None:
    assert grader.patch_status(201, "SHIPPED", "ops-lee").status_code == 200

    audits = grader.await_audits(201, 1)
    assert len(audits) == 1, audits
    a = audits[0]
    assert a.get("actor") == "ops-lee"
    assert a.get("fromStatus") == "READY"
    assert a.get("toStatus") == "SHIPPED"
    assert a.get("result") == "SUCCESS"
    assert a.get("createdAt") is not None
    assert str(a.get("createdAt")).strip() != ""


def test_규칙_위반으로_실패한_요청_1건도_감사_기록_1건(grader: GraderHttp) -> None:
    assert grader.patch_status(202, "CREATED", "ops-lee").status_code == 409

    audits = grader.await_audits(202, 1)
    assert len(audits) == 1, audits
    assert audits[0].get("actor") == "ops-lee"
    assert audits[0].get("fromStatus") == "READY"
    assert audits[0].get("toStatus") == "CREATED"


def test_조회는_배송건_하나의_기록을_최신순으로(grader: GraderHttp) -> None:
    assert grader.patch_status(203, "SHIPPED", "ops-a").status_code == 200
    time.sleep(0.03)
    assert grader.patch_status(203, "DELIVERED", "ops-b").status_code == 200
    time.sleep(0.03)
    assert grader.patch_status(203, "CANCELED", "ops-c").status_code == 409
    assert grader.patch_status(204, "SHIPPED", "ops-other").status_code == 200

    audits = grader.await_audits(203, 3)
    assert [m.get("toStatus") for m in audits] == ["CANCELED", "DELIVERED", "SHIPPED"]
    assert [m.get("actor") for m in audits] == ["ops-c", "ops-b", "ops-a"]

    times = [parse_time(m.get("createdAt")) for m in audits]
    if all(t is not None for t in times):
        for i in range(1, len(times)):
            assert times[i - 1] >= times[i], f"createdAt 최신순: {times}"
