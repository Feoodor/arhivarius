"""HTTP-часть вкладки «Частный разбор» и живого списка папок для compare_server.py.

- живой список папок: обход Диска для компьютера раз в 90 с (≈4 с), чтобы таблица видела папки,
  созданные вручную или переносом, а не только из индекса (жалоба владелец 10.12: «Фото» в Летнем слёте 2026
  показывалась как «будет создана»);
- папки-двойники: одинаковые с точностью до е/ё, регистра, кавычек, пробелов и дефисов; объединение по кнопке;
- задания частного разбора: выбор папки, запуск, предложения, решения с исполнением на Диске.
"""
import datetime, io, json, os, re, subprocess, sys, threading, time, unicodedata
from common import DATA, MOUNT
import private_sort as P

HERE = os.path.dirname(os.path.abspath(__file__))
SKIP_DIR = re.compile(r"^(\.|_Карантин_Архивариус$)")
_live = {"t": 0, "known": set(), "counts": {}, "busy": False}
_lk = threading.Lock()


# ---------- живой список папок ----------
def _scan():
    known, counts = set(), {}
    try:
        names = sorted(os.listdir(MOUNT))
    except OSError:  # диск недоступен в этом сеансе (WinError 448): список пуст, программа продолжает работать
        return known, counts
    for d in names:
        top = os.path.join(MOUNT, d)
        if not os.path.isdir(top):
            continue
        for root, dirs, files in os.walk(top):
            dirs[:] = sorted(x for x in dirs if not SKIP_DIR.search(x))
            rel = os.path.relpath(root, MOUNT).replace("\\", "/")
            counts[rel] = len(files)
            if rel == d:
                continue
            known.add(rel.split("/", 1)[1] if d.startswith("Основной архив") else rel)
    return known, counts


def refresh(force=False):
    if _live["busy"] or (not force and time.time() - _live["t"] < 90):
        return
    _live["busy"] = True
    try:
        k, c = _scan()
        with _lk:
            _live.update(known=k, counts=c, t=time.time())
    finally:
        _live["busy"] = False


def _loop():
    while True:
        try:
            refresh(True)
        except Exception:
            pass
        time.sleep(90)


def start():
    threading.Thread(target=_loop, daemon=True).start()


def live_known():
    if not _live["t"]:
        refresh(True)
    return _live["known"]


def add_known(path):
    """Папка только что создана переносом – сразу в список, не дожидаясь обхода."""
    p = (path or "").strip("/")
    if p:
        parts = p.split("/")
        for L in range(1, len(parts) + 1):
            _live["known"].add("/".join(parts[:L]))


# ---------- двойники ----------
def twin_key(path):
    s = unicodedata.normalize("NFC", path).lower().replace("ё", "е")
    s = re.sub(r"[«»“”\"'`]", "", s)
    s = re.sub(r"\s*\(\d+\)$", "", s)
    s = re.sub(r"[\s\-_–.,]+", " ", s).strip()
    return s


def twins():
    refresh()
    by = {}
    for p in _live["known"]:
        by.setdefault(twin_key(p), []).append(p)
    out = []
    for k, v in by.items():
        if len(v) > 1 and len({twin_key(x.rpartition("/")[0]) for x in v}) == 1 and len({x.rpartition("/")[0] for x in v}) == 1:  # дети двойников-родителей уйдут вместе с ними
            # двойник – только последний уровень различается (родители одинаковые с точностью до ключа)
            out.append(sorted(({"path": p, "files": _count(p)} for p in v), key=lambda x: -x["files"]))
    out.sort(key=lambda g: g[0]["path"])
    return out


def _abs(p):
    head = p.split("/")[0]
    if os.path.isdir(os.path.join(MOUNT, head)):
        return os.path.join(MOUNT, *p.split("/"))
    return os.path.join(MOUNT, "Основной архив", *p.split("/"))


def _count(p):
    n = 0
    for root, dirs, files in os.walk(_abs(p)):
        n += len(files)
    return n


def merge(keep, drop):
    """Переложить всё из drop в keep (совпадения имён – с суффиксом), пустую drop удалить. Журнал folder_merge.jsonl."""
    a, b = _abs(keep), _abs(drop)
    if not (os.path.isdir(a) and os.path.isdir(b)) or os.path.normcase(a) == os.path.normcase(b):
        raise ValueError("папки не найдены")
    if twin_key(keep) != twin_key(drop):
        raise ValueError("это не двойники")
    moved = []

    def mv(src_dir, dst_dir):
        for nm in sorted(os.listdir(src_dir)):
            s, d = os.path.join(src_dir, nm), os.path.join(dst_dir, nm)
            if os.path.isdir(s):
                if os.path.isdir(d):
                    mv(s, d)
                    try:
                        os.rmdir(s)
                    except OSError:
                        pass
                    continue
                if os.path.exists(d):
                    d = os.path.join(dst_dir, nm + " (2)")
            elif os.path.exists(d):
                d = os.path.join(dst_dir, P.free_name(dst_dir, nm))
            os.rename(s, d)
            moved.append((s, d))

    with P.lock:
        mv(b, a)
        try:
            os.rmdir(b)
            removed = True
        except OSError:
            removed = False
        with open(os.path.join(DATA, "folder_merge.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps({"time": time.strftime("%Y-%m-%d %H:%M:%S"), "keep": keep, "drop": drop,
                                "moved": moved, "removed": removed}, ensure_ascii=False) + "\n")
    _live["known"].discard(drop)
    refresh(True)
    return {"ok": True, "moved": len(moved), "removed": removed}


