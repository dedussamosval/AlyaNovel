"""Временные страницы манги, общие для процессов uvicorn на одном сервере."""

import os
import shutil
import tempfile
import time
from hashlib import sha256
from pathlib import Path
from threading import Lock
from uuid import UUID

from fastapi import HTTPException
from starlette.datastructures import UploadFile

from common import formats
from server import security
from server.web_config import SERVER_DIR

UPLOAD_TTL = 2 * 3600
_instance = sha256(os.fsencode(SERVER_DIR)).hexdigest()[:16]
UPLOAD_DIR = Path(tempfile.gettempdir()) / f"alyanovel-manga-{_instance}"
_pages_lock = Lock()
TOO_LARGE = "Суммарный размер страниц превышает лимит загрузки"


def _batch_path(admin: str, upload_id: UUID) -> Path:
    owner = sha256(admin.encode("utf-8")).hexdigest()
    return UPLOAD_DIR / f"{owner}-{upload_id.hex}"


def save_page(admin: str, upload_id: UUID, page: int, image: UploadFile) -> None:
    size = image.size or 0
    if not image.filename or not size:
        raise HTTPException(422, "Файл страницы пуст")
    if size > security.MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Страница слишком большая")

    batch = _batch_path(admin, upload_id)
    UPLOAD_DIR.mkdir(mode=0o700, exist_ok=True)
    batch.mkdir(mode=0o700, exist_ok=True)
    destination = batch / f"{page}.page"

    # Изменяем файл страницы атомарно, чтобы незавершённая запись не попала в MPX.
    with tempfile.NamedTemporaryFile(dir=batch, delete=False) as pending:
        temporary = Path(pending.name)
        try:
            shutil.copyfileobj(image.file, pending)
            pending.close()
            with _pages_lock:
                total = size + sum(
                    path.stat().st_size for path in batch.glob("*.page") if path != destination
                )
                if total > security.MAX_UPLOAD_BYTES:
                    raise HTTPException(413, TOO_LARGE)
                temporary.replace(destination)
        finally:
            temporary.unlink(missing_ok=True)


def build_mpx(
    admin: str, upload_id: UUID, count: int, last_page: UploadFile, *,
    title: str, volume: int, chapter: int, direction: str, chapter_type: str,
) -> bytes:
    batch = _batch_path(admin, upload_id)
    paths = [batch / f"{page}.page" for page in range(1, count)]
    if not (last_page.size and last_page.filename):
        raise HTTPException(422, "Файл последней страницы пуст")

    try:
        if paths:
            os.utime(batch)
        total = last_page.size + sum(path.stat().st_size for path in paths)
        if total > security.MAX_UPLOAD_BYTES:
            raise HTTPException(413, TOO_LARGE)
        pages = [path.read_bytes() for path in paths]
    except FileNotFoundError as exc:
        raise HTTPException(409, "Не все страницы загружены. Отправьте главу заново.") from exc

    pages.append(last_page.file.read())
    return formats.build_mpx(
        pages, title=title, volume=volume, chapter=chapter,
        direction=direction, chapter_type=chapter_type,
    )


def discard(admin: str, upload_id: UUID) -> None:
    shutil.rmtree(_batch_path(admin, upload_id), ignore_errors=True)


def prune() -> None:
    if not UPLOAD_DIR.is_dir():
        return
    deadline = time.time() - UPLOAD_TTL
    for batch in UPLOAD_DIR.iterdir():
        try:
            if batch.stat().st_mtime < deadline:
                shutil.rmtree(batch)
        except FileNotFoundError:
            continue
