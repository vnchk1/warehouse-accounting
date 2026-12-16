# Диагностика и восстановление (ЛР8)

Все действия — только на стенде `192.168.253.150–153`. Не выполнять их на ЛР7.

## Быстрый порядок

1. `stands/lab8/tools/lab8-status.sh` на wa-ctrl01: версии, health, цели, alerts.
2. Определить слой: Nginx → app → PostgreSQL; узел → Docker → контейнер.
3. Найти `request_id` ответа в JSON-журналах `docker compose logs app`.
4. Проверить метрики доступности, ошибок, p95, CPU/RAM/диска,
   `warehouse_database_up`; для отдельного узла wa-db01 — `pg_up`.
5. Восстановить последний известный исправный конфиг через `./run-site.sh`
   либо предыдущий образ через `deploy/stage/deploy.sh ПРЕЖНИЙ_ТЕГ` и `verify.sh`.
6. Проверить `/healthz`, `/version`, основной сценарий и исчезновение alert.
7. Записать время, причину, доказательства и меру предотвращения.

## Типовые отказы

| Симптом | Подтверждение | Восстановление |
|---|---|---|
| Контейнерная БД prod остановлена | `/healthz` 503, `warehouse_database_up{job="warehouse-prod"}=0`, ошибки соединения в app | `docker compose start db` в `/srv/warehouse`, затем health и основной сценарий |
| PostgreSQL на wa-db01 остановлен | `pg_up=0`, `PostgreSQLUnavailable` | `systemctl start postgresql`, затем `pg_up=1` |
| Неверная конфигурация | контейнер не запускается; ошибка config без значения секрета | исправить источник в Ansible/Vault, `run-site.sh`; не править только контейнер |
| Мало места | `HostDiskSpaceLow`, `df -h`, `docker system df` | удалить только ненужные образы/журналы; volume БД не удалять |
| Контейнер перезапущен | cAdvisor/`docker ps`, `docker inspect` State | `docker compose up -d`; при повторе искать OOM/healthcheck |
| OOM | `docker inspect`: `OOMKilled=true`, рост container memory | остановить нагрузку, исправить лимит/код, пересоздать compose |
| Ошибка новой версии | `/version` новый тег, рост 5xx или failed healthcheck | CD не принимает релиз; вернуть прежний тег и проверить |
| Права доступа | `Permission denied`, владелец/mode файла | восстановить декларативные owner/group/mode через Ansible |
| Порт недоступен | `ss -tln`, цель Prometheus down, `curl` | проверить compose, UFW и DOCKER-USER; не открывать порт всем |
| Healthcheck ошибочен | `docker ps`: `(unhealthy)`, inspect Health.Log | исправить зависимость/образ; не считать `(unhealthy)` совпадением `(healthy)` |
| Секрет в журнале | unit-тест с тестовым секретом, `make secrets` | не повторять реальный секрет; заменить скомпрометированный, удалить следы, исправить фильтр |

## Инцидент с остановкой БД

- Начать: `lab8-incident-db.sh` на wa-ctrl01. Сценарий останавливает сервис `db`
  контейнерного prod на wa-app01 — реальную зависимость `/healthz`.
- Восстановить: `lab8-recover-db.sh`; он дожидается не только HTTP 200, но и
  обновления `warehouse_database_up=1` и завершения alert.
- После разбора добавлены отдельный alert `WarehouseDatabaseUnavailable`
  (`warehouse_database_up{job="warehouse-prod"} == 0` в течение 15 секунд),
  автоматическая policy-проверка конфигурации и этот шаг восстановления.
  `PostgreSQLUnavailable` отдельно контролирует PostgreSQL на wa-db01 через `pg_up`.
  Снимки `lab8-ready`/`configured` нужны для отката стенда, а не как замена
  резервной копии БД.

## Барьеры непроверенного изменения

Ветка и PR; защищённый master; обязательные CI/policy/lint/SAST/secrets/tests;
проверка миграций и восстановления; закреплённые зависимости и скан образа;
публикация только после успешного CI; CD только из master; строгий формат тега;
healthcheck и `verify.sh`; ограниченный `deploy`; Vault и отсутствие секретов в
репозитории/журналах; итоговая проверка версии и работающего сценария.
