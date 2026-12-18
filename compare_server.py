"""Таблица одобрения переносов, версия 2. Локальная страница http://localhost:8766 (данные никуда не уходят).

Порядок работы – вкладки-шаги: 1 Сначала эти (трудные) -> 2 Группы -> 3 Уверенные -> 4 Другие проекты ->
5 Проверка файлов -> 7 Фото (картинки из «Разобрать», step13_images.py -> decide_images.jsonl, шаг 'photo') -> 6 План. Каждое решение сразу дописывается в DATA/decisions.jsonl в формате, который
читает step9_plan.py: {key, decision: move|leave|defer|quarantine|undo, to, new_name, mkdir, choice, from_model, edited}.
choice: gemma|qwen|haiku|recheck|final|manual|group|similar|fix_name.
Ручные правки дополнительно идут в DATA/user_examples.jsonl (позже – примеры для моделей).
«Разобрать заново» ставит файл в DATA/recheck_queue.txt; его обрабатывает recheck_worker.py (сервер запускает его сам).
Переносов страница не выполняет: только решения и план (step9_plan.py).
Запуск:  python compare_server.py     (страница читается заново при каждом запросе – правки видны без перезапуска)
Прежняя версия: compare_server.py.bak-v1, compare_page.html.bak-v1.
"""
import csv, ctypes, datetime, difflib, glob, json, os, re, subprocess, sys, threading, time, unicodedata
import urllib.parse
import step8_decide as S8
import file_kinds
import private_api  # вкладка «Частный разбор», живой список папок
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from common import DATA, MOUNT, load_index, remap_folder
from step9_plan import bulk_days, clean_name

PORT = int(os.environ.get("ARH_PORT", 8766))  # песочница: ARH_PORT=8767
HERE = os.path.dirname(os.path.abspath(__file__))
DEC = os.path.join(DATA, "decisions.jsonl")
EXAMPLES = os.path.join(DATA, "user_examples.jsonl")
QUEUE = os.path.join(DATA, "recheck_queue.txt")
THUMBS = os.path.join(DATA, "thumbs")
MO_NAMES = ("Основной архив", "Основной архив")
IMG_EXT = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".tif", ".tiff", ".heic"}
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
lock = threading.Lock()         # запись в decisions.jsonl, user_examples.jsonl и очередь
build_lock = threading.RLock()  # сборка кэшей
csv.field_size_limit(2 ** 31 - 1)

CHECK_LABEL = {"broken": "файл не открывается", "ext_mismatch": "расширение не совпадает с содержимым", "archive": "архив",
               "photo_dup": "повтор фото", "mojibake": "кракозябры в имени", "long_path": "слишком длинный путь",
               "big_pdf": "очень большой PDF", "empty": "пустой файл"}


# ---------- чтение файлов с кэшем по времени изменения ----------
_fcache = {}


def _sig(p):
    try:
        st = os.stat(p)
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def jl(name):
    """{key: запись} из DATA/name (последняя строка по ключу главная). Перечитывается, только если файл изменился."""
    p = name if os.path.isabs(name) else os.path.join(DATA, name)
    s = _sig(p)
    c = _fcache.get(p)
    if c and c[0] == s:
        return c[1]
    out = {}
    if s:
        with open(p, encoding="utf-8-sig") as f:
            for l in f:
                try:
                    j = json.loads(l)
                except ValueError:
                    continue  # строка ещё дописывается
                if isinstance(j, dict) and j.get("key"):
                    out[j["key"]] = j
    _fcache[p] = (s, out)
    return out


def jl_list(name):
    """Все строки файла списком (checks.jsonl: у ключа может быть несколько проблем)."""
    p = os.path.join(DATA, name)
    s = _sig(p)
    c = _fcache.get(("list", p))
    if c and c[0] == s:
        return c[1]
    out = []
    if s:
        for l in open(p, encoding="utf-8-sig"):
            try:
                j = json.loads(l)
                if isinstance(j, dict) and j.get("key"):
                    out.append(j)
            except ValueError:
                pass
    _fcache[("list", p)] = (s, out)
    return out


def source_files():
    names = ["decide_gemma.jsonl", "decide.jsonl", "decide_q.jsonl", "review.jsonl", "verify.jsonl", "mm_knn.jsonl",
             "mm_imgcheck.jsonl", "checks.jsonl", "decide_recheck.jsonl", "decide_sched.jsonl", "decide_images.jsonl"]
    fs = [os.path.join(DATA, n) for n in names]
    fs += sorted(glob.glob(os.path.join(DATA, "haiku", "out_*.jsonl")))
    for d in ("sonnet_eval", "sonnet_eval2"):
        fs += sorted(glob.glob(os.path.join(DATA, d, "answers_*.jsonl"))) + [os.path.join(DATA, d, "manifest.json")]
    return fs


# ---------- то, что читается один раз за запуск ----------
_static = {}


def static():
    """Индекс, дни массовой загрузки, kNN из proposals.csv, известные папки, имена файлов по папкам."""
    if _static:
        return _static
    with build_lock:
        if _static:
            return _static
        rows = load_index()
        idx = {r["key"]: r for r in rows}
        by_folder, by_name = {}, {}
        for r in rows:
            full = (r["root"] + "/" + r["folder"].strip("/")).strip("/")
            by_folder.setdefault(full, []).append(r["name"])
            by_name[(r["folder"].strip("/"), r["name"])] = r["key"]
        props = {}
        pp = os.path.join(DATA, "proposals.csv")
        if os.path.exists(pp):
            for p in csv.DictReader(open(pp, encoding="utf-8-sig")):
                props[p["key"]] = {"cands": p.get("cands") or "[]", "neighbors": p.get("neighbors") or ""}
        known = set(S8.folder_tree(rows)[1]) | set(S8.other_drives())
        pf = os.path.join(DATA, "planned_folders.txt")  # папки по указанию владелец: ещё не созданы, но предлагаются в таблице
        if os.path.exists(pf):
            known |= {l.strip() for l in open(pf, encoding="utf-8") if l.strip()}
        _static.update(rows=rows, idx=idx, bulk=bulk_days(idx), props=props, known=known, by_folder=by_folder, by_name=by_name)
    return _static


