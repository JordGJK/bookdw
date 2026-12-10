"""Етап Transform: очищення, нормалізація та перевірка якості даних.

Кожна функція повертає кортеж (очищені_дані, відхилені_записи), де
відхилені записи – DataFrame зі стовпцями record_key, reason, raw_record.
"""
from __future__ import annotations

import re

import numpy as np
import pandas as pd

REJ_COLS = ["record_key", "reason", "raw_record"]


def isbn_normalize(value: str) -> str | None:
    """Вилучає дефіси/пробіли та перевіряє контрольну цифру ISBN-13."""
    if value is None:
        return None
    s = re.sub(r"[\s\-]", "", str(value))
    if not re.fullmatch(r"97[89]\d{10}", s):
        return None
    total = sum((1 if i % 2 == 0 else 3) * int(d) for i, d in enumerate(s[:12]))
    return s if (10 - total % 10) % 10 == int(s[12]) else None


def parse_dates(series: pd.Series) -> pd.Series:
    """Розпізнає дати у форматах РРРР-ММ-ДД, ДД.ММ.РРРР та РРРРММДД."""
    s = series.astype(str).str.strip()
    out = pd.to_datetime(s, format="%Y-%m-%d", errors="coerce")
    for fmt in ("%d.%m.%Y", "%Y%m%d", "%Y-%m-%d %H:%M:%S"):
        mask = out.isna()
        if mask.any():
            out[mask] = pd.to_datetime(s[mask], format=fmt, errors="coerce")
    return out.dt.date


def _rejects(df: pd.DataFrame, mask, key: str, reason: str) -> pd.DataFrame:
    part = df[mask]
    return pd.DataFrame({
        "record_key": part[key].astype(str),
        "reason": reason,
        "raw_record": part.astype(str).to_json(orient="records", force_ascii=False, lines=True)
                      .splitlines() if len(part) else [],
    }, columns=REJ_COLS)


# ---------------------------------------------------------------- каталог
def transform_catalog(raw: dict) -> tuple[dict, pd.DataFrame]:
    rejects = []
    book = raw["book"].copy()
    book["isbn_n"] = book["isbn"].map(isbn_normalize)
    rejects.append(_rejects(book, book["isbn_n"].isna(), "isbn", "Невалідний ISBN у каталозі"))
    book = book[book["isbn_n"].notna()].assign(isbn=lambda d: d["isbn_n"]).drop(columns="isbn_n")
    book["pub_date"] = parse_dates(book["pub_date"])
    book["pages"] = pd.to_numeric(book["pages"], errors="coerce").astype("Int64")
    book["title"] = book["title"].str.strip()
    book = book.drop_duplicates("isbn", keep="last")

    price = raw["price"].copy()
    price["isbn"] = price["isbn"].map(isbn_normalize)
    price["price"] = pd.to_numeric(price["price"], errors="coerce")
    price["valid_from"] = parse_dates(price["valid_from"])
    price = price.dropna().drop_duplicates(["isbn", "valid_from"])

    ba = raw["book_author"].copy()
    ba["isbn"] = ba["isbn"].map(isbn_normalize)
    ba["author_order"] = pd.to_numeric(ba["author_order"]).astype(int)
    ba = ba.dropna()
    clean = {"publisher": raw["publisher"], "author": raw["author"], "book": book,
             "price": price, "book_author": ba}
    return clean, pd.concat(rejects, ignore_index=True)


# ---------------------------------------------------------------- тиражі
def transform_print(raw: dict) -> tuple[dict, pd.DataFrame]:
    df = raw["print_run"].copy()
    df["isbn"] = df["isbn"].map(isbn_normalize)
    # «1 500» / «1500.0» -> 1500
    df["copies"] = pd.to_numeric(df["copies"].str.replace(r"[\s ]", "", regex=True),
                                 errors="coerce")
    df["cost_per_copy"] = pd.to_numeric(df["cost_per_copy"].str.replace(",", "."), errors="coerce")
    df["order_date"] = parse_dates(df["order_date"])
    df["delivery_date"] = parse_dates(df["delivery_date"])
    bad = df["isbn"].isna() | df["copies"].isna() | (df["copies"] <= 0) | df["cost_per_copy"].isna()
    rej = _rejects(df, bad, "run_code", "Некоректний рядок тиражу")
    df = df[~bad].copy()
    df["copies"] = df["copies"].astype(int)
    return {"print_run": df, "printhouse": raw["printhouse"]}, rej


