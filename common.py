"""Общие части индексатора: корни, чтение метаданных DriveFS, обход дерева.

Код лежит на Диске, рабочие данные (кэш текстов, хеши, отчёты) – локально в DATA,
чтобы не гонять синхронизацию.
"""
import config as _cfg
import datetime, glob, os, re, shutil, sqlite3, tempfile

DATA = _cfg.DATA  # ARH_DATA_DIR / config.json, см. config.py
MOUNT = _cfg.MOUNT
os.makedirs(DATA, exist_ok=True)

# Диски Google Диска: id диска → название (заполните под свой Диск)
ROOTS = {}
# Ветки, которые не документы и в реестр не идут: (корень, путь от корня)
EXCLUDE = []
QUARANTINE = "_Карантин_Архивариус"  # на любом диске: не документы, в реестр не идёт
NOTE = "_О папке.txt"  # заметка о назначении папки (для людей и моделей), в реестр не идёт

SHORTCUT = "application/vnd.google-apps.shortcut"
MD5_RE = re.compile(rb"(?<![0-9a-f])[0-9a-f]{32}(?![0-9a-f])")


def open_drivefs():
    """Копия metadata_sqlite_db того аккаунта, где есть все корни."""
    base = _cfg.drivefs_dir()
    best = None
    for db in glob.glob(os.path.join(base, "*", "metadata_sqlite_db")):
        tmp = tempfile.mkdtemp(prefix="drivefs_")
        for f in glob.glob(db + "*"):
            shutil.copy2(f, tmp)
        c = sqlite3.connect(os.path.join(tmp, "metadata_sqlite_db"))
        q = "select count(*) from items where id in (%s)" % ",".join("?" * len(ROOTS))
        n = c.execute(q, list(ROOTS)).fetchone()[0]
        if best is None or n > best[0]:
            best = (n, c, db)
    if not best or best[0] < len(ROOTS):
        raise SystemExit("Не все корни найдены в DriveFS. Нужен листинг через Drive API.")
    best[1].text_factory = bytes
    return best[1], best[2]


def _s(b):
    return b.decode("utf-8", "replace") if isinstance(b, bytes) else b


def walk_files():
    """Генератор записей о файлах всех корней (без папок, ярлыков, корзины, исключённых веток)."""
    c, _ = open_drivefs()
    items = {}
    for sid, gid, title, mime, folder, size, mod, trashed, tomb, proto in c.execute(
        "select stable_id,id,local_title,mime_type,is_folder,file_size,modified_date,trashed,is_tombstone,proto from items"
    ):
        m = MD5_RE.search(proto or b"")
        items[sid] = (_s(gid), _s(title), _s(mime), folder, size, mod, trashed or tomb, m.group().decode() if m else "")
    children = {}
    for child, parent in c.execute("select item_stable_id,parent_stable_id from stable_parents"):
        children.setdefault(parent, []).append(child)
    seen = set()
    for rid, rname in ROOTS.items():
        root_sid = next(s for s, v in items.items() if v[0] == rid)
        excl = {p for r, p in EXCLUDE if r == rname}
        stack = [(root_sid, "")]
        while stack:
            sid, path = stack.pop()
            for ch in children.get(sid, []):
                v = items.get(ch)
                if not v or v[6]:
                    continue
                gid, title, mime, folder, size, mod, _, md5 = v
                p = f"{path}/{title}"
                if mime == SHORTCUT:
                    continue
                if folder:
                    if p not in excl and title != QUARANTINE:
                        stack.append((ch, p))
                    continue
                if gid in seen or title == NOTE:
                    continue
                seen.add(gid)
                yield {
                    "id": gid,
                    "key": f"drive:file:{gid}",
                    "root": rname,
                    "folder": path or "/",
                    "name": title,
                    "mime": mime,
                    "size": size or 0,
                    "modified": datetime.datetime.fromtimestamp(mod / 1000).strftime("%Y-%m-%d %H:%M") if mod else "",
                    "md5": md5,
                    "local": os.path.join(MOUNT, rname, *path.strip("/").split("/"), title) if path else os.path.join(MOUNT, rname, title),
                }


def load_index():
    import csv
    if not os.path.exists(os.path.join(DATA, "index.csv")):  # новый компьютер: индекса ещё нет – пустой архив
        return []
    with open(os.path.join(DATA, "index.csv"), encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))
