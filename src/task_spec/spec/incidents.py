"""공개 사례 읽기 (incidents/public_v1). 직군마다 기본 사례 1건(`<직군>.json`) — 부서 결정적 사건이 생기면 그쪽이 우선한다.

기능형 과제용 사례를 더 둘 수 있다 (`<직군>.<이름>.json`, `templates` 에 그 재료를 시험할 수 있는 템플릿) — 기능형 과제는
`feature_incident` 로 직군 템플릿이 시험할 수 있는 사례를 고른다 [2026-11-09 사용자 결정: 2건 허용 + 템플릿별 선택].
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable, Mapping
from pathlib import Path

import yaml

from task_spec.schemas import MaterialInterface, PublicIncident
from task_spec.starter.templates import chosen_template_id, sub_templates

NONE = "(없음)"


class IncidentCatalog(dict[str, PublicIncident]):
    """직군 → 기본 사례 (dict 그대로 쓴다). `alternates` 는 직군 → 기능형 과제용 추가 사례 (feature_incident 가 고른다)."""

    def __init__(
        self,
        alternates: Mapping[str, list[PublicIncident]] | None = None,
        interfaces: Mapping[str, MaterialInterface] | None = None,
        interview_only: Iterable[str] = (),
    ) -> None:
        super().__init__()
        self.alternates: dict[str, list[PublicIncident]] = dict(alternates or {})
        # 재료 id → 재료가 정한 공개 인터페이스 (#256) — 카탈로그와 함께 다녀 명세(build_common)·빌더가 같은 것을 본다
        self.interfaces: dict[str, MaterialInterface] = dict(interfaces or {})
        # 담당자가 인터뷰에서 고를 때만 쓰는 재료 id (selection.yaml) — 공고 자동 배정·인터뷰 재료 예시에서 뺀다
        self.interview_only: frozenset[str] = frozenset(interview_only)


def interview_only_ids(incidents: Mapping[str, PublicIncident] | None) -> frozenset[str]:
    """카탈로그의 인터뷰 전용 재료 id (load_selection) — 카탈로그가 아니면 빈 집합."""
    return getattr(incidents, "interview_only", frozenset())


def load_incidents(root: Path) -> IncidentCatalog:
    """직군 → 기본 사례(`<직군>.json`). 그 밖의 파일은 기능형 과제용 추가 사례. 추가 사례의 `templates` 가 비면 공고 배정 후보가
    아니다 — 재료를 고정한 평가(`pin_feature_incident`)에만 쓰인다 (#256 5단계: 새 재료를 공고 배정과 떼어 평가한다 — 배정은 운영 결정).
    `selection.yaml` 의 인터뷰 전용 재료(load_selection)는 templates 가 있어도 자동 배정 후보가 아니다 (담당자가 인터뷰에서 고를 때만).
    폴더가 없으면 빈 카탈로그 (사례 없이 v1 처럼 생성)."""
    out = IncidentCatalog()
    if not root.is_dir():
        return out
    for f in sorted(root.glob("*.json")):
        inc = PublicIncident.model_validate_json(f.read_text("utf-8"))
        if f.stem != inc.sub:
            if inc.feature is None:
                raise ValueError(
                    f"직군 {inc.sub} 의 추가 사례 {f.name} 에 기능형 재료(feature)가 없습니다 — 기본 사례는 {inc.sub}.json"
                )
            out.alternates.setdefault(inc.sub, []).append(inc)
            continue
        if inc.sub in out:
            raise ValueError(f"직군 {inc.sub} 사례가 둘 이상입니다: {f.name}")
        out[inc.sub] = inc
    out.interfaces = load_interfaces(root)
    out.interview_only = load_selection(root, out)
    return out


SELECTION = "selection.yaml"


def load_selection(root: Path, catalog: IncidentCatalog) -> frozenset[str]:
    """공개 재료의 쓰임 제한 (`<root>/selection.yaml`) — `interview_only`: 담당자가 인터뷰에서 고를 때만 쓰는 재료 id.
    공고 자동 배정(feature_incident)과 인터뷰 재료 예시(interview.task.seed_example_incidents)에서 뺀다 [확정: 2026-12-04 사용자 —
    평가를 마친 재료를 인터뷰 선택으로 먼저 열고, 자동 배정은 운영 결정]. 예전에는 `templates` 를 비워 배정을 막았는데, 같은 칸을 보는
    인터뷰 고르기까지 막혔다. 목록의 재료는 이 폴더의 기능형 재료여야 하고 `templates` 가 있어야 한다 (고를 수 있어야 뜻이 있다).
    파일이 없으면 빈 집합."""
    f = root / SELECTION
    if not f.is_file():
        return frozenset()
    raw = yaml.safe_load(f.read_text("utf-8")) or {}
    if not isinstance(raw, dict) or set(raw) - {"interview_only"}:
        raise ValueError(
            f"{SELECTION} 는 interview_only 목록만 둡니다: {sorted(raw) if isinstance(raw, dict) else type(raw).__name__}"
        )
    ids = raw.get("interview_only") or []
    if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
        raise ValueError(f"{SELECTION} 의 interview_only 는 재료 id 목록이어야 합니다")
    # incident_by_id 는 기본 사례가 없는 카탈로그를 빈 것으로 본다 — 추가 사례만 있는 폴더도 읽게 직접 훑는다 (리뷰 W1)
    pool = {
        i.incident_id: i
        for i in [*catalog.values(), *(x for v in catalog.alternates.values() for x in v)]
    }
    for i in ids:
        inc = pool.get(i)
        if not i.startswith("pub:") or inc is None:
            raise ValueError(f"{SELECTION}: 이 폴더의 공개 재료가 아님 — {i}")
        # 고를 수 있는 기준과 같게 — 직군 템플릿(고를 수 있는 스택 중 하나, #374 D1)이 templates 에 있어야
        # (feature_unfit_reason·ready_coding_incident, 리뷰 W2)
        allowed = sub_templates(inc.sub)
        if inc.feature is None or not set(allowed) & set(inc.templates):
            raise ValueError(
                f"{SELECTION}: {i} 는 기능형 재료가 없거나 templates 에 직군 템플릿({', '.join(allowed) or '없음'})이 없어"
                " 인터뷰에서 고를 수 없음"
            )
    if len(set(ids)) != len(ids):
        raise ValueError(
            f"{SELECTION}: 같은 재료가 두 번 — {sorted({i for i in ids if ids.count(i) > 1})}"
        )
    return frozenset(ids)


def load_interfaces(root: Path) -> dict[str, MaterialInterface]:
    """재료 id → 재료가 정한 공개 인터페이스 (`<root>/interfaces/*.yaml`, #256 1단계). 없는 재료는 계약 인터페이스를 LLM 이 정한다.
    폴더가 없으면 빈 dict. 같은 재료를 두 파일이 정하면 거부한다."""
    out: dict[str, MaterialInterface] = {}
    folder = root / "interfaces"
    if not folder.is_dir():
        return out
    for f in sorted(folder.glob("*.yaml")):
        spec = MaterialInterface.model_validate(yaml.safe_load(f.read_text("utf-8")))
        if not spec.incident_id.startswith("pub:"):
            # 레포 파일은 공개 사례만 — 회사 사례(co:)의 내부 정보를 레포로 옮기지 않는다 (회사 재료 인터페이스는 common_task.interface)
            raise ValueError(
                f"인터페이스 파일 {f.name} 의 재료가 공개 사례가 아님: {spec.incident_id}"
            )
        if spec.incident_id in out:
            raise ValueError(f"재료 {spec.incident_id} 의 인터페이스가 둘 이상입니다: {f.name}")
        out[spec.incident_id] = spec
    return out


def feature_candidates(
    incidents: Mapping[str, PublicIncident] | None,
    sub: str,
    template_id: str | None = None,
    *,
    interview: bool = False,
) -> list[PublicIncident]:
    """그 템플릿(비면 직군 기본)이 시험할 수 있는 공개 기능형 재료 — 재료 `templates` 에 그 템플릿이 있는 기본·추가 사례 (id 순).
    공고 자동 배정(feature_incident)과 스택 추천의 재료 수(spec/stack.py)가 같은 기준을 쓴다. interview=True 면 인터뷰 전용 재료
    (selection.yaml)도 — 담당자가 인터뷰에서 고를 수 있는 재료."""
    if not incidents:
        return []
    template = chosen_template_id(sub, template_id)
    # 기본 사례도 templates 에 그 템플릿을 적었으면 후보에 든다 — 2026-11-10 백엔드 추가 사례 3건: 기본 사례(풀 교착)가 빠지면
    # 검증한 재료가 새 공고에 배정되지 않는다 (프론트 기본 사례는 jsdom 으로 시험할 수 없어 templates 가 비어 그대로 빠짐)
    base = incidents.get(sub)
    pool = [
        *getattr(incidents, "alternates", {}).get(sub, []),
        *([base] if base is not None else []),
    ]
    # 인터뷰에서 고를 때만 쓰는 재료 — 자동 배정 후보가 아니다 (selection.yaml)
    held = frozenset() if interview else interview_only_ids(incidents)
    return sorted(
        (
            inc
            for inc in pool
            if template is not None
            and template in inc.templates
            and inc.feature is not None
            and inc.incident_id not in held
        ),
        key=lambda inc: inc.incident_id,
    )


def feature_incident(
    incidents: Mapping[str, PublicIncident] | None,
    sub: str,
    posting_id: str = "",
    template_id: str | None = None,
) -> PublicIncident | None:
    """기능형 과제의 사례 — 공고가 쓰는 템플릿(template_id, 비면 직군 기본 TEMPLATE_FOR_SUB)이 시험할 수 있는 추가 사례가 있으면
    그것, 없으면 기본 사례. 그런 추가 사례가 여럿이면 공고 id 해시로 고정 배정한다 — 같은 공고는 늘 같은 재료 (2026-11-09 사용자 결정,
    명세 source_incident 로 승인자가 본다). 사례를 더하면 일부 공고의 배정이 바뀐다 (재료가 바뀌면 기능형 판 지문도 바뀌어 새 판)."""
    if not incidents:
        return None
    base = incidents.get(sub)
    cands = feature_candidates(incidents, sub, template_id)
    if not cands:
        return incidents.get(sub)
    if len(cands) == 1 or not posting_id:
        return base if base in cands else cands[0]  # 공고 없이 부르면 기본 사례 (예전과 같음)
    return cands[int(hashlib.sha256(posting_id.encode("utf-8")).hexdigest(), 16) % len(cands)]


def pin_feature_incident(incidents: IncidentCatalog, sub: str, incident_id: str) -> IncidentCatalog:
    """기능형 재료를 하나로 고정한 카탈로그 — 공고 해시 배정과 상관없이 그 재료로 명세를 만든다 (평가 전용).
    2026-11-10 프론트 재료 7건: '로그아웃 뒤 이전 사용자 데이터' 재료는 프론트 공고 12개 어디에도 배정되지 않아 알파를 돌릴 수 없었다."""
    chosen = incident_by_id(incidents, incident_id)
    if chosen is None or chosen.sub != sub or chosen.feature is None:
        known = [i.incident_id for i in getattr(incidents, "alternates", {}).get(sub, [])]
        raise ValueError(
            f"직군 {sub} 의 기능형 재료가 아님: {incident_id} (있는 추가 재료: {known})"
        )
    out = IncidentCatalog(
        {**getattr(incidents, "alternates", {}), sub: [chosen]},
        getattr(incidents, "interfaces", {}),
        interview_only_ids(incidents)
        - {chosen.incident_id},  # 고정한 재료는 인터뷰 전용이어도 쓴다
    )
    out.update(incidents)
    out[sub] = chosen
    return out


def with_incident(
    incidents: Mapping[str, PublicIncident] | None, inc: PublicIncident
) -> IncidentCatalog:
    """그 직군의 사례를 `inc` 하나로 고정한 카탈로그 — 회사 사례(co:…)를 공개 사례보다 먼저 쓸 때 (spec/company_incidents.py).
    다른 직군은 그대로. 기능형 재료가 있으면 추가 사례에도 넣어 feature_incident 가 고르게 한다."""
    alternates = dict(getattr(incidents, "alternates", {}) or {})
    alternates[inc.sub] = [inc] if inc.feature is not None else []
    out = IncidentCatalog(
        alternates, getattr(incidents, "interfaces", {}), interview_only_ids(incidents)
    )
    out.update(incidents or {})
    out[inc.sub] = inc
    return out


def interface_for(
    incidents: Mapping[str, PublicIncident] | None, inc: PublicIncident | None
) -> MaterialInterface | None:
    """그 재료가 정한 공개 인터페이스 (#256) — 카탈로그(load_incidents)에 실려 온다. 회사 사례(co:…)·인터뷰 재료는 없다."""
    if inc is None:
        return None
    return getattr(incidents, "interfaces", {}).get(inc.incident_id)


def incident_by_id(
    incidents: Mapping[str, PublicIncident] | None, incident_id: str | None
) -> PublicIncident | None:
    """명세에 적힌 사례(TaskItem.source_incident)를 찾는다 — 기본·추가 사례 모두. 이미 만든 명세로 다시 돌릴 때 같은 재료를 쓴다."""
    if not incidents or not incident_id:
        return None
    pool = [
        *incidents.values(),
        *(i for v in getattr(incidents, "alternates", {}).values() for i in v),
    ]
    return next((i for i in pool if i.incident_id == incident_id), None)


# 인터뷰가 회사 사례 증상 끝에 붙였던 발생 조건 꼬리 — interview/incident.prepare_incident 가 0fcce95(11-19)부터 묶음 C(#351 순서 3) 전까지
# `symptom += "\n발생 조건: " + 모델 요약` 으로 붙였다 (H1). 지금은 붙이지 않고 사례 인터뷰 글에 담당자 말로 둔다
_CONDITION_TAIL = "\n발생 조건: "


def condition_tail(inc: PublicIncident) -> tuple[str, str]:
    """(겉 증상, 발생 조건) — 회사 사례(co:) 증상에 코드가 붙인 꼬리가 있으면 떼어 나눈다. 꼬리는 첫 꼬리 표지부터 끝까지 (모델 요약이 여러
    줄이어도 한 줄로 모은다). 공개 사례(pub:)·꼬리 없는 증상·꼬리만 있는 증상은 증상 그대로와 빈 조건."""
    if not inc.incident_id.startswith(_COMPANY_PREFIX):
        return inc.symptom, ""
    head, found, tail = inc.symptom.partition(_CONDITION_TAIL)
    conditions = " ".join(tail.split())
    if not found or not head.strip() or not conditions:
        return inc.symptom, ""
    return head.rstrip(), conditions


def incident_block(inc: PublicIncident | None) -> str:
    """프롬프트에 넣는 사례 블록 — 원리만. 조직명·제목·URL·원문 수치는 넣지 않는다.

    옛 회사 사례의 증상 꼬리(condition_tail)는 '겉 증상' 에서 떼어 따로 적는다 — 사례 JSON(지문 incident_ref)은 그대로라 승인된 공통
    과제는 그대로 다시 쓰고, 다음 생성부터만 바뀐다."""
    if inc is None:
        return NONE
    symptom, conditions = condition_tail(inc)
    lines = [
        f"원리(유지할 심층 구조): {inc.deep_structure}",
        f"겉 증상: {symptom}",
        *([f"발생 조건 (지원자 상황 글에 그대로 쓰지 않음): {conditions}"] if conditions else []),
        f"실제 원인: {inc.root_cause}",
        f"흔한 처방(함정 후보): {inc.naive_fix}",
        f"흔한 처방이 틀리는 이유: {inc.why_naive_fails}",
        f"결정적 단서: {inc.key_insight}",
        "바꿀 수 있는 표면: " + surface_line(inc),
    ]
    if inc.accepted_fixes:
        # 2026-11-03: 원 사례의 실제 조치(근거 있는 풀 크기 산정)를 함정으로 적어 맞는 답이 감점될 뻔했다
        lines.append(
            "정답으로 인정할 조치 (함정·오답으로 쓰지 않음): " + " / ".join(inc.accepted_fixes)
        )
    if inc.hypotheses:
        lines.append("기각해야 할 가설 (자료로 하나씩 기각되게): " + " / ".join(inc.hypotheses))
    if inc.task_pattern:
        # 형태별 지시문은 프롬프트(draft_task v2)에 있다 — 여기서는 이름만 (불변식 7)
        lines.append(f"과제 형태: {inc.task_pattern}")
    return "\n".join(lines)


def known_cases_block(inc: PublicIncident) -> str:
    """채용담당자 인터뷰가 확인한 사건·실패한 첫 시도와 기준 답안 (#266) — 인터뷰 공고 자신의 기능형 생성에만 넣는다.

    이슈형 생성(incident_block)에는 넣지 않는다 — 회사 사례 모음으로 다른 공고가 이 사례를 써도 기준 답안이 생성 프롬프트로 가지 않게.
    기준 답안은 채점 근거라 지원자에게 보이는 글로 새는지 결정적으로 검사한다 (interview/task.answer_leak_flags).
    """
    if not inc.known_incident_cases:
        return ""
    lines = ["확인된 인터뷰·기준 답안 (내부 근거이며 지원자에게 복사하지 않음):"]
    for case in inc.known_incident_cases:
        label = "실패한 첫 시도(함정 근거)" if case.is_trap else "확인된 사례 인터뷰"
        lines.append(f"{label}: {case.interview_text}")
        if case.answer_text:
            lines.append(f"기준 답안 (채점자용): {case.answer_text}")
    return "\n".join(lines)


def incident_ref(inc: PublicIncident) -> str:
    """공통 과제 저장 키에 붙이는 사례 지문 — 사례 내용이 바뀌면 새 판을 만든다 (이전 초안을 다시 쓰지 않게).

    기능형 재료(feature)는 빼고 계산한다 — 재료를 붙이거나 고쳐도 이슈형 공통 과제 판이 바뀌지 않게 (예전 지문과 같음)."""
    body = inc.model_dump_json(exclude={"feature"})
    digest = hashlib.sha256(body.encode("utf-8")).hexdigest()[:8]
    return f"{inc.incident_id}#{digest}"


def feature_ref(inc: PublicIncident, interface: MaterialInterface | None = None) -> str:
    """기능형 공통 과제 저장 키의 재료 지문 — 사례 원리 + 기능형 재료가 바뀌면 새 판. 재료 인터페이스(#256)가 있으면 그 지문도 —
    인터페이스는 사례 파일 밖(interfaces/*.yaml)이라, 넣지 않으면 인터페이스 전에 만든 명세를 그대로 다시 쓴다. 지문은 모델 JSON 이라
    MaterialInterface 에 칸이 더해져도 바뀐다 — 그때 데이터 재료 명세가 새 판이 되는 것은 의도다 (인터페이스 정의가 바뀐 것).
    명세가 보지 않는 재료 숨은 안내(incidents/public_v1/hidden/ — 공개 테스트 입력 범위 포함, #256)는 넣지 않는다 — 그것이 바뀌어도
    승인된 명세는 그대로 쓴다. #256 3단계에 인터페이스에 있던 public_rules 를 빼고 계산하던 것과 같은 지문이다."""
    digest = hashlib.sha256(inc.model_dump_json().encode("utf-8")).hexdigest()[:8]
    ref = f"{inc.incident_id}+feature#{digest}"
    if interface is not None:
        seen = interface.model_dump_json()
        ref += "+iface#" + hashlib.sha256(seen.encode("utf-8")).hexdigest()[:8]
    return ref


# 원 사례 원인 용어(PublicIncident.hidden_terms)의 '한글 용어(영문 풀이)' 꼴 (#352 M2) — 대조(spec/draft._phrase)는 괄호째로만 찾아
# '멱등하게'·'idempotent' 를 놓쳤다 (dev 1/10 '멱등(idempotent)'). 한쪽이 한글, 다른 쪽이 영문일 때만 나눈다 — 'SUM(amount)'·
# 'count(*)' 같은 코드 꼴은 그대로 둔다 (나누면 'amount'·'*' 가 모든 글에 걸린다)
_GLOSS = re.compile(r"^\s*([^()]+?)\s*\(\s*([^()]+?)\s*\)\s*$")
_HANGUL = re.compile(r"[가-힣]")
_LATIN = re.compile(r"[A-Za-z]")


def _gloss(a: str, b: str) -> bool:
    def latin_only(x: str) -> bool:
        return bool(_LATIN.search(x)) and not _HANGUL.search(x)

    return (bool(_HANGUL.search(a)) and latin_only(b)) or (
        bool(_HANGUL.search(b)) and latin_only(a)
    )


def _part_ok(part: str) -> bool:
    """나눈 조각으로 대조해도 되는지 — 한글 한 글자('락')·영문 두 글자('ID')는 다른 낱말·흔한 표기에 걸려 고칠 수 없는 재요청을 낸다
    (반박 검토 A2-F5). 그런 조각은 쓰지 않고 원 꼴을 둔다."""
    size = len(re.sub(r"\s", "", part))
    return size >= (2 if _HANGUL.search(part) else 3)


def match_terms(terms: Iterable[str]) -> list[str]:
    """원인 용어를 대조에 쓰는 꼴로 — 한글·영문 풀이 괄호 꼴은 두 낱말로 나누고 나머지는 그대로 (빈 값·겹침은 뺀다). 너무 짧은 조각은
    빼고 원 꼴(괄호째)을 함께 둔다. 명세·요청 글·슬롯 검사와 빌드 누설 검사(check_terms)가 같은 함수를 쓴다."""
    out: list[str] = []
    for term in terms:
        term = term.strip()
        m = _GLOSS.match(term)
        if m is None or not _gloss(m.group(1), m.group(2)):
            out.append(term)
            continue
        parts = [p for p in (m.group(1), m.group(2)) if _part_ok(p)]
        out += parts if len(parts) == 2 else [*parts, term]
    return list(dict.fromkeys(t for t in out if t))


# = spec.company_incidents.COMPANY_PREFIX — 그 모듈은 DB·가명화 모듈을 불러 여기서 import 하지 않는다 (같은 값인지 테스트가 본다)
_COMPANY_PREFIX = "co:"


def _squash(text: str) -> str:
    return re.sub(r"[\s_\-]+", "", text).lower()


_ARROW = re.compile(r"→|⇒|->|=>")


def _swapped_to(item: str) -> str | None:
    """'원래 → 바꿀 것' 꼴이면 바꿀 것(화살표 뒤), 아니면 None. 화살표는 →·⇒·->·=>."""
    parts = _ARROW.split(item, maxsplit=1)
    if len(parts) != 2 or not parts[0].strip() or not parts[1].strip():
        return None
    return parts[1]


def surface_dropped(inc: PublicIncident) -> list[str]:
    """회사 사례 표면 가운데 생성 입력('바꿀 수 있는 표면')에서 뺄 항목 (#352 M1) — '원래 → 바꿀 것' 꼴이 아니거나, 바꿀 것(화살표
    뒤)에 원인 용어(hidden_terms)·재료 금지어(leak_terms·stage2_cause_terms)가 든 것. 인터뷰 사례는 실제 조치나 고친 구성 요소를
    표면으로 적었다 (운영 4/4, 'A → B' 꼴 0/10) — 생성기에 '바꿀 수 있는 것'으로 가면 원인·조치를 지원자 글로 옮길 수 있다.
    화살표 앞(원래 것)은 원 사례 구성 요소라 그 개념이 드는 것이 정상이다 ('DB 커넥션 풀 → 스레드 풀'). 공개 사례는 그대로 둔다
    (관행 'A → B' 79/90). 낱말 대조는 공백·밑줄·붙임표를 지운 포함 비교 — 빼는 쪽으로 넓게 본다."""
    if not inc.incident_id.startswith(_COMPANY_PREFIX):
        return []
    f = inc.feature
    words = [*match_terms(inc.hidden_terms), *((*f.leak_terms, *f.stage2_cause_terms) if f else ())]
    out: list[str] = []
    for item in inc.surface:
        to = _swapped_to(item)
        if to is None or any(mentions(w, to) for w in words):
            out.append(item)
    return out


def mentions(term: str, text: str) -> bool:
    """낱말 대조 (표면·재료 금지어) — 한글이 든 말은 공백·밑줄·붙임표를 지운 포함 비교(두 글자 이상), 영문 말은 낱말 경계로 ('db' 가
    'RDBMS' 에 걸리지 않게, 반박 검토 A2-F7)."""
    if _HANGUL.search(term):
        key = _squash(term)
        return len(key) >= 2 and key in _squash(text)
    words = [w for w in re.split(r"[\s_\-]+", term) if w]
    if len("".join(words)) < 2:
        return False
    body = r"[\s_\-]*".join(re.escape(w) for w in words)
    return re.search(rf"(?<![A-Za-z0-9]){body}(?![A-Za-z0-9])", text, re.IGNORECASE) is not None


def surface_line(inc: PublicIncident) -> str:
    """생성 입력의 표면 줄 — 회사 사례는 surface_dropped 를 뺀다 (사례형 incident_block·기능형 seed_block)."""
    dropped = set(surface_dropped(inc))
    kept = [s for s in inc.surface if s not in dropped]
    return "(없음)" if dropped and not kept else ", ".join(kept)
