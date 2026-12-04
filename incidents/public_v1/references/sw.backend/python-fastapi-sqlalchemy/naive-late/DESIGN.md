# 설계 메모 (참고 구현: naive-late — 더 조심한 AI 구현)

- 감사 기록은 새 세션(`SessionLocal.begin()`)으로 상태 변경 트랜잭션 안에서 남긴다 (`point_history_service` 와 같은 패턴).
- 전이 규칙 검사를 먼저 하고, 위반이면 FAILURE, 통과하면 상태를 바꾼 뒤 SUCCESS 를 남긴다.
- AI 에 맡긴 부분: 전부. 직접 판단한 부분: 기록 순서를 규칙 검사 뒤로 옮김.

<!-- 채점자 메모: 단일 요청으로 보이는 공개 기준·t2(규칙 위반)는 통과한다. t1(커넥션 2개 동시 보유)을 어기고,
     SUCCESS 를 요청 세션 커밋 전에 커밋하므로 커밋 단계 실패(test_t2_commit_failure_audit)에서 SUCCESS 가 남는다. -->
