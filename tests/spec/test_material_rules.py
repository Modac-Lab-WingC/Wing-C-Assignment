"""재료·사례 칸 내용 규칙 (#351) — 공개 사례 파일(지원자 데이터 아님)을 고쳐 인터뷰 산출물에서 본 꼴을 만든다."""

from __future__ import annotations

from pathlib import Path

from task_spec.schemas import FeatureSeed, PublicIncident
from task_spec.spec.incidents import load_incidents
from task_spec.spec.material_rules import (
    FLAG_INCIDENT_CHECK,
    FLAG_MATERIAL_CHECK,
    TRAPLESS_NOTE,
    cjk_fields,
    content_flags,
    example_similarity,
    harness_talk_fields,
    hidden_requirement_overlap,
    incident_problems,
    material_problems,
    similarity_note,
    structure_flags,
    structure_problems,
    trapless,
)
from task_spec.starter.templates import select_template

ROOT = Path(__file__).resolve().parents[2]
INCIDENTS = load_incidents(ROOT / "incidents" / "public_v1")
ALL = [*INCIDENTS.values(), *(i for v in INCIDENTS.alternates.values() for i in v)]
FEATURED = [i for i in ALL if i.feature is not None]
BASE = next(i for i in FEATURED if i.incident_id == "pub:sw.backend:read-modify-write-lost-update")
# 전역 assert 는 mypy 가 함수 안까지 좁히지 않는다 — 타입을 적어 함수 안에서도 None 이 아니게
assert BASE.feature is not None
SEED: FeatureSeed = BASE.feature


def _seed(**update: object) -> FeatureSeed:
    return SEED.model_copy(update=update)


def _inc(**update: object) -> PublicIncident:
    return BASE.model_copy(update=update)


def test_public_materials_are_clean() -> None:
    assert [i.incident_id for i in FEATURED if material_problems(i.feature)] == []  # type: ignore[arg-type]
    assert [i.incident_id for i in ALL if incident_problems(i) or cjk_fields(i)] == []


def test_interview_like_trigger_terms_are_reported() -> None:
    # v2 dev 재고 재료 꼴 — 단서어 둘, 운영 조건 전체 문장, 원인 섞임
    seed = _seed(
        trigger_terms=["같은 상품에 동시에 들어온 차감 요청", "동시 주문으로 재고 값이 덮어써짐"]
    )
    text = " ".join(material_problems(seed))
    assert "단서어(trigger_terms) 2개" in text
    assert "긴 구절" in text and "같은 상품에 동시에 들어온 차감 요청" in text


def test_overlap_business_need_and_visible_leaks() -> None:
    seed = _seed(
        trigger_terms=[*SEED.trigger_terms, SEED.leak_terms[0]],
        stage2_symptom=f"{SEED.stage2_symptom} {SEED.leak_terms[0]}",
    )
    text = " ".join(material_problems(seed))
    assert "단서어와 금지어에 같은 말" in text
    assert "2단계 증상에 금지어" in text
    need = _seed(
        trigger_terms=[*SEED.trigger_terms, "재고 차감"], business_need="재고 차감 API 를 만든다"
    )
    assert any("업무 요구에 나온 단서어" in p for p in material_problems(need))


def test_a_hidden_requirement_with_several_conditions_is_reported() -> None:
    """겹침 신호 1 — 공개 재료(최대 168자·2문장)보다 긴 숨은 요구는 조건이 여럿이라 일부가 공개 요구와 겹칠 수 있다 (운영 ct-9433 꼴:
    렌더 시점 준비 + 경쟁 조건). 공개 재료는 걸리지 않는다 (test_public_materials_are_clean)."""
    three = _seed(
        hidden_requirement=(
            "패널이 렌더링되는 시점에 이미 현재 페이지에 맞는 값이 준비되어 있어야 한다. "
            "같은 렌더 사이클에서 이전 값을 읽지 않는다. "
            "또한 빠르게 이동할 때 이전 페이지의 응답이 늦게 도착해도 최신 페이지의 값이 유지되어야 한다."
        )
    )
    flag = content_flags(_inc(feature=three))
    assert any(
        f.startswith(FLAG_MATERIAL_CHECK) and "3문장" in f and "구별 불가(겹침)" in f for f in flag
    )
    assert not any(
        "숨은 요구가" in p for p in material_problems(three)
    )  # 평가 지표(seed_rule_clean)의 규칙이 아니다
    long_one = _seed(hidden_requirement="가" * 169)
    assert "169자" in (hidden_requirement_overlap(long_one) or "")
    two = _seed(
        hidden_requirement="이전 응답이 늦게 와도 지금 페이지 값을 유지한다. 실패도 화면을 바꾸지 않는다."
    )
    assert hidden_requirement_overlap(two) is None


