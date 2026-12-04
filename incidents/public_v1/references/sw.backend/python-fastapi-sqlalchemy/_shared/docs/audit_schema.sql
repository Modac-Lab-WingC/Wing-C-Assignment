-- 감사 기록 테이블 초안 (운영 DB 기준으로 작성, 아직 어디에도 적용하지 않음)
CREATE TABLE delivery_status_audit (
  id BIGSERIAL PRIMARY KEY,
  delivery_id BIGINT NOT NULL,
  actor VARCHAR(64) NOT NULL,
  from_status VARCHAR(20), to_status VARCHAR(20) NOT NULL,
  result VARCHAR(10) NOT NULL,
  created_at TIMESTAMP(3) NOT NULL
);
