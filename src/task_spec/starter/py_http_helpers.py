"""Python HTTP 계약 도우미 — FastAPI 템플릿(backend/python-fastapi-sqlalchemy)의 숨은·공개 테스트가 import 하는 `contract.py` 를 계약에서
코드가 쓴다 (LLM 없음, #374 2단계).

Java ContractCase·PublicCase(starter/hidden_helpers.py)의 Python 판이다. 계약 해석은 같은 함수를 그대로 쓴다 — 케이스 범위(allocate_rows)·
공개 몫 행(public_rows)·맞춘 시드 행 수(seed_counts)·상태 전이(next_states)·요청 헤더 값(header_values)·경로 키(key_fields)·로그인 세션
(auth_rule)·세기 대상(count_helper)·테이블 이름(contract_tables). 모양만 모듈 상수·함수로 바꾼다:
- 상수 이름은 Java 와 같다 — HC1_FIRST·HC1_LAST·HC1_ROWS · TABLE_<엔티티> · NEXT_OK_/NEXT_BAD_<엔티티>_<처음 값> · HEADER_<헤더>_OK/_DENIED ·
  PUBLIC_<엔티티>_<처음 값>(id 튜플) · SEED_<엔티티>_ALL · SESSION_USER_ID.
- 함수 이름은 snake_case (PEP 8 — 템플릿 naming.field 도 snake_case) — 계약 API 호출 `patch_orders_id_status(id, headers, body)`
  (Java patchOrdersIdStatus), 200 본문 읽기 `<함수>_body(응답)`, 경로 키 값 `<칸>_of(row)`, 헤더 묶음 `ok_headers()`, 로그인
  `login_body(row)`·`new_session()`·`session_headers(session)`, 운영 피크 `peak(expected, call)`, 요청당 DB 세기 `session_path_statements(session, n)`.
- 쿼리 매개변수는 키워드 인자 (None 이면 보내지 않는다) — Java 의 오버로드 둘 대신 함수 하나.
- 오류 주입 함수는 두지 않는다 — 하네스 `db.fail_commit(verb, table)`·`db.fail_statement(verb, table)` 가 이미 (SQL 종류, 테이블) 을 받는다
  (Java 는 케이스가 정규식을 손으로 쓰다 틀려 도우미가 감쌌다). 테이블은 TABLE_… 상수로.
- 계약 settings(설정 덮어쓰기)·시간 규칙 함수는 없다 — 이 템플릿은 settings 를 받지 않는다 (templates.supports_settings).
- JSON 숫자 변환(num)은 없다 — 파이썬 int 로 읽혀 그대로 비교한다.
공개 도우미(audience=public)에는 운영 조건 낱말을 쓰지 않는다 (설계 검사 #332 B-F11 — 공개 쪽 기전 힌트).
"""

from __future__ import annotations

import json
import keyword
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal

from task_spec.schemas.build import Endpoint, GeneratedFile, HiddenPlan, TaskContract
from task_spec.schemas.template import TemplateManifest
from task_spec.starter.auth_rule import Credential, credentials, issued_rule
from task_spec.starter.header_values import ISSUED, PER_REQUEST, header_values
from task_spec.starter.hidden_helpers import (
    COUNT_REASON,
    count_helper,
    key_fields,
    public_rows,
    seed_counts,
    time_columns,
)
from task_spec.starter.seed_rows import allocate_rows
from task_spec.starter.seed_sql import TEXT_MAX
from task_spec.starter.state_rule import next_states, sentence
from task_spec.starter.tables import contract_tables, spring_snake

_PATH_VAR = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
_CAMEL_CUT = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
# 도우미 모듈 안의 이름 — import(하네스·표준 라이브러리), 도우미가 정의하는 함수·내부 함수, 계약 API 함수의 고정 매개변수.
# 계약 API 함수 이름(경로 "/" 의 GET 은 "get")이나 경로 변수·쿼리 매개변수 이름이 이것과 같으면 접미를 붙인다 — 매개변수가 몸통의
# send·get·_query·_seg 를 가리면 함수가 깨진다 (경로 변수 {send} 등)
_TAKEN = frozenset(
    {
        # import
        "annotations",
        "uuid",
        "Callable",
        "Mapping",
        "Any",
        "quote",
        "urlencode",
        "httpx",
        "REQUEST_TIMEOUT",
        "Burst",
        "count_statements",
        "get",
        "params",
        "send",
        "statements_not_touching",
        # 도우미가 정의하는 이름
        "ok_headers",
        "session_headers",
        "new_session",
        "new_request_id",
        "login_body",
        "peak",
        "session_path_statements",
        "SESSION_USER_ID",
        "_json",
        "_list_body",
        "_object_body",
        "_query",
        "_seg",
        # 계약 API 함수의 고정 매개변수
        "headers",
        "body",
    }
)


def _const(name: str) -> str:
    """상수 이름 조각 — Java 와 같은 규칙(spring_snake), 식별자가 아닌 글자는 _ 로 (계약 이름 규칙 밖의 글자가 와도 소스가 깨지지 않게)."""
    return re.sub(r"[^A-Za-z0-9_]+", "_", spring_snake(name)).strip("_").upper() or "X"