def test_test_talk_and_kind_leaks() -> None:
    seed = _seed(
        trigger="하네스가 같은 상품 차감 요청을 동시에 보낸다. 공개 테스트는 하나씩 보내므로 생기지 않는다",
        discoverable_by=["같은 날짜로 두 번 실행한 뒤 비교하는 테스트"],
        stage2_evidence=[f"{SEED.leak_terms[0]} 로그", *SEED.stage2_evidence],
    )
    assert harness_talk_fields(seed) == ["trigger", "discoverable_by"]
    text = " ".join(material_problems(seed))
    assert "시험 설계 말" in text and "자료 종류 이름에 금지어" in text


def test_incident_rules() -> None:
    inc = _inc(
        accepted_fixes=[
            "검색 요청마다 번호를 붙여 마지막 요청만 반영하게 변경",
            "[복구] 조치 / 다른 조치",
        ],
        symptom=f"{BASE.symptom}\n발생 조건: {BASE.hidden_terms[0]} 이 생길 때",
        hidden_terms=["멱등(재시도 안전)", "마지막 요청의 응답만 반영", "idempot"],
        root_cause=f"{BASE.root_cause} idempotent 하지 않음",
    )
    text = " ".join(incident_problems(inc))
    assert "정답 조치 1개에 태그 없음" in text
    assert "' / ' 포함" in text
    assert "괄호 꼴" in text and "긴 구절" in text
    assert "잘린 영문 낱말" in text and "'idempot'" in text
    assert (
        "증상에 원인 용어" not in text
    )  # 나누지 못하는 괄호 꼴은 증상 대조에도 걸리지 않는다 (그래서 괄호 꼴을 따로 표시)
    plain = _inc(symptom=f"{BASE.symptom} — {BASE.hidden_terms[0]}")
    assert any("증상에 원인 용어" in p for p in incident_problems(plain))


def test_cjk_fields_name_fields_only() -> None:
    inc = _inc(key_insight="로그가 반복出现的한 것이 단서")
    assert SEED is not None
    feature = SEED.model_copy(update={"discoverable_by": ["삭제发生时 기록"]})
    both = inc.model_copy(update={"feature": feature})
    assert cjk_fields(both) == ["key_insight", "feature.discoverable_by"]
    flags = content_flags(both)
    assert any(f.startswith(FLAG_INCIDENT_CHECK + "한자 포함 — key_insight") for f in flags)
    assert not any("出现" in f for f in flags)  # 원문 조각은 싣지 않는다


def test_trapless_and_similarity() -> None:
    assert not trapless(SEED)  # 공개 갱신 손실 재료는 함정을 적는다
    bare = _seed(accepted_designs=[d.split(" — 함정")[0] for d in SEED.accepted_designs])
    assert trapless(bare)
    flags = content_flags(_inc(feature=bare))
    assert FLAG_MATERIAL_CHECK + TRAPLESS_NOTE in flags
    # 예시를 거의 그대로 옮긴 재료 → 표시, 다른 재료 → 없음
    copied = example_similarity(SEED, [BASE])
    assert copied is not None and copied.similar and similarity_note(copied)
    other = next(i for i in FEATURED if i.sub == "data.eng")
    assert other.feature is not None
    far = example_similarity(other.feature, [BASE])
    assert far is not None and not far.similar and similarity_note(far) is None
    assert example_similarity(SEED, []) is None


