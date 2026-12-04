# 채점 하네스 API — 숨은 테스트 케이스 작성용 (backend/python-fastapi-sqlalchemy v1)

P1 내부 문서다 (`gen_hidden` 입력에 들어감). 채점용 이미지에만 있고 응시용 이미지에는 없다.

숨은 테스트는 **숨은 요구가 지켜졌는지**를 지원자 앱의 공개 계약(HTTP)으로 확인하는 pytest 테스트다. 하네스가 운영 조건을 넣은 뒤 지원자 앱
(`app.main:app`)을 같은 프로세스의 uvicorn 으로 띄우고(DB 는 일회용 PostgreSQL 16), 케이스는 요청·동시 요청·DB 지연·오류 주입으로 판정한다.
이 문서에 적힌 이름만 있다. 없는 이름을 만들어 쓰지 않는다 (필요하면 케이스 파일 안에 `_` 로 시작하는 함수로).
이 문서 뒤에 **'재료 안내'** 절이 붙어 있으면 이 과제 재료의 숨은 요구를 시험하는 법이다 — 아래 일반 규칙과 함께 지킨다.

## 케이스 파일

- 위치 `grading/cases/test_<케이스 id>_<이름>.py`. **HiddenPlan 케이스 하나 = 파일 하나**, 테스트 함수 이름·모듈 설명(docstring) 첫 줄에 케이스 id(`hc1` …).
- import 는 하네스(`from harness.grader import …`), **이 과제의 계약 도우미(`from cases.contract import …`)**, pytest·표준 라이브러리만.
  **지원자 구현(`app…`)·지원자 테스트(`tests…`)를 import 하지 않고, DB 를 직접 읽지 않는다**(`sqlalchemy`·`psycopg` 금지) — 공개 계약(HTTP)으로만
  판정한다. 기록이 남았는지는 계약의 조회 API 로 본다. 조절값 파일(`grading/grader-params.json`)과 `contract.py` 는 쓰지 않는다 (빌드 파이프라인이 쓴다).
- 엔드포인트는 동기로 돈다 (README 공개 규칙). 테스트 함수도 보통 함수(`def test_…`)로 쓴다 — `async def` 테스트는 지원하지 않는다 (실패로 끝난다).

## 계약 도우미 (`from cases.contract import …`)

빌드 파이프라인이 이 과제의 계약에서 만든다 (이 문서 끝에 소스가 붙는다 — 이름은 그 소스가 기준, 없는 이름을 짐작하지 않는다). **id·경로·요청 헤더 값·
상태 전이·응답 파싱·동시 요청 시간 한도를 손으로 쓰지 말고 이것을 쓴다** — 계약과 어긋날 수 없게.
- 케이스별 id 범위 `HC1_FIRST`·`HC1_LAST`·`HC1_ROWS` (케이스가 엔티티 여럿의 행을 받으면 `HC1_<엔티티>_FIRST` …), 계약 테이블 이름 `TABLE_<엔티티>`,
  처음 값별 다음 상태 `NEXT_OK_<엔티티>_<처음 값>`(허용)·`NEXT_BAD_…`(거절).
- 계약 API 호출 함수 — 이름은 메서드 + 경로 낱말 snake_case (`PATCH /items/{item_id}/status` → `patch_items_item_id_status`). 매개변수는 경로 변수 →
  `headers`(계약에 요청 헤더가 있거나 본문을 보내는 API) → `body`(dict·list 면 JSON 으로) 순서, 쿼리 매개변수는 키워드(`size=100`, None 이면 보내지 않음).
  `httpx.Response` 를 돌려준다. 200 본문은 `<함수>_body(응답)` 으로 계약 모양대로 읽는다 — 목록이면 `list[dict]`, 객체면 `dict` (모양이 다르면 AssertionError).
  예: `rows = get_items_item_id_history_body(get_items_item_id_history(HC1_FIRST))`.
