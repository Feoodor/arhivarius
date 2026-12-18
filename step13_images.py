"""Шаг 13. Разбор картинок из папок «Разобрать»/«перенести» локальной vision-моделью (Ollama), 09.12.2026.

Для каждой картинки: уменьшенная копия (длинная сторона ~768, HEIC через pillow-heif), в модель вместе с контекстом:
текущий путь и имя, размер и разрешение, дата изменения, дата съёмки EXIF, распознанный текст (DATA/text/<id>.txt,
если есть), соседи по изображению из mm_knn.jsonl (имя, папка, сходство), соседние файлы в той же папке и уже
предложенные для них места, сжатое дерево папок. Модель объясняет, почему похожие лежат в своих папках и
подходит ли эта туда же, и отвечает строго JSON (схема SCHEMA).
Выход: DATA/decide_images.jsonl (одна строка на ключ; строки с "error" разбираются заново), лог DATA/step13_images.log.
Ничего на Диске не переносит и не переименовывает: решения принимает человек во вкладке «⑦ Фото» таблицы.

Нагрузка (компьютер зависал от параллельной нагрузки): один запрос за раз, процесс с пониженным приоритетом;
перед каждой картинкой проверяется, свободна ли Ollama: если в памяти другая модель (например, gemma4:26b-a4b
от recheck_worker.py), есть очередь повторного разбора или DATA/pipeline.lock – ждём; свою модель при этом
выгружаем, чужую не трогаем.
Остановить: создать файл DATA/step13_images.stop (скрипт допишет текущую картинку и выйдет) или завершить процесс.
Возобновить: запустить снова – сделанные ключи пропускаются.

  python step13_images.py [--model gemma4:12b] [--keys файл] [--out decide_images] [--limit N]
"""
import base64, collections, ctypes, io, json, os, re, sys, time, unicodedata
import ai_provider as AP
import requests
from PIL import Image, ImageOps
from PIL import ImageFile
Image.MAX_IMAGE_PIXELS = 400_000_000  # свои фото с 200-Мп телефонов – не «бомба»
ImageFile.LOAD_TRUNCATED_IMAGES = True  # недокачанные/обрезанные JPEG – берём что есть
import step8_decide as S8
from common import DATA, load_index

try:
    import pillow_heif
    pillow_heif.register_heif_opener()
    HEIF = True
except ImportError:
    HEIF = False

from config import OLLAMA_URL as OLLAMA
IMG_EXT = {".jpg", ".jpeg", ".png", ".heic", ".gif", ".webp", ".bmp", ".tif"}
UNSORTED = re.compile(r"разобрать|перенести", re.I)
LONG_SIDE = 768
NUM_CTX = int(os.environ.get("NUM_CTX", 16384))
STOP = os.path.join(DATA, "step13_images.stop")
PIDF = os.path.join(DATA, "step13_images.pid")
LOG = os.path.join(DATA, "step13_images.log")
PROJECTS = S8.PROJECTS
DOC_TYPES = ["Фото события", "Афиша", "Скан документа", "Фото документа", "Благодарность-грамота", "Скриншот",
             "Макет-дизайн", "Логотип", "Иллюстрация", "Икона", "Личное фото", "Мусор", "Прочее"]
DATE_SRC = ["нет", "EXIF", "имя файла камеры", "на изображении", "соседи"]
S = {"type": "string"}
SCHEMA = {"type": "object",
          "required": ["seen", "reasoning", "doc_type", "belongs_to", "event", "date", "date_source", "new_name",
                       "target_folder", "new_folder", "confidence_pct", "neighbors_why", "is_junk"],
          "properties": {
              "seen": {"type": "string", "maxLength": 300},       # первым: что видно на картинке
              "reasoning": {"type": "string", "maxLength": 450},  # почему такие тип, имя и место
              "doc_type": {"type": "string", "enum": DOC_TYPES},
              "belongs_to": {"type": "string", "enum": PROJECTS},
              "event": S, "date": S, "date_source": {"type": "string", "enum": DATE_SRC},
              "new_name": S, "target_folder": S, "new_folder": S,
              "confidence_pct": {"type": "integer", "minimum": 0, "maximum": 100},
              "neighbors_why": {"type": "string", "maxLength": 350},
              "is_junk": {"type": "boolean"}}}

