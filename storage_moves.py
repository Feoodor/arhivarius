"""Переносы файлов хранилищ – только по нажатию человека, с журналом и откатом (2.5.0).

  move(sid, key, to_folder, new_name)       перенос и/или переименование ВНУТРИ хранилища (папка создаётся при необходимости);
  to_archive(sid, key, dest, new_name, confirm=True)
                                            перенос из хранилища на диск архива (в папку под DATA-монтированием Диска) – отдельное
                                            явное действие, без confirm=True не выполняется;
  from_archive(sid, src_key, dest, new_name, confirm=True, photo=None)
                                            (2.6.0) обратный перенос: файл с диска архива – в хранилище (папка внутри хранилища; для хранилища
                                            фото – папка ГГГГ-ММ-ДД_КОД_Название); тот же порядок: предпросмотр, подтверждение, проверка
                                            места, имя занято → _2, журнал, откат кнопкой «Откатить»;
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


def _existing_parent(p):
    p = os.path.abspath(p)
    while p and not os.path.exists(p):
        up = os.path.dirname(p)
        if up == p:
            break
        p = up
    return p


def _space(dst, size, src):
    """(хватает ли места, свободно байт или None, тот же ли том). На том же томе перенос – переименование и места не требует."""
    par = _existing_parent(os.path.dirname(dst))
    try:
        same = os.stat(par).st_dev == os.stat(os.path.dirname(src)).st_dev
    except OSError:
        same = False
    try:
        free = shutil.disk_usage(par).free
    except OSError:
        return True, None, same
    if same:
        return True, free, True
    return free >= size * 1.05 + 10 * 1048576, free, False


_AC = {"sig": None, "rows": {}}


def archive_rows():
    """Строки архива (index.csv Диска) {ключ: строка}; индекс читается заново, только если файл изменился."""
    import common
    path = os.path.join(DATA, "index.csv")
    try:
        sig = (os.path.getmtime(path), os.path.getsize(path))
    except OSError:
        return {}
    if _AC["sig"] != sig:
        _AC.update(sig=sig, rows={r["key"]: r for r in common.load_index()})
    return _AC["rows"]


def archive_row(key):
    return archive_rows().get(key)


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
    ok, free, same = _space(final, r["size"], r["local"])
    return {"ok": True, "from": r["local"], "to": final, "dest": dest, "new_folder": not os.path.isdir(ddir), "renamed": os.path.basename(final) != name,
            "cross": True, "dir": "to_archive", "size": r["size"], "space_ok": ok, "free_bytes": free, "same_volume": same}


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
        if not pv["space_ok"]:
            raise ValueError("на диске архива не хватит места: нужно около %d МБ, свободно %d МБ" % (int(r["size"] / 1048576) + 1, int((pv["free_bytes"] or 0) / 1048576)))
        size = _move_file(r["local"], pv["to"])
        _journal({"ts": _now(), "key": key, "op": "move", "from": r["local"], "to": pv["to"], "size": size,
                  "reason": reason or "из хранилища «%s» на диск архива" % st["name"], "st": sid, "rel_from": r["rel"], "rel_to": "", "cross": True, "dir": "to_archive", "dest": pv["dest"]})
        SA.drop_row(sid, key)
        _decide(sid, key, "to_archive", rel_from=r["rel"], to=pv["to"])
        return {"ok": True, "to": pv["to"], "note": "файл перенесён на диск архива; в индексе хранилища его больше нет"}


def _photo_folder(st, photo):
    """Папка для хранилища фото: ГГГГ-ММ-ДД_КОД_Название (код программа не придумывает – его вводит человек)."""
    import photo_store as PS
    photo = photo or {}
    if not (photo.get("date") or photo.get("code")):
        raise ValueError("для хранилища фото укажите дату, код и название мероприятия: файл ляжет в папку ГГГГ-ММ-ДД_КОД_Название")
    return PS.folder_name(photo.get("date"), photo.get("code"), photo.get("title"))


def preview_from_archive(sid, src_key, dest="", new_name="", photo=None):
    """Что произойдёт при переносе файла архива в хранилище (ничего не меняет)."""
    st = SA.get_storage(sid)
    if not st:
        raise ValueError("хранилище не найдено")
    if not os.path.isdir(st["path"]):
        raise ValueError("папка хранилища недоступна (диск отключён?)")
    if not MOUNT or not os.path.isdir(MOUNT):
        raise ValueError("диск архива не подключён (папка Диска недоступна)")
    r = archive_row(src_key)
    if not r:
        raise ValueError("файл не найден в индексе архива")
    src = LX.where(r)
    if not _inside(src, MOUNT):
        raise ValueError("файл сейчас не на диске архива (он уже перенесён): " + src)
    if not os.path.isfile(src):
        raise ValueError("файл не найден на диске архива: " + src)
    is_ph = storages.is_photo(st)
    folder = _photo_folder(st, photo) if (is_ph and (photo or not dest)) else _rel_ok(SA._clean_rel(dest, st))
    name = _name_ok(new_name or os.path.basename(src))
    dst = os.path.join(st["path"], *(folder.split("/") if folder else []), name)
    if not _inside(dst, st["path"]):
        raise ValueError("путь вне хранилища")
    final = _free_name(dst)
    size = os.path.getsize(src)
    ok, free, same = _space(final, size, src)
    return {"ok": True, "from": src, "to": final, "key": src_key, "rel_to": os.path.relpath(final, st["path"]).replace(os.sep, "/"), "folder": folder,
            "new_folder": not os.path.isdir(os.path.dirname(final)), "renamed": os.path.basename(final) != name, "size": size, "space_ok": ok,
            "free_bytes": free, "same_volume": same, "photo": is_ph, "dir": "to_storage", "name": os.path.basename(final)}


def from_archive(sid, src_key, dest="", new_name="", confirm=False, photo=None, reason=""):
    """Диск архива → хранилище. Только с явным подтверждением (confirm=True): файл покидает архив отдела (Google Диск)."""
    with _lock:
        pv = preview_from_archive(sid, src_key, dest, new_name, photo)
        if not confirm:
            return dict(pv, ok=False, needs_confirm=True, note="перенос из архива в хранилище: нужно подтверждение")
        st = SA.get_storage(sid)
        if len(pv["to"]) > MAXPATH:
            raise ValueError("путь длиннее %d знаков" % MAXPATH)
        if not pv["space_ok"]:
            raise ValueError("в хранилище не хватит места: нужно около %d МБ, свободно %d МБ" % (int(pv["size"] / 1048576) + 1, int((pv["free_bytes"] or 0) / 1048576)))
        size = _move_file(pv["from"], pv["to"])
        _journal({"ts": _now(), "key": src_key, "op": "move", "from": pv["from"], "to": pv["to"], "size": size,
                  "reason": reason or "из архива в хранилище «%s»" % st["name"], "st": sid, "rel_from": "", "rel_to": pv["rel_to"], "cross": True, "dir": "to_storage"})
        try:
            SA.add_row(sid, pv["rel_to"])
        except OSError:
            pass  # индекс обновится при следующем обходе
        _decide(sid, src_key, "from_archive", rel_to=pv["rel_to"], src=pv["from"])
        return {"ok": True, "to": pv["to"], "rel_to": pv["rel_to"], "note": ("имя было занято – добавлен номер; " if pv["renamed"] else "") + "файл перенесён в хранилище; откатить можно в «Журнале переносов»"}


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
        direction = j.get("dir") or ("to_archive" if j.get("cross") else "")
        if not os.path.isfile(src):
            raise ValueError("файла нет на новом месте: " + src)
        if os.path.exists(dst):
            raise ValueError("на прежнем месте уже есть файл с таким именем: " + os.path.basename(dst))
        if direction == "to_archive" and not _inside(dst, st["path"]):
            raise ValueError("прежнее место вне хранилища")
        if direction == "to_storage" and not (MOUNT and _inside(dst, MOUNT)):
            raise ValueError("прежнее место вне диска архива")
        if direction == "to_storage":
            ok, free, same = _space(dst, os.path.getsize(src), src)
            if not ok:
                raise ValueError("на диске архива не хватит места для возврата файла")
        size = _move_file(src, dst)
        _journal({"ts": _now(), "key": key, "op": "back", "from": src, "to": dst, "size": size, "reason": "откат переноса хранилища «%s»" % st["name"],
                  "st": sid, "rel_from": j.get("rel_to", ""), "rel_to": j.get("rel_from", ""), "cross": bool(j.get("cross")), "dir": direction})
        if direction == "to_storage":  # файл ушёл из хранилища обратно в архив: убрать строку индекса
            row = next((x for x in SA.read_index(sid) if x["rel"] == j.get("rel_to")), None)
            if row:
                SA.drop_row(sid, row["key"])
        elif direction == "to_archive":  # файл вернулся в хранилище: добавить строку в индекс (ключ тот же – он от пути)
            rows = SA.read_index(sid)
            if not any(x["key"] == key for x in rows):
                SA.add_row(sid, j["rel_from"])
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
                    "rel_to": j.get("rel_to", ""), "cross": bool(j.get("cross")), "dir": j.get("dir") or ("to_archive" if j.get("cross") else ""),
                    "reason": j.get("reason", ""), "name": os.path.basename(j["to"])})
    act = {}
    for j in out:
        act[j["key"]] = j["ts"] if j["op"] == "move" else None
    for j in out:
        j["can_undo"] = j["op"] == "move" and act.get(j["key"]) == j["ts"]
    return out[::-1][:limit]
