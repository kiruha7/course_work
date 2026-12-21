BEGIN;
SET LOCAL search_path = advisor_compact, pg_catalog;

CREATE TABLE IF NOT EXISTS read_cost (
    query_id INT,
    view_id INT,
    first_ms NUMERIC NOT NULL,
    regular_ms NUMERIC NOT NULL,
    PRIMARY KEY (query_id, view_id),
    FOREIGN KEY (query_id, view_id) REFERENCES route(query_id, view_id)
);

CREATE TABLE IF NOT EXISTS refresh_cost (
    view_id INT PRIMARY KEY REFERENCES candidate,
    time_ms NUMERIC NOT NULL
);

-- замер включает EXECUTE, но не чтение каталога и не передачу строк клиенту
CREATE OR REPLACE FUNCTION measure_read(p_query_id INT, p_view_id INT) RETURNS numeric
LANGUAGE plpgsql SET search_path = pg_catalog, advisor_compact, pg_temp AS $$
DECLARE query_text TEXT;
        started_at TIMESTAMPTZ;
BEGIN
    SELECT sql_text
    INTO STRICT query_text
    FROM route
    WHERE query_id = p_query_id AND view_id = p_view_id;

    started_at := clock_timestamp();

    EXECUTE query_text;

    RETURN extract(epoch FROM clock_timestamp() - started_at) * 1000;
END $$;

CREATE OR REPLACE FUNCTION measure_refresh(p_view_id INT) RETURNS numeric
LANGUAGE plpgsql SET search_path = pg_catalog, advisor_compact, pg_temp AS $$
DECLARE view_name regclass;
        started_at TIMESTAMPTZ;
BEGIN
    SELECT mv
    INTO STRICT view_name
    FROM candidate
    WHERE view_id = p_view_id;

    started_at := clock_timestamp();

    EXECUTE format('REFRESH MATERIALIZED VIEW %s', view_name);

    RETURN extract(epoch FROM clock_timestamp() - started_at) * 1000;
END $$;

CREATE OR REPLACE FUNCTION route_ok(p_query_id integer, p_view_id integer) RETURNS boolean
LANGUAGE plpgsql SET search_path = pg_catalog, advisor_compact, pg_temp AS $$
DECLARE original TEXT;
        alternative TEXT;
        equivalent BOOLEAN;
BEGIN
    SELECT sql_text
    INTO STRICT original
    FROM route
    WHERE query_id = p_query_id AND view_id = 0;

    SELECT sql_text
    INTO STRICT alternative
    FROM route
    WHERE query_id = p_query_id AND view_id = p_view_id;

    EXECUTE format('WITH a AS (%s),
                    b AS (%s)
                    SELECT NOT EXISTS (SELECT * FROM a EXCEPT ALL SELECT * FROM b)
                        AND NOT EXISTS (SELECT * FROM b EXCEPT ALL SELECT * FROM a)',
                    original, alternative) INTO equivalent;
    RETURN equivalent;
END $$;

TRUNCATE read_cost, refresh_cost;

CREATE TEMP TABLE samples (
    query_id INT,
    view_id INT,
    first_ms NUMERIC,
    regular_ms NUMERIC,
    refresh_ms NUMERIC
) ON COMMIT DROP;

DO $$
DECLARE r record;
        first_read NUMERIC;
        regular_read NUMERIC;
        refresh_time NUMERIC;
BEGIN
    FOR r IN SELECT view_id FROM candidate ORDER BY view_id LOOP
        PERFORM measure_refresh(r.view_id);
    END LOOP;

    FOR r IN SELECT query_id, view_id FROM route ORDER BY query_id, view_id LOOP
        IF r.view_id <> 0 AND NOT route_ok(r.query_id, r.view_id)
          THEN RAISE EXCEPTION 'Маршрут query_id=% view_id=% неэквивалентен исходному', r.query_id, r.view_id;
        END IF;
        PERFORM measure_read(r.query_id, r.view_id);
    END LOOP;

    FOR sample_no IN 1..7 LOOP
        FOR r IN SELECT query_id, view_id FROM route ORDER BY query_id, view_id LOOP
            IF r.view_id = 0 THEN
                refresh_time := NULL;
                regular_read := measure_read(r.query_id, 0);
                first_read := regular_read;
            ELSE
                refresh_time := measure_refresh(r.view_id);
                first_read := measure_read(r.query_id, r.view_id);
                regular_read := measure_read(r.query_id, r.view_id);
            END IF;
            INSERT INTO samples VALUES (r.query_id, r.view_id, first_read, regular_read, refresh_time);
        END LOOP;
    END LOOP;
