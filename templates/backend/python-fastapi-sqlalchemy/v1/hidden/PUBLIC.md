# 공개 테스트 작성용 (backend/python-fastapi-sqlalchemy v1)

P1 내부 문서다 (`gen_public` 입력에 들어감). 채점용 이미지에만 있고 응시용 이미지에는 없다.

공개 테스트는 **공개 수용 기준(p\*)이 지켜지는지**를 확인하는 기능 테스트다. 시작 코드·참조 구현이 이 테스트를 보고 맞춘다(테스트 먼저).
숨은 요구(운영 조건·동시성·저장 실패)는 시험하지 않는다 — 그건 숨은 테스트 몫이다.

## 케이스 파일

- 위치 `public_tests/test_<pt id>_<이름>.py`. **계약의 공개 테스트(pt\*) 하나 = 파일 하나**, 테스트 함수 이름·모듈 설명(docstring) 첫 줄에 pt id(`pt1` …)와 확인할 내용.
- import 는 하네스(`from harness.grader import send, get, parse_time, await_until`), **이 과제의 공개 도우미(`from public_tests.contract import …`)**,
  pytest·표준 라이브러리만. 공개 도우미는 빌드 파이프라인이 계약에서 만든다 (이 문서 끝에 소스가 붙는다 — 이름은 그 소스가 기준, `contract.py` 는 쓰지 않는다):
  공개 테스트 몫 행 상수(`PUBLIC_<엔티티>_<처음 값>` — id 튜플), 맞춘 시드 행 수(`SEED_<엔티티>_ALL` 등 — 목록 전체 건수는 계약 글의 개수 대신 이 값),
  처음 값별 다음 상태(`NEXT_OK_<엔티티>_<처음 값>` 허용 · `NEXT_BAD_…` 거절 — 계약 state 칸에서), 계약 API 호출 함수(snake_case — 경로 변수 → `headers` →
  `body`, 쿼리는 키워드)와 200 본문을 계약 모양대로 읽는 `<함수>_body(응답)`, 요청 헤더 값(`HEADER_…_OK`·`ok_headers()`), 경로 키 값 `<칸>_of(row)`,
  공개 몫 행의 날짜·시각 실제 값 `<엔티티>_<칸>_of(row)`. **id·경로·응답 파싱·헤더 값을 손으로 쓰지 않는다.**
- 지원자 구현(`app…`)·지원자 테스트(`tests…`)를 import 하지 않고 DB 를 직접 읽지 않는다 — 공개 계약(HTTP)으로만 판정한다.
- 테스트 함수는 보통 함수(`def test_…`)로 쓴다.

## 하네스에서 쓰는 것

- `send(method, path, headers=None, body=None)` · `get(path, headers=None)` → `httpx.Response` (`r.status_code` · `r.json()`) — 앱은 하네스가 띄운다.
- `parse_time(값)`(형식이 틀리면 None) · `await_until(poll, done)`(기록이 나타날 때까지 잠깐 기다릴 때).

## 판정 규칙

- **기대 결과는 계약에서만**: 응답 상태 코드는 계약 `responses` 에 있는 것, 본문 필드·목록 모양은 계약 그대로, 상태를 가르는 규칙은 계약의
  전이 규칙 그대로 — 보낼 다음 상태는 `NEXT_OK_…`(성공)·`NEXT_BAD_…`(거절 코드) 상수로 (전이를 짐작하지 않는다). 계약에 없는 조건(응답 시간·로그 등)을 요구하지 않는다.
- **기록이 남는지는 계약의 조회 API 로** 확인한다 (DB 를 직접 읽지 않는다).
- 테스트 함수마다 **서로 다른 행**(`PUBLIC_…[0]`, `[1]`, `[2]`)을 쓴다 — 테스트끼리 같은 DB 를 함께 쓰고 순서는 정해지지 않는다. 행의 처음
  값은 상수 이름대로만 가정한다.
- 동시 요청(`Burst`·`peak`), DB 지연·오류 주입(`db`), 조절값(`params`)을 쓰지 않는다 — 숨은 요구 영역이다. 실패 사유(`reason`)도 붙이지 않는다.

## 예시 (모양만)

```python
"""pt1 상태를 바꾸면 기록이 최신순으로 남는다"""

from __future__ import annotations

from public_tests.contract import (
    NEXT_OK_ITEM_READY,
    PUBLIC_ITEM_READY,
    get_items_item_id_history,
    get_items_item_id_history_body,
    ok_headers,
    patch_items_item_id_status,
)


def test_pt1_successful_change_is_recorded() -> None:
    item_id = PUBLIC_ITEM_READY[0]
    r = patch_items_item_id_status(item_id, ok_headers(), {"status": NEXT_OK_ITEM_READY})
    assert r.status_code == 200
    rows = get_items_item_id_history_body(get_items_item_id_history(item_id))
    assert rows and rows[0]["item_id"] == item_id
    assert rows[0]["result"] == "SUCCESS"
```