def _ident(name: str) -> str:
    """공용 함수(public_rows·seed_counts)가 만든 상수 이름을 식별자로 — 계약 이름 규칙 안이면 그대로."""
    return re.sub(r"[^A-Za-z0-9_]", "_", name)


def _value_const(v: object) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", str(v)).strip("_").upper()


def snake(name: str) -> str:
    """이름 → snake_case 낱말 (`orderId` → order_id, `status-change` → status_change)."""
    words = [w for w in re.split(r"[^A-Za-z0-9]+", name) if w]
    return "_".join(_CAMEL_CUT.sub("_", w).lower() for w in words)


def py_ident(name: str) -> str:
    """파이썬 식별자 — 식별자가 아니면 snake_case 로, 예약어면 끝에 _ (매개변수 이름)."""
    ident = name if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name) else snake(name) or "x"
    if ident[0].isdigit():
        ident = f"x_{ident}"
    return f"{ident}_" if keyword.iskeyword(ident) else ident


def method_name(e: Endpoint) -> str:
    """PATCH /api/orders/{order_id}/status-change → patch_api_orders_order_id_status_change (Java method_name 의 snake_case 판)."""
    segs = [s.strip("{}") for s in e.path.strip("/").split("/") if s]
    words = [w for s in segs if (w := snake(s))]
    return "_".join([(e.method or "call").lower(), *words])


def api_functions(contract: TaskContract) -> list[tuple[Endpoint, str]]:
    """계약 API 호출 함수 — (엔드포인트, 함수 이름). 이름이 겹치거나 도우미·하네스 이름이면 _<엔드포인트 id> 를 붙인다."""
    seen: set[str] = set()
    out: list[tuple[Endpoint, str]] = []
    for e in contract.endpoints:
        if not e.method:
            continue
        name = method_name(e)
        if name in seen or name in _TAKEN:
            name += f"_{e.endpoint_id}"  # 엔드포인트 id 는 계약 안에서 하나뿐
        seen.add(name)
        out.append((e, name))
    return out


def key_function(field_name: str) -> str:
    """경로 키·고유 칸 값 함수 이름 — `<칸>_of` (Java <칸>Of)."""
    return f"{snake(field_name) or 'value'}_of"


def time_function(entity: str, field_name: str) -> str:
    """공개 몫 행의 날짜·시각 값 함수 이름 — `<엔티티>_<칸>_of` (Java <엔티티><칸>Of)."""
    return f"{snake(entity)}_{snake(field_name)}_of"


def _line(text: str) -> str:
    """주석 한 줄에 넣을 글 — 줄바꿈은 공백으로 (계약에서 온 글)."""
    return " ".join(str(text).split())


def _doc(text: str) -> str:
    """독스트링에 넣을 글 — 역슬래시·큰따옴표를 이스케이프(글 끝의 따옴표가 독스트링을 닫지 않게), 한 줄로."""
    return _line(text).replace("\\", "\\\\").replace('"', '\\"')


def _lit(v: object) -> str:
    """파이썬 값 표기 — 글자는 큰따옴표 (JSON 문자열 표기는 파이썬 문자열로도 맞다)."""
    if v is None:
        return "None"
    if isinstance(v, bool):
        return "True" if v else "False"
    if isinstance(v, int | float):
        return repr(v)
    return json.dumps(str(v), ensure_ascii=False)


@dataclass
class _Out:
    """렌더 중인 파일 — 줄, 내보내는 이름(__all__), 쓰는 import."""

    lines: list[str] = field(default_factory=list)
    names: list[str] = field(default_factory=list)
    harness: set[str] = field(default_factory=set)  # from harness.grader import …
    typing: set[str] = field(default_factory=set)  # from typing import …
    abc: set[str] = field(default_factory=set)  # from collections.abc import …
    httpx: bool = False
    urlencode: bool = False
    quote: bool = False
    uuid: bool = False
    header_ok: dict[str, str] = field(default_factory=dict)  # 헤더 이름 → 통과 값 상수 이름
    tables: dict[str, str] = field(default_factory=dict)  # 엔티티 id → 테이블 상수 이름

    def section(self, title: str) -> None:
        self.lines += ["", "", f"# ── {_line(title)} ──"]

    def export(self, *names: str) -> None:
        self.names += [n for n in names if n not in self.names]

    def const(self, name: str) -> str:
        """새 상수 이름 — 이미 쓴 이름(다른 값이 같은 꼴로 접힌 경우: 'a-b'·'a_b' → A_B)이면 _2·_3 … 을 붙인다. 파이썬은 같은 이름을
        다시 대입해도 오류가 없어 앞의 값이 조용히 사라진다 (Java 도우미는 컴파일 오류)."""
        out, i = name, 2
        while out in self.names or out in _TAKEN:
            out, i = f"{name}_{i}", i + 1
        self.export(out)
        return out


def _path_fstring(path: str, params: Mapping[str, str]) -> str:
    """'/orders/{id}/status' → f"/orders/{_seg(id)}/status" (경로 변수 → 매개변수 이름, 값은 경로 한 마디로 인코딩). 변수가 없으면 보통 글자."""
    if not _PATH_VAR.search(path):
        return json.dumps(path, ensure_ascii=False)
    body = path.replace("{", "{{").replace("}", "}}")
    for var, ident in params.items():
        body = body.replace("{{" + var + "}}", "{_seg(" + ident + ")}")
    return "f" + json.dumps(body, ensure_ascii=False)


