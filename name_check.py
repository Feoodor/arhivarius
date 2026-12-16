"""Проверка имени кодом ДО модели (идея владелец 10.12.2026): что не так с именем файла.

issues(name) -> [(код, понятное описание)]. Список идёт в промпт модели («ЗАМЕЧАНИЯ К ИМЕНИ»), чтобы она
исправила именно это, и в таблицу – значками у текущего и у предложенного имени.
Где-то дата не нужна (книга, методичка) – решает модель; код только указывает.
"""
import re
import unicodedata

MONTHS = r"(?:январ|феврал|март|апрел|ма[йя]|июн|июл|август|сентябр|октябр|ноябр|декабр)[а-яё]*"
GOOD_DATE = re.compile(r"^(?:19|20)\d{2}(?:-(?:0[1-9]|1[0-2])(?:-(?:0[1-9]|[12]\d|3[01]))?)?(?:--\d{2}(?:-\d{2})?)?(?=_|$)")
BAD_DATES = [
    (re.compile(r"(?<!\d)\d{1,2}[.\-/]\d{1,2}[.\-/](?:19|20)\d{2}(?!\d)"), "дата в виде ДД.ММ.ГГГГ – нужно ГГГГ-ММ-ДД в начале"),
    (re.compile(r"(?<![\d.])\d{1,2}\.\d{1,2}\.\d{2}(?![\d.])"), "дата в виде ДД.ММ.ГГ – нужно ГГГГ-ММ-ДД в начале"),
    (re.compile(r"(?<!\d)(?:19|20)\d{2}[./]\d{1,2}(?:[./]\d{1,2})?(?!\d)"), "дата через точку или косую черту – нужно ГГГГ-ММ-ДД"),
    (re.compile(r"^\d{2}-\d{1,2}(?=[\s_\-]|$)"), "сокращённая дата вроде «24-1» – нужно ГГГГ-ММ"),
    (re.compile(r"(?i)" + MONTHS + r"[\s_\-]+(?:19|20)\d{2}"), "месяц словом – дату ставят в начало: ГГГГ-ММ"),
    (re.compile(r"(?<!\d)(?:19|20)\d{2}\s*г(?:ода|од|\.)?(?![а-я])", re.I), "«2024 г.» – год ставят в начало имени"),
]
CAMERA = re.compile(r"(?i)^(img|dsc|dcim|pxl|vid|mvimg|photo|screenshot|снимок[ _-]экрана|scan|скан|image|изображение|документ|doc|новый|new|без[ _-]названия|untitled)[\s_\-\d().]*$")
JUNK = re.compile(r"(?i)(^|[\s_\-(])(копия|copy|новый|новая|финал|final|последн[а-я]*|исправленн[а-я]*|вариант|v\d|ред\d*)(?=[\s_\-).]|$)")
NUMDUP = re.compile(r"\(\d+\)|\s-\s(?:копия|copy)|_\d$")
MOJI = re.compile(r"[ÐÑÃÂÏ][\x80-\xbfЀ-ӿ]|[ÇÄÜÖßδƒ]{2,}|�|[\u0080-\u009f]")
LATIN_RU = re.compile(r"(?i)\b[a-z]*(?:zh|kh|ts|ch|sh|shch|ya|yu|yo|aa)[a-z]*\b")
FORBID = re.compile(r'[\\/:*?"<>|]')
SMALL = {"в", "во", "на", "и", "к", "ко", "с", "со", "по", "о", "об", "от", "до", "для", "за", "из", "при", "у", "а", "или"}


def _st(w):
    return w.lower().replace("ё", "е")[:5]


def issues(name, kind="doc"):
    """kind: doc | image | other. Возвращает [(код, текст)] без повторов."""
    out = []
    base, ext = re.match(r"^(.*?)((?:\.[A-Za-z0-9]{1,5})?)$", name or "").groups()
    if not base:
        return [("empty", "пустое имя")]
    if MOJI.search(base):
        out.append(("mojibake", "кракозябры в имени – испорченная кодировка"))
    if unicodedata.normalize("NFC", name) != name:
        out.append(("nfc", "буквы в разложенной форме (й/ё из двух символов)"))
    if FORBID.search(base):
        out.append(("forbidden", "запрещённые символы"))
    if CAMERA.match(base):
        out.append(("generic", "имя не говорит, что это (имя камеры, скриншота или «Новый документ»)"))
    if JUNK.search(base) or NUMDUP.search(base):
        out.append(("junk", "служебные слова: «копия», «финал», «(1)» и т. п."))
    if not GOOD_DATE.match(base):
        bad = [t for rx, t in BAD_DATES if rx.search(base)]
        if bad:
            out.append(("date_format", bad[0]))
        elif kind != "other":
            out.append(("no_date", "нет даты в начале (если у документа есть дата)"))
    years = re.findall(r"(?<!\d)((?:19|20)\d{2})(?!\d)", base)
    if len(years) != len(set(years)):
        out.append(("year_repeat", "год повторяется дважды"))
    words = [w for w in re.split(r"[\s_\-.,()]+", base) if len(w) >= 4 and not w.isdigit()]
    seen, rep = set(), []
    for w in words:
        s = _st(w)
        if s in seen and w.lower() not in SMALL:
            rep.append(w)
        seen.add(s)
    if rep:
        out.append(("word_repeat", "повтор слова: " + ", ".join(dict.fromkeys(rep))))
    if re.search(r"[-\s](Январ|Феврал|Март|Апрел|Ма[йя]|Июн|Июл|Август|Сентябр|Октябр|Ноябр|Декабр)", base):
        out.append(("month_caps", "месяц с заглавной буквы – пишется строчными"))
    if " " in base:
        out.append(("spaces", "пробелы – в шаблоне слова через «-», части через «_»"))
    toks = [t for t in re.split(r"[\s_\-.()]+", base) if t]
    if re.search(r"[a-z]", base) and not re.search(r"[а-яё]", base, re.I) and any(LATIN_RU.fullmatch(t) for t in toks):
        out.append(("translit", "русские слова латиницей – писать по-русски"))
    if len(name) > 90:
        out.append(("too_long", f"длинное имя ({len(name)} знаков, норма до 90)"))
    if ext and ext != ext.lower():
        out.append(("ext_case", "расширение заглавными буквами"))
    return list(dict(out).items())


def prompt_block(name, kind="doc"):
    iss = issues(name, kind)
    if not iss:
        return ""
    return "\nЗАМЕЧАНИЯ КОДА К ТЕКУЩЕМУ ИМЕНИ (исправь их в новом имени; дату ставь только если она есть в документе):\n" + \
        "\n".join(f"- {t}" for _, t in iss) + "\n"


if __name__ == "__main__":
    import sys
    for n in sys.argv[1:] or ["24-1 Рапорт деятельность за январь 2024.docx", "Afishaa_prav.pptx", "IMG_20240329_111539 (2).jpg",
                              "2024-01_Рапорт_Деятельность-за-Январь-2024.pdf", "План работы 2023 (копия).doc"]:
        print(n, issues(n))
