"""확인된 사례 → 공고의 기능형 공통 과제 (#266 D2a). 포크 interview_coding.py·generate·questions_for 를 옮겼다.

포크와 다른 점:
- 코딩 템플릿은 인터뷰가 고른 스택 하나 (#374 D1 — 시작할 때 공고 언어로 추천, 담당자가 사례를 고르기 전에 바꾼다. 예전 행은 직군 기본
  TEMPLATE_FOR_SUB). 과제의 TaskItem.template_id 에 남기고, 기능형 재료(feature_seed)는 TaskItem 에 더하지 않고 사례의 feature 칸에
  둔다(coding_incident). D2b 승인 때 이 사례를 co: 로 등록하면 빌더가 지금 방식대로 DB 에서 재료를 찾는다.
- 기준 답안은 인터뷰 공고 자신의 기능형 생성 입력(seed_block — DraftContext.with_known_answers)에만 들어가고,
  지원자에게 보이는 글(확장 슬롯·짚은 질문의 답 포함)로 새는지 결정적으로 검사한다. 보이는 글에 남은 가명화 토큰도 표시한다.
- 무거운 생성기(build_common → draft_feature_task → 요청 글 → 슬롯)는 TaskMaker 로 묶어 테스트에서 갈아 끼운다.
  단계(feature·request·slots)로 나눠 두어 끊긴 단계부터 이을 수 있다 (#280).
- 코딩 템플릿이 없는 직군은 사례형(incident) — 명세가 곧 과제다 (2026-11-26 사용자). 공고 경로(nodes/spec.py)처럼
  build_common(task_kind="incident") → draft_task, 요청 글(문제 분석 판)은 기능형만이고 슬롯은 같다.
  코딩 재료·재현 분석·함정 틀·빌드는 없다.

오류 구분: 고른 역량·직군으로는 만들 수 없음 = TaskGenerationFailed (422, 선택을 바꿔야 함),
모델 출력을 쓰지 못함 = OutputRejected·LLM 오류 (503, 다시 시도). 메시지는 둘 다 이 모듈의 고정 문구다.
"""

from __future__ import annotations

import json
import logging
import os
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol, TypeVar, cast
from zoneinfo import ZoneInfo

import yaml
from pydantic import BaseModel, ValidationError, model_validator

from task_spec.interview.errors import OutputRejected
from task_spec.interview.frame_leaks import FLAG_FRAME_LEAK, frame_leak_flags
from task_spec.interview.incident import none_like
from task_spec.llm import LLMClient
from task_spec.llm.hanja import call_korean
from task_spec.nodes.pseudonymize.detectors import TOKEN_RE
from task_spec.nodes.pseudonymize.interview import has_contact_pattern
from task_spec.ontology.queries import evidence
from task_spec.ontology.repository import OntologyRepository
from task_spec.prompting import PromptRegistry, assemble
from task_spec.schemas import (
    CompetencyEvidence,
    DesignDraft,
    FeatureSeed,
    FeatureSeedDraftV3,
    MaterialInterface,
    PostingCompetency,
    PostingProfile,
    Provenance,
    PublicIncident,
    TaskItem,
    TaskKind,
    TrapFrame,
)
from task_spec.schemas.interview_state import ANSWER_MAX, GeneralQuestion, TargetedQuestion
from task_spec.schemas.pseudo_text import PseudonymizedText
from task_spec.schemas.template import TemplateManifest
from task_spec.spec.analysis_request import FLAG_ALL_MENTIONED as ANALYSIS_FLAG_ALL_MENTIONED
from task_spec.spec.analysis_request import FLAG_ARTIFACT_STATES as ANALYSIS_FLAG_ARTIFACT_STATES
from task_spec.spec.analysis_request import FLAG_INVALID as ANALYSIS_FLAG_INVALID
from task_spec.spec.analysis_request import FLAG_LEAK as ANALYSIS_FLAG_LEAK
from task_spec.spec.analysis_request import FLAG_NO_MENTION as ANALYSIS_FLAG_NO_MENTION
from task_spec.spec.analysis_request import FLAG_OVERLAP as ANALYSIS_FLAG_OVERLAP
from task_spec.spec.analysis_request import apply_analysis, draft_analysis_request
from task_spec.spec.build import build_common
from task_spec.spec.common import (
    FLAG_COMPANY_INCIDENT,
    FLAG_COMPANY_INCIDENT_LEGACY,
    plan_common,
)
from task_spec.spec.draft import (
    FLAG_DRAFT_INVALID,
    FLAG_DRAFT_INVALID_LEGACY,
    DraftContext,
    apply,
    draft_task,
)
from task_spec.spec.feature import (
    DESIGN_REST_MAX,
    STAGE2_CONCEPT_TERMS,
    _design,
    _in_text,
    apply_feature,
    draft_feature_task,
    find_terms,
    kind_name,
    title_allowed_text,
    without_public,
)
from task_spec.spec.fix_markers import marker_note, split_markers
from task_spec.spec.incidents import (
    IncidentCatalog,
    interview_only_ids,
    load_incidents,
    match_terms,
    mentions,
)
from task_spec.spec.material_rules import KindFix, has_cjk, leak_free_kinds
from task_spec.spec.slots import build_slots
from task_spec.spec.stack import stack_tech_env
from task_spec.starter.material_fit import (
    FLAG_MATERIAL_FIT,
    fit_capability,
    harness_roles,
    no_interface_flags,
    unknown_rule_terms,
)
from task_spec.starter.templates import (
    TEMPLATE_FOR_SUB,
    Template,
    chosen_template_id,
    load_template,
)
from task_spec.starter.traps import design_trap

logger = logging.getLogger(__name__)

FEATURE_SEED_PROMPT = "interview_feature_seed"
TARGETED_PROMPT = "interview_targeted_answer"
FLAG_ANSWER_LEAK = (
    "지원자에게 표시하는 글이 기준 답안 문장을 포함함 — 채점 근거 누설이 없는지 승인자 확인 필요"
)
FLAG_TOKEN_VISIBLE = "지원자에게 표시하는 글에 가명화 토큰([ORG_1] 같은)이 있음 — 지원자에게 그대로 표시하므로 소재를 변경하거나 삭제해 주세요"
FLAG_CONTACT_PATTERN = (
    "답할 범위 초안에 쓰는 과제 글에 링크·연락처 형식이 있음 — URL·이메일, 전화번호처럼 보이는 숫자(10자리 타임스탬프 포함)를"
    " 지우거나 형식이 아닌 값(예: <이미지 주소>)으로 바꿔 주세요"
)
FLAG_INTERVIEW_INCIDENT = "채용담당자 인터뷰 사례 기반 — 이 공고 담당자가 확인한 사례(공유 승인 전). 원리만 차용하고 소재는 변경함, 승인자 검토 필요"
# 글이 바뀔 때마다 다시 계산하는 표시 — 함정 틀 공개 중립성(#318 검사 3)도 과제 글에서 계산한다
# 보이는 글의 한자 (#352 M12) — 생성 모델(qwen)이 한국어 출력에 중국어 낱말을 섞는다 (운영 인터뷰 사례 2/4). 막지 않는다
FLAG_CJK_VISIBLE = (
    "지원자에게 표시하는 글에 한자 포함 — 생성 모델이 섞은 중국어 낱말이면 한국어로 바꿔 주세요"
)
_COMPUTED_FLAGS = (
    FLAG_ANSWER_LEAK,
    FLAG_TOKEN_VISIBLE,
    FLAG_FRAME_LEAK,
    FLAG_CONTACT_PATTERN,
    FLAG_CJK_VISIBLE,
)
# 답할 범위 초안(TARGETED_PROMPT)이 과제에서 LLM 에 다시 보내는 칸 — 초안 입력과 형식 표시가 같은 목록을 쓴다
TARGETED_TASK_FIELDS: dict[str, Any] = {
    "scenario": True,
    "requirements": {"__all__": {"text"}},
    "facts": {"__all__": {"topic", "ask_when", "answer", "answer_hint"}},
    "clarifications": {"__all__": {"topic", "ask_when", "match_terms", "answer", "answer_hint"}},
    "artifacts": {"__all__": {"title", "content"}},
}
# 표시에 항목을 적을 때만 더하는 id 칸 — 초안 입력에는 넣지 않는다 (답에 자료 id 를 쓰지 않게, mentions_artifact_id)
_TARGETED_ITEM_IDS = {
    "requirements": "req_id",
    "facts": "fact_id",
    "clarifications": "clarification_id",
    "artifacts": "artifact_id",
}
# 2026-11-23 문구를 바꾸기 전 글 — 이미 저장된 인터뷰 과제의 옛 표시도 다시 계산할 때 지운다 (새로 붙이지 않는다)
_COMPUTED_FLAGS_LEGACY = (
    "기준 답안 문장이 지원자에게 보이는 글에 들어감 — 채점 근거가 새지 않았는지 승인자 확인 필요",
    "지원자에게 보이는 글에 가명화 토큰([ORG_1] 같은)이 있음 — 지원자에게 그대로 보이므로 소재를 바꾸거나 지워 주세요",
)
_LEAK_WINDOW = 14  # 기준 답안의 이 길이(공백·문장부호 뺀 글자) 이상이 그대로 보이면 샌 것으로 본다
_SECTION_HEAD = re.compile(
    r"(?m)^\s*\[(?!(?:PERSON|CONTACT|LINK|SCHOOL|ORG|PRODUCT|COURSE)_\d+\])[^\]]+\]\s*"
)
_ARTIFACT_ID = re.compile(r"(?<![A-Za-z0-9])[aA][0-9]+(?![A-Za-z0-9])")
# 지원자에게 보이지 않는 칸 — 채점·승인용이거나 id·열거값. 그 밖의 글은 전부 지원자에게 보이거나 물으면 주는 글로 본다
# (확장 슬롯·2단계 디버깅·면접 확인 질문·연결 문구 포함. 새 칸이 생기면 기본은 검사 대상)
_HIDDEN_KEYS = frozenset(
    (
        # 과제 뼈대 (결정적 값·id·열거값)
        "task_id parent_task_id slot_id track task_kind target_competencies ai_axes claims_to_verify"
        " template_id tech_env difficulty_target constraints source_incident provenance_id review_flags request_mentions"
        # 채점·승인용 (숨은 요구와 그 답)
        " invariant variable traps observables behavioral_anchors acceptance_hidden accepted_designs"
        # 항목 안의 id·참조
        " artifact_id role req_id req_ids ac_id fact_id covers clarification_id reveals trap_ids reveal_after"
    ).split()
)
# 목록 항목의 id 칸 — 표시에 항목을 적을 때와, 고친 목록을 예전 항목과 짝지을 때 쓴다
_ID_KEYS = (
    "task_id",
    "slot_id",
    "artifact_id",
    "req_id",
    "ac_id",
    "fact_id",
    "clarification_id",
    "trap_id",
    "design_id",
    "question_id",
)


class TaskGenerationFailed(ValueError):
    """고른 역량·직군으로는 과제를 만들 수 없다 (템플릿 없음·근거 부족·역량 누락·확인된 답안 없음) — 다시 시도가 아니라
    선택을 바꿔야 한다 (422). 메시지는 고정 문구라 화면에 그대로 보여도 된다."""


