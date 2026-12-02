"""알파 재료 (eval/starter/materials) — 명세의 재료를 말없이 바꾸지 않고, 인터뷰가 만든 회사 재료 파일을 검사해 넣는다.

LLM·DB 없음. 회사 재료는 레포 공개 재료(sw.backend 기본 사례)를 co: id 로 복사한 가상 재료다.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from eval.starter.materials import load_material, resolve_material
from task_spec.schemas import KnownIncidentCase, PublicIncident
from task_spec.spec.incidents import (
    feature_incident,
    load_incidents,
    pin_feature_incident,
    with_incident,
)

REPO = Path(__file__).resolve().parents[2]
PUBLIC = load_incidents(REPO / "incidents" / "public_v1")
BASE = PUBLIC["sw.backend"]
SUB = BASE.sub
CO_ID = f"co:{SUB}:0123456789ab"  # spec/company_incidents.new_incident_id 꼴 (co:<직군>:<12자>)
ANSWER = "가상 기준 답안 — 요청 식별자로 중복을 막는다"


def company(**update: Any) -> PublicIncident:
    assert BASE.feature is not None
    return BASE.model_copy(update={"incident_id": CO_ID, **update})


def write(path: Path, data: object) -> Path:
    path.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
    return path


def report(tmp_path: Path) -> Path:
    """재료 평가 리포트 꼴 (eval/interview_task/run_eval.py --save) — 재료를 만든 표본만 incident 가 있다."""
    return write(
        tmp_path / "report.json",
        {
            "split": "dev",
            "seeds": [
                {"id": "seed-dev-01", "valid": False, "failure": "가상 실패"},
                {"id": "seed-dev-02", "valid": True, "incident": company().model_dump(mode="json")},
            ],
            "answers": [],
        },
    )


# ── 명세의 재료 찾기 ─────────────────────────────────────────────


def test_named_material_is_used_as_is() -> None:
    alt = PUBLIC.alternates[SUB][0]
    assert alt.incident_id != BASE.incident_id
    assert resolve_material(PUBLIC, alt.incident_id, SUB, "posting#001") is alt
    catalog = with_incident(PUBLIC, company())
    found = resolve_material(catalog, CO_ID, SUB, "posting#001")
    assert found is not None and found.incident_id == CO_ID


@pytest.mark.parametrize("by_posting", [True, False])
def test_missing_material_stops_instead_of_swapping(by_posting: bool) -> None:
    # 예전 알파: 공개 목록에 없는 회사 재료를 명세가 적으면 직군의 다른 공개 재료로 말없이 바꿔 빌드했다
    with pytest.raises(SystemExit, match="다른 재료로 바꿔 만들지 않는다") as stop:
        resolve_material(PUBLIC, CO_ID, SUB, "posting#001", by_posting=by_posting)
    assert CO_ID in str(stop.value) and "--incident-file" in str(stop.value)


@pytest.mark.parametrize("sid", [None, ""])
def test_no_material_id_keeps_the_old_fallback(sid: str | None) -> None:
    sub, posting = "sw.frontend", "kakaobank_2026#005"
    assert resolve_material(PUBLIC, sid, sub, posting) == feature_incident(PUBLIC, sub, posting)
    assert resolve_material(PUBLIC, sid, sub, posting, by_posting=False) == PUBLIC[sub]


# ── --incident-file ──────────────────────────────────────────────


def test_loads_a_plain_public_incident_json(tmp_path: Path) -> None:
    f = tmp_path / "material.json"
    f.write_text(company().model_dump_json(), "utf-8")
    inc, ref = load_material(str(f), SUB, allow_file=True)
    assert inc.incident_id == CO_ID and inc.feature == BASE.feature
    assert ref == {
        "path": str(f.resolve()),  # 레포 밖 파일은 절대 경로
        "kind": "file",  # --allow-incident-file 로 받은 재료 파일 하나 (반박 검토 A2-F9)
        "id": None,
        "incident_id": CO_ID,
        "sha256": hashlib.sha256(f.read_bytes()).hexdigest(),
    }
    _, inside = load_material(str(f), SUB, root=tmp_path, allow_file=True)
    assert inside["path"] == "material.json"  # 루트 안이면 상대 경로


def test_loads_a_report_sample_by_id(tmp_path: Path) -> None:
    f = report(tmp_path)
    inc, ref = load_material(f"{f}#seed-dev-02", SUB)
    assert inc.incident_id == CO_ID and inc.feature == BASE.feature
    assert ref["id"] == "seed-dev-02" and ref["incident_id"] == CO_ID and ref["kind"] == "report"
    assert ref["sha256"] == hashlib.sha256(f.read_bytes()).hexdigest()


def test_report_needs_an_existing_sample_with_a_material(tmp_path: Path) -> None:
    f = report(tmp_path)
    with pytest.raises(SystemExit, match="#ID"):
        load_material(str(f), SUB)
    with pytest.raises(SystemExit, match="seed-dev-09 가 없음"):
        load_material(f"{f}#seed-dev-09", SUB)
    with pytest.raises(SystemExit, match=r"재료\(incident\)가 없음"):
        load_material(f"{f}#seed-dev-01", SUB)


def test_sub_mismatch_stops(tmp_path: Path) -> None:
    f = write(tmp_path / "material.json", company().model_dump(mode="json"))
    with pytest.raises(SystemExit, match="직군"):
        load_material(str(f), "sw.frontend", allow_file=True)


def test_refuses_public_featureless_and_invalid_materials(tmp_path: Path) -> None:
    pub = write(tmp_path / "pub.json", BASE.model_dump(mode="json"))
    with pytest.raises(SystemExit, match="--incident"):
        load_material(str(pub), SUB, allow_file=True)
    bare = write(tmp_path / "bare.json", company(feature=None).model_dump(mode="json"))
    with pytest.raises(SystemExit, match="feature"):
        load_material(str(bare), SUB, allow_file=True)
    broken = write(tmp_path / "broken.json", {"incident_id": CO_ID})
    with pytest.raises(SystemExit, match="PublicIncident"):
        load_material(str(broken), SUB, allow_file=True)
    one = write(tmp_path / "one.json", company().model_dump(mode="json"))
    with pytest.raises(SystemExit, match="#ID"):
        load_material(f"{one}#seed-dev-02", SUB)


def test_known_answers_are_dropped(tmp_path: Path) -> None:
    case = KnownIncidentCase(
        case_id="00000000-0000-4000-8000-000000000001",
        interview_text="가상 인터뷰 대화",
        answer_text=ANSWER,
        is_trap=False,
    )
    f = tmp_path / "material.json"
    f.write_text(company(known_incident_cases=[case]).model_dump_json(), "utf-8")
    assert ANSWER in f.read_text("utf-8")
    inc, _ = load_material(str(f), SUB, allow_file=True)
    assert inc.known_incident_cases == []
    assert ANSWER not in inc.model_dump_json()


def test_pinned_material_is_what_the_spec_builder_picks(tmp_path: Path) -> None:
    # run_alpha 의 연결 — 카탈로그에 넣고 공고 직군에 고정하면 명세(build_common → feature_incident)가 그 재료로 만든다
    f = write(tmp_path / "material.json", company().model_dump(mode="json"))
    inc, _ = load_material(str(f), SUB, allow_file=True)
    catalog = pin_feature_incident(with_incident(PUBLIC, inc), SUB, inc.incident_id)
    for posting in ("autoever_1_both#001", "kakaobank_2026#005"):
        picked = feature_incident(catalog, SUB, posting)
        assert picked is not None and picked.incident_id == CO_ID
    found = resolve_material(catalog, CO_ID, SUB, "autoever_1_both#001")
    assert found is not None and found.incident_id == CO_ID


def test_material_with_contacts_is_refused(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """#351 반박 검토 14: 운영 등록 규칙과 같게 연락처·링크가 든 재료는 외부 LLM 으로 보내지 않는다."""
    import pytest

    from eval.starter.materials import load_material

    inc = company()
    leaky = inc.model_copy(update={"symptom": f"{inc.symptom} 문의: virtual-owner@example.com"})
    path = tmp_path / "m.json"
    path.write_text(leaky.model_dump_json(), "utf-8")
    with pytest.raises(SystemExit) as err:
        load_material(str(path), inc.sub, root=tmp_path, allow_file=True)
    assert "연락처" in str(err.value)


