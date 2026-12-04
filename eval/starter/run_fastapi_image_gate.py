"""FastAPI 템플릿 채점용 이미지 전체 흐름 (#374 2단계) — 손 구현으로 실제 이미지(starter/images.py — builder 와 같은 코드)를 만들어
응시용 오프라인 기존 테스트 · 채점용 grade(제출물마다) · 응시용 레이어 금지 경로를 확인한다. LLM 호출 없음.

재료 (TaskMaterial — 빌드 결과 자리를 손 구현이 채운다):
- 시작 코드: 손 예시 `_shared/` (템플릿 잠금 파일은 빼고 — 템플릿 것을 쓴다, 1단계 관문과 같다). 시드는 손 예시 seed.sql 그대로.
- 숨은 케이스·공개 테스트: `hidden-tests/template/` (1단계 관문과 같은 것) + 코드가 렌더한 계약 도우미를 쓰는 확인 케이스 하나씩
  (hc4·pt3 — 도우미가 실제 채점 컨테이너에서 import·호출되는지. 모든 대상이 통과해야 한다).
- 계약·숨은 계획: 손 예시 과제(가상 배송 감사)를 적은 가상 계약 (이 파일) — 도우미·README·조절값 파일·채점 설정을 코드가 렌더한다.
  조절값은 손 예시 설정 그대로(풀 8·대기 5초·스레드 32)라 하네스가 운영 조건을 환경 변수로 넣는 길까지 돈다.
- 제출물: naive · naive-late · accepted (이미지에는 넣지 않는다 — 검증 때 시작 코드 위에 얹는다).

추가 — 시드 SQL: 계약 시드로 렌더한 db/seed.sql 과 손 예시 스키마(id 를 identity 로)를 템플릿 층 이미지(`--network none`)에서 앱 시작(init_db)으로
적용해 행 수·처음 값·다음 id 를 본다.

사용 (umask 022 — 600 파일이 이미지에 들어가면 컨테이너 사용자가 못 읽는다):
  (umask 022; uv run python eval/starter/run_fastapi_image_gate.py --out /ssd/make_task/data/eval/fastapi-gate/<태그>)
출력: <out>/summary.json · samples/(grade 결과·로그) · images.tar · build-context/ (git 밖). podman 은 시스템 저장소에 이 작업 이름
(localhost/task-template/…·localhost/task-grader-base/…·localhost/task/fastapi-gate-…)으로만.
"""

from __future__ import annotations

import argparse
import json
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any

from task_spec.schemas import GeneratedFile, HiddenPlan, TaskContract, TaskItem
from task_spec.starter.hidden_helpers import render_contract_case
from task_spec.starter.images import (
    TaskMaterial,
    build_layers,
    build_task_images,
    save_archive,
    scan_candidates,
    verify_task_images,
)
from task_spec.starter.layers import Podman
from task_spec.starter.render import render_params, render_readme
from task_spec.starter.seed_sql import render_seed_sql, schema_problems
from task_spec.starter.static_check import Overlay
from task_spec.starter.templates import Template, glob_match, load_template

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = "backend/python-fastapi-sqlalchemy"
HAND = ROOT / "incidents/public_v1/references/sw.backend/python-fastapi-sqlalchemy"
SKIP = {"__pycache__", ".pytest_cache"}
TARGETS = ("naive", "naive-late", "accepted")
# 기대 판정 — 손 구현 README '기대 판정' (1단계 관문과 같은 표). 케이스 id → 손 예시 열: hc1 t2 · hc2 t2-commit · hc3 t1 · hc4 도우미 확인
EXPECTED_FAIL = {
    "starter-only": None,  # 시작 코드만 — 판정 표 밖 (기록 기능이 없다)
    "naive": {"hc1", "hc2", "hc3"},
    "naive-late": {"hc2", "hc3"},
    "accepted": set(),
}


def _f(name: str, typ: str, required: bool = True) -> dict[str, Any]:
    return {"name": name, "type": typ, "required": required, "refs": ["r1"]}


