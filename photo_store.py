"""Хранилище фото по мероприятиям (Архивариус 2.4, часть А).

Идея владелец: на диске фото (например E:\\Pictures from Google Photos, он синхронизируется с Google Фото, а папки становятся
альбомами) лежат папки `ГГГГ-ММ-ДД_КОД_Название` – дата начала мероприятия, код мероприятия (тот же, что в папке мероприятия
основного архива, например СЛЕТ16) и полное название; внутри – файлы с правильными именами по стандарту (name_std.py).

Здесь только логика без окна: проверка путей, план раскладки (сухой режим), выполнение (копирование – по умолчанию, перенос – по выбору),
журнал DATA/photo_store_journal.jsonl с откатом, подсказки кодов и поиск по коду.

  план        plan(store, mode, groups)            – ничего не меняет: для каждого файла итоговая папка, имя, статус
  выполнение  apply(store, mode, groups, dry=…)    – dry=True: то же, что план, плюс проверка места; иначе копирует/переносит
  откат       rollback(batch)                      – копия удаляется (если не менялась), перенос возвращается на прежнее место
  код         suggest_codes(events_dir, store), find_code(code, store, events_dir)

Исходные файлы при копировании не трогаются. Имя занято → _2, _3…; уже лежащий там такой же файл (размер и SHA-1) не дублируется.
Переносимые файлы пишутся ещё и в live_actions.jsonl (op=move/back), чтобы программа знала, где файл теперь.
"""
import datetime, hashlib, json, os, re, shutil, threading

import name_std as NS
import photo_manual as PM
from common import DATA, MOUNT

JOURNAL = os.path.join(DATA, "photo_store_journal.jsonl")
MAXPATH = 250
BADCH = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
_lock = threading.RLock()


# ---------- проверка путей ----------
def validate_store(path):
    """Путь хранилища: абсолютный существующий каталог, не корень диска, без «..», не внутри архива на Диске.
    Возвращает нормализованный путь или ValueError с понятным текстом."""
    p = (path or "").strip().strip('"')
    if not p:
        raise ValueError("путь хранилища не задан (Настройки → Фото → Хранилище фото)")
    if re.search(r'[*?"<>|\x00-\x1f]', p):
        raise ValueError("в пути есть недопустимые символы")
    if not os.path.isabs(p):
        raise ValueError("нужен полный путь, например E:\\Pictures from Google Photos")
    if ".." in re.split(r"[\\/]+", p):
        raise ValueError("«..» в пути хранилища не допускается")
    p = os.path.normpath(p)
    if os.path.dirname(p) == p:
        raise ValueError("укажите папку, а не корень диска")
    if not os.path.isdir(p):
        raise ValueError("папки нет: " + p)
    for bad in (MOUNT, DATA):
        if bad and _inside(p, bad):
            raise ValueError("хранилище не может лежать внутри архива на Диске или в папке данных программы")
    return p


def _inside(child, parent):
    c, p = os.path.normcase(os.path.abspath(child)), os.path.normcase(os.path.abspath(parent))
    try:
        return os.path.commonpath([c, p]) == p
    except ValueError:  # разные диски
        return False


def clean_title(t, n=80):
    t = BADCH.sub("-", (t or "").strip())
    t = re.sub(r"\s+", " ", t).strip(" .-")
    if len(t) > n:
        t = t[:n].rsplit(" ", 1)[0].strip(" .-") if " " in t[:n] else t[:n]
    return t


def folder_name(date, code, title):
    """`ГГГГ-ММ-ДД_КОД_Название`; без названия – `ГГГГ-ММ-ДД_КОД`. Неверные дата/код – ValueError."""
    meta = PM.clean_meta({"date": date, "code": code})
    if not meta.get("date"):
        raise ValueError("не задана дата начала мероприятия")
    if not meta.get("code"):
        raise ValueError("не задан код мероприятия")
    t = clean_title(title)
    return "_".join([meta["date"], meta["code"]] + ([t] if t else []))


def _slug(title, code):
    s = NS.title(NS._part(clean_title(title) or code, 50))
    return s or code


def _sha1(p):
    h = hashlib.sha1()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _same_file(a, b):
    try:
        return os.path.getsize(a) == os.path.getsize(b) and _sha1(a) == _sha1(b)
    except OSError:
        return False


