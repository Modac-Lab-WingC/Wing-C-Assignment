# 실험: BackgroundTasks 를 붙이고 예외를 다시 던지는 형태

background-tasks 와 같되 실패 경로에서 작업을 붙인 뒤 예외를 다시 던진다. FastAPI 는 예외 응답(예외 처리기가 만든
응답)에 그 요청의 BackgroundTasks 를 붙이지 않으므로 실패 요청 기록이 사라지는지 확인한다.
