"""FastAPI 템플릿(backend/python-fastapi-sqlalchemy)의 계약 도우미 contract.py 와 Python HTTP 정적 검사 (#374 2단계). 가상 데이터만.

도우미는 하네스(harness.grader)를 import 하므로 가짜 하네스 모듈을 끼워 실행해 본다 — 계약 API 호출이 하네스 send·get 에 어떤 인자로 가는지,
본문 읽기·쿼리 인코딩·로그인 세션·peak·세기가 계약대로인지.
"""

from __future__ import annotations

import sys
import types
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from task_spec.nodes.starter.generate import public_input
from task_spec.schemas import GeneratedFile, HiddenPlan, TaskContract
from task_spec.starter.contract import SpecView
from task_spec.starter.hidden_helpers import (
    public_rows,
    render_contract_case,
    renders_seed_counts,
    seed_counts,
)
from task_spec.starter.py_http_helpers import api_functions, method_name
from task_spec.starter.seed_rows import allocate_rows
from task_spec.starter.static_check import (
    Overlay,
    _harness_overrides,
    _operating_values,
    _public_cases,
    _public_row_uses,
    _reason_rules,
    _starter_new_api_tests,
    _timed_requests,
    _unknown_calls,
    config_values,
    path_template,
)
from task_spec.starter.templates import (
    is_python,
    is_python_cli,
    is_python_http,
    load_template,
)
from tests.starter.test_auth_issued import _fit, _session
from tests.starter.test_db_per_request import _with_get
from tests.starter.test_generate import _task
from tests.starter.test_render import _contract_with_list
from tests.starter.test_static_check import PLAN

FA = load_template("backend/python-fastapi-sqlalchemy")
DATA = load_template("data/python-duckdb")
HIDDEN = "grading/cases/contract.py"
PUBLIC = "public_tests/contract.py"


def _render(contract: TaskContract, audience: str = "hidden", plan: HiddenPlan = PLAN) -> str:
    f = render_contract_case(contract, plan, FA.manifest, audience=audience)  # type: ignore[arg-type]
    assert f is not None
    assert f.path == (HIDDEN if audience == "hidden" else PUBLIC)
    return f.content


class _Harness:
    """가짜 harness.grader — 부른 것을 적고 정해 둔 응답을 돌려준다."""

    REQUEST_TIMEOUT = 30.0

    def __init__(self, reply: Callable[[str, str], httpx.Response] | None = None) -> None:
        self.calls: list[tuple[Any, ...]] = []
        self.reply = reply or (lambda method, path: httpx.Response(200, json={}))
        self.ints: dict[str, int] = {}
        harness = self

        class Burst:
            Outcome = object

            @staticmethod
            def rounds(c: int, r: int, expected: Any, call: Any, wait: float) -> list[Any]:
                harness.calls.append(("rounds", c, r, wait))
                return [call(i) for i in range(c * r)]

        class Params:
            def int(self, name: str, fallback: int) -> int:
                harness.calls.append(("params", name, fallback))
                return harness.ints.get(name, fallback)

        self.Burst = Burst
        self.params = Params()

    def send(self, method: str, path: str, headers: Any = None, body: Any = None) -> httpx.Response:
        self.calls.append(("send", method, path, headers, body))
        return self.reply(method, path)

    def get(self, path: str, headers: Any = None) -> httpx.Response:
        self.calls.append(("get", path))
        return self.reply("GET", path)

    def count_statements(self, body: Callable[[], Any]) -> list[str]:
        body()
        return ["select 1", "select * from orders"]

    def statements_not_touching(self, statements: list[str], *tables: str) -> int:
        self.calls.append(("not_touching", tables))
        return 1

    def module(self) -> types.ModuleType:
        mod = types.ModuleType("harness.grader")
        for name in ("send", "get", "count_statements", "statements_not_touching"):
            setattr(mod, name, getattr(self, name))
        mod.Burst = self.Burst  # type: ignore[attr-defined]
        mod.params = self.params  # type: ignore[attr-defined]
        mod.REQUEST_TIMEOUT = self.REQUEST_TIMEOUT  # type: ignore[attr-defined]
        return mod


