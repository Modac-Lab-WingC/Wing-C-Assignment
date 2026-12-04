# {{title}}

{{scenario}}

## 요구 사항

{{requirements}}

## 공개 수용 기준

{{acceptance_public}}

## API 계약

{{contract}}

## 제출물

{{deliverables}}

## 코드 구조

- Python 3.11 · FastAPI 0.162 · SQLAlchemy 2.1 · psycopg 3 · PostgreSQL 16 · pytest (의존성은 `pyproject.toml` 의 것만 — 바꾸지 않는다)
- 애플리케이션 코드는 `app/` 아래, 진입점은 `app.main:app`. 테이블은 `db/schema.sql`, 처음 데이터는 `db/seed.sql` — 앱이 시작할 때 public 스키마를 비우고 이 둘을 적용한다.
- **엔드포인트는 동기 `def` 로, DB 는 동기 SQLAlchemy `Session` 으로 쓴다** (`db: Session = Depends(get_db)` · `SessionLocal`). 채점 환경의 조건이다 —
  `async def` 엔드포인트와 비동기 엔진(`AsyncSession`)은 쓰지 않는다.
- `app/db.py`(엔진·세션)·`tests/conftest.py`·`tests/local_postgres.py`(테스트용 DB)·`pyproject.toml`·`uv.lock` 은 바꾸지 않는다 (채점 때 원본으로 되돌린다).

## 실행

```bash
uv sync                          # 의존성 (이미 설치돼 있으면 생략)
python -m pytest -q              # 테스트 — 일회용 PostgreSQL 을 스스로 띄우고 끝나면 지운다
python -m tests.local_postgres   # 서버 실행 (일회용 PostgreSQL, http://127.0.0.1:8000 — Ctrl+C 로 끝낸다)
```

- 테스트·서버 실행에는 PostgreSQL 16 실행 파일(`initdb`·`pg_ctl`)이 필요하다 — 제공된 환경에는 들어 있다. 다른 곳에서는 PostgreSQL 16 을 설치하거나
  `PG_BIN` 에 그 bin 폴더를 준다.
- 이미 떠 있는 PostgreSQL 을 쓰려면 `DATABASE_URL=postgresql+psycopg://사용자:비밀번호@호스트:5432/DB이름` 을 준다 —
  **앱이 시작할 때 그 DB 의 public 스키마를 비우고 다시 만든다.** 그때 서버는 `uvicorn app.main:app` 으로 띄운다.

## 채점 방법

채점 때 이 계약을 기준으로 한 HTTP 테스트가 추가로 실행된다. 위 형식과 시드 데이터는 바꾸지 않는다.

## 진행 방식

{{process}}
