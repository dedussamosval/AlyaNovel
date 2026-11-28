import asyncio
import os
import re
import sys
import logging
from datetime import datetime
from zoneinfo import ZoneInfo
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import quote
from dotenv import load_dotenv
load_dotenv()

from http import HTTPStatus
from sqlite3 import IntegrityError
from fastapi import (Depends, FastAPI, File, Form, Header, Query, HTTPException, Request, UploadFile)
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.exception_handlers import http_exception_handler as DHEH   # default http exception handler
from fastapi.exception_handlers import request_validation_exception_handler as DVEH   # default validation exception handler
from starlette.middleware.sessions import SessionMiddleware
from starlette.exceptions import HTTPException as StarletteHTTPException

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from common import formats  # noqa: E402
from server import db  # noqa: E402
from server import images as imgmod  # noqa: E402
from server import push  # noqa: E402
from server import search  # noqa: E402
from server import security # noqa: E402

log = logging.getLogger("AlyaNovel")


SECRET_KEY = os.environ.get("SECRET_KEY", "change-me")
APP_VERSION = os.environ.get("APP_LATEST_VERSION", "0.1.0")
APP_DOWNLOAD_URL = os.environ.get("APP_DOWNLOAD_URL", "")
APK_DIR = Path(os.environ["APK_PATH"]).expanduser() if os.environ.get("APK_PATH") else None # путь к APK на сервере — тогда /download отдаёт его сам
PUBLIC_URL = os.environ.get("PUBLIC_URL", "").rstrip("/")  # https://домен — для ссылки на APK в проверке обновлений
MTX_PART_BYTES = int(os.environ.get("MTX_PART_KB", "32")) * 1024  # вес одной части текста в .mtx
AUTH_TTL = 600
PUBLISH_TZ = ZoneInfo(os.environ.get("PUBLISH_TZ", "Europe/Moscow"))

NOTICE_VERSION_RE = re.compile(r"^\d+(\.\d+){0,3}(-[A-Za-z0-9.]+)?$")   # 0.2.14 / 0.2.14-beta

templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))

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

def read_app_version() -> str | None:
    if APK_DIR is None:
        return None
    try:
        version = (APK_DIR / "version.txt").read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return None

    return version

def parse_publish_at(value: str) -> int | None:
    """'2026-11-10T18:00' из datetime-local → unix. Пусто / в прошлом / мусор → None (публикуем сразу)."""
    if not value:
        return None
    try:
        ts = int(datetime.fromisoformat(value).replace(tzinfo=PUBLISH_TZ).timestamp())
    except ValueError:
        return None
    return ts if ts > db.now() else None

async def publish_scheduler():
    """Раз в 30 с: наступило время отложенной главы → один раз шлём пуш."""
    while True:
        try:
            with db.conn() as c:
                due = c.execute(
                    "SELECT c.id, c.type, c.number, c.title, c.created, v.kind, v.number AS volume "
                    "FROM chapters c JOIN volumes v ON v.id=c.volume_id "
                    "WHERE c.notified=0 AND c.publish_at<=?", (db.now(),)).fetchall()
            for r in due:
                with db.conn() as c:   # «захват»: даже при двух процессах пуш уйдёт один раз
                    claimed = c.execute("UPDATE chapters SET notified=1 WHERE id=? AND notified=0",
                                        (r["id"],)).rowcount
                if claimed and push.enabled():
                    await push.notify_new_chapter(chapter_id=r["id"], kind=r["kind"], volume=r["volume"],
                                                  number=r["number"], title=r["title"], created=r["created"],
                                                  chapter_type=r["type"])
                    log.info("Отложенная глава #%s опубликована", r["id"])
        except Exception as e:
            log.exception("scheduler error: %s", e)
        await asyncio.sleep(30)


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not SECRET_KEY or SECRET_KEY == "change-me":
        raise RuntimeError("Задайте SECRET_KEY в переменных окружения. "
                            "Получить ключ: python -c \"import secrets; print(secrets.token_hex(32))\"")
    db.init()
    with db.conn() as c:
        if search.ensure(c):
            n, chars = search.reindex_all(c, db.chapter_file_path)
            log.info(f"FTS5 Search Engine - индексировано {n} глав, {chars} символов")
        search.prune(c)
    tasks = [asyncio.create_task(publish_scheduler())]
    log.info("DENZA FARADENZA, SERVER WORKAET")   # просто забейте и не смотрите сюда
    yield
    for task in tasks:
        task.cancel()

    await asyncio.gather(*tasks, return_exceptions=True)
    log.info("SERVER OFF")


