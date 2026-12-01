import logging
import os
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi.templating import Jinja2Templates


SERVER_DIR = Path(__file__).resolve().parent
log = logging.getLogger("AlyaNovel")


SECRET_KEY = os.environ.get("SECRET_KEY", "change-me")
APP_VERSION = os.environ.get("APP_LATEST_VERSION", "0.1.0")
APP_DOWNLOAD_URL = os.environ.get("APP_DOWNLOAD_URL", "")
APK_DIR = Path(os.environ["APK_PATH"]).expanduser() if os.environ.get("APK_PATH") else None # путь к APK на сервере — тогда /download отдаёт его сам
PUBLIC_URL = os.environ.get("PUBLIC_URL", "").rstrip("/")  # https://домен — для ссылки на APK в проверке обновлений
MTX_PART_BYTES = int(os.environ.get("MTX_PART_KB", "32")) * 1024  # вес одной части текста в .mtx
PUBLISH_TZ = ZoneInfo(os.environ.get("PUBLISH_TZ", "Europe/Moscow"))
templates = Jinja2Templates(directory=str(SERVER_DIR / "templates"))


def read_app_version() -> str | None:
    if APK_DIR is None:
        return None
    try:
        version = (APK_DIR / "version.txt").read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return None

    return version


def apk_file() -> tuple[str, Path] | None:
    version = read_app_version()
    if APK_DIR is None or version is None:
        return None

    apk = APK_DIR / f"alyanovel-v.{version}-release.apk"
    return (version, apk) if apk.is_file() else None
