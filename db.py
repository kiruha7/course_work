"""Чтение результатов учебного советника PostgreSQL."""
from dataclasses import dataclass, field
from itertools import combinations
from decimal import Decimal
import psycopg
from psycopg.rows import dict_row


class AdvisorError(Exception):
    """Сообщение, пригодное для показа в интерфейсе."""


@dataclass(frozen=True)
class Config:
    host: str = "127.0.0.1"
    port: int = 5432
    database: str = "postgres"
    user: str = "postgres"
    password: str = field(default="", repr=False)

    def __post_init__(self):
        if self.host != "127.0.0.1":
            raise AdvisorError("Подключение разрешено только к 127.0.0.1.")
        if type(self.port) is not int or not 1 <= self.port <= 65535:
            raise AdvisorError("Укажите порт PostgreSQL от 1 до 65535.")
        if not self.database.strip() or not self.user.strip():
            raise AdvisorError("Укажите базу данных и пользователя PostgreSQL.")


def _connect(config):
    return psycopg.connect(
        host=config.host, hostaddr="127.0.0.1", port=config.port, dbname=config.database,
        user=config.user, password=config.password, connect_timeout=3,
        options="-c search_path=pg_catalog -c statement_timeout=6000 -c lock_timeout=1500",
        application_name="advisor_defense_gui", row_factory=dict_row,
    )


def _message(exc):
    if isinstance(exc, (psycopg.errors.InsufficientPrivilege, psycopg.errors.ReadOnlySqlTransaction)):
        return "Не хватает прав. Подключитесь под ролью, которая запустила учебные SQL-файлы."
    if isinstance(exc, (psycopg.errors.UndefinedTable, psycopg.errors.InvalidSchemaName, psycopg.errors.UndefinedFunction)):
        return "Не найдены объекты advisor_compact. Выполните актуальные SQL-файлы 1–3."
    if isinstance(exc, (psycopg.errors.QueryCanceled, psycopg.errors.LockNotAvailable)):
        return "База занята. Завершите текущий запуск в DBeaver и повторите."
    if isinstance(exc, psycopg.errors.UndefinedColumn):
        return "Версия схемы устарела. Выполните актуальные скрипты в новой учебной базе."
    if isinstance(exc, psycopg.OperationalError):
        return "Не удалось подключиться к локальному PostgreSQL. Проверьте порт, базу, пользователя и пароль."
    return "PostgreSQL не выполнил операцию. Проверьте состояние учебной базы и запустите её SQL-файлы по порядку."


def _rows(conn, query, params=()):
    return [
        {key: float(value) if isinstance(value, Decimal) else value for key, value in row.items()}
        for row in conn.execute(query, params).fetchall()
    ]



