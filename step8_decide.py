"""Шаг 8. Решение по каждому файлу: тип, даты, имя, папка (существующая или НОВАЯ), с проверкой вторым проходом.

Модель получает ПОЛНЫЙ текст навыков (archivist_rules.md), дерево устроенных папок основного архива с числом
файлов, ближайших соседей по эмбеддингам, ранее предложенные новые папки и текст файла. Отвечает JSON с
цитатами. Код проверяет цитаты (в т. ч. диапазоны дат), существование папок, шаблон имени новой папки,
коллизии. Второй проход «проверь и уточни»: модель получает свой ответ и правила, возвращает исправленный.
Файл помечается auto=1 только если оба прохода согласны, все проверки пройдены и уверенность high.
Выход: DATA/<out>.jsonl (по умолчанию decide.jsonl), возобновляемый.
  LLM_MODEL=qwen3.8:27b python step8_decide.py [--keys файл_с_ключами] [--out имя] [--limit N]
Для плановой обработки (scheduled_pass.py): --deadline <unix-время> – после каждого файла проверять время и выйти (запись не обрывается);
--stop-file <путь> – выйти после файла, если файл появился; --redo – разобрать заново и те ключи, что уже есть в --out
(новая строка дописывается, читатели берут последнюю).
Каждая новая запись несёт ts (время) и rules_ver (редакция правил, common.rules_version) – старые записи без них читаются как раньше.
"""
import unicodedata, collections, csv, datetime, json, os, re, sys, time
from config import OLLAMA_URL
import requests
from common import DATA, load_index, rules_version

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL = os.environ.get("LLM_MODEL", "qwen3.8:27b")
NUM_CTX = int(os.environ.get("NUM_CTX", 20480))
TEXT_CHARS = int(os.environ.get("TEXT_CHARS", 5000))
UNSORTED = re.compile(r"разобрать|перенести|неразобр", re.I)
RULES = open(os.path.join(HERE, "archivist_rules.md"), encoding="utf-8").read()
from name_std import TYPES, DATE_RE, SMALL, NAME_RE, _part, title, name_date, propose_name, name_ok  # стандарт имени v2 (вынесено 12.12.2026)
MONTHS = {"января": 1, "февраля": 2, "марта": 3, "апреля": 4, "мая": 5, "июня": 6, "июля": 7, "августа": 8,
          "сентября": 9, "октября": 10, "ноября": 11, "декабря": 12}
BAD_FOLDER = re.compile(r"^(разное|старое|новая папка|прочее|misc|other)$", re.I)
PROJECTS = ["Основной архив", "Личное", "Семья", "неясно"]
DIRECTIONS = ["исходящий", "входящий", "внутренний", "не делопроизводство"]
S = {"type": "string"}
SCHEMA = {"type": "object", "required": ["reasoning", "belongs_to", "direction", "doc_type", "name_date", "date_end", "number", "correspondent",
                                         "add_addressee", "sender_number", "signed_scan", "subject", "description",
                                         "target_folder", "new_folder", "alt_folder", "confidence", "confidence_pct",
                                         "agree_with_neighbors", "evidence"], "properties": {
    "reasoning": {"type": "string", "maxLength": 450},  # первым: модель сначала понимает документ, потом заполняет поля (решение владелец 25.11)
    "belongs_to": {"type": "string", "enum": PROJECTS}, "direction": {"type": "string", "enum": DIRECTIONS},
    "correspondent": S, "add_addressee": {"type": "boolean"}, "sender_number": S, "signed_scan": {"type": "boolean"},
    "description": S,
    "doc_type": {"type": "string", "enum": TYPES}, "name_date": S, "date_end": S, "number": S, "subject": S,
    "target_folder": S, "new_folder": S, "alt_folder": S, "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
    "confidence_pct": {"type": "integer", "minimum": 0, "maximum": 100},  # число вместо слова (решение владелец 05.12)
    "agree_with_neighbors": {"type": "boolean"},
    "evidence": {"type": "object", "properties": {k: S for k in ("doc_type", "name_date", "date_end", "number", "subject")}}}}


# ---------- вспомогательное ----------
def norm(s):
    return re.sub(r"\s+", " ", (s or "").lower()).strip()


def _d(y, m, d):
    try:
        return datetime.date(int(y), int(m), int(d))
    except ValueError:
        return None


