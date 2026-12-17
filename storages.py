"""Хранилища (с 2.4.0): несколько источников файлов, а не только диски отдела на Google Диске.

Список хранится в DATA/app_settings.json, ключ "storages": [{"id", "name", "path", "role", "enabled", "in_structure"}].
Диски отдела (Google Диск) показываются в списке сами и здесь не хранятся: ими управляет прежний конвейер.

Роли (с 2.5.0 роль определяет, что программа делает с файлами хранилища; разбор – модуль storage_ai.py):
  «основной архив»        – место, куда обычно раскладывают: индекс и структура (как «только учитывать»);
  «разбирать постоянно»   – полный локальный разбор: текст, эмбеддинги, соседи, решение модели (Ollama), проверки; предложения
                            переносов внутри хранилища; переносит только человек, по нажатию, с журналом и откатом;
  «эталон»                – образец устройства папок: текст и эмбеддинги нужны, чтобы по ним искались «похожие» для других
                            хранилищ; сам эталон не разбирается и не переносится;
  «только учитывать»      – только индекс и «Структура»: имена, размеры, даты, содержимое файлов не читается.
Базовое сканирование (имена, размеры, даты) выполняется для всех ролей; дерево папок видно на странице «Структура» и – если включено
«учитывать в структуре» – попадает в ту «Структуру», которую видит ИИ, отдельным блоком «только для сведения»: переносить из дисков
отдела в хранилища модель не может, а между хранилищем и архивом человек переносит отдельным явным действием.
Дополнительное поле photo – «хранилище фото»: картинки идут через локальную модель зрения, группируются по времени съёмки, папки
предлагаются в виде ГГГГ-ММ-ДД_КОД_Название (photo_store.py, storage_photos.py).

Проверки пути: папка существует и локальная (не сетевой \\\\сервер), не корень диска, не системная (Windows, Program Files, ProgramData,
профиль пользователя целиком, AppData), не пересекается с дисками отдела (папкой «Общие диски»), рабочими данными и самой программой,
с другим хранилищем (ни внутри, ни снаружи).
"""
import hashlib, json, os, re, sys, time

import common
from common import DATA, MOUNT

SETTINGS_KEY = "storages"
ROLES = ("основной архив", "разбирать постоянно", "эталон", "только учитывать")
MAX_FILES = int(os.environ.get("ARH_STORAGE_MAX_FILES", 300000))
SCAN_DIR = os.path.join(DATA, "storages")
HERE = os.path.dirname(os.path.abspath(__file__))
SKIP_DIRS = {"system volume information", "$recycle.bin", "node_modules", "__pycache__", ".git", ".svn"}


def _settings_path():
    return os.path.join(DATA, "app_settings.json")


def _read_settings():
    try:
        return json.load(open(_settings_path(), encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}


def _write_settings(st):
    tmp = _settings_path() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=1)
    os.replace(tmp, _settings_path())


def _norm(path):
    return os.path.normcase(os.path.abspath(os.path.realpath(path))).rstrip("\\/")


def _inside(path, base):
    path, base = _norm(path), _norm(base)
    return path == base or path.startswith(base + os.sep)


def _system_dirs():
    """Папки, которые нельзя подключать (сама папка и всё внутри) – Windows и общие системные."""
    out = []
    env = os.environ
    for k in ("SystemRoot", "windir", "ProgramFiles", "ProgramFiles(x86)", "ProgramW6432", "ProgramData"):
        if env.get(k):
            out.append(env[k])
    if os.name != "nt":
        out += ["/bin", "/boot", "/dev", "/etc", "/lib", "/lib64", "/proc", "/root", "/run", "/sbin", "/sys", "/usr", "/var"]
    return out


def _exact_blocked():
    """Папки, которые нельзя подключать целиком (но их подпапки можно): профиль пользователя, AppData и её Local/Roaming."""
    out = []
    home = os.path.expanduser("~")
    out.append(home)
    out += [os.path.join(home, "AppData"), os.path.join(home, "AppData", "Local"), os.path.join(home, "AppData", "Roaming"),
            os.path.join(home, "AppData", "LocalLow")]
    if env_up := os.environ.get("USERPROFILE"):
        out.append(env_up)
    for k in ("APPDATA", "LOCALAPPDATA"):
        if os.environ.get(k):
            out.append(os.environ[k])
    if os.name != "nt":
        out += ["/", "/home", "/opt", "/mnt", "/media", "/tmp"]
    else:
        out.append(os.path.dirname(home))  # C:\Users
    return out