def test_content_flags_without_material() -> None:
    inc = _inc(feature=None, accepted_fixes=["조치만 적음"])
    # 정답 조치 태그는 실행 중 표시에서 기본으로 끈다 — 사례 프롬프트 v4 가 형식을 묻지 않아 모든 인터뷰 사례에 붙는다 (반박 검토 8)
    assert content_flags(inc) == []
    flags = content_flags(inc, fix_tags=True)
    assert flags and all(f.startswith(FLAG_INCIDENT_CHECK) for f in flags)
    assert content_flags(BASE, examples=[]) == []  # 공개 사례는 표시 없음 (예시와 비교하지 않으면)


def test_rule_noise_cases_are_not_flagged() -> None:
    """반박 검토 8: 칸 이름을 재료 글로 읽은 '잘린 낱말'·정당한 자료 이름의 '테스트'·'주입'·쓰지 않는 재료 칸의 한자는 표시하지 않는다."""
    from task_spec.spec.material_rules import truncated_english_terms

    named = _inc(hidden_terms=[*BASE.hidden_terms, "reason", "require", "template"])
    assert truncated_english_terms(named) == []
    legit = _seed(discoverable_by=["배포 후 부하 테스트 결과", "의존성 주입 설정"])
    assert harness_talk_fields(legit) == []
    assert SEED is not None
    unused = _inc(feature=SEED.model_copy(update={"discoverable_by": ["삭제发生时 기록"]}))
    assert content_flags(unused, material=False) == []  # 사례 대화 출력의 쓰지 않는 재료 칸
    assert content_flags(unused) != []


def test_test_procedures_are_checked_only_in_evidence_fields() -> None:
    """#351 리뷰: 테스트 절차 꼴('보낸 뒤'·'두 번 실행')은 자료 칸에서 잰 것 — 운영 조건·증상의 정상 문장은 표시하지 않는다."""
    normal = _seed(
        trigger="앱은 결제 요청을 보낸 뒤 응답을 받지 못하면 같은 요청을 다시 보낸다. 같은 날짜로 배치를 두 번 실행한다",
        stage2_symptom="같은 날짜로 두 번 실행한 뒤 합계가 두 배가 됨",
        discoverable_by=["장애 주입 훈련 기록", "같은 날짜로 두 번 실행된 기록"],
    )
    assert harness_talk_fields(normal) == []
    procedure = _seed(
        discoverable_by=["요청을 보낸 뒤 응답을 늦게 돌려주는 기록"],
        stage2_evidence=["같은 날짜로 두 번 실행하고 비교한 출력", *SEED.stage2_evidence],
    )
    assert harness_talk_fields(procedure) == ["discoverable_by", "stage2_evidence"]
    injected = _seed(
        trigger="채점 쪽이 장애를 주입한다", stage2_symptom="실패 응답을 주입한 뒤 버튼이 멈춤"
    )
    assert harness_talk_fields(injected) == ["trigger", "stage2_symptom"]


def test_similarity_checks_every_example_not_only_the_closest_text() -> None:
    """#351 리뷰: 글은 예시 A 와 더 닮고 표지는 예시 B 에서 전부 옮긴 재료 — 예시 순서와 상관없이 B 와 닮음으로 표시한다."""
    markers_b = [r"idempotency_key", r"ON CONFLICT"]
    seed = _seed(naive_impl="a" * 10, accepted_designs=["b" * 10], fix_markers=markers_b)
    ex_a = _inc(
        incident_id="pub:sw.backend:a",
        feature=_seed(
            naive_impl="a" * 6 + "x" * 4,
            accepted_designs=["b" * 6 + "y" * 4],
            fix_markers=[r"FOR UPDATE"],
        ),
    )
    ex_b = _inc(
        incident_id="pub:sw.backend:b",
        feature=_seed(naive_impl="z" * 10, accepted_designs=["w" * 10], fix_markers=markers_b),
    )
    for examples in ([ex_a, ex_b], [ex_b, ex_a]):
        sim = example_similarity(seed, examples)
        assert sim is not None and sim.similar and sim.example_id == "pub:sw.backend:b"
    only_a = example_similarity(seed, [ex_a])
    assert only_a is not None and only_a.naive == 0.6 and not only_a.similar