# ---------- план ----------
def plan(store, mode, groups):
    """groups: [{id, code, title, date, files: [{key, src, name, taken}]}]; name – предложенное имя (стандарт name_std),
    taken – время съёмки «ГГГГ-ММ-ДД ЧЧ:ММ:СС» или ''. Ничего не создаёт.
    Возвращает {ok, store, mode, groups: [{id, folder, code, files: [...], errors}], totals}."""
    store = validate_store(store)
    if mode not in ("copy", "move"):
        raise ValueError("режим: copy (копировать) или move (перенести)")
    reserved = set()  # пути, занятые в этом же плане
    out, tot = [], {"files": 0, "ok": 0, "already": 0, "missing": 0, "problem": 0, "bytes": 0}
    for g in groups:
        o = {"id": g.get("id", ""), "code": g.get("code", ""), "title": g.get("title", ""), "folder": "", "files": [], "errors": []}
        try:
            o["folder"] = folder_name(g.get("date"), g.get("code"), g.get("title"))
        except ValueError as e:
            o["errors"].append(str(e))
        out.append(o)
        if o["errors"]:
            tot["problem"] += len(g.get("files") or [])
            tot["files"] += len(g.get("files") or [])
            continue
        ddir = os.path.join(store, o["folder"])
        slug = _slug(g.get("title"), o["code"])
        seq = 0
        for f in sorted(g.get("files") or [], key=lambda x: (x.get("taken") or "~", x.get("name") or "")):
            seq += 1
            tot["files"] += 1
            src = f.get("src") or ""
            ext = os.path.splitext(src)[1] or os.path.splitext(f.get("name") or "")[1]
            row = {"key": f.get("key"), "src": src, "name_old": os.path.basename(src), "name_new": "", "dst": "", "status": "ok", "note": "", "std_ok": True}
            o["files"].append(row)
            if not src or not os.path.isfile(src):
                row.update(status="missing", note="файла нет на месте: " + (src or "?"))
                tot["missing"] += 1
                continue
            row["size"] = os.path.getsize(src)
            name = _clean(f.get("name") or "", ext)
            if not name or not NS.name_ok(name):
                day = ((f.get("taken") or "")[:10] or g.get("date") or "")
                name = _clean("%s_%s-%03d" % (day, slug, seq) + ext, ext)
                row["std_ok"] = bool(NS.name_ok(name))
                row["note"] = "предложенное имя не по стандарту – имя собрано из даты и названия"
            row["name_new"] = name
            dst = os.path.join(ddir, name)
            k = 1
            stem, e2 = os.path.splitext(dst)
            while True:
                dn = os.path.normcase(dst)
                if dn in reserved:
                    k += 1
                    dst = "%s_%d%s" % (stem, k, e2)
                    continue
                if os.path.exists(dst):
                    if os.path.normcase(os.path.abspath(dst)) == os.path.normcase(os.path.abspath(src)) or _same_file(src, dst):
                        row.update(status="already", note="такой файл уже лежит в хранилище", dst=dst)
                        break
                    k += 1
                    dst = "%s_%d%s" % (stem, k, e2)
                    continue
                row["dst"] = dst
                break
            if row["status"] == "already":
                tot["already"] += 1
                continue
            if len(dst) > MAXPATH:
                row.update(status="problem", note="путь длиннее %d знаков – сократите название" % MAXPATH)
                tot["problem"] += 1
                continue
            if k > 1:
                row["note"] = (row["note"] + "; " if row["note"] else "") + "имя занято – добавлен номер _%d" % k
            row["name_new"] = os.path.basename(dst)
            reserved.add(os.path.normcase(dst))
            tot["ok"] += 1
            tot["bytes"] += row["size"]
    return {"ok": True, "store": store, "mode": mode, "groups": out, "totals": tot}


def _clean(name, ext):
    name = BADCH.sub("-", (name or "").strip()).rstrip(". ")
    if not name:
        return ""
    nx = os.path.splitext(name)[1]
    if ext and not (nx and 1 < len(nx) <= 6 and any(ch.isalpha() for ch in nx)):
        name += ext
    return name


# ---------- журнал ----------
def _rows():
    out = []
    if os.path.exists(JOURNAL):
        for l in open(JOURNAL, encoding="utf-8"):
            try:
                out.append(json.loads(l))
            except ValueError:
                pass
    return out


