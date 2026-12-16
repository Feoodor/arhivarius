"""Шаг 9. План действий (ничего не выполняет): перенос, карантин, вопросы.

Правила (из навыка «Архивариус»):
 - пустой файл (0 байт) -> карантин без согласия;
 - точные дубли (SHA-256, шаг 2): остаётся копия с наибольшей «принадлежностью к своему месту»
   (для устроенной папки – доля голосов соседей за её папку; для неустроенной – уверенность переноса),
   остальные копии -> карантин; нет уверенной лидирующей копии -> дубли не трогаем;
 - файл из неустроенной папки с decision=move -> перенос в предложенную папку (имя меняется,
   только если шаг 8 подтвердил тип и дату цитатами);
 - остальное -> вопрос в questions.csv (для облачной модели или человека), файл не трогается.
Выход: DATA/plan.jsonl, DATA/questions.csv, DATA/plan_summary.txt
"""
import collections, csv, json, os, re
from common import DATA, MOUNT, load_index

QUAR = "_Карантин_Архивариус"
BULK = 50  # в этот день изменено >= 50 файлов – это массовое копирование/загрузка, а не дата документа


def bulk_days(idx):
    c = collections.Counter(r["modified"][:10] for r in idx.values())
    return {d for d, n in c.items() if n >= BULK}


def clean_name(name, r, bulk):
    """Решение владелец 24.11.2026: «(около-ГГГГ)» по дате массовой загрузки не ставим – лучше без даты, чем с неверной."""
    if name and r["modified"][:10] in bulk:
        return re.sub(r"_\(около-\d{4}\)", "", name)
    return name


