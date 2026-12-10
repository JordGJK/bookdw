-- =====================================================================
-- 03_etl_procedures.sql – збережені процедури завантаження сховища
-- (етап Load процесу ETL: staging -> виміри -> факти -> вітрини)
-- =====================================================================

-- Пошук версії видання (SCD-2), чинної на дату події
CREATE OR REPLACE FUNCTION dw.f_book_key(p_isbn char(13), p_date date)
RETURNS int LANGUAGE sql STABLE AS $$
    SELECT COALESCE(
        (SELECT book_key FROM dw.dim_book
          WHERE isbn = p_isbn AND p_date >= valid_from AND p_date < valid_to
          ORDER BY valid_from DESC LIMIT 1),
        (SELECT book_key FROM dw.dim_book            -- подія раніше за першу ціну
          WHERE isbn = p_isbn ORDER BY valid_from LIMIT 1));
$$;

-- 1. Заповнення календарного виміру
CREATE OR REPLACE PROCEDURE dw.sp_fill_dim_date(p_from date, p_to date)
LANGUAGE plpgsql AS $$
DECLARE
    months text[] := ARRAY['Січень','Лютий','Березень','Квітень','Травень','Червень',
                           'Липень','Серпень','Вересень','Жовтень','Листопад','Грудень'];
BEGIN
    INSERT INTO dw.dim_date
    SELECT to_char(d, 'YYYYMMDD')::int, d, extract(day FROM d), extract(month FROM d),
           months[extract(month FROM d)], extract(quarter FROM d), extract(year FROM d),
           extract(week FROM d), extract(isodow FROM d), extract(isodow FROM d) IN (6, 7),
           CASE WHEN extract(month FROM d) IN (12,1,2) THEN 'Зима'
                WHEN extract(month FROM d) IN (3,4,5)  THEN 'Весна'
                WHEN extract(month FROM d) IN (6,7,8)  THEN 'Літо' ELSE 'Осінь' END
    FROM generate_series(p_from, p_to, interval '1 day') AS g(d)
    ON CONFLICT (date_key) DO NOTHING;
END $$;

-- 2. Завантаження вимірів (із підтримкою SCD-2 для ціни видання)
CREATE OR REPLACE PROCEDURE dw.sp_load_dimensions(p_run_id int)
LANGUAGE plpgsql AS $$
DECLARE
    rec record;
    n int;
    t0 timestamp := clock_timestamp();
