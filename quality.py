"""Проверка предложений моделей кодом и честная уверенность (замечания владелец 11.12.2026).

Модель могла написать «100%», когда год в имени и год папки разные, ставить «Прочее», путать входящее и исходящее
и не указывать храм в отчётах из папки «Благочиния». Этот модуль проверяет каждое предложение (имя + папка + текст)
без ИИ и возвращает:
  name    – имя после безопасных исправлений (убрано «Прочее», тип «Буклет» в папке буклетов, метка Исх/Вх по тексту);
  pct     – уверенность после поправок (не выше «потолков» проверок);
  checks  – список {code, level: ok|warn|bad, msg, cap, fix}: показывается в карточке «Почему такая уверенность».

  import quality; q = quality.check(name, folder, text, pct, root="Основной архив", variants=[...])
  python quality.py "<имя>" "<папка>" [файл_с_текстом]     – проверить одно предложение из командной строки

Правила в тексте – в prompts/rules_compact.md; выученные из ваших правок – в DATA/learned_rules.json (lessons.py).
"""
import json, os, re, sys, unicodedata

YEAR = re.compile(r"(?<!\d)((?:19|20)\d{2})(?!\d)")
LEAD_DATE = re.compile(r"^((?:19|20)\d{2})(?:-(\d{2}))?(?:-(\d{2}))?(?:--[\d-]+)?_")
ABOUT = re.compile(r"\(около-((?:19|20)\d{2})(?:--(?:19|20)?\d{2,4})?\)")
MARK = re.compile(r"(?:^|_)(Исх|Вх)(?:-(\d{1,4}))?(?=_)")
FOLDER_YEAR = re.compile(r"^((?:19|20)\d{2})(?:[-–](\d{2}))?(?:[-–](\d{2}))?(?:$|[\s_–-])")
RANGE = re.compile(r"((?:19|20)\d{2})\s*[-–]\s*((?:19|20)\d{2})")

# Владелец архива = диск. Как узнать «его» шапку/подпись в тексте.
OWNER_PATTERNS = {}  # владелец архива → как узнать его шапку или подпись в тексте
FOREIGN_HEAD = re.compile(r"учреждени\w+ образования|университет|министерств|исполнительн\w+ комитет|исполком|синодальн\w+ отдел|"
                          r"благочини|управлени\w+ по делам|гимнази|средн\w+ школ|колледж|епархиальн\w+ управлени|"
                          r"белорусск\w+ православн\w+ церк\w+\s*\n|митрополит\w*\s+минск", re.I)
TO_BISHOP = re.compile(r"его\s+(?:высоко)?преосвященству|ваше\s+(?:высоко)?преосвященство|владыко|высокопреосвященнейш", re.I)
TO_OWNER_MO = re.compile(r"(?:председателю|координатору|руководителю)\s+молод[её]жн\w*\s+отдел|в\s+молод[её]жн\w*\s+отдел", re.I)
ASK = re.compile(r"\bпрошу\b|\bходатайствую\b|\bдокладываю\b|\bпредставляю\b|\bнаправляю\b", re.I)
OUT_TYPES = {"Рапорт", "Прошение", "Ходатайство", "Заявка"}
# Финансовые документы и договоры: шапка владельца ничего не говорит о направлении (счёт ему или от него) –
# метку не трогаем, если в тексте нет явного «покупатель/плательщик: <владелец>».
NEUTRAL_TYPES = {"Финансовый", "Договор", "Допсоглашение", "Акт", "Доверенность", "Смета"}
FIN_TEXT = re.compile(r"сч[её]т\w*\s*(?:№|на\s+оплату|-?\s*фактур)|товарн\w+\s+накладн|акт\w*\s+(?:выполненных|оказанных|сверки)|кассов\w+\s+чек", re.I)
BUYER = re.compile(r"(?:покупатель|плательщик|заказчик|грузополучатель)\s*[:\-–]?\s*([^\n]{0,80})", re.I)
SELLER = re.compile(r"(?:поставщик|продавец|исполнитель|грузоотправитель)\s*[:\-–]?\s*([^\n]{0,80})", re.I)
INTERNAL_TYPES = {"План", "Сценарий", "Список", "Смета", "Методический-материал", "Буклет", "Книга", "Шаблон", "Презентация",
                  "Статья", "Концепция", "Анкета", "Программа", "Новость", "Афиша", "Анонс"}
