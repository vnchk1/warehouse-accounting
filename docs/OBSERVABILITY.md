# Наблюдаемость «Складского учёта» (ЛР8)

## Компоненты

- Приложение пишет JSON в `stdout`: UTC-время, уровень, событие, операцию,
  результат, `request_id`, HTTP-статус и длительность. Тела запросов, query,
  cookies и заголовки авторизации не журналируются; форматтер дополнительно
  маскирует пароли, токены и пароль в DSN. Docker хранит до 3 файлов по 10 МБ.
- `/metrics` содержит запросы, ошибки 5xx, гистограмму длительности, готовность,
  доступность БД, версию сборки и созданные поступления. Nginx разрешает адрес
  только `192.168.253.150`.
- Prometheus и Grafana работают на wa-ctrl01. Grafana: `http://192.168.253.150:3000`
  (пользователь `admin`, пароль — `secrets/lab8-grafana-admin-password.txt`).
- `node_exporter` собирает ресурсы узлов, cAdvisor — контейнеров,
  `postgres_exporter` — состояние PostgreSQL через отдельную роль `wh_monitor`
  с встроенной ролью `pg_monitor` (без прав приложения и суперпользователя).
- Источник конфигурации: `infra/ansible/roles/monitoring` и `roles/exporters`.
  Панель и правила восстанавливаются плейбуком, а не настраиваются вручную.

## Метрики и панель

`warehouse_http_requests_total`, `warehouse_http_errors_total`,
`warehouse_http_request_duration_seconds`, `warehouse_app_ready`,
`warehouse_database_up`, `warehouse_build_info`,
`warehouse_receipts_created_total`.

Панель **Складской учёт — наблюдаемость** показывает доступность, RPS, ошибки,
p95, CPU, RAM, диск, память контейнеров, PostgreSQL и предметную метрику.

Правила Prometheus: `WarehouseUnavailable`, `WarehouseHighErrorRate`,
`WarehouseDatabaseUnavailable`, `PostgreSQLUnavailable`, `HostDiskSpaceLow`.
Первый из них контролирует доступность HTTP, `WarehouseDatabaseUnavailable` — фактический
`SELECT 1` из контейнерного prod, а `PostgreSQLUnavailable` — отдельный PostgreSQL на wa-db01.
Состояние: `http://127.0.0.1:9090/alerts` на wa-ctrl01.
Prometheus слушает только loopback; при необходимости использовать SSH-туннель.

## Диагностика по request_id

1. Получить `X-Request-ID` из ответа.
2. На wa-app01: `cd /srv/warehouse && sudo docker compose logs app | grep REQUEST_ID`.
3. Сопоставить `operation`, `result`, `status`, `duration_ms` и текст ошибки.
4. Проверить соответствующие графики и цели Prometheus. Не передавать в журнал
   реальные пароли для проверки: утечка проверяется тестовым секретом в unit-тесте.

В JSON-ответах об ошибках API поле `request_id` совпадает с `X-Request-ID`:
пользователь может передать только этот идентификатор, не раскрывая данные запроса.

`make policy` и CI проверяют JSON/YAML, наличие всех scrape jobs, панелей,
правил и ограничение `/metrics`; `tests/unit/test_observability.py` проверяет
журналы, метрики и отсутствие тестовых секретов.
