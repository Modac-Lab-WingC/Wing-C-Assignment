"""재료 인터페이스가 빌드 계약 단계에 닿는 길 (결정 6) — 공통 과제 행(common_task.interface)의 인터페이스를 레포 공개 재료 파일보다
먼저 쓴다. 재료 id 가 다르면(명세 재료를 바꾼 뒤 남은 행 등) 쓰지 않는다. 가상 데이터만, LLM 없음."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from task_spec.builder import steps as steps_mod
from task_spec.builder.runner import Job, StepFailed, run_job
from task_spec.nodes.starter.plan_contract import PlanResult
from task_spec.schemas import MaterialInterface, TaskItem
from task_spec.spec.store import CommonKey, InMemoryCommonStore
from tests.builder.test_build_provenance import _job, _real_steps
from tests.builder.test_runner import CID, FakeSteps, _cfg, _claimed
from tests.starter.test_data_template import _contract, _plan

INCIDENT = "pub:data.eng:batch-rerun-late-partial"


def _stored(incident_id: str = INCIDENT) -> MaterialInterface:
    """공통 과제 행에 저장된 인터페이스 (가상) — 레포 파일과 구별되게 명령 설명만 바꾼다."""
    repo = _real_steps(Path(".")).interfaces[INCIDENT]
    command = repo.commands[0].model_copy(update={"summary": "가상 — 공통 과제 행의 인터페이스"})
    return repo.model_copy(update={"incident_id": incident_id, "commands": [command]})


async def test_the_contract_step_prefers_the_interface_of_its_common_task(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    steps = _real_steps(tmp_path)
    seen: dict[str, Any] = {}

    async def capture(*_: Any, **kw: Any) -> PlanResult:
        seen.update(kw)
        return PlanResult(contract=_contract(), hidden_plan=_plan())

    monkeypatch.setattr(steps_mod, "plan_contract", capture)
    job = await _job(tmp_path)
    stored = _stored()
    c = await steps.contract(Job(job.build, job.task, job.label, job.work, interface=stored))
    assert seen["interface"] == stored and c.interface == stored
    # 다른 재료의 인터페이스는 쓰지 않는다 — 레포 파일(공개 재료) 그대로
    other = _stored("co:data.eng:bbbbbbbbbbbb")
    c = await steps.contract(Job(job.build, job.task, job.label, job.work, interface=other))
    assert seen["interface"] == steps.interfaces[INCIDENT] and c.interface == seen["interface"]


async def test_a_build_reads_the_interface_of_its_common_task(tmp_path: Path) -> None:
    store, b = await _claimed()
    stored = _stored()
    store.material_interfaces[CID] = stored
    seen: list[MaterialInterface | None] = []

    class Capture(FakeSteps):
        async def contract(self, job: Job):  # type: ignore[no-untyped-def]
            seen.append(job.interface)
            raise StepFailed("contract: 가상 멈춤")

    await run_job(store, Capture(tmp_path), _cfg(tmp_path), b)
    assert seen == [stored]


async def test_the_common_task_keeps_the_interface_with_its_draft() -> None:
    store = InMemoryCommonStore()
    key = CommonKey("가상_공고#001", "onto-test", "interview:int-가상")
    task = TaskItem.model_validate(
        {
            "task_id": "ct-가상",
            "track": "common",
            "target_competencies": [{"competency_id": "comp:a", "label": "가상 역량"}],
            "tech_env": {"basis": "공고 언어"},
            "difficulty_target": "medium",
            "time_limit_min": 60,
        }
    )
    stored = _stored("co:data.eng:aaaaaaaaaaaa")
    saved = await store.save_draft(key, task, [], interface=stored)
    plain = await store.save_draft(key, task, [])
    assert await store.interface(saved.id) == stored and await store.interface(plain.id) is None
    await store.approve_interview(saved.id, "가상 승인자", datetime.now(UTC))
    assert await store.interface(saved.id) == stored  # 승인해도 같은 행
