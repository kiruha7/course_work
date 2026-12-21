BEGIN;

SET LOCAL search_path = advisor_compact, pg_catalog;

CREATE TABLE profile (
        code TEXT PRIMARY KEY,
        refresh_cycles INT NOT NULL CHECK (refresh_cycles > 0)
);

INSERT INTO profile
VALUES ('shop_focus', 10),
       ('category_focus', 10),
       ('balanced', 10),
       ('refresh_light', 1),
       ('refresh_heavy', 25);

CREATE TABLE profile_plan (
    profile TEXT REFERENCES profile,
    query_id INT REFERENCES query_template,
    calls INT NOT NULL CHECK (calls >= 0),
    PRIMARY KEY (profile,query_id)
);
INSERT INTO profile_plan
VALUES ('shop_focus', 1, 80),
       ('shop_focus', 2, 20),
       ('category_focus', 1, 20),
       ('category_focus', 2, 80),
       ('balanced', 1, 50),
       ('balanced', 2, 50),
       ('refresh_light', 1, 50),
       ('refresh_light', 2, 50),
       ('refresh_heavy', 1, 50),
       ('refresh_heavy', 2, 50);

CREATE TABLE workload_log (
    event_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    profile TEXT NOT NULL REFERENCES profile,
    query_id INT NOT NULL REFERENCES query_template,
    completed_at TIMESTAMPTZ NOT NULL,
    elapsed_ms NUMERIC NOT NULL
);

-- каждое событие - выполненный SELECT
DO $$
DECLARE log_event record;
        started_at timestamptz;
        finished_at timestamptz;
BEGIN
    FOR log_event IN SELECT p.profile, p.query_id, r.sql_text
        FROM profile_plan p
        JOIN route r ON r.query_id = p.query_id AND r.view_id = 0
        CROSS JOIN generate_series(1, p.calls) g(n)
        ORDER BY p.profile, g.n, p.query_id
    LOOP
        started_at := clock_timestamp();
        EXECUTE log_event.sql_text;
        finished_at := clock_timestamp();
        INSERT INTO workload_log (profile, query_id, completed_at, elapsed_ms)
        VALUES (log_event.profile, log_event.query_id, finished_at, 1000 * extract(epoch FROM finished_at - started_at));
    END LOOP;
END $$;

CREATE VIEW observed_frequency AS
SELECT profile, query_id, COUNT(*) AS calls
FROM workload_log
GROUP BY profile, query_id;

SELECT profile, query_id, calls
FROM observed_frequency
ORDER BY profile, query_id;

COMMIT;
