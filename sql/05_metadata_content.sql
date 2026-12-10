-- =====================================================================
-- 05_metadata_content.sql – бізнес-метадані: опис таблиць і атрибутів
-- Описи зберігаються як COMMENT у системному каталозі PostgreSQL та
-- синхронізуються в репозиторій meta.md_tables / meta.md_columns
-- =====================================================================
COMMENT ON TABLE dw.dim_date        IS 'Календарний вимір (день – місяць – квартал – рік)';
COMMENT ON TABLE dw.dim_category    IS 'Вимір: категорія літератури (верхній рівень ієрархії жанрів)';
COMMENT ON TABLE dw.dim_genre       IS 'Вимір: жанр (підпорядкований категорії, «сніжинка»)';
COMMENT ON TABLE dw.dim_publisher   IS 'Вимір: видавництво';
COMMENT ON TABLE dw.dim_author      IS 'Вимір: автор';
COMMENT ON TABLE dw.dim_book        IS 'Вимір: видання (SCD-2 за роздрібною ціною)';
COMMENT ON TABLE dw.bridge_book_author IS 'Таблиця-міст «видання – автор» (зв''язок M:N)';
COMMENT ON TABLE dw.dim_region      IS 'Вимір: область і макрорегіон';
COMMENT ON TABLE dw.dim_channel     IS 'Вимір: канал збуту';
COMMENT ON TABLE dw.dim_store       IS 'Вимір: торговельна точка';
COMMENT ON TABLE dw.dim_printhouse  IS 'Вимір: друкарня';
COMMENT ON TABLE dw.fact_sales      IS 'Факт: рядок чека роздрібного продажу';
COMMENT ON TABLE dw.fact_shipment   IS 'Факт: відвантаження партії видання в торговельну точку';
COMMENT ON TABLE dw.fact_return     IS 'Факт: повернення примірників від торговельної точки';
COMMENT ON TABLE dw.fact_print_run  IS 'Факт: виготовлений тираж (замовлення в друкарні)';
COMMENT ON TABLE dw.fact_review     IS 'Факт: відгук читача з оцінкою';
COMMENT ON MATERIALIZED VIEW dw.mv_book_month IS 'Вітрина: продажі, відвантаження й повернення видання за місяць';
COMMENT ON TABLE dw.reprint_plan    IS 'Результат процедури планування додруку';

