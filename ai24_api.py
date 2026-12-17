"""API новых разделов 2.4.0: «Связи» (group_pass), «Хранилища» (storages), «Структура» (ai_structure), пропуск дня и «Встроить уроки».
Подключается из app_api.get/post одной строкой; отдельным модулем, чтобы не разрастался app_api.py.

GET  /api/app/groups                 – пачки предложений + состояние последнего расчёта (+ идёт ли расчёт сейчас)
POST /api/app/groups/run             – пересчитать (в фоне, процессор, без модели); {minutes}
POST /api/app/groups/accept|reject   – {id, keys?}: принять/отклонить пачку (или часть)
GET  /api/app/storages               – диски отдела + подключённые хранилища
POST /api/app/storages/add|update|remove|scan
GET  /api/app/structure[?refresh=1]  – дерево папок, как его видит ИИ; …/structure/text – текст для модели; …/structure/download – файл .md
POST /api/app/schedule/skip|unskip   – «Пропустить сегодня» / «Отменить пропуск»
POST /api/app/lessons/embed          – черновик «Правил для ИИ» с разделом «Выученное из ваших правок»
"""
import json, os, threading, time

from common import DATA

_job = {"running": False, "started": 0, "note": "", "result": None}
_lock = threading.Lock()


def _remote(h):
    import web_auth
    return web_auth.is_remote(h)


def groups_info():
    import group_pass as G
    d = G.list_packs()
    d["job"] = dict(_job)
    return d


def groups_run(j):
    import group_pass as G
    with _lock:
        if _job["running"]:
            return {"ok": False, "error": "расчёт уже идёт"}
        _job.update(running=True, started=time.time(), note="", result=None)
    mins = j.get("minutes")
    deadline = time.time() + float(mins) * 60 if mins not in (None, "") else time.time() + 15 * 60

    def work():
        try:
            _job["result"] = G.run(deadline=deadline)
            _job["note"] = _job["result"].get("note", "")
        except Exception as e:  # ошибку покажем на странице
            _job["result"] = {"ok": False, "note": "%s: %s" % (type(e).__name__, e)}
            _job["note"] = _job["result"]["note"]
        finally:
            _job["running"] = False
    threading.Thread(target=work, daemon=True).start()
    return {"ok": True}


def storages_info():
    import storages as ST
    return {"storages": ST.overview(), "roles": list(ST.ROLES), "max_files": ST.MAX_FILES}


def _regen():
    try:
        import ai_structure
        ai_structure.regenerate()
    except Exception:
        pass


def storage_scan_bg(sid):
    """Скан большой папки может занять минуты – идёт в фоне; результат виден в списке (дата сканирования, число файлов)."""
    import storages as ST
    st = next((s for s in ST.load() if s["id"] == sid), None)
    if not st:
        raise ValueError("нет такого хранилища")

    def work():
        try:
            ST.scan(st)
        finally:
            _regen()
    threading.Thread(target=work, daemon=True).start()


def embed_lessons():
    """Черновик «Правил для ИИ» с разделом уроков (его включает прежняя кнопка «Включить новую редакцию»)."""
    import app_api, lessons
    fp, live = app_api._prompt_text("rules")
    dp, _ = app_api._draft("rules")
    r = lessons.embed_draft(live, dp)
    return {"ok": True, "based_on": r["based_on"], "lessons": r["lines"], "chars": len(r["text"]),
            "section": r["text"].split(lessons.EMB_BEGIN, 1)[1].split(lessons.EMB_END, 1)[0].strip()}