def place(folder, root):
    """Куда переносить: путь на другом диске («Диск/путь») или внутри диска файла."""
    tf = (folder or "").strip().strip("/")
    if not tf:
        return ""
    head = tf.split("/")[0]
    return tf if head != root and os.path.isdir(os.path.join(MOUNT, head)) else root + "/" + tf


def is_known(folder):
    k = static()["known"]
    f = (folder or "").strip().strip("/")
    live = private_api.live_known()
    return S8.trim(f) in k or f in k or S8.trim(f) in live or f in live


def norm_folder(f):
    return S8.trim((f or "").strip().strip("/")).lower().replace("ё", "е")


# ---------- источники ----------
def sonnet():
    out = {}
    for d in ("sonnet_eval", "sonnet_eval2"):
        mp = os.path.join(DATA, d, "manifest.json")
        if not os.path.exists(mp):
            continue
        man = {m["file"]: m["key"] for m in json.load(open(mp, encoding="utf-8"))}
        for p in glob.glob(os.path.join(DATA, d, "answers_*.jsonl")):
            for l in open(p, encoding="utf-8-sig"):
                try:
                    j = json.loads(l)
                    out[man[j["file"]]] = j
                except (ValueError, KeyError):
                    pass
    return out


def cloud():
    """Ответы облачной модели (Sonnet, средний уровень рассуждения, 12.12.2026) по трудным файлам: DATA/sonnet_run/out_*.jsonl."""
    out = {}
    for p in sorted(glob.glob(os.path.join(DATA, "sonnet_run", "out_*.jsonl"))):
        for k, j in jl(p).items():
            fa = j.get("facts") or {}
            d = fa.get("direction", "")
            f = {"doc_type": fa.get("doc_type", ""), "date": fa.get("date", ""), "number": fa.get("number", ""),
                 "subject": fa.get("subject", ""), "direction": d, "belongs_to": fa.get("owner", ""),
                 "correspondent": fa.get("addressee" if d == "Исх" else "author", "") if d in ("Исх", "Вх") else "",
                 "target_folder": j.get("target_folder", ""), "new_folder": j.get("target_folder", "") if j.get("new_folder") else "",
                 "confidence_pct": j.get("confidence_pct"),
                 "reasoning": (j.get("why", "") + ("; сомнения: " + "; ".join(j["doubts"]) if j.get("doubts") else ""))}
            out[k] = {"final": f, "new_name": j.get("new_name", "")}
    return out


def haiku():
    out = {}
    for p in sorted(glob.glob(os.path.join(DATA, "haiku", "out_*.jsonl"))):
        out.update(jl(p))
    return out


def knn_cands(k, r):
    """[(папка в виде для формы, балл 0..1, источник)] из proposals.csv и mm_knn.jsonl."""
    raw = []
    p = static()["props"].get(k)
    if p:
        try:
            raw += [(c, s, "соседи по тексту") for c, s in json.loads(p["cands"])]
        except (ValueError, TypeError):
            pass
    m = jl("mm_knn.jsonl").get(k)
    if m:
        try:
            raw += [(c, s, "соседи по картинке") for c, s in m.get("cands") or []]
        except (ValueError, TypeError):
            pass
    res = []
    for c, s, src in raw:
        c = (c or "").strip("/")
        if c.startswith(r["root"] + "/"):
            c = c.split("/", 1)[1]  # внутри своего диска – без имени диска
        try:
            res.append((c, float(s), src))
        except (TypeError, ValueError):
            pass
    return res


def emb_score(k, r, folder):
    """0-100: сходство папки с папками ближайших по смыслу файлов (kNN). None – соседей нет."""
    if not folder:
        return None
    tf = norm_folder(folder)
    best, any_ = 0.0, False
    for c, sim, _ in knn_cands(k, r):
        any_ = True
        c = norm_folder(c)
        if c == tf or c.startswith(tf + "/") or tf.startswith(c + "/"):
            best = max(best, sim)
    return round(best * 100) if any_ else None


PCT = {"high": 85, "medium": 55, "low": 25}


def variant(d, r, bulk, k):
    f = d.get("final") or {}
    tf = remap_folder((f.get("target_folder") or f.get("new_folder") or "").strip().strip("/"))
    exact = isinstance(f.get("confidence_pct"), int)
    v = {"name": clean_name(d.get("new_name") or "", r, bulk), "folder": tf,
         "new": bool(f.get("new_folder")) and not f.get("target_folder"),
         "belongs": f.get("belongs_to") or "", "type": f.get("doc_type") or "", "auto": bool(d.get("auto")),
         "pct": f.get("confidence_pct") if exact else PCT.get(f.get("confidence")), "pct_exact": exact,
         "alt": (f.get("alt_folder") or "").strip("/"), "why": (f.get("reasoning") or "")[:300]}
    v["emb"] = emb_score(k, r, tf)
    if d.get("error"):
        v["error"] = str(d["error"])[:200]
    return v


def is_other(belongs):
    return bool(belongs) and belongs not in MO_NAMES and belongs != "неясно"


def recheck_answers():
    """Варианты «повтор»: ответы повторного разбора по кнопке (decide_recheck.jsonl) и плановой обработки (decide_sched.jsonl).
    По ключу берётся более поздний (по ts; без ts – ответ по кнопке)."""
    rc, sc = jl("decide_recheck.jsonl"), jl("decide_sched.jsonl")
    if not sc:
        return rc
    out = dict(rc)
    for k, v in sc.items():
        o = out.get(k)
        if not o or (v.get("ts") or "") >= (o.get("ts") or ""):
            out[k] = v
    return out


# ---------- сборка строк ----------
_items = {"sig": None, "data": None, "by_key": {}}


