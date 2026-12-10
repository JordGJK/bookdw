-- =====================================================================
-- 02_metadata.sql – репозиторій метаданих сховища та журнал ETL
-- =====================================================================
DROP TABLE IF EXISTS meta.md_columns, meta.md_tables, meta.md_sources,
    meta.etl_reject, meta.etl_log, meta.etl_run CASCADE;

-- джерела даних
CREATE TABLE meta.md_sources (
    source_code  varchar(10) PRIMARY KEY,
    source_name  text NOT NULL,
    data_format  varchar(20) NOT NULL,
    access_method text NOT NULL,
    location     text NOT NULL,
    owner_dept   text,
    refresh_freq text
);
-- таблиці сховища (технічні та бізнес-метадані)
CREATE TABLE meta.md_tables (
    table_name   text PRIMARY KEY,
    table_type   varchar(12) NOT NULL CHECK (table_type IN
                 ('staging','dimension','fact','bridge','mart','metadata')),
    description  text NOT NULL,
    grain        text,
    source_code  varchar(10) REFERENCES meta.md_sources,
    load_mode    text,
    row_count    bigint,
    last_loaded  timestamp
);
-- атрибути таблиць
CREATE TABLE meta.md_columns (
    table_name   text REFERENCES meta.md_tables ON DELETE CASCADE,
    column_name  text,
    data_type    text,
    description  text,
    source_field text,
    transform_rule text,
    PRIMARY KEY (table_name, column_name)
);
-- журнал запусків ETL
CREATE TABLE meta.etl_run (
    run_id      serial PRIMARY KEY,
    started_at  timestamp NOT NULL DEFAULT clock_timestamp(),
    finished_at timestamp,
    status      varchar(10) NOT NULL DEFAULT 'RUNNING',
    initiator   text DEFAULT current_user
);
CREATE TABLE meta.etl_log (
    log_id        bigserial PRIMARY KEY,
    run_id        int REFERENCES meta.etl_run,
    step          text NOT NULL,
    source_code   varchar(10),
    rows_read     int,
    rows_loaded   int,
    rows_rejected int,
    duration_ms   int,
    status        varchar(10) NOT NULL,
    message       text,
    logged_at     timestamp NOT NULL DEFAULT clock_timestamp()
);
-- відхилені записи (карантин якості даних)
CREATE TABLE meta.etl_reject (
    reject_id   bigserial PRIMARY KEY,
    run_id      int REFERENCES meta.etl_run,
    source_code varchar(10),
    record_key  text,
    reason      text NOT NULL,
    raw_record  text
);

INSERT INTO meta.md_sources VALUES
 ('XML', 'Каталог видань (ONIX 3.0)', 'XML', 'Файл, xml.etree', 'data_sources/catalog.xml', 'Видавництва / асоціація видавців', 'щотижня'),
 ('XLSX','Замовлення тиражів у друкарнях', 'XLSX', 'Файл, openpyxl/pandas', 'data_sources/print_runs.xlsx', 'Виробничий відділ', 'щомісяця'),
 ('JSON','Довідник торговельних точок', 'JSON', 'Файл, json', 'data_sources/stores.json', 'Відділ збуту', 'за зміною'),
 ('ODBC','Облікова БД складу дистриб''ютора (відвантаження, повернення)', 'SQL', 'ODBC (pyodbc, драйвер SQLite3)', 'data_sources/distributor_wms.db', 'Логістичний центр', 'щодня'),
 ('CSV', 'Продажі POS-терміналів книгарень', 'CSV', 'Файл, pandas.read_csv', 'data_sources/pos_sales.csv', 'Торговельні мережі', 'щодня'),
 ('NOSQL','Відгуки читачів інтернет-магазину', 'BSON/JSON', 'MongoDB (pymongo / mongomock)', 'bookshop_online.reviews', 'Інтернет-магазин', 'щодня');
