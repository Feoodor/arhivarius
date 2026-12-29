"""«Переместить фотографии»: папка с фото одного мероприятия → фотоархив по стандарту.

Из меню проводника приходит папка. Программа читает время съёмки, человек вводит название и дату (как в новости
о мероприятии), видит план и нажимает «Переместить». Модели не нужны: имя берётся из названия события.

  папка  ГГГГ-ММ-ДД_Название-мероприятия           (с кодом: ГГГГ-ММ-ДД_КОД_Название-мероприятия)
  файлы  ГГГГ-ММ-ДД_Название-мероприятия_1.jpg …   (номер по времени съёмки)

Ничего не удаляется: точные повторы и не-фото остаются в исходной папке. Переносы пишутся в тот же журнал,
что и хранилище фото, поэтому откатываются той же командой (photo_store.rollback).
"""
import collections, datetime, os, re, shutil, threading, time

import photo_manual as PM
import photo_store as PS

PHOTO = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp", ".gif", ".tif", ".tiff", ".bmp",
         ".dng", ".cr2", ".cr3", ".nef", ".arw", ".orf", ".rw2", ".raf"}
VIDEO = {".mp4", ".mov", ".avi", ".mkv", ".m4v", ".3gp", ".mts", ".wmv"}
NAME_DT = re.compile(r"(20\d\d)[-_.]?([01]\d)[-_.]?([0-3]\d)(?:[-_ T.]+([0-2]\d)[-_.:h]?([0-5]\d)[-_.:m]?([0-5]\d))?")

_job = {"state": "нет", "done": 0, "total": 0}
_job_lock = threading.Lock()


def _fmt(y, mo, d, h=0, mi=0, s=0):
    try:
        t = datetime.datetime(int(y), int(mo), int(d), int(h or 0), int(mi or 0), int(s or 0))
    except ValueError:
        return ""
    return t.strftime("%Y-%m-%d %H:%M:%S") if 1990 <= t.year <= datetime.date.today().year + 1 else ""


def _exif_time(path):
    try:
        from PIL import Image
        try:
            import pillow_heif
            pillow_heif.register_heif_opener()
        except ImportError:
            pass
        with Image.open(path) as im:
            ex = im.getexif()
            v = ex.get_ifd(0x8769).get(36867) or ex.get(306)
        m = re.match(r"(\d{4}):(\d\d):(\d\d) (\d\d):(\d\d):(\d\d)", str(v or ""))
        return _fmt(*m.groups()) if m else ""
    except Exception:  # не картинка, битый файл или формат без EXIF
        return ""


def taken(path):
    """(время «ГГГГ-ММ-ДД ЧЧ:ММ:СС», откуда): из снимка, из имени файла, иначе дата изменения файла."""
    if os.path.splitext(path)[1].lower() in PHOTO:
        t = _exif_time(path)
        if t:
            return t, "exif"
    m = NAME_DT.search(os.path.basename(path))
    if m:
        t = _fmt(*m.groups())
        if t:
            return t, "name"
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(os.path.getmtime(path))), "file"


def check_source(path, store=""):
    p = os.path.normpath((path or "").strip().strip('"'))
    if not os.path.isabs(p) or not os.path.isdir(p):
        raise ValueError("папка не найдена: " + (path or ""))
    if os.path.dirname(p) == p:
        raise ValueError("выберите папку, а не весь диск")
    if store and (PS._inside(p, store) and os.path.normcase(p) == os.path.normcase(os.path.abspath(store))):
        raise ValueError("это сам фотоархив – выберите папку мероприятия")
    return p


def _walk(src):
    media, other = [], []
    for root, dirs, files in os.walk(src):
        dirs.sort()
        for f in sorted(files):
            ext = os.path.splitext(f)[1].lower()
            if ext in PHOTO or ext in VIDEO:
                media.append(os.path.join(root, f))
            elif f.lower() not in ("desktop.ini", "thumbs.db", ".ds_store"):
                other.append(os.path.join(root, f))
    return media, other