def blocked_reason(path):
    """Пустая строка, если путь можно подключать, иначе – понятная причина."""
    ap = os.path.abspath(path)
    if ap.startswith("\\\\") or ap.startswith("//"):
        return "нужна локальная папка, а не сетевой адрес"
    drive, tail = os.path.splitdrive(ap)
    if not tail.strip("\\/"):
        return "нельзя подключить диск целиком: выберите папку на нём"
    for sd in _system_dirs():
        if sd and _inside(ap, sd):
            return "это системная папка (%s)" % sd
    for ex in _exact_blocked():
        if ex and _norm(ap) == _norm(ex):
            return "эту папку целиком подключать нельзя (профиль пользователя или служебная): выберите папку внутри неё"
    if re.search(r"(^|[\\/])\$recycle\.bin([\\/]|$)|system volume information", ap, re.I):
        return "это служебная папка Windows"
    return ""


def builtin():
    """Диски отдела на Google Диске – показываются в списке, но не редактируются и не сканируются здесь."""
    out = []
    main = (_read_settings().get("main_root") or "Основной архив")
    for name in common.ROOTS.values():
        out.append({"id": "drive:" + name, "name": name, "path": os.path.join(MOUNT, name), "role": "основной архив" if name == main else "диск отдела",
                    "enabled": True, "in_structure": True, "builtin": True})
    return out


PROJECTS_DEFAULT = [
    {"id": "mo", "name": "Основной архив"}, {"id": "theosis", "name": "Теосис"}, {"id": "blagorez", "name": "Проект"},
    {"id": "agapa", "name": "Агапа"}, {"id": "parish1", "name": "Приход 1"}, {"id": "parish2", "name": "Приход 2"},
    {"id": "family", "name": "Семья"}, {"id": "personal", "name": "Личное"}, {"id": "invest", "name": "Инвестиции"},
]


def projects():
    """Список проектов (редактируется в настройках). Хранилище может не относиться ни к одному проекту (пустое поле).
    photo_dir – папка фото проекта (например Google Photos для основного архива); пусто – фото проекта не раскладываются."""
    raw = _read_settings().get("projects")
    if not isinstance(raw, list):
        return [dict(p) for p in PROJECTS_DEFAULT]
    out = []
    for p in raw:
        if isinstance(p, dict) and str(p.get("id") or "").strip() and str(p.get("name") or "").strip():
            out.append({"id": str(p["id"]).strip(), "name": str(p["name"]).strip(), "photo_dir": str(p.get("photo_dir") or "").strip()})
    return out


def validate_projects(lst):
    """Проверка списка проектов: уникальные короткие id, непустые названия до 60 знаков, папка фото – полный путь или пусто."""
    if not isinstance(lst, list):
        raise ValueError("проекты: список")
    seen_id, seen_name, out = set(), set(), []
    for p in lst:
        pid = str((p or {}).get("id") or "").strip()
        name = str((p or {}).get("name") or "").strip()
        pdir = str((p or {}).get("photo_dir") or "").strip().strip('"')
        if not pid or not re.fullmatch(r"[a-z0-9_-]{1,30}", pid):
            raise ValueError("код проекта: латиница, цифры, «-» и «_», до 30 знаков (например mo)")
        if not name or len(name) > 60:
            raise ValueError("название проекта: от 1 до 60 знаков")
        if pid in seen_id:
            raise ValueError("код проекта «%s» повторяется" % pid)
        if name.casefold() in seen_name:
            raise ValueError("проект «%s» уже есть" % name)
        if pdir:
            if not os.path.isabs(pdir) or re.search(r'[*?"<>|\x00-\x1f]', pdir) or ".." in re.split(r"[\\/]+", pdir):
                raise ValueError("папка фото проекта «%s»: нужен полный путь без «..» (например E:\\Pictures from Google Photos)" % name)
            pdir = os.path.normpath(pdir)
        seen_id.add(pid)
        seen_name.add(name.casefold())
        out.append({"id": pid, "name": name, "photo_dir": pdir})
    if not out:
        raise ValueError("нужен хотя бы один проект")
    return out


