"""생성 모델이 섞는 한자 막기 [확정: 2026-11-30 사용자 — '한자 안 들어오게 막는다', 표시만 하던 #352 M12 를 바꿈].

운영 모델(qwen)이 한국어 출력에 중국어 낱말을 섞는다 (운영 인터뷰 사례 2/4 — 2026-11-30 인터뷰 품질 리뷰). 입력에 없던 한자를 출력
검증 실패로 보아, LLM 클라이언트의 형식 재요청(오류 문구 '한자가 섞인 칸 …'을 모델에 돌려준다)으로 한 번 더 받고, 또 섞이면
SchemaViolation 으로 멈춘다 — 부르는 쪽의 기존 모델 오류 처리(다시 시도 안내·생성 실패)를 그대로 탄다.
입력에 있던 한자(담당자·지원자가 쓴 한자 표기, 그 인용)는 받는다 — 막으면 고칠 수 없는 실패가 된다 (반박 검토 A1-4).

프롬프트 파일·렌더된 출력 스키마는 그대로다 — 검증은 호출마다 만든 하위 모델에만 붙고, 돌려줄 때 원래 모델로 되돌린다.
재요청 문구·오류 요약에는 칸 위치만 싣는다 (글자는 모델 출력 조각 — 로그·실패 사유로 간다).
"""

from __future__ import annotations

import re
from typing import Any, TypeVar

from pydantic import BaseModel, model_validator

from task_spec.llm.client import LLMClient, LLMResult
from task_spec.prompting import AssembledPrompt

T = TypeVar("T", bound=BaseModel)

# 한자 — CJK 확장 A·통합 한자·호환 한자
CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
_CJK_RUN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]+")
KOREAN_ONLY = "중국어 낱말을 한국어로 바꿔 다시 쓴다"


def cjk_chars(text: str) -> set[str]:
    """글에 든 한자 낱자."""
    return set(CJK.findall(text))


def cjk_runs(text: str) -> list[str]:
    """이어진 한자 덩어리 ('更新' 같은 낱말) — 검사 문장에 걸린 말로 싣는다."""
    return list(dict.fromkeys(_CJK_RUN.findall(text)))


def cjk_paths(value: Any, allowed: frozenset[str] = frozenset(), path: str = "") -> list[str]:
    """allowed 밖의 한자가 든 칸 경로 (목록 항목은 'facts[2].answer' 꼴)."""
    if isinstance(value, str):
        return [path or "(root)"] if cjk_chars(value) - allowed else []
    if isinstance(value, list):
        return [p for i, v in enumerate(value) for p in cjk_paths(v, allowed, f"{path}[{i}]")]
    if isinstance(value, dict):
        return [
            p
            for k, v in value.items()
            for p in cjk_paths(v, allowed, f"{path}.{k}" if path else str(k))
        ]
    return []


def korean_only(model: type[T], allowed: frozenset[str]) -> type[T]:
    """model 에 '입력에 없던 한자 금지' 검증을 더한 하위 모델 — llm.call 의 출력 모델로만 쓴다 (call_korean)."""

    class Korean(model):  # type: ignore[valid-type,misc]
        @model_validator(mode="after")
        def _no_new_cjk(self) -> Any:
            if paths := cjk_paths(self.model_dump(mode="json"), allowed):
                raise ValueError(f"한자가 섞인 칸 {', '.join(paths[:5])} — {KOREAN_ONLY}")
            return self

    Korean.__name__ = Korean.__qualname__ = model.__name__
    return Korean


async def call_korean(
    llm: LLMClient, prompt: AssembledPrompt, output: type[T] | None = None, **kwargs: Any
) -> LLMResult[T]:
    """llm.call 과 같고, 입력(지시문·예시·입력 칸 전부)에 없던 한자가 출력에 있으면 형식 재요청 → 또 섞이면 SchemaViolation.
    돌려주는 parsed 는 원래 모델 인스턴스다 (상태·저장 칸에 하위 모델이 들어가지 않게)."""
    model: type[T] = output or prompt.output_model  # type: ignore[assignment]
    allowed = frozenset(cjk_chars("\n".join(m.content for m in prompt.messages)))
    result = await llm.call(prompt, korean_only(model, allowed), **kwargs)
    got = result.parsed
    parsed = model.model_construct(
        _fields_set=got.model_fields_set, **{k: getattr(got, k) for k in model.model_fields}
    )
    return LLMResult[model](parsed=parsed, provenance=result.provenance)  # type: ignore[valid-type]
