"""Согласование фото по дню съёмки (отзыв владелец 09.12.2026) – проход после модели, без повторного разбора.

Ответы vision-модели (DATA/decide_images.jsonl от step13_images.py) правятся так:
1) Фото одного дня из одной исходной папки – одно событие. Группа = (диск, исходная папка, дата съёмки по EXIF,
   иначе по имени ГГГГММДД_ЧЧММСС). Для каждой предложенной папки считается вес: уверенность модели ×
   совпадение даты (папка проведения с той же датой – сильно, папка года – средне, папка проведения с ДРУГОЙ датой –
   почти ноль). Побеждает папка с наибольшим весом; несогласные фото переносятся к ней с флагом
   «не как остальные фото этого дня» и уверенностью не выше 60.
   Папка мероприятия без даты уточняется до существующей папки проведения (ГГГГ-ММ-ДД этого дня или ГГГГ).
2) Имя фото события: ГГГГ-ММ-ДД_<Что-Происходит>.ext – слово «Фото» не пишется, формат файла и так говорит, что это фото
   (решение владелец 12.12); дата – только дата съёмки; без неё просто <Что-Происходит>.ext.
   Название мероприятия в имя не ставится: оно уже есть в пути папки.
3) Папка проведения с датой другого дня (или позже даты сохранения Telegram) – уверенность не выше 40.
Использование: compare_server.py вызывает adjust() при сборке вкладки «⑦ Фото»;
  python photo_days.py – сводка: сколько фото сменили папку из-за согласования по дню.
"""
import collections, datetime, os, re
import step8_decide as S8

PHOTO_TYPES = {"Фото события", "Личное фото"}
CAM = re.compile(r"(?<!\d)((?:19|20)\d{2})(\d{2})(\d{2})[_-]\d{6}(?!\d)")
TG = re.compile(r"photo_(\d{4})-(\d{2})-(\d{2})", re.I)
LEAF = re.compile(r"^((?:19|20)\d{2})(?:-(\d{2}))?(?:-(\d{2}))?(?=$|[\s_\-–])")
EVENT_ROOT = "Документы/Мероприятия/"


def _d(s):
    try:
        return datetime.date.fromisoformat(s)
    except (TypeError, ValueError):
        return None


def shoot_day(rec, name):
    e = rec.get("exif_date") or ""
    if _d(e):
        return e
    m = CAM.search(name)
    if m and _d(f"{m[1]}-{m[2]}-{m[3]}"):
        return f"{m[1]}-{m[2]}-{m[3]}"
    return ""


def tg_day(name):
    m = TG.search(name)
    return f"{m[1]}-{m[2]}-{m[3]}" if m else ""


def leaf_date(folder):
    """('2026-09-18', 'day') / ('2026', 'year') / ('2026-06', 'month') / ('', '')."""
    m = LEAF.match((folder or "").rpartition("/")[2])
    if not m:
        return "", ""
    if m[3]:
        return f"{m[1]}-{m[2]}-{m[3]}", "day"
    if m[2]:
        return f"{m[1]}-{m[2]}", "month"
    return m[1], "year"


def resolve(folder, day, known, tg=""):
    """Уточнить папку по дате съёмки: (папка, уровень) – уровень date / year / none / conflict."""
    f = S8.trim(folder or "")
    if not f:
        return f, "none"
    ld, kind = leaf_date(f)
    if kind == "day":
        if day:
            a, b = _d(ld), _d(day)
            if a and b and 0 <= (b - a).days <= 5:  # многодневное проведение: фото в пределах 5 дней от начала
                return f, "date"
            return f, "conflict"
        if tg and ld > tg:  # проведение позже, чем файл сохранён в Telegram, – невозможно
            return f, "conflict"
        return f, "none"
    if kind in ("year", "month"):
        if day and not day.startswith(ld):
            return f, "conflict"
        return f, ("year" if day else "none")
    if day and f.startswith(EVENT_ROOT) and f.count("/") >= 3:  # папка мероприятия без даты – найти папку проведения
        kids = [p for p in known if p.rpartition("/")[0] == f]
        exact = [p for p in kids if leaf_date(p)[1] == "day" and _d(leaf_date(p)[0]) and _d(day)
                 and 0 <= (_d(day) - _d(leaf_date(p)[0])).days <= 5]
        if exact:
            return sorted(exact)[0], "date"
        yr = [p for p in kids if leaf_date(p) == (day[:4], "year")]
        if yr:
            return yr[0], "year"
    return f, "none"


WEIGHT = {"date": 2.0, "year": 1.3, "none": 1.0, "conflict": 0.2}