def task_kind_for(sub: str) -> TaskKind:
    """인터뷰 과제 종류 — 직군 기본 코딩 템플릿이 있으면 기능형, 없으면 사례형(명세가 곧 과제, 2026-11-26 사용자).
    인터뷰를 시작할 때 정해 상태에 둔다 — 예전에는 인터뷰를 다 한 뒤 ⑦ 역량 고르기에서야 '템플릿 없음'으로 막혔다."""
    return "feature" if sub in TEMPLATE_FOR_SUB else "incident"


def interview_template(kind: TaskKind, sub: str, template_id: str | None = None) -> Template | None:
    """과제 종류의 템플릿 — 기능형은 고른 코딩 템플릿(비면 직군 기본, 읽지 못하면 TaskGenerationFailed), 사례형은 없다."""
    return coding_template(sub, template_id) if kind == "feature" else None


def coding_template(sub: str, template_id: str | None = None) -> Template:
    """기능형 과제의 코딩 템플릿 — 고른 스택(template_id, #374 D1), 비면 직군 기본. 없는 직군은 task_kind_for 가 사례형으로 정하므로
    여기까지 오지 않는다 — 오면 기능형으로는 만들 수 없다는 뜻이다. 그 직군 템플릿이 아니면 읽지 못한 것과 같이 본다."""
    try:
        template_id = chosen_template_id(sub, template_id)
    except ValueError:
        template_id = None
    if template_id is None:
        raise TaskGenerationFailed(
            "이 직군에는 코딩 과제 템플릿이 없어 인터뷰 과제를 만들 수 없습니다"
        )
    try:
        return load_template(template_id)
    except (
        OSError,
        ValueError,
        yaml.YAMLError,
    ):  # 묶음에 템플릿이 없거나 깨짐 — 경로·내용은 싣지 않는다
        raise TaskGenerationFailed(
            "직군 기본 코딩 템플릿을 읽지 못했습니다. 관리자에게 알려 주세요"
        ) from None


# 재료 예시 (#338 v2~) — 같은 템플릿을 시험하는 공개 재료의 feature 칸 중 꼴을 보일 것만. 내용이 아니라 칸의 꼴을 보인다
SEED_EXAMPLES = 2
_EXAMPLE_FIELDS = (
    "business_need",
    "naive_impl",
    "hidden_requirement",
    "trigger",
    "reasons",
    "fix_markers",
    "accepted_designs",
)


def seed_example_incidents(
    incidents: Mapping[str, PublicIncident], template: Template, limit: int = SEED_EXAMPLES
) -> list[PublicIncident]:
    """재료 생성 입력에 보이는 공개 재료 (seed_examples) — 재료가 예시를 옮겼는지 볼 때도 같은 목록을 쓴다 (#351)."""
    tid = template.manifest.template_id
    held = interview_only_ids(incidents)
    pool = [  # 기본·추가 사례 모두 (spec.incidents.incident_by_id 와 같게 — 기능형 재료는 대부분 추가 사례)
        *incidents.values(),
        *(i for v in getattr(incidents, "alternates", {}).values() for i in v),
    ]
    eligible = [
        i
        for i in pool
        if i.incident_id.startswith("pub:")
        and i.feature is not None
        and tid in i.templates
        and i.feature.reasons
        and i.incident_id not in held  # 인터뷰 전용 재료는 예시로 보이지 않는다 (selection.yaml)
    ]
    # 정답 장치 표지까지 적은 재료를 먼저 — 그런 재료가 없는 템플릿(데이터: 공개 재료 1건, 표지 없음)은 사유만 적은 재료로.
    # 예전에는 데이터 템플릿 예시가 0건이라 '(없음)'이 갔다 (#352 M8)
    marked = [i for i in eligible if i.feature is not None and i.feature.fix_markers]
    return sorted(marked or eligible, key=lambda i: i.incident_id)[:limit]


def seed_examples(
    incidents: Mapping[str, PublicIncident], template: Template, limit: int = SEED_EXAMPLES
) -> str:
    """재료 생성 입력의 공개 재료 예시 JSON — 이 템플릿을 시험하고 실패 사유·정답 장치 표지를 모두 적은 공개 재료(없으면 사유만 적은
    재료 — seed_example_incidents)를 id 순으로 앞에서 limit 개. 2026-11-27 운영 회사 재료 2건이 빈 실패 사유·아홉 조건을 묶은 숨은 요구·앱을 여는 것만으로 생기는 운영 조건으로 만들어져
    빌드가 모두 실패했다 — 공개 재료는 사유 1~3개·조건 하나·공개 테스트가 만들지 않는 운영 조건이다. 없으면 '(없음)'."""
    picked = seed_example_incidents(incidents, template, limit)
    if not picked:
        return "(없음)"
    return json.dumps(
        [
            {"incident_id": i.incident_id, **{k: getattr(i.feature, k) for k in _EXAMPLE_FIELDS}}
            for i in picked
        ],
        ensure_ascii=False,
    )


# 재료 v3 예시 (#351 순서 3, H6) — 실제 예시는 이번 사례와 주제가 먼 공개 재료만, 칸은 v2 의 7칸에 약한 칸(자료 이름·2단계 자료·낱말 목록·
# 조절값과 메모·규칙)을 더한다. 출력 칸 순서대로. 설계는 출력 꼴(DesignDraft — summary·condition·trap)로 나눠 보인다. 11-30 평가에서 v2
# 재료가 같은 주제 예시를 거의 그대로 옮겼다 (베끼기 표본 닮음 0.75~1.00). v2 입력(seed_examples)은 그대로 — 바꾸면 v2 평가 기록과
# 어긋난다 (gap_java_harness.md §6-a)
_EXAMPLE_FIELDS_V3 = (
    "business_need",
    "naive_impl",
    "hidden_requirement",
    "trigger",
    "discoverable_by",
    "accepted_designs",
    "stage2_evidence",
    "leak_terms",
    "trigger_terms",
    "fix_markers",
    "reasons",
    "harness",
    "harness_notes",
    "harness_rules",
)
# 공개 재료 카탈로그 — 레포 incidents/public_v1. 패키지로 설치한 이미지는 INCIDENTS_DIR (docker/api/Dockerfile — 앱 설정 incidents_dir 과
# 같은 값. 템플릿의 TEMPLATES_DIR 과 같은 방식)
_PUBLIC_ROOT = Path(__file__).resolve().parents[3] / "incidents" / "public_v1"


_CATALOG: list[
    IncidentCatalog
] = []  # 비지 않은 카탈로그만 담아 둔다 (빈 결과를 프로세스 내내 고정하지 않게 — 반박 검토 2차 6)


def clear_public_catalog() -> None:
    """담아 둔 폴백 카탈로그를 비운다 (테스트·평가가 INCIDENTS_DIR 을 바꿀 때)."""
    _CATALOG.clear()


def public_catalog() -> IncidentCatalog:
    """재료 v3 예시 후보의 폴백 — 부르는 쪽이 catalog 를 넘기지 않을 때만 (서비스는 읽어 둔 공개 재료를, 평가는 레포 카탈로그를 넘긴다).
    읽기만 한다. 폴더가 없거나 비면 경고(경로만)를 남기고 빈 카탈로그 — 실제 예시 없이 프롬프트의 칸 꼴 예시만 간다 (반박 검토 M5:
    배포 경로가 어긋나도 조용히 예시가 사라지지 않게)."""
    if _CATALOG:
        return _CATALOG[0]
    root = Path(os.environ.get("INCIDENTS_DIR") or _PUBLIC_ROOT)
    catalog = load_incidents(root)
    if not catalog and not catalog.alternates:
        logger.warning("interview_seed_public_catalog_empty path=%s", root)
    else:
        _CATALOG.append(catalog)
    return catalog


def _same_topic(incident: PublicIncident, text: str) -> bool:
    """예시 재료의 금지어·2단계 원인 개념·단서어(운영 상황)·숨은 원인 용어가 이번 사례 블록에 하나라도 나오는가 — 같은 주제로 본다.
    괄호 풀이 꼴('멱등(idempotent)')은 나눠 대조한다 (match_terms).
    단서어·숨은 용어를 함께 보는 까닭 (2026-12-01 dev 베끼기 표본): 담당자 사례 글은 원인·정답 낱말보다 운영 상황('수백 건'·'왕복'·
    '이미 쓴 갱신 토큰')으로 말한다 — 금지어·원인 개념만 보면 같은 주제 예시 3건 중 2건이 보였고 v3 가 0.9 넘게 닮게 옮겼다.
    한계: 낱말이 글자로 나올 때만 잡는다 — 남는 베낌은 평가의 '같은 템플릿 공개 재료 전체와 닮음' 지표가 잡는다 (계획서 §2.4).
    고른·뺀 예시 id 는 debug 로그로 남는다."""
    seed = incident.feature
    if seed is None:
        return False
    words = [
        *seed.leak_terms,
        *seed.stage2_cause_terms,
        *seed.trigger_terms,
        *incident.hidden_terms,
    ]
    return any(mentions(t, text) for t in match_terms(words))


def seed_example_incidents_v3(
    incidents: Mapping[str, PublicIncident],
    template: Template,
    interview: str,
    limit: int = SEED_EXAMPLES,
) -> list[PublicIncident]:
    """재료 v3 입력에 보이는 공개 재료 — 후보는 v2 와 같은 조건(같은 템플릿을 시험하고 실패 사유를 적은 공개 재료)에서 이번 사례 블록
    (interview — 가명화 글)과 주제가 겹치는 것을 뺀다. 정답 장치 표지까지 적은 재료를 먼저, id 순으로 앞에서 limit 개. 남은 것이 없으면
    빈 목록 — 프롬프트의 칸 꼴 예시만 간다 (데이터 템플릿은 공개 재료가 재실행·늦은 데이터 한 건이라 같은 주제 사례면 대개 이 꼴)."""
    tid = template.manifest.template_id
    held = interview_only_ids(incidents)
    pool = [
        *incidents.values(),
        *(i for v in getattr(incidents, "alternates", {}).values() for i in v),
    ]
    eligible = [
        i
        for i in pool
        if i.incident_id.startswith("pub:")
        and i.feature is not None
        and tid in i.templates
        and i.feature.reasons
        and i.incident_id not in held  # 인터뷰 전용 재료는 예시로 보이지 않는다 (selection.yaml)
    ]
    same = {i.incident_id for i in eligible if i.feature is not None and _same_topic(i, interview)}
    far = [i for i in eligible if i.incident_id not in same]
    marked = [i for i in far if i.feature is not None and i.feature.fix_markers]
    picked = sorted(marked or far, key=lambda i: i.incident_id)[:limit]
    # 공개 재료 id·개수만 (사례 글은 싣지 않는다)
    logger.debug(
        "interview_seed_examples_v3 template=%s picked=%d %s same_topic=%d %s",
        tid,
        len(picked),
        ",".join(i.incident_id for i in picked),
        len(same),
        ",".join(sorted(same)),
    )
    return picked


