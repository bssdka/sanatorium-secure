-- =====================================================================
--  ИС «Санаторно-курортный комплекс»
--  Файл:     sql/02_roles_grants.sql
--  Назначение: роли СУБД, представления ограниченного доступа,
--              привилегии, Row-Level Security
--  Запуск:   psql -U postgres -d sanatorium -f sql/02_roles_grants.sql
-- =====================================================================
--
--  Модель ролей СУБД (по одной на домен):
--    app_core      — core + auth   (идентификация, брони, справочники)
--    app_med       — med           (медицинские данные) + чтение core
--    app_fin       — fin           (финансовые данные)  + чтение core
--    app_catering  — catering      (питание)            + коды диет
--    app_audit     — audit         (только INSERT)
--    auditor_ro    — audit         (только SELECT, без поля details)
--    datalens_ro   — dwh           (только SELECT обезличенных витрин)
--
--  ВАЖНО: пароли ролей не хранятся в репозитории. Перед запуском
--  приложения они задаются оператором из переменных окружения:
--      ALTER ROLE app_med PASSWORD :'MED_DB_PASSWORD';
-- =====================================================================

BEGIN;

-- ---------------------------------------------------------------------
-- 1. Роли
-- ---------------------------------------------------------------------
DO $$
DECLARE
    r text;
    roles_list text[] := ARRAY[
        'app_core', 'app_med', 'app_fin', 'app_catering',
        'app_audit', 'auditor_ro', 'datalens_ro'
    ];
BEGIN
    FOREACH r IN ARRAY roles_list LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
            EXECUTE format(
                'CREATE ROLE %I LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT',
                r
            );
        END IF;
    END LOOP;
END $$;

-- ---------------------------------------------------------------------
-- 2. Базовая защита схемы public
-- ---------------------------------------------------------------------
REVOKE CREATE ON SCHEMA public FROM PUBLIC;

-- ---------------------------------------------------------------------
-- 3. Представления ограниченного доступа
--    (создаются до выдачи прав; владелец — служебная роль администратора БД,
--     поэтому представление работает с правами владельца и не требует
--     выдачи привилегий на базовые таблицы)
-- ---------------------------------------------------------------------

-- 3.1. Бронь без служебных и конфиденциальных полей
CREATE OR REPLACE VIEW core.v_booking_stays AS
SELECT id, room_id, check_in, check_out, adults, children, status
FROM core.bookings;

COMMENT ON VIEW core.v_booking_stays IS
    'Бронь для смежных подсистем: без notes_enc и сведений о клиенте';

-- 3.2. Каталог процедур без текста противопоказаний
CREATE OR REPLACE VIEW med.v_procedure_catalog AS
SELECT id, code, name, category, duration_min, is_active
FROM med.procedures;

COMMENT ON VIEW med.v_procedure_catalog IS
    'Каталог процедур для финансовой подсистемы: без медицинских сведений';

-- 3.3. Коды диет для подсистемы питания: без диагноза
CREATE OR REPLACE VIEW med.v_diet_orders AS
SELECT da.booking_id,
       da.valid_from,
       da.valid_to,
       d.code AS diet_code,
       d.name AS diet_name
FROM med.diet_assignments da
JOIN med.diets d ON d.id = da.diet_id;

COMMENT ON VIEW med.v_diet_orders IS
    'Коды диет для подсистемы питания; клинические сведения не раскрываются';

-- 3.4. Прайс-лист номерного фонда
CREATE OR REPLACE VIEW core.v_rate_card AS
SELECT r.id AS room_id,
       r.category_id,
       c.code AS category_code,
       c.name AS category_name,
       c.capacity
FROM core.rooms r
JOIN core.room_categories c ON c.id = r.category_id;

-- ---------------------------------------------------------------------
-- 4. Привилегии по схемам
-- ---------------------------------------------------------------------

-- 4.1. app_core: core + auth -----------------------------------------
GRANT USAGE ON SCHEMA core TO app_core;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA core TO app_core;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA core TO app_core;

GRANT USAGE ON SCHEMA auth TO app_core;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA auth TO app_core;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA auth TO app_core;

ALTER ROLE app_core SET search_path = core, auth, pg_catalog;

