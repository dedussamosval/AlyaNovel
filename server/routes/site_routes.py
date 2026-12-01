from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse

from server.web_config import SERVER_DIR, apk_file, templates


router = APIRouter()
LEGAL_DIR = SERVER_DIR / "legal"
LEGAL = {"tos": "Пользовательское соглашение", "privacy": "Политика конфиденциальности"}


@router.get("/", response_class=HTMLResponse)
def index(request: Request):
    return templates.TemplateResponse(request, "index.html",
                                      {"has_download": apk_file() is not None})


@router.get("/download")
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


@router.get("/tos", response_class=HTMLResponse)
def tos(request: Request):
    return legal_page(request, "tos")


@router.get("/privacy", response_class=HTMLResponse)
def privacy(request: Request):
    return legal_page(request, "privacy")