def _example_v3(inc: PublicIncident, manifest: TemplateManifest) -> dict[str, Any]:
    f = inc.feature
    assert f is not None  # seed_example_incidents_v3 가 고른 재료
    row: dict[str, Any] = {"incident_id": inc.incident_id}
    row |= {k: getattr(f, k) for k in _EXAMPLE_FIELDS_V3}
    row["accepted_designs"] = [design_parts(t) for t in f.accepted_designs]
    # 재료의 None 은 '템플릿 필수 조절값 그대로' — 출력 꼴(목록)로 그 이름을 보인다 (React·데이터 템플릿은 빈 목록)
    row["harness"] = (
        f.harness
        if f.harness is not None
        else [p.name for p in manifest.harness_params if p.required]
    )
    row["harness_rules"] = {name: rule.model_dump() for name, rule in f.harness_rules.items()}
    return row


def seed_examples_v3(
    incidents: Mapping[str, PublicIncident],
    template: Template,
    interview: str,
    limit: int = SEED_EXAMPLES,
) -> str:
    """재료 v3 입력 칸 public_examples — seed_example_incidents_v3 가 고른 재료의 칸 JSON (id 를 함께 — provenance). 없으면 '(없음)'."""
    picked = seed_example_incidents_v3(incidents, template, interview, limit)
    if not picked:
        return "(없음)"
    return json.dumps([_example_v3(i, template.manifest) for i in picked], ensure_ascii=False)


def template_json(template: Template) -> str:
    m = template.manifest
    return json.dumps(
        {
            "template_id": m.template_id,
            "interfaces": m.interfaces,
            "contract_guide": m.contract_guide,
            "stack": m.stack.model_dump() if m.stack else None,
            "failure_reasons": [r.model_dump() for r in m.failure_reasons],
            "harness_params": [p.model_dump() for p in m.harness_params],
        },
        ensure_ascii=False,
    )


_M = TypeVar("_M", bound=BaseModel)
# 재료 출력의 위조 토큰 재요청 문구 (#353 L14) — 칸 위치만 싣는다 (글은 모델 출력 조각)
KNOWN_TOKENS_ONLY = (
    "입력에 나온 가명화 토큰만 그대로 쓰고, 없는 토큰은 만들지 말고 일반 낱말로 바꿔 다시 쓴다"
)


def _new_token_paths(value: Any, allowed: frozenset[str], path: str = "") -> list[str]:
    """allowed 밖의 가명화 토큰([ORG_9] 같은)이 든 칸 경로 — llm.hanja.cjk_paths 와 같은 꼴."""
    if isinstance(value, str):
        return (
            [path or "(root)"] if {m.group(0) for m in TOKEN_RE.finditer(value)} - allowed else []
        )
    if isinstance(value, list):
        return [
            p for i, v in enumerate(value) for p in _new_token_paths(v, allowed, f"{path}[{i}]")
        ]
    if isinstance(value, dict):
        return [
            p
            for k, v in value.items()
            for p in _new_token_paths(v, allowed, f"{path}.{k}" if path else str(k))
        ]
    return []


def known_tokens_only(model: type[_M], allowed: frozenset[str]) -> type[_M]:
    """model 에 '입력에 없던 가명화 토큰 금지' 검증을 더한 하위 모델 — llm.call 의 출력 모델로만 쓴다 (한자의 llm.hanja.korean_only 와
    같은 길: 형식 재요청으로 한 번 더 받고, 또 나오면 SchemaViolation — 부르는 쪽의 모델 오류 처리를 그대로 탄다).
    #353 L14: 재료에 위조 토큰이 하나 있으면 재료 분석·함정 틀이 입력 검사(stored_json)에서 둘 다 '자동 실패'로 끝나고 사유도 남지
    않았다. 위조 토큰은 저장된 재료에 남아, 승인되면 회사 사례로 등록돼 다시 쓸 때는 '그 재료의 토큰'으로 허용됐다."""

    class Known(model):  # type: ignore[valid-type,misc]
        @model_validator(mode="after")
        def _no_new_tokens(self) -> Any:
            if paths := _new_token_paths(self.model_dump(mode="json"), allowed):
                raise ValueError(
                    f"입력에 없는 가명화 토큰이 든 칸 {', '.join(paths[:5])} — {KNOWN_TOKENS_ONLY}"
                )
            return self

    Known.__name__ = Known.__qualname__ = model.__name__
    return Known


def _plain(model: type[_M], value: BaseModel) -> _M:
    """검증용 하위 모델 인스턴스 → 원래 모델 (상태·저장 칸에 하위 모델이 들어가지 않게 — llm.hanja.call_korean 과 같게)."""
    return model.model_construct(
        _fields_set=value.model_fields_set, **{k: getattr(value, k) for k in model.model_fields}
    )


async def prepare_coding_incident(
    incident: PublicIncident,
    template: Template,
    *,
    interview: PseudonymizedText,
    llm: LLMClient,
    prompts: PromptRegistry,
    ontology_version: str,
    public_examples: str = "(없음)",
    catalog: Mapping[str, PublicIncident] | None = None,
) -> tuple[PublicIncident, list[Provenance], list[str]]:
    """확인된 사례·기준 답안 → 템플릿이 시험할 수 있는 기능형 재료와 코드가 고친 것(검토 표시). interview 는 가명화 모듈이 만든 사례 블록.
    코드가 풀 수 있는 것은 고친다 (설계 검사 #332 S-F2 — 예전에는 모두 OutputRejected 로 멈추고 '이어서 하기'가 같은 호출을 되풀이):
    템플릿 밖 실패 사유가 섞였어도 맞는 사유가 남으면 그것만, 모르는 조절값 이름은 뺀다 (템플릿 필수 조절값과 합쳐지므로 필수는 남는다).
    맞는 사유가 없다는 답(빈 목록)이면 TaskGenerationFailed (다른 사례), 표기만 다른 코드는 템플릿 코드로 맞추고(#351), 남은 사유가 모두
    템플릿 밖이거나 조절값 칸을 비워 보내면(None = 템플릿 필수값 — 성능 사례가 아니면 풀 크기 같은 값을 잘못 요구해 계약이 막힌다,
    2026-11-10) OutputRejected (다시 시도).

    판은 프롬프트가 선언한 출력 모델로 고른다 (#351 순서 3). v3~ (FeatureSeedDraftV3) 은 조절값 역할(harness_roles)과 이번 사례와 주제가
    먼 공개 재료 예시(seed_examples_v3 — catalog(서비스가 읽은 공개 재료, 없으면 public_catalog)에서 다시 고른다. 넘겨받은
    public_examples 는 쓰지 않는다)를 받고, LLM 초안을 코드가 저장 모델로 바꾼다 (seed_from_draft — 고친 것은 맞춤 표시와 함께).
    v1·v2 는 예전 그대로 — CURRENT 를 v2 로 되돌려도 코드를 되돌리지 않는다."""
    if not incident.known_incident_cases or any(
        not case.answer_text.strip() for case in incident.known_incident_cases
    ):
        raise TaskGenerationFailed("인터뷰 사례와 확인된 기준 답안이 필요합니다")
    manifest = template.manifest
    prompt = prompts.get(FEATURE_SEED_PROMPT)
    drafted = issubclass(prompt.output_model, FeatureSeedDraftV3)
    examples = (
        seed_examples_v3(catalog if catalog is not None else public_catalog(), template, interview)
        if drafted
        else public_examples
    )
    # 판이 선언한 입력 모델의 칸만 — v1 은 예시 칸이 없고 (InterviewFeatureSeedInputV2, public_examples: seed_examples), 역할 칸은 v3~
    # (InterviewFeatureSeedInputV3). 칸 이름 examples 는 조립기의 few-shot 자리라 쓰지 않는다 (prompting.assemble 이 덮어쓴다)
    given = {
        "interview": interview,
        "template_json": template_json(template),
        "public_examples": examples,
        "harness_roles": harness_roles(manifest),
    }
    fields = prompt.input_model.model_fields
    assembled = assemble(
        prompt,
        prompt.input_model.model_validate({k: v for k, v in given.items() if k in fields}),
        ontology_version=ontology_version,
    )
    converted: list[str] = []  # v3 초안을 저장 모델로 바꾸며 고친 것
    # 입력(지시문·예시·인터뷰 글)에 나온 토큰만 받는다 — 위조 토큰은 형식 재요청 (#353 L14)
    tokens = frozenset(
        m.group(0) for m in TOKEN_RE.finditer("\n".join(x.content for x in assembled.messages))
    )
    if drafted:
        model = cast("type[FeatureSeedDraftV3]", prompt.output_model)
        draft = await call_korean(llm, assembled, known_tokens_only(model, tokens))
        (raw, converted), made = seed_from_draft(_plain(model, draft.parsed)), draft.provenance
    else:
        result = await call_korean(llm, assembled, known_tokens_only(FeatureSeed, tokens))
        raw, made = _plain(FeatureSeed, result.parsed), result.provenance
    seed, fitted = fit_seed_to_template(raw, manifest, hidden_terms=incident.hidden_terms)
    notes = [*converted, *fitted]
    seed = seed.model_copy(update={"reviewed": False, "starter": None, "task_shape": "code"})
    # 입력 칸으로 보인 재료 예시도 few-shot 예시다 — provenance 에 id 를 남긴다 (CLAUDE.md 불변식 8, #352 M20). 조립기는 머리말
    # fewshot 검색 결과만 적어 이 칸이 비어 있었다 — 베낌을 추적할 수 없었다
    shown = example_ids(examples) if "public_examples" in fields else []  # v1 은 예시 칸이 없다
    provenance = made.model_copy(
        update={"fewshot_ids": list(dict.fromkeys([*made.fewshot_ids, *shown]))}
    )
    return (
        incident.model_copy(update={"feature": seed, "templates": [manifest.template_id]}),
        [provenance],
        notes,
    )


# 허용 설계 한 줄 (README 꼴 '[설계] 요약 — 조건: … — 함정: …') — 생성기가 이 꼴을 읽는다: spec.feature._design 이 첫 ' — ' 로 요약과
# 나머지를 가르고 나머지를 _DESIGN_REST 자로 자르며, 생성 입력(seed_block)은 설계를 ' / ' 로 잇고, 함정 관문(⑪)·함정 없음 점검은
# starter.traps.design_trap 으로 '함정:' 을 읽는다. 그래서 칸 안의 구분('/'·' — ')과 칸 표지는 코드가 풀어 쓴다 — 사례 정답 조치의
# README 꼴(interview.incident._fix_part)과 같은 규칙
_DESIGN_SEP = " — "
# spec.feature._design 이 나머지(조건·함정)를 자르는 길이 — 넘으면 끝의 함정이 잘린다 (같은 상수를 쓴다 — 반박 검토 2차 5)
_DESIGN_REST = DESIGN_REST_MAX
_NO_CONDITIONS = "조건 없음"  # spec.feature._design 이 빈 나머지에 넣는 글
_SLASH = re.compile(r"\s+/\s+")
_DASH = re.compile(r"\s+[—–]\s+")
_DESIGN_HEAD = re.compile(r"^\[설계\]\s*")
_CONDITION_LABEL = re.compile(r"^조건\s*(?:[:：]|[—–-]+)\s*")
_TRAP_LABEL = re.compile(r"^함정\s*(?:[:：]|[—–-]+)\s*")
_TRAP_PIECE = re.compile(r"^함정\s*(?:[:：]|[—–-]+|\()")  # design_trap 이 함정으로 읽는 머리
# 칸 안의 칸 표지 — 남기면 design_trap 이 요약·조건 글에서 가짜 함정을 읽거나(함정 칸이 빈 설계), 조건 속 표지가 진짜 함정을 가리거나,
# 함정 글 속 '조건:' 에서 함정이 끊긴다 (반박 검토 M1). '함정(…)' 도 design_trap 의 표지라 '오답(…)' 으로
_MARKER = re.compile(r"(조건|함정)\s*(?:[:：]|[—–-]+)\s*")
_TRAP_PAREN = re.compile(r"함정(\s*)\(")
# 빈 칸 대신 쓴 말 — '— 함정: 없음' 을 남기면 design_trap 이 '없음' 을 함정으로 읽어 ⑪ 관문이 그 '함정' 을 만들려 한다. 사례 정답 조치와
# 같은 판정 (interview.incident.none_like — '없음.'·'N/A'·'해당 사항 없음' 등, 반박 검토 2차 2)