SYSTEM = """(правила для картинок – в prompts/images_system.md)"""
_IMG_RULES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prompts", "images_system.md")
if os.path.exists(_IMG_RULES):  # правила для картинок можно править в интерфейсе («Правила для ИИ»)
    SYSTEM = open(_IMG_RULES, encoding="utf-8").read()


def log(msg):
    line = time.strftime("%Y-%m-%d %H:%M:%S ") + msg
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def below_normal():
    try:
        k = ctypes.windll.kernel32
        k.GetCurrentProcess.restype = ctypes.c_void_p  # иначе 64-битный дескриптор обрезается и вызов молча не срабатывает
        k.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        k.SetPriorityClass(k.GetCurrentProcess(), 0x4000)  # BELOW_NORMAL_PRIORITY_CLASS
    except Exception:
        pass


# ---------- картинка ----------
def load_image(path):
    """(jpeg base64 ~768, ширина, высота, дата EXIF) или исключение."""
    with Image.open(path) as im:
        w, h = im.size
        try:
            im.draft("RGB", (LONG_SIDE * 2, LONG_SIDE * 2))  # JPEG: декодировать сразу в уменьшенном виде – быстро и мало памяти
        except Exception:
            pass
        exif_date = ""
        try:
            ex = im.getexif()
            v = ex.get_ifd(0x8769).get(36867) or ex.get(36867)  # DateTimeOriginal
            if v and re.match(r"\d{4}:\d{2}:\d{2}", str(v)) and not str(v).startswith("0000"):
                exif_date = str(v)[:10].replace(":", "-")
        except Exception:
            pass
        try:
            im.seek(0)  # GIF/многостраничный TIFF – первый кадр
        except Exception:
            pass
        im2 = ImageOps.exif_transpose(im)
        im2.thumbnail((LONG_SIDE, LONG_SIDE))
        if im2.mode in ("RGBA", "LA", "P"):
            im2 = im2.convert("RGBA")
            bg = Image.new("RGB", im2.size, (255, 255, 255))
            bg.paste(im2, mask=im2.split()[-1])
            im2 = bg
        buf = io.BytesIO()
        im2.convert("RGB").save(buf, "JPEG", quality=85)
    return base64.b64encode(buf.getvalue()).decode(), w, h, exif_date


def human_size(n):
    n = int(n or 0)
    return f"{n / 1048576:.1f} МБ" if n >= 1048576 else f"{max(1, round(n / 1024))} КБ"


# ---------- Ollama: занята ли, вызов ----------
def ps_models():
    try:
        return [m.get("name") or m.get("model") for m in requests.get(OLLAMA + "/api/ps", timeout=20).json().get("models", [])]
    except Exception:
        return None


_ollama_started = [0.0]


def start_ollama():
    """Запускает «ollama serve» на этом компьютере, если Ollama не отвечает. Не чаще раза в две минуты; чужой адрес не трогаем."""
    from urllib.parse import urlparse
    u = urlparse(OLLAMA)
    if os.name != "nt" or (u.hostname or "") not in ("localhost", "127.0.0.1"):
        return False
    if time.time() - _ollama_started[0] < 120:
        return False
    _ollama_started[0] = time.time()
    exe = os.environ.get("ARH_OLLAMA_EXE") or os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Ollama", "ollama.exe")
    if not os.path.isfile(exe):
        return False
    env = dict(os.environ, OLLAMA_HOST="127.0.0.1:%d" % (u.port or 11434))
    import subprocess
    subprocess.Popen([exe, "serve"], env=env, creationflags=0x08000000 | 0x00000008,  # без окна, отдельно от программы
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
    return True


def recheck_queue():
    try:
        return [l.strip() for l in open(os.path.join(DATA, "recheck_queue.txt"), encoding="utf-8") if l.strip()]
    except OSError:
        return []


def private_busy():
    """Идёт частный разбор (вкладка «Частный разбор») – ему видеокарта нужнее, ждём."""
    try:
        pid = int(open(os.path.join(DATA, "private_busy.flag")).read().strip())
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, pid)
        if not h:
            return False
        code = ctypes.c_ulong()
        ok = k.GetExitCodeProcess(h, ctypes.byref(code))
        k.CloseHandle(h)
        return bool(ok) and code.value == 259
    except (OSError, ValueError):
        return False


