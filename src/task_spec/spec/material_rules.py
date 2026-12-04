"""재료·사례 칸의 내용 규칙 (결정적, LLM 없음) — incidents/public_v1/README.md 의 칸 규칙을 한 곳에서 판정한다 (#351).

같은 함수를 공개 재료 파일 테스트(tests/spec/test_feature_seed.py)·인터뷰 재료 맞춤과 사례 점검(interview)·공유 대기(graph/incident_share)·
평가(eval/interview_task, eval/interview)가 쓴다 — 기준이 하나다. 막지 않는다: 어긴 곳을 문장으로 돌려주고 부르는 쪽이 검토 표시로 쓴다.
문장에는 칸 이름·낱말 목록의 낱말만 싣는다 (가명화한 글 — 로그에는 쓰지 않는다).

2026-11-30 인터뷰 품질 리뷰: 인터뷰 재료는 단서어 2개·긴 구절(공개 4~14개·최장 9자), 자료 종류·운영 조건에 숨은 테스트 절차(공개 0/24),
정답 조치 태그 0/8(공개 90/90), 증상 속 원인 용어(운영 3/4·공개 0/26) — 공개 재료 테스트만 이 규칙을 지켜 실행 중에는 아무도 몰랐다.
"""

from __future__ import annotations

import difflib
import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from task_spec.llm.hanja import CJK
from task_spec.schemas import FeatureSeed, PublicIncident
from task_spec.schemas.template import TemplateManifest
from task_spec.spec.draft import _norm, _phrase
from task_spec.spec.feature import _in_text, _term_rx, kind_name
from task_spec.spec.incidents import match_terms, mentions, surface_dropped
from task_spec.starter.traps import design_trap

