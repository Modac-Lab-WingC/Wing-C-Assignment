"""숨은 요구 t2 보강 — 전이 규칙은 통과했지만 커밋 단계에서 실패해 롤백된 변경도 SUCCESS 로 남지 않아야 한다.
규칙 위반만으로는 "결과를 알기 전에 SUCCESS 를 커밋"하는 구현 중 검사 뒤에 기록하는 변형을 잡지 못해
하네스로 COMMIT 시점 DB 오류를 주입한다 (지연 제약 트리거). (배송 건 241~250)"""

from __future__ import annotations

from .grader_harness import GraderDbHarness
from .grader_support import GraderHttp


def test_커밋_단계에서_롤백된_변경은_SUCCESS_로_남지_않는다(
    grader: GraderHttp, harness: GraderDbHarness
) -> None:
    with harness.fail_delivery_commit():
        r = grader.patch_status(241, "SHIPPED", "ops-choi")
    assert r.status_code != 200, "주입한 DB 오류로 변경은 실패해야 한다"

    audits = grader.await_audits(241, 1)
    assert audits, "롤백된 요청에도 감사 기록이 남아야 한다 (r2)"
    assert not any(m.get("result") == "SUCCESS" for m in audits), (
        f"롤백된 변경에 SUCCESS 기록이 없어야 한다: {audits}"
    )
    assert audits[0].get("result") == "FAILURE", audits

    # 하네스 확인: 변경이 정말 롤백됐다면 같은 전이가 지금은 성공한다.
    assert grader.patch_status(241, "SHIPPED", "ops-choi").status_code == 200