BEGIN
    INSERT INTO dw.dim_category(category_name)
    SELECT DISTINCT category FROM stg.catalog_book ON CONFLICT DO NOTHING;

    INSERT INTO dw.dim_genre(genre_name, category_key)
    SELECT DISTINCT b.genre, c.category_key
    FROM stg.catalog_book b JOIN dw.dim_category c ON c.category_name = b.category
    ON CONFLICT (genre_name) DO UPDATE SET category_key = EXCLUDED.category_key;

    INSERT INTO dw.dim_publisher(publisher_code, publisher_name, city)
    SELECT publisher_code, name, city FROM stg.catalog_publisher
    ON CONFLICT (publisher_code) DO UPDATE
       SET publisher_name = EXCLUDED.publisher_name, city = EXCLUDED.city;

    INSERT INTO dw.dim_author(author_code, full_name, country)
    SELECT author_code, full_name, country FROM stg.catalog_author
    ON CONFLICT (author_code) DO UPDATE
       SET full_name = EXCLUDED.full_name, country = EXCLUDED.country;

    -- SCD-1: описові атрибути оновлюються в усіх версіях
    UPDATE dw.dim_book d
       SET title = s.title, pages = s.pages, format = s.format, cover_type = s.cover_type,
           pub_date = s.pub_date, genre_key = g.genre_key, publisher_key = p.publisher_key
      FROM stg.catalog_book s
      JOIN dw.dim_genre g ON g.genre_name = s.genre
      JOIN dw.dim_publisher p ON p.publisher_code = s.publisher_code
     WHERE d.isbn = s.isbn;

    -- SCD-2: кожна нова ціна закриває попередню версію і створює нову
    FOR rec IN
        SELECT s.isbn, pr.price, pr.valid_from
          FROM stg.catalog_price pr JOIN stg.catalog_book s USING (isbn)
         WHERE NOT EXISTS (SELECT 1 FROM dw.dim_book d
                            WHERE d.isbn = pr.isbn AND d.valid_from = pr.valid_from)
         ORDER BY s.isbn, pr.valid_from
    LOOP
        UPDATE dw.dim_book SET valid_to = rec.valid_from, is_current = false
         WHERE isbn = rec.isbn AND is_current AND valid_from < rec.valid_from;
        INSERT INTO dw.dim_book(isbn, title, genre_key, publisher_key, pub_date, pages,
                                format, cover_type, list_price, valid_from, valid_to, is_current)
        SELECT s.isbn, s.title, g.genre_key, p.publisher_key, s.pub_date, s.pages, s.format,
               s.cover_type, rec.price, rec.valid_from,
               COALESCE((SELECT min(valid_from) FROM dw.dim_book
                          WHERE isbn = rec.isbn AND valid_from > rec.valid_from), '9999-12-31'),
               NOT EXISTS (SELECT 1 FROM dw.dim_book
                            WHERE isbn = rec.isbn AND valid_from > rec.valid_from)
          FROM stg.catalog_book s
          JOIN dw.dim_genre g ON g.genre_name = s.genre
          JOIN dw.dim_publisher p ON p.publisher_code = s.publisher_code
         WHERE s.isbn = rec.isbn;
    END LOOP;

    INSERT INTO dw.bridge_book_author(isbn, author_key, author_order)
    SELECT ba.isbn, a.author_key, ba.author_order
      FROM stg.book_author ba JOIN dw.dim_author a USING (author_code)
    ON CONFLICT DO NOTHING;

    INSERT INTO dw.dim_region(oblast, macro_region)
    SELECT DISTINCT oblast,
           CASE WHEN oblast IN ('Львівська','Тернопільська','Івано-Франківська','Волинська',
                                'Рівненська','Закарпатська','Чернівецька','Хмельницька') THEN 'Захід'
                WHEN oblast IN ('Київська','м. Київ','Житомирська','Чернігівська','Сумська') THEN 'Північ'
                WHEN oblast IN ('Одеська','Миколаївська','Херсонська') THEN 'Південь'
                WHEN oblast IN ('Харківська','Дніпропетровська','Запорізька','Донецька','Луганська') THEN 'Схід'
                ELSE 'Центр' END
      FROM stg.store
    ON CONFLICT (oblast) DO NOTHING;

    INSERT INTO dw.dim_channel(channel_name)
    SELECT DISTINCT channel FROM stg.store ON CONFLICT DO NOTHING;

    INSERT INTO dw.dim_store(store_code, store_name, city, region_key, channel_key, opened)
    SELECT s.store_code, s.name, s.city, r.region_key, c.channel_key, s.opened
      FROM stg.store s
      JOIN dw.dim_region r ON r.oblast = s.oblast
      JOIN dw.dim_channel c ON c.channel_name = s.channel
    ON CONFLICT (store_code) DO UPDATE
       SET store_name = EXCLUDED.store_name, city = EXCLUDED.city,
           region_key = EXCLUDED.region_key, channel_key = EXCLUDED.channel_key;

    INSERT INTO dw.dim_printhouse(printhouse_code, printhouse_name, city)
    SELECT printhouse_code, name, city FROM stg.printhouse
    ON CONFLICT (printhouse_code) DO UPDATE SET printhouse_name = EXCLUDED.printhouse_name;

    SELECT count(*) INTO n FROM dw.dim_book;
    INSERT INTO meta.etl_log(run_id, step, rows_loaded, duration_ms, status, message)
    VALUES (p_run_id, 'LOAD dimensions', n,
            extract(milliseconds FROM clock_timestamp() - t0)::int, 'OK',
            'Виміри оновлено; версій видань у dim_book: ' || n);
