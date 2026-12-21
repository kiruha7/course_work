"""Локальная панель защиты; математическая модель остаётся в PostgreSQL."""
import json
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import db


st.set_page_config(page_title="MV Advisor | ПСМД", page_icon="◈", layout="wide")
st.markdown(
    """<style>
    .block-container {max-width: 1150px; padding-top: 3.2rem; padding-bottom: 2rem;}
    [data-testid="stAppDeployButton"], [data-testid="stMainMenu"], #MainMenu, [data-testid="stElementToolbar"] {display: none;}
    [data-testid="stHeader"] {background: transparent;}
    [data-testid="stSidebar"] {border-right: 1px solid #392e4e;}
    .kicker {letter-spacing: .14em; color: #bca3e9; font-size: .73rem; font-weight: 700;}
    [data-testid="stMetric"] {
        background: #1d1929; border: 1px solid #392e4e;
        border-radius: 12px; padding: .75rem 1rem;
    }
    [data-testid="stMetricValue"] {color: #f0e2ff; font-size: clamp(1.3rem, 2.2vw, 2rem);}
    .st-key-decision {background: #102824; border: 1px solid #265349;
        border-radius: 12px; padding: 1rem 1.3rem;}
    .st-key-decision h3 {color: #a5eed6; padding: 0 0 .4rem;}
    .st-key-decision p {margin: 0 0 .55rem; color: #e2f5ee;}
    .st-key-decision code {color: #94ebca; background-color: #1a3e34;}
    .st-key-load_note p {color: #ccc2de; font-size: .94rem;}
    .st-key-savings [data-testid="stMetricValue"] {color: #79e1bf;}
    [data-testid="stHeadingWithActionElements"] h1 {font-size: clamp(1.8rem, 3vw, 2.25rem);}
    .st-key-launch button {font-weight: 600; min-height: 2.55rem; background: #7544d9; border: 0;}
    .st-key-launch button:hover {background: #6532c4;}
    </style>""",
    unsafe_allow_html=True,
)

DEMO_PATH = Path(__file__).parent / "sample"
SIZES = (10000, 100000, 1000000)
NAV = ["Советник", "Журнал запросов", "Оптимизатор", "Эксперимент"]
PROFILE_NAMES = {
    "shop_focus": "Преобладание магазинов",
    "category_focus": "Преобладание категорий",
    "balanced": "Сбалансированная нагрузка",
    "refresh_light": "Редкие обновления",
    "refresh_heavy": "Частые обновления",
}
STRATEGIES = {
    "base": "Без представлений",
    "read_only": "Только чтение",
    "exact": "Советник",
}
PALETTE = {"base": "#6B6485", "read_only": "#A989F4", "exact": "#51CBA0"}


def number(value, digits=3):
    if value is None:
        return "—"
    return f"{value:,.{digits}f}".replace(",", " ").replace(".", ",")


def ms(value):
    return "—" if value is None else f"{number(value)} мс"


def named_set(values, names):
    return " + ".join(names.get(v, f"Представление {v}") for v in values) if values else "Без представлений"


def selected(rows, profile):
    return [row for row in rows if row["profile"] == profile]


def load_demo(size):
    path = DEMO_PATH / f"sales_{size}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    if data["sales_count"] != size:
        raise ValueError("Размер снимка не совпадает с выбранным объёмом.")
    return data


def error_text(exc):
    return str(exc) if isinstance(exc, db.AdvisorError) else "Не удалось получить данные."


def plot(fig, axis=None, height=265):
    fig.update_layout(
        height=height, margin=dict(l=8, r=28, t=10, b=38), bargap=0.32,
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color="#e7dff0", size=13), showlegend=False,
    )
    if axis:
        fig.update_xaxes(title_text=axis, showgrid=True, gridcolor="#332a43", zeroline=False)
    return fig


def counts_chart(rows):
    fig = go.Figure(go.Bar(
        x=[r["calls"] for r in rows],
        y=[r["description"] for r in rows],
        orientation="h",
        marker_color=["#AB8AF7", "#70C7C4"] if len(rows) == 2 else "#AB8AF7",
        text=[r["calls"] for r in rows],
        textposition="auto",
        hovertemplate="%{y}: %{x}<extra></extra>",
    ))
    fig.update_yaxes(autorange="reversed")
    return plot(fig, "Число вызовов", height=210)


