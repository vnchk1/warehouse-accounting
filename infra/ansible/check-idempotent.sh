#!/bin/bash
# ЛР8, п. 7: повторный запуск не должен ничего менять.
# Падает, если в сводке PLAY RECAP есть changed>0, failed>0 или unreachable>0.
set -euo pipefail
cd "$(dirname "$0")"

ansible-playbook site.yml 2>&1 | tee /tmp/lab8-rerun.log
recap=$(grep -E '^[a-z0-9.-]+\s*:' /tmp/lab8-rerun.log || true)
echo "== сводка повторного запуска:"
echo "$recap"
if grep -qE 'changed=[1-9]|failed=[1-9]|unreachable=[1-9]' <<<"$recap"; then
    echo "[НЕТ] повторный запуск внёс необоснованные изменения — /tmp/lab8-rerun.log" >&2
    exit 1
fi
echo "[ОК] повторный запуск без изменений (changed=0, failed=0)"
