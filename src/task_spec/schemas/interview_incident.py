"""사례 인터뷰의 구조화 입출력. 내려받는 사례 자체는 PublicIncident 그대로다.

Wing-C-Interview 포크(9ef2f50)에서 옮김 (#262). 출력 모델은 프롬프트 본문에 렌더되므로 포크와 같게 둔다.
입력의 글 칸은 포크의 일반 str 대신 PseudoTextField — 담당자 말·공고·대화는 가명화 모듈이 만든 글만 받는다
(불변식 2, 결정 4 [확정: 2026-11-19 사용자]). 입력 모델은 검증에만 쓰이고 프롬프트에 렌더되지 않는다.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, model_validator

from task_spec.schemas.base import Schema
from task_spec.schemas.incident import InterfaceField, PublicIncident
from task_spec.schemas.pseudo_text import PseudoTextField

IncidentFact = Literal[
    "symptom", "root_cause", "accepted_fixes", "naive_fix", "why_naive_fails", "conditions"
]


class IncidentInterviewInput(Schema):
    sub: str
    context_json: PseudoTextField
    conversation_json: PseudoTextField


class InterviewFeatureSeedInput(Schema):
    """확인된 사례·기준 답안 → 직군 템플릿의 기능형 재료 (#266 D2a). interview 는 가명화한 사례 블록, template_json 은 템플릿 메타(코드 값)."""

    interview: PseudoTextField
    template_json: str


class InterviewFeatureSeedInputV2(InterviewFeatureSeedInput):
    """v2~ (#338) — 같은 코딩 환경의 공개 재료 예시 (코드가 고른 feature 블록 JSON, interview.task.seed_examples). 칸의 꼴 — 조건 하나짜리
    숨은 요구·코드 꼴 정답 장치 표지·공개 테스트가 만들지 않는 운영 조건 — 을 보이려는 것이라 레포의 공개 사례 글만 싣는다."""

    public_examples: str = Field(
        min_length=1
    )  # examples 는 조립기의 few-shot 자리 (prompting.assemble)


# ③ 이 쓰지 않는 사례 칸 (#352 M5) — 기능형 재료는 ⑧ 재료 단계가 새로 만들고(interview.task.prepare_coding_incident) 템플릿도 그 단계가
# 정한다. 기준 답안은 ⑤ 가 만든다 (prepare_incident 가 늘 비웠다)
_UNUSED_INCIDENT_FIELDS = ("feature", "templates", "known_incident_cases")


class IncidentInterviewOutput(Schema):
    incident: PublicIncident | None = None
    conditions: str = ""
    evidence: dict[IncidentFact, list[str]] = Field(default_factory=dict)
    missing_fields: list[IncidentFact] = Field(default_factory=list)
    question: str = Field(default="", max_length=1000)

    @model_validator(mode="before")
    @classmethod
    def _drop_unused_incident_fields(cls, data: Any) -> Any:
        """쓰지 않는 칸을 검증 전에 버린다 (#352 M5) — 그 칸의 형식 오류(허용 설계 1개 등)가 형식 재시도 뒤 그 턴을 503 으로 만들고,
        글 검사·등록 검사가 담당자가 고칠 수 없는 칸 때문에 막았다. 칸 정의는 그대로라 출력 스키마 렌더·프롬프트 해시는 바뀌지 않는다."""
        if not isinstance(data, dict):
            return data
        incident = data.get("incident")
        if isinstance(incident, dict):
            kept = {k: v for k, v in incident.items() if k not in _UNUSED_INCIDENT_FIELDS}
            return {**data, "incident": kept}
        if isinstance(incident, PublicIncident):
            dropped: dict[str, Any] = {"feature": None, "templates": [], "known_incident_cases": []}
            return {**data, "incident": incident.model_copy(update=dropped)}
        return data


class InterviewInterfaceInput(Schema):
    """⑧ 마무리 — 인터뷰가 만든 회사 재료(co:)의 데이터 과제 재료 인터페이스 (결정 6 [확정: 2026-12-01 사용자]). material·spec 은 가명화
    모듈이 만든 글(재료 블록·명세의 보이는 글), template_json·public_examples·fix_note 는 코드·레포 글."""

    material: PseudoTextField
    spec: PseudoTextField
    template_json: str
    public_examples: str = Field(min_length=1)
    fix_note: str = Field(min_length=1)  # 앞 답의 결정적 검사 문제 — 첫 호출은 '(없음)'


class InterfaceFileDraft(Schema):
    """입출력 파일 하나 (fixture_id 는 코드가 매긴다 — schemas/incident.InterfaceFile)."""

    role: Literal["input", "output"]
    path: str = Field(min_length=1, max_length=200)
    format: Literal["jsonl", "csv", "parquet"]
    entity: str = Field(min_length=1, max_length=60)
    summary: str = Field(min_length=1, max_length=200)
    content: str = Field(default="", max_length=2000)


class InterfaceEntityDraft(Schema):
    """행 엔티티 하나 (entity_id 는 코드가 매긴다 — schemas/incident.InterfaceEntity)."""

    name: str = Field(min_length=1, max_length=60)
    fields: list[InterfaceField] = Field(min_length=1, max_length=20)


class InterviewInterfaceOutput(Schema):
    """재료 인터페이스 초안 — 명령 뼈대(pipeline/run.py --date --raw --out)는 코드가 템플릿에서 채우고 설명 한 줄만 받는다."""

    command_summary: str = Field(min_length=1, max_length=200)
    files: list[InterfaceFileDraft] = Field(min_length=2, max_length=6)
    entities: list[InterfaceEntityDraft] = Field(min_length=1, max_length=6)
