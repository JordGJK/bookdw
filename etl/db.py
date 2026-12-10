"""Робота з підключенням до сховища даних PostgreSQL."""
from __future__ import annotations

import io
from contextlib import contextmanager

import pandas as pd
import psycopg2

import config


@contextmanager
def connect(autocommit: bool = False):
    con = psycopg2.connect(config.PG_DSN)
    con.autocommit = autocommit
    try:
        yield con
        if not autocommit:
            con.commit()
    except Exception:
        if not autocommit:
            con.rollback()
        raise
    finally:
        con.close()


def run_sql_file(con, path) -> None:
    with con.cursor() as cur:
        cur.execute(path.read_text(encoding="utf-8"))


def copy_df(con, df: pd.DataFrame, table: str) -> int:
    """Швидке масове завантаження DataFrame у таблицю командою COPY."""
    buf = io.StringIO()
    df.to_csv(buf, index=False, header=False, sep="\t", na_rep="\\N")
    buf.seek(0)
    with con.cursor() as cur:
        cur.execute(f"TRUNCATE {table}")
        cur.copy_expert(
            f"COPY {table} ({', '.join(df.columns)}) FROM STDIN WITH (FORMAT text)", buf)
    return len(df)


def query_df(sql: str, params=None) -> pd.DataFrame:
    with connect() as con:
        with con.cursor() as cur:
            cur.execute(sql, params)
            cols = [d[0] for d in cur.description]
            return pd.DataFrame(cur.fetchall(), columns=cols)
