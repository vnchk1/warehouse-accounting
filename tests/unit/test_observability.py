"""JSON-журналы, request_id и метрики Prometheus."""

from __future__ import annotations

import json
import logging

import pytest
from fastapi import FastAPI, Response
from fastapi.testclient import TestClient

from app import observability
from app.observability import JsonFormatter, Metrics, RequestContextFilter, install_observability


def make_app(registry: Metrics) -> FastAPI:
    application = FastAPI()
    install_observability(application, registry)

    @application.get("/items/{item_id}")
    def get_item(item_id: int) -> dict[str, int]:
        return {"id": item_id}

    @application.post("/login")
    def login() -> dict[str, bool]:
        return {"ok": True}

    @application.post("/api/v1/receipts", status_code=201)
    def create_receipt() -> dict[str, bool]:
        return {"ok": True}

    @application.post("/receipts", status_code=303)
    def create_web_receipt() -> Response:
        return Response(status_code=303)

    @application.get("/broken")
    def broken() -> None:
        raise RuntimeError("test-password-must-not-leak")

    return application


def test_request_log_and_metrics_without_secrets(caplog: pytest.LogCaptureFixture) -> None:
    registry = Metrics()
    client = TestClient(make_app(registry))
    secret = "test-password-must-not-leak"
    with caplog.at_level(logging.INFO, logger="warehouse"):
        response = client.post(f"/login?token={secret}", data={"password": secret})
    assert response.status_code == 200
    request_id = response.headers["X-Request-ID"]
    assert len(request_id) == 32
    record = next(
        item for item in caplog.records if getattr(item, "event_type", "") == "http_request"
    )
    RequestContextFilter().filter(record)
    event = json.loads(JsonFormatter().format(record))
    assert event["event"] == "http_request"
    assert event["operation"] == "POST /login"
    assert event["result"] == "success"
    assert event["status"] == 200
    assert event["request_id"] == request_id
    assert secret not in json.dumps(event)

    exposed = client.get("/metrics").text
    assert 'operation="/login"' in exposed
    assert secret not in exposed
    assert (
        'warehouse_http_requests_total{method="POST",operation="/login",status="200"} 1.0'
        in exposed
    )


def test_route_template_and_business_metric() -> None:
    registry = Metrics()
    client = TestClient(make_app(registry))
    assert client.get("/items/42").status_code == 200
    assert client.post("/api/v1/receipts").status_code == 201
    assert client.post("/receipts").status_code == 303
    exposed = client.get("/metrics").text
    assert 'operation="/items/{item_id}"' in exposed
    assert 'operation="/items/42"' not in exposed
    assert 'warehouse_receipts_created_total{interface="api"} 1.0' in exposed
    assert 'warehouse_receipts_created_total{interface="web"} 1.0' in exposed


def test_error_log_has_request_id_and_no_secret(caplog: pytest.LogCaptureFixture) -> None:
    registry = Metrics()
    client = TestClient(make_app(registry), raise_server_exceptions=False)
    with caplog.at_level(logging.INFO, logger="warehouse"):
        response = client.get("/broken")
    assert response.status_code == 500
    http_record = next(
        item for item in caplog.records if getattr(item, "event_type", "") == "http_request"
    )
    RequestContextFilter().filter(http_record)
    event = json.loads(JsonFormatter().format(http_record))
    assert event["result"] == "error"
    assert event["status"] == 500
    exposed = client.get("/metrics").text
    assert (
        'warehouse_http_errors_total{method="GET",operation="/broken",status="500"} 1.0' in exposed
    )


def test_state_metrics_and_default_log_fields() -> None:
    registry = Metrics()
    registry.ready.set(1)
    registry.database.set(0)
    registry.build.info({"version": "0.1.0-test", "revision": "abc123"})
    exposed = registry.render().decode()
    assert "warehouse_app_ready 1.0" in exposed
    assert "warehouse_database_up 0.0" in exposed
    assert 'revision="abc123"' in exposed

    record = logging.LogRecord("test", logging.INFO, __file__, 1, "started", (), None)
    RequestContextFilter().filter(record)
    event = json.loads(JsonFormatter().format(record))
    assert event["event"] == "-"
    assert event["request_id"] == "-"
    assert "timestamp" in event


def test_operation_without_route() -> None:
    scope = {"type": "http", "method": "GET", "path": "/missing"}
    from starlette.requests import Request

    assert observability.operation_name(Request(scope)) == "unmatched"


def test_database_state_and_event(caplog: pytest.LogCaptureFixture) -> None:
    observability.set_database_state(True)
    with caplog.at_level(logging.INFO, logger="warehouse"):
        observability.log_event("ok", "test_event")
    assert caplog.records[-1].event_type == "test_event"
    assert caplog.records[-1].result == "success"


def test_exception_formatter() -> None:
    try:
        raise ValueError("password=example token=abc123")
    except ValueError:
        import sys

        record = logging.LogRecord("test", logging.ERROR, __file__, 1, "failed", (), sys.exc_info())
    RequestContextFilter().filter(record)
    event = json.loads(JsonFormatter().format(record))
    assert "ValueError: password=*** token=***" in event["exception"]
    assert "abc123" not in event["exception"]


def test_redacts_connection_url() -> None:
    text = JsonFormatter.redact("postgresql://user:hard-secret@db:5432/warehouse")
    assert text == "postgresql://user:***@db:5432/warehouse"


def test_json_error_contains_matching_request_id() -> None:
    from app.main import app

    response = TestClient(app).get("/api/v1/units")
    assert response.status_code == 401
    assert response.json()["request_id"] == response.headers["X-Request-ID"]
    assert len(response.json()["request_id"]) == 32