def dates_in(q):
    """Все полные даты в цитате по порядку; понимает «17 – 19 июля 2026», «с 17 по 19 июля 2026 г.», 17.07.2026."""
    q, out = q.lower(), []
    for m in re.finditer(r"(\d{1,2})[.\-/](\d{1,2})[.\-/](\d{4}|\d{2})(?!\d)", q):
        y = int(m[3]); y = y if y > 99 else 2000 + y
        out.append((m.start(), _d(y, m[2], m[1])))
    for m in re.finditer(r"(\d{1,2})\s*(?:[–—-]|по|до)\s*(\d{1,2})\s+([а-яё]+)\s+(\d{4})", q):  # диапазон в одном месяце
        if m[3] in MONTHS:
            out += [(m.start(), _d(m[4], MONTHS[m[3]], m[1])), (m.start() + 1, _d(m[4], MONTHS[m[3]], m[2]))]
    for m in re.finditer(r"(\d{1,2})(?:\s+([а-яё]+))?\s+(\d{4})", q):  # «17 июля 2026»
        mon = m[2] if m[2] in MONTHS else None
        if mon:
            out.append((m.start(), _d(m[3], MONTHS[mon], m[1])))
    for m in re.finditer(r"(\d{1,2})\s+([а-яё]+)\s*(?:[–—-]|по|до)\s*(\d{1,2})\s+([а-яё]+)\s+(\d{4})", q):  # разные месяцы
        if m[2] in MONTHS and m[4] in MONTHS:
            out += [(m.start(), _d(m[5], MONTHS[m[2]], m[1])), (m.start() + 1, _d(m[5], MONTHS[m[4]], m[3]))]
    return [d for _, d in sorted(out, key=lambda x: x[0]) if d]


SKIP_TOP = re.compile(r"^(разное)$", re.I)


def folder_tree(rows, depth=8):
    """Все устроенные папки МО (без «разобрать», без корня и «Разное»): {путь: (всего, прямых)}."""
    cnt, direct = collections.Counter(), collections.Counter()
    for r in rows:
        if r["root"].startswith("Основной архив") and not UNSORTED.search(r["folder"]):
            c = [x for x in r["folder"].strip("/").split("/") if x]
            if not c or SKIP_TOP.match(c[0]):
                continue
            direct["/".join(c)] += 1
            for L in range(1, min(len(c), depth) + 1):
                cnt["/".join(c[:L])] += 1
    info = {p: (n, direct.get(p, 0)) for p, n in cnt.items()}
    info = _fresh(info, rows)
    return info, set(info)


def _fresh(info, rows):
    """Индекс собирается редко: папки, которых на Диске уже нет (перестройка, перенос), убираем,
    а новые разделы из planned_folders.txt, уже созданные на Диске, добавляем (без обхода Диска – только проверка папок)."""
    from common import MOUNT
    root = next((r["root"] for r in rows if r["root"].startswith("Основной архив")), "")
    base = os.path.join(MOUNT, root) if root else ""
    if not base or not os.path.isdir(base):
        return info
    info = {p: v for p, v in info.items() if os.path.isdir(os.path.join(base, *p.split("/")))}
    from common import drive_folders  # папки, созданные после сборки индекса (перестройка, переносы из таблицы)
    for p, v in drive_folders(root).items():
        c = p.split("/")
        if p not in info and v[0] and len(c) <= 3 and not UNSORTED.search(p) and not SKIP_TOP.match(c[0]):  # не раздувать промпт
            info[p] = v
    pf = os.path.join(DATA, "planned_folders.txt")
    if os.path.exists(pf):
        for p in (l.strip().strip("/") for l in open(pf, encoding="utf-8")):
            if p and p not in info and os.path.isdir(os.path.join(base, *p.split("/"))):
                c = p.split("/")
                for L in range(1, len(c) + 1):
                    info.setdefault("/".join(c[:L]), (0, 0))
    return info


def tree_lines(info, paths):
    return "\n".join(f"{'  ' * p.count('/')}{p}  [{info[p][0]} файлов, прямых {info[p][1]}]" for p in sorted(paths) if p in info)


OTHER_SKIP = re.compile(r"разобрать|перенести|неразобр|карантин|^\.|^Архивариус - программа$", re.I)  # карантин и вход – не места назначения


