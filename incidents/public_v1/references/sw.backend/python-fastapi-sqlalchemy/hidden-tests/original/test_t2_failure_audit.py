"""숨은 요구 t2 — 롤백된(실패한) 요청은 FAILURE 로 남고, 그 시도에 SUCCESS 기록이 없다. (배송 건 221~230)"""

from __future__ import annotations

import time

from .grader_support import GraderHttp


def test_규칙_위반으로_롤백된_요청은_FAILURE_로_기록(grader: GraderHttp) -> None:
    assert grader.patch_status(221, "CREATED", "ops-park").status_code == 409

    audits = grader.await_audits(221, 1)
    assert audits, "감사 기록"
    assert audits[0].get("result") == "FAILURE", f"최신 기록: {audits[0]}"
    assert audits[0].get("toStatus") == "CREATED", f"최신 기록: {audits[0]}"
    assert not any(m.get("result") == "SUCCESS" for m in audits), (
        f"실패한 시도에 SUCCESS 기록이 없어야 한다: {audits}"
    )


def test_성공_뒤의_실패_시도도_FAILURE_로_기록(grader: GraderHttp) -> None:
    assert grader.patch_status(222, "SHIPPED", "ops-park").status_code == 200
    time.sleep(0.03)
    assert grader.patch_status(222, "CREATED", "ops-park").status_code == 409

    audits = grader.await_audits(222, 2)
    latest = audits[0]
    assert latest.get("result") == "FAILURE", f"최신 기록: {latest}"
    assert latest.get("fromStatus") == "SHIPPED", f"최신 기록: {latest}"
    assert latest.get("toStatus") == "CREATED", f"최신 기록: {latest}"
    successes = [m.get("toStatus") for m in audits if m.get("result") == "SUCCESS"]
    assert successes == ["SHIPPED"], f"SUCCESS 는 앞선 SHIPPED 변경 1건뿐: {audits}"