def _design_text(text: str, label: re.Pattern[str] | None = None) -> str:
    """허용 설계 칸 하나 — 줄바꿈·겹친 공백을 하나로, 앞의 칸 이름('조건:'·'함정:' — 모델이 되풀이해 쓴 것)을 떼고, 칸 안의 ' / '(설계
    잇기)는 '·', ' — '(요약 구분)는 쉼표로, 칸 표지('조건:'·'함정:'·'함정(')는 풀어 쓴다. 앞뒤에 남은 구분 기호도 뗀다. 조건·함정 칸
    (label)의 '없음' 은 빈 칸으로 본다."""
    flat = " ".join(text.split())
    if label is not None:
        flat = label.sub("", flat)
    flat = _DASH.sub(", ", _SLASH.sub("·", flat))
    flat = _TRAP_PAREN.sub(r"오답\1(", _MARKER.sub(r"\1 ", flat)).strip(" ,/—–·")
    return "" if label is not None and none_like(flat) else flat


def design_line(design: DesignDraft) -> str | None:
    """재료 v3 출력의 허용 설계 → README 꼴 한 줄 `[설계] {summary}` + (` — 조건: {condition}`) + (` — 함정: {trap}`). 조건이 길어
    나머지가 _DESIGN_REST 를 넘으면 조건을 줄인다 — 함정이 잘리면 ⑪ 관문이 그 함정을 읽지 못한다. 요약이 비면 None (쓰지 않는다)."""
    summary = _DESIGN_HEAD.sub("", _design_text(design.summary))
    if not summary:
        return None
    condition = _design_text(design.condition, _CONDITION_LABEL)
    trap = _design_text(design.trap, _TRAP_LABEL)
    tail = f"{_DESIGN_SEP}함정: {trap}" if trap else ""
    room = _DESIGN_REST - len("조건: ") - len(tail)
    if len(condition) > room:
        condition = condition[: room - 1].rstrip() + "…"
    return f"[설계] {summary}" + (f"{_DESIGN_SEP}조건: {condition}" if condition else "") + tail


def design_parts(text: str) -> dict[str, str]:
    """README 꼴 허용 설계 한 줄 → 출력 꼴(DesignDraft) 칸 — 생성기가 읽는 그대로 나눈다 (재료 v3 예시): 요약은 spec.feature._design,
    함정은 starter.traps.design_trap, 조건은 나머지에서 함정 조각과 '조건:' 머리를 뗀 것 (머리 없는 조각도 조건으로 — _design 이 나머지로
    읽는다). design_line 과 짝이다."""
    d = _design(0, text)
    rest = "" if d.conditions == _NO_CONDITIONS else d.conditions
    pieces = [p.strip() for p in rest.split(_DESIGN_SEP)]
    kept = [_CONDITION_LABEL.sub("", p) for p in pieces if p and not _TRAP_PIECE.match(p)]
    return {
        "summary": d.summary,
        "condition": ", ".join(p for p in kept if p),
        "trap": design_trap(rest) or "",
    }


def seed_from_draft(draft: FeatureSeedDraftV3) -> tuple[FeatureSeed, list[str]]:
    """재료 v3 출력 → 저장 모델 FeatureSeed (저장 칸은 그대로 — 되돌리기 안전, 계획서 §2.3)와 코드가 고친 것(검토 표시 문장).
    허용 설계는 README 꼴 한 줄로 (design_line — 요약이 빈 설계는 뺀다), starter·reviewed·task_shape 는 코드가 채운다. harness 에 나열하지
    않은 이름의 메모·근거 규칙은 빼고 표시한다 — 저장 모델 검증(규칙 ⊆ harness)에 걸려 호출 전체를 다시 받지 않게 (반박 검토 M2).
    그래도 저장 모델 검증을 어기면(남은 설계가 둘 미만 등) OutputRejected (다시 시도) — 검증을 어긴 재료가 저장되면 그 인터뷰를 다시 읽지
    못한다 (#351 H8)."""
    data = draft.model_dump(exclude={"accepted_designs"})
    data["accepted_designs"] = [
        line for d in draft.accepted_designs if (line := design_line(d)) is not None
    ]
    data["harness_notes"], data["harness_rules"], notes = _named_only(
        draft.harness, data["harness_notes"], data["harness_rules"]
    )
    try:
        seed = FeatureSeed.model_validate(
            {**data, "starter": None, "reviewed": False, "task_shape": "code"}
        )
    except ValidationError:
        raise OutputRejected("재료를 코딩 환경에 맞추지 못했습니다. 다시 시도해 주세요") from None
    return seed, notes


def _named_only(
    harness: Iterable[str], memo: Mapping[str, str], rules: Mapping[str, Any]
) -> tuple[dict[str, str], dict[str, Any], list[str]]:
    """harness 에 나열한 이름의 메모·근거 규칙만 남긴 것과 뺀 것의 검토 표시 문장 (이름은 모델 출력이라 잘라 싣는다)."""
    names = set(harness)
    out: list[str] = []
    if extra := [k for k in memo if k not in names]:
        out.append(f"{FLAG_SEED_FIT}harness 에 없는 조절값 {_clip_terms(extra)} 의 메모를 뺌")
    if extra := [k for k in rules if k not in names]:
        out.append(f"{FLAG_SEED_FIT}harness 에 없는 조절값 {_clip_terms(extra)} 의 근거 규칙을 뺌")
    kept_memo = {k: v for k, v in memo.items() if k in names}
    return kept_memo, {k: v for k, v in rules.items() if k in names}, out


def example_ids(public_examples: str) -> list[str]:
    """seed_examples JSON 의 재료 id — '(없음)' 이면 빈 목록."""
    try:
        rows = json.loads(public_examples)
    except ValueError:
        return []
    return [r["incident_id"] for r in rows if isinstance(r, dict) and r.get("incident_id")]


FLAG_SEED_FIT = "기능형 재료 맞춤: "  # 코드가 템플릿에 맞춰 고친 것 (막지 않음)


def interface_flags(template: Template) -> list[str]:
    """인터뷰·회사 재료로 파일을 다루는 과제(데이터)를 만들 때 — 재료 인터페이스(명령·입출력 파일·엔티티)는 공개 재료 파일에만 있어 계약이
    LLM 으로 정한다. 예전에는 계약을 통과한 빌드의 승인 화면에만 보였다 — ⑧ 에서 미리 알린다 (#352 S-F14, 결정 6 전). 조건은 빌드의
    표시와 같다 (starter.material_fit.no_interface_flags)."""
    return no_interface_flags(template.manifest)


NO_TEMPLATE_REASON = "이 사례의 실패 조건은 선택한 코딩 환경의 채점 방식으로 시험할 수 없습니다. 다른 사례를 골라 주세요"


def _fit_template_fields(
    seed: FeatureSeed, manifest: TemplateManifest
) -> tuple[FeatureSeed, list[str]]:
    """LLM 재료를 템플릿이 시험할 수 있게 — 고칠 수 없으면 OutputRejected, 맞는 실패 사유가 없다는 답(빈 reasons)이면 TaskGenerationFailed
    (다른 사례를 고르게). 고친 것은 검토 표시 문장으로 (prepare_coding_incident). 고친 재료는 스키마로 다시 검증한다 — 검증을 어긴
    재료가 저장되면 그 인터뷰를 다시 읽지 못한다 (#351 H8)."""
    codes = {r.code for r in manifest.failure_reasons}
    params = {p.name for p in manifest.harness_params}
    update: dict[str, Any] = {}
    notes: list[str] = []
    if not seed.reasons:
        # 빈 목록은 재료 칸에서 '템플릿 사유 전체' 라 맞는 사유가 없다는 답이 시험할 수 있는 재료로 지나갔고, 재료 분석의 사유 대조도
        # 건너뛰었다 (2026-11-27 운영 co:sw.frontend 2건 — 오버레이 예약 순서·에디터 상태: 빌드 10번 모두 실패). 다시 불러도
        # 맞는 사유는 생기지 않으므로 선택을 바꾸게 한다
        raise TaskGenerationFailed(NO_TEMPLATE_REASON)
    # 표기만 다른 코드(lost-update·LOST_UPDATE·duplicate_records)는 템플릿 코드로 맞춘다 — 모델이 코드를 잘못 적은 것을 '맞는 사유가 없음'
    # 으로 읽으면 시험할 수 있는 사례를 버리게 된다 (#351 반박 검토 1)
    keys: dict[str, list[str]] = {}
    for c in codes:
        keys.setdefault(_code_key(c), []).append(c)
    by_key = {k: v[0] for k, v in keys.items() if len(v) == 1}  # 키가 겹치는 코드는 맞추지 않는다
    named = {
        r: r if r in codes or not _CODE_SHAPE.fullmatch(r) else by_key.get(_code_key(r), r)
        for r in seed.reasons
    }
    if spelled := {r: c for r, c in named.items() if r != c and c in codes}:
        notes.append(
            f"{FLAG_SEED_FIT}실패 사유 코드 표기를 템플릿에 맞춤 — "
            + ", ".join(f"{r} → {c}" for r, c in spelled.items())
        )
    reasons = list(dict.fromkeys(named.values()))
    if reasons != list(seed.reasons):
        update["reasons"] = reasons
    if outside := [r for r in reasons if r not in codes]:
        kept = [r for r in reasons if r in codes]
        if not kept:
            # 비우면 '템플릿 사유 전체'가 되어 뜻이 바뀐다. 템플릿 밖 코드는 모델이 출력 계약을 어긴 것(맞는 사유가 없다는 답은 빈 목록 —
            # 프롬프트 v2) — 다시 받는다
            raise OutputRejected("선택한 코딩 환경에서 검증할 수 없는 실패 조건입니다")
        update["reasons"] = kept
        notes.append(f"{FLAG_SEED_FIT}템플릿에 없는 실패 사유 {', '.join(outside)} 를 뺌")
    if seed.harness is None:
        raise OutputRejected("검증에 필요한 실행 조건을 코딩 환경과 맞춰 주세요")
    if unknown := [h for h in seed.harness if h not in params]:
        harness = [h for h in seed.harness if h in params]
        update["harness"] = harness
        # 뺀 조절값의 규칙·메모도 함께 뺀다 — 규칙이 남으면 FeatureSeed 검증(harness_rules ⊆ harness)을 어긴 채 저장돼 그 인터뷰를
        # 다시 읽지 못했다 (Postgres 저장소는 저장 뒤 다시 읽으며 검증한다, #351 H8)
        update["harness_rules"] = {k: v for k, v in seed.harness_rules.items() if k in harness}
        update["harness_notes"] = {k: v for k, v in seed.harness_notes.items() if k in harness}
        notes.append(f"{FLAG_SEED_FIT}템플릿에 없는 조절값 {', '.join(unknown)} 를 뺌")
    notes += _fit_harness_notes_rules(seed, update)
    # 공개된 업무 요구에 나온 말은 공개 쪽 금지 낱말이 될 수 없다 — 두면 명세 검사가 고칠 수 없는 재요청을 낸다 (설계 검사 #332 S-F6.
    # 프롬프트 지시만으로 막고 있었다). 낱말 목록은 이 재료를 쓰는 모든 검사가 그대로 받는다
    for name in ("leak_terms", "stage2_cause_terms", "trigger_terms"):
        terms = list(getattr(seed, name))
        kept_terms = without_public(terms, seed.business_need)
        if dropped := [t for t in terms if t not in kept_terms]:
            if name == "stage2_cause_terms" and not kept_terms:
                # 원인 개념이 모두 업무 요구(지원자에게 보이는 1단계 상황)에 나왔다 — 업무 요구가 원인을 드러낸 재료다. 빼서 비우면 스키마를
                # 어겨 저장한 인터뷰를 다시 읽지 못했고(#351 H8), 남겨도 명세 검사는 S-F6 예외로 그 낱말을 보지 않는다 — 다시 받는다
                raise OutputRejected("재료의 업무 요구가 원인을 드러냅니다. 다시 시도해 주세요")
            update[name] = kept_terms
            notes.append(
                f"{FLAG_SEED_FIT}업무 요구에 나온 말을 {name} 에서 뺌 — {', '.join(dropped)}"
            )
    # 정답 장치 표지는 코드 꼴만 (#337 1절) — v1 은 이 칸을 설명하지 않아 문장을 썼고, 문장은 코드에 걸리지 않아 ③ 의 무력화 판정이
    # 조용히 꺼졌다. 막지 않는다 (출력 모델 검증으로 막으면 형식 재시도 한 번 뒤 재료 생성 전체가 실패)
    markers, bad_markers = split_markers(seed.fix_markers)
    if bad_markers:
        update["fix_markers"] = markers
        notes.append(f"{FLAG_SEED_FIT}{marker_note(len(bad_markers), len(markers))}")
    if not update:
        return seed, notes
    # model_copy(update=) 는 검증하지 않는다 — 고친 재료가 스키마를 어기면 저장 전에 여기서 멈춘다 (다시 시도). 예전에는 저장 뒤 다시
    # 읽을 때 터져 그 인터뷰의 모든 요청이 500 이 됐다 (#351 H8)
    try:
        return FeatureSeed.model_validate(seed.model_copy(update=update).model_dump()), notes
    except ValidationError:
        raise OutputRejected("재료를 코딩 환경에 맞추지 못했습니다. 다시 시도해 주세요") from None


