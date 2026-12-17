"""Ручные группы фото (Архивариус 2.4, часть А): DATA/photo_manual_groups.json.

Автоматические группы по времени (photo_clusters.cluster) пересчитываются при каждой смене разрыва и при новых фото,
поэтому их номера нестабильны. Всё, что человек поправил руками, хранится отдельно и от пересчёта не зависит:

  {"version": 1,
   "assign": {"<ключ файла>": "<id ручной группы>"},      – файл → группа (перенос в другую группу, «Новая группа», объединение)
   "groups": {"m_ab12cd": {"place": "папка/место", "code": "СЛЕТ16", "title": "Название", "date": "2016-07-15",
                           "created": "…", "merged": true}}}

Правило: любая правка автоматической группы (объединение, перенос файлов, место, код) сначала «закрепляет» её –
все её файлы получают id ручной группы, – и только потом правится. «Вернуть автоматически» снимает привязку.
Файлы на диске эти операции не трогают: меняется только этот json.
Операции работают с ключами файлов, которые присылает окно (участники группы на момент правки), а не с номерами групп.
"""
import datetime, json, os, re, threading, uuid

from common import DATA

PATH = os.path.join(DATA, "photo_manual_groups.json")
_lock = threading.RLock()
CODE_RE = re.compile(r"^[A-Za-zА-Яа-яЁё0-9][A-Za-zА-Яа-яЁё0-9\-]{1,23}$")  # латиница или кириллица, цифры, дефис; без пробелов
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
META_KEYS = ("place", "code", "title", "date", "project")


def empty():
    return {"version": 1, "assign": {}, "groups": {}}


def load(path=None):
    p = path or PATH
    try:
        d = json.load(open(p, encoding="utf-8"))
    except (OSError, ValueError):
        return empty()
    if not isinstance(d, dict):
        return empty()
    d.setdefault("version", 1)
    d["assign"] = {k: v for k, v in (d.get("assign") or {}).items() if isinstance(k, str) and isinstance(v, str)}
    d["groups"] = {k: v for k, v in (d.get("groups") or {}).items() if isinstance(v, dict)}
    return d


def save(d, path=None):
    p = path or PATH
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)  # запись целиком: оборванная запись не портит прежний файл


def new_id():
    return "m_" + uuid.uuid4().hex[:6]


def clean_meta(m):
    """Проверить и очистить поля группы; неверные значения – ValueError с понятным текстом."""
    out = {}
    for k in META_KEYS:
        if k not in (m or {}):
            continue
        v = str(m[k] if m[k] is not None else "").strip()
        if k == "code" and v:
            if not CODE_RE.match(v):
                raise ValueError("код мероприятия: латиница или кириллица, цифры и дефис, без пробелов (например СЛЕТ16)")
        elif k == "date" and v:
            try:
                datetime.date.fromisoformat(v)
            except ValueError:
                raise ValueError("дата начала – в виде ГГГГ-ММ-ДД")
            if not DATE_RE.match(v):
                raise ValueError("дата начала – в виде ГГГГ-ММ-ДД")
        elif k == "place" and v:
            v = v.replace("\\", "/").strip("/")
            if ".." in v.split("/") or re.search(r'[:*?"<>|\x00-\x1f]', v):
                raise ValueError("в названии места нельзя «..» и символы : * ? \" < > |")
            if len(v) > 240:
                raise ValueError("слишком длинный путь места")
        elif k == "title" and v:
            v = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "-", v)[:120]
        elif k == "project" and v and not re.fullmatch(r"[a-z0-9_-]{1,30}", v):
            raise ValueError("код проекта: латиница, цифры, «-» и «_»")
        out[k] = v
    return out


def _members(d, mid):
    return [k for k, v in d["assign"].items() if v == mid]


def _ensure(d, keys, gid):
    """id ручной группы для участников: gid, если он ручной и существует, иначе новая группа из keys."""
    if gid and gid in d["groups"]:
        return gid
    mid = new_id()
    d["groups"][mid] = {"created": datetime.datetime.now().isoformat(timespec="seconds")}
    for k in keys:
        d["assign"][k] = mid
    return mid


def _gc(d):
    """Убрать группы без участников."""
    used = set(d["assign"].values())
    for g in [g for g in d["groups"] if g not in used]:
        del d["groups"][g]


def apply_op(op, path=None):
    """Выполнить одну правку. op:
      {"op": "move", "keys": [...], "to": "new" | id группы, "to_keys": [участники целевой группы сейчас]}
      {"op": "merge", "from": {"id","keys"}, "to": {"id","keys"}}   – группа «from» целиком присоединяется к «to»
      {"op": "meta", "id": ..., "keys": [...], <place|code|title|date>}   – закрепить группу и записать поля
      {"op": "release", "keys": [...]}   – вернуть файлы в автоматические группы
    Возвращает {"ok": True, "id": <id итоговой группы>, "state": …}."""
    kind = (op or {}).get("op")
    with _lock:
        d = load(path)
        gid = None
        if kind == "move":
            keys = [k for k in op.get("keys") or [] if isinstance(k, str)]
            if not keys:
                raise ValueError("не выбрано ни одного файла")
            to = op.get("to")
            if to == "new" or not to:
                gid = new_id()
                d["groups"][gid] = {"created": datetime.datetime.now().isoformat(timespec="seconds")}
            else:
                gid = _ensure(d, [k for k in op.get("to_keys") or [] if isinstance(k, str)], to)
            for k in keys:
                d["assign"][k] = gid
        elif kind == "merge":
            a, b = op.get("from") or {}, op.get("to") or {}
            ak = [k for k in a.get("keys") or [] if isinstance(k, str)]
            bk = [k for k in b.get("keys") or [] if isinstance(k, str)]
            if not ak or not bk:
                raise ValueError("нечего объединять")
            if a.get("id") and a.get("id") == b.get("id"):
                raise ValueError("это одна и та же группа")
            ameta = dict(d["groups"].get(a.get("id")) or {})
            gid = _ensure(d, bk, b.get("id"))
            for k in ak + bk:
                d["assign"][k] = gid
            if ameta and a.get("id") != gid:
                for k in META_KEYS:  # у принявшей группы нет значения – берём у присоединяемой
                    if not d["groups"][gid].get(k) and ameta.get(k):
                        d["groups"][gid][k] = ameta[k]
            d["groups"][gid]["merged"] = True
        elif kind == "meta":
            keys = [k for k in op.get("keys") or [] if isinstance(k, str)]
            meta = clean_meta(op)
            gid = _ensure(d, keys, op.get("id"))
            d["groups"][gid].update(meta)
        elif kind == "release":
            for k in op.get("keys") or []:
                d["assign"].pop(k, None)
        else:
            raise ValueError("неизвестная правка: %r" % (kind,))
        _gc(d)
        save(d, path)
        return {"ok": True, "id": gid, "state": d}
