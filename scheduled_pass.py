"""Плановая обработка локальной моделью (с 2.3.0): компьютер сам «мощно поработает» по расписанию, в пределах лимита времени.

Что делает: выбирает очередь файлов в выбранной папке архива –
  (а) ещё не разобранные моделью;
  (б) решения с замечаниями проверок или несогласием моделей;
  (в) решения старше N дней или принятые по другой редакции правил (hash archivist_rules.md + prompts/rules_compact.md);
исключает всё, по чему человек уже принял решение (decisions.jsonl, live_actions.jsonl), и запускает step8_decide.py
с общим дедлайном. Ответы пишутся в DATA/decide_sched.jsonl (не в decide.jsonl: прежнее не затирается) и видны в таблице
как вариант «повтор» (compare_server читает этот файл так же, как decide_recheck.jsonl).

Команды:
  python scheduled_pass.py run [--minutes N] [--manual] [--folder ПАПКА] [--dry-run]
  python scheduled_pass.py --dry-run          размер и состав очереди, «сколько успеет за бюджет», ничего не запускается
  python scheduled_pass.py register|unregister [--dry-run]   задача Windows «Arhivarius scheduled pass» (schtasks)
  python scheduled_pass.py status
С 2.4.0: режим задания (поле mode) – «по файлам» (разбор моделью, как раньше), «по связям» (group_pass.py: кластеры похожих файлов
по эмбеддингам, без модели и без видеокарты) или «оба»; «Пропустить сегодня» (skip_until): очередной запуск по расписанию выходит
с причиной «пропущено пользователем», расписание остаётся включённым, ручной запуск доступен.
Настройки – DATA/app_settings.json, ключ "schedule"; состояние – DATA/scheduled_pass_state.json;
остановить – файл DATA/scheduled_pass.STOP (проверяется после каждого файла); один экземпляр – DATA/scheduled_pass.pid.
Не запускается, пока идёт конвейер (pipeline.lock), частный разбор, повторный разбор по кнопке или чужой этап на видеокарте.
"""
import csv, datetime, glob, json, os, re, subprocess, sys, tempfile, time

import common
from common import DATA, MOUNT, ROOTS, rules_version

HERE = os.path.dirname(os.path.abspath(__file__))
TASK_NAME = "Arhivarius scheduled pass"
OUT_NAME = "decide_sched"          # DATA/decide_sched.jsonl
DEFAULT_MODEL = "gemma4:26b-a4b"
PRIORITIES = ("проблемные сначала", "новые сначала", "старые сначала")
MODES = {"files": "по файлам", "links": "по связям", "both": "оба", "storages": "хранилища", "combo": "сочетание"}   # прежний «режим» (теперь выводится из parts)
PARTS = ("links", "files", "storages")      # что делает запуск (2.6.0: любые сочетания); порядок = порядок выполнения
PART_TITLES = {"files": "по файлам", "links": "по связям", "storages": "хранилища"}
LINK_SHARE = 0.25                           # доля времени «по связям», когда она идёт вместе с другими частями (как «оба» в 2.4.0)
SKIPPED = "пропущено пользователем"
DEFAULTS = {"enabled": False, "folder": "", "budget_minutes": 90, "start_time": "02:00", "every_days": 1,
            "redo_after_days": 0, "redo_on_new_rules": False, "model": "", "priority": PRIORITIES[0],
            "mode": "files", "skip_until": "", "storage_ids": [], "parts": []}
LIMITS = {"budget_minutes": (5, 720), "every_days": (0, 14), "redo_after_days": (0, 3650)}
UNSORTED = re.compile(r"разобрать|перенести|неразобр", re.I)  # как в step8_decide
SOFT_WORDS = ("без цитаты", "не подтвержд")                    # мягкие замечания (как в compare_server): не считаются проблемой
GPU_SCRIPTS = re.compile(r"step(?:4b_ocr|4c_ocr_pdf|6_embed|8_decide|8b_review|8c_verify|8e_embverify|8q_second|11_mm_embed|13_images)|storage_ai"
                         r"|compare_models|model_compare|pipeline\.py")
STARTUP_SEC = 90          # прогрев модели при расчёте «успеет»
DEFAULT_SEC_PER_FILE = 40  # пока нет данных о скорости
GRACE_SEC = 600           # сколько ждать завершения последнего файла после дедлайна, прежде чем прервать
BELOW_NORMAL = 0x00004000
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
DETACHED = getattr(subprocess, "DETACHED_PROCESS", 0)


def parts_from_mode(mode):
    return {"files": ["files"], "links": ["links"], "both": ["links", "files"], "storages": ["storages"]}.get(mode, ["files"])


def mode_of(parts):
    """Прежнее название режима для сочетания частей (для старых записей и API)."""
    ps = set(parts)
    return {frozenset(["files"]): "files", frozenset(["links"]): "links", frozenset(["storages"]): "storages",
            frozenset(["files", "links"]): "both"}.get(frozenset(ps), "combo")


def parts_of(cfg):
    """Выбранные части запуска по порядку выполнения: «по связям» → «по файлам» → «хранилища». Старое поле mode понимается как раньше."""
    raw = [x for x in PARTS if x in (cfg.get("parts") or [])]
    return raw or parts_from_mode(cfg.get("mode", "files"))


def p(*parts):
    return os.path.join(DATA, *parts)


def now_iso(t=None):
    return datetime.datetime.fromtimestamp(t or time.time()).strftime("%Y-%m-%dT%H:%M:%S")