def build_items():
    st = static()
    idx, bulk = st["idx"], st["bulk"]
    g = jl("decide_gemma.jsonl") or jl("decide.jsonl")  # ответы gemma до слияния с qwen
    fin = jl("decide.jsonl")                             # итог, по которому работает step9_plan
    q, s, hk, cl = jl("decide_q.jsonl"), sonnet(), haiku(), cloud()
    rv, vf, img, rc = jl("review.jsonl"), jl("verify.jsonl"), jl("mm_imgcheck.jsonl"), recheck_answers()
    checks = {}
    for c in jl_list("checks.jsonl"):
        checks.setdefault(c["key"], []).append(c)
    out = []
    sched_new = {k: v for k, v in jl("decide_sched.jsonl").items() if k not in g and k not in fin and v.get("final")}  # файлы, впервые разобранные плановой обработкой
    for k in dict.fromkeys(list(g) + list(fin) + list(sched_new)):
        if k not in idx:
            continue
        r = idx[k]
        d = g.get(k) or {}
        F = fin.get(k) or d or sched_new.get(k) or {}
        it = {"key": k, "id": r["id"], "name": r["name"], "root": r["root"], "folder": r["folder"],
              "ext": os.path.splitext(r["name"])[1].lower(), "kind": file_kinds.kind(r["name"], r["folder"]),
              "gemma": variant(d, r, bulk, k) if d and not d.get("second_opinion") and (d.get("final") or d.get("error")) else None,
              "qwen": variant(q[k], r, bulk, k) if k in q and q[k].get("final") else None,
              "haiku": None, "recheck": None, "sonnet": None, "cloud": None,
              "final": variant(F, r, bulk, k) if F.get("final") else None}
        if k in hk:
            try:
                h = {"final": hk[k], "new_name": S8.propose_name(hk[k], r["name"], modified=r.get("modified", ""))}
                it["haiku"] = variant(h, r, bulk, k)
            except Exception:
                pass
        if k in cl:
            try:
                h = dict(cl[k])
                h["new_name"] = h["new_name"] or S8.propose_name(h["final"], r["name"], modified=r.get("modified", ""))
                it["cloud"] = variant(h, r, bulk, k)
            except Exception:
                pass
        if k in rc and (rc[k].get("final") or rc[k].get("error")):
            it["recheck"] = variant(rc[k], r, bulk, k)
        if k in s:
            sj = s[k]
            it["sonnet"] = {"folder": (sj.get("target_folder") or sj.get("new_folder") or "").strip("/"),
                            "belongs": sj.get("belongs_to", ""), "type": sj.get("doc_type", ""), "why": (sj.get("reasoning") or "")[:300]}
        ff = F.get("final") or {}
        belongs = ff.get("belongs_to") or ""
        auto = bool(F.get("auto"))
        rvk, vfk = rv.get(k, {}), vf.get(k, {})
        flags = []
        if not ff:
            flags.append("модель не дала ответа")
        if belongs == "неясно":
            flags.append("непонятно, чей это документ")
        if ff and not auto and ff.get("confidence") == "low":  # «средняя» уверенность без других причин – не трудный случай, идёт в группы
            flags.append("модель не уверена (низкая уверенность)")
        vs = [v for v in (it["gemma"], it["qwen"], it["haiku"]) if v and v["folder"]]
        if len({norm_folder(v["folder"]) for v in vs}) > 1:
            flags.append("модели предлагают разные папки")
        # замечания только о цитатах (нет дословной цитаты для типа/даты) – мягкие: файл идёт в «группы», а не в «трудные»
        hardbad = [b for b in (F.get("bad_final") or []) if not any(w in b for w in ("без цитаты", "не подтвержд"))]
        if hardbad:
            flags.append("замечания: " + "; ".join(hardbad)[:160])
        if rvk.get("verdict") == "move":
            flags.append("сверка по папке: лучше в «%s»" % (rvk.get("to") or "?") + (" – " + rvk["note"][:120] if rvk.get("note") else ""))
        elif rvk.get("verdict") == "human":
            flags.append("сверка по папке: нужен человек" + (" – " + rvk["note"][:120] if rvk.get("note") else ""))
        if vfk and vfk.get("ok") is False:
            flags.append("непохож на соседей по смыслу" + (": " + "; ".join(vfk.get("problems") or [])[:120] if vfk.get("problems") else ""))
        for c in checks.get(k, []):
            if c.get("kind") != "photo_dup":
                flags.append("проверка файла: " + CHECK_LABEL.get(c.get("kind"), str(c.get("kind"))))
        im = img.get(k)
        if im and im.get("mismatch"):
            flags.append("картинка не похожа на имя")
        it["review"] = {"verdict": rvk.get("verdict"), "to": rvk.get("to"), "note": rvk.get("note")} if rvk else None
        it["verify"] = {"ok": vfk.get("ok"), "emb": vfk.get("emb")} if vfk else None
        it["flags"], it["auto"], it["belongs"] = flags, auto, belongs
        # «как понят документ» для страницы /desk: факты и дословные цитаты-доказательства
        it["facts"] = {k: v for k, v in (("Тип", ff.get("doc_type")), ("Дата", ff.get("name_date")), ("Номер", ff.get("number")),
                                         ("Корреспондент", ff.get("correspondent")), ("Чей", belongs), ("Направление", ff.get("direction"))) if v}
        it["ev"] = {k: str(v)[:200] for k, v in (ff.get("evidence") or {}).items() if v}
        will_auto = auto and rvk.get("verdict") == "keep" and bool(vfk.get("ok") or F.get("second_opinion"))  # как в step9_plan
        # слабые причины (сверка по папке, сходство с соседями) – отдельный, менее срочный шаг; сильные – «трудные»
        weak = [f for f in flags if f.startswith(("сверка по папке", "непохож на соседей"))]
        it["step"] = "other" if is_other(belongs) else "hard" if len(flags) > len(weak) else "review" if flags else "auto" if will_auto else "group"
        pct = (it["final"] or {}).get("pct")
        it["risk"] = [0 if belongs == "неясно" or not ff else 1, pct if pct is not None else 50, -len(flags)]
        # рекомендуемый вариант: повтор, иначе большинство моделей по папке (при равенстве – совпадающий с итогом)
        rec = None
        if it["recheck"] and it["recheck"].get("folder"):
            rec = "recheck"
        else:
            votes = {}
            for m in ("gemma", "qwen", "haiku"):
                if it[m] and it[m]["folder"]:
                    votes.setdefault(norm_folder(it[m]["folder"]), []).append(m)
            if votes:
                top = max(len(v) for v in votes.values())
                fn = norm_folder((it["final"] or {}).get("folder"))
                best = [v for v in votes.values() if len(v) == top]
                rec = next((v for v in best if norm_folder(it[v[0]]["folder"]) == fn), best[0])[0]
        it["rec"] = rec
        out.append(it)
    out += photo_items({i["key"] for i in out}, idx, img)
    out.sort(key=lambda x: (x["risk"], x["folder"], x["name"]))
    return out