def load(config):
    try:
        with _connect(config) as conn:
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            conn.execute("SET LOCAL search_path = pg_catalog, advisor_compact")

            def rows(sql):
                return _rows(conn, sql)

            data = dict(
                version=rows("SELECT current_setting('server_version') AS v")[0]["v"],
                profiles=rows("SELECT code, refresh_cycles FROM profile ORDER BY code"),
                candidates=rows("SELECT view_id, mv::text AS name FROM candidate ORDER BY view_id"),
                read_cost=rows("SELECT query_id, view_id, first_ms, regular_ms FROM read_cost ORDER BY query_id, view_id"),
                refresh_cost=rows("SELECT view_id, time_ms FROM refresh_cost ORDER BY view_id"),
                routes=rows("SELECT * FROM route_cost ORDER BY profile, query_id, read_ms, view_id"),
                journal=rows("""
                    SELECT p.code AS profile, t.query_id, t.description, a.calls AS planned,
                           count(l.event_id) AS calls,
                           percentile_disc(0.5) WITHIN GROUP (ORDER BY l.elapsed_ms) AS median_ms
                    FROM profile p CROSS JOIN query_template t
                    LEFT JOIN profile_plan a ON a.profile=p.code AND a.query_id=t.query_id
                    LEFT JOIN workload_log l ON l.profile=p.code AND l.query_id=t.query_id
                    GROUP BY p.code,t.query_id,t.description,a.calls ORDER BY p.code,t.query_id
                """),
                portfolios=rows("""
                    SELECT s.* FROM portfolio_scores s JOIN recommendations r USING(profile)
                    ORDER BY profile, (s.selected_views=r.selected_views) DESC,
                             s.net_gain_ms DESC, cardinality(s.selected_views), s.selected_views
                """),
                summary=[], runs=[], changed_profiles=[]
            )
            if rows("""SELECT EXISTS (SELECT query_id,view_id FROM route EXCEPT
                                      SELECT query_id,view_id FROM read_cost)
                           OR EXISTS (SELECT view_id FROM candidate EXCEPT
                                      SELECT view_id FROM refresh_cost) AS missing""")[0]["missing"]:
                raise AdvisorError("Калибровка неполна. Повторите калибровку.")
            if rows("SELECT to_regclass('advisor_compact.experiment_summary') AS ready")[0]["ready"]:
                data["summary"] = rows("SELECT * FROM experiment_summary ORDER BY profile,strategy")
                data["runs"] = rows("SELECT * FROM experiment_runs ORDER BY profile,strategy,trial")
                data["changed_profiles"] = [r["profile"] for r in rows("""
                    WITH edits AS (
                        SELECT profile,age(xmin) AS tx FROM workload_log
                        UNION ALL SELECT profile,age(xmin) FROM profile_plan
                        UNION ALL SELECT code,age(xmin) FROM profile
                        UNION ALL SELECT NULL,age(xmin) FROM read_cost
                        UNION ALL SELECT NULL,age(xmin) FROM refresh_cost
                    )
                    SELECT DISTINCT r.profile FROM experiment_runs r
                    JOIN edits e ON e.profile = r.profile OR e.profile IS NULL
                    WHERE e.tx < age(r.xmin)
                """)]
            return data
    except psycopg.Error as exc:
        raise AdvisorError(_message(exc)) from None


def stale_reason(data, profile):
    runs = [r for r in data["runs"] if r["profile"] == profile]
    if not runs:
        return ""
    expected = {(s, i) for s in ("base", "exact", "read_only") for i in range(1, 6)}
    if {(r["strategy"], r["trial"]) for r in runs} != expected:
        return "Получены не все 15 замеров. После завершения эксперимента обновите данные."
    if profile in data["changed_profiles"] or any(
        r["calls"] != (r["planned"] or 0) for r in data["journal"] if r["profile"] == profile
    ):
        return "Изменились условия эксперимента. Проверьте план и повторите эксперимент."
    best = next((r["selected_views"] for r in data["portfolios"] if r["profile"] == profile), None)
    if any(r["strategy"] == "exact" and r["selected_views"] != best for r in runs):
        return "Рекомендация изменилась. Повторите эксперимент."
    return ""


def route_costs(data, shop, category, updates):
    costs = {}
    for q, calls in [(1, shop), (2, category)]:
        first = min(calls, updates)
        costs[q] = {
            r["view_id"]: first * Decimal(str(r["first_ms"])) +
                          (calls - first) * Decimal(str(r["regular_ms"]))
            for r in data["read_cost"] if r["query_id"] == q
        }
    return costs


def scenario(data, shop, category, updates):
    """Локальный прогноз по снимку калибровки, без изменения журнала."""
    refresh = {r["view_id"]: Decimal(str(r["time_ms"])) for r in data["refresh_cost"]}
    costs = route_costs(data, shop, category, updates)
    base = sum(c[0] for c in costs.values())
    result = []
    for size in range(len(refresh) + 1):
        for chosen in combinations(sorted(refresh), size):
            read = sum(min(t for v, t in c.items() if not v or v in chosen) for c in costs.values())
            update = updates * sum(refresh[v] for v in chosen)
            result.append(dict(selected_views=list(chosen), read_ms=float(read),
                               refresh_ms=float(update), net_gain_ms=float(base-read-update)))
    return sorted(result, key=lambda r: -r["net_gain_ms"])
