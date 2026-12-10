"""Конфігурація програмного забезпечення BookDW.

Параметри підключення можна перевизначити змінними оточення
BOOKDW_DSN, BOOKDW_MONGO_URI, BOOKDW_ODBC_DSN.
"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data_sources"
SQL_DIR = BASE_DIR / "sql"
EXPORT_DIR = BASE_DIR / "export"

# Сховище даних (PostgreSQL)
PG_DSN = os.getenv(
    "BOOKDW_DSN",
    "host=localhost port=5432 dbname=bookdw user=bookdw password=bookdw",
)

# Файлові джерела
CSV_SALES = DATA_DIR / "pos_sales.csv"            # чеки POS-терміналів книгарень
XLSX_PRINT = DATA_DIR / "print_runs.xlsx"         # замовлення тиражів у друкарнях
JSON_STORES = DATA_DIR / "stores.json"            # довідник торговельних точок
XML_CATALOG = DATA_DIR / "catalog.xml"            # ONIX-подібний каталог видань
SQLITE_WMS = DATA_DIR / "distributor_wms.db"      # БД складу дистриб'ютора (ODBC)
NOSQL_DUMP = DATA_DIR / "reviews_dump.jsonl"      # експорт колекції MongoDB

# ODBC-джерело: облікова система складу дистриб'ютора
ODBC_CONN_STR = os.getenv(
    "BOOKDW_ODBC_DSN",
    f"DRIVER={{SQLite3 ODBC Driver}};Database={SQLITE_WMS}",
)

# NoSQL-джерело: MongoDB (якщо URI не задано, використовується емулятор mongomock)
MONGO_URI = os.getenv("BOOKDW_MONGO_URI", "")
MONGO_DB = "bookshop_online"
MONGO_COLLECTION = "reviews"

# Період даних контрольного прикладу
PERIOD_START = "2024-01-01"
PERIOD_END = "2025-12-31"
RANDOM_SEED = 2026