def _body_kind(e: Endpoint) -> str | None:
    ok = e.success()
    if ok is None:
        return None
    if ok.returns:
        return "list" if ok.returns.endswith("[]") else "object"
    return "object" if ok.body else None


@dataclass(frozen=True)
class _ApiSig:
    """계약 API 호출 함수의 모양 — 매개변수(경로 변수 → 헤더 → 본문 → 키워드 쿼리)."""

    name: str
    path_params: tuple[str, ...]
    headers: bool
    body: bool
    query: tuple[tuple[str, str], ...]  # (계약 칸 이름, 매개변수 이름)


def _param(name: str, taken: set[str]) -> str:
    """매개변수 이름 — 파이썬 식별자로, 도우미 모듈 안의 이름(_TAKEN)·앞 매개변수와 겹치면 _v 를 붙인다."""
    ident = py_ident(name)
    while ident in taken:
        ident = f"{ident}_v"
    taken.add(ident)
    return ident


def _signature(e: Endpoint, name: str) -> _ApiSig:
    method = (e.method or "GET").upper()
    taken = set(_TAKEN) | {name}
    path_params = [(var, _param(var, taken)) for var in dict.fromkeys(_PATH_VAR.findall(e.path))]
    query = [(q.name, _param(q.name, taken)) for q in e.query]
    has_body = method not in ("GET", "DELETE")
    return _ApiSig(
        name=name,
        path_params=tuple(p for _, p in path_params),
        headers=bool(e.headers) or has_body,
        body=has_body,
        query=tuple(query),
    )


def _api_lines(out: _Out, e: Endpoint, sig: _ApiSig) -> None:
    """계약 API 호출 함수 하나 + 200 본문 읽기 함수 — Java _api_fn·…Body 와 같은 자리."""
    method = (e.method or "GET").upper()
    path_vars = dict(zip(dict.fromkeys(_PATH_VAR.findall(e.path)), sig.path_params, strict=True))
    target = _path_fstring(e.path, path_vars)
    out.quote |= bool(path_vars)
    params = [f"{p}: object" for p in sig.path_params]
    if sig.headers:
        params.append("headers: Mapping[str, str]")
        out.abc.add("Mapping")
    if sig.body:
        params.append("body: Any")
        out.typing.add("Any")
    if sig.query:
        params.append("*")
        params += [f"{ident}: object = None" for _, ident in sig.query]
        pairs = ", ".join(
            f"({json.dumps(n, ensure_ascii=False)}, {ident})" for n, ident in sig.query
        )
        target = f"{target} + _query([{pairs}])"
        out.urlencode = True
    if sig.headers or method != "GET":
        call = f"send({json.dumps(method)}, {target}, {'headers' if sig.headers else 'None'}"
        call += ", body)" if sig.body else ")"
        out.harness.add("send")
    else:
        call = f"get({target})"
        out.harness.add("get")
    doc = f"{e.endpoint_id} {method} {e.path} — {e.summary}"
    if sig.query:
        shown = ", ".join(f"{q.name}({q.type})" for q in e.query)
        doc += f". 쿼리 매개변수 {shown} 는 키워드로 (None 이면 보내지 않음, 값은 인코딩) — 경로·쿼리 문자열을 손으로 쓰지 않는다"
    out.httpx = True
    out.lines += [
        "",
        "",
        f"def {sig.name}({', '.join(params)}) -> httpx.Response:",
        f'    """{_doc(doc)}"""',
        f"    return {call}",
    ]
    out.export(sig.name)
    kind = _body_kind(e)
    if kind is None:
        return
    what = json.dumps(f"{e.endpoint_id} {method} {e.path}", ensure_ascii=False)
    if kind == "list":
        out.lines += [
            "",
            "",
            f"def {sig.name}_body(response: httpx.Response) -> list[dict[str, Any]]:",
            f'    """{e.endpoint_id} 의 200 본문 — 계약상 목록 ({sig.name}(…) 의 응답을 넘긴다)"""',
            f"    return _list_body(response, {what})",
        ]
    else:
        out.lines += [
            "",
            "",
            f"def {sig.name}_body(response: httpx.Response) -> dict[str, Any]:",
            f'    """{e.endpoint_id} 의 200 본문 — 계약상 객체 하나 ({sig.name}(…) 의 응답을 넘긴다)"""',
            f"    return _object_body(response, {what})",
        ]
    out.typing.add("Any")
    out.export(f"{sig.name}_body")


def _state_lines(out: _Out, contract: TaskContract) -> None:
    steps = list(next_states(contract))
    if not steps:
        return
    out.section(
        "상태 전이 (계약 state 칸): 처음 값별로 허용되는 다음 값(NEXT_OK_)과 거절되는 다음 값(NEXT_BAD_)"
    )
    for m in contract.entities:
        if m.state is not None:
            out.lines.append(_line(f"# {m.name}.{m.state.field} — {sentence(m.state)}"))
    for name, v, ok, bad in steps:
        key = f"{_const(name)}_{_value_const(v)}"
        if ok is not None:
            out.lines.append(f"{out.const(f'NEXT_OK_{key}')} = {_lit(ok)}")
        if bad is not None:
            out.lines.append(f"{out.const(f'NEXT_BAD_{key}')} = {_lit(bad)}")


