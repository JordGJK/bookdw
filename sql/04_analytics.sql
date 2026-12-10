-- =====================================================================
-- 04_analytics.sql – аналітичні функції та процедури сховища
-- =====================================================================

-- А1. Динаміка продажів за місяцями та категоріями з порівнянням рік до року
CREATE OR REPLACE FUNCTION dw.f_sales_dynamics(p_year int)
RETURNS TABLE (month_num smallint, month_name varchar, category text, qty bigint,
               revenue numeric, revenue_prev_year numeric, yoy_pct numeric, share_pct numeric)
LANGUAGE sql STABLE AS $$
    WITH m AS (
        SELECT d.year_num, d.month_num, d.month_name, c.category_name,
               sum(f.quantity) AS qty, sum(f.revenue) AS revenue
          FROM dw.fact_sales f
          JOIN dw.dim_date d     ON d.date_key = f.date_key
          JOIN dw.dim_book b     ON b.book_key = f.book_key
          JOIN dw.dim_genre g    ON g.genre_key = b.genre_key
          JOIN dw.dim_category c ON c.category_key = g.category_key
         WHERE d.year_num IN (p_year, p_year - 1)
         GROUP BY d.year_num, d.month_num, d.month_name, c.category_name)
    SELECT cur.month_num, cur.month_name, cur.category_name, cur.qty, cur.revenue,
           prev.revenue,
           round(100 * (cur.revenue / NULLIF(prev.revenue, 0) - 1), 1),
           round(100 * cur.revenue / sum(cur.revenue) OVER (PARTITION BY cur.month_num), 1)
      FROM m cur
      LEFT JOIN m prev ON prev.year_num = cur.year_num - 1
                      AND prev.month_num = cur.month_num
                      AND prev.category_name = cur.category_name
     WHERE cur.year_num = p_year
     ORDER BY cur.month_num, cur.revenue DESC;
$$;

-- А2. Рейтинг бестселерів за період (за макрорегіоном або по всій країні)
CREATE OR REPLACE FUNCTION dw.f_top_books(p_from date, p_to date,
                                          p_region text DEFAULT NULL, p_limit int DEFAULT 10)
RETURNS TABLE (place bigint, isbn char(13), title text, authors text, publisher text,
               genre text, qty bigint, revenue numeric)
LANGUAGE sql STABLE AS $$
    WITH s AS (
        SELECT b.isbn, sum(f.quantity) AS qty, sum(f.revenue) AS revenue
          FROM dw.fact_sales f
          JOIN dw.dim_date d   ON d.date_key = f.date_key
          JOIN dw.dim_book b   ON b.book_key = f.book_key
          JOIN dw.dim_store st ON st.store_key = f.store_key
          JOIN dw.dim_region r ON r.region_key = st.region_key
         WHERE d.full_date BETWEEN p_from AND p_to
           AND (p_region IS NULL OR r.macro_region = p_region)
         GROUP BY b.isbn)
    SELECT dense_rank() OVER (ORDER BY s.qty DESC), s.isbn, b.title,
           (SELECT string_agg(a.full_name, ', ' ORDER BY ba.author_order)
              FROM dw.bridge_book_author ba JOIN dw.dim_author a USING (author_key)
             WHERE ba.isbn = s.isbn),
           p.publisher_name, g.genre_name, s.qty, s.revenue
      FROM s
      JOIN dw.dim_book b      ON b.isbn = s.isbn AND b.is_current
      JOIN dw.dim_publisher p ON p.publisher_key = b.publisher_key
      JOIN dw.dim_genre g     ON g.genre_key = b.genre_key
     ORDER BY s.qty DESC
     LIMIT p_limit;
$$;

-- А3. Каскад запитів «Реалізація тиражу» (sell-through) з рекомендаціями
--     Запит 1: надруковано примірників; Запит 2: відвантажено та повернуто;
--     Запит 3: продано кінцевим покупцям; Запит 4: середньомісячні продажі
--     за 3 останні місяці; Запит 5: показники та рекомендація.
CREATE OR REPLACE VIEW dw.v_st1_printed AS
    SELECT b.isbn, sum(f.copies) AS printed, count(*) AS runs, max(dd.full_date) AS last_run
      FROM dw.fact_print_run f JOIN dw.dim_book b USING (book_key)
      JOIN dw.dim_date dd ON dd.date_key = f.delivery_date_key
     GROUP BY b.isbn;

