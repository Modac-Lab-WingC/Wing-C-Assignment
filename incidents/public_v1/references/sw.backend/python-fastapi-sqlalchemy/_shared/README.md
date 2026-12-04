# 배송 상태 변경 감사 기록 추가

> 제한 시간 **60분** · Python 3.11 · FastAPI (SQLAlchemy 2, PostgreSQL 16)

## 상황

가상 물류 회사 '한결물류'의 배송 관리 서비스에는 배송 건의 상태를 바꾸는 API(`PATCH /deliveries/{id}/status`)가 있다.
최근 고객사 감사에서 "누가 언제 어떤 상태로 바꾸려 했는지, 성공했는지"를 남겨 달라는 요구가 나왔다.
특히 상태 변경이 규칙 위반이나 오류로 실패해도 **그 시도 기록은 남아야** 한다는 조건이 붙었다.
기존 상태 변경 API 의 동작은 그대로 둔 채, 감사 기록을 남기는 기능과 조회 API 를 추가한다.
설정을 바꿔야 한다면 근거와 함께 설계 메모에 적는다.

## 요구사항

- **r1** 상태 변경 요청마다 감사 기록(요청자, 시각, 이전 상태, 요청한 상태, 결과)을 남긴다.
- **r2** 상태 변경이 실패해 롤백되더라도 그 요청의 감사 기록은 남아야 한다.
- **r3** 배송 건별 감사 기록을 최신순으로 조회하는 API 를 추가한다.
- **r4** 기존 상태 변경 API 의 요청·응답 형식은 바꾸지 않는다.

## 수용 기준

- 성공한 상태 변경 1건 → 감사 기록 1건 (결과: 성공).
- 상태 전이 규칙 위반으로 실패한 요청 1건 → 감사 기록 1건이 남는다.
- 조회 API 는 배송 건 하나의 기록을 최신순으로 돌려준다.
- 기존 상태 변경 API 테스트가 그대로 통과한다.

## 제출물

1. 감사 기록 기능과 조회 API 구현 (핵심 코드)
2. 테스트 — 위 수용 기준을 확인하는 것
3. 설계 메모 `DESIGN.md` (저장소 루트) — 감사 기록을 어떤 트랜잭션·커넥션 사용 방식으로 남겼는지와 그 근거,
   AI 에 맡긴 부분과 직접 판단한 부분

AI 도구를 써도 된다.

## API 계약

채점 때 이 계약을 기준으로 한 HTTP 테스트가 추가로 실행된다. 아래 형식과 시드 데이터는 바꾸지 않는다.

### `PATCH /deliveries/{id}/status` (기존, 그대로 유지)

- 헤더 `X-Actor`: 요청자 (필수) · 본문 `{"status": "SHIPPED"}`
- `200` → `{"id": 1, "trackingNo": "HG00000001", "status": "SHIPPED"}`
- `409` (전이 규칙 위반) → `{"code": "INVALID_TRANSITION", "message": "..."}`
- `404` (없는 배송 건) → `{"code": "DELIVERY_NOT_FOUND", "message": "..."}`

### `GET /deliveries/{id}/audits` (신규)

- `200` → 그 배송 건의 감사 기록 배열, **최신순**
- 원소마다 최소한 다음 필드를 담는다. 필드를 더 넣어도 된다.

  | 필드 | 형식 |
  |---|---|
  | `actor` | 문자열 — `X-Actor` 값 |
  | `fromStatus` | 요청 시점의 상태 (알 수 없으면 `null`) |
  | `toStatus` | 요청한 상태 |
  | `result` | `"SUCCESS"` 또는 `"FAILURE"` |
  | `createdAt` | ISO-8601 시각 |

## 코드 구조

| 위치 | 내용 |
|---|---|
| `app/delivery_status_router.py` · `app/delivery_status_service.py` | 상태 변경 API·서비스 |
| `app/status_policy.py` | 전이 규칙 — `CREATED→READY/CANCELED`, `READY→SHIPPED/CANCELED`, `SHIPPED→DELIVERED` |
| `app/point/` | 고객 포인트 사용과 이력 기록 |
| `app/config.py` | 애플리케이션 설정 |
| `app/db.py` | DB 엔진·세션 |
| `db/schema.sql` · `db/seed.sql` | 로컬·테스트용 스키마와 시드 (앱이 시작할 때 적용) |
| `docs/audit_schema.sql` | 감사 기록 테이블 초안 (아직 적용되지 않음) |
| `tests/test_delivery_status_api.py` | 기존 상태 변경 API 테스트 |

### 시드 데이터

배송 건 `1`~`500` 이 모두 `READY`(출고 대기) 상태로 들어 있다.
직접 쓰는 테스트는 `1`~`100` 번을 쓴다. `101` 번 이후는 채점용으로 비워 둔다.

## 실행

```bash
# 로컬·테스트용 PostgreSQL 16 (접속 정보가 다르면 환경 변수 DATABASE_URL — .env.example 참고)
docker run -d --rm --name delivery-pg -p 5432:5432 \
       -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=delivery postgres:16

uv sync                                   # 의존성 설치
uv run pytest                             # 테스트
uv run uvicorn app.main:app --port 8080   # http://localhost:8080 (시작할 때 DB 초기화)

curl -X PATCH localhost:8080/deliveries/1/status \
     -H 'Content-Type: application/json' -H 'X-Actor: ops-kim' \
     -d '{"status":"SHIPPED"}'
```

Python 3.11, [uv](https://docs.astral.sh/uv/), Docker(또는 Podman)만 있으면 된다.

## 진행 방식

- 요구사항에 대해 진행자에게 **최대 2번** 질문할 수 있다.
- 저장소에 없는 다음 자료는 진행자에게 요청하면 받을 수 있다.
  - 출고 마감 시간대 요청 지표
  - 커넥션 풀 대시보드 (평시)
  - DB 서버 자원 지표
