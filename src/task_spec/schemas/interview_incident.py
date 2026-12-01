"""사례 인터뷰의 구조화 입출력. 내려받는 사례 자체는 PublicIncident 그대로다.

Wing-C-Interview 포크(9ef2f50)에서 옮김 (#262). 출력 모델은 프롬프트 본문에 렌더되므로 포크와 같게 둔다.
입력의 글 칸은 포크의 일반 str 대신 PseudoTextField — 담당자 말·공고·대화는 가명화 모듈이 만든 글만 받는다
(불변식 2, 결정 4 [확정: 2026-11-19 사용자]). 입력 모델은 검증에만 쓰이고 프롬프트에 렌더되지 않는다.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from task_spec.schemas.base import Schema
from task_spec.schemas.incident import (
    ContractNeed,
    HarnessRule,
    InterfaceField,
    PublicIncident,
    check_fix_markers,
)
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


# ── 묶음 C (#351 순서 3) — 재료 v3·사례 v5 의 LLM 입출력 모델 ───────────────────────────────────────────────────────────
# 저장 모델(FeatureSeed·PublicIncident)은 그대로 두고 코드가 이 초안을 바꿔 저장한다 (interview.task·interview.incident). 이 모델들은
# 저장되지 않으므로 칸을 더해도 되돌리기 안전하고, v2·v4 렌더(출력 스키마 골든)는 바뀌지 않는다. 칸 설명은 compact 스키마로 프롬프트에
# 렌더된다 — 칸 뜻이 모델에 가도록 (H4: discoverable_by·stage2_evidence 정의가 파이썬 주석에만 있었다).

FixTag = Literal["복구", "재발 방지", "진단"]


class InterviewFeatureSeedInputV3(InterviewFeatureSeedInputV2):
    """v3~ (#351 순서 3) — 조절값마다 역할 한 줄 (코드가 템플릿에서 계산: 운영 값·성립 조건 값·빌드 실험값·채점 장치·숨김 값).
    재료가 숨은 채점 장치를 지원자가 찾을 운영 수치로 나열해 계약이 멈췄다 (S-F14 Java bursts)."""

    harness_roles: str = Field(min_length=1)


class DesignDraft(Schema):
    summary: str = Field(
        min_length=1,
        max_length=300,
        description="허용 설계 — 장치와 동작을 한 문장으로 (이름·구조)",
    )
    condition: str = Field(
        default="",
        max_length=400,
        description="그 설계가 숨은 요구를 지키려면 함께 필요한 조건 (없으면 빈 글)",
    )
    trap: str = Field(
        default="",
        max_length=300,
        description="그 설계를 따르다 빠지기 쉬운 잘못된 구현 한 가지 — 겉은 같지만 숨은 요구를 어기는 동작, 코드로 만들 수 있게 (없으면 빈 글)",
    )


class FeatureSeedDraftV3(Schema):
    """재료 v3 출력 — FeatureSeed 칸 가운데 LLM 이 쓰는 것만 (starter·reviewed·task_shape 는 코드가 채운다). 코드가 허용 설계를
    README 꼴 `[설계] … — 조건: … — 함정: …` 로 바꿔 FeatureSeed 로 저장한다 (interview.task.seed_from_draft).
    harness 는 빈 목록이라도 꼭 쓴다 — 빠뜨리면 형식 재요청 (기본값을 두면 '필요한 조절값 없음' 으로 조용히 읽혔다). harness 밖 이름의
    메모·규칙은 여기서 거절하지 않고 변환이 빼고 표시한다 — 메모 하나 때문에 호출 전체를 다시 받지 않게 (반박 검토 M2)."""

    business_need: str = Field(
        min_length=1,
        description="새 기능의 업무 목적만 — 사고·원인·해법 없이 (1단계 상황 재료)",
    )
    naive_impl: str = Field(min_length=1, description="공개 요구만 보고 만든 흔한 구현 (AI 첫 답)")
    hidden_requirement: str = Field(
        min_length=1,
        description="흔한 구현이 고른 실패 사유로 떨어지는 조건 하나 — 한두 문장",
    )
    trigger: str = Field(
        min_length=1,
        description="흔한 구현을 깨는 운영 상황 — 현장의 말로, 끝에 그 상황이 보이는 자료를 '…에서만 보인다' 로. 시험 설계 말 없이",
    )
    why_naive_breaks: str = Field(
        min_length=1, description="그 운영 상황에서 흔한 구현이 깨지는 이유"
    )
    discoverable_by: list[str] = Field(
        min_length=1,
        max_length=6,
        description="배포 전에 이미 있는 운영 자료의 이름 2~4개 — 자료 제목으로 그대로 쓰인다 (절차·시험 말·금지어 없이)",
    )
    accepted_designs: list[DesignDraft] = Field(
        min_length=2, max_length=4, description="기준 답안이 인정하는 구체적 해법 2~4개"
    )
    stage2_symptom: str = Field(
        min_length=1,
        description="흔한 구현을 배포한 뒤 겉으로 보인 증상만 (원인 개념·금지어 없이)",
    )
    stage2_evidence: list[str] = Field(
        min_length=1,
        max_length=4,
        description="배포 뒤에만 생기는 원시 자료 2~3개 — 첫 항목이 원인을 가르는 핵심 증거 (discoverable_by 와 낱말이 절반 넘게 겹치지 않게)",
    )
    stage2_cause_terms: list[str] = Field(
        min_length=1,
        max_length=6,
        description="2단계에서 먼저 말할 원인 개념 — 짧은 구절 2~4개",
    )
    leak_terms: list[str] = Field(
        default_factory=list,
        description="화면에 나오면 숨은 요구가 드러나는 말 8개 이상 — 원인 개념어(한국어·영어)·정답 장치·API 이름·흔한 바꿔 쓰기",
    )
    trigger_terms: list[str] = Field(
        default_factory=list,
        description="운영 상황을 드러내는 짧은 말과 바꿔 쓰기 3~10개 — 하나는 띄어쓰기 빼고 12자 이하, 한국어는 어간으로 (검사 전용)",
    )
    fix_markers: list[str] = Field(
        default_factory=list,
        description="허용 설계의 장치가 코드에 드러나는 꼴 — 정규식 2~6개 (흔한 구현에는 없는 것만, 없으면 [])",
    )
    contract_needs: list[ContractNeed] = Field(default_factory=list)
    reasons: list[str] = Field(
        default_factory=list,
        description="failure_reasons 의 code 가운데 흔한 구현이 이 조건에서 떨어질 때 나오는 것 1~3개 — 맞는 code 가 없으면 []",
    )
    harness: list[str] = Field(
        description="'조절값 역할' 이 운영 값·성립 조건 값인 것 가운데 지원자가 자료에서 수치로 찾아야 하는 것만 — 없으면 []",
    )
    harness_notes: dict[str, str] = Field(
        default_factory=dict,
        description="harness 에 나열한 이름마다 — 어느 자료의 어떤 운영 조건에서 읽는지 한 문장",
    )
    harness_rules: dict[str, HarnessRule] = Field(
        default_factory=dict,
        description="기준 답안·인터뷰에 그 값의 표기(단위·지표 이름)가 글자로 있을 때만 — 모르면 {}",
    )
    fault_by: Literal["item"] | None = Field(
        default=None,
        description="React(TypeScript) 템플릿에서 같은 동작으로 여러 건을 보내는 흐름일 때만 'item', 그 밖에는 null",
    )

    @field_validator("fix_markers")
    @classmethod
    def _markers_compile(cls, v: list[str]) -> list[str]:
        return check_fix_markers(v)


class FixDraft(Schema):
    tag: FixTag = Field(
        description="복구(문제를 만드는 조건을 없앰) · 재발 방지(다음 발생을 막음 — 이것만으로 지금 장애를 풀지 못함) · 진단(원인을 가르는 확인 절차)"
    )
    action: str = Field(
        min_length=1,
        max_length=300,
        description="실제로 바꾼 조치 — 무엇을 바꿨는지만 (바꾼 뒤 확인한 결과는 따로 세지 않음)",
    )
    condition: str = Field(
        default="",
        max_length=400,
        description="정답으로 인정하는 데 필요한 근거·동반 조치 (없으면 빈 글)",
    )
    trap: str = Field(
        default="",
        max_length=300,
        description="이 조치와 겉이 같지만 오답인 형태 — 단독·근거 없음 등 (없으면 빈 글)",
    )


class IncidentDraftV5(Schema):
    """사례 v5 초안 — 사례 칸만 (id·출처·검증·재료·기준 답안·템플릿은 서버가 채운다, #352 M5 를 구조로). 코드가 PublicIncident 로
    바꾼다 (interview.incident) — 조치는 README 꼴 `[태그] 조치 — 조건: … — 함정: …`."""

    title: str = Field(min_length=1, max_length=120, description="사례를 설명하는 새 제목")
    symptom: str = Field(
        min_length=1, description="관찰된 현상만 — 원인·조치·발생 조건을 쓰지 않음"
    )
    root_cause: str = Field(min_length=1, description="원인과 그 원인이 드러나는 조건")
    naive_fix: str = Field(
        min_length=1,
        description="처음 시도한 대응 — 3인칭, 정답 조치와 겹치지 않게 '근거 없이 / ~만' 으로 한정",
    )
    why_naive_fails: str = Field(min_length=1, description="시도 뒤 관찰한 결과와 실패 이유")
    key_insight: str = Field(min_length=1, description="원인을 가르는 단서")
    deep_structure: str = Field(min_length=1, description="일반화한 원리")
    surface: list[str] = Field(
        default_factory=list,
        description="업종·소재를 바꿔도 되는 겉모습 2~4개 — '원래 → 바꿀 것' 꼴",
    )
    tech: list[str] = Field(default_factory=list, description="입력에 있는 기술만")
    hypotheses: list[str] = Field(
        default_factory=list, description="담당자가 확인해서 제외한 가능성 (말한 것만)"
    )
    avoid_terms: list[str] = Field(
        default_factory=list, description="사내 시스템·제품 이름 (가명화 토큰 그대로)"
    )
    hidden_terms: list[str] = Field(
        default_factory=list,
        description="원인을 드러내는 개념어 2~6개 — 한 낱말·두 낱말, 한국어·영어 따로 (괄호 풀이 꼴 없이)",
    )
    accepted_fixes: list[FixDraft] = Field(
        min_length=1, max_length=6, description="실제로 바꾼 조치 — 하나씩"
    )
    source_literals: list[str] = Field(
        default_factory=list,
        description="원문의 오류 문구·지표 값·설정값 — 글자 그대로",
    )
    notes: str = Field(default="", description="제공된 맥락과 알려진 한계만")


class IncidentInterviewOutputV5(Schema):
    """사례 v5 출력 — 첫 칸이 question (질문 글이 생성되는 대로 화면에 흐른다, interview.stream)."""

    question: str = Field(default="", max_length=1000)
    conditions: str = Field(
        default="",
        description="증상이 나타난 운영 상황과 정상이던 상황 — 관찰 사실로만 (원인·조치 낱말 없이)",
    )
    evidence: dict[IncidentFact, list[str]] = Field(default_factory=dict)
    missing_fields: list[IncidentFact] = Field(default_factory=list)
    incident: IncidentDraftV5 | None = None