app = FastAPI(title="AlyaNovel", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(Path(__file__).parent / "static")), name="static")
app.add_middleware(SessionMiddleware, secret_key=SECRET_KEY, same_site="strict",
                   https_only=os.environ.get("HTTPS_ONLY", "0") == "1", max_age=8 * 3600)
app.middleware("http")(security.guard)


# ───────────── Публичный API ─────────────
@app.get("/api/{kind}/volumes")
def list_volumes(kind: str):
    if kind not in ("manga", "ranobe"):
        raise HTTPException(404)
    with db.conn() as c:
        vols = c.execute("SELECT * FROM volumes WHERE kind=? ORDER BY number", (kind,)).fetchall()
        out = []
        for v in vols:
            chs = c.execute("SELECT id, type, number, title, fmt, size, created FROM chapters "
            f"WHERE volume_id=? AND {db.VISIBLE_SQL} ORDER BY {db.ORDER_SQL}", (v["id"],)).fetchall()
            if chs:  # пустые тома клиенту не показываем
                out.append({"id": v["id"], "number": v["number"], "title": v["title"],
                            "chapters": [dict(ch) for ch in chs]})
    return out


@app.get("/api/chapters/{chapter_id}/file")
def chapter_file(chapter_id: int):
    with db.conn() as c:
        row = c.execute("SELECT c.fmt, c.path, c.type, c.number, v.kind, v.number AS volume "
                "FROM chapters c JOIN volumes v ON v.id=c.volume_id "
                f"WHERE c.id=? AND {db.VISIBLE_SQL}", (chapter_id,)).fetchone()
    if not row:
        raise HTTPException(404)
    try:
        full = db.chapter_file_path(row["path"])
    except ValueError:
        raise HTTPException(404)
    if not os.path.exists(full):
        log.error("Файл главы #%s отсутствует на диске: %s", chapter_id, full)
        raise HTTPException(404, "Файл главы не найден на диске")
    code = formats.chapter_code(row["kind"], row["volume"], row["type"], row["number"])  # R01-P, R01-C03, R01-A02…
    return FileResponse(full, media_type="application/octet-stream", filename=f"{code}.{row['fmt']}", headers={"X-Accel-Buffering": "no"})

@app.get("/api/search")
def api_search(q: str = Query("", max_length=100),
               offset: int = Query(0, ge=0, le=2000),
               volumes: str = Query("", max_length=200)):
    limit = 30
    # «1,3» -> [1, 3]; мусор молча отбрасывается, не больше 50 томов
    vols = [int(v) for v in volumes.split(",") if v.strip().isdecimal() and len(v.strip()) <= 6][:50]
    with db.conn() as c:
        items = search.search(c, q, limit + 1, offset, vols)
    return {"items": items[:limit], "next": offset + limit if len(items) > limit else 0}

@app.get("/api/app-version")
def app_version():
    release = apk_file()
    latest = read_app_version() or APP_VERSION
    url = f"{PUBLIC_URL}/download" if release and PUBLIC_URL else ""
    return {"latest": latest, "url": url}


@app.get("/api/latest")
def latest(since: int = 0):
    """Для уведомлений о новых главах."""
    with db.conn() as c:
        rows = c.execute("SELECT c.id, c.type, c.number, c.title, c.created, v.kind, v.number AS volume "
                 "FROM chapters c JOIN volumes v ON v.id=c.volume_id "
                 f"WHERE c.created>? AND {db.VISIBLE_SQL} ORDER BY c.created", (since,)).fetchall()
    return [dict(r) for r in rows]