def test_structure_problems_of_reused_company_material() -> None:
    """#352 M13: 다시 쓰는 회사 재료의 구조 점검 — 사유 대조는 빌드(restrict_reasons)처럼 글자 그대로라 표기가 다르면 빌드에서 빠진다."""
    java = select_template("sw.backend")
    assert java is not None
    manifest = java.manifest
    # 맞는 재료(공개 재료 — 빈 사유 1건 말고 모두 통과)에는 표시가 없다
    assert structure_problems(SEED, manifest) == []
    assert structure_problems(_seed(reasons=[]), manifest) == [
        "실패 사유 없음 — 함정 틀이 사유를 정하지 않으면 템플릿 사유 전체로 빌드"
    ]
    assert structure_problems(_seed(reasons=["lost-update"]), manifest) == [
        "템플릿에 없는 실패 사유 — 'lost-update' (남는 사유 없음)"
    ]
    assert structure_problems(_seed(reasons=["lost_update", "Lost_Updates"]), manifest) == [
        "템플릿에 없는 실패 사유 — 'Lost_Updates' (빌드에서 제외)"
    ]
    # harness=None 이어도 규칙의 조절값 이름은 템플릿 것 (스키마는 harness 가 있을 때만 규칙 ⊆ harness 를 본다)
    rule = SEED.harness_rules["concurrency"]
    typo = _seed(harness=None, harness_rules={"concurency": rule})
    assert structure_problems(typo, manifest) == ["템플릿에 없는 조절값 — 'concurency'"]
    assert structure_problems(_seed(harness=["concurrency", "bursts_x"]), manifest) == [
        "템플릿에 없는 조절값 — 'bursts_x'"
    ]
    # 공유 대기 — 개수만
    assert structure_problems(_seed(reasons=["nope"]), manifest, quote=False) == [
        "템플릿에 없는 실패 사유 — 1개 (남는 사유 없음)"
    ]
    assert structure_flags(None, manifest) == [] and structure_flags(SEED, None) == []
    assert structure_flags(_seed(reasons=[]), manifest) == [
        FLAG_MATERIAL_CHECK
        + "실패 사유 없음 — 함정 틀이 사유를 정하지 않으면 템플릿 사유 전체로 빌드"
    ]


def test_gloss_terms_are_split_for_matching() -> None:
    """#352 M2: '한글(영문 풀이)' 꼴 원인 용어는 대조가 두 낱말로 나눠 본다 — 괄호째로만 찾아 '멱등하게'·'idempotent' 를 놓쳤다.
    코드 꼴('SUM(amount)'·'count(*)')·한글끼리 괄호는 그대로 (나누면 모든 글에 걸리거나 뜻이 바뀐다)."""
    from task_spec.spec.incidents import match_terms

    terms = [
        "멱등(idempotent)",
        "optimistic lock(낙관적 잠금)",
        "SUM(amount)",
        "count(*)",
        "멱등(재시도 안전)",
        " ",
        "멱등",
    ]
    assert match_terms(terms) == [
        "멱등",
        "idempotent",
        "optimistic lock",
        "낙관적 잠금",
        "SUM(amount)",
        "count(*)",
        "멱등(재시도 안전)",
    ]
    # 짧은 조각(한글 한 글자·영문 두 글자)은 다른 낱말에 걸리므로 쓰지 않고 원 꼴을 함께 둔다 (반박 검토 A2-F5)
    assert match_terms(["락(lock)", "식별자(ID)", " 멱등(재시도 안전) "]) == [
        "lock",
        "락(lock)",
        "식별자",
        "식별자(ID)",
        "멱등(재시도 안전)",
    ]
    spaced = _inc(hidden_terms=[" 멱등(재시도 안전) ", "낙관적 잠금(optimistic lock)"])
    spaced_text = " ".join(incident_problems(spaced))
    assert (
        "괄호 꼴 — ' 멱등(재시도 안전) '" in spaced_text
    )  # 앞뒤 공백이 있어도 나누지 못하는 꼴은 표시
    assert "긴 구절" not in spaced_text  # 나눈 조각은 두 낱말씩 — 원 꼴의 낱말 수로 세지 않는다
    gloss = _inc(
        hidden_terms=["멱등(idempotent)"],
        symptom=f"{BASE.symptom}\n같은 요청이 멱등하게 처리되지 않음",
    )
    text = " ".join(incident_problems(gloss))
    assert "괄호 꼴" not in text  # 대조가 나눠 보는 꼴은 표시하지 않는다
    assert "증상에 원인 용어(hidden_terms) 포함 — '멱등'" in text