STATUS = "enum(CREATED|READY|SHIPPED|DELIVERED|CANCELED)"
CONTRACT: dict[str, Any] = {
    "interface_kind": "http",
    "endpoints": [
        {
            "endpoint_id": "e1",
            "method": "PATCH",
            "path": "/deliveries/{id}/status",
            "summary": "배송 상태 변경 (기존 API — 감사 기록을 더한다)",
            "headers": [{"name": "X-Actor", "type": "string", "refs": ["r1"]}],
            "request": [_f("status", STATUS)],
            "responses": [
                {
                    "status": 200,
                    "description": "변경됨",
                    "body": [_f("id", "integer"), _f("trackingNo", "string"), _f("status", STATUS)],
                },
                {"status": 404, "description": "없는 배송 건 (code DELIVERY_NOT_FOUND)"},
                {"status": 409, "description": "허용되지 않는 상태 변경 (code INVALID_TRANSITION)"},
            ],
            "refs": ["r1"],
            "existing": True,
        },
        {
            "endpoint_id": "e2",
            "method": "GET",
            "path": "/deliveries/{id}/audits",
            "summary": "배송 건 하나의 상태 변경 감사 기록 최신순",
            "responses": [{"status": 200, "description": "감사 기록 목록", "returns": "m2[]"}],
            "refs": ["r2"],
        },
    ],
    "entities": [
        {
            "entity_id": "m1",
            "name": "Delivery",
            "fields": [
                _f("id", "integer"),
                _f("trackingNo", "string"),
                _f("status", STATUS),
                _f("updatedAt", "datetime"),
            ],
            "existing": True,
            "state": {
                "field": "status",
                "values": ["CREATED", "READY", "SHIPPED", "DELIVERED", "CANCELED"],
                "transitions": [
                    "CREATED->READY",
                    "READY->SHIPPED",
                    "SHIPPED->DELIVERED",
                    "CREATED->CANCELED",
                    "READY->CANCELED",
                ],
                "rejected_status": 409,
            },
        },
        {
            "entity_id": "m2",
            "name": "DeliveryStatusAudit",
            "fields": [
                _f("id", "integer"),
                _f("deliveryId", "integer"),
                _f("actor", "string"),
                _f("fromStatus", STATUS, required=False),
                _f("toStatus", STATUS),
                _f("result", "enum(SUCCESS|FAILURE)"),
                _f("createdAt", "datetime"),
            ],
        },
    ],
    "seed": [
        {
            "entity_id": "m1",
            "rows": 500,
            "groups": [{"first": 1, "last": 500, "values": {"status": "READY"}}],
        },
        {"entity_id": "m2", "rows": 0},
    ],
    "public_tests": [
        {
            "test_id": "pt1",
            "ac_id": "p1",
            "checks": "변경 성공·규칙 위반 모두 감사 기록 1건, 조회는 최신순",
        },
        {"test_id": "pt2", "ac_id": "p2", "checks": "기존 상태 변경 API 의 응답 형식 유지"},
        {
            "test_id": "pt3",
            "ac_id": "p1",
            "checks": "공개 도우미로 바꾼 1건이 SUCCESS 로 기록된다",
            "rows": [{"entity_id": "m1", "values": {"status": "READY"}}],
        },
    ],
    "covers": {"r1": ["e1", "m1", "m2"], "r2": ["e2", "m2"]},
}


def _case(case_id: str, reason: str, rows: int, burst: bool = False) -> dict[str, Any]:
    return {
        "case_id": case_id,
        "ac_id": "h1",
        "trap_id": "t1",
        "scenario": "가상 배송 감사 손 예시의 숨은 케이스",
        "expect": "손 예시 판정 그대로",
        "intended_reason": reason,
        "data": [{"entity_id": "m1", "rows": rows, "initial": {"status": "READY"}, "burst": burst}],
    }


PLAN: dict[str, Any] = {
    # 손 예시 설정(app/config.py) 그대로 — 하네스가 DB_POOL_SIZE·DB_MAX_OVERFLOW=0·DB_POOL_TIMEOUT_S·REQUEST_THREADS 로 넣는다
    "harness": {
        "pool_size": 8,
        "connection_timeout_ms": 5000,
        "server_threads": 32,
        "concurrency": 32,
        "bursts": 3,
        "query_delay_ms": 20,
    },
    # hc4 를 먼저 — 큰 id(500)를 받는다. 손 예시 케이스는 id 를 상수로 쓴다(221·241·301~399, 공개 101~·201~)
    "cases": [
        _case("hc4", "record_missing", 1),
        _case("hc1", "record_mismatch", 10),
        _case("hc2", "rollback_left_success", 10),
        _case("hc3", "pool_acquire_timeout", 96, burst=True),
    ],
}