MIN_TRIGGER_TERMS = 3  # README feature 블록 — 운영 조건 표현과 흔한 바꿔 쓰기 (공개 재료 4~14개)
# 단서어 한 개의 띄어쓰기 뺀 글자 상한 — 명세 검사는 단서어 전체를 부분 문자열로 대조해 긴 구절은 자기 운영 조건 문장에도 걸리지
# 않는다 (인터뷰 2/25 대 공개 82/182). 공개 재료 최장 9자
MAX_TRIGGER_TERM_CHARS = 12
MAX_HIDDEN_TERM_WORDS = 2  # 원인 용어는 개념어 — 공개 사례 최장 두 낱말('partial failure'), 인터뷰 '마지막 요청의 응답만 반영' 같은 구절은 바꿔 쓰면 못 잡는다
FIX_TAGS = ("[복구]", "[재발 방지]", "[진단]")  # README accepted_fixes 형식 — 공개 사례 90/90
# 운영 상황·자료 칸에 쓰지 않는 시험 설계 말 — 인터뷰 v2 10/12, 공개 0/24. 생성 모델이 자료 종류 이름을 자료 제목으로 쓴다.
# '테스트'·'주입' 낱말 하나로는 걸지 않는다 — '배포 후 부하 테스트 결과'·'의존성 주입 설정'·'장애 주입 훈련 기록' 은 정당한 자료 이름이다
# (반박 검토 8). 주입은 동사 꼴('오류를 주입'·'주입한')만 건다
_TEST_TALK = re.compile(
    r"하네스|공개\s*테스트|숨은\s*테스트|(오류|실패|장애|지연)\s*(를|을)\s*주입"
    r"|주입(해|하여|하고|한다|한\s)|테스트(는|가|에서|를)\s"
)
_TEST_FIELDS = ("trigger", "discoverable_by", "stage2_evidence", "stage2_symptom")
# 숨은 테스트 절차 — 자료 종류 칸에서 잰 꼴 (8/12 — 반박 검토 FC2 규칙). 운영 조건·증상에는 걸지 않는다: '요청을 보낸 뒤 응답이 없으면
# 다시 보낸다'·'같은 날짜로 두 번 실행한다' 는 정상 운영 조건이다 (#351 리뷰 — v2 dev-03-batch-rerun trigger 가 걸렸다).
# '두 번 실행' 도 동사 꼴만 — '두 번 실행된 기록' 은 자료 이름이다
_TEST_PROCEDURE = re.compile(
    r"두\s*번\s*실행(하고|하여|해|하면|한\s)|실행한\s*뒤|보낸\s*뒤|넣은\s*뒤"
)
_PROCEDURE_FIELDS = ("discoverable_by", "stage2_evidence")
_CJK = CJK  # 한자 — 한국어 출력에 섞인 중국어 낱말 (운영 인터뷰 사례 2/4). 생성 단계 막기(llm/hanja)와 같은 범위
# 한자 점검에서 보지 않는 칸 — 출처 칸과 기준 답안(known_incident_cases — 등록 때 지운다)
_NOT_READ = frozenset(
    {"incident_id", "url", "org", "published", "source_lang", "templates", "known_incident_cases"}
)
_TERM_LISTS = ("leak_terms", "stage2_cause_terms", "trigger_terms")
# 예시와 닮음 표시 — 예시를 옮긴 출력(같은 주제 표본 v2) 흔한 구현 0.75~1.00, 옮기지 않은 출력(같은 표본 v1·예시 없음) 0.20~0.44,
# 예시에 없는 주제 대조군 0.27~0.46. 주제만 같은 정상 재료는 옮기지 않은 쪽 범위다
SIMILAR = 0.7
TRAPLESS_NOTE = "허용 설계 조건에 함정 문장 없음 — 빌드 숨은 테스트 함정 관문(⑪) 생략 (README `— 조건: … — 함정: …`)"
# 숨은 요구 겹침 신호 — 조건을 여럿 담은 숨은 요구는 그중 운영 조건 없이도 생기는 조건을 공개 요구·공개 테스트가 먼저 시험해 빌드가
# '구별 불가(겹침)' 로 끝난다 (운영 ct-9433: 렌더 시점 준비 + 경쟁 조건 두 조건, 200자·3문장 — 경쟁 조건만으로 좁힌 재료는 127자·2문장).
# 공개 재료 최대(168자·2문장, 24/24)보다 긴 것만 건다. 표시만 한다 (양성 사례가 1건이라 막는 근거가 못 된다)
MAX_HIDDEN_REQUIREMENT_CHARS = 168
MAX_HIDDEN_REQUIREMENT_SENTENCES = 2
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def _clip(items: Iterable[str], limit: int = 3, *, quote: bool = True) -> str:
    """걸린 낱말 몇 개 — quote=False 면 개수만 (사례 본문을 싣지 않는 곳: 공유 대기 내용은 체크포인트에 남고, 손 등록 사례는 가명화 전)."""
    seen = list(dict.fromkeys(items))
    if not quote:
        return f"{len(seen)}개"
    shown = ", ".join(f"'{s[:40]}'" for s in seen[:limit])
    return shown + (f" 외 {len(seen) - limit}개" if len(seen) > limit else "")


def _no_space(text: str) -> str:
    return re.sub(r"\s+", "", text)


# ---------------------------------------------------------------- 기능형 재료 (feature 블록)
def long_trigger_terms(seed: FeatureSeed) -> list[str]:
    return [t for t in seed.trigger_terms if len(_no_space(t)) > MAX_TRIGGER_TERM_CHARS]


def harness_talk_fields(seed: FeatureSeed) -> list[str]:
    """시험 설계 말(하네스·공개/숨은 테스트·주입, 자료 칸은 테스트 절차까지)이 든 운영 상황·자료 칸 이름."""
    hit: list[str] = []
    for name in _TEST_FIELDS:
        value = getattr(seed, name)
        texts = value if isinstance(value, list) else [value]
        procedure = name in _PROCEDURE_FIELDS
        if any(_TEST_TALK.search(t) or (procedure and _TEST_PROCEDURE.search(t)) for t in texts):
            hit.append(name)
    return hit