def _append(*rows):
    with open(JOURNAL, "a", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def _live_log(row):
    import live_exec as LX
    with LX._lock, open(LX.LIVE, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def _now():
    return datetime.datetime.now().isoformat(timespec="seconds")


# ---------- выполнение ----------
def apply(store, mode, groups, dry=True):
    """dry=True (по умолчанию!) – ничего не меняет, но проверяет то же, что и настоящий запуск, плюс место на диске.
    dry=False – копирует/переносит по плану и пишет журнал. Возвращает план с полем result у файлов."""
    with _lock:
        pl = plan(store, mode, groups)
        t = pl["totals"]
        pl["dry"] = bool(dry)
        try:
            free = shutil.disk_usage(pl["store"]).free
        except OSError:
            free = None
        pl["free_bytes"] = free
        if mode == "copy" and free is not None and t["bytes"] > free * 0.98:
            pl["ok"] = False
            pl["error"] = "на диске хранилища не хватит места: нужно %d МБ, свободно %d МБ" % (int(t["bytes"] / 1e6), int(free / 1e6))
        if dry or not pl["ok"]:
            for g in pl["groups"]:
                for r in g["files"]:
                    r["result"] = "будет: " + ("скопирован" if mode == "copy" else "перенесён") if r["status"] == "ok" else r["status"]
            return pl
        batch = "ph_" + datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        used = {r.get("batch") for r in _rows()}
        n = 1
        while batch in used:  # две раскладки в одну секунду – разные номера
            n += 1
            batch = "ph_%s_%d" % (datetime.datetime.now().strftime("%Y%m%d_%H%M%S"), n)
        pl["batch"] = batch
        codes = sorted({g["code"] for g in pl["groups"] if g["code"]})
        _append({"ts": _now(), "batch": batch, "op": "batch", "mode": mode, "store": pl["store"], "codes": codes,
                 "files": t["ok"], "folders": [g["folder"] for g in pl["groups"] if g["folder"]]})
        done = fail = 0
        for g in pl["groups"]:
            for r in g["files"]:
                if r["status"] != "ok":
                    r["result"] = r["status"]
                    continue
                try:
                    _do_one(batch, mode, g, r, pl["store"])
                    r["result"] = "скопирован" if mode == "copy" else "перенесён"
                    done += 1
                except (OSError, ValueError) as e:
                    r["status"], r["result"], r["note"] = "problem", "ошибка", str(e)[:200]
                    fail += 1
        pl["done"], pl["failed"] = done, fail
        return pl


def _do_one(batch, mode, g, r, store):
    src, dst = r["src"], r["dst"]
    if not _inside(dst, store):  # страховка: итоговый путь обязан остаться внутри хранилища
        raise ValueError("путь вне хранилища: " + dst)
    if os.path.exists(dst):  # между планом и выполнением имя заняли
        stem, ext = os.path.splitext(dst)
        k = 2
        while os.path.exists("%s_%d%s" % (stem, k, ext)):
            k += 1
        dst = r["dst"] = "%s_%d%s" % (stem, k, ext)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    size = os.path.getsize(src)
    tmp = dst + ".part"
    shutil.copy2(src, tmp)
    if os.path.getsize(tmp) != size:
        os.remove(tmp)
        raise OSError("копия не совпала по размеру")
    os.replace(tmp, dst)
    if mode == "move":
        os.remove(src)  # копия проверена по размеру – исходный можно убрать (журнал помнит, откуда он)
    row = {"ts": _now(), "batch": batch, "op": mode, "key": r["key"], "from": src, "to": dst, "size": size, "code": g["code"],
           "title": g["title"], "folder": g["folder"], "store": store}
    _append(row)
    if mode == "move" and r.get("key"):
        _live_log({"ts": row["ts"], "key": r["key"], "op": "move", "from": src, "to": dst, "size": size, "reason": "хранилище фото: " + g["code"]})


# ---------- откат ----------
def batches():
    """Раскладки из журнала (новые первыми): id, режим, коды, сколько файлов, сколько уже откачено."""
    rows = _rows()
    meta, cnt, back = {}, {}, {}
    for r in rows:
        b = r.get("batch")
        if r.get("op") == "batch":
            meta[b] = r
        elif r.get("op") in ("copy", "move"):
            cnt[b] = cnt.get(b, 0) + 1
        elif r.get("op") == "rollback":
            back[b] = back.get(b, 0) + 1
    out = [{"batch": b, "ts": m.get("ts"), "mode": m.get("mode"), "store": m.get("store"), "codes": m.get("codes") or [],
            "folders": m.get("folders") or [], "files": cnt.get(b, 0), "rolled_back": back.get(b, 0)} for b, m in meta.items()]
    return out[::-1]  # новые первыми (порядок записи в журнале)


def rollback(batch):
    """Откатить раскладку целиком. Копия удаляется, только если она на месте и не менялась (тот же размер); перенос возвращается
    на прежнее место, если оно свободно. Что откатить нельзя – остаётся и описано в notes."""
    with _lock:
        rows = _rows()
        meta = next((r for r in rows if r.get("batch") == batch and r.get("op") == "batch"), None)
        if not meta:
            raise ValueError("такой раскладки в журнале нет")
        done_to = {r.get("to") for r in rows if r.get("batch") == batch and r.get("op") == "rollback"}
        store, notes, ok = meta.get("store") or "", [], 0
        for r in [r for r in rows if r.get("batch") == batch and r.get("op") in ("copy", "move")][::-1]:
            to, frm = r.get("to"), r.get("from")
            if to in done_to:
                continue
            if not store or not _inside(to, store):
                notes.append("пропущено, путь вне хранилища: " + str(to))
                continue
            if not os.path.isfile(to):
                notes.append("файла уже нет: " + to)
                continue
            if os.path.getsize(to) != r.get("size"):
                notes.append("файл изменён после раскладки – не трогаю: " + to)
                continue
            if r["op"] == "copy":
                os.remove(to)
            else:
                if os.path.exists(frm):
                    notes.append("на прежнем месте уже есть файл – не возвращаю: " + frm)
                    continue
                os.makedirs(os.path.dirname(frm), exist_ok=True)
                shutil.move(to, frm)
                if r.get("key"):
                    _live_log({"ts": _now(), "key": r["key"], "op": "back", "from": to, "to": frm, "size": r.get("size"),
                               "reason": "откат раскладки хранилища " + batch})
            _append({"ts": _now(), "batch": batch, "op": "rollback", "key": r.get("key"), "to": to, "from": frm})
            ok += 1
            _prune(os.path.dirname(to), store)
        return {"ok": True, "rolled_back": ok, "notes": notes}


def _prune(d, store):
    """Убрать опустевшие папки, созданные раскладкой (до корня хранилища, сам корень остаётся)."""
    while _inside(d, store) and os.path.normcase(os.path.abspath(d)) != os.path.normcase(os.path.abspath(store)):
        try:
            os.rmdir(d)
        except OSError:
            return
        d = os.path.dirname(d)


# ---------- коды мероприятий ----------
CODE_AFTER_DATE = re.compile(r"^(\d{4}-\d{2}-\d{2})_([A-Za-zА-Яа-яЁё]{2,}[0-9]{0,4})_(.+)$")
CODE_FIRST = re.compile(r"^([A-ZА-ЯЁ]{2,}[0-9]{1,4})(?:[\s_\-]+(.+))?$")


def code_of_folder(name):
    """(код, название, дата) из имени папки или None: `2016-07-15_СЛЕТ16_Летний слет`, `СЛЕТ16 Летний слет`."""
    m = CODE_AFTER_DATE.match(name)
    if m:
        return m.group(2), m.group(3), m.group(1)
    m = CODE_FIRST.match(name)
    if m:
        return m.group(1), m.group(2) or "", ""
    return None


def _scan(root, depth):
    if depth < 0 or not root or not os.path.isdir(root):
        return
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return
    for n in names:
        p = os.path.join(root, n)
        if os.path.isdir(p):
            yield n, p
            yield from _scan(p, depth - 1)


def suggest_codes(events_dir="", store=""):
    """Подсказки кода: папки мероприятий отдела (…/Документы/Мероприятия) и уже созданные папки хранилища.
    Код берётся из имени папки (см. code_of_folder); папки без кода в имени не предлагаются."""
    found = {}
    for src, root, depth in (("мероприятие отдела", events_dir, 3), ("хранилище", store, 0)):
        for n, p in _scan(root, depth):
            c = code_of_folder(n)
            if c:
                found.setdefault(c[0].upper(), {"code": c[0], "title": c[1], "date": c[2], "source": src, "folder": n})
    return sorted(found.values(), key=lambda x: x["code"])


def find_code(code, store="", events_dir=""):
    """Всё, что связано с кодом: папки хранилища, папки мероприятия отдела, раскладки из журнала."""
    c = (code or "").strip().upper()
    if not c:
        raise ValueError("введите код мероприятия")
    res = {"code": code, "store": [], "events": [], "batches": []}
    for key, root, depth in (("store", store, 0), ("events", events_dir, 3)):
        for n, p in _scan(root, depth):
            cf = code_of_folder(n)
            if cf and cf[0].upper() == c:
                res[key].append(p)
    res["batches"] = [b for b in batches() if c in [x.upper() for x in b["codes"]]]
    return res