def get(r, a, h):
    """True – ответили; False – не наш адрес."""
    import storage25_api  # 2.5.0: разбор хранилищ
    if storage25_api.get(r, a, h):
        return True
    if r == "groups":
        h._json(groups_info())
    elif r == "storages":
        h._json(storages_info())
    elif r == "storages/projects":
        import storages as ST
        h._json({"projects": ST.projects()})
    elif r == "structure/proposals":
        import structure_proposals as SPR
        dec = []
        p = os.path.join(DATA, "decisions.jsonl")
        if os.path.exists(p):
            dec = [json.loads(l) for l in open(p, encoding="utf-8") if l.strip()]
        pf = os.path.join(DATA, "planned_folders.txt")
        planned = [l.strip() for l in open(pf, encoding="utf-8") if l.strip()] if os.path.exists(pf) else []
        h._json(SPR.analyse(dec, planned))
    elif r == "structure":
        import ai_structure
        try:
            h._json(ai_structure.view(refresh=a.get("refresh") == "1"))
        except Exception as e:
            h._json({"error": "%s: %s" % (type(e).__name__, e)})
    elif r == "structure/text":
        import ai_structure
        h._json({"text": ai_structure.text()})
    elif r == "structure/download":
        import ai_structure
        try:
            ai_structure.ensure_fresh()
        except Exception:
            pass
        try:
            b = open(ai_structure.OUT, "rb").read()
        except OSError:
            h._send("файл ещё не создан", "text/plain", 404)
            return True
        h.send_response(200)
        h.send_header("Content-Type", "text/markdown; charset=utf-8")
        h.send_header("Content-Disposition", "attachment; filename*=UTF-8''%s" % "%D0%A1%D1%82%D1%80%D1%83%D0%BA%D1%82%D1%83%D1%80%D0%B0_%D0%B4%D0%BB%D1%8F_%D0%98%D0%98.md")
        h.send_header("Content-Length", str(len(b)))
        h.send_header("Cache-Control", "no-store")
        h.end_headers()
        h.wfile.write(b)
    else:
        return False
    return True


def post(r, j, h):
    """True – ответили; False – не наш адрес."""
    import storage25_api  # 2.5.0: разбор хранилищ
    if r == "structure/proposals/plan":
        import structure_proposals as SPR
        folders = [str(f).strip("/") for f in (j.get("folders") or []) if str(f).strip("/")]
        new = SPR.write_planned(os.path.join(DATA, "planned_folders.txt"), folders)
        h._json({"ok": True, "added": new})
        return True
    if storage25_api.post(r, j, h):
        return True
    try:
        if r == "groups/run":
            h._json(groups_run(j))
        elif r in ("groups/accept", "groups/reject"):
            import group_pass as G
            import app_api
            if r == "groups/accept":
                h._json(G.accept(j.get("id"), j.get("keys") or None, exec_now=app_api.settings().get("exec_now", True) is not False))
            else:
                h._json(G.reject(j.get("id"), j.get("keys") or None))
        elif r in ("storages/add", "storages/update", "storages/remove", "storages/scan", "storages/projects/save"):
            if _remote(h):  # какие папки компьютера подключать – решается только на самом компьютере
                h._json({"ok": False, "error": "хранилища подключаются только на компьютере с программой"})
                return True
            import storages as ST
            if r == "storages/projects/save":
                h._json({"ok": True, "projects": ST.save_projects(j.get("projects"))})
            elif r == "storages/add":
                new = ST.add(j)
                storage_scan_bg(new["id"])
                h._json({"ok": True, "storage": new})
            elif r == "storages/update":
                st = ST.update(j.get("id"), j)
                if "path" in j:
                    storage_scan_bg(st["id"])
                _regen()
                h._json({"ok": True, "storage": st})
            elif r == "storages/remove":
                res = ST.remove(j.get("id"))
                _regen()
                h._json(res)
            else:
                for s in ST.load():
                    if not j.get("id") or s["id"] == j["id"]:
                        storage_scan_bg(s["id"])
                h._json({"ok": True})
        elif r == "structure/refresh":
            import ai_structure
            h._json(ai_structure.regenerate(scan=True, force=True))
        elif r in ("schedule/skip", "schedule/unskip"):
            import scheduled_pass as SP
            import app_api
            if r == "schedule/skip":
                d = SP.set_skip()
                h._json({"ok": True, "skip_until": d})
            else:
                SP.clear_skip()
                h._json({"ok": True, "skip_until": ""})
            app_api._sched["sig"] = None
        elif r == "lessons/embed":
            h._json(embed_lessons())
        else:
            return False
    except (ValueError, OSError) as e:
        h._json({"ok": False, "error": str(e)})
    return True
