BEGIN;
SET LOCAL search_path = advisor_compact, pg_catalog;

CREATE OR REPLACE FUNCTION run_experiment(p_profile TEXT, p_selected_views INT[])
RETURNS TABLE (read_ms NUMERIC, refresh_ms NUMERIC)
LANGUAGE plpgsql SET search_path = pg_catalog, advisor_compact, pg_temp AS $$
DECLARE
    task record; route_id INT; route_ids INT[]; mv_id INT;
    cycle_count INT; read_count INT; last_sale_id INT; new_sales CONSTANT INT := 200;
BEGIN
    SELECT refresh_cycles INTO STRICT cycle_count FROM profile WHERE code = p_profile;

    TRUNCATE sales;

    INSERT INTO sales
    SELECT * FROM sales_seed ORDER BY id;

    ANALYZE sales;
    SELECT max(id) INTO last_sale_id FROM sales;

    FOREACH mv_id IN ARRAY p_selected_views LOOP
        PERFORM measure_refresh(mv_id);
    END LOOP;

    FOR task IN SELECT query_id FROM profile_plan
                WHERE profile = p_profile AND calls > 0 ORDER BY query_id LOOP
        SELECT c.view_id INTO STRICT route_id
        FROM route_cost c
        WHERE c.profile = p_profile AND c.query_id = task.query_id AND (c.view_id = 0 OR c.view_id = ANY(p_selected_views))
        ORDER BY c.read_ms, c.view_id LIMIT 1;

        route_ids[task.query_id] := route_id;
        PERFORM measure_read(task.query_id, route_id);
    END LOOP;

    PERFORM setseed(0.7);
    read_ms := 0;
    refresh_ms := 0;
    FOR cycle_no IN 1..cycle_count LOOP
        INSERT INTO sales
        SELECT last_sale_id+i, DATE '2025-01-01' + floor(random()*60)::int,
               1 + floor(random()*12)::int,
               1 + floor(random()*8)::int,
               100 + floor(random()*9900)::int
        FROM generate_series((cycle_no-1)*new_sales/cycle_count+1,
                             cycle_no*new_sales/cycle_count) AS g(i);

        FOREACH mv_id IN ARRAY p_selected_views LOOP
            refresh_ms := refresh_ms + measure_refresh(mv_id);
        END LOOP;

        FOR task IN SELECT query_id, calls FROM profile_plan
                    WHERE profile = p_profile AND calls > 0 ORDER BY query_id LOOP
            read_count := cycle_no*task.calls/cycle_count
                        - (cycle_no-1)*task.calls/cycle_count;
            FOR call_no IN 1..read_count LOOP
                read_ms := read_ms + measure_read(task.query_id, route_ids[task.query_id]);
            END LOOP;
        END LOOP;
    END LOOP;

    FOR task IN SELECT query_id,view_id FROM route WHERE view_id = ANY(p_selected_views) LOOP
        IF NOT route_ok(task.query_id, task.view_id) THEN
            RAISE EXCEPTION 'Маршрут query_id=% view_id=% после обновления неэквивалентен', task.query_id, task.view_id;
        END IF;
    END LOOP;

    RETURN NEXT;
END $$;

CREATE TABLE IF NOT EXISTS experiment_runs (
    profile TEXT,
    strategy TEXT,
    trial INT,
    selected_views INT[] NOT NULL,
    read_ms NUMERIC NOT NULL,
    refresh_ms NUMERIC NOT NULL,
    PRIMARY KEY (profile, strategy, trial)
);
TRUNCATE experiment_runs;
COMMIT;

DO $$
DECLARE config record;
        mv_id INT;
BEGIN
    SET LOCAL search_path = advisor_compact, pg_catalog;
    FOR trial_no IN 1..5 LOOP
      FOR config IN
        WITH base AS (
            SELECT code AS profile, ARRAY[]::INT[] AS selected_views FROM profile
        ),
        read_only AS (
            SELECT DISTINCT ON (profile) profile, selected_views FROM portfolio_scores
            ORDER BY profile, read_gain_ms DESC, cardinality(selected_views), selected_views
        )
        SELECT profile, 'base' AS strategy, selected_views FROM base
        UNION ALL
        SELECT profile, 'exact', selected_views FROM recommendations
        UNION ALL
        SELECT profile, 'read_only', selected_views FROM read_only
        ORDER BY profile, strategy
      LOOP
        INSERT INTO experiment_runs
        SELECT config.profile, config.strategy, trial_no, config.selected_views, read_ms, refresh_ms
        FROM run_experiment(config.profile, config.selected_views);
        COMMIT;
        SET LOCAL search_path = advisor_compact, pg_catalog;
      END LOOP;
    END LOOP;

    TRUNCATE sales;

    INSERT INTO sales
    SELECT * FROM sales_seed
    ORDER BY id;

    ANALYZE sales;

    FOR mv_id IN SELECT view_id FROM candidate LOOP
        PERFORM measure_refresh(mv_id);
    END LOOP;
    RAISE NOTICE 'Эквивалентность использованных маршрутов после обновления: OK';

END $$;

BEGIN;
SET LOCAL search_path = advisor_compact, pg_catalog;

CREATE OR REPLACE VIEW experiment_summary AS
WITH medians AS (
    SELECT profile, strategy, selected_views, count(*) AS trials,
           percentile_disc(0.5) WITHIN GROUP (ORDER BY read_ms) AS median_read_ms,
           percentile_disc(0.5) WITHIN GROUP (ORDER BY refresh_ms) AS median_refresh_ms,
           percentile_disc(0.5) WITHIN GROUP (ORDER BY read_ms + refresh_ms) AS median_total_ms
    FROM experiment_runs
    GROUP BY profile, strategy, selected_views
)
SELECT m.profile, m.strategy, m.selected_views, m.trials,
       round(m.median_read_ms, 3) AS median_read_ms,
       round(m.median_refresh_ms, 3) AS median_refresh_ms,
       round(m.median_total_ms, 3) AS median_total_ms,
       round(100 * (b.median_total_ms - m.median_total_ms) /
             nullif(b.median_total_ms, 0), 2) AS time_saved_pct
FROM medians m
JOIN medians b ON b.profile = m.profile AND b.strategy = 'base';

COMMIT;

SELECT * FROM advisor_compact.experiment_summary ORDER BY profile, strategy;