def kind_leaks(seed: FeatureSeed) -> list[str]:
    """금지어·2단계 원인 개념을 품은 자료 종류 이름 — 생성 모델이 이름을 자료 제목으로 그대로 써 늘 재요청에 걸린다. 평가 지표·칸 점검의
    대조 (README 규칙 그대로 — 예전 리포트와 같은 기준). 재료 맞춤의 검사는 이보다 넓다 (leak_free_kinds)."""
    terms = [*seed.leak_terms, *seed.stage2_cause_terms]
    return [
        kind
        for kind in [*seed.discoverable_by, *seed.stage2_evidence]
        if [t for t in terms if t and _term_rx(t).search(kind)]
    ]


def term_hits(text: str, terms: Iterable[str], *, loose: Iterable[str] = ()) -> list[str]:
    """text 에 나온 낱말 — 명세 검사의 제목 대조보다 넓게 (재료 맞춤의 자료 이름 검사). 풀이 괄호 꼴은 나눠 보고(match_terms), 글자·숫자가
    없는 낱말(빈칸·구두점)은 보지 않는다 — 모든 이름에 걸린다. 한 글자 낱말도 본다 (명세의 금지어 대조 _term_rx 가 그렇게 잰다). 한글은
    띄어쓰기를 무시하고 영문은 낱말 경계로(_in_text), 구분 기호로 이은 꼴도(_phrase — 원 사례 원인 용어의 제목 대조) 본다. loose 의
    낱말은 나누지 않은 원래 값 그대로 띄어쓰기·대소문자를 뺀 부분 문자열로도 본다 — 명세의 '먼저 말할 개념' 대조(2단계 원인 개념 앞
    STAGE2_CONCEPT_TERMS 개, spec.feature._concepts — 두 글자 이상)가 그렇게 잰다 ('lock' 은 'Block' 에도 걸린다). 나눈 조각은 경계
    없이 보지 않는다 — 'ACK(확인 응답)' 의 'ACK' 가 'rollback' 에 걸려 하지 않아도 될 거절이 났다 (반박 검토 3차 1)."""
    whole = list(dict.fromkeys(t for t in loose if t))
    flat = _norm(text)
    hits = [
        t
        for t in match_terms([*terms, *whole])
        if _WORD.search(t) and (_in_text(t, text) or bool(_phrase(t).search(text)))
    ]
    hits += [t for t in whole if len(_norm(t)) >= 2 and _norm(t) in flat and t not in hits]
    return hits


_WORD = re.compile(r"[^\W_]")  # 글자·숫자 하나 이상


@dataclass(frozen=True)
class KindFix:
    """자료 종류 목록을 맞춘 결과 — 남은 목록, 뺀 자료·괄호 설명을 지운 자료·걸렸지만 그대로 둔 자료(protect — 모두 원래 글·걸린 낱말)."""

    kept: list[str]
    dropped: list[tuple[str, list[str]]]
    trimmed: list[tuple[str, list[str]]]
    flagged: list[tuple[str, list[str]]] = field(default_factory=list)


