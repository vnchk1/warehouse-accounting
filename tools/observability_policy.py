#!/usr/bin/env python3
"""Проверка конфигурации наблюдаемости; вызывается из make policy и CI."""

from __future__ import annotations

import json
from pathlib import Path

import yaml
from jinja2 import Template

ROOT = Path(__file__).resolve().parents[1]
MONITORING = ROOT / "infra/ansible/roles/monitoring/templates"


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def main() -> None:
    json.loads((ROOT / "app/uvicorn-logging.json").read_text(encoding="utf-8"))
    dashboard_source = (MONITORING / "warehouse-dashboard.json.j2").read_text(encoding="utf-8")
    dashboard = json.loads(Template(dashboard_source).render())
    legends = [
        target.get("legendFormat", "")
        for panel in dashboard["panels"]
        for target in panel.get("targets", [])
    ]
    require(
        {"{{environment}}", "{{instance}}", "{{name}}"} <= set(legends),
        "В панели потеряны подписи Grafana",
    )
    titles = " ".join(panel.get("title", "") for panel in dashboard["panels"])
    for required in (
        "Доступность",
        "Нагрузка",
        "Ошибки",
        "Время ответа",
        "CPU",
        "Память",
        "поступления",
    ):
        require(required in titles, f"На панели нет секции: {required}")

    prometheus = yaml.safe_load((MONITORING / "prometheus.yml.j2").read_text(encoding="utf-8"))
    jobs = {job["job_name"] for job in prometheus["scrape_configs"]}
    require(
        {"nodes", "cadvisor", "postgres", "warehouse-prod", "warehouse-stage"} <= jobs,
        "В Prometheus отсутствует обязательный scrape job",
    )

    rules_source = (MONITORING / "rules.yml.j2").read_text(encoding="utf-8")
    rules = yaml.safe_load(Template(rules_source).render())
    alerts = {rule["alert"] for group in rules["groups"] for rule in group["rules"]}
    require(
        {
            "WarehouseUnavailable",
            "WarehouseHighErrorRate",
            "WarehouseDatabaseUnavailable",
            "PostgreSQLUnavailable",
        }
        <= alerts,
        "В Prometheus отсутствует обязательное правило",
    )

    for name in ("deploy/docker/nginx/nginx.conf", "deploy/stage/nginx.conf"):
        config = (ROOT / name).read_text(encoding="utf-8")
        for required in (
            "location = /metrics",
            "allow 192.168.253.150;",
            "deny all;",
            "$request_method $uri",
        ):
            require(required in config, f"В {name} отсутствует: {required}")
        require('$request"' not in config, f"В {name} журналируется raw request")
    print("Конфигурация наблюдаемости: OK")


if __name__ == "__main__":
    main()
