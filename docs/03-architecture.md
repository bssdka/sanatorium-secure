# 3. Архитектура системы и защита каналов связи

## 3.1. Архитектурный стиль

Выбран **модульный монолит** с разделением на слои и выделением подсистемы ИБ
в отдельный пакет. Обоснование выбора:

| Критерий | Монолит | Микросервисы |
|---|---|---|
| Трудоёмкость разработки одним исполнителем | низкая | высокая |
| Точки отказа | одна | множество, требуется service mesh |
| Транзакционная целостность брони и счёта | обеспечивается СУБД | требует saga |
| Разделение медицинских и финансовых данных | достигается схемами, ролями СУБД и разными пулами | достигается изоляцией сервисов |
| Эксплуатация на учебном стенде | 1–2 контейнера | 8–10 контейнеров |

Ключевой тезис: **требуемая изоляция доменов достигается не разделением процессов,
а разделением прав доступа к данным** — отдельными схемами PostgreSQL, отдельными
учётными записями СУБД, отдельными ключами шифрования и отдельными пулами соединений.
Это дешевле микросервисов и при этом даёт соизмеримый уровень изоляции для данного
масштаба.

## 3.2. Контекст системы (C4, уровень 1)

```mermaid
flowchart TB
    Guest([Гость]) -->|HTTPS| SIS[ИС «Санаторно-курортный комплекс»]
    Client([Клиент]) -->|HTTPS| SIS
    Staff([Сотрудник]) -->|HTTPS| SIS
    Admin([Администратор]) -->|HTTPS + MFA| SIS
    SIS -->|платёжные запросы, TLS| PSP[Платёжный провайдер<br/>эмулятор]
    SIS -->|SMTP over TLS| Mail[Почтовый сервер]
    SIS -->|обезличенная витрина, TLS| DL[Yandex DataLens]
    Analit([Аналитик / руководство]) -->|HTTPS| DL
```

## 3.3. Контейнеры (C4, уровень 2)

```mermaid
flowchart TB
    subgraph DMZ["ДМЗ"]
        NG[Nginx<br/>TLS-терминация, HSTS, rate limit]
    end
    subgraph APP["Прикладная зона"]
        API[FastAPI / Uvicorn<br/>N воркеров]
        SEC[Подсистема ИБ<br/>auth · crypto · rbac · csrf · audit]
    end
    subgraph DB["Зона данных"]
        PG[(PostgreSQL 16<br/>core · auth · med · catering · fin · audit)]
        DWH[(Витрина dwh<br/>обезличенные агрегаты)]
    end
    subgraph ANALYTICS["Аналитическая зона"]
        DL[Yandex DataLens]
    end

    U[Пользователи] -->|443/TLS| NG
    NG -->|8000, только localhost-сеть| API
    API --- SEC
    API -->|пул app_core, TLS verify-full| PG
    API -->|пул app_med, TLS verify-full| PG
    API -->|пул app_fin, TLS verify-full| PG
    API -->|пул app_catering, TLS verify-full| PG
    API -->|пул app_audit, TLS verify-full| PG
    PG -->|логическая репликация / ETL| DWH
    DWH -->|роль datalens_ro, только SELECT| DL
```

| Контейнер | Технология | Назначение | Особенности защиты |
|---|---|---|---|
| Nginx | nginx 1.25+ | TLS-терминация, статика, ограничение частоты | TLS 1.2/1.3, HSTS, `server_tokens off`, CSP |
| Приложение | FastAPI + Uvicorn | бизнес-логика, REST API, SSR | работает без прав root, в отдельном контейнере |
| Подсистема ИБ | Python-пакет `app/core/security` | аутентификация, RBAC, шифрование, аудит | единственная точка работы с ключами |
| PostgreSQL | 16 | хранение данных | TLS, `scram-sha-256`, RLS, раздельные роли |
| Витрина | материализованные представления | обезличенные агрегаты | без ПДн, только агрегаты |
| DataLens | облачный сервис | дашборды | доступ по токену, только `datalens_ro` |

