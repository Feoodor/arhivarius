"""Уроки из ручных правок владелец (user_examples.jsonl + decisions.jsonl) → DATA/learned_rules.json.

Каждая ручная правка сравнивается с предложением модели: что убрано или добавлено в имени (метка Исх/Вх, тип, «Прочее»),
куда перенесена папка. Повторяющиеся правки (≥ MIN раз) становятся правилами:
  * replace  – безопасная замена в имени (тип А → тип Б в папках вида …);
  * cap      – потолок уверенности, когда модель кладёт файл в папку, которую вы обычно меняете;
               одно правило на исходную папку: все ваши переносы из неё вместе («в А – 12, в Б – 6»);
               если почти всё уходит в одно место (≥ 60 %) – это ещё и подсказка папки (redirect);
               единичные переносы (меньше MIN) в правило не входят;
  * hint     – подсказка в промпт модели (prompt_block) – «вы обычно делаете так».
У каждого правила два текста: msg – для вас в интерфейсе, ai – для модели (prompt_block).
Правила видны и выключаются в интерфейсе («Уроки ИИ»), включённые применяет quality.check() и добавляют в промпт.

  python lessons.py          – пересчитать и показать правила
  import lessons; lessons.rebuild(); lessons.prompt_block()
"""
import collections, json, os, re, unicodedata
from common import DATA

OUT = os.path.join(DATA, "learned_rules.json")
MIN = int(os.environ.get("LESSON_MIN", 2))
MARK = re.compile(r"(?:^|_)(Исх|Вх)(?:-\d+)?(?=_)")
JUNK = re.compile(r"(^|/)(Удалить|_Карантин_Архивариус|Мусор)(/|$)", re.I)


def times(n):
    """«2 раза», «5 раз», «21 раз»."""
    return "%d раз%s" % (n, "а" if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else "")


def _uniq(xs, k=3):
    out = []
    for x in xs:
        if x and x not in out:
            out.append(x)
        if len(out) >= k:
            break
    return out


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
            samples[("type",) + k].append("%s → %s" % (mn, nn) if mn else nn)
        ma, mb = _mark(mn), _mark(nn)
        if ma != mb:
            k = (ma or "—", mb or "—", nf.split("/")[0] if nf else "")
            mark_sw[k] += 1
            samples[("mark",) + k].append("%s → %s" % (mn, nn) if mn else nn)
        if mf and nf and _area(mf) != _area(nf):
            k = (_area(mf), _area(nf))
            folder_sw[k] += 1
            samples[("folder",) + k].append(nn)
    rules = []

    def add(rid, **kw):
        r = {"id": rid, "on": old_rules.get(rid, {}).get("on", True), **kw}
        rules.append(r)

    if prochee:
        add("no-prochee", kind="hint", count=len(prochee), msg="Слово «Прочее» в имени не пишется", examples=_uniq(prochee),
            ai="Слово «Прочее» в имя не пиши: если тип не подходит, часть «Тип» пропускается.")
    for (ta, tb, area), c in type_sw.items():
        if c >= MIN:
            add(f"type:{ta}>{tb}:{area}", kind="replace", count=c, msg=f"В папках «{area}» вы меняете тип {ta} → {tb} ({times(c)})",
                when_area=area, replace=[f"(^|_){re.escape(ta)}_", rf"\g<1>{tb}_"], examples=_uniq(samples[("type", ta, tb, area)]),
                ai=f"В папках «{area}» тип «{ta}» владелец исправляет на «{tb}».")
    for (ma, mb, drive), c in mark_sw.items():
        if c >= MIN:
            what = {"—": "без метки"}.get
            add(f"mark:{ma}>{mb}:{drive}", kind="hint", count=c,
                msg=f"На диске «{drive or 'отдела'}» вы меняете метку {what(ma, ma)} → {what(mb, mb)} ({times(c)})",
                examples=_uniq(samples[("mark", ma, mb, drive)]),
                ai=f"На диске «{drive or 'отдела'}» владелец исправляет метку {what(ma, ma)} на {what(mb, mb)} – проверь направление документа.")
    by_src = collections.defaultdict(list)  # одно правило на исходную папку: все переносы из неё вместе
    for (fa, fb), c in folder_sw.items():
        by_src[fa].append((c, fb))
    for fa, tos in by_src.items():
        tos = sorted(((c, fb) for c, fb in tos if c >= MIN), key=lambda x: -x[0])  # единичные переносы – не урок
        if not tos or JUNK.search(fa):  # вынутое из карантина – не ошибка модели
            continue
        total = sum(c for c, _ in by_src[fa])
        top_c, top = tos[0]
        old = [r for rid, r in old_rules.items() if rid == f"folder:{fa}" or rid.startswith(f"folder:{fa}>")]
        ex = _uniq([n for _, fb in tos for n in samples[("folder", fa, fb)]])
        junk = [fb for _, fb in tos if JUNK.search(fb)]
        if len(tos) == 1 and top_c / total >= 0.6:
            msg = f"Файлы, которые модель кладёт в «{fa}», вы переносите в «{top}» ({top_c} из {total})"
            ai = (f"Не клади в «{fa}»: такие файлы владелец переносит в «{top}»" + (" – как ненужные" if JUNK.search(top) else "") + ".")
            kw = {"redirect": top}
        else:
            parts = ", ".join(f"«{fb}» – {c}" for c, fb in tos[:4])
            msg = f"Из «{fa}» вы разносите файлы по разным папкам: {parts}"
            ai = f"«{fa}» – неточное место: владелец разносит такие файлы по папкам " + ", ".join(f"«{fb}»" for _, fb in tos[:4]) + \
                 " – выбирай по теме файла."
            kw = {}
        if junk:
            ai += (" Папка " if len(junk) == 1 else " Папки ") + ", ".join(f"«{j}»" for j in junk) + " – для ненужного."
        rules.append({"id": f"folder:{fa}", "on": all(r.get("on", True) for r in old) if old else True, "kind": "cap",
                      "count": total, "cap": 70, "when_area": fa, "msg": msg + " – проверьте", "ai": ai,
                      "targets": [{"folder": fb, "count": c} for c, fb in tos], "examples": ex, **kw})
    rules.sort(key=lambda r: -r["count"])
    return rules


