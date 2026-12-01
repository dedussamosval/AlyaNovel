from http import HTTPStatus

from fastapi.exception_handlers import http_exception_handler as DHEH
from fastapi.exception_handlers import request_validation_exception_handler as DVEH
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.requests import Request

from server.web_config import log, templates



HTTP_DETAIL = {400: "Некорректный запрос", 403: "Вам запрещено переходить сюда", 404: "Не найдено", 405: "Метод не поддерживается",
             413: "Размер запроса слишком велик", 429: "Слишком много запросов", 500: "Внутренняя ошибка сервера", 501: "Сервер не поддерживает данный функционал",
            502: "Ошибка шлюза", 503: "Сервис временно недоступен", 504: "Время ожидания ответа шлюза истекло", 505: "Версия HTTP не поддерживается",}


def is_api(request: Request) -> bool:
    return request.url.path.startswith("/api/")

def api_detail(exc: StarletteHTTPException) -> str:
    detail = exc.detail if isinstance(exc.detail, str) else ""
    try:
        phrase = HTTPStatus(exc.status_code).phrase
    except ValueError:
        phrase = ""
    if not detail or detail == phrase:
        detail = HTTP_DETAIL.get(exc.status_code, "Ошибка запроса")
    return detail


async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    if is_api(request):   # приложению — всегда JSON, а не HTML-страница
        return JSONResponse({"detail": api_detail(exc)}, status_code=exc.status_code,
                            headers=getattr(exc, "headers", None))
    if exc.status_code == 404:
        return templates.TemplateResponse(request=request, name="notfound.html", status_code=404)
    return await DHEH(request, exc)


async def validation_handler(request: Request, exc: RequestValidationError):
    if is_api(request):   # 422 со списком ошибок приложению ни к чему
        return JSONResponse({"detail": "Некорректные параметры запроса"}, status_code=422)
    return await DVEH(request, exc)


async def unhandled_handler(request: Request, exc: Exception):
    log.error("Необработанная ошибка: %s %s -> %s", request.method, request.url.path, type(exc).__name__)
    # трассировку всё равно напишет uvicorn: Starlette после ответа пробрасывает исключение дальше
    if is_api(request):
        return JSONResponse({"detail": "Внутренняя ошибка сервера"}, status_code=500)
    return HTMLResponse("<h1>Ошибка сервера</h1><p>Попробуйте позже.</p>", status_code=500)
