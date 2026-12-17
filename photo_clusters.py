"""Группы фото по времени съёмки (замечание владелец 11.12.2026: фото одного часа получали разные мероприятия).

photo_days.py согласует фото одного ДНЯ внутри одной исходной папки. Здесь – тоньше и шире:
  * время берётся с точностью до секунды: EXIF (media.csv «taken»), иначе из имени камеры ГГГГММДД_ЧЧММСС;
    дата сохранения Telegram (photo_ГГГГ-ММ-ДД_ЧЧ-ММ-СС) – только «не позже», в группы не идёт;
  * группа – подряд идущие снимки с разрывом не больше GAP минут (по умолчанию 90), из любых папок и с любых телефонов
    (одно событие часто снимают несколько человек);
  * в группе голосуют предложения модели: вес = уверенность; победитель – событие и папка большинства;
    несогласные фото получают замечание «в этот час снимали …», уверенность не выше 60 и предложение
    «перенести как остальные». Если несогласных много (≥ 40 %), группа помечается «смешанная» – решает человек.

  import photo_clusters as PC; groups = PC.cluster(items, times)   – items из compare_server (step == "photo")
  python photo_clusters.py   – сводка по реальным данным (сколько групп, сколько несогласных)
"""
import collections, csv, datetime, os, re

GAP_MIN = int(os.environ.get("PHOTO_GAP_MIN", 90))  # минут; в программе – настройка photo_gap_min (любое число до 30 суток)
CAM = re.compile(r"(?<!\d)((?:19|20)\d{2})(\d{2})(\d{2})[_-](\d{2})(\d{2})(\d{2})(?!\d)")
CAM2 = re.compile(r"(?<!\d)((?:19|20)\d{2})-(\d{2})-(\d{2})[ _](\d{2})[.\-:](\d{2})[.\-:](\d{2})(?!\d)")
TG = re.compile(r"^photo_", re.I)


def _dt(s):
    try:
        return datetime.datetime.fromisoformat(s.strip().replace("T", " ")[:19])
    except (ValueError, AttributeError):
        return None


def load_times(data_dir):
    """{key: datetime} из media.csv (EXIF)."""
    p = os.path.join(data_dir, "media.csv")
    out = {}
    if os.path.exists(p):
        for r in csv.DictReader(open(p, encoding="utf-8-sig")):
            d = _dt(r.get("taken") or "")
            if d:
                out[r["key"]] = (d, r.get("camera") or "")
    return out


def shot_time(it, times):
    t = times.get(it["key"])
    if t:
        return t[0], "EXIF", t[1]
    n = it.get("name") or ""
    if TG.match(n):
        return None, "", ""
    m = CAM.search(n) or CAM2.search(n)
    if m:
        try:
            return datetime.datetime(*map(int, m.groups())), "имя файла", ""
        except ValueError:
            pass
    return None, "", ""


def _raw(v):
    """Исходное предложение модели (до согласования по дню в photo_days): голосуем им, иначе несогласие не видно."""
    return {"folder": v.get("orig_folder") or v.get("folder") or "", "pct": v.get("orig_pct") if v.get("orig_pct") is not None else v.get("pct"),
            "event": v.get("event") or ""}


def _event_key(v):
    """Событие для голосования: папка без последнего уровня «Фото», иначе event."""
    f = (v.get("folder") or "").strip("/")
    f = re.sub(r"/(Фото|Фотографии|Photo)$", "", f, flags=re.I)
    return f.lower().replace("ё", "е") or (v.get("event") or "").lower()


GAP_MAX = 60 * 24 * 30  # до 30 суток: ввод любого числа минут, но разумный потолок


def norm_gap(v, default=None):
    """Разрыв в минутах из настройки: любое положительное число (до нескольких суток). Мусор и ≤ 0 – значение по умолчанию."""
    try:
        g = float(v)
    except (TypeError, ValueError):
        g = float(default or GAP_MIN)
    if g != g or g <= 0:  # NaN и неположительные
        g = float(default or GAP_MIN)
    return int(min(max(round(g), 1), GAP_MAX))