# ---------------------------------------------------------------- точки продажу
def transform_stores(raw: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    df = raw.copy()
    df["store_code"] = df["store_code"].str.strip().str.upper()
    dup = df.duplicated("store_code", keep="first")
    rej = _rejects(df, dup, "store_code", "Дублікат коду торговельної точки")
    df = df[~dup & df["active"].astype(bool)]
    df["opened"] = parse_dates(df["opened"])
    return df[["store_code", "name", "channel", "city", "oblast", "opened"]], rej


# ---------------------------------------------------------------- склад (ODBC)
def transform_wms(raw: dict) -> tuple[dict, pd.DataFrame]:
    sh = raw["shipment"].copy()
    sh["isbn"] = sh["isbn"].map(isbn_normalize)
    sh["ship_date"] = parse_dates(sh["ship_date"])
    bad = sh["isbn"].isna() | (sh["qty"] <= 0)
    rej = _rejects(sh, bad, "ship_id", "Некоректне відвантаження")
    sh = sh[~bad]
    rt = raw["goods_return"].copy()
    rt["return_date"] = parse_dates(rt["return_date"])
    rt = rt[rt["qty"] > 0]
    return {"shipment": sh, "goods_return": rt}, rej


# ---------------------------------------------------------------- продажі (CSV)
def transform_sales(raw: pd.DataFrame, price_lookup: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """price_lookup – історія цін каталогу (isbn, price, valid_from) для заповнення пропусків."""
    df = raw.copy()
    rejects = []
    n0 = len(df)
    # 1) повні дублікати чеків
    dup = df.duplicated(keep="first")
    rejects.append(_rejects(df, dup, "receipt_no", "Дублікат рядка чека"))
    df = df[~dup].copy()
    # 2) ISBN
    df["isbn_n"] = df["isbn"].map(isbn_normalize)
    bad = df["isbn_n"].isna()
    rejects.append(_rejects(df, bad, "receipt_no", "Невалідний ISBN (контрольна цифра)"))
    df = df[~bad].copy()
    df["isbn"] = df.pop("isbn_n")
    # 3) кількість
    df["qty"] = pd.to_numeric(df["qty"], errors="coerce")
    bad = df["qty"].isna() | (df["qty"] <= 0)
    rejects.append(_rejects(df, bad, "receipt_no", "Неприпустима кількість (≤ 0)"))
    df = df[~bad].copy()
    df["qty"] = df["qty"].astype(int)
    # 4) дата у двох форматах
    df["sale_date"] = parse_dates(df["date"])
    bad = df["sale_date"].isna()
    rejects.append(_rejects(df, bad, "receipt_no", "Нерозпізнана дата"))
    df = df[~bad].copy()
    # 5) пропущена ціна – беремо ціну каталогу, чинну на дату продажу
    df["price"] = pd.to_numeric(df["price"], errors="coerce")
    df["discount_pct"] = pd.to_numeric(df["discount_pct"], errors="coerce").fillna(0)
    miss = df["price"].isna()
    if miss.any():
        pl = price_lookup.sort_values("valid_from")
        pl = pl.assign(valid_from=pd.to_datetime(pl["valid_from"]))
        m = df.loc[miss, ["isbn", "sale_date"]].assign(
            sale_date=lambda d: pd.to_datetime(d["sale_date"])).reset_index()
        m = m.sort_values("sale_date")
        back = pd.merge_asof(m, pl, left_on="sale_date", right_on="valid_from",
                             by="isbn", direction="backward")
        fwd = pd.merge_asof(m, pl, left_on="sale_date", right_on="valid_from",
                            by="isbn", direction="forward")      # продаж до дати першої ціни
        df.loc[back["index"], "price"] = back["price"].fillna(fwd["price"]).values
    df["price_filled"] = miss
    clean = df[["receipt_no", "sale_date", "store_code", "isbn", "qty", "price", "discount_pct"]]
    rej = pd.concat(rejects, ignore_index=True)
    stats = {"read": n0, "clean": len(clean), "rejected": len(rej),
             "price_filled": int(miss.sum())}
    return clean, rej, stats


# ---------------------------------------------------------------- відгуки (NoSQL)
def transform_reviews(raw: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    df = raw.copy()
    df["isbn"] = df["isbn"].map(isbn_normalize)
    df["rating"] = pd.to_numeric(df["rating"], errors="coerce")
    bad = df["isbn"].isna() | ~df["rating"].between(1, 5)
    rej = _rejects(df, bad, "review_id", "Некоректний відгук")
    df = df[~bad].copy()
    df["created"] = pd.to_datetime(df["created_at"], utc=True).dt.date
    df["helpful_votes"] = df["helpful_votes"].fillna(0).astype(int)
    df["rating"] = df["rating"].astype(int)
    df["store_code"] = df["store_code"].replace({np.nan: None})
    return df[["review_id", "isbn", "rating", "created", "store_code", "user_city",
               "helpful_votes", "text_len"]], rej