def leak_free_kinds(
    kinds: Sequence[str],
    terms: Sequence[str],
    *,
    loose: Sequence[str] = (),
    names_only: Sequence[str] = (),
    protect: Callable[[int, str, str], bool] | None = None,
) -> KindFix:
    """자료 종류 목록에서 금지 낱말을 걷어낸 것 — README '자료 종류 이름' 규칙을 재료 맞춤에서 코드로 지킨다
    (interview.task.fit_kind_names). 이름(괄호 앞 — kind_name)에 terms·loose·names_only 가 있으면 그 자료를 뺀다 — 생성기가 이름을
    제목으로 써 제목 검사가 고칠 수 없는 재요청을 낸다. 괄호 설명에만 terms·loose 가 있으면 설명을 지운다 — 설명은 본문 값이 되는데
    1단계 본문은 숨은 말 검사를 하지 않아 지원자에게 보인다. names_only 는 이름만 본다 (2단계 원 사례 원인 용어 — 명세는 2단계 본문에서
    그 말을 보지 않는다). protect(순번, 자료, 지울 글 — 뺄 때는 자료 전체)가 참이면 빼거나 지우지 않고 그대로 둔 채 flagged 에 남긴다
    (정보를 잃는 경우 — 부르는 쪽이 정한다). 대조는 term_hits (명세 검사보다 넓다). 지운 이름이 이미 있으면 한 번만."""
    kept: list[str] = []
    dropped: list[tuple[str, list[str]]] = []
    trimmed: list[tuple[str, list[str]]] = []
    flagged: list[tuple[str, list[str]]] = []
    for i, kind in enumerate(kinds):
        name = kind_name(kind).strip()
        named = list(
            dict.fromkeys([*term_hits(name, terms, loose=loose), *term_hits(name, names_only)])
        )
        described = [] if named else term_hits(kind, terms, loose=loose)
        if not named and not described:
            kept.append(kind)
            continue
        hits = named or described
        drop = bool(named) or not name
        if protect is not None and protect(i, kind, kind if drop else kind[len(kind_name(kind)) :]):
            kept.append(kind)
            flagged.append((kind, hits))
        elif drop:
            dropped.append((kind, hits))
        else:
            kept.append(name)
            trimmed.append((kind, hits))
    return KindFix(list(dict.fromkeys(kept)), dropped, trimmed, flagged)


def visible_leaks(seed: FeatureSeed) -> list[str]:
    """업무 요구(1단계 상황)·2단계 증상에 나온 금지어·2단계 원인 개념."""
    visible = "\n".join([seed.business_need, seed.stage2_symptom])
    # 표면 대조와 같은 기준 — 영문은 낱말 경계로 ('db' 가 'RDBMS' 에 걸리지 않게, 브랜치 리뷰 7)
    return [t for t in [*seed.leak_terms, *seed.stage2_cause_terms] if t and mentions(t, visible)]


def hidden_requirement_overlap(seed: FeatureSeed) -> str | None:
    """숨은 요구가 공개 재료보다 길거나 문장이 많다 — 조건이 여럿이면 일부가 공개 요구와 겹칠 수 있다 (겹침 신호 1). 걸리면 문장.
    content_flags 표시로만 쓴다 (material_problems 는 평가 지표의 README 규칙이라 넣지 않는다)."""
    text = seed.hidden_requirement.strip()
    sentences = len([t for t in _SENTENCE_END.split(text) if t.strip()])
    if len(text) <= MAX_HIDDEN_REQUIREMENT_CHARS and sentences <= MAX_HIDDEN_REQUIREMENT_SENTENCES:
        return None
    return (
        f"숨은 요구가 {len(text)}자·{sentences}문장 — 공개 재료(최대 {MAX_HIDDEN_REQUIREMENT_CHARS}자·"
        f"{MAX_HIDDEN_REQUIREMENT_SENTENCES}문장)보다 김. 조건이 여럿이면 운영 조건 없이도 생기는 조건을 공개 테스트가 먼저 시험해 "
        "빌드가 '구별 불가(겹침)' 로 끝날 수 있음 — 운영 조건에서만 생기는 조건 하나로 좁히기"
    )