def _key_lines(out: _Out, contract: TaskContract) -> None:
    keys = key_fields(contract)
    if not keys:
        return
    out.section(
        "경로 키·고유 칸 값: 시드 행 번호(HC…_FIRST·PUBLIC_…) → 그 행의 값. 값을 직접 만들지 않는다"
    )
    for name, base, numeric in keys:
        fn = key_function(name)
        if numeric:
            out.lines += [
                "",
                "",
                f"def {fn}(row: int) -> int:",
                f'    """{_doc(name)} — 그 행 번호 그대로"""',
                "    return row",
            ]
        else:
            out.lines += [
                "",
                "",
                f"def {fn}(row: int) -> str:",
                f'    """{_doc(name)} — 시드 기본값 `{_doc(base)}-<행>` ({TEXT_MAX}자 안, 넘치면 칸 이름 쪽을 자른다)"""',
                *_text_default(base),
            ]
        out.export(fn)


def _text_default(name: str) -> list[str]:
    """글자 기본값 `<칸>-<행>` 을 파이썬으로 — seed_sql.text_default 와 같은 규칙 (20자 안, 넘치면 칸 이름 쪽을 자른다)."""
    return [
        '    suffix = f"-{row}"',
        f"    return {_lit(name)}[: max(0, {TEXT_MAX} - len(suffix))] + suffix",
    ]


def _time_lines(out: _Out, contract: TaskContract, plan: HiddenPlan) -> None:
    cols = time_columns(contract, plan)
    if not cols:
        return
    out.section(
        "공개 몫 행의 날짜·시각 실제 값 (시드에 들어간 그대로): 기준 시각·순서·포함 여부는 이 값으로 정한다 — 지어 쓰거나 그룹 값으로 짐작하지 않는다"
    )
    seen: dict[str, dict[int, str]] = {}
    for m, f, values in cols:  # 같은 이름은 뒤의 것 (Java time_values 와 같다)
        seen[time_function(m.name, f.name)] = values
    for fn, values in seen.items():
        entries = ", ".join(f"{row}: {_lit(v)}" for row, v in values.items())
        out.lines += [
            "",
            "",
            f"def {fn}(row: int) -> str | None:",
            '    """공개 몫 행 row 의 값 (그 밖의 행은 None)"""',
            f"    return {{{entries}}}.get(row)",
        ]
        out.export(fn)


def _credential_fn(c: Credential) -> str:
    return f"_credential_{snake(c.name) or 'value'}"


def _credential_lines(c: Credential) -> list[str]:
    """자격 증명 칸 하나의 행별 값 — 시드 SQL 과 같은 규칙: 그 행의 그룹 값, 없으면 기본값 (seed_sql.default_value)."""
    if c.default == "row":
        fallback = ["    return row"]
    elif c.default == "fixed":
        fallback = [f"    return {_lit(c.fixed if c.fixed is not None else '')}"]
    else:
        fallback = _text_default(c.name)
    return [
        "",
        "",
        f"def {_credential_fn(c)}(row: int) -> object:",
        *(
            f"    if {first} <= row <= {last}:\n        return {_lit(v)}"
            for first, last, v in c.groups
        ),
        *fallback,
    ]


def _request_id_lines(out: _Out) -> None:
    out.uuid = True
    out.lines += [
        "",
        "",
        "def new_request_id() -> str:",
        '    """요청마다 다른 요청 키 — 새 요청은 이 값 하나로"""',
        "    return str(uuid.uuid4())",
    ]
    out.export("new_request_id")


def _header_lines(
    out: _Out, contract: TaskContract, sigs: Mapping[str, _ApiSig], audience: str
) -> None:
    """요청 헤더 값 — 테스트가 요청자 등을 지어내지 않게 (Java _header_lines 와 같은 판단). 로그인으로 발급받는 헤더(권한 칸 issued)는
    도우미가 로그인해 받는다 — _session_lines."""
    values = header_values(contract)
    if not values:
        return
    out.section(
        "요청 헤더 값: 규칙(권한)을 통과하는 값(_OK)과 권한이 거절되는 값(_DENIED) — 값을 직접 쓰지 않는다"
    )
    keyed = [h for h in values if h.source == PER_REQUEST]
    rule = issued_rule(contract)
    session = next((h for h in values if h.source == ISSUED), None) if rule is not None else None
    for h in values:
        if h.source == PER_REQUEST:
            out.lines.append(
                _line(
                    f"# {h.name}: 요청마다 새 값 — ok_headers() 가 만든다, 재요청은 ok_headers(key) 로 같은 값"
                )
            )
            continue
        if h is session:
            out.lines.append(
                _line(
                    f"# {h.name}: 로그인으로 발급받는 값 — ok_headers()·new_session() 이 받는다, 값을 지어 쓰지 않는다"
                )
            )
        key = _value_const(h.name)
        src = {
            "예시": "계약 공개 테스트 예시",
            "권한 규칙": "계약 권한 규칙의 요청자 행",
            ISSUED: "발급하지 않은 값",
        }.get(h.source, "계약상 아무 값이나 받음")
        if h.ok is not None:
            out.header_ok[h.name] = out.const(f"HEADER_{key}_OK")
            out.lines.append(f"{out.header_ok[h.name]} = {_lit(h.ok)}  # {src}")
        if h.denied is not None:
            out.lines.append(f"{out.const(f'HEADER_{key}_DENIED')} = {_lit(h.denied)}  # {src}")
    oks = [h for h in values if h.ok is not None]
    if rule is not None and session is not None:
        _session_lines(
            out,
            contract,
            sigs,
            session.name,
            [h.name for h in keyed],
            [h.name for h in oks],
            audience,
        )
        return
    pairs = [f"{_lit(h.name)}: {out.header_ok[h.name]}" for h in oks]
    if keyed:
        _request_id_lines(out)
        pairs = [f"{_lit(name)}: key" for name in (h.name for h in keyed)] + pairs
        out.lines += [
            "",
            "",
            "def ok_headers(key: str | None = None) -> dict[str, str]:",
            '    """규칙(권한)을 통과하는 헤더 묶음 — 부를 때마다 새 요청 키 (서로 다른 요청). 기능 단계에 닿아야 하는 요청에 쓴다.',
            '    같은 요청을 다시 보낼 때는 처음 요청의 키(new_request_id())를 key 로 넘긴다"""',
            "    if key is None:",
            "        key = new_request_id()",
            f"    return {{{', '.join(pairs)}}}",
        ]
        out.export("ok_headers")
    elif oks:
        out.lines += [
            "",
            "",
            "def ok_headers() -> dict[str, str]:",
            '    """규칙(권한)을 통과하는 헤더 묶음 — 기능 단계(저장·기록)에 닿아야 하는 요청에 쓴다"""',
            f"    return {{{', '.join(pairs)}}}",
        ]
        out.export("ok_headers")