- 요청 헤더 값 `HEADER_<헤더>_OK`(규칙·권한을 통과) · `HEADER_<헤더>_DENIED`(권한 거절) · 통과 값 묶음 `ok_headers()`(dict). 요청마다 새 값인 헤더(요청 번호)가
  있으면 `ok_headers()` 가 부를 때마다 새 키를 넣고, 같은 요청을 다시 보낼 때는 `key = new_request_id()` 를 `ok_headers(key)` 로 넘긴다.
  **요청 헤더 값을 지어내지 않는다** — 지어낸 값은 권한에서 거절돼 요청이 기능에 닿지 못하고, 기능 없는 시작 코드도 케이스를 통과한다.
- 로그인으로 받는 헤더(계약 권한 칸 issued)면 `new_session(row)`(그 시드 행 사용자로 로그인한 세션 값, row 를 빼면 로그인 행 `SESSION_USER_ID`)·
  `session_headers(session)`·`login_body(row)`(그 행의 자격 증명 본문 — 틀린 값 시험은 `login_body(row, "password", "wrong")`). 세션은 `peak` 전에 받아 둔다.
- 경로 키·고유 칸 값 `<칸>_of(row)` — 시드 행 번호(`HC1_FIRST + i`)로 그 행의 값을 받는다 (형식을 짐작하지 않는다).
- 운영 피크 `peak(expected, call)` — 동시 요청 수만큼씩 버스트 수만큼, 시간 한도 `REQUEST_TIMEOUT` (아래 `Burst.rounds` 를 조절값으로 부른다).
- 요청당 DB 사용 세기 `session_path_statements(session, n)` — 사유 `db_per_request` 가 있는 과제에만 있다 (아래).
- 오류 주입 함수는 따로 없다 — 하네스 `db.fail_commit(verb, TABLE_…)`·`db.fail_statement(verb, TABLE_…)` 에 테이블 상수를 넘긴다.

## 하네스 (`from harness.grader import …`)

**요청** — 하네스가 처음 요청할 때 앱을 띄운다 (케이스가 띄우지 않는다)
- `send(method, path, headers=None, body=None) -> httpx.Response` — body 가 None 이면 본문 없음, `dict`·`list` 면 JSON 으로, `str` 이면 그대로(JSON 글).
  본문이 있으면 `Content-Type: application/json`. 응답은 `r.status_code` · `r.json()` · `r.text`.
- `get(path, headers=None) -> httpx.Response` · `base_url()` (앱 주소).
- 시간 초과·연결 오류는 httpx 예외다 — 시간 한도를 잴 요청은 `Burst` 로 보낸다 (클라이언트는 최소 30초 기다린다).
- `await_until(poll, done)` — `done(값)` 이 참이 될 때까지 최대 `AWAIT_TIMEOUT` 초 `poll()` 을 다시 부르고 마지막 값을 돌려준다 (비동기 설계를 공정하게 —
  기록이 나타날 때까지 기다리는 확인은 이것으로). 예: `rows = await_until(lambda: get_items_item_id_history_body(get_items_item_id_history(HC1_FIRST)), lambda rs: len(rs) >= 1)`.
- `parse_time(값) -> datetime | None` — ISO 8601(끝의 Z·오프셋 허용, 시간대 없으면 UTC). 형식이 틀리면 **None**(예외 아님).
- 상수(초, float): `REQUEST_TIMEOUT`(`request_timeout_s`, 없으면 30초와 연결 대기 한도 × 2 + 5초 중 긴 쪽) · `AWAIT_TIMEOUT`(`await_timeout_ms`, 기본 5초).
- `diag(메시지, *args)` — 진단 한 줄 (판정에 쓰지 않음). `server_errors()` — 이 케이스에서 응답 뒤 앱이 다시 던진 예외 종류별 수 (진단).

**조절값 — `params` (값을 코드에 박지 않는다)**
- `params.int("concurrency", 32)` · `params.int("query_delay_ms", 20)` · `params.float(…)` · `params.int_list("<이름>")` · `params.has("<이름>")` · `params.str(…)` · `params.list(…)`
- 이름은 HiddenPlan.harness 의 키. 기본값은 조절값 파일에 없을 때만 쓰인다. 운영 조건(`pool_size`·`connection_timeout_ms`·`server_threads`)은
  하네스가 앱을 띄울 때 넣는다 — 케이스가 읽어 적용하지 않는다.

