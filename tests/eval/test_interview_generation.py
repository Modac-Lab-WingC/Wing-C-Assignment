"""S-F14 하네스 (#352 묶음 B) — 가짜 LLM·가짜 생성기로 '확인된 상태 → 과제 만들기 → 지표·빌드 재료' 흐름을 본다. 가상 데이터만."""

from __future__ import annotations

from pathlib import Path

import pytest

from eval.interview_task import run_generation as gen
from eval.interview_task.samples import seed_cases
from task_spec.interview.task import NO_TEMPLATE_REASON
from task_spec.llm.backend import Completion
from task_spec.nodes.pseudonymize.dictionaries import load_dictionaries
from task_spec.nodes.pseudonymize.engine import Detectors
from task_spec.spec.store import InMemoryCommonStore
from tests.interview.conftest import POSTING_ID, make_service
from tests.interview.test_task import FakeTaskMaker, feature_seed_output


def test_success_answers_reads_the_five_sections() -> None:
    case = seed_cases("dev")[0]
    s = gen.success_answers(case.answer_text)
    assert s.reproduction and s.expected_result and s.invariants and s.verification
    assert s.alternatives
    with pytest.raises(ValueError, match="칸이 없음"):
        gen.success_answers("[재현 조건] 가상")


def _service(tmp_path: Path) -> tuple[object, object, object, InMemoryCommonStore]:
    detectors = Detectors(load_dictionaries(), use_kiwi=False)
    common = InMemoryCommonStore()
    service, backend, store, _, _ = make_service(
        tmp_path, detectors, tasks=FakeTaskMaker(), common_store=common
    )
    return service, backend, store, common


async def test_harness_generates_from_a_confirmed_sample(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """확인된 상태(③~⑥ 대신)가 서비스의 확인·검증 지문 검사를 통과해 과제 만들기가 끝난다 — 지표와 빌드 재료(기준 답안 뺌)가 남는다."""
    service, backend, store, common = _service(tmp_path)
    monkeypatch.setitem(
        gen.POSTINGS, "sw.backend", POSTING_ID
    )  # 가짜 공고 (tests/interview/conftest)
    case = next(c for c in seed_cases("dev") if c.sub == "sw.backend" and not c.no_fit)
    backend.push(Completion(feature_seed_output()))  # type: ignore[attr-defined]
    result, out = await gen.run_case(case, service, store, common, service.generation)  # type: ignore[arg-type]
    assert result.error is None, result.error
    assert result.status == "done" and result.competency_ids, result
    assert result.flag_heads and result.stopped_ok is None
    assert out is not None and out["incident"]["incident_id"].startswith("co:sw.backend:")
    assert not out["incident"].get("known_incident_cases")  # 회사 사례 등록처럼 기준 답안은 뺀다
    assert out["task"]["task_id"] and out["frame"] is None  # 틀 프롬프트가 없는 테스트 판 — 원 재료
    summary = gen.summarize([result])
    assert summary["fit_done"] == "1/1" and summary["harness_errors"] == 0
    assert "| " + case.id + " |" in gen.render("dev", summary, [result])


async def test_no_fit_sample_stops_with_the_fixed_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """맞는 사유가 없는 표본(no_fit)은 '다른 사례를 골라 주세요'로 멈춰야 맞다 — 과제를 저장하지 않는다."""
    service, backend, store, common = _service(tmp_path)
    monkeypatch.setitem(gen.POSTINGS, "sw.backend", POSTING_ID)
    case = next(c for c in seed_cases("dev") if c.sub == "sw.backend" and c.no_fit)
    backend.push(Completion(feature_seed_output(reasons=[])))  # type: ignore[attr-defined]
    result, out = await gen.run_case(case, service, store, common, service.generation)  # type: ignore[arg-type]
    assert result.error is None, result.error
    assert result.status == "failed" and result.reason == NO_TEMPLATE_REASON
    assert result.stopped_ok is True and out is None
    assert gen.summarize([result])["no_fit_stopped"] == "1/1"
