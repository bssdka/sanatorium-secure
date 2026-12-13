-- =====================================================================
--  ИС «Санаторно-курортный комплекс»
--  Файл:     sql/04_dwh.sql
--  Назначение: обезличенная витрина для BI (Yandex DataLens)
--  Запуск:   psql -U postgres -d sanatorium -f sql/04_dwh.sql
--
--  Требование ИБ: в витрину не попадают персональные данные.
--  Допускаются только идентификаторы брони/номера/категории и агрегаты.
--  Пользователь DataLens подключается под ролью datalens_ro (только SELECT).
-- =====================================================================

BEGIN;

-- ---------------------------------------------------------------------
-- 1. Загрузка номерного фонда по месяцам и категориям
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW dwh.v_room_load AS
SELECT date_trunc('month', b.check_in)::date AS month,
       rc.code                              AS category_code,
       count(*)                             AS bookings_count,
       sum(b.check_out - b.check_in)        AS room_nights
FROM core.bookings b
JOIN core.rooms r           ON r.id = b.room_id
JOIN core.room_categories rc ON rc.id = r.category_id
WHERE b.status IN ('confirmed', 'checked_in', 'checked_out')
GROUP BY 1, 2;

COMMENT ON VIEW dwh.v_room_load IS 'Загрузка по категориям; персональные данные отсутствуют';

-- ---------------------------------------------------------------------
-- 2. Выручка и оплаты по месяцам (без контрагентов)
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW dwh.v_revenue AS
SELECT date_trunc('month', i.issued_at)::date          AS month,
       count(*)                                        AS invoices_count,
       sum(i.amount)                                   AS invoiced_amount,
       coalesce(sum(i.amount) FILTER (WHERE i.status = 'paid'), 0) AS paid_amount
FROM fin.invoices i
GROUP BY 1;

-- ---------------------------------------------------------------------
-- 3. Статистика процедур (без привязки к клиенту)
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW dwh.v_procedures_stats AS
SELECT date_trunc('month', p.created_at)::date AS month,
       pr.category                             AS procedure_category,
       pr.name                                 AS procedure_name,
       count(*)                                AS prescriptions_count,
       sum(p.sessions_planned)                 AS sessions_planned
FROM med.prescriptions p
JOIN med.procedures pr ON pr.id = p.procedure_id
GROUP BY 1, 2, 3;

-- ---------------------------------------------------------------------
-- 4. Статистика питания (порции по диетам и приёмам пищи)
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW dwh.v_nutrition_stats AS
SELECT m.served_on                                                 AS served_on,
       m.meal_type                                                 AS meal_type,
       coalesce(d.diet_code, 'без диеты')                          AS diet_code,
       sum(m.portions)                                             AS portions
FROM catering.meal_orders m
LEFT JOIN core.bookings b ON b.id = m.booking_id
LEFT JOIN LATERAL (
    SELECT d2.code AS diet_code
    FROM med.diet_assignments da
    JOIN med.diets d2 ON d2.id = da.diet_id
    WHERE da.booking_id = b.id
      AND m.served_on BETWEEN da.valid_from AND coalesce(da.valid_to, m.served_on)
    LIMIT 1
) d ON true
GROUP BY 1, 2, 3;

-- ---------------------------------------------------------------------
-- 5. Воронка бронирований
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW dwh.v_bookings_funnel AS
SELECT date_trunc('month', b.created_at)::date AS month,
       b.status                                AS status,
       count(*)                                AS bookings_count
FROM core.bookings b
GROUP BY 1, 2;

-- ---------------------------------------------------------------------
-- 6. Сводная материализованная витрина для дашборда
-- ---------------------------------------------------------------------
CREATE MATERIALIZED VIEW dwh.mv_monthly_summary AS
SELECT coalesce(l.month, r.month)     AS month,
       coalesce(l.bookings_count, 0)  AS bookings_count,
       coalesce(l.room_nights, 0)     AS room_nights,
       coalesce(r.invoiced_amount, 0) AS invoiced_amount,
       coalesce(r.paid_amount, 0)     AS paid_amount
FROM (SELECT month, sum(bookings_count) AS bookings_count, sum(room_nights) AS room_nights
      FROM dwh.v_room_load GROUP BY month) l
FULL JOIN (SELECT month, sum(invoiced_amount) AS invoiced_amount, sum(paid_amount) AS paid_amount
           FROM dwh.v_revenue GROUP BY month) r ON r.month = l.month;

CREATE UNIQUE INDEX IF NOT EXISTS ux_mv_monthly_summary_month
    ON dwh.mv_monthly_summary (month);

COMMENT ON MATERIALIZED VIEW dwh.mv_monthly_summary IS
    'Ежемесячная сводка; обновление REFRESH MATERIALIZED VIEW CONCURRENTLY по расписанию';

-- ---------------------------------------------------------------------
-- 7. Права на витрину
-- ---------------------------------------------------------------------
GRANT USAGE ON SCHEMA dwh TO datalens_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA dwh TO datalens_ro;

COMMIT;

-- ---------------------------------------------------------------------
-- 8. Регламент обновления
-- ---------------------------------------------------------------------
--  Обновление витрины выполняется ежедневно в 02:00 (cron / pg_cron):
--      REFRESH MATERIALIZED VIEW CONCURRENTLY dwh.mv_monthly_summary;
--
--  Роль datalens_ro не имеет прав на базовые схемы:
--      psql -U datalens_ro -d sanatorium -c "SELECT * FROM med.health_profiles;"
--      ERROR:  permission denied for schema med