def test_plain_material_file_needs_the_explicit_option(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """#351 커밋 리뷰 4 (불변식 2): 기본은 평가 리포트 표본(가상 입력으로 만든 재료)만 — 재료 파일 하나는 글이 외부 LLM 으로 가는데
    연락처·링크 검사는 이름·회사를 보지 않는다. --allow-incident-file(allow_file) 로만 받고 경고를 낸다."""
    f = write(tmp_path / "material.json", company().model_dump(mode="json"))
    with pytest.raises(SystemExit, match="--allow-incident-file"):
        load_material(str(f), SUB)
    assert capsys.readouterr().err == ""
    inc, _ = load_material(str(f), SUB, allow_file=True)
    assert inc.incident_id == CO_ID
    assert "경고: 평가 리포트 밖 재료 파일" in capsys.readouterr().err
    # 평가 리포트 표본은 옵션 없이 받고 경고도 없다
    load_material(f"{report(tmp_path)}#seed-dev-02", SUB)
    assert capsys.readouterr().err == ""


def test_frame_is_read_from_a_generation_report_sample(tmp_path: Path) -> None:
    """#352 묶음 B: 인터뷰 과제 만들기 평가가 남긴 표본의 틀 — 운영 빌더처럼 틀 적용 재료와 틀로 빌드한다. 재료 파일 하나·틀 없는 표본은 None."""
    from eval.starter.materials import load_frame
    from task_spec.schemas import TrapFrame

    frame = TrapFrame.model_validate(
        {"kind": "design", "hidden_requirement": "가상 틀 숨은 요구", "reason": "lost_update"}
    )
    f = write(
        tmp_path / "materials.json",
        {
            "seeds": [
                {
                    "id": "gen-1",
                    "incident": company().model_dump(mode="json"),
                    "frame": frame.model_dump(mode="json"),
                },
                {"id": "gen-2", "incident": company().model_dump(mode="json"), "frame": None},
            ]
        },
    )
    assert load_frame(f"{f}#gen-1") == frame
    assert load_frame(f"{f}#gen-2") is None
    one = write(tmp_path / "one.json", company().model_dump(mode="json"))
    assert load_frame(str(one)) is None


def test_interface_is_read_from_a_generation_report_sample(tmp_path: Path) -> None:
    """결정 6: 인터뷰 과제 만들기 평가가 데이터 회사 재료에 만든 인터페이스 — 운영 빌더가 공통 과제 행의 것을 쓰듯 알파도 쓴다.
    재료 파일 하나·인터페이스 없는 표본은 None."""
    from eval.starter.materials import load_interface
    from tests.builder.test_interface_build import _stored

    iface = _stored("co:data.eng:aaaaaaaaaaaa")
    f = write(
        tmp_path / "materials.json",
        {
            "seeds": [
                {
                    "id": "gen-1",
                    "incident": company().model_dump(mode="json"),
                    "interface": iface.model_dump(mode="json"),
                },
                {"id": "gen-2", "incident": company().model_dump(mode="json"), "interface": None},
            ]
        },
    )
    assert load_interface(f"{f}#gen-1") == iface
    assert load_interface(f"{f}#gen-2") is None
    one = write(tmp_path / "one.json", company().model_dump(mode="json"))
    assert load_interface(str(one)) is None
