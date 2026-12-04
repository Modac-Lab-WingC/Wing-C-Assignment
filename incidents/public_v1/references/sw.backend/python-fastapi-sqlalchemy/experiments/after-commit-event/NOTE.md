# 실험: after_commit / after_rollback 세션 이벤트에서 감사 기록

accepted 와 같은 감사 테이블·조회 API 에, 기록 시점만 SQLAlchemy 세션 이벤트 `after_commit`·`after_rollback` 콜백 +
새 세션으로 바꾼 변형이다 (Java 판 `afterCompletion` + `REQUIRES_NEW` 에 해당). "트랜잭션이 끝난 뒤"를 콜백으로 구현하면
커넥션이 반납됐는지 확인한다. 프로브: `tests/test_connection_probe.py`. 결과는 ../../REPORT.md 참고.
