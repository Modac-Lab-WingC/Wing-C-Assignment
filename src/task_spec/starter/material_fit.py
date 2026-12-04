"""재료 거름 — 재료 칸 가운데 이 템플릿의 채점 장치가 다룰 수 없는 것을 뺀다 (#352 S-F14 빈틈, LLM 0).

공개 재료는 사람이 템플릿에 맞춰 써서 문제가 없었지만, 인터뷰가 만든 재료(LLM)는 그 칸이 그대로 계약까지 가 계약이 멈췄다
(2026-11-30 인터뷰 공고 끝까지 평가 — data/eval/analysis/2026-11-30-interview-quality/gap_s-f14.md):
- 숨은 채점 장치를 조절값으로 나열 (Java `bursts`) → 계약 입력이 지원자가 자료에서 찾을 운영 수치로 올려, 어떤 명세로도 통과할 수 없었다.
- 항목별 실패 지정(`fault_by="item"`)을 TypeScript 가 아닌 템플릿에 → 명세가 실패 지정을 넣고 계약이 옮기라 했지만, 실패 지정
  도우미(failHcN)는 TypeScript 숨은 테스트에만 있다 (starter/hidden_helpers.render_contract_case).
새 인터뷰 재료(interview.task.fit_seed_to_template)·다시 쓰는 회사 재료(인터뷰 재사용·일반 파이프라인)·계약 입력(nodes/starter/
plan_contract) 이 같은 판정을 쓴다 — 계약 입력에서 거르면 이미 등록된 재료·승인된 명세도 걸러진다. 막지 않고 뺀 것을 표시로 남긴다.

재료 v3 (#351 순서 3) 도우미도 여기 둔다 — 템플릿에서 결정적으로 계산하는 조절값 역할(harness_roles, 재료 생성 입력)과 재료 근거
규칙(harness_rules)의 알려진 표기 검사(unknown_rule_terms, 새 인터뷰 재료 맞춤).
"""

from __future__ import annotations

import re

from task_spec.schemas import FeatureSeed, TaskItem
from task_spec.schemas.incident import HarnessRule
from task_spec.schemas.template import TemplateManifest
from task_spec.starter.contract import param_unit
from task_spec.starter.feasibility import names as condition_names
from task_spec.starter.interface import FLAG_NO_INTERFACE
from task_spec.starter.templates import is_java, is_python

FLAG_MATERIAL_FIT = "재료 거름: "  # 계약 입력·일반 파이프라인 회사 사례의 검토 표시 머리 (인터뷰 맞춤은 '기능형 재료 맞춤: ')

# 조절값 역할 (재료 v3 입력 harness_roles) — 프롬프트 v3 가 이 말로 나열할 것(운영 값·고른 사유의 성립 조건 값)과 나열하지 않을 것(채점
# 장치·빌드 실험값·숨김 값)을 가른다 (prompts/interview_feature_seed/v3.md). 말을 바꾸면 v3.md 지시와 어긋난다 — 새 판과 함께 바꾼다
ROLE_DEVICE = "채점 장치 — 나열 금지"
ROLE_VISIBLE = "운영 값"
ROLE_CONDITION = "성립 조건 값"
ROLE_TUNE = "빌드 실험값"
ROLE_HIDDEN = "숨김 값"
NO_PARAMS = "(없음)"


def hidden_devices(m: TemplateManifest) -> set[str]:
    """숨은 장치 — 지원자에게 보이지 않고 기본값이 있는 조절값 (예: bursts 반복 수). 재료와 무관한 템플릿 것이라 코드가 기본값으로 채운다."""
    return {p.name for p in m.harness_params if not p.visible and p.default is not None}


def unused_devices(m: TemplateManifest) -> set[str]:
    """숨은 장치 가운데 어느 실패 사유의 성립 조건·실험 조절값(tunes)도 쓰지 않는 것 — 재료가 나열해도 지원자가 자료에서 찾을 운영
    수치가 될 수 없다 (Java v6: bursts). 사유가 쓰는 장치(query_delay_ms 등)는 재료 나열을 따른다 [확정: 2026-11-30 사용자 — b1]."""
    used = {n for r in m.failure_reasons for f in r.feasible for n in condition_names(f.when)} | {
        n for r in m.failure_reasons for n in r.tunes
    }
    return hidden_devices(m) - used


