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
  /api/app/photo_groups – группы фото (авто по времени + ручные из DATA/photo_manual_groups.json); POST /api/app/photo_manual – правки групп
  /api/app/photo_store/* – «Хранилище фото»: коды мероприятий, план/сухой запуск/раскладка, журнал и откат, поиск по коду
  /api/app/dupes        – группы повторов; POST …/dupes/pick – какой файл оставить по правилу (dupe_rules.py)
  /api/app/schedule     – плановая обработка локальной моделью (scheduled_pass.py): GET настройки+состояние+оценка очереди;
                          POST сохранить (и зарегистрировать/снять задачу Windows); POST …/run, …/stop
Все изменения на Диске – через уже проверенные live_exec / private_sort / drive_api с журналом и отменой.
"""
import collections, datetime, json, os, re, subprocess, sys, threading, time, unicodedata, urllib.parse

import ai24_api
import file_kinds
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
    "photo_gap_min": 90,           # минут между снимками одного события: любое число до 30 суток (photo_clusters.norm_gap)
    "photo_store": "",             # хранилище фото по мероприятиям, например E:\\Pictures from Google Photos (пусто – режим выключен)
    "photo_store_mode": "copy",    # copy – копировать (по умолчанию) | move – переносить
    "dupe_main_folder": "",        # «основная» папка для правила повторов «лежит в основной папке»
    "exec_now": True,              # одобрение сразу переносит файл на Диске
    "inbox_folder": "Основной архив/Документы/00_Разобрать/Загрузки Архивариуса",
    "journal_folders": {"Основной архив": "Документы/{dir}"},
    "journal_sort_out": "number",  # ярлыки исходящих: по номеру («Исх-209_…»), иначе по дате
    "engine": "local",             # local | haiku
    "theme": "system", "accent": "blue", "density": "comfortable", "style": "notion",
    "user_name": "",          # как обращаться на главной
    "main_root": "Основной архив",  # главный диск архива: относительно него пишутся папки без названия диска
    "etalon": "",                  # эталон для перебора папки: пусто – архив на Google Диске, иначе путь к папке
    "sort_copy": True,             # перебор папки: копировать в архив, исходную папку не трогать
    "skip_programs": True,  # программы и служебные файлы не выводятся в разбор (file_kinds.py)
    "update_repo": "Feoodor/arhivarius",             # «владелец/репозиторий» на GitHub для проверки обновлений (пусто – Feoodor/arhivarius, «нет» – не проверять)
    "ai_provider": "ollama",       # кто разбирает: ollama (ИИ на компьютере) | openrouter | gemini (облачный по ключу API)
    "ai_model": "",                # модель для документов (пусто – по умолчанию провайдера)
    "ai_vision_model": "",         # модель для фото
    "menu_model": "",              # меню проводника («На разбор», «Переименовать»): модель; пусто – как в программе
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
        if k not in DEFAULTS:
            continue
        if k == "photo_gap_min":  # любое число минут; мусор и ≤ 0 не принимаем
            import photo_clusters as PC
            v = PC.norm_gap(v, s.get(k))
        elif k == "photo_store":
            v = (v or "").strip().strip('"')
            if v:
                import photo_store as PS
                PS.validate_store(v)  # ValueError с понятным текстом
        elif k == "photo_store_mode" and v not in ("copy", "move"):
            raise ValueError("режим хранилища: copy или move")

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
    lastx = _last_exec()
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
        it["named"] = it["failed"] = None
        fx = lastx.get(it["key"])
        if d and d.get("decision") in ("move", "quarantine", "rename") and fx and fx.get("ok") is False and (fx.get("ts") or "") >= (d.get("ts") or "~"):
            it["failed"] = {"note": fx.get("note") or "", "decision": d["decision"], "ts": fx.get("ts")}  # не вышло на Диске – файл снова в разборе
            d = None
        if d and d.get("decision") == "rename":  # имя принято, место ещё под вопросом – файл остаётся в разборе
            it["named"] = {"name": d.get("new_name", ""), "ts": d.get("ts", "")}
            d = None
        it["decision"] = d if d and d.get("decision") != "undo" else None  # отменённое решение = файл снова ждёт
        it["modified"] = r.get("modified", "")
        it["size"] = int(r.get("size") or 0)
        out.append(it)
    # группы фото по времени съёмки
    try:
        import photo_clusters as PC
        import photo_manual as PM
        groups = PC.cluster(out, PC.load_times(DATA), st.get("photo_gap_min"), PM.load())
        PC.annotate(out, groups)
        import storages as ST
        for g in groups:  # проект, который предлагает модель (по «belongs» снимков); утверждает человек
            g["project_suggested"] = ST.project_by_name(g.pop("belongs_suggested", ""))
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


def _last_exec():
    """Последний итог выполнения по каждому файлу (exec_log.jsonl)."""
    last = {}
    for j in _jl("exec_log.jsonl"):
        k = j.get("key")
        if k and (j.get("ts") or "") >= ((last.get(k) or {}).get("ts") or ""):
            last[k] = j
    return last


def data():
    sig = (tuple(C._sig(p) for p in C.source_files()), C._sig(os.path.join(DATA, "decisions.jsonl")), C._sig(os.path.join(DATA, "exec_log.jsonl")),
           C._sig(SETTINGS), C._sig(os.path.join(DATA, "learned_rules.json")), C._sig(os.path.join(DATA, "photo_manual_groups.json")))
    with _lock:
        if _cache["sig"] != sig:
            _cache["data"] = build()
            _cache["sig"] = sig
    return _cache["data"]


def slim(it):
    """Строка для списка: без длинных полей (подробности – /api/detail)."""
    keep = ("key", "id", "name", "root", "folder", "ext", "step", "lane", "rec", "flags", "belongs", "q", "decision", "modified", "size",
            "photo", "photo_group", "auto", "named", "failed")
    o = {k: it.get(k) for k in keep}
    fin = it.get("final") or {}
    if it.get("step") == "photo":  # описание картинки от модели зрения: что видно и почему такая папка
        o["photo_desc"] = {"seen": str(fin.get("seen") or "")[:160]}  # полное описание – в /api/detail

    def same(v):
        return all(v.get(k) == fin.get(k) for k in ("name", "folder", "pct", "why"))

    for m in ("gemma", "qwen", "haiku", "cloud", "recheck", "final"):
        v = it.get(m)
        if not v:
            continue
        if m != "final" and fin and same(v):
            continue  # тот же ответ, что и итог: в список не дублируем (в карточке он виден как итог)
        d = {k: v.get(k) for k in ("name", "folder", "pct", "new", "type", "belongs", "event")}
        if v.get("why"):
            d["why"] = str(v["why"])[:200]
        o[m] = d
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
    waiting = lambda i: not i.get("decision") or i["decision"].get("decision") == "defer"  # «Позже» – ещё не решено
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
            "analyzed": len(items), "decided": sum(1 for v in dec.values() if v.get("decision") not in ("undo", "defer", "rename")) - sum(1 for i in items if i.get("failed")),
            "failed": sum(1 for i in items if i.get("failed")),
            "deferred": sum(1 for v in dec.values() if v.get("decision") == "defer"),
            "named": sum(1 for i in items if i.get("named") and not i.get("decision")), "moved": len(moved),
            "pending": sum(1 for i in items if waiting(i)),
            "unsorted_left": unsorted, "lanes": lanes, "confidence": conf,
            "decisions": collections.Counter(v.get("decision") for v in dec.values()),
            "years": sorted(years.items()), "drives": drives.most_common(), "per_day": last30,
            "photo_groups": len(d["groups"]), "photo_dissent": sum(len(g["dissent"]) for g in d["groups"]),
            "lessons": len(Q.load_learned(DATA)), "lessons_total": _lessons_total()}


def _lessons_total():
    try:
        return len(json.load(open(os.path.join(DATA, "learned_rules.json"), encoding="utf-8")))
    except (OSError, ValueError):
        return 0


# ---------- журнал ----------
def pending_exec():
    """Решения «перенести/в карантин», записанные, но ещё не выполненные на Диске (настройка «Переносить сразу» выключена
    или перенос не удался). Считаются только решения с отметкой времени (новые); итоги выполнения – exec_log.jsonl."""
    import compare_server as CS
    lastx = _last_exec()  # уже выполненные – не ждут; не вышедшие на Диске – снова в разборе с пометкой, тоже не ждут
    keys = [k for k, d in CS.decisions().items()
            if d.get("decision") in ("move", "quarantine", "rename") and d.get("ts") and ((lastx.get(k) or {}).get("ts") or "") < d["ts"]]
    try:
        import private_sort as P
        priv = [{"job": x["job"], "pkey": x["pkey"]} for x in P.planned()]
    except Exception:
        priv = []
    return {"keys": keys, "private": priv, "count": len(keys) + len(priv)}


def journal(limit=300):
    """Все действия с файлами: разбор (live_actions), «Загрузки» и перебор папок (private_actions), ярлыки (shortcut_actions)."""
    rows = []
    for j in _jl("live_actions.jsonl")[-limit:]:
        stor = bool(j.get("st")) or str(j.get("key") or "").startswith("st:")  # 2.5.0: переносы в хранилищах (откат – на странице «Хранилища»)
        rows.append({"ts": j.get("ts"), "key": j.get("key"), "op": j.get("op"), "from": _rel(j.get("from")), "to": _rel(j.get("to")),
                     "reason": ("хранилище: " + (j.get("reason") or "")) if stor else j.get("reason"), "src": "storage" if stor else "review"})
    for j in _jl("private_actions.jsonl")[-limit:]:
        t = (j.get("time") or "").replace(" ", "T")
        op = "undo" if j.get("undo") else {"copy": "copy", "move": "move", "rename": "move"}.get(j.get("how"), j.get("how") or "move")
        if not j.get("undo") and QUAR in (j.get("to") or ""):
            op = "quarantine"
        rows.append({"ts": t, "key": "pv:%s:%s" % (j.get("job"), j.get("pkey")), "job": j.get("job"), "pkey": j.get("pkey"), "op": op,
                     "from": _rel(j.get("from")), "to": _rel(j.get("to")), "reason": "загрузки и перебор папок", "src": "private"})
    back = {_rel(j.get("from")) for j in _jl("inbox_actions.jsonl") if j.get("op") == "back"}
    for j in _jl("inbox_actions.jsonl")[-limit:]:
        rows.append({"ts": j.get("ts"), "key": "inbox:" + _rel(j.get("to") if j.get("op") == "quarantine" else j.get("from")),
                     "op": "quarantine" if j.get("op") == "quarantine" else "undo", "from": _rel(j.get("from")), "to": _rel(j.get("to")),
                     "reason": "удалено из «Загрузок» без разбора" if j.get("op") == "quarantine" else "возвращено в «Загрузки»", "src": "inbox",
                     "inbox_to": _rel(j.get("to")) if j.get("op") == "quarantine" and _rel(j.get("to")) not in back else ""})
    for j in _jl("shortcut_actions.jsonl")[-limit:]:
        if j.get("op") == "shortcut":
            rows.append({"ts": j.get("ts"), "key": "", "op": "shortcut", "from": "", "to": "%s/%s" % (j.get("parent_path") or j.get("parent") or "", j.get("name") or ""),
                         "reason": "ярлык во «Входящих/Исходящих»", "src": "shortcut"})
    for r in rows:  # перенос в ту же папку – это переименование («только имя»)
        if r["op"] == "move" and r["from"] and r["to"] and r["from"].rsplit("/", 1)[0] == r["to"].rsplit("/", 1)[0]:
            r["op"] = "rename"
    for i, r in enumerate(rows):  # время – с точностью до секунды: при равенстве позже то, что ниже в журнале
        r["_i"] = i
    rows.sort(key=lambda r: (r.get("ts") or "", r["_i"]), reverse=True)
    rows = rows[:limit]
    for r in rows:
        r.pop("_i", None)
    seen = set()
    for r in rows:  # «Отменить» – только у последнего действия с файлом
        r["latest"] = bool(r["key"]) and r["key"] not in seen and r["op"] in ("move", "rename", "quarantine", "copy") and r["src"] != "storage" and (r["src"] != "inbox" or bool(r.get("inbox_to")))
        seen.add(r["key"])
    return rows


QUAR = "_Карантин_Архивариус"


def _rel(p):
    if not p:
        return ""
    return os.path.relpath(p, MOUNT).replace(os.sep, "/") if p.startswith(MOUNT) else p


# ---------- загрузка (перетаскивание) ----------
BAD = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def inbox_root():
    return os.path.join(MOUNT, *settings()["inbox_folder"].split("/"))


def upload(name, batch, body):
    if not os.path.isdir(MOUNT):  # диск не подключён: не создаём папки где попало, а говорим прямо
        raise ValueError("Google Диск не подключён – папка «%s» не найдена. Включите диск и повторите." % MOUNT)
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


HIDDEN = "inbox_hidden.json"


def _hidden():
    try:
        return set(json.load(open(os.path.join(DATA, HIDDEN), encoding="utf-8")).get("hidden", []))
    except (OSError, ValueError):
        return set()


def inbox_hide(bid="", all_=False, show=False):
    """«Убрать из списка» / «Очистить список» в «Загрузках» (13.12): файлы не трогаются, пачка просто не показывается."""
    hid = _hidden()
    if show:
        hid = set()
    elif all_:
        hid |= {b["id"] for b in inbox(include_hidden=True)["batches"]}
    elif bid:
        hid.add(bid)
    with open(os.path.join(DATA, HIDDEN), "w", encoding="utf-8") as f:
        json.dump({"hidden": sorted(hid)}, f, ensure_ascii=False)
    return {"ok": True, "hidden": len(hid)}


def inbox_delete(batch, name="", all_=False):
    """Удалить загруженный файл без разбора: в карантин своего диска (вернуть – из журнала). Ничего не удаляется насовсем."""
    import live_exec
    batch = os.path.basename(batch or "")
    bd = os.path.join(inbox_root(), batch)
    if not batch or not os.path.isdir(bd):
        raise ValueError("пачки нет в папке загрузок")
    names = sorted(f for f in os.listdir(bd) if os.path.isfile(os.path.join(bd, f))) if all_ else [os.path.basename(name or "")]
    root = settings()["inbox_folder"].split("/")[0]
    qd = os.path.join(MOUNT, root, live_exec.QUAR, time.strftime("%Y-%m-%d"), "Загрузки", batch)
    done = []
    for nm in names:
        src = os.path.join(bd, nm)
        if not nm or not os.path.isfile(src):
            continue
        os.makedirs(qd, exist_ok=True)
        dst, i = os.path.join(qd, nm), 2
        while os.path.exists(dst):
            b, e = os.path.splitext(nm)
            dst, i = os.path.join(qd, f"{b}_{i}{e}"), i + 1
        os.rename(src, dst)
        with open(os.path.join(DATA, "inbox_actions.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "op": "quarantine", "from": src, "to": dst}, ensure_ascii=False) + "\n")
        done.append(nm)
    return {"ok": bool(done), "deleted": done, "note": "" if done else "файлов нет"}


def inbox_restore(to):
    """Отменить удаление из «Загрузок»: файл возвращается в свою пачку."""
    rows = [j for j in _jl("inbox_actions.jsonl") if j.get("op") == "quarantine" and _rel(j.get("to")) == to]
    if not rows:
        raise ValueError("нет такого действия в журнале")
    j = rows[-1]
    if not os.path.exists(j["to"]):
        raise ValueError("файла уже нет в карантине")
    if os.path.exists(j["from"]):
        raise ValueError("на прежнем месте уже есть файл с таким именем")
    os.makedirs(os.path.dirname(j["from"]), exist_ok=True)
    os.rename(j["to"], j["from"])
    with open(os.path.join(DATA, "inbox_actions.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "op": "back", "from": j["to"], "to": j["from"]}, ensure_ascii=False) + "\n")
    return {"ok": True}


def inbox(include_hidden=False):
    import private_sort as P
    root = inbox_root()
    hid = set() if include_hidden else _hidden()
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
            if b in hid or (not files and not job):
                continue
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
            out.append({"id": b, "batch": b, "folder": rel, "files": files, "job": job, "items": its,
                        "pending": P.pending(job) if job else []})
    inbox_rel = settings()["inbox_folder"].rstrip("/")
    fresh = time.strftime("%Y%m%d", time.localtime(time.time() - 14 * 86400))
    ext = []
    for job in P.jobs():  # «Разобрать любую папку»: с компьютера и с Диска – тем же списком, с той же проверкой кодом
        if "job:" + job["id"] in hid:
            continue
        drive = not job.get("src_abs")
        if drive:  # папка на Диске: видна, пока идёт разбор, и две недели после
            fo = job.get("folder") or ""
            if fo == inbox_rel or fo.startswith(inbox_rel + "/"):
                continue  # это пачка из «Загрузок», она уже в списке выше
            if not job_running(job) and job["id"][:8] < fresh:
                continue
        its = P.items(job["id"])
        for r in its:
            pr = r.get("proposal") or {}
            if pr.get("name"):
                try:
                    root = (pr.get("folder") or "").split("/")[0] if drive else (job.get("root") or "")
                    q = Q.check(pr["name"], pr.get("folder", ""), r.get("text_head", ""), pr.get("pct"), orig_name=r.get("name"),
                                root=root, learned=Q.load_learned(DATA), settings=settings())
                    r["q"] = {"name": q["name"], "pct": q["pct"], "checks": [c for c in q["checks"] if c["level"] != "ok"],
                              "folder_fix": q.get("folder_fix")}
                except Exception:
                    pass
            r.pop("text_head", None)
        if drive:
            ext.append({"id": "job:" + job["id"], "batch": job["folder"].split("/")[-1] or job["folder"], "folder": job["folder"],
                        "files": [], "job": job, "items": its, "drive": True})
        else:
            ext.append({"id": "job:" + job["id"], "batch": job["folder"], "folder": job["src_abs"], "files": [], "job": job, "items": its,
                        "external": True, "etalon": job.get("etalon_abs") or "", "copy": job.get("copy", True)})
    ext.sort(key=lambda b: not job_running(b["job"]))  # идущий разбор – первым, его видно сразу под карточкой
    return {"root": settings()["inbox_folder"], "batches": ext + out, "busy": P.busy(), "hidden": len(_hidden())}


def job_running(job):
    st = (job or {}).get("state") or ""
    return not any(w in st for w in ("готово", "ошибка", "остановлено"))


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


MODELS = {"": None, "gemma4:26b-a4b": "gemma4:26b-a4b", "qwen3.8:27b": "qwen3.8:27b"}


def sort_info(path):
    """Что за папка выбрана для перебора: на Google Диске она или на компьютере, сколько в ней файлов."""
    path = (path or "").strip().strip('"')
    if not path:
        return {"exists": False}
    ap = os.path.abspath(path)
    on_drive = os.path.normcase(ap).startswith(os.path.normcase(MOUNT) + os.sep)
    if not os.path.isdir(ap):
        return {"exists": False, "path": ap, "on_drive": on_drive}
    top = sum(1 for e in os.scandir(ap) if e.is_file())
    return {"exists": True, "path": ap, "on_drive": on_drive, "rel": os.path.relpath(ap, MOUNT).replace(os.sep, "/") if on_drive else "",
            "files": sum(1 for _ in _iter_files(ap, 5000)), "top_files": top}


# ---------- плановая обработка локальной моделью ----------
_sched = {"sig": None, "key": None, "q": None}


def _sched_sig():
    """Подпись файлов, от которых зависит очередь (чтобы не пересчитывать её на каждый запрос страницы)."""
    names = ["index.csv", "decisions.jsonl", "live_actions.jsonl", "decide.jsonl", "decide_gemma.jsonl", "decide_recheck.jsonl",
             "decide_sched.jsonl", "review.jsonl", "verify.jsonl", "checks.jsonl", "decide_q.jsonl", "app_settings.json",
             "archivist_rules.md", "storage_job_state.json"]  # последний – хранилища (2.5.0): очередь меняется после каждого запуска разбора
    out = []
    for n in names:
        fp = os.path.join(DATA, n) if n != "archivist_rules.md" else os.path.join(HERE, n)
        try:
            out.append((os.path.getmtime(fp), os.path.getsize(fp)))
        except OSError:
            out.append(None)
    return tuple(out)


def schedule_info(want_task=False):
    """Настройки, состояние, оценка очереди («в очереди N, за M минут успеет около K»)."""
    import scheduled_pass as SP
    cfg = SP.load_schedule()
    sig, key = _sched_sig(), json.dumps(cfg, sort_keys=True)
    if _sched["sig"] != sig or _sched["key"] != key:
        q = SP.build_queue(cfg)
        _sched.update(sig=sig, key=key, q={k: v for k, v in q.items() if k not in ("keys", "items")}, first=[
            {"name": it["name"], "folder": it["folder"], "why": "; ".join(it["reasons"])[:140], "kind": it["main"]} for it in q["items"][:8]])
    q = dict(_sched["q"])
    if time.time() - _sched.get("busy_t", 0) > 20:  # проверка занятости обращается к списку процессов – не чаще раза в 20 с
        _sched.update(busy_t=time.time(), busy="" if SANDBOX else SP.busy_reason())
    out = {"settings": cfg, "state": SP.snapshot(), "queue": q, "estimate": SP.estimate(q, cfg["budget_minutes"]), "first": _sched.get("first", []),
           "model": SP.model_name(cfg), "mount": MOUNT, "limits": SP.LIMITS, "priorities": list(SP.PRIORITIES), "sandbox": SANDBOX,
           "modes": SP.MODES,
           "busy": _sched["busy"]}
    try:  # 2.5.0: хранилища в плановой обработке (какие и в каком порядке, что ждёт)
        import storage25_api
        out["storages"] = storage25_api.queue_info(cfg)
    except Exception as e:
        out["storages"] = {"items": [], "error": "%s: %s" % (type(e).__name__, e)}
    if want_task and not SANDBOX:
        out["task"] = SP.task_info()
    return out


def schedule_estimate(j):
    """Оценка очереди для значений, ещё не сохранённых (пока человек меняет поля на странице)."""
    import scheduled_pass as SP
    cfg = SP.validate(j, SP.load_schedule())
    q = SP.build_queue(cfg)
    q = {k: v for k, v in q.items() if k not in ("keys", "items")}
    return {"queue": q, "estimate": SP.estimate(q, cfg["budget_minutes"]), "settings": cfg}


def schedule_save(j, remote=False):
    """Сохранить расписание; для «включено» создаётся задача Windows, для «выключено» или «только вручную» – снимается.
    Задачу Windows создаёт и снимает только компьютер с программой, не вход из интернета."""
    import scheduled_pass as SP
    cfg = SP.save_schedule(j)
    _sched["sig"] = None
    res = {"ok": True, "settings": cfg, "task": {"action": "none"}}
    if not j.get("apply_task", True):
        return res
    want = cfg["enabled"] and cfg["every_days"] > 0
    if remote:
        res["task"] = {"action": "skipped", "note": "задачу Windows можно создать или снять только на самом компьютере с программой"}
        return res
    if SANDBOX:  # песочница: команду собираем и показываем, Windows не трогаем
        res["task"] = {"action": "register" if want else "unregister", "simulated": True,
                       **(SP.register(cfg, dry_run=True) if want else SP.unregister(dry_run=True))}
        return res
    r = SP.register(cfg) if want else SP.unregister()
    res["task"] = {"action": "register" if want else "unregister", **r}
    res["ok"] = bool(r.get("ok"))
    if not r.get("ok"):
        res["error"] = "Настройки сохранены, но задача Windows не создана: " + (r.get("note") or "ошибка планировщика")
    return res


def schedule_run(j):
    import scheduled_pass as SP
    mins = j.get("minutes")
    return SP.start_background(SP._int(mins, "Минут работы") if mins not in (None, "") else None, j.get("folder") or None)


def schedule_stop():
    import scheduled_pass as SP
    if not SP.running_pid() and not SP.snapshot().get("running"):
        return {"ok": False, "error": "сейчас ничего не идёт"}
    SP.request_stop()
    return {"ok": True, "note": "остановится после текущего файла"}


# ---------- меню проводника: «Архивариус: на разбор» и «Архивариус: переименовать» ----------
# Проводник запускает команду меню отдельно для каждого выделенного файла, поэтому файлы одного
# выделения собираются здесь в одно задание: оно стартует, когда новые файлы перестают приходить.
MENU_WAIT = 4.0
_menu = {}
MENU_VERBS = {"sort": "Архивариус: на разбор", "rename": "Архивариус: переименовать", "folder": "Архивариус: разобрать папку",
              "photos": "Архивариус: переместить фотографии"}


def _ready_paths(paths, wait=40):
    """Файлы с Google Диска часто ещё не скачаны с облака: до wait секунд ждём, пока файл откроется и даёт байты."""
    end = time.time() + wait
    out = []
    for p in paths:
        while True:
            try:
                if os.path.isfile(p):
                    with open(p, "rb") as f:
                        f.read(1)
                    out.append(p)
                    break
            except OSError:
                pass
            if time.time() >= end:
                break
            time.sleep(2)
    return out


def _on_mount(p):
    """Проводник отдаёт путь через ссылку вида E:\\Google Drive (…)\\Общие диски, которую программа открыть не может.
    Тот же файл лежит в MOUNT: берём путь оттуда."""
    from common import on_mount
    return on_mount(p, MOUNT)


def menu_send(mode, paths):
    if mode not in MENU_VERBS:
        raise ValueError("неизвестное действие меню: " + str(mode))
    paths = [_on_mount(os.path.abspath(str(p).strip().strip('"'))) for p in (paths or []) if str(p).strip()]
    if mode == "folder":
        if not paths or not os.path.isdir(paths[0]):
            raise ValueError("папка не найдена")
        job = sort_folder(paths[0], model=settings().get("menu_model") or "")
        return {"ok": True, "open": True, "job": job.get("id")}
    if mode == "photos":  # ничего не трогаем: открываем страницу с названием, датой и планом
        if not paths or not os.path.isdir(paths[0]):
            raise ValueError("папка не найдена")
        return {"ok": True, "open": True, "url": "/app/photos-move?path=" + urllib.parse.quote(paths[0])}
    asked = paths
    paths = _ready_paths(paths)
    if not paths:
        raise ValueError("файл «%s» не найден (или Google Диск ещё не загрузил его – повторите через минуту)" % os.path.basename(asked[0]))
    with _lock:
        g = _menu.get(mode)
        first = g is None
        if first:
            g = _menu[mode] = {"files": [], "timer": None}
        g["files"] += [p for p in paths if p not in g["files"]]
        if g["timer"]:
            g["timer"].cancel()
        g["timer"] = threading.Timer(MENU_WAIT, _menu_flush, (mode,))
        g["timer"].daemon = True
        g["timer"].start()
        n = len(g["files"])
    return {"ok": True, "open": first, "count": n}


def _menu_flush(mode):
    with _lock:
        g = _menu.pop(mode, None)
    if not g:
        return
    try:
        menu_jobs(mode, g["files"])
    except Exception as e:  # ошибку видно в журнале сервера; файлы не тронуты
        print(time.strftime("%Y-%m-%d %H:%M:%S"), "меню проводника:", mode, repr(e))


def menu_jobs(mode, files):
    """Одно задание на каждую папку, из которой пришли файлы (в проводнике выделение обычно из одной папки)."""
    import private_sort as P
    import private_api
    s = settings()
    model = MODELS.get(s.get("menu_model") or "")
    by_dir = collections.OrderedDict()
    for f in files:
        by_dir.setdefault(os.path.dirname(f), []).append(os.path.basename(f))
    out = []
    for d, names in by_dir.items():
        if os.path.normcase(d) == os.path.normcase(MOUNT) or os.path.normcase(d).startswith(os.path.normcase(MOUNT) + os.sep):
            rel = os.path.relpath(d, MOUNT).replace(os.sep, "/")  # файлы уже на Диске – перенос и переименование внутри Диска
            job = P.new_job(rel, False, files=[rel + "/" + n for n in names], model_doc=model)
        elif mode == "rename":  # переименовать на месте: место ИИ ищет только внутри этой же папки
            job = P.new_job("", False, files=names, model_doc=model, src_abs=d, etalon_abs=d, copy=False)
        else:  # на разбор в архив по его дереву папок; оригиналы – как в «Настройках» (по умолчанию копия)
            job = P.new_job("", False, files=names, model_doc=model, src_abs=d, etalon_abs=s["etalon"] or "",
                            copy=s["sort_copy"], root="" if s["etalon"] else s["main_root"])
        job["menu"] = mode
        P.save_job(job)
        out.append(job)
        if os.environ.get("ARH_NO_WORKER") == "1":
            sandbox_brain(job)
    private_api.ensure_worker()
    return out


def _menu_cmd():
    """Команда для реестра: собранная программа (.exe) или pythonw с menu_send.pyw из исходников."""
    if getattr(sys, "frozen", False):
        return '"%s" menu_send.py' % sys.executable  # launcher.py запускает скрипт из комплекта
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")  # без окна консоли
    return '"%s" "%s"' % (pyw if os.path.exists(pyw) else sys.executable, os.path.join(HERE, "menu_send.py"))


def _menu_icon():
    for p in (os.path.join(HERE, "packaging", "arhivarius.ico"), os.path.join(os.path.dirname(sys.executable), "arhivarius.ico")):
        if os.path.exists(p):
            return p
    return sys.executable if getattr(sys, "frozen", False) else ""  # значок есть в самой программе


def menu_refresh():
    """После обновления программы значок и путь команды в реестре могли устареть: если меню включено, пишем их заново."""
    try:
        if os.name == "nt" and menu_status().get("installed"):
            menu_install(True)
    except Exception as e:
        print("меню проводника не обновлено:", e)


def menu_status():
    if os.name != "nt":
        return {"supported": False, "installed": False}
    import winreg
    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\*\shell\ArhivariusSort"))
        return {"supported": True, "installed": True}
    except OSError:
        return {"supported": True, "installed": False}


def menu_install(on=True):
    """Пункты в меню проводника для текущего пользователя (HKCU, без прав администратора).
    В Windows 11 они в «Показать дополнительные параметры» (Shift+F10)."""
    if os.name != "nt":
        raise ValueError("меню проводника есть только в Windows")
    import winreg
    keys = [(r"Software\Classes\*\shell\ArhivariusSort", "sort", "%1"), (r"Software\Classes\*\shell\ArhivariusRename", "rename", "%1"),
            (r"Software\Classes\Directory\shell\ArhivariusFolder", "folder", "%1"),
            (r"Software\Classes\Directory\shell\ArhivariusPhotos", "photos", "%1")]
    for k, mode, arg in keys:
        if not on:
            for sub in (k + r"\command", k):
                try:
                    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, sub)
                except OSError:
                    pass
            continue
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, k) as h:
            winreg.SetValueEx(h, "MUIVerb", 0, winreg.REG_SZ, MENU_VERBS[mode])
            winreg.SetValueEx(h, "MultiSelectModel", 0, winreg.REG_SZ, "Player")  # без предела в 15 файлов
            ico = _menu_icon()
            if ico:
                winreg.SetValueEx(h, "Icon", 0, winreg.REG_SZ, ico)
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, k + r"\command") as h:
            winreg.SetValueEx(h, "", 0, winreg.REG_SZ, '%s %s "%s"' % (_menu_cmd(), mode, arg))
    return menu_status()


def sort_folder(path, etalon=None, copy=None, recursive=True, model=""):
    """«Перебор папки»: любая папка на компьютере (флешка, «мне дали папку») разбирается по эталону архива."""
    import private_sort as P
    import private_api
    s = settings()
    etalon = (s["etalon"] if etalon is None else etalon) or ""
    copy = s["sort_copy"] if copy is None else bool(copy)
    if model not in MODELS:
        raise ValueError("неизвестная модель: " + str(model))
    path = os.path.abspath((path or "").strip().strip('"'))
    if os.path.normcase(path).startswith(os.path.normcase(MOUNT) + os.sep) and not etalon:
        rel = os.path.relpath(path, MOUNT).replace(os.sep, "/")  # папка уже на Диске – файлы переносятся внутри Диска (ID сохраняется)
        job = P.new_job(rel, recursive, model_doc=MODELS[model])
    else:
        job = P.new_job("", recursive, model_doc=MODELS[model], src_abs=path, etalon_abs=etalon, copy=copy, root="" if etalon else s["main_root"])
    if os.environ.get("ARH_NO_WORKER") == "1":
        return sandbox_brain(job)
    private_api.ensure_worker()
    return job


def sort_node(node, model=""):
    """Разбор папки, выбранной в дереве «Структура»: путь узла – относительный от Диска. Только существующие папки Диска."""
    node = (node or "").strip().strip("/")
    if not node or ".." in node.split("/"):
        raise ValueError("папка не выбрана")
    path = os.path.join(MOUNT, *node.split("/"))
    if not os.path.isdir(path):
        raise ValueError("эта папка не на Диске – разберите её через «Загрузки» («Что разобрать»)")
    return sort_folder(path, etalon="", model=model or settings().get("menu_model") or "")


# ---------- правила и подсказки, которые уходят в модели ----------
PROMPTS = [
    ("rules", "archivist_rules.md", "Правила разбора документов", "Локальная модель на ПК (Gemma, Qwen): полный текст правил в начале каждого запроса."),
    ("compact", "prompts/rules_compact.md", "Сжатые правила для облачных моделей", "Haiku, Sonnet, Opus: короче, чтобы меньше платить за токены."),
    ("images", "prompts/images_system.md", "Правила для фото и картинок", "Модель, которая смотрит на изображения."),
]
HIST = os.path.join(DATA, "rules_history")
DRAFT_DIR = os.path.join(HERE, "prompts", "draft")  # новая редакция правил: видна в интерфейсе, включается только по кнопке


def _draft(pid):
    for i, f, t, d in PROMPTS:
        if i == pid:
            fp = os.path.join(DRAFT_DIR, os.path.basename(f))
            return fp, (open(fp, encoding="utf-8").read() if os.path.exists(fp) else "")
    raise ValueError("нет таких правил: " + str(pid))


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
        _, dr = _draft(i)
        dr = dr if dr.strip() and dr.strip() != text.strip() else ""  # черновик, уже включённый, не показываем
        out.append({"id": i, "file": f, "title": t, "used_by": d, "text": text, "chars": len(text), "tokens": round(len(text) / 3.2),
                    "draft": dr, "draft_chars": len(dr), "draft_tokens": round(len(dr) / 3.2),
                    "history": [{"id": h, "time": h[len(i) + 1:-3].replace("_", " ")} for h in hist[:20]]})
    try:
        import lessons
        les = lessons.prompt_block()
        emb = lessons.embedded_in_rules()
    except Exception:
        les, emb = "", False
    return {"prompts": out, "lessons": les, "lessons_embedded": emb,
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


def prompt_use_draft(pid):
    """Включить новую редакцию: прежний текст уходит в историю (его можно вернуть), черновик становится правилами."""
    _, dr = _draft(pid)
    if not dr.strip():
        raise ValueError("новой редакции для этих правил нет")
    return prompt_save(pid, dr)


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
def _dims():
    """{ключ: (ширина, высота)} из media.csv – для «лучшего разрешения» и подсветки отличий."""
    import csv
    p = os.path.join(DATA, "media.csv")
    out = {}
    if os.path.exists(p):
        for r in csv.DictReader(open(p, encoding="utf-8-sig")):
            try:
                out[r["key"]] = (int(float(r.get("w") or 0)), int(float(r.get("h") or 0)))
            except (ValueError, KeyError):
                pass
    return out


def dupes():
    import dupe_rules as DR
    idx = C.static()["idx"]
    dims = _dims()
    groups = collections.defaultdict(list)
    for c in C.checks_view():
        if c["kind"] == "photo_dup" and c.get("group"):
            r = idx.get(c["key"]) or {}
            w, h = dims.get(c["key"], (0, 0))
            groups[c["group"]].append({"key": c["key"], "id": c.get("id", ""), "name": c["name"], "folder": c["folder"], "root": c["root"], "size": c["size"],
                                       "modified": r.get("modified", ""), "keep_hint": c["keep"], "detail": c["detail"], "w": w, "h": h})
    out = []
    for g, fs in groups.items():
        if len(fs) < 2:
            continue
        unsorted = [f for f in fs if C.S8.UNSORTED.search(f["folder"])]
        big = max(fs, key=lambda f: f["size"])
        hint = next((f for f in fs if f["keep_hint"]), None) or (next((f for f in fs if f not in unsorted), None)) or big
        fs = [hint] + sorted((f for f in fs if f is not hint), key=lambda f: -f["size"])  # 13.12: подсказка первой, остальные – от лучшего (крупнее)
        out.append({"group": g, "files": fs, "keep": hint["key"], "diff": DR.differs(fs),
                    "why": "отмечен проверкой" if hint["keep_hint"] else "лежит в разобранной папке" if hint not in unsorted else "самый большой"})
    return out


def dupes_pick(rule, main=""):
    """{группа: ключ файла, который остаётся} по правилу dupe_rules.RULES для всех групп повторов (main – «основная» папка)."""
    import dupe_rules as DR
    return {str(g["group"]): DR.pick(g["files"], rule, main, g["keep"]) for g in dupes()}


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
    done = {j.get("target"): (j.get("ts") or "") for j in _jl("shortcut_actions.jsonl") if j.get("op") == "shortcut"}
    plan = []
    last = live_exec.where_map()  # 13.12: where() на каждый файл перечитывал журналы – страница «Ярлыки» открывалась 100 с
    for k, r in idx.items():
        root = r["root"]
        jf = st["journal_folders"].get(root)
        if not jf:
            continue
        cur = last.get(k) or r.get("local") or ""
        if live_exec.QUAR in cur:
            continue  # удалённое в карантин ярлыка не получает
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
                     "dir": dirname, "exists": r["id"] in done, "created": done.get(r["id"], "")})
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
                f.write(json.dumps({"op": "shortcut", "id": "sandbox-" + p["id"], "target": p["id"], "parent": p["parent"], "parent_path": p["parent"], "name": p["shortcut_name"],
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
            rec = {"op": "shortcut", "id": sc.get("id"), "target": p["id"], "parent": pid, "parent_path": p["parent"], "name": p["shortcut_name"],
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
          "/app/sw.js": ("sw.js", "application/javascript"), "/app/app.css": ("app.css", "text/css"), "/app/app.js": ("app.js", "application/javascript"), "/app/favicon.ico": ("favicon.ico", "image/x-icon"), "/app/icon-64.png": ("icon-64.png", "image/png"), "/app/icon-192.png": ("icon-192.png", "image/png"), "/app/icon-256.png": ("icon-256.png", "image/png"), "/app/icon-512.png": ("icon-512.png", "image/png"), "/app/apple-touch-icon.png": ("apple-touch-icon.png", "image/png"),
          "/app/styles": ("styles.html", "text/html"), "/app/photos-move": ("photos-move.html", "text/html"), "/app/ai24.js": ("ai24.js", "application/javascript"),
          "/app/ai25.js": ("ai25.js", "application/javascript")}


import open_local as OL  # открытие файлов и ссылок на этом ПК: программа по умолчанию / браузер по умолчанию
OPEN_HOSTS = OL.OPEN_HOSTS


_AI = {}
TUNNEL_HOST = ""  # адрес программы в интернете (Cloudflare Tunnel «arhivarius»)


def tunnel_status():
    """Работает ли туннель: процесс cloudflared с конфигом arhivarius.yml (без сети – по списку процессов)."""
    cfg = os.path.join(os.path.expanduser("~"), ".cloudflared", "arhivarius.yml")
    out = {"host": TUNNEL_HOST if os.path.exists(cfg) else "", "running": False}
    if out["host"] and os.name == "nt":
        try:
            o = subprocess.run(["tasklist", "/FI", "IMAGENAME eq cloudflared.exe", "/FO", "CSV", "/NH"], capture_output=True,
                               timeout=10, creationflags=0x08000000).stdout  # байты: вывод tasklist в кодировке консоли
            out["running"] = b"cloudflared.exe" in o.lower()
        except Exception:
            pass
    return out


def open_external(url, client):
    """Открыть ссылку в браузере по умолчанию на этом ПК (os.startfile на адрес – без окна программы на Edge)."""
    return OL.open_url(url, client)


def open_file(key, client, reveal=False, drive=False):
    """Открыть файл из архива в его обычной программе на этом ПК (os.startfile, без браузера).
    reveal – показать в папке (Проводник). drive – открыть файл на Google Диске в браузере по умолчанию.
    Программы и скрипты не запускаются – только показываются в папке."""
    if client not in OL.LOCAL:
        return {"ok": False, "error": "открыть файл можно только на этом компьютере"}
    import live_exec
    r = C.static()["idx"].get(key)
    if not r:
        return {"ok": False, "error": "файл не найден в индексе"}
    url = OL.drive_url(r.get("id"))
    if drive:
        return OL.open_url(url, client) if url else {"ok": False, "error": "у файла нет ссылки на Google Диск"}
    res = OL.open_path(live_exec.where(r), client, reveal)
    if not res.get("ok") and url:
        res["can_drive"] = True  # файла нет на месте – клиент предложит открыть на Диске (тем же браузером по умолчанию)
    return res


# ---------- хранилище фото ----------
def _events_dir():
    return os.path.join(MOUNT, settings().get("main_root") or "", "Документы", "Мероприятия")


def _store_groups(raw):
    """Группы окна → {id, code, title, date, files:[{key, src, name, taken}]}: пути и имена берём из индекса и разбора, не от окна."""
    import live_exec
    idx = C.static()["idx"]
    d = data()
    items = {i["key"]: i for i in d["items"]}
    taken = {m["key"]: m.get("time", "") for g in d["groups"] for m in g["members"]}
    out = []
    for g in raw or []:
        files = []
        for k in g.get("keys") or []:
            r, it = idx.get(k), items.get(k)
            if not r or not it:
                continue
            nm = (it.get("named") or {}).get("name") or (it.get("q") or {}).get("name") or (it.get("final") or {}).get("name") or r.get("name")
            files.append({"key": k, "src": live_exec.where(r), "name": nm, "taken": taken.get(k, "")})
        import storages as ST
        proj = (g.get("project") or "").strip()
        out.append({"id": g.get("id", ""), "code": (g.get("code") or "").strip(), "title": g.get("title") or "", "date": (g.get("date") or "").strip(),
                    "project": proj, "store": ST.photo_dir_for(proj) if proj else "", "files": files})
    return out


def _merge_store_results(parts, skipped, mode):
    """Итоги раскладки по нескольким папкам фото (по одной на проект) – одним ответом окну."""
    tot = {"files": 0, "ok": 0, "already": 0, "missing": 0, "problem": 0, "bytes": 0}
    out, errs, batches, res = [], [], [], {"done": 0, "failed": 0}
    free = None
    for p in parts:
        for k in tot:
            tot[k] += int((p.get("totals") or {}).get(k) or 0)
        out += p.get("groups") or []
        if not p.get("ok"):
            errs.append(p.get("error") or "ошибка раскладки")
        if p.get("batch"):
            batches.append(p["batch"])
        for k in res:
            v = p.get(k) or 0
            res[k] += len(v) if isinstance(v, list) else int(v)
        if p.get("free_bytes") is not None:
            free = p["free_bytes"] if free is None else min(free, p["free_bytes"])
    for s in skipped:
        out.append({"id": s["id"], "code": "", "title": "", "folder": "", "files": [], "errors": [s["why"]]})
    res.update({"ok": not errs and bool(parts), "store": "; ".join(p["store"] for p in parts), "mode": mode, "groups": out, "totals": tot,
                "skipped": skipped, "free_bytes": free})
    if errs:
        res["error"] = "; ".join(errs)
    elif not parts:
        res["error"] = "нет групп, которые можно разложить: утвердите проект каждой группы и проверьте папки фото проектов"
    if batches:
        res["batch"], res["batches"] = batches[0], batches
    return res


def photo_store_do(j, client_local):
    """action: plan | apply. Каждая группа уходит в папку фото своего проекта (storages.photo_dir_for); группа без утверждённого
    проекта или без папки пропускается с причиной. apply без «dry: false» и «confirm: true» остаётся сухим запуском; настоящий – только с этого ПК."""
    import photo_store as PS
    st = settings()
    mode = j.get("mode") or st.get("photo_store_mode") or "copy"
    real = j.get("action") != "plan" and j.get("dry") is False and j.get("confirm") is True
    if real and not client_local:
        raise ValueError("раскладывать в хранилище можно только на компьютере с программой")
    by, skipped = {}, []
    for g in _store_groups(j.get("groups")):
        if not g["project"]:
            skipped.append({"id": g["id"], "why": "проект не утверждён: выберите проект группы"})
        elif not g["store"]:
            skipped.append({"id": g["id"], "why": "у проекта не задана папка фото (Настройки → Проекты)"})
        else:
            by.setdefault(g["store"], []).append(g)
    parts = []
    for store, grs in by.items():
        if j.get("action") == "plan":
            parts.append(PS.plan(store, mode, grs))
        else:
            parts.append(PS.apply(store, mode, grs, dry=not real))
    if real:
        _cache["sig"] = None
    return _merge_store_results(parts, skipped, mode)


_PATHS = {"changed": False}


def paths_state():
    """Папки программы: что сейчас используется, откуда взято и что нашлось на этом компьютере."""
    import config as CFG
    out = {}
    for k in ("data_dir", "mount", "ai_dir", "secrets_dir"):
        out[k] = {"value": CFG._V[k], "source": CFG.SOURCES.get(k, "по умолчанию")}
    out["mount_detected"] = CFG.detect_mount()
    out["config_file"] = CFG.user_config_path()
    out["restart_needed"] = _PATHS["changed"]
    return out


def paths_save(j):
    """Сохранить выбранные папки. Программа читает их при запуске, поэтому нужен перезапуск."""
    import config as CFG
    data = (j.get("data_dir") or "").strip()
    mount = (j.get("mount") or "").strip()
    ai = (j.get("ai_dir") or "").strip()
    if not data:
        return {"ok": False, "error": "Укажите папку данных программы."}
    try:
        os.makedirs(data, exist_ok=True)
    except OSError as e:
        return {"ok": False, "error": "Не удалось создать папку данных: %s" % e}
    if mount and not os.path.isdir(mount):
        return {"ok": False, "error": "Папка общих дисков не найдена: %s" % mount}
    if ai and not os.path.isdir(ai):
        return {"ok": False, "error": "Папка ИИ не найдена: %s" % ai}
    CFG.save_user_config({"data_dir": data, "mount": mount, "ai_dir": ai})
    _PATHS["changed"] = True
    return {"ok": True, "restart_needed": True,
            "note": "Сохранено. Чтобы папки применились, закройте программу и откройте её снова. Данные при смене папки сами не переезжают."}


def photo_move(action, j, h):
    """«Переместить фотографии» из меню проводника. Только на компьютере с программой: пути – его папки."""
    import web_auth
    import photo_folder as PF
    if web_auth.is_remote(h):
        return {"error": "доступно только на компьютере с программой"}
    st = settings()
    try:
        if action == "status":
            return PF.status()
        if action == "scan":
            res = PF.scan(j.get("path", ""), st.get("photo_store") or "")
            res.update(store=st.get("photo_store") or "", mode=st.get("photo_store_mode") or "move")
            return res
        args = [_on_mount(j.get("path", "")), j.get("store") or st.get("photo_store"), j.get("date"), j.get("title"), j.get("code") or "", j.get("mode") or "move"]
        if action == "plan":
            return PF.plan(*args)
        if action == "start" and j.get("confirm") is True and h.headers.get("Content-Type", "").startswith("application/json"):  # чужой сайт так не отправит
            return PF.start(*args)
        return {"error": "неизвестное действие"}
    except (ValueError, OSError) as e:
        return {"error": str(e)}


def get(p, a, h):
    """True – ответили; False – не наш адрес."""
    if p in STATIC:
        fn, ct = STATIC[p]
        fp = os.path.join(APP_DIR, fn)
        if not os.path.exists(fp):
            h._send("нет файла " + fn, "text/plain", 404)
        else:
            h._send(open(fp, "rb").read(), ct)  # _send сжимает gzip, если браузер умеет
        return True
    if not p.startswith("/api/app/"):
        return False
    r = p[len("/api/app/"):]
    if ai24_api.get(r, a, h):  # 2.4.0: связи, хранилища, структура ИИ
        return True
    if r == "paths":
        h._json(paths_state())
        return True
    if r == "items":
        d = data()
        lane = a.get("lane")
        parked = ("defer", "leave")
        skip = ["program", "service"] if settings().get("skip_programs", True) else []
        rows = [slim(i) for i in d["items"] if (not lane or i["lane"] == lane)
                and (a.get("all") or not i.get("decision") or i["decision"].get("decision") in parked)
                and (a.get("all") or not file_kinds.skipped(i.get("kind"), skip))]
        h._json({"items": rows, "settings": settings()})
    elif r == "stats":
        h._json(stats())
    elif r == "pending_exec":
        h._json(pending_exec())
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
    elif r == "sort_info":
        h._json(sort_info(a.get("path", "")))
    elif r == "schedule":
        try:
            h._json(schedule_info(a.get("task") == "1"))
        except (ValueError, OSError) as e:
            h._json({"error": str(e)})
    elif r == "open":  # внешняя ссылка – в обычном браузере пользователя (окно программы – с чистым профилем)
        import web_auth
        h._json(open_external(a.get("url", ""), "remote" if web_auth.is_remote(h) else h.client_address[0]))
    elif r == "openfile":
        import web_auth
        h._json(open_file(a.get("key", ""), "remote" if web_auth.is_remote(h) else h.client_address[0], a.get("reveal") == "1", a.get("drive") == "1"))
    elif r.startswith("photo_move/"):
        h._json(photo_move(r.split("/", 1)[1], a, h))
    elif r.startswith("photo_store/"):
        import photo_store as PS
        st = settings()
        try:
            if r == "photo_store/codes":
                h._json({"codes": PS.suggest_codes(_events_dir(), st.get("photo_store") or "")})
            elif r == "photo_store/journal":
                h._json({"batches": PS.batches()})
            elif r == "photo_store/find":
                h._json(PS.find_code(a.get("code", ""), st.get("photo_store") or "", _events_dir()))
            elif r == "photo_store/status":
                try:
                    h._json({"store": PS.validate_store(st.get("photo_store")), "mode": st.get("photo_store_mode") or "copy", "ok": True})
                except ValueError as e:
                    h._json({"store": st.get("photo_store") or "", "mode": st.get("photo_store_mode") or "copy", "ok": False, "error": str(e)})
            else:
                h._send("{}", code=404)
        except (ValueError, OSError) as e:
            h._json({"error": str(e)})
    elif r == "fs":
        try:
            h._json(fs_list(a.get("path", "")))
        except ValueError as e:
            h._json({"error": str(e)})
    elif r == "prompts":
        h._json(prompts())
    elif r == "prompts/preview":
        h._json(prompt_preview(a.get("key", "")))
    elif r == "auth":
        import web_auth
        st = web_auth.status(h)
        st["tunnel"] = tunnel_status()
        h._json(st)
    elif r in ("ai", "ai/models", "ai/pull", "ai/oc"):
        import ai_provider as AP
        try:
            if r == "ai":
                s = settings()
                if a.get("hw") == "1" or "hw" not in _AI:
                    _AI["hw"] = AP.hardware()
                h._json({"provider": s.get("ai_provider") or "ollama", "model": s.get("ai_model", ""), "vision": s.get("ai_vision_model", ""),
                         "keys": {p_: AP.has_key(p_) for p_ in AP.PROVIDERS}, "providers": AP.PROVIDERS,
                         "hw": _AI["hw"], "ollama": AP.ollama_status(), "pull": AP.pull_status()})
            elif r == "ai/oc":
                h._json(AP.oc_status())
            elif r == "ai/models":
                ms = AP.models(a.get("p", ""))
                for m in ms:
                    m["per1000"] = AP.estimate(m["in"], m["out"])
                h._json({"models": ms})
            else:
                h._json(AP.pull_status())
        except Exception as e:
            h._json({"error": f"{type(e).__name__}: {e}"[:300]})
    elif r == "menu/status":
        h._json(menu_status())
    elif r == "version":
        import app_update
        h._json(app_update.status(settings().get("update_repo", ""), force=a.get("force") == "1"))
    elif r == "update/status":
        import app_update
        h._json(app_update.install_status())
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
        try:
            h._json(upload(q.get("name"), q.get("batch"), h.rfile.read(n)))
        except (ValueError, OSError) as e:
            h._json({"ok": False, "error": str(e)})
        return True
    j = json.loads(h.rfile.read(n) or b"{}")
    if ai24_api.post(r, j, h):  # 2.4.0: связи, хранилища, структура ИИ, пропуск дня, встроить уроки
        return True
    if r == "paths":
        h._json(paths_save(j))
        return True
    if r == "settings":
        try:
            h._json(save_settings(j))
        except ValueError as e:
            h._json({"error": str(e)})
    elif r == "photo_manual":  # правки ручных групп фото (файлы на диске не трогаются)
        import photo_manual as PM
        try:
            res = PM.apply_op(j)
            _cache["sig"] = None
            h._json({"ok": True, "id": res["id"]})
        except (ValueError, OSError) as e:
            h._json({"ok": False, "error": str(e)})
    elif r.startswith("photo_move/"):
        h._json(photo_move(r.split("/", 1)[1], j, h))
    elif r in ("photo_store/plan", "photo_store/apply", "photo_store/rollback"):
        import web_auth
        local = not web_auth.is_remote(h)
        try:
            if r == "photo_store/rollback":
                if not local:
                    raise ValueError("откат раскладки – только на компьютере с программой")
                import photo_store as PS
                h._json(PS.rollback(j.get("batch", "")))
                _cache["sig"] = None
            else:
                j["action"] = r.split("/")[1]
                h._json(photo_store_do(j, local))
        except (ValueError, OSError) as e:
            h._json({"ok": False, "error": str(e)})
    elif r == "dupes/pick":
        import dupe_rules as DR
        try:
            if j.get("rule") not in DR.RULES:
                raise ValueError("неизвестное правило")
            h._json({"ok": True, "picks": dupes_pick(j["rule"], j.get("main", ""))})
        except ValueError as e:
            h._json({"ok": False, "error": str(e)})
    elif r == "lessons/toggle":
        import lessons
        h._json(lessons.toggle(j.get("id"), j.get("on")))
    elif r == "lessons/rebuild":
        import lessons
        h._json(lessons.rebuild())
    elif r == "inbox/analyze":
        h._json(analyze(j.get("batch"), j.get("engine", "local")))
    elif r in ("inbox/hide", "inbox/delete", "inbox/restore"):
        try:
            if r == "inbox/hide":
                h._json(inbox_hide(j.get("id", ""), bool(j.get("all")), bool(j.get("show"))))
            elif r == "inbox/delete":
                h._json(inbox_delete(j.get("batch", ""), j.get("name", ""), bool(j.get("all"))))
            else:
                h._json(inbox_restore(j.get("to", "")))
        except (ValueError, OSError) as e:
            h._json({"ok": False, "error": str(e)})
    elif r == "shortcuts/apply":
        h._json(shortcut_apply(j.get("keys")))
    elif r in ("menu", "menu/install"):
        import web_auth
        if web_auth.is_remote(h):  # меню проводника – только с самого компьютера
            h._json({"ok": False, "error": "доступно только на компьютере с программой"})
        else:
            try:
                h._json(menu_send(j.get("mode"), j.get("paths")) if r == "menu" else menu_install(bool(j.get("on", True))))
            except Exception as e:
                h._json({"ok": False, "error": f"{e}"[:300]})
    elif r in ("schedule", "schedule/estimate", "schedule/run", "schedule/stop"):
        import web_auth
        try:
            if r == "schedule":
                h._json(schedule_save(j, remote=web_auth.is_remote(h)))
            elif r == "schedule/estimate":
                h._json(schedule_estimate(j))
            elif r == "schedule/run":
                h._json(schedule_run(j))
            else:
                h._json(schedule_stop())
        except (ValueError, OSError) as e:
            h._json({"ok": False, "error": str(e)})
    elif r == "update/install":
        import app_update
        try:
            h._json(app_update.install(settings().get("update_repo", "")))
        except Exception as e:
            h._json({"ok": False, "note": f"{type(e).__name__}: {e}"[:200]})
    elif r in ("auth/set", "auth/clear"):
        import web_auth
        if web_auth.is_remote(h):  # пароль меняется только на самом компьютере
            h._json({"ok": False, "error": "пароль задаётся только на компьютере с программой"})
        else:
            try:
                web_auth.set_password(j.get("password")) if r == "auth/set" else web_auth.clear_password()
                h._json({"ok": True})
            except ValueError as e:
                h._json({"ok": False, "error": str(e)})
    elif r.startswith("ai/"):
        import ai_provider as AP
        try:
            if r == "ai/key":
                AP.save_key(j.get("p"), j.get("key"))
                h._json({"ok": True})
            elif r == "ai/forget":
                AP.forget_key(j.get("p"))
                h._json({"ok": True})
            elif r == "ai/test":
                h._json(AP.test(j.get("p"), j.get("model") or None))
            elif r == "ai/use":
                pv = j.get("p") or "ollama"
                if pv not in ("ollama", "custom", "opencode_app") and not AP.has_key(pv):
                    raise ValueError("сначала вставьте ключ API")
                save_settings({"ai_provider": pv, "ai_model": j.get("model", ""), "ai_vision_model": j.get("vision", "")})
                h._json({"ok": True})
            elif r == "ai/custom":
                base = str(j.get("base") or "").strip().rstrip("/")
                if not re.match(r"^https?://[^\s/]+(/[^\s]*)?$", base):
                    raise ValueError("адрес: начинается с http:// или https://, например http://192.168.1.20:1234/v1")
                key = str(j.get("key") or "").strip()
                if key:
                    os.makedirs(os.path.join(DATA, "secrets"), exist_ok=True)
                    open(os.path.join(DATA, "secrets", "ai_key_custom.txt"), "w", encoding="utf-8").write(key)
                save_settings({"ai_provider": "custom", "ai_custom_base": base, "ai_model": str(j.get("model") or "").strip(),
                               "ai_vision_model": str(j.get("vision") or "").strip()})
                h._json({"ok": True})
            elif r == "ai/pull":
                h._json(AP.pull(j.get("model", "")))
            else:
                h._send("{}", code=404)
        except (ValueError, RuntimeError, OSError) as e:
            h._json({"ok": False, "error": str(e)})
    elif r == "structure/sort_node":
        try:
            h._json(sort_node(j.get("node"), j.get("model", "")))
        except (ValueError, RuntimeError, OSError) as e:
            h._json({"ok": False, "error": str(e)})
    elif r in ("sort_folder", "prompts/save", "prompts/restore", "prompts/use_draft"):
        try:
            if r == "sort_folder":
                h._json(sort_folder(j.get("path"), j.get("etalon"), j.get("copy"), j.get("recursive", True), j.get("model", "")))
            elif r == "prompts/save":
                h._json(prompt_save(j.get("id"), j.get("text")))
            elif r == "prompts/use_draft":
                h._json(prompt_use_draft(j.get("id")))
            else:
                h._json(prompt_restore(j.get("id"), j.get("hist", "")))
        except (ValueError, OSError) as e:
            h._json({"error": str(e)})
    else:
        h._send("{}", code=404)
    return True
