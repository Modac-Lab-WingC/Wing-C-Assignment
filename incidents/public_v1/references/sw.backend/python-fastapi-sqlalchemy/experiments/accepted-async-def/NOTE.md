# 실험: accepted 를 async def 엔드포인트로

accepted 와 코드가 같고(요청당 커넥션 1개) 상태 변경 엔드포인트만 `async def` 로 바꿨다. naive-async-def 에서 본
"이벤트 루프가 막혀 `get_db` 종료(커넥션 반납)가 실행되지 못하는" 현상이 요청당 1개 설계에서도 생기는지 본다.
