# 실험: 트랜잭션이 끝난 뒤 새 세션으로 감사 기록

accepted 와 순서는 같고 감사 기록만 요청 세션이 아니라 새 세션(`SessionLocal.begin()`)으로 쓴다
(Java 판 jdbc-after-tx 에 해당 — Java 는 OSIV 기본값 때문에 2개였다).
