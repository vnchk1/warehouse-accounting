# Инфраструктура ЛР8 — Ansible

Общее описание проекта и варианты развёртывания — в [корневом README](../../README.md).

Управление конфигурацией стенда «Складской учёт»: чистые ВМ приводятся
к требуемому состоянию кодом, повторный запуск изменений не вносит,
после настройки приложение проверяется автоматически.

## Узлы (inventories/lab8/hosts.yml)

| Узел | Адрес | Группа | Назначение |
|---|---|---|---|
| wa-ctrl01 | 192.168.253.150 | — (control node, не настраивается) | Ansible + этот проект |
| wa-app01 | 192.168.253.151 | prod | приложение в Docker, реестр образов |
| wa-db01 | 192.168.253.152 | prod | PostgreSQL 16 |
| wa-stage01 | 192.168.253.153 | staging | предэксплуатационное окружение |

## Разделение параметров (п. 2)

- `group_vars/all/main.yml` — общие (подсеть, пользователи, пакеты, порты);
- `group_vars/prod/main.yml`, `group_vars/staging/main.yml` — окруженческие
  (тег образа, адрес реестра);
- `host_vars/<узел>.yml` — узловые (порты, адреса, особенности);
- `group_vars/*/vault.yml` — секретные, зашифрованы Ansible Vault (п. 9);
  пароль Vault не хранится в репозитории.

## Запуск (с wa-ctrl01)

```bash
cd /opt/warehouse-infra/ansible
./run-site.sh            # полная настройка; на чистых машинах сам делает bootstrap
./check-idempotent.sh    # п. 7: повторный запуск без изменений (changed=0)
```

## Роли

- `bootstrap` — чистая машина: администратор waadmin (п. 3);
- `common` — пакеты, время, /etc/hosts, защита SSH, блокировка user, ufw;
- `docker` — Docker CE из официального репозитория Docker (docs.docker.com/engine/install/ubuntu) + Compose v2, зеркало mirror.gcr.io, небезопасный реестр;
- `postgres` — PostgreSQL 16, роли wh_owner/wh_app, pg_hba, ufw (wa-db01);
- `registry` — реестр с htpasswd, LAN-доступ только для wa-stage01 (wa-app01);
- `app` — исходники, env из шаблонов, сборка, публикация, запуск (wa-app01);
- `stage` — пользователь deploy, /srv/warehouse-stage, развёртывание из
  реестра (wa-stage01);
- `audit` — п. 12: лишних открытых портов нет;
- `verify` — п. 10: /healthz и /version обоих окружений с control node.

## Требования к инфраструктурному коду (п. 12)

1. Лишних открытых портов нет — проверяет роль `audit` на каждом прогоне.
2. Минимальные права: deploy без sudo (проверяется задачей), env — 640,
   sudo без пароля ни у кого, установочный user заблокирован.
3. Нет необъяснимых shell/command: только читающие проверки с
   `changed_when: false` и пояснением; ansible-lint в CI.
4. Повторяемость: `./check-idempotent.sh` (changed=0 на повторном запуске);
   секреты только через Ansible Vault.