# ---------- вкладка «⑦ Фото»: картинки, разобранные step13_images.py (decide_images.jsonl) ----------
def photo_variant(d, r, k, adj=None):
    """adj – поправка photo_days.adjust (согласование по дню съёмки, имя ГГГГ-ММ-ДД_Что-Происходит); исходное предложение модели – в orig."""
    tf0 = (d.get("target_folder") or d.get("new_folder") or "").strip().strip("/")
    tf = remap_folder(adj["folder"] if adj else tf0)
    pc = adj["pct"] if adj else d.get("confidence_pct")
    belongs = d.get("belongs_to") or ""
    if adj and tf != S8.trim(tf0):  # папка сменилась – проект по пути
        belongs = S8.fix_belongs({"target_folder": tf, "belongs_to": "Основной архив"})["belongs_to"]
    v = {"name": (adj["name"] if adj else d.get("new_name")) or "", "folder": tf, "new": not is_known(tf) if tf else False,
         "belongs": belongs, "type": d.get("doc_type") or "", "auto": False,
         "orig_name": d.get("new_name") or "", "orig_folder": tf0, "orig_pct": d.get("confidence_pct"),
         "day": (adj or {}).get("day", ""), "level": (adj or {}).get("level", ""),
         "pct": pc if isinstance(pc, int) else None, "pct_exact": True, "alt": "",
         "why": ((d.get("seen") or "") + (" | " if d.get("seen") and d.get("reasoning") else "") + (d.get("reasoning") or ""))[:600],
         "seen": d.get("seen") or "", "reason": d.get("reasoning") or "", "nwhy": d.get("neighbors_why") or "",
         "junk": bool(d.get("is_junk")), "event": d.get("event") or "", "date": d.get("date") or "",
         "date_src": d.get("date_source") or ""}
    v["emb"] = emb_score(k, r, tf)
    if d.get("error"):
        v["error"] = str(d.get("skipped") or d["error"])[:200]
    return v


def photo_items(have, idx, img):
    import photo_days
    out = []
    recs = jl("decide_images.jsonl")
    try:
        adjs = photo_days.adjust(recs, idx, static()["known"])
    except Exception as e:
        print("photo_days:", e)
        adjs = {}
    for k, d in recs.items():
        if k in have or k not in idx:  # файл уже есть в разборе документов – там и решается
            continue
        r = idx[k]
        a = adjs.get(k)
        v = photo_variant(d, r, k, a)
        flags = list(a["flags"]) if a else []
        flags += list(d.get("bad") or [])
        # папка выбрана только по соседям, а сходство с ними низкое – уверенность не выше 60 (отзыв владелец 09.12)
        if v["pct"] is not None and v["emb"] is not None and v["emb"] < 30 and v.get("level") not in ("date", "year") and v["pct"] > 60:
            v["pct"] = 60
            flags.append("низкое сходство с соседями – уверенность снижена до 60%")
        if d.get("error"):
            flags.append("модель не дала ответа: " + v["error"][:120])
        if v["junk"]:
            flags.append("модель считает мусором – проверьте и отправьте в карантин")
        if v["belongs"] == "неясно":
            flags.append("непонятно, чей это файл")
        im = img.get(k)
        if im and im.get("mismatch"):
            flags.append("картинка не похожа на имя")
        pct = v["pct"]
        out.append({"key": k, "id": r["id"], "name": r["name"], "root": r["root"], "folder": r["folder"],
                    "ext": os.path.splitext(r["name"])[1].lower(), "gemma": v, "qwen": None, "haiku": None, "recheck": None,
                    "sonnet": None, "final": v, "review": None, "verify": None, "flags": flags, "auto": False,
                    "belongs": v["belongs"], "step": "photo", "rec": "gemma",
                    "risk": [0 if d.get("error") else 1, pct if pct is not None else 50, -len(flags)],
                    "photo": {"size": int(d.get("size") or r.get("size") or 0), "width": d.get("width"), "height": d.get("height"),
                              "model": d.get("model") or "", "sec": d.get("sec"), "exif": d.get("exif_date") or ""}})
    return out


def items():
    sig = tuple(_sig(p) for p in source_files())
    if _items["sig"] != sig or _items["data"] is None:
        with build_lock:
            if _items["sig"] != sig or _items["data"] is None:
                data = build_items()
                import names_tidy  # повторы типа/года/организации в предложенных именах (09.12.2026)
                for it in data:
                    for w in ("gemma", "qwen", "haiku", "recheck", "final"):
                        v = it.get(w)
                        if isinstance(v, dict) and v.get("name"):
                            t = names_tidy.tidy(v["name"])
                            if t != v["name"]:
                                v["name_raw"], v["name"] = v["name"], t
                _items.update(data=data, by_key={i["key"]: i for i in data}, sig=sig)
    return _items["data"]


def item(k):
    items()
    return _items["by_key"].get(k)


def decisions():
    return jl("decisions.jsonl")


def checks_view():
    """Строки вкладки «Проверка файлов» (checks.jsonl от step12_checks.py; пока его нет – пусто)."""
    idx = static()["idx"]
    rows = []
    for c in jl_list("checks.jsonl"):
        r = idx.get(c["key"])
        if not r:
            continue
        rows.append({"key": c["key"], "id": r["id"], "name": r["name"], "root": r["root"], "folder": r["folder"],
                     "kind": c.get("kind"), "label": CHECK_LABEL.get(c.get("kind"), c.get("kind")),
                     "detail": str(c.get("detail") or ""), "group": c.get("group"), "keep": bool(c.get("keep")),
                     "fix_name": c.get("fix_name") or "", "ext": os.path.splitext(r["name"])[1].lower(), "size": int(r.get("size") or 0)})
    return rows


