import re
from datetime import datetime
from sqlite3 import IntegrityError
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Path, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile as FormUploadFile

from common import formats
from server import db, images as imgmod, manga_uploads, push, search, security
from server.web_config import APP_VERSION, MTX_PART_BYTES, PUBLISH_TZ, log, read_app_version, templates


router = APIRouter()
NOTICE_VERSION_RE = re.compile(r"^\d+(\.\d+){0,3}(-[A-Za-z0-9.]+)?$")


def parse_publish_at(value: str) -> int | None:
    """'2026-11-10T18:00' из datetime-local → unix. Пусто / в прошлом / мусор → None (публикуем сразу)."""
    if not value:
        return None
    try:
        ts = int(datetime.fromisoformat(value).replace(tzinfo=PUBLISH_TZ).timestamp())
    except ValueError:
        return None
    return ts if ts > db.now() else None


def need_admin(request: Request):
    if not request.session.get("admin"):
        raise HTTPException(303, headers={"Location": "/admin/login"})


@router.get("/admin/login", response_class=HTMLResponse)
def login_page(request: Request):
    if request.session.get("admin"):
        return RedirectResponse("/admin", status_code=303)
    return templates.TemplateResponse(request, "login.html", {"error": None})


@router.post("/admin/login")
def login(request: Request, login: str = Form(), password: str = Form()):
    ip = security.client_ip(request)
    wait = security.check_admin_login(ip)
    if wait:
        return templates.TemplateResponse(
            request, "login.html", {"error": f"Слишком много попыток. Повторите через {wait} сек."},
            status_code=429, headers={"Retry-After": str(wait)},
        )
    with db.conn() as c:
        row = c.execute("SELECT pwhash FROM admins WHERE login=?", (login,)).fetchone()
    if not row or not db.check_pw(password, row["pwhash"]):
        log.warning("Неудачный вход в админку: login=%r ip=%s", login[:64], ip)
        return templates.TemplateResponse(request, "login.html", {"error": "Неверный логин или пароль"}, 401)
    security.reset_admin_login(ip)
    request.session["admin"] = login
    log.info("Вход в админку: login=%r ip=%s", login, ip)
    return RedirectResponse("/admin", 303)


@router.post("/admin/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/admin/login", 303)


@router.get("/admin", response_class=HTMLResponse, dependencies=[Depends(need_admin)])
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

@router.get("/admin/settings", response_class=HTMLResponse,
         dependencies=[Depends(need_admin)])
def admin_settings(request: Request):
    return templates.TemplateResponse(request, "settings.html", {"error": None})


@router.post("/admin/settings", response_class=HTMLResponse, dependencies=[Depends(need_admin)])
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


@router.post("/admin/volumes", dependencies=[Depends(need_admin)])
def volume_create(kind: str = Form(), number: int = Form(), title: str = Form("")):
    with db.conn() as c:
        c.execute("INSERT OR IGNORE INTO volumes(kind, number, title) VALUES(?,?,?)", (kind, number, title))
        log.info("Том создан: %s №%s", kind, number)
    return RedirectResponse("/admin", 303)


@router.post("/admin/volumes/{vid}/delete", dependencies=[Depends(need_admin)])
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


@router.put("/admin/manga-uploads/{upload_id}/{page}", dependencies=[Depends(need_admin)],
            status_code=204)
async def manga_page_upload(request: Request, upload_id: UUID, page: int = Path(ge=1, lt=formats.MAX_PAGES)):
    # Проверяем сессию до чтения тела, затем принимаем ровно один файл.
    async with request.form(max_files=1, max_fields=0) as form:
        image = form.get("image")
        if not isinstance(image, FormUploadFile):
            raise HTTPException(422, "Приложите файл страницы манги")
        await run_in_threadpool(manga_uploads.save_page, request.session["admin"], upload_id, page, image)
    return Response(status_code=204)


@router.post("/admin/chapters", dependencies=[Depends(need_admin)])
async def chapter_create(request: Request, volume_id: int = Form(), number: str = Form(""), chapter_type: str = Form("chapter"),
                         title: str = Form(""), text: str = Form(""), direction: str = Form("rtl"),
                         publish_at: str = Form(""), silent: str = Form(""), images: list[UploadFile] = File(default=[]),
                         upload_id: UUID | None = Form(None),
                         page_count: int = Form(0, ge=0, le=formats.MAX_PAGES)):
    ts = parse_publish_at(publish_at)
    quiet = bool(silent)
    with db.conn() as c:
        vol = c.execute("SELECT * FROM volumes WHERE id=?", (volume_id,)).fetchone()
    if not vol:
        raise HTTPException(404, "Нет такого тома")
    if upload_id is not None and (vol["kind"] != "manga" or page_count < 1 or len(images) != 1):
        raise HTTPException(422, "Укажите число страниц и приложите последнюю страницу манги")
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
            if upload_id is None:
                files = [await f.read() for f in images if f.filename]
                blob = formats.build_mpx(files, title=title, volume=vol["number"], chapter=number,
                                         direction=direction, chapter_type=chapter_type)
            else:
                blob = await run_in_threadpool(
                    manga_uploads.build_mpx, request.session["admin"], upload_id, page_count, images[0],
                    title=title, volume=vol["number"], chapter=number,
                    direction=direction, chapter_type=chapter_type,
                )
            fmt = "mpx"
    except formats.FormatError as e:
        log.warning("Ошибка формата главы: %s", e)
        if upload_id is not None:
            raise HTTPException(422, str(e)) from e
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
    if upload_id is not None:
        await run_in_threadpool(manga_uploads.discard, request.session["admin"], upload_id)
        return {"redirect": "/admin?msg=Глава+сохранена"}
    return RedirectResponse("/admin?msg=Глава+сохранена", 303)


@router.post("/admin/chapters/{cid}/delete", dependencies=[Depends(need_admin)])
def chapter_delete(cid: int):
    with db.conn() as c:
        row = c.execute("SELECT path FROM chapters WHERE id=?", (cid,)).fetchone()
        c.execute("DELETE FROM chapters WHERE id=?", (cid,))
        search.remove(c, cid)
    if row:
        db.delete_chapter_files([row["path"]])
    log.info("Глава #%s удалена", cid)
    return RedirectResponse("/admin?msg=Глава+удалена", 303)

@router.post("/admin/chapters/{cid}/publish-now", dependencies=[Depends(need_admin)])
def chapter_publish_now(cid: int):
    t = db.now()
    with db.conn() as c:
        c.execute("UPDATE chapters SET publish_at=?, created=? WHERE id=? AND publish_at>?", (t, t, cid, t))
    return RedirectResponse("/admin?msg=Опубликовано", 303)

@router.post("/admin/notices", dependencies=[Depends(need_admin)])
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


@router.post("/admin/notices/{nid}/delete", dependencies=[Depends(need_admin)])
def notice_delete(nid: int):
    with db.conn() as c:
        c.execute("DELETE FROM notices WHERE id=?", (nid,))
    return RedirectResponse("/admin?msg=Объявление+удалено", 303)
