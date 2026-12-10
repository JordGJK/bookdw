-- =====================================================================
-- BookDW: сховище даних книговидання та розповсюдження друкованих видань
-- 01_schema.sql – схеми, проміжна область (staging), виміри та факти
-- Архітектура: «сніжинка» з кількома таблицями фактів (сузір'я фактів)
-- =====================================================================
CREATE SCHEMA IF NOT EXISTS stg;    -- проміжна область (сирі дані джерел)
CREATE SCHEMA IF NOT EXISTS dw;     -- виміри, факти, вітрини
CREATE SCHEMA IF NOT EXISTS meta;   -- метадані та журнал ETL

-- ------------------------------------------------------------ STAGING
DROP TABLE IF EXISTS stg.catalog_book, stg.catalog_author, stg.catalog_publisher,
    stg.catalog_price, stg.book_author, stg.print_run, stg.printhouse, stg.store,
    stg.shipment, stg.goods_return, stg.sale, stg.review CASCADE;

CREATE TABLE stg.catalog_publisher (publisher_code varchar(10), name text, city text);
CREATE TABLE stg.catalog_author    (author_code varchar(10), full_name text, country text);
CREATE TABLE stg.catalog_book (
    isbn char(13), title text, category text, genre text, publisher_code varchar(10),
    pub_date date, pages int, format text, cover_type text);
CREATE TABLE stg.catalog_price (isbn char(13), price numeric(10,2), valid_from date);
CREATE TABLE stg.book_author  (isbn char(13), author_code varchar(10), author_order int);
CREATE TABLE stg.printhouse   (printhouse_code varchar(10), name text, city text);
CREATE TABLE stg.print_run (
    run_code varchar(12), isbn char(13), printhouse_code varchar(10), order_date date,
    delivery_date date, copies int, cost_per_copy numeric(10,2));
CREATE TABLE stg.store (
    store_code varchar(10), name text, channel text, city text, oblast text, opened date);
CREATE TABLE stg.shipment (
    ship_id int, ship_date date, store_code varchar(10), isbn char(13), qty int,
    wholesale_price numeric(10,2));
CREATE TABLE stg.goods_return (
    return_id int, ship_id int, return_date date, qty int, reason text);
CREATE TABLE stg.sale (
    receipt_no varchar(30), sale_date date, store_code varchar(10), isbn char(13),
    qty int, price numeric(10,2), discount_pct numeric(5,2));
CREATE TABLE stg.review (
    review_id varchar(20), isbn char(13), rating smallint, created date,
    store_code varchar(10), user_city text, helpful_votes int, text_len int);

-- ------------------------------------------------------------ ВИМІРИ
DROP TABLE IF EXISTS dw.fact_sales, dw.fact_shipment, dw.fact_return, dw.fact_print_run,
    dw.fact_review, dw.bridge_book_author, dw.dim_book, dw.dim_author, dw.dim_genre,
    dw.dim_category, dw.dim_publisher, dw.dim_store, dw.dim_channel, dw.dim_region,
    dw.dim_printhouse, dw.dim_date CASCADE;

CREATE TABLE dw.dim_date (
    date_key     int PRIMARY KEY,               -- РРРРММДД
    full_date    date NOT NULL UNIQUE,
    day_of_month smallint NOT NULL,
    month_num    smallint NOT NULL,
    month_name   varchar(12) NOT NULL,
    quarter      smallint NOT NULL,
    year_num     smallint NOT NULL,
    iso_week     smallint NOT NULL,
    day_of_week  smallint NOT NULL,             -- 1 = понеділок
    is_weekend   boolean NOT NULL,
    season       varchar(10) NOT NULL
);

CREATE TABLE dw.dim_category (
    category_key  serial PRIMARY KEY,
    category_name text NOT NULL UNIQUE
);
CREATE TABLE dw.dim_genre (
    genre_key    serial PRIMARY KEY,
    genre_name   text NOT NULL UNIQUE,
    category_key int NOT NULL REFERENCES dw.dim_category
);
CREATE TABLE dw.dim_publisher (
    publisher_key  serial PRIMARY KEY,
    publisher_code varchar(10) NOT NULL UNIQUE,
    publisher_name text NOT NULL,
    city           text
);
CREATE TABLE dw.dim_author (
    author_key  serial PRIMARY KEY,
    author_code varchar(10) NOT NULL UNIQUE,
    full_name   text NOT NULL,
    country     text
);
-- вимір «Видання» – повільно змінюваний вимір 2-го типу (історія цін)
CREATE TABLE dw.dim_book (
    book_key      serial PRIMARY KEY,
    isbn          char(13) NOT NULL,
    title         text NOT NULL,
    genre_key     int NOT NULL REFERENCES dw.dim_genre,
    publisher_key int NOT NULL REFERENCES dw.dim_publisher,
    pub_date      date,
    pages         int CHECK (pages > 0),
    format        varchar(20),
    cover_type    varchar(10),
    list_price    numeric(10,2) NOT NULL,
    valid_from    date NOT NULL,
    valid_to      date NOT NULL DEFAULT '9999-12-31',
    is_current    boolean NOT NULL DEFAULT true
);
CREATE UNIQUE INDEX ux_dim_book_current ON dw.dim_book(isbn) WHERE is_current;
CREATE INDEX ix_dim_book_isbn ON dw.dim_book(isbn, valid_from);

CREATE TABLE dw.bridge_book_author (
    isbn         char(13) NOT NULL,
    author_key   int NOT NULL REFERENCES dw.dim_author,
    author_order smallint NOT NULL DEFAULT 1,
    PRIMARY KEY (isbn, author_key)
);
CREATE TABLE dw.dim_region (
    region_key   serial PRIMARY KEY,
    oblast       text NOT NULL UNIQUE,
    macro_region text NOT NULL
);
CREATE TABLE dw.dim_channel (
    channel_key  serial PRIMARY KEY,
    channel_name text NOT NULL UNIQUE
);
CREATE TABLE dw.dim_store (
    store_key   serial PRIMARY KEY,
    store_code  varchar(10) NOT NULL UNIQUE,
    store_name  text NOT NULL,
    city        text,
    region_key  int NOT NULL REFERENCES dw.dim_region,
    channel_key int NOT NULL REFERENCES dw.dim_channel,
    opened      date
);
CREATE TABLE dw.dim_printhouse (
    printhouse_key  serial PRIMARY KEY,
    printhouse_code varchar(10) NOT NULL UNIQUE,
    printhouse_name text NOT NULL,
    city            text
);

-- ------------------------------------------------------------ ФАКТИ
CREATE TABLE dw.fact_sales (
    sales_id     bigserial PRIMARY KEY,
    receipt_no   varchar(30) NOT NULL,
    date_key     int NOT NULL REFERENCES dw.dim_date,
    book_key     int NOT NULL REFERENCES dw.dim_book,
    store_key    int NOT NULL REFERENCES dw.dim_store,
    quantity     int NOT NULL CHECK (quantity > 0),
    unit_price   numeric(10,2) NOT NULL,
    discount_pct numeric(5,2) NOT NULL DEFAULT 0,
    revenue      numeric(12,2) NOT NULL,
    UNIQUE (receipt_no, book_key)
);
CREATE TABLE dw.fact_shipment (
    shipment_id     int PRIMARY KEY,                -- ключ системи-джерела
    date_key        int NOT NULL REFERENCES dw.dim_date,
    book_key        int NOT NULL REFERENCES dw.dim_book,
    store_key       int NOT NULL REFERENCES dw.dim_store,
    qty_shipped     int NOT NULL CHECK (qty_shipped > 0),
    wholesale_price numeric(10,2) NOT NULL,
    amount          numeric(12,2) NOT NULL
);
CREATE TABLE dw.fact_return (
    return_id    int PRIMARY KEY,
    shipment_id  int NOT NULL REFERENCES dw.fact_shipment,
    date_key     int NOT NULL REFERENCES dw.dim_date,
    book_key     int NOT NULL REFERENCES dw.dim_book,
    store_key    int NOT NULL REFERENCES dw.dim_store,
    qty_returned int NOT NULL CHECK (qty_returned > 0),
    amount       numeric(12,2) NOT NULL,
    reason       text
);
CREATE TABLE dw.fact_print_run (
    run_code          varchar(12) PRIMARY KEY,
    order_date_key    int NOT NULL REFERENCES dw.dim_date,
    delivery_date_key int NOT NULL REFERENCES dw.dim_date,
    book_key          int NOT NULL REFERENCES dw.dim_book,
    printhouse_key    int NOT NULL REFERENCES dw.dim_printhouse,
    copies            int NOT NULL CHECK (copies > 0),
    cost_per_copy     numeric(10,2) NOT NULL,
    total_cost        numeric(14,2) NOT NULL
);
CREATE TABLE dw.fact_review (
    review_id     varchar(20) PRIMARY KEY,
    date_key      int NOT NULL REFERENCES dw.dim_date,
    book_key      int NOT NULL REFERENCES dw.dim_book,
    store_key     int REFERENCES dw.dim_store,
    rating        smallint NOT NULL CHECK (rating BETWEEN 1 AND 5),
    helpful_votes int NOT NULL DEFAULT 0,
    text_len      int
);

CREATE INDEX ix_sales_date  ON dw.fact_sales(date_key);
CREATE INDEX ix_sales_book  ON dw.fact_sales(book_key);
CREATE INDEX ix_sales_store ON dw.fact_sales(store_key);
CREATE INDEX ix_ship_book   ON dw.fact_shipment(book_key, date_key);
CREATE INDEX ix_ret_book    ON dw.fact_return(book_key, date_key);
CREATE INDEX ix_review_book ON dw.fact_review(book_key);