# ---------- запись решений ----------
def text_head(r, n=300):
    tp = os.path.join(DATA, "text", r["id"] + ".txt")
    try:
        return open(tp, encoding="utf-8", errors="replace").read()[:n] if os.path.exists(tp) else ""
    except OSError:
        return ""


def make_rec(j, r):
    rec = {"key": j["key"], "decision": j["decision"], "ts": datetime.datetime.now().isoformat(timespec="seconds")}
    if j["decision"] == "rename":  # имя принято, место решается позже: файл переименовывается там, где лежит, и остаётся в разборе
        rec.update(choice="fix_name", from_model=j.get("from"), edited=bool(j.get("edited")),
                   to=(r["root"] + "/" + r["folder"].strip("/")).strip("/"), new_name=(j.get("new_name") or "").strip(), mkdir=False)
    elif j["decision"] == "move":
        if j.get("rename_only"):  # только исправить имя, файл остаётся на месте
            rec.update(choice=j.get("choice") or "fix_name", from_model=j.get("from"), edited=False,
                       to=(r["root"] + "/" + r["folder"].strip("/")).strip("/"), new_name=j.get("new_name", ""), mkdir=False)
        else:
            folder = (j.get("folder") or "").strip().strip("/")
            rec.update(choice=j.get("choice"), from_model=j.get("from"), edited=bool(j.get("edited")), to=place(folder, r["root"]),
                       new_name=(j.get("new_name") or "").strip(), mkdir=not is_known(folder))
    elif j.get("choice"):
        rec["choice"] = j["choice"]
    return rec


def example(j, r, rec):
    it = item(j["key"]) or {}
    base = it.get(j.get("from") or "") or it.get("final") or {}
    return {"key": j["key"], "name": r["name"], "old_folder": r["folder"], "new_name": rec.get("new_name", ""),
            "folder": (j.get("folder") or "").strip().strip("/"), "from_model": j.get("from") or "",
            "model_folder": base.get("folder", ""), "model_name": base.get("name", ""), "choice": rec.get("choice"),
            "text_head": text_head(r)}


def pending_list():
    """Одобренные решения, которые ещё не выполнены на Диске (или выполнены по старому варианту)."""
    import live_exec
    idx, out = static()["idx"], []
    for k, d in decisions().items():
        r = idx.get(k)
        if not r or d["decision"] not in ("move", "quarantine"):
            continue
        try:
            if not live_exec.pending(d, r):
                continue
            t = live_exec.target(d, r)
        except Exception as e:
            t = "ошибка: %s" % e
        rel = os.path.relpath(t, MOUNT).replace(os.sep, "/") if t and t.startswith(MOUNT) else t
        parts = rel.split("/")
        i = 1  # первая несуществующая папка: новые папки верхнего уровня – повод проверить
        while i < len(parts) and os.path.isdir(os.path.join(MOUNT, *parts[:i])):
            i += 1
        newf = "/".join(parts[:i]) if i < len(parts) else ""
        top = bool(newf) and (i <= 2 or (i == 3 and parts[1] == "Документы"))
        out.append({"key": k, "name": r["name"], "op": d["decision"], "to": rel, "new_folder": newf, "top": top})
    return out


def live_apply(recs):
    """Сразу выполнить решения на Диске (live_exec.py); итог кладётся в rec["exec"]."""
    import live_exec
    idx = static()["idx"]
    for rec in recs:
        r = idx.get(rec["key"])
        if r:
            try:
                rec["exec"] = live_exec.apply(rec, r)
            except Exception as e:
                rec["exec"] = {"ok": False, "note": "%s: %s" % (type(e).__name__, e)}
            with lock:  # итог выполнения: по нему видно решения, записанные без переноса (exec_now выключен)
                with open(os.path.join(DATA, "exec_log.jsonl"), "a", encoding="utf-8") as f:
                    f.write(json.dumps({"ts": datetime.datetime.now().isoformat(timespec="seconds"), "key": rec["key"],
                                        "decision": rec.get("decision"), "ok": bool(rec["exec"].get("ok")),
                                        "note": rec["exec"].get("note", "")}, ensure_ascii=False) + "\n")


def save_decisions(lst):
    idx = static()["idx"]
    recs, exs = [], []
    for j in lst:
        r = idx.get(j.get("key"))
        if not r or j.get("decision") not in ("move", "rename", "leave", "defer", "quarantine", "undo"):
            continue
        if j["decision"] == "rename" and not (j.get("new_name") or "").strip():
            continue
        if j["decision"] == "move" and not (j.get("folder") or "").strip().strip("/") and not j.get("rename_only"):
            continue
        if j["decision"] == "move" and (j.get("folder") or "").strip().strip("/").split("/")[-1] == "_Карантин_Архивариус":
            j = {**j, "decision": "quarantine"}  # модель предложила «папку» карантина – это решение «в карантин»
        rec = make_rec(j, r)
        recs.append(rec)
        if j["decision"] == "move" and j.get("edited"):
            exs.append(example(j, r, rec))
    with lock:
        with open(DEC, "a", encoding="utf-8") as f:
            for rec in recs:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        undone = {r["key"] for r in recs if r["decision"] == "undo"}
        if undone and os.path.exists(EXAMPLES):  # отменённая правка – не пример для моделей
            lines = open(EXAMPLES, encoding="utf-8").readlines()
            keep = [l for l in lines if not any('"key": "%s"' % k in l for k in undone)]
            if len(keep) != len(lines):
                open(EXAMPLES + ".tmp", "w", encoding="utf-8").writelines(keep)
                os.replace(EXAMPLES + ".tmp", EXAMPLES)
        if exs:
            with open(EXAMPLES, "a", encoding="utf-8") as f:
                for e in exs:
                    f.write(json.dumps(e, ensure_ascii=False) + "\n")
    return recs


# ---------- кандидаты папок, образцы, похожие файлы ----------
def samples(folder, root=None):
    st = static()
    full = place(folder, root or "Основной архив")
    names = st["by_folder"].get(full, [])
    sub = len({f[len(full) + 1:].split("/")[0] for f in st["by_folder"] if full and f.startswith(full + "/")})
    return {"folder": full, "count": len(names), "names": sorted(names)[:5], "exists": is_known(folder), "subfolders": sub}