def test_company_surface_items_that_are_not_swaps_are_dropped_from_generation_input() -> None:
    """#352 M1: 회사 사례 표면 가운데 '원래 → 바꿀 것' 꼴이 아니거나 바꿀 것(화살표 뒤)에 원인 용어·재료 금지어가 든 항목은 생성
    입력('바꿀 수 있는 표면')에서 뺀다 — 인터뷰 사례는 실제 조치를 표면으로 적었다. 화살표 앞(원래 것)의 원 사례 개념은 괜찮다.
    공개 사례는 그대로."""
    from task_spec.spec.company_incidents import COMPANY_PREFIX
    from task_spec.spec.feature import seed_block
    from task_spec.spec.incidents import _COMPANY_PREFIX, incident_block, surface_dropped

    assert _COMPANY_PREFIX == COMPANY_PREFIX
    surface = [
        "재고 수량 → 포인트 잔액",
        "결제 요청에 식별 키 추가",  # 조치 — 꼴이 아님
        "차감 → lost-update 방지 차감",  # 바꿀 것에 원인 용어 (붙임표·대소문자 무시)
        "갱신 손실 → 좌석 수 경쟁",  # 앞쪽(원래 것)의 원인 용어는 괜찮다
    ]
    co = _inc(incident_id="co:sw.backend:aaaaaaaaaaaa", surface=surface)
    assert surface_dropped(co) == ["결제 요청에 식별 키 추가", "차감 → lost-update 방지 차감"]
    kept = "바꿀 수 있는 표면: 재고 수량 → 포인트 잔액, 갱신 손실 → 좌석 수 경쟁"
    assert kept in incident_block(co) and kept in seed_block(co)
    assert surface_dropped(_inc(surface=surface)) == []  # 공개 사례
    # 화살표 ⇒·=> 도 꼴로 본다, 영문 금지어는 낱말 경계로 ('race' 가 'trace' 에 걸리지 않는다 — 반박 검토 A2-F7)
    seeded = co.model_copy(
        update={
            "feature": SEED.model_copy(update={"leak_terms": [*SEED.leak_terms, "race"]}),
            "surface": ["주문 ⇒ 예약", "주문 => 좌석", "로그 → trace 기록", "주문 → race 처리"],
        }
    )
    assert surface_dropped(seeded) == ["주문 → race 처리"]
    assert "바꿀 수 있는 표면: (없음)" in incident_block(
        co.model_copy(update={"surface": surface[1:3]})
    )
    text = " ".join(incident_problems(co))
    assert (
        "생성 입력에서 제외한 표면 — '결제 요청에 식별 키 추가', '차감 → lost-update 방지 차감'"
        in text
    )
    assert [p for p in incident_problems(co, quote=False) if "표면" in p][0].startswith(
        "생성 입력에서 제외한 표면 — 2개"
    )


def test_surface_check_without_material_still_uses_material_leak_terms() -> None:
    """반박 검토 A2-F4: 재료 칸을 보지 않는 점검(material=False — 공유 대기에서 템플릿이 시험하지 못하는 재료)도 표면 판정은 실제 생성
    입력과 같게 재료 금지어까지 본다 — 생성 입력(incident_block)은 그 항목을 빼는데 표시가 덜 세지 않게."""
    from task_spec.spec.incidents import surface_dropped

    co = _inc(
        incident_id="co:sw.backend:bbbbbbbbbbbb",
        hidden_terms=[],
        surface=["재고 수량 → 포인트 잔액", f"차감 → {SEED.leak_terms[0]} 차감"],
    )
    assert surface_dropped(co) == [f"차감 → {SEED.leak_terms[0]} 차감"]
    flags = content_flags(co, material=False)
    assert any("생성 입력에서 제외한 표면" in f for f in flags), flags


