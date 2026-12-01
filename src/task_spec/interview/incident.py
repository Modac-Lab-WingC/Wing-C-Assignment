"""인터뷰 사례 작성·근거 검사. 공개 사례를 복제하지 않는다. 포크 interview_incidents.py 에서 옮김 (#262).

포크와 다른 점:
- 정규식 가명화(sanitize_interview_text) 대신 — LLM 이 쓴 글은 `check`(패턴 탐지기·위조 토큰 검사),
  담당자가 고친 칸은 `pseudonymize`(탐지기 가명화)를 거친다. 둘 다 nodes/pseudonymize/interview.py.
- 사례 id 는 `pub:<직군>:interview-…` 이 아니라 회사 사례 id(`co:<직군>:<12자>`) — 인터뷰 동안 고정, D2 에서 그대로 등록.
- 숫자 대조는 이 레포 토큰 7종([PERSON_1]·[ORG_1]·[CONTACT_1] …)을 모두 빼고 센다.
- 옛 작업본 복구(recover_trap_step)는 옮기지 않았다 — 이 레포 DB 에는 포크 작업본이 없다.

사례 v5 (#351 순서 3 — 묶음 C): 모델은 사례 칸만의 초안(IncidentInterviewOutputV5)을 쓰고, 코드가 v4 꼴(IncidentInterviewOutput)로 바꿔
prepare_incident 를 그대로 탄다 (incident_output). 저장 모델(PublicIncident)은 그대로라 CURRENT 를 v4 로 되돌려도 코드 되돌림이 필요 없다.
발생 조건은 증상에 붙이지 않고 확인된 사례 인터뷰 글에 담당자 말 그대로 둔다 (H1 — attach_interview_cases).
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from collections.abc import Callable, Mapping, Sequence
from typing import Any, TypeVar

from pydantic import BaseModel, model_validator

from task_spec.interview.errors import OutputRejected
from task_spec.interview.text import numbers
from task_spec.llm.quotes import SECTION_MARKER, compact_for_quote, quote_in
from task_spec.schemas import KnownIncidentCase, PublicIncident
from task_spec.schemas.interview_incident import (
    FixDraft,
    IncidentDraftV5,
    IncidentFact,
    IncidentInterviewOutput,
    IncidentInterviewOutputV5,
)
from task_spec.schemas.interview_state import InterviewState, TeamContext
from task_spec.spec.incidents import condition_tail

Clean = Callable[[str], str]
M = TypeVar("M", bound=BaseModel)

FACT_LABELS: dict[IncidentFact, str] = {
    "symptom": "관찰된 증상",
    "root_cause": "확인된 원인과 근거",
    "accepted_fixes": "실제 조치와 결과",
    "conditions": "발생 조건 (정확한 규모는 몰라도 됩니다)",
    "naive_fix": "흔한 대응",
    "why_naive_fails": "흔한 대응이 실패하는 이유",
}
FOLLOW_UP_QUESTIONS: dict[IncidentFact, str] = {
    "symptom": "문제가 생긴 화면이나 요청에서 기대한 결과와 실제 결과가 어떻게 달랐나요? 오류 문구나 구체적인 예가 있으면 알려주세요.",
    "root_cause": "원인을 좁힐 때 확인한 로그·코드나 비교 결과는 무엇이었나요? 그 근거로 어떤 가능성을 제외했나요?",
    "accepted_fixes": "어떤 부분을 바꿨고, 같은 조건에서 다시 확인했을 때 결과가 어떻게 달라졌나요?",
    "naive_fix": "처음 시도한 대응은 무엇이었고, 시도한 뒤 어떤 결과를 보셨나요?",
    "why_naive_fails": "처음 시도한 대응이 문제를 해결하지 못했다고 판단한 근거는 무엇인가요?",
    "conditions": "문제가 생긴 경우와 정상인 경우를 비교하면 어떤 조건이 달랐나요? 동시에 처리한 작업이나 재시도 여부처럼 확인한 범위를 알려주세요.",
}
CONTENT_FIELDS = (
    "title",
    "symptom",
    "naive_fix",
    "root_cause",
    "why_naive_fails",
    "key_insight",
    "deep_structure",
    "surface",
    "tech",
    "notes",
    "hypotheses",
    "avoid_terms",
    "hidden_terms",
    "accepted_fixes",
    "source_literals",
)
REQUIRED_FIELDS = (
    "title",
    "symptom",
    "root_cause",
    "naive_fix",
    "why_naive_fails",
    "key_insight",
    "deep_structure",
    "accepted_fixes",
)
# 사례 출처·검증 상태·기능형 재료 — 모델이 추측하거나 담당자가 바꿀 수 없다. 기능형 재료·템플릿은 D2 가 확인된 사례에서
# 다시 만든다 — 여기서 고칠 수 있게 두면 가명화를 거치지 않은 값(dict 키 포함)이 LLM·DB 로 간다 (privacy-auditor H1)
IDENTITY_FIELDS = (
    "incident_id",
    "sub",
    "org",
    "url",
    "published",
    "source_lang",
    "verified",
    "task_pattern",
    "templates",
    "feature",
)
_QUOTATION_MARKS = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"'})
_UNCERTAIN = re.compile(r"모르|모름|미정|미상|불명|추정|가설|확인 전|확인되지")


def incident_digest(incident: PublicIncident) -> str:
    return hashlib.sha256(incident.model_dump_json().encode()).hexdigest()


def align_incident_evidence(
    evidence: dict[IncidentFact, list[str]], source: str
) -> tuple[dict[IncidentFact, list[str]], set[IncidentFact]]:
    """따옴표 모양만 달라진 인용은 실제 원문 구간으로 되돌린다."""
    masked = SECTION_MARKER.sub(lambda match: " " * len(match.group()), source)
    positions = [index for index, char in enumerate(masked) if not char.isspace()]
    folded = "".join(masked[index] for index in positions).translate(_QUOTATION_MARKS)
    aligned: dict[IncidentFact, list[str]] = {}
    repaired: set[IncidentFact] = set()
    for field, quotes in evidence.items():
        aligned[field] = []
        for quote in quotes:
            original = quote
            if not quote_in(quote, source):
                needle = compact_for_quote(quote).translate(_QUOTATION_MARKS)
                offset = folded.find(needle) if needle else -1
                if offset >= 0:
                    original = source[positions[offset] : positions[offset + len(needle) - 1] + 1]
                    repaired.add(field)
            aligned[field].append(original)
    return aligned, repaired


# 근거로 칠 인용의 최소 크기 (#352 M4) — 원문에 글자 그대로 있기만 하면 한 글자('다')·한 낱말('중복') 인용도 그 칸을 채운 것으로 쳤다.
# 두 낱말 이상이거나 공백 뺀 글자 수가 이만큼이면 받는다 ('재시도 금지'·'OOMKilled' 는 받고 '중복'·'OOM' 은 다시 묻는다)
_QUOTE_MIN_CHARS = 6


def substantive_quote(quote: str) -> bool:
    """근거로 칠 인용 — 두 낱말 이상이거나 공백 뺀 글자 수가 _QUOTE_MIN_CHARS 이상 (#352 M4)."""
    words = quote.split()
    return len(words) >= 2 or len("".join(words)) >= _QUOTE_MIN_CHARS


def evidence_missing(field: IncidentFact, quotes: list[str], source: str) -> bool:
    """그 칸을 다시 물을지 — 인용이 없거나, 원문에 없는 인용·'미정'이 있거나, 근거로 칠 만한 인용(substantive_quote)이 하나도 없거나,
    원인·조치 칸 인용이 불확실하다고 말할 때."""
    return (
        not quotes
        or not any(substantive_quote(quote) for quote in quotes)
        or any(
            quote.strip() in ("미정", "아직 미정") or not quote_in(quote, source)
            for quote in quotes
        )
        or field in ("root_cause", "accepted_fixes")
        and any(_UNCERTAIN.search(quote) for quote in quotes)
    )


def _clean_strings(value: object, clean: Clean) -> object:
    if isinstance(value, str):
        return clean(value)
    if isinstance(value, list):
        return [_clean_strings(v, clean) for v in value]
    if isinstance(value, dict):
        return {k: _clean_strings(v, clean) for k, v in value.items()}
    return value


def validate_incident(incident: PublicIncident, *, clean: Clean) -> PublicIncident:
    """내용 칸·인터뷰 항목·기능형 재료의 글을 `clean` 에 통과시키고 필수 칸을 확인한다."""
    data = incident.model_dump(mode="json")
    for field in CONTENT_FIELDS:
        data[field] = _clean_strings(data[field], clean)
    if any(not data[k] for k in REQUIRED_FIELDS) or any(not v for v in data["accepted_fixes"]):
        raise ValueError("증상·원인·조치·함정과 원리를 모두 확인해 주세요")
    for case in data.get("known_incident_cases", []):
        case["interview_text"] = clean(case["interview_text"])
        case["answer_text"] = clean(case["answer_text"])
    data["feature"] = _clean_strings(data.get("feature"), clean)
    return PublicIncident.model_validate(data)


# ── 사례 v5 출력 → v4 꼴 (#351 순서 3 — 묶음 C) ─────────────────────────────────────────────────────────────────────────
# v5 초안에는 정체 칸이 없다 (#352 M5 를 구조로). 자리값으로 채워 PublicIncident 로 만들고, prepare_incident 가 회사 사례 id·직군·[ORG_1]·
# 빈 출처·검증 안 됨·재료 없음으로 모두 덮는다 — 자리값은 저장되지 않는다
_DRAFT_IDENTITY: dict[str, Any] = {
    "incident_id": "co:draft:v5",
    "sub": "draft",
    "org": "",
    "url": "",
    "published": "",
    "source_lang": "ko",
    "verified": False,
}
# 모델이 조치 글 앞에 다시 쓴 태그 (이어진 것 모두) — 코드가 tag 칸으로 붙인다
_TAG_HEAD = re.compile(r"^(?:\s*\[(?:복구|재발 방지|진단)\])+\s*")
# README 꼴의 칸 표지 — 글 안에 있으면 함정 읽기(starter/traps.design_trap)가 거기서 함정을 시작하거나 끊는다. 낱말 경계 뒤의 '조건'·
# '함정'만 — '전제조건:'·'제약조건-' 같은 낱말 속 글자는 건드리지 않는다
_MARKER = re.compile(r"\b(조건|함정)\s*(?:[:：]|[—–-]+)\s*")
_TRAP_PAREN = re.compile(r"\b함정(\s*)\(")  # '함정(…)' 도 design_trap 의 함정 표지다
# design_trap 의 정규식은 낱말 경계를 보지 않는다 — '보안함정:' 처럼 낱말 속 '함정' 표지도 함정을 시작하고, 함정 글 안의 '전제조건:' 도
# 함정을 거기서 끊는다. 그래서 '함정' 표지는 어느 칸에서나, '조건' 표지는 함정 칸에서만 낱말 속 글자까지 푼다 (파서는 바꾸지 않는다)
_TRAP_ANY = re.compile(r"함정\s*(?:[:：]|[—–-]+)\s*")
_TRAP_PAREN_ANY = re.compile(r"함정(\s*)\(")
_COND_ANY = re.compile(r"조건\s*(?:[:：]|[—–-]+)\s*")
# 빈 칸 대신 쓴 말 (끝의 마침표·공백을 뗀 뒤 전체가 이 꼴) — '— 함정: 없음' 을 남기면 함정 읽기가 '없음' 을 함정으로 센다
_NONE_TEXT = re.compile(
    r"(?:(?:해당\s*(?:사항\s*)?|특이\s*사항\s*|함정\s*|조건\s*)?없(?:음|다|습니다|어요))|n\s*/?\s*a|none|null|[-—–]+",
    re.IGNORECASE,
)


def none_like(text: str) -> bool:
    """빈 칸 대신 쓴 말인가 ('없음.'·'해당 사항 없음'·'N/A'·'-' 등) — 사례 정답 조치와 재료 허용 설계(interview.task.design_line)가 같이 쓴다.
    남기면 '— 함정: 없음' 을 starter.traps.design_trap 이 함정으로 읽는다 (반박 검토 2차 2)."""
    inner = text.strip(" .。")
    if (
        inner[:1] in "([" and inner[-1:] in ")]"
    ):  # '(없음)'·'[N/A]' 처럼 괄호로 감싼 꼴 (반박 검토 3차 1)
        inner = inner[1:-1].strip(" .。")
    return bool(_NONE_TEXT.fullmatch(inner))


class EmptyFixAction(ValueError):
    """조치 글이 비었다 (공백뿐이거나 태그만) — 출력 검증 오류로 형식 재요청을 탄다 (fix_output_model)."""


def _fix_part(text: str, *, label: str = "") -> str:
    """정답 조치 한 칸의 글 → README 꼴 한 항목 안의 글. 한 줄로 모으고, 모델이 앞에 다시 쓴 칸 이름(label)을 떼고, 항목 구분 ' / '
    (생성 입력 incident_block·사례 인터뷰 글이 조치를 ' / ' 로 잇는다)·칸 구분 ' — '(조건·함정 구분)·칸 표지('조건:'·'함정:'·'함정(')를
    풀어 쓴다 — 항목을 나누거나 함정을 읽는 쪽이 칸 안의 글에서 잘못 나누지 않게. 조건·함정 칸(label)의 '없음' 꼴은 빈 칸으로 본다."""
    text = " ".join(text.split())
    if label:
        text = re.sub(rf"^{label}\s*(?:[:：]|[—–-]+)\s*", "", text)
    text = text.replace(" / ", "·").replace(" — ", ", ")
    text = _TRAP_PAREN.sub(r"오답\1(", _MARKER.sub(r"\1 ", text))
    text = _TRAP_PAREN_ANY.sub(r"오답\1(", _TRAP_ANY.sub("함정 ", text))
    if label == "함정":
        text = _COND_ANY.sub("조건 ", text)
    text = text.strip(" /—–")
    return "" if label and none_like(text) else text


def readme_fix(fix: FixDraft) -> str:
    """구조화한 정답 조치 → README 꼴 `[태그] 조치 — 조건: … — 함정: …` (조건·함정은 있을 때만). 태그 점검(spec/material_rules.untagged_fixes)·
    ' / ' 점검이 공개 사례와 같은 기준으로 읽는다. 조치 글 앞에 모델이 다시 쓴 태그는 이어진 것 모두 떼고 tag 칸의 태그를 붙인다 (태그는
    구조로 정한다). 조치 글이 공백뿐이거나 태그를 뗀 뒤 비면 EmptyFixAction(ValueError) — 사례 프롬프트 호출에서는 출력 검증
    (fix_output_model)이 불러 형식 재요청을 탄다."""
    action = _fix_part(_TAG_HEAD.sub("", fix.action))
    if not action:
        raise EmptyFixAction("action 이 비었음 — 바꾼 것을 글로 쓴다 (태그는 tag 칸에만)")
    text = f"[{fix.tag}] {action}"
    if condition := _fix_part(fix.condition, label="조건"):
        text += f" — 조건: {condition}"
    if trap := _fix_part(fix.trap, label="함정"):
        text += f" — 함정: {trap}"
    return text


def fix_output_model(model: type[M]) -> type[M]:
    """사례 프롬프트 출력 모델 → llm.call 의 검증 모델. v5(IncidentInterviewOutputV5) 이상이면 정답 조치를 README 꼴로 바꿀 수 있는지
    (readme_fix)를 출력 검증에 더한 하위 모델 — 조치 글이 비면 클라이언트가 형식 재요청을 하고, 또 비면 SchemaViolation (③ 은 다시 시도
    안내, ⑤ 정리 턴은 이전 초안). 한자 막기(llm/hanja.korean_only)와 같은 방식 — 렌더된 출력 스키마·프롬프트 해시는 그대로고 이 모델은
    저장되지 않는다 (incident_output 이 바로 v4 꼴로 바꾼다). 재요청 문구에는 칸 위치만 싣는다. v4 는 그대로."""
    if not issubclass(model, IncidentInterviewOutputV5):
        return model

    class Readme(model):  # type: ignore[valid-type,misc]
        @model_validator(mode="after")
        def _readme_fixes(self) -> Any:
            for i, fix in enumerate(self.incident.accepted_fixes if self.incident else []):
                try:
                    readme_fix(fix)
                except EmptyFixAction as exc:
                    raise ValueError(f"incident.accepted_fixes[{i}].{exc}") from None
            return self

    Readme.__name__ = Readme.__qualname__ = model.__name__
    return Readme


class _CleanupDraftV5(IncidentDraftV5):
    """⑤ 정리 턴의 검증 모델 — 정답 조치 밖 칸은 비어도 받는다 (정리 턴은 정답 조치·흔한 처방·실패 이유만 쓰고 나머지는 지금 초안 그대로라,
    2026-12-01 dev: 정리 모드에서 모델이 흔한 처방·실패 이유를 비워 형식 오류로 정리 턴 2/10 이 실패했다). 비운 칸은 fill_cleanup_draft 가
    지금 초안에서 채운다. 렌더된 출력 스키마는 v5 그대로 (이 모델은 검증에만)."""

    title: str = ""
    symptom: str = ""
    root_cause: str = ""
    naive_fix: str = ""
    why_naive_fails: str = ""
    key_insight: str = ""
    deep_structure: str = ""


def cleanup_output_model(model: type[M]) -> type[M]:
    """⑤ 정리 턴의 llm.call 검증 모델 — v5 출력에서 incident 를 _CleanupDraftV5 로 (정답 조치는 그대로 필수, README 꼴 검사도 —
    fix_output_model 과 함께 쓴다). v4 는 정리 턴이 없다 — 그대로."""
    if not issubclass(model, IncidentInterviewOutputV5):
        return model

    class Cleanup(model):  # type: ignore[valid-type,misc]
        incident: _CleanupDraftV5 | None = None

    Cleanup.__name__ = Cleanup.__qualname__ = model.__name__
    return Cleanup


def fill_cleanup_draft(parsed: BaseModel, base: PublicIncident) -> BaseModel:
    """정리 턴 출력의 비운 사례 칸을 지금 초안(base)에서 채우고(정답 조치 밖), 모델의 '빠진 칸'·질문은 버린다 — 정리 턴은 대화를 마친
    사례를 정리하는 단계라 되묻지 않는다. 채운 뒤 IncidentDraftV5 로 다시 검증한다 (v4 꼴 변환 incident_output 이 읽는 모델)."""
    if not isinstance(parsed, IncidentInterviewOutputV5) or parsed.incident is None:
        return parsed
    data = parsed.incident.model_dump()
    for key in IncidentDraftV5.model_fields:
        if key != "accepted_fixes" and data.get(key) in ("", None, []) and hasattr(base, key):
            data[key] = getattr(base, key)
    filled = IncidentDraftV5.model_validate(data)
    return IncidentInterviewOutputV5(
        question="",
        conditions=parsed.conditions,
        evidence=parsed.evidence,
        missing_fields=[],
        incident=filled,
    )


def incident_output(parsed: BaseModel) -> IncidentInterviewOutput:
    """사례 프롬프트 출력 → prepare_incident 가 받는 v4 꼴. v4(IncidentInterviewOutput)는 그대로, v5(IncidentInterviewOutputV5)는 사례 칸을
    그대로 옮기고 조치를 README 꼴(readme_fix)로, 정체 칸은 자리값으로 채운다 (prepare_incident 가 덮는다). 글 검사·근거·수치 대조는
    prepare_incident 가 두 판에 똑같이 한다."""
    if isinstance(parsed, IncidentInterviewOutput):
        return parsed
    if not isinstance(parsed, IncidentInterviewOutputV5):
        raise TypeError(f"사례 프롬프트의 출력 모델이 아님: {type(parsed).__name__}")
    incident = None
    if parsed.incident is not None:
        incident = PublicIncident.model_validate(
            {
                **parsed.incident.model_dump(mode="json", exclude={"accepted_fixes"}),
                "accepted_fixes": [readme_fix(f) for f in parsed.incident.accepted_fixes],
                **_DRAFT_IDENTITY,
            }
        )
    return IncidentInterviewOutput(
        incident=incident,
        conditions=parsed.conditions,
        evidence=parsed.evidence,
        missing_fields=parsed.missing_fields,
        question=parsed.question,
    )


# 팀 맥락 칸 이름에 든 숫자 (expected_outcome_90_days → '90') — 모델 입력(assessment_context)의 칸 이름이라 비고에 옮겨 쓴다
CONTEXT_LABEL_NUMBERS = frozenset(numbers(" ".join(TeamContext.model_fields)))


def prepare_incident(
    output: IncidentInterviewOutput,
    *,
    incident_id: str,
    sub: str,
    source: str,
    check: Clean,
    number_source: str | None = None,
) -> tuple[PublicIncident | None, list[IncidentFact], str]:
    """모델 출력 → (사례 초안 | None, 빠진 칸, 다음 질문). 근거 인용이 원문(source — 담당자 진술)에 없거나 불확실하면 그 칸을 다시
    묻는다. 수치는 number_source(모델이 본 입력 전체 — 공고 줄·팀 맥락 포함, 없으면 source)에 있어야 한다 (#351 M16).
    모델의 발생 조건 요약(conditions)은 완성 판정에만 쓴다 — 증상에 붙이지 않는다 (H1: '겉 증상' 으로 생성 입력에 가 원인이 드러나는
    조건이 지원자 상황 글로 샜다. 발생 조건은 attach_interview_cases 가 사례 인터뷰 글에 담당자 말 그대로 둔다)."""
    evidence, _ = align_incident_evidence(output.evidence, source)
    missing = set(output.missing_fields)
    for field in FACT_LABELS:
        if evidence_missing(field, evidence.get(field, []), source):
            missing.add(field)
    if not output.conditions.strip():
        missing.add("conditions")
    if missing or output.incident is None:
        fields = [f for f in FACT_LABELS if f in missing] or list(FACT_LABELS)
        question = check(output.question)
        return None, fields, question or FOLLOW_UP_QUESTIONS[fields[0]]
    # 출처·조직·검증 상태는 모델이 추측하거나 공개 사례에서 가져올 수 없다.
    data = output.incident.model_dump(mode="json")
    data.update(
        incident_id=incident_id,
        sub=sub,
        org="[ORG_1]",
        url="",
        published="",
        source_lang="ko",
        verified=False,
        known_incident_cases=[],
        # 재료·템플릿은 ⑧ 재료 단계가 정한다 (#352 M5 — 출력 모델이 이미 버린다. 사례형 직군은 재료 없이 등록된다)
        feature=None,
        templates=[],
    )
    candidate = validate_incident(PublicIncident.model_validate(data), clean=check)
    # 사례 칸의 수는 원문에 있어야 한다. 비고(notes)도 재료 분석·함정 틀·⑤ 검증 LLM 입력으로 가므로 대조한다 — 다만 '제공된 맥락'을
    # 쓰라는 지시대로 팀 맥락 칸 이름의 '90일'을 옮긴 것은 받는다 (#351 M16, 두 번째 반박 검토 1). 그 수를 다른 칸에는 허용하지 않는다
    allowed = numbers(source if number_source is None else number_source)
    content = json.dumps(
        {k: getattr(candidate, k) for k in CONTENT_FIELDS if k != "notes"}, ensure_ascii=False
    )
    if (numbers(content) - allowed) or (numbers(candidate.notes) - allowed - CONTEXT_LABEL_NUMBERS):
        raise OutputRejected(
            "인터뷰에 근거가 없는 수치가 생성되었습니다. 답변을 보완해 다시 시도해 주세요"
        )
    return candidate, [], ""


CONDITIONS_TOLD = "발생 조건(담당자 진술): "  # 확인된 사례 인터뷰 글의 발생 조건 줄 머리 (H1)
# 발생 조건 줄의 글자 상한 — 모델이 대화 글(4000자)·프로젝트 글(20000자)을 통째로 인용해도 사례 인터뷰 글(KnownIncidentCase 12000자)을
# 넘겨 그 턴이 실패하지 않게. 인용에서만 정하므로 ④ 에서 다시 만들어도 같다
_TOLD_MAX = 2000


def told_conditions(evidence: Mapping[IncidentFact, Sequence[str]]) -> str:
    """발생 조건 근거 인용 — 담당자 말 그대로 (가명화한 진술에서 대조를 거친 인용, 겹친 인용은 한 번). 완성 초안은 늘 있다 —
    prepare_incident 가 conditions 인용이 없으면 초안을 내지 않는다. _TOLD_MAX 를 넘으면 앞부분만."""
    quotes = (q.strip() for q in evidence.get("conditions", []))
    told = " / ".join(dict.fromkeys(q for q in quotes if q))
    return told if len(told) <= _TOLD_MAX else told[: _TOLD_MAX - 1].rstrip() + "…"


def conditions_told(
    evidence: Mapping[IncidentFact, Sequence[str]], summary: str, check: Clean
) -> str:
    """사례 인터뷰 글의 발생 조건 — 근거 인용(told_conditions), 인용이 없으면 모델 요약을 글 검사(check)에 통과시켜."""
    return told_conditions(evidence) or (check(summary.strip()) if summary.strip() else "")


def attach_interview_cases(
    incident: PublicIncident, state: InterviewState, *, conditions: str | None = None
) -> PublicIncident:
    """여러 사건이 아니라 한 사건의 정상 진술과 실패한 시도 한 건이다.

    확인된 사례 글에 발생 조건 줄(CONDITIONS_TOLD)을 둔다 (H1 — 증상 꼬리 대신). conditions 를 주지 않으면 상태의 근거 인용
    (incident_evidence) 그대로 — ④ 에서 다시 만들어도 ③ 과 같다. ③·⑤ 정리 턴은 상태에 넣기 전의 새 근거로 conditions_told 를 준다.
    같은 공고 재료 입력(spec/incidents.known_cases_block)·⑤ 검증 입력(check_answer 의 사례 JSON)이 이 글을 본다.

    배포 전에 ③ 을 마친 진행 중 인터뷰 — 초안 증상에 옛 꼬리(spec/incidents.condition_tail)가 있으면 증상에서 떼고, 근거 인용이 없을 때만
    그 조건을 발생 조건 줄로 쓴다 (꼬리와 줄이 겹치지 않게)."""
    if state.incident_case_id is None:
        state.incident_case_id = str(uuid.uuid4())
    symptom, tail = condition_tail(incident)
    told = told_conditions(state.incident_evidence) if conditions is None else conditions
    told = told or tail
    incident = incident.model_copy(update={"symptom": symptom})
    text = "\n".join(
        [
            f"관찰된 증상: {incident.symptom}",
            *([f"{CONDITIONS_TOLD}{told}"] if told else []),
            f"확인한 원인과 근거: {incident.root_cause}",
            "조치와 결과: " + " / ".join(incident.accepted_fixes),
        ]
    )
    cases = [KnownIncidentCase(case_id=state.incident_case_id, interview_text=text, is_trap=False)]
    trap = state.trap_answers
    if trap and not trap.unknown:
        if state.trap_case_id is None:
            state.trap_case_id = str(uuid.uuid4())
        failed = (
            f"처음 시도한 대응: {trap.attempted_fix}\n관찰한 결과: {trap.observed_result}\n"
            f"실패한 이유: {trap.why_failed}"
        )
        cases.append(
            KnownIncidentCase(case_id=state.trap_case_id, interview_text=failed, is_trap=True)
        )
    return incident.model_copy(update={"known_incident_cases": cases})


def edited_incident(
    incident: PublicIncident, draft: PublicIncident, *, pseudonymize: Clean
) -> PublicIncident:
    """담당자가 고친 사례. 출처·검증 상태·기능형 재료·인터뷰 항목 구분은 바꿀 수 없고, 바뀐 글만 가명화한다.

    바뀌지 않은 칸은 저장된 가명화 글 그대로 둔다 — 다시 탐지기에 넣으면 문맥이 달라 새 토큰이 생겨 검증 지문이 바뀔 수 있다.
    """
    if any(getattr(incident, k) != getattr(draft, k) for k in IDENTITY_FIELDS):
        raise ValueError("사례 ID·직군·출처와 원문 검증 상태는 변경할 수 없습니다")
    if [(c.case_id, c.is_trap) for c in incident.known_incident_cases] != [
        (c.case_id, c.is_trap) for c in draft.known_incident_cases
    ]:
        raise ValueError("확인된 사례와 실패한 시도의 UUID·구분은 바꿀 수 없습니다")
    if not incident.known_incident_cases or any(
        not c.answer_text.strip() for c in incident.known_incident_cases
    ):
        raise ValueError("모든 기준 답안을 입력해 주세요")
    new, old = incident.model_dump(mode="json"), draft.model_dump(mode="json")

    def changed(value: object, before: object) -> object:
        return value if value == before else _clean_strings(value, pseudonymize)

    for field in CONTENT_FIELDS:
        new[field] = changed(new.get(field), old.get(field))
    old_cases = {c["case_id"]: c for c in old.get("known_incident_cases", [])}
    for case in new.get("known_incident_cases", []):
        before = old_cases.get(case["case_id"], {})
        for key in ("interview_text", "answer_text"):
            case[key] = changed(case[key], before.get(key))
    # 바뀐 칸도 기존 칸도 저장 전 같은 검사(필수 칸)를 받는다 — 글은 이미 가명화했으므로 그대로 통과시킨다
    return validate_incident(PublicIncident.model_validate(new), clean=lambda text: text)
