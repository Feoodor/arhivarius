"""Стандарт имени v2: сборка имени из фактов (тип, дата, номер, корреспондент, тема) и проверка шаблона.

Вынесено без изменений из step8_decide.py (12.12.2026), чтобы те же функции без побочных эффектов (нет сети,
нет DATA) вызывали мост в Скрижали (bridge/skr_jsonl.py) и тесты; step8_decide.py импортирует их отсюда.
JS-перенос с проверкой совпадения: os/ui/files/core/names.js (test_files.mjs). Только стандартная библиотека.
"""
import datetime, os, re, unicodedata

TYPES = ["Акт", "Анкета", "Анонс", "Афиша", "Благодарность", "Благословение", "Буклет", "Диплом", "Доверенность", "Договор",
         "Допсоглашение", "Заявка", "Заявление", "Инструкция", "Информписьмо", "Книга", "Концепция", "Новость", "Обращение",
         "Определение", "Отзыв", "Отчёт", "Письмо", "План", "Положение", "Послание", "Постановление", "Презентация",
         "Приглашение", "Приказ", "Программа", "Протокол", "Распоряжение", "Рапорт", "Резолюция", "Решение", "Смета",
         "Согласие", "Список", "Справка", "Статья", "Сценарий", "Указ", "Устав", "Финансовый", "Характеристика",
         "Ходатайство", "Циркуляр", "Прошение", "Методический-материал", "Шаблон", "Прочее"]
DATE_RE = re.compile(r"^\d{4}(-\d{2}(-\d{2})?)?$")


def _part(s, n=70):
    s = re.sub(r"-{2,}", "-", re.sub(r"[^\w\-]+", "-", s or "").strip("-"))
    if len(s) > n:  # обрезать по границе слова, не посередине
        s = s[:n].rpartition("-")[0] or s[:n]
    return s.strip("-")


SMALL = {"в", "во", "на", "и", "к", "ко", "с", "со", "по", "о", "об", "от", "до", "для", "за", "из", "при", "у", "а", "или"}


def title(s):
    """Каждое значимое слово с заглавной; предлоги и союзы строчные; аббревиатуры не трогать."""
    ws = s.split("-")
    return "-".join(w if (w.isupper() and len(w) > 1) or (i and w.lower() in SMALL) else w[:1].upper() + w[1:]
                    for i, w in enumerate(ws) if w)


def name_date(f):
    """ГГГГ / ГГГГ-ММ / ГГГГ-ММ-ДД; промежуток – ГГГГ-ММ-ДД--ДД или --ММ-ДД."""
    d, e = (f.get("name_date") or "").strip(), (f.get("date_end") or "").strip()
    if not DATE_RE.match(d):
        return ""
    if len(d) == 10 and len(e) == 10 and DATE_RE.match(e) and e > d:
        return d + "--" + (e[8:] if e[:7] == d[:7] else e[5:])
    return d


def propose_name(f, old, limit=90, modified=""):
    """Стандарт v2: ДАТА_[Исх-012|Исх|Вх|Вх-015]_[Тип]_Тема[_для_|_из_Корреспондент][_скан].ext
    Исх без номера – просто «Исх» (как «Вх»); тип «Прочее» в имя не пишется."""
    ext = os.path.splitext(old)[1]
    date, typ = name_date(f), f.get("doc_type", "")
    if not f.get("subject") or not typ:
        return ""
    if typ == "Прочее":
        typ = ""
    raw = (f.get("number") or "").strip().lstrip("№").strip()
    corr = title(_part(f.get("correspondent", ""), 35))
    d = f.get("direction")
    mark, tail = "", ""
    if d == "исходящий":
        mark = f"Исх-{int(raw):03d}" if raw.isdigit() else "Исх"
        tail = f"для_{corr}" if corr and f.get("add_addressee") else ""
    elif d == "входящий":
        mark = f"Вх-{int(raw):03d}" if raw.isdigit() else "Вх"
        tail = f"из_{corr}" if corr else ""
    suffix = "_скан" if f.get("signed_scan") else ""
    if not date and re.match(r"\d{4}", modified or ""):
        suffix = f"_(около-{modified[:4]})" + suffix  # дата файла – предварительная, в скобках
    fixed = "_".join(x for x in [date, mark, typ] if x)
    room = limit - len(fixed) - len(tail) - len(suffix) - len(ext) - 2
    subj = title(_part(f.get("subject", ""), max(room, 32)))
    while "-" in subj and subj.rpartition("-")[2].lower() in SMALL:  # не обрывать тему на предлоге
        subj = subj.rpartition("-")[0]
    return unicodedata.normalize("NFC", "_".join(x for x in [fixed, subj, tail] if x) + suffix + ext)


NAME_RE = re.compile(r"^(\d{4}(-\d{2}(-\d{2}(--\d{2}(-\d{2})?)?)?)?_)?((Исх(-\d{3,4})?|Вх(-\d{3,4})?)_)?((" +
                     "|".join(map(re.escape, [t for t in TYPES if t != "Прочее"])) + r")_)?[^\s_.]+(_(для|из)_[^\s_.]+)?(_v\d+)?(_\(около-\d{4}\))?(_скан)?(_старое)?\.[\w]+$")


DATE_PART_RE = re.compile(r"^(\d{4})(?:-(\d{2})(?:-(\d{2})(?:--(\d{2})(?:-(\d{2}))?)?)?)?(?=_)")


def _dates_valid(n):
    m = DATE_PART_RE.match(n)
    if not m:
        return True
    y, mo, d, e1, e2 = m.groups()
    try:
        if mo and not 1 <= int(mo) <= 12:
            return False
        if d:
            datetime.date(int(y), int(mo), int(d))
        if e1:
            if e2:
                datetime.date(int(y), int(e1), int(e2))
            else:
                datetime.date(int(y), int(mo), int(e1))
    except ValueError:
        return False
    return True


def name_ok(n):
    return (bool(NAME_RE.match(n)) and _dates_valid(n) and len(n) <= 100
            and not re.match(r"^(\d{4}-\d{2}-\d{2})_\1", n))