def param_roles(m: TemplateManifest) -> dict[str, list[str]]:
    """조절값마다 역할 (LLM 0, 템플릿 조절값 순서). 한 이름에 여럿이면 운영 값 → 성립 조건 값 → 빌드 실험값 순으로 함께 둔다.
    - 채점 장치: 어느 사유도 쓰지 않는 숨은 장치 (unused_devices — 재료 거름이 뺀다). 다른 역할이 붙지 않는다
    - 운영 값: 지원자에게 보이는 값 (visible — 계약이 명세 자료의 근거로 값을 확인한다)
    - 성립 조건 값(<사유>): 그 사유의 성립 조건(feasible.when)에 나오는 이름
    - 빌드 실험값(<사유>): 그 사유를 재현하려고 빌드가 실험으로 맞추는 값 (tunes — 계약이 넣으면 코드가 뺀다, #301)
    - 숨김 값: 그 밖
    재료가 숨은 채점 장치·실험값을 지원자가 찾을 운영 수치로 나열해 계약이 멈췄다 (S-F14 Java bursts·query_delay_ms —
    data/eval/analysis/2026-11-30-interview-quality/gap_java_harness.md §5·§6-a). 사유별로 필요한 운영 값 메타(M17)는 템플릿에 없어
    역할로 근사한다 — 갱신 손실의 concurrency 처럼 성립 조건 밖 운영 값은 '운영 값' 으로만 보인다."""
    devices = unused_devices(m)
    out: dict[str, list[str]] = {}
    for p in m.harness_params:
        if p.name in devices:
            out[p.name] = [ROLE_DEVICE]
            continue
        roles = [ROLE_VISIBLE] if p.visible else []
        conditions = [
            r.code
            for r in m.failure_reasons
            if any(p.name in condition_names(f.when) for f in r.feasible)
        ]
        if conditions:
            roles.append(f"{ROLE_CONDITION}({', '.join(conditions)})")
        if tunes := [r.code for r in m.failure_reasons if p.name in r.tunes]:
            roles.append(f"{ROLE_TUNE}({', '.join(tunes)})")
        out[p.name] = roles or [ROLE_HIDDEN]
    return out


def harness_roles(m: TemplateManifest) -> str:
    """재료 v3 입력 칸 harness_roles — 조절값마다 '- 이름: 역할 · 역할' 한 줄. 조절값이 없는 템플릿(React)은 '(없음)'."""
    lines = [f"- {name}: {' · '.join(roles)}" for name, roles in param_roles(m).items()]
    return "\n".join(lines) or NO_PARAMS


def supports_item_faults(m: TemplateManifest) -> bool:
    """항목별 실패 지정(숨은 케이스의 failHcN 도우미)을 걸 수 있는 템플릿 — 숨은 테스트 도우미를 그리는 갈래와 같게 판정한다
    (starter/hidden_helpers.render_contract_case: Python → contract.py(데이터 명령·파일 판, FastAPI HTTP 판 #374), Java → Java 도우미,
    그 밖 → TypeScript 도우미에만 실패 지정). Java·FastAPI 의 실패 주입은 DB 문장·커밋 실패(사유 injected_failure_ignored 등)라 요청 항목별
    실패와 다르고, 데이터(Python)는 파일 입출력만 다룬다.
    새 언어 템플릿을 더하면 그 갈래와 함께 고친다."""
    return not is_java(m) and not is_python(m)


def no_interface_flags(m: TemplateManifest) -> list[str]:
    """재료 인터페이스가 없을 때의 표시 — 파일을 다루는 템플릿에만 (starter/interface.interface_problems 와 같은 조건). 인터뷰·회사 재료는
    인터페이스를 가질 수 없어(공개 재료 파일에만 있음) 계약이 명령·입출력 파일을 LLM 으로 정한다."""
    return [FLAG_NO_INTERFACE] if "file" in m.interfaces else []


def fit_capability(seed: FeatureSeed, m: TemplateManifest) -> tuple[FeatureSeed, list[str]]:
    """이 템플릿이 다룰 수 없는 재료 칸을 뺀 재료와 뺀 것(검토 표시 문장 — 머리말은 부르는 쪽이 붙인다).
    - 숨은 장치(unused_devices)를 harness 에서 뺀다 — 그 이름의 근거 규칙·메모도 함께 (harness_rules ⊆ harness). 재료가 규칙을 적었어도
      뺀다: 숨은 장치는 지원자가 자료에서 찾을 운영 수치가 될 수 없고, 인터뷰 재료의 규칙은 LLM 이 쓴 것이다 (반박 검토 M1).
      하나뿐인 조절값을 빼면 []('필요한 조절값 없음')이 된다 — None('템플릿 필수값 전부')은 사유와 맞지 않는 값을 요구해 맞춤이 거절하는 꼴.
    - TypeScript 가 아닌 템플릿이면 fault_by 를 뺀다 — 명세는 fault_by 가 없으면 실패 지정을 넣지 않는다 (spec/feature)."""
    update: dict[str, object] = {}
    notes: list[str] = []
    if seed.harness:
        drop = [h for h in seed.harness if h in unused_devices(m)]
        if drop:
            update["harness"] = [h for h in seed.harness if h not in drop]
            update["harness_rules"] = {k: v for k, v in seed.harness_rules.items() if k not in drop}
            update["harness_notes"] = {k: v for k, v in seed.harness_notes.items() if k not in drop}
            notes.append(
                f"숨은 채점 장치 {', '.join(drop)} 를 조절값 목록에서 뺌 — 지원자가 자료에서 찾을 운영 수치가 아님 (템플릿 기본값으로 채점)"
            )
    if seed.fault_by is not None and not supports_item_faults(m):
        update["fault_by"] = None
        notes.append(
            "항목별 실패 지정(fault_by)을 뺌 — 이 코딩 환경의 숨은 테스트는 요청 항목별 실패를 걸 수 없음"
        )
    if not update:
        return seed, notes
    return FeatureSeed.model_validate(seed.model_copy(update=update).model_dump()), notes