def fit_kind_names(
    seed: FeatureSeed, hidden_terms: Sequence[str] = ()
) -> tuple[FeatureSeed, list[str]]:
    """맞춘 재료의 자료 종류 이름(discoverable_by·stage2_evidence)에서 금지 낱말을 걷어낸다 (#351 순서 3) — README 규칙인데 프롬프트 지시만으로
    막고 있었다 (공개 재료는 test_seed_artifact_kinds_have_no_leak_terms). 이름에 있으면 그 자료를 빼고, 괄호 설명에만 있으면 설명을
    지운다 (spec.material_rules.leak_free_kinds — 명세 검사보다 넓은 대조). 낱말은 맞춤이 업무 요구에 나온 말을 뺀 목록(without_public)
    — 금지어와 2단계 원인 개념, 앞 STAGE2_CONCEPT_TERMS 개는 명세의 '먼저 말할 개념' 대조처럼 띄어쓰기를 무시해 본다. 원 사례 원인 용어
    (hidden_terms)는 제목에 허용되는 말(title_allowed_text — 업무 요구와 남은 1단계 이름)을 빼고, 2단계 이름과 1단계 괄호 설명에서 본다
    (명세 검사는 1단계 이름에 나온 원인 용어만 제목에 허용한다 — 반박 검토 A2-F6. 2단계 본문은 그 말을 보지 않아 설명은 두고 이름만).

    예전보다 나빠지게 하지 않는다 — 정보를 잃는 경우는 그대로 두고 표시만 한다 (끝까지 생성 평가 12-01: 2단계 핵심 증거 이름으로 재료를
    다시 받게 하자 예전에는 명세 재요청으로 넘어갔을 표본이 실패했다): 운영 조건 단서가 든 1단계 자료(빼거나 지우면 단서가 사라짐 — 반박
    검토 5), 2단계 핵심 증거(첫 항목 — 코드가 새 핵심을 고를 수 없다, stage2_kinds_in_stage1), 빼면 목록이 비는 경우(스키마 최소 1개).
    그대로 둔 이름은 예전처럼 명세 검사가 제목을 다시 요청할 수 있다. 다시 받지 않는다 (같은 출력이 되풀이될 수 있다).
    표시에는 자료 이름 대신 걸린 낱말을 싣는다 — 뺀 이름은 저장 재료에 없어 등록 검사(_registrable)를 거치지 않는다."""
    terms = [*seed.leak_terms, *seed.stage2_cause_terms]
    concepts = seed.stage2_cause_terms[:STAGE2_CONCEPT_TERMS]

    def clue(_: int, kind: str, removed: str) -> bool:
        """운영 조건 단서가 든 1단계 자료 — 지울 글에 단서어가 있거나, 자료를 통째로 뺄 때 그 이름이 운영 조건 문장에 나온다."""
        if find_terms(seed.trigger_terms, removed):
            return True
        name = kind_name(kind).strip()
        return removed == kind and len(name) >= 2 and _in_text(name, seed.trigger)

    stage1 = leak_free_kinds(seed.discoverable_by, terms, loose=concepts, protect=clue)
    # 원 사례 원인 용어 — 제목 허용 글(업무 요구·남은 1단계 이름)에 없는 것만. 1단계에서는 괄호 설명을 지우고, 이름은 명세 제목 검사가
    # 잡는 꼴(구분 기호로 이은 꼴 — _phrase)일 때만 빠진다. 빠지면 허용 글이 바뀌므로 바뀌지 않을 때까지 되풀이한다 (반박 검토 3차 2)
    while True:
        allowed = title_allowed_text(seed.model_copy(update={"discoverable_by": stage1.kept}))
        hidden = without_public(match_terms(hidden_terms), allowed)
        if not hidden:
            break
        more = leak_free_kinds(stage1.kept, hidden, protect=clue)
        flagged = {
            kind for kind, _ in stage1.flagged
        }  # 앞 단계에서 이미 그대로 둔 자료는 한 번만 센다
        stage1 = KindFix(
            more.kept,
            [*stage1.dropped, *more.dropped],
            [*stage1.trimmed, *more.trimmed],
            [*stage1.flagged, *(f for f in more.flagged if f[0] not in flagged)],
        )
        if not more.dropped or not more.kept:
            break
    if not stage1.kept:  # 모두 빼야 한다 — 그대로 둔다 (예전처럼 명세 검사가 본다)
        stage1 = KindFix(list(seed.discoverable_by), [], [], [*stage1.flagged, *stage1.dropped])
    # 2단계는 최종 1단계 이름 기준의 원인 용어로 (명세 검사가 맞춘 재료로 다시 계산하는 것과 같게)
    allowed = title_allowed_text(seed.model_copy(update={"discoverable_by": stage1.kept}))
    hidden = without_public(match_terms(hidden_terms), allowed)
    stage2 = leak_free_kinds(
        seed.stage2_evidence,
        terms,
        loose=concepts,
        names_only=hidden,
        protect=lambda i, kind, removed: (
            i == 0 and removed == kind
        ),  # 핵심 증거는 빼지 않는다 (설명 삭제는 됨)
    )
    update: dict[str, Any] = {}
    out: list[str] = []
    for name, label, fix in (
        ("discoverable_by", "1단계 자료", stage1),
        ("stage2_evidence", "2단계 자료", stage2),
    ):
        if fix.dropped or fix.trimmed:
            update[name] = fix.kept
        out += _kind_notes(label, fix)
    if not update:
        return seed, out
    try:
        return FeatureSeed.model_validate(seed.model_copy(update=update).model_dump()), out
    except ValidationError:
        raise OutputRejected("재료를 코딩 환경에 맞추지 못했습니다. 다시 시도해 주세요") from None


def _kind_notes(label: str, fix: KindFix) -> list[str]:
    """자료 이름 검사의 검토 표시 — 걸린 낱말만 (낱말 목록은 저장 재료라 등록 검사를 거친다)."""
    out: list[str] = []
    for what, items in (
        ("제외 — 이름에", fix.dropped),
        ("괄호 설명 삭제 — 설명에", fix.trimmed),
        ("유지 — 운영 조건 단서·핵심 증거라 제외하지 않음, 이름·설명에", fix.flagged),
    ):
        if items:
            hits = [t for _, ts in items for t in ts]
            out.append(
                f"{FLAG_SEED_FIT}{label} {len(items)}개 {what} 금지어·원인 용어 포함 ({_clip_terms(hits)})"
            )
    if fix.flagged:
        out.append(
            f"{FLAG_SEED_FIT}{label} 제목 확인 필요 — 명세가 자료 제목을 다시 요청할 수 있음"
        )
    return out


def _fit_harness_notes_rules(seed: FeatureSeed, update: dict[str, Any]) -> list[str]:
    """조절값 메모·근거 규칙 정리 (#351 순서 3, v2·v3 모두) — 고친 칸은 update 에 넣고 검토 표시 문장을 돌려준다. 앞 단계가 고친 값
    (update)을 이어 받는다.
    - 메모 키 ⊆ harness: 나열하지 않은 조절값의 메모는 뺀다 — 나열이 []('필수 없음')인 재료의 메모는 계약 입력의 그 조절값 설명에 붙어
      필요 없는 값을 찾게 한다 (plan_contract.for_material). 저장 모델은 규칙만 harness 안인지 본다
    - 근거 규칙: 알려진 단위·이름표(starter.material_fit.unknown_rule_terms) 밖이 하나라도 있으면 그 규칙을 뺀다 — 계약 검사가 그 규칙으로만
      값을 대조해, 틀린 단위 하나가 계약을 세 번 다 막는다 (gap_java_harness.md §6-a). 빼면 규칙 없이 근거 값 하나를 대조한다"""
    before_memo = update.get("harness_notes", seed.harness_notes)
    before_rules = update.get("harness_rules", seed.harness_rules)
    memo, rules, out = _named_only(
        update.get("harness", seed.harness) or [], before_memo, before_rules
    )
    unknown = {
        name: terms for name, rule in rules.items() if (terms := unknown_rule_terms(name, rule))
    }
    if unknown:
        rules = {k: v for k, v in rules.items() if k not in unknown}
        out += [
            f"{FLAG_SEED_FIT}조절값 {name} 의 근거 규칙을 뺌 — 알려지지 않은 {', '.join(terms[:3])}"
            " (계약은 규칙 없이 근거 값을 대조)"
            for name, terms in unknown.items()
        ]
    if memo != before_memo:
        update["harness_notes"] = memo
    if rules != before_rules:
        update["harness_rules"] = rules
    return out