# ---------- выбор папки ----------
def dirs(path):
    path = (path or "").strip().strip("/")
    base = os.path.join(MOUNT, *path.split("/")) if path else MOUNT
    if not os.path.isdir(base):
        return {"path": path, "dirs": [], "files": 0, "error": "нет такой папки"}
    ds, nf, arch = [], 0, 0
    for nm in sorted(os.listdir(base), key=lambda x: x.lower()):
        full = os.path.join(base, nm)
        if os.path.isdir(full):
            if not SKIP_DIR.search(nm):
                ds.append(nm)
        else:
            nf += 1
            arch += os.path.splitext(nm)[1].lower() in P.ARCH
    return {"path": path, "dirs": ds, "files": nf, "archives": arch}


# ---------- задания ----------
def ensure_worker():
    if os.environ.get("ARH_NO_WORKER") == "1":  # песочница: модели на видеокарте не запускаются
        return
    try:
        pid = int(open(P.PID).read().strip())
        if P.alive(pid):
            return
    except (OSError, ValueError):
        pass
    subprocess.Popen([sys.executable, os.path.join(HERE, "private_sort.py"), "run"], cwd=HERE,
                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | 0x00004000,
                     env={**os.environ, "PYTHONIOENCODING": "utf-8"})


def thumb(job, pkey):
    from PIL import Image, ImageOps
    try:
        import pillow_heif
        pillow_heif.register_heif_opener()
    except ImportError:
        pass
    rec = next((r for r in P.items(job) if r["pkey"] == pkey), None)
    if not rec:
        return None
    src = rec["src"]
    d = (rec.get("decision") or {})
    if d.get("decision") == "move" and (d.get("exec") or {}).get("to") and not os.path.exists(src):
        src = os.path.join(MOUNT, *d["exec"]["to"].split("/"))
    tp = os.path.join(P.jdir(job), "thumbs", pkey.split(":")[-1] + ".jpg")
    if not os.path.exists(tp):
        os.makedirs(os.path.dirname(tp), exist_ok=True)
        ext = os.path.splitext(src)[1].lower()
        if ext == ".pdf":
            import fitz
            with fitz.open(src) as doc:
                pix = doc[0].get_pixmap(dpi=40)
                im = Image.open(io.BytesIO(pix.tobytes("png")))
        else:
            im = Image.open(src)
            im = ImageOps.exif_transpose(im)
        im.thumbnail((360, 360))
        im.convert("RGB").save(tp, "JPEG", quality=80)
    return open(tp, "rb").read()


def get(p, a):
    """GET /api/private/... и соседние. None – не наш адрес."""
    if p == "/api/dirs":
        return dirs(a.get("path", ""))
    if p == "/api/folder_twins":
        return twins()
    if p == "/api/private/jobs":
        busy = P.busy()
        return {"jobs": P.jobs(), "busy": busy}
    if p == "/api/private/items":
        job = a.get("job", "")
        return {"job": next((j for j in P.jobs() if j["id"] == job), None), "items": P.items(job)}
    return None


def post(p, j):
    if p == "/api/private/start":
        folder = (j.get("folder") or "").strip().strip("/")
        if not folder or folder.count("/") < 1:
            raise ValueError("Выберите папку внутри общего диска")
        job = P.new_job(folder, j.get("recursive", True), j.get("files") or None)
        ensure_worker()
        return job
    if p == "/api/private/stop":
        open(os.path.join(P.jdir(j["job"]), "stop"), "w").write("1")
        return {"ok": True}
    if p == "/api/private/skip":
        if j.get("all"):
            job = P.job_of(j["job"])
            P.skip_all(job)
            if job.get("state") == "идёт":
                open(os.path.join(P.jdir(j["job"]), "stop"), "w").write("1")
        else:
            P.skip_file(j["job"], j["rel"])
        return {"ok": True}
    if p == "/api/private/resume":
        try:
            os.remove(os.path.join(P.jdir(j["job"]), "stop"))
        except OSError:
            pass
        job = next(x for x in P.jobs() if x["id"] == j["job"])
        job.update(state="в очереди", note="")
        P.save_job(job)
        ensure_worker()
        return job
    if p == "/api/private/decide":
        out = []
        for it in j.get("items") or [j]:
            try:
                d = P.decide(j["job"], it["pkey"], it["decision"], it.get("name", ""), it.get("folder", ""), j.get("props", True),
                             run=j.get("exec", True) is not False)
                if d.get("decision") == "move" and (d.get("exec") or {}).get("to"):
                    rel = d["exec"]["to"].rsplit("/", 1)[0]
                    add_known(rel.split("/", 1)[1] if rel.startswith("Основной архив") else rel)
            except Exception as e:
                d = {"pkey": it.get("pkey"), "error": str(e)}
            out.append(d)
        return out
    if p == "/api/folder_merge":
        return merge(j["keep"], j["drop"])
    return None