def other_drives():
    """Папки остальных общих дисков (по Диску для компьютера): {«Диск/путь»: число файлов в папке}."""
    from common import MOUNT
    out = {}
    for d in sorted(os.listdir(MOUNT)):
        if d.startswith("Основной архив") or not os.path.isdir(os.path.join(MOUNT, d)):
            continue
        for root, dirs, files in os.walk(os.path.join(MOUNT, d)):
            dirs[:] = sorted(x for x in dirs if not OTHER_SKIP.search(x))
            out[os.path.relpath(root, MOUNT).replace("\\", "/")] = len(files)
    return out


def folder_desc():
    """Описания папок «что здесь лежит» (написаны Sonnet 25.11, правит владелец): DATA/folder_descriptions.jsonl."""
    p = os.path.join(DATA, "folder_descriptions.jsonl")
    return {j["path"]: j["desc"] for j in (json.loads(l) for l in open(p, encoding="utf-8") if l.strip())} if os.path.exists(p) else {}


def desc_for(path, d):
    """Описание папки: заметка «_О папке.txt» в самой папке (её правит человек), иначе из folder_descriptions.jsonl."""
    from common import MOUNT, NOTE
    p = trim(path)
    head = p.split("/")[0]
    full = os.path.join(MOUNT, *(p.split("/") if os.path.isdir(os.path.join(MOUNT, head)) and not head.startswith("Основной архив")
                                 else ["Основной архив", *p.split("/")]), NOTE)
    if os.path.exists(full):  # служебные строки заметки (заголовок, путь, метка программы) модели не нужны
        lines = [l for l in open(full, encoding="utf-8").read().splitlines()[1:]
                 if l.strip() and not l.startswith(("Путь:", "— Создано"))]
        return " ".join(lines)
    return d.get(p, "")


def desc_block(paths, d):
    """Подробные описания выбранной папки и вариантов – только для второго прохода (экономия памяти)."""
    out, seen = [], set()
    for p in paths:
        p = trim(p)
        for q in (p, p.rpartition("/")[0]):  # сама папка и её родитель (для новой папки – родитель)
            if q and q not in seen:
                seen.add(q)
                t = desc_for(q, d)
                if t:
                    out.append(f"- {q}: {t}")
    return "\n".join(out[:14])


DATE_LEAF = re.compile(r"^\d{4}(-\d{2}(-\d{2})?)?([-_ ].*)?$")


def compact_lines(paths, counts, d, indent=True):
    """Строки дерева без счётчиков; листовые папки-проведения (ГГГГ, ГГГГ-ММ-ДД…) сворачиваются в строку родителя."""
    paths = sorted(paths)
    pset = set(paths)
    has_child = {p.rpartition("/")[0] for p in pset}
    leaves = collections.defaultdict(list)
    keep = []
    for p in paths:
        par, _, name = p.rpartition("/")
        if par in pset and DATE_LEAF.match(name) and p not in has_child:
            leaves[par].append(name)
        else:
            keep.append(p)
    out = []
    for p in keep:
        line = f"{'  ' * p.count('/') if indent else ''}{p}"
        if leaves.get(p):
            line += "  [проведения: " + ", ".join(leaves[p][:14]) + (" …" if len(leaves[p]) > 14 else "") + "]"
        if p in d:
            line += f" – {d[p]}"
        out.append(line)
    return "\n".join(out)


def full_tree(info, other):
    """Полное дерево (решение владелец 25.11): все устроенные папки отдела + все папки остальных общих дисков.
    Компактно, чтобы промпт не раздувался (в длинном контексте gemma зацикливается): без счётчиков файлов,
    папки-проведения свёрнуты. Описания – только при DESC_IN_TREE=1; иначе идут во второй проход."""
    d = folder_desc() if os.environ.get("DESC_IN_TREE") == "1" else {}
    mo = compact_lines(info.keys(), info, d)
    ot = compact_lines(other.keys(), other, d)
    res = mo + "\n\nДРУГИЕ ОБЩИЕ ДИСКИ (путь начинается с названия диска; для документа другого диска пиши путь ДОСЛОВНО с названием диска):\n" + ot
    try:  # 2.4.0: подключённые хранилища (storages.py) – только для сведения, переносить в них нельзя
        import storages
        blk = storages.model_block()
    except Exception:
        blk = ""
    if blk:
        res += "\n\nДРУГИЕ ХРАНИЛИЩА НА КОМПЬЮТЕРЕ (только для сведения, чтобы понимать, что где лежит; переносить файлы в них НЕЛЬЗЯ, в ответе не используй):\n" + blk
    return res