def material_problems(seed: FeatureSeed, *, quote: bool = True) -> list[str]:
    """기능형 재료 칸이 README 규칙을 어긴 곳 (문장). 공개 재료는 모두 [] 여야 한다 (tests/spec/test_feature_seed.py)."""
    problems: list[str] = []
    if len(seed.trigger_terms) < MIN_TRIGGER_TERMS:
        problems.append(
            f"단서어(trigger_terms) {len(seed.trigger_terms)}개 — {MIN_TRIGGER_TERMS}개 이상 필요 "
            "(운영 조건 표현과 흔한 바꿔 쓰기)"
        )
    if long := long_trigger_terms(seed):
        problems.append(
            f"단서어가 긴 구절 (띄어쓰기 제외 {MAX_TRIGGER_TERM_CHARS}자 초과) — {_clip(long, quote=quote)}. "
            "명세 검사가 단서어 전체를 대조해 바꿔 쓴 상황 글을 검출하지 못함"
        )
    if both := sorted(set(seed.trigger_terms) & set(seed.leak_terms)):
        problems.append(f"단서어와 금지어에 같은 말 — {_clip(both, quote=quote)}")
    if shown := [t for t in seed.trigger_terms if _in_text(t, seed.business_need)]:
        problems.append(f"업무 요구에 나온 단서어 — {_clip(shown, quote=quote)}")
    if leaks := visible_leaks(seed):
        problems.append(
            f"업무 요구·2단계 증상에 금지어·2단계 원인 개념 포함 — {_clip(leaks, quote=quote)}"
        )
    if kinds := kind_leaks(seed):
        problems.append(
            f"자료 종류 이름에 금지어·2단계 원인 개념 포함 — {_clip(kinds, quote=quote)}"
        )
    if fields := harness_talk_fields(seed):
        problems.append(
            f"운영 상황·자료 칸에 시험 설계 말(하네스·테스트·주입) 포함 — {', '.join(fields)}. "
            "운영 조건은 운영 상황, 자료 종류는 자료 이름만 기재"
        )
    return problems


def structure_problems(
    seed: FeatureSeed, manifest: TemplateManifest, *, quote: bool = True
) -> list[str]:
    """다시 쓰는 회사 재료의 구조 점검 (#352 M13) — 새 인터뷰 재료는 맞춤(interview.task.fit_seed_to_template)이 막지만, 그 전에
    등록한 재료(운영 공유 대기 2건은 사유 0개)는 다시 쓸 때 아무도 보지 않았다. 사유 대조는 빌드(starter.templates.restrict_reasons)와
    같이 글자 그대로 — 표기가 다른 코드는 빌드에서 빠진다. 표시만 한다 (fit_seed_to_template 은 LLM 출력 계약이라 harness=None 인
    공개 재료를 거절한다 — 공개 재료에는 쓰지 않는다)."""
    codes = {r.code for r in manifest.failure_reasons}
    params = {p.name for p in manifest.harness_params}
    problems: list[str] = []
    if not seed.reasons:
        problems.append("실패 사유 없음 — 함정 틀이 사유를 정하지 않으면 템플릿 사유 전체로 빌드")
    elif outside := [r for r in seed.reasons if r not in codes]:
        left = "빌드에서 제외" if set(seed.reasons) & codes else "남는 사유 없음"
        problems.append(f"템플릿에 없는 실패 사유 — {_clip(outside, quote=quote)} ({left})")
    named = [*(seed.harness or ()), *seed.harness_rules]
    if unknown := [h for h in named if h not in params]:
        problems.append(f"템플릿에 없는 조절값 — {_clip(unknown, quote=quote)}")
    return problems


def structure_flags(
    seed: FeatureSeed | None, manifest: TemplateManifest | None, *, quote: bool = True
) -> list[str]:
    """structure_problems 의 검토 표시. 부르는 쪽이 실제로 빌드할 재료(함정 틀 적용본, 없으면 원 재료)를 준다 — 틀은 재료 사유와 다른
    틀 사유를 [틀 사유] 로 바꾼다 (interview.trap_frame.apply_frame)."""
    if seed is None or manifest is None:
        return []
    return [FLAG_MATERIAL_CHECK + p for p in structure_problems(seed, manifest, quote=quote)]


def trapless(seed: FeatureSeed) -> bool:
    """허용 설계 어디에도 함정 문장이 없다 — 빌드의 숨은 테스트 함정 관문(⑪)이 돌지 않는다 (nodes/starter/build._trap_gate).
    README 는 함정을 '해당할 때만' 적게 해 규칙 위반은 아니다 (공개 재료 3건도 없음 — 12-04 rate-gap 보완 뒤) — 표시·지표로만 쓴다."""
    return not any(design_trap(d) for d in seed.accepted_designs)