def _session_lines(
    out: _Out,
    contract: TaskContract,
    sigs: Mapping[str, _ApiSig],
    header: str,
    keyed: list[str],
    oks: list[str],
    audience: str,
) -> None:
    """로그인 세션 (권한 칸 issued) — 시드 행의 자격 증명으로 발급 API 를 불러 값을 받는다 (Java _session_lines 와 같은 판단·같은 안내)."""
    rule = issued_rule(contract)
    if rule is None:
        return
    src = next((e for e in contract.endpoints if e.endpoint_id == rule.issued_by), None)
    sig = sigs.get(src.endpoint_id) if src is not None else None
    creds = credentials(contract, rule)
    if src is None or sig is None or not rule.rows or not creds:
        return
    names = {m.entity_id: m.name for m in contract.entities}
    user = names.get(rule.entity or "", rule.entity)
    issued = rule.issued_field or ""
    shown = "·".join(c.name for c in creds)
    if not sig.body or sig.path_params:
        # 본문 없는(GET·DELETE)·경로 변수 있는 발급 API — 자격 증명을 실어 부를 수 없다 (Java 판은 컴파일되지 않는 코드가 된다)
        return
    args = ["{}", "login_body(row)"]  # 본문이 있으면 headers 도 받는다 (_signature)
    out.typing.add("Any")
    out.lines += [
        "",
        _line(
            f"# 로그인 세션: {header} 값은 {src.method} {src.path} 성공 응답의 {issued} 로 받는다 (계약 권한 칸 issued)"
        ),
        _line(
            f"# 자격 증명({shown})은 시드 {user} 행의 값 그대로 — login_body(row) 로 만든다, 지어 쓰지 않는다"
        ),
        _line(
            f"# 로그인 행 — 계약 시드 끝에 코드가 덧붙인 {user} 행 (숨은 케이스·공개 몫에 쓰지 않는다). ok_headers()·new_session() 이 이 행으로 로그인한다"
        ),
        f"SESSION_USER_ID = {rule.rows[0]}",
    ]
    out.export("SESSION_USER_ID")
    body = ", ".join(f"{_lit(c.name)}: {_credential_fn(c)}(row)" for c in creds)
    wrong = _lit("wrong")
    example = _doc(f"login_body(row, {_lit(creds[-1].name)}, {wrong})")
    out.lines += [
        "",
        "",
        "def login_body(row: int, field: str | None = None, value: object = None) -> dict[str, Any]:",
        f'    """{_doc(str(user))} 시드 행 row 의 자격 증명으로 만든 {_doc(f"{src.method} {src.path}")} 요청 본문 (시드에 들어간 값 그대로).',
        "    케이스·공개 몫 행마다 다른 사용자로 로그인할 때 그 행 번호로. field·value 를 주면 칸 하나만 바꾼다 — 틀린 자격 증명(거절) 시험에",
        f'    (예: {example}). field 는 {_doc(shown)} 중 하나"""',
        f"    body: dict[str, Any] = {{{body}}}",
        "    if field is not None:",
        "        if field not in body:",
        '            raise ValueError(f"로그인 요청 칸이 아님: {field}")',
        "        body[field] = value",
        "    return body",
    ]
    out.export("login_body")
    for c in creds:
        out.lines += _credential_lines(c)
    when = (
        "    동시 요청(peak) 안에서 부르지 않는다: 로그인도 서버 자원을 써서 재려는 경로가 아닌 곳에서 실패한다 — peak 전에 받아 둔다"
        if audience == "hidden"
        else "    테스트 준비 단계에서 미리 받아 둔다"
    )
    prefix = _lit(rule.prefix or "")
    out.lines += [
        "",
        "",
        "def new_session(row: int = SESSION_USER_ID) -> str:",
        f'    """시드 행 row 의 사용자로 로그인해 새 세션 값을 받는다 ({_doc(header)} 에 그대로 넣을 값) — 부를 때마다 새로 로그인한다.',
        "    row 를 주지 않으면 로그인 행(SESSION_USER_ID) — 사용자가 누구든 되는 요청에.",
        f'{when}"""',
        f"    r = {sig.name}({', '.join(args)})",
        "    if r.status_code // 100 != 2:",
        '        raise RuntimeError(f"로그인 실패 {r.status_code}: {r.text[:300]}")',
        f"    value = _object_body(r, {_lit(f'{src.method} {src.path}')}).get({_lit(issued)})",
        "    if value is None:",
        f"        raise RuntimeError({_lit(f'로그인 응답에 {issued} 가 없음: ')} + r.text[:300])",
        f"    return {prefix} + str(value)",
    ]
    out.export("new_session")
    others = [f"{_lit(h)}: {out.header_ok[h]}" for h in oks]
    reuse = (
        "같은 세션으로 여러 요청·동시 요청(peak)을 보낼 때"
        if audience == "hidden"
        else "같은 세션으로 여러 요청을 보낼 때"
    )
    if keyed:
        _request_id_lines(out)
        pairs = [f"{_lit(header)}: session", *(f"{_lit(k)}: key" for k in keyed), *others]
        out.lines += [
            "",
            "",
            "def ok_headers(key: str | None = None) -> dict[str, str]:",
            '    """규칙(권한)을 통과하는 헤더 묶음 — 부를 때마다 새로 로그인한 세션과 새 요청 키. 기능 단계에 닿아야 하는 요청에 쓴다.',
            '    같은 요청을 다시 보낼 때는 처음 요청의 키를 key 로 (세션도 같아야 하면 session_headers(session, key))"""',
            "    return session_headers(new_session(), key)",
            "",
            "",
            "def session_headers(session: str, key: str | None = None) -> dict[str, str]:",
            f'    """미리 받은 세션(new_session())으로 — {reuse}. key 를 주지 않으면 부를 때마다 새 요청 키"""',
            "    if key is None:",
            "        key = new_request_id()",
            f"    return {{{', '.join(pairs)}}}",
        ]
    else:
        pairs = [f"{_lit(header)}: session", *others]
        out.lines += [
            "",
            "",
            "def ok_headers() -> dict[str, str]:",
            '    """규칙(권한)을 통과하는 헤더 묶음 — 부를 때마다 새로 로그인한 세션. 기능 단계에 닿아야 하는 요청에 쓴다"""',
            "    return session_headers(new_session())",
            "",
            "",
            "def session_headers(session: str) -> dict[str, str]:",
            f'    """미리 받은 세션(new_session())으로 — {reuse}"""',
            f"    return {{{', '.join(pairs)}}}",
        ]
    out.export("ok_headers", "session_headers")