END $$;

-- 3. Завантаження таблиць фактів (інкрементно, ідемпотентно)
CREATE OR REPLACE PROCEDURE dw.sp_load_facts(p_run_id int)
LANGUAGE plpgsql AS $$
DECLARE
    n_ins int; n_rej int; t0 timestamp;
BEGIN
    ------------------------------------------------------------ тиражі
    t0 := clock_timestamp();
    INSERT INTO meta.etl_reject(run_id, source_code, record_key, reason, raw_record)
    SELECT p_run_id, 'XLSX', s.run_code, 'Невідомий ISBN або друкарня', row_to_json(s)::text
      FROM stg.print_run s
     WHERE NOT EXISTS (SELECT 1 FROM dw.dim_book b WHERE b.isbn = s.isbn)
        OR NOT EXISTS (SELECT 1 FROM dw.dim_printhouse p WHERE p.printhouse_code = s.printhouse_code);
    GET DIAGNOSTICS n_rej = ROW_COUNT;
    INSERT INTO dw.fact_print_run
    SELECT s.run_code, to_char(s.order_date,'YYYYMMDD')::int,
           to_char(s.delivery_date,'YYYYMMDD')::int, dw.f_book_key(s.isbn, s.delivery_date),
           p.printhouse_key, s.copies, s.cost_per_copy, s.copies * s.cost_per_copy
      FROM stg.print_run s
      JOIN dw.dim_printhouse p ON p.printhouse_code = s.printhouse_code
     WHERE EXISTS (SELECT 1 FROM dw.dim_book b WHERE b.isbn = s.isbn)
    ON CONFLICT (run_code) DO NOTHING;
    GET DIAGNOSTICS n_ins = ROW_COUNT;
    INSERT INTO meta.etl_log(run_id, step, source_code, rows_loaded, rows_rejected, duration_ms, status)
    VALUES (p_run_id, 'LOAD fact_print_run', 'XLSX', n_ins, n_rej,
            extract(milliseconds FROM clock_timestamp() - t0)::int, 'OK');

    ------------------------------------------------------------ відвантаження
    t0 := clock_timestamp();
    INSERT INTO meta.etl_reject(run_id, source_code, record_key, reason, raw_record)
    SELECT p_run_id, 'ODBC', s.ship_id::text, 'Невідома точка продажу або ISBN', row_to_json(s)::text
      FROM stg.shipment s
     WHERE NOT EXISTS (SELECT 1 FROM dw.dim_store t WHERE t.store_code = s.store_code)
        OR NOT EXISTS (SELECT 1 FROM dw.dim_book b WHERE b.isbn = s.isbn);
    GET DIAGNOSTICS n_rej = ROW_COUNT;
    INSERT INTO dw.fact_shipment
    SELECT s.ship_id, to_char(s.ship_date,'YYYYMMDD')::int, dw.f_book_key(s.isbn, s.ship_date),
           t.store_key, s.qty, s.wholesale_price, s.qty * s.wholesale_price
      FROM stg.shipment s
      JOIN dw.dim_store t ON t.store_code = s.store_code
     WHERE EXISTS (SELECT 1 FROM dw.dim_book b WHERE b.isbn = s.isbn)
    ON CONFLICT (shipment_id) DO NOTHING;
    GET DIAGNOSTICS n_ins = ROW_COUNT;
    INSERT INTO meta.etl_log(run_id, step, source_code, rows_loaded, rows_rejected, duration_ms, status)
    VALUES (p_run_id, 'LOAD fact_shipment', 'ODBC', n_ins, n_rej,
            extract(milliseconds FROM clock_timestamp() - t0)::int, 'OK');

    ------------------------------------------------------------ повернення
    t0 := clock_timestamp();
    INSERT INTO meta.etl_reject(run_id, source_code, record_key, reason, raw_record)
    SELECT p_run_id, 'ODBC', r.return_id::text, 'Повернення без відвантаження', row_to_json(r)::text
      FROM stg.goods_return r
     WHERE NOT EXISTS (SELECT 1 FROM dw.fact_shipment f WHERE f.shipment_id = r.ship_id);
    GET DIAGNOSTICS n_rej = ROW_COUNT;
    INSERT INTO dw.fact_return
    SELECT r.return_id, f.shipment_id, to_char(r.return_date,'YYYYMMDD')::int, f.book_key,
           f.store_key, r.qty, r.qty * f.wholesale_price, r.reason
      FROM stg.goods_return r JOIN dw.fact_shipment f ON f.shipment_id = r.ship_id
    ON CONFLICT (return_id) DO NOTHING;
    GET DIAGNOSTICS n_ins = ROW_COUNT;
    INSERT INTO meta.etl_log(run_id, step, source_code, rows_loaded, rows_rejected, duration_ms, status)
    VALUES (p_run_id, 'LOAD fact_return', 'ODBC', n_ins, n_rej,
            extract(milliseconds FROM clock_timestamp() - t0)::int, 'OK');

    ------------------------------------------------------------ продажі
    t0 := clock_timestamp();
    INSERT INTO meta.etl_reject(run_id, source_code, record_key, reason, raw_record)
    SELECT p_run_id, 'CSV', s.receipt_no,
           CASE WHEN t.store_key IS NULL THEN 'Невідомий код точки продажу'
                ELSE 'ISBN відсутній у каталозі' END, row_to_json(s)::text
      FROM stg.sale s LEFT JOIN dw.dim_store t ON t.store_code = s.store_code
     WHERE t.store_key IS NULL
        OR NOT EXISTS (SELECT 1 FROM dw.dim_book b WHERE b.isbn = s.isbn);
    GET DIAGNOSTICS n_rej = ROW_COUNT;
    INSERT INTO dw.fact_sales(receipt_no, date_key, book_key, store_key, quantity,
                              unit_price, discount_pct, revenue)
    SELECT s.receipt_no, to_char(s.sale_date,'YYYYMMDD')::int, k.book_key, t.store_key,
           s.qty, s.price, s.discount_pct,
           round(s.qty * s.price * (1 - s.discount_pct / 100), 2)
      FROM stg.sale s
      JOIN dw.dim_store t ON t.store_code = s.store_code
      CROSS JOIN LATERAL (SELECT dw.f_book_key(s.isbn, s.sale_date) AS book_key) k
     WHERE k.book_key IS NOT NULL
    ON CONFLICT (receipt_no, book_key) DO NOTHING;
    GET DIAGNOSTICS n_ins = ROW_COUNT;
    INSERT INTO meta.etl_log(run_id, step, source_code, rows_loaded, rows_rejected, duration_ms, status)
    VALUES (p_run_id, 'LOAD fact_sales', 'CSV', n_ins, n_rej,
            extract(milliseconds FROM clock_timestamp() - t0)::int, 'OK');

    ------------------------------------------------------------ відгуки
    t0 := clock_timestamp();
    INSERT INTO dw.fact_review
    SELECT r.review_id, to_char(r.created,'YYYYMMDD')::int, dw.f_book_key(r.isbn, r.created),
           t.store_key, r.rating, r.helpful_votes, r.text_len
      FROM stg.review r LEFT JOIN dw.dim_store t ON t.store_code = r.store_code
     WHERE EXISTS (SELECT 1 FROM dw.dim_book b WHERE b.isbn = r.isbn)
    ON CONFLICT (review_id) DO NOTHING;
    GET DIAGNOSTICS n_ins = ROW_COUNT;
    INSERT INTO meta.etl_log(run_id, step, source_code, rows_loaded, duration_ms, status)
    VALUES (p_run_id, 'LOAD fact_review', 'NOSQL', n_ins,
            extract(milliseconds FROM clock_timestamp() - t0)::int, 'OK');
