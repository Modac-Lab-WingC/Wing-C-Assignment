# hidden/cases — 과제별 숨은 테스트 자리

이 폴더는 템플릿에서 비어 있다. 과제마다 `gen_hidden` 이 쓴 케이스(오버레이 `kind=hidden`)가 채점용 이미지 조립 때 `grading/cases/` 로 들어온다
(`docs/design/spec-to-code.md` §4, `manifest.yaml` 의 `hidden_layout`).

규칙
- 파일 `test_<케이스 id>_<이름>.py`, 케이스 하나 = 파일 하나. 하네스는 `from harness.grader import …`, 계약 도우미는 `from cases.contract import …`.
  공개 계약(HTTP)으로만 판정한다 — `app`·`tests`·`sqlalchemy`·`psycopg` 를 import 하지 않는다.
- 운영 조건·지연·주입 값은 코드에 박지 않고 `params` 로 읽는다 (값은 HiddenPlan → `grading/grader-params.json`).
- 지연·오류 주입은 `db` 로만 하고 `finally` 에서 `db.reset()` 을 부른다 (커밋 오류는 `with db.fail_commit(…)` 블록).
- 동시 요청은 `Burst.rounds`·`Burst.fire`(또는 도우미 `peak`), 진단 줄은 `diag` / `Burst.summary` (판정에는 쓰지 않음).
- 단언 메시지에 의도한 실패 사유를 `reason("<code>", …)` 로 붙인다. 코드는 `manifest.yaml` 의 `failure_reasons` 안의 것만.
- 하네스(`grading/harness/`)·자체 점검(`grading/selftest/`)은 고치지 않는다 (잠김).