def _count_lines(
    out: _Out, contract: TaskContract, manifest: TemplateManifest, sigs: Mapping[str, _ApiSig]
) -> None:
    """session_path_statements(session, n) — 숨은 케이스는 이 함수 하나로 요청당 DB 사용을 잰다 (사유 db_per_request, 하네스
    count_statements·statements_not_touching). 만들 수 없으면(count_helper·세션 도우미 없음) 만들지 않는다 — 계약 검사가 다시 요청한다."""
    found = count_helper(contract, manifest)
    if found is None or "def session_headers(session: str" not in "\n".join(out.lines):
        return
    e, _, ids = found
    sig = sigs[e.endpoint_id]
    names = {m.entity_id: m.name for m in contract.entities}
    tables = ", ".join(out.tables.get(x, f"TABLE_{_const(names[x])}") for x in ids)
    out.harness |= {"count_statements", "statements_not_touching"}
    out.section(
        f"요청당 DB 사용 세기 (사유 {COUNT_REASON}): 부를 API·뺄 표는 빌드 파이프라인이 계약에서 골랐다 — 케이스에서 고르지 않는다"
    )
    out.lines += [
        "",
        "",
        "def session_path_statements(session: str, n: int) -> int:",
        f'    """세션 하나로 {_doc(f"{e.method} {e.path}")}({e.endpoint_id}) 를 n번 차례로 부르고, 그동안 실행된 SQL 문 중 그 API 가 읽는 표({tables} —',
        "    돌려주는 엔티티와 계약이 밝힌 연관)를 건드리지 않은 문 수 — 요청마다 세션 확인에 DB 를 쓰면 n 이상이다. 세션은 new_session() 으로",
        '    미리 받는다 (로그인은 세지 않는다). 응답이 2xx 가 아니면 RuntimeError — 세기의 전제(세션으로 부른 업무 API 가 성공)가 서지 않았다."""',
        "    headers = session_headers(session)",
        "",
        "    def requests() -> None:",
        "        for _ in range(n):",
        f"            response = {sig.name}(headers)",
        "            if response.status_code // 100 != 2:",
        "                raise RuntimeError(",
        f"                    {_lit(f'세기 전제 불성립 — {e.method} {e.path} 응답 ')}",
        "                    + str(response.status_code)",
        '                    + " (세션으로 부른 업무 API 가 성공해야 요청당 DB 사용을 잰다)"',
        "                )",
        "",
        f"    return statements_not_touching(count_statements(requests), {tables})",
    ]
    out.export("session_path_statements")