def title_from_folder(name):
    """Название и дата из имени папки, если они там есть."""
    m = NAME_DT.search(name)
    date = _fmt(*m.groups()[:3])[:10] if m else ""
    if not date:
        m2 = re.search(r"\b([0-3]?\d)[.\-]([01]?\d)[.\-](20\d\d)\b", name)
        if m2:
            date = _fmt(m2.group(3), m2.group(2), m2.group(1))[:10]
            m = m2
    title = (name[:m.start()] + " " + name[m.end():]) if date else name
    title = re.sub(r"[_\s]+", " ", title).strip(" -.,()")
    if re.fullmatch(r"(?i)(новая папка|new folder|фото|photos?|dcim|camera|\d+[a-z_]*)( \(\d+\))?", title):
        title = ""
    return title, date


def scan(src, store=""):
    src = check_source(src, store)
    media, other = _walk(src)
    days = collections.Counter()
    sources = collections.Counter()
    for p in media:
        t, how = taken(p)
        sources[how] += 1
        if how != "file":
            days[t[:10]] += 1
    title, date = title_from_folder(os.path.basename(src))
    if not date and days:
        date = min(d for d, n in days.items() if n >= max(1, days.most_common(1)[0][1] // 5))  # начало мероприятия
    return {"ok": True, "path": src, "photos": sum(os.path.splitext(p)[1].lower() in PHOTO for p in media),
            "videos": sum(os.path.splitext(p)[1].lower() in VIDEO for p in media), "other": [os.path.relpath(p, src) for p in other][:50],
            "other_count": len(other), "days": sorted(days.items()), "without_time": sources["file"], "title": title, "date": date}


def folder_name(date, title, code=""):
    meta = PM.clean_meta({"date": date, "code": code})
    if not meta.get("date"):
        raise ValueError("укажите дату начала мероприятия")
    t = PS.clean_title(title, 70)
    t = re.sub(r"[\s_]+", "-", t).strip("-")
    if not t:
        raise ValueError("напишите название мероприятия")
    return "_".join([meta["date"]] + ([meta["code"]] if meta.get("code") else []) + [t])


def plan(src, store, date, title, code="", mode="move"):
    """Ничего не меняет: куда и под каким именем ляжет каждый файл."""
    store = PS.validate_store(store)
    src = check_source(src, store)
    if mode not in ("copy", "move"):
        raise ValueError("режим: copy (копировать) или move (перенести)")
    folder = folder_name(date, title, code)
    ddir = os.path.join(store, folder)
    if os.path.normcase(ddir) != os.path.normcase(src) and (PS._inside(ddir, src) or PS._inside(src, ddir)):
        raise ValueError("исходная папка и папка назначения вложены друг в друга")
    if os.path.normcase(ddir) == os.path.normcase(src):
        raise ValueError("папка уже называется так и лежит в фотоархиве")

    media = _walk(src)[0]
    there = collections.defaultdict(list)  # размер → файлы, уже лежащие в папке мероприятия
    last = 0
    numbered = re.compile(re.escape(folder) + r"_(\d+)$", re.I)
    if os.path.isdir(ddir):
        for f in os.listdir(ddir):
            p = os.path.join(ddir, f)
            if os.path.isfile(p):
                there[os.path.getsize(p)].append(p)
                m = numbered.match(os.path.splitext(f)[0])
                if m:
                    last = max(last, int(m.group(1)))

    rows, seen, hashes = [], collections.defaultdict(list), {}

    def digest(p):
        if p not in hashes:
            hashes[p] = PS._sha1(p)
        return hashes[p]

    # при равном времени первым идёт файл с более коротким именем: «IMG_1.jpg», а не «IMG_1 копия.jpg»
    for p in sorted(media, key=lambda x: (taken(x)[0], len(os.path.basename(x)), os.path.basename(x).lower(), x)):
        size = os.path.getsize(p)
        row = {"src": p, "name_old": os.path.relpath(p, src), "taken": taken(p)[0], "size": size, "status": "ok", "dst": "", "name_new": "", "note": ""}
        rows.append(row)
        twin = next((q for q in there.get(size, []) + seen.get(size, []) if digest(q) == digest(p)), None)
        if twin:
            row.update(status="already", note="такой же файл уже есть: " + os.path.basename(twin) + " – остаётся на месте")
            continue
        seen[size].append(p)

    pairs = {}  # RAW и JPEG одного кадра получают один номер
    for r in rows:
        if r["status"] != "ok":
            continue
        stem, ext = os.path.splitext(r["src"])
        key = stem.lower()
        if key in pairs and ext.lower() not in pairs[key]["ext"]:
            n = pairs[key]["n"]
        else:
            last += 1
            n = last
            pairs[key] = {"n": n, "ext": set()}
        pairs[key]["ext"].add(ext.lower())
        r["name_new"] = "%s_%d%s" % (folder, n, ext.lower())
        r["dst"] = os.path.join(ddir, r["name_new"])
        if len(r["dst"]) > PS.MAXPATH or os.path.exists(r["dst"]):
            r.update(status="problem", note="путь слишком длинный – сократите название" if len(r["dst"]) > PS.MAXPATH else "имя уже занято")

    total = {"files": len(rows), "ok": sum(r["status"] == "ok" for r in rows), "already": sum(r["status"] == "already" for r in rows),
             "problem": sum(r["status"] == "problem" for r in rows), "bytes": sum(r["size"] for r in rows if r["status"] == "ok")}
    res = {"ok": True, "src": src, "store": store, "folder": folder, "exists": os.path.isdir(ddir), "mode": mode, "files": rows, "totals": total}
    free = shutil.disk_usage(store).free
    same_disk = os.path.splitdrive(src)[0].lower() == os.path.splitdrive(store)[0].lower()
    if total["bytes"] > free * 0.98 and not (mode == "move" and same_disk and total["ok"] == 0):
        res.update(ok=False, error="на диске фотоархива не хватит места: нужно %d МБ, свободно %d МБ" % (total["bytes"] // 10**6, free // 10**6))
    return res


def _run(pl, code, title):
    batch = "ph_" + datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    g = {"code": code, "title": title, "folder": pl["folder"]}
    failed = []
    try:
        PS._append({"ts": PS._now(), "batch": batch, "op": "batch", "mode": pl["mode"], "store": pl["store"], "codes": [code] if code else [],
                    "files": pl["totals"]["ok"], "folders": [pl["folder"]]})
        _job["batch"] = batch
        for r in pl["files"]:
            if r["status"] != "ok":
                continue
            _job["current"] = r["name_old"]
            try:
                with PS._lock:
                    PS._do_one(batch, pl["mode"], g, dict(r, key=""), pl["store"])
            except (OSError, ValueError) as e:
                failed.append("%s: %s" % (r["name_old"], str(e)[:150]))
            _job["done"] += 1
        _job.update(state="готово", failed=failed, current="")
    except Exception as e:  # журнал не записался и т.п. – говорим прямо, файлы остаются где были
        _job.update(state="ошибка", failed=failed + [str(e)[:200]], current="")


def start(src, store, date, title, code="", mode="move", wait=False):
    """Переместить (или скопировать) по тому же плану в фоне. Ход – status()."""
    with _job_lock:
        if _job["state"] == "идёт":
            raise ValueError("перенос уже идёт – дождитесь окончания")
        pl = plan(src, store, date, title, code, mode)
        if not pl["ok"]:
            raise ValueError(pl["error"])
        if not pl["totals"]["ok"]:
            raise ValueError("переносить нечего: в папке нет новых фото и видео")
        meta = PM.clean_meta({"code": code})
        _job.clear()
        _job.update(state="идёт", done=0, total=pl["totals"]["ok"], mode=mode, src=pl["src"], dst=os.path.join(pl["store"], pl["folder"]),
                    already=pl["totals"]["already"], failed=[], current="")
        t = threading.Thread(target=_run, args=(pl, meta.get("code") or "", title), daemon=True)
        t.start()
    if wait:
        t.join()
    return status()


def status():
    return dict(_job)