# Личные документы человека (диплом, согласие на обработку данных) – метку Вх/Исх не ставим (указание владелец 13.12.2026)
PERSONAL_TYPES = {"Диплом", "Согласие"}
TEMPLE = re.compile(r"(?:приход\w*\s+)?(?:храм\w*|церкв\w*|собор\w*)\s+(?:в\s+честь\s+|во\s+имя\s+)?"
                    r"((?:святит\w+|свят\w+|преподобн\w+|великомучени\w+|апостол\w+|архангел\w+|пророк\w+|иконы|рождеств\w+|"
                    r"покрова|успени\w+|вознесени\w+|воскресени\w+|троиц\w+|преображени\w+|казанск\w+|петра|[А-ЯЁ][а-яё]+)"
                    r"(?:[\s\-]+[А-ЯЁа-яё\.]+){0,6}?)(?=\s*(?:г\.|д\.|аг\.|[,\n;:]|$|\s+(?:минск|брест|витебск|гомел|гродн|могил[её]в)))", re.I)
TYPES_IN_NAME = None  # заполняется лениво из step8_decide.TYPES


def _types():
    global TYPES_IN_NAME
    if TYPES_IN_NAME is None:
        try:
            import step8_decide as S8
            TYPES_IN_NAME = list(S8.TYPES)
        except Exception:
            TYPES_IN_NAME = ["Рапорт", "Прошение", "Отчёт", "Письмо", "Буклет", "Методический-материал", "Прочее"]
    return TYPES_IN_NAME


def nfc(s):
    return unicodedata.normalize("NFC", s or "")


def owner_of(folder, root=""):
    f = (folder or "").strip("/")
    head = f.split("/")[0] if f else ""
    for o in OWNER_PATTERNS:
        if head == o or (not head or head in ("Документы", "Направления деятельности")) and root == o:
            return o
    if head.startswith("Приход") or head in OWNER_PATTERNS:
        return head
    return root or "Основной архив"


def name_years(name):
    """Годы из начала имени (дата) и из «(около-ГГГГ)»; (точный, около)."""
    n = nfc(name)
    m = LEAD_DATE.match(n)
    a = ABOUT.search(n)
    return (m.group(1) if m else None), (a.group(1) if a else None)


def folder_years(folder):
    """Годы, явно заданные папками пути: «2025», «2026-06-21», «… 2022-2024» (диапазон)."""
    out, ranges = set(), []
    for seg in (folder or "").split("/"):
        seg = seg.strip()
        m = FOLDER_YEAR.match(seg)
        if m:
            out.add(m.group(1))
            continue
        r = RANGE.search(seg)
        if r:
            ranges.append((int(r.group(1)), int(r.group(2))))
        elif re.search(r"(?:^|\s)((?:19|20)\d{2})\s*(?:год|г\.)?$", seg):
            out.add(re.search(r"((?:19|20)\d{2})", seg).group(1))
    return out, ranges


def _head_tail(text):
    t = text or ""
    return t[:500], t[-700:] if len(t) > 700 else t


def _folder_dir(f):
    if re.search(r"(?:^|/)исходящие(?:/|$)", f):
        return "Исх"
    if re.search(r"(?:^|/)входящие(?:/|$)", f):
        return "Вх"
    return None