@app.get("/api/notices")
def api_notices(after: int = 0, limit: int = 5):
    limit = max(1, min(limit, 50))
    with db.conn() as c:
        rows = c.execute("SELECT id, kind, version, title, body, created FROM notices "
                         "WHERE id>? ORDER BY id DESC LIMIT ?", (after, limit)).fetchall()
        top = c.execute("SELECT COALESCE(MAX(id), 0) FROM notices").fetchone()[0]
    return {"top": top,
            "url": f"{PUBLIC_URL}/download" if apk_file() and PUBLIC_URL else "",
            "items": [dict(r) for r in reversed(rows)]}


# ───────────── Сайт администратора ─────────────
def need_admin(request: Request):
    if not request.session.get("admin"):
        raise HTTPException(303, headers={"Location": "/admin/login"})


@app.get("/admin/login", response_class=HTMLResponse)
def login_page(request: Request):
    if request.session.get("admin"):
        return RedirectResponse("/admin", status_code=303)
    return templates.TemplateResponse(request, "login.html", {"error": None})


@app.post("/admin/login")
def login(request: Request, login: str = Form(), password: str = Form()):
    ip = security.client_ip(request)
    with db.conn() as c:
        row = c.execute("SELECT pwhash FROM admins WHERE login=?", (login,)).fetchone()
    if not row or not db.check_pw(password, row["pwhash"]):
        log.warning("Неудачный вход в админку: login=%r ip=%s", login[:64], ip)
        return templates.TemplateResponse(request, "login.html", {"error": "Неверный логин или пароль"}, 401)
    request.session["admin"] = login
    log.info("Вход в админку: login=%r ip=%s", login, ip)
    return RedirectResponse("/admin", 303)


@app.post("/admin/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/admin/login", 303)


@app.get("/admin", response_class=HTMLResponse, dependencies=[Depends(need_admin)])
def admin_home(request: Request, msg: str = ""):
    with db.conn() as c:
        vols = [dict(v) for v in c.execute("SELECT * FROM volumes ORDER BY kind, number")]
        for v in vols:
            v["chapters"] = [dict(r) for r in c.execute(
                f"SELECT id, type, number, title, fmt, size, publish_at FROM chapters WHERE volume_id=? ORDER BY {db.ORDER_SQL}", (v["id"],))]
            for r in v["chapters"]:
                r["code"] = formats.chapter_code(v["kind"], v["number"], r["type"], r["number"])
                r["scheduled"] = bool(r["publish_at"] and r["publish_at"] > db.now())
                r["when"] = (datetime.fromtimestamp(r["publish_at"], PUBLISH_TZ).strftime("%d.%m %H:%M")
                    if r["scheduled"] else "")

        notices = [dict(r) for r in c.execute(
        "SELECT id, kind, version, title, created, push_ok FROM notices ORDER BY id DESC LIMIT 20")]
        for n in notices:
            n["when"] = datetime.fromtimestamp(n["created"], PUBLISH_TZ).strftime("%d.%m.%Y %H:%M")
    return templates.TemplateResponse(request, "admin.html", {"vols": vols, "msg": msg, "publish_tz": PUBLISH_TZ.key, 
                                                              "server_now": datetime.now(PUBLISH_TZ).strftime("%Y-%m-%dT%H:%M"), 
                                                              "notices": notices, "app_version": read_app_version() or APP_VERSION})

@app.get("/admin/settings", response_class=HTMLResponse,
         dependencies=[Depends(need_admin)])
def admin_settings(request: Request):
    return templates.TemplateResponse(request, "settings.html", {"error": None})