def cands(k):
    it = item(k)
    r = static()["idx"].get(k)
    if not r:
        return []
    acc = {}

    def add(folder, src, score):
        folder = (folder or "").strip().strip("/")
        if not folder:
            return
        a = acc.setdefault(norm_folder(folder), {"folder": folder, "src": [], "score": 0})
        if src not in a["src"]:
            a["src"].append(src)
        a["score"] = max(a["score"], int(score or 0))

    if it:
        for m, lb in (("recheck", "повтор"), ("gemma", "gemma"), ("qwen", "qwen"), ("haiku", "Haiku")):
            v = it.get(m)
            if v and v.get("folder"):
                add(v["folder"], lb, v.get("pct") or 50)
        if it.get("haiku") and it["haiku"].get("alt"):
            add(it["haiku"]["alt"], "Haiku, запасной", 40)
        if it.get("review") and it["review"].get("verdict") == "move" and it["review"].get("to"):
            add(it["review"]["to"], "сверка по папке", 60)
        if it.get("sonnet") and it["sonnet"].get("folder"):
            add(it["sonnet"]["folder"], "эталон Sonnet", 90)
    for c, s, src in knn_cands(k, r):
        add(c, src, round(s * 100))
    lst = sorted(acc.values(), key=lambda a: (-len(a["src"]), -a["score"]))[:6]
    for a in lst:
        a["exists"] = is_known(a["folder"])
    return lst


def similar(k, folder):
    """Похожие нерешённые: та же текущая папка и тот же совет gemma; kNN-соседи файла; файлы, у которых он сосед."""
    st = static()
    its = items()
    dec = decisions()
    me, r = item(k), st["idx"].get(k)
    if not me or not r:
        return []
    und = {i["key"]: i for i in its if i["key"] != k and (i["key"] not in dec or dec[i["key"]]["decision"] in ("undo", "defer", "rename"))}
    out = {}
    gf = norm_folder((me.get("gemma") or me.get("final") or {}).get("folder"))
    for i in und.values():
        ig = norm_folder((i.get("gemma") or i.get("final") or {}).get("folder"))
        if i["folder"] == me["folder"] and gf and ig == gf:
            out[i["key"]] = "та же папка сейчас и тот же совет gemma"
    for part in st["props"].get(k, {}).get("neighbors", "").split(" | "):
        m = re.match(r"(.*?)\s+\[(/?[^\]]*)\]\s*$", part.strip())
        if m:
            kk = st["by_name"].get((m.group(2).strip("/"), m.group(1).strip()))
            if kk in und:
                out.setdefault(kk, "ближайший по смыслу")
    mine = "%s  [/%s]" % (r["name"], r["folder"].strip("/"))
    for kk in und:
        p = st["props"].get(kk)
        if p and mine in p["neighbors"]:
            out.setdefault(kk, "этот файл – его сосед по смыслу")
    tf = norm_folder(folder)
    res = []
    for kk, why in out.items():
        i = und[kk]
        best = i.get(i.get("rec") or "") or i.get("final") or {}
        res.append({"key": kk, "name": i["name"], "folder": i["folder"], "model_folder": best.get("folder", ""),
                    "new_name": best.get("name", ""), "why": why, "same": norm_folder(best.get("folder")) == tf})
    return res[:60]


# ---------- план ----------
def _nf(s):
    s = unicodedata.normalize("NFC", s or "").lower().replace("ё", "е")
    return re.sub(r"[\W_]+", " ", s).strip()


def plan_view():
    its = items()
    dec = decisions()
    cnt = {"move": 0, "move_auto": 0, "quarantine": 0, "leave": 0, "defer": 0, "todo": 0, "rename": 0}
    newf, seen = {}, set()
    for i in its:
        seen.add(i["key"])
        d = dec.get(i["key"])
        if d and d["decision"] != "undo":
            if d["decision"] == "move":
                cnt["move"] += 1
                if d.get("mkdir"):
                    newf.setdefault(d["to"], []).append(i["name"])
            elif d["decision"] in cnt:
                cnt[d["decision"]] += 1
        elif i["step"] == "auto":
            cnt["move_auto"] += 1
            f = i["final"] or {}
            if f.get("new"):
                newf.setdefault(place(f["folder"], i["root"]), []).append(i["name"])
        else:
            cnt["todo"] += 1
    for c in checks_view():  # файлы вне разбора моделями (проверка файлов)
        if c["key"] in seen:
            continue
        seen.add(c["key"])
        d = dec.get(c["key"])
        if d and d["decision"] == "quarantine":
            cnt["quarantine"] += 1
        elif d and d["decision"] == "move":
            cnt["rename"] += 1
    known_full = {place(f, "Основной архив") for f in static()["known"]}
    keys = sorted(newf)
    nl = []
    for p in keys:
        par, _, leaf = p.rpartition("/")
        sim = [q for q in keys if q != p and difflib.SequenceMatcher(None, _nf(q.rpartition("/")[2]), _nf(leaf)).ratio() >= 0.8]
        sim += [q + " (уже есть)" for q in known_full if q != p and q.rpartition("/")[0] == par
                and difflib.SequenceMatcher(None, _nf(q.rpartition("/")[2]), _nf(leaf)).ratio() >= 0.8]
        nl.append({"path": p, "n": len(newf[p]), "files": newf[p][:5], "similar": sim[:5]})
    ps, pj = os.path.join(DATA, "plan_summary.txt"), os.path.join(DATA, "plan.jsonl")

    def tm(p):
        return time.strftime("%d.%m %H:%M", time.localtime(os.path.getmtime(p))) if os.path.exists(p) else ""
    return {"counts": cnt, "new_folders": nl, "summary": open(ps, encoding="utf-8").read().strip() if os.path.exists(ps) else "",
            "summary_time": tm(ps), "plan_time": tm(pj)}


_plan_run = {"busy": False}


