"""Переносы файлов хранилищ – только по нажатию человека, с журналом и откатом (2.5.0).

  move(sid, key, to_folder, new_name)       перенос и/или переименование ВНУТРИ хранилища (папка создаётся при необходимости);
  to_archive(sid, key, dest, new_name, confirm=True)
                                            перенос из хранилища на диск архива (в папку под DATA-монтированием Диска) – отдельное
                                            явное действие, без confirm=True не выполняется;
  undo(sid, key)                            вернуть файл туда, где он был (по журналу), если прежнее место свободно;
  reject(sid, key) / reset(sid, key)        отклонить предложение / вернуть его в «ждёт»;
  history(sid)                              журнал переносов этого хранилища (новые первыми).

Журнал – общий с основным архивом: DATA/live_actions.jsonl (формат live_exec: ts, key, op = move | back, from, to, size, reason), у записей
хранилища добавлены поля «st» (id хранилища), «rel_from», «rel_to» и, для переноса на диск архива, «cross»: true. Ключи хранилищ начинаются
с «st:», поэтому не пересекаются с ключами Диска («drive:file:…»), а «где файл сейчас» для файлов архива (live_exec.where) не меняется.
Решения человека – DATA/storages/<id>/st_decisions.jsonl.
Ничего не удаляется. Перенос идёт переименованием; если файл на другом томе (хранилище и архив на разных дисках) – копия с проверкой
размера, и только потом исходный файл убирается.
"""
import datetime, json, os, re, shutil, threading

import live_exec as LX
import storages
import storage_ai as SA
from common import DATA, MOUNT

_lock = threading.RLock()
BAD = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
MAXPATH = 250


def _now():
    return datetime.datetime.now().isoformat(timespec="seconds")


def _inside(child, parent):
    c, p = os.path.normcase(os.path.abspath(child)), os.path.normcase(os.path.abspath(parent))
    try:
        return os.path.commonpath([c, p]) == p
    except ValueError:
        return False


def _rel_ok(rel):
    rel = (rel or "").replace("\\", "/").strip("/")
    parts = [x for x in rel.split("/") if x]
    if any(x in (".", "..") for x in parts):
        raise ValueError("«.» и «..» в пути папки не допускаются")
    for x in parts:
        if BAD.search(x) or x != x.strip() or x.endswith("."):
            raise ValueError("недопустимое имя папки: " + x)
    return "/".join(parts)


def _name_ok(name):
    name = (name or "").strip()
    if not name or BAD.search(name) or name.endswith(".") or name in (".", ".."):
        raise ValueError("недопустимое имя файла: " + name)
    return name


def _move_file(src, dst):
    """Переименование; на другом томе – копия с проверкой размера и удаление исходного (журнал помнит откуда)."""
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    size = os.path.getsize(src)
    try:
        os.rename(src, dst)
    except OSError:
        tmp = dst + ".part"
        shutil.copy2(src, tmp)
        if os.path.getsize(tmp) != size:
            os.remove(tmp)
            raise OSError("копия не совпала по размеру")
        os.replace(tmp, dst)
        os.remove(src)
    if not (os.path.isfile(dst) and not os.path.exists(src) and os.path.getsize(dst) == size):
        raise OSError("проверка после переноса не прошла: " + dst)
    return size


def _free_name(dst):
    if not os.path.exists(dst):
        return dst
    stem, ext = os.path.splitext(dst)
    k = 2
    while os.path.exists("%s_%d%s" % (stem, k, ext)):
        k += 1
    return "%s_%d%s" % (stem, k, ext)