@app.post("/admin/settings", response_class=HTMLResponse, dependencies=[Depends(need_admin)])
def admin_settings_update(request: Request, current_password: str = Form(), new_login: str = Form(""), new_password: str = Form(""), new_password_confirm: str = Form("")):
    current_login = request.session.get("admin")
    new_login = new_login.strip()

    with db.conn() as c:
        admin = c.execute(
            "SELECT id, login, pwhash FROM admins WHERE login=?",
            (current_login,),
        ).fetchone()

        if not admin or not db.check_pw(current_password, admin["pwhash"]):
            error = "Текущий пароль указан неверно."
            return templates.TemplateResponse(
                request, "settings.html", {"error": error}, status_code=400
            )

        if new_login and len(new_login) > 64:
            return templates.TemplateResponse(
                request, "settings.html",
                {"error": "Логин не должен превышать 64 символа."},
                status_code=400,
            )

        if new_password and len(new_password) < 12:
            return templates.TemplateResponse(
                request, "settings.html",
                {"error": "Новый пароль должен содержать не менее 12 символов."},
                status_code=400,
            )

        if new_password != new_password_confirm:
            return templates.TemplateResponse(
                request, "settings.html",
                {"error": "Новые пароли не совпадают."},
                status_code=400,
            )

        updated_login = new_login or current_login
        updated_hash = (
            db.hash_pw(new_password)
            if new_password
            else admin["pwhash"]
        )

        if updated_login == current_login and not new_password:
            return templates.TemplateResponse(
                request, "settings.html",
                {"error": "Нет изменений для сохранения."},
                status_code=400,
            )

        try:
            c.execute(
                "UPDATE admins SET login=?, pwhash=? WHERE id=?",
                (updated_login, updated_hash, admin["id"]),
            )
            log.info("Админ %r изменил настройки (логин → %r, пароль изменён: %s)",
             current_login, updated_login, bool(new_password))
        except IntegrityError:
            return templates.TemplateResponse(
                request, "settings.html",
                {"error": "Такой логин уже занят."},
                status_code=400,
            )

    # Чтобы текущий администратор остался в системе после смены логина.
    request.session["admin"] = updated_login
    return RedirectResponse("/admin?msg=Настройки+сохранены", status_code=303)


@app.post("/admin/volumes", dependencies=[Depends(need_admin)])
def volume_create(kind: str = Form(), number: int = Form(), title: str = Form("")):
    with db.conn() as c:
        c.execute("INSERT OR IGNORE INTO volumes(kind, number, title) VALUES(?,?,?)", (kind, number, title))
        log.info("Том создан: %s №%s", kind, number)
    return RedirectResponse("/admin", 303)


@app.post("/admin/volumes/{vid}/delete", dependencies=[Depends(need_admin)])
def volume_delete(vid: int):
    with db.conn() as c:
        paths = [r["path"] for r in c.execute("SELECT path FROM chapters WHERE volume_id=?", (vid,))]
        ids = [r["id"] for r in c.execute("SELECT id FROM chapters WHERE volume_id=?", (vid,))]
        c.execute("DELETE FROM volumes WHERE id=?", (vid,))
        for i in ids:
            search.remove(c, i)
    db.delete_chapter_files(paths)
    log.info("Том #%s удалён, глав удалено: %d", vid, len(ids))
    return RedirectResponse("/admin?msg=Том+удалён", 303)