CREATE OR REPLACE VIEW dw.v_st2_logistics AS
    SELECT b.isbn,
           COALESCE(sum(sh.qty_shipped), 0) AS shipped,
           COALESCE((SELECT sum(r.qty_returned) FROM dw.fact_return r
                       JOIN dw.dim_book b2 USING (book_key) WHERE b2.isbn = b.isbn), 0) AS returned
      FROM dw.dim_book b LEFT JOIN dw.fact_shipment sh USING (book_key)
     GROUP BY b.isbn;

CREATE OR REPLACE VIEW dw.v_st3_sold AS
    SELECT b.isbn, sum(f.quantity) AS sold, sum(f.revenue) AS revenue
      FROM dw.fact_sales f JOIN dw.dim_book b USING (book_key)
     GROUP BY b.isbn;

CREATE OR REPLACE FUNCTION dw.f_sell_through(p_as_of date DEFAULT '2025-12-31')
RETURNS TABLE (isbn char(13), title text, publisher text, pub_date date, printed bigint,
               shipped bigint, returned bigint, sold bigint, publisher_stock bigint,
               retail_stock bigint, sell_through_pct numeric, avg_month_sales numeric,
               months_of_stock numeric, recommendation text)
LANGUAGE sql STABLE AS $$
    WITH q4 AS (        -- середньомісячні продажі за останні 3 місяці
        SELECT m.isbn, round(sum(m.sold_qty) / 3.0, 1) AS avg_m
          FROM dw.mv_book_month m
         WHERE make_date(m.year_num, m.month_num, 1)
               BETWEEN (date_trunc('month', p_as_of) - interval '2 month')::date AND p_as_of
         GROUP BY m.isbn),
    q5 AS (
        SELECT b.isbn, b.title, p.publisher_name, b.pub_date,
               p1.printed, l.shipped, l.returned, COALESCE(s.sold, 0) AS sold,
               p1.printed - l.shipped + l.returned            AS pub_stock,
               l.shipped - l.returned - COALESCE(s.sold, 0)   AS ret_stock,
               COALESCE(q4.avg_m, 0) AS avg_m
          FROM dw.dim_book b
          JOIN dw.dim_publisher p ON p.publisher_key = b.publisher_key
          JOIN dw.v_st1_printed p1 ON p1.isbn = b.isbn
          JOIN dw.v_st2_logistics l ON l.isbn = b.isbn
          LEFT JOIN dw.v_st3_sold s ON s.isbn = b.isbn
          LEFT JOIN q4 ON q4.isbn = b.isbn
         WHERE b.is_current)
    SELECT isbn, title, publisher_name, pub_date, printed, shipped, returned, sold,
           pub_stock, ret_stock,
           round(100.0 * sold / NULLIF(printed, 0), 1),
           avg_m,
           round((pub_stock + ret_stock) / NULLIF(avg_m, 0), 1),
           CASE
             WHEN avg_m > 0 AND (pub_stock + ret_stock) / avg_m < 3     THEN 'Додрук'
             WHEN avg_m = 0 OR (pub_stock + ret_stock) / avg_m > 24     THEN 'Уцінка / розпродаж'
             WHEN 100.0 * sold / NULLIF(printed, 0) < 40
                  AND p_as_of - pub_date > 365                          THEN 'Посилити просування'
             ELSE 'Норма' END
      FROM q5
     ORDER BY 11;
$$;

-- А4. Аналіз повернень за каналами збуту та макрорегіонами (з ROLLUP)
CREATE OR REPLACE FUNCTION dw.f_returns_analysis(p_year int)
RETURNS TABLE (channel text, macro_region text, shipped bigint, returned bigint,
               return_rate_pct numeric, returned_amount numeric)
LANGUAGE sql STABLE AS $$
    WITH sh AS (
        SELECT c.channel_name, r.macro_region, sum(f.qty_shipped) AS shipped
          FROM dw.fact_shipment f
          JOIN dw.dim_date d    ON d.date_key = f.date_key
          JOIN dw.dim_store s   ON s.store_key = f.store_key
          JOIN dw.dim_channel c ON c.channel_key = s.channel_key
          JOIN dw.dim_region r  ON r.region_key = s.region_key
         WHERE d.year_num = p_year
         GROUP BY ROLLUP (c.channel_name, r.macro_region)),
    rt AS (
        SELECT c.channel_name, r.macro_region, sum(f.qty_returned) AS returned,
               sum(f.amount) AS amount
          FROM dw.fact_return f
          JOIN dw.dim_date d    ON d.date_key = f.date_key
          JOIN dw.dim_store s   ON s.store_key = f.store_key
          JOIN dw.dim_channel c ON c.channel_key = s.channel_key
          JOIN dw.dim_region r  ON r.region_key = s.region_key
         WHERE d.year_num = p_year
         GROUP BY ROLLUP (c.channel_name, r.macro_region))
    SELECT COALESCE(sh.channel_name, 'УСІ КАНАЛИ'), COALESCE(sh.macro_region, 'Разом'),
           sh.shipped, COALESCE(rt.returned, 0),
           round(100.0 * COALESCE(rt.returned, 0) / NULLIF(sh.shipped, 0), 2),
           COALESCE(rt.amount, 0)
      FROM sh LEFT JOIN rt
        ON rt.channel_name IS NOT DISTINCT FROM sh.channel_name
       AND rt.macro_region IS NOT DISTINCT FROM sh.macro_region
     ORDER BY sh.channel_name NULLS LAST, sh.macro_region NULLS LAST;
