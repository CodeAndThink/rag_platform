-- Invented sales figures for trying structured queries. Values derive from md5, so every load is identical.
CREATE TABLE IF NOT EXISTS analytics.demo_products (
    id int PRIMARY KEY, name text NOT NULL, category text NOT NULL, unit_price numeric(12,0) NOT NULL);
CREATE TABLE IF NOT EXISTS analytics.demo_orders (
    id int PRIMARY KEY, order_date date NOT NULL, region text NOT NULL, customer_type text NOT NULL,
    product_id int NOT NULL REFERENCES analytics.demo_products(id), quantity int NOT NULL, status text NOT NULL);
CREATE TABLE IF NOT EXISTS analytics.demo_targets (
    month date NOT NULL, region text NOT NULL, target_amount numeric(14,0) NOT NULL, PRIMARY KEY (month, region));

INSERT INTO analytics.demo_products VALUES
    (1,'Laptop A14','Máy tính',18500000), (2,'Laptop Pro 16','Máy tính',32900000),
    (3,'Màn hình 27 inch','Màn hình',5400000), (4,'Màn hình 32 inch','Màn hình',8700000),
    (5,'Bàn phím cơ','Phụ kiện',1250000), (6,'Chuột không dây','Phụ kiện',450000),
    (7,'Máy in laser','Thiết bị văn phòng',4200000), (8,'Máy quét','Thiết bị văn phòng',6100000)
ON CONFLICT DO NOTHING;

WITH mixed AS (
    SELECT i, ('x' || substr(md5('d' || i), 1, 7))::bit(28)::int AS d, ('x' || substr(md5('r' || i), 1, 7))::bit(28)::int AS r,
           ('x' || substr(md5('p' || i), 1, 7))::bit(28)::int AS p, ('x' || substr(md5('q' || i), 1, 7))::bit(28)::int AS q,
           ('x' || substr(md5('s' || i), 1, 7))::bit(28)::int AS s
    FROM generate_series(1, 2400) i)
INSERT INTO analytics.demo_orders
SELECT i, date '2024-01-01' + d % 731, (ARRAY['Bắc','Bắc','Trung','Nam','Nam','Nam'])[1 + r % 6],
       CASE WHEN r % 10 < 7 THEN 'Cá nhân' ELSE 'Doanh nghiệp' END, 1 + p % 8, 1 + q % 5,
       CASE WHEN s % 100 < 8 THEN 'cancelled' ELSE 'completed' END
FROM mixed ON CONFLICT DO NOTHING;

INSERT INTO analytics.demo_targets
SELECT m::date, region, base + 5000000 * (extract(month FROM m)::int - 1)
FROM generate_series(timestamp '2024-01-01', timestamp '2025-12-01', interval '1 month') m,
     (VALUES ('Bắc', 700000000), ('Trung', 350000000), ('Nam', 1050000000)) AS t(region, base)
ON CONFLICT DO NOTHING;

CREATE OR REPLACE VIEW analytics.sales_lines AS
SELECT o.id AS order_id, o.order_date, o.region, o.customer_type, p.name AS product, p.category,
       o.quantity, p.unit_price, o.quantity * p.unit_price AS amount, o.status
FROM analytics.demo_orders o JOIN analytics.demo_products p ON p.id = o.product_id;
CREATE OR REPLACE VIEW analytics.sales_targets AS
SELECT month, region, target_amount FROM analytics.demo_targets;
GRANT SELECT ON analytics.sales_lines, analytics.sales_targets TO rag_structured_reader;