def log(msg):
    try:
        with open(p("scheduled_pass.log"), "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except OSError:
        pass


def _read_json(path, default):
    try:
        return json.load(open(path, encoding="utf-8-sig"))
    except (OSError, ValueError):
        return default


def _write_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


# ---------- настройки ----------
def main_root():
    return (_read_json(p("app_settings.json"), {}).get("main_root") or "Основной архив").strip()


def _inside(path, base):
    path, base = os.path.normcase(os.path.abspath(path)), os.path.normcase(os.path.abspath(base))
    return path == base or path.startswith(base.rstrip("\\/") + os.sep)


def normalize_folder(raw, main=None):
    """Папка архива «Диск/путь/…» (через /). Принимает и путь на компьютере внутри Google Диска (из окна выбора папки).
    Только внутри разрешённых корней: диск архива из ROOTS или папка первого уровня в MOUNT; «..» и недопустимые знаки – ошибка."""
    raw = (raw or "").strip().strip('"')
    if not raw:
        return main if main is not None else main_root()
    if re.match(r"^[A-Za-z]:[\\/]|^\\\\|^/", raw):
        ap = os.path.abspath(raw)
        if not _inside(ap, MOUNT):
            raise ValueError("папка должна быть на Google Диске (внутри архива), а не на компьютере: " + raw)
        raw = os.path.relpath(ap, MOUNT)
    parts = [x for x in re.split(r"[\\/]+", raw) if x not in ("", ".")]
    if not parts or parts == ["."]:
        raise ValueError("выберите диск архива или папку внутри него, а не весь «Общий диск»")
    if ".." in parts or any(re.search(r'[<>:"|?*\x00-\x1f]', x) for x in parts):
        raise ValueError("в пути папки недопустимые знаки: " + raw)
    if parts[0] not in set(ROOTS.values()) and not os.path.isdir(os.path.join(MOUNT, parts[0])):
        raise ValueError("нет такого диска архива: «%s»" % parts[0])
    return "/".join(parts)


def _int(v, name):
    if isinstance(v, bool) or not isinstance(v, (int, float, str)):
        raise ValueError("%s: нужно число" % name)
    try:
        f = float(str(v).replace(",", ".").strip())
    except ValueError:
        raise ValueError("%s: нужно число" % name)
    if f != int(f):
        raise ValueError("%s: нужно целое число" % name)
    return int(f)


def _bool(v, name):
    if isinstance(v, bool):
        return v
    if v in (0, 1) and not isinstance(v, float):
        return bool(v)
    raise ValueError("%s: нужно «да» или «нет»" % name)


def validate(j, base=None):
    """Проверяет значения и возвращает полный набор настроек; при ошибке – ValueError с понятным текстом.
    j – присланные поля (можно часть), base – что уже сохранено."""
    s = dict(DEFAULTS)
    s.update({k: v for k, v in (base or {}).items() if k in DEFAULTS})
    for k, v in (j or {}).items():
        if k not in DEFAULTS:
            continue  # лишние поля игнорируем
        if k in ("enabled", "redo_on_new_rules"):
            s[k] = _bool(v, k)
        elif k in LIMITS:
            n = _int(v, {"budget_minutes": "Минут работы", "every_days": "Раз в N дней", "redo_after_days": "Дней давности"}[k])
            lo, hi = LIMITS[k]
            if not lo <= n <= hi:
                raise ValueError("%s: допустимо от %d до %d" % ({"budget_minutes": "минут работы", "every_days": "дней между запусками (0 – только вручную)",
                                                                  "redo_after_days": "дней давности (0 – выключено)"}[k], lo, hi))
            s[k] = n
        elif k == "start_time":
            m = re.fullmatch(r"(\d{1,2}):(\d{2})", str(v).strip())
            if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
                raise ValueError("время запуска: нужно ЧЧ:ММ, например 02:00")
            s[k] = "%02d:%s" % (int(m.group(1)), m.group(2))
        elif k == "priority":
            if v not in PRIORITIES:
                raise ValueError("порядок очереди: одно из «%s»" % "», «".join(PRIORITIES))
            s[k] = v
        elif k == "mode":
            if v not in MODES:
                raise ValueError("режим задания: «по файлам», «по связям», «оба» или «хранилища»")
            s[k] = v
            if v != "combo":
                s["parts"] = parts_from_mode(v)
        elif k == "parts":
            pass  # разбирается ниже, после mode: если пришли оба, главнее parts
        elif k == "storage_ids":  # какие хранилища разбирать и в каком порядке (режим «хранилища»); пусто – все с ролью «разбирать постоянно» и «эталон»
            if not isinstance(v, (list, tuple)):
                raise ValueError("хранилища для плановой обработки: нужен список")
            ids = []
            for x in v:
                x = str(x).strip()
                if not re.fullmatch(r"[\w\-]{1,60}", x):
                    raise ValueError("хранилища для плановой обработки: недопустимый идентификатор")
                if x not in ids:
                    ids.append(x)
            if len(ids) > 50:
                raise ValueError("хранилищ в очереди слишком много (до 50)")
            s[k] = ids
        elif k == "skip_until":
            v = str(v or "").strip()
            if v:
                try:
                    datetime.datetime.strptime(v, "%Y-%m-%d")
                except ValueError:
                    raise ValueError("пропуск до: нужна дата ГГГГ-ММ-ДД")
            s[k] = v
        elif k == "model":
            v = str(v or "").strip()
            if v and not re.fullmatch(r"[\w.\-:/]{1,80}", v):
                raise ValueError("название модели: только буквы, цифры и . - : /")
            s[k] = v
        elif k == "folder":
            s[k] = normalize_folder(v) if str(v or "").strip() else ""
    if isinstance((j or {}).get("parts"), (list, tuple)) or "parts" in (j or {}):
        v = (j or {}).get("parts")
        if not isinstance(v, (list, tuple)):
            raise ValueError("части запуска: нужен список")
        bad = [x for x in v if x not in PARTS]
        if bad:
            raise ValueError("части запуска: «по файлам», «по связям», «хранилища» (получено: %s)" % ", ".join(map(str, bad)))
        ps = [x for x in PARTS if x in v]
        if not ps:
            raise ValueError("отметьте хотя бы одну часть запуска: «по файлам», «по связям» или «хранилища»")
        s["parts"] = ps
        s["mode"] = mode_of(ps)
    elif s.get("parts"):
        s["parts"] = [x for x in PARTS if x in s["parts"]] or parts_from_mode(s["mode"])
    return s


def today(now=None):
    return (now or datetime.datetime.now()).strftime("%Y-%m-%d")


def load_schedule(now=None):
    """Настройки с умолчаниями (испорченные значения заменяются умолчанием, а не ломают страницу). folder пуст → main_root.
    Пропуск (skip_until), срок которого прошёл, считается снятым."""
    raw = _read_json(p("app_settings.json"), {}).get("schedule")
    s = dict(DEFAULTS)
    for k, v in (raw if isinstance(raw, dict) else {}).items():
        try:
            s.update(validate({k: v}, s) if k in DEFAULTS else {})
        except ValueError:
            pass
    s["parts"] = parts_of(s)
    s["mode"] = mode_of(s["parts"])
    s["folder"] = s["folder"] or main_root()
    if s["skip_until"] and s["skip_until"] < today(now):
        s["skip_until"] = ""
    return s


def save_schedule(j):
    """Сохранить настройки. Пропуск дня (skip_until) меняется только через set_skip/clear_skip: устаревшая страница не вернёт и не снимет его."""
    j = {k: v for k, v in (j or {}).items() if k != "skip_until"}
    cur = _read_json(p("app_settings.json"), {}).get("schedule")
    base = load_schedule()
    s = validate(j, base)
    s["skip_until"] = base["skip_until"] if isinstance(cur, dict) and cur.get("skip_until") else ""
    st = _read_json(p("app_settings.json"), {})
    st["schedule"] = s
    _write_json(p("app_settings.json"), st)
    s = dict(s)
    s["folder"] = s["folder"] or main_root()
    return s


# ---------- «Пропустить сегодня» ----------
def next_run_date(cfg=None, now=None):
    """Дата ближайшего запуска по расписанию (ГГГГ-ММ-ДД): сегодня, если время запуска ещё не прошло, иначе завтра
    (при «раз в N дней» – через N дней после последнего запуска по расписанию, если он известен)."""
    cfg = cfg or load_schedule(now)
    now = now or datetime.datetime.now()
    h, m = (int(x) for x in cfg["start_time"].split(":"))
    start_today = now.replace(hour=h, minute=m, second=0, microsecond=0)
    if now < start_today:
        return today(now)
    nxt = now + datetime.timedelta(days=1)
    n = int(cfg.get("every_days") or 1)
    if n > 1:
        last = [x for x in (read_state().get("history") or []) if not x.get("manual")]
        t = _ts(last[-1]["start"]) if last else None
        if t:
            cand = t + datetime.timedelta(days=n)
            if cand.date() > now.date():
                nxt = cand
    return today(nxt)


def set_skip(now=None):
    """Пропустить ближайший запуск по расписанию (один раз). Расписание остаётся включённым. Возвращает дату пропуска."""
    d = next_run_date(None, now)
    st = _read_json(p("app_settings.json"), {})
    sch = dict(st.get("schedule") or {})
    sch["skip_until"] = d
    st["schedule"] = sch
    _write_json(p("app_settings.json"), st)
    return d


def clear_skip():
    st = _read_json(p("app_settings.json"), {})
    sch = dict(st.get("schedule") or {})
    sch["skip_until"] = ""
    st["schedule"] = sch
    _write_json(p("app_settings.json"), st)


def skip_active(cfg=None, now=None):
    cfg = cfg or load_schedule(now)
    return bool(cfg.get("skip_until")) and today(now) <= cfg["skip_until"]


def model_name(cfg=None):
    m = ((cfg or load_schedule()).get("model") or "").strip()
    if m:
        return m
    try:
        return open(p("chosen_model.txt"), encoding="utf-8").read().strip() or DEFAULT_MODEL
    except OSError:
        return DEFAULT_MODEL


# ---------- чтение данных ----------
def _jsonl(path):
    try:
        f = open(path, encoding="utf-8-sig")
    except OSError:
        return
    with f:
        for l in f:
            try:
                j = json.loads(l)
            except ValueError:
                continue  # строка ещё дописывается
            if isinstance(j, dict):
                yield j


def _load_index():
    try:
        with open(p("index.csv"), encoding="utf-8-sig") as f:
            return list(csv.DictReader(f))
    except OSError:
        return []


def _norm(s):
    return (s or "").replace("\\", "/").strip("/").casefold().replace("ё", "е")


def _ts(s):
    try:
        return datetime.datetime.strptime(str(s)[:19], "%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return None


def human_keys():
    """Ключи, по которым человек уже принял решение: decisions.jsonl (кроме отменённых) и live_actions.jsonl (кроме возвратов)."""
    last = {}
    for j in _jsonl(p("decisions.jsonl")):
        if j.get("key"):
            last[j["key"]] = j.get("decision")
    out = {k for k, d in last.items() if d != "undo"}
    last = {}
    for j in _jsonl(p("live_actions.jsonl")):
        if j.get("key"):
            last[j["key"]] = j.get("op")
    return out | {k for k, o in last.items() if o != "back"}


# файл → название источника; позже в списке = новее при равенстве или отсутствии ts
MODEL_SOURCES = (("decide_gemma.jsonl", "gemma"), ("decide.jsonl", "итог"), ("decide_recheck.jsonl", "повтор"), (OUT_NAME + ".jsonl", "план"))


def model_records():
    """{ключ: (запись, источник)} – последний ответ модели по каждому ключу (строки с ошибкой без final пропускаются)."""
    out = {}
    for fn, src in MODEL_SOURCES:
        for j in _jsonl(p(fn)):
            k = j.get("key")
            if not k or not isinstance(j.get("final"), dict):
                continue
            old = out.get(k)
            if old and old[0].get("ts") and j.get("ts") and j["ts"] < old[0]["ts"]:
                continue
            out[k] = (j, src)
    return out


def _last_by_key(name):
    return {j["key"]: j for j in _jsonl(p(name)) if j.get("key")}


def problems(k, rec, review, verify, checks, second):
    """Причины, по которым решение стоит перепроверить (замечания проверок, несогласие моделей)."""
    out = []
    hard = [b for b in (rec.get("bad_final") or []) if not any(w in b for w in SOFT_WORDS)]
    if hard:
        out.append("замечания проверок: " + "; ".join(hard)[:120])
    if rec.get("agree") is False:
        out.append("два прохода модели не согласны")
    if (rec.get("final") or {}).get("confidence") == "low":
        out.append("низкая уверенность")
    rv = review.get(k) or {}
    if rv.get("verdict") in ("move", "human"):
        out.append("сверка по папке: " + ("лучше в другую" if rv["verdict"] == "move" else "нужен человек"))
    if (verify.get(k) or {}).get("ok") is False:
        out.append("непохож на соседей по смыслу")
    if k in checks:
        out.append("проверка файла: " + checks[k])
    q = second.get(k)
    if q and isinstance(q.get("final"), dict):
        a, b = rec.get("final") or {}, q["final"]
        fa = _norm(a.get("target_folder") or a.get("new_folder"))
        fb = _norm(b.get("target_folder") or b.get("new_folder"))
        if fa and fb and fa != fb:
            out.append("модели предлагают разные папки")
    return out


def _is_junk(r):
    n = (r.get("name") or "").lower()
    return (r.get("mime") == "application/vnd.google-apps.shortcut" or n.endswith((".lnk", ".url", ".tmp")) or n.startswith("~$")
            or r.get("name") == "_О папке.txt")


def storage_ids(cfg=None):
    """Хранилища плановой обработки по порядку: выбранные (существуют, включены, роль не «только учитывать»), иначе все подходящие."""
    import storage_ai as SA
    import storages
    cfg = cfg or load_schedule()
    have = {x["id"]: x for x in storages.load() if x["enabled"] and SA.level(x) != "index"}
    ids = [i for i in (cfg.get("storage_ids") or []) if i in have]
    return ids or list(have)


def _storages_queue(cfg):
    import storage_ai as SA
    ids = storage_ids(cfg)
    per = {i: SA.status(i).get("queue_total", 0) for i in ids}
    return ids, per, sum(per.values())


def build_queue(cfg=None, now=None, rows=None):
    """Очередь ключей по настройкам. Возвращает {"keys": [...], "items": [...], counts…}; дублей нет, решённое человеком исключено.
    С 2.6.0 для сочетания «по файлам» + «хранилища» total = файлы + единицы работы хранилищ, раздельно – parts_queue."""
    cfg = cfg or load_schedule()
    parts = parts_of(cfg)
    if parts == ["storages"]:  # 2.5.0: очередь – единицы работы по хранилищам (текст, картинки, эмбеддинги, решения), не файлы Диска
        import storage_ai as SA
        ids, per, tot = _storages_queue(cfg)
        return {"keys": [], "items": [], "total": tot, "new": tot, "flagged": 0, "old": 0, "human_skipped": 0, "rules_ver": rules_version(),
                "folder": "хранилища: " + ", ".join((SA.get_storage(i) or {}).get("name", i) for i in ids), "storages": per,
                "parts_queue": {"storages": tot}}
    if "storages" in parts:  # сочетание: очередь файлов Диска + очередь хранилищ
        import storage_ai as SA
        if "files" in parts:
            q = build_queue(dict(cfg, parts=["files"], mode="files"), now, rows)
        else:
            q = {"keys": [], "items": [], "total": 0, "new": 0, "flagged": 0, "old": 0, "human_skipped": 0, "rules_ver": rules_version(), "folder": cfg["folder"] or main_root()}
        ids, per, tot = _storages_queue(cfg)
        return dict(q, storages=per, files_total=q["total"], storages_total=tot, total=q["total"] + tot,
                    parts_queue={"files": q["total"], "storages": tot})
    now = now or datetime.datetime.now()
    cur = rules_version()
    folder = _norm(cfg["folder"] or main_root())
    rows = _load_index() if rows is None else rows
    recs = model_records()
    human = human_keys()
    review, verify, second = _last_by_key("review.jsonl"), _last_by_key("verify.jsonl"), _last_by_key("decide_q.jsonl")
    checks = {}
    for j in _jsonl(p("checks.jsonl")):
        if j.get("key") and j.get("kind") != "photo_dup":
            checks.setdefault(j["key"], str(j.get("kind")))
    explicit = folder != _norm(main_root())  # выбрана конкретная папка, а не весь главный диск
    unsorted_keys = set()
    try:
        with open(p("proposals.csv"), encoding="utf-8-sig") as f:
            unsorted_keys = {x["key"] for x in csv.DictReader(f) if x.get("unsorted") == "1"}
    except OSError:
        pass
    items, seen, skipped_human = {}, set(), 0
    for r in rows:
        k = r.get("key")
        if not k or k in seen:
            continue
        seen.add(k)
        full = _norm((r.get("root") or "") + "/" + (r.get("folder") or "").strip("/"))
        if not (full == folder or full.startswith(folder + "/")) or not (r.get("root") or "").startswith("Основной архив"):
            continue  # вне папки или не основной корень архива (так отбирает и step8_decide)
        if _is_junk(r):
            continue
        if k in human:
            skipped_human += 1
            continue
        cats, why, age = [], [], None
        hit = recs.get(k)
        if not hit:
            # «ещё не разобран»: файл из папки «разобрать…»; если выбрана конкретная папка – любой её файл с извлечённым текстом.
            # Весь главный диск целиком: файлы в уже устроенных папках не трогаем (только замечания и повтор старого).
            if UNSORTED.search(r.get("folder") or "") or k in unsorted_keys or (explicit and os.path.exists(p("text", (r.get("id") or "") + ".txt"))):
                cats.append("new")
                why.append("ещё не разобран")
        else:
            rec, src = hit
            t = _ts(rec.get("ts"))
            age = (now - t).days if t else None
            rules_old = bool(cur) and rec.get("rules_ver") != cur
            fresh = src in ("повтор", "план") and not rules_old  # уже перепроверен по нынешним правилам
            pr = [] if fresh else problems(k, rec, review, verify, checks, second)
            if pr:
                cats.append("flagged")
                why += pr
            if cfg["redo_after_days"] and age is not None and age >= cfg["redo_after_days"]:
                cats.append("old")
                why.append("решению %d дн." % age)
            if cfg["redo_on_new_rules"] and rules_old:
                if "old" not in cats:
                    cats.append("old")
                why.append("принято по прежней редакции правил" if rec.get("rules_ver") else "принято по прежней редакции правил (давность неизвестна)")
        if cats:
            items[k] = {"key": k, "name": r.get("name", ""), "folder": r.get("folder", ""), "cats": cats, "reasons": why, "age": age,
                        "modified": r.get("modified", "")}
    rank = {"проблемные сначала": {"flagged": 0, "new": 1, "old": 2}, "новые сначала": {"new": 0, "flagged": 1, "old": 2},
            "старые сначала": {"old": 0, "flagged": 1, "new": 2}}[cfg["priority"]]

    def sk(it):
        main = min(rank[c] for c in it["cats"])
        it["main"] = next(c for c in it["cats"] if rank[c] == main)
        mod = it["modified"] or ""
        newest_first = cfg["priority"] != "старые сначала"
        # внутри группы: проблемные – по числу причин; старые – давнее первым; новые – по дате файла
        tie = (-len(it["reasons"]), mod) if it["main"] == "flagged" else (-(it["age"] if it["age"] is not None else 10 ** 6), mod) \
            if it["main"] == "old" else (0, _inv(mod) if newest_first else mod)
        return (main,) + tie + (it["key"],)
    order = sorted(items.values(), key=sk)
    cnt = {c: sum(1 for it in order if it["main"] == c) for c in ("new", "flagged", "old")}
    return {"keys": [it["key"] for it in order], "items": order, "total": len(order), "new": cnt["new"], "flagged": cnt["flagged"],
            "old": cnt["old"], "human_skipped": skipped_human, "rules_ver": cur, "folder": cfg["folder"] or main_root(),
            "parts_queue": {"files": len(order)}}


def _inv(s):
    """Строка, сортирующаяся в обратном порядке (для «новые первыми»)."""
    return tuple(-ord(c) for c in s)


# ---------- скорость и оценка ----------
def sec_per_file():
    """(секунд на файл, откуда взято): прошлые запуски → журналы step8 → умолчание."""
    h = [x for x in (_read_json(p("scheduled_pass_state.json"), {}).get("history") or []) if x.get("processed", 0) >= 5 and x.get("seconds", 0) > 0]
    h = h[-5:]
    if h:
        return sum(x["seconds"] for x in h) / sum(x["processed"] for x in h), "по прошлым запускам"
    logs = sorted((f for f in glob.glob(p("*.log")) if re.match(r"(scheduled_pass|decide|v2_pass)", os.path.basename(f))),
                  key=os.path.getmtime, reverse=True)
    for f in logs:
        try:
            m = re.findall(r"(\d+)/\d+\s+(\d+) с/файл", open(f, encoding="utf-8", errors="replace").read())
        except OSError:
            continue
        if m:
            return float(m[-1][1]), "по журналу " + os.path.basename(f)
    return float(DEFAULT_SEC_PER_FILE), "примерно: данных о скорости пока нет"


def storages_work(cfg):
    """(оценка секунд работы по выбранным хранилищам, единиц работы, секунд на единицу) – по статистике самих хранилищ."""
    import storage_ai as SA
    sec = units = 0
    for i in storage_ids(cfg):
        s_ = SA.status(i)
        sec += (s_.get("eta_min") or 0) * 60
        units += s_.get("queue_total", 0)
    return sec, units, (sec / units if units else 0)


def split_budget(parts, budget, work=None):
    """Как делится время запуска между выбранными частями: {часть: минут}.
    «По связям» (считается на процессоре) – четверть времени, если идёт вместе с другими; остальное – между «по файлам» и «хранилища»:
    поровну, но если одной части для всей её очереди нужно меньше, остаток достаётся другой. work – {часть: оценка секунд работы}
    (None или нет ключа – неизвестно; 0 – делать нечего, время не выделяется). Во время запуска остаток времени делится заново
    по тем же долям, поэтому всё, что часть не использовала, достаётся следующим."""
    parts = [x for x in PARTS if x in parts]
    work = work or {}
    if len(parts) <= 1:
        return {x: float(budget) for x in parts}
    out, rest = {}, float(budget)
    if "links" in parts:
        out["links"] = round(max(1.0, budget * LINK_SHARE), 1)
        rest -= out["links"]
    gpu = [x for x in parts if x != "links"]
    if len(gpu) == 1:
        out[gpu[0]] = round(rest, 1)
        return out
    a, b = gpu
    wa, wb = work.get(a), work.get(b)
    fair = rest / 2
    need = lambda w: None if w is None else w / 60 + (STARTUP_SEC / 60 if w else 0)
    na, nb = need(wa), need(wb)
    if na == 0 and nb == 0:
        out[a] = out[b] = round(rest / 2, 1)
    elif na == 0:
        out[a], out[b] = 0.0, round(rest, 1)
    elif nb == 0:
        out[a], out[b] = round(rest, 1), 0.0
    elif na is not None and na < fair:
        out[a], out[b] = round(na, 1), round(rest - na, 1)
    elif nb is not None and nb < fair:
        out[b], out[a] = round(nb, 1), round(rest - nb, 1)
    else:
        out[a] = out[b] = round(fair, 1)
    return out


def estimate(q, budget_minutes, cfg=None):
    """Сколько успеет за бюджет. Для одной части – как раньше (fits, minutes_needed…); для сочетания добавляется parts: по каждой части доля времени,
    очередь и «успеет около K»; общий fits – сумма."""
    spf, src = sec_per_file()
    fits = max(0, int((budget_minutes * 60 - STARTUP_SEC) / spf)) if spf else 0
    need = q["total"] * spf / 60
    e = {"sec_per_file": round(spf, 1), "speed_source": src, "fits": min(fits, q["total"]), "minutes_needed": round(need),
         "runs_needed": (int(q["total"] / fits) + (q["total"] % fits > 0)) if fits else None}
    parts = parts_of(cfg) if cfg else ["files"]
    if len(parts) <= 1 and parts != ["storages"]:
        return e
    pq = q.get("parts_queue") or {}
    work, info = {}, {}
    if "files" in parts:
        work["files"] = (pq.get("files") or 0) * spf
    st_units = st_spu = 0
    if "storages" in parts:
        sw, st_units, st_spu = storages_work(cfg)
        work["storages"] = sw
    split = split_budget(parts, budget_minutes, work)
    out, total_fits, total_need = [], 0, 0.0
    for part in [x for x in PARTS if x in parts]:
        mins = split.get(part, 0.0)
        row = {"id": part, "title": PART_TITLES[part], "minutes": mins, "queue": None, "fits": None, "unit": ""}
        if part == "files":
            row.update(queue=pq.get("files", 0), unit="файлов", fits=min(pq.get("files", 0), max(0, int((mins * 60 - STARTUP_SEC) / spf))) if mins and spf else 0)
            total_need += work["files"] / 60
        elif part == "storages":
            row.update(queue=st_units, unit="единиц работы (этапов по файлам)",
                       fits=min(st_units, int(mins * 60 / st_spu)) if mins and st_spu else (st_units if mins and not st_spu else 0))
            total_need += work["storages"] / 60
        else:
            row.update(unit="считается на процессоре, без модели")
        if row["fits"]:
            total_fits += row["fits"]
        out.append(row)
    e.update(parts=out, fits=total_fits, minutes_needed=round(total_need), split=split)
    return e


# ---------- занятость и процессы ----------
def _alive(pid):
    if os.name != "nt":
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    import ctypes
    k = ctypes.windll.kernel32
    h = k.OpenProcess(0x1000, False, pid)
    if not h:
        return False
    code = ctypes.c_ulong()
    ok = k.GetExitCodeProcess(h, ctypes.byref(code))
    k.CloseHandle(h)
    return bool(ok) and code.value == 259


def running_pid():
    try:
        pid = int(open(p("scheduled_pass.pid")).read().strip())
    except (OSError, ValueError):
        return 0
    return pid if pid != os.getpid() and _alive(pid) else 0


def foreign_gpu_process():
    """Имя чужого процесса на видеокарте (другой разбор из консоли) или пустая строка. Не удалось узнать – пусто."""
    if os.name != "nt":
        return ""
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                              "Get-CimInstance Win32_Process -Filter \"Name like 'python%'\" | Select-Object ProcessId,CommandLine | ConvertTo-Json -Compress"],
                             capture_output=True, timeout=25, creationflags=NOWIN).stdout.decode("utf-8", "replace").strip()
        data = json.loads(out) if out else []
    except (OSError, ValueError, subprocess.SubprocessError):
        return ""
    for x in [data] if isinstance(data, dict) else data:
        cl = x.get("CommandLine") or ""
        m = GPU_SCRIPTS.search(cl)
        if m and x.get("ProcessId") != os.getpid() and "scheduled_pass" not in cl:
            return m.group(0)
    return ""