COMMENT ON COLUMN dw.dim_date.date_key     IS 'Сурогатний ключ дати у форматі РРРРММДД';
COMMENT ON COLUMN dw.dim_date.full_date    IS 'Календарна дата';
COMMENT ON COLUMN dw.dim_date.month_name   IS 'Назва місяця українською';
COMMENT ON COLUMN dw.dim_date.season       IS 'Пора року (для аналізу сезонності)';
COMMENT ON COLUMN dw.dim_book.book_key     IS 'Сурогатний ключ версії видання';
COMMENT ON COLUMN dw.dim_book.isbn         IS 'Міжнародний стандартний книжковий номер ISBN-13 (природний ключ)';
COMMENT ON COLUMN dw.dim_book.title        IS 'Назва видання';
COMMENT ON COLUMN dw.dim_book.genre_key    IS 'Посилання на жанр';
COMMENT ON COLUMN dw.dim_book.publisher_key IS 'Посилання на видавництво';
COMMENT ON COLUMN dw.dim_book.pages        IS 'Обсяг, сторінок';
COMMENT ON COLUMN dw.dim_book.format       IS 'Формат аркуша та частка (напр. 60x90/16)';
COMMENT ON COLUMN dw.dim_book.cover_type   IS 'Тип оправи: тверда / м''яка';
COMMENT ON COLUMN dw.dim_book.list_price   IS 'Рекомендована роздрібна ціна, грн';
COMMENT ON COLUMN dw.dim_book.valid_from   IS 'Початок дії версії (SCD-2)';
COMMENT ON COLUMN dw.dim_book.valid_to     IS 'Кінець дії версії, не включно (SCD-2)';
COMMENT ON COLUMN dw.dim_book.is_current   IS 'Ознака поточної версії';
COMMENT ON COLUMN dw.dim_store.store_code  IS 'Код точки в системі відділу збуту';
COMMENT ON COLUMN dw.dim_store.region_key  IS 'Посилання на область';
COMMENT ON COLUMN dw.dim_store.channel_key IS 'Посилання на канал збуту';
COMMENT ON COLUMN dw.fact_sales.receipt_no   IS 'Номер чека POS-терміналу';
COMMENT ON COLUMN dw.fact_sales.quantity     IS 'Кількість проданих примірників';
COMMENT ON COLUMN dw.fact_sales.unit_price   IS 'Роздрібна ціна за примірник, грн';
COMMENT ON COLUMN dw.fact_sales.discount_pct IS 'Знижка, %';
COMMENT ON COLUMN dw.fact_sales.revenue      IS 'Виручка рядка = кількість × ціна × (1 – знижка)';
COMMENT ON COLUMN dw.fact_shipment.qty_shipped     IS 'Відвантажено примірників';
COMMENT ON COLUMN dw.fact_shipment.wholesale_price IS 'Оптова ціна, грн';
COMMENT ON COLUMN dw.fact_shipment.amount          IS 'Сума відвантаження, грн';
COMMENT ON COLUMN dw.fact_return.qty_returned IS 'Повернуто примірників';
COMMENT ON COLUMN dw.fact_return.reason       IS 'Причина повернення';
COMMENT ON COLUMN dw.fact_print_run.copies        IS 'Тираж, примірників';
COMMENT ON COLUMN dw.fact_print_run.cost_per_copy IS 'Собівартість друку одного примірника, грн';
COMMENT ON COLUMN dw.fact_print_run.total_cost    IS 'Повна собівартість тиражу, грн';
COMMENT ON COLUMN dw.fact_review.rating        IS 'Оцінка читача від 1 до 5';
COMMENT ON COLUMN dw.fact_review.helpful_votes IS 'Кількість позначок «корисний відгук»';

-- Синхронізація каталогу PostgreSQL із репозиторієм метаданих
CREATE OR REPLACE PROCEDURE meta.sp_sync_catalog()
LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO meta.md_tables(table_name, table_type, description, grain, source_code, load_mode)
    SELECT n.nspname || '.' || c.relname,
           CASE WHEN n.nspname = 'stg' THEN 'staging'
                WHEN c.relname LIKE 'dim\_%' THEN 'dimension'
                WHEN c.relname LIKE 'fact\_%' THEN 'fact'
                WHEN c.relname LIKE 'bridge\_%' THEN 'bridge'
                WHEN n.nspname = 'meta' THEN 'metadata'
                ELSE 'mart' END,
           COALESCE(obj_description(c.oid, 'pg_class'), 'Проміжна таблиця джерела'),
           NULL, NULL, NULL
      FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
     WHERE n.nspname IN ('dw', 'stg') AND c.relkind IN ('r', 'm')
    ON CONFLICT (table_name) DO UPDATE SET description = EXCLUDED.description;

    INSERT INTO meta.md_columns(table_name, column_name, data_type, description)
    SELECT n.nspname || '.' || c.relname, a.attname, format_type(a.atttypid, a.atttypmod),
           col_description(c.oid, a.attnum)
      FROM pg_attribute a
      JOIN pg_class c ON c.oid = a.attrelid
      JOIN pg_namespace n ON n.oid = c.relnamespace
     WHERE n.nspname IN ('dw', 'stg') AND c.relkind IN ('r', 'm')
       AND a.attnum > 0 AND NOT a.attisdropped
    ON CONFLICT (table_name, column_name) DO UPDATE
       SET data_type = EXCLUDED.data_type, description = EXCLUDED.description;
END $$;

CALL meta.sp_sync_catalog();