def _text_direction(text, owner, doc_type, f):
    """Направление только по тексту: (метка|''|None, сила, причина)."""
    if not text or len(text.strip()) < 40:
        return None, 0, "текста нет – направление по тексту не проверить"
    head, tail = _head_tail(text)
    pats = [re.compile(p, re.I) for p in OWNER_PATTERNS.get(owner, [])]
    is_own = lambda s: any(p.search(s or "") for p in pats)
    if doc_type in ("Договор", "Допсоглашение", "Доверенность"):
        return None, 0, "договор – метку Вх/Исх по тексту не определяю"
    # счета и акты: только явная роль владельца
    if doc_type in NEUTRAL_TYPES or FIN_TEXT.search(text[:1500]):
        b, sl = BUYER.search(text[:3000]), SELLER.search(text[:3000])
        if b and is_own(b.group(1)):
            return "Вх", 2, "счёт/договор: владелец указан покупателем (плательщиком, заказчиком)"
        if sl and is_own(sl.group(1)):
            return "Исх", 1, "счёт/договор: владелец указан поставщиком (исполнителем)"
        return None, 0, "финансовый документ или договор – по шапке направление не определить"
    to_owner = bool(TO_OWNER_MO.search(head)) if owner == "Основной архив" else False
    if to_owner:  # «Председателю молодёжного отдела…» – это адресат, а не шапка владельца
        head, tail = TO_OWNER_MO.sub(" ", head), TO_OWNER_MO.sub(" ", tail)
        addr = re.compile(r"(?:председателю|координатору|руководителю)[^\n]{0,80}", re.I)
        head, tail = addr.sub(" ", head), addr.sub(" ", tail)
    own_head, own_sign = is_own(head), is_own(tail)
    foreign = bool(FOREIGN_HEAD.search(head))
    to_bishop = bool(TO_BISHOP.search(head))
    if own_sign and (to_bishop or ASK.search(text[:2000])) and not foreign:
        return "Исх", 2, "подпись владельца, документ адресован архиерею или содержит просьбу"
    if doc_type in PERSONAL_TYPES:
        return "", 1, "личный документ (тип %s) – без метки Вх/Исх" % doc_type
    if doc_type in INTERNAL_TYPES and not to_bishop and not to_owner:
        return "", 1, "внутренний документ (тип %s): шапка своя, адресата нет" % doc_type
    if own_head and not to_owner:
        return "Исх", 2, "шапка владельца в начале документа"
    if to_owner and not own_sign:
        return "Вх", 2, "документ адресован молодёжному отделу"
    if "благочини" in f or "присланные" in f:
        return "Вх", 1, "папка присланных отчётов благочиний"
    if foreign and not own_sign:
        return "Вх", 1, "шапка другой организации"
    if doc_type in OUT_TYPES and "прошения - рапорты" in f and not foreign:
        return "Исх", 1, "рапорт/прошение в папке «Прошения - Рапорты»"
    if doc_type in OUT_TYPES and not foreign and not to_owner and (to_bishop or ASK.search(text[:2000])):
        # 13.12: рапорт с одной датой, без номера и без узнаваемой подписи – по смыслу всё равно исходящий
        return "Исх", 1, "рапорт/прошение без исходящего номера – по смыслу исходящий"
    if doc_type in INTERNAL_TYPES:
        return "", 1, "внутренний документ (тип %s)" % doc_type
    return None, 0, "направление по тексту не определено"


def detect_direction(text, owner, doc_type="", folder=""):
    """('Исх'|'Вх'|'' – внутренний|None – неясно, сила 0..2, причина, папка_спорит).

    Сильная улика из текста (подпись владельца + просьба к архиерею, адресат – отдел) важнее папки «Входящие/Исходящие»:
    если они спорят, верим тексту и помечаем папку как ошибочную (прошение прихода, положенное в «Входящие»)."""
    f = (folder or "").lower()
    fd = _folder_dir(f)
    want, strength, why = _text_direction(text, owner, doc_type, f)
    if fd:
        name = "Исходящие" if fd == "Исх" else "Входящие"
        if want and want != fd and strength >= 2:
            return want, 2, f"{why}; папка «{name}» не подходит", True
        return fd, 2, f"папка «{name}»" + (f" ({why})" if want == fd else ""), False
    return want, strength, why, False


