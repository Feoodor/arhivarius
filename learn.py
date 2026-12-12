"""Подсказки без языковой модели (09.12.2026):
 1) «По вашим решениям» – файл похож по смыслу (векторы EmbeddingGemma 2, mm_vectors.npz) на файл,
    который владелец уже разложил, → та же папка. Пересчитывается при каждом решении, дёшево (numpy).
 2) «Новая папка подходит» – правила для папок из planned_folders.txt по типу документа и словам в имени.
"""
import os, re
import numpy as np
from common import DATA

THR = 0.85  # с 09.12 по просьбе владелец (было 0.88): 0.85–0.9 – похожие дела, >=0.9 почти копии
_V = {}


def vecs():
    if not _V:
        z = np.load(os.path.join(DATA, "mm_vectors.npz"), allow_pickle=True)
        v = z["vecs"].astype("float32")
        v /= np.linalg.norm(v, axis=1, keepdims=True) + 1e-9
        _V.update(pos={k: i for i, k in enumerate(z["keys"])}, v=v)
    return _V


RULES = [  # (regex по типу+имени+теме, папка, пояснение)
    (r"постановлен|закон\b|указ\b|декрет|санпин|санитарн", "Документы/Нормативная база/Государственные", "постановление, закон или санитарные нормы"),
    (r"определени[ея] (священного )?синода|решени[ея] синода|церковн\w* положени", "Документы/Нормативная база/Церковные", "церковный нормативный документ"),
    (r"инструкци|регламент|памятк\w* по", "Документы/Нормативная база/Инструкции и регламенты", "инструкция или регламент"),
    (r"руководств\w* по эксплуатац|user manual|сброс\w* ошибк|принтер|проектор|мфу|картридж", "Документы/Оборудование и техника/Руководства и инструкции", "руководство к технике"),
    (r"\bсч[её]т\b|сч[её]т[- ]фактур|\bчек\b|кассов|накладн|\bттн\b|акт выполнен", "Документы/Делопроизводство и финансы/Чеки и счета", "счёт, чек или накладная"),
    (r"заявк\w* на (закуп|приобрет|канц)|коммерческ\w* предложен|смет", "Документы/Делопроизводство и финансы/Закупки и заявки", "закупка или заявка"),
    (r"переписк|telegram|телеграм|viber|вайбер|whatsapp|экспорт чата", "Направления деятельности/Социальные сети и сайт (SMM и SEO)/Материалы для анализа", "переписка в мессенджере"),
]


DATE = re.compile(r"^((?:19|20)\d{2})(-\d{2}-\d{2})?")


def item_date(i):
    """Дата документа из предложенного моделями имени (ГГГГ или ГГГГ-ММ-ДД в начале)."""
    for w in (i.get("rec"), "final", "gemma", "qwen", "haiku"):
        v = i.get(w) if w else None
        m = DATE.match((v or {}).get("name") or "")
        if m:
            return m.group(1), m.group(0)
    return None, None


def fix_year(folder, i):
    """Похожий файл лежит в папке другого года (…/2016), а этот документ – 2015: год папки меняем на свой."""
    y, full = item_date(i)
    parts = folder.strip("/").split("/")
    if not y:
        return folder, ""
    for n in range(len(parts) - 1, -1, -1):
        m = DATE.match(parts[n])
        if not m:
            continue
        if m.group(1) == y:
            return folder, ""
        if parts[n] == m.group(0) and not m.group(2):  # папка-год: просто меняем год
            parts[n] = y
        elif full and len(full) == 10:  # папка проведения ГГГГ-ММ-ДД: своё проведение по дате документа
            parts[n] = full
        else:  # даты проведения нет – кладём в папку мероприятия, без чужого проведения
            parts = parts[:n]
        return "/".join(parts), "Год папки исправлен на %s по дате документа – проверьте" % y
    return folder, ""


def learn(items, decisions):
    st = vecs()
    pos, V = st["pos"], st["v"]
    moves = [(k, d) for k, d in decisions.items() if d.get("decision") == "move" and d.get("to") and k in pos
             and d.get("choice") not in ("fix_name", "fix_ext") and "разобрать" not in d["to"].lower()]  # только переименование – не решение о папке
    und = [i for i in items if i["key"] not in decisions or decisions[i["key"]].get("decision") in ("undo", "defer", "rename")]
    out = {}
    names = {i["key"]: i["name"] for i in items}
    if moves:
        D = V[[pos[k] for k, _ in moves]]
        ks = [i for i in und if i["key"] in pos]
        if ks:
            S = V[[pos[i["key"]] for i in ks]] @ D.T
            for row, i in zip(S, ks):
                j = int(row.argmax())
                if row[j] >= THR:
                    k2, d = moves[j]
                    to = d["to"]
                    f = to[len(i["root"]) + 1:] if to.startswith(i["root"] + "/") else to
                    why = "похож на «%s», который вы положили в эту папку" % names.get(k2, k2)
                    f, note = fix_year(f, i)
                    out[i["key"]] = {"folder": f, "why": why + (". " + note if note else ""),
                                     "pct": int(round(float(row[j]) * 100)), "src": "decision", "like": k2, "year_fixed": bool(note)}
    for i in und:
        if i["key"] in out:
            continue
        v = i.get("final") or i.get("gemma") or {}
        hay = " ".join([i["name"], v.get("name") or "", v.get("type") or "", v.get("subject") or ""]).lower().replace("_", " ").replace("-", " ")
        for rx, folder, why in RULES:
            if re.search(rx, hay):
                if (v.get("folder") or "").strip("/").startswith(folder):
                    break
                out[i["key"]] = {"folder": folder, "why": "новая папка по вашим указаниям: " + why, "pct": None, "src": "rule"}
                break
    return out