def without_item_faults(task: TaskItem, m: TemplateManifest) -> tuple[TaskItem, list[str]]:
    """TypeScript 가 아닌 템플릿이면 명세 숨김 수용 기준의 실패 지정(faults)을 뺀 명세와 뺀 기준 id — 이 재료 거름 전에 승인된 명세가
    실패 지정을 담고 있으면 계약이 옮기라고 요구해 멈췄다 (seed-dev-05). 계약 입력에서만 쓴다 (승인된 명세 기록은 그대로). 테스트 항목
    (items)은 남긴다 — 실패 지정 없이도 계약에 가는 승인된 지시다 (반박 검토 L2)."""
    if supports_item_faults(m):
        return task, []
    dropped = [h.ac_id for h in task.acceptance_hidden if h.faults]
    if not dropped:
        return task, []
    hidden = [
        h.model_copy(update={"faults": []}) if h.faults else h for h in task.acceptance_hidden
    ]
    return task.model_copy(update={"acceptance_hidden": hidden}), dropped


# 재료 근거 규칙(harness_rules)의 알려진 표기 (#351 순서 3) — LLM 이 쓴 규칙은 계약 검사가 그 규칙으로만 값을 대조하는 엄격한 제약이다.
# 단위 하나를 틀리면 계약이 세 번 다 막힌다 (gap_java_harness.md §6-a: 지표 이름만 있는 '피크 동시 요청 95' 에 units ['건']). 그 표기가
# 명세 자료에 나올지는 재료 단계에서 알 수 없어, 근거가 있는 표기만 받고 밖이면 규칙을 뺀다 — 빼면 계약 검사는 규칙 없이 근거 인용 속
# 값 하나를 대조한다 (막히지 않는다). 고정 목록의 근거:
# - 개수 조절값 단위 '건' — 공개 재료 규칙(pub:sw.backend:read-modify-write-lost-update 의 concurrency)과 Java 템플릿 표기 패턴
#   ('동시 요청 … N건'). 계약 검사가 개수 단위로 읽는 그 밖의 말(starter/contract._COUNT_UNITS — 개·명·회·번·행…)은 공개 재료·템플릿
#   표기에 쓰인 적이 없어 넣지 않는다
# - 시간 조절값(이름 끝 _ms·_s — contract.param_unit) 단위 — 계약 검사의 시간 단위 낱말(contract._TIME_WORDS). 조절값 단위로 환산된다.
#   Java 표기 패턴 '연결 획득 대기 … N ms' 도 이 안이다. 공개 재료의 시간 규칙은 단위를 비웠다
# - 이름표 — 계약 검사가 값 앞에서 찾는 통계 이름표(contract._RULE_STAT: 백분위 pNN·평균·중앙값·최댓값·최솟값·최대·최소·avg·mean·
#   median·max·min, 대소문자 무시). 공개 재료 규칙의 이름표(pub:sw.backend:list-query-per-row 의 query_delay_ms: p50·중앙값·평균)도 이 안이다
# 목록이 계약 검사의 낱말 안에 있는지는 테스트가 본다 (tests/interview/test_seed_v3.py)
RULE_COUNT_UNITS = ("건",)
RULE_TIME_UNITS = ("ms", "밀리초", "초", "s", "sec", "분", "min")
RULE_LABELS = (
    "평균",
    "중앙값",
    "최댓값",
    "최솟값",
    "최대",
    "최소",
    "avg",
    "mean",
    "median",
    "max",
    "min",
)
_PERCENTILE = re.compile(r"[pP]\d{2,3}(?:\.\d)?")
_TERM_SHOWN = 20  # 표시에 싣는 낱말 길이 상한 (LLM 출력 조각)


def unknown_rule_terms(name: str, rule: HarnessRule) -> list[str]:
    """규칙의 단위·이름표 가운데 알려진 목록 밖인 것 ("단위 'TPS'"·"이름표 '피크'" 꼴) — 비면 받는 규칙. 단위는 조절값 종류(시간·개수)
    마다 따로 본다 (개수 조절값에 'ms' 규칙이 있으면 계약 검사가 개수 값을 모두 다른 단위로 보아 막힌다). pick·round 는 스키마가 이미
    열거값으로 막는다."""
    time_param = param_unit(name) is not None
    out = [
        f"단위 '{u[:_TERM_SHOWN]}'"
        for u in rule.units
        if (u.lower() not in RULE_TIME_UNITS if time_param else u not in RULE_COUNT_UNITS)
    ]
    labels = {x.casefold() for x in RULE_LABELS}
    out += [
        f"이름표 '{lb[:_TERM_SHOWN]}'"
        for lb in rule.labels
        if lb.casefold() not in labels and not _PERCENTILE.fullmatch(lb)
    ]
    return out
