"""Оркестрація ETL-процесу: Extract -> Transform -> Load (staging) -> процедури СД."""
from __future__ import annotations

import time
from typing import Callable

import pandas as pd

import config
from etl import extract as E
from etl import transform as T
from etl.db import connect, copy_df, run_sql_file

SQL_FILES = ["01_schema.sql", "02_metadata.sql", "03_etl_procedures.sql",
             "04_analytics.sql", "05_metadata_content.sql"]


def init_database(log: Callable[[str], None] = print) -> None:
    """Створює (перестворює) структуру сховища, процедури та метадані."""
    with connect() as con:
        for name in SQL_FILES:
            run_sql_file(con, config.SQL_DIR / name)
            log(f"Виконано {name}")


class EtlRun:
    def __init__(self, con, log: Callable[[str], None]):
        self.con, self.log = con, log
        with con.cursor() as cur:
            cur.execute("INSERT INTO meta.etl_run DEFAULT VALUES RETURNING run_id")
            self.run_id = cur.fetchone()[0]
        con.commit()

    def write_log(self, step, source, read, loaded, rejected, t0, status="OK", msg=None):
        with self.con.cursor() as cur:
            cur.execute(
                "INSERT INTO meta.etl_log(run_id, step, source_code, rows_read, rows_loaded,"
                " rows_rejected, duration_ms, status, message) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (self.run_id, step, source, read, loaded, rejected,
                 int((time.perf_counter() - t0) * 1000), status, msg))
        self.log(f"[{source}] {step}: прочитано {read}, у staging {loaded}, відхилено {rejected}")

    def write_rejects(self, source: str, rej: pd.DataFrame):
        if rej is None or rej.empty:
            return
        with self.con.cursor() as cur:
            cur.executemany(
                "INSERT INTO meta.etl_reject(run_id, source_code, record_key, reason, raw_record)"
                " VALUES (%s,%s,%s,%s,%s)",
                [(self.run_id, source, r.record_key, r.reason, r.raw_record)
                 for r in rej.itertuples()])


def run_etl(log: Callable[[str], None] = print) -> int:
    with connect() as con:
        run = EtlRun(con, log)
        log(f"Запуск ETL №{run.run_id}")

        # XML – каталог
        t0 = time.perf_counter()
        raw = E.extract_xml_catalog()
        cat, rej = T.transform_catalog(raw)
        copy_df(con, cat["publisher"], "stg.catalog_publisher")
        copy_df(con, cat["author"], "stg.catalog_author")
        copy_df(con, cat["book"][["isbn", "title", "category", "genre", "publisher_code",
                                  "pub_date", "pages", "format", "cover_type"]], "stg.catalog_book")
        copy_df(con, cat["price"][["isbn", "price", "valid_from"]], "stg.catalog_price")
        copy_df(con, cat["book_author"], "stg.book_author")
        run.write_rejects("XML", rej)
        run.write_log("EXTRACT+TRANSFORM catalog", "XML", len(raw["book"]), len(cat["book"]), len(rej), t0)

        # XLSX – тиражі
        t0 = time.perf_counter()
        raw = E.extract_xlsx_print()
        pr, rej = T.transform_print(raw)
        copy_df(con, pr["printhouse"], "stg.printhouse")
        copy_df(con, pr["print_run"], "stg.print_run")
        run.write_rejects("XLSX", rej)
        run.write_log("EXTRACT+TRANSFORM print runs", "XLSX", len(raw["print_run"]),
                      len(pr["print_run"]), len(rej), t0)

        # JSON – точки продажу
        t0 = time.perf_counter()
        raw = E.extract_json_stores()
        st, rej = T.transform_stores(raw)
        copy_df(con, st, "stg.store")
        run.write_rejects("JSON", rej)
        run.write_log("EXTRACT+TRANSFORM stores", "JSON", len(raw), len(st), len(rej), t0)

        # ODBC – склад дистриб'ютора
        t0 = time.perf_counter()
        raw = E.extract_odbc_wms()
        wms, rej = T.transform_wms(raw)
        copy_df(con, wms["shipment"], "stg.shipment")
        copy_df(con, wms["goods_return"], "stg.goods_return")
        run.write_rejects("ODBC", rej)
        run.write_log("EXTRACT+TRANSFORM shipments/returns", "ODBC",
                      len(raw["shipment"]) + len(raw["goods_return"]),
                      len(wms["shipment"]) + len(wms["goods_return"]), len(rej), t0)

        # CSV – продажі
        t0 = time.perf_counter()
        raw = E.extract_csv_sales()
        sales, rej, stats = T.transform_sales(raw, cat["price"])
        copy_df(con, sales, "stg.sale")
        run.write_rejects("CSV", rej)
        run.write_log("EXTRACT+TRANSFORM sales", "CSV", stats["read"], stats["clean"],
                      stats["rejected"], t0,
                      msg=f"заповнено пропущених цін: {stats['price_filled']}")

        # NoSQL – відгуки
        t0 = time.perf_counter()
        raw = E.extract_nosql_reviews()
        rv, rej = T.transform_reviews(raw)
        copy_df(con, rv, "stg.review")
        run.write_rejects("NOSQL", rej)
        run.write_log("EXTRACT+TRANSFORM reviews", "NOSQL", len(raw), len(rv), len(rej), t0)
        con.commit()

        # Load: збережені процедури сховища
        t0 = time.perf_counter()
        with con.cursor() as cur:
            cur.execute("CALL dw.sp_run_load(%s)", (run.run_id,))
        con.commit()
        log(f"Процедури завантаження виконано за {time.perf_counter() - t0:.1f} с")
        return run.run_id
