"""빌드 계약 단계의 코딩 템플릿 (#374 D1) — 명세의 template_id(스택)로, 스택을 적지 않은 예전 명세는 직군 기본으로. 공유 승인 대기 점검은
재료가 적은 템플릿으로. 가상 데이터만, LLM 없음."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from task_spec.builder import steps as steps_mod
from task_spec.builder.runner import Job, StepFailed
from task_spec.graph import incident_share
from task_spec.nodes.starter.plan_contract import PlanResult
from tests.builder.test_build_provenance import _job, _real_steps
from tests.spec.test_stack import FASTAPI, JAVA, _fastapi_material
from tests.starter.test_data_template import _contract, _plan

BACKEND_CASE = "pub:sw.backend:pool-hold-and-wait-deadlock"


async def _backend_job(tmp_path: Path, template_id: str | None) -> Job:
    job = await _job(tmp_path)
    task = job.task.model_copy(update={"source_incident": BACKEND_CASE, "template_id": template_id})
    return Job(job.build, task, job.label, job.work)


async def test_the_contract_step_builds_with_the_stack_of_the_spec(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    steps = _real_steps(tmp_path)
    seen: list[str] = []

    async def capture(task: Any, template: Any, **_: Any) -> PlanResult:
        seen.append(template.manifest.template_id)
        return PlanResult(contract=_contract(), hidden_plan=_plan())

    monkeypatch.setattr(steps_mod, "plan_contract", capture)
    c = await steps.contract(await _backend_job(tmp_path, FASTAPI))
    assert c.template.manifest.template_id == FASTAPI and seen == [FASTAPI]
    # 스택을 적지 않은 예전 명세 — 직군 기본 (예전과 같음)
    c = await steps.contract(await _backend_job(tmp_path, None))
    assert c.template.manifest.template_id == JAVA and seen[-1] == JAVA
    # 다른 직군 템플릿을 적은 명세는 만들지 않는다
    with pytest.raises(StepFailed, match="직군 sw.backend 템플릿이 아니거나"):
        await steps.contract(await _backend_job(tmp_path, "frontend/react-vite-ts"))


async def test_a_missing_template_folder_stops_the_contract_step(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """템플릿 폴더·CURRENT 가 없으면(이미지에 templates/ 가 빠짐) 예외가 아니라 단계 실패로 멈춘다."""

    def missing(*_: Any, **__: Any) -> Any:
        raise FileNotFoundError("가상 — CURRENT 없음")

    monkeypatch.setattr(steps_mod, "select_template", missing)
    with pytest.raises(StepFailed, match="코딩 템플릿 .* 을 읽지 못함 \\(FileNotFoundError\\)"):
        await _real_steps(tmp_path).contract(await _backend_job(tmp_path, FASTAPI))


def test_share_checks_use_the_template_the_material_lists(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str | None] = []
    real = incident_share.select_template

    def capture(sub: str, *args: Any, template_id: str | None = None, **kw: Any) -> Any:
        seen.append(template_id)
        return real(sub, *args, template_id=template_id, **kw)

    monkeypatch.setattr(incident_share, "select_template", capture)
    incident_share.share_checks(_fastapi_material())  # FastAPI 인터뷰로 모은 재료
    incident_share.share_checks(_fastapi_material(templates=(JAVA,)))
    incident_share.share_checks(_fastapi_material(templates=()))  # 템플릿 없음 — 직군 기본
    assert seen == [FASTAPI, JAVA, None]
