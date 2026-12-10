"""Каталог аналітичних задач та виклик відповідних функцій сховища."""
from __future__ import annotations

import pandas as pd

from etl.db import connect, query_df

# ключ -> опис аналізу, SQL-виклик, параметри за замовчуванням, підписи стовпців
ANALYSES = {
    "dynamics": {
        "title": "Динаміка продажів за місяцями та категоріями",
        "sql": "SELECT * FROM dw.f_sales_dynamics(%(year)s)",
        "params": {"year": 2025},
        "columns": ["Місяць №", "Місяць", "Категорія", "Прим.", "Виручка, грн",
                    "Виручка попер. року", "Зміна р/р, %", "Частка, %"],
    },
    "top": {
        "title": "Рейтинг бестселерів",
        "sql": "SELECT * FROM dw.f_top_books(%(date_from)s, %(date_to)s, %(region)s, %(limit)s)",
        "params": {"date_from": "2025-01-01", "date_to": "2025-12-31", "region": None, "limit": 10},
        "columns": ["Місце", "ISBN", "Назва", "Автор(и)", "Видавництво", "Жанр", "Прим.",
                    "Виручка, грн"],
    },
    "sell_through": {
        "title": "Реалізація тиражів і рекомендації (sell-through)",
        "sql": "SELECT * FROM dw.f_sell_through(%(as_of)s)",
        "params": {"as_of": "2025-12-31"},
        "columns": ["ISBN", "Назва", "Видавництво", "Дата виходу", "Надруковано",
                    "Відвантажено", "Повернуто", "Продано", "Залишок видавця",
                    "Залишок у торгівлі", "Реалізація, %", "Сер. продажі/міс",
                    "Запас, міс", "Рекомендація"],
    },
    "returns": {
        "title": "Повернення за каналами збуту та макрорегіонами",
        "sql": "SELECT * FROM dw.f_returns_analysis(%(year)s)",
        "params": {"year": 2025},
        "columns": ["Канал збуту", "Макрорегіон", "Відвантажено", "Повернуто",
                    "Рівень повернень, %", "Сума повернень, грн"],
    },
    "profit": {
        "title": "Рентабельність видань",
        "sql": "SELECT * FROM dw.f_book_profitability(%(publisher)s)",
        "params": {"publisher": None},
        "columns": ["ISBN", "Назва", "Видавництво", "Тираж", "Собівартість друку, грн",
                    "Чиста оптова виручка, грн", "Роздрібна виручка, грн",
                    "Валовий прибуток, грн", "Маржа, %", "ROI, %"],
    },
    "abc": {
        "title": "ABC/XYZ-аналіз асортименту",
        "sql": "SELECT * FROM dw.f_abc_xyz(%(date_from)s, %(date_to)s)",
        "params": {"date_from": "2025-01-01", "date_to": "2025-12-31"},
        "columns": ["ISBN", "Назва", "Виручка, грн", "Частка, %", "Накопич. частка, %",
                    "ABC", "Коеф. варіації", "XYZ", "Клас"],
    },
    "cube": {
        "title": "Частки видавництв за макрорегіонами (OLAP-куб)",
        "sql": "SELECT * FROM dw.f_publisher_region_cube(%(year)s)",
        "params": {"year": 2025},
        "columns": ["Видавництво", "Макрорегіон", "Прим.", "Виручка, грн", "Частка в регіоні, %"],
    },
    "rating": {
        "title": "Оцінки читачів і продажі за жанрами",
        "sql": "SELECT * FROM dw.f_rating_vs_sales()",
        "params": {},
        "columns": ["Жанр", "Видань", "Відгуків", "Сер. оцінка", "Сер. продажі, прим.",
                    "Кореляція оцінка–продажі"],
    },
}


def run_analysis(key: str, **params) -> pd.DataFrame:
    a = ANALYSES[key]
    p = {**a["params"], **params}
    df = query_df(a["sql"], p)
    df.columns = a["columns"]
    for c in df.columns:                      # Decimal -> float для відображення
        if df[c].dtype == object and len(df) and type(df[c].iloc[0]).__name__ == "Decimal":
            df[c] = df[c].astype(float)
    return df


def build_reprint_plan(as_of: str = "2025-12-31", horizon: int = 6, safety: float = 0.15) -> pd.DataFrame:
    with connect() as con:
        with con.cursor() as cur:
            cur.execute("CALL dw.sp_build_reprint_plan(%s, %s, %s)", (as_of, horizon, safety))
    df = query_df("SELECT isbn, title, available_stock, forecast_demand, reprint_copies, priority "
                  "FROM dw.reprint_plan WHERE plan_date = %s ORDER BY priority, reprint_copies DESC",
                  (as_of,))
    df.columns = ["ISBN", "Назва", "Доступний залишок", "Прогноз попиту", "Обсяг додруку",
                  "Пріоритет"]
    return df