# 도우미 확인 케이스 — 렌더된 contract.py 를 실제 채점 컨테이너에서 import·호출 (모든 대상이 통과)
HC4 = '''"""hc4 계약 도우미 확인 — 렌더된 cases/contract.py 의 상수·계약 API·본문 읽기·헤더 묶음이 채점 컨테이너에서 동작한다"""

from __future__ import annotations

from cases.contract import (
    HC4_FIRST,
    HC4_ROWS,
    NEXT_BAD_DELIVERY_READY,
    NEXT_OK_DELIVERY_READY,
    TABLE_DELIVERY,
    get_deliveries_id_audits,
    get_deliveries_id_audits_body,
    ok_headers,
    patch_deliveries_id_status,
    patch_deliveries_id_status_body,
)
from harness.grader import await_until, reason


def test_hc4_helper_round_trip() -> None:
    assert HC4_ROWS == 1 and TABLE_DELIVERY == "delivery"
    assert NEXT_BAD_DELIVERY_READY != NEXT_OK_DELIVERY_READY
    r = patch_deliveries_id_status(HC4_FIRST, ok_headers(), {"status": NEXT_OK_DELIVERY_READY})
    assert r.status_code == 200, r.text
    assert patch_deliveries_id_status_body(r)["status"] == NEXT_OK_DELIVERY_READY
    rows = await_until(
        lambda: get_deliveries_id_audits_body(get_deliveries_id_audits(HC4_FIRST)),
        lambda rs: len(rs) >= 1,
    )
    assert len(rows) == 1, reason("record_missing", f"감사 기록 {rows}")
    assert rows[0]["result"] == "SUCCESS", f"감사 결과 {rows}"
'''
PT3 = '''"""pt3 공개 도우미 확인 — 렌더된 public_tests/contract.py 의 공개 몫 행·계약 API·본문 읽기가 채점 컨테이너에서 동작한다"""

from __future__ import annotations

from public_tests.contract import (
    NEXT_OK_DELIVERY_READY,
    PUBLIC_DELIVERY_READY,
    SEED_DELIVERY_ALL,
    get_deliveries_id_audits,
    get_deliveries_id_audits_body,
    ok_headers,
    patch_deliveries_id_status,
)
from harness.grader import await_until


def test_pt3_helper_round_trip() -> None:
    assert SEED_DELIVERY_ALL == 500
    delivery_id = PUBLIC_DELIVERY_READY[0]
    r = patch_deliveries_id_status(delivery_id, ok_headers(), {"status": NEXT_OK_DELIVERY_READY})
    assert r.status_code == 200, r.text
    rows = await_until(
        lambda: get_deliveries_id_audits_body(get_deliveries_id_audits(delivery_id)),
        lambda rs: len(rs) >= 1,
    )
    assert [a["result"] for a in rows] == ["SUCCESS"]
'''


def _task() -> TaskItem:
    return TaskItem.model_validate(
        {
            "task_id": "fastapi-gate-delivery-audit",
            "track": "common",
            "task_kind": "feature",
            "target_competencies": [{"competency_id": "comp:gate", "label": "트랜잭션 경계"}],
            "tech_env": {"languages": ["Python"], "basis": "공고 언어"},
            "difficulty_target": "high",
            "time_limit_min": 60,
            "title": "가상 배송 상태 변경 감사 기록",
            "scenario": "가상의 물류 회사가 기존 배송 상태 변경 API(`PATCH /deliveries/{id}/status`)에 감사 기록을 더하려 한다.",
            "requirements": [
                {"req_id": "r1", "text": "상태 변경 요청마다 감사 기록을 남긴다 (성공·실패 모두)"},
                {"req_id": "r2", "text": "배송 건 하나의 감사 기록을 최신순으로 조회한다"},
            ],
            "acceptance_public": [
                {"ac_id": "p1", "text": "변경 1건이면 감사 기록 1건"},
                {"ac_id": "p2", "text": "기존 API 의 응답 형식이 그대로다"},
            ],
            "deliverables": ["핵심 구현", "테스트", "설계 메모"],
            "traps": [
                {
                    "trap_id": "t1",
                    "description": "요청 하나가 연결을 둘 쥐지 않는다",
                    "why_ai_fails": "기록을 별도 세션으로 즉시 쓴다",
                }
            ],
            "acceptance_hidden": [
                {"ac_id": "h1", "trap_id": "t1", "text": "동시 요청에서 모두 정상 응답"}
            ],
        }
    )


def _files(root: Path, prefix: str = "") -> list[GeneratedFile]:
    return [
        GeneratedFile(path=prefix + p.relative_to(root).as_posix(), content=p.read_text("utf-8"))
        for p in sorted(root.rglob("*"))
        if p.is_file() and not (set(p.relative_to(root).parts) & SKIP)
    ]