@app.post("/admin/chapters", dependencies=[Depends(need_admin)])
async def chapter_create(volume_id: int = Form(), number: str = Form(""), chapter_type: str = Form("chapter"),
                         title: str = Form(""), text: str = Form(""), direction: str = Form("rtl"),
                         publish_at: str = Form(""), silent: str = Form(""), images: list[UploadFile] = File(default=[])):
    ts = parse_publish_at(publish_at)
    quiet = bool(silent)   
    with db.conn() as c:
        vol = c.execute("SELECT * FROM volumes WHERE id=?", (volume_id,)).fetchone()
    if not vol:
        raise HTTPException(404, "Нет такого тома")
    try:
        # у пролога и эпилога номера нет (0), у глав и экстра — от 1; проверяем до скачивания картинок
        number = formats.normalize_number(chapter_type, number)
        if vol["kind"] == "ranobe":
            # ссылки на картинки (postimg.cc и др.) скачиваются сюда и упаковываются в .mtx
            text, pics = await imgmod.embed_images(text)
            blob = formats.build_mtx(text, title=title, volume=vol["number"], chapter=number,
                                     max_part_bytes=MTX_PART_BYTES, images=pics, chapter_type=chapter_type)
            fmt = "mtx"
        else:
            files = [await f.read() for f in images if f.filename]
            blob = formats.build_mpx(files, title=title, volume=vol["number"], chapter=number,
                                     direction=direction, chapter_type=chapter_type)
            fmt = "mpx"
    except formats.FormatError as e:
        log.warning("Ошибка формата главы: %s", e)
        return RedirectResponse(f"/admin?msg={quote(str(e)[:300])}", 303)
    new_path = db.write_chapter_file(blob, fmt, type=chapter_type, volume=vol["number"], chapter=number)
    with db.conn() as c:
        old = c.execute("SELECT path FROM chapters WHERE volume_id=? AND type=? AND number=?",
                        (volume_id, chapter_type, number)).fetchone()
        # created при замене не меняем (правка опечатки это не «новая глава»), кроме переноса ещё не вышедшей главы (для уведомлений)
        c.execute(
            "INSERT INTO chapters(volume_id, type, number, title, fmt, path, size, created, publish_at, notified) "
            "VALUES(?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(volume_id, type, number) DO UPDATE SET title=excluded.title, fmt=excluded.fmt, "
            "path=excluded.path, size=excluded.size, "
            "created=CASE WHEN excluded.publish_at IS NOT NULL AND notified=0 THEN excluded.publish_at ELSE created END, "
            "publish_at=COALESCE(excluded.publish_at, publish_at), "
            "notified=CASE WHEN ? THEN 1 ELSE notified END",
            (volume_id, chapter_type, number, title, fmt, new_path, len(blob),
             ts or db.now(), ts, 1 if quiet else (0 if (ts and not old) else 1),
             1 if quiet else 0))
        saved = c.execute("SELECT id, created FROM chapters WHERE volume_id=? AND type=? AND number=?",
                          (volume_id, chapter_type, number)).fetchone()
        if fmt == "mtx":
            chars = search.reindex(c, saved["id"], blob)
            log.info(f"FTS5 Search Engine - индексировано {chars} символов")

        log.info("Глава сохранена: том %s, тип=%s, №%s, fmt=%s, %d байт, отложена=%s",
         vol["number"], chapter_type, number, fmt, len(blob), bool(ts))
        
    if old and old["path"] != new_path:  # главу заменили — старый файл больше не нужен
        db.delete_chapter_files([old["path"]])
    elif push.enabled() and not ts and not quiet:  # новая глава, без отложенной публикации — мгновенное уведомление всем подписанным устройствам (в фоне), если не задан параметр тихой публикации
        push.fire_and_forget(push.notify_new_chapter(
            chapter_id=saved["id"], kind=vol["kind"], volume=vol["number"], number=number,
            title=title, created=saved["created"], chapter_type=chapter_type))
    return RedirectResponse("/admin?msg=Глава+сохранена", 303)


@app.post("/admin/chapters/{cid}/delete", dependencies=[Depends(need_admin)])
def chapter_delete(cid: int):
    with db.conn() as c:
        row = c.execute("SELECT path FROM chapters WHERE id=?", (cid,)).fetchone()
        c.execute("DELETE FROM chapters WHERE id=?", (cid,))
        search.remove(c, cid)
    if row:
        db.delete_chapter_files([row["path"]])
    log.info("Глава #%s удалена", cid)
    return RedirectResponse("/admin?msg=Глава+удалена", 303)

@app.post("/admin/chapters/{cid}/publish-now", dependencies=[Depends(need_admin)])
def chapter_publish_now(cid: int):
    t = db.now()
    with db.conn() as c:
        c.execute("UPDATE chapters SET publish_at=?, created=? WHERE id=? AND publish_at>?", (t, t, cid, t))
    return RedirectResponse("/admin?msg=Опубликовано", 303)