def temple_from_text(text):
    m = TEMPLE.search(text or "")
    if not m:
        return ""
    t = re.sub(r"\s+", " ", m.group(1)).strip(" .,-")
    words = [w for w in re.split(r"[\s\-]+", t) if w and w.lower() not in ("в", "честь", "во", "имя")][:6]
    return "Храм-" + "-".join(w[:1].upper() + w[1:] for w in words)


def set_mark(name, mark):
    """Поставить/убрать метку Исх/Вх (номер сохраняется)."""
    base, ext = os.path.splitext(nfc(name))
    num, keep = None, []
    for i, p in enumerate(base.split("_")):
        mm = re.fullmatch(r"(Исх|Вх)(?:-(\d{1,4}))?", p)
        if mm and i <= 2:
            num = mm.group(2)
            continue
        keep.append(p)
    if mark:
        lab = mark + ("-" + num if num else "")
        pos = 1 if keep and re.fullmatch(r"(?:19|20)\d{2}(?:-\d{2}){0,2}(?:--[\d-]+)?", keep[0]) else 0
        keep.insert(pos, lab)
    return "_".join(keep) + ext


def drop_type(name, typ):
    n = nfc(name)
    return re.sub(r"(^|_)" + re.escape(typ) + r"_", r"\1", n, count=1)


def name_type(name):
    parts = os.path.splitext(nfc(name))[0].split("_")
    for p in parts[:4]:
        if p in _types():
            return p
    return ""


def area_of(folder):
    """Обобщённая папка для выученных правил: первые 3 уровня без годов (lessons.py)."""
    parts = [p for p in (folder or "").strip("/").split("/") if p and not re.match(r"^(19|20)\d{2}", p)]
    return "/".join(parts[:3]).lower().replace("ё", "е")


def load_learned(data_dir=None):
    try:
        from common import DATA
        data_dir = data_dir or DATA
    except Exception:
        pass
    p = os.path.join(data_dir or ".", "learned_rules.json")
    try:
        return [r for r in json.load(open(p, encoding="utf-8")) if r.get("on", True)]
    except (OSError, ValueError):
        return []


ORIG_DATE = [re.compile(r"(?<!\d)((?:19|20)\d{2})[-_.](\d{2})[-_.](\d{2})(?!\d)"),   # 2026-04-03, 2026_04_03
             re.compile(r"(?<!\d)(\d{2})[._-](\d{2})[._-]((?:19|20)\d{2})(?!\d)")]   # 03.04.2026


def orig_date(fname):
    """Полная дата из исходного имени файла, если она там есть (ГГГГ-ММ-ДД)."""
    for i, rx in enumerate(ORIG_DATE):
        m = rx.search(nfc(fname or ""))
        if m:
            y, mo, d = (m.group(1), m.group(2), m.group(3)) if i == 0 else (m.group(3), m.group(2), m.group(1))
            if 1 <= int(mo) <= 12 and 1 <= int(d) <= 31:
                return f"{y}-{mo}-{d}"
    return None


def name_date_span(name):
    """Дата или диапазон из начала нового имени: «2026-07-23--26» → ('2026-07-23', '2026-07-26')."""
    m = re.match(r"^((?:19|20)\d{2}-\d{2}-\d{2})(?:--(\d{2}(?:-\d{2})?))?_", nfc(name or ""))
    if not m:
        return None
    a = m.group(1)
    if not m.group(2):
        return a, a
    tail = m.group(2).split("-")
    b = a[:8] + tail[-1] if len(tail) == 1 else a[:5] + tail[0] + "-" + tail[1]
    return a, b