def rebuild_plan():
    if _plan_run["busy"]:
        return {"ok": False, "out": "План уже пересобирается, подождите."}
    _plan_run["busy"] = True
    try:
        p = subprocess.run([sys.executable, os.path.join(HERE, "step9_plan.py")], cwd=HERE, capture_output=True, timeout=900,
                           env={**os.environ, "PYTHONIOENCODING": "utf-8"}, creationflags=NOWIN)
        out = (p.stdout or b"").decode("utf-8", "replace") + (p.stderr or b"").decode("utf-8", "replace")
        return {"ok": p.returncode == 0, "out": out.strip()[-3000:]}
    except subprocess.TimeoutExpired:
        return {"ok": False, "out": "Пересборка плана не уложилась в 15 минут."}
    finally:
        _plan_run["busy"] = False


# ---------- повторный разбор ----------
def _alive(pid):
    k = ctypes.windll.kernel32
    h = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION; os.kill на Windows убил бы процесс
    if not h:
        return False
    code = ctypes.c_ulong()
    ok = k.GetExitCodeProcess(h, ctypes.byref(code))
    k.CloseHandle(h)
    return bool(ok) and code.value == 259  # STILL_ACTIVE


def ensure_worker():
    pf = os.path.join(DATA, "recheck_worker.pid")
    try:
        if _alive(int(open(pf).read().strip())):
            return
    except (OSError, ValueError):
        pass
    subprocess.Popen([sys.executable, os.path.join(HERE, "recheck_worker.py")], cwd=HERE, creationflags=NOWIN,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)


def queue_list():
    try:
        return [l.strip() for l in open(QUEUE, encoding="utf-8") if l.strip()]
    except OSError:
        return []


def recheck(keys, remove=False):
    with lock:
        q = queue_list()
        q = [x for x in q if x not in keys] if remove else q + [k for k in keys if k not in q]
        with open(QUEUE, "w", encoding="utf-8") as f:
            f.write("".join(x + "\n" for x in q))
    if not remove and keys:
        ensure_worker()
    return recheck_status()


def recheck_status():
    try:
        s = json.load(open(os.path.join(DATA, "recheck_status.json"), encoding="utf-8"))
    except (OSError, ValueError):
        s = {}
    return {"queue": queue_list(), "state": s.get("state", ""), "key": s.get("key", ""), "time": s.get("time", ""), "note": s.get("note", "")}


# ---------- предпросмотр ----------
def preview(k):
    r = static()["idx"].get(k)
    if not r:
        return {"kind": "none", "text": ""}
    ext = os.path.splitext(r["name"])[1].lower()
    tp = os.path.join(DATA, "text", r["id"] + ".txt")
    text = open(tp, encoding="utf-8", errors="replace").read() if os.path.exists(tp) else ""
    if ext in IMG_EXT:
        return {"kind": "image", "thumb": "/api/thumb?key=" + urllib.parse.quote(k), "text": text[:1500]}
    if ext == ".pdf":
        if not text.strip() and os.path.exists(r["local"]):
            try:
                import fitz
                with fitz.open(r["local"]) as doc:
                    for pg in doc:
                        text += pg.get_text()
                        if len(text) > 1500:
                            break
            except Exception as e:
                text = "(не удалось прочитать PDF: %s)" % type(e).__name__
        return {"kind": "pdf", "text": text[:1500]}
    return {"kind": "text", "text": text[:6000]}


def thumb(k, big=False):
    from PIL import Image, ImageOps
    try:  # миниатюры HEIC (фото iPhone)
        import pillow_heif
        pillow_heif.register_heif_opener()
    except ImportError:
        pass
    r = static()["idx"].get(k)
    if not r:
        return None
    os.makedirs(THUMBS, exist_ok=True)
    tp = os.path.join(THUMBS, r["id"] + ("_big" if big else "") + ".jpg")
    if not os.path.exists(tp):
        src = r["local"]
        if not os.path.exists(src):
            try:  # файл уже перенесён – берём его новое место из журнала
                import live_exec
                src = live_exec.where(r)
            except Exception:
                pass
        if not os.path.exists(src):
            return None
        try:
            with Image.open(src) as im:
                im = ImageOps.exif_transpose(im)
                im.thumbnail((1400, 1400) if big else (400, 400))
                im.convert("RGB").save(tp, "JPEG", quality=82)
        except Exception:
            return None
    return open(tp, "rb").read()


def detail(k):
    """Всё о файле: полные пояснения моделей, сверка, проверка по соседям, проблемы файла."""
    r = static()["idx"].get(k)
    if not r:
        return {}
    out = {"key": k, "name": r["name"], "folder": r["folder"], "size": r.get("size"), "modified": r.get("modified"), "models": []}
    pi = jl("decide_images.jsonl").get(k)
    if pi:  # описание картинки модели зрения: полный текст – здесь, в списке только начало
        out["photo_desc"] = {"seen": pi.get("seen") or "", "reason": pi.get("reasoning") or "", "event": pi.get("event") or "", "date": pi.get("date") or ""}
    for nm, src in (("gemma", jl("decide_gemma.jsonl") or jl("decide.jsonl")), ("итог (после слияния)", jl("decide.jsonl")),
                    ("qwen", jl("decide_q.jsonl")), ("Haiku", haiku()), ("повтор", recheck_answers())):
        d = src.get(k)
        if not d:
            continue
        f = d.get("final") or (d if nm == "Haiku" else {})
        out["models"].append({"model": nm, "why": f.get("reasoning") or d.get("error") or "", "description": f.get("description") or "",
                              "bad": d.get("bad_final") or [], "confidence": f.get("confidence_pct") or f.get("confidence"),
                              "alt": f.get("alt_folder") or ""})
    pi = jl("decide_images.jsonl").get(k)
    if pi:
        out["models"].append({"model": "картинка: " + (pi.get("model") or ""), "why": ("Видно: " + (pi.get("seen") or "") + "\n" + (pi.get("reasoning") or pi.get("error") or "")).strip(),
                              "description": ("Соседи: " + pi["neighbors_why"]) if pi.get("neighbors_why") else "",
                              "bad": pi.get("bad") or [], "confidence": pi.get("confidence_pct"), "alt": ""})
    s = sonnet().get(k)
    out["sonnet"] = s.get("reasoning", "") if s else ""
    out["review"] = jl("review.jsonl").get(k)
    out["verify"] = jl("verify.jsonl").get(k)
    out["img"] = jl("mm_imgcheck.jsonl").get(k)
    out["checks"] = [c for c in jl_list("checks.jsonl") if c["key"] == k]
    return out