def photo_dir_for(pid):
    """Папка фото для проекта: своя (photo_dir); для основного архива без своей – «Хранилище фото» из настроек (Google Photos).
    Пусто – проект не раскладывает фото."""
    for p in projects():
        if p["id"] == pid:
            if p.get("photo_dir"):
                return p["photo_dir"]
            if pid == "mo":
                return (_read_settings().get("photo_store") or "").strip().strip('"')
    return ""


BELONGS_ALIASES = {"молодёжный отдел": "mo", "theosis": "theosis", "благорез": "blagorez", "agapa": "agapa", "агапа": "agapa",
                   "милосердная": "parish1", "кравцовка": "parish2", "семья": "family"}  # названия, которыми пишет модель (step8_decide.PROJECTS)


def project_by_name(name):
    """Проект по названию из разбора модели («Основной архив» → mo, «Милосердная» → parish1); неизвестное – пусто."""
    n = (name or "").strip().casefold()
    if not n or n == "неясно":
        return ""
    ids = {p["id"] for p in projects()}
    for p in projects():
        if p["name"].casefold() == n:
            return p["id"]
    alias = BELONGS_ALIASES.get(n, "")
    return alias if alias in ids else ""


def save_projects(lst):
    """Сохраняет проекты; хранилища, ссылавшиеся на удалённый проект, остаются без проекта."""
    lst = validate_projects(lst)
    ids = {p["id"] for p in lst}
    st = _read_settings()
    st["projects"] = lst
    stores = st.get(SETTINGS_KEY)
    if isinstance(stores, list):
        for s in stores:
            if isinstance(s, dict) and s.get("project") not in ids:
                s["project"] = ""
    _write_settings(st)
    return lst


def load():
    raw = _read_settings().get(SETTINGS_KEY)
    out = []
    pids = {p["id"] for p in projects()}
    for s in raw if isinstance(raw, list) else []:
        if isinstance(s, dict) and s.get("path"):
            out.append({"id": str(s.get("id") or _make_id(s["path"])), "name": str(s.get("name") or os.path.basename(s["path"].rstrip("\\/")) or s["path"]),
                        "path": s["path"], "role": s.get("role") if s.get("role") in ROLES else ROLES[3],
                        "enabled": bool(s.get("enabled", True)), "in_structure": bool(s.get("in_structure", True)),
                        "photo": bool(s.get("photo")), "project": s.get("project") if s.get("project") in pids else ""})
    return out


def is_photo(st):
    """Хранилище фото: отмечено явно или совпадает с путём «Хранилище фото» из настроек раздела «Фото» (photo_store)."""
    if st.get("photo"):
        return True
    try:
        ps = (_read_settings().get("photo_store") or "").strip().strip('"')
        return bool(ps) and _norm(ps) == _norm(st["path"])
    except OSError:
        return False


def _make_id(path):
    return "st" + hashlib.sha1(_norm(path).encode("utf-8")).hexdigest()[:8]