$$;

-- А5. Рентабельність видань для видавця
--     дохід = оптова виручка (відвантаження – повернення);
--     витрати = собівартість друку всього тиражу
CREATE OR REPLACE FUNCTION dw.f_book_profitability(p_publisher text DEFAULT NULL)
RETURNS TABLE (isbn char(13), title text, publisher text, printed bigint,
               print_cost numeric, net_wholesale numeric, retail_revenue numeric,
               gross_margin numeric, margin_pct numeric, roi_pct numeric)
LANGUAGE sql STABLE AS $$
    WITH pc AS (SELECT b.isbn, sum(f.copies) AS printed, sum(f.total_cost) AS cost
                  FROM dw.fact_print_run f JOIN dw.dim_book b USING (book_key) GROUP BY b.isbn),
         ws AS (SELECT b.isbn, sum(f.amount) AS amt
                  FROM dw.fact_shipment f JOIN dw.dim_book b USING (book_key) GROUP BY b.isbn),
         wr AS (SELECT b.isbn, sum(f.amount) AS amt
                  FROM dw.fact_return f JOIN dw.dim_book b USING (book_key) GROUP BY b.isbn)
    SELECT b.isbn, b.title, p.publisher_name, pc.printed, pc.cost,
           COALESCE(ws.amt, 0) - COALESCE(wr.amt, 0),
           COALESCE(s.revenue, 0),
           COALESCE(ws.amt, 0) - COALESCE(wr.amt, 0) - pc.cost,
           round(100 * (COALESCE(ws.amt, 0) - COALESCE(wr.amt, 0) - pc.cost)
                 / NULLIF(COALESCE(ws.amt, 0) - COALESCE(wr.amt, 0), 0), 1),
           round(100 * (COALESCE(ws.amt, 0) - COALESCE(wr.amt, 0) - pc.cost) / pc.cost, 1)
      FROM dw.dim_book b
      JOIN dw.dim_publisher p ON p.publisher_key = b.publisher_key
      JOIN pc ON pc.isbn = b.isbn
      LEFT JOIN ws ON ws.isbn = b.isbn
      LEFT JOIN wr ON wr.isbn = b.isbn
      LEFT JOIN dw.v_st3_sold s ON s.isbn = b.isbn
     WHERE b.is_current AND (p_publisher IS NULL OR p.publisher_code = p_publisher)
     ORDER BY 8 DESC;
$$;

-- А6. ABC/XYZ-аналіз асортименту
--     ABC – за часткою у виручці (A: до 80 %, B: 80–95 %, C: решта);
--     XYZ – за коефіцієнтом варіації місячних продажів (X ≤ 0.25, Y ≤ 0.5, Z > 0.5)
CREATE OR REPLACE FUNCTION dw.f_abc_xyz(p_from date, p_to date)
RETURNS TABLE (isbn char(13), title text, revenue numeric, share_pct numeric,
               cum_share_pct numeric, abc char(1), cv numeric, xyz char(1), abc_xyz char(2))
