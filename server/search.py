import re

from common import formats

SHIFT = 20
MAX_IDX = (1 << SHIFT) - 1
_WORD = re.compile(r"\w+", re.UNICODE)
_VISIBLE = "(ch.publish_at IS NULL OR ch.publish_at <= CAST(strftime('%s','now') AS INTEGER))"


def fold(s: str) -> str:
    """ё->е той же длины: индекс не различает «ёжик» и «ежик», а позиции в тексте не сдвигаются."""
    return s.replace("ё", "е").replace("Ё", "Е")


def stem(w: str) -> str:
    """Грубое "обрезание окончаний" (алису/алисы -> алис, ворота -> воро): без морфологии, но находит формы слова."""
    n = len(w)
    return w if n <= 3 else w[: n - 1] if n <= 5 else w[: n - 2]


def ensure(c) -> bool:
    """Создаёт таблицу индекса. True — если создана только что (нужно проиндексировать уже загруженные главы)."""
    if c.execute("SELECT 1 FROM sqlite_master WHERE name='chapter_fts'").fetchone():
        return False
    # text — для поиска (ё->е), orig — настоящий абзац для показа
    c.execute("CREATE VIRTUAL TABLE chapter_fts USING fts5("
              "text, orig UNINDEXED, tokenize='unicode61', prefix='2 3')")
    return True


def paragraphs(src):
    """(idx, строка) — ровно так, как их нумерует ReaderViewModel.textItems()."""
    idx = 0
    for part in formats.iter_mtx_parts(src):
        for raw in part.split("\n"):
            line = raw.strip()
            if line:
                idx += 1
                yield idx, line


def reindex(c, chapter_id: int, src) -> int:
    """Заменяет индекс одной главы. src — путь к .mtx или bytes. Возвращает число символов текста."""
    base = chapter_id << SHIFT
    c.execute("DELETE FROM chapter_fts WHERE rowid BETWEEN ? AND ?", (base, base + MAX_IDX))
    rows, chars = [], 0
    for idx, line in paragraphs(src):
        if idx > MAX_IDX:
            break
        if formats.parse_image_line(line):   # иллюстрации номер занимают, но в поиске не участвуют
            continue
        rows.append((base + idx, fold(line), line))
        chars += len(line)
    c.executemany("INSERT INTO chapter_fts(rowid, text, orig) VALUES(?,?,?)", rows)
    return chars


def remove(c, chapter_id: int):
    base = chapter_id << SHIFT
    c.execute("DELETE FROM chapter_fts WHERE rowid BETWEEN ? AND ?", (base, base + MAX_IDX))


def prune(c):
    """Убирает строки удалённых глав."""
    c.execute("DELETE FROM chapter_fts WHERE (rowid >> ?) NOT IN (SELECT id FROM chapters)", (SHIFT,))


def reindex_all(c, path_of) -> tuple[int, int]:
    """Возвращает (глав, символов). path_of(имя файла) -> полный путь."""
    n = total = 0
    for r in c.execute("SELECT id, path FROM chapters WHERE fmt='mtx'").fetchall():
        try:
            total += reindex(c, r["id"], path_of(r["path"]))
            n += 1
        except (formats.FormatError, OSError):
            continue
    return n, total


def query_words(q: str) -> list[str]:
    return [stem(w) for w in _WORD.findall(fold(q).lower()) if len(w) >= 2][:6]


def match_expr(words: list[str]) -> str | None:
    """Все слова, каждое как начало слова. Берутся только буквы и цифры — синтаксис FTS из запроса не прорвётся."""
    return " ".join(f'"{w}"*' for w in words) or None


def make_snippet(orig: str, words: list[str], width: int = 150) -> str:
    """Кусок абзаца вокруг первого совпадения; совпадения обёрнуты в символы \\x01…\\x02."""
    rx = re.compile(r"\b(?:" + "|".join(map(re.escape, words)) + r")\w*", re.I | re.U)
    spans = [m.span() for m in rx.finditer(fold(orig))]
    if not spans:
        return orig[:width]
    start = max(0, spans[0][0] - 50)
    end = min(len(orig), start + width)
    out, pos = [], start
    for a, b in spans:
        if a < start or b > end:
            continue
        out += [orig[pos:a], "\x01", orig[a:b], "\x02"]
        pos = b
    out.append(orig[pos:end])
    return ("…" if start else "") + "".join(out) + ("…" if end < len(orig) else "")


def search(c, q: str, limit: int = 30, offset: int = 0, volumes: list[int] | None = None) -> list[dict]:
    words = query_words(q)
    expr = match_expr(words)
    if not expr:
        return []
    vol_sql, vol_args = "", []
    if volumes:   # только выбранные тома (по номеру тома)
        vol_sql = f" AND v.number IN ({','.join('?' * len(volumes))})"
        vol_args = list(volumes)
    rows = c.execute(
        f"""SELECT f.rowid AS rid, f.orig AS orig,
                   ch.id AS chapter_id, ch.type, ch.number, ch.title, v.number AS volume
            FROM chapter_fts f
            JOIN chapters ch ON ch.id = (f.rowid >> {SHIFT})
            JOIN volumes v ON v.id = ch.volume_id
            WHERE chapter_fts MATCH ? AND v.kind = 'ranobe' AND {_VISIBLE}{vol_sql}
            ORDER BY f.rowid
            LIMIT ? OFFSET ?""", (expr, *vol_args, limit, offset)).fetchall()
    return [{"chapter_id": r["chapter_id"], "volume": r["volume"], "type": r["type"], "number": r["number"],
             "title": r["title"], "index": r["rid"] & MAX_IDX, "snippet": make_snippet(r["orig"], words)}
            for r in rows]