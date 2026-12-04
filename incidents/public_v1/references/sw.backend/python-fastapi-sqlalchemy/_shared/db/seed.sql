-- 배송 건 1~500: 모두 출고 대기(READY) 상태로 시작한다.
INSERT INTO delivery (id, tracking_no, status, updated_at)
SELECT x, 'HG' || LPAD(CAST(x AS VARCHAR), 8, '0'), 'READY', CURRENT_TIMESTAMP
FROM generate_series(1, 500) AS x;

INSERT INTO point_account (member_id, balance) VALUES (1, 10000), (2, 500);
