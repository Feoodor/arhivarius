"""Общие части индексатора: корни, чтение метаданных DriveFS, обход дерева.

Код лежит на Диске, рабочие данные (кэш текстов, хеши, отчёты) – локально в DATA,
чтобы не гонять синхронизацию.
"""
import config as _cfg
import datetime, glob, os, re, shutil, sqlite3, tempfile

DATA = _cfg.DATA  # ARH_DATA_DIR / config.json, см. config.py
MOUNT = _cfg.MOUNT
# Папку данных создаём, только если это настоящий путь этой ОС: «D:\\ArchivariusData» по умолчанию на Linux стал бы
# папкой с таким именем в текущем каталоге (К-17). На Linux задайте ARH_DATA_DIR (или data_dir в config.json).
if not _cfg.foreign_drive(DATA):
    os.makedirs(DATA, exist_ok=True)

# Диски Google Диска: id диска → название (заполните под свой Диск)
ROOTS = {}
# Ветки, которые не документы и в реестр не идут: (корень, путь от корня)
EXCLUDE = []
QUARANTINE = "_Карантин_Архивариус"  # на любом диске: не документы, в реестр не идёт
NOTE = "_О папке.txt"  # заметка о назначении папки (для людей и моделей), в реестр не идёт

SHORTCUT = "application/vnd.google-apps.shortcut"
MD5_RE = re.compile(rb"(?<![0-9a-f])[0-9a-f]{32}(?![0-9a-f])")

_REN = {"t": None, "map": []}


def on_mount(p, mount=None):
    """Один и тот же Диск виден по разным путям: G:\\Общие диски и E:\\Google Drive (…)\\Общие диски (ссылка на тот же том).
    Индекс и журналы хранят путь, каким он был при записи; сервер открывает только путь из MOUNT.
    Путь с другим корнем, но с той же папкой «Общие диски» и существующим общим диском внутри переписывается на MOUNT."""
    mount = mount or MOUNT
    if not p or not mount:
        return p
    nm = os.path.normcase(mount)
    if os.path.normcase(p) == nm or os.path.normcase(p).startswith(nm + os.sep):
        return p
    tag = (os.sep + os.path.basename(mount.rstrip("\\/")) + os.sep).lower()
    i = p.lower().find(tag)
    if i < 0:
        return p
    rest = p[i + len(tag):]
    if not rest or not os.path.isdir(os.path.join(mount, rest.split(os.sep)[0])):
        return p
    return os.path.join(mount, rest)


def remap_folder(folder):
    """Папка после перестройки: DATA/folder_renames.json {«Диск/прежний путь»: «Диск/новый путь»}.
    Старые предложения модели и решения указывают на прежние папки – переносим туда, где раздел теперь.
    Путь без названия диска (так модель пишет папки отдела) сопоставляется с первым диском из ROOTS."""
    p = os.path.join(DATA, "folder_renames.json")
    try:
        t = os.path.getmtime(p)
    except OSError:
        return folder
    if _REN["t"] != t:
        import json
        m = json.load(open(p, encoding="utf-8"))
        _REN.update(t=t, map=sorted(m.items(), key=lambda kv: -len(kv[0])))
    f = (folder or "").strip().strip("/")
    main = next(iter(ROOTS.values()), "") + "/"
    for old, new in _REN["map"]:
        if f == old or f.startswith(old + "/"):
            return new + f[len(old):]
        if old.startswith(main) and new.startswith(main):
            o, n = old[len(main):], new[len(main):]
            if f == o or f.startswith(o + "/"):
                return n + f[len(o):]
    return folder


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


_DF = {"t": 0, "data": {}}


def drive_folders(root_name, ttl=600):
    """Папки диска по DriveFS (без обхода Диска): {путь от корня: (файлов всего, прямых)}; кэш на ttl секунд.
    Карантин и исключённые ветки не входят. При ошибке – пустой словарь."""
    import time
    if time.time() - _DF["t"] < ttl and root_name in _DF["data"]:
        return _DF["data"][root_name]
    try:
        c, _ = open_drivefs()
    except BaseException:
        return {}
    items, children = {}, {}
    for sid, gid, title, mime, folder, trashed, tomb in c.execute(
            "select stable_id,id,local_title,mime_type,is_folder,trashed,is_tombstone from items"):
        items[sid] = (_s(gid), _s(title), _s(mime), folder, trashed or tomb)
    for ch, par in c.execute("select item_stable_id,parent_stable_id from stable_parents"):
        children.setdefault(par, []).append(ch)
    out = {}
    for rid, rname in ROOTS.items():
        root = next((s for s, v in items.items() if v[0] == rid), None)
        if root is None:
            continue
        excl = {p for r, p in EXCLUDE if r == rname}
        res = {}

        def walk(sid, path):
            direct = total = 0
            for ch in children.get(sid, []):
                v = items.get(ch)
                if not v or v[4]:
                    continue
                if v[3]:
                    p = f"{path}/{v[1]}"
                    if v[1] == QUARANTINE or p in excl:
                        continue
                    total += walk(ch, p)
                elif v[2] != SHORTCUT and v[1] != NOTE:
                    direct += 1
            total += direct
            if path:
                res[path.lstrip("/")] = (total, direct)
            return total
        walk(root, "")
        out[rname] = res
    _DF.update(t=time.time(), data=out)
    return out.get(root_name, {})


def load_index():
    import csv
    if not os.path.exists(os.path.join(DATA, "index.csv")):  # новый компьютер: индекса ещё нет – пустой архив
        return []
    with open(os.path.join(DATA, "index.csv"), encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        if r.get("local"):
            r["local"] = on_mount(r["local"])
    return rows


_RV = {"sig": None, "val": ""}


def rules_version():
    """Короткий хеш редакции правил: archivist_rules.md + prompts/rules_compact.md (8 знаков; пусто, если файлов нет).
    Пишется в каждую новую запись решения (поле rules_ver): по нему плановая обработка находит решения «по прежним правилам»."""
    import hashlib
    here = os.path.dirname(os.path.abspath(__file__))
    files = [os.path.join(here, "archivist_rules.md"), os.path.join(here, "prompts", "rules_compact.md")]
    sig = tuple((os.path.getmtime(f), os.path.getsize(f)) if os.path.exists(f) else None for f in files)
    if _RV["sig"] != sig:
        h = hashlib.sha1()
        for f in files:
            if os.path.exists(f):
                h.update(open(f, "rb").read().replace(b"\r\n", b"\n"))  # перевод строк не меняет редакцию
        _RV.update(sig=sig, val=h.hexdigest()[:8] if any(sig) else "")
    return _RV["val"]