-- 4.2. app_med: med + чтение core ------------------------------------
GRANT USAGE ON SCHEMA med TO app_med;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA med TO app_med;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA med TO app_med;

GRANT USAGE ON SCHEMA core TO app_med;
GRANT SELECT ON core.v_booking_stays TO app_med;

ALTER ROLE app_med SET search_path = med, core, pg_catalog;

-- 4.3. app_fin: fin + чтение core ------------------------------------
GRANT USAGE ON SCHEMA fin TO app_fin;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA fin TO app_fin;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA fin TO app_fin;

GRANT USAGE ON SCHEMA core TO app_fin;
GRANT SELECT ON core.v_booking_stays, core.v_rate_card TO app_fin;

GRANT USAGE ON SCHEMA med TO app_fin;
GRANT SELECT ON med.v_procedure_catalog TO app_fin;

ALTER ROLE app_fin SET search_path = fin, core, pg_catalog;

-- 4.4. app_catering: catering + минимальные сведения -----------------
GRANT USAGE ON SCHEMA catering TO app_catering;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA catering TO app_catering;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA catering TO app_catering;

GRANT USAGE ON SCHEMA core TO app_catering;
GRANT SELECT ON core.v_booking_stays TO app_catering;

GRANT USAGE ON SCHEMA med TO app_catering;
GRANT SELECT ON med.v_diet_orders TO app_catering;

ALTER ROLE app_catering SET search_path = catering, core, pg_catalog;

-- 4.5. app_audit: только добавление -----------------------------------
GRANT USAGE ON SCHEMA audit TO app_audit;
GRANT INSERT ON audit.events, audit.pii_access_log TO app_audit;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA audit TO app_audit;
-- UPDATE / DELETE / TRUNCATE намеренно не выдаются

-- 4.6. auditor_ro: чтение журнала без поля details ---------------------
GRANT USAGE ON SCHEMA audit TO auditor_ro;
GRANT SELECT (
    id, occurred_at, request_id, actor_user_id, actor_role,
    action, entity_schema, entity_table, entity_id, outcome, ip
) ON audit.events TO auditor_ro;
GRANT SELECT ON audit.pii_access_log TO auditor_ro;

-- 4.7. datalens_ro: только витрина ------------------------------------
GRANT USAGE ON SCHEMA dwh TO datalens_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA dwh TO datalens_ro;

-- ---------------------------------------------------------------------
-- 5. Row-Level Security
-- ---------------------------------------------------------------------
--
--  Приложение устанавливает контекст на время транзакции:
--      SET LOCAL app.user_id   = '<uuid текущего пользователя>';
--      SET LOCAL app.user_role = 'client|reception|medical|catering|admin';
--
--  Если переменная не установлена, current_setting(..., true) возвращает NULL,
--  условие даёт NULL, и строка не проходит фильтр — доступ запрещён (fail-closed).
-- ---------------------------------------------------------------------

-- 5.1. Бронирования -----------------------------------------------------
ALTER TABLE core.bookings ENABLE ROW LEVEL SECURITY;
ALTER TABLE core.bookings FORCE ROW LEVEL SECURITY;

CREATE POLICY bookings_read ON core.bookings
    FOR SELECT TO app_core, app_med, app_fin, app_catering
    USING (
        current_setting('app.user_role', true) IN ('reception', 'medical', 'catering', 'admin')
        OR client_id = nullif(current_setting('app.user_id', true), '')::uuid
    );

CREATE POLICY bookings_write ON core.bookings
    FOR ALL TO app_core
    USING (
        current_setting('app.user_role', true) IN ('reception', 'admin')
        OR client_id = nullif(current_setting('app.user_id', true), '')::uuid
    )
    WITH CHECK (
        current_setting('app.user_role', true) IN ('reception', 'admin')
        OR client_id = nullif(current_setting('app.user_id', true), '')::uuid
    );

-- 5.2. Медицинская карта ------------------------------------------------
ALTER TABLE med.health_profiles ENABLE ROW LEVEL SECURITY;
ALTER TABLE med.health_profiles FORCE ROW LEVEL SECURITY;

