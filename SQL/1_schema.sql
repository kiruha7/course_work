BEGIN;

CREATE SCHEMA advisor_compact;
SET LOCAL search_path = advisor_compact, pg_catalog;

CREATE TABLE sales (
    id INT PRIMARY KEY,
    sale_day DATE NOT NULL,
    shop_id INT NOT NULL,
    category_id INT NOT NULL,
    amount_cents INT NOT NULL CHECK (amount_cents >= 0)
);

SELECT setseed(0.5);

INSERT INTO sales
SELECT i, DATE '2025-01-01' + floor(random()*60)::int,
       1 + floor(random()*12)::int,
       1 + floor(random()*8)::int,
       100 + floor(random()*9900)::int
FROM generate_series(1, 10000) AS g(i);

ANALYZE sales;

CREATE TABLE sales_seed AS TABLE sales;

CREATE MATERIALIZED VIEW mv_a AS
SELECT sale_day, shop_id, category_id, SUM(amount_cents) AS total, COUNT(*) AS qty
FROM sales
GROUP BY sale_day, shop_id, category_id;

CREATE MATERIALIZED VIEW mv_b AS
SELECT sale_day, shop_id, SUM(amount_cents) AS total, COUNT(*) AS qty
FROM sales
GROUP BY sale_day, shop_id;

CREATE MATERIALIZED VIEW mv_c AS
SELECT sale_day, category_id, SUM(amount_cents) AS total, COUNT(*) AS qty
FROM sales
GROUP BY sale_day, category_id;

CREATE TABLE candidate (
        view_id INT PRIMARY KEY,
        mv regclass NOT NULL UNIQUE
);
INSERT INTO candidate
VALUES (1, 'mv_a'),
       (2, 'mv_b'),
       (3, 'mv_c');

CREATE TABLE query_template (
        query_id INT PRIMARY KEY,
        description TEXT NOT NULL
);
INSERT INTO query_template
VALUES (1, 'Продажи по дню и магазину'),
       (2, 'Продажи по дню и категории');

CREATE TABLE route (
    query_id INT REFERENCES query_template,
    view_id INT,
    sql_text TEXT NOT NULL,
    PRIMARY KEY (query_id,view_id)
);
INSERT INTO route
VALUES (1, 0, 'SELECT sale_day, shop_id, SUM(amount_cents) AS total, COUNT(*) AS qty
               FROM advisor_compact.sales
               GROUP BY sale_day, shop_id'),
       (1, 1, 'SELECT sale_day, shop_id, SUM(total)::bigint AS total, SUM(qty)::bigint AS qty
               FROM advisor_compact.mv_a
               GROUP BY sale_day, shop_id'),
       (1, 2, 'SELECT sale_day, shop_id, total, qty
               FROM advisor_compact.mv_b'),
       (2, 0, 'SELECT sale_day, category_id, SUM(amount_cents) AS total, COUNT(*) AS qty
               FROM advisor_compact.sales
               GROUP BY sale_day, category_id'),
       (2, 1, 'SELECT sale_day, category_id, SUM(total)::bigint AS total, SUM(qty)::bigint AS qty
               FROM advisor_compact.mv_a
               GROUP BY sale_day, category_id'),
       (2, 3, 'SELECT sale_day, category_id, total, qty
               FROM advisor_compact.mv_c');

COMMIT;