END $$;

-- 4. Агрегована вітрина «видання × місяць»
DROP MATERIALIZED VIEW IF EXISTS dw.mv_book_month CASCADE;
CREATE MATERIALIZED VIEW dw.mv_book_month AS
WITH s AS (
    SELECT b.isbn, d.year_num, d.month_num, sum(f.quantity) qty, sum(f.revenue) revenue
      FROM dw.fact_sales f JOIN dw.dim_book b USING (book_key) JOIN dw.dim_date d USING (date_key)
     GROUP BY 1,2,3),
sh AS (
    SELECT b.isbn, d.year_num, d.month_num, sum(f.qty_shipped) qty
      FROM dw.fact_shipment f JOIN dw.dim_book b USING (book_key) JOIN dw.dim_date d USING (date_key)
     GROUP BY 1,2,3),
rt AS (
    SELECT b.isbn, d.year_num, d.month_num, sum(f.qty_returned) qty
      FROM dw.fact_return f JOIN dw.dim_book b USING (book_key) JOIN dw.dim_date d USING (date_key)
     GROUP BY 1,2,3)
SELECT COALESCE(s.isbn, sh.isbn, rt.isbn) AS isbn,
       COALESCE(s.year_num, sh.year_num, rt.year_num) AS year_num,
       COALESCE(s.month_num, sh.month_num, rt.month_num) AS month_num,
       COALESCE(s.qty, 0) AS sold_qty, COALESCE(s.revenue, 0) AS revenue,
       COALESCE(sh.qty, 0) AS shipped_qty, COALESCE(rt.qty, 0) AS returned_qty
  FROM s FULL JOIN sh USING (isbn, year_num, month_num)
         FULL JOIN rt USING (isbn, year_num, month_num)