def _unlocked(files: list[GeneratedFile], t: Template) -> tuple[GeneratedFile, ...]:
    return tuple(f for f in files if not glob_match(f.path, list(t.manifest.locked)))


def material(t: Template) -> TaskMaterial:
    m = t.manifest
    contract = TaskContract.model_validate(CONTRACT)
    plan = HiddenPlan.model_validate(PLAN)
    hl = m.hidden_layout
    assert hl is not None and m.hidden_helper is not None and m.public_helper is not None
    hidden_helper = render_contract_case(contract, plan, m)
    public_helper = render_contract_case(contract, plan, m, audience="public")
    assert hidden_helper is not None and public_helper is not None
    hidden = Overlay(
        kind="hidden",
        files=(
            *_files(HAND / "hidden-tests/template/cases", f"{hl.cases}/"),
            GeneratedFile(path=f"{hl.cases}/test_hc4_helper.py", content=HC4),
            hidden_helper,
            render_params(plan, m),
        ),
    )
    public = Overlay(
        kind="public_test",
        files=(
            *_files(HAND / "hidden-tests/template/public_tests", "public_tests/"),
            GeneratedFile(path="public_tests/test_pt3_helper.py", content=PT3),
            public_helper,
        ),
    )
    task = _task()
    return TaskMaterial(
        source="hand:delivery-audit-fastapi",
        task=task,
        contract=contract,
        plan=plan,
        common_id="fastapi-gate",
        revision=1,
        ontology_version="unknown",
        readme=render_readme(task, contract, t).content,
        starter=Overlay(kind="starter", files=_unlocked(_files(HAND / "_shared"), t)),
        hidden=hidden,
        public=public,
        refs={
            n: Overlay(
                kind="ref_accepted" if n == "accepted" else "ref_naive",
                files=_unlocked(_files(HAND / n), t),
                label=n,
            )
            for n in TARGETS
        },
    )


SEED_CHECK = '''"""시드 확인 — 계약 시드로 렌더한 db/seed.sql 이 앱 시작(init_db)에서 적용되고 identity 가 시드 끝 다음부터"""

from __future__ import annotations

from sqlalchemy import text


def test_seed_rows_and_next_id(client) -> None:
    from app.db import SessionLocal

    with SessionLocal.begin() as db:
        assert db.execute(text("SELECT count(*) FROM delivery")).scalar_one() == 500
        assert db.execute(text("SELECT count(DISTINCT status) FROM delivery")).scalar_one() == 1
        assert db.execute(text("SELECT status FROM delivery WHERE id = 500")).scalar_one() == "READY"
        assert db.execute(text("SELECT count(*) FROM delivery_status_audit")).scalar_one() == 0
        new_id = db.execute(
            text("INSERT INTO delivery (tracking_no, status, updated_at) VALUES ('x', 'READY', now()) RETURNING id")
        ).scalar_one()
    assert new_id == 501
'''