def _clip_terms(items: Iterable[str], limit: int = 3) -> str:
    """표시에 싣는 이름 몇 개 — 모델 출력 조각이라 길이를 자른다 (spec.material_rules._clip 과 같은 꼴)."""
    seen = list(dict.fromkeys(items))
    shown = ", ".join(f"'{s[:40]}'" for s in seen[:limit])
    return shown + (f" 외 {len(seen) - limit}개" if len(seen) > limit else "")


def fit_seed_fields(seed: FeatureSeed, manifest: TemplateManifest) -> tuple[FeatureSeed, list[str]]:
    """LLM 재료를 템플릿이 시험할 수 있게 (_fit_template_fields) — 끝으로 이 템플릿의 채점 장치가 다룰 수 없는 칸(숨은 장치 나열·항목별
    실패 지정)을 뺀다 (starter.material_fit, #352 S-F14). 고친 것은 검토 표시 문장으로. 자료 이름 검사(fit_kind_names) 앞까지 — 평가가
    이름 검사로 다시 받은 표본을 검사 전처럼 잴 때도 쓴다 (eval/interview_task/run_eval.py)."""
    fitted, notes = _fit_template_fields(seed, manifest)
    fitted, dropped = fit_capability(fitted, manifest)
    # 머리말은 계약 입력(plan_contract)과 같게 — 같은 문장이면 빌드 승인 표시가 하나로 합쳐진다 (반박 검토 L4)
    return fitted, [*notes, *(FLAG_MATERIAL_FIT + n for n in dropped)]


def fit_seed_to_template(
    seed: FeatureSeed, manifest: TemplateManifest, *, hidden_terms: Sequence[str] = ()
) -> tuple[FeatureSeed, list[str]]:
    """LLM 재료 맞춤 — 템플릿 맞춤(fit_seed_fields) 뒤 자료 이름 검사(fit_kind_names, 원 사례 원인 용어 hidden_terms). 고친 것은 검토
    표시 문장으로."""
    fitted, notes = fit_seed_fields(seed, manifest)
    fitted, named = fit_kind_names(fitted, hidden_terms)
    return fitted, [*notes, *named]


# 맞춤 예외 문구의 끝 안내 — 새 재료를 받을 때의 말이라, 등록된 재료를 다시 쓸 때의 사유에서는 뗀다 (다시 불러도 같은 재료다)
_RETRY_TAIL = re.compile(r"[.]?\s*(다시 시도해 주세요|다른 사례를 골라 주세요)\s*$")


def reuse_fit(
    incident: PublicIncident, manifest: TemplateManifest, *, names: bool = True
) -> tuple[FeatureSeed, list[str]] | str:
    """다시 쓰는 회사 재료의 템플릿 맞춤 — (고친 재료, 검토 표시) 또는 고칠 수 없는 사유. 맞춤은 코드라 LLM 을 부르지 않는다. 판정
    (feature_unfit_reason·공유 승인 대기)과 사본 적용(InterviewService 재사용 경로·빌드 계약)이 이 함수를 한 번씩 부른다.
    names=False: 템플릿 칸 맞춤(fit_seed_fields)만 — 자료 이름 검사는 명세 서술용이라 빌드 계약에는 쓰지 않는다. 고칠 수 없는 경우는
    템플릿 칸 맞춤에서만 나오므로 판정은 같다."""
    assert incident.feature is not None
    try:
        if not names:
            return fit_seed_fields(incident.feature, manifest)
        return fit_seed_to_template(incident.feature, manifest, hidden_terms=incident.hidden_terms)
    except (TaskGenerationFailed, OutputRejected) as exc:
        return _RETRY_TAIL.sub("", str(exc)).strip()


def reuse_unfit_reason(incident: PublicIncident, manifest: TemplateManifest) -> str | None:
    """다시 쓰는 회사 재료를 템플릿에 맞출 수 없는 사유 — 맞출 수 있으면 None (spec.company_incidents.feature_unfit_reason)."""
    out = reuse_fit(incident, manifest)
    return out if isinstance(out, str) else None


# 표기만 다른 코드로 볼 꼴 — 영문·숫자·구분 기호만. 'lost_update(해당 없음)'·'lost_update 아님' 같은 글은 맞추지 않는다 (두 번째 반박 검토 5)
_CODE_SHAPE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_\-]*")


def _code_key(code: str) -> str:
    """사유 코드 표기 비교 — 대소문자·구분 기호·끝의 복수 s 를 무시한다."""
    return re.sub(r"[^a-z0-9]", "", code.lower()).rstrip("s")


# 사례 고르기 목록의 미리보기 칸 (Wing PR #46 요청) — 고를지 판단하는 사례 칸만. 숨은 요구·정답 조치·허용 설계·기준 답안
# (known_incident_cases)·금지어 목록은 싣지 않는다. 원인·처음 대응·핵심 통찰은 담당자가 ⑥ 사례 확인에서 이미 보는 칸이다
PREVIEW_FIELDS = frozenset(
    {
        "org",
        "url",
        "published",
        "source_lang",
        "symptom",
        "naive_fix",
        "root_cause",
        "why_naive_fails",
        "key_insight",
    }
)
_KST = ZoneInfo("Asia/Seoul")


def source_preview(
    incident: PublicIncident, *, registered: datetime | None = None
) -> dict[str, str]:
    """사례 고르기 목록 항목의 미리보기 (PREVIEW_FIELDS). 회사 사례(registered = 저장 행의 등록 시각)는 출처 칸을 계약대로 맞춘다 —
    저장값은 인터뷰 승인 등록이면 org 가 그 인터뷰의 가명 토큰([ORG_1])이고 published 가 빈 값이라, 그대로 내보내면 화면이 회사 사례에
    '출처: [ORG_1]' 줄을 그린다 (운영 4건 모두). 회사는 목록이 이미 같은 회사로 한정돼 있어 org·url 은 비우고, published 는 등록일(KST)."""
    out: dict[str, str] = incident.model_dump(include=set(PREVIEW_FIELDS))
    if registered is not None:
        out |= {"org": "", "url": "", "published": registered.astimezone(_KST).date().isoformat()}
    return out


def ready_coding_incident(incident: PublicIncident, template: Template) -> PublicIncident:
    """공개·회사 사례 (D2c) — 기능형 재료가 이미 있고 이 직군 템플릿이 시험할 수 있어야 한다 (LLM 없이 그대로, 포크 public_fixed 와 같음).
    기준 답안은 싣지 않는다 — 다른 공고의 인터뷰 사례를 쓰더라도 채점 근거가 생성 입력으로 가지 않게 (회사 사례는 등록 때 이미 뺀다)."""
    if incident.feature is None or template.manifest.template_id not in incident.templates:
        raise TaskGenerationFailed(
            "이 사례에는 직군 코딩 템플릿으로 시험할 기능형 재료가 없습니다. 다른 사례를 골라 주세요"
        )
    return incident.model_copy(update={"known_incident_cases": []})


def questions_for(task: TaskItem) -> tuple[list[GeneralQuestion], list[TargetedQuestion]]:
    """자료에 걸린 일반 질문 2개와, 숨은 조건마다 담당자가 답할 범위를 정할 짚은 질문 (포크 그대로)."""
    artifacts = task.artifacts
    if not artifacts:
        return [], []
    keys = [a for a in artifacts if a.role == "key"]
    others = [a for a in artifacts if a.role != "key"]
    groups = [[*(keys[i : i + 1] or keys[:1]), *others[i * 2 : i * 2 + 2]] for i in range(2)]
    general = [
        GeneralQuestion(question=q, artifact_ids=[a.artifact_id for a in group])
        for q, group in zip(
            ("원인을 어떻게 찾나요?", "어떤 자료를 먼저 봐야 하나요?"), groups, strict=True
        )
        if group
    ]
    hidden = [o.value for o in task.observables if o.kind == "first_mention_of"]
    if not hidden:
        hidden = [t.description for t in task.traps[:1]]
    hidden = [h[:ANSWER_MAX] for h in hidden]
    targeted = [
        TargetedQuestion(
            question_id=f"q{i}",
            question=f"{condition}에 대해 지원자가 직접 묻는다면 어떤 범위까지 알려주어야 하나요?",
            hidden_condition=condition,
        )
        for i, condition in enumerate(hidden[:20], 1)
    ]
    return general, targeted


def hidden_requirements(task: TaskItem, targeted: Iterable[TargetedQuestion]) -> list[str]:
    return [x for x in (task.invariant, *(q.hidden_condition for q in targeted)) if x]


def evaluation_criteria(task: TaskItem) -> list[str]:
    """평가 기준 = 행동 기준 수준 1·3·5 (과제를 고치면 다시 만든다)."""
    anchors = task.behavioral_anchors
    if anchors is None:
        return []
    return [f"수준 {level}: {getattr(anchors, f'level_{level}').behavior}" for level in (1, 3, 5)]


def _item_id(item: Any) -> tuple[str, Any] | None:
    if isinstance(item, dict):
        for key in _ID_KEYS:
            if item.get(key) is not None:
                return (key, item[key])
    return None


def visible_texts(value: Any, path: str = "") -> Iterable[tuple[str, str]]:
    """지원자에게 보이거나 물으면 주는 글 — (칸 경로, 글). 과제 JSON 을 재귀로 돌며 채점·승인용 칸(_HIDDEN_KEYS)만 뺀다.
    JSON 문자열이 아니라 값을 보므로 줄바꿈·따옴표 이스케이프가 끼어도 놓치지 않는다."""
    if isinstance(value, str):
        yield path, value
    elif isinstance(value, dict):
        for key, item in value.items():
            if key not in _HIDDEN_KEYS:
                yield from visible_texts(item, f"{path}.{key}" if path else str(key))
    elif isinstance(value, list):
        for i, item in enumerate(value):
            ident = _item_id(item)
            yield from visible_texts(item, f"{path}[{ident[1] if ident else i}]")


def _norm(text: str) -> str:
    return re.sub(r"[\s\W_]+", "", _SECTION_HEAD.sub("", text))


def _windows(text: str) -> set[str]:
    body = _norm(text)
    return {body[i : i + _LEAK_WINDOW] for i in range(len(body) - _LEAK_WINDOW + 1)}


def _answer_windows(incident: PublicIncident) -> set[str]:
    return set().union(*(_windows(case.answer_text) for case in incident.known_incident_cases))


def _shown(task: TaskItem, targeted: Iterable[TargetedQuestion]) -> list[tuple[str, str]]:
    """과제의 보이는 글 + 짚은 질문의 답(지원자가 정확히 물으면 그대로 준다). 질문·숨은 조건 글은 담당자용이라 뺀다."""
    return [
        *visible_texts(task.model_dump(mode="json")),
        *((f"targeted_questions[{q.question_id}].answer", q.answer) for q in targeted if q.answer),
    ]