def busy_reason(model):
    if private_busy():
        return "идёт частный разбор (вкладка «Частный разбор»)"
    if os.path.exists(os.path.join(DATA, "pipeline.lock")):
        return "идёт конвейер (pipeline.lock)"
    if recheck_queue():
        return "очередь повторного разбора (recheck_worker)"
    ms = ps_models()
    if ms is None:
        return "Ollama не отвечает"
    other = [m for m in ms if m and m.split(":latest")[0] != model.split(":latest")[0]]
    if other:
        return "в памяти другая модель: " + ", ".join(other)
    return ""


def unload_mine(model):
    try:
        requests.post(OLLAMA + "/api/generate", json={"model": model, "keep_alive": 0}, timeout=60)
    except Exception:
        pass


def wait_free(model):
    """Ждать, пока Ollama не занята другими. Свою модель на время ожидания выгружаем, чужую не трогаем."""
    said = ""
    import ai_provider as AP
    if AP.provider() != "ollama":  # облачный ИИ – видеокарта не нужна
        return
    while True:
        why = busy_reason(model)
        if not why:
            if said:
                log("Ollama свободна, продолжаю")
            return
        if why != said:
            log("жду: " + why)
            said = why
            if model in (ps_models() or []):
                unload_mine(model)
        if os.path.exists(STOP):
            return
        time.sleep(30)


def call(model, system, user, img_b64):
    import ai_provider as AP
    if AP.provider() != "ollama":  # облачный ИИ по ключу API («Настройки → Настроить ИИ»)
        return AP.chat_json(system, user, SCHEMA, img_b64=img_b64, max_tokens=1200)
    last = None
    # qwen3-vl – «думающая» модель: think=false она игнорирует и тратит лимит на рассуждение (пустой ответ),
    # поэтому думать разрешаем и даём запас токенов; gemma отвечает сразу
    thinker = "qwen3" in model
    for attempt in range(3):
        try:
            r = AP.post_chat(timeout=600, json={
                "model": model, "stream": False, "think": thinker, "format": SCHEMA, "keep_alive": "10m",
                "options": {"temperature": 0.15 * attempt, "num_predict": 4000 if thinker else 900, "repeat_penalty": 1.0 if thinker else 1.1,
                            "num_ctx": NUM_CTX},
                "messages": [{"role": "system", "content": system},
                             {"role": "user", "content": user, "images": [img_b64]}]})
            r.raise_for_status()
            j = r.json()
            ans = json.loads(j["message"]["content"])
            ans["_tokens"] = [j.get("prompt_eval_count"), j.get("eval_count"),  # токены и секунды: промпт, ответ, загрузка
                              round((j.get("prompt_eval_duration") or 0) / 1e9, 1), round((j.get("eval_duration") or 0) / 1e9, 1),
                              round((j.get("load_duration") or 0) / 1e9, 1)]
            return ans
        except (json.JSONDecodeError, KeyError) as e:
            last = e
        except requests.HTTPError as e:
            last = e
            if attempt == 2:
                raise
    raise last