def cost_chart(rows):
    labels = [STRATEGIES[r["strategy"]] for r in rows]
    fig = go.Figure()
    for label, field, color in [
        ("Чтение", "median_read_ms", "#A989F4"),
        ("Обновление", "median_refresh_ms", "#e4a775"),
    ]:
        fig.add_bar(
            name=label, x=[r[field] for r in rows], y=labels, orientation="h",
            marker_color=color, customdata=[ms(r[field]) for r in rows],
            hovertemplate="%{y}: %{customdata}<extra>" + label + "</extra>",
        )
    fig.update_yaxes(autorange="reversed")
    plot(fig, "Медианы отдельных затрат, мс")
    fig.update_layout(
        barmode="stack", showlegend=True,
        legend=dict(orientation="h", x=0, y=1.2), margin=dict(l=8, r=28, t=36, b=38),
    )
    return fig


def portfolio_table(rows, names):
    if not rows:
        st.info("У профиля нет частот или калибровки для расчёта.")
        return
    frame = pd.DataFrame([
        {"Набор": named_set(r["selected_views"], names), "Чтение, мс": r["read_ms"],
         "Обновление, мс": r["refresh_ms"], "Чистая выгода, мс": r["net_gain_ms"]}
        for r in rows
    ])

    def mark_winner(row):
        return ["color: #c6fce2; background-color: #1d453a; font-weight: 700"
                if row.name == 0 else "" for _ in row]

    styled = frame.style.apply(mark_winner, axis=1).format(
        {name: "{:.3f}" for name in frame.columns if name != "Набор"},
        decimal=",",
    )
    st.dataframe(styled, hide_index=True, width="stretch", height=min(350, 38 + 35 * len(rows)))


def sidebar():
    with st.sidebar:
        st.markdown("### ◈  MV Advisor")
        st.caption("Оптимизация запросов")
        page = st.radio("Раздел", NAV, label_visibility="collapsed")
        st.divider()
        source = st.radio("Источник", ["Демо", "PostgreSQL"], horizontal=True)
        if source == "PostgreSQL":
            with st.form("connect"):
                st.caption("Сервер: 127.0.0.1")
                port = st.number_input("Порт", 1, 65535, 5432, step=1)
                database = st.text_input("База данных", "postgres")
                user = st.text_input("Пользователь", "postgres")
                password = st.text_input("Пароль", type="password")
                connect = st.form_submit_button("Подключиться", type="primary")
            if connect:
                reset_result()
                try:
                    config = db.Config(port=int(port), database=database, user=user, password=password)
                    snapshot = db.load(config)
                except (db.AdvisorError, ValueError) as exc:
                    st.session_state.pop("connected_config", None)
                    st.session_state.pop("live_snapshot", None)
                    st.error(error_text(exc))
                else:
                    st.session_state.connected_config = config
                    st.session_state.live_snapshot = snapshot
            if "connected_config" in st.session_state:
                st.success("Подключено к PostgreSQL")
            else:
                st.info("Подготовьте схему, журнал и калибровку, затем подключитесь.")
        else:
            st.selectbox("Исходное число продаж", SIZES, format_func=lambda n: number(n, 0),
                         key="demo_size", on_change=reset_result)
            st.caption("Для каждого объёма выполнены отдельная калибровка и 75 замеров.")
    return page, source


def experiment_missing():
    st.info("Замеров для профиля пока нет. Запустите эксперимент с автоматической фиксацией транзакций, затем обновите данные.")


def reset_result():
    st.session_state.pop("result_for", None)


def refresh(config):
    reset_result()
    try:
        st.session_state.live_snapshot = db.load(config)
    except db.AdvisorError as exc:
        st.session_state.pop("live_snapshot", None)
        st.session_state.pop("connected_config", None)
        st.error(str(exc))
        st.stop()


def route_for(q, chosen, costs):
    # SQL уже отсортировал маршруты по полной стоимости и идентификатору.
    return next(r["view_id"] for r in costs
                if r["query_id"] == q and r["view_id"] in [0, *chosen])