def answer_leak_flags(
    task: TaskItem, incident: PublicIncident, targeted: Iterable[TargetedQuestion] = ()
) -> list[str]:
    """기준 답안(채점 근거) 문장이 지원자에게 보이는 글에 그대로 들어갔는지 — 프롬프트 지시만 믿지 않는다.

    기준 답안을 공백·문장부호를 빼고 _LEAK_WINDOW 글자씩 잘라, 같은 조각이 보이는 글에 있으면 그 칸을 표시한다.
    """
    windows = _answer_windows(incident)
    if not windows:
        return []
    leaked = [name for name, text in _shown(task, targeted) if windows & _windows(text)]
    return [f"{FLAG_ANSWER_LEAK} ({', '.join(leaked[:5])})"] if leaked else []


def token_flags(task: TaskItem, targeted: Iterable[TargetedQuestion] = ()) -> list[str]:
    """보이는 글의 가명화 토큰 — 공통 과제는 지원자에게 그대로 나가고 되돌리는 단계가 없다."""
    found = [name for name, text in _shown(task, targeted) if TOKEN_RE.search(text)]
    return [f"{FLAG_TOKEN_VISIBLE} ({', '.join(found[:5])})"] if found else []


def cjk_flags(task: TaskItem, targeted: Iterable[TargetedQuestion] = ()) -> list[str]:
    """보이는 글(짚은 질문의 답 포함)의 한자 — 칸 경로만 싣는다."""
    found = [name for name, text in _shown(task, targeted) if has_cjk(text)]
    return [f"{FLAG_CJK_VISIBLE} ({', '.join(found[:5])})"] if found else []


def targeted_draft_texts(
    task: TaskItem, targeted: Iterable[TargetedQuestion]
) -> list[tuple[str, str]]:
    """답할 범위 초안이 LLM 에 다시 보내는 글 — (칸 경로, 글). 과제 칸(TARGETED_TASK_FIELDS)과 짚은 질문의 숨은 조건."""
    include = {
        key: fields
        if fields is True
        else {"__all__": {*fields["__all__"], _TARGETED_ITEM_IDS[key]}}
        for key, fields in TARGETED_TASK_FIELDS.items()
    }
    return [
        *visible_texts(task.model_dump(mode="json", include=include)),
        *(
            (f"targeted_questions[{q.question_id}].hidden_condition", q.hidden_condition)
            for q in targeted
        ),
    ]


def contact_pattern_flags(task: TaskItem, targeted: Iterable[TargetedQuestion] = ()) -> list[str]:
    """답할 범위 초안 입력 중 연락처·링크 형식(가명화 `derived` 와 같은 판정)이 있는 칸. 가명화 입력으로 만든 과제라도 LLM 이
    예시 값(이미지 URL·이메일·타임스탬프)을 지어 쓴다 — 그대로 두면 초안 입력 검사가 같은 글을 매번 거절한다.
    다른 보이는 글(확장 슬롯·2단계)의 예시 값은 다시 LLM 에 가지 않고 지어낸 값이라 표시하지 않는다."""
    found = [
        path for path, text in targeted_draft_texts(task, targeted) if has_contact_pattern(text)
    ]
    return [f"{FLAG_CONTACT_PATTERN} ({', '.join(found[:5])})"] if found else []


def with_content_flags(
    flags: Iterable[str],
    task: TaskItem,
    incident: PublicIncident,
    targeted: Iterable[TargetedQuestion] = (),
    frame: TrapFrame | None = None,
) -> list[str]:
    """글에서 다시 계산하는 표시(기준 답안 누설·토큰·함정 틀 공개 중립성·답 초안 입력 형식)를 지금 글 기준으로 바꾼다 —
    나머지 표시는 그대로.
    frame: 이 공고의 함정 틀 (#318 — 틀이 없거나 예전 과제면 None, 그때는 공개 중립성 표시가 없다)."""
    shown = list(targeted)
    kept = [f for f in flags if not f.startswith((*_COMPUTED_FLAGS, *_COMPUTED_FLAGS_LEGACY))]
    return list(
        dict.fromkeys(
            [
                *kept,
                *answer_leak_flags(task, incident, shown),
                *token_flags(task, shown),
                *frame_leak_flags(task, frame, incident.feature),
                *contact_pattern_flags(task, shown),
                *cjk_flags(task, shown),
            ]
        )
    )


# ⑧ 검토 표시의 꼬리말 — 머리말이 아니라 꼬리말이어야 서버의 startswith 거르기(with_content_flags·_revise_task)와 Wing 의
# 머리말 묶음(사례 점검·재료 점검·요청 글·사실)이 그대로 동작한다. 순서는 '본문 + 수정 전 판정 + 확장 슬롯' 하나로 고정한다.
# 확장 슬롯 꼬리말은 화면용(spec.review_flags)에만 붙인다 — Wing ⑧ 화면은 spec.review_flags 만 보여 주는데 생성 때 슬롯 표시를
# 넣지 않아, 슬롯 문제(방해 자료 수 등)를 모른 채 승인됐다
_SLOT_TAIL_HEAD = " (확장 슬롯 "
# 담당자가 고친 항목(공통 과제·슬롯)의 판정 표시 꼬리말 — 고친 글을 다시 검사하지 않으므로 그 판정이 고치기 전 글의 것임을 밝힌다
# (재계산은 ⑧ 과제 글 편집 화면이 생길 때 — 합친 표시 문장은 '; ' 로 쪼갤 수 없다, spec/draft.py 방해 자료 수 문제).
# 과제·슬롯 문장에 저장한다: 빌드는 승인된 과제만 만들고(⑧ 고치기는 승인 전 초안이라 표시 id 에 묶인 판정이 아직 없다)
# 빌드·평가 키트가 과제 표시를 가져가므로 거기서도 수정 전 판정으로 보여야 한다
FLAG_STALE_TAIL = " (수정 전 판정)"
# 글을 보고 내린 판정 표시 — 생성 실패·코드가 고침·사례 출처 같은 사실 기록은 글을 고쳐도 그대로라 넣지 않는다
JUDGMENT_FLAGS = (
    FLAG_DRAFT_INVALID,
    FLAG_DRAFT_INVALID_LEGACY,
    ANALYSIS_FLAG_INVALID,
    ANALYSIS_FLAG_OVERLAP,
    ANALYSIS_FLAG_LEAK,
    ANALYSIS_FLAG_ARTIFACT_STATES,
    ANALYSIS_FLAG_NO_MENTION,
    ANALYSIS_FLAG_ALL_MENTIONED,
)


def slot_tail(slot: TaskItem) -> str:
    return f"{_SLOT_TAIL_HEAD}{slot.task_id} · {slot.target_competencies[0].label})"


def shown_slot_flags(task: TaskItem) -> list[str]:
    """확장 슬롯 표시를 ⑧ 화면용으로 — 어느 슬롯 것인지 꼬리말로 밝힌다 (공통 과제 표시로 읽히지 않게)."""
    return [f + slot_tail(s) for s in task.slots for f in s.review_flags]


def flag_base(flag: str) -> str:
    """꼬리말을 뗀 표시 — 생성·수정 경로가 화면용 표시와 과제·슬롯의 표시를 견줄 때 (이전 꼴 날 문자열도 같은 값)."""
    if flag.endswith(")") and (i := flag.rfind(_SLOT_TAIL_HEAD)) >= 0:
        flag = flag[:i]
    return flag.removesuffix(FLAG_STALE_TAIL)


def mark_stale(flags: Iterable[str]) -> list[str]:
    """판정 표시에 '수정 전 판정' 꼬리말 — 이미 붙은 것은 그대로 (여러 번 고쳐도 한 번만)."""
    return [
        f + FLAG_STALE_TAIL
        if f.startswith(JUDGMENT_FLAGS) and not f.endswith(FLAG_STALE_TAIL)
        else f
        for f in flags
    ]


def with_server_flags(task: TaskItem, old: TaskItem) -> TaskItem:
    """담당자가 보낸 과제의 표시를 옛 판 것으로 — 표시는 서버가 정한다 (화면이 표시를 지우거나 바꿔 보내도 남는다).
    코딩 템플릿(template_id — 스택, #374 D1)도 서버가 정한다 — 화면이 이 칸을 모르고 빼거나 바꿔 보내도 옛 판 것 (스택은 스택 고르기로만).
    슬롯은 task_id 로 짝짓는다 (확장 슬롯 구성은 task_frame 이 고정)."""
    before = {s.task_id: s.review_flags for s in old.slots}
    slots = [
        s.model_copy(update={"review_flags": list(before.get(s.task_id, []))}) for s in task.slots
    ]
    return task.model_copy(
        update={
            "review_flags": list(old.review_flags),
            "slots": slots,
            "template_id": old.template_id,
        }
    )


def _text(task: TaskItem) -> dict[str, Any]:
    return task.model_dump(mode="json", exclude={"review_flags", "slots"})


def mark_edited(old: TaskItem, new: TaskItem) -> TaskItem:
    """글이 바뀐 항목(공통 과제·슬롯 각각)의 판정 표시에 '수정 전 판정' — 안 바뀐 항목의 판정은 지금 글의 것이라 그대로."""
    before = {s.task_id: s for s in old.slots}
    slots = [
        s.model_copy(update={"review_flags": mark_stale(s.review_flags)})
        if s.task_id not in before or _text(s) != _text(before[s.task_id])
        else s
        for s in new.slots
    ]
    flags = mark_stale(new.review_flags) if _text(new) != _text(old) else new.review_flags
    return new.model_copy(update={"review_flags": flags, "slots": slots})


def copies_answer(text: str, incident: PublicIncident) -> bool:
    return bool(_answer_windows(incident) & _windows(text))


def with_interview_flag(task: TaskItem, incident: PublicIncident) -> TaskItem:
    """생성기는 사례 id 가 co: 이면 '공유 승인된 회사 사례' 표시를 붙인다 — 인터뷰 사례는 아직 공유 승인 전이라
    공통 과제 자신의 표시만 바꾼다 (확장 슬롯이 쓴 다른 회사 사례의 표시는 맞는 말이라 그대로)."""
    if task.source_incident != incident.incident_id:
        return task
    company = (FLAG_COMPANY_INCIDENT, FLAG_COMPANY_INCIDENT_LEGACY)  # 생성 중에 문구가 바뀐 초안도
    flags = [FLAG_INTERVIEW_INCIDENT if f in company else f for f in task.review_flags]
    return task.model_copy(update={"review_flags": list(dict.fromkeys(flags))})


def task_frame(task: TaskItem) -> tuple[Any, ...]:
    """담당자가 과제를 고쳐도 바뀌면 안 되는 뼈대 — 트랙·유형·측정 역량·사례(승인 때 co: 로 등록)·기술 환경(직군 템플릿)·
    확장 슬롯 구성(지원자 주장을 슬롯 id·역량으로 배정한다)."""
    return (
        task.track,
        task.task_kind,
        [c.model_dump() for c in task.target_competencies],
        task.source_incident,
        task.tech_env.model_dump(),
        [
            (
                s.task_id,
                s.slot_id,
                s.track,
                s.task_kind,
                [c.competency_id for c in s.target_competencies],
            )
            for s in task.slots
        ],
    )