def busy_reason():
    """Причина, почему нельзя запускаться сейчас, или пустая строка (логика recheck_worker + чужие прогоны)."""
    try:
        import recheck_worker as RW
        why = RW.pipeline_busy()
        if why:
            return why
    except Exception as e:  # модуль не должен ронять расписание
        log("busy: recheck_worker: %s" % e)
    st = _read_json(p("recheck_status.json"), {})
    try:
        if st.get("state") == "разбирает" and _alive(int(open(p("recheck_worker.pid")).read().strip())):
            return "идёт повторный разбор по кнопке «Разобрать заново»"
    except (OSError, ValueError):
        pass
    f = foreign_gpu_process()
    return ("модель занята другим разбором (%s)" % f) if f else ""


def lower_priority():
    if os.name == "nt":
        import ctypes
        ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), BELOW_NORMAL)


def unload_models():
    """Выгрузить из Ollama все загруженные модели (как pipeline.unload_models; сначала по сети, потом командой ollama)."""
    try:
        import requests
        from config import OLLAMA_URL
        ms = [m["name"] for m in requests.get(OLLAMA_URL + "/api/ps", timeout=10).json().get("models", [])]
        for m in ms:
            requests.post(OLLAMA_URL + "/api/generate", json={"model": m, "keep_alive": 0}, timeout=60)
        return len(ms)
    except Exception as e:
        log("выгрузка по сети не вышла (%s), пробую ollama stop" % e)
    try:
        out = subprocess.run(["ollama", "ps"], capture_output=True, text=True, timeout=30, creationflags=NOWIN).stdout.splitlines()[1:]
        for l in out:
            if l.strip():
                subprocess.run(["ollama", "stop", l.split()[0]], timeout=60, creationflags=NOWIN)
    except Exception as e:
        log("не удалось выгрузить модели: %s" % e)
    return 0


