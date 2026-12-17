"""Предложения по структуре папок из ваших решений (без переноса файлов).

Тенденции считаются по решениям «перенести» (decisions.jsonl, последнее решение по файлу, без отменённых):
  add    – папка, которую вы создаёте снова и снова, но её нет в плане; такие папки записываются в planned_folders.txt
           (это только список для модели, файлы не двигаются);
  rule   – модель постоянно предлагает одну папку, а вы кладёте файлы в другую: предлагается урок;
  merge  – редко используемая папка, очень похожая на часто используемую: предлагается объединить (только по вашему решению).
"""
import difflib, os
from collections import Counter

MIN_COUNT = 3


def analyse(decisions, planned=()):
    """decisions – список записей решений (dict); planned – уже запланированные папки. Возвращает предложения."""
    last = {}
    for d in decisions:
        if d.get("key"):
            last[d["key"]] = d
    moved = [d for d in last.values() if d.get("decision") == "move" and d.get("to") and not d.get("rename_only")]
    dest = Counter(d["to"].strip("/") for d in moved)
    planned = {p.strip("/") for p in planned}

    add = [{"folder": f, "count": n, "why": "вы создавали или клали сюда файлы %d раз, а папки нет в плане" % n}
           for f, n in dest.most_common() if n >= MIN_COUNT and f not in planned and d_is_new(f, moved)]

    pairs = Counter((d["from_model"].strip("/"), d["to"].strip("/")) for d in moved
                    if d.get("edited") and d.get("from_model") and d["from_model"].strip("/") != d["to"].strip("/"))
    rule = [{"from": a, "to": b, "count": n, "why": "модель предлагала «%s», а вы клали в «%s» – %d раз" % (a, b, n)}
            for (a, b), n in pairs.most_common() if n >= MIN_COUNT]

    frequent = [f for f, n in dest.items() if n >= MIN_COUNT]
    merge = []
    for f, n in dest.items():
        if n >= MIN_COUNT:
            continue
        best = None
        for g in frequent:
            if g == f or g.startswith(f + "/") or f.startswith(g + "/"):
                continue
            ratio = difflib.SequenceMatcher(None, f.lower(), g.lower()).ratio()
            if ratio >= 0.85 and (best is None or ratio > best[1]):
                best = (g, ratio)
        if best:
            merge.append({"from": f, "to": best[0], "count": n,
                          "why": "«%s» используется %d раз – почти как «%s»; объединить?" % (f, n, best[0])})
    return {"add": add, "rule": rule, "merge": merge, "decisions": len(moved)}


def d_is_new(folder, moved):
    """Папка создана в решениях (mkdir) – только такие предлагаются как новые."""
    return any(d.get("mkdir") for d in moved if d.get("to", "").strip("/") == folder)


def write_planned(path, folders):
    """Дописывает предложенные папки в planned_folders.txt (без повторов). Возвращает список добавленных."""
    have = set()
    if os.path.exists(path):
        have = {l.strip() for l in open(path, encoding="utf-8") if l.strip()}
    new = [f for f in folders if f not in have]
    if new:
        with open(path, "a", encoding="utf-8") as fh:
            for f in new:
                fh.write(f + "\n")
    return new
