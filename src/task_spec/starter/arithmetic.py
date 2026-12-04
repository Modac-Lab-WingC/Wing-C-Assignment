"""계약 문장의 산식 검산 (#373) — 공개 테스트 `checks`·숨은 케이스 `scenario`·`expect` 에 적힌 곱셈 산식 사슬을 계산해 맞지 않으면 재요청.

2026-12-04 rate-gap 알파: 계약이 `320×1453=465120` 으로 적어(맞는 값 464960) 공개 테스트가 그 숫자를 단언했고, 맞게 계산한 구현 셋이 모두
그 테스트에서 떨어졌다. 저장 계약 109개의 곱셈 산식 21개 중 5개가 틀렸다 (모두 통화 환산 재료). LLM 호출 없음.

곱셈이 하나 이상 든 덧셈 사슬(`a×b + c×d (+ e) = 값 (= 값 + 값 …)`)에만 건다 — 산식 꼴이 아닌 숫자(기대 건수·합계만 적은 것)는 검산할 수 없어
보지 않는다. 등호 뒤 마디(합 또는 수)마다 왼쪽 값과 같아야 한다. 왼쪽이 정수가 아니고 오른쪽이 정수면 반올림·버림 차이(1 미만)는 둔다.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

from task_spec.schemas.build import HiddenPlan, TaskContract

# 수 — 쉼표는 세 자리 묶음일 때만 천 단위 구분 (starter/contract.py `_TOK_NUM` 과 같은 규칙, #332 T-F5 — '85,91,88건' 은 나열)
_NUM = r"(?:\d{1,3}(?:,\d{3})+(?![\d,]\d)|\d+)(?:\.\d+)?"
_TIMES = r"\s*[×xX*]\s*"
_TERM = rf"{_NUM}(?:{_TIMES}{_NUM})+"  # 인수 둘 이상 (단가×수량×일수)
_ADDEND = rf"(?:{_TERM}|{_NUM})"
# 왼쪽: 곱셈 마디로 시작하는 덧셈 사슬. 오른쪽: '=' 로 이은 마디 — 중간 마디는 수 또는 수의 합(뒤에 '=' 가 다시 올 때만), 마지막 마디는
# 수 하나 ('5×3=15 + 2' 의 '+ 2' 는 뒷말일 수 있다 — 리뷰 W3). 앞이 글자·숫자·점·곱셈 기호·쌍점이면 수가 아니다 (p50, v1.2, 2×3×4 의
# 가운데, 10:30 의 30 — 리뷰 W1·W2). 마지막 수 뒤에 숫자나 쌍점·점·쉼표와 숫자가 이어지면(시각·버전·나열) 산식이 아니다 — 숫자를 막지
# 않으면 '= 10:30' 을 한 자리 짧게 '= 1' 로 되읽는다
_LEAD = r"(?<![A-Za-z0-9.\-_/×*:])"
_CHAIN = re.compile(
    rf"{_LEAD}(?P<lhs>{_TERM}(?:\s*\+\s*{_ADDEND})*)"
    rf"(?P<rhs>(?:\s*=\s*{_NUM}(?:\s*\+\s*{_NUM})*(?=\s*=))*\s*=\s*{_NUM})(?!\d|[:.,]\d)"
)
_FACTOR = re.compile(_NUM)


def _num(text: str) -> Decimal:
    return Decimal(text.replace(",", ""))


def _sum(expr: str) -> Decimal:
    total = Decimal(0)
    for part in re.split(r"\s*\+\s*", expr.strip()):
        product = Decimal(1)
        for factor in _FACTOR.findall(part):  # 마디의 인수를 모두 곱한다 (수 하나면 그 수)
            product *= _num(factor)
        total += product
    return total


def _close(left: Decimal, right: Decimal) -> bool:
    if left == right:
        return True
    # 왼쪽이 소수, 오른쪽이 정수 — 반올림·버림 (정수 원화 등)
    return (
        left != left.to_integral_value()
        and right == right.to_integral_value()
        and abs(left - right) < 1
    )


def wrong_sums(text: str) -> list[tuple[str, Decimal]]:
    """글 속 산식 사슬 중 맞지 않는 것 — (산식 글, 계산한 값). 산식이 없거나 모두 맞으면 빈 목록."""
    out: list[tuple[str, Decimal]] = []
    for m in _CHAIN.finditer(text):
        try:
            left = _sum(m["lhs"])
            sides = [_sum(s) for s in re.split(r"\s*=\s*", m["rhs"].strip()) if s.strip()]
        except (InvalidOperation, TypeError):  # 수로 읽을 수 없는 꼴 — 산식이 아니다
            continue
        if not all(_close(left, s) for s in sides):
            out.append((" ".join(m.group(0).split()), left))
    return out


def _shown(value: Decimal) -> str:
    return format(value.normalize(), "f") if value != value.to_integral_value() else str(int(value))


def arithmetic_problems(contract: TaskContract, plan: HiddenPlan) -> list[str]:
    """계약 재요청 사유 — 공개 테스트 확인 문장·숨은 케이스 장면·통과 조건의 틀린 산식. 테스트 생성기가 그 숫자를 그대로 단언하면
    맞게 만든 구현이 모두 떨어진다 (#373)."""
    where = [
        (f"공개 테스트 {t.test_id} 확인 문장(checks)", t.checks) for t in contract.public_tests
    ]
    for c in plan.cases:
        where += [
            (f"숨은 케이스 {c.case_id} 장면(scenario)", c.scenario),
            (f"숨은 케이스 {c.case_id} 통과 조건(expect)", c.expect),
        ]
    return [
        f"{label}의 계산이 틀림: {expr} — 계산하면 {_shown(value)}. 기대값을 다시 계산하고 그 값을 쓰는 다른 문장(합계 등)도 함께 고친다"
        for label, text in where
        for expr, value in wrong_sums(text)
    ]
