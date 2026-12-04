"""Python HTTP 백엔드 템플릿(backend/python-fastapi-sqlalchemy v1, #374) — 레지스트리·매니페스트·하네스 문서의 정적 점검. 가상 데이터만.

일회용 PostgreSQL 을 띄우는 뼈대 테스트·하네스 자체 점검(hidden/selftest)은 PostgreSQL 16 실행 파일이 있어야 해 단위 테스트에서 돌리지 않는다
(검증기·이미지 단계 — 2026-12-04 python:3.11-slim-bookworm + PGDG postgresql-16 컨테이너에서 root·비root 모두 확인).
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from task_spec.starter.render import render_readme
from task_spec.starter.templates import (
    available,
    candidate_layer_rules,
    check_template,
    current_version,
    forbidden_in,
    is_java,
    is_python,
    load_template,
    slot_allows,
)
from tests.starter.test_render import _approved, _contract_with_list

FASTAPI = "backend/python-fastapi-sqlalchemy"


@pytest.fixture(scope="module")
def fa():  # type: ignore[no-untyped-def]
    return load_template(FASTAPI)


def _module_value(path: Path, name: str) -> object:
    """모듈의 최상위 대입 `name = <리터럴>` 값 (import 없이 — 하네스는 채점 이미지에서만 import 된다)."""
    for node in ast.parse(path.read_text("utf-8")).body:
        targets = (
            [node.target]
            if isinstance(node, ast.AnnAssign)
            else node.targets
            if isinstance(node, ast.Assign)
            else []
        )
        if any(isinstance(t, ast.Name) and t.id == name for t in targets):
            assert node.value is not None
            return ast.literal_eval(node.value)
    raise AssertionError(f"{path.name} 에 {name} 이 없음")


def test_registered_clean_and_python_http(fa) -> None:  # type: ignore[no-untyped-def]
    assert FASTAPI in available() and current_version(FASTAPI) == 1
    assert fa.manifest.ref == f"{FASTAPI}@v1"
    assert check_template(fa) == []
    assert (
        is_python(fa.manifest) and not is_java(fa.manifest) and fa.manifest.interfaces == ["http"]
    )
    assert {"pyproject.toml", "uv.lock", "app/db.py", "app/main.py", "tests/conftest.py"} <= set(
        fa.files("project")
    )
    assert {
        "grader.py",
        "grader_core.py",
        "grader_db.py",
        "grader_server.py",
        "grader-pytest.ini",
    } <= set(fa.files("hidden/harness"))
    # 하네스 파일 이름은 응시용 이미지 어디에도 있으면 안 된다 (이름으로 막는다) — 뼈대 파일과 겹치지 않아야 한다
    rules = candidate_layer_rules(fa)
    assert forbidden_in([f"/workspace/{f}" for f in fa.files("project")], rules) == []
    assert not slot_allows(fa.manifest, "starter", "app/db.py")
    assert not slot_allows(fa.manifest, "ref", "tests/conftest.py")
    assert slot_allows(fa.manifest, "starter", "app/routers/items.py")
    assert slot_allows(fa.manifest, "hidden", "grading/cases/test_hc1_peak.py")
    assert not slot_allows(fa.manifest, "starter", "grading/cases/test_hc1_peak.py")


def test_no_task_specific_code_and_no_operating_values(fa) -> None:  # type: ignore[no-untyped-def]
    """뼈대는 과제와 무관 — 손 예시(배송 감사)의 도메인 낱말이 남지 않고, 설정에는 라이브러리 기본값만 (운영 값은 채점 때 하네스가 넣는다)."""
    text = "\n".join(
        (fa.root / sub / f).read_text("utf-8")
        for sub in ("project", "hidden/harness", "hidden/selftest")
        for f in fa.files(sub)
        if f != "uv.lock"
    )
    for word in ("delivery", "Delivery", "hangyeol", "배송", "감사", "한결"):
        assert word not in text, word
    config = (fa.project / "app/config.py").read_text("utf-8")
    for line in ("db_pool_size: int = 5", "db_max_overflow: int = 10", "request_threads: int = 40"):
        assert line in config


def test_both_throwaway_postgres_copies_are_identical(fa) -> None:  # type: ignore[no-untyped-def]
    """지원자 pytest 와 채점 하네스가 같은 방식으로 DB 를 띄운다 (D4) — 같은 코드 두 벌."""
    project = (fa.project / "tests/local_postgres.py").read_bytes()
    assert project == (fa.root / "hidden/harness/grader_postgres.py").read_bytes()
    code = project.decode("utf-8")
    assert "/usr/lib/postgresql/16/bin" in code and '"PG_BIN"' in code and "geteuid" in code
    assert "listen_addresses" in code and '"fsync": "off"' in code


def test_operating_config_keys_match_harness(fa) -> None:  # type: ignore[no-untyped-def]
    operating = _module_value(fa.root / "hidden/harness/grader_core.py", "OPERATING")
    declared = {p.name: p.config_keys for p in fa.manifest.harness_params if p.config_keys}
    assert operating == {name: keys[0] for name, keys in declared.items()}
    assert all(len(keys) == 1 for keys in declared.values())
    fields = (fa.project / "app/config.py").read_text("utf-8")
    assert all(re.search(rf"^\s+{k}: ", fields, re.M) for k in operating.values())  # type: ignore[union-attr]


def test_params_read_by_harness_are_declared(fa) -> None:  # type: ignore[no-untyped-def]
    names = {p.name for p in fa.manifest.harness_params}
    used: set[str] = set()
    for f in fa.files("hidden/harness"):
        code = (fa.root / "hidden/harness" / f).read_text("utf-8")
        used |= set(re.findall(r'params\.(?:int|float|str|int_list|list|has)\("(\w+)"', code))
    assert used and used <= names


def test_reason_codes_are_the_java_ones(fa) -> None:  # type: ignore[no-untyped-def]
    """재료가 이 템플릿도 고를 수 있게 — 실패 사유 코드는 Java 템플릿(CURRENT)과 같은 이름."""
    java = load_template("backend/java-spring-boot3-jpa").manifest
    assert fa.manifest.reason_codes == java.reason_codes
    assert {p.name for p in fa.manifest.harness_params} == {p.name for p in java.harness_params}
    assert fa.manifest.tune_problems() == []


def test_harness_doc_covers_the_case_api(fa) -> None:  # type: ignore[no-untyped-def]
    """hidden/HARNESS.md (gen_hidden 입력)가 케이스가 import 하는 이름(grader.__all__)과 Burst·db 의 공개 이름을 모두 적는다."""
    doc = (fa.root / "hidden/HARNESS.md").read_text("utf-8")
    harness = fa.root / "hidden/harness"
    exported = _module_value(harness / "grader.py", "__all__")
    assert isinstance(exported, list) and exported
    missing = [n for n in exported if n not in doc]
    for cls, prefix in (("Burst", "Burst."), ("GraderDb", "db.")):
        src = (harness / ("grader.py" if cls == "Burst" else "grader_db.py")).read_text("utf-8")
        body = src.split(f"class {cls}", 1)[1].split("\nclass ", 1)[0].split("\ndb = ", 1)[0]
        for name in re.findall(r"^    def ([a-z]\w*)\(", body, re.M):
            if name not in {
                "install",
                "bind",
                "start_counting",
                "stop_counting",
                "pool_timeout_s",
                "triggers_left",
            }:
                if f"{prefix}{name}" not in doc:
                    missing.append(f"{prefix}{name}")
    assert not missing, f"HARNESS.md 에 없는 하네스 이름: {missing}"
    public = (fa.root / "hidden/PUBLIC.md").read_text("utf-8")
    assert "Burst" in public and "db" in public and "숨은 요구 영역" in public


def test_manifest_patterns_on_python_code(fa) -> None:  # type: ignore[no-untyped-def]
    m = fa.manifest
    async_rx, bypass_rx = (re.compile(p.pattern) for p in m.code_pitfalls)
    assert async_rx.search('@router.patch(\n    "/x",\n)\n@other\nasync def f():\n    pass\n')
    assert not async_rx.search(
        '@router.get("/a")\ndef a():\n    pass\n\nasync def helper():\n    pass\n'
    )
    assert bypass_rx.search("engine2 = create_engine(url)") and bypass_rx.search(
        "lim.total_tokens = 100"
    )
    assert not bypass_rx.search(
        "anyio.to_thread.current_default_thread_limiter().total_tokens = settings.request_threads"
    )
    assert m.code_pitfalls[1].harness_bypass
    main = (fa.project / "app/main.py").read_text("utf-8")
    assert not async_rx.search(main) and not bypass_rx.search(main)  # 뼈대는 걸리지 않는다
    ddl = (
        "CREATE TABLE a (\n  id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,\n"
        "  b_id BIGINT NOT NULL REFERENCES b(id),\n  FOREIGN KEY (c_id) REFERENCES c(id)\n);"
    )
    assert m.naming.table is not None
    fks = sorted(
        mt.group(1) for p in m.naming.table.fk_patterns for mt in re.finditer(p, ddl, re.I)
    )
    assert fks == ["b_id", "c_id"]
    rules = m.hidden_rules
    case = (
        'with db.fail_commit("update", "orders", where="NEW.id = 1"):\n'
        '    db.fail_statements = re.compile(r"^\\s*update\\s+items\\b", re.I)\n'
        'assert Burst.failures(out) == 0, reason("pool_acquire_timeout", "시간 초과")\n'
    )
    literals = [mt.group(1) for mt in re.finditer(rules.string_literal, case)]
    tables = [
        mt.group(1) for lit in literals for p in rules.table_refs if (mt := re.search(p, lit, re.I))
    ]
    assert tables == ["orders", "items"]
    assert [mt.group(1) for p in rules.reason_patterns for mt in re.finditer(p, case)] == [
        "pool_acquire_timeout"
    ]


def test_seed_sql_uses_postgres_identity_syntax(fa) -> None:  # type: ignore[no-untyped-def]
    """시드 재설정·id 열 문법은 PostgreSQL 16 에서 확인한 Java 템플릿 문장 그대로 (2026-12-04)."""
    seed = fa.manifest.seed_sql
    java = load_template("backend/java-spring-boot3-jpa").manifest.seed_sql
    assert seed is not None and java is not None
    assert (seed.path, seed.schema_path) == ("db/seed.sql", "db/schema.sql")
    assert (seed.restart, seed.id_column) == (java.restart, java.id_column)


def test_readme_template_renders_with_the_sync_rule(fa) -> None:  # type: ignore[no-untyped-def]
    readme = render_readme(_approved(), _contract_with_list(), fa).content
    assert "**엔드포인트는 동기 `def` 로, DB 는 동기 SQLAlchemy `Session` 으로 쓴다**" in readme
    assert "python -m pytest -q" in readme and "{{" not in readme


def test_image_stack_adds_postgres_only_for_the_http_python_template(fa) -> None:  # type: ignore[no-untyped-def]
    """D4 — 채점 컨테이너가 --network none 이라 PostgreSQL 16 을 템플릿 층에 넣는다. 데이터 Python 템플릿은 예전 층 그대로."""
    from task_spec.starter.layers import PG16, PY, PY_HTTP, stack_for
    from task_spec.starter.templates import load_template

    assert stack_for(fa) is PY_HTTP and PG16 in PY_HTTP.install
    assert stack_for(load_template("data/python-duckdb")) is PY
