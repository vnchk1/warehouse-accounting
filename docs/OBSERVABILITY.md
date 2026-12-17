# Наблюдаемость «Складского учёта» (ЛР8)

## Компоненты

- Приложение пишет JSON в `stdout`: UTC-время, уровень, событие, операцию,
  результат, `request_id`, HTTP-статус и длительность. Тела запросов, query,
  cookies и заголовки авторизации не журналируются; форматтер дополнительно
  маскирует пароли, токены и пароль в DSN. Docker хранит до 3 файлов по 10 МБ.
- `/metrics` содержит запросы, ошибки 5xx, гистограмму длительности, готовность,
  доступность БД, версию сборки и созданные поступления. Nginx разрешает адрес
  только `192.168.253.150`. Prometheus опрашивает каждую из двух реплик отдельно
  через `/metrics/1` и `/metrics/2`, присваивая уникальные `instance` и `replica`:
  счётчики хранятся в памяти процесса, поэтому сбор через round robin терял бы события.
- Prometheus, Alertmanager, Mailpit и Grafana работают на wa-ctrl01. Grafana:
  `http://192.168.253.150:3000` (пользователь `admin`, пароль —
  `secrets/lab8-grafana-admin-password.txt`).
- Alertmanager отправляет `firing` и `resolved` в локальный SMTP-сервер Mailpit.
  Он также подключён к Grafana как data source `Alertmanager`: активные группы доступны
  в **Alerting → Groups** после выбора внешнего `Alertmanager` в верхнем списке.
  Письма доступны на `http://192.168.253.150:8025`; наружу они не отправляются.
  SMTP-порт Mailpit доступен только внутри Docker-сети. Веб-интерфейсы Prometheus и
  Alertmanager открыты только для подсети стенда через UFW и DOCKER-USER.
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
Состояние: `http://192.168.253.150:9090/alerts`; Alertmanager:
`http://192.168.253.150:9093`. Из других подсетей доступ запрещён firewall.
Параметры `--web.external-url` обеспечивают рабочие ссылки **Source** и
**View in Alertmanager** в письмах.

### Доставка alerts

Prometheus передаёт активные правила в `alertmanager:9093`. Маршрут `email-admin`
группирует alerts по имени и окружению, ждёт 10 секунд и отправляет письмо в
`mailpit:1025`. Параметр `send_resolved: true` включает уведомление о восстановлении.
Для демонстрации повторное письмо о продолжающемся инциденте отправляется каждую минуту
(`repeat_interval: 1m`), обновления группы — каждые 30 секунд. Частоту повторов можно
увеличить независимо от обнаружения alert и его отображения в Grafana.

Ручной показ и диагностика: `guides/lab8/АЛЕРТЫ-И-ДОСТАВКА.md`.
Действующая конфигурация на wa-ctrl01: `/srv/warehouse-monitoring/alertmanager.yml`.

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