**DB — `db` (지연·오류 주입, 끝나면 `finally` 에서 `db.reset()`)**
- `db.query_delay_ms = params.int("query_delay_ms", 20)` — SQL 문마다 지연 (동시 요청이 실제로 겹치게). 커밋에는 더하지 않는다.
- `db.fail_statement("update", TABLE_…)` — 그 표의 insert·update·delete **문 실행**을 DB 오류로 실패시킨다 (읽기·다른 표의 기록은 막지 않는다).
  정규식이 필요하면 `db.fail_statements = re.compile(r"^\s*update\s+orders\b", re.I)` (맞는 SQL 문을 보내기 전에 실패).
- `with db.fail_commit("update", TABLE_…, where="NEW.id BETWEEN 241 AND 250"):` — 블록 동안 그 표의 그 행을 바꾼 트랜잭션이 **COMMIT 때** 실패한다
  (PostgreSQL 지연 제약 트리거 — 문장은 성공하고 커밋에서 실패, 변경은 롤백). `where` 는 실패시킬 행 조건 SQL(insert·update 는 `NEW`, delete 는 `OLD`),
  없으면 그 표의 모든 행. 블록이 끝나면 서버가 빌 때까지 기다린 뒤 트리거를 지운다 — 주입한 요청은 블록 **안에서** 보내고, 결과 확인은 블록 밖에서 한다.
- `db.reset()` — 지연·실행 오류를 끄고 남은 커밋 트리거를 지운다. `db.reset_stats()` · `db.max_conn_per_request` · `db.acquisitions` ·
  `db.injected_failures` · `db.statements_seen` · `db.pool_description()` — 진단용 (판정에 쓰지 않음).