def _peak_lines(out: _Out, manifest: TemplateManifest, plan: HiddenPlan) -> None:
    burst = manifest.burst_rows
    if not burst:
        return
    c_name, r_name = burst[0], (burst[1] if len(burst) > 1 else None)
    c_raw = plan.harness.get(c_name, 1)
    c_default = c_raw if isinstance(c_raw, int) else 1
    r_raw = plan.harness.get(r_name, 1) if r_name else 1
    rounds = (
        f"params.int({_lit(r_name)}, {r_raw if isinstance(r_raw, int) else 1})" if r_name else "1"
    )
    out.harness |= {"Burst", "params", "REQUEST_TIMEOUT"}
    out.abc.add("Callable")
    out.typing.add("Any")
    out.lines += [
        "",
        "",
        "def peak(expected: Callable[[int], int], call: Callable[[int], Any]) -> list[Burst.Outcome]:",
        '    """운영 피크 재현 — 동시 요청 수만큼씩 버스트 수만큼 차례로, 시간 한도 REQUEST_TIMEOUT 까지. index 는 0 ~ 전체-1',
        '    (요청마다 다른 행은 HC…_FIRST + index). expected(i) = i 번째 요청의 기대 상태 코드, call(i) = i 번째 요청을 보내고 응답을 돌려준다"""',
        f"    return Burst.rounds(params.int({_lit(c_name)}, {c_default}), {rounds}, expected, call, REQUEST_TIMEOUT)",
    ]
    out.export("peak")


def _private_lines(out: _Out) -> list[str]:
    """도우미 안에서만 쓰는 함수 — 본문 읽기·쿼리 문자열."""
    lines: list[str] = []
    if "_object_body" in "\n".join(out.lines) or "_list_body" in "\n".join(out.lines):
        out.typing.add("Any")
        lines += [
            "",
            "",
            "def _json(response: httpx.Response, what: str) -> Any:",
            "    if not isinstance(response, httpx.Response):",
            '        raise TypeError(f"{what}: 응답(httpx.Response)을 넘긴다 — 받은 것 {type(response).__name__}")',
            "    try:",
            "        return response.json()",
            "    except ValueError:",
            "        raise AssertionError(",
            '            f"{what}: 본문이 JSON 이 아님 (HTTP {response.status_code}): {response.text[:300]}"',
            "        ) from None",
            "",
            "",
            "def _list_body(response: httpx.Response, what: str) -> list[dict[str, Any]]:",
            "    data = _json(response, what)",
            "    if not isinstance(data, list):",
            "        raise AssertionError(",
            '            f"{what}: 계약상 목록인데 {type(data).__name__} (HTTP {response.status_code}): {response.text[:300]}"',
            "        )",
            "    return data",
            "",
            "",
            "def _object_body(response: httpx.Response, what: str) -> dict[str, Any]:",
            "    data = _json(response, what)",
            "    if not isinstance(data, dict):",
            "        raise AssertionError(",
            '            f"{what}: 계약상 객체인데 {type(data).__name__} (HTTP {response.status_code}): {response.text[:300]}"',
            "        )",
            "    return data",
        ]
    if out.urlencode:
        lines += [
            "",
            "",
            "def _query(pairs: list[tuple[str, object]]) -> str:",
            '    """쿼리 문자열 — (계약 칸 이름, 값) 쌍. 값이 None 이면 그 칸을 빼고, 이름·값은 UTF-8 로 인코딩한다 (+·: 등이 깨지지 않게)"""',
            "    kept = [(k, str(v).lower() if isinstance(v, bool) else str(v)) for k, v in pairs if v is not None]",
            '    return "?" + urlencode(kept) if kept else ""',
        ]
    if out.quote:
        lines += [
            "",
            "",
            "def _seg(value: object) -> str:",
            '    """경로 한 마디 — 값을 글자로 바꿔 UTF-8 로 인코딩한다 (/·?·#·공백이 경로를 깨지 않게)"""',
            '    return quote(str(value), safe="")',
        ]
    return lines