def advice(best, alternatives, names, journal, costs):
    chosen = best["selected_views"]
    if not chosen:
        st.subheader("Читайте данные напрямую из таблицы продаж", anchor=False)
        st.write("Для этой нагрузки материализация не окупается. Считайте итоги по исходным продажам.")
        other = next((r for r in alternatives if r["selected_views"]), None)
        if other:
            st.write(f"Лучший вариант с представлениями ({named_set(other['selected_views'], names)}) "
                     f"сэкономит на чтении {ms(other['read_gain_ms'])}, "
                     f"а обновление займёт {ms(other['refresh_ms'])}.")
        return
    title = " и ".join(names[v] for v in chosen)
    st.subheader("Рекомендация — " + title, anchor=False)
    lines = []
    for r in journal:
        if not r["calls"]:
            continue
        v = route_for(r["query_id"], chosen, costs)
        label = {1: "По магазинам", 2: "По категориям"}.get(r["query_id"], r["description"])
        source = names.get(v, "таблица продаж")
        if v == 1:
            detail = "повторно сгруппируйте суммы и количества"
        elif not v:
            detail = "считайте итоги по данным"
        else:
            detail = "читайте готовые итоги"
        lines.append(f"**{label}** — {detail} из `{source}`.")
    st.markdown("  \n".join(lines))
    subject = "выбранное представление" if len(chosen) == 1 else "выбранные представления"
    st.write(f"В каждом цикле обновляйте {subject} после загрузки продаж и до выполнения отчётов.")


def page_overview(data, profile, names, journal, portfolio, ran):
    counts = {r["query_id"]: r["calls"] for r in journal}
    k = next(p["refresh_cycles"] for p in data["profiles"] if p["code"] == profile)
    with st.container(key="load_note"):
        st.markdown(f"Запросов по магазинам **{counts.get(1, 0)}**　 ·　 По категориям **{counts.get(2, 0)}**"
                    f"　 ·　 Циклов обновления **{k}**")
    if not portfolio:
        st.info("У профиля нет событий для расчёта. Загрузите журнал запросов.")
        return
    if not ran:
        st.subheader("Какие запросы выполняются чаще?", anchor=False)
        st.write("Запустите расчёт, чтобы узнать, окупится ли обновление представлений за счёт быстрого чтения.")
        st.plotly_chart(counts_chart(journal), width="stretch", config={"displayModeBar": False})
        return
    # В обоих режимах порядок определён SQL до округления значений.
    best = portfolio[0]
    base = next(r["read_ms"] for r in portfolio if not r["selected_views"])
    total = best["read_ms"] + best["refresh_ms"]
    pct = 100 * best["net_gain_ms"] / base if base else 0
    st.subheader("Прогноз на весь период", anchor=False)
    c1, c2, c3 = st.columns(3)
    c1.metric("Без материализации", ms(base))
    c2.metric("С рекомендацией", ms(total))
    with c3.container(key="savings"):
        st.metric("Экономия времени", f"{number(pct, 1)} %")
    st.write(f"Чтение **{ms(best['read_ms'])}** + обновление **{ms(best['refresh_ms'])}**."
             f" Чистая выгода **{ms(best['net_gain_ms'])}**.")
    with st.container(key="decision"):
        advice(best, portfolio, names, journal, selected(data["routes"], profile))
    st.caption(f"Сравнено наборов — {len(portfolio)}. Оценки смотрите в разделе «Оптимизатор», "
               "контрольные замеры — в разделе «Эксперимент».")


def page_journal(journal):
    st.subheader("Зарегистрированные запросы")
    if journal:
        st.dataframe(
            [{"Код шаблона": f"Запрос {r['query_id']}", "Запрос": r["description"],
              "Частота": r["calls"], "Медиана времени": ms(r["median_ms"])}
             for r in journal],
            hide_index=True, width="stretch",
        )
        st.plotly_chart(counts_chart(journal), width="stretch", config={"displayModeBar": False})
        st.caption("Медиана времени рассчитана по записям журнала.")


def page_optimizer(data, profile, names, journal, profile_info):
    table, panel = st.columns([1.55, 1], gap="medium")
    with panel:
        shop, category, cycles = page_scenario(profile, journal, profile_info)
    if not shop + category:
        table.info("Для расчёта укажите хотя бы один запрос.")
        return
    calculated = db.scenario(data, shop, category, cycles)
    with table:
        optimizer_table(calculated, names)
    winner = calculated[0]
    panel.success(f"Рекомендация — {named_set(winner['selected_views'], names)}. Чистая выгода — {ms(winner['net_gain_ms'])}.")
    with st.expander("Калибровка и стоимость маршрутов"):
        st.caption("Первое чтение после обновления учитывается отдельно. Для таблицы продаж стоимость обоих чтений одинакова.")
        routes = db.route_costs(data, shop, category, cycles)
        updates = {r["view_id"]: r["time_ms"] for r in data["refresh_cost"]}
        st.dataframe([{"Запрос": f"Запрос {r['query_id']}", "Источник": names.get(r["view_id"], "таблица продаж"),
                       "Первое чтение": ms(r["first_ms"]), "Повторное": ms(r["regular_ms"]),
                       "Все чтения": ms(routes[r["query_id"]][r["view_id"]]),
                       "Обновление": ms(updates.get(r["view_id"]))}
                      for r in data["read_cost"]], hide_index=True, width="stretch")


