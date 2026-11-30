"""재료 거름 (#352 S-F14) — 템플릿 채점 장치가 다룰 수 없는 재료 칸 (숨은 장치 나열·항목별 실패 지정). 공개 재료는 그대로."""

from __future__ import annotations

from pathlib import Path

from task_spec.schemas import TaskItem
from task_spec.spec.incidents import load_incidents
from task_spec.starter.material_fit import (
    fit_capability,
    supports_item_faults,
    unused_devices,
    without_item_faults,
)
from task_spec.starter.templates import load_template

ROOT = Path(__file__).resolve().parents[2]
JAVA = load_template("backend/java-spring-boot3-jpa").manifest
REACT = load_template("frontend/react-vite-ts").manifest
DATA = load_template("data/python-duckdb").manifest
PUBLIC = load_incidents(ROOT / "incidents" / "public_v1")
POOL = [*PUBLIC.values(), *(i for v in PUBLIC.alternates.values() for i in v)]
LOST = next(i for i in POOL if i.incident_id == "pub:sw.backend:read-modify-write-lost-update")
assert LOST.feature is not None and LOST.feature.harness == ["concurrency"]
SEED = LOST.feature


def test_unused_hidden_devices_and_item_fault_support_per_template() -> None:
    # b1 [확정: 2026-11-30 사용자] — 어느 사유도 쓰지 않는 숨은 장치만 (query_delay_ms 는 풀 대기 사유가 쓴다)
    assert unused_devices(JAVA) == {"bursts"}
    assert unused_devices(REACT) == set() and unused_devices(DATA) == set()
    assert supports_item_faults(REACT)
    assert not supports_item_faults(JAVA) and not supports_item_faults(DATA)


def test_listed_hidden_device_is_dropped_with_its_rule_and_note() -> None:
    """숨은 장치는 지원자가 자료에서 찾을 운영 수치가 될 수 없다 — 재료가 근거 규칙까지 적었어도 뺀다 (인터뷰 재료의 규칙은 LLM 글,
    반박 검토 M1). 규칙·메모도 함께 빼 harness_rules ⊆ harness 를 지킨다."""
    seed = SEED.model_copy(
        update={
            "harness": ["concurrency", "bursts"],
            "harness_notes": {"bursts": "가상 메모"},
            "harness_rules": {**SEED.harness_rules, "bursts": SEED.harness_rules["concurrency"]},
        }
    )
    fitted, notes = fit_capability(seed, JAVA)
    assert fitted.harness == ["concurrency"]
    assert "bursts" not in fitted.harness_notes and "bursts" not in fitted.harness_rules
    assert len(notes) == 1 and "bursts" in notes[0]
    # 하나뿐인 조절값을 빼면 [] ('필요한 조절값 없음') — None('템플릿 필수값 전부')이 아니다
    only, _ = fit_capability(
        SEED.model_copy(update={"harness": ["bursts"], "harness_rules": {}}), JAVA
    )
    assert only.harness == []


def test_item_faults_are_dropped_outside_typescript_templates() -> None:
    seed = SEED.model_copy(update={"fault_by": "item"})
    for manifest in (JAVA, DATA):
        fitted, notes = fit_capability(seed, manifest)
        assert fitted.fault_by is None and any("fault_by" in n for n in notes)
    same, notes = fit_capability(seed, REACT)
    assert same.fault_by == "item" and notes == []


def test_public_materials_pass_unchanged() -> None:
    """공개 재료는 사람이 템플릿에 맞춰 썼다 — 거름이 바꾸는 것이 없어야 한다 (예전 빌드와 같은 계약 입력)."""
    changed = []
    for inc in POOL:
        if inc.feature is None:
            continue
        for tid in inc.templates:
            fitted, notes = fit_capability(inc.feature, load_template(tid).manifest)
            if notes or fitted != inc.feature:
                changed.append((inc.incident_id, tid, notes))
    assert changed == []


def _task_with_faults() -> TaskItem:
    from tests.starter.test_plan_contract import _task

    task = _task()
    hidden = task.acceptance_hidden[0].model_copy(
        update={
            "items": ["메모A", "메모B"],
            "faults": [{"operation": "점검 메모 저장", "item": "메모B", "times": 2}],
        }
    )
    return task.model_copy(update={"acceptance_hidden": [hidden, *task.acceptance_hidden[1:]]})


def test_spec_item_faults_are_left_out_of_the_contract_input_outside_typescript() -> None:
    """실패 지정만 뺀다 — 시험 항목(items)은 실패 지정 없이도 계약에 가는 승인된 지시라 남긴다 (반박 검토 L2)."""
    task = _task_with_faults()
    stripped, dropped = without_item_faults(task, JAVA)
    assert dropped == [task.acceptance_hidden[0].ac_id] and not stripped.acceptance_hidden[0].faults
    assert stripped.acceptance_hidden[0].items == ["메모A", "메모B"]
    same, none = without_item_faults(task, REACT)
    assert none == [] and same is task
    items_only = task.model_copy(
        update={
            "acceptance_hidden": [
                task.acceptance_hidden[0].model_copy(update={"faults": []}),
                *task.acceptance_hidden[1:],
            ]
        }
    )
    kept, nothing = without_item_faults(items_only, JAVA)
    assert nothing == [] and kept is items_only


def test_no_interface_flag_only_for_file_templates() -> None:
    from task_spec.starter.interface import FLAG_NO_INTERFACE
    from task_spec.starter.material_fit import no_interface_flags

    assert no_interface_flags(DATA) == [FLAG_NO_INTERFACE]
    assert no_interface_flags(JAVA) == [] and no_interface_flags(REACT) == []
