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

GAP_MIN = int(os.environ.get("PHOTO_GAP_MIN", 90))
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


def cluster(items, times, gap_min=None):
    gap = datetime.timedelta(minutes=gap_min or GAP_MIN)
    pts = []
    for it in items:
        if it.get("step") != "photo":
            continue
        t, src, cam = shot_time(it, times)
        if t:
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
        votes, label = collections.Counter(), {}
        for t, it, src, cam in g:
            v = _raw(it.get("final") or it.get("gemma") or {})
            ek = _event_key(v)
            if not ek:
                continue
            votes[ek] += max(int(v.get("pct") or 50), 10)
            label.setdefault(ek, v)
        if not votes:
            continue
        win, wv = votes.most_common(1)[0]
        total = sum(votes.values())
        members, dissent = [], []
        for t, it, src, cam in g:
            cur = it.get("final") or it.get("gemma") or {}
            v = _raw(cur)
            ek = _event_key(v)
            agree = ek == win
            fixed = not agree and _event_key(cur) == win  # photo_days уже переложил в папку большинства
            members.append({"key": it["key"], "name": it["name"], "time": t.strftime("%Y-%m-%d %H:%M:%S"), "src": src, "camera": cam,
                            "folder": cur.get("folder") or "", "model_folder": v["folder"], "pct": cur.get("pct"), "agree": agree,
                            "fixed": fixed})
            if not agree:
                dissent.append(it["key"])
        share = wv / total if total else 0
        wl = label[win]
        # папку победителя показываем в «исправленном» виде, если согласный снимок её уже получил (photo_days обрезает путь)
        wf = next(((it.get("final") or {}).get("folder") for t, it, src, cam in g
                   if _event_key(_raw(it.get("final") or {})) == win and (it.get("final") or {}).get("folder")), wl.get("folder") or "")
        out.append({"id": f"g{gi:04d}", "start": g[0][0].strftime("%Y-%m-%d %H:%M"), "end": g[-1][0].strftime("%H:%M"),
                    "count": len(g), "winner_folder": wf, "winner_event": wl.get("event") or "",
                    "share": round(share * 100), "mixed": share < 0.6, "dissent": dissent, "members": members})
    return out


def annotate(items, groups):
    """Добавить несогласным фото замечание и потолок уверенности 60 (меняет items на месте)."""
    by = {it["key"]: it for it in items}
    for g in groups:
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