# ---------- контекст ----------
class Ctx:
    def __init__(self):
        self.rows = load_index()
        self.idx = {r["key"]: r for r in self.rows}
        info, folders = S8.folder_tree(self.rows)
        self.info = info
        self.other = S8.other_drives()
        self.planned = []
        pf = os.path.join(DATA, "planned_folders.txt")
        if os.path.exists(pf):
            self.planned = [l.strip() for l in open(pf, encoding="utf-8") if l.strip()]
        self.known = set(folders) | set(self.other) | set(self.planned)
        self.root_of = {}
        self.by_folder = collections.defaultdict(list)
        for r in self.rows:
            self.root_of[(r["folder"].strip("/"), r["name"])] = r["root"]
            self.by_folder[(r["root"], r["folder"])].append(r["name"])
        for v in self.by_folder.values():
            v.sort()
        self.knn = {}
        p = os.path.join(DATA, "mm_knn.jsonl")
        if os.path.exists(p):
            for l in open(p, encoding="utf-8"):
                try:
                    j = json.loads(l)
                    self.knn[j["key"]] = j
                except (ValueError, KeyError):
                    pass

    def base_paths(self):
        """Верх дерева: 2 уровня везде, мероприятия до уровня <Формат>/<Мероприятие>, новые разделы."""
        keep = set()
        for p in self.info:
            c = p.count("/")
            if c <= 1 or (p.startswith("Документы/") and c <= 2) or (p.startswith("Документы/Мероприятия/") and c <= 3) \
                    or (p.startswith("Направления деятельности/") and c <= 2) or (p.startswith("Документы/Методические материалы/") and c <= 2):
                keep.add(p)
        return keep

    def base_tree(self):
        """Постоянная часть дерева – идёт в системный промпт: он одинаков для всех картинок, и Ollama берёт его
        из кэша (не пересчитывает ~9 тыс. токенов на каждой картинке)."""
        if getattr(self, "_bt", None) is None:
            keep, okeep = self.base_paths(), {p for p in self.other if p.count("/") <= 1}
            pl = "\n".join(p for p in self.planned if p not in self.info)
            self._bt = ("ДЕРЕВО ПАПОК (верхние уровни; пути копируй ДОСЛОВНО). Папок «Разобрать» здесь нет: это вход, а не место назначения.\n" +
                        S8.compact_lines(keep, self.info, {}) +
                        ("\n\nНОВЫЕ РАЗДЕЛЫ (по указанию владелец; можно класть, будут созданы):\n" + pl if pl else "") +
                        "\n\nДРУГИЕ ОБЩИЕ ДИСКИ (путь начинается с названия диска):\n" + S8.compact_lines(okeep, self.other, {}))
            self._base = (keep, okeep)
        return self._bt

    def extra(self, cands):
        """Ветки вокруг вероятных мест этой картинки, которых нет в постоянном дереве (полными путями)."""
        self.base_tree()
        keep, okeep = set(self._base[0]), set(self._base[1])
        k0, o0 = set(keep), set(okeep)
        heads = {p.split("/")[0] for p in self.other}
        for c in cands:
            c = S8.trim(c)
            pool, tgt = (self.other, okeep) if c.split("/")[0] in heads else (self.info, keep)
            parts = c.split("/")
            for L in range(1, len(parts) + 1):
                pre = "/".join(parts[:L])
                tgt |= {p for p in pool if p.rpartition("/")[0] == pre}
            tgt |= {p for p in pool if p.startswith(c + "/") and p.count("/") <= c.count("/") + 2}
        lines = S8.compact_lines(keep - k0, self.info, {}, indent=False) if keep - k0 else ""
        lo = S8.compact_lines(okeep - o0, self.other, {}, indent=False) if okeep - o0 else ""
        return "\n".join(x for x in (lines, lo) if x)

    def tree(self, cands):
        keep = self.base_paths()
        okeep = {p for p in self.other if p.count("/") <= 1}
        for c in cands:
            c = S8.trim(c)
            head = c.split("/")[0]
            pool, tgt = (self.other, okeep) if head in {p.split("/")[0] for p in self.other} else (self.info, keep)
            parts = c.split("/")
            for L in range(1, len(parts) + 1):
                pre = "/".join(parts[:L])
                tgt |= {p for p in pool if p.rpartition("/")[0] == pre}
            tgt |= {p for p in pool if p.startswith(c + "/") and p.count("/") <= c.count("/") + 2}
        mo = S8.compact_lines(keep, self.info, {})
        ot = S8.compact_lines(okeep, self.other, {})
        pl = "\n".join(p for p in self.planned if p not in self.info)
        return (mo + ("\n\nНОВЫЕ РАЗДЕЛЫ (по указанию владелец; можно класть, будут созданы):\n" + pl if pl else "") +
                "\n\nДРУГИЕ ОБЩИЕ ДИСКИ (путь начинается с названия диска):\n" + ot)

    def neighbors(self, k):
        """[(строка для модели, папка-кандидат)] и кандидаты kNN."""
        j = self.knn.get(k) or {}
        out, cands = [], []
        for s in j.get("neighbors") or []:
            m = re.match(r"(.*?)\s+\[(/?[^\]]*)\]\s*([\d.]+)?\s*$", s.strip())
            if not m:
                continue
            name, folder, sim = m.group(1).strip(), m.group(2).strip("/"), m.group(3) or ""
            root = self.root_of.get((folder, name), "")
            full = folder if root.startswith("Основной архив") or not root else f"{root}/{folder}"
            mark = " (тоже не разобран)" if UNSORTED.search(folder) else ""
            out.append(f"- {name}  [{full}]  сходство {sim}{mark}")
            if not mark:
                cands.append(full)
        cs = []
        for c, sc in j.get("cands") or []:
            c = (c or "").strip("/")
            c = c.split("/", 1)[1] if c.startswith("Основной архив/") else c
            cs.append(f"- {c}  ({sc})")
            cands.append(c)
        return out, cs, cands

    def siblings(self, r, n=6):
        lst = self.by_folder.get((r["root"], r["folder"]), [])
        try:
            i = lst.index(r["name"])
        except ValueError:
            return []
        return [x for x in lst[max(0, i - n): i + n + 1] if x != r["name"]]


