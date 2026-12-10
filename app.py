"""Графічний інтерфейс BookDW (Streamlit).

Запуск:  streamlit run app.py
"""
from __future__ import annotations

import io
from datetime import date

import pandas as pd
import plotly.express as px
import streamlit as st

from analytics import ANALYSES, build_reprint_plan, run_analysis
from etl.db import query_df

st.set_page_config(page_title="BookDW – аналітика книговидання", page_icon="📚", layout="wide")

REGIONS = [None, "Захід", "Північ", "Центр", "Південь", "Схід"]


def to_xlsx(df: pd.DataFrame) -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        df.to_excel(xw, index=False, sheet_name="Результат")
    return buf.getvalue()


def fmt(v):
    return f"{v:,.0f}".replace(",", " ") if abs(v) >= 100 else f"{v:,.2f}"


# ------------------------------------------------------------------ навігація
st.sidebar.title("📚 BookDW")
st.sidebar.caption("Сховище даних книговидання та розповсюдження друкованих видань")
page = st.sidebar.radio("Розділ", ["Панель показників", "Інтеграція даних (ETL)",
                                   "Аналітичні звіти", "План додруку", "Метадані",
                                   "SQL-консоль"])

# ------------------------------------------------------------------ 1. панель
if page == "Панель показників":
    year = st.sidebar.selectbox("Рік", [2025, 2024])
    st.header(f"Ключові показники за {year} рік")
    kpi = query_df("SELECT * FROM dw.f_kpi(%s)", (year,))
    cols = st.columns(len(kpi))
    for c, r in zip(cols, kpi.itertuples()):
        v, p = float(r.value or 0), float(r.prev_value or 0)
        delta = f"{(v / p - 1) * 100:+.1f} %" if p else None
        inverse = "inverse" if "повернень" in r.kpi else "normal"
        c.metric(r.kpi, fmt(v), delta, delta_color=inverse)

    m = query_df("""SELECT make_date(year_num, month_num, 1) AS month, c.category_name AS category,
                           sum(f.revenue) AS revenue
                      FROM dw.fact_sales f JOIN dw.dim_date d USING (date_key)
                      JOIN dw.dim_book b USING (book_key) JOIN dw.dim_genre g USING (genre_key)
                      JOIN dw.dim_category c USING (category_key)
                     GROUP BY 1, 2 ORDER BY 1""")
    m["revenue"] = m["revenue"].astype(float)
    left, right = st.columns([3, 2])
    left.plotly_chart(px.bar(m, x="month", y="revenue", color="category",
                             labels={"month": "Місяць", "revenue": "Виручка, грн",
                                     "category": "Категорія"},
                             title="Роздрібна виручка за місяцями"), use_container_width=True)
    ch = query_df("""SELECT c.channel_name AS channel, sum(f.revenue) AS revenue
                       FROM dw.fact_sales f JOIN dw.dim_date d USING (date_key)
                       JOIN dw.dim_store s USING (store_key) JOIN dw.dim_channel c USING (channel_key)
                      WHERE d.year_num = %s GROUP BY 1""", (year,))
    ch["revenue"] = ch["revenue"].astype(float)
    right.plotly_chart(px.pie(ch, names="channel", values="revenue", hole=.45,
                              title="Структура продажів за каналами"), use_container_width=True)
    top = run_analysis("top", date_from=f"{year}-01-01", date_to=f"{year}-12-31", limit=10)
    st.subheader("Топ-10 видань")
    st.dataframe(top, hide_index=True, use_container_width=True)

# ------------------------------------------------------------------ 2. ETL
elif page == "Інтеграція даних (ETL)":
    st.header("Інтеграція даних із зовнішніх джерел")
    src = query_df("SELECT source_code AS \"Код\", source_name AS \"Джерело\", data_format AS \"Формат\","
                   " access_method AS \"Спосіб доступу\", location AS \"Розташування\","
                   " refresh_freq AS \"Оновлення\" FROM meta.md_sources")
    st.dataframe(src, hide_index=True, use_container_width=True)
    c1, c2 = st.columns(2)
    if c1.button("▶ Запустити ETL", type="primary"):
        from etl.pipeline import run_etl
        box = st.empty()
        lines: list[str] = []

        def log(msg):
            lines.append(msg)
            box.code("\n".join(lines))
        with st.spinner("Виконується завантаження…"):
            rid = run_etl(log)
        st.success(f"ETL №{rid} завершено")
    if c2.button("⟲ Перестворити структуру сховища"):
        from etl.pipeline import init_database
        init_database(lambda m: None)
        st.warning("Структуру сховища створено заново – виконайте ETL")
    runs = query_df("SELECT run_id, started_at, finished_at, status FROM meta.etl_run ORDER BY run_id DESC")
    if len(runs):
        rid = st.selectbox("Запуск ETL", runs["run_id"])
        log = query_df("""SELECT step AS "Крок", source_code AS "Джерело", rows_read AS "Прочитано",
                                 rows_loaded AS "Завантажено", rows_rejected AS "Відхилено",
                                 duration_ms AS "Час, мс", status AS "Статус", message AS "Повідомлення"
                            FROM meta.etl_log WHERE run_id = %s ORDER BY log_id""", (int(rid),))
        st.subheader("Журнал завантаження")
        st.dataframe(log, hide_index=True, use_container_width=True)
        rej = query_df("""SELECT source_code AS "Джерело", reason AS "Причина", count(*) AS "Записів"
                            FROM meta.etl_reject WHERE run_id = %s GROUP BY 1, 2 ORDER BY 3 DESC""",
                       (int(rid),))
        st.subheader("Відхилені записи (контроль якості даних)")
        st.dataframe(rej, hide_index=True, use_container_width=True)

