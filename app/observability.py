"""Структурированные журналы и метрики Prometheus приложения."""

from __future__ import annotations

import json
import logging
import re
import time
import uuid
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import Response
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    Info,
    generate_latest,
)

REQUEST_ID = ContextVar("request_id", default="-")
LOG_CONFIG = str(Path(__file__).with_name("uvicorn-logging.json"))


class RequestContextFilter(logging.Filter):
    """Добавляет безопасные значения по умолчанию записям без HTTP-контекста."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = getattr(record, "request_id", REQUEST_ID.get())
        for name in ("event_type", "operation", "result", "status", "duration_ms"):
            if not hasattr(record, name):
                setattr(record, name, "-")
        return True


class JsonFormatter(logging.Formatter):
    """JSON без тел запросов, заголовков, cookies и параметров подключения."""

    @staticmethod
    def redact(value: str) -> str:
        value = re.sub(r"(\w+://[^:/\s]+:)[^@\s]+@", r"\1***@", value)
        return re.sub(
            r"(?i)(password|token|secret|authorization)(\s*[=:]\s*)([^\s,;]+)",
            r"\1\2***",
            value,
        )

    def format(self, record: logging.LogRecord) -> str:
        event = {
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "event": record.event_type,
            "operation": record.operation,
            "result": record.result,
            "request_id": record.request_id,
            "message": self.redact(record.getMessage()),
        }
        if record.status != "-":
            event["status"] = record.status
        if record.duration_ms != "-":
            event["duration_ms"] = record.duration_ms
        if record.exc_info:
            event["exception"] = self.redact(self.formatException(record.exc_info))
        return json.dumps(event, ensure_ascii=False, default=str)


class Metrics:
    """Метрики с независимым реестром — это также упрощает изолированные тесты."""

    def __init__(self, registry: CollectorRegistry | None = None) -> None:
        self.registry = registry or CollectorRegistry()
        self.requests = Counter(
            "warehouse_http_requests_total",
            "HTTP-запросы приложения",
            ["method", "operation", "status"],
            registry=self.registry,
        )
        self.errors = Counter(
            "warehouse_http_errors_total",
            "Ошибки HTTP 5xx",
            ["method", "operation", "status"],
            registry=self.registry,
        )
        self.duration = Histogram(
            "warehouse_http_request_duration_seconds",
            "Время обработки HTTP-запроса",
            ["method", "operation"],
            registry=self.registry,
        )
        self.ready = Gauge("warehouse_app_ready", "Приложение готово", registry=self.registry)
        self.database = Gauge(
            "warehouse_database_up", "База данных доступна", registry=self.registry
        )
        self.receipts = Counter(
            "warehouse_receipts_created_total",
            "Успешно созданные поступления",
            ["interface"],
            registry=self.registry,
        )
        self.build = Info("warehouse_build", "Версия работающего образа", registry=self.registry)

    def observe(self, method: str, operation: str, status: int, duration: float) -> None:
        code = str(status)
        self.requests.labels(method, operation, code).inc()
        self.duration.labels(method, operation).observe(duration)
        if status >= 500:
            self.errors.labels(method, operation, code).inc()
        if method == "POST" and operation == "/api/v1/receipts" and status == 201:
            self.receipts.labels("api").inc()
        elif method == "POST" and operation == "/receipts" and status == 303:
            self.receipts.labels("web").inc()

    def render(self) -> bytes:
        return generate_latest(self.registry)


metrics = Metrics()
logger = logging.getLogger("warehouse")


def operation_name(request: Request) -> str:
    """Шаблон маршрута, а не raw URL: без секретов и лишней кардинальности метрик."""
    route = request.scope.get("route")
    return getattr(route, "path", "unmatched")


def install_observability(application: FastAPI, registry: Metrics = metrics) -> None:
    """Регистрирует middleware и служебный адрес метрик."""

    @application.middleware("http")
    async def observe(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        if request.url.path == "/metrics":
            return await call_next(request)
        started = time.perf_counter()
        request_id = uuid.uuid4().hex
        token = REQUEST_ID.set(request_id)
        request.state.request_id = request_id
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            response.headers["X-Request-ID"] = request_id
            return response
        finally:
            duration = time.perf_counter() - started
            operation = operation_name(request)
            registry.observe(request.method, operation, status, duration)
            logger.info(
                "HTTP request",
                extra={
                    "event_type": "http_request",
                    "operation": f"{request.method} {operation}",
                    "result": "success" if status < 500 else "error",
                    "request_id": request_id,
                    "status": status,
                    "duration_ms": round(duration * 1000, 3),
                },
            )
            REQUEST_ID.reset(token)

    @application.get("/metrics", include_in_schema=False)
    def prometheus_metrics() -> Response:
        return Response(registry.render(), media_type=CONTENT_TYPE_LATEST)


def set_database_state(available: bool) -> None:
    metrics.database.set(1 if available else 0)


def log_event(message: str, event: str, result: str = "success") -> None:
    logger.info(
        message,
        extra={"event_type": event, "operation": "application", "result": result},
    )