def user_msg(ctx, r, w, h, exif_date, text, done_near, proposed):
    nb, cs, cands = ctx.neighbors(r["key"])
    cur = [x for x in r["folder"].strip("/").split("/") if x]
    for L in range(len(cur), 0, -1):  # устроенный предок текущей папки – тоже кандидат
        p = "/".join(cur[:L])
        if not UNSORTED.search(p):
            cands.append(p)
            break
    tree = ctx.extra(list(dict.fromkeys(cands))[:10]) or "(нет)"
    tg = re.search(r"photo_(\d{4})-(\d{2})-(\d{2})", r["name"], re.I)
    cam = re.search(r"(?:IMG|VID|PXL|DSC)?[_-]?((?:19|20)\d{2})(\d{2})(\d{2})[_-]\d{4,6}", r["name"])
    hint = (f"\nДата в имени Telegram (момент сохранения на компьютер, НЕ дата события): {tg[1]}-{tg[2]}-{tg[3]}" if tg else
            f"\nДата в имени файла камеры/телефона (обычно дата съёмки; надёжна, если совпадает с EXIF или EXIF нет): {cam[1]}-{cam[2]}-{cam[3]}" if cam else "")
    sib = "\n".join(f"- {s}" for s in ctx.siblings(r)) or "(нет)"
    dn = "\n".join(f"- {n} → {f}" for n, f in done_near) or "(нет)"
    pr = "\n".join(f"- {p}" for p in proposed) or "(нет)"
    root = "" if r["root"].startswith("Основной архив") else f"диск «{r['root']}», "
    return f"""ДОПОЛНИТЕЛЬНЫЕ ПАПКИ вокруг вероятных мест этой картинки (к дереву из системного сообщения; пути копируй ДОСЛОВНО):
{tree}

УЖЕ ПРЕДЛОЖЕННЫЕ НОВЫЕ ПАПКИ для других картинок (если та же тема – используй их):
{pr}

ПОХОЖИЕ ПО ИЗОБРАЖЕНИЮ ФАЙЛЫ (имя [папка] сходство 0..1):
{chr(10).join(nb) or '(нет)'}

ВЕРОЯТНЫЕ ПАПКИ ПО СОСЕДЯМ (папка, вес):
{chr(10).join(cs) or '(нет)'}

ФАЙЛЫ РЯДОМ В ТОЙ ЖЕ ПАПКЕ (по алфавиту; серия часто идёт подряд):
{sib}

УЖЕ ПРЕДЛОЖЕНО ДЛЯ СОСЕДНИХ ФАЙЛОВ ЭТОЙ ПАПКИ (имя → папка):
{dn}

КАРТИНКА (приложена)
Текущее имя: {r['name']}
Текущая папка: {root}{r['folder']}
Размер файла: {human_size(r.get('size'))}, разрешение {w}×{h}
Дата изменения файла (НЕ дата события): {r.get('modified', '')}
Дата съёмки EXIF: {exif_date or 'нет'}{hint}
Распознанный текст: {text[:1500] if text.strip() else '(нет)'}

Посмотри на картинку и ответь JSON."""


# ---------- проверка ответа ----------
BAD_WORDS = re.compile(r"(^|[_\-(])(копия|новый|новая|финал|img|scan|photo|whatsapp|screenshot|снимок-экрана|без-названия)([_\-).]|$)", re.I)