## 3.4. Слои приложения

```text
┌──────────────────────────────────────────────────────────────┐
│ api/            роутеры: public, client, staff, admin        │
│                 валидация Pydantic, зависимости RBAC         │
├──────────────────────────────────────────────────────────────┤
│ services/       бизнес-логика: booking, medical, billing,    │
│                 catering, auth; транзакционные границы       │
├──────────────────────────────────────────────────────────────┤
│ repositories/   SQL-запросы, фильтрация по владельцу,        │
│                 выбор пула соединений по домену              │
├──────────────────────────────────────────────────────────────┤
│ db/             движки SQLAlchemy (core/med/fin/auth/…),     │
│                 Unit of Work, миграции Alembic               │
├──────────────────────────────────────────────────────────────┤
│ core/security/  passwords, crypto, tokens, sessions, csrf,   │
│                 rbac, audit, headers, rate_limit             │
└──────────────────────────────────────────────────────────────┘
```

Правило зависимостей: слой может обращаться только «вниз». Роутер не содержит SQL,
репозиторий не знает о HTTP. Подсистема ИБ не импортирует бизнес-сервисы — только
наоборот.

### Порядок обработки запроса

```text
Request
  → RequestIDMiddleware        (X-Request-ID для коррелирования аудита)
  → SecurityHeadersMiddleware  (CSP, X-Content-Type-Options, …)
  → RateLimitMiddleware        (slowapi + Redis)
  → SessionMiddleware          (извлечение и проверка сессии)
  → CSRFMiddleware             (проверка токена для небезопасных методов)
  → AuthDependency             (получение текущего пользователя)
  → RBAC Dependency            (роль + область)
  → Router → Service → Repository → DB
  → AuditMiddleware            (запись результата в audit.events)
Response
```

## 3.5. Доверенные зоны

| Зона | Компоненты | Доверие | Контроль на границе |
|---|---|---|---|
| **Z0. Интернет** | браузеры пользователей | не доверенная | TLS, WAF-правила, rate limit |
| **Z1. ДМЗ** | Nginx | условно доверенная | только 443/tcp извне, 8000 — только в Z2 |
| **Z2. Прикладная** | FastAPI-контейнеры | доверенная | нет прямого доступа извне, сеть Docker `backend` |
| **Z3. Данные** | PostgreSQL | критическая | доступ только из Z2 по TLS с паролем и `verify-full` |
| **Z4. Аналитика** | DataLens, `dwh` | ограниченного доверия | только чтение обезличенных агрегатов |

Правило: **трафик между зонами только по TLS**, кроме участка Nginx → приложение,
расположенного на одном хосте в изолированной Docker-сети (при размещении на разных
хостах участок также переводится на TLS).

## 3.6. Ключевые сценарии

### Сценарий «Вход в систему»

```mermaid
sequenceDiagram
    participant U as Браузер
    participant N as Nginx
    participant A as FastAPI
    participant DB as PostgreSQL
    U->>N: POST /auth/login (TLS)
    N->>A: проксирование
    A->>DB: SELECT по email_hmac
    DB-->>A: запись пользователя
    A->>A: Argon2id.verify(пароль, хеш)
    alt пароль верен
        A->>DB: INSERT в auth.sessions (хеш refresh)
        A-->>U: Set-Cookie: __Host-sid (HttpOnly; Secure; SameSite=Lax)
        A-->>U: 200 + CSRF-токен
    else пароль неверен
        A->>DB: INSERT в auth.login_attempts
        A-->>U: 401 (без указания причины)
    end
```

### Сценарий «Бронирование»

```text
1. Клиент выбирает номер и даты.
2. Сервис бронирования проверяет доступность; окончательную гарантию даёт
   триггер `core.tr_bookings_no_overlap` с advisory-блокировкой по номеру.
3. Создаётся core.bookings (status = awaiting_payment).
4. Сервис биллинга (пул app_fin) создаёт fin.invoices и fin.invoice_items.
5. Платёж фиксируется в fin.payments с idempotency_key.
6. Бронь переходит в confirmed; событие пишется в audit.events.
```