def check(name, folder, text="", pct=None, root="", variants=None, learned=None, settings=None, orig_name=None):
    """Главная функция. variants – папки других моделей (для «модели расходятся»);
    orig_name – исходное имя файла (если в нём есть дата, сверяем с датой в новом имени)."""
    st = settings or {}
    orig = nfc(name)
    n = orig
    checks = []
    folder = (folder or "").strip().strip("/")
    owner = owner_of(folder, root)
    typ = name_type(n)

    def add(code, level, msg, cap=None, fix=None):
        checks.append({"code": code, "level": level, "msg": msg, "cap": cap, "fix": fix})

    # 1. «Прочее» в имени не пишется (владелец 11.12)
    if typ == "Прочее":
        n = drop_type(n, "Прочее")
        add("prochee", "fix", "убрано слово «Прочее»: если тип не подходит, тип не пишется", fix=n)
        typ = name_type(n)
    # 2. Буклет в папке буклетов
    if typ == "Методический-материал" and "буклет" in folder.lower():
        n = n.replace("_Методический-материал_", "_Буклет_", 1) if "_Методический-материал_" in n else re.sub(r"^Методический-материал_", "Буклет_", n)
        add("booklet", "fix", "в папке буклетов тип – «Буклет»", fix=n)
        typ = "Буклет"
    # 3. Год имени ↔ год папки
    y, about = name_years(n)
    fy, ranges = folder_years(folder)
    if y and fy:
        if y in fy:
            add("year", "ok", f"год в имени ({y}) совпадает с папкой")
        else:
            add("year", "bad", f"год в имени {y}, а папка {', '.join(sorted(fy))} – выберите папку нужного года", cap=st.get("cap_year", 55))
            segs = folder.split("/")
            for i in range(len(segs) - 1, -1, -1):  # папка того же вида, но нужного года: «…/2025» → «…/2023»
                if re.fullmatch(r"(?:19|20)\d{2}", segs[i].strip()):
                    checks[-1]["fix_folder"] = "/".join(segs[:i] + [y] + segs[i + 1:])
                    break
    elif y and ranges:
        ok = any(a <= int(y) <= b for a, b in ranges)
        add("year", "ok" if ok else "bad", f"год {y} {'входит' if ok else 'не входит'} в период папки", cap=None if ok else st.get("cap_year", 55))
    elif about and fy and about not in fy:
        add("year", "warn", f"примерный год {about}, а папка {', '.join(sorted(fy))}", cap=75)
    # 3б. Дата в исходном имени ↔ дата в новом имени (люди часто пишут в имени дату документа)
    od, span = orig_date(orig_name), name_date_span(n)
    if od and span and not (span[0] <= od <= span[1]):
        add("date", "warn", f"в исходном имени дата {od}, а в новом – {span[0] if span[0] == span[1] else span[0] + '…' + span[1]}: "
            "проверьте, какая дата верна (документа или события)", cap=80)
    # 4. Входящее / исходящее относительно владельца диска
    m = MARK.search(n)
    have = m.group(1) if m else ""
    want, strength, why, folder_conflict = detect_direction(text, owner, typ, folder)
    folder_fix = None
    if folder_conflict:
        folder_fix = re.sub(r"(^|/)(Входящие|Исходящие)(?=/|$)", lambda mm: mm.group(1) + ("Исходящие" if want == "Исх" else "Входящие"), folder, count=1)
        add("folder_direction", "bad", f"по тексту {'исходящее' if want == 'Исх' else 'входящее'}, а папка «{'Входящие' if want == 'Исх' else 'Исходящие'}» – "
            f"лучше «{folder_fix}»", cap=60, fix=None)
        checks[-1]["fix_folder"] = folder_fix
    if want is not None and strength >= 1:
        if want and want != have:
            fixed = set_mark(n, want)
            lvl = "bad" if strength == 2 else "warn"
            add("direction", lvl, f"скорее {'исходящее' if want == 'Исх' else 'входящее'}: {why}" + (f" (в имени «{have}»)" if have else " (метки нет)"),
                cap=70 if strength == 2 else 80, fix=fixed)
            if strength == 2 and st.get("autofix_direction", True):
                n = fixed  # исправлено кодом по ясному признаку: уже не ошибка, но модель метку упустила – не выше 85%
                checks[-1].update(level="fix", cap=85, msg=checks[-1]["msg"] + " – метка исправлена")
                if want == "Исх":  # исходящее не бывает «из» самого владельца: «…_из_Приход-Храма-…» убираем
                    base, ext = os.path.splitext(n)
                    mm = re.search(r"_из_([^_]+)$", base)
                    pats = [re.compile(p, re.I) for p in OWNER_PATTERNS.get(owner, [])]
                    if mm and any(p.search(mm.group(1).replace("-", " ")) for p in pats):
                        n = base[:mm.start()] + ext
                        checks[-1]["fix"] = n
        elif not want and have and strength >= 1 and (typ in INTERNAL_TYPES or typ in PERSONAL_TYPES):
            add("direction", "warn", f"похоже на {'личный' if typ in PERSONAL_TYPES else 'внутренний'} документ ({why}), метка «{have}» может быть лишней", cap=85, fix=set_mark(n, ""))
        elif want == have and want:
            add("direction", "ok", f"{'исходящее' if want == 'Исх' else 'входящее'}: {why}")
    # 5. Отчёт из папки «Благочиния» – указан ли храм
    if ("благочини" in folder.lower() or "благочини" in n.lower()) and typ in ("Отчёт", "Рапорт", "") and "Храм" not in n:
        t = temple_from_text(text)
        if t:
            base, ext = os.path.splitext(n)
            if "_из_" in base:
                fixed = base.split("_из_")[0] + "_из_" + t + ext
            else:
                fixed = base + "_из_" + t + ext
            add("temple", "warn", f"в тексте указан храм ({t.replace('-', ' ')}) – это отчёт храма, а не всего благочиния", cap=75, fix=fixed)
            if st.get("autofix_temple", True):
                n = fixed
    # 6. Модели расходятся по папке
    vs = {re.sub(r"\s+", " ", (v or "").strip("/").lower().replace("ё", "е")) for v in (variants or []) if v}
    if len(vs) > 1:
        add("disagree", "warn", f"модели предлагают разные папки ({len(vs)})", cap=st.get("cap_disagree", 80))
    # 7. Выученные правила из ваших правок
    for r in (learned if learned is not None else []):
        try:
            if r.get("when_area") is not None and area_of(folder) != area_of(r["when_area"]):
                continue  # правило – ровно для этой папки, не для всех вложенных
            if r.get("when_folder") and not re.search(r["when_folder"], folder, re.I):
                continue
            if r.get("when_name") and not re.search(r["when_name"], n):
                continue
            if r.get("replace"):
                new = re.sub(r["replace"][0], r["replace"][1], n)
                if new != n:
                    add("learned", "fix", r.get("msg") or "правило из ваших правок", fix=new)
                    n = new
            elif r.get("cap"):
                add("learned", "warn", r.get("msg") or "правило из ваших правок", cap=int(r["cap"]))
                if r.get("redirect"):  # почти все такие файлы вы переносили в одно место – предложить его
                    checks[-1]["fix_folder"] = r["redirect"]
        except re.error:
            continue
    # итоговая уверенность
    caps = [c["cap"] for c in checks if c.get("cap")]
    base = pct if isinstance(pct, (int, float)) else None
    final = base
    if base is not None and caps:
        final = min(base, min(caps))
    if final is not None and base is not None and final >= 95 and any(c["level"] in ("warn", "bad") for c in checks):
        final = min(final, 90)  # 95–100 только без замечаний
    return {"name": n, "orig": orig, "changed": n != orig, "pct": final, "model_pct": base, "owner": owner, "checks": checks,
            "folder_fix": folder_fix}


if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) < 2:
        print(__doc__)
        sys.exit(0)
    txt = open(a[2], encoding="utf-8", errors="replace").read() if len(a) > 2 else ""
    print(json.dumps(check(a[0], a[1], txt, 100), ensure_ascii=False, indent=1))