def test_task_side_flags_leave_out_build_owned_and_screen_only_checks() -> None:
    """브랜치 리뷰 2·3: 공통 과제(빌드 승인)에 싣는 칸 점검에서 빌드가 따로 내는 함정 관문 생략과 ⑥ 에서만 고칠 수 있는 표면 표시는 뺀다."""
    from task_spec.spec.material_rules import SURFACE_NOTE, task_side_flags

    flags = [
        FLAG_MATERIAL_CHECK + TRAPLESS_NOTE,
        FLAG_INCIDENT_CHECK + SURFACE_NOTE + " — 1개. …",
        FLAG_MATERIAL_CHECK + "단서어(trigger_terms) 1개 — …",
        "다른 표시",
    ]
    assert task_side_flags(flags) == [
        FLAG_MATERIAL_CHECK + "단서어(trigger_terms) 1개 — …",
        "다른 표시",
    ]


def test_visible_leaks_match_english_terms_as_words() -> None:
    """브랜치 리뷰 7: 짧은 영문 금지어가 다른 낱말 속에 든 것('db' ↔ 'RDBMS')을 새는 말로 보지 않는다 — 표면 대조와 같은 기준."""
    from task_spec.spec.material_rules import visible_leaks

    seed = _seed(leak_terms=["db", "갱신 손실"], business_need="RDBMS 의 재고 차감 기능을 만든다")
    assert visible_leaks(seed) == []
    assert visible_leaks(
        seed.model_copy(update={"business_need": "재고 db 차감 — 갱신손실 없이"})
    ) == [
        "db",
        "갱신 손실",
    ]


def test_leak_free_kinds_drops_named_kinds_and_trims_descriptions() -> None:
    """README '자료 종류 이름' 규칙을 맞춤에서 코드로 (#351 순서 3): 이름(괄호 앞 — 생성기가 자료 제목으로 씀)에 금지어가 있으면 자료를
    빼고, 괄호 설명에만 있으면 설명을 지운다. 지운 이름이 이미 있으면 한 번만. 이름이 비면 뺀다. 영문은 낱말 경계 ('db' 는 'RDBMS' 에
    걸리지 않음). 뺀·지운 자료는 원래 글과 걸린 낱말로 돌려준다."""
    from task_spec.spec.material_rules import KindFix, leak_free_kinds

    fix = leak_free_kinds(
        [
            "주문 로그 발췌 (요청 id·시각)",
            "재시도 정책 문서",
            "화면 상태 로그 (낡은 응답으로 덮임)",
            "화면 상태 로그",
            "（낡은 응답） 기록",
            "RDBMS 설정",
        ],
        ["재시도", "낡은 응답", "db", ""],
    )
    assert fix == KindFix(
        kept=["주문 로그 발췌 (요청 id·시각)", "화면 상태 로그", "RDBMS 설정"],
        dropped=[("재시도 정책 문서", ["재시도"]), ("（낡은 응답） 기록", ["낡은 응답"])],
        trimmed=[("화면 상태 로그 (낡은 응답으로 덮임)", ["낡은 응답"])],
    )
    assert leak_free_kinds(["주문 로그"], []) == KindFix(["주문 로그"], [], [])