# ---------------------------------------------------------------- 사례 칸
def untagged_fixes(incident: PublicIncident) -> list[str]:
    return [f for f in incident.accepted_fixes if not f.startswith(FIX_TAGS)]


def symptom_hidden_terms(incident: PublicIncident) -> list[str]:
    """증상('겉 증상'으로 생성 입력에 감)에 나온 원인 용어 — 명세 검사와 같은 대조(spec/draft._phrase)."""
    return [t for t in match_terms(incident.hidden_terms) if _phrase(t).search(incident.symptom)]


def truncated_english_terms(incident: PublicIncident) -> list[str]:
    """잘린 영문 어간 (설계 검사 #332 T-F7) — 낱말 대조는 영문을 단어 경계로 본다. 재료 글(낱말 목록 밖)에 그 말로 시작하는 더 긴
    영문 낱말이 있는데 그 말 자체는 한 번도 낱말로 나오지 않으면 'idempot' 처럼 잘린 어간이라 아무것도 막지 못한다."""
    data = incident.model_dump(mode="json")
    feature = data.get("feature") or {}
    terms = [*data.get("hidden_terms", []), *(t for k in _TERM_LISTS for t in feature.get(k, []))]
    data.pop("hidden_terms", None)
    for k in _TERM_LISTS:
        feature.pop(k, None)
    # 칸 값만 재료 글로 본다 — 칸 이름(reasons·hidden_requirement·templates)을 글로 읽어 'reason'·'require' 를 잘린 낱말로 봤다 (반박 검토 8)
    words = set(re.findall(r"[a-z]+", " ".join(_strings(data)).lower()))
    out: list[str] = []
    for term in dict.fromkeys(terms):
        if not re.fullmatch(r"[A-Za-z]+", term):
            continue
        low = term.lower()
        if low not in words and any(w != low and w.startswith(low) for w in words):
            out.append(term)
    return out


def _strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    return []


def incident_problems(
    incident: PublicIncident,
    *,
    quote: bool = True,
    fix_tags: bool = True,
    surface_of: PublicIncident | None = None,
) -> list[str]:
    """사례 칸이 README 규칙을 어긴 곳 (문장). 공개 사례는 모두 [] 여야 한다. 기능형 재료 규칙은 material_problems.
    fix_tags=False: 정답 조치 태그 형식은 보지 않는다 — 사례 프롬프트(v4)가 형식을 묻지 않아 모든 인터뷰 사례에 붙는 표시라, 사례
    프롬프트 새 판(#351 순서 3) 전까지 실행 중 표시에서는 끈다 (반박 검토 8). 평가·공개 사례 테스트는 본다.
    surface_of: 표면 판정에 쓸 사례 — 생성 입력('바꿀 수 있는 표면' 줄)은 재료 금지어까지 보고 뺀다. 재료 칸을 보지 않으려고 feature 를
    지운 사본을 받았으면 원 사례를 준다 (content_flags)."""
    problems: list[str] = []
    if fix_tags and (untagged := untagged_fixes(incident)):
        problems.append(
            f"정답 조치 {len(untagged)}개에 태그 없음 — README 형식 "
            "'[복구]·[재발 방지]·[진단] 조치 — 조건: … — 함정: …'"
        )
    if slashed := [f for f in incident.accepted_fixes if " / " in f]:
        problems.append(
            f"정답 조치 {len(slashed)}개에 ' / ' 포함 — 생성 입력에서 항목 구분이 무너짐"
        )
    if hidden := symptom_hidden_terms(incident):
        problems.append(f"증상에 원인 용어(hidden_terms) 포함 — {_clip(hidden, quote=quote)}")
    if dropped := surface_dropped(surface_of or incident):
        problems.append(
            f"{SURFACE_NOTE} — {_clip(dropped, quote=quote)}. "
            "'원래 → 바꿀 것' 꼴만 사용, 원인 용어·조치는 표면에 기재하지 않음"
        )
    # 한글·영문 풀이 꼴은 대조가 나눠 본다 (spec/incidents.match_terms) — 나누지 못하는 꼴만 표시
    if bracket := [
        t
        for t in incident.hidden_terms
        if ("(" in t or ")" in t) and match_terms([t]) == [t.strip()]
    ]:
        problems.append(
            f"원인 용어에 괄호 꼴 — {_clip(bracket, quote=quote)}. 괄호째로만 대조함 — 낱말을 나눠 기재"
        )
    # 대조에 쓰는 조각으로 센다 — '낙관적 잠금(optimistic lock)' 은 두 낱말짜리 조각 둘이다 (반박 검토 A2-F5)
    if phrase := [
        t for t in match_terms(incident.hidden_terms) if len(t.split()) > MAX_HIDDEN_TERM_WORDS
    ]:
        problems.append(
            f"원인 용어가 긴 구절 — {_clip(phrase, quote=quote)}. 바꿔 쓴 표현을 검출하지 못함 — 개념어로 기재"
        )
    if stems := truncated_english_terms(incident):
        problems.append(
            f"잘린 영문 낱말 — {_clip(stems, quote=quote)}. 온전한 낱말(활용형 포함)로 기재"
        )
    return problems