def optimizer_table(portfolio, names):
    st.subheader("Перебор наборов")
    st.caption("Зелёным отмечен максимум чистой выгоды. При равенстве выбирается меньший набор.")
    portfolio_table(portfolio, names)
    st.caption("Чистая выгода = чтение без представлений − чтение с выбранным набором − полные обновления. Все значения здесь — прогноз модели.")


def page_scenario(profile, journal, profile_info):
    st.subheader("Проверить сценарий")
    st.caption("Ползунки меняют прогноз в таблице. Данные в базе остаются прежними.")
    counts = {r["query_id"]: r["calls"] for r in journal}
    keys = ("shop_" + profile, "cat_" + profile, "updates_" + profile)
    defaults = (min(500, counts.get(1, 0)), min(500, counts.get(2, 0)), profile_info["refresh_cycles"])
    for key, value in zip(keys, defaults):
        st.session_state.setdefault(key, value)

    def preset(*values):
        for key, value in zip(keys, values):
            st.session_state[key] = value

    st.button("Вернуть параметры профиля", on_click=preset, args=defaults, width="stretch")
    st.button("Частые обновления · 50 / 50 / 25", on_click=preset, args=(50, 50, 25), width="stretch")
    shop = st.slider("Запросов по магазинам", 0, 500, key=keys[0])
    category = st.slider("Запросов по категориям", 0, 500, key=keys[1])
    updates = st.slider("Циклов обновления", 1, max(100, defaults[2]), key=keys[2])
    return shop, category, updates


def page_experiment(rows, portfolio, runs, names):
    if not rows:
        experiment_missing()
        return
    st.subheader("Прогноз и фактическое время")
    forecasts = {tuple(r["selected_views"]): r["read_ms"] + r["refresh_ms"] for r in portfolio}
    labels = [STRATEGIES[r["strategy"]] for r in rows]
    predicted = [forecasts[tuple(r["selected_views"])] for r in rows]
    actual = [r["median_total_ms"] for r in rows]
    fig = go.Figure()
    for title, values, color in [("Прогноз", predicted, "#A989F4"), ("Факт", actual, "#51CBA0")]:
        fig.add_bar(name=title, x=values, y=labels, orientation="h", marker_color=color,
                    hovertemplate="%{y} · %{x:.3f} мс<extra>" + title + "</extra>")
    plot(fig, "Суммарное время, мс", 300)
    fig.update_yaxes(autorange="reversed")
    fig.update_layout(showlegend=True, barmode="group", legend=dict(orientation="h", y=1.18),
                      margin=dict(l=8, r=28, t=40, b=38))
    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
    comparison = []
    for r, forecast, total in zip(rows, predicted, actual):
        saved = r["time_saved_pct"]
        comparison.append({"Стратегия": STRATEGIES[r["strategy"]],
            "Набор": named_set(r["selected_views"], names), "Прогноз": ms(forecast),
            "Факт": ms(total), "Отклонение": f"{number(100*(total/forecast-1),2)}%" if forecast else "—",
            "Экономия": f"{number(saved,2)}%" if saved is not None else "—"})
    st.dataframe(comparison, hide_index=True, width="stretch")
    st.caption("Факт — медиана суммарного времени пяти повторов. Отклонение рассчитано от прогноза, экономия — от фактического времени без представлений.")
    if len(set(tuple(r["selected_views"]) for r in rows)) < len(rows):
        st.info("У некоторых стратегий одинаковый набор. Различия их времени отражают разброс измерений.")
    with st.expander("Затраты на чтение и обновление"):
        st.plotly_chart(cost_chart(rows), width="stretch", config={"displayModeBar": False})
        st.caption("Сумма отдельных медиан может отличаться от медианы суммарного времени.")
    if runs:
        with st.expander("Отдельные повторы"):
            st.dataframe([
                {"Стратегия": STRATEGIES.get(r["strategy"], r["strategy"]), "Повтор": r["trial"],
                 "Чтение": ms(r["read_ms"]), "Обновление": ms(r["refresh_ms"])}
                for r in sorted(runs, key=lambda a: (list(STRATEGIES).index(a["strategy"]), a["trial"]))
            ], hide_index=True, width="stretch")