def rebuild():
    rules = mine()
    json.dump(rules, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return rules


def load():
    if not os.path.exists(OUT):
        return rebuild()
    rules = json.load(open(OUT, encoding="utf-8"))
    if any(not r.get("ai") for r in rules):  # уроки старого формата (до 2.1.2) – пересобрать, включённость сохраняется
        try:
            return rebuild()
        except Exception:
            pass
    return rules


def toggle(rid, on):
    rules = load()
    for r in rules:
        if r["id"] == rid:
            r["on"] = bool(on)
    json.dump(rules, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return rules


def _ai_text(r):
    ai = r.get("ai")
    if not ai:  # правило старого формата (до пересборки)
        ai = r["msg"].replace(" – проверьте", "").replace("вы меняете", "владелец меняет").replace("вы ", "владелец ").replace("Вы ", "владелец ")
        ai = re.sub(r"(владелец(?: \d+ раз[а]?)? [а-яё]+?)ли\b", r"\1л", ai)
    return ai


def prompt_block(limit=12, skip_if_embedded=False):
    """Блок для промпта модели: «как владелец поправляет имена и папки» – по тексту ai каждого включённого правила.
    skip_if_embedded: уроки уже вписаны в сами правила (кнопка «Встроить уроки в правила») – второй раз не добавлять."""
    if skip_if_embedded and embedded_in_rules():
        return ""
    rs = [r for r in load() if r.get("on", True)][:limit]
    if not rs:
        return ""
    lines = ["УРОКИ ИЗ РУЧНЫХ ПРАВОК ФЁДОРА (это его решения – они важнее общих правил):"]
    for r in rs:
        ex = "; ".join(_uniq(r.get("examples") or [], 2))[:200]
        lines.append(f"- {_ai_text(r)} ({times(r.get('count', 0))})" + (f" Например: {ex}" if ex else ""))
    return "\n".join(lines)


# ---------- встроить уроки в «Правила для ИИ» (2.4.0) ----------
EMB_BEGIN = "<!-- УРОКИ ИЗ ПРАВОК: начало (раздел создан кнопкой «Встроить уроки в правила»; текст можно править) -->"
EMB_END = "<!-- УРОКИ ИЗ ПРАВОК: конец -->"
_EMB_RE = re.compile(re.escape(EMB_BEGIN) + r".*?" + re.escape(EMB_END), re.S)
RULES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "archivist_rules.md")


def is_embedded(text):
    return EMB_BEGIN in (text or "")


def embedded_in_rules(path=None):
    try:
        return is_embedded(open(path or RULES_FILE, encoding="utf-8").read())
    except OSError:
        return False


def rules_section(limit=30, rules=None, today=None):
    """Раздел «Выученное из ваших правок» для archivist_rules.md: все включённые уроки (до limit), по их тексту для модели."""
    rs = [r for r in (load() if rules is None else rules) if r.get("on", True)][:limit]
    if not rs:
        raise ValueError("нет включённых уроков: встраивать нечего")
    import datetime
    lines = [EMB_BEGIN, "## Выученное из ваших правок", "",
             "Составлено %s из ручных правок владелец (страница «Уроки ИИ»). Это его решения: если они спорят с общими правилами выше – верны они." %
             (today or datetime.date.today().strftime("%d.%m.%Y")), ""]
    for r in rs:
        ex = "; ".join(_uniq(r.get("examples") or [], 2))[:200]
        lines.append(f"- {_ai_text(r)} ({times(r.get('count', 0))})." + (f" Например: {ex}" if ex else ""))
    lines += ["", EMB_END]
    return "\n".join(lines)


def embed(text, rules=None, limit=30, today=None):
    """Вернуть текст правил с разделом уроков: прежний раздел (между метками) заменяется, иначе добавляется в конец."""
    sec = rules_section(limit, rules, today)
    text = (text or "").replace("\r\n", "\n")
    if is_embedded(text):
        return _EMB_RE.sub(lambda m: sec, text, count=1)
    return text.rstrip("\n") + "\n\n" + sec + "\n"


def embed_draft(live_text, draft_path, rules=None, limit=30, today=None):
    """Собрать черновик новой редакции «Правил для ИИ»: основа – уже лежащий черновик (если он отличается от действующих правил),
    иначе действующий текст; в неё вписан раздел уроков. Записывает draft_path, возвращает {"text", "based_on", "lines"}."""
    based = "действующих правил"
    base = live_text
    try:
        d = open(draft_path, encoding="utf-8").read()
        if d.strip() and d.strip() != (live_text or "").strip():
            base, based = d, "уже лежавшего черновика"
    except OSError:
        pass
    new = embed(base, rules, limit, today)
    os.makedirs(os.path.dirname(draft_path), exist_ok=True)
    open(draft_path, "w", encoding="utf-8", newline="\n").write(new)
    n = sum(1 for l in new.split(EMB_BEGIN, 1)[1].split(EMB_END, 1)[0].splitlines() if l.startswith("- "))
    return {"text": new, "based_on": based, "lines": n}


if __name__ == "__main__":
    for r in rebuild():
        print(("✓ " if r["on"] else "· ") + f"[{r['kind']}] {r['msg']}  ×{r['count']}")
