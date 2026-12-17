# Складской учёт

Веб-приложение для учёта материалов, поставщиков и поступлений на склад:
графический интерфейс, HTTP API, отчёт по поставкам. Репозиторий содержит
полный цикл поставки: контейнерное окружение, CI/CD, конфигурацию стенда
на Ansible и наблюдаемость (Prometheus, Grafana, Alertmanager).

**Стек:** Python 3.11+, FastAPI, PostgreSQL 16, SQLAlchemy, Alembic, Jinja2,
Docker, Nginx, Ansible. Версии зависимостей зафиксированы в `pyproject.toml`
и `requirements.lock`.

## Возможности

- Справочники материалов (артикул, единицы измерения ОКЕИ) и поставщиков
  (ИНН с проверкой контрольной суммы).
- Поступления с номером накладной поставщика: строки, количество, цена, сумма.
- Отчёт по поставкам, поиск материалов.
- Авторизация с двумя ролями: администратор и кладовщик.
- HTTP API `/api/v1` с интерактивным описанием `/docs`.
- Метрики Prometheus, JSON-журналы со сквозным `request_id`,
  эндпоинты `/healthz` и `/version` для проверки релиза.

## Архитектура

Контейнерное окружение (Docker Compose):

```
nginx (единственный опубликованный порт) ──► app × 2 (FastAPI) ──► db (PostgreSQL 16 + volume)
                                              ▲
                                  migrate: миграции и начальные данные
                                  перед запуском app (one-shot)
```

База и приложение не публикуют портов наружу: сети `backend` и `data` —
внутренние, вход только через Nginx. Контейнеры — с `no-new-privileges`,
без capabilities, с ограничениями ресурсов и ротацией журналов.

Полный стенд (разворачивается Ansible, см. ниже): prod и staging в Docker,
отдельный узел PostgreSQL, локальный реестр образов и monitoring-узел
(Prometheus, Alertmanager, Grafana, Mailpit).

## Быстрый старт: Docker Compose

Нужны Docker и Compose v2. Виртуальное окружение и локальный PostgreSQL
не требуются.

```bash
git clone https://github.com/vnchk1/warehouse-accounting.git
cd warehouse-accounting

make container-env     # пароли в deploy/docker/env/*.env (один раз, случайные)
make lock              # requirements.lock, если его ещё нет (нужен доступ к PyPI)
make container-up      # проверки → сборка → запуск → ожидание готовности
```

Приложение: `http://localhost/` (порт задаётся `HTTP_PORT`, по умолчанию 80).
Вход: `admin` / пароль из `deploy/docker/env/app.env` (`ADMIN_PASSWORD`).
Первая сборка скачивает образы и инструменты проверок — это займёт время.

```bash
make container-balance  # распределение запросов между экземплярами app
make container-logs     # журналы (S=app — только приложение)
make container-backup   # резервная копия базы в backups/
make container-down     # остановка; данные сохраняются в volume
```

Подробности: [docs/CONTAINERS.md](docs/CONTAINERS.md).

## Локальная разработка (Linux, WSL2)

Нужны: Python 3.11+ с модулем venv, PostgreSQL 16, GNU make, git, curl.

```bash
sudo apt install python3 python3-venv postgresql postgresql-client make git

make setup     # venv, зависимости, .env со случайными паролями, база, миграции
make run       # http://127.0.0.1:8000
```

`make setup` идемпотентен: готовые шаги пропускаются, существующий `.env`
не перезаписывается. Пароль администратора печатается при создании `.env`.
Демонстрационные данные (10 поставщиков, 26 материалов, 28 поступлений):
`make demo_seed`.

Перед запросом на слияние — `make verify`: те же проверки, что в CI
(линтер, форматирование, тесты с покрытием, SAST, поиск секретов,
уязвимости, миграции и резервное копирование на временных базах).

## Развёртывание стенда (Ansible)

Для полного окружения prod + staging + monitoring нужны четыре ВМ
Ubuntu 24.04: control node, prod (приложение и реестр), PostgreSQL, staging.

```bash
cd infra/ansible
./run-site.sh            # полная настройка; на чистых машинах сам делает bootstrap
./check-idempotent.sh    # повторный запуск без изменений (changed=0)
```

Адреса и группы узлов — `inventories/lab8/hosts.yml`; секреты — Ansible Vault
(собственные `vault.yml`, пароль Vault в репозиторий не входит). Состав ролей,
разделение параметров и требования к коду: [infra/ansible/README.md](infra/ansible/README.md).
Прогон завершается автоматической проверкой `/healthz` и `/version` обоих окружений.

Monitoring на control node (роль `monitoring`): Prometheus, Alertmanager,
Grafana с готовой панелью «Складской учёт — наблюдаемость» и Mailpit для
писем о срабатываниях. Источники данных и панель настраиваются provisioning,
ручной настройки не требуется.

## Переменные окружения

Настройки — в `.env` (в репозиторий не попадает), пример — `.env.example`.
В контейнерном окружении вместо `.env` используются `deploy/docker/env/*.env`.

