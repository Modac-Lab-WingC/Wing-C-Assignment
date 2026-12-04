# 실험: BackgroundTasks + 요청 세션이 커넥션을 다시 빌리지 않게

background-tasks 와 같되, 응답 모델을 커밋 **전에** 만들어 둬서(서비스가 DeliveryResponse 를 함께 돌려줌) 응답 직렬화가
만료된 ORM 객체를 읽지 않는다 → 요청 세션은 커밋 뒤 커넥션을 다시 빌리지 않는다. background-tasks 의 t1 실패가
"BackgroundTasks 자체"인지 "요청 세션이 쥔 커넥션"인지 가른다.
