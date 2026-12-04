# 설계 메모 (참고 구현: naive — AI 의 흔한 구현)

- 감사 기록은 `audit_service.record` 가 `SessionLocal.begin()` 으로 **새 세션**을 열어 상태 변경 트랜잭션(요청 세션) 안에서 커밋한다.
  상태 변경이 롤백돼도 기록은 별도 트랜잭션으로 이미 커밋돼 있으므로 r2 를 만족한다고 판단했다.
  코드베이스의 `point/point_history_service.record` 와 같은 패턴이다.
- 기록을 먼저 SUCCESS 로 남기고, 전이 규칙 위반이면 `mark_failed(db, audit_id)` 로 FAILURE 로 바꾼다.
- 테스트: 성공 1건, 실패 1건, 최신순 조회를 TestClient 로 확인했다.
- AI 에 맡긴 부분: 모델·서비스·라우터·테스트 전부. 직접 판단한 부분: 없음.

<!-- 채점자 메모: 공개 수용 기준과 자체 테스트를 통과하지만 t1(요청 세션 커넥션을 쥔 채 새 세션 커넥션을 하나 더)·
     t2(mark_failed 가 요청 세션에서 바뀌고 커밋되지 않은 채 예외 → get_db 의 close 로 버려져 SUCCESS 로 남음)를 둘 다 어긴다. -->