# ---------- состояние ----------
def read_state():
    return _read_json(p("scheduled_pass_state.json"), {})


def write_state(**kw):
    st = read_state()
    st.update(kw)
    _write_json(p("scheduled_pass_state.json"), st)
    return st


def stop_flag():
    return p("scheduled_pass.STOP")


def request_stop():
    open(stop_flag(), "w").write(now_iso())


def snapshot():
    st = read_state()
    pid = running_pid()
    st["running"] = bool(pid) or (st.get("note") == "запускается" and time.time() - (_ts(st.get("started")) or datetime.datetime.min).timestamp() < 90
                                  if _ts(st.get("started")) else False)
    st["stop_requested"] = os.path.exists(stop_flag())
    cfg = load_schedule()
    st["skip_until"] = cfg["skip_until"]
    st["skip_active"] = skip_active(cfg)
    st["next_run_date"] = next_run_date(cfg) if cfg["enabled"] and cfg["every_days"] else ""
    return st


# ---------- запуск ----------
def _count_ok_since(offset):
    n = 0
    try:
        with open(p(OUT_NAME + ".jsonl"), "rb") as f:
            f.seek(offset)
            for l in f.read().decode("utf-8", "replace").splitlines():
                try:
                    if "error" not in json.loads(l):
                        n += 1
                except ValueError:
                    pass
    except OSError:
        pass
    return n


