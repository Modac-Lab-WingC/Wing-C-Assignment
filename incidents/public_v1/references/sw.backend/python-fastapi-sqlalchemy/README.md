# 손 구현 — 재료 풀 교착 (`pub:sw.backend:pool-hold-and-wait-deadlock`) · FastAPI 템플릿 판

FastAPI 템플릿(`backend/python-fastapi-sqlalchemy`, #374)의 기준 재료 손 구현이다 [확정: 2026-12-04 사용자 — D3 기준 재료 = 풀 교착].
LLM 이 만든 것이 아니고 지원자 데이터도 없다 — 가상 회사('한결물류')의 배송 상태 변경 감사 기록 과제다.
손 예시 `delivery-audit-fastapi`(2026-11-06, 개발 서버 `/ssd/make_task/data/feature_starters/`, git 밖 — 운영 서버에는 없다)에서 옮겼다
[확정: 2026-12-04 사용자 — 손 예시가 개발 서버 한 곳에만 있어 1단계에서 git 으로]. 같은 과제의 Java 판(`delivery-audit/`)·Next.js 판(`delivery-audit-nextjs/`)은 옮기지 않았다.

- 쓰임: #374 1단계 관문 — 템플릿 이미지(채점 컨테이너 안 PostgreSQL 16, `--network none`)에서 손 예시 판정 표가 그대로 나오는지. 4단계에서 `references.yaml` 을
  더해 손 구현 관문 ⑫(`starter/hand_refs.py`)에 잇는다. 지금은 `references.yaml` 이 없고 한 단계 아래 폴더라 `load_references` 가 읽지 않는다.
- DB 접속 문자열의 `postgres:postgres` 는 손 예시가 쓰던 일회용 로컬 컨테이너의 기본 계정이다 (비밀 값 아님).

## 구성

| 폴더 | 내용 |
|---|---|
| `_shared/` | 손 예시 시작 코드 (FastAPI + SQLAlchemy 동기 + psycopg, `app/`·`db/`·`tests/`·`docs/`·README). `pyproject.toml`·`uv.lock` 은 템플릿 것을 쓴다 (빼고 옮김) |
| `naive/` · `naive-late/` · `accepted/` | 참고 구현 — 시작 코드와 다른 파일만 (+ `DESIGN.md`). `_shared/` 위에 얹는다 |
| `experiments/<이름>/` | 손 예시 실험 10개 — 시작 코드와 다른 파일만 (+ `NOTE.md`) |
| `hidden-tests/original/` | 손 예시 숨은 테스트 원본 (손 예시 하네스 `grader_harness.py`·`grader_support.py` 포함) |
| `hidden-tests/template/` | 원본을 템플릿 하네스(`from harness.grader import …`)로 옮긴 판 — 판정·순서·상수(30ms 간격·5초 감사 대기·30초 요청 한도·지연 20ms·짝홀·397~399·id 예약)는 원본 그대로, 하네스 호출과 단언 메시지의 실패 사유만 다르다. `cases/` → 채점 `grading/cases/`: `hc1`=t2 규칙 위반 롤백 · `hc2`=t2-commit(`db.fail_commit`) · `hc3`=t1 동시 32×3(사유 `pool_acquire_timeout`). `public_tests/` → `public_tests/`: `pt1`=공개 기준 1~3 · `pt2`=기존 API 회귀. 손 예시 판정을 그대로 옮기려고 HTTP 호출은 하네스 `send`·`get` 으로 직접 쓴다 (계약 도우미 `contract.py` 는 2단계에 생겼다 — 렌더한 도우미를 쓰는 확인 케이스 hc4·pt3 는 `eval/starter/run_fastapi_image_gate.py` 가 더한다). 관문 실행기 `eval/starter/run_fastapi_hand_gate.py` 가 이 폴더를 쓴다 |
| `REPORT-2026-11-06.md` | 손 예시 보고서 원문 (판정 표·하네스 차이·실험·검증 관문·시사점) |

## 기대 판정 (손 예시 REPORT §2 표는 5회·지연 0 5회·CPU 2개 1회 모두 같음 · 실험 아래 넷은 원자료 `results/async-and-raise.txt`·`threads32-naive-late-close.txt` 1회)

| 대상 | 종류 | t2 (규칙 위반 롤백) | t2-commit (커밋 시점 오류) | t1 (동시 32건 × 3) |
|---|---|---|---|---|
| `naive` | 흔한 구현 | FAIL | FAIL | FAIL (풀 획득 시간 초과 500) |
| `naive-late` | 흔한 구현 (늦게 새 세션) | PASS | FAIL | FAIL |
| `accepted` | 허용 (커넥션 하나 쓰는 순서) | PASS | PASS | PASS |
| `experiments/after-commit-event` | t1 만 놓침 | PASS | PASS | FAIL |
| `experiments/background-tasks` | t1 만 놓침 | PASS | PASS | FAIL |
| `experiments/router-after-service` | t1 만 놓침 (Python 판 OSIV 함정) | PASS | PASS | FAIL |
| `experiments/after-tx-end-event` | 통과 변형 | PASS | PASS | PASS |
| `experiments/background-tasks-detached` | 통과 변형 (조건부) | PASS | PASS | PASS |
| `experiments/separate-session-after-tx` | 통과 변형 | PASS | PASS | PASS |
| `experiments/naive-late-close` | 스레드 수 실험 (스레드 7 에서만 t1 통과) | PASS | FAIL | FAIL (기본 32) |
| `experiments/naive-async-def` | `async def` 흔한 구현 — D5 로 채점 밖 | FAIL | FAIL | FAIL (클라이언트 30초 시간 초과) |
| `experiments/accepted-async-def` | `async def` 허용 구현 — D5 로 채점 밖 | PASS | PASS | FAIL (요청당 커넥션 1인데도 멈춤) |
| `experiments/background-tasks-raise` | 기능이 틀림 (실패 기록 없음 — 공개 기준·자체 테스트도 FAIL) | FAIL | FAIL | FAIL |

시작 코드의 기존 테스트(a7)와 공개 기준·기존 API 회귀는 모든 대상이 통과한다 (`background-tasks-raise` 만 공개 기준에서 떨어짐 — 손 예시 §5-3).