def branch_tree(info, cands):
    """Компактное дерево для одного файла: верх (2 уровня), все папки событий и ветки вокруг кандидатов."""
    keep = {p for p in info if p.count("/") <= 1 or p.startswith("Документы/Мероприятия/") and p.count("/") <= 2}
    for c in cands:
        c = trim(c)
        parts = c.split("/")
        for L in range(1, len(parts) + 1):
            pre = "/".join(parts[:L])
            keep |= {p for p in info if p.rpartition("/")[0] == pre}  # дети каждого предка = соседи на каждом уровне
        keep |= {p for p in info if p.startswith(c + "/") and p.count("/") <= c.count("/") + 2}
    return tree_lines(info, keep)


def trim(path):
    p = (path or "").strip().strip("/")
    return p[len("Основной архив/"):] if p.startswith("Основной архив/") else p




def words_ok(phrase, text):
    """Тема – пересказ, а не цитата: значимые слова (по основе 5 букв) должны встречаться в тексте."""
    ws = [w[:5] for w in re.findall(r"[а-яёa-z0-9]{4,}", (phrase or "").lower())]
    return not ws or sum(w in text for w in ws) / len(ws) >= 0.7


def validate(f, text, folders, folder_files):
    t = norm(text)
    ev = f.get("evidence", {})
    bad = []

    def quote_ok(k):
        q = norm(ev.get(k))
        return bool(q) and q in t

    if f.get("belongs_to") != "Основной архив":
        bad.append(f"принадлежность: {f.get('belongs_to')}")
    if f["doc_type"] != "Прочее" and not quote_ok("doc_type"):
        bad.append("тип без цитаты")
    nd = (f["name_date"] or "").strip()
    if nd and not DATE_RE.match(nd):
        bad.append("дата не в формате ГГГГ[-ММ[-ДД]]")
    elif len(nd) == 10:
        ds = dates_in(ev.get("name_date", "")) if quote_ok("name_date") else []
        try:
            want = datetime.date.fromisoformat(nd)
        except ValueError:
            want = None
        if not ds or want != ds[0]:  # в имени – дата НАЧАЛА (первая в цитате)
            bad.append("дата не подтверждена цитатой")
    elif nd:  # год или месяц: год должен стоять в цитате
        if not (quote_ok("name_date") and nd[:4] in ev.get("name_date", "")):
            bad.append("год/месяц не подтверждён цитатой")
    if f["date_end"]:
        ds = dates_in(ev.get("date_end", "")) if quote_ok("date_end") else []
        try:
            want = datetime.date.fromisoformat(f["date_end"])
        except ValueError:
            want = None
        if not ds or want not in ds:
            bad.append("конец диапазона не подтверждён")
    if f["number"] and not (quote_ok("number") and f["number"].lower() in norm(ev.get("number"))):
        bad.append("номер без цитаты")
    if f.get("direction") == "входящий" and not f.get("correspondent"):
        bad.append("входящий без отправителя")
    if not f["subject"]:
        bad.append("нет темы")  # тема – смысл своими словами, дословности не требуем (решение владелец 23.11)
    tf, nf = trim(f["target_folder"]), trim(f["new_folder"])
    if not tf and not nf:
        bad.append("папка не указана")
    elif nf:
        parent, _, name = nf.rpartition("/")
        if parent not in folders:
            bad.append("родитель новой папки не существует")
        if BAD_FOLDER.match(name) or len(name) > 90 or not name:
            bad.append("плохое имя новой папки")
        if "01_События_и_мероприятия" in nf:
            bad.append("01_События_и_мероприятия упразднена – проведение в Мероприятия/<Формат>")
        if parent.startswith("Документы/Мероприятия/") and parent.count("/") == 3 and not re.match(r"^\d{4}(-\d{2}(-\d{2})?)?(_\S+)?$", name)                 and name != "Другие организации":
            bad.append("папка проведения внутри мероприятия – ГГГГ-ММ-ДД[_Место]")
        if nf in folders:
            bad.append("новая папка уже существует")
    elif tf not in folders:
        bad.append("целевая папка не существует")
    elif folder_files.get(tf, 0) < 1 and tf in folder_files:
        bad.append("целевая папка – обёртка без своих файлов")
    # папка проведения ГГГГ-ММ-ДД должна совпадать с датой документа (решение владелец 25.11)
    m = re.match(r"(\d{4}(-\d{2}(-\d{2})?)?)(\D|$)", (tf or nf).rpartition("/")[2])
    k = min(len(m[1]) if m else 0, len(nd), 7)
    if m and k >= 4 and m[1][:k] != nd[:k]:
        bad.append(f"папка проведения {m[1]} не совпадает с датой документа {nd}")
    return bad