# ---------- HTTP ----------
class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, body, ctype="application/json", code=200):
        b = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype if ctype.startswith("image/") else ctype + "; charset=utf-8")
        # сжатие: список файлов – около 19 МБ, на телефоне через интернет без gzip грузился бы минуту
        if len(b) > 4096 and not ctype.startswith("image/") and "gzip" in (self.headers.get("Accept-Encoding") or ""):
            import gzip
            b = gzip.compress(b, 5)
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b)

    def _json(self, obj):
        self._send(json.dumps(obj, ensure_ascii=False))

    def do_GET(self):
        import web_auth  # доступ через интернет (туннель) – только после входа по паролю
        if not web_auth.gate(self, "GET"):
            return
        u = urllib.parse.urlparse(self.path)
        a = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        p = u.path
        try:
            import app_api  # новый интерфейс «Архивариус 2»: /app и /api/app/*
            if app_api.get(p, a, self):
                return
            if p == "/api/items":
                self._json({"items": items(), "decisions": decisions(), "checks": checks_view()})
            elif p == "/api/decisions":
                self._json(decisions())
            elif p in ("/api/text", "/api/preview"):
                self._json(preview(a.get("key", "")))
            elif p == "/api/thumb":
                b = thumb(a.get("key", ""), big=a.get("big") == "1")
                if b:
                    self._send(b, "image/jpeg")
                else:
                    self._send("нет миниатюры", "text/plain", 404)
            elif p == "/api/detail":
                self._json(detail(a.get("key", "")))
            elif p == "/api/folders":
                self._json(sorted(static()["known"] | private_api.live_known()))
            elif p == "/api/cands":
                self._json(cands(a.get("key", "")))
            elif p == "/api/samples":
                self._json(samples(a.get("folder", ""), a.get("root")))
            elif p == "/api/similar":
                self._json(similar(a.get("key", ""), a.get("folder", "")))
            elif p == "/api/pending":
                self._json(pending_list())
            elif p == "/api/moved":
                import live_exec
                self._json(live_exec.moved_keys())
            elif p == "/api/learn":
                import learn as L
                self._json(L.learn(items(), decisions()))
            elif p == "/api/plan":
                self._json(plan_view())
            elif p == "/api/recheck":
                self._json(recheck_status())
            elif p == "/api/private/thumb":
                b = private_api.thumb(a.get("job", ""), a.get("pkey", ""))
                self._send(b, "image/jpeg") if b else self._send("нет миниатюры", "text/plain", 404)
            elif p.startswith("/api/"):
                r = private_api.get(p, a)
                if r is None:
                    self._send("{}", code=404)
                else:
                    self._json(r)
            elif p == "/desk":
                self._send(open(os.path.join(HERE, "desk_page.html"), encoding="utf-8").read(), "text/html")
            elif p == "/private":
                self._send(open(os.path.join(HERE, "private_page.html"), encoding="utf-8").read(), "text/html")
            elif p in ("/old", "/table"):  # прежняя таблица «Одобрение переносов»
                self._send(open(os.path.join(HERE, "compare_page.html"), encoding="utf-8").read(), "text/html")
            else:  # главная – новый интерфейс (12.12: владелец открывал / и видел старую таблицу без исправлений)
                self.send_response(302)
                self.send_header("Location", "/app" + ("?" + u.query if u.query else ""))
                self.send_header("Content-Length", "0")
                self.end_headers()
        except Exception as e:
            self._send(json.dumps({"error": "%s: %s" % (type(e).__name__, e)}, ensure_ascii=False), code=500)

    def do_POST(self):
        import web_auth
        if not web_auth.gate(self, "POST"):
            return
        try:
            import app_api
            if app_api.post(urllib.parse.urlparse(self.path).path, self):
                return
            j = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            p = urllib.parse.urlparse(self.path).path
            if p == "/api/decide":
                recs = save_decisions([j])
                if recs and j.get("exec"):
                    live_apply(recs)
                self._json(recs[0] if recs else {"error": "решение не записано (нет папки или неизвестный файл)"})
            elif p == "/api/exec_pending":
                want = set(j.get("keys") or [])
                dec = decisions()
                recs = [dict(dec[k]) for k in want if k in dec]
                live_apply(recs)
                import private_sort as P  # записанные решения «Загрузок» и перебора папок
                for x in j.get("private") or []:
                    try:
                        d = P.run_planned(x["job"], x["pkey"])
                    except Exception as e:
                        d = {"pkey": x.get("pkey"), "exec": {"ok": False, "note": str(e)[:200]}}
                    recs.append({"key": "pv:%s:%s" % (x.get("job"), x.get("pkey")), "decision": d.get("decision"), "exec": d.get("exec")})
                self._json(recs)
            elif p == "/api/bulk":
                recs = save_decisions(j.get("items") or [])
                if j.get("exec"):
                    live_apply(recs)
                self._json(recs)
            elif p == "/api/recheck":
                self._json(recheck(j.get("keys") or ([j["key"]] if j.get("key") else []), remove=bool(j.get("remove"))))
            elif p == "/api/plan/rebuild":
                res = rebuild_plan()
                res["plan"] = plan_view()
                self._json(res)
            else:
                r = private_api.post(p, j)
                if r is None:
                    self._send("{}", code=404)
                else:
                    self._json(r)
        except Exception as e:
            self._send(json.dumps({"error": "%s: %s" % (type(e).__name__, e)}, ensure_ascii=False), code=500)


def main():
    """Запуск сервера (из командной строки или из программы Arhivarius.exe – launcher.py)."""
    static()
    items()
    private_api.start()
    try:
        if os.environ.get("ARH_NO_WORKER") != "1":  # в песочнице фоновые модели не запускаются
            ensure_worker()
    except Exception as e:
        print("воркер повторного разбора не запущен:", e)
    try:
        import app_api
        app_api.menu_refresh()
    except Exception as e:
        print("меню проводника не обновлено:", e)
    print("адрес http://localhost:%d" % PORT)
    ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()


if __name__ == "__main__":
    main()