@app.post("/admin/notices", dependencies=[Depends(need_admin)])
async def notice_send(kind: str = Form(), version: str = Form(""), title: str = Form(""), body: str = Form("")):
    kind, version, title, body = kind.strip(), version.strip(), title.strip()[:100], body.strip()[:4000]

    def back(msg: str):
        return RedirectResponse(f"/admin?msg={quote(msg)}", 303)

    if kind == "changelog":
        if not NOTICE_VERSION_RE.match(version):
            return back("Укажите версию в формате 0.2.14 или 0.2.14-beta")
        if not body:
            return back("Добавьте описание обновления")
        title = "Доступна новая версия"
    elif kind == "important":
        if not title:
            return back("Укажите заголовок")
        version = ""
    else:
        raise HTTPException(400)

    with db.conn() as c:
        nid = c.execute("INSERT INTO notices(kind, version, title, body, created) VALUES(?,?,?,?,?)",
                        (kind, version, title, body, db.now())).lastrowid
    if not push.enabled():
        log.warning("Push для объявления #%s не отправлен", nid)
        return back("Сохранено. Push отключён (нет FCM_SERVICE_ACCOUNT) — увидят при запуске приложения")
    if await push.notify_notice(notice_id=nid, kind=kind, version=version, title=title, body=body):
        with db.conn() as c:
            c.execute("UPDATE notices SET push_ok=1 WHERE id=?", (nid,))
            log.info("Уведомление #%s (%s) сохранено", nid, kind)
        return back("Уведомление отправлено")
    log.warning("Push для объявления #%s не отправлен", nid)
    return back("Сохранено, но push не ушёл (см. лог сервера). Увидят при запуске приложения")


@app.post("/admin/notices/{nid}/delete", dependencies=[Depends(need_admin)])
def notice_delete(nid: int):
    with db.conn() as c:
        c.execute("DELETE FROM notices WHERE id=?", (nid,))
    return RedirectResponse("/admin?msg=Объявление+удалено", 303)


# ───────────── Публичные страницы ─────────────
LEGAL_DIR = Path(__file__).parent / "legal"
LEGAL = {"tos": "Пользовательское соглашение", "privacy": "Политика конфиденциальности"}


def apk_file() -> tuple[str, Path] | None:
    version = read_app_version()
    if APK_DIR is None or version is None:
        return None

    apk = APK_DIR / f"alyanovel-v.{version}-release.apk"
    return (version, apk) if apk.is_file() else None


@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    return templates.TemplateResponse(request, "index.html",
                                      {"has_download": apk_file() is not None})


@app.get("/download")
def download():
    release = apk_file()
    if release:
        _, apk = release
        return FileResponse(
            apk,
            media_type="application/vnd.android.package-archive",
            filename=apk.name,
        )
    raise HTTPException(404, "Файл приложения пока не загружен")


def legal_page(request: Request, key: str):
    import markdown  # импорт здесь: нужен только этим страницам
    text = (LEGAL_DIR / f"{key}.md").read_text(encoding="utf-8")
    html = markdown.markdown(text, extensions=["sane_lists"])
    return templates.TemplateResponse(request, "legal.html", {"title": LEGAL[key], "content": html})


@app.get("/tos", response_class=HTMLResponse)
def tos(request: Request):
    return legal_page(request, "tos")


@app.get("/privacy", response_class=HTMLResponse)
def privacy(request: Request):
    return legal_page(request, "privacy")


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    if is_api(request):   # приложению — всегда JSON, а не HTML-страница
        return JSONResponse({"detail": api_detail(exc)}, status_code=exc.status_code,
                            headers=getattr(exc, "headers", None))
    if exc.status_code == 404:
        return templates.TemplateResponse(request=request, name="notfound.html", status_code=404)
    return await DHEH(request, exc)


@app.exception_handler(RequestValidationError)
async def validation_handler(request: Request, exc: RequestValidationError):
    if is_api(request):   # 422 со списком ошибок приложению ни к чему
        return JSONResponse({"detail": "Некорректные параметры запроса"}, status_code=422)
    return await DVEH(request, exc)


@app.exception_handler(Exception)
async def unhandled_handler(request: Request, exc: Exception):
    log.error("Необработанная ошибка: %s %s -> %s", request.method, request.url.path, type(exc).__name__)
    # трассировку всё равно напишет uvicorn: Starlette после ответа пробрасывает исключение дальше
    if is_api(request):
        return JSONResponse({"detail": "Внутренняя ошибка сервера"}, status_code=500)
    return HTMLResponse("<h1>Ошибка сервера</h1><p>Попробуйте позже.</p>", status_code=500)