def _make_group(gid, g, manual_meta=None):
    """Одна группа из списка (время|None, снимок, источник времени, камера). manual_meta – поля ручной группы или None."""
    manual = manual_meta is not None
    votes, label = collections.Counter(), {}
    for t, it, src, cam in g:
        v = _raw(it.get("final") or it.get("gemma") or {})
        ek = _event_key(v)
        if not ek:
            continue
        votes[ek] += max(int(v.get("pct") or 50), 10)
        label.setdefault(ek, v)
    if not votes and not manual:
        return None
    place = (manual_meta or {}).get("place") or ""
    if votes:
        win, wv = votes.most_common(1)[0]
        total = sum(votes.values())
        wl = label[win]
    else:
        win, wv, total, wl = "", 0, 0, {}
    members, dissent = [], []
    belongs = collections.Counter()
    for t, it, src, cam in g:
        cur = it.get("final") or it.get("gemma") or {}
        v = _raw(cur)
        if cur.get("belongs") and cur.get("belongs") != "неясно":
            belongs[cur["belongs"]] += 1
        ek = _event_key(v)
        agree = ek == win or bool(place)  # место выбрано человеком – согласны все
        fixed = not agree and _event_key(cur) == win  # photo_days уже переложил в папку большинства
        members.append({"key": it["key"], "name": it["name"], "time": t.strftime("%Y-%m-%d %H:%M:%S") if t else "", "src": src, "camera": cam,
                        "folder": cur.get("folder") or "", "model_folder": v["folder"], "pct": cur.get("pct"), "agree": agree,
                        "fixed": fixed})
        if not agree:
            dissent.append(it["key"])
    share = wv / total if total else 0
    # папку победителя показываем в «исправленном» виде, если согласный снимок её уже получил (photo_days обрезает путь)
    wf = next(((it.get("final") or {}).get("folder") for t, it, src, cam in g
               if win and _event_key(_raw(it.get("final") or {})) == win and (it.get("final") or {}).get("folder")), wl.get("folder") or "")
    times = [x[0] for x in g if x[0]]
    start = min(times) if times else None
    end = max(times) if times else None
    day_end = end.strftime("%Y-%m-%d %H:%M") if end and start and end.date() != start.date() else (end.strftime("%H:%M") if end else "")
    return {"id": gid, "start": start.strftime("%Y-%m-%d %H:%M") if start else "", "end": day_end,
            "count": len(g), "winner_folder": place or wf, "winner_event": wl.get("event") or "",
            "share": round(share * 100) if not place else 100, "mixed": share < 0.6 and not place, "dissent": dissent, "members": members,
            "manual": manual, "merged": bool((manual_meta or {}).get("merged")), "place": place, "code": (manual_meta or {}).get("code") or "",
            "title": (manual_meta or {}).get("title") or "", "date": (manual_meta or {}).get("date") or "",
            "project": (manual_meta or {}).get("project") or "", "belongs_suggested": belongs.most_common(1)[0][0] if belongs else "",
            "date_auto": start.strftime("%Y-%m-%d") if start else "", "model_folder": wf}