def pseudonymize_changes(new: Any, old: Any, pseudonymize: Callable[[str], str]) -> Any:
    """담당자가 고친 구조(과제·질문 JSON)에서 바뀐 글만 가명화한다 — 그대로인 글은 저장된 가명화 글이라 다시 넣지 않는다
    (다른 문맥에서 탐지기가 새 토큰을 만들어 검토한 글이 바뀌지 않게). 새로 생긴 항목의 글과 새 dict 키는 전부 가명화한다.
    목록 항목에 id 칸(artifact_id·req_id …)이 있으면 그 id 로 예전 항목과 짝짓는다 — 순서만 바꿔도 다시 넣지 않게."""
    if isinstance(new, str):
        return new if new == old else pseudonymize(new)
    if isinstance(new, dict):
        before = old if isinstance(old, dict) else {}
        return {
            (k if k in before else pseudonymize(k)): pseudonymize_changes(
                v, before.get(k), pseudonymize
            )
            for k, v in new.items()
        }
    if isinstance(new, list):
        before_list = old if isinstance(old, list) else []
        by_id = {ident: item for item in before_list if (ident := _item_id(item)) is not None}

        def partner(i: int, item: Any) -> Any:
            ident = _item_id(item)
            if ident is not None:
                return by_id.get(ident)
            return before_list[i] if i < len(before_list) else None

        return [pseudonymize_changes(v, partner(i, v), pseudonymize) for i, v in enumerate(new)]
    return new


def mentions_artifact_id(text: str) -> bool:
    return bool(_ARTIFACT_ID.search(text))


@dataclass(frozen=True)
class CompetencyChoice:
    available: list[PostingCompetency]  # 수행준거 근거가 있는 공고 역량
    matches: list[CompetencyEvidence]
    suggested: list[str]  # 규칙이 고른 공통 과제 역량


@dataclass
class MadeTask:
    task: TaskItem
    provenance: list[Provenance] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class TaskRequest:
    """공통 과제 한 번 만들기의 입력 — 단계마다 같은 값을 넘긴다 (#280: 단계별로 나눠 돌리고 끊긴 단계부터 잇는다).
    profile·matches 는 선택한 역량만 담는다. 템플릿이 없으면 사례형(명세가 곧 과제)이다."""

    profile: PostingProfile
    matches: list[CompetencyEvidence]
    coding_incident: PublicIncident  # 과제의 재료 — 사례형이면 기능형 칸 없는 사례 그대로
    template: Template | None
    task_id: str
    reviewer_note: str | None = None
    # 이 공고의 함정 틀 (#318) — 명세 초안이 공개 쪽을 받는다 (draft_feature_task v13). coding_incident 는 이미 틀 적용 재료다
    frame: TrapFrame | None = None
    # 확장 슬롯은 공고 전체 역량·근거로 — 공통 과제가 다루지 않은 역량을 슬롯이 먼저 확인한다 (spec/slots.plan_slots). 고른 역량만 넘기면
    # 그 규칙이 성립하지 않았다 (설계 검사 #332 S-F18, 사용자 결정 2026-11-26). None 이면 profile·matches 그대로 (예전 호출)
    slot_profile: PostingProfile | None = None
    slot_matches: list[CompetencyEvidence] | None = None

    @property
    def task_kind(self) -> TaskKind:
        return "feature" if self.template is not None else "incident"


class TaskMaker(Protocol):
    """단계: feature → request → slots. 앞 단계의 MadeTask 를 받아 다음 MadeTask 를 돌려준다.
    근거가 모자라거나 역량이 빠지면 TaskGenerationFailed(422), 모델 출력을 못 쓰면 OutputRejected·LLM 오류(503)."""

    async def competencies(self, profile: PostingProfile) -> CompetencyChoice: ...

    async def feature(self, req: TaskRequest) -> MadeTask:
        """공통 과제 뼈대(build_common) → 초안 (기능형 draft_feature_task · 사례형 draft_task). 단계 이름은 API 그대로."""
        ...

    async def request(self, req: TaskRequest, made: MadeTask) -> MadeTask:
        """요청 글 (draft_analysis_request)."""
        ...

    async def slots(self, req: TaskRequest, made: MadeTask) -> MadeTask:
        """확장 슬롯 (build_slots)."""
        ...


def kept_competencies(profile: PostingProfile, matches: list[CompetencyEvidence]) -> list[str]:
    """고른 역량(profile)으로 공통 과제 뼈대가 담을 역량 — 주 역량을 먼저 담고, 보조 역량은 2개를 채울 때만 (spec/common.plan_common).
    역량 선택(⑦)이 같은 규칙으로 미리 본다 (설계 검사 #332 S-F7)."""
    return [c.competency_id for c in plan_common(profile, matches).competencies]


def _require_all_selected(task: TaskItem, req: TaskRequest) -> None:
    if {c.competency_id for c in task.target_competencies} != {
        c.competency_id for c in req.profile.competencies
    }:
        raise TaskGenerationFailed(
            "선택한 역량 일부가 공통 과제에 포함되지 않았습니다. 역량을 다시 골라 주세요"
        )


async def make_task(tasks: TaskMaker, req: TaskRequest) -> MadeTask:
    """세 단계를 차례로 — 한 요청 안에서 끝까지 만들 때."""
    made = await tasks.feature(req)
    made = await tasks.request(req, made)
    return await tasks.slots(req, made)


@dataclass(frozen=True)
class OntologyTaskMaker:
    """실제 생성기 묶음 — 포크 generate 와 같은 순서: build_common → draft_feature_task → 요청 글 → 슬롯."""

    ontology: OntologyRepository
    llm: LLMClient
    prompts: PromptRegistry
    # 재료 id → 재료가 정한 공개 인터페이스 (#256) — 공개 재료로 만드는 인터뷰 과제도 명세가 계약과 같은 형식·칸 이름을 쓰게
    interfaces: Mapping[str, MaterialInterface] = field(default_factory=dict)

    async def competencies(self, profile: PostingProfile) -> CompetencyChoice:
        matches = await evidence(
            self.ontology,
            profile.competency_ids,
            sub=profile.sub or "",
            industry_id=profile.industry_id or "",
            secondary_sub=profile.secondary_sub,
            in_pilot=profile.in_pilot,
        )
        supported = {e.competency_id for e in matches if any(u.n_criteria for u in e.ncs_units)}
        plan = plan_common(profile, matches)
        return CompetencyChoice(
            available=[c for c in profile.competencies if c.competency_id in supported],
            matches=matches,
            suggested=[c.competency_id for c in plan.competencies],
        )

    async def _context(self, req: TaskRequest) -> tuple[TaskItem, DraftContext, list[str]]:
        """공통 과제 뼈대·계산 맥락·표시 — 온톨로지 조회뿐이라 결정적이다. 맥락(DraftContext)은 단계 사이에 넘기지 않고
        단계마다 다시 만든다 (끊긴 단계부터 이을 때 저장해 둘 수 없는 값)."""
        catalog = IncidentCatalog(
            interfaces=self.interfaces
        )  # 그 재료 하나 + 인터페이스 (회사 사례·인터뷰 재료는 없음)
        catalog[req.profile.sub or ""] = req.coding_incident
        built = await build_common(
            req.profile,
            req.matches,
            task_id=req.task_id,
            ontology_version=req.profile.ontology_version,
            ontology=self.ontology,
            incidents=catalog,
            task_kind=req.task_kind,
            # 고른 스택 (#374 D1) — 과제의 template_id 로 남는다 (빌더가 이 템플릿으로 시작 코드를 만든다)
            template_id=req.template.manifest.template_id if req.template is not None else None,
        )
        task, ctx = built.task, built.ctx
        if task is None or ctx is None:
            raise TaskGenerationFailed("선택 역량의 과제 근거가 부족합니다")
        if req.template is not None and req.template.manifest.stack is not None:
            # 인터뷰 과제의 기술 환경은 고른 템플릿의 스택 (직군 기본이면 예전과 같은 '직군 기본 코딩 템플릿')
            env = stack_tech_env(task.tech_env, req.template, req.profile.sub or "")
            task = task.model_copy(update={"tech_env": env})
            ctx.env = env
        # 인터뷰 공고 자신의 생성 — 확인된 기준 답안을 기능형 재료 블록에 넣는다 (다른 공고가 이 사례를 쓸 때는 넣지 않는다)
        ctx.with_known_answers = True
        ctx.trap_frame = req.frame
        return task, ctx, built.flags

    async def feature(self, req: TaskRequest) -> MadeTask:
        base, ctx, flags = await self._context(req)
        # 과제 역량은 결정적 뼈대가 정하고 기능형 초안은 바꾸지 않는다 — LLM 전에 본다 (설계 검사 #332 S-F7: 몇 분짜리 초안을 다 돈 뒤에야
        # 거절했고, '이어서 하기'는 같은 선택으로 같은 실패를 되풀이했다)
        _require_all_selected(base, req)
        # 공고 경로(nodes/spec.py)와 같은 갈래 — 사례형은 기준 답안을 넣지 않는 사례 블록(incident_block)으로 만든다
        if req.task_kind == "feature":
            result = await draft_feature_task(
                ctx, llm=self.llm, prompts=self.prompts, reviewer_note=req.reviewer_note
            )
        else:
            result = await draft_task(
                ctx, llm=self.llm, prompts=self.prompts, reviewer_note=req.reviewer_note
            )
        if result.output is None:
            raise OutputRejected("과제 초안을 만들지 못했습니다")
        task = (apply_feature if req.task_kind == "feature" else apply)(base, result)
        if task.behavioral_anchors is None:
            raise OutputRejected("평가 행동 기준이 생성되지 않았습니다")
        _require_all_selected(task, req)
        return MadeTask(task=task, provenance=list(result.provenance), flags=list(flags))

    async def request(self, req: TaskRequest, made: MadeTask) -> MadeTask:
        if (
            req.task_kind != "feature"
        ):  # 요청 글(문제 분석 판)은 기능형 명세 칸 — 공고 경로도 기능형만 (nodes/spec.py)
            return made
        _, ctx, _ = await self._context(req)
        # 반려 사유·팀 맥락(수정 요청)을 요청 글에도 — 일반 파이프라인처럼 세 생성기 모두에 (설계 검사 #332 S-F17: 기능형 초안에만 넘겨
        # 요청 글·사실 때문에 반려해도 다시 만들기에 반영되지 않았다)
        analysis = await draft_analysis_request(
            made.task, ctx, llm=self.llm, prompts=self.prompts, reviewer_note=req.reviewer_note
        )
        return MadeTask(
            task=apply_analysis(made.task, analysis),
            provenance=[*made.provenance, *analysis.provenance],
            flags=list(made.flags),
        )

    async def slots(self, req: TaskRequest, made: MadeTask) -> MadeTask:
        _, ctx, _ = await self._context(req)
        slots = await build_slots(
            req.slot_profile or req.profile,
            req.slot_matches if req.slot_matches is not None else req.matches,
            made.task,
            ctx,
            ontology=self.ontology,
            llm=self.llm,
            prompts=self.prompts,
            reviewer_note=req.reviewer_note,  # 요청 글과 같은 까닭 (설계 검사 #332 S-F17)
        )
        return MadeTask(
            task=made.task.model_copy(update={"slots": slots.slots}),
            provenance=[*made.provenance, *slots.provenance],
            flags=[*made.flags, *slots.flags],
        )