def _journal(row):
    with LX._lock, open(LX.LIVE, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def _decide(sid, key, decision, **kw):
    SA._append(SA.sdir(sid, "st_decisions.jsonl"), dict(key=key, decision=decision, ts=_now(), **kw))


def _ctx(sid, key):
    st = SA.get_storage(sid)
    if not st:
        raise ValueError("хранилище не найдено")
    if not os.path.isdir(st["path"]):
        raise ValueError("папка хранилища недоступна (диск отключён?)")
    r = SA.row_by_key(sid, key)
    if not r:
        raise ValueError("файла нет в индексе хранилища (обновите индекс)")
    if not os.path.isfile(r["local"]):
        raise ValueError("файл не найден на месте: " + r["local"])
    return st, r


def _stale(r):
    try:
        s = os.stat(r["local"])
    except OSError:
        return True
    return "%d:%d" % (s.st_size, int(s.st_mtime)) != r["sig"]


def preview(sid, key, to_folder, new_name=""):
    """Что произойдёт при переносе внутри хранилища (ничего не меняет)."""
    st, r = _ctx(sid, key)
    folder = _rel_ok(SA._clean_rel(to_folder, st))
    name = _name_ok(new_name or r["name"])
    dst = os.path.join(st["path"], *(folder.split("/") if folder else []), name)
    if not _inside(dst, st["path"]):
        raise ValueError("путь вне хранилища")
    final = _free_name(dst) if os.path.normcase(dst) != os.path.normcase(r["local"]) else dst
    return {"ok": True, "from": r["local"], "to": final, "rel_from": r["rel"], "rel_to": os.path.relpath(final, st["path"]).replace(os.sep, "/"),
            "new_folder": not os.path.isdir(os.path.dirname(final)), "renamed": os.path.basename(final) != name, "same": final == r["local"]}


def move(sid, key, to_folder, new_name="", reason="", confirm_stale=False):
    """Перенос внутри хранилища по нажатию «Принять»."""
    with _lock:
        st, r = _ctx(sid, key)
        if r.get("sens"):
            raise ValueError("секретный файл (%s): программа его не переносит" % r["sens"])
        if _stale(r) and not confirm_stale:
            raise ValueError("файл изменился после разбора – обновите индекс и разбор")
        pv = preview(sid, key, to_folder, new_name)
        if pv["same"]:
            _decide(sid, key, "move", note="уже на месте")
            return {"ok": True, "note": "файл уже на месте", "to": pv["to"]}
        if len(pv["to"]) > MAXPATH:
            raise ValueError("путь длиннее %d знаков" % MAXPATH)
        size = _move_file(r["local"], pv["to"])
        _journal({"ts": _now(), "key": key, "op": "move", "from": r["local"], "to": pv["to"], "size": size, "reason": reason or "хранилище «%s»: принято предложение" % st["name"],
                  "st": sid, "rel_from": r["rel"], "rel_to": pv["rel_to"]})
        st_ = os.stat(pv["to"])
        SA.update_row(sid, key, rel=pv["rel_to"], size=st_.st_size, mtime=int(st_.st_mtime), sig="%d:%d" % (st_.st_size, int(st_.st_mtime)))
        # сделанная работа (текст, эмбеддинг) остаётся: id и версия файла прежние
        pg = SA.Progress(sid)
        old_sig = r["sig"]
        d = pg.d.get(r["id"]) or {}
        for stg in d.values():
            if stg.get("sig") == old_sig:
                stg["sig"] = "%d:%d" % (st_.st_size, int(st_.st_mtime))
        pg.save()
        _decide(sid, key, "move", rel_from=r["rel"], rel_to=pv["rel_to"])
        return {"ok": True, "to": pv["to"], "rel_to": pv["rel_to"], "note": ("имя было занято – добавлен номер" if pv["renamed"] else "")}


def preview_archive(sid, key, dest, new_name=""):
    st, r = _ctx(sid, key)
    if not MOUNT or not os.path.isdir(MOUNT):
        raise ValueError("диск архива не подключён (папка Диска недоступна)")
    dest = _rel_ok(dest)
    if not dest:
        raise ValueError("укажите папку архива, например «Основной архив/Документы/…»")
    ddir = os.path.join(MOUNT, *dest.split("/"))
    if not _inside(ddir, MOUNT):
        raise ValueError("папка вне диска архива")
    top = os.path.join(MOUNT, dest.split("/")[0])
    if not os.path.isdir(top):
        raise ValueError("в архиве нет раздела «%s»" % dest.split("/")[0])
    name = _name_ok(new_name or r["name"])
    final = _free_name(os.path.join(ddir, name))
    return {"ok": True, "from": r["local"], "to": final, "dest": dest, "new_folder": not os.path.isdir(ddir), "renamed": os.path.basename(final) != name,
            "cross": True, "size": r["size"]}


def to_archive(sid, key, dest, new_name="", confirm=False, reason=""):
    """Хранилище → диск архива. Только с явным подтверждением (confirm=True): файл покидает хранилище."""
    with _lock:
        pv = preview_archive(sid, key, dest, new_name)
        if not confirm:
            return dict(pv, ok=False, needs_confirm=True, note="перенос на диск архива: нужно подтверждение")
        st, r = _ctx(sid, key)
        if r.get("sens"):
            raise ValueError("секретный файл (%s): программа его не переносит" % r["sens"])
        if len(pv["to"]) > MAXPATH:
            raise ValueError("путь длиннее %d знаков" % MAXPATH)
        size = _move_file(r["local"], pv["to"])
        _journal({"ts": _now(), "key": key, "op": "move", "from": r["local"], "to": pv["to"], "size": size,
                  "reason": reason or "из хранилища «%s» на диск архива" % st["name"], "st": sid, "rel_from": r["rel"], "rel_to": "", "cross": True, "dest": pv["dest"]})
        SA.drop_row(sid, key)
        _decide(sid, key, "to_archive", rel_from=r["rel"], to=pv["to"])
        return {"ok": True, "to": pv["to"], "note": "файл перенесён на диск архива; в индексе хранилища его больше нет"}


def _entries(sid):
    out = []
    for j in LX._rows(LX.LIVE):
        if j.get("st") == sid:
            out.append(j)
    return out


def last_active(sid, key):
    """Последний перенос файла, который ещё не откачен (None, если откатывать нечего)."""
    cur = None
    for j in _entries(sid):
        if j.get("key") != key:
            continue
        cur = j if j["op"] == "move" else None
    return cur


def undo(sid, key):
    with _lock:
        st = SA.get_storage(sid)
        if not st:
            raise ValueError("хранилище не найдено")
        j = last_active(sid, key)
        if not j:
            raise ValueError("по этому файлу нет переноса, который можно откатить")
        src, dst = j["to"], j["from"]
        if not os.path.isfile(src):
            raise ValueError("файла нет на новом месте: " + src)
        if os.path.exists(dst):
            raise ValueError("на прежнем месте уже есть файл с таким именем: " + os.path.basename(dst))
        if j.get("cross") and not _inside(dst, st["path"]):
            raise ValueError("прежнее место вне хранилища")
        size = _move_file(src, dst)
        _journal({"ts": _now(), "key": key, "op": "back", "from": src, "to": dst, "size": size, "reason": "откат переноса хранилища «%s»" % st["name"],
                  "st": sid, "rel_from": j.get("rel_to", ""), "rel_to": j.get("rel_from", ""), "cross": bool(j.get("cross"))})
        if j.get("cross"):  # файл вернулся в хранилище: добавить строку в индекс (ключ тот же – он от пути)
            s = os.stat(dst)
            rows = SA.read_index(sid)
            if not any(x["key"] == key for x in rows):
                rows.append(SA._row(st, j["rel_from"], s.st_size, s.st_mtime))
                SA._write_index(sid, rows, dict(SA.index_meta(sid), files=len(rows)))
        else:
            s = os.stat(dst)
            SA.update_row(sid, key, rel=j["rel_from"], size=s.st_size, mtime=int(s.st_mtime), sig="%d:%d" % (s.st_size, int(s.st_mtime)))
        _decide(sid, key, "undo")
        return {"ok": True, "to": dst}


def reject(sid, key):
    _decide(sid, key, "reject")
    return {"ok": True}


def reset(sid, key):
    _decide(sid, key, "reset")
    return {"ok": True}


def history(sid, limit=200):
    out = []
    for j in _entries(sid):
        out.append({"ts": j["ts"], "key": j["key"], "op": j["op"], "from": j["from"], "to": j["to"], "rel_from": j.get("rel_from", ""),
                    "rel_to": j.get("rel_to", ""), "cross": bool(j.get("cross")), "reason": j.get("reason", ""), "name": os.path.basename(j["to"])})
    act = {}
    for j in out:
        act[j["key"]] = j["ts"] if j["op"] == "move" else None
    for j in out:
        j["can_undo"] = j["op"] == "move" and act.get(j["key"]) == j["ts"]
    return out[::-1][:limit]