Обратите внимание: шаги 3 и 4 выполняются **разными пулами соединений**. Сервис
бронирования не имеет прав записи в `fin`, а сервис биллинга — в `med`.

## 3.7. Защита каналов связи

### 3.7.1. Внешний контур (клиент — Nginx)

| Мера | Значение / реализация |
|---|---|
| Протокол | TLS 1.2 и TLS 1.3; TLS 1.0/1.1 и SSLv3 отключены |
| Наборы шифров | только AEAD: AES-256-GCM, AES-128-GCM, ChaCha20-Poly1305 |
| Обмен ключами | ECDHE, кривые X25519, prime256v1, secp384r1 |
| Сертификат | Let's Encrypt (ACME), RSA-2048 или ECDSA P-256, срок 90 дней, автопродление |
| OCSP stapling | включён |
| HSTS | `max-age=31536000; includeSubDomains; preload` |
| Перенаправление | 80 → 443 (301) |
| Session tickets | отключены (нет прямой секретности при компрометации ключа) |
| Минимальная версия | `ssl_protocols TLSv1.2 TLSv1.3;` |

### 3.7.2. Внутренний контур (приложение — PostgreSQL)

| Мера | Реализация |
|---|---|
| Шифрование канала | `ssl=on`, `ssl_min_protocol_version = 'TLSv1.2'` |
| Проверка сервера | `sslmode=verify-full` + корневой сертификат |
| Аутентификация | `scram-sha-256`, отдельный пароль на каждую роль |
| Ограничение источников | `pg_hba.conf`: `hostssl` только из подсети приложения, `hostnossl` — `reject` |
| Отзыв прав | `REVOKE ALL ON SCHEMA public FROM PUBLIC` |
| Аудит подключений | `log_connections = on`, `log_disconnections = on` |

Пример строки подключения:

```text
postgresql+psycopg://app_med:${MED_DB_PASSWORD}@db:5432/sanatorium
    ?sslmode=verify-full&sslrootcert=/etc/ssl/certs/pg-ca.crt
```

### 3.7.3. Канал «витрина — DataLens»

Доступ только по HTTPS с токеном сервисной учётной записи; используется роль
`datalens_ro` с правом `SELECT` исключительно на схему `dwh`. Медицинские данные
в витрину не попадают — только агрегаты (количество процедур по видам, загрузка
номерного фонда, выручка по категориям).

### 3.7.4. Конфигурация Nginx

```nginx
# Перенаправление на HTTPS
server {
    listen 80;
    server_name sanatorium.example.ru;
    return 301 https://$host$request_uri;
}

server {
    listen 443 ssl;
    http2 on;
    server_name sanatorium.example.ru;
    server_tokens off;

    ssl_certificate     /etc/letsencrypt/live/sanatorium.example.ru/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/sanatorium.example.ru/privkey.pem;

    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_ciphers ECDHE-ECDSA-AES256-GCM-SHA384:ECDHE-RSA-AES256-GCM-SHA384:
                ECDHE-ECDSA-CHACHA20-POLY1305:ECDHE-RSA-CHACHA20-POLY1305:
                ECDHE-ECDSA-AES128-GCM-SHA256:ECDHE-RSA-AES128-GCM-SHA256;
    ssl_prefer_server_ciphers off;
    ssl_ecdh_curve X25519:prime256v1:secp384r1;
    ssl_session_timeout 1d;
    ssl_session_cache shared:SSL:10m;
    ssl_session_tickets off;
    ssl_stapling on;
    ssl_stapling_verify on;

    add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;
    add_header X-Content-Type-Options "nosniff" always;
    add_header X-Frame-Options "DENY" always;
    add_header Referrer-Policy "strict-origin-when-cross-origin" always;
    add_header Permissions-Policy "geolocation=(), microphone=(), camera=()" always;
    add_header Content-Security-Policy "default-src 'self'; img-src 'self' data:;
                style-src 'self'; script-src 'self'; frame-ancestors 'none';
                base-uri 'self'; form-action 'self'" always;

    client_max_body_size 10m;

    location / {
        limit_req zone=api burst=20 nodelay;
        proxy_pass http://app:8000;
        proxy_set_header Host              $host;
        proxy_set_header X-Real-IP         $remote_addr;
        proxy_set_header X-Forwarded-For   $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto https;
        proxy_http_version 1.1;
        proxy_read_timeout 30s;
    }
}
```

