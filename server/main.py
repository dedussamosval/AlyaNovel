import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.sessions import SessionMiddleware

# uvicorn main:app запускается из server, а common лежит рядом с server.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
load_dotenv()

from server import security  # noqa: E402
from server.lifecycle import lifespan  # noqa: E402
from server.web_config import SECRET_KEY, SERVER_DIR  # noqa: E402
from server.routes import admin_routes, api_routes, site_routes
from server.web_errors import http_exception_handler, unhandled_handler, validation_handler  # noqa: E402

app = FastAPI(title="AlyaNovel", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(SERVER_DIR / "static")), name="static")
app.add_middleware(SessionMiddleware, secret_key=SECRET_KEY, same_site="strict",
                   https_only=os.environ.get("HTTPS_ONLY", "0") == "1", max_age=8 * 3600)
app.middleware("http")(security.guard)

app.include_router(api_routes.router)
app.include_router(admin_routes.router)
app.include_router(site_routes.router)

app.add_exception_handler(StarletteHTTPException, http_exception_handler)
app.add_exception_handler(RequestValidationError, validation_handler)
app.add_exception_handler(Exception, unhandled_handler)
