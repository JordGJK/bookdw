"""Контрольний приклад: автоматична перевірка коректності ETL та аналітики.

Запуск:  python -m pytest -v tests
Перевірки звіряють дані сховища з первинними джерелами, обчисленими
незалежно засобами pandas / sqlite3.
"""
import sqlite3
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: E402
from analytics import run_analysis  # noqa: E402
from etl.db import query_df  # noqa: E402
from etl.transform import isbn_normalize, parse_dates  # noqa: E402


def scalar(sql, params=None):
    return query_df(sql, params).iloc[0, 0]


# ------------------------------------------------------------ модульні тести
@pytest.mark.parametrize("raw,expected", [
    ("9786177611669", "9786177611669"),
    ("978-617-761-166-9", "9786177611669"),
    ("978617000000X", None),
    ("9786177611660", None),          # хибна контрольна цифра
])
def test_isbn_normalize(raw, expected):
    assert isbn_normalize(raw) == expected


def test_parse_dates_formats():
    d = parse_dates(pd.Series(["2025-03-01", "01.03.2025", "20250301"]))
    assert d.nunique() == 1


# ------------------------------------------------------------ повнота завантаження
def test_csv_rows_balance():
    """Кожен рядок CSV або завантажено у факт, або відхилено з причиною."""
    n_csv = len(pd.read_csv(config.CSV_SALES, sep=";", dtype=str))
    run = int(scalar("SELECT min(run_id) FROM meta.etl_run"))
    rejected = scalar("SELECT count(*) FROM meta.etl_reject WHERE run_id=%s AND source_code='CSV'", (run,))
    loaded = scalar("SELECT count(*) FROM dw.fact_sales")
    assert loaded + rejected == n_csv


def test_odbc_shipments_complete():
    con = sqlite3.connect(config.SQLITE_WMS)
    n_src, q_src = con.execute("SELECT count(*), sum(qty) FROM shipment").fetchone()
    con.close()
    assert scalar("SELECT count(*) FROM dw.fact_shipment") == n_src
    assert scalar("SELECT sum(qty_shipped) FROM dw.fact_shipment") == q_src


def test_revenue_matches_source():
    """Виручка у сховищі = виручка, обчислена безпосередньо з CSV
    (без дублікатів і відхилених рядків; рядки з пропущеною ціною звіряються окремо)."""
    df = pd.read_csv(config.CSV_SALES, sep=";", dtype=str, keep_default_na=False).drop_duplicates()
    ok = (df["isbn"].map(isbn_normalize).notna() & (pd.to_numeric(df["qty"]) > 0)
          & (df["store_code"] != "ST999"))
    full = df[ok & (df["price"] != "")]
    expected = (full["qty"].astype(int) * full["price"].astype(float)
                * (1 - full["discount_pct"].astype(float) / 100)).round(2).sum()
    no_price = tuple(df.loc[ok & (df["price"] == ""), "receipt_no"]) or ("-",)
    actual = float(scalar("SELECT sum(revenue) FROM dw.fact_sales WHERE receipt_no NOT IN %s",
                          (no_price,)))
    assert abs(actual - expected) < 1.0
    # рядки з пропущеною ціною завантажено з ціною каталогу
    assert scalar("SELECT count(*) FROM dw.fact_sales WHERE receipt_no IN %s", (no_price,)) == len(
        [r for r in no_price if r != "-"])


def test_no_orphan_facts():
    assert scalar("SELECT count(*) FROM dw.fact_sales f LEFT JOIN dw.dim_book b USING (book_key) "
                  "WHERE b.book_key IS NULL") == 0
    assert scalar("SELECT count(*) FROM dw.fact_return r LEFT JOIN dw.fact_shipment s "
                  "USING (shipment_id) WHERE s.shipment_id IS NULL") == 0


# ------------------------------------------------------------ SCD-2
def test_scd2_versions():
    """Для переоцінених видань існує по дві версії, поточна – лише одна."""
    v = query_df("SELECT isbn, count(*) n, sum(is_current::int) cur FROM dw.dim_book GROUP BY isbn")
    assert (v["cur"] == 1).all()
    assert (v["n"] == 2).sum() == 18


def test_sales_use_actual_price_version():
    bad = scalar("""SELECT count(*) FROM dw.fact_sales f JOIN dw.dim_book b USING (book_key)
                    JOIN dw.dim_date d USING (date_key)
                    WHERE d.full_date >= b.valid_to""")
    assert bad == 0


# ------------------------------------------------------------ аналітика
def test_sell_through_balance():
    st = run_analysis("sell_through")
    assert ((st["Надруковано"] - st["Відвантажено"] + st["Повернуто"]) == st["Залишок видавця"]).all()
    assert (st["Залишок у торгівлі"] >= 0).all(), "продано більше, ніж відвантажено"
    assert (st["Залишок видавця"] >= 0).all(), "відвантажено більше, ніж надруковано"


def test_abc_classes_cover_revenue():
    abc = run_analysis("abc")
    share_a = abc.loc[abc["ABC"] == "A", "Частка, %"].sum()
    assert 75 <= share_a <= 85
    assert abs(abc["Частка, %"].sum() - 100) < 0.1


def test_returns_rollup_total():
    r = run_analysis("returns")
    total = r[(r["Канал збуту"] == "УСІ КАНАЛИ")].iloc[0]
    parts = r[(r["Макрорегіон"] == "Разом") & (r["Канал збуту"] != "УСІ КАНАЛИ")]
    assert parts["Відвантажено"].sum() == total["Відвантажено"]


def test_etl_idempotent():
    """Повторний запуск ETL не дублює факти."""
    from etl.pipeline import run_etl
    before = scalar("SELECT count(*) FROM dw.fact_sales")
    run_etl(lambda m: None)
    assert scalar("SELECT count(*) FROM dw.fact_sales") == before