END $$;

INSERT INTO refresh_cost
SELECT view_id, percentile_disc(0.5) WITHIN GROUP (ORDER BY refresh_ms)
FROM samples
WHERE view_id <> 0
GROUP BY view_id;

INSERT INTO read_cost (query_id, view_id, first_ms, regular_ms)
SELECT query_id, view_id,
       percentile_disc(0.5) WITHIN GROUP (ORDER BY first_ms),
       percentile_disc(0.5) WITHIN GROUP (ORDER BY regular_ms)
FROM samples
GROUP BY query_id, view_id;

CREATE OR REPLACE VIEW route_cost AS
SELECT f.profile, f.query_id, r.view_id,
       least(f.calls, p.refresh_cycles) * r.first_ms
       + (f.calls - least(f.calls, p.refresh_cycles)) * r.regular_ms AS read_ms
FROM observed_frequency f
JOIN profile p ON p.code = f.profile
JOIN read_cost r ON r.query_id = f.query_id;

-- для каждого запроса выбираем один самый быстрый доступный маршрут
CREATE OR REPLACE VIEW portfolio_scores AS
WITH RECURSIVE view_sets(selected_views, last_view_id) AS (
    SELECT ARRAY[]::integer[], NULL::integer
    UNION ALL
    SELECT s.selected_views || c.view_id, c.view_id
    FROM view_sets s JOIN candidate c ON s.last_view_id IS NULL OR c.view_id > s.last_view_id
),
base_cost AS (
    SELECT profile, sum(read_ms) AS time_ms
    FROM route_cost WHERE view_id = 0
    GROUP BY profile
),
best_routes AS (
    SELECT r.profile, s.selected_views, r.query_id, min(r.read_ms) AS best_ms
    FROM view_sets s
    JOIN route_cost r ON r.view_id = 0 OR r.view_id = ANY(s.selected_views)
    GROUP BY r.profile, s.selected_views, r.query_id
),
workload_cost AS (
    SELECT profile, selected_views, sum(best_ms) AS read_ms
    FROM best_routes
    GROUP BY profile, selected_views
),
refresh_per_cycle AS (
    SELECT s.selected_views, coalesce(sum(r.time_ms), 0) AS cycle_ms
    FROM view_sets s LEFT JOIN refresh_cost r ON r.view_id = ANY(s.selected_views)
    GROUP BY s.selected_views
),
total_cost AS (
    SELECT w.profile, w.selected_views, b.time_ms AS base_ms, w.read_ms,
           p.refresh_cycles * r.cycle_ms AS refresh_ms
    FROM workload_cost w
    JOIN base_cost b ON b.profile = w.profile
    JOIN profile p ON p.code = w.profile
    JOIN refresh_per_cycle r ON r.selected_views = w.selected_views
)
SELECT profile, selected_views, read_ms, refresh_ms,
       base_ms - read_ms - refresh_ms AS net_gain_ms,
       base_ms - read_ms AS read_gain_ms
FROM total_cost;

CREATE OR REPLACE VIEW recommendations AS
SELECT DISTINCT ON (profile)
       profile, selected_views, read_ms, refresh_ms, net_gain_ms
FROM portfolio_scores
ORDER BY profile, net_gain_ms DESC, cardinality(selected_views), selected_views;

COMMIT;

-- рекомендации до эксперимента
SELECT profile, selected_views,
       round(read_ms, 3) AS read_ms,
       round(refresh_ms, 3) AS refresh_ms,
       round(net_gain_ms, 3) AS net_gain_ms
FROM advisor_compact.recommendations
ORDER BY profile;