def _load(src: str, harness: _Harness, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    monkeypatch.setitem(sys.modules, "harness", types.ModuleType("harness"))
    monkeypatch.setitem(sys.modules, "harness.grader", harness.module())
    ns: dict[str, Any] = {"__name__": "cases.contract"}
    exec(compile(src, "contract.py", "exec"), ns)
    return ns


def test_python_is_split_by_interface_not_language() -> None:
    """런타임(검증기·이미지)은 언어로, 계약·도우미·검사의 뜻은 인터페이스로 가른다 — FastAPI 는 Python 이지만 명령·파일 갈래가 아니다."""
    java = load_template("backend/java-spring-boot3-jpa").manifest
    react = load_template("frontend/react-vite-ts").manifest
    assert [is_python(m) for m in (FA.manifest, DATA.manifest, java, react)] == [
        True,
        True,
        False,
        False,
    ]
    assert (is_python_http(FA.manifest), is_python_cli(FA.manifest)) == (True, False)
    assert (is_python_http(DATA.manifest), is_python_cli(DATA.manifest)) == (False, True)
    assert not any(is_python_http(m) or is_python_cli(m) for m in (java, react))
    assert renders_seed_counts(FA.manifest) and renders_seed_counts(java)
    assert not renders_seed_counts(DATA.manifest) and not renders_seed_counts(react)


def test_fastapi_gets_the_http_helper_not_the_cli_one() -> None:
    src = _render(_contract_with_list())
    assert "def patch_orders_id_status(id: object, headers: Mapping[str, str], body: Any)" in src
    assert (
        "def get_orders_id_history_body(response: httpx.Response) -> list[dict[str, Any]]:" in src
    )
    assert "run(" not in src and "JobResult" not in src  # 데이터 판(명령 실행 도우미)이 아니다
    data = render_contract_case(_contract_with_list(), PLAN, DATA.manifest)
    assert data is not None and "from harness.grader import JobResult, run" in data.content
    compile(src, HIDDEN, "exec")
    compile(_render(_contract_with_list(), "public"), PUBLIC, "exec")


def test_names_are_snake_case_from_method_and_path() -> None:
    c = _contract_with_list()
    assert [name for _, name in api_functions(c)] == [
        "patch_orders_id_status",
        "get_orders_id_history",
    ]
    e = c.endpoints[0].model_copy(update={"path": "/api/orders/{orderId}/status-change"})
    assert method_name(e) == "patch_api_orders_order_id_status_change"
    root = c.endpoints[1].model_copy(update={"path": "/"})
    named = c.model_copy(update={"endpoints": [root]})
    assert api_functions(named)[0][1] == "get_e2"  # 하네스 get 과 겹치지 않게


def test_constants_follow_the_same_contract_reading_as_java() -> None:
    c = _contract_with_list()
    src = _render(c)
    r = allocate_rows(c, PLAN).ranges[0]
    assert f"HC1_FIRST = {r.first}\nHC1_LAST = {r.last}\nHC1_ROWS = {r.rows}" in src
    assert 'TABLE_ORDER = "orders"' in src and 'TABLE_ORDER_HISTORY = "order_history"' in src
    public = _render(c, "public")
    for name, ids in public_rows(c, PLAN).items():
        assert f"{name} = ({', '.join(map(str, ids))}" in public
    for count in seed_counts(c):
        assert f"{count.const} = {count.rows}  #" in public
    # 숨은 전용은 공개 도우미에 없다 — 테이블·범위·peak
    assert "TABLE_" not in public and "HC1_" not in public and "def peak(" not in public
    assert "PUBLIC_" not in src and "SEED_" not in src


def test_api_calls_go_to_the_harness_as_the_contract_says(monkeypatch: pytest.MonkeyPatch) -> None:
    h = _Harness(lambda method, path: httpx.Response(200, json=[{"id": 1}]))
    ns = _load(_render(_contract_with_list()), h, monkeypatch)
    r = ns["patch_orders_id_status"](7, {"X-Actor": "a"}, {"toStatus": "SHIPPED"})
    assert h.calls[-1] == (
        "send",
        "PATCH",
        "/orders/7/status",
        {"X-Actor": "a"},
        {"toStatus": "SHIPPED"},
    )
    assert ns["get_orders_id_history_body"](ns["get_orders_id_history"](7)) == [{"id": 1}]
    assert h.calls[-1] == ("get", "/orders/7/history")
    with pytest.raises(AssertionError, match="계약상 객체인데 list"):
        ns["patch_orders_id_status_body"](r)
    with pytest.raises(TypeError, match="응답"):
        ns["get_orders_id_history_body"](7)
    assert ns["ok_headers"]() == {"X-Actor": ns["HEADER_X_ACTOR_OK"]}
    # 운영 피크 — 조절값(동시 요청 수·버스트 수, 기본값은 계획)과 시간 한도를 도우미가 넣는다
    h.ints = {"concurrency": 2, "bursts": 2}
    out = ns["peak"](lambda i: 200, lambda i: i)
    assert out == [0, 1, 2, 3]
    assert ("params", "concurrency", 32) in h.calls and ("rounds", 2, 2, 30.0) in h.calls


def test_query_parameters_are_keywords_and_encoded(monkeypatch: pytest.MonkeyPatch) -> None:
    c = _contract_with_list().model_dump()
    c["endpoints"][1]["query"] = [
        {"name": "size", "type": "integer", "required": False, "refs": ["r2"]},
        {"name": "from", "type": "string", "required": False, "refs": ["r2"]},
        {"name": "desc", "type": "boolean", "required": False, "refs": ["r2"]},
    ]
    h = _Harness()
    ns = _load(_render(TaskContract.model_validate(c)), h, monkeypatch)
    ns["get_orders_id_history"](3, size=100, from_="2026-01-01T00:00:00+09:00", desc=True)
    assert h.calls[-1] == (
        "get",
        "/orders/3/history?size=100&from=2026-01-01T00%3A00%3A00%2B09%3A00&desc=true",
    )
    ns["get_orders_id_history"](3)  # None 이면 보내지 않는다
    assert h.calls[-1] == ("get", "/orders/3/history")


def test_per_request_header_gets_a_new_key_unless_one_is_given(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    c = _contract_with_list().model_dump()
    c["endpoints"][0]["headers"].append(
        {"name": "X-Request-Id", "type": "string", "refs": ["r1"], "per_request": True}
    )
    ns = _load(_render(TaskContract.model_validate(c)), _Harness(), monkeypatch)
    a, b = ns["ok_headers"](), ns["ok_headers"]()
    assert a["X-Request-Id"] != b["X-Request-Id"] and a["X-Actor"] == ns["HEADER_X_ACTOR_OK"]
    key = ns["new_request_id"]()
    assert ns["ok_headers"](key)["X-Request-Id"] == key


def test_login_session_and_count_helper(monkeypatch: pytest.MonkeyPatch) -> None:
    """권한 칸 issued — 로그인 행의 자격 증명으로 발급 API 를 불러 세션을 받고, 세기는 코드가 고른 업무 API 로 (Java 와 같은 판단)."""
    contract = _fit(_with_get(_session(), "/orders", "m1[]"))

    def reply(method: str, path: str) -> httpx.Response:
        if path == "/api/auth/login":
            return httpx.Response(200, json={"sessionId": "s-1"})
        return httpx.Response(200, json=[])

    h = _Harness(reply)
    src = _render(contract)
    ns = _load(src, h, monkeypatch)
    row = ns["SESSION_USER_ID"]
    assert ns["login_body"](row) == {"username": f"username-{row}", "password": f"password-{row}"}
    assert ns["login_body"](row, "password", "wrong")["password"] == "wrong"
    with pytest.raises(ValueError, match="로그인 요청 칸"):
        ns["login_body"](row, "nope", 1)
    assert ns["ok_headers"]() == {"X-Session-Id": "s-1"}
    login = next(c for c in h.calls if c[0] == "send" and c[2] == "/api/auth/login")
    assert login[3] == {} and login[4]["username"] == f"username-{row}"
    assert ns["session_path_statements"]("s-1", 3) == 1
    assert ("not_touching", ("orders", "order_history")) in h.calls
    assert sum(1 for c in h.calls if c[:3] == ("send", "GET", "/orders")) == 3
    # 숨은 도우미만 peak 안내 — 공개 도우미에는 운영 조건 낱말을 쓰지 않는다 (#332 B-F11)
    public = _render(contract, "public")
    assert "peak" in src and "peak" not in public and "동시 요청" not in public
    assert "def session_path_statements(" not in public


def test_public_test_input_lists_seed_count_constants() -> None:
    """공개 테스트 입력의 pt 줄이 도우미의 SEED_… 상수를 싣는다 (Java PublicCase 와 같이 — renders_seed_counts)."""
    c = _contract_with_list().model_dump()
    c["public_tests"][0]["rows"] = [{"entity_id": "m1", "values": {"status": "READY"}}]
    contract = TaskContract.model_validate(c)
    inp = public_input(_task(), contract, PLAN, FA)
    assert (
        "맞춘 시드 행 수: SEED_ORDER_ALL = 200; SEED_ORDER_STATUS_READY = 200" in inp.public_tests
    )
    assert "## contract.py — 이 과제의 공개 테스트 도우미" in inp.harness_api
    assert "```python\n" in inp.harness_api and "PUBLIC_ORDER_READY = (" in inp.harness_api


# ── 정적 검사 (Python HTTP) ─────────────────────────────────────────────


def _case(text: str, path: str = "grading/cases/test_hc1_peak.py") -> GeneratedFile:
    return GeneratedFile(path=path, content=text)


def _reasons(text: str) -> list[str]:
    m = FA.manifest
    reason_rx = [__import__("re").compile(p) for p in m.hidden_rules.reason_patterns]
    case_rx = __import__("re").compile(m.hidden_rules.case_id_pattern)
    return _reason_rules([_case(text)], m, PLAN, case_rx, reason_rx)


def test_reasons_are_read_per_python_statement() -> None:
    """파이썬은 `;` 가 없어 예전에는 파일 전체가 한 문장 — 한 파일의 사유가 모두 서로의 단언에 붙은 것으로 보였다."""
    ok = '''"""hc1 피크"""
from harness.grader import Burst, reason


def test_hc1() -> None:
    db.query_delay_ms = params.int('query_delay_ms', 20)
    outcomes = peak(lambda i: 200, lambda i: 200)
    wrong = Burst.wrong(outcomes)
    failures = 0
    for _ in range(2):
        failures += Burst.failures(outcomes)
    assert failures == 0, reason("pool_acquire_timeout", "시간 초과·5xx")
    assert Burst.failures(outcomes) == 0, reason("pool_acquire_timeout", "다시")
    assert len([]) == 1, reason("record_missing", f"기록 {wrong}")
'''
    assert _reasons(ok) == []
    bad = ok.replace(
        'assert Burst.failures(outcomes) == 0, reason("pool_acquire_timeout", "다시")',
        'assert Burst.wrong(outcomes) == 0, reason("pool_acquire_timeout", "다시")',
    ).replace(
        'assert len([]) == 1, reason("record_missing", f"기록 {wrong}")',
        'assert Burst.failures(outcomes) == 0, reason("record_missing", "기록")',
    )
    msgs = _reasons(bad)
    assert len(msgs) == 2, msgs
    assert any("pool_acquire_timeout" in m and "붙이면 안 되는" in m for m in msgs)
    assert any("record_missing" in m and "붙이면 안 되는" in m for m in msgs)
    # 세기 결과를 변수에 담아 단언 — 같은 함수 안의 대입을 따라간다 (다른 함수의 같은 이름은 아님)
    counted = """def test_hc1() -> None:
    n = session_path_statements(new_session(), 20)
    assert n < 20, reason("db_per_request", "업무 표 밖 문 수")


def test_other() -> None:
    n = 3
    assert n < 20, reason("db_per_request", "다른 함수")
"""
    msgs = _reasons(counted)
    assert len(msgs) == 1 and "다른 함수" in msgs[0]


def test_python_paths_in_strings_and_fstrings() -> None:
    assert path_template('f"/orders/{order_id}/status"', py=True) == "/orders/{}/status"
    assert path_template("'/orders/' + str(x)", py=True) == "/orders/{}"
    assert path_template('f"/a/{{lit}}/{x}?size=1"', py=True) == "/a/{lit}/{}"
    # Java 판은 그대로 — 큰따옴표 글자만
    assert path_template('f"/orders/{id}"') is None and path_template("'/x'") is None
    assert path_template('"/orders/" + id + "/status"') == "/orders/{}/status"


def test_starter_tests_in_tests_folder_calling_a_new_api_are_caught() -> None:
    """FastAPI 시작 코드 테스트는 tests/ — 예전 규칙(경로에 /test/)으로는 하나도 보지 못했다."""
    spec = SpecView.from_task(_task())
    new = 'def test_x(client):\n    client.get(f"/orders/{1}/history")\n'
    old = 'def test_x(client):\n    client.patch(f"/orders/{1}/status", json={})\n'

    def msgs(text: str, path: str = "tests/test_orders.py") -> list[str]:
        o = Overlay(kind="starter", files=(GeneratedFile(path=path, content=text),))
        return [p.message for p in _starter_new_api_tests(o, FA, _contract_with_list(), spec)]

    assert msgs(new) and "GET /orders/{}/history" in msgs(new)[0]
    assert msgs(old) == []
    assert msgs(new, "app/orders.py") == []  # 테스트 파일만


def test_operating_values_in_the_settings_module() -> None:
    """운영 설정은 app/config.py 의 pydantic Settings 필드 — yml 만 읽던 검사가 비어 있었다."""
    config = (
        "class Settings(BaseSettings):\n    db_pool_size: int = 8\n    request_threads: int = 32\n"
    )
    assert config_values("app/config.py", config) == {"db_pool_size": "8", "request_threads": "32"}
    plan = HiddenPlan.model_validate(
        PLAN.model_dump() | {"harness": {"pool_size": 8, "concurrency": 32, "server_threads": 32}}
    )
    starter = Overlay(kind="starter", files=(GeneratedFile(path="app/config.py", content=config),))
    problems, flags = _operating_values(starter, FA, plan)
    assert {p.message.split(" 가 채점")[0].rsplit(" ", 1)[-1] for p in problems} == {
        "db_pool_size=8",
        "request_threads=32",
    }
    # 설정 모듈이 아닌 파일의 같은 이름은 보지 않는다
    other = Overlay(kind="starter", files=(GeneratedFile(path="app/x.py", content=config),))
    assert _operating_values(other, FA, plan) == ([], [])
    accepted = Overlay(
        kind="ref_accepted",
        files=(GeneratedFile(path="app/config.py", content=config.replace("= 8", "= 40")),),
    )
    out = _harness_overrides(accepted, None, FA, plan)
    assert len(out) == 2 and all("채점 때 하네스가 덮어쓰는 설정" in p.message for p in out)


def test_hidden_cases_python_calls_and_timed_requests() -> None:
    c = _contract_with_list()
    fine = _case('send("PATCH", f"/orders/{HC1_FIRST}/status", ok_headers(), {})\n')
    wrong = _case("send('GET', f'/orders/{HC1_FIRST}/audits')\n")
    rules = FA.manifest.hidden_rules
    assert _unknown_calls([fine], c, rules.http_calls, FA.manifest) == []
    [msg] = _unknown_calls([wrong], c, rules.http_calls, FA.manifest)
    assert "GET /orders/{}/audits" in msg
    two = _case(
        "peak(lambda i: 200, lambda i: patch_orders_id_status(i, ok_headers(), {}) "
        "and get_orders_id_history(i))\n"
    )
    one = _case("peak(lambda i: 200, lambda i: patch_orders_id_status(i, ok_headers(), {}))\n")
    patterns = FA.manifest.hidden_rules.http_calls
    assert _timed_requests([two], c, patterns, FA.manifest)
    assert not _timed_requests([one], c, patterns, FA.manifest)


def test_public_tests_may_not_import_hidden_only_harness_names() -> None:
    c = _contract_with_list().model_dump()
    c["public_tests"][0]["rows"] = [{"entity_id": "m1", "values": {"status": "READY"}}]
    contract = TaskContract.model_validate(c)
    base = '"""pt1 기록"""\nfrom public_tests.contract import PUBLIC_ORDER_READY\n\n\ndef test_pt1_x() -> None:\n    PUBLIC_ORDER_READY[0]\n'
    hidden = base.replace(
        "from public_tests.contract",
        "from harness.grader import Burst, reason, send\nfrom public_tests.contract",
    )

    def msgs(text: str, path: str = "public_tests/test_pt1_record.py") -> list[str]:
        o = Overlay(kind="public_test", files=(GeneratedFile(path=path, content=text),))
        return [p.message for p in _public_cases(o, FA, PLAN, contract)]

    assert not [m for m in msgs(base) if "숨은 요구 영역" in m]
    assert any("Burst, reason" in m and "숨은 요구 영역" in m for m in msgs(hidden))
    # pt id 는 파일·함수 이름의 test_pt1_ 로도 찾는다 (밑줄은 \b 경계가 아니다)
    missing = [m for m in msgs(base.replace('"""pt1 기록"""', '"""기록"""')) if "없음 —" in m]
    assert len(missing) == 1 and "공개 테스트 pt2 가" in missing[0]  # pt1 은 이름으로 찾았다
    # 계약이 정한 쓸 행 — 파일 이름으로 그 pt 의 파일을 찾는다
    o = Overlay(
        kind="public_test",
        files=(
            GeneratedFile(
                path="public_tests/test_pt1_record.py", content="def test_pt1_x(): pass\n"
            ),
        ),
    )
    [problem] = _public_row_uses(o, contract, PLAN, FA.manifest)
    # 데이터 템플릿(Python 명령·파일)은 예전 규칙 그대로 — 파일 이름으로 찾지 않는다
    assert _public_row_uses(o, contract, PLAN, DATA.manifest) == []
    assert "PUBLIC_ORDER_READY" in problem.message


# ── 시드 SQL · 시작 코드 고침 · 컴파일 대상 ─────────────────────────────


def test_starter_fix_writes_postgres_seed_next_to_the_schema() -> None:
    """시작 코드의 db/seed.sql 은 계약 시드 렌더본으로 바뀌고(manifest seed_sql), identity id 면 시드 끝 다음으로 재설정한다."""
    from task_spec.nodes.starter.generate import BuildInputs

    schema = (
        "CREATE TABLE orders (\n  id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,\n"
        "  status VARCHAR(20) NOT NULL\n);\n"
        "CREATE TABLE order_history (\n  id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,\n"
        "  order_id BIGINT NOT NULL\n);\n"
    )
    b = BuildInputs(task=_task(), contract=_contract_with_list(), plan=PLAN, template=FA)
    files, notes = b.fix_starter(
        [
            GeneratedFile(path="db/schema.sql", content=schema),
            GeneratedFile(path="db/seed.sql", content="-- 생성기가 쓴 시드\n"),
            GeneratedFile(path="app/orders.py", content="x = 1\n"),
        ]
    )
    seed = next(f for f in files if f.path == "db/seed.sql").content
    assert "INSERT INTO orders (id, status) VALUES\n(1, 'READY')" in seed
    assert "(200, 'READY');\nALTER TABLE orders ALTER COLUMN id RESTART WITH 201;\n" in seed
    assert "생성기가 쓴 시드" not in seed and any("db/seed.sql" in n for n in notes)
    # 참조 구현이 쓴 시드는 뺀다 — 시작 코드의 계약 시드를 쓴다
    ref, notes = b.fix([GeneratedFile(path="db/seed.sql", content="-- x\n")])
    assert ref == [] and notes


def test_compile_check_folders_follow_the_template_project() -> None:
    """문법 확인 대상 — FastAPI 는 app/ 까지, 데이터 템플릿은 예전 목록 그대로 (채점 설정 config.json 이 바뀌지 않게)."""
    from task_spec.starter.verify.python import compile_paths

    assert compile_paths(FA) == ["pipeline", "app", "tests", "scripts"]
    assert compile_paths(DATA) == ["pipeline", "tests", "scripts"]


# ── 하네스 문서(HARNESS.md·PUBLIC.md)가 렌더하는 이름만 말한다 ──────────────


def _items_contract() -> TaskContract:
    """문서 예시와 같은 모양의 가상 계약 — 품목 상태 변경(X-Actor)·품목별 이력 목록."""
    c = _contract_with_list().model_dump()
    e1, e2 = c["endpoints"]
    e1["path"], e2["path"] = "/items/{item_id}/status", "/items/{item_id}/history"
    e1["request"] = [{"name": "status", "type": "enum(READY|SHIPPED)", "refs": ["r1"]}]
    c["entities"][0]["name"] = "Item"
    c["entities"][0]["state"] = {
        "field": "status",
        "values": ["READY", "SHIPPED"],
        "transitions": ["READY->SHIPPED"],
        "rejected_status": 409,
    }
    return TaskContract.model_validate(c)


def _example_imports(doc: str, module: str) -> set[str]:
    import re

    names: set[str] = set()
    for block in re.findall(r"```python\n(.*?)```", doc, re.S):
        for m in re.finditer(rf"from {re.escape(module)} import \(([^)]*)\)", block):
            names |= {n.strip() for n in m.group(1).split(",") if n.strip()}
    return names


def test_doc_examples_import_only_rendered_names() -> None:
    import ast as _ast

    def exported(src: str) -> set[str]:
        tree = _ast.parse(src)
        node = next(
            n
            for n in tree.body
            if isinstance(n, _ast.Assign) and getattr(n.targets[0], "id", "") == "__all__"
        )
        return set(_ast.literal_eval(node.value))

    c = _items_contract()
    harness = (FA.root / "hidden/HARNESS.md").read_text("utf-8")
    public = (FA.root / "hidden/PUBLIC.md").read_text("utf-8")
    hidden_names = _example_imports(harness, "cases.contract")
    public_names = _example_imports(public, "public_tests.contract")
    assert hidden_names and public_names
    assert hidden_names <= exported(_render(c)), hidden_names - exported(_render(c))
    pub = _render(
        TaskContract.model_validate(
            c.model_dump()
            | {
                "public_tests": [
                    {
                        "test_id": "pt1",
                        "ac_id": "p1",
                        "checks": "변경 성공 시 이력 1건",
                        "rows": [{"entity_id": "m1", "values": {"status": "READY"}}],
                    }
                ]
            }
        ),
        "public",
    )
    assert public_names <= exported(pub), public_names - exported(pub)


def test_doc_helper_functions_exist_in_some_rendering() -> None:
    """HARNESS.md 계약 도우미 절이 `이름(` 으로 말하는 함수는 계약에 따라 렌더된다 (헤더 묶음·요청 키·로그인 세션·peak·세기)."""
    import re

    doc = (FA.root / "hidden/HARNESS.md").read_text("utf-8")
    section = doc.split("## 계약 도우미", 1)[1].split("\n## ", 1)[0]
    promised = set(re.findall(r"`([a-z_][a-z0-9_]*)\(", section))
    keyed = _contract_with_list().model_dump()
    keyed["endpoints"][0]["headers"].append(
        {"name": "X-Request-Id", "type": "string", "refs": ["r1"], "per_request": True}
    )
    rendered = "\n".join(
        [
            _render(_items_contract()),
            _render(TaskContract.model_validate(keyed)),
            _render(_fit(_with_get(_session(), "/orders", "m1[]"))),
        ]
    )
    defined = set(re.findall(r"^def ([a-z_]\w*)\(", rendered, re.M))
    examples = {
        "patch_items_item_id_status",
        "get_items_item_id_history_body",
        "get_items_item_id_history",
    }
    assert promised - examples <= defined, promised - examples - defined
    assert {
        "ok_headers",
        "new_session",
        "login_body",
        "peak",
        "session_path_statements",
    } <= promised


def test_contract_text_cannot_break_the_helper_source() -> None:
    """계약 글(LLM)이 독스트링·주석·글자·상수 이름에 들어간다 — 끝의 따옴표·역슬래시·줄바꿈이 요약·경로·헤더·엔티티·로그인 칸에 있어도
    소스가 컴파일된다 (이름 규칙 검사는 계약 단계 몫이라 도우미는 어떤 글이 와도 깨지지 않아야 한다)."""
    c = _contract_with_list().model_dump()
    c["endpoints"][0]["summary"] = '상태 변경\n두 줄 \\ "READY"'
    c["endpoints"][0]["headers"][0]["name"] = 'X-Act"or\\'
    c["endpoints"][1]["path"] = '/orders/{order_id}/hist"ory\\'
    c["entities"][1]["name"] = 'Order"His\\tory'
    weird = [TaskContract.model_validate(c)]
    s = _with_get(_session(), "/orders", "m1[]")
    s["endpoints"][1]["path"] = '/api/auth/"login\\'
    s["entities"][2]["name"] = 'Mem"ber'
    weird.append(_fit(s))
    for contract in weird:
        for audience in ("hidden", "public"):
            compile(_render(contract, audience), "contract.py", "exec")
    assert "def session_path_statements(" in _render(weird[1])


def test_forbidden_imports_and_locked_files_for_fastapi() -> None:
    """숨은·공개 테스트는 지원자 구현(app…)·지원자 테스트(tests…)·DB 드라이버를 import 하지 않고, 어느 산출물도 잠긴 파일을 쓰지 않는다
    (manifest hidden_rules.forbidden_imports·locked — 검사 코드는 스택 공통)."""
    from task_spec.starter.static_check import _hidden_cases, _paths

    c = _contract_with_list()
    bad = (
        '"""hc1 x"""\nfrom app.db import SessionLocal\nimport sqlalchemy\nfrom tests.conftest import x\n'
        "from appendix import y\n\n\ndef test_hc1_x() -> None:\n    pass\n"
    )
    o = Overlay(kind="hidden", files=(_case(bad),))
    [msg] = [p.message for p in _hidden_cases(o, FA, PLAN, c) if "지원자 구현 내부" in p.message]
    assert "from app.db" in msg and "import sqlalchemy" in msg and "from tests.conftest" in msg
    assert "appendix" not in msg
    pub = Overlay(
        kind="public_test",
        files=(
            GeneratedFile(path="public_tests/test_pt1_x.py", content=bad.replace("hc1", "pt1")),
        ),
    )
    assert any("지원자 구현 내부" in p.message for p in _public_cases(pub, FA, PLAN, c))
    starter = Overlay(
        kind="starter",
        files=(
            GeneratedFile(path="app/db.py", content="x = 1\n"),
            GeneratedFile(path="tests/conftest.py", content="x = 1\n"),
            GeneratedFile(path="grading/cases/test_hc1_x.py", content="x = 1\n"),
            GeneratedFile(path="app/orders.py", content="x = 1\n"),
        ),
    )
    msgs = [p.message for p in _paths(starter, FA)]
    assert len(msgs) == 3
    assert (
        sum("잠긴 파일" in m for m in msgs) == 2 and sum("채점이 쓰는 자리" in m for m in msgs) == 1
    )


# ── 리뷰 반영: 데이터 템플릿은 예전 경로 · 읽기 실패 · 이름 겹침 · 경로 인코딩 ──────


def test_python_reading_is_only_for_the_http_template() -> None:
    """파이썬 문법으로 읽는 갈래(문장 단위 사유·f-글자 경로·파일 이름 pt)는 FastAPI 만 — 데이터 템플릿 .py 케이스는 예전 경로 그대로."""
    from task_spec.starter.static_check import _statements

    case = _case("def test_hc1() -> None:\n    a = 1\n    assert a == 1\n")
    assert len(_statements(case, FA.manifest)) == 2
    assert [s for s, _ in _statements(case, DATA.manifest)] == [case.content]  # `;` 로 나눈 예전 판
    wrong = _case("send('GET', f'/orders/{HC1_FIRST}/audits')\n")
    patterns = FA.manifest.hidden_rules.http_calls
    assert _unknown_calls([wrong], _contract_with_list(), patterns, FA.manifest)
    assert _unknown_calls([wrong], _contract_with_list(), patterns, DATA.manifest) == []


def test_unreadable_python_is_an_empty_result_not_a_crash() -> None:
    """생성 코드가 입력 — NUL 바이트(3.11 은 ValueError)·문법 오류에도 검사가 멈추지 않는다."""
    from task_spec.starter.static_check import _py_hidden_only, _py_statements, _statements

    for bad in ("x = 1\0\n", "def (:\n", "(" * 300 + ")" * 300 + "\n"):
        assert config_values("app/config.py", bad) == {}
        assert _py_hidden_only(bad) == []
        assert _py_statements(bad) is None
        assert _statements(_case(bad), FA.manifest)  # Java 판으로 넘어간다
        o = Overlay(
            kind="public_test",
            files=(GeneratedFile(path="public_tests/test_pt1_x.py", content=bad),),
        )
        _public_cases(o, FA, PLAN, _contract_with_list())


def test_path_variable_names_never_shadow_the_helper_module(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """경로 변수·쿼리 이름이 도우미 모듈 안의 이름(send·_query·headers …)과 같으면 접미 _v — 몸통의 send 가 가려지지 않는다."""
    c = _contract_with_list().model_dump()
    c["endpoints"][0]["path"] = "/orders/{send}/status"
    c["endpoints"][1]["path"] = "/orders/{headers}/history"
    c["endpoints"][1]["query"] = [
        {"name": "_query", "type": "string", "required": False, "refs": ["r2"]},
        {"name": "body", "type": "string", "required": False, "refs": ["r2"]},
    ]
    h = _Harness()
    src = _render(TaskContract.model_validate(c))
    assert (
        "def patch_orders_send_status(send_v: object, headers: Mapping[str, str], body: Any)" in src
    )
    assert (
        "def get_orders_headers_history(headers_v: object, *, _query_v: object = None, body_v: object = None)"
        in src
    )
    ns = _load(src, h, monkeypatch)
    ns["patch_orders_send_status"](5, {"X-Actor": "a"}, {})
    ns["get_orders_headers_history"](6, _query_v="q", body_v="b")
    assert h.calls[-2][:3] == ("send", "PATCH", "/orders/5/status")
    assert h.calls[-1] == ("get", "/orders/6/history?_query=q&body=b")


def test_path_variable_values_are_encoded(monkeypatch: pytest.MonkeyPatch) -> None:
    h = _Harness()
    ns = _load(_render(_contract_with_list()), h, monkeypatch)
    ns["get_orders_id_history"]("a/b c?#")
    assert h.calls[-1] == ("get", "/orders/a%2Fb%20c%3F%23/history")
    ns["get_orders_id_history"](7)
    assert h.calls[-1] == ("get", "/orders/7/history")


def test_constants_folding_to_the_same_name_get_a_suffix(monkeypatch: pytest.MonkeyPatch) -> None:
    """서로 다른 헤더가 같은 상수 이름으로 접히면(X-Actor·X_Actor) 뒤의 것에 _2 — 파이썬은 다시 대입해도 오류가 없어 앞 값이 조용히 사라진다."""
    c = _contract_with_list().model_dump()
    c["endpoints"][0]["headers"].append({"name": "X_Actor", "type": "string", "refs": ["r1"]})
    src = _render(TaskContract.model_validate(c))
    assert src.count("HEADER_X_ACTOR_OK = ") == 1 and src.count("HEADER_X_ACTOR_OK_2 = ") == 1
    ns = _load(src, _Harness(), monkeypatch)
    assert ns["ok_headers"]() == {
        "X-Actor": ns["HEADER_X_ACTOR_OK"],
        "X_Actor": ns["HEADER_X_ACTOR_OK_2"],
    }