# ------------------------------------------------------------------ 3. звіти
elif page == "Аналітичні звіти":
    key = st.sidebar.selectbox("Аналітична задача", list(ANALYSES),
                               format_func=lambda k: ANALYSES[k]["title"])
    a = ANALYSES[key]
    st.header(a["title"])
    params = {}
    pc = st.columns(4)
    if "year" in a["params"]:
        params["year"] = pc[0].selectbox("Рік", [2025, 2024])
    if "date_from" in a["params"]:
        params["date_from"] = pc[0].date_input("З", date(2025, 1, 1))
        params["date_to"] = pc[1].date_input("По", date(2025, 12, 31))
    if "region" in a["params"]:
        params["region"] = pc[2].selectbox("Макрорегіон", REGIONS, format_func=lambda r: r or "Уся Україна")
        params["limit"] = pc[3].number_input("Кількість позицій", 5, 50, 10)
    if "as_of" in a["params"]:
        params["as_of"] = pc[0].date_input("Станом на", date(2025, 12, 31))
    if "publisher" in a["params"]:
        pubs = query_df("SELECT publisher_code, publisher_name FROM dw.dim_publisher ORDER BY 2")
        opts = [None] + pubs["publisher_code"].tolist()
        names = dict(zip(pubs["publisher_code"], pubs["publisher_name"]))
        params["publisher"] = pc[0].selectbox("Видавництво", opts,
                                              format_func=lambda c: names.get(c, "Усі видавництва"))
    df = run_analysis(key, **params)

    if key == "dynamics":
        fig = px.line(df, x="Місяць", y="Виручка, грн", color="Категорія", markers=True)
    elif key == "top":
        fig = px.bar(df, x="Прим.", y="Назва", orientation="h", color="Видавництво")
        fig.update_yaxes(autorange="reversed")
    elif key == "sell_through":
        fig = px.scatter(df, x="Реалізація, %", y="Запас, міс", color="Рекомендація",
                         size="Надруковано", hover_name="Назва", log_y=True)
    elif key == "returns":
        d = df[(df["Макрорегіон"] != "Разом")]
        fig = px.bar(d, x="Макрорегіон", y="Рівень повернень, %", color="Канал збуту", barmode="group")
    elif key == "profit":
        fig = px.scatter(df, x="Собівартість друку, грн", y="Валовий прибуток, грн",
                         color="Видавництво", hover_name="Назва")
    elif key == "abc":
        fig = px.histogram(df, x="Клас", color="ABC", category_orders={"Клас": sorted(df["Клас"].unique())})
    elif key == "cube":
        d = df[(df["Видавництво"] != "УСІ ВИДАВНИЦТВА") & (df["Макрорегіон"] != "Україна")]
        fig = px.density_heatmap(d, x="Макрорегіон", y="Видавництво", z="Частка в регіоні, %",
                                 histfunc="sum", text_auto=True)
    else:
        d = df[df["Жанр"] != "УСІ ЖАНРИ"]
        fig = px.scatter(d, x="Сер. оцінка", y="Сер. продажі, прим.", size="Відгуків",
                         text="Жанр")
    st.plotly_chart(fig, use_container_width=True)
    st.dataframe(df, hide_index=True, use_container_width=True)
    c1, c2 = st.columns(2)
    c1.download_button("⬇ Експорт у CSV", df.to_csv(index=False).encode("utf-8-sig"),
                       f"{key}.csv", "text/csv")
    c2.download_button("⬇ Експорт у Excel", to_xlsx(df), f"{key}.xlsx")

# ------------------------------------------------------------------ 4. додрук
elif page == "План додруку":
    st.header("Формування плану додруку (процедура dw.sp_build_reprint_plan)")
    c = st.columns(3)
    as_of = c[0].date_input("Дата планування", date(2025, 12, 31))
    horizon = c[1].slider("Горизонт, міс.", 3, 12, 6)
    safety = c[2].slider("Страховий запас, %", 0, 50, 15) / 100
    plan = build_reprint_plan(str(as_of), horizon, safety)
    st.metric("Позицій до додруку", len(plan), f"{int(plan['Обсяг додруку'].sum()):,} прим.".replace(",", " "))
    st.dataframe(plan, hide_index=True, use_container_width=True)

# ------------------------------------------------------------------ 5. метадані
elif page == "Метадані":
    st.header("Репозиторій метаданих сховища")
    t = query_df("""SELECT table_name AS "Таблиця", table_type AS "Тип", description AS "Опис",
                           grain AS "Зерно", source_code AS "Джерело", load_mode AS "Режим завантаження",
                           row_count AS "Рядків", last_loaded AS "Оновлено"
                      FROM meta.md_tables WHERE table_type <> 'staging' ORDER BY 2, 1""")
    st.dataframe(t, hide_index=True, use_container_width=True)
    tbl = st.selectbox("Атрибути таблиці", t["Таблиця"])
    cols = query_df("""SELECT column_name AS "Атрибут", data_type AS "Тип", description AS "Опис",
                              source_field AS "Поле джерела", transform_rule AS "Правило перетворення"
                         FROM meta.md_columns WHERE table_name = %s""", (tbl,))
    st.dataframe(cols, hide_index=True, use_container_width=True)

# ------------------------------------------------------------------ 6. SQL
else:
    st.header("SQL-консоль (лише читання)")
    sql = st.text_area("Запит", "SELECT * FROM dw.f_top_books('2025-09-01', '2025-12-31', 'Захід', 5);",
                       height=120)
    if st.button("Виконати"):
        if not sql.strip().lower().startswith(("select", "with")):
            st.error("Дозволено лише запити SELECT / WITH")
        else:
            try:
                st.dataframe(query_df(sql), hide_index=True, use_container_width=True)
            except Exception as e:  # noqa: BLE001
                st.error(str(e))
