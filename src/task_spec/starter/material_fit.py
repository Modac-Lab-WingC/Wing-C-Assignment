"""재료 거름 — 재료 칸 가운데 이 템플릿의 채점 장치가 다룰 수 없는 것을 뺀다 (#352 S-F14 빈틈, LLM 0).

공개 재료는 사람이 템플릿에 맞춰 써서 문제가 없었지만, 인터뷰가 만든 재료(LLM)는 그 칸이 그대로 계약까지 가 계약이 멈췄다
(2026-11-30 인터뷰 공고 끝까지 평가 — data/eval/analysis/2026-11-30-interview-quality/gap_s-f14.md):
- 숨은 채점 장치를 조절값으로 나열 (Java `bursts`) → 계약 입력이 지원자가 자료에서 찾을 운영 수치로 올려, 어떤 명세로도 통과할 수 없었다.
- 항목별 실패 지정(`fault_by="item"`)을 TypeScript 가 아닌 템플릿에 → 명세가 실패 지정을 넣고 계약이 옮기라 했지만, 실패 지정
  도우미(failHcN)는 TypeScript 숨은 테스트에만 있다 (starter/hidden_helpers.render_contract_case).
새 인터뷰 재료(interview.task.fit_seed_to_template)·다시 쓰는 회사 재료(인터뷰 재사용·일반 파이프라인)·계약 입력(nodes/starter/
plan_contract) 이 같은 판정을 쓴다 — 계약 입력에서 거르면 이미 등록된 재료·승인된 명세도 걸러진다. 막지 않고 뺀 것을 표시로 남긴다.
"""

from __future__ import annotations

from task_spec.schemas import FeatureSeed, TaskItem
from task_spec.schemas.template import TemplateManifest
from task_spec.starter.feasibility import names as condition_names
from task_spec.starter.interface import FLAG_NO_INTERFACE
from task_spec.starter.templates import is_java, is_python

FLAG_MATERIAL_FIT = "재료 거름: "  # 계약 입력·일반 파이프라인 회사 사례의 검토 표시 머리 (인터뷰 맞춤은 '기능형 재료 맞춤: ')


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


def supports_item_faults(m: TemplateManifest) -> bool:
    """항목별 실패 지정(숨은 케이스의 failHcN 도우미)을 걸 수 있는 템플릿 — 숨은 테스트 도우미를 그리는 갈래와 같게 판정한다
    (starter/hidden_helpers.render_contract_case: Python → contract.py, Java → Java 도우미, 그 밖 → TypeScript 도우미에만 실패 지정).
    Java 의 실패 주입은 DB 문장 실패(사유 injected_failure_ignored)라 요청 항목별 실패와 다르고, 데이터(Python)는 파일 입출력만 다룬다.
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