| Переменная | Назначение |
|---|---|
| `DATABASE_URL` | Подключение к PostgreSQL (обязательна) |
| `SECRET_KEY` | Ключ подписи cookie сеанса, ≥ 16 символов (обязательна) |
| `ADMIN_LOGIN`, `ADMIN_PASSWORD` | Учётная запись, создаваемая `make seed` (обязательны) |
| `APP_HOST`, `APP_PORT` | Адрес и порт (по умолчанию 127.0.0.1:8000) |
| `SESSION_HOURS` | Срок действия сеанса, часов (12) |
| `PASSWORD_MIN_LENGTH` | Минимальная длина пароля (8) |
| `INSTANCE_ID` | Идентификатор экземпляра в ответах; по умолчанию имя узла |
| `TEST_DATABASE_URL` | Отдельная база для тестов, имя оканчивается на `_test` |

Если обязательной переменной нет, приложение не запускается и сообщает,
какой именно переменной не хватает.

## Основные команды

| Команда | Назначение |
|---|---|
| `make setup` / `make run` | Первоначальная настройка / запуск локально |
| `make migrate` | Миграции до последней версии схемы |
| `make seed` / `make demo_seed` | Справочник ОКЕИ и администратор / демо-данные |
| `make backup` / `make restore` | Резервная копия / восстановление (с копией текущего состояния) |
| `make test` / `make test-unit` | Все тесты с покрытием / только unit (без базы) |
| `make verify` | Обязательный набор проверок перед PR (те же, что в CI) |
| `make container-up` | Запуск/обновление контейнеров (после обязательных проверок) |
| `make container-check` | Проверка контейнерного окружения и образа (policy, trivy) |
| `make clean` | Удалить кэши и отчёты |

Полный список: `make help` и [Makefile](Makefile).

## CI/CD

- **CI** (`.github/workflows/ci.yml`): одиннадцать проверок (те же, что
  `make verify`), сборка и анализ образа, публикация `warehouse-app:<версия>-<коммит>`
  в реестр при слиянии в master. «Охрана приёмки» не даёт ослабить проверки
  и удалить тесты.
- **CD** (`.github/workflows/cd.yml`): после успешного CI на master —
  развёртывание в staging по SSH и проверка релиза (`/healthz`, `/version`).
  Prod автоматически не обновляется.
- **Инфраструктура** (`.github/workflows/infra.yml`): `ansible-lint`,
  синтаксис плейбуков и контроль секретов при изменениях `infra/ansible/**`.

Подробнее: [docs/CI.md](docs/CI.md), [docs/CD.md](docs/CD.md), [docs/INFRA.md](docs/INFRA.md).

## Правила предметной области

| Код | Правило |
|---|---|
| БП-01 | Единица измерения — только кодом ОКЕИ |
| БП-02 | Количество больше нуля; для штучных единиц — целое |
| БП-03 | Цена не отрицательна; сумма строки = количество × цена |
| БП-04 | Дата поступления не в будущем и не ранее 01.01.2000 |
| БП-05 | ИНН поставщика: 10 или 12 цифр с верной контрольной суммой, уникален |
| БП-06 | Артикул материала уникален, формат `CEM-500` |
| БП-07 | Материал не повторяется в одном поступлении |
| БП-08 | Запись справочника, на которую есть ссылки, не удаляется |
| БП-09 | Доступ к операциям — по роли пользователя |
| БП-10 | Пароль не короче 8 символов, хранится только хеш |
| БП-11 | Номер накладной обязателен; одна накладная не оприходуется дважды |

Каждое правило покрыто unit-тестами и интеграционными тестами на настоящей базе.

## Структура репозитория

```
app/                приложение: API, формы, правила, метрики (observability.py)
migrations/         миграции Alembic
tests/              unit-, интеграционные тесты и тесты охраны приёмки
tools/              policy, охрана приёмки, мутационная проверка, сканеры
scripts/            сценарий первоначальной настройки (make setup)
deploy/             развёртывание: docker/ (compose-окружение), stage/, ci/
infra/ansible/      стенд как код: роли, инвентарь, Vault, run-site.sh
docs/               API, схема данных, тестирование, CI/CD, наблюдаемость
.github/            workflows CI/CD/infra, CODEOWNERS, хук pre-push
Dockerfile, compose.yaml, requirements.lock — образ и контейнерное окружение
```

## Документация

- [docs/API.md](docs/API.md) — HTTP API
- [docs/DATA_MODEL.md](docs/DATA_MODEL.md) — схема данных и миграции
- [docs/TESTING.md](docs/TESTING.md) — тесты и покрытие
- [docs/CONTAINERS.md](docs/CONTAINERS.md) — контейнеры, Nginx, экземпляры
- [docs/CI.md](docs/CI.md) / [docs/CD.md](docs/CD.md) — конвейер и релизы
- [docs/INFRA.md](docs/INFRA.md) — инфраструктурный CD
- [docs/OBSERVABILITY.md](docs/OBSERVABILITY.md) — метрики, журналы, alerts
- [docs/RECOVERY.md](docs/RECOVERY.md) — диагностика и восстановление
- [CONTRIBUTING.md](CONTRIBUTING.md) — правила внесения изменений