def has_cjk(text: str) -> bool:
    """한자가 섞였는지 — 지원자에게 보이는 과제 글·답 초안도 같은 기준 (#352 M12). 사람이 고친 글은 표시로 남는다 (생성 단계는 llm/hanja 가 막는다)."""
    return bool(_CJK.search(text))


def cjk_fields(incident: PublicIncident) -> list[str]:
    """사람이 읽는 칸 가운데 한자가 섞인 칸 이름 (feature 칸은 'feature.trigger' 꼴)."""
    out: list[str] = []

    def walk(value: Any, path: str) -> None:
        if isinstance(value, str):
            if _CJK.search(value):
                out.append(path)
        elif isinstance(value, list):
            for item in value:
                walk(item, path)
        elif isinstance(value, dict):
            for key, item in value.items():
                if key not in _NOT_READ:
                    walk(item, f"{path}.{key}" if path else key)

    walk(incident.model_dump(mode="json"), "")
    return list(dict.fromkeys(out))


# ---------------------------------------------------------------- 공개 예시와 닮음 (interview.task.seed_examples)
@dataclass(frozen=True)
class ExampleSimilarity:
    example_id: str
    naive: float
    designs: float
    markers_same: int
    markers: int

    @property
    def similar(self) -> bool:
        copied_markers = self.markers >= 2 and self.markers_same == self.markers
        return self.naive >= SIMILAR or self.designs >= SIMILAR or copied_markers


def _ratio(a: str, b: str) -> float:
    return round(difflib.SequenceMatcher(None, a, b).ratio(), 2) if a and b else 0.0


def example_similarity(
    seed: FeatureSeed, examples: Sequence[PublicIncident]
) -> ExampleSimilarity | None:
    """재료가 가장 닮은 예시 (흔한 구현·허용 설계 글 닮음, 표지 일치). 예시가 없으면 None.
    닮음 판정(similar)이 선 예시를 먼저 고른다 — 글이 가장 닮은 예시 하나만 보면 표지를 다른 예시에서 전부 옮긴 재료를 놓친다
    (#351 리뷰: 갱신 손실과 글 0.65·표지 0/6, 재시도 중복과 표지 6/6 → 닮지 않음으로 나왔다)."""
    best: ExampleSimilarity | None = None

    def rank(s: ExampleSimilarity) -> tuple[bool, float, int]:
        return (s.similar, max(s.naive, s.designs), s.markers_same)

    for ex in examples:
        f = ex.feature
        if f is None:
            continue
        same = len(set(seed.fix_markers) & set(f.fix_markers))
        sim = ExampleSimilarity(
            example_id=ex.incident_id,
            naive=_ratio(seed.naive_impl, f.naive_impl),
            designs=_ratio("\n".join(seed.accepted_designs), "\n".join(f.accepted_designs)),
            markers_same=same,
            markers=len(seed.fix_markers),
        )
        if best is None or rank(sim) > rank(best):
            best = sim
    return best


