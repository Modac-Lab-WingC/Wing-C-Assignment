# 실험: FastAPI BackgroundTasks 로 감사 기록

상태 변경은 accepted 의 서비스(커밋·롤백으로 끝냄)를 쓰고, 감사 기록은 `BackgroundTasks.add_task` 로 응답 뒤 새 세션에서
남긴다. 실패 응답은 예외 대신 `JSONResponse` 를 돌려줘 작업이 버려지지 않게 했다. 응답 모델을 만들 때 만료된 ORM 객체를
읽어 요청 세션이 커넥션을 다시 빌리는데, `Depends(get_db)` 의 종료(닫기)는 응답 전송·백그라운드 작업 **뒤**에 돈다.
