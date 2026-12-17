"""«Структура, которую видит ИИ» (с 2.4.0): дерево папок так, как оно подаётся модели при разборе, с числом файлов и отметками.

Что показывает:
  * текст FULL_TREE – ровно то, что step8_decide.full_tree кладёт в задание модели (устроенные папки отдела + папки других дисков
    + блок подключённых хранилищ «только для сведения»);
  * дерево со счётчиками из индекса файлов (index.csv) и сканов хранилищ (storages.py): сколько файлов в папке и внутри,
    какие папки «устроенные», а какие – «неразобранные» («разобрать», «перенести», «неразобр…» – как в step8_decide.UNSORTED),
    какие из них модель видит как места назначения.
Файл DATA/structure_for_ai.md (Markdown, читается и людьми) перегенерируется сам: при запуске разбора (step8_decide, плановая обработка),
при изменении списка хранилищ, при открытии страницы, если индекс или хранилища изменились, и по кнопке.
Ничего не читает с Диска, кроме списка папок (так же, как step8_decide), и ничего не меняет.
"""
import collections, datetime, hashlib, json, os, re, time

import common
import storages
from common import DATA

OUT = os.path.join(DATA, "structure_for_ai.md")
SIG = os.path.join(DATA, "structure_for_ai.sig")
UNSORTED = re.compile(r"разобрать|перенести|неразобр", re.I)
_cache = {"t": 0, "other": None}


def _other(force=False, ttl=300):
    """Папки других дисков, как их видит модель; обход Диска – не чаще раза в ttl секунд."""
    import step8_decide as S8
    if force or _cache["other"] is None or time.time() - _cache["t"] > ttl:
        try:
            _cache.update(t=time.time(), other=S8.other_drives())
        except OSError:
            _cache.update(t=time.time(), other={})
    return _cache["other"]


def model_text(rows=None, force=False):
    """Текст, который уйдёт модели как дерево папок (при FULL_TREE=1)."""
    import step8_decide as S8
    rows = common.load_index() if rows is None else rows
    info, _ = S8.folder_tree(rows)
    return S8.full_tree(info, _other(force)), info


def _sig():
    names = [os.path.join(DATA, "index.csv"), os.path.join(DATA, "app_settings.json"), os.path.join(DATA, "folder_renames.json"),
             os.path.join(DATA, "planned_folders.txt")]
    h = hashlib.sha1()
    for f in names:
        try:
            h.update(("%s:%s:%s;" % (os.path.basename(f), os.path.getmtime(f), os.path.getsize(f))).encode())
        except OSError:
            h.update(b"-;")
    if os.path.isdir(storages.SCAN_DIR):
        for f in sorted(os.listdir(storages.SCAN_DIR)):
            if f.endswith(".json"):
                fp = os.path.join(storages.SCAN_DIR, f)
                h.update(("%s:%s;" % (f, os.path.getmtime(fp))).encode())
    return h.hexdigest()


def nodes(rows):
    """Плоский список папок с числом файлов: [{path, depth, files, direct, unsorted, pending, in_model, kind, source}]."""
    import step8_decide as S8
    info, _ = S8.folder_tree(rows)
    other = _other()
    total, direct = collections.Counter(), collections.Counter()
    for r in rows:
        parts = [x for x in (r.get("folder") or "").strip("/").split("/") if x]
        key = [r.get("root") or ""] + parts
        direct["/".join(key)] += 1
        for L in range(1, len(key) + 1):
            total["/".join(key[:L])] += 1
    out = {}
    main = next((r["root"] for r in rows if (r.get("root") or "").startswith("Основной архив")), "")
    for path, t in total.items():
        parts = path.split("/")
        own_unsorted = bool(UNSORTED.search(parts[-1])) if len(parts) > 1 else False
        in_model = False
        if len(parts) > 1:
            if parts[0] == main:
                in_model = "/".join(parts[1:]) in info
            else:
                in_model = path in other
        out[path] = {"path": path, "depth": len(parts) - 1, "files": t, "direct": direct.get(path, 0), "unsorted": own_unsorted,
                     "pending": 0, "in_model": in_model, "kind": "drive", "source": parts[0]}
    for path, n in other.items():   # папки есть на Диске, но в индексе пусты
        out.setdefault(path, {"path": path, "depth": path.count("/"), "files": n, "direct": n, "unsorted": False, "pending": 0,
                              "in_model": True, "kind": "drive", "source": path.split("/")[0]})
    for path in list(out):         # «ожидает разбора»: файлы в неразобранных папках внутри этой ветки
        n = out[path]
        if n["unsorted"]:
            for L in range(1, path.count("/") + 2):
                anc = "/".join(path.split("/")[:L])
                if anc in out:
                    out[anc]["pending"] += n["direct"]
    for st in storages.load():
        i = storages.scan_info(st["id"])
        if not i or i.get("error"):
            out["Хранилище: " + st["name"]] = {"path": "Хранилище: " + st["name"], "depth": 0, "files": 0, "direct": 0, "unsorted": False, "pending": 0,
                                              "in_model": False, "kind": "storage", "source": st["name"], "role": st["role"], "note": i.get("error") or "ещё не просканировано",
                                              "on": st["enabled"], "in_structure": st["in_structure"]}
            continue
        root = "Хранилище: " + st["name"]
        out[root] = {"path": root, "depth": 0, "files": i["files"], "direct": (i["folders"].get("", [0, 0])[1] if i.get("folders") else 0), "unsorted": False,
                     "pending": 0, "in_model": bool(st["enabled"] and st["in_structure"]), "kind": "storage", "source": st["name"], "role": st["role"],
                     "on": st["enabled"], "in_structure": st["in_structure"], "project": st.get("project") or ""}
        for rel, (t, d) in i.get("folders", {}).items():
            path = root + "/" + rel
            out[path] = {"path": path, "depth": rel.count("/") + 1, "files": t, "direct": d, "unsorted": bool(UNSORTED.search(rel.rsplit("/", 1)[-1])),
                         "pending": 0, "in_model": bool(st["enabled"] and st["in_structure"] and rel.count("/") + 1 <= 3), "kind": "storage",
                         "source": st["name"]}
    return sorted(out.values(), key=lambda n: n["path"].casefold())


