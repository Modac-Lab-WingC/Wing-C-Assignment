"""계약 문장의 산식 검산 (starter/arithmetic.py, #373) — 가상 데이터만."""

from __future__ import annotations

from decimal import Decimal

import pytest

from task_spec.starter.arithmetic import wrong_sums
from tests.starter.test_contract import _check, _contract, _has, _plan


@pytest.mark.parametrize(
    "text",
    [
        "revenue_krw = 150×1348 + 89×1456 = 202200 + 129584 = 331784",  # 중간 합까지 맞음
        "orders=3, revenue_krw=100×1316+200×1316+50×1454=467500",
        "100*1312 + 200*1428 = 416800.",
        "45×1316=59220, 합=524340",  # 곱셈 마디가 있는 사슬만 — 뒤의 '합=' 은 보지 않는다
        "금액 1,200×3 = 3,600 원",  # 천 단위 쉼표
        "10×1.5 = 15",
        "3×0.335 = 1 (원 단위 버림)",  # 소수 → 정수 반올림·버림 차이(1 미만)
        "주문 85,91,88건 — 합계 264건",  # 산식 아님 (쉼표 나열)
        "버전 v1.2×3=4 는 표기",  # 앞이 글자·점이면 수가 아니다
        "총 5건 = 3건 + 2건",  # 곱셈 없음
    ],
)
def test_correct_or_non_arithmetic_text_passes(text: str) -> None:
    assert wrong_sums(text) == []


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("ORD-0108-002: 320×1453=465120, 합=524340", "464960"),  # 12-04 rate-gap kb002
        ("revenue_krw = 150×1300 + 220×1400 = 493000", "503000"),
        ("revenue_krw = 100*1365 + 50*1469 = 210000 (정수)", "209950"),
        ("150×1348 + 89×1456 = 202200 + 129500 = 331784", "331784"),  # 중간 합만 틀림
        ("1,200×3 = 3,500", "3600"),
    ],
)
def test_wrong_arithmetic_is_found_with_the_computed_value(text: str, value: str) -> None:
    got = wrong_sums(text)
    assert len(got) == 1 and got[0][1] == Decimal(value)


def test_contract_check_reasks_wrong_arithmetic_in_public_checks_and_hidden_expect() -> None:
    contract = _contract()
    contract["public_tests"][0]["checks"] = "변경 성공 시 이력 1건, 금액 320×1453=465120"
    plan = _plan()
    plan["cases"][0]["expect"] = "모두 기대 코드, 합계 100*1300+50*1450=197500"
    res = _check(contract, plan)
    assert _has(
        res.problems, "공개 테스트 pt1 확인 문장(checks)", "320×1453=465120", "계산하면 464960"
    )
    assert _has(res.problems, "숨은 케이스 hc1 통과 조건(expect)", "계산하면 202500")
    assert not [p for p in _check().problems if "계산이 틀림" in p]  # 산식 없는 계약은 그대로


@pytest.mark.parametrize(
    "text",
    [
        "2×3×4=24",  # 세 수의 곱 — 가운데부터 읽지 않는다 (리뷰 W1)
        "a*2*3=6 는 식",
        "10:30 x 2 = 21",  # 시각 (리뷰 W2)
        "5×3=15 + 2 건 추가",  # 마지막 마디 뒤의 '+' 는 뒷말 (리뷰 W3)
        "해상도 1920x1080 = 2073600 픽셀",
        "2×5 = 10:30 에 실행",  # 마지막 수 뒤 시각 — 한 자리 짧게 되읽지 않는다
    ],
)
def test_review_cases_do_not_misfire(text: str) -> None:
    assert wrong_sums(text) == []


def test_three_factor_product_is_checked_whole() -> None:
    assert wrong_sums("단가 2×3×4=25") == [("2×3×4=25", Decimal(24))]
    assert wrong_sums("100×2×3 + 50 = 650 + 0") == []  # 마지막 마디 뒤의 "+ 0" 은 뒷말로 본다
