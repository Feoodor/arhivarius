"""API разбора хранилищ (2.5.0). Подключается из ai24_api.get/post.

GET  /api/app/storages25/status            – сводка по каждому хранилищу (файлы в индексе, с текстом, с эмбеддингами, решено, ждёт) + состояние запуска
GET  /api/app/storages25/review?sid=       – предложения модели по хранилищу (состояние: ждёт | принято | отклонено | на месте)
GET  /api/app/storages25/history?sid=      – журнал переносов хранилища
GET  /api/app/storages25/photo?sid=        – группы фото (код, название, дата, папка ГГГГ-ММ-ДД_КОД_Название)
GET  /api/app/storages25/photo/batches?sid=– раскладки фото (для отката)
GET  /api/app/storages25/sensitive?sid=    – файлы, пропущенные как секретные (только имена и причина)
POST /api/app/storages25/run|stop|index    – «Проиндексировать сейчас», «Остановить», только обновить индекс
POST /api/app/storages25/preview|accept|reject|reset|undo|to_archive   – предложения и переносы (по нажатию человека)
POST /api/app/storages25/photo/group|plan|apply|rollback               – режим «хранилище фото»
Всё, что меняет файлы или запускает модели, – только с компьютера с программой (не из браузера по сети).
"""
import threading

import storage_ai as SA


def _remote(h):
    import web_auth
    return web_auth.is_remote(h)


def status():
    return {"storages": SA.all_status(), "job": SA.job_state(), "stages": SA.STAGE_TITLES}


_qc = {"t": 0, "v": None}


def queue_info(cfg=None, ttl=30):
    """Для карточки «Плановая обработка»: какие хранилища можно ставить в очередь, что выбрано (по порядку) и сколько работы ждёт в каждом."""
    import time
    import scheduled_pass as SP
    import storages
    cfg = cfg or SP.load_schedule()
    key = (tuple(cfg.get("storage_ids") or ()), SA.now_iso()[:15])
    if _qc["v"] is not None and _qc["v"][0] == key and time.time() - _qc["t"] < ttl:
        return _qc["v"][1]
    chosen = SP.storage_ids(cfg)
    items = []
    for st in storages.load():
        s = SA.status(st["id"]) if st["enabled"] else {}
        items.append({"id": st["id"], "name": st["name"], "role": st["role"], "level": SA.level(st), "enabled": st["enabled"],
                      "photo": storages.is_photo(st), "queue_total": s.get("queue_total", 0), "queue": s.get("queue", {}),
                      "selected": st["id"] in chosen, "order": chosen.index(st["id"]) + 1 if st["id"] in chosen else 0,
                      "last": (s.get("last") or {}).get("last_run", "")})
    items.sort(key=lambda x: (x["order"] or 99, x["name"]))
    v = {"items": items, "explicit": bool(cfg.get("storage_ids"))}
    _qc.update(t=time.time(), v=(key, v))
    return v


def review(sid, state=None, limit=1000):
    ps = SA.proposals(sid)
    cnt = {}
    for p in ps:
        cnt[p["state"]] = cnt.get(p["state"], 0) + 1
    if state and state != "все":
        ps = [p for p in ps if p["state"] == state]
    st = SA.get_storage(sid) or {}
    return {"sid": sid, "name": st.get("name", ""), "role": st.get("role", ""), "photo": bool(st) and __import__("storages").is_photo(st),
            "proposals": ps[:limit], "total": len(ps), "counts": cnt, "level": SA.level(st) if st else "index"}


def sensitive(sid):
    return [{"rel": r["rel"], "why": r["sens"], "size": r["size"]} for r in SA.read_index(sid) if r.get("sens")][:2000]


def index_bg(sid):
    st = SA.get_storage(sid)
    if not st:
        raise ValueError("нет такого хранилища")

    def work():
        try:
            SA.build_index(st)
        except Exception:
            pass
    threading.Thread(target=work, daemon=True).start()


def get(r, a, h):
    if not r.startswith("storages25/"):
        return False
    r = r[len("storages25/"):]
    sid = a.get("sid", "")
    try:
        if r == "status":
            h._json(status())
        elif r == "review":
            h._json(review(sid, a.get("state")))
        elif r == "history":
            import storage_moves as SM
            h._json({"history": SM.history(sid)})
        elif r == "photo":
            import storage_photos as SP
            h._json(SP.groups(sid))
        elif r == "photo/batches":
            import storage_photos as SP
            h._json({"batches": SP.batches(sid)})
        elif r == "sensitive":
            h._json({"files": sensitive(sid)})
        else:
            return False
    except (ValueError, OSError) as e:
        h._json({"ok": False, "error": str(e)})
    return True


def post(r, j, h):
    if not r.startswith("storages25/"):
        return False
    r = r[len("storages25/"):]
    if _remote(h):
        h._json({"ok": False, "error": "разбор и переносы файлов хранилищ выполняются только на компьютере с программой"})
        return True
    sid = j.get("sid") or j.get("id") or ""
    try:
        import storage_moves as SM
        if r == "run":
            ids = j.get("ids") or ([sid] if sid else None)
            h._json(SA.start_job(ids, j.get("minutes")))
        elif r == "stop":
            SA.request_stop()
            h._json({"ok": True})
        elif r == "index":
            index_bg(sid)
            h._json({"ok": True})
        elif r == "preview":
            h._json(SM.preview(sid, j.get("key"), j.get("to_folder", ""), j.get("new_name", "")))
        elif r == "accept":
            h._json(SM.move(sid, j.get("key"), j.get("to_folder", ""), j.get("new_name", "")))
        elif r == "reject":
            h._json(SM.reject(sid, j.get("key")))
        elif r == "reset":
            h._json(SM.reset(sid, j.get("key")))
        elif r == "undo":
            h._json(SM.undo(sid, j.get("key")))
        elif r == "to_archive":
            h._json(SM.to_archive(sid, j.get("key"), j.get("dest", ""), j.get("new_name", ""), confirm=j.get("confirm") is True))
        elif r.startswith("photo/"):
            import storage_photos as SP
            if r == "photo/group":
                h._json(SP.save_group(sid, j.get("id"), j.get("code"), j.get("title"), j.get("date"), j.get("skip")))
            elif r == "photo/plan":
                h._json(SP.plan(sid, j.get("mode") or "copy"))
            elif r == "photo/apply":
                if j.get("confirm") is not True:
                    h._json({"ok": False, "error": "нужно подтверждение (сначала сухой запуск)"})
                else:
                    h._json(SP.apply(sid, j.get("mode") or "copy", j.get("only") or None))
            elif r == "photo/rollback":
                h._json(SP.rollback(sid, j.get("batch")))
            else:
                return False
        else:
            return False
    except (ValueError, OSError) as e:
        h._json({"ok": False, "error": str(e)})
    return True