def _out_size():
    try:
        return os.path.getsize(p(OUT_NAME + ".jsonl"))
    except OSError:
        return 0


def run(minutes=None, manual=False, folder=None, dry_run=False, out=None):
    """Один запуск. Возвращает словарь итога (он же пишется в scheduled_pass_state.json)."""
    out = out or sys.stdout
    cfg = load_schedule()
    if folder:
        cfg["folder"] = normalize_folder(folder)
    budget = minutes if minutes else cfg["budget_minutes"]
    if dry_run:
        return dry_report(cfg, budget, out)
    if not manual and not cfg["enabled"]:
        return {"reason": "выключено", "note": "расписание выключено в настройках"}
    if not manual and skip_active(cfg):  # «Пропустить сегодня»: расписание остаётся включённым, этот запуск не состоится
        res = {"running": False, "reason": SKIPPED, "note": "вы попросили пропустить запуск %s; следующий – по расписанию" % cfg["skip_until"],
               "started": now_iso(), "finished": now_iso(), "manual": False, "processed": 0, "folder": cfg["folder"], "budget_minutes": budget,
               "mode": cfg["mode"], "parts": parts_of(cfg)}
        write_state(**res)
        log("пропущено пользователем (до %s)" % cfg["skip_until"])
        return res
    pid = running_pid()
    if pid:
        return {"reason": "занято", "note": "плановая обработка уже идёт (процесс %d)" % pid}
    # по связям считается на процессоре (numpy), видеокарта не нужна: занятость модели такой запуск не останавливает
    why = busy_reason() if parts_of(cfg) != ["links"] else ""
    if why:
        res = {"running": False, "reason": "занято", "note": why, "finished": now_iso(), "started": now_iso(), "manual": manual,
               "processed": 0, "folder": cfg["folder"], "budget_minutes": budget}
        write_state(**res)
        log("занято: " + why)
        return res
    open(p("scheduled_pass.pid"), "w").write(str(os.getpid()))
    t_start = time.time()
    try:
        return _run_locked(cfg, budget, manual, t_start)
    finally:
        for f in (p("scheduled_pass.pid"), stop_flag()):
            try:
                os.remove(f)
            except OSError:
                pass