LANGUAGE sql STABLE AS $$
    WITH m AS (
        SELECT mb.isbn, make_date(mb.year_num, mb.month_num, 1) AS mon, mb.sold_qty, mb.revenue
          FROM dw.mv_book_month mb
         WHERE make_date(mb.year_num, mb.month_num, 1) BETWEEN date_trunc('month', p_from) AND p_to),
    agg AS (
        SELECT isbn, sum(revenue) AS revenue,
               stddev_pop(sold_qty) / NULLIF(avg(sold_qty), 0) AS cv
          FROM m GROUP BY isbn),
    r AS (
        SELECT agg.*, 100 * revenue / sum(revenue) OVER () AS share,
               100 * sum(revenue) OVER (ORDER BY revenue DESC ROWS UNBOUNDED PRECEDING)
                   / sum(revenue) OVER () AS cum
          FROM agg)
    SELECT r.isbn, b.title, r.revenue, round(r.share, 2), round(r.cum, 2),
           CASE WHEN r.cum - r.share < 80 THEN 'A' WHEN r.cum - r.share < 95 THEN 'B' ELSE 'C' END,
           round(r.cv, 3),
           CASE WHEN r.cv <= 0.25 THEN 'X' WHEN r.cv <= 0.5 THEN 'Y' ELSE 'Z' END,
           (CASE WHEN r.cum - r.share < 80 THEN 'A' WHEN r.cum - r.share < 95 THEN 'B' ELSE 'C' END
            || CASE WHEN r.cv <= 0.25 THEN 'X' WHEN r.cv <= 0.5 THEN 'Y' ELSE 'Z' END)::char(2)
      FROM r JOIN dw.dim_book b ON b.isbn = r.isbn AND b.is_current
     ORDER BY r.revenue DESC;
$$;

-- А7. Частки видавництв за макрорегіонами (OLAP-куб: GROUPING SETS)
CREATE OR REPLACE FUNCTION dw.f_publisher_region_cube(p_year int)
RETURNS TABLE (publisher text, macro_region text, qty bigint, revenue numeric,
               share_in_region_pct numeric)
LANGUAGE sql STABLE AS $$
    WITH c AS (
        SELECT p.publisher_name, r.macro_region, sum(f.quantity) qty, sum(f.revenue) revenue,
               GROUPING(p.publisher_name) gp, GROUPING(r.macro_region) gr
          FROM dw.fact_sales f
          JOIN dw.dim_date d      ON d.date_key = f.date_key
          JOIN dw.dim_book b      ON b.book_key = f.book_key
          JOIN dw.dim_publisher p ON p.publisher_key = b.publisher_key
          JOIN dw.dim_store s     ON s.store_key = f.store_key
          JOIN dw.dim_region r    ON r.region_key = s.region_key
         WHERE d.year_num = p_year
         GROUP BY CUBE (p.publisher_name, r.macro_region))
    SELECT COALESCE(c.publisher_name, 'УСІ ВИДАВНИЦТВА'), COALESCE(c.macro_region, 'Україна'),
           c.qty, c.revenue,
           round(100 * c.revenue / (SELECT c2.revenue FROM c c2
                                     WHERE c2.gp = 1 AND c2.macro_region IS NOT DISTINCT FROM c.macro_region
                                       AND c2.gr = c.gr), 1)
      FROM c
     ORDER BY c.gp, c.publisher_name, c.gr, c.macro_region;
$$;

-- А8. Зв'язок оцінок читачів і продажів за жанрами (коефіцієнт кореляції Пірсона)
CREATE OR REPLACE FUNCTION dw.f_rating_vs_sales()
RETURNS TABLE (genre text, books bigint, reviews bigint, avg_rating numeric,
               avg_sold numeric, corr_rating_sales numeric)
LANGUAGE sql STABLE AS $$
    WITH per_book AS (
        SELECT b.isbn, g.genre_name,
               (SELECT count(*) FROM dw.fact_review r JOIN dw.dim_book b2 USING (book_key)
                 WHERE b2.isbn = b.isbn) AS n_rev,
               (SELECT avg(r.rating) FROM dw.fact_review r JOIN dw.dim_book b2 USING (book_key)
                 WHERE b2.isbn = b.isbn) AS rating,
               COALESCE(s.sold, 0) AS sold
          FROM dw.dim_book b JOIN dw.dim_genre g USING (genre_key)
          LEFT JOIN dw.v_st3_sold s ON s.isbn = b.isbn
         WHERE b.is_current)
    SELECT COALESCE(genre_name, 'УСІ ЖАНРИ'), count(*), sum(n_rev), round(avg(rating), 2),
           round(avg(sold), 0), round(corr(rating, sold)::numeric, 3)
      FROM per_book WHERE n_rev >= 5
     GROUP BY ROLLUP (genre_name)
     ORDER BY genre_name NULLS LAST;
$$;

-- А9. Збережена процедура формування плану додруку
--     прогноз = ковзне середнє продажів за 3 міс. × сезонний індекс × горизонт
DROP TABLE IF EXISTS dw.reprint_plan;
CREATE TABLE dw.reprint_plan (
    plan_date        date,
    isbn             char(13),
    title            text,
    available_stock  bigint,
    forecast_demand  numeric,
    reprint_copies   int,
    priority         smallint,
    created_at       timestamp DEFAULT now(),
    PRIMARY KEY (plan_date, isbn)
);