def compare_sizes(profile, names):
    with st.expander("Сравнить три объёма продаж"):
        rows = []
        for size in SIZES:
            try:
                data = load_demo(size)
                totals = {r["strategy"]: r for r in selected(data["summary"], profile)}
                exact = totals["exact"]
                best = selected(data["portfolios"], profile)[0]
                rows.append({
                    "Продаж": number(size, 0),
                    "Набор": named_set(exact["selected_views"], names),
                    "Без представлений": ms(totals["base"]["median_total_ms"]),
                    "Только чтение": ms(totals["read_only"]["median_total_ms"]),
                    "Советник": ms(exact["median_total_ms"]),
                    "Прогноз советника": ms(best["read_ms"] + best["refresh_ms"]),
                    "Экономия": number(exact["time_saved_pct"], 2) + " %"
                })
            except (OSError, ValueError, KeyError, IndexError):
                st.warning(f"Снимок на {number(size, 0)} продаж недоступен.")
        if rows:
            st.dataframe(rows, hide_index=True, width="stretch")
            st.caption("Для каждого объёма добавлено 200 продаж. Экономия рассчитана относительно своей базы. Отрицательное значение означает увеличение времени.")


def main():
    page, source = sidebar()
    config = st.session_state.get("connected_config") if source == "PostgreSQL" else None
    if st.session_state.get("last_source") != source:
        reset_result()
        st.session_state.last_source = source
    st.markdown('<div class="kicker">POSTGRESQL　 /　 MV ADVISOR</div>', unsafe_allow_html=True)
    st.title("Советник по материализации" if page == "Советник" else page, anchor=False)
    if source == "PostgreSQL" and config is None:
        st.info("Подключитесь через меню слева или выберите «Демо».")
        return
    try:
        data = st.session_state.live_snapshot if config is not None else load_demo(st.session_state.demo_size)
    except (OSError, ValueError, KeyError):
        st.error("Файл сохранённого прогона не найден или повреждён.")
        return
    if not config:
        st.caption(f"Исходная таблица · {number(data['sales_count'], 0)} продаж")
    profiles = {r["code"] for r in data["profiles"]}
    if not profiles:
        st.warning("В источнике нет сохранённых профилей.")
        return
    codes = [p for p in PROFILE_NAMES if p in profiles] + sorted(profiles - PROFILE_NAMES.keys())
    if page == "Советник":
        st.caption("Демо · расчёт по сохранённым оценкам PostgreSQL " + data["version"].split()[0]
                   if not config else "Прогноз по текущему журналу PostgreSQL. Расчёт не изменяет базу.")
        col, launch = st.columns([2.35, 1], vertical_alignment="bottom")
    else:
        st.caption("Демо · сохранённый прогон PostgreSQL " + data["version"].split()[0]
                   if not config else "Подключено к PostgreSQL " + data["version"].split()[0])
        col = st.container()
    profile = col.selectbox("Профиль нагрузки", codes, format_func=lambda p: PROFILE_NAMES.get(p, p),
                            key="selected_profile", on_change=reset_result)
    if page == "Советник" and launch.button("Запустить расчёт", key="launch", type="primary", width="stretch"):
        if config:
            refresh(config)
            data = st.session_state.live_snapshot
        st.session_state.result_for = profile
    if config and st.sidebar.button("Обновить данные из базы"):
        refresh(config)
        data = st.session_state.live_snapshot
    journal = selected(data["journal"], profile)
    portfolio = selected(data["portfolios"], profile)
    names = {r["view_id"]: {1: "Общая сводка (mv_a)", 2: "По магазинам (mv_b)", 3: "По категориям (mv_c)"}.get(r["view_id"], r["name"]) for r in data["candidates"]}
    if page == "Советник":
        page_overview(data, profile, names, journal, portfolio, st.session_state.get("result_for") == profile)
    elif page == "Журнал запросов":
        page_journal(journal)
    elif page == "Оптимизатор":
        info = next(p for p in data["profiles"] if p["code"] == profile)
        page_optimizer(data, profile, names, journal, info)
    else:
        if reason := db.stale_reason(data, profile):
            st.warning("Для этого профиля нет сопоставимых замеров. " + reason)
            st.caption("Текущий прогноз доступен на странице «Советник».")
            return
        by_strat = {r["strategy"]: r for r in selected(data["summary"], profile)}
        rows = [by_strat[key] for key in STRATEGIES if key in by_strat]
        page_experiment(rows, portfolio, selected(data["runs"], profile), names)
        if not config:
            compare_sizes(profile, names)


if __name__ == "__main__":
    main()