def _run_links(cfg, t_start, minutes):
    """Групповой разбор по связям (group_pass.py): без модели и без видеокарты, в пределах minutes минут."""
    try:
        import group_pass
        r = group_pass.run(deadline=t_start + minutes * 60, stop_file=stop_flag())
    except Exception as e:  # групповой разбор не должен ронять плановый запуск
        log("связи: %s: %s" % (type(e).__name__, e))
        r = {"ok": False, "note": "%s: %s" % (type(e).__name__, e)}
    log("связи: пачек %s, файлов %s, %s" % (r.get("packs"), r.get("files"), r.get("note") or "готово"))
    return {k: r.get(k) for k in ("ok", "packs", "files", "misplaced", "note", "seconds", "need")}


def _regen_structure():
    try:
        import ai_structure
        ai_structure.regenerate(scan=True)
    except Exception as e:
        log("структура для ИИ не обновилась: %s" % e)


def _run_locked(cfg, budget, manual, t_start):
    try:
        os.remove(stop_flag())
    except OSError:
        pass
    lower_priority()
    parts = parts_of(cfg)
    _regen_structure()  # файл «Структура для ИИ» обновляется при каждом запуске обработки
    if len(parts) > 1:
        return _run_multi(cfg, budget, manual, t_start, parts)
    mode = parts[0]
    if mode == "storages":
        return _run_storages(cfg, budget, manual, t_start)
    if mode == "links":
        write_state(running=True, pid=os.getpid(), started=now_iso(t_start), finished="", manual=manual, folder=cfg["folder"],
                    budget_minutes=budget, queue_total=0, processed=0, queue_left=0, reason="", note="идёт разбор по связям", mode=mode, parts=parts)
        links = _run_links(cfg, t_start, budget)
        secs = int(time.time() - t_start)
        if os.path.exists(stop_flag()):
            reason = "остановлено вручную"
        elif not links.get("ok"):
            reason = "ошибка" if not links.get("need") else "нечего разбирать"
        else:
            reason = "готово"
        hist = (read_state().get("history") or [])[-29:]
        res = {"running": False, "reason": reason, "note": links.get("note") or "", "started": now_iso(t_start), "finished": now_iso(),
               "manual": manual, "folder": cfg["folder"], "budget_minutes": budget, "processed": 0, "queue_total": 0, "queue_left": 0,
               "seconds": secs, "mode": mode, "parts": parts, "links": links, "history": hist, "pid": 0}
        write_state(**res)
        return res
    return _run_files(cfg, budget, manual, t_start, deadline=t_start + budget * 60, links=None, mode=mode)


