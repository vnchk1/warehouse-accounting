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
    # Counter хранится в памяти каждой реплики: обе должны опрашиваться отдельно.
    for job in prometheus["scrape_configs"]:
        if job["job_name"] not in {"warehouse-prod", "warehouse-stage"}:
            continue
        configs = job["static_configs"]
        require(len(configs) == 2, f"{job['job_name']}: нужны две реплики")
        require(
            {config["labels"]["replica"] for config in configs} == {"1", "2"},
            f"{job['job_name']}: потеряны replica labels",
        )
        require(
            len({config["labels"]["instance"] for config in configs}) == 2,
            f"{job['job_name']}: instance реплик должен быть уникальным",
        )
        require(
            any(
                rule.get("target_label") == "__metrics_path__"
                for rule in job.get("relabel_configs", [])
            ),
            f"{job['job_name']}: не задан отдельный metrics_path реплики",
        )

    alertmanager_targets = [
        target
        for entry in prometheus.get("alerting", {}).get("alertmanagers", [])
        for config in entry.get("static_configs", [])
        for target in config.get("targets", [])
    ]
    require(
        "alertmanager:9093" in alertmanager_targets,
        "Prometheus не подключён к Alertmanager",
    )

    compose = yaml.safe_load((MONITORING / "compose.yaml.j2").read_text(encoding="utf-8"))
    services = compose["services"]
    require(
        {"alertmanager", "mailpit"} <= set(services),
        "В наблюдаемости отсутствует доставка уведомлений",
    )
    require(
        services["prometheus"]["ports"] == ["9090:9090"],
        "Веб-интерфейс Prometheus должен быть опубликован для firewall",
    )
    require(
        "--web.external-url=http://192.168.253.150:9090"
        in services["prometheus"]["command"],
        "В письмах будет неверная ссылка на Prometheus",
    )
    require(
        services["alertmanager"]["ports"] == ["9093:9093"],
        "Веб-интерфейс Alertmanager должен быть опубликован для firewall",
    )
    require(
        "--web.external-url=http://192.168.253.150:9093"
        in services["alertmanager"]["command"],
        "В письмах будет неверная ссылка на Alertmanager",
    )
    require(
        services["mailpit"]["ports"] == ["8025:8025"],
        "У Mailpit должен быть опубликован только веб-интерфейс",
    )

    datasources = yaml.safe_load(
        (MONITORING / "datasource.yml.j2").read_text(encoding="utf-8")
    )["datasources"]
    grafana_alertmanager = next(
        (item for item in datasources if item["name"] == "Alertmanager"),
        {},
    )
    require(
        grafana_alertmanager.get("type") == "alertmanager"
        and grafana_alertmanager.get("url") == "http://alertmanager:9093",
        "Grafana не подключена к внешнему Alertmanager",
    )
    require(
        grafana_alertmanager["jsonData"]["implementation"] == "prometheus"
        and grafana_alertmanager["jsonData"]["handleGrafanaManagedAlerts"] is False,
        "Неверный режим Alertmanager в Grafana",
    )

    alertmanager = yaml.safe_load(
        (MONITORING / "alertmanager.yml.j2").read_text(encoding="utf-8")
    )
    require(
        alertmanager["route"]["receiver"] == "email-admin",
        "Alertmanager не использует почтовый receiver",
    )
    require(
        alertmanager["route"]["group_interval"] == "30s"
        and alertmanager["route"]["repeat_interval"] == "1m",
        "Для демонстрации нужны своевременные повторные уведомления",
    )
    receiver = next(
        item
        for item in alertmanager["receivers"]
        if item["name"] == "email-admin"
    )
    email = receiver["email_configs"][0]
    require(email["smarthost"] == "mailpit:1025", "Неверный SMTP-сервер")
    require(email["send_resolved"] is True, "Не отправляется resolved")

    exporters = (ROOT / "infra/ansible/roles/exporters/tasks/main.yml").read_text(
        encoding="utf-8"
    )
    require(
        "ghcr.io/google/cadvisor:0.54.0" in exporters,
        "cAdvisor должен поддерживать Docker API 1.44+",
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
            "location = /metrics/1",
            "location = /metrics/2",
            "allow 192.168.253.150;",
            "deny all;",
            "$request_method $uri",
        ):
            require(required in config, f"В {name} отсутствует: {required}")
        require('$request"' not in config, f"В {name} журналируется raw request")
    print("Конфигурация наблюдаемости: OK")


if __name__ == "__main__":
    main()