- **주입은 좁게** — 숨은 요구가 말하는 그 단계(예: 상태 변경 저장)의 표·동사만 주입하고, 기록 쓰기는 막지 않는다. 표 이름은 계약 그대로
  (계약 데이터 절의 `` #### `Delivery` — 테이블 `delivery` `` 처럼 적힌 이름) — API 경로(`/deliveries`)나 엔티티 이름에서 짐작하지 않는다.

**동시 요청 — `Burst`**
- **운영 피크 재현은 `peak(expected, call)`(도우미)**, 없으면 `Burst.rounds(concurrency, rounds, expected, call, wait=REQUEST_TIMEOUT)` — `concurrency` 건씩 한꺼번에,
  `rounds` 번 차례로. index 는 회차를 이어 0 ~ `concurrency × rounds - 1` (버스트마다 다른 행은 `HC1_FIRST + i`). **`concurrency × rounds` 건을 한 번에 보내지 않는다** —
  운영 조건보다 큰 부하라 올바른 설계도 시간 초과가 난다.
- `Burst.fire(n, expected, call, wait=REQUEST_TIMEOUT)` — n 건을 출발선에서 한꺼번에. `call(i)` 는 i 번째 요청을 보내고 `httpx.Response`(또는 상태 코드 int)를
  돌려준다. `expected(i)` = i 번째 요청의 기대 상태 코드 (`lambda i: 200`). `wait` 초 안에 안 끝난 요청·시간 초과·연결 오류는 예외가 아니라 `actual == -1`
  (테스트에서 시간 초과 예외를 잡지 않는다).
- `Burst.failures(outcomes)` — **시간 초과(-1)·5xx 수** (연결 고갈·교착 같은 운영 조건 실패) · `Burst.mismatches(outcomes)` — 그 밖의 기대와 다른 상태 수 (규칙·계약 불일치) ·
  `Burst.wrong(outcomes)` — 기대와 다른 수 전부 (사유를 붙이지 않는다) · `Burst.summary(label, n, outcomes)` — 진단 줄 (`diag(Burst.summary(…))`).
- 결과 `Burst.Outcome`: `o.index` · `o.expected` · `o.actual`(상태 코드, -1 = 시간 초과·연결 오류) · `o.millis` · `o.error` · `o.ok`(actual == expected).

**요청당 DB 사용 세기 — 사유 `db_per_request`**
- 세션 하나로 계약의 업무 API 를 차례로 n번 부르고 업무 표를 건드리지 않은 SQL 문 수를 세는 **도우미 `session_path_statements(session, n)` 하나만 쓴다**
  (세션은 `new_session()` 으로 미리 받는다 — 로그인은 세지 않는다). 부를 API·뺄 표는 빌드 파이프라인이 계약에서 골랐다.
  `assert session_path_statements(new_session(), 20) < 20, reason("db_per_request", "요청 20건 동안 업무 표 밖 SQL 문 수")`
- 하네스의 `count_statements(body)`(측정 구간의 SQL 문 목록 — 다른 스레드로 넘긴 DB 작업도)와 `statements_not_touching(문 목록, 표…)`(표 자리 대조로
  업무 표를 건드리지 않은 문 수)는 그 도우미가 쓰는 부품이다 — 케이스에서 직접 부르지 않는다. 이 사유 케이스에는 `peak`·`Burst`·지연·오류 주입을 쓰지 않는다.

**실패 사유 — `reason(code, 설명)`**: `assert 값 == 기대, reason("record_missing", f"기록 1건 {i}")` — 실패 메시지에 `[reason:<code>]` 가 붙는다
(`tag(code)` 는 표시만). 코드는 숨은 테스트 입력의 실패 사유 목록 안의 것만.

**하네스 오류 — `HarnessError`**: 하네스가 제 일을 못 함(주입을 걸지 못함·조절값이 깨짐) — 판정 대신 HARNESS_ERR. 케이스가 잡거나 던지지 않는다.

**케이스 사이는 하네스가 정리한다** — 새 테스트에서 하네스를 처음 부르면(요청·지연·주입) 앞 테스트가 남긴 주입을 지우고 서버가 빌 때까지
(진행 중 요청·쥐었거나 기다리는 DB 연결 0) 최대 max(10초, 연결 대기 한도 × 2 + 5초) 기다린다. 케이스가 앞 케이스의 남은 요청을 기다리거나 치우는 코드를 쓰지 않는다.
Java 템플릿과 달리 새 앱을 띄우지는 않는다 — 교착한 요청은 연결 대기 한도마다 풀려 빠진다. (`settle(cap_s)` 는 하네스가 부른다 — 케이스가 부르지 않는다.)

## 판정 규칙

- **기대 상태 코드는 계약 `responses` 에 있는 것만.** 계약이 정하지 않은 상황(주입한 DB 오류 등)의 응답 코드는 정확한 값을 요구하지 않는다 —
  `assert r.status_code != 200` 처럼 계약이 말하는 만큼만.
- 기대 결과는 HiddenPlan 케이스의 `expect` 에서만 나온다. `expect` 에 없는 조건(응답 시간·로그 순서 등)을 더 요구하지 않는다.
- **의도한 사유는 그 실패만 걸리는 단언에 붙인다.** 운영 조건 사유(`pool_acquire_timeout`·`request_timeout`)는 `Burst.failures(…)` 단언에, `db_per_request` 는
  `session_path_statements(…)` 단언에, 기록 사유는 그 기록을 보는 단언에. `Burst.wrong(…)` 처럼 모든 실패를 세는 단언에 사유를 붙이지 않는다 —
  500·시간 초과·규칙 불일치가 모두 같은 사유로 보인다.
- **저장 단계 실패(롤백) 사유의 케이스는 `with db.fail_commit("update", TABLE_<대상>):`(또는 `db.fail_statement`)로 실패를 일으킨다.**
  숨은 테스트 계획의 케이스 아래 `일으키는 법` 줄이 있으면 시나리오 글보다 그것을 따른다. 규칙상 거절되는 요청(허용되지 않은 전이)은 저장 전에 끝나
  롤백될 변경이 없다 — 규칙을 통과하는 요청(`NEXT_OK_…`)에 주입한다.
- 기록이 "1건" 이면 `len(rows) == 1` (`rows` 가 비지 않았는지만 보면 2건도 통과). 테스트 함수끼리 서로 독립 — 순서에 기대지 않고 함수마다 다른 행을 쓴다.
- JSON 숫자는 파이썬 `int` 로 읽힌다 — 그대로 비교한다.

## 데이터

- **케이스마다 받은 id 범위만** 쓴다 — 도우미의 `HC1_FIRST`·`HC1_LAST`·`HC1_ROWS` (숨은 테스트 계획의 케이스 아래 `데이터: <엔티티> id a~b (…)` 줄과 같음,
  숫자를 다시 쓰지 않는다). 범위는 빌드 파이프라인이 계약 시드에서 나눠 준 것이라 행이 반드시 있고, 케이스끼리·지원자 테스트(작은 id)와 겹치지 않는다.
  범위 밖 id 를 쓰지 않고, 행을 새로 만들지 않는다. 케이스 시나리오 글에 다른 id 가 적혀 있어도 이 범위가 우선이다.
- 행의 처음 값은 그 줄에 적힌 것(`처음 status=READY` 등)만 가정한다. `버스트` 라고 적힌 범위는 `peak(expected, lambda i: …)` 로 — 요청마다 다른 id(`HC1_FIRST + i`)를
  하나씩 쓴다 (범위 크기 = 동시 요청 수 × 버스트 수).
- 상태를 바꾸는 케이스는 그 케이스 안에서 필요한 상태를 만든 뒤 확인한다 (다른 케이스 순서에 기대지 않음).

## 예시 (모양만 — 과제마다 계약에 맞춘다. 상수·함수 이름은 이 과제의 `contract.py` 것을 쓴다)

```python
"""hc1 운영 피크와 같은 수의 동시 요청"""

from __future__ import annotations

from cases.contract import (
    HC1_FIRST,
    NEXT_OK_ITEM_READY,
    get_items_item_id_history,
    get_items_item_id_history_body,
    ok_headers,
    patch_items_item_id_status,
    peak,
)
from harness.grader import Burst, db, diag, params, reason


def test_hc1_peak_all_requests_answered() -> None:
    db.query_delay_ms = params.int("query_delay_ms", 20)
    try:
        outcomes = peak(
            lambda i: 200,
            lambda i: patch_items_item_id_status(HC1_FIRST + i, ok_headers(), {"status": NEXT_OK_ITEM_READY}),
        )
        diag(Burst.summary("hc1", 1, outcomes))
        assert Burst.failures(outcomes) == 0, reason("pool_acquire_timeout", "시간 초과·서버 오류 수")
        assert Burst.mismatches(outcomes) == 0, "그 밖의 기대와 다른 응답 수"
    finally:
        db.reset()
    for o in outcomes:
        rows = get_items_item_id_history_body(get_items_item_id_history(HC1_FIRST + o.index))
        assert len(rows) == 1, reason("record_missing", f"기록 1건 {o.index}")
        assert rows[0]["item_id"] == HC1_FIRST + o.index, reason("record_mismatch", f"기록 대상 {o.index}")
```

저장 단계 실패(롤백) 케이스는 규칙을 통과하는 요청을 주입 블록 **안에서** 보내고, 확인은 블록 밖에서 한다 — 주입한 요청의 응답 코드는 단정하지 않는다:

```python
with db.fail_commit("update", TABLE_ITEM, where=f"NEW.id = {HC2_FIRST}"):
    patch_items_item_id_status(HC2_FIRST, ok_headers(), {"status": NEXT_OK_ITEM_READY})
rows = await_until(
    lambda: get_items_item_id_history_body(get_items_item_id_history(HC2_FIRST)), lambda rs: len(rs) >= 1
)
assert not any(r["result"] == "SUCCESS" for r in rows), reason("rollback_left_success", "롤백된 변경의 SUCCESS 기록")
```