CREATE POLICY health_profiles_read ON med.health_profiles
    FOR SELECT TO app_med
    USING (
        current_setting('app.user_role', true) = 'medical'
        OR client_id = nullif(current_setting('app.user_id', true), '')::uuid
    );

CREATE POLICY health_profiles_write ON med.health_profiles
    FOR ALL TO app_med
    USING (current_setting('app.user_role', true) = 'medical')
    WITH CHECK (current_setting('app.user_role', true) = 'medical');

-- 5.3. Назначения процедур ---------------------------------------------
ALTER TABLE med.prescriptions ENABLE ROW LEVEL SECURITY;
ALTER TABLE med.prescriptions FORCE ROW LEVEL SECURITY;

CREATE POLICY prescriptions_read ON med.prescriptions
    FOR SELECT TO app_med
    USING (
        current_setting('app.user_role', true) = 'medical'
        OR client_id = nullif(current_setting('app.user_id', true), '')::uuid
    );

CREATE POLICY prescriptions_write ON med.prescriptions
    FOR ALL TO app_med
    USING (current_setting('app.user_role', true) = 'medical')
    WITH CHECK (current_setting('app.user_role', true) = 'medical');

-- 5.4. Назначение диеты ------------------------------------------------
ALTER TABLE med.diet_assignments ENABLE ROW LEVEL SECURITY;
ALTER TABLE med.diet_assignments FORCE ROW LEVEL SECURITY;

CREATE POLICY diet_assignments_read ON med.diet_assignments
    FOR SELECT TO app_med
    USING (current_setting('app.user_role', true) IN ('medical', 'catering'));

CREATE POLICY diet_assignments_write ON med.diet_assignments
    FOR ALL TO app_med
    USING (current_setting('app.user_role', true) = 'medical')
    WITH CHECK (current_setting('app.user_role', true) = 'medical');

-- 5.5. Финансовые данные ------------------------------------------------
ALTER TABLE fin.invoices ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin.invoices FORCE ROW LEVEL SECURITY;

CREATE POLICY invoices_read ON fin.invoices
    FOR SELECT TO app_fin
    USING (
        current_setting('app.user_role', true) IN ('reception', 'admin')
        OR client_id = nullif(current_setting('app.user_id', true), '')::uuid
    );

CREATE POLICY invoices_insert ON fin.invoices
    FOR INSERT TO app_fin
    WITH CHECK (
        current_setting('app.user_role', true) IN ('reception', 'admin')
        OR client_id = nullif(current_setting('app.user_id', true), '')::uuid
    );

CREATE POLICY invoices_update ON fin.invoices
    FOR UPDATE TO app_fin
    USING (
        current_setting('app.user_role', true) IN ('reception', 'admin')
        OR client_id = nullif(current_setting('app.user_id', true), '')::uuid
    )
    WITH CHECK (
        current_setting('app.user_role', true) IN ('reception', 'admin')
        OR client_id = nullif(current_setting('app.user_id', true), '')::uuid
    );

-- ---------------------------------------------------------------------
-- 6. Права по умолчанию для будущих объектов (миграции Alembic)
-- ---------------------------------------------------------------------
ALTER DEFAULT PRIVILEGES IN SCHEMA core
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO app_core;
ALTER DEFAULT PRIVILEGES IN SCHEMA auth
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO app_core;
ALTER DEFAULT PRIVILEGES IN SCHEMA med
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO app_med;
ALTER DEFAULT PRIVILEGES IN SCHEMA catering
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO app_catering;
ALTER DEFAULT PRIVILEGES IN SCHEMA fin
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO app_fin;

COMMIT;

-- ---------------------------------------------------------------------
-- 7. Контрольные запросы: проверка изоляции доменов
-- ---------------------------------------------------------------------
--  psql -U app_med -d sanatorium -c "SELECT count(*) FROM fin.invoices;"
--  ERROR:  permission denied for schema fin
--
--  psql -U app_catering -d sanatorium -c "SELECT * FROM med.health_profiles;"
--  ERROR:  permission denied for schema med
--
--  psql -U app_fin -d sanatorium -c "SELECT * FROM med.prescriptions;"
--  ERROR:  permission denied for schema med