Проверка конфигурации: `testssl.sh --severity HIGH https://sanatorium.example.ru`
(ожидается оценка A/A+ и отсутствие предупреждений уровня HIGH).

## 3.8. Заголовки безопасности приложения

Дублируются на уровне приложения (`SecurityHeadersMiddleware`), чтобы защита
сохранялась и при прямом обращении к Uvicorn в тестовом контуре:

| Заголовок | Значение | Назначение |
|---|---|---|
| `Content-Security-Policy` | `default-src 'self'; frame-ancestors 'none'` | защита от XSS и кликджекинга |
| `X-Content-Type-Options` | `nosniff` | запрет MIME-sniffing |
| `X-Frame-Options` | `DENY` | защита от встраивания |
| `Referrer-Policy` | `strict-origin-when-cross-origin` | ограничение утечки URL |
| `Permissions-Policy` | `geolocation=(), microphone=(), camera=()` | отключение лишних API |
| `Cache-Control` | `no-store` для аутентифицированных страниц | запрет кэширования ПДн |
| `X-Request-ID` | UUID | коррелирование с журналом аудита |

## 3.9. Модель угроз (STRIDE)

| Категория | Угроза | Вектор | Мера защиты |
|---|---|---|---|
| **S**poofing | подбор пароля, перехват сессии | слабые пароли, кража cookie | Argon2id, блокировка после 5 попыток, `HttpOnly`+`Secure`, ротация refresh, MFA администратора |
| **T**ampering | SQL-инъекция, подмена параметров | непроверенный ввод | ORM и параметризованные запросы, валидация Pydantic, подпись JWT, CSRF-токен |
| **R**epudiation | отрицание факта действия | отсутствие журнала | `audit.events` с `request_id`, append-only, запрет UPDATE/DELETE |
| **I**nformation disclosure | утечка БД, IDOR, XSS | слабое шифрование, ошибки авторизации | AES-256-GCM, RLS, RBAC, автоэкранирование Jinja2, CSP |
| **D**enial of service | флуд, «тяжёлые» запросы | отсутствие лимитов | rate limiting, таймауты, лимит размера тела, пагинация |
| **E**levation of privilege | обход авторизации, подмена роли | доверие данным клиента | deny-by-default, проверка роли на сервере, тесты TC-ACL |

Дополнительно учитываются типовые угрозы по OWASP Top 10 (2021): A01 Broken Access
Control, A02 Cryptographic Failures, A03 Injection, A04 Insecure Design,
A05 Security Misconfiguration, A07 Identification and Authentication Failures,
A08 Software and Data Integrity Failures, A09 Security Logging and Monitoring Failures.

## 3.10. Отказоустойчивость и резервное копирование

| Мера | Реализация |
|---|---|
| Резервное копирование | `pg_dump` ежедневно + WAL-архивация; хранение 30 дней |
| Шифрование копий | GPG-ключ, отдельный от ключей БД |
| Проверка восстановления | ежемесячно на тестовом стенде (RTO ≤ 4 ч) |
| Секреты | `.env` вне репозитория, права 600, владелец — сервисная учётка |
| Ротация ключей | `key_version` в защищённых таблицах, перешифрование фоновой задачей |
| Мониторинг | health-check `/healthz`, алерты на 5xx и на всплеск отказов 403 |