def _md(rows, ns, mtext, st_over, now):
    L = ["# Структура папок, которую видит ИИ", "",
         "Обновлено: %s (по Минску). Файл создаёт программа «Архивариус» сама: при запуске разбора, при изменении хранилищ и по кнопке на странице «Структура»." % now, ""]
    L += ["## Что входит", ""]
    for s in st_over:
        if s.get("builtin"):
            L.append("- %s (Google Диск) – %s" % (s["name"], s["role"]))
        else:
            L.append("- %s – %s, %s; %s; файлов: %s; путь: %s" % (s["name"], s["role"], "включено" if s["enabled"] else "выключено",
                                                              "в структуре ИИ" if s["in_structure"] else "не в структуре ИИ",
                                                              s["files"] if s.get("files") is not None else "не сканировалось", s["path"]))
    L += ["", "## Как структура подаётся модели", "",
          "Это текст, который модель получает в задании по файлу (папки, куда можно переносить). Пути копируются дословно.", "", "```text", mtext.rstrip(), "```", ""]
    L += ["## Дерево с числом файлов", "",
          "Условные обозначения: (N) – файлов в папке и внутри; ⏳ – неразобранная папка («разобрать», «перенести»…), в скобках сколько файлов в неразобранных папках внутри; "
          "✓ модель видит папку как место назначения; ○ не видит (неразобранная, карантин или слишком глубоко).", ""]
    for n in ns:
        if n["depth"] > 6:
            continue
        mark = "⏳ " if n["unsorted"] else ""
        extra = " ; неразобранных внутри: %d" % n["pending"] if n["pending"] and not n["unsorted"] else ""
        L.append("%s- %s%s (%d)%s %s" % ("  " * n["depth"], mark, n["path"].rsplit("/", 1)[-1] if n["depth"] else "**" + n["path"] + "**", n["files"], extra,
                                          "✓" if n["in_model"] else "○"))
    return "\n".join(L) + "\n"


def regenerate(scan=False, rows=None, mtext=None, force=False):
    """Пересоздать DATA/structure_for_ai.md. scan=True – сначала обновить снимки хранилищ (если устарели). Возвращает сводку."""
    t0 = time.time()
    rows = common.load_index() if rows is None else rows
    if scan:
        storages.ensure_scans(max_age_sec=900 if not force else 0, force=force)
    if mtext is None:
        mtext, _ = model_text(rows, force)
    ns = nodes(rows)
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    text = _md(rows, ns, mtext, storages.overview(), now)
    tmp = OUT + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(tmp, OUT)
    open(SIG, "w").write(_sig())
    return {"ok": True, "file": OUT, "folders": len(ns), "model_chars": len(mtext), "model_tokens": round(len(mtext) / 3.2),
            "generated": now, "seconds": round(time.time() - t0, 1)}


def ensure_fresh():
    """Файл актуален? Нет – пересоздать (без обхода хранилищ: их снимки обновляет «Пересканировать» или плановый запуск)."""
    try:
        if os.path.exists(OUT) and open(SIG).read() == _sig():
            return False
    except OSError:
        pass
    regenerate()
    return True


def view(refresh=False):
    """Для страницы «Структура»."""
    rows = common.load_index()
    if refresh:
        r = regenerate(scan=True, rows=rows, force=True)
    else:
        ensure_fresh()
        r = None
    mt, _ = model_text(rows)
    ns = nodes(rows)
    over = storages.overview()
    gen = ""
    try:
        gen = datetime.datetime.fromtimestamp(os.path.getmtime(OUT)).strftime("%Y-%m-%d %H:%M")
    except OSError:
        pass
    return {"nodes": ns, "storages": over, "generated": gen, "model_chars": len(mt), "model_tokens": round(len(mt) / 3.2),
            "totals": {"files": sum(n["files"] for n in ns if n["depth"] == 0 and n["kind"] == "drive"), "folders": len(ns),
                       "unsorted_files": sum(n["direct"] for n in ns if n["unsorted"] and n["kind"] == "drive")},
            "refreshed": r, "download": "/api/app/structure/download"}


def text():
    return model_text()[0]
