import hashlib
import secrets
import hmac
import os
import sqlite3
import sys
import time
import getpass
from contextlib import contextmanager
from common import formats

DB_PATH = os.environ.get("DB_PATH", "alyanovel.db")
# Папка с файлами глав (.mtx/.mpx). В базе хранится только имя файла.
STORAGE_DIR = os.environ.get("STORAGE_DIR", "storage/chapters")

SCHEMA = """
CREATE TABLE IF NOT EXISTS volumes(
  id INTEGER PRIMARY KEY,
  kind TEXT NOT NULL CHECK(kind IN ('manga','ranobe')),
  number INTEGER NOT NULL,
  title TEXT NOT NULL DEFAULT '',
  UNIQUE(kind, number)
);

CREATE TABLE IF NOT EXISTS chapters(
  id INTEGER PRIMARY KEY,
  volume_id INTEGER NOT NULL REFERENCES volumes(id) ON DELETE CASCADE,
  type TEXT NOT NULL DEFAULT 'chapter'
    CHECK(type IN ('chapter','prologue','epilogue','extra')),
  number INTEGER NOT NULL DEFAULT 0,
  title TEXT NOT NULL DEFAULT '',
  fmt TEXT NOT NULL,
  path TEXT NOT NULL,
  size INTEGER NOT NULL,
  created INTEGER NOT NULL,
  publish_at INTEGER,
  notified INTEGER NOT NULL DEFAULT 1,
  UNIQUE(volume_id, type, number)
);

CREATE TABLE IF NOT EXISTS admins(
  id INTEGER PRIMARY KEY,
  login TEXT UNIQUE NOT NULL,
  pwhash TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS notices(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL CHECK(kind IN ('changelog','important')),
  version TEXT NOT NULL DEFAULT '',
  title TEXT NOT NULL DEFAULT '',
  body TEXT NOT NULL DEFAULT '',
  created INTEGER NOT NULL,
  push_ok INTEGER NOT NULL DEFAULT 0
);
"""


@contextmanager
def conn():
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    try:
        yield c
        c.commit()
    finally:
        c.close()


def init():
    os.makedirs(STORAGE_DIR, exist_ok=True)
    with conn() as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA user_version=3")
        c.executescript(SCHEMA)
        _migrate_blobs_to_files(c)
        _migrate_chapter_types(c)
        _migrate_publish_at(c)
    _harden_permissions()


# Порядок глав внутри тома: пролог → главы → эпилог → экстра. Пригодится в любом SELECT: ORDER BY {ORDER_SQL}
ORDER_SQL = "CASE type WHEN 'prologue' THEN 0 WHEN 'chapter' THEN 1 WHEN 'epilogue' THEN 2 ELSE 3 END, number"
# Для отложенного публикования. Без алиасов — работает и в "FROM chapters", и в "chapters c JOIN volumes v"
VISIBLE_SQL = "(publish_at IS NULL OR publish_at <= CAST(strftime('%s','now') AS INTEGER))"


def _migrate_chapter_types(c):
    """Старые базы: UNIQUE(volume_id, number) → UNIQUE(volume_id, type, number) + колонка type.
    SQLite не умеет менять UNIQUE на месте, поэтому таблица пересоздаётся (данные и id сохраняются)."""
    cols = {r["name"] for r in c.execute("PRAGMA table_info(chapters)")}
    if "type" in cols:
        return
    c.execute("ALTER TABLE chapters RENAME TO chapters_old")
    c.execute("""CREATE TABLE chapters(
      id INTEGER PRIMARY KEY, volume_id INTEGER NOT NULL REFERENCES volumes(id) ON DELETE CASCADE,
      type TEXT NOT NULL DEFAULT 'chapter' CHECK(type IN ('chapter','prologue','epilogue','extra')),
      number INTEGER NOT NULL DEFAULT 0, title TEXT NOT NULL DEFAULT '', fmt TEXT NOT NULL,
      path TEXT NOT NULL, size INTEGER NOT NULL, created INTEGER NOT NULL,
      UNIQUE(volume_id, type, number))""")
    c.execute("INSERT INTO chapters(id, volume_id, type, number, title, fmt, path, size, created) "
              "SELECT id, volume_id, 'chapter', number, title, fmt, path, size, created FROM chapters_old")
    c.execute("DROP TABLE chapters_old")