def validate(item, others=(), exclude_id=None, check_exists=True):
    """Проверяет одно хранилище и возвращает нормализованную запись; ошибка – ValueError с понятным текстом.
    others – уже подключённые (для проверки пересечений)."""
    path = str(item.get("path") or "").strip().strip('"')
    if not path:
        raise ValueError("укажите папку")
    if not os.path.isabs(path):
        raise ValueError("нужен полный путь к папке (например E:\\Pictures from Google Photos)")
    if re.search(r'[<>"|?*\x00-\x1f]', path):
        raise ValueError("в пути недопустимые знаки")
    ap = os.path.abspath(path)
    why = blocked_reason(ap)
    if why:
        raise ValueError(why)
    if check_exists and not os.path.isdir(ap):
        raise ValueError("папка не найдена: " + ap)
    if _inside(ap, MOUNT) or _inside(MOUNT, ap):
        raise ValueError("эта папка пересекается с дисками отдела на Google Диске – они уже подключены")
    for label, base in (("рабочими данными программы", DATA), ("самой программой", HERE)):
        if _inside(ap, base) or _inside(base, ap):
            raise ValueError("эта папка пересекается с %s" % label)
    role = item.get("role") or ROLES[3]
    if role not in ROLES:
        raise ValueError("роль: одна из «%s»" % "», «".join(ROLES))
    name = str(item.get("name") or "").strip() or os.path.basename(ap.rstrip("\\/")) or ap
    if len(name) > 60:
        raise ValueError("название длиннее 60 знаков")
    sid = exclude_id or _make_id(ap)
    for o in others:
        if exclude_id and o["id"] == exclude_id:
            continue
        if _inside(ap, o["path"]) or _inside(o["path"], ap):
            raise ValueError("пересекается с хранилищем «%s» (%s): одна папка не может входить в другую" % (o["name"], o["path"]))
        if o["name"].casefold() == name.casefold():
            raise ValueError("хранилище с названием «%s» уже есть" % name)
    for b in builtin():
        if b["name"].casefold() == name.casefold():
            raise ValueError("название «%s» занято диском отдела" % name)
    project = str(item.get("project") or "").strip()
    if project and project not in {p["id"] for p in projects()}:
        raise ValueError("проект «%s» не найден в списке проектов" % project)
    return {"id": sid, "name": name, "path": ap, "role": role, "enabled": bool(item.get("enabled", True)),
            "in_structure": bool(item.get("in_structure", True)), "photo": bool(item.get("photo")), "project": project}


def save_all(lst):
    st = _read_settings()
    st[SETTINGS_KEY] = lst
    _write_settings(st)
    return lst


def add(item):
    cur = load()
    new = validate(item, cur)
    cur.append(new)
    save_all(cur)
    return new


def update(sid, changes):
    cur = load()
    for i, s in enumerate(cur):
        if s["id"] == sid:
            merged = dict(s, **{k: v for k, v in (changes or {}).items() if k in ("name", "path", "role", "enabled", "in_structure", "photo", "project")})
            cur[i] = validate(merged, cur, exclude_id=sid, check_exists=merged["path"] != s["path"] or bool(merged.get("enabled")))
            save_all(cur)
            return cur[i]
    raise ValueError("нет такого хранилища")


def remove(sid):
    """Убрать из списка. Файлы в папке не трогаются, снимок и данные разбора (тексты, эмбеддинги, предложения) удаляются."""
    cur = load()
    if not any(s["id"] == sid for s in cur):
        raise ValueError("нет такого хранилища")
    save_all([s for s in cur if s["id"] != sid])
    for ext in (".json", ".files.jsonl"):
        try:
            os.remove(os.path.join(SCAN_DIR, sid + ext))
        except OSError:
            pass
    import shutil
    shutil.rmtree(os.path.join(SCAN_DIR, sid), ignore_errors=True)  # данные разбора (storage_ai.py)
    return {"ok": True}


# ---------- сканирование ----------
def _scan_path(sid):
    return os.path.join(SCAN_DIR, sid + ".json")