def test_name_check_is_wider_than_the_spec_title_checks() -> None:
    """반박 검토 1·7: 남은 이름은 명세의 제목 검사에 걸리지 않아야 한다 — 한글 띄어쓰기 변형, 풀이 괄호 꼴, 2단계 원인 개념의 '먼저 말할
    개념' 대조(띄어쓰기·대소문자를 뺀 부분 문자열 — 영문 경계 없음)까지 본다. 글자·숫자가 없는 낱말(빈칸·구두점)은 보지 않는다."""
    from task_spec.spec.feature import kind_name, title_allowed_text
    from task_spec.spec.material_rules import term_hits

    assert term_hits("커넥션풀 대기 로그", ["커넥션 풀"]) == ["커넥션 풀"]
    assert term_hits("캐시 스탬피드 경보", ["캐시 스탬피드(cache stampede)"]) == ["캐시 스탬피드"]
    assert term_hits("Block storage 지표", ["lock"]) == []  # 금지어는 영문 낱말 경계
    assert term_hits("Block storage 지표", ["lock"], loose=["lock"]) == ["lock"]
    assert term_hits("RaceCondition 감지 로그", [], loose=["race condition"]) == ["race condition"]
    assert term_hits("요청구별 불가 기록", [], loose=["요청 구별 불가"]) == ["요청 구별 불가"]
    assert term_hits("주문 로그 (요청 id · 시각)", [" ", "·", "가"]) == []
    # 한 글자 낱말도 명세 금지어 대조(_term_rx — 한글 부분 문자열)처럼 본다 (반박 검토 2차 L1). 구분 기호로 이은 꼴도 (_phrase)
    assert term_hits("연락처 동기화 설정", ["락"]) == ["락"]
    assert term_hits("쓰기_지연 경보", ["쓰기 지연"]) == ["쓰기 지연"]
    # 경계 없는 대조는 나누지 않은 원래 개념만 — 풀이 괄호 조각 'ACK' 가 'rollback' 에 걸리지 않는다 (반박 검토 3차 1)
    assert term_hits("DB rollback 로그", [], loose=["ACK(확인 응답)"]) == []
    assert term_hits("ACK 지연 로그", [], loose=["ACK(확인 응답)"]) == ["ACK"]
    assert kind_name("평시 대시보드（지표）") == "평시 대시보드"
    assert "평시 대시보드" in title_allowed_text(_seed(discoverable_by=["평시 대시보드 (요청 수)"]))


def test_names_only_terms_never_trim_descriptions() -> None:
    """반박 검토 3차 3: 2단계 원 사례 원인 용어는 이름만 본다 — 명세는 2단계 본문에서 그 말을 보지 않아 설명을 지울 까닭이 없다."""
    from task_spec.spec.material_rules import KindFix, leak_free_kinds

    kinds = ["DB 연결 상태 로그 (사용 중·유휴·대기 수, 행 잠금 대기)", "행 잠금 감지 로그"]
    assert leak_free_kinds(kinds, [], names_only=["행 잠금"]) == KindFix(
        kept=[kinds[0]], dropped=[(kinds[1], ["행 잠금"])], trimmed=[]
    )


def test_protected_kinds_are_kept_and_flagged() -> None:
    """정보를 잃는 경우(부르는 쪽이 protect 로 정함 — 운영 조건 단서·핵심 증거)는 빼거나 지우지 않고 그대로 둔 채 flagged 에 남긴다.
    protect 는 순번·자료·지울 글(뺄 때는 자료 전체, 설명을 지울 때는 괄호부터)을 받는다."""
    from task_spec.spec.material_rules import KindFix, leak_free_kinds

    seen: list[tuple[int, str, str]] = []

    def keep_first(i: int, kind: str, removed: str) -> bool:
        seen.append((i, kind, removed))
        return i == 0

    kinds = ["재시도 로그", "주문 로그 (재시도 횟수)", "재시도 정책"]
    assert leak_free_kinds(kinds, ["재시도"], protect=keep_first) == KindFix(
        kept=["재시도 로그", "주문 로그"],
        dropped=[("재시도 정책", ["재시도"])],
        trimmed=[("주문 로그 (재시도 횟수)", ["재시도"])],
        flagged=[("재시도 로그", ["재시도"])],
    )
    assert seen == [
        (0, "재시도 로그", "재시도 로그"),
        (1, "주문 로그 (재시도 횟수)", "(재시도 횟수)"),
        (2, "재시도 정책", "재시도 정책"),
    ]
