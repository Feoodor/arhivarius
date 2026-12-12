"""Уроки из ручных правок владелец (user_examples.jsonl + decisions.jsonl) → DATA/learned_rules.json.

Каждая ручная правка сравнивается с предложением модели: что убрано или добавлено в имени (метка Исх/Вх, тип, «Прочее»),
куда перенесена папка. Повторяющиеся правки (≥ MIN раз) становятся правилами:
  * replace  – безопасная замена в имени (тип А → тип Б в папках вида …);
  * cap      – потолок уверенности, когда модель кладёт файл в папку, которую вы обычно меняете;
  * hint     – подсказка в промпт модели (prompt_block) – «вы обычно делаете так».
Правила видны и выключаются в интерфейсе («Уроки ИИ»), включённые применяет quality.check() и добавляют в промпт.

  python lessons.py          – пересчитать и показать правила
  import lessons; lessons.rebuild(); lessons.prompt_block()
"""
import collections, json, os, re, unicodedata
from common import DATA

OUT = os.path.join(DATA, "learned_rules.json")
MIN = int(os.environ.get("LESSON_MIN", 2))
MARK = re.compile(r"(?:^|_)(Исх|Вх)(?:-\d+)?(?=_)")


def _rows(p):
    p = os.path.join(DATA, p)
    out = []
    if os.path.exists(p):
        for l in open(p, encoding="utf-8"):
            try:
                out.append(json.loads(l))
            except ValueError:
                pass
    return out


def _nfc(s):
    return unicodedata.normalize("NFC", s or "")


def _type(n):
    import quality
    return quality.name_type(n)


def _mark(n):
    m = MARK.search(_nfc(n))
    return m.group(1) if m else ""


def _area(folder):
    """Обобщённая папка для правила: первые 3 уровня без годов."""
    parts = [p for p in (folder or "").strip("/").split("/") if p and not re.match(r"^(19|20)\d{2}", p)]
    return "/".join(parts[:3])


def mine():
    ex = _rows("user_examples.jsonl")
    last = {}
    for d in _rows("decisions.jsonl"):  # правка, которую потом отменили, – не урок
        if d.get("key"):
            last[d["key"]] = d.get("decision")
    ex = [e for e in ex if last.get(e.get("key")) != "undo"]
    old_rules = {r["id"]: r for r in (json.load(open(OUT, encoding="utf-8")) if os.path.exists(OUT) else [])}
    type_sw, mark_sw, folder_sw, prochee = collections.Counter(), collections.Counter(), collections.Counter(), []
    samples = collections.defaultdict(list)
    for e in ex:
        mn, nn = _nfc(e.get("model_name")), _nfc(e.get("new_name"))
        mf, nf = (e.get("model_folder") or "").strip("/"), (e.get("folder") or "").strip("/")
        if not nn:
            continue
        if "Прочее" in mn and "Прочее" not in nn:
            prochee.append(nn)
        ta, tb = _type(mn), _type(nn)
        if ta and tb and ta != tb:
            k = (ta, tb, _area(nf))
            type_sw[k] += 1
            samples[("type",) + k].append(nn)
        ma, mb = _mark(mn), _mark(nn)
        if ma != mb:
            k = (ma or "—", mb or "—", nf.split("/")[0] if nf else "")
            mark_sw[k] += 1
            samples[("mark",) + k].append(nn)
        if mf and nf and _area(mf) != _area(nf):
            k = (_area(mf), _area(nf))
            folder_sw[k] += 1
            samples[("folder",) + k].append(nn)
    rules = []

    def add(rid, **kw):
        r = {"id": rid, "on": old_rules.get(rid, {}).get("on", True), **kw}
        rules.append(r)

    if prochee:
        add("no-prochee", kind="hint", count=len(prochee), msg="Слово «Прочее» в имени не пишется", examples=prochee[:3])
    for (ta, tb, area), c in type_sw.items():
        if c >= MIN:
            add(f"type:{ta}>{tb}:{area}", kind="replace", count=c, msg=f"В папках «{area}» вы меняете тип {ta} → {tb}",
                when_area=area, replace=[f"(^|_){re.escape(ta)}_", rf"\g<1>{tb}_"], examples=samples[("type", ta, tb, area)][:3])
    for (ma, mb, drive), c in mark_sw.items():
        if c >= MIN:
            add(f"mark:{ma}>{mb}:{drive}", kind="hint", count=c,
                msg=f"На диске «{drive or 'отдела'}» вы меняете метку {ma} → {mb}", examples=samples[("mark", ma, mb, drive)][:3])
    for (fa, fb), c in folder_sw.items():
        if c >= MIN:
            add(f"folder:{fa}>{fb}", kind="cap", count=c, cap=70, when_area=fa,
                msg=f"Файлы, которые модель кладёт в «{fa}», вы {c} раз переносили в «{fb}» – проверьте", examples=samples[("folder", fa, fb)][:3])
    rules.sort(key=lambda r: -r["count"])
    return rules


def rebuild():
    rules = mine()
    json.dump(rules, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return rules


def load():
    return json.load(open(OUT, encoding="utf-8")) if os.path.exists(OUT) else rebuild()


def toggle(rid, on):
    rules = load()
    for r in rules:
        if r["id"] == rid:
            r["on"] = bool(on)
    json.dump(rules, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return rules


def prompt_block(limit=12):
    """Блок для промпта модели: «как владелец поправляет имена и папки»."""
    rs = [r for r in load() if r.get("on", True)][:limit]
    if not rs:
        return ""
    lines = ["УРОКИ ИЗ РУЧНЫХ ПРАВОК ФЁДОРА (учитывай их):"]
    for r in rs:
        ex = "; ".join(r.get("examples") or [])[:160]
        msg = r["msg"].replace(" – проверьте", "").replace("вы ", "владелец ").replace("Вы ", "владелец ")  # подсказка для модели, не для человека
        msg = re.sub(r"(владелец(?: \d+ раз[а]?)? [а-яё]+?)ли\b", r"\1л", msg)
        lines.append(f"- {msg} (раз: {r['count']})" + (f" – например: {ex}" if ex else ""))
    return "\n".join(lines)


if __name__ == "__main__":
    for r in rebuild():
        print(("✓ " if r["on"] else "· ") + f"[{r['kind']}] {r['msg']}  ×{r['count']}")
