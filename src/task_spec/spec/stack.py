"""코딩 과제 스택(템플릿) 고르기 — D1 [확정: 2026-12-04 사용자] (#374). 결정적, LLM 없음. 공고·재료만 본다 (불변식 3).

- **추천**: 공고 언어(spec/common.posting_languages — 담당업무 > 자격요건 > 우대)를 앞에서부터 보며, 그 직군에 템플릿이 있고 그 템플릿으로
  시험할 수 있는 재료가 하나 이상 있는 첫 언어의 템플릿. Java·Kotlin → Java(Spring), Python → FastAPI, TypeScript → Next.js(템플릿이
  생기면 더한다). JavaScript 는 첫 언어이거나 Node·Next 계열 도구가 있을 때만 TypeScript 로 본다 — 백엔드 공고에서는 대부분 Java 와
  함께(프런트 쪽) 나온다. 맞는 것이 없으면(C#·C·언어 없음·재료 없음) 직군 기본(TEMPLATE_FOR_SUB)이고 근거를 함께 적는다.
- **재료가 있어야 고른다**: 기본이 아닌 템플릿은 그 템플릿으로 시험할 재료(공개 재료 `templates` · 같은 회사의 맞출 수 있는 공유 사례)가
  하나 이상 있을 때만 추천하고 고를 수 있다 — 재료가 없는 스택은 시작 코드를 만들 수 없다. 기본 템플릿은 늘 고를 수 있다 (예전과 같음).
- **정하면 공고에 고정** (불변식 3): 공고 경로는 그 공고에서 승인한 기능형 공통 과제의 스택을 따른다 (nodes/spec.py). 인터뷰는 시작할 때
  추천으로 정하고 담당자가 사례를 고르기 전에 바꾼다 (interview/service.py). 지원자는 고르지 않는다.
- 스택은 명세의 `TaskItem.template_id` 에 남는다 (비면 직군 기본 — 예전 판). 기본이 아닌 스택은 공통 과제 저장 키에도 붙는다 (stack_ref).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from task_spec.schemas import PostingProfile, PublicIncident, TechEnv
from task_spec.spec.common import posting_languages
from task_spec.spec.company_incidents import CompanyIncident, feature_unfit_reason
from task_spec.spec.incidents import feature_candidates
from task_spec.starter.templates import (
    TEMPLATE_FOR_SUB,
    Template,
    sub_templates,
    template_label,
)

JAVA = "backend/java-spring-boot3-jpa"
FASTAPI = "backend/python-fastapi-sqlalchemy"
JAVASCRIPT = "tech:javascript"
TYPESCRIPT = "tech:typescript"
# JavaScript 를 TypeScript 로 보게 하는 도구 (온톨로지 tool id)
NODE_TOOLS = frozenset({"tech:node-js", "tech:next-js", "tech:nestjs"})
# 직군 → 공고 언어(온톨로지 tool id) → 템플릿. TypeScript(Next.js)는 템플릿이 생기면 더한다 (D2 — FastAPI 다음)
LANGUAGE_TEMPLATES: dict[str, dict[str, str]] = {
    "sw.backend": {"tech:java": JAVA, "tech:kotlin": JAVA, "tech:python": FASTAPI},
}

NO_TEMPLATE = "템플릿 없음"
NO_MATERIAL = "쓸 수 있는 재료 없음"
UNUSABLE = (
    "이 스택으로 시험할 수 있는 재료가 아직 없음 (공개 재료 templates · 같은 회사 공유 사례 0건)"
)
# 승인 화면의 스택 표시 (공고 경로 명세 단위 review_flags) — 고를 스택이 둘 이상인 직군의 기능형 과제만
FLAG_STACK = "코딩 스택 {label} — {basis}"
BASIS_RECOMMENDED = "추천 근거: {reason}"
BASIS_APPROVED = "이 공고에서 승인한 공통 과제의 스택 유지"
BASIS_DRAFT = "이 공고의 초안 공통 과제 스택 유지"
BASIS_KEPT = "지금 명세의 공통 과제 스택 유지"
BASIS_NOW = " · 지금 추천은 {label} ({reason})"
# 저장된 과제의 스택이 그 직군 템플릿이 아님 (손으로 고친 행 등) — 그 스택을 쓰지 않고 추천으로
FLAG_STACK_INVALID = "코딩 스택: 이 공고 공통 과제에 저장된 템플릿 {template_id} 가 직군 템플릿이 아님 — 추천 스택으로 생성함"
# 공고가 쓰는 스택(이어받은 것)에 시험할 재료가 없음 — 다른 템플릿의 재료로 명세를 만들지 않는다
FLAG_STACK_NO_MATERIAL = (
    "코딩 스택 {label} 로 시험할 수 있는 재료가 없어 공통 과제를 생성하지 않음 — 재료 templates 에 그 템플릿을 더하거나"
    " 인터뷰에서 스택을 다시 정해 주세요"
)
# 인터뷰 과제 승인 대기 — 그 공고에 승인된 기능형 과제와 스택이 다르면 (승인하면 지원자 과제의 스택이 바뀐다)
FLAG_STACK_REPLACES = (
    "이 공고의 승인된 과제와 코딩 스택이 다름 (기존 {before} → 이번 {after}) — 승인하면 교체"
)
ENV_DEFAULT = "직군 기본 코딩 템플릿"  # 인터뷰 과제 기술 환경의 근거 (예전 글 그대로)
ENV_CHOSEN = "고른 코딩 스택"


@dataclass(frozen=True)
class StackOption:
    template_id: str
    label: str
    materials: (
        int  # 이 템플릿으로 시험할 수 있는 재료 수 (공개 + 같은 회사의 맞출 수 있는 공유 사례)
    )
    default: bool  # 직군 기본 템플릿 — 재료 수와 상관없이 고를 수 있다 (예전과 같음)

    @property
    def usable(self) -> bool:
        return self.default or self.materials > 0

    @property
    def unusable_reason(self) -> str | None:
        return None if self.usable else UNUSABLE


@dataclass(frozen=True)
class StackChoice:
    """직군의 스택 추천 — template_id 는 추천(코딩 템플릿이 없는 직군은 None), reason 은 사람이 읽는 근거."""

    template_id: str | None
    reason: str
    options: tuple[StackOption, ...] = ()

    @property
    def choosable(self) -> bool:
        """고를 스택이 둘 이상인가 — 하나뿐인 직군(프런트 React·데이터)은 고를 것이 없다."""
        return len(self.options) > 1

    def option(self, template_id: str) -> StackOption | None:
        return next((o for o in self.options if o.template_id == template_id), None)


def public_material_counts(
    incidents: Mapping[str, PublicIncident] | None, sub: str, *, interview: bool = False
) -> dict[str, int]:
    """템플릿마다 그 직군 공개 기능형 재료 수 — 공고 자동 배정 후보와 같은 기준 (spec/incidents.feature_candidates).
    interview=True 면 인터뷰 전용 재료(selection.yaml)도 센다 (담당자가 인터뷰에서 고를 수 있다)."""
    return {
        tid: len(feature_candidates(incidents, sub, tid, interview=interview))
        for tid in sub_templates(sub)
    }


def company_material_counts(shared: Sequence[CompanyIncident], sub: str) -> dict[str, int]:
    """템플릿마다 그 직군 공유 회사 사례 중 그 템플릿에 맞출 수 있는 기능형 재료 수 (feature_unfit_reason)."""
    return {
        tid: sum(1 for c in shared if feature_unfit_reason(c.incident, sub, tid) is None)
        for tid in sub_templates(sub)
    }


def material_counts(*counts: Mapping[str, int]) -> dict[str, int]:
    out: dict[str, int] = {}
    for c in counts:
        for tid, n in c.items():
            out[tid] = out.get(tid, 0) + n
    return out


def stack_options(sub: str, materials: Mapping[str, int]) -> tuple[StackOption, ...]:
    default = TEMPLATE_FOR_SUB.get(sub)
    return tuple(
        StackOption(
            template_id=tid,
            label=template_label(tid),
            materials=materials.get(tid, 0),
            default=tid == default,
        )
        for tid in sub_templates(sub)
    )


def _language_key(tool_id: str, first: bool, tool_ids: frozenset[str]) -> str | None:
    """공고 언어 → 템플릿을 찾을 언어 키. JavaScript 는 첫 언어이거나 Node·Next 계열 도구가 있을 때만 TypeScript, 아니면 보지 않는다."""
    if tool_id == JAVASCRIPT:
        return TYPESCRIPT if first or tool_ids & NODE_TOOLS else None
    return tool_id


def _skipped_text(skipped: Iterable[tuple[str, str]]) -> str:
    """('C#', 템플릿 없음), ('SQL', 템플릿 없음), ('Python', 재료 없음) → 'C#·SQL — 템플릿 없음 · Python — 쓸 수 있는 재료 없음'."""
    groups: dict[str, list[str]] = {}
    for label, why in skipped:
        groups.setdefault(why, []).append(label)
    return " · ".join(f"{'·'.join(labels)} — {why}" for why, labels in groups.items())


def recommend_stack(profile: PostingProfile, materials: Mapping[str, int]) -> StackChoice:
    """공고 언어로 스택 추천 (모듈 설명). materials = 템플릿 id → 그 템플릿으로 시험할 수 있는 재료 수."""
    sub = profile.sub or ""
    options = stack_options(sub, materials)
    default = TEMPLATE_FOR_SUB.get(sub)
    if default is None:
        return StackChoice(None, f"직군 {sub or '미상'} 은 코딩 템플릿 없음")
    if len(options) == 1:
        return StackChoice(default, f"직군 템플릿 {template_label(default)} 하나", options)
    by_language = LANGUAGE_TEMPLATES.get(sub, {})
    langs = posting_languages(profile)
    tool_ids = frozenset(t.tool_id for t in profile.tools)
    skipped: list[tuple[str, str]] = []
    for i, lang in enumerate(langs):
        key = _language_key(lang.tool_id, i == 0, tool_ids)
        if key is None:
            continue
        tid = by_language.get(key)
        option = next((o for o in options if o.template_id == tid), None)
        if option is None:
            skipped.append((lang.label, NO_TEMPLATE))
            continue
        if not option.usable:
            skipped.append((lang.label, NO_MATERIAL))
            continue
        reason = f"공고 언어 {lang.label}" + (f" ({_skipped_text(skipped)})" if skipped else "")
        return StackChoice(option.template_id, reason, options)
    fallback = f"기본 {template_label(default)}"
    if not skipped:
        return StackChoice(default, f"공고 언어 없음 — {fallback}", options)
    return StackChoice(default, f"공고 언어 {_skipped_text(skipped)}, {fallback}", options)


def stack_ref(sub: str, template_id: str | None) -> str:
    """공통 과제 저장 키(prompt_ref)에 붙이는 스택 — 직군 기본이면 빈 글 (예전 키 그대로), 아니면 `+stack:<템플릿 id>`.
    같은 공고·재료라도 스택이 다르면 다른 판이다 (재료 지문 feature_ref 와 같은 방식)."""
    if template_id is None or template_id == TEMPLATE_FOR_SUB.get(sub):
        return ""
    return f"+stack:{template_id}"


def stack_tech_env(env: TechEnv, template: Template, sub: str) -> TechEnv:
    """기능형 과제의 기술 환경 = 고른 템플릿의 언어·프레임워크 — 명세 서술(draft_feature_task)의 기술 환경 줄과 '기술 환경 밖 언어'
    검사가 이것을 본다. 근거는 직군 기본이면 예전 글('직군 기본 코딩 템플릿'), 아니면 '고른 코딩 스택'."""
    stack = template.manifest.stack
    if stack is None:
        return env
    language = "Java" if stack.language.lower() == "java" else stack.language
    default = template.manifest.template_id == TEMPLATE_FOR_SUB.get(sub)
    return env.model_copy(
        update={
            "languages": [language],
            "frameworks": [stack.framework] if stack.framework else [],
            "basis": ENV_DEFAULT if default else ENV_CHOSEN,
        }
    )


def stack_flag(template_id: str, basis: str) -> str:
    return FLAG_STACK.format(label=template_label(template_id), basis=basis)