def subject(name, ext):
    """Сюжет из имени модели: то, что в скобках, иначе последняя часть имени."""
    stem = name[: -len(ext)] if ext and name.lower().endswith(ext.lower()) else os.path.splitext(name)[0]
    m = re.search(r"\(([^)]+)\)", stem)
    s = m.group(1) if m else stem.split("_")[-1]
    s = re.sub(r"^\d{4}(-\d{2}){0,2}-?", "", s)
    s = re.sub(r"^(Фото|Фотография|Photo|IMG)[-_ ]+", "", s, flags=re.I)  # «Фото» в имени не пишется (владелец 12.12)
    s = re.sub(r"[^\w\-]+", "-", s).strip("-")
    return S8.title(s) if s else "Сюжет"


def adjust(recs, idx, known):
    """recs: {key: ответ модели}. Возвращает {key: {folder, name, pct, flags, day, level, changed}}."""
    out, groups = {}, collections.defaultdict(list)
    for k, d in recs.items():
        r = idx.get(k)
        if not r or d.get("error"):
            continue
        f0 = S8.trim(d.get("target_folder") or d.get("new_folder") or "")
        pct = d.get("confidence_pct") if isinstance(d.get("confidence_pct"), int) else None
        o = {"folder": f0, "name": d.get("new_name") or "", "pct": pct, "flags": [], "day": "", "level": "none", "changed": False}
        out[k] = o
        ld, kind = leaf_date(f0)
        if ld and ld[:4] > str(datetime.date.today().year):  # модель «продолжила ряд» годов (2028, 2029…) – такой папки быть не может
            o["flags"].append("папка с будущим годом %s – заменена на папку мероприятия" % ld[:4])
            o["folder"] = f0 = f0.rpartition("/")[0]
            o["pct"] = min(pct or 40, 40)
            pct = o["pct"]
        if d.get("doc_type") not in PHOTO_TYPES or d.get("is_junk"):
            continue
        day = shoot_day(d, r["name"])
        o["day"] = day
        ext = os.path.splitext(r["name"])[1]
        o["name"] = (f"{day}_" if day else "") + subject(d.get("new_name") or "", os.path.splitext(d.get("new_name") or "")[1] or ext) + ext
        f1, lvl = resolve(f0, day, known, tg_day(r["name"]))
        o["folder"], o["level"] = f1, lvl
        if lvl == "conflict":
            o["flags"].append("дата папки проведения не совпадает с датой фото – папка под вопросом")
            o["pct"] = min(pct or 40, 40)
        if day:
            groups[(r["root"], r["folder"], day)].append(k)
    for (_, _, day), ks in groups.items():
        if len(ks) < 2:
            continue
        score = collections.Counter()
        for k in ks:
            o = out[k]
            if o["folder"]:
                score[o["folder"]] += (recs[k].get("confidence_pct") or 50) * WEIGHT[o["level"]]
        if not score:
            continue
        best = score.most_common(1)[0][0]
        lvl_best = next(out[k]["level"] for k in ks if out[k]["folder"] == best)
        n_best = sum(out[k]["folder"] == best for k in ks)
        for k in ks:
            o = out[k]
            if o["folder"] != best:
                o["flags"].append("не как остальные фото этого дня (%d из %d → эта папка); модель предлагала: %s" % (n_best, len(ks), o["folder"] or "—"))
                o["folder"], o["level"], o["changed"] = best, lvl_best, True
                o["pct"] = min(o["pct"] or 60, 60)
                o["flags"] = [f for f in o["flags"] if not f.startswith("дата папки")]
    return out


if __name__ == "__main__":
    import json, sys
    from common import DATA, load_index
    sys.stdout.reconfigure(encoding="utf-8")
    rows = load_index()
    idx = {r["key"]: r for r in rows}
    info, folders = S8.folder_tree(rows)
    known = set(folders)
    recs = {}
    for l in open(os.path.join(DATA, "decide_images.jsonl"), encoding="utf-8"):
        try:
            j = json.loads(l)
            recs[j["key"]] = j
        except (ValueError, KeyError):
            pass
    res = adjust(recs, idx, known)
    ch = [k for k, o in res.items() if o["changed"]]
    print(f"ответов {len(recs)}, сменили папку из-за согласования по дню: {len(ch)}, "
          f"конфликт даты папки: {sum(o['level'] == 'conflict' for o in res.values())}")
    for k in sorted(res, key=lambda k: idx[k]["name"]):
        if res[k]["day"] or any(n in idx[k]["name"] for n in sys.argv[1:]):
            o, d = res[k], recs[k]
            print(f"{idx[k]['name']}: {d.get('new_name')} | {d.get('target_folder') or d.get('new_folder')} {d.get('confidence_pct')}%\n"
                  f"   → {o['name']} | {o['folder']} {o['pct']}% [{o['level']}] {'; '.join(o['flags'])}")