def _migrate_blobs_to_files(c):
    """Старые базы хранили файл в колонке data — выносим на диск один раз."""
    cols = {r["name"] for r in c.execute("PRAGMA table_info(chapters)")}
    if "data" not in cols:
        return
    if "path" not in cols:
        c.execute("ALTER TABLE chapters ADD COLUMN path TEXT NOT NULL DEFAULT ''")
    for r in c.execute("SELECT id, fmt, data FROM chapters WHERE path=''").fetchall():
        c.execute("UPDATE chapters SET path=? WHERE id=?", (write_chapter_file(r["data"], r["fmt"]), r["id"]))
    c.execute("ALTER TABLE chapters DROP COLUMN data")


def _migrate_publish_at(c):
    cols = {r["name"] for r in c.execute("PRAGMA table_info(chapters)")}
    if "publish_at" not in cols:
        c.execute("ALTER TABLE chapters ADD COLUMN publish_at INTEGER")     # NULL = сразу
    if "notified" not in cols:
        c.execute("ALTER TABLE chapters ADD COLUMN notified INTEGER NOT NULL DEFAULT 1")   # 0 = пуш ещё не ушёл

def _harden_permissions() -> None:
    """База и файлы глав — только владельцу процесса (на Windows chmod почти ничего не меняет — это нормально)."""
    try:
        os.chmod(STORAGE_DIR, 0o700)
        for suffix in ("", "-wal", "-shm"):
            if os.path.exists(DB_PATH + suffix):
                os.chmod(DB_PATH + suffix, 0o600)
    except OSError:
        pass



def write_chapter_file(blob: bytes, fmt: str, type: str, volume: str, chapter: str) -> str:
    """Атомарно пишет файл в STORAGE_DIR, возвращает имя (его кладём в БД)."""
    os.makedirs(STORAGE_DIR, exist_ok=True)
    name = formats.chapter_code(kind=f"{'ranobe' if fmt == 'mtx' else 'manga'}", volume=volume, chapter_type=type, number=chapter) + f".{fmt}"
    final = os.path.join(STORAGE_DIR, name)
    with open(final + ".tmp", "wb") as f:
        f.write(blob)
    os.replace(final + ".tmp", final)
    return name


def chapter_file_path(name: str) -> str:
    base = os.path.realpath(STORAGE_DIR)
    full = os.path.realpath(os.path.join(base, name))
    if os.path.dirname(full) != base:  # защита от ../
        raise ValueError("bad path")
    return full


def delete_chapter_files(names):
    for n in names:
        try:
            os.remove(chapter_file_path(n))
        except (OSError, ValueError):
            pass


def hash_pw(password: str, salt: bytes | None = None) -> str:
    salt = salt or os.urandom(16)
    h = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 200_000)
    return salt.hex() + "$" + h.hex()


def check_pw(password: str, stored: str) -> bool:
    salt, _ = stored.split("$")
    return hmac.compare_digest(hash_pw(password, bytes.fromhex(salt)), stored)


def now() -> int:
    return int(time.time())


if __name__ == "__main__":
    # python -m server.db create-admin <login> <password>
    DB_PATH = 'server/alyanovel.db' # заглушка
    init()
    if len(sys.argv) in (3, 4) and sys.argv[1] == "create-admin":
        # пароль лучше не писать в командной строке (остаётся в истории оболочки) — тогда он будет запрошен скрыто
        password = sys.argv[3] if len(sys.argv) == 4 else getpass.getpass("Пароль администратора: ")
        if len(password) < 12:
            sys.exit("Пароль слишком короткий: нужно минимум 12 символов")
        with conn() as c:
            c.execute("INSERT OR REPLACE INTO admins(login, pwhash) VALUES(?,?)", (sys.argv[2], hash_pw(password)))
        print("OK")
    else:
        print("usage: python -m server.db create-admin <login> [<password>]")
