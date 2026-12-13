#!/bin/bash
# ЛР7: настройка стенда с control node wa-ctrl01.
# На чистых машинах сначала выполняется bootstrap.yml (под установочным user),
# затем — всегда — site.yml под администратором waadmin.
#   ./run-site.sh [--diff] [другие ключи ansible-playbook]
set -euo pipefail
cd "$(dirname "$0")"

if ansible all -m ping >/dev/null 2>&1; then
    echo "== администратор waadmin доступен — обычный запуск"
elif ansible all -m ping -e ansible_user=user -e ansible_become_password= >/dev/null 2>&1; then
    echo "== waadmin ещё нет: подготовка чистых машин (пользователь user базового образа)"
    ansible-playbook bootstrap.yml -e ansible_user=user -e ansible_become_password=
else
    echo "Ошибка: ни waadmin, ни установочный user не отвечают по SSH." >&2
    echo "Проверьте, что ВМ включены (vmrun list) и сеть стенда жива." >&2
    exit 1
fi

echo "== site.yml: полная настройка"
ansible-playbook site.yml "$@"
