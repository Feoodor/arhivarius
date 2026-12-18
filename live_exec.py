"""Перенос сразу при одобрении в таблице (по просьбе владелец 09.12.2026).

Каждое решение из таблицы сразу выполняется на Диске (Drive для компьютера, os.rename – ID файла сохраняется):
  move       – создать папку при необходимости, перенести и/или переименовать;
  quarantine – в <диск>/_Карантин_Архивариус/<дата>/;
  undo/leave – вернуть файл туда, где он был до разбора (по индексу).
Журнал: DATA/live_actions.jsonl (from, to, размер). Удаления нет. Перенос из step10 (actions.jsonl) тоже учитывается
при поиске, где файл сейчас.
"""
import datetime, errno, json, os, re, shutil, threading
from common import DATA, MOUNT, remap_folder, on_mount

LIVE = os.path.join(DATA, "live_actions.jsonl")
QUAR = "_Карантин_Архивариус"
_lock = threading.Lock()


def _rows(p):
    return [json.loads(l) for l in open(p, encoding="utf-8")] if os.path.exists(p) else []


def where(r):
    """Где файл сейчас: последний «to» из журналов, иначе исходный путь из индекса."""
    cur = r["local"]
    for j in _rows(os.path.join(DATA, "actions.jsonl")) + _rows(LIVE):
        if j.get("key") == r["key"] and j.get("op") in ("move", "quarantine", "back") and j.get("to"):
            cur = j["to"]
    return on_mount(cur)


def where_map():
    """То же, что where(), сразу для всех файлов: ключ → последний «to» (журналы читаются один раз)."""
    last = {}
    for j in _rows(os.path.join(DATA, "actions.jsonl")) + _rows(LIVE):
        if j.get("op") in ("move", "quarantine", "back") and j.get("to"):
            last[j.get("key")] = on_mount(j["to"])
    return last


def moved_keys():
    st = {}
    for j in _rows(os.path.join(DATA, "actions.jsonl")) + _rows(LIVE):
        if j.get("op") in ("move", "quarantine", "back"):
            st[j["key"]] = j
    return {k: on_mount(j["to"]) for k, j in st.items() if j["op"] != "back"}


def _do(r, src, dst, op, reason):
    src, dst = on_mount(src), on_mount(dst)
    if os.path.normcase(os.path.abspath(src)) == os.path.normcase(os.path.abspath(dst)):
        return {"ok": True, "note": "файл уже на месте", "to": dst}
    if not os.path.isfile(src):
        return {"ok": False, "note": "файл не найден на Диске: " + src}
    note = ""
    if os.path.exists(dst):
        if op == "back":  # отмена: на прежнем месте уже лежит другой файл – ничего не трогаем
            return {"ok": False, "note": "на прежнем месте уже есть файл с таким именем: " + os.path.basename(dst)}
        stem, ext = os.path.splitext(dst)  # перенос: имя занято (несколько фото одного события и т.п.) – _2, _3…
        k = 2
        while os.path.exists("%s_%d%s" % (stem, k, ext)):
            k += 1
        dst = "%s_%d%s" % (stem, k, ext)
        if len(dst) > MAXPATH:
            return {"ok": False, "note": "имя занято, а с номером путь длиннее %d знаков: %s" % (MAXPATH, os.path.basename(dst))}
        note = "имя было занято – добавлен номер: " + os.path.basename(dst)
    size = os.path.getsize(src)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    _move(src, dst, size)
    if not (os.path.isfile(dst) and not os.path.exists(src) and os.path.getsize(dst) == size):
        return {"ok": False, "note": "проверка после переноса не прошла: " + dst}
    with open(LIVE, "a", encoding="utf-8") as f:
        f.write(json.dumps({"ts": datetime.datetime.now().isoformat(timespec="seconds"), "key": r["key"], "op": op,
                            "from": src, "to": dst, "size": size, "reason": reason}, ensure_ascii=False) + "\n")
    return {"ok": True, "to": dst, "note": note} if note else {"ok": True, "to": dst}


def _move(src, dst, size):
    """os.rename внутри одного диска; между дисками (WinError 17 / EXDEV) – копия с проверкой размера и затем удаление исходника."""
    try:
        os.rename(src, dst)
        return
    except OSError as e:
        if e.errno != errno.EXDEV and getattr(e, "winerror", None) != 17:
            raise
    tmp = dst + ".part"
    try:
        shutil.copy2(src, tmp)
        if os.path.getsize(tmp) != size:
            raise OSError("копия неполная: " + os.path.basename(dst))
        os.replace(tmp, dst)
    except Exception:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise
    os.remove(src)


BAD = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
MAXPATH = 250


def clean_name(name, src):
    """Имя без запрещённых символов Windows, без точек/пробелов в конце и с прежним расширением."""
    name = BAD.sub("-", (name or "").strip()).rstrip(". ")
    ext = os.path.splitext(src)[1]
    if not name:
        return os.path.basename(src)
    nx = os.path.splitext(name)[1]
    if ext and not (nx and 1 < len(nx) <= 6 and any(ch.isalpha() for ch in nx)):
        name += ext  # расширение потеряно при правке имени – возвращаем, иначе файл не откроется
    return name


def target(rec, r, src=None):
    """Куда должен попасть файл по решению (None – решение не требует места)."""
    src = src or where(r)
    d = rec["decision"]
    if d in ("move", "rename"):  # rename – имя принято, файл остаётся в своей папке (место решится позже)
        if rec.get("choice") in ("fix_name", "fix_ext") or not rec.get("to"):  # только имя – файл остаётся там, где он сейчас
            dst_dir = os.path.dirname(src)
        else:
            dst_dir = os.path.join(MOUNT, *remap_folder(rec["to"]).split("/"))
        return os.path.join(dst_dir, clean_name(rec.get("new_name") or os.path.basename(src), src))
    if d == "quarantine":
        if QUAR in src:
            return src
        dst_dir = os.path.join(MOUNT, r["root"], QUAR, datetime.date.today().isoformat())
        dst = os.path.join(dst_dir, r["name"])
        if os.path.exists(dst):
            stem, ext = os.path.splitext(r["name"])
            dst = os.path.join(dst_dir, f"{stem}_{r['id'][:6]}{ext}")
        return dst
    if d in ("undo", "leave"):
        return r["local"]
    return None


def pending(rec, r):
    t = target(rec, r)
    return bool(t) and os.path.normcase(os.path.abspath(where(r))) != os.path.normcase(os.path.abspath(t))


def apply(rec, r):
    """Выполнить одно решение таблицы. Возвращает {ok, note, to}."""
    with _lock:
        src = where(r)
        dst = target(rec, r, src)
        if not dst:
            return {"ok": True, "note": ""}
        if len(dst) > MAXPATH:
            return {"ok": False, "note": "слишком длинный путь (%d знаков, Windows допускает ~250) – сократите имя или папку: %s" % (len(dst), os.path.basename(dst))}
        op = {"move": "move", "rename": "move", "quarantine": "quarantine"}.get(rec["decision"], "back")
        reason = "имя принято, место – позже" if rec["decision"] == "rename" else \
            {"move": "одобрено в таблице", "quarantine": "карантин из таблицы"}.get(op, "отмена в таблице")
        try:
            return _do(r, src, dst, op, reason)
        except OSError as e:
            return {"ok": False, "note": "%s: %s" % (type(e).__name__, e)}