CREATE OR REPLACE PROCEDURE dw.sp_build_reprint_plan(p_as_of date, p_horizon int DEFAULT 6,
                                                     p_safety numeric DEFAULT 0.15)
LANGUAGE plpgsql AS $$
DECLARE
    v_season numeric;
BEGIN
    -- сезонний індекс майбутнього періоду (за історією всіх продажів)
    SELECT avg(idx) INTO v_season FROM (
        SELECT d.month_num, sum(f.quantity) / avg(sum(f.quantity)) OVER () AS idx
          FROM dw.fact_sales f JOIN dw.dim_date d USING (date_key)
         GROUP BY d.month_num) s
     WHERE s.month_num IN (SELECT extract(month FROM g)::int
                             FROM generate_series(p_as_of + 1, p_as_of + p_horizon * 30,
                                                  interval '1 month') g);
    DELETE FROM dw.reprint_plan WHERE plan_date = p_as_of;
    INSERT INTO dw.reprint_plan(plan_date, isbn, title, available_stock, forecast_demand,
                                reprint_copies, priority)
    SELECT p_as_of, st.isbn, st.title, st.publisher_stock + st.retail_stock,
           round(st.avg_month_sales * COALESCE(v_season, 1) * p_horizon * (1 + p_safety)),
           (ceil(greatest(st.avg_month_sales * COALESCE(v_season, 1) * p_horizon * (1 + p_safety)
                          - (st.publisher_stock + st.retail_stock), 0) / 500) * 500)::int,
           CASE WHEN st.months_of_stock < 1 THEN 1 WHEN st.months_of_stock < 3 THEN 2 ELSE 3 END
      FROM dw.f_sell_through(p_as_of) st
     WHERE st.avg_month_sales > 0
       AND st.avg_month_sales * COALESCE(v_season, 1) * p_horizon * (1 + p_safety)
           > st.publisher_stock + st.retail_stock;
    RAISE NOTICE 'План додруку на %: % позицій (сезонний індекс %)',
        p_as_of, (SELECT count(*) FROM dw.reprint_plan WHERE plan_date = p_as_of),
        round(v_season, 2);
END $$;

-- А10. KPI для головної панелі
CREATE OR REPLACE FUNCTION dw.f_kpi(p_year int)
RETURNS TABLE (kpi text, value numeric, prev_value numeric)
LANGUAGE sql STABLE AS $$
    SELECT 'Виручка роздрібу, грн',
           (SELECT sum(revenue) FROM dw.fact_sales JOIN dw.dim_date USING (date_key) WHERE year_num = p_year),
           (SELECT sum(revenue) FROM dw.fact_sales JOIN dw.dim_date USING (date_key) WHERE year_num = p_year - 1)
    UNION ALL
    SELECT 'Продано примірників',
           (SELECT sum(quantity) FROM dw.fact_sales JOIN dw.dim_date USING (date_key) WHERE year_num = p_year),
           (SELECT sum(quantity) FROM dw.fact_sales JOIN dw.dim_date USING (date_key) WHERE year_num = p_year - 1)
    UNION ALL
    SELECT 'Надруковано примірників',
           (SELECT sum(copies) FROM dw.fact_print_run JOIN dw.dim_date ON date_key = delivery_date_key WHERE year_num = p_year),
           (SELECT sum(copies) FROM dw.fact_print_run JOIN dw.dim_date ON date_key = delivery_date_key WHERE year_num = p_year - 1)
    UNION ALL
    SELECT 'Рівень повернень, %',
           (SELECT round(100.0 * (SELECT sum(qty_returned) FROM dw.fact_return JOIN dw.dim_date USING (date_key) WHERE year_num = p_year)
                   / (SELECT sum(qty_shipped) FROM dw.fact_shipment JOIN dw.dim_date USING (date_key) WHERE year_num = p_year), 2)),
           (SELECT round(100.0 * (SELECT sum(qty_returned) FROM dw.fact_return JOIN dw.dim_date USING (date_key) WHERE year_num = p_year - 1)
                   / (SELECT sum(qty_shipped) FROM dw.fact_shipment JOIN dw.dim_date USING (date_key) WHERE year_num = p_year - 1), 2))
    UNION ALL
    SELECT 'Середня оцінка читачів',
           (SELECT round(avg(rating), 2) FROM dw.fact_review JOIN dw.dim_date USING (date_key) WHERE year_num = p_year),
           (SELECT round(avg(rating), 2) FROM dw.fact_review JOIN dw.dim_date USING (date_key) WHERE year_num = p_year - 1);
$$;
