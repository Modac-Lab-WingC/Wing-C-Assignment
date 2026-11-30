from __future__ import annotations

import json
from pathlib import Path

import pytest

from task_spec.llm import FakeBackend, LLMClient, SchemaViolation
from task_spec.llm.backend import Completion
from task_spec.llm.hanja import call_korean, cjk_paths, cjk_runs, korean_only
from task_spec.nodes.pseudonymize import mint_pseudonymized
from task_spec.prompting import PromptRegistry, assemble
from task_spec.schemas import ClaimExtractionInput, ClaimExtractionOutput

PROMPTS = PromptRegistry(Path(__file__).resolve().parents[2] / "prompts")


def _out(action: str, quote: str = "데이터 파이프라인을 설계했다.") -> str:
    return json.dumps({"claims": [{"action": action, "quote": quote}]}, ensure_ascii=False)


async def _no_sleep(_: float) -> None:
    return None


def _prompt(text: str = "가상 데이터: [ORG_1] 에서 데이터 파이프라인을 설계했다."):
    payload = ClaimExtractionInput(doc_kind="resume", text=mint_pseudonymized(text))
    return assemble(PROMPTS.get("extract_claims"), payload, ontology_version="onto-v2026.11.02")


def _client(fake: FakeBackend) -> LLMClient:
    return LLMClient({"opencode": fake}, sleep=_no_sleep)


def test_cjk_paths_and_runs() -> None:
    data = {"a": "정상", "b": ["좋음", "設計 했다"], "c": {"d": "更新 確認"}}
    assert cjk_paths(data) == ["b[1]", "c.d"]
    assert cjk_paths(data, frozenset("設計更新確認")) == []
    assert cjk_runs("更新을 確認 후 更新") == ["更新", "確認"]


async def test_clean_output_returns_original_model() -> None:
    fake = FakeBackend().push(Completion(_out("데이터 파이프라인 설계")))
    r = await call_korean(_client(fake), _prompt(), ClaimExtractionOutput)
    # 하위 모델(검증용)이 상태·저장 칸으로 새지 않는다
    assert type(r.parsed) is ClaimExtractionOutput
    assert r.parsed.claims[0].action == "데이터 파이프라인 설계"


async def test_new_hanja_is_asked_again_with_reason() -> None:
    fake = FakeBackend().push(
        Completion(_out("데이터 파이프라인 設計")), Completion(_out("데이터 파이프라인 설계"))
    )
    r = await call_korean(_client(fake), _prompt(), ClaimExtractionOutput)
    assert r.parsed.claims[0].action == "데이터 파이프라인 설계"
    assert len(fake.calls) == 2  # 형식 재요청 한 번


async def test_hanja_twice_stops() -> None:
    fake = FakeBackend().push(
        Completion(_out("데이터 파이프라인 設計")), Completion(_out("更新 파이프라인"))
    )
    with pytest.raises(SchemaViolation) as exc:
        await call_korean(_client(fake), _prompt(), ClaimExtractionOutput)
    # 실패 사유에는 칸 위치만 — 섞인 글자(모델 출력 조각)는 싣지 않는다
    assert "한자가 섞인 칸 claims[0].action" in str(exc.value)
    assert "設計" not in str(exc.value) and "更新" not in str(exc.value)


async def test_hanja_from_input_is_accepted() -> None:
    text = "가상 데이터: [ORG_1] 에서 데이터 파이프라인을 設計했다."
    fake = FakeBackend().push(
        Completion(_out("데이터 파이프라인 設計", "데이터 파이프라인을 設計했다."))
    )
    r = await call_korean(_client(fake), _prompt(text), ClaimExtractionOutput)
    assert r.parsed.claims[0].quote == "데이터 파이프라인을 設計했다."
    assert len(fake.calls) == 1


def test_korean_only_keeps_schema() -> None:
    # 렌더된 출력 스키마(프롬프트 해시)는 원래 모델 것 — 하위 모델도 같은 스키마
    sub = korean_only(ClaimExtractionOutput, frozenset())
    assert sub.model_json_schema() == ClaimExtractionOutput.model_json_schema()
