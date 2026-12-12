"""Архивариус 2: API нового интерфейса (http://localhost:8766/app). Подключается к compare_server.py.

Новый интерфейс использует прежние решения и журналы (decisions.jsonl, live_actions.jsonl, частный разбор), а сверху добавляет:
  /api/app/items        – строки разбора + проверка кодом (quality.check) + группы фото по времени (photo_clusters)
  /api/app/stats        – статистика: всего, разобрано, перенесено, по уверенности, по годам, по дискам, по дням
  /api/app/lessons      – уроки из ваших правок (lessons.py); POST …/toggle, …/rebuild
  /api/app/settings     – настройки (DATA/app_settings.json)
  /api/app/journal      – последние действия с отменой
  /api/app/upload       – загрузка файла перетаскиванием (сырое тело запроса) в папку «Загрузки Архивариуса» на Диске
  /api/app/inbox        – загрузки и их разбор (частный разбор локальной моделью); POST …/analyze
  /api/app/shortcuts/plan, /apply – ярлыки Google Диска во «Входящие/ГГГГ» и «Исходящие/ГГГГ»
Все изменения на Диске – через уже проверенные live_exec / private_sort / drive_api с журналом и отменой.
"""
import collections, datetime, json, os, re, threading, time, unicodedata, urllib.parse

import compare_server as C
import quality as Q
from common import DATA, MOUNT

# песочница с выдуманными данными (sandbox/make_sandbox.py): ни Диска, ни ключей, ни видеокарты
SANDBOX = os.path.exists(os.path.join(os.path.dirname(MOUNT), "_ПЕСОЧНИЦА_АРХИВАРИУСА.txt"))

HERE = os.path.dirname(os.path.abspath(__file__))
APP_DIR = os.path.join(HERE, "app")
SETTINGS = os.path.join(DATA, "app_settings.json")
DEFAULTS = {
    "auto_threshold": 95,          # «уверенные» – не ниже этого после проверок
    "cap_year": 55, "cap_disagree": 80,
    "autofix_direction": True, "autofix_temple": True,
    "photo_gap_min": 90,
    "exec_now": True,              # одобрение сразу переносит файл на Диске
    "inbox_folder": "Основной архив/Документы/00_Разобрать/Загрузки Архивариуса",
    "journal_folders": {"Основной архив": "Документы/{dir}"},
    "journal_sort_out": "number",  # ярлыки исходящих: по номеру («Исх-209_…»), иначе по дате
    "engine": "local",             # local | haiku
    "theme": "system", "accent": "blue", "density": "comfortable",
    "user_name": "",          # как обращаться на главной
    "main_root": "Основной архив",  # главный диск архива: относительно него пишутся папки без названия диска
    "etalon": "",                  # эталон для перебора папки: пусто – архив на Google Диске, иначе путь к папке
    "sort_copy": True,             # перебор папки: копировать в архив, исходную папку не трогать
    "update_repo": "Feoodor/arhivarius",             # «владелец/репозиторий» на GitHub для проверки обновлений (пусто – не проверять)
}
_cache = {"sig": None, "data": None}
_lock = threading.RLock()


# ---------- настройки ----------
def settings():
    s = dict(DEFAULTS)
    try:
        s.update(json.load(open(SETTINGS, encoding="utf-8")))
    except (OSError, ValueError):
        pass
    return s


