# 실험: after_transaction_end 세션 이벤트에서 감사 기록

after-commit-event 와 같되 결과만 after_commit / after_rollback 에서 정하고 기록은 `after_transaction_end`
(SQLAlchemy 가 커넥션을 닫은 뒤 부름)에서 새 세션으로 남긴다. 같은 "이벤트 후처리"라도 훅 자리에 따라 커넥션 수가 갈리는지 본다.