def cluster(items, times, gap_min=None, manual=None):
    """Группы по времени съёмки + ручные группы (manual – содержимое DATA/photo_manual_groups.json, см. photo_manual.py).
    Файлы, переведённые вручную, в автоматическую раскладку не участвуют; ручная группа остаётся при любом разрыве."""
    gap = datetime.timedelta(minutes=norm_gap(gap_min))
    assign = (manual or {}).get("assign") or {}
    mgroups = (manual or {}).get("groups") or {}
    pts, mem = [], collections.defaultdict(list)
    for it in items:
        if it.get("step") != "photo":
            continue
        t, src, cam = shot_time(it, times)
        mid = assign.get(it["key"])
        if mid and mid in mgroups:
            mem[mid].append((t, it, src, cam))
        elif t:
            pts.append((t, it, src, cam))
    pts.sort(key=lambda x: x[0])
    groups, cur = [], []
    for p in pts:
        if cur and p[0] - cur[-1][0] > gap:
            groups.append(cur)
            cur = []
        cur.append(p)
    if cur:
        groups.append(cur)
    out = []
    for gi, g in enumerate(groups):
        if len(g) < 2:
            continue
        o = _make_group(f"g{gi:04d}", g)
        if o:
            out.append(o)
    for mid, g in mem.items():
        g.sort(key=lambda x: (x[0] is None, x[0] or datetime.datetime.min, x[1].get("name") or ""))
        o = _make_group(mid, g, mgroups[mid])
        if o:
            out.append(o)
    out.sort(key=lambda o: (not o["start"], o["start"], o["id"]))  # по времени; без времени – в конец
    return out


def annotate(items, groups):
    """Добавить несогласным фото замечание и потолок уверенности 60 (меняет items на месте)."""
    by = {it["key"]: it for it in items}
    for g in groups:
        if g.get("place"):  # место выбрано человеком: оно – папка всех файлов группы (кроме уже решённых)
            for m in g["members"]:
                it = by.get(m["key"])
                if not it:
                    continue
                for slot in {"final", it.get("rec") or "final"}:
                    if isinstance(it.get(slot), dict):
                        v = dict(it[slot])
                        v["folder_model"] = v.get("folder")
                        v["folder"] = g["place"]
                        it[slot] = v
                it["photo_group"] = {"id": g["id"], "folder": g["place"], "mixed": False, "agree": True, "place": True, "manual": g.get("manual", False)}
            continue
        fixed = {m["key"]: m for m in g["members"] if m.get("fixed")}
        for k in g["dissent"]:
            it = by.get(k)
            if not it:
                continue
            v = it.get("final") or {}
            if k in fixed:
                msg = (f"модель предлагала «{fixed[k]['model_folder']}», но в этот час ({g['start']}–{g['end']}) "
                       f"{g['share']}% фото – «{g['winner_folder']}»: папка исправлена по группе, проверьте")
                it["photo_group"] = {"id": g["id"], "folder": g["winner_folder"], "mixed": g["mixed"], "msg": msg, "corrected": True,
                                     "model_folder": fixed[k]["model_folder"]}
                continue
            msg = (f"в этот час ({g['start']}–{g['end']}) {g['share']}% фото – «{g['winner_folder'] or g['winner_event']}»"
                   + (" (группа смешанная – решите сами)" if g["mixed"] else ""))
            it.setdefault("flags", []).append("группа по времени: " + msg)
            it["photo_group"] = {"id": g["id"], "folder": g["winner_folder"], "mixed": g["mixed"], "msg": msg}
            if isinstance(v.get("pct"), int) and v["pct"] > 60 and not g["mixed"]:
                v["pct_before_group"], v["pct"] = v["pct"], 60
        for m in g["members"]:
            it = by.get(m["key"])
            if it and "photo_group" not in it:
                it["photo_group"] = {"id": g["id"], "folder": g["winner_folder"], "mixed": g["mixed"], "agree": True}
    return items


if __name__ == "__main__":
    import compare_server as C
    from common import DATA
    its = [i for i in C.items() if i.get("step") == "photo"]
    gs = cluster(its, load_times(DATA))
    print("фото:", len(its), "групп:", len(gs), "смешанных:", sum(g["mixed"] for g in gs),
          "несогласных фото:", sum(len(g["dissent"]) for g in gs))
    for g in sorted(gs, key=lambda g: -len(g["dissent"]))[:8]:
        print(g["start"], "–", g["end"], g["count"], "фото,", g["share"], "% за", g["winner_folder"], "| несогласных", len(g["dissent"]))