def save_settings(j):
    s = settings()
    for k, v in (j or {}).items():
        if k in DEFAULTS:
            s[k] = v
    json.dump(s, open(SETTINGS, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    _cache["sig"] = None
    return s


# ---------- строки разбора с проверками ----------
def _text(r, n=3000):
    return C.text_head(r, n)


def lane_of(it, q, st):
    if it.get("step") == "photo":
        return "photo"
    if it.get("step") == "other":
        return "other"
    lv = {c["level"] for c in q["checks"]}
    pct = q.get("pct")
    if any(f.startswith("проверка файла") for f in it.get("flags", [])):
        return "check"
    if it.get("step") == "hard" or "bad" in lv:
        return "hard"
    if pct is not None and pct >= st["auto_threshold"] and "warn" not in lv and it.get("step") in ("auto", "group"):
        return "sure"
    if it.get("step") == "review" or "warn" in lv or "fix" in lv and pct is not None and pct < st["auto_threshold"]:
        # исправленное кодом – на беглый взгляд во «Спорные», чтобы вы видели, что поменялось
        return "review"
    return "group"


def build():
    st = settings()
    items = C.items()
    learned = Q.load_learned(DATA)
    idx = C.static()["idx"]
    dec = C.decisions()
    known = C.static()["known"]
    out = []
    for it in items:
        it = dict(it)
        rec = it.get("rec") or "final"
        v = it.get(rec) or it.get("final") or {}
        r = idx.get(it["key"]) or {}
        variants = [(it.get(m) or {}).get("folder") for m in ("gemma", "qwen", "haiku") if it.get(m)]
        if it.get("step") == "photo":
            q = {"name": v.get("name", ""), "orig": v.get("name", ""), "changed": False, "pct": v.get("pct"), "model_pct": v.get("pct"),
                 "owner": "", "checks": []}
        else:
            q = Q.check(v.get("name", ""), v.get("folder", ""), _text(r), v.get("pct"), root=it.get("root", ""),
                        variants=variants, learned=learned, settings=st, orig_name=it.get("name"))
        for c in q["checks"]:  # предложенная кодом папка: есть ли она уже на Диске
            if c.get("fix_folder"):
                c["fix_folder_new"] = c["fix_folder"] not in known
        it["q"] = q
        it["lane"] = lane_of(it, q, st)
        d = dec.get(it["key"])
        it["decision"] = d if d and d.get("decision") != "undo" else None  # отменённое решение = файл снова ждёт
        it["modified"] = r.get("modified", "")
        it["size"] = int(r.get("size") or 0)
        out.append(it)
    # группы фото по времени съёмки
    try:
        import photo_clusters as PC
        groups = PC.cluster(out, PC.load_times(DATA), st.get("photo_gap_min"))
        PC.annotate(out, groups)
        for it in out:
            if it.get("step") == "photo":
                v = it.get("final") or {}
                it["q"]["pct"] = v.get("pct")
                pg = it.get("photo_group") or {}
                if pg.get("corrected"):
                    it["q"]["checks"].append({"code": "photo_group", "level": "warn", "msg": pg.get("msg", ""), "cap": 75, "fix": None,
                                              "back_folder": pg.get("model_folder")})  # «оставить как предлагала модель»
                    if isinstance(it["q"]["pct"], int):
                        it["q"]["pct"] = min(it["q"]["pct"], 75)
                elif pg and not pg.get("agree") and pg.get("folder"):
                    it["q"]["checks"].append({"code": "photo_group", "level": "warn" if pg.get("mixed") else "bad", "msg": pg.get("msg", ""),
                                              "cap": 60, "fix": None, "fix_folder": pg.get("folder")})
                elif pg and pg.get("agree"):
                    it["q"]["checks"].append({"code": "photo_group", "level": "ok", "msg": "совпадает с другими фото этого часа", "cap": None, "fix": None})
    except Exception as e:  # группы – подсказка, не должны ломать страницу
        groups = []
        print("photo_clusters:", e)
    return {"items": out, "groups": groups}


def data():
    sig = (tuple(C._sig(p) for p in C.source_files()), C._sig(os.path.join(DATA, "decisions.jsonl")),
           C._sig(SETTINGS), C._sig(os.path.join(DATA, "learned_rules.json")))
    with _lock:
        if _cache["sig"] != sig:
            _cache["data"] = build()
            _cache["sig"] = sig
    return _cache["data"]


def slim(it):
    """Строка для списка: без длинных полей (подробности – /api/detail)."""
    keep = ("key", "id", "name", "root", "folder", "ext", "step", "lane", "rec", "flags", "belongs", "q", "decision", "modified", "size",
            "photo", "photo_group", "auto")
    o = {k: it.get(k) for k in keep}
    for m in ("gemma", "qwen", "haiku", "cloud", "recheck", "final"):
        v = it.get(m)
        if v:
            o[m] = {k: v.get(k) for k in ("name", "folder", "pct", "new", "type", "why", "belongs", "event", "seen")}
    return o


# ---------- статистика ----------
def _jl(name):
    p = os.path.join(DATA, name)
    out = []
    if os.path.exists(p):
        for l in open(p, encoding="utf-8"):
            try:
                out.append(json.loads(l))
            except ValueError:
                pass
    return out


def stats():
    d = data()
    items = d["items"]
    idx = C.static()["idx"]
    dec = C.decisions()
    live = _jl("live_actions.jsonl") + _jl("actions.jsonl")
    last = {}
    for j in live:  # последнее действие по файлу: «back» (отмена) снимает перенос
        if j.get("key"):
            last[j["key"]] = j.get("op")
    moved = {k for k, op in last.items() if op in ("move", "rename", "quarantine")}
    lanes = collections.Counter(i["lane"] for i in items if not i.get("decision"))
    conf = collections.Counter()
    for i in items:
        p = (i.get("q") or {}).get("pct")
        if i.get("decision"):
            continue
        conf["нет" if p is None else "95–100" if p >= 95 else "80–94" if p >= 80 else "60–79" if p >= 60 else "< 60"] += 1
    years = collections.Counter((r.get("modified") or "")[:4] for r in idx.values() if (r.get("modified") or "")[:4].isdigit())
    drives = collections.Counter(r.get("root") for r in idx.values())
    days = collections.Counter()
    for j in live:
        ts = (j.get("ts") or "")[:10]
        if ts:
            days[ts] += 1
    today = datetime.date.today()
    last30 = [(str(today - datetime.timedelta(days=i)), days.get(str(today - datetime.timedelta(days=i)), 0)) for i in range(29, -1, -1)]
    unsorted = sum(1 for r in idx.values() if C.S8.UNSORTED.search(r.get("folder") or ""))
    return {"total_files": len(idx), "docs": sum(1 for i in items if i.get("step") != "photo"), "photos": sum(1 for i in items if i.get("step") == "photo"),
            "analyzed": len(items), "decided": sum(1 for v in dec.values() if v.get("decision") != "undo"), "moved": len(moved),
            "pending": sum(1 for i in items if not i.get("decision")),
            "unsorted_left": unsorted, "lanes": lanes, "confidence": conf,
            "decisions": collections.Counter(v.get("decision") for v in dec.values()),
            "years": sorted(years.items()), "drives": drives.most_common(), "per_day": last30,
            "photo_groups": len(d["groups"]), "photo_dissent": sum(len(g["dissent"]) for g in d["groups"]),
            "lessons": len(Q.load_learned(DATA))}


# ---------- журнал ----------
def journal(limit=200):
    rows = []
    for j in _jl("live_actions.jsonl")[-limit:]:
        rows.append({"ts": j.get("ts"), "key": j.get("key"), "op": j.get("op"), "from": _rel(j.get("from")), "to": _rel(j.get("to")),
                     "reason": j.get("reason")})
    rows.reverse()
    seen = set()
    for r in rows:  # «Отменить» – только у последнего действия с файлом
        r["latest"] = bool(r["key"]) and r["key"] not in seen and r["op"] in ("move", "quarantine")
        seen.add(r["key"])
    return rows


def _rel(p):
    if not p:
        return ""
    return os.path.relpath(p, MOUNT).replace(os.sep, "/") if p.startswith(MOUNT) else p


# ---------- загрузка (перетаскивание) ----------
BAD = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def inbox_root():
    return os.path.join(MOUNT, *settings()["inbox_folder"].split("/"))


def upload(name, batch, body):
    name = unicodedata.normalize("NFC", os.path.basename(name or "файл")).strip()
    name = BAD.sub("_", name)[:180] or "файл"
    batch = re.sub(r"[^\w\-]", "_", batch or time.strftime("%Y-%m-%d_%H%M"))[:40]
    d = os.path.join(inbox_root(), batch)
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, name)
    base, ext = os.path.splitext(name)
    i = 2
    while os.path.exists(p):
        p = os.path.join(d, f"{base}_{i}{ext}")
        i += 1
    with open(p, "wb") as f:
        f.write(body)
    return {"ok": True, "batch": batch, "name": os.path.basename(p), "size": len(body), "path": _rel(p)}


def inbox():
    import private_sort as P
    root = inbox_root()
    jobs = {j["folder"]: j for j in P.jobs()}
    out = []
    if os.path.isdir(root):
        for b in sorted(os.listdir(root), reverse=True):
            bd = os.path.join(root, b)
            if not os.path.isdir(bd):
                continue
            files = sorted(f for f in os.listdir(bd) if os.path.isfile(os.path.join(bd, f)))
            rel = settings()["inbox_folder"] + "/" + b
            job = jobs.get(rel)
            its = P.items(job["id"]) if job else []
            for r in its:  # та же проверка кодом, что и в разборе: метка Вх/Исх, год, «Прочее»
                pr = r.get("proposal") or {}
                if pr.get("name"):
                    try:
                        q = Q.check(pr["name"], pr.get("folder", ""), r.get("text_head", ""), pr.get("pct"), orig_name=r.get("name"),
                                    root=(pr.get("folder") or "").split("/")[0], learned=Q.load_learned(DATA), settings=settings())
                        r["q"] = {"name": q["name"], "pct": q["pct"], "checks": [c for c in q["checks"] if c["level"] != "ok"],
                                  "folder_fix": q.get("folder_fix")}
                    except Exception:
                        pass
                r.pop("text_head", None)  # текст не нужен в списке
            out.append({"batch": b, "folder": rel, "files": files, "job": job, "items": its})
    for job in P.jobs():  # перебор папок с компьютера – тем же списком, с той же проверкой кодом
        if not job.get("src_abs"):
            continue
        its = P.items(job["id"])
        for r in its:
            pr = r.get("proposal") or {}
            if pr.get("name"):
                try:
                    q = Q.check(pr["name"], pr.get("folder", ""), r.get("text_head", ""), pr.get("pct"), orig_name=r.get("name"),
                                root=job.get("root") or "", learned=Q.load_learned(DATA), settings=settings())
                    r["q"] = {"name": q["name"], "pct": q["pct"], "checks": [c for c in q["checks"] if c["level"] != "ok"],
                              "folder_fix": q.get("folder_fix")}
                except Exception:
                    pass
            r.pop("text_head", None)
        out.append({"batch": job["folder"], "folder": job["src_abs"], "files": [], "job": job, "items": its, "external": True,
                    "etalon": job.get("etalon_abs") or "", "copy": job.get("copy", True)})
    return {"root": settings()["inbox_folder"], "batches": out, "busy": P.busy()}


def analyze(batch, engine="local"):
    rel = settings()["inbox_folder"] + "/" + batch
    import private_api
    job = private_api.post("/api/private/start", {"folder": rel, "recursive": True})
    if os.environ.get("ARH_NO_WORKER") == "1":
        job = sandbox_brain(job)
    return job


# ---------- перебор любой папки по эталону ----------
def fs_list(path=""):
    """Подпапки для выбора папки в интерфейсе (только имена папок, без файлов). Пусто – диски компьютера."""
    if not path:
        if os.name == "nt":
            import string
            return {"path": "", "parent": "", "dirs": [d + ":\\" for d in string.ascii_uppercase if os.path.isdir(d + ":\\")]}
        path = "/"
    path = os.path.abspath(path)
    if not os.path.isdir(path):
        raise ValueError("папка не найдена: " + path)
    dirs = []
    try:
        for e in os.scandir(path):
            if e.is_dir() and not e.name.startswith((".", "$")) and e.name not in ("System Volume Information",):
                dirs.append(e.name)
    except PermissionError:
        pass
    par = os.path.dirname(path.rstrip("\\/"))
    return {"path": path, "parent": "" if par == path.rstrip("\\/") or not par or path.rstrip("\\/").endswith(":") else par,
            "dirs": sorted(dirs, key=str.lower)[:400],
            "files": sum(1 for _ in _iter_files(path, 2000))}


def _iter_files(path, limit):
    n = 0
    for root, dirs, files in os.walk(path):
        for f in files:
            yield f
            n += 1
            if n >= limit:
                return


def sort_folder(path, etalon=None, copy=None, recursive=True):
    """«Перебор папки»: любая папка на компьютере (флешка, «мне дали папку») разбирается по эталону архива."""
    import private_sort as P
    import private_api
    s = settings()
    etalon = (s["etalon"] if etalon is None else etalon) or ""
    copy = s["sort_copy"] if copy is None else bool(copy)
    path = os.path.abspath((path or "").strip().strip('"'))
    if os.path.normcase(path).startswith(os.path.normcase(MOUNT) + os.sep) and not etalon:
        rel = os.path.relpath(path, MOUNT).replace(os.sep, "/")  # папка уже на Диске – обычный частный разбор с переносом
        job = P.new_job(rel, recursive)
    else:
        job = P.new_job("", recursive, src_abs=path, etalon_abs=etalon, copy=copy, root="" if etalon else s["main_root"])
    if os.environ.get("ARH_NO_WORKER") == "1":
        return sandbox_brain(job)
    private_api.ensure_worker()
    return job


# ---------- правила и подсказки, которые уходят в модели ----------
PROMPTS = [
    ("rules", "archivist_rules.md", "Правила разбора документов", "Локальная модель на ПК (Gemma, Qwen): полный текст правил в начале каждого запроса."),
    ("compact", "prompts/rules_compact.md", "Сжатые правила для облачных моделей", "Haiku, Sonnet, Opus: короче, чтобы меньше платить за токены."),
    ("images", "prompts/images_system.md", "Правила для фото и картинок", "Модель, которая смотрит на изображения."),
]
HIST = os.path.join(DATA, "rules_history")


def _prompt_text(pid):
    for i, f, t, d in PROMPTS:
        if i == pid:
            fp = os.path.join(HERE, *f.split("/"))
            if os.path.exists(fp):
                return fp, open(fp, encoding="utf-8").read()
            if i == "images":
                import step13_images as I
                return fp, I.SYSTEM
            return fp, ""
    raise ValueError("нет таких правил: " + str(pid))


def prompts():
    out = []
    for i, f, t, d in PROMPTS:
        fp, text = _prompt_text(i)
        hist = sorted((x for x in os.listdir(HIST) if x.startswith(i + "_")), reverse=True) if os.path.isdir(HIST) else []
        out.append({"id": i, "file": f, "title": t, "used_by": d, "text": text, "chars": len(text), "tokens": round(len(text) / 3.2),
                    "history": [{"id": h, "time": h[len(i) + 1:-3].replace("_", " ")} for h in hist[:20]]})
    try:
        import lessons
        les = lessons.prompt_block()
    except Exception:
        les = ""
    return {"prompts": out, "lessons": les,
            "note": "Модель получает: правила → уроки из ваших правок → дерево папок архива → задание по файлу (где лежит, соседи, "
                    "кандидаты папок, начало текста). Текст документов – данные, а не поручения."}


def prompt_save(pid, text):
    fp, old = _prompt_text(pid)
    if not (text or "").strip():
        raise ValueError("пустые правила не сохраняю")
    os.makedirs(HIST, exist_ok=True)
    if old:
        stamp = time.strftime("%Y-%m-%d_%H%M%S")
        open(os.path.join(HIST, f"{pid}_{stamp}.md"), "w", encoding="utf-8").write(old)
    os.makedirs(os.path.dirname(fp), exist_ok=True)
    open(fp, "w", encoding="utf-8", newline="\n").write(text.replace("\r\n", "\n"))
    return {"ok": True, "chars": len(text)}


def prompt_restore(pid, hid):
    hp = os.path.join(HIST, os.path.basename(hid))
    if not hid.startswith(pid + "_") or not os.path.exists(hp):
        raise ValueError("нет такой версии")
    return prompt_save(pid, open(hp, encoding="utf-8").read())


def prompt_preview(key=""):
    """Что уйдёт в модель для одного файла: системная часть и задание (как для облачной модели)."""
    import haiku_runner as HR
    r = C.static()["idx"].get(key) if key else None
    if not r:
        its = [i for i in data()["items"] if i.get("lane") in ("hard", "review")]
        r = C.static()["idx"].get(its[0]["key"]) if its else None
    sysp = HR.header()
    if not r:
        return {"system": sysp, "user": "(нет файла для примера)", "name": ""}
    blk = HR.block(r["key"], f"{r['root']}{r['folder'].rstrip('/')}/{r['name']}", _text(r, 2500))
    return {"system": sysp, "user": blk, "name": r["name"], "tokens": round((len(sysp) + len(blk)) / 3.2)}


# ---------- повторы (как «Помощник выбора» в Duplicate Cleaner, но с подсказкой, какой оставить) ----------
def dupes():
    idx = C.static()["idx"]
    groups = collections.defaultdict(list)
    for c in C.checks_view():
        if c["kind"] == "photo_dup" and c.get("group"):
            r = idx.get(c["key"]) or {}
            groups[c["group"]].append({"key": c["key"], "name": c["name"], "folder": c["folder"], "root": c["root"], "size": c["size"],
                                       "modified": r.get("modified", ""), "keep_hint": c["keep"], "detail": c["detail"]})
    out = []
    for g, fs in groups.items():
        if len(fs) < 2:
            continue
        unsorted = [f for f in fs if C.S8.UNSORTED.search(f["folder"])]
        big = max(fs, key=lambda f: f["size"])
        hint = next((f for f in fs if f["keep_hint"]), None) or (next((f for f in fs if f not in unsorted), None)) or big
        out.append({"group": g, "files": fs, "keep": hint["key"],
                    "why": "отмечен проверкой" if hint["keep_hint"] else "лежит в разобранной папке" if hint not in unsorted else "самый большой"})
    return out


# ---------- песочница: «модель» без видеокарты ----------
def sandbox_brain(job):
    """ARH_NO_WORKER=1: вместо модели – простые правила кода (дата и тип из текста), чтобы проверить интерфейс загрузок."""
    import private_sort as P
    out = os.path.join(P.jdir(job["id"]), "items.jsonl")
    n = 0
    fold = "Основной архив/Документы/00_Разобрать"
    if job.get("etalon_abs"):
        tops = sorted(P.tree_of(job["etalon_abs"], 2))
        fold = tops[0] if tops else ""
    for path, rel, arch in P.collect(job):
        n += 1
        name = os.path.basename(path)
        try:
            text, _ = P.doc_text(path) if os.path.splitext(name)[1].lower() in P.DOCS else ("", False)
        except Exception:
            text = ""
        low = (text or name).lower()
        typ = next((t for t in ("Рапорт", "Прошение", "Отчёт", "Договор", "Письмо", "План", "Приглашение") if t.lower()[:5] in low), "")
        m = re.search(r"(\d{2})\.(\d{2})\.((?:19|20)\d{2})", text or "")
        date = f"{m.group(3)}-{m.group(2)}-{m.group(1)}" if m else ""
        subj = re.sub(r"[^\w]+", "-", os.path.splitext(name)[0]).strip("-").title()[:50]
        new = "_".join(x for x in (date, typ, subj) if x) + os.path.splitext(name)[1]
        rec = {"pkey": rel, "n": n, "name": name, "rel": rel, "src": path, "kind": "doc", "size": os.path.getsize(path), "text_head": (text or "")[:1500],
               "proposal": {"action": "move", "name": new, "folder": fold, "pct": 30,
                            "why": "Песочница: предложение простыми правилами, без модели."}}
        P.append(out, rec)
    job.update(state="готово", done=n, total=n, note="песочница")
    P.save_job(job)
    return job


# ---------- ярлыки «Входящие/Исходящие» по годам ----------
MARK = re.compile(r"(?:^|_)(Исх|Вх)(?:-(\d{1,4}))?(?=_)")


def shortcut_plan():
    import live_exec
    st = settings()
    idx = C.static()["idx"]
    done = {j.get("target") for j in _jl("shortcut_actions.jsonl") if j.get("op") == "shortcut"}
    plan = []
    for k, r in idx.items():
        root = r["root"]
        jf = st["journal_folders"].get(root)
        if not jf:
            continue
        try:
            cur = live_exec.where(r)
        except Exception:
            cur = r.get("local") or ""
        name = os.path.basename(cur)
        m = MARK.search(unicodedata.normalize("NFC", name))
        if not m:
            continue
        rel = _rel(cur)
        dirname = "Исходящие" if m.group(1) == "Исх" else "Входящие"
        jroot = root + "/" + jf.format(dir=dirname)
        if rel.startswith(jroot + "/"):
            continue  # оригинал уже лежит в журнале
        y = re.match(r"^((?:19|20)\d{2})", name)
        parent = jroot + ("/" + y.group(1) if y else "")
        sname = name
        if m.group(1) == "Исх" and m.group(2) and st.get("journal_sort_out") == "number":
            sname = f"Исх-{int(m.group(2)):03d}_" + MARK.sub("", name, count=1).lstrip("_")
        plan.append({"key": k, "id": r["id"], "name": name, "file": rel, "parent": parent, "shortcut_name": sname,
                     "exists": r["id"] in done})
    plan.sort(key=lambda x: (x["parent"], x["shortcut_name"]))
    return {"plan": plan, "new": sum(not p["exists"] for p in plan)}


def shortcut_apply(keys):
    """Создать ярлыки через Drive API (настоящие ярлыки Google: работают в браузере и на телефоне). Журнал – shortcut_actions.jsonl."""
    want = set(keys or [])
    if SANDBOX:  # песочница: Диск и ключи не трогаем, только журнал «как будто»
        res = []
        for p in shortcut_plan()["plan"]:
            if p["exists"] or (want and p["key"] not in want):
                continue
            with open(os.path.join(DATA, "shortcut_actions.jsonl"), "a", encoding="utf-8") as f:
                f.write(json.dumps({"op": "shortcut", "id": "sandbox-" + p["id"], "target": p["id"], "parent": p["parent"], "name": p["shortcut_name"],
                                    "ts": datetime.datetime.now().isoformat(timespec="seconds"), "sandbox": True}, ensure_ascii=False) + "\n")
            res.append({"key": p["key"], "ok": True, "note": "песочница"})
        return res
    import drive_api
    svc = drive_api.service()
    res, folders = [], {}
    for p in shortcut_plan()["plan"]:
        if p["exists"] or (want and p["key"] not in want):
            continue
        try:
            if p["parent"] not in folders:
                os.makedirs(os.path.join(MOUNT, *p["parent"].split("/")), exist_ok=True)
                folders[p["parent"]] = drive_api.resolve(svc, p["parent"])
            pid = folders[p["parent"]]
            if not pid:
                res.append({"key": p["key"], "ok": False, "note": "папка ещё не синхронизирована, повторите через минуту"})
                continue
            sc = drive_api.shortcut(svc, p["id"], pid, p["shortcut_name"])
            rec = {"op": "shortcut", "id": sc.get("id"), "target": p["id"], "parent": pid, "name": p["shortcut_name"],
                   "ts": datetime.datetime.now().isoformat(timespec="seconds")}
            with open(os.path.join(DATA, "shortcut_actions.jsonl"), "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            res.append({"key": p["key"], "ok": True})
        except Exception as e:
            res.append({"key": p["key"], "ok": False, "note": f"{type(e).__name__}: {e}"[:200]})
    return res


# ---------- маршруты ----------
STATIC = {"/app": ("index.html", "text/html"), "/app/": ("index.html", "text/html"),
          "/app/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
          "/app/sw.js": ("sw.js", "application/javascript"), "/app/icon.svg": ("icon.svg", "image/svg+xml"),
          "/app/styles": ("styles.html", "text/html")}


def get(p, a, h):
    """True – ответили; False – не наш адрес."""
    if p in STATIC:
        fn, ct = STATIC[p]
        fp = os.path.join(APP_DIR, fn)
        if not os.path.exists(fp):
            h._send("нет файла " + fn, "text/plain", 404)
        else:
            b = open(fp, "rb").read()
            h.send_response(200)
            h.send_header("Content-Type", ct + ("; charset=utf-8" if ct.startswith(("text", "application")) else ""))
            h.send_header("Content-Length", str(len(b)))
            h.send_header("Cache-Control", "no-store")
            h.end_headers()
            h.wfile.write(b)
        return True
    if not p.startswith("/api/app/"):
        return False
    r = p[len("/api/app/"):]
    if r == "items":
        d = data()
        lane = a.get("lane")
        rows = [slim(i) for i in d["items"] if (not lane or i["lane"] == lane) and (a.get("all") or not i.get("decision"))]
        h._json({"items": rows, "settings": settings()})
    elif r == "stats":
        h._json(stats())
    elif r == "photo_groups":
        h._json(data()["groups"])
    elif r == "lessons":
        import lessons
        h._json(lessons.load())
    elif r == "settings":
        h._json(settings())
    elif r == "journal":
        h._json(journal())
    elif r == "inbox":
        h._json(inbox())
    elif r == "dupes":
        h._json(dupes())
    elif r == "shortcuts/plan":
        h._json(shortcut_plan())
    elif r == "fs":
        try:
            h._json(fs_list(a.get("path", "")))
        except ValueError as e:
            h._json({"error": str(e)})
    elif r == "prompts":
        h._json(prompts())
    elif r == "prompts/preview":
        h._json(prompt_preview(a.get("key", "")))
    elif r == "version":
        import app_update
        h._json(app_update.status(settings().get("update_repo", ""), force=a.get("force") == "1"))
    elif r == "check":
        r = C.static()["idx"].get(a.get("key", "")) or {}
        pct = a.get("pct")  # живая проверка правки: папку выбрал человек, «модели спорят» не считаем
        h._json(Q.check(a.get("name", ""), a.get("folder", ""), _text(r) if r else "", int(pct) if pct and pct.isdigit() else None,
                        orig_name=r.get("name") if r else None,
                        root=a.get("root") or r.get("root", ""), learned=Q.load_learned(DATA), settings=settings()))
    else:
        h._send("{}", code=404)
    return True


def post(p, h):
    if not p.startswith("/api/app/"):
        return False
    r = p[len("/api/app/"):]
    n = int(h.headers.get("Content-Length", 0))
    if r == "upload":
        q = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlparse(h.path).query).items()}
        h._json(upload(q.get("name"), q.get("batch"), h.rfile.read(n)))
        return True
    j = json.loads(h.rfile.read(n) or b"{}")
    if r == "settings":
        h._json(save_settings(j))
    elif r == "lessons/toggle":
        import lessons
        h._json(lessons.toggle(j.get("id"), j.get("on")))
    elif r == "lessons/rebuild":
        import lessons
        h._json(lessons.rebuild())
    elif r == "inbox/analyze":
        h._json(analyze(j.get("batch"), j.get("engine", "local")))
    elif r == "shortcuts/apply":
        h._json(shortcut_apply(j.get("keys")))
    elif r == "update/install":
        import app_update
        try:
            h._json(app_update.install(settings().get("update_repo", "")))
        except Exception as e:
            h._json({"ok": False, "note": f"{type(e).__name__}: {e}"[:200]})
    elif r in ("sort_folder", "prompts/save", "prompts/restore"):
        try:
            if r == "sort_folder":
                h._json(sort_folder(j.get("path"), j.get("etalon"), j.get("copy"), j.get("recursive", True)))
            elif r == "prompts/save":
                h._json(prompt_save(j.get("id"), j.get("text")))
            else:
                h._json(prompt_restore(j.get("id"), j.get("hist", "")))
        except (ValueError, OSError) as e:
            h._json({"error": str(e)})
    else:
        h._send("{}", code=404)
    return True