def similarity_note(sim: ExampleSimilarity | None) -> str | None:
    if sim is None or not sim.similar:
        return None
    return (
        f"공개 예시 {sim.example_id} 와 크게 닮음 — 흔한 구현 {sim.naive:.2f} · 허용 설계 {sim.designs:.2f} · "
        f"표지 {sim.markers_same}/{sim.markers} 일치. 회사 사례 대신 예시 내용을 옮겼는지 확인"
    )


# ---------------------------------------------------------------- 묶음 (검토 표시)
FLAG_MATERIAL_CHECK = "재료 점검: "
FLAG_INCIDENT_CHECK = "사례 점검: "
SURFACE_NOTE = "생성 입력에서 제외한 표면"


def task_side_flags(flags: Iterable[str]) -> list[str]:
    """공통 과제(빌드 승인·평가 키트가 읽는 표시)에 싣는 칸 점검 — 빌드가 따로 내는 함정 관문 생략(nodes/starter/build.TRAPLESS_FLAG —
    같은 사실이 두 문장·두 판단이 됐다)과 ⑥ 에서만 고칠 수 있는 표면 표시는 뺀다. ⑥·인터뷰 승인 화면(⑧)에는 그대로 둔다 (브랜치 리뷰 2·3)."""
    return [
        f
        for f in flags
        if f != FLAG_MATERIAL_CHECK + TRAPLESS_NOTE
        and not f.startswith(FLAG_INCIDENT_CHECK + SURFACE_NOTE)
    ]


def content_flags(
    incident: PublicIncident,
    *,
    material: bool = True,
    examples: Sequence[PublicIncident] = (),
    quote: bool = True,
    fix_tags: bool = False,
) -> list[str]:
    """회사 사례(인터뷰·재사용·공유 대기)의 검토 표시 — 사례 칸 규칙·기능형 재료 규칙·함정 관문·한자·예시 닮음. 막지 않는다.
    material=False: 기능형 재료 칸(사례 대화 출력에 섞인 쓰지 않는 칸 포함)은 보지 않는다.
    quote=False: 걸린 낱말 대신 개수만 (공유 대기 — 대기 내용에 사례 본문을 싣지 않는다).
    fix_tags: 정답 조치 태그 형식 — 기본은 끔 (incident_problems 설명).
    다시 쓰는 회사 재료의 구조 점검은 structure_flags 로 따로 (빌드할 재료 기준)."""
    f, original = incident.feature, incident
    if not material:
        incident = incident.model_copy(update={"feature": None})
    flags = [
        FLAG_INCIDENT_CHECK + p
        for p in incident_problems(incident, quote=quote, fix_tags=fix_tags, surface_of=original)
    ]
    if material and f is not None:
        flags += [FLAG_MATERIAL_CHECK + p for p in material_problems(f, quote=quote)]
        if trapless(f):
            flags.append(FLAG_MATERIAL_CHECK + TRAPLESS_NOTE)
        # 겹침 신호는 README 칸 규칙이 아니라 표시만 — material_problems(평가 지표 seed_rule_clean 의 정의)에 넣지 않는다
        if overlap := hidden_requirement_overlap(f):
            flags.append(FLAG_MATERIAL_CHECK + overlap)
        if note := similarity_note(example_similarity(f, examples)):
            flags.append(FLAG_MATERIAL_CHECK + note)
    if cjk := cjk_fields(incident):
        flags.append(
            f"{FLAG_INCIDENT_CHECK}한자 포함 — {', '.join(cjk[:4])}. 중국어 낱말 — 한국어로 수정"
        )
    return flags