def check(a, r, ctx, exif_date):
    bad = []
    ext = os.path.splitext(r["name"])[1]
    nn = unicodedata.normalize("NFC", (a.get("new_name") or "").strip())
    if nn:
        nn = re.sub(r"\s+", "-", nn)
        stem, e2 = os.path.splitext(nn)
        if e2.lower() != ext.lower():  # расширение – прежнее
            stem = nn if not re.fullmatch(r"\.[A-Za-z0-9]{2,5}", e2 or "") else stem
            nn = stem + ext
        if BAD_WORDS.search(os.path.splitext(nn)[0]):
            bad.append("запрещённое слово в имени")
        if len(nn) > 100:
            bad.append("имя длиннее 100 знаков")
        m = re.match(r"(\d{4})(-\d{2})?(-\d{2})?", nn)
        if m and a.get("date_source") in ("нет", ""):
            bad.append("дата в имени без источника")
        if m and a.get("date_source") == "EXIF" and exif_date and not exif_date.startswith(m.group(0)[:len(m.group(0))]):
            bad.append("дата в имени не совпадает с EXIF")
    a["new_name"] = nn
    tf, nf = S8.trim(a.get("target_folder")), S8.trim(a.get("new_folder"))
    a["target_folder"], a["new_folder"] = tf, nf
    if tf and nf:
        if tf in ctx.known:
            a["new_folder"] = nf = ""
        else:
            a["target_folder"] = tf = ""
    if tf and tf not in ctx.known:  # модель поставила несуществующую папку в target – считаем новой
        a["new_folder"], a["target_folder"] = tf, ""
        nf, tf = tf, ""
    if nf:
        if nf in ctx.known:
            a["target_folder"], a["new_folder"] = nf, ""
        elif nf.rpartition("/")[0] not in ctx.known:
            bad.append("родитель новой папки не существует")
    f = a.get("target_folder") or a.get("new_folder")
    if f and UNSORTED.search(f):
        bad.append("предложена папка «Разобрать»")
    if f and S8.BAD_FOLDER.match(f.rpartition("/")[2]):
        bad.append("папка «Разное/Старое» – не место назначения")
    ym = re.search(r"(?:19|20)\d{2}", f.rpartition("/")[2]) if f else None  # папка проведения другого года
    dy = re.match(r"(?:19|20)\d{2}", a.get("date") or "") or re.match(r"(?:19|20)\d{2}", nn)
    if ym and dy and ym.group(0) != dy.group(0):
        bad.append(f"год папки {ym.group(0)} не совпадает с датой {dy.group(0)}")
    fy = re.match(r"(?:19|20)\d{2}", f.rpartition("/")[2]) if f else None
    if fy and fy.group(0) > time.strftime("%Y"):
        bad.append(f"папка с будущим годом {fy.group(0)}")
    S8.fix_belongs(a)  # путь на другом диске – этот проект
    if not f and not a.get("is_junk"):
        bad.append("папка не указана")
    return bad


# ---------- главный цикл ----------
def targets(ctx):
    dec = {}
    p = os.path.join(DATA, "decisions.jsonl")
    if os.path.exists(p):
        for l in open(p, encoding="utf-8"):
            try:
                j = json.loads(l)
                dec[j["key"]] = j
            except (ValueError, KeyError):
                pass
    done = {k for k, d in dec.items() if d.get("decision") != "undo"}
    t = [r for r in ctx.rows if os.path.splitext(r["name"])[1].lower() in IMG_EXT and UNSORTED.search(r["folder"])
         and r["key"] not in done]
    t.sort(key=lambda r: (r["root"] != "Основной архив", r["root"], r["folder"], r["name"]))
    return t