def scan_info(sid):
    try:
        return json.load(open(_scan_path(sid), encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def scan(st, max_files=None, deadline=None):
    """Обойти папку хранилища: имена, размеры, даты. Содержимое файлов не читается. Пишет DATA/storages/<id>.json (дерево папок
    с числом файлов) и <id>.files.jsonl (список файлов). Возвращает сводку."""
    max_files = max_files or MAX_FILES
    base = st["path"]
    os.makedirs(SCAN_DIR, exist_ok=True)
    t0 = time.time()
    info = {"id": st["id"], "path": base, "scanned": time.strftime("%Y-%m-%dT%H:%M:%S"), "files": 0, "bytes": 0, "folders": {}, "truncated": False, "error": ""}
    if not os.path.isdir(base):
        info["error"] = "папка недоступна (диск отключён или переименована)"
        _save_scan(st["id"], info)
        return info
    total, direct = {}, {}
    tmp = os.path.join(SCAN_DIR, st["id"] + ".files.jsonl.tmp")
    with open(tmp, "w", encoding="utf-8") as ff:
        for root, dirs, files in os.walk(base, followlinks=False):
            dirs[:] = sorted(d for d in dirs if d.lower() not in SKIP_DIRS and not d.startswith("$")
                             and not os.path.islink(os.path.join(root, d)))
            rel = os.path.relpath(root, base).replace(os.sep, "/")
            rel = "" if rel == "." else rel
            for f in files:
                try:
                    stt = os.stat(os.path.join(root, f))
                except OSError:
                    continue
                ff.write(json.dumps({"folder": rel, "name": f, "size": stt.st_size, "mtime": int(stt.st_mtime)}, ensure_ascii=False) + "\n")
                info["files"] += 1
                info["bytes"] += stt.st_size
                direct[rel] = direct.get(rel, 0) + 1
                parts = rel.split("/") if rel else []
                for L in range(len(parts) + 1):
                    k = "/".join(parts[:L])
                    total[k] = total.get(k, 0) + 1
                if info["files"] >= max_files or (deadline and time.time() >= deadline):
                    info["truncated"] = True
                    break
            if info["truncated"]:
                break
            if rel not in total:
                total[rel] = 0
    os.replace(tmp, os.path.join(SCAN_DIR, st["id"] + ".files.jsonl"))
    info["folders"] = {k: [total.get(k, 0), direct.get(k, 0)] for k in sorted(total) if k}
    info["seconds"] = round(time.time() - t0, 1)
    _save_scan(st["id"], info)
    return info


def _save_scan(sid, info):
    os.makedirs(SCAN_DIR, exist_ok=True)
    tmp = _scan_path(sid) + ".tmp"
    json.dump(info, open(tmp, "w", encoding="utf-8"), ensure_ascii=False)
    os.replace(tmp, _scan_path(sid))


def ensure_scans(max_age_sec=3600, force=False, deadline=None):
    """Просканировать включённые хранилища, у которых нет снимка или он старше max_age_sec. Возвращает {id: сводка}."""
    res = {}
    for st in load():
        if not st["enabled"]:
            continue
        old = scan_info(st["id"])
        fresh = old and not old.get("error") and (time.time() - _ts(old.get("scanned"))) < max_age_sec and old.get("path") == st["path"]
        if force or not fresh:
            res[st["id"]] = scan(st, deadline=deadline)
    return res


def _ts(s):
    try:
        return time.mktime(time.strptime(str(s)[:19], "%Y-%m-%dT%H:%M:%S"))
    except (ValueError, OverflowError):
        return 0


def overview():
    """Для страницы «Настройки»: диски отдела + подключённые хранилища со сводкой последнего сканирования."""
    out = []
    for b in builtin():
        out.append(dict(b, files=None, folders=None, scanned="", error="", exists=os.path.isdir(b["path"])))
    for s in load():
        i = scan_info(s["id"])
        out.append(dict(s, builtin=False, files=i.get("files"), folders=len(i.get("folders") or {}), scanned=i.get("scanned", ""),
                        truncated=i.get("truncated", False), error=i.get("error", ""), bytes=i.get("bytes"), exists=os.path.isdir(s["path"])))
    return out


# ---------- для структуры, которую видит ИИ ----------
def model_block(max_depth=3, max_lines=150):
    """Текст для модели: папки подключённых хранилищ (включённых и с отметкой «учитывать в структуре»). Пусто, если таких нет.
    Только для сведения: переносить в них модель не может (см. full_tree в step8_decide.py)."""
    lines = []
    for st in load():
        if not (st["enabled"] and st["in_structure"]):
            continue
        info = scan_info(st["id"])
        if not info or info.get("error"):
            continue
        lines.append("%s  [%s; %d файлов]" % (st["name"], st["role"], info.get("files", 0)))
        for path in sorted(info.get("folders") or {}):
            if path.count("/") + 1 > max_depth:
                continue
            lines.append("  " * (path.count("/") + 1) + path.rsplit("/", 1)[-1])
            if len(lines) >= max_lines:
                lines.append("  …")
                return "\n".join(lines)
    return "\n".join(lines)