def seed_check(t: Template, pm: Podman, template_image: str, work: Path) -> dict[str, Any]:
    """렌더한 시드 SQL 을 템플릿 층 이미지에서 실제로 적용해 본다 — 스키마는 손 예시 것에서 배송 id 를 identity 로."""
    contract = TaskContract.model_validate(CONTRACT)
    schema = (HAND / "accepted/db/schema.sql").read_text("utf-8")
    schema = schema.replace(
        "id          BIGINT       PRIMARY KEY,",
        "id          BIGINT       GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,",
        1,
    )
    seed = render_seed_sql(contract, t.manifest, schema)
    assert seed is not None
    problems = schema_problems(schema, contract, t.manifest)
    proj = work / "seed-check"
    if proj.exists():
        shutil.rmtree(proj)
    shutil.copytree(t.project, proj)
    (proj / "db/schema.sql").write_text(schema, "utf-8")
    (proj / seed.path).write_text(seed.content, "utf-8")
    (proj / "tests/test_seed_check.py").write_text(SEED_CHECK, "utf-8")
    t0 = time.monotonic()
    res = pm.run(
        "--rm",
        "--network",
        "none",
        "-v",
        f"{proj}:{t.manifest.workspace}:Z",
        template_image,
        "python",
        "-m",
        "pytest",
        "-q",
        "-p",
        "no:cacheprovider",
        timeout=900,
    )
    (work / "seed-check.log").write_text(res.stdout[-20000:] + res.stderr[-20000:], "utf-8")
    return {
        "schema_problems": problems,
        "seed_head": seed.content.splitlines()[:3],
        "seed_tail": seed.content.splitlines()[-2:],
        "exit": res.returncode,
        "seconds": round(time.monotonic() - t0, 1),
        "tail": (res.stdout + res.stderr).strip().splitlines()[-3:],
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument(
        "--keep-images",
        action="store_true",
        help="과제 이미지(localhost/task/fastapi-gate-…)를 남긴다",
    )
    a = ap.parse_args()
    out = Path(a.out).resolve()
    ctx = out / "build-context"
    ctx.mkdir(parents=True, exist_ok=True)
    log = ctx / "build.log"
    tmp = Path(tempfile.mkdtemp(prefix="fastapi-gate-", dir=out))
    pm = Podman(tmp)
    t = load_template(TEMPLATE)
    item = material(t)
    summary: dict[str, Any] = {"template": t.manifest.ref, "timings": {}}

    def say(msg: str) -> None:
        print(msg, flush=True)

    t0 = time.monotonic()
    layers = build_layers(t, ctx, pm, log, say)
    summary["timings"]["layers_s"] = round(time.monotonic() - t0, 1)
    t1 = time.monotonic()
    x = build_task_images(t, item, layers, ctx, pm, log)
    summary["timings"]["task_images_s"] = round(time.monotonic() - t1, 1)
    summary["images"] = {"candidate": x.candidate, "grader": x.grader, "template": layers.template}
    summary["config"] = x.config
    t2 = time.monotonic()
    verify_task_images(x, ctx, out / "samples", pm, say)
    summary["timings"]["verify_s"] = round(time.monotonic() - t2, 1)
    summary["offline_test"] = x.offline_test
    grades: dict[str, Any] = {}
    mismatches = 0
    for name, g in x.grades.items():
        result = g["result"] or {}
        cases = {c["id"]: c for c in result.get("cases") or []}
        failed = {k for k, c in cases.items() if not c.get("passed")}
        want = EXPECTED_FAIL.get(name)
        hidden_failed = {k for k in failed if k.startswith("hc")}
        other_failed = sorted(failed - hidden_failed)
        existing = (result.get("summary") or {}).get("existing_failed") or []
        selftest = (result.get("summary") or {}).get("selftest_failed") or []
        bad = want is not None and (
            hidden_failed != want or bool(other_failed) or bool(existing) or bool(selftest)
        )
        mismatches += bad
        grades[name] = {
            "seconds": g["seconds"],
            "setup": result.get("setup"),
            "summary": result.get("summary"),
            "cases": {
                k: {"passed": c.get("passed"), "reason": c.get("reason")}
                for k, c in sorted(cases.items())
            },
            "expected_fail": sorted(want) if want is not None else None,
            "mismatch": bad,
        }
        shown = " ".join(
            f"{k}={'P' if c.get('passed') else 'F'}"
            + (f"({c.get('reason')})" if c.get("reason") else "")
            for k, c in sorted(cases.items())
        )
        say(
            f"   {name:12s} {g['seconds']:6.1f}s setup={result.get('setup')} {shown} "
            f"existing_failed={existing} selftest_failed={selftest}" + ("  ≠ 기대" if bad else "")
        )
    summary["grades"] = grades
    t3 = time.monotonic()
    archive = out / "images.tar"
    save_archive([x], archive, pm, log)
    leaks = scan_candidates(archive, {x.candidate: t})
    summary["timings"]["archive_scan_s"] = round(time.monotonic() - t3, 1)
    summary["candidate_forbidden_paths"] = leaks
    say(f"응시용 레이어 금지 경로: {leaks}")
    t4 = time.monotonic()
    summary["seed_check"] = seed_check(t, pm, layers.template, out)
    summary["timings"]["seed_check_s"] = round(time.monotonic() - t4, 1)
    say(f"시드 확인: {summary['seed_check']}")
    summary["mismatches"] = mismatches
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), "utf-8")
    archive.unlink(missing_ok=True)  # 묶음은 검사에만 — 1GB 안팎
    if not a.keep_images:
        pm("rmi", "-f", x.candidate, x.grader, log=log)
    shutil.rmtree(tmp, ignore_errors=True)
    ok = (
        mismatches == 0
        and x.offline_test == "pass"
        and not any(leaks.values())
        and summary["seed_check"]["exit"] == 0
        and not summary["seed_check"]["schema_problems"]
    )
    say(
        f"기대와 다른 제출물 {mismatches} · 응시용 오프라인 {x.offline_test} · 결과 {'통과' if ok else '실패'} → {out}"
    )
    raise SystemExit(0 if ok else 1)


if __name__ == "__main__":
    main()