SCALE_OLD = "(90+ – всё доказано цитатами; 60–89 – место ясно, часть полей под вопросом; ниже 60 – нужен человек)"
SCALE_NEW = "по шкале из раздела «Уверенность» правил (95+ – всё доказано и папка подходит; 60–94 – часть под вопросом; ниже 60 – нужен человек)"


def _scale():
    """Шкала уверенности: в единой редакции правил (12.12) своя шкала 95/80/60 – задание ей не противоречит."""
    try:
        txt = open(os.path.join(HERE, "archivist_rules.md"), encoding="utf-8").read()
    except OSError:
        txt = RULES
    return SCALE_NEW if "## 8. Уверенность" in txt else SCALE_OLD


def build_user(r, text, neighbors, siblings, tree, proposed, extra=""):
    SCALE = _scale()
    nb = "\n".join(f"- {n}" for n in neighbors) or "(нет)"
    sb = "\n".join(f"- {n}" for n in siblings) or "(нет)"
    pr = "\n".join(f"- {p}" for p in proposed) or "(нет)"
    return f"""ДЕРЕВО ПАПОК основного архива (путь, число файлов; пути копируй ДОСЛОВНО). Папок «разобрать» здесь нет: это вход, а не место назначения.
{tree}

УЖЕ ПРЕДЛОЖЕННЫЕ НОВЫЕ ПАПКИ (если файл относится к тому же событию/теме – используй именно их):
{pr}

ФАЙЛЫ, ЛЕЖАЩИЕ РЯДОМ С НИМ СЕЙЧАС (контекст комплекта: событие, переписка, год):
{sb}

БЛИЖАЙШИЕ ПО СМЫСЛУ УЖЕ РАЗОБРАННЫЕ ФАЙЛЫ (имя [папка]):
{nb}

ФАЙЛ
Текущее имя: {r['name']}
Текущая папка: {r['folder']}
Дата изменения файла (НЕ дата документа): {r['modified']}

ТЕКСТ (начало):
{text}

ЗАДАЧА. Сначала пойми, что это за документ, потом назови его, и только потом выбери место. Ответь JSON:
- reasoning – ПЕРВЫМ, КОРОТКО (не больше 3 предложений, до 400 символов, без повторов) рассуждение до решения: что это за документ (по правилам: государственный РБ, церковный или прочий); кто автор (по шапке и подписи) и кто адресат; все даты в тексте и смысл каждой (дата документа, дата события, прочие даты – см. правила о датах); что не сходится (путь, имя, даты); к какому мероприятию или делу относится и почему выбрано именно это место (2–3 варианта и почему не другие).
- belongs_to – чей документ: «Основной архив» или другой проект; «неясно», если установить нельзя. Бизнес-планы, хозяйственные документы прихода, производственная охрана труда, личное – НЕ Основной архив; охрана труда и безопасность на мероприятиях, в лагере, поездках отдела – отдел.
- direction – для отдела: исходящий (отдел отправил), входящий (составлен другой организацией или лицом и попал к отделу), внутренний; «не делопроизводство» для книг, методичек, статей, буклетов.
- doc_type – тип из закрытого списка (см. определения в правилах: Справка, Анонс, Новость, Статья, Афиша, Презентация, Диплом, Книга, Финансовый и др.). «Прочее» – только если ничего не подходит.
- name_date – дата документа или, для программы/сценария/события, дата НАЧАЛА: ГГГГ-ММ-ДД; если в тексте доказан только месяц – ГГГГ-ММ, только год – ГГГГ; пусто, если даты нет. Дата файла – только подсказка, не источник.
- date_end – ГГГГ-ММ-ДД конец диапазона для многодневного события, иначе пусто.
- number – номер ОТДЕЛА: для исходящего – наш исходящий номер; для входящего – входящий номер со штампа отдела «Вх. №», если есть; иначе пусто. Только цифры порядкового номера.
- sender_number – для входящего: номер и дата документа у отправителя, как в тексте («№ 01-15/123 от 12.05.2026»); иначе пусто.
- correspondent – для входящего: кто прислал (организация кратко, напр. «Гомельский-Облисполком», «Синодальный-Отдел-по-Делам-Молодёжи»); для исходящего: адресат; иначе пусто.
- add_addressee – true, если адресата исходящего стоит поставить в имя (одинаковые письма разным адресатам, адресат важен для поиска).
- signed_scan – true, если это скан подписанного/заверенного оригинала (подпись, печать, штамп), а не подготовленный текст.
- subject – смысл документа своими словами, 2–6 слов (не обязательно цитата); общепринятые сокращения можно (СПЦ, ЦСОН); не повторять тип.
- description – 1–2 предложения для описания файла на Диске: что это, от кого кому, полное название организаций, номер отправителя.
- target_folder – ОДИН путь из дерева выше (дословно), если подходящая папка существует; иначе пусто.
- new_folder – если подходящей папки нет и файлу нужна своя: полный путь НОВОЙ папки (родитель из дерева, имя по правилам; проведение – Документы/Мероприятия/<Формат>/<Мероприятие>/ГГГГ-ММ-ДД; новое мероприятие – Документы/Мероприятия/<Формат>/<Название мероприятия>; положение чужого мероприятия – Документы/Мероприятия/<Формат>/Другие организации). Если заполнено, target_folder пусто.
- alt_folder – вторая по вероятности папка (путь из дерева или новая), если сомневаешься; иначе пусто.
- confidence – high / medium / low. high – только если доказаны и место, и все поля имени.
- confidence_pct – та же уверенность числом 0–100 {SCALE}.
- agree_with_neighbors – согласуется ли выбор с ближайшими соседями.
- evidence – дословные цитаты из ТЕКСТА для doc_type, name_date, date_end, number, subject (для пустых полей пусто). Для name_date цитата должна содержать саму дату.
{extra}"""