def main():
    args = sys.argv[1:]
    model = args[args.index("--model") + 1] if "--model" in args else os.environ.get("VLM_MODEL", "gemma4:12b")
    out = os.path.join(DATA, (args[args.index("--out") + 1] if "--out" in args else "decide_images") + ".jsonl")
    limit = int(args[args.index("--limit") + 1]) if "--limit" in args else None
    below_normal()
    if "--keys" not in args:  # полный прогон – один экземпляр
        try:
            old = int(open(PIDF).read().strip())
            k = ctypes.windll.kernel32
            hnd = k.OpenProcess(0x1000, False, old)
            if hnd:
                code = ctypes.c_ulong()
                k.GetExitCodeProcess(hnd, ctypes.byref(code))
                k.CloseHandle(hnd)
                if code.value == 259 and old != os.getpid():
                    print("уже работает процесс", old)
                    return
        except (OSError, ValueError):
            pass
        open(PIDF, "w").write(str(os.getpid()))
    if os.path.exists(STOP):
        os.remove(STOP)
    ctx = Ctx()
    if "--keys" in args:
        want = [l.strip() for l in open(args[args.index("--keys") + 1], encoding="utf-8") if l.strip()]
        todo_rows = [ctx.idx[k] for k in want if k in ctx.idx]
    else:
        todo_rows = targets(ctx)
    prev = {}
    if os.path.exists(out):
        for l in open(out, encoding="utf-8"):
            try:
                j = json.loads(l)
                prev[j["key"]] = j
            except (ValueError, KeyError):
                pass
    done = {k for k, j in prev.items() if "error" not in j}
    todo = [r for r in todo_rows if r["key"] not in done][:limit]
    log(f"[{model}] к разбору {len(todo)}, уже {len(done)}, HEIC {'да' if HEIF else 'нет (pillow-heif не установлен)'}")
    new_seen = collections.Counter(j.get("new_folder") for j in prev.values() if j.get("new_folder"))
    by_folder_done = collections.defaultdict(list)
    for j in prev.values():
        r0 = ctx.idx.get(j["key"])
        f0 = j.get("target_folder") or j.get("new_folder")
        if r0 and f0:
            by_folder_done[(r0["root"], r0["folder"])].append((r0["name"], f0))
    t0, n = time.time(), 0
    for r in todo:
        if os.path.exists(STOP):
            log("найден step13_images.stop – останавливаюсь")
            break
        rec = {"key": r["key"], "name": r["name"], "folder": r["folder"], "model": model, "size": int(r.get("size") or 0)}
        ext = os.path.splitext(r["name"])[1].lower()
        try:
            if ext == ".heic" and not HEIF:
                rec.update(skipped="HEIC: pillow-heif не установлен", error="skipped")
                raise StopIteration
            img, w, h, exif_date = load_image(r["local"])
            rec.update(width=w, height=h, exif_date=exif_date)
            tp = os.path.join(DATA, "text", r["id"] + ".txt")
            text = open(tp, encoding="utf-8", errors="replace").read() if os.path.exists(tp) else ""
            near = by_folder_done.get((r["root"], r["folder"]), [])
            sib = set(ctx.siblings(r, 10))
            done_near = [x for x in near if x[0] in sib][-8:]
            proposed = [p for p, _ in new_seen.most_common(25)]
            user = user_msg(ctx, r, w, h, exif_date, text, done_near, proposed)
            wait_free(model)
            if os.path.exists(STOP):
                log("найден step13_images.stop – останавливаюсь")
                break
            t1 = time.time()
            a = call(model, SYSTEM + "\n\n" + ctx.base_tree(), user, img)
            rec["sec"] = round(time.time() - t1, 1)
            rec["tokens"] = a.pop("_tokens", None)
            rec["bad"] = check(a, r, ctx, exif_date)
            rec.update(a)
            f0 = a.get("target_folder") or a.get("new_folder")
            if f0:
                by_folder_done[(r["root"], r["folder"])].append((r["name"], f0))
            if a.get("new_folder"):
                new_seen[a["new_folder"]] += 1
        except StopIteration:
            pass
        except Exception as e:
            rec["error"] = f"{type(e).__name__}: {e}"[:300]
        with open(out, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        n += 1
        if "error" in rec:
            log(f"ошибка {r['name']}: {rec['error']}")
        if n % 10 == 0:
            log(f"{n}/{len(todo)}  {(time.time() - t0) / n:.1f} с/картинку")
    log(f"готово: {n} за {(time.time() - t0) / 60:.1f} мин")
    if "--keys" not in args:
        try:
            os.remove(PIDF)
        except OSError:
            pass


if __name__ == "__main__":
    main()
