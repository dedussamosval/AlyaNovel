import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI

from server import db, manga_uploads, push, search
from server.web_config import SECRET_KEY, log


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
        try:
            await asyncio.to_thread(manga_uploads.prune)
        except OSError:
            log.exception("Не удалось удалить просроченные загрузки манги")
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
    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        log.info("SERVER OFF")