def call(system, user):
    import ai_provider as AP
    if AP.provider() != "ollama":  # облачный ИИ по ключу API («Настройки → Настроить ИИ»)
        return AP.chat_json("Ты архивариус. Следуй правилам полностью.\n\n" + system, user, SCHEMA)
    for attempt in range(3):  # изредка ответ обрывается (зацикленное рассуждение) – повтор с небольшой температурой
        r = requests.post(OLLAMA_URL + "/api/chat", timeout=900, json={  # 15 минут: зависший запрос не должен держать разбор час
            "model": MODEL, "stream": False, "think": False, "format": SCHEMA, "keep_alive": "60m",
            "options": {"temperature": 0.2 * attempt, "num_predict": 1500, "repeat_penalty": 1.1, "num_ctx": NUM_CTX},
            "messages": [{"role": "system", "content": "Ты архивариус. Следуй правилам полностью.\n\n" + system},
                         {"role": "user", "content": user}]})
        r.raise_for_status()
        try:
            return json.loads(r.json()["message"]["content"])
        except json.JSONDecodeError:
            if attempt == 2:
                raise


DESC = None
DRIVE_OF = {"Приход храма Юровичская-Милосердная": "Милосердная", "Приход храма Святого Духа д. Проекта": "Проекта",
            "Проект": "Проект", "Проект": "Проект", "Проект": "Проект", "Семья": "Семья"}


def fix_belongs(f):
    """belongs_to выводится из выбранной папки там, где это однозначно: путь на другом диске – этот проект;
    папка собора (лежит на диске отдела, решение владелец 25.11) – Основной архив."""
    tf = trim(f.get("target_folder") or f.get("new_folder") or "")
    head = tf.split("/")[0]
    if head in DRIVE_OF:
        f["belongs_to"] = DRIVE_OF[head]
    elif head == "По собору Петра и Павла":
        f["belongs_to"] = "Основной архив"
    return f


_EX = None


