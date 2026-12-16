"""Точка входа: сборка приложения, служебный адрес и обработка ошибок."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from app import db, observability, web
from app.api import router as api_router
from app.config import get_settings, hide_password, instance_id
from app.observability import install_observability, log_event, metrics
from app.rules import AppError
from app.web import router as web_router

logger = logging.getLogger("warehouse")
# журнал сервера uvicorn: его сообщения уровня INFO выводятся без дополнительной настройки
server_log = logging.getLogger("uvicorn.error")

VERSION = "0.1.0"
INSTANCE_HEADER = "X-Instance-Id"


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    if not db.is_configured():  # в тестах подключение настраивается заранее
        db.setup()
    server_log.info("Экземпляр %s запущен", instance_id())
    metrics.build.info(
        {"version": get_settings().app_version, "revision": get_settings().app_revision}
    )
    metrics.ready.set(1)
    log_event("Приложение запущено", "application_started")
    yield
    metrics.ready.set(0)
    # Сюда uvicorn приходит по SIGTERM (docker stop) после того, как перестал принимать
    # новые соединения и дождался завершения начатых запросов.
    db.dispose()
    server_log.info("Экземпляр %s остановлен, соединения с базой закрыты", instance_id())
    log_event("Приложение остановлено", "application_stopped")


app = FastAPI(
    title="Складской учёт",
    version=VERSION,
    description="Учёт материалов, поставщиков, единиц измерения и поступлений на склад.",
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url=None,
)
app.mount("/static", StaticFiles(directory=str(Path(__file__).parent / "static")), name="static")
app.include_router(api_router)
app.include_router(web_router)
install_observability(app)


@app.middleware("http")
async def add_instance_header(request: Request, call_next: Any) -> Response:
    """Каждый ответ сообщает, какой экземпляр приложения его сформировал."""
    response: Response = await call_next(request)
    response.headers[INSTANCE_HEADER] = instance_id()
    return response


@app.get("/healthz", tags=["Служебные"], summary="Проверка работоспособности")
def healthz() -> Response:
    """Состояние приложения, доступность базы данных и идентификатор экземпляра."""
    database_ok = db.database_is_available()
    observability.set_database_state(database_ok)
    return JSONResponse(
        {
            "status": "ok" if database_ok else "degraded",
            "version": VERSION,
            "database": "ok" if database_ok else "unavailable",
            "instance": instance_id(),
        },
        status_code=200 if database_ok else 503,
    )


@app.get("/version", tags=["Служебные"], summary="Версия работающего образа")
def version() -> dict[str, str]:
    """Версия и коммит сборки, которая сейчас работает (ЛР6, п. 8).

    Значения задаются образу при сборке (Dockerfile, ENV APP_VERSION/APP_REVISION);
    проверка релиза после развертывания сравнивает version с тегом образа.
    """
    settings = get_settings()
    return {
        "version": settings.app_version,
        "revision": settings.app_revision,
        "instance": instance_id(settings),
    }


def wants_json(request: Request) -> bool:
    """Программному интерфейсу отвечаем JSON, страницам — HTML."""
    return request.url.path.startswith(("/api/", "/healthz", "/version"))


def json_error(request: Request, payload: dict[str, Any], status_code: int) -> JSONResponse:
    """Связывает видимую ошибку API с журналом через тот же идентификатор запроса."""
    # Необработанное исключение возвращается ServerErrorMiddleware снаружи HTTP middleware,
    # поэтому заголовок нужно поставить здесь, а не только на обычном ответе.
    return JSONResponse(
        {**payload, "request_id": getattr(request.state, "request_id", "-")},
        status_code=status_code,
        headers={"X-Request-ID": getattr(request.state, "request_id", "-")},
    )


@app.exception_handler(AppError)
async def handle_app_error(request: Request, error: AppError) -> Response:
    """Ошибки предметной области: понятное сообщение вместо трассировки."""
    if wants_json(request):
        return json_error(request, error.payload(), error.status)
    if error.status == 401:
        return RedirectResponse("/login", status_code=303)
    return web.page(
        request,
        "error.html",
        status_code=error.status,
        status=error.status,
        error_message=error.message,
        rule=error.rule,
    )


@app.exception_handler(RequestValidationError)
async def handle_validation_error(request: Request, error: RequestValidationError) -> Response:
    """Некорректный запрос: перечисляем поля, которые не прошли проверку."""
    fields = [".".join(str(part) for part in item["loc"][1:]) for item in error.errors()]
    message = "Некорректные данные запроса: " + ", ".join(field for field in fields if field)
    if wants_json(request):
        return json_error(request, {"error": {"code": "BAD_REQUEST", "message": message}}, 422)
    return web.page(
        request, "error.html", status_code=422, status=422, error_message=message, rule=None
    )


@app.exception_handler(Exception)
async def handle_unexpected_error(request: Request, error: Exception) -> Response:
    """Непредвиденная ошибка: пользователю — общее сообщение, подробности — в журнал."""
    logger.exception(
        "Необработанная ошибка приложения",
        extra={
            "event_type": "unhandled_error",
            "operation": f"{request.method} {observability.operation_name(request)}",
            "result": "error",
        },
    )
    message = "Внутренняя ошибка приложения. Повторите операцию позднее."
    if wants_json(request):
        return json_error(request, {"error": {"code": "INTERNAL_ERROR", "message": message}}, 500)
    return web.page(
        request, "error.html", status_code=500, status=500, error_message=message, rule=None
    )


def main() -> Any:
    """Запуск сервера: make run."""
    import uvicorn

    settings = get_settings()
    print(f"База данных: {hide_password(settings.database_url)}")  # noqa: T201 — сообщение при запуске
    uvicorn.run(
        "app.main:app",
        host=settings.app_host,
        port=settings.app_port,
        reload=True,
        access_log=False,
        log_config=observability.LOG_CONFIG,
    )


if __name__ == "__main__":
    main()