def main():
    idx = {r["key"]: r for r in load_index()}
    bulk = bulk_days(idx)
    props = {r["key"]: r for r in csv.DictReader(open(os.path.join(DATA, "proposals.csv"), encoding="utf-8-sig"))}
    fields = {}
    p = os.path.join(DATA, "fields.jsonl")
    if os.path.exists(p):
        for l in open(p, encoding="utf-8"):
            j = json.loads(l)
            fields[j["key"]] = j
    plan, planned = [], set()
    from step7b_route import trusted
    routed = trusted()
    direct = collections.Counter(r["root"] + "/" + r["folder"].strip("/") for r in idx.values()
                                 if "разобрать" not in r["folder"].lower() and "перенести" not in r["folder"].lower())

    def add(**a):
        plan.append(a)
        planned.add(a["key"])

    # 1. пустые файлы
    for k, r in idx.items():
        if int(r["size"] or 0) == 0 and not r["name"].lower().endswith((".gdoc", ".gsheet", ".gslides", ".gform", ".gscript", ".lnk")):
            add(op="quarantine", key=k, reason="пустой файл")

    # 2. дубли
    groups = collections.defaultdict(list)
    for r in csv.DictReader(open(os.path.join(DATA, "duplicates.csv"), encoding="utf-8-sig")):
        groups[r["group"]].append(r)
    for g in groups.values():
        scored = []
        for r in g:
            pr = props.get(r["key"])
            if pr is None:  # нет текста/эмбеддинга – не можем оценить принадлежность
                score = -1.0
            elif pr["unsorted"] == "1":
                score = float(pr["precision"]) if pr["decision"] == "move" else 0.0
            else:
                score = float(pr["own"])
            scored.append((score, -int(r["keep"]), r))  # при равенстве – копия, выбранная шагом 2
        scored.sort(key=lambda x: (-x[0], x[1]))
        best_score, _, best = scored[0]
        if best_score <= 0.0 or len({round(s[0], 2) for s in scored}) == 1 and best_score < 0.5:
            continue  # уверенной лидирующей копии нет – оставляем все
        for score, _, r in scored[1:]:
            if r["key"] not in planned:
                add(op="quarantine", key=r["key"], reason=f"дубль (SHA-256 {r['sha256'][:12]}); оставлена копия {best['key'].split(':')[-1]}")

    # 3. решения из формы одобрения (review_server.py), затем переносы и вопросы
    dec = {}
    dp = os.path.join(DATA, "decisions.jsonl")
    if os.path.exists(dp):
        for l in open(dp, encoding="utf-8"):
            j = json.loads(l)
            dec[j["key"]] = j
    q = []
    decided = {}
    dpath = os.path.join(DATA, "decide.jsonl")
    if os.path.exists(dpath):
        for l in open(dpath, encoding="utf-8"):
            j = json.loads(l)
            decided[j["key"]] = j

    def load(name):
        fp = os.path.join(DATA, name)
        return {j["key"]: j for j in (json.loads(l) for l in open(fp, encoding="utf-8"))} if os.path.exists(fp) else {}
    review, verify = load("review.jsonl"), load("verify.jsonl")
    other = []  # документы других проектов: отдельный список, переносятся отдельным шагом
    for k, pr in props.items():
        if k in planned:
            continue
        if k in dec:
            d = dec[k]
            if d["decision"] == "undo":
                pass  # выбор отменён в таблице – решаем как обычно
            elif d["decision"] == "move" and d["to"]:
                add(op="move", key=k, to_dir=os.path.join(MOUNT, *d["to"].split("/")), new_name=d.get("new_name", ""),
                    mkdir=bool(d.get("mkdir")), reason="одобрено вручную" + (f" ({d['choice']})" if d.get("choice") else ""))
                continue
            elif d["decision"] == "quarantine":
                add(op="quarantine", key=k, reason="решение пользователя")
            continue  # leave – оставить как есть
        if pr["unsorted"] != "1":
            continue
        r = idx[k]
        d = decided.get(k)
        if d and "error" not in d:  # основное решение: полный навык, проверка вторым проходом, возможна новая папка
            f = d["final"]
            rv, vf = review.get(k, {}), verify.get(k, {})
            if f.get("belongs_to") not in (None, "Основной архив"):
                other.append({"key": k, "folder": r["folder"], "name": r["name"], "project": f.get("belongs_to"),
                              "type": f["doc_type"], "subject": f["subject"], "why": f["reasoning"][:200]})
            if d["auto"] and rv.get("verdict") == "keep" and (vf.get("ok") or d.get("second_opinion")):
                tf = (f["target_folder"] or f["new_folder"]).strip("/")
                head = tf.split("/")[0]
                base = [] if head != r["root"] and os.path.isdir(os.path.join(MOUNT, head)) else [r["root"]]  # путь на другом диске
                add(op="move", key=k, to_dir=os.path.join(MOUNT, *base, *tf.split("/")), new_name=clean_name(d["new_name"], r, bulk),
                    mkdir=bool(f["new_folder"]), reason=f["reasoning"][:200])
            else:
                q.append({"key": k, "root": r["root"], "folder": r["folder"], "name": r["name"],
                          "guess": (f["target_folder"] or f["new_folder"]), "p1": pr["p1"],
                          "question": "; ".join(d["bad_final"]) or ("проходы не согласны" if not d["agree"] else
                                      "уверенность ниже high" if not d["auto"] else
                                      f"сверка по папке: {rv.get('verdict', 'не было')} {rv.get('to', '')} {rv.get('note', '')}".strip()
                                      if rv.get("verdict") != "keep" else
                                      "проверка qwen3.8: " + "; ".join(vf.get("problems") or ["не проводилась"]))})
            continue
        if r["root"].startswith("Основной архив") and k not in decided:
            continue  # документы отдела без решения модели не трогаем (вернёмся после прогона)
        target, why_src = (pr["pred"], f"соседи {pr['p1']}, близость {pr['sim']}, точность ячейки {pr['precision']}")             if pr["decision"] == "move" else (routed.get(k), "выбор модели по списку папок, измеренная точность >= 95%")
        if target and direct[target] < 5:  # в «папку-обёртку» без собственных файлов (например, Мероприятия) не кладём
            q.append({"key": k, "root": r["root"], "folder": r["folder"], "name": r["name"], "guess": target,
                      "p1": pr["p1"], "question": "подходящая папка – обёртка без собственных файлов, нужна подпапка события"})
            continue
        if target:
            f = fields.get(k, {})
            add(op="move", key=k, to_dir=os.path.join(MOUNT, *target.split("/")), new_name=clean_name(f.get("new_name") or "", idx[k], bulk), reason=why_src)
        else:
            why = {"human_cross_project": "по содержанию это другой проект (нужно согласие на перенос между проектами)",
                   "human_low_confidence": "место не определено с достаточной уверенностью"}[pr["decision"]]
            q.append({"key": k, "root": r["root"], "folder": r["folder"], "name": r["name"], "guess": pr["pred"],
                      "p1": pr["p1"], "question": why})
    with open(os.path.join(DATA, "plan.jsonl"), "w", encoding="utf-8") as f:
        for a in plan:
            f.write(json.dumps(a, ensure_ascii=False) + "\n")
    with open(os.path.join(DATA, "questions.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, ["key", "root", "folder", "name", "guess", "p1", "question"])
        w.writeheader()
        w.writerows(q)
    with open(os.path.join(DATA, "other_projects.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, ["key", "folder", "name", "project", "type", "subject", "why"])
        w.writeheader()
        w.writerows(other)
    c = collections.Counter(a["op"] for a in plan)
    s = f"план: переносов {c['move']}, в карантин {c['quarantine']}, вопросов {len(q)}, других проектов {len(other)}\n"
    open(os.path.join(DATA, "plan_summary.txt"), "w", encoding="utf-8").write(s)
    print(s)


if __name__ == "__main__":
    main()