def render_py_http_contract(
    contract: TaskContract,
    plan: HiddenPlan,
    manifest: TemplateManifest,
    audience: Literal["hidden", "public"] = "hidden",
) -> GeneratedFile | None:
    """audience=hidden: 숨은 케이스 도우미(grading/cases/contract.py — 케이스 범위·테이블·peak·세기). public: 공개 테스트 도우미
    (public_tests/contract.py — 공개 몫 행·맞춘 시드 행 수·날짜 값, 동시 요청·테이블 없음)."""
    rule = manifest.hidden_helper if audience == "hidden" else manifest.public_helper
    if rule is None:
        return None
    hidden = audience == "hidden"
    who = "숨은 케이스" if hidden else "공개 테스트"
    out = _Out()
    names = {m.entity_id: m.name for m in contract.entities}
    if hidden:
        out.section(
            "케이스별 데이터 범위: 계약 시드에 반드시 있는 행, 다른 케이스·지원자 테스트(작은 id)와 겹치지 않는다"
        )
        per_case: dict[str, list] = {}
        for r in allocate_rows(contract, plan).ranges:
            per_case.setdefault(r.case_id, []).append(r)
        for case_id, rs in per_case.items():
            for r in rs:
                prefix = (
                    case_id.upper()
                    if len(rs) == 1
                    else f"{case_id.upper()}_{_const(names.get(r.entity_id, r.entity_id))}"
                )
                init = ", ".join(f"{k}={v}" for k, v in r.initial.items())
                out.lines.append(
                    _line(
                        f"# {case_id.upper()} {names.get(r.entity_id, r.entity_id)} id {r.first}~{r.last} ({r.rows}행"
                        + (f", 처음 {init}" if init else "")
                        + (", 버스트 — 요청마다 FIRST + index" if r.burst else "")
                        + ")"
                    )
                )
                out.lines += [
                    f"{prefix}_FIRST = {r.first}",
                    f"{prefix}_LAST = {r.last}",
                    f"{prefix}_ROWS = {r.rows}",
                ]
                out.export(f"{prefix}_FIRST", f"{prefix}_LAST", f"{prefix}_ROWS")
    else:
        out.section(
            "공개 테스트 몫 행: 계약 시드에 반드시 있고 처음 값이 이름대로, 숨은 케이스·지원자 테스트와 겹치지 않는다 — "
            "테스트 함수마다 서로 다른 id 를 쓴다 (테스트끼리 같은 DB 를 함께 쓰고 순서는 정해지지 않음)"
        )
        for k, ids in public_rows(contract, plan).items():
            name = out.const(_ident(k))
            out.lines.append(
                f"{name} = ({', '.join(str(i) for i in ids)}{',' if len(ids) == 1 else ''})"
            )
        counts = seed_counts(contract)
        if counts:
            out.section(
                "맞춘 시드 행 수: 시드 SQL 이 넣은 직후의 값 (공개 몫·숨은 케이스·지원자 몫 포함). 목록 전체 건수는 이 값으로 단언한다 — "
                "계약 글의 개수는 코드가 행을 덧붙이기 전 값이라 다를 수 있다. 목록에 건수 한도가 있으면 min(이 값, 한도). "
                "다른 테스트가 요청으로 그 값의 행을 더하거나 바꿀 수 있으면 전체 건수 대신 이 테스트의 행이 있는지만 본다"
            )
            for c in counts:
                out.lines.append(f"{out.const(_ident(c.const))} = {c.rows}  # {_line(c.label())}")
    _state_lines(out, contract)
    fns = api_functions(contract)
    sigs = {e.endpoint_id: _signature(e, name) for e, name in fns}
    _header_lines(out, contract, sigs, audience)
    _key_lines(out, contract)
    if not hidden:
        _time_lines(out, contract, plan)
    tables = contract_tables(contract, manifest.naming.table) if hidden else {}
    if tables:
        out.section(
            "계약 테이블 이름 (오류 주입 db.fail_commit·db.fail_statement 에는 이 이름을 그대로)"
        )
        for eid, t in tables.items():
            out.tables[eid] = out.const(f"TABLE_{_const(names[eid])}")
            out.lines.append(f"{out.tables[eid]} = {_lit(t)}")
    out.section(
        "계약 API — 경로·메서드는 계약 그대로. 200 본문은 <함수>_body(응답) 로 계약 모양(목록·객체)대로 읽는다"
    )
    for e, _ in fns:
        _api_lines(out, e, sigs[e.endpoint_id])
    if hidden:
        _count_lines(out, contract, manifest, sigs)
        _peak_lines(out, manifest, plan)
    private = _private_lines(out)
    head = [
        f'"""이 과제의 공개 계약에서 빌드 파이프라인이 만든 도우미 — 손으로 고치지 않는다. {who}가 import 한다 (`from {rule.package}.contract import …`).',
        "",
        (
            "id·경로·요청 헤더 값·응답 파싱·동시 요청 시간 한도를 직접 쓰지 말고 아래 상수·함수를 쓴다."
            if hidden
            else "id·경로·요청 헤더 값·응답 파싱을 직접 쓰지 말고 아래 상수·함수를 쓴다."
        ),
        '"""',
        "",
        "from __future__ import annotations",
        "",
    ]
    std: list[str] = []
    if out.uuid:
        std.append("import uuid")
    if out.abc:
        std.append(f"from collections.abc import {', '.join(sorted(out.abc))}")
    if out.typing:
        std.append(f"from typing import {', '.join(sorted(out.typing))}")
    if parse := [n for n, used in (("quote", out.quote), ("urlencode", out.urlencode)) if used]:
        std.append(f"from urllib.parse import {', '.join(parse)}")
    third = ["import httpx"] if out.httpx else []
    harness = (
        [
            f"from harness.grader import {', '.join(sorted(out.harness, key=lambda n: (not n.isupper(), n.lower())))}"
        ]
        if out.harness
        else []
    )
    imports = [*std, *([""] if std and (third or harness) else []), *third, *harness]
    body = [
        *head,
        *imports,
        "",
        "__all__ = [",
        *(f"    {_lit(n)}," for n in out.names),
        "]",
        *out.lines,
        *private,
    ]
    return GeneratedFile(path=rule.path, content="\n".join(body).rstrip("\n") + "\n")