def user_examples(r, text, k=3):
    """Обучение на правках: 3 самых похожих по словам ручных решения владелец из таблицы (DATA/user_examples.jsonl)."""
    global _EX
    if _EX is None:
        p = os.path.join(DATA, "user_examples.jsonl")
        _EX = []
        if os.path.exists(p):
            last = {}
            for l in open(p, encoding="utf-8"):
                try:
                    j = json.loads(l)
                    last[j["key"]] = j
                except (ValueError, KeyError):
                    pass
            _EX = [(set(re.findall(r"\w{4,}", (e.get("name", "") + " " + e.get("text_head", "")).lower())), e) for e in last.values()]
    if not _EX:
        return ""
    w = set(re.findall(r"\w{4,}", (r["name"] + " " + text[:600]).lower()))
    best = sorted(((len(w & ws) / (len(ws) or 1), e) for ws, e in _EX if e.get("key") != r["key"]), key=lambda x: -x[0])[:k]
    best = [e for s, e in best if s > 0.05]
    if not best:
        return ""
    return "\nПРИМЕРЫ РЕШЕНИЙ ЧЕЛОВЕКА ПО ПОХОЖИМ ФАЙЛАМ (так решил владелец; следуй этому образцу, если файл того же рода):\n" + "\n".join(
        f"- «{e.get('name', '')}» из «{e.get('old_folder', '')}» → имя «{e.get('new_name') or '(без изменения)'}», папка «{e.get('folder', '')}»"
        for e in best) + "\n"


def rules_now():
    """Правила + уроки из ручных правок владелец (lessons.py → learned_rules.json); без уроков – просто правила."""
    try:
        import lessons
        blk = lessons.prompt_block(skip_if_embedded=True)  # уроки, встроенные в сами правила, второй раз не добавляются
    except Exception:
        blk = ""
    try:  # правила могли поправить в интерфейсе («Правила для ИИ») – берём свежие
        rules = open(os.path.join(HERE, "archivist_rules.md"), encoding="utf-8").read()
    except OSError:
        rules = RULES
    return rules + ("\n\n" + blk if blk else "")


def decide_one(r, text, neighbors, siblings, tree, folders, folder_files, proposed, cands=()):
    global DESC
    DESC = folder_desc() if DESC is None else DESC
    rules = rules_now()
    user = build_user(r, text, neighbors, siblings, tree, proposed, extra=user_examples(r, text))
    a = fix_belongs(call(rules, user))
    bad1 = validate(a, text, folders, folder_files)
    db = desc_block([a.get("target_folder") or a.get("new_folder") or "", *cands], DESC)
    check = (user + "\n\nПРОВЕРКА. Вот твой первый ответ:\n" + json.dumps(a, ensure_ascii=False) +
             ("\nАвтопроверка нашла проблемы: " + "; ".join(bad1) if bad1 else "") +
             ("\nОПИСАНИЯ выбранной папки и других вероятных мест (что в них должно лежать) – сверь выбор с ними:\n" + db if db else "") +
             "\nПерепроверь каждое поле по правилам: чей это документ и что это за документ; дата начала для многодневных "
             "событий; номер именно этого документа; цитаты дословно из текста; тема по сути, а не по первой строке; "
             "существует ли папка, не нужна ли новая, не перепутан ли проект. Верни окончательный JSON в той же форме.")
    b = fix_belongs(call(rules, check))
    bad2 = validate(b, text, folders, folder_files)
    same = (a["belongs_to"], a["doc_type"], a["name_date"], trim(a["target_folder"] or a["new_folder"])) == \
           (b["belongs_to"], b["doc_type"], b["name_date"], trim(b["target_folder"] or b["new_folder"]))
    nn = propose_name(b, r["name"], modified=r.get("modified", ""))
    if nn and not name_ok(nn):
        bad2 = bad2 + ["имя не прошло шаблон"]
    auto = int(not bad2 and b["confidence"] == "high" and same)
    return {"first": a, "final": b, "bad_first": bad1, "bad_final": bad2, "agree": same, "auto": auto,
            "new_name": nn}


def candidates(k, r, props):
    """Вероятные места: устроенные предки текущей папки, папки соседей по смыслу, кандидаты kNN."""
    out = []
    cur = [x for x in r["folder"].strip("/").split("/") if x]
    for L in range(len(cur), 0, -1):
        p = "/".join(cur[:L])
        if not UNSORTED.search(p):
            out.append(p)
            break
    p = props.get(k)
    if p:
        out += re.findall(r"\[/?([^\]]+)\]", p.get("neighbors") or "")
        try:
            out += [c for c, _ in json.loads(p.get("cands") or "[]") if c.startswith("Основной архив")]
        except ValueError:
            pass
    return list(dict.fromkeys(trim(c) for c in out if c))[:8]


