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
    incident_problems,
    material_problems,
    similarity_note,
    trapless,
)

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
        hidden_terms=["멱등(idempotent)", "마지막 요청의 응답만 반영", "idempot"],
        root_cause=f"{BASE.root_cause} idempotent 하지 않음",
    )
    text = " ".join(incident_problems(inc))
    assert "정답 조치 1개에 태그 없음" in text
    assert "' / ' 포함" in text
    assert "괄호 꼴" in text and "긴 구절" in text
    assert "잘린 영문 낱말" in text and "'idempot'" in text
    assert (
        "증상에 원인 용어" not in text
    )  # 괄호 꼴은 증상 대조에도 걸리지 않는다 (그래서 괄호 꼴을 따로 표시)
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