WITH NO DATA;
CREATE UNIQUE INDEX ux_mv_book_month ON dw.mv_book_month(isbn, year_num, month_num);

CREATE OR REPLACE PROCEDURE dw.sp_refresh_marts()
LANGUAGE plpgsql AS $$
BEGIN
    REFRESH MATERIALIZED VIEW dw.mv_book_month;
END $$;

-- 5. Оновлення технічних метаданих (кількість рядків, час завантаження)
CREATE OR REPLACE PROCEDURE meta.sp_refresh_table_stats()
LANGUAGE plpgsql AS $$
DECLARE
    r record; n bigint;
BEGIN
    FOR r IN SELECT table_name FROM meta.md_tables LOOP
        EXECUTE format('SELECT count(*) FROM %s', r.table_name) INTO n;
        UPDATE meta.md_tables SET row_count = n, last_loaded = now()
         WHERE table_name = r.table_name;
    END LOOP;
END $$;

-- 6. Повний цикл завантаження після наповнення staging
CREATE OR REPLACE PROCEDURE dw.sp_run_load(p_run_id int)
LANGUAGE plpgsql AS $$
DECLARE
    d_min date; d_max date;
BEGIN
    SELECT least(min(order_date), '2023-01-01'), greatest(max(delivery_date), '2025-12-31')
      INTO d_min, d_max FROM stg.print_run;
    CALL dw.sp_fill_dim_date(COALESCE(d_min, '2023-01-01'), COALESCE(d_max, '2025-12-31'));
    CALL dw.sp_load_dimensions(p_run_id);
    CALL dw.sp_load_facts(p_run_id);
    CALL dw.sp_refresh_marts();
    CALL meta.sp_refresh_table_stats();
    UPDATE meta.etl_run SET finished_at = clock_timestamp(), status = 'OK' WHERE run_id = p_run_id;
END $$;
