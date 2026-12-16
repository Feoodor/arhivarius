"""Хранилище фото (2.5.0): картинки хранилища с пометкой «хранилище фото» группируются по времени съёмки, для каждой группы
предлагается папка `ГГГГ-ММ-ДД_КОД_Название` (photo_store.folder_name) прямо в этом хранилище – не в дереве отдела.

  items(sid)             снимки с описанием локальной модели зрения (images.jsonl; секретные по имени сюда не попадают);
  groups(sid, gap)       группы (photo_clusters.cluster) + правки человека (код, название, дата, «пропустить») + подсказки кода;
  save_group(sid, gid, …) запомнить правку человека по группе (photo_groups.json);
  plan(sid, mode)        сухой запуск: что куда пойдёт (ничего не меняет);
  apply(sid, mode)       выполнить: копирование (по умолчанию) или перенос; свой журнал photo_store_journal.jsonl и откат
                         (photo_store.rollback). Группы без кода и даты не трогаются. После раскладки индекс хранилища обновляется.

Код мероприятия программа сама не придумывает: подсказка берётся из названий папок мероприятий отдела и уже созданных папок
хранилища (photo_store.suggest_codes), если название группы совпало; иначе поле пустое и вводит его человек.
"""
import datetime, hashlib, json, os

import photo_clusters as PC
import photo_store as PS
import storage_ai as SA
import storages


def _gpath(sid):
    return SA.sdir(sid, "photo_groups.json")


def overrides(sid):
    return SA._rjson(_gpath(sid), {})


def items(sid):
    """(items для photo_clusters, {key: (datetime, камера)}, снимков без описания)."""
    rows = {r["key"]: r for r in SA.read_index(sid) if r["kind"] == "image" and not r.get("sens")}
    im = SA.images_by_key(sid)
    out, times, nov = [], {}, 0
    for k, r in rows.items():
        v = im.get(k)
        if not v or v.get("error") or v.get("sig") != r["sig"]:
            nov += 1
            continue
        ev = (v.get("event") or "").strip()
        out.append({"key": k, "name": r["name"], "step": "photo",
                    "final": {"folder": ev or "(событие не определено)", "pct": int(v.get("confidence_pct") or 40) if ev else 25, "event": ev}})
        t = PC._dt(v.get("taken") or "") or PC._dt(v.get("exif_date") or "")
        if t:
            times[k] = (t, v.get("camera") or "")
    return out, times, nov


def _gid(g):
    return "pg_" + hashlib.sha1(min(m["key"] for m in g["members"]).encode("utf-8")).hexdigest()[:10]


def _events_dir():
    try:
        import app_api
        return app_api._events_dir()
    except Exception:
        return ""


def groups(sid, gap=None):
    st = SA.get_storage(sid)
    if not st:
        return {"groups": [], "error": "хранилище не найдено"}
    its, times, nov = items(sid)
    if gap is None:
        gap = SA._settings().get("photo_gap_min")
    gs = PC.cluster(its, times, gap)
    ov = overrides(sid)
    try:
        codes = PS.suggest_codes(_events_dir(), st["path"])
    except Exception:
        codes = []
    rows = {r["key"]: r for r in SA.read_index(sid)}
    out = []
    grouped = set()
    for g in gs:
        gid = _gid(g)
        o = ov.get(gid) or {}
        title = o.get("title") if "title" in o else (g.get("winner_event") or "")
        if title == "(событие не определено)":
            title = ""
        code = o.get("code") or ""
        hint = ""
        if not code and title:
            low = title.lower()
            for c in codes:
                if c.get("title") and (c["title"].lower() in low or low in c["title"].lower()):
                    hint = c["code"]
                    break
        date = o.get("date") or g.get("date_auto") or (g.get("start") or "")[:10]
        folder, err = "", ""
        if code and date:
            try:
                folder = PS.folder_name(date, code, title)
            except ValueError as e:
                err = str(e)
        files = [{"key": m["key"], "name": m["name"], "time": m["time"], "rel": (rows.get(m["key"]) or {}).get("rel", "")} for m in g["members"]]
        grouped.update(m["key"] for m in g["members"])
        out.append({"id": gid, "start": g["start"], "end": g["end"], "count": g["count"], "title": title, "code": code, "code_hint": hint, "date": date,
                    "folder": folder, "error": err, "skip": bool(o.get("skip")), "mixed": g["mixed"], "share": g["share"], "files": files,
                    "ready": bool(folder) and not o.get("skip")})
    single = sum(1 for it in its if it["key"] not in grouped)
    return {"groups": out, "single": single, "no_description": nov, "store": st["path"], "gap": PC.norm_gap(gap), "codes": codes}


def save_group(sid, gid, code=None, title=None, date=None, skip=None):
    ov = overrides(sid)
    o = ov.setdefault(gid, {})
    if code is not None:
        c = str(code).strip()
        if c:
            import photo_manual as PM
            c = PM.clean_meta({"code": c}).get("code", "")
            if not c:
                raise ValueError("код: латиница или кириллица, цифры, без пробелов (например DM26)")
        o["code"] = c
    if title is not None:
        o["title"] = PS.clean_title(title)
    if date is not None:
        d = str(date).strip()
        if d:
            import photo_manual as PM
            d = PM.clean_meta({"date": d}).get("date", "")
            if not d:
                raise ValueError("дата: ГГГГ-ММ-ДД")
        o["date"] = d
    if skip is not None:
        o["skip"] = bool(skip)
    SA._wjson(_gpath(sid), ov)
    return {"ok": True}


def _plan_groups(sid, only=None):
    gd = groups(sid)
    sel, skipped = [], []
    for g in gd["groups"]:
        if only and g["id"] not in only:
            continue
        if not g["ready"]:
            skipped.append({"id": g["id"], "why": "пропущена" if g["skip"] else (g["error"] or "не задан код или дата")})
            continue
        rows = {r["key"]: r for r in SA.read_index(sid)}
        im = SA.images_by_key(sid)
        files = []
        for f in g["files"]:
            r = rows.get(f["key"])
            if not r:
                continue
            nn = (im.get(f["key"]) or {}).get("new_name") or ""
            files.append({"key": f["key"], "src": r["local"], "name": nn if nn.lower().endswith(r["ext"]) else "", "taken": f["time"]})
        sel.append({"id": g["id"], "code": g["code"], "title": g["title"], "date": g["date"], "files": files})
    return sel, skipped


def plan(sid, mode="copy"):
    st = SA.get_storage(sid)
    sel, skipped = _plan_groups(sid)
    pl = PS.apply(st["path"], mode, sel, dry=True)
    pl["skipped"] = skipped
    return pl


def apply(sid, mode="copy", only=None):
    st = SA.get_storage(sid)
    if not st:
        raise ValueError("хранилище не найдено")
    sel, skipped = _plan_groups(sid, only)
    if not sel:
        return {"ok": False, "error": "нет готовых групп: задайте код и дату хотя бы одной группе", "skipped": skipped}
    pl = PS.apply(st["path"], mode, sel, dry=False)
    pl["skipped"] = skipped
    if pl.get("batch"):
        try:
            SA.build_index(st)
        except Exception as e:
            pl["index_note"] = "индекс не обновлён: %s" % e
    return pl


def rollback(sid, batch):
    r = PS.rollback(batch)
    st = SA.get_storage(sid)
    if st:
        SA.build_index(st)
    return r


def batches(sid):
    st = SA.get_storage(sid)
    if not st:
        return []
    store = os.path.normcase(os.path.abspath(st["path"]))
    return [b for b in PS.batches() if os.path.normcase(os.path.abspath(b.get("store") or "")) == store]