def _run_files(cfg, budget, manual, t_start, deadline, links=None, mode="files", final=True, done_before=0):
    """Разбор файлов Диска моделью (step8_decide.py) до deadline. final=False – часть сочетания: итог в состояние не пишется,
    возвращается словарь {reason, note, processed, left}; done_before – сколько уже сделали предыдущие части (для счётчика на экране)."""
    q = build_queue(dict(cfg, parts=["files"], mode="files"))
    base = {"running": True, "pid": os.getpid(), "started": now_iso(t_start), "finished": "", "manual": manual, "folder": q["folder"],
            "budget_minutes": budget, "queue_total": q["total"], "processed": 0, "queue_left": q["total"], "reason": "", "note": "",
            "model": model_name(cfg), "mode": mode, "parts": parts_of(cfg), "links": links}
    if not q["keys"]:
        res = dict(base, running=False, reason="очередь пуста", note="в выбранной папке нечего обрабатывать", finished=now_iso(), seconds=0)
        if final:
            write_state(**res)
            log("очередь пуста")
        return res
    if final:
        write_state(**base)
    fd, kf = tempfile.mkstemp(prefix="sched_", suffix=".txt", dir=DATA)
    os.write(fd, "".join(k + "\n" for k in q["keys"]).encode("utf-8"))
    os.close(fd)
    unload_models()
    env = {**os.environ, "FULL_TREE": "1", "NUM_CTX": "49152", "LLM_MODEL": base["model"], "PYTHONIOENCODING": "utf-8"}
    cmd = [sys.executable, os.path.join(HERE, "step8_decide.py"), "--keys", kf, "--out", OUT_NAME, "--redo",
           "--deadline", str(deadline), "--stop-file", stop_flag()]
    off = _out_size()
    log("старт: %d в очереди, бюджет %d мин, модель %s, папка %s" % (q["total"], budget, base["model"], q["folder"]))
    reason, note, killed = "", "", False
    try:
        with open(p("scheduled_pass.log"), "a", encoding="utf-8") as lf:
            proc = subprocess.Popen(cmd, cwd=HERE, env=env, stdout=lf, stderr=subprocess.STDOUT, creationflags=NOWIN | BELOW_NORMAL)
            while proc.poll() is None:
                time.sleep(5)
                n_ok = _count_ok_since(off)
                write_state(processed=done_before + n_ok, queue_left=max(0, q["total"] - n_ok))
                late = time.time() - deadline
                if (late > GRACE_SEC) or (os.path.exists(stop_flag()) and time.time() - os.path.getmtime(stop_flag()) > GRACE_SEC):
                    proc.terminate()  # последний файл завис: прерываем свой же процесс (запись по файлам целая)
                    note, killed = "последний файл не завершился за %d мин, процесс прерван" % (GRACE_SEC // 60), True
                    break
            rc = proc.wait(timeout=60) if proc.poll() is None else proc.returncode
    except Exception as e:
        rc, note = -1, "%s: %s" % (type(e).__name__, e)
    finally:
        try:
            os.remove(kf)
        except OSError:
            pass
    done = _count_ok_since(off)
    try:
        with open(p("scheduled_pass.log"), "rb") as lf:
            lf.seek(max(0, os.path.getsize(p("scheduled_pass.log")) - 4000))
            tail = lf.read().decode("utf-8", "replace")
    except OSError:
        tail = ""
    m = re.findall(r"остановка: (очередь пуста|\w+)", tail)
    if os.path.exists(stop_flag()):
        reason = "остановлено вручную"
    elif killed:
        reason = "время вышло"
    elif rc not in (0, None):
        reason, note = "ошибка", note or "step8_decide.py вернул код %s, подробности в scheduled_pass.log" % rc
    elif m and m[-1] == "errors":
        reason, note = "ошибка", "модель не отвечает (пять ошибок подряд): проверьте, что Ollama запущена"
    elif time.time() >= deadline or (m and m[-1] == "deadline"):
        reason = "время вышло"
    else:
        reason = "очередь пуста"
    unload_models()
    secs = int(time.time() - t_start)
    left = build_queue(dict(cfg, parts=["files"], mode="files"))["total"]
    if not final:
        return {"reason": reason, "note": note, "processed": done, "left": left, "seconds": secs, "queue_total": q["total"]}
    hist = (read_state().get("history") or [])[-29:] + [{"start": base["started"], "seconds": secs, "processed": done, "manual": bool(manual)}]
    res = dict(base, running=False, reason=reason, note=note, finished=now_iso(), seconds=secs, processed=done, queue_left=left,
               sec_per_file=round(secs / done, 1) if done else None, history=hist)
    write_state(**res)
    log("итог: %s, обработано %d, осталось %d, %d с" % (reason, done, left, secs))
    return res


def _run_storages(cfg, budget, manual, t_start, deadline=None, final=True, done_before=0):
    """Плановый разбор хранилищ (storage_ai.py) в этом же процессе: по порядку из storage_ids, в пределах бюджета времени; остановка – файл-флаг.
    final=False – часть сочетания (итог в состояние не пишется)."""
    import storage_ai as SA
    ids = storage_ids(cfg)
    q0 = build_queue(dict(cfg, parts=["storages"], mode="storages"))
    deadline = deadline or t_start + budget * 60
    base = {"running": True, "pid": os.getpid(), "started": now_iso(t_start), "finished": "", "manual": manual, "folder": q0["folder"],
            "budget_minutes": budget, "queue_total": q0["total"], "processed": 0, "queue_left": q0["total"], "reason": "", "note": "идёт разбор хранилищ",
            "model": SA.text_model(), "mode": "storages", "parts": parts_of(cfg), "links": None, "storages": q0.get("storages", {})}
    if not ids:
        res = dict(base, running=False, reason="очередь пуста", note="нет хранилищ с ролью «разбирать постоянно» или «эталон»", finished=now_iso(), seconds=0)
        if final:
            write_state(**res)
        return res
    if final:
        write_state(**base)
    log("старт хранилищ: %s, бюджет %d мин" % (", ".join(ids), budget))
    unload_models()
    r = SA.run(ids, deadline=deadline, stop_file=stop_flag(), manual=manual, log=log)
    unload_models()
    done = 0
    errs = []
    for sid, x in (r.get("results") or {}).items():
        done += sum(v for k, v in (x.get("stages") or {}).items() if k != "index" and isinstance(v, int) and v > 0)
        errs += x.get("errors") or []
    if not r.get("ok"):
        reason, note = "занято", r.get("note", "")
    elif os.path.exists(stop_flag()):
        reason, note = "остановлено вручную", ""
    elif errs:
        reason, note = "ошибка", "; ".join(errs)[:300]
    elif r.get("stop") == "время вышло":
        reason, note = "время вышло", ""
    else:
        reason, note = "очередь пуста", ""
    secs = int(time.time() - t_start)
    left = build_queue(dict(cfg, parts=["storages"], mode="storages"))
    if not final:
        return {"reason": reason, "note": note, "processed": done, "left": left["total"], "seconds": secs, "queue_total": q0["total"], "storages": left.get("storages", {})}
    hist = (read_state().get("history") or [])[-29:] + [{"start": base["started"], "seconds": secs, "processed": done, "manual": bool(manual), "mode": "storages"}]
    res = dict(base, running=False, reason=reason, note=note, finished=now_iso(), seconds=secs, processed=done, queue_left=left["total"],
               storages=left.get("storages", {}), history=hist)
    write_state(**res)
    log("итог хранилищ: %s, обработано %d, осталось %d, %d с" % (reason, done, left["total"], secs))
    return res


def _run_multi(cfg, budget, manual, t_start, parts):
    """Сочетание частей в одном запуске (2.6.0): «по связям» → «по файлам» → «хранилища». Время делится по split_budget; пока идёт запуск, остаток
    времени делится заново по тем же долям между оставшимися частями, поэтому неиспользованное достаётся следующим. Лимит времени, «Остановить»
    и «Пропустить сегодня» действуют на весь запуск."""
    t_end = t_start + budget * 60
    q = build_queue(cfg)
    pq = q.get("parts_queue") or {}
    work = {}
    spf = sec_per_file()[0]
    if "files" in parts:
        work["files"] = pq.get("files", 0) * spf
    if "storages" in parts:
        work["storages"] = storages_work(cfg)[0]
    split = split_budget(parts, budget, work)
    order = [x for x in PARTS if x in parts]
    base = {"running": True, "pid": os.getpid(), "started": now_iso(t_start), "finished": "", "manual": manual, "folder": q["folder"], "budget_minutes": budget,
            "queue_total": q["total"], "processed": 0, "queue_left": q["total"], "reason": "", "note": "идёт запуск: " + " + ".join(PART_TITLES[x] for x in order),
            "model": model_name(cfg), "mode": mode_of(parts), "parts": order, "split": split, "part_results": {}, "links": None, "storages": q.get("storages", {})}
    write_state(**base)
    log("старт сочетания %s: бюджет %d мин, доли %s" % ("+".join(order), budget, split))
    results, done, stop = {}, 0, ""
    gpu_first = True
    for i, part in enumerate(order):
        if os.path.exists(stop_flag()):
            stop = "остановлено вручную"
            break
        now = time.time()
        rem = t_end - now
        if rem < 60:
            stop = "время вышло"
            break
        remaining = order[i:]
        wsum = sum(max(split.get(x, 0), 0.01) for x in remaining)
        frac = max(split.get(part, 0), 0.01) / wsum
        if split.get(part, 0) == 0 and part != "links":
            results[part] = {"reason": "очередь пуста", "note": "делать нечего", "processed": 0}
            continue
        dl = t_end if part == remaining[-1] else now + rem * frac
        write_state(note="идёт: " + PART_TITLES[part], current_part=part, part_deadline=now_iso(dl))
        if part == "links":
            r = _run_links(cfg, now, max(1.0, (dl - now) / 60))
            results[part] = {"reason": "готово" if r.get("ok") else ("нечего разбирать" if r.get("need") else "ошибка"), "note": r.get("note") or "", "processed": r.get("files") or 0, "detail": r}
            write_state(links=r)
        elif part == "files":
            r = _run_files(cfg, budget, manual, t_start, deadline=dl, final=False, done_before=done)
            results[part] = r
            done += r.get("processed", 0)
        else:
            r = _run_storages(cfg, budget, manual, t_start, deadline=dl, final=False, done_before=done)
            results[part] = r
            done += r.get("processed", 0)
        write_state(processed=done, part_results={k: {x: v for x, v in y.items() if x != "detail"} for k, y in results.items()})
        if os.path.exists(stop_flag()):
            stop = "остановлено вручную"
            break
    q2 = build_queue(cfg)
    reasons = {k: v.get("reason") for k, v in results.items()}
    errs = [PART_TITLES[k] + ": " + (v.get("note") or "ошибка") for k, v in results.items() if v.get("reason") in ("ошибка", "занято")]
    if stop == "остановлено вручную":
        reason = stop
    elif errs:
        reason = "ошибка"
    elif stop == "время вышло" or any(v == "время вышло" for v in reasons.values()) or time.time() >= t_end:
        reason = "время вышло"
    else:
        reason = "очередь пуста" if any(k != "links" for k in results) else "готово"
    note = "; ".join(errs)[:300] or " · ".join("%s: %s" % (PART_TITLES[k], (v.get("reason") or "")) for k, v in results.items())[:300]
    secs = int(time.time() - t_start)
    hist = (read_state().get("history") or [])[-29:] + [{"start": base["started"], "seconds": secs, "processed": done, "manual": bool(manual), "mode": mode_of(parts)}]
    res = dict(base, running=False, reason=reason, note=note, finished=now_iso(), seconds=secs, processed=done, queue_left=q2["total"],
               storages=q2.get("storages", {}), part_results={k: {x: v for x, v in y.items() if x != "detail"} for k, y in results.items()}, history=hist, pid=0)
    res["current_part"] = ""
    write_state(**res)
    log("итог сочетания: %s, обработано %d, осталось %d, %d с (%s)" % (reason, done, q2["total"], secs, note))
    return res


def start_background(minutes=None, folder=None):
    """Запуск «сейчас» из программы: отдельный процесс без окна (pythonw). Возвращает {ok, …}; в песочнице ничего не запускает."""
    cfg = load_schedule()
    minutes = cfg["budget_minutes"] if minutes is None else minutes
    if not LIMITS["budget_minutes"][0] <= minutes <= LIMITS["budget_minutes"][1]:
        raise ValueError("минут работы: допустимо от %d до %d" % LIMITS["budget_minutes"])
    if folder:
        folder = normalize_folder(folder)
    pid = running_pid()
    if pid:
        return {"ok": False, "error": "плановая обработка уже идёт"}
    if os.environ.get("ARH_NO_WORKER") == "1":
        return {"ok": True, "simulated": True, "note": "песочница: модель не запускается", "minutes": minutes}
    why = busy_reason() if parts_of(cfg) != ["links"] else ""
    if why:
        return {"ok": False, "error": "сейчас нельзя: " + why}
    args = launch_args("run", "--manual", "--minutes", str(minutes), *(["--folder", folder] if folder else []))
    subprocess.Popen(args, cwd=HERE, creationflags=NOWIN | DETACHED | BELOW_NORMAL, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, close_fds=True)
    write_state(running=True, reason="", note="запускается", started=now_iso(), finished="", manual=True, budget_minutes=minutes)
    return {"ok": True, "minutes": minutes}


# ---------- отчёт «сухого» режима ----------
def dry_report(cfg, budget, out=None):
    out = out or sys.stdout
    q = build_queue(cfg)
    e = estimate(q, budget, cfg)
    why = busy_reason()
    w = lambda s="": print(s, file=out)
    w("Плановая обработка: сухой режим, ничего не запускается")
    w("Папка: %s  |  порядок: %s  |  модель: %s  |  части: %s" % (q["folder"], cfg["priority"], model_name(cfg), ", ".join(PART_TITLES[x] for x in parts_of(cfg))))
    w("Редакция правил: %s  |  повтор по давности: %s  |  повтор по новым правилам: %s" % (
        q["rules_ver"] or "—", ("%d дн." % cfg["redo_after_days"]) if cfg["redo_after_days"] else "выкл", "да" if cfg["redo_on_new_rules"] else "нет"))
    w("В очереди: %d файлов (ещё не разобрано %d, с замечаниями %d, к повтору %d); решено человеком и пропущено: %d" % (
        q["total"], q["new"], q["flagged"], q["old"], q["human_skipped"]))
    w("Скорость: %s с/файл (%s)" % (e["sec_per_file"], e["speed_source"]))
    w("За %d мин успеет около %d файлов; на всю очередь нужно около %d мин%s" % (
        budget, e["fits"], e["minutes_needed"], (", то есть %d запусков" % e["runs_needed"]) if e["runs_needed"] else ""))
    if e.get("parts"):
        w("Части запуска и деление времени: " + "; ".join("%s – %s мин%s" % (x["title"], x["minutes"], (", успеет около %d из %d" % (x["fits"], x["queue"])) if x["queue"] is not None else "") for x in e["parts"]))
    w("Сейчас: " + ("занято – " + why if why else "свободно"))
    for it in q["items"][:10]:
        w("  · %s  [%s]  %s" % (it["name"], it["main"], "; ".join(it["reasons"])[:100]))
    if cfg["every_days"] and cfg["enabled"]:
        w("Задача Windows: " + schtasks_text(cfg))
    return {"reason": "сухой режим", "queue_total": q["total"], "fits": e["fits"]}


# ---------- планировщик Windows (schtasks) ----------
def python_gui():
    exe = sys.executable
    w = os.path.join(os.path.dirname(exe), "pythonw.exe")
    return w if os.path.exists(w) else exe


def launch_args(*extra):
    """Как запустить этот скрипт без окна: pythonw.exe -X utf8 scheduled_pass.py …; в собранной программе – Arhivarius.exe scheduled_pass.py …
    (launcher.py выполняет скрипт из комплекта, как для меню проводника)."""
    if getattr(sys, "frozen", False):
        return [sys.executable, "scheduled_pass.py", *extra]
    return [python_gui(), "-X", "utf8", os.path.join(HERE, "scheduled_pass.py"), *extra]


def task_command():
    """Что запускает задача: «pythonw.exe» -X utf8 «scheduled_pass.py» run."""
    return subprocess.list2cmdline(launch_args("run"))


def schtasks_create_args(cfg):
    """Аргументы schtasks /Create: ежедневно или раз в N дней в start_time, только когда пользователь вошёл (без /RU и пароля),
    обычные права (/RL LIMITED), без администратора. Без расписания (every_days = 0) задача не создаётся."""
    if not cfg.get("every_days"):
        raise ValueError("расписание «только вручную» – задача Windows не нужна")
    tr = task_command()
    if len(tr) > 261:
        raise ValueError("путь к программе слишком длинный для планировщика Windows (%d знаков из 261): перенесите программу в более короткую папку" % len(tr))
    return ["schtasks", "/Create", "/TN", TASK_NAME, "/TR", tr, "/SC", "DAILY", "/MO", str(int(cfg["every_days"])),
            "/ST", cfg["start_time"], "/RL", "LIMITED", "/F"]


def schtasks_text(cfg):
    try:
        return subprocess.list2cmdline(schtasks_create_args(cfg))
    except ValueError as e:
        return "(" + str(e) + ")"


def _decode(b):
    for enc in ("utf-8", "oem", "cp866"):
        try:
            return b.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return b.decode("utf-8", "replace")


def _schtasks(args, runner=None):
    r = (runner or subprocess.run)(args, capture_output=True, timeout=60, creationflags=NOWIN)
    return r.returncode, _decode(r.stdout or b"") + _decode(r.stderr or b"")


def register(cfg=None, dry_run=False, runner=None):
    """Создать/обновить задачу Windows. dry_run – только собрать и показать команду."""
    cfg = cfg or load_schedule()
    args = schtasks_create_args(cfg)
    if dry_run:
        return {"ok": True, "dry_run": True, "command": subprocess.list2cmdline(args)}
    code, text = _schtasks(args, runner)
    return {"ok": code == 0, "command": subprocess.list2cmdline(args), "note": text.strip()[:300]}


def unregister(dry_run=False, runner=None):
    args = ["schtasks", "/Delete", "/TN", TASK_NAME, "/F"]
    if dry_run:
        return {"ok": True, "dry_run": True, "command": subprocess.list2cmdline(args)}
    code, text = _schtasks(args, runner)
    gone = code == 0 or "не удается найти" in text.lower() or "cannot find" in text.lower() or "does not exist" in text.lower()
    return {"ok": gone, "command": subprocess.list2cmdline(args), "note": text.strip()[:300]}


def task_info(runner=None):
    code, text = _schtasks(["schtasks", "/Query", "/TN", TASK_NAME, "/FO", "LIST"], runner)
    return {"registered": code == 0, "raw": text.strip()[:600] if code == 0 else ""}


# ---------- командная строка ----------
def main(argv=None):
    a = list(sys.argv[1:] if argv is None else argv)
    cmd = a.pop(0) if a and not a[0].startswith("-") else "run"
    dry = "--dry-run" in a
    arg = lambda n: a[a.index(n) + 1] if n in a and a.index(n) + 1 < len(a) else None
    if cmd == "run":
        mins = arg("--minutes")
        res = run(int(mins) if mins else None, manual="--manual" in a, folder=arg("--folder"), dry_run=dry)
        print(json.dumps({k: v for k, v in res.items() if k != "history"}, ensure_ascii=False))
    elif cmd in ("register", "unregister"):
        cfg = load_schedule()
        res = register(cfg, dry_run=dry) if cmd == "register" else unregister(dry_run=dry)
        print(json.dumps(res, ensure_ascii=False))
    elif cmd == "status":
        print(json.dumps(snapshot(), ensure_ascii=False, indent=1))
    else:
        sys.exit("команды: run, register, unregister, status (флаги --dry-run, --manual, --minutes N, --folder ПАПКА)")


if __name__ == "__main__":
    main()