-- Зерно, джерело та режим завантаження для основних таблиць
UPDATE meta.md_tables t SET grain = v.grain, source_code = v.src, load_mode = v.mode
  FROM (VALUES
   ('dw.fact_sales',     'рядок чека (чек × видання)',        'CSV',   'інкрементно, ON CONFLICT DO NOTHING'),
   ('dw.fact_shipment',  'партія відвантаження',               'ODBC',  'інкрементно за ключем джерела'),
   ('dw.fact_return',    'документ повернення',                'ODBC',  'інкрементно за ключем джерела'),
   ('dw.fact_print_run', 'замовлення тиражу в друкарні',       'XLSX',  'інкрементно за № замовлення'),
   ('dw.fact_review',    'один відгук',                        'NOSQL', 'інкрементно за _id документа'),
   ('dw.dim_book',       'версія видання (ISBN + період цін)', 'XML',   'SCD-2 (ціна), SCD-1 (опис)'),
   ('dw.dim_author',     'автор',                              'XML',   'UPSERT (SCD-1)'),
   ('dw.dim_publisher',  'видавництво',                        'XML',   'UPSERT (SCD-1)'),
   ('dw.dim_genre',      'жанр',                               'XML',   'UPSERT'),
   ('dw.dim_category',   'категорія',                          'XML',   'UPSERT'),
   ('dw.dim_store',      'торговельна точка',                  'JSON',  'UPSERT (SCD-1)'),
   ('dw.dim_region',     'область',                            'JSON',  'UPSERT'),
   ('dw.dim_channel',    'канал збуту',                        'JSON',  'UPSERT'),
   ('dw.dim_printhouse', 'друкарня',                           'XLSX',  'UPSERT'),
   ('dw.dim_date',       'календарний день',                   NULL,    'генерується процедурою'),
   ('dw.bridge_book_author','пара видання – автор',            'XML',   'вставка нових пар'),
   ('dw.mv_book_month',  'видання × місяць',                   NULL,    'REFRESH MATERIALIZED VIEW')
  ) AS v(tbl, grain, src, mode)
 WHERE t.table_name = v.tbl;

UPDATE meta.md_columns c SET source_field = v.src, transform_rule = v.rule
  FROM (VALUES
   ('dw.fact_sales', 'receipt_no',   'pos_sales.csv: receipt_no', 'дублікати чеків вилучаються'),
   ('dw.fact_sales', 'date_key',     'pos_sales.csv: date',       'формати ДД.ММ.РРРР і РРРР-ММ-ДД → дата → РРРРММДД'),
   ('dw.fact_sales', 'book_key',     'pos_sales.csv: isbn',       'нормалізація ISBN (вилучення дефісів, перевірка контрольної цифри), пошук версії SCD-2 на дату продажу'),
   ('dw.fact_sales', 'quantity',     'pos_sales.csv: qty',        'рядки з qty ≤ 0 відхиляються'),
   ('dw.fact_sales', 'unit_price',   'pos_sales.csv: price',      'порожня ціна заповнюється ціною каталогу на дату'),
   ('dw.fact_sales', 'revenue',      'обчислюване',               'qty × price × (1 – discount_pct/100)'),
   ('dw.fact_print_run', 'copies',   'print_runs.xlsx: «Тираж, прим.»', 'вилучення пробілів-розділювачів, приведення до int'),
   ('dw.fact_review', 'rating',      'MongoDB reviews.rating',    'перевірка діапазону 1..5'),
   ('dw.fact_shipment', 'amount',    'обчислюване',               'qty × wholesale_price'),
   ('dw.dim_book', 'list_price',     'catalog.xml: Product/Prices/Price', 'кожна нова ціна – нова версія (SCD-2)'),
   ('dw.dim_store', 'store_code',    'stores.json: store_code',   'приведення до верхнього регістру, усунення дублікатів')
  ) AS v(tbl, col, src, rule)
 WHERE c.table_name = v.tbl AND c.column_name = v.col;
