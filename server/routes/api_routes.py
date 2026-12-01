import os

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse

from common import formats
from server import db, search
from server.web_config import APP_VERSION, PUBLIC_URL, apk_file, log, read_app_version


router = APIRouter()


@router.get("/api/{kind}/volumes")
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


@router.get("/api/chapters/{chapter_id}/file")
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

@router.get("/api/search")
def api_search(q: str = Query("", max_length=100),
               offset: int = Query(0, ge=0, le=2000),
               volumes: str = Query("", max_length=200)):
    limit = 30
    # «1,3» -> [1, 3]; мусор молча отбрасывается, не больше 50 томов
    vols = [int(v) for v in volumes.split(",") if v.strip().isdecimal() and len(v.strip()) <= 6][:50]
    with db.conn() as c:
        items = search.search(c, q, limit + 1, offset, vols)
    return {"items": items[:limit], "next": offset + limit if len(items) > limit else 0}

@router.get("/api/app-version")
def app_version():
    release = apk_file()
    latest = read_app_version() or APP_VERSION
    url = f"{PUBLIC_URL}/download" if release and PUBLIC_URL else ""
    return {"latest": latest, "url": url}


@router.get("/api/latest")
def latest(since: int = 0):
    """Для уведомлений о новых главах."""
    with db.conn() as c:
        rows = c.execute("SELECT c.id, c.type, c.number, c.title, c.created, v.kind, v.number AS volume "
                 "FROM chapters c JOIN volumes v ON v.id=c.volume_id "
                 f"WHERE c.created>? AND {db.VISIBLE_SQL} ORDER BY c.created", (since,)).fetchall()
    return [dict(r) for r in rows]

@router.get("/api/notices")
def api_notices(after: int = 0, limit: int = 5):
    limit = max(1, min(limit, 50))
    with db.conn() as c:
        rows = c.execute("SELECT id, kind, version, title, body, created FROM notices "
                         "WHERE id>? ORDER BY id DESC LIMIT ?", (after, limit)).fetchall()
        top = c.execute("SELECT COALESCE(MAX(id), 0) FROM notices").fetchone()[0]
    return {"top": top,
            "url": f"{PUBLIC_URL}/download" if apk_file() and PUBLIC_URL else "",
            "items": [dict(r) for r in reversed(rows)]}