def main():
    args = sys.argv[1:]
    out = os.path.join(DATA, (args[args.index("--out") + 1] if "--out" in args else "decide") + ".jsonl")
    limit = int(args[args.index("--limit") + 1]) if "--limit" in args else None
    rows = load_index()
    idx = {r["key"]: r for r in rows}
    info, folders = folder_tree(rows)
    mo = [r for r in rows if r["root"].startswith("Основной архив")]
    folder_files = collections.Counter(trim(r["folder"]) for r in mo if not UNSORTED.search(r["folder"]))
    FULL = None
    if os.environ.get("FULL_TREE", "1") == "1":  # полное дерево всех дисков (по умолчанию с 25.11)
        other = other_drives()
        folders = folders | set(other)
        FULL = full_tree(info, other)
        try:  # 2.4.0: файл «Структура для ИИ» обновляется при каждом запуске разбора
            import ai_structure
            ai_structure.regenerate(rows=rows, mtext=FULL)
        except Exception as e:
            print("структура для ИИ не обновилась: %s" % e, flush=True)
    by_folder = collections.defaultdict(list)
    for r in mo:
        by_folder[r["folder"]].append(r["name"])
    props = {p["key"]: p for p in csv.DictReader(open(os.path.join(DATA, "proposals.csv"), encoding="utf-8-sig"))}
    if "--keys" in args:
        keys = [l.strip() for l in open(args[args.index("--keys") + 1], encoding="utf-8") if l.strip()]
    else:
        keys = [k for k, p in props.items() if p["unsorted"] == "1" and p["root"].startswith("Основной архив")]
    done = {j["key"] for j in map(json.loads, open(out, encoding="utf-8")) if "error" not in j} if os.path.exists(out) and "--redo" not in args else set()  # ошибочные строки (таймаут и т. п.) разбираются заново; --redo – заново всё
    deadline = float(args[args.index("--deadline") + 1]) if "--deadline" in args else None
    stop_file = args[args.index("--stop-file") + 1] if "--stop-file" in args else None
    # файлы, перенесённые на другие диски после knn (step0b), не разбираются
    todo = list(dict.fromkeys(k for k in keys if k not in done and k in idx and idx[k]["root"].startswith("Основной архив")))[:limit]  # без повторов, порядок как в файле
    print(f"[{MODEL}] к решению {len(todo)}, уже {len(done)}", flush=True)
    t0 = time.time()
    stopped, n_done, n_err = "", 0, 0
    for i, k in enumerate(todo, 1):
        # плановая обработка: время вышло или попросили остановиться – выходим между файлами, запись не обрывается
        if deadline and time.time() >= deadline:
            stopped = "deadline"
            break
        if stop_file and os.path.exists(stop_file):
            stopped = "stop"
            break
        r = idx[k]
        tp = os.path.join(DATA, "text", r["id"] + ".txt")
        text = open(tp, encoding="utf-8").read()[:TEXT_CHARS] if os.path.exists(tp) else ""
        neighbors = (props[k]["neighbors"].split(" | ") if k in props and props[k]["neighbors"] else [])
        siblings = [n for n in by_folder[r["folder"]] if n != r["name"]][:40]
        tree = FULL or branch_tree(info, candidates(k, r, props))
        proposed = []
        if os.path.exists(out):
            seen = collections.Counter()
            for l in open(out, encoding="utf-8"):
                nf = json.loads(l).get("final", {}).get("new_folder")
                if nf:
                    seen[trim(nf)] += 1
            proposed = [p for p, _ in seen.most_common(40)]
        rec = {"key": k, "name": r["name"]}
        try:
            rec.update(decide_one(r, text, neighbors, siblings, tree, folders, folder_files, proposed,
                                  candidates(k, r, props)))
        except Exception as e:
            rec["error"] = f"{type(e).__name__}: {e}"[:300]
        rec["ts"] = time.strftime("%Y-%m-%dT%H:%M:%S")  # когда принято решение
        rec["rules_ver"] = rules_version()                # по какой редакции правил (хеш archivist_rules.md + rules_compact.md)
        with open(out, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        n_done += 1
        n_err = n_err + 1 if "error" in rec else 0
        if i % 10 == 0:
            print(f"{i}/{len(todo)}  {(time.time() - t0) / i:.0f} с/файл", flush=True)
        if (deadline or stop_file) and n_err >= 5:  # плановый прогон: Ollama не отвечает – не выжигаем очередь строками с ошибками
            stopped = "errors"
            break
    if deadline or stop_file:
        print(f"[итог] разобрано {n_done} из {len(todo)}, остановка: {stopped or 'очередь пуста'}", flush=True)


if __name__ == "__main__":
    main()
