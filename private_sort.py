"""Частный разбор (вкладка «Частный разбор», указание владелец 10.12.2026).

Человек выбирает в таблице папку (или файлы) и нажимает «Разобрать». Локальная модель по тем же правилам,
что и основной разбор, предлагает каждому файлу новое имя и место; человек правит и принимает.
Архивы (zip, rar, 7z, tar, gz) распаковываются 7-Zip во временную папку на D: (Диск не трогается),
каждый файл внутри разбирается отдельно; при одобрении файл копируется в выбранную папку Диска,
а сам архив (если человек согласен) уходит в карантин своего диска.

Данные: DATA/private/<задание>/job.json, items.jsonl (предложения, последняя строка по ключу главная),
decisions.jsonl, unpacked/ (распакованное). Журнал действий на Диске: DATA/private_actions.jsonl.

Запуск: сервер таблицы сам стартует `python private_sort.py run` (один экземпляр, ниже обычного приоритета).
Пока идёт частный разбор, разбор фото (step13) и повторный разбор ждут: файл DATA/private_busy.flag.
"""
import ctypes, datetime, json, os, re, shutil, subprocess, sys, threading, time, unicodedata

def _local_models():
    """Модели Ollama, выбранные в «Настроить ИИ» (для ИИ на компьютере)."""
    try:
        from config import DATA as _D
        s = json.load(open(os.path.join(_D, "app_settings.json"), encoding="utf-8"))
        if (s.get("ai_provider") or "ollama") == "ollama":
            if s.get("ai_model"):
                os.environ.setdefault("LLM_MODEL", s["ai_model"])
            if s.get("ai_vision_model"):
                os.environ.setdefault("VLM_MODEL", s["ai_vision_model"])
    except Exception:
        pass


_local_models()
os.environ.setdefault("LLM_MODEL", "gemma4:26b-a4b")
os.environ.setdefault("NUM_CTX", "49152")
os.environ.setdefault("FULL_TREE", "1")

from common import DATA, MOUNT, load_index, on_mount as C_on_mount  # noqa: E402
import name_check, names_tidy  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
PDIR = os.path.join(DATA, "private")
PID = os.path.join(DATA, "private_worker.pid")
BUSY = os.path.join(DATA, "private_busy.flag")
LOG = os.path.join(DATA, "private_worker.log")
JOURNAL = os.path.join(DATA, "private_actions.jsonl")
QUAR = "_Карантин_Архивариус"
ARCH = {".zip", ".rar", ".7z", ".tar", ".gz", ".tgz", ".bz2", ".xz"}
IMG = {".jpg", ".jpeg", ".png", ".heic", ".gif", ".webp", ".bmp", ".tif", ".tiff"}
DOCS = {".docx", ".docm", ".dotx", ".xlsx", ".xlsm", ".pptx", ".pdf", ".doc", ".rtf", ".ppt", ".pps", ".pub", ".xls", ".odt",
        ".txt", ".csv", ".md", ".html", ".htm", ".xml", ".json"}
SKIP = re.compile(r"^(desktop\.ini|thumbs\.db|\.ds_store|~\$.*|\.~lock.*|_О папке\.txt|_о_папке\.txt)$", re.I)  # «_О папке.txt» – описание папки, не документ
SEVEN = [os.path.join(os.environ[v], "7-Zip", "7z.exe") for v in ("ProgramFiles", "ProgramFiles(x86)") if os.environ.get(v)]  # на ПК без этих переменных 7z ищется в PATH
BADCH = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
lock = threading.RLock()


def log(msg):
    os.makedirs(DATA, exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")


def jl(path):
    out = []
    if os.path.exists(path):
        for l in open(path, encoding="utf-8"):
            try:
                out.append(json.loads(l))
            except ValueError:
                pass
    return out


def append(path, rec):
    with lock, open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def alive(pid):
    try:
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, int(pid))
        if not h:
            return False
        code = ctypes.c_ulong()
        ok = k.GetExitCodeProcess(h, ctypes.byref(code))
        k.CloseHandle(h)
        return bool(ok) and code.value == 259
    except Exception:
        return False


def below_normal():
    try:
        k = ctypes.windll.kernel32
        k.GetCurrentProcess.restype = ctypes.c_void_p
        k.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        k.SetPriorityClass(k.GetCurrentProcess(), 0x4000)
    except Exception:
        pass


# ---------- задания ----------
def jdir(job):
    return os.path.join(PDIR, job)


def jobs():
    out = []
    if os.path.isdir(PDIR):
        for j in sorted(os.listdir(PDIR), reverse=True):
            p = os.path.join(PDIR, j, "job.json")
            if os.path.exists(p):
                try:
                    out.append(json.load(open(p, encoding="utf-8")))
                except ValueError:
                    pass
    return out


def save_job(job):
    os.makedirs(jdir(job["id"]), exist_ok=True)
    tmp = os.path.join(jdir(job["id"]), "job.json.tmp")
    json.dump(job, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    os.replace(tmp, os.path.join(jdir(job["id"]), "job.json"))


def new_job(folder, recursive=True, files=None, model_doc=None, src_abs="", etalon_abs="", copy=True, root=""):
    """folder – путь от «Общие диски» (напр. «Основной архив/Документы/00_Разобрать/Папка»).
    src_abs – любая папка на компьютере («перебор папки», 12.12.2026): файлы разбираются по эталону архива;
    etalon_abs – папка-эталон (пусто – архив на Google Диске); copy – копировать в архив, исходную папку не трогать."""
    if src_abs:
        src_abs = os.path.abspath(src_abs)
        if not os.path.isdir(src_abs):
            raise ValueError("Папка не найдена: " + src_abs)
        if etalon_abs:
            etalon_abs = os.path.abspath(etalon_abs)
            if not os.path.isdir(etalon_abs):
                raise ValueError("Папка эталона не найдена: " + etalon_abs)
            if os.path.normcase(src_abs).startswith(os.path.normcase(etalon_abs) + os.sep):
                raise ValueError("Разбираемая папка лежит внутри эталона – выберите эталоном папку выше или другую")
        folder = os.path.basename(src_abs.rstrip("\\/")) or src_abs
    else:
        folder = folder.strip().strip("/").replace("\\", "/")
        absf = os.path.join(MOUNT, *folder.split("/"))
        if not os.path.isdir(absf):
            raise ValueError("Папка не найдена на Диске: " + folder)
    jid = time.strftime("%Y%m%d-%H%M%S")
    while os.path.exists(jdir(jid)):
        jid += "x"
    job = {"id": jid, "folder": folder, "recursive": bool(recursive), "files": files or [], "created": time.strftime("%d.%m.%Y %H:%M"),
           "state": "в очереди", "done": 0, "total": 0, "note": "", "model_doc": model_doc or os.environ["LLM_MODEL"]}
    if src_abs:
        job.update(src_abs=src_abs, etalon_abs=etalon_abs or "", copy=bool(copy), root=root)
    save_job(job)
    return job


def items(job):
    last = {}
    for r in jl(os.path.join(jdir(job), "items.jsonl")):
        last[r["pkey"]] = r
    dec = {}
    for d in jl(os.path.join(jdir(job), "decisions.jsonl")):
        dec[d["pkey"]] = d
    out = []
    for k, r in last.items():
        r = dict(r)
        r["decision"] = dec.get(k)
        out.append(r)
    out.sort(key=lambda r: r.get("n", 0))
    return out


def skipped(job):
    p = os.path.join(jdir(job), "skip.json")
    return set(json.load(open(p, encoding="utf-8"))) if os.path.exists(p) else set()


def skip_file(job, rel):
    s = skipped(job) | {rel}
    json.dump(sorted(s), open(os.path.join(jdir(job), "skip.json"), "w", encoding="utf-8"), ensure_ascii=False)


def skip_all(job):
    if not job or not job.get("id"):
        raise ValueError("задания нет")
    s = skipped(job["id"]) | set(pending(job))
    json.dump(sorted(s), open(os.path.join(jdir(job["id"]), "skip.json"), "w", encoding="utf-8"), ensure_ascii=False)


def pending(job):
    """Файлы очереди, которые ещё не разобраны и не убраны из разбора (показ в списке)."""
    queue = job.get("queue")
    if queue is None:
        try:
            queue = [rel for _, rel, _ in collect(job)]
        except OSError:
            return []
    done = {r.get("rel") for r in items(job["id"])}
    sk = skipped(job["id"])
    return [rel for rel in queue if rel not in done and rel not in sk]


# ---------- сбор файлов ----------
def seven():
    for p in SEVEN:
        if os.path.exists(p):
            return p
    return shutil.which("7z")


def unpack(src, dst):
    exe = seven()
    if not exe:
        raise RuntimeError("7-Zip не найден")
    os.makedirs(dst, exist_ok=True)
    r = subprocess.run([exe, "x", "-y", "-aou", "-o" + dst, src], capture_output=True, text=True, encoding="utf-8", errors="replace",
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=1800)
    if r.returncode not in (0, 1):
        raise RuntimeError((r.stderr or r.stdout or "ошибка 7-Zip").strip().splitlines()[-1][:200])


def kind_of(name):
    e = os.path.splitext(name)[1].lower()
    return "archive" if e in ARCH else "image" if e in IMG else "doc" if e in DOCS else "other"


def collect(job):
    """Список файлов задания: [(абсолютный путь, путь для показа, из какого архива)]. Архивы распаковываются."""
    src = job.get("src_abs")
    base = src or os.path.join(MOUNT, *job["folder"].split("/"))
    top = os.path.dirname(src.rstrip("\\/")) if src else MOUNT
    out = []
    if job.get("files") and not src:
        cand = [os.path.join(MOUNT, *f.strip("/").split("/")) for f in job["files"]]
    elif job.get("files"):  # выбранные файлы из меню проводника – только они, без соседей по папке
        cand = [os.path.join(src, f) for f in job["files"] if os.path.isfile(os.path.join(src, f))]
    else:
        cand = []
        for root, dirs, files in os.walk(base):
            dirs[:] = sorted(d for d in dirs if d != QUAR and not d.startswith("."))
            cand += [os.path.join(root, f) for f in sorted(files)]
            if not job.get("recursive"):
                break
    for p in cand:
        if SKIP.match(os.path.basename(p)) or p.lower().endswith((".lnk", ".gdoc", ".gsheet", ".gslides", ".gform", ".gdraw")):
            continue
        out.append((p, os.path.relpath(p, top).replace("\\", "/"), ""))
    return out


def job_of(jid):
    try:
        return json.load(open(os.path.join(jdir(jid), "job.json"), encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def tree_of(base, depth=8):
    """Дерево папок эталона (любая папка на компьютере): {путь: (файлов всего, прямых)} – как folder_tree у Диска."""
    total, direct = {}, {}
    for root, dirs, files in os.walk(base):
        dirs[:] = sorted(d for d in dirs if d != QUAR and not d.startswith((".", "$", "_Карантин")))
        rel = os.path.relpath(root, base).replace("\\", "/")
        if rel == ".":
            continue
        if rel.count("/") + 1 >= depth:
            dirs[:] = []
        n = sum(1 for f in files if not SKIP.match(f))
        direct[rel] = n
        parts = rel.split("/")
        for L in range(1, len(parts) + 1):
            k = "/".join(parts[:L])
            total[k] = total.get(k, 0) + n
    return {k: (total[k], direct.get(k, 0)) for k in total}


# ---------- текст документа ----------
def doc_text(path):
    import step4_extract as X
    ext = os.path.splitext(path)[1].lower()
    scan = False
    if ext in X.XML_DOCS:
        t = X.xml_text(path, X.XML_DOCS[ext])
    elif ext in (".xlsx", ".xlsm"):
        t = X.xlsx_text(path)
    elif ext == ".pdf":
        t, _, scan = X.pdf_text(path)
    elif ext in X.OFFICE or ext == ".odt":
        t = X.office_text(path) or ""
    else:
        raw = open(path, "rb").read()
        try:
            t = raw.decode("utf-16") if raw.startswith(b"\xff\xfe") else raw.decode("utf-8")
        except UnicodeDecodeError:
            t = raw.decode("cp1251", errors="replace")
        if ext in (".html", ".htm"):
            t = re.sub(r"<[^>]+>", " ", re.sub(r"(?is)<(script|style).*?</\1>", "", t))
    t = re.sub(r"[ \t]+", " ", re.sub(r"\n{3,}", "\n\n", t or "")).strip()
    return t, scan or (ext == ".pdf" and not text_ok(t))


def text_ok(t):
    """Текст читаемый: достаточно длинный, почти весь из букв, цифр и знаков, есть русские слова.
    Испорченный текстовый слой PDF (шрифт без кодировки) и пустой OCR сюда не проходят."""
    s = re.sub(r"\s", "", t or "")
    if len(s) < 40:
        return False
    good = sum(1 for c in s if (c.isascii() and c.isalnum()) or c in ".,;:()-–—«»\"'/%№!?" or "А" <= c <= "я" or c in "ЁёІіЎў")
    return good / len(s) >= 0.9 and len(re.findall(r"[А-Яа-яЁё]{3,}", t)) >= 5


def ocr_pdf(path, pages=3):
    import fitz
    import step4b_ocr as O
    out = []
    with fitz.open(path) as d:
        for i, p in enumerate(d):
            if i >= pages:
                break
            out.append(O.ocr_page(p.get_pixmap(dpi=150).tobytes("png")))
    return "\n\f".join(out)


# ---------- ожидание видеокарты ----------
def gpu_wait(job):
    import ai_provider as AP
    if AP.provider() != "ollama":  # облачный ИИ: ни видеокарта, ни Ollama не нужны
        return
    import step13_images as I
    said = ""
    while True:
        if os.path.exists(os.path.join(DATA, "pipeline.lock")):
            why = "идёт конвейер"
        else:
            ms = I.ps_models()
            if ms is None:
                I.start_ollama()
            why = "Ollama не отвечает" if ms is None else ""
        if not why:
            return
        if why != said:
            job.update(state="ждёт", note=why)
            save_job(job)
            said = why
        time.sleep(20)


# ---------- разбор одного файла ----------
class Brain:
    """Общее для всех файлов задания: дерево папок, правила, контекст картинок."""

    def __init__(self):
        import step8_decide as S8
        import step13_images as I
        self.S8, self.I = S8, I
        rows = load_index()
        info, folders = S8.folder_tree(rows)
        other = S8.other_drives()
        self.folders = set(folders) | set(other)
        self.full = S8.full_tree(info, other)
        self.mo_counts = {}
        self.ictx = I.Ctx()
        pf = os.path.join(DATA, "planned_folders.txt")
        if os.path.exists(pf):
            self.folders |= {l.strip() for l in open(pf, encoding="utf-8") if l.strip()}
        self.proposed = []
        self._orig_examples = S8.user_examples

    def r_of(self, path, rel, arch, n):
        parts = rel.split("/")
        root = parts[0]
        folder = "/".join(parts[1:-1]) if not arch else "/".join(parts[1:-1])
        st = os.stat(path)
        return {"key": f"private:{n}", "id": f"private_{n}", "name": os.path.basename(path), "root": root, "folder": folder,
                "local": path, "size": st.st_size, "modified": datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d")}

    def doc(self, r, text, siblings, extra):
        S8 = self.S8
        S8.user_examples = lambda rr, tt, k=3: self._orig_examples(rr, tt, k) + extra
        try:
            res = S8.decide_one(r, text[:S8.TEXT_CHARS], [], siblings, self.full, self.folders, {}, self.proposed[-40:], [])
        finally:
            S8.user_examples = self._orig_examples
        f = res["final"]
        folder = S8.trim(f.get("target_folder") or f.get("new_folder") or "")
        if f.get("new_folder") and S8.trim(f["new_folder"]) not in self.proposed:
            self.proposed.append(S8.trim(f["new_folder"]))
        cur = (r["folder"] if r["root"].startswith("Основной архив") else r["root"] + "/" + r["folder"]).strip("/")
        alt = S8.trim(f.get("alt_folder") or "")
        if folder and folder not in self.folders and cur and not S8.UNSORTED.search(cur) and not alt:
            alt = cur  # модель придумала несуществующую папку, а файл уже лежит в устроенной – её вторым вариантом
        return {"name": names_tidy.tidy(res.get("new_name") or ""), "folder": folder, "new": bool(folder) and folder not in self.folders,
                "pct": int(f.get("confidence_pct") or 0), "why": f.get("reasoning", ""), "description": f.get("description", ""),
                "type": f.get("doc_type", ""), "alt": alt, "belongs": f.get("belongs_to", ""),
                "bad": res.get("bad_final") or [], "agree": res.get("agree")}

    def image(self, r, siblings, extra):
        I = self.I
        img, w, h, exif = I.load_image(r["local"])
        self.ictx.by_folder[(r["root"], r["folder"])] = sorted(set(self.ictx.by_folder.get((r["root"], r["folder"]), [])) | set(siblings) | {r["name"]})
        user = I.user_msg(self.ictx, r, w, h, exif, "", [], self.proposed[-25:]) + extra
        model = os.environ.get("VLM_MODEL", "gemma4:12b")
        a = I.call(model, I.SYSTEM + "\n\n" + self.ictx.base_tree(), user, img)
        a.pop("_tokens", None)
        bad = I.check(a, r, self.ictx, exif)
        folder = a.get("target_folder") or a.get("new_folder") or ""
        if a.get("new_folder") and a["new_folder"] not in self.proposed:
            self.proposed.append(a["new_folder"])
        nm = a.get("new_name") or ""
        nm = re.sub(r"_\(([^)]+)\)(?=\.|_|$)", lambda m: "_" + m.group(1)[:1].upper() + m.group(1)[1:], nm)  # «_(уборка)» -> «_Уборка»
        nm = re.sub(r"(^|_)Фото_", r"\1", nm)  # слово «Фото» в имени не пишется (владелец 12.12)
        return {"name": names_tidy.tidy(nm), "folder": folder, "new": bool(a.get("new_folder")),
                "pct": int(a.get("confidence_pct") or 0), "why": (a.get("seen", "") + " " + a.get("reasoning", "")).strip(),
                "description": a.get("seen", ""), "type": a.get("doc_type", ""), "alt": "", "belongs": a.get("belongs_to", ""),
                "bad": bad, "junk": bool(a.get("is_junk")), "exif": exif, "size_px": f"{w}×{h}"}


class EtalonBrain(Brain):
    """Эталон – выбранная папка на компьютере, а не архив на Диске: дерево берётся обходом её подпапок."""

    def __init__(self, base):
        import step8_decide as S8
        import step13_images as I
        self.S8, self.I = S8, I
        info = tree_of(base)
        self.folders = set(info)
        self.full = ("ДЕРЕВО ПАПОК ЭТАЛОНА (архив, куда раскладываются файлы; пути копируй ДОСЛОВНО):\n" +
                     S8.compact_lines(info.keys(), info, {}))
        self.mo_counts = {}
        self.ictx = I.Ctx()
        self.ictx.base_tree = lambda: self.full
        self.proposed = []
        self._orig_examples = S8.user_examples


def run_job(job, brain):
    if job.get("etalon_abs"):
        brain = EtalonBrain(job["etalon_abs"])
    out = os.path.join(jdir(job["id"]), "items.jsonl")
    done = {r["pkey"] for r in jl(out) if not r.get("error")}
    files = collect(job)
    queue = [(p, rel, "") for p, rel, _ in files]
    n = 0
    seen = []
    job.update(state="идёт", total=len(queue), note="", queue=[rel for _, rel, _ in queue])
    save_job(job)
    while queue:
        if os.path.exists(os.path.join(jdir(job["id"]), "stop")):
            job.update(state="остановлено", note="остановлено кнопкой")
            save_job(job)
            return
        path, rel, arch = queue.pop(0)
        n += 1
        pkey = f"{job['id']}:{n}"
        kind = kind_of(path)
        name = os.path.basename(path)
        if rel in skipped(job["id"]):
            job["done"] = n
            save_job(job)
            continue
        rec = {"pkey": pkey, "n": n, "src": path, "rel": rel, "name": name, "archive": arch, "kind": kind,
               "size": os.path.getsize(path), "issues": name_check.issues(name, "image" if kind == "image" else "doc" if kind == "doc" else "other")}
        if kind == "archive":  # распаковать сразу: содержимое – в очередь следом за архивом
            dst = os.path.join(jdir(job["id"]), "unpacked", f"{n:04d}_" + re.sub(r"[^\w.\-]+", "_", os.path.splitext(name)[0])[:40])
            try:
                if pkey not in done or not os.path.isdir(dst):
                    unpack(path, dst)
                inner = []
                for root, dirs, fs in os.walk(dst):
                    dirs.sort()
                    inner += [os.path.join(root, f) for f in sorted(fs) if not SKIP.match(f)]
                rel_arch = rel
                at = 0
                for p in inner:
                    irel = rel_arch + "!/" + os.path.relpath(p, dst).replace("\\", "/")
                    queue.insert(at, (p, irel, rel_arch))
                    at += 1
                job["total"] = job["total"] + len(inner)
                rec["proposal"] = {"action": "quarantine", "why": f"Архив распакован: {len(inner)} файл(ов) разобраны ниже. "
                                   "После переноса содержимого архив можно убрать в карантин.", "name": "", "folder": "", "pct": 90}
                rec["inner"] = len(inner)
            except Exception as e:
                rec["error"] = "не распаковался: " + str(e)[:200]
            if pkey not in done:
                append(out, rec)
            job["done"] = n
            save_job(job)
            continue
        if pkey in done:
            job["done"] = n
            continue
        sib = [s for s in seen[-30:]]
        seen.append(name)
        extra = name_check.prompt_block(name, "image" if kind == "image" else "doc")
        root = rel.split("/")[0]
        if not root.startswith("Основной архив"):
            extra += (f"\nФАЙЛ ЛЕЖИТ НА ДИСКЕ «{root}» (другой проект, не Основной архив). Предлагай папку ЭТОГО диска – путь начинается с "
                      f"«{root}/» – если содержание явно не говорит о другом проекте. Папки основного архива для него – только при явных признаках.\n")
        if arch:
            extra += f"\nФАЙЛ ИЗ АРХИВА «{arch.rsplit('/', 1)[-1]}» (папка архива на Диске: {arch.rsplit('/', 1)[0]}); путь внутри архива: {rel.split('!/', 1)[1]}\n"
        t0 = time.time()
        try:
            r = brain.r_of(path, rel.split("!/")[0] if arch else rel, arch, n)
            r["name"] = name
            if kind == "doc":
                job.update(note="читаю текст: " + name)
                save_job(job)
                text, scan = doc_text(path)
                if scan or len(text) < 80 and path.lower().endswith(".pdf"):
                    gpu_wait(job)
                    job.update(state="идёт", note="распознаю скан: " + name)
                    save_job(job)
                    text = ocr_pdf(path) or text
                    rec["ocr"] = True
                rec["text_head"] = text[:3000]
                if not text_ok(text):
                    rec["text_head"] = ""
                    rec["proposal"] = {"action": "leave", "name": "", "folder": "", "pct": 0,
                                       "why": "Текст документа не распознан (испорченный слой или пустой скан). Назовите и положите вручную."}
                else:
                    gpu_wait(job)
                    job.update(state="идёт", note="модель думает: " + name)
                    save_job(job)
                    rec["proposal"] = brain.doc(r, text, sib, extra)
            elif kind == "image":
                gpu_wait(job)
                job.update(state="идёт", note="модель смотрит картинку: " + name)
                save_job(job)
                rec["proposal"] = brain.image(r, sib, extra)
            else:
                rec["proposal"] = {"action": "leave", "name": "", "folder": "", "pct": 0,
                                   "why": "Видео, звук или неизвестный формат – модель такие не разбирает. Назовите и положите вручную."}
            p = rec["proposal"]
            if job.get("menu") == "rename":  # «Переименовать» из проводника: имя меняем, файл остаётся в своей папке
                p.update(folder="", new=False, alt="")
            if p.get("name"):
                p["issues"] = name_check.issues(p["name"], "image" if kind == "image" else "doc")
        except Exception as e:
            rec["error"] = f"{type(e).__name__}: {e}"[:300]
            log(f"{job['id']} {name}: {rec['error']}")
        rec["sec"] = round(time.time() - t0, 1)
        append(out, rec)
        job["done"] = n
        save_job(job)
    job.update(state="готово", note="", finished=time.strftime("%d.%m %H:%M"))
    save_job(job)


def worker():
    """Один экземпляр: берёт задания «в очереди» по порядку."""
    try:
        old = int(open(PID).read().strip())
        if old != os.getpid() and alive(old):
            return
    except (OSError, ValueError):
        pass
    open(PID, "w").write(str(os.getpid()))
    below_normal()
    brain = None
    try:
        while True:
            todo = [j for j in reversed(jobs()) if j.get("state") in ("в очереди", "идёт", "ждёт")]
            if not todo:
                break
            open(BUSY, "w").write(str(os.getpid()))
            if brain is None:
                brain = Brain()
            job = todo[0]
            log(f"задание {job['id']}: {job['folder']}")
            try:
                run_job(job, brain)
            except Exception as e:
                job.update(state="ошибка", note=f"{type(e).__name__}: {e}"[:300])
                save_job(job)
                log(f"задание {job['id']} упало: {job['note']}")
    finally:
        try:  # выгрузить большую модель, чтобы разбор фото не ждал час
            import requests
            from config import OLLAMA_URL
            requests.post(OLLAMA_URL + "/api/generate", json={"model": os.environ["LLM_MODEL"], "keep_alive": 0}, timeout=60)
        except Exception:
            pass
        for p in (BUSY, PID):
            try:
                os.remove(p)
            except OSError:
                pass


def busy():
    """Для других разборов: идёт ли частный разбор (тогда им ждать)."""
    try:
        return alive(int(open(BUSY).read().strip()))
    except (OSError, ValueError):
        return False


# ---------- исполнение решений ----------
def clean(name, src):
    name = BADCH.sub("-", unicodedata.normalize("NFC", (name or "").strip())).rstrip(". ")
    ext = os.path.splitext(src)[1]
    if not name:
        return os.path.basename(src)
    nx = os.path.splitext(name)[1]
    if ext and not (nx and 1 < len(nx) <= 6 and any(c.isalpha() for c in nx)):
        name += ext
    return name


def place(folder, root, base=None):
    base = base or MOUNT
    tf = (folder or "").strip().strip("/")
    head = tf.split("/")[0]
    if not root:  # эталон – своя папка: путь от её корня
        rel = tf
    else:
        rel = tf if head != root and os.path.isdir(os.path.join(base, head)) else root + "/" + tf
    return os.path.join(base, *rel.split("/")), rel


def free_name(d, name):
    stem, ext = os.path.splitext(name)
    k, cand = 1, name
    while os.path.exists(os.path.join(d, cand)):
        k += 1
        cand = f"{stem}_{k}{ext}"
    return cand


def write_props(path, description, title=""):
    """Описание в свойства файла (Office: docProps/core.xml; PDF: метаданные). Дата изменения сохраняется."""
    ext = os.path.splitext(path)[1].lower()
    if not description:
        return ""
    st = os.stat(path)
    try:
        if ext in (".docx", ".xlsx", ".pptx", ".docm", ".xlsm"):
            import zipfile
            from xml.sax.saxutils import escape
            tmp = path + ".props.tmp"
            with zipfile.ZipFile(path) as zi, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zo:
                core = zi.read("docProps/core.xml").decode("utf-8") if "docProps/core.xml" in zi.namelist() else None
                for it in zi.infolist():
                    if it.filename == "docProps/core.xml":
                        continue
                    zo.writestr(it, zi.read(it.filename))
                if core is None:
                    return "нет docProps/core.xml"
                d = escape(description)
                if "<dc:description" in core:
                    core = re.sub(r"<dc:description[^>]*>.*?</dc:description>|<dc:description\s*/>", f"<dc:description>{d}</dc:description>", core, flags=re.S)
                else:
                    core = core.replace("</cp:coreProperties>", f"<dc:description>{d}</dc:description></cp:coreProperties>")
                if title and not re.search(r"<dc:title>[^<]+</dc:title>", core):
                    t = escape(title)
                    core = re.sub(r"<dc:title\s*/>|<dc:title>\s*</dc:title>", "", core).replace("</cp:coreProperties>", f"<dc:title>{t}</dc:title></cp:coreProperties>")
                zo.writestr("docProps/core.xml", core)
            os.replace(tmp, path)
        elif ext == ".pdf":
            import fitz
            with fitz.open(path) as d:
                m = d.metadata or {}
                m["subject"] = description[:500]
                if title and not m.get("title"):
                    m["title"] = title
                d.set_metadata(m)
                d.saveIncr()
        else:
            return ""
        os.utime(path, (st.st_atime, st.st_mtime))
        return "описание записано в свойства"
    except Exception as e:
        try:
            os.remove(path + ".props.tmp")
        except OSError:
            pass
        return f"свойства не записаны: {type(e).__name__}"


def decide(job, pkey, decision, name="", folder="", props=True, run=True):
    """decision: move | quarantine | leave | undo. Выполняет сразу и пишет журнал. Возвращает запись решения.
    run=False (настройка «Переносить сразу» выключена): решение только записывается, выполнит его run_planned()."""
    rec = next((r for r in items(job) if r["pkey"] == pkey), None)
    if not rec:
        raise ValueError("нет такого файла в задании")
    prev = rec.get("decision") or {}
    if not run and decision in ("move", "quarantine"):
        if prev and prev.get("decision") in ("move", "quarantine") and (prev.get("exec") or {}).get("ok"):
            raise ValueError("уже выполнено – сначала «Отменить»")
        if decision == "move" and not folder.strip() and (rec.get("archive") or (job_of(job).get("src_abs") and job_of(job).get("menu") != "rename")):
            raise ValueError("укажите папку в архиве, куда положить файл")
        d = {"pkey": pkey, "decision": decision, "name": name, "folder": folder, "time": time.strftime("%Y-%m-%d %H:%M:%S"),
             "exec": {"ok": None, "planned": True, "note": "решение записано, перенос – кнопкой «Перенести сейчас»"}}
        append(os.path.join(jdir(job), "decisions.jsonl"), d)
        return d
    if decision == "undo":
        res = undo(job, prev)
        d = {"pkey": pkey, "decision": "undo", "time": time.strftime("%Y-%m-%d %H:%M:%S"), "exec": res}
        append(os.path.join(jdir(job), "decisions.jsonl"), d)
        return d
    if prev and prev.get("decision") in ("move", "quarantine") and (prev.get("exec") or {}).get("ok"):
        raise ValueError("уже выполнено – сначала «Отменить»")
    src = rec["src"]
    jb = job_of(job)
    ext = bool(jb.get("src_abs"))  # перебор папки с компьютера: исходная папка – не часть архива
    base = jb.get("etalon_abs") or MOUNT
    root = jb.get("root", "") if ext else rec["rel"].split("/")[0]
    res = {"ok": True, "note": ""}
    with lock:
        if not os.path.exists(src):
            res = {"ok": False, "note": "файла уже нет на месте"}
        elif decision == "move":
            if not folder.strip():
                dst_dir, rel = os.path.dirname(src), ""
                if rec.get("archive") or (ext and jb.get("menu") != "rename"):  # «Переименовать» из проводника – на месте
                    raise ValueError("укажите папку в архиве, куда положить файл")
            else:
                dst_dir, rel = place(folder, root, base)
            if len(dst_dir) > 230:
                raise ValueError("слишком длинный путь папки")
            nm = clean(name or rec["name"], src)
            os.makedirs(dst_dir, exist_ok=True)
            if os.path.normcase(os.path.join(dst_dir, nm)) != os.path.normcase(src):
                nm = free_name(dst_dir, nm)
            dst = os.path.join(dst_dir, nm)
            if len(dst) > 250:
                raise ValueError("путь длиннее 250 знаков – сократите имя")
            if rec.get("archive") or (ext and jb.get("copy", True)):
                shutil.copy2(src, dst)  # из распакованного архива или чужой папки – копия (оригинал остаётся на месте)
                how = "copy"
            elif ext:
                shutil.move(src, dst)  # с другого диска компьютера – перенос (копия + удаление исходника делает shutil)
                how = "move"
            elif os.path.normcase(dst) != os.path.normcase(src):
                os.rename(src, dst)  # тот же том – Диск сохраняет ID файла
                how = "rename"
            else:
                how = "same"
            res.update(to=os.path.relpath(dst, base).replace("\\", "/"), to_abs=dst, how=how)
            if props and rec.get("proposal", {}).get("description"):
                res["props"] = write_props(dst, rec["proposal"]["description"], os.path.splitext(nm)[0])
            append(JOURNAL, {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "job": job, "pkey": pkey, "from": src, "to": dst, "how": how})
        elif decision == "quarantine":
            if ext:
                res.update(to="", how="skip", note="файл остаётся в исходной папке, в архив не попадает")
            elif rec.get("archive"):
                res.update(to="", how="skip", note="файл из архива не копируется на Диск")
            else:
                qd = os.path.join(MOUNT, root, QUAR, datetime.date.today().isoformat())
                os.makedirs(qd, exist_ok=True)
                dst = os.path.join(qd, free_name(qd, os.path.basename(src)))
                os.rename(src, dst)
                res.update(to=os.path.relpath(dst, MOUNT).replace("\\", "/"), how="rename")
                append(JOURNAL, {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "job": job, "pkey": pkey, "from": src, "to": dst, "how": "rename"})
    d = {"pkey": pkey, "decision": decision, "name": name, "folder": folder, "time": time.strftime("%Y-%m-%d %H:%M:%S"), "exec": res}
    append(os.path.join(jdir(job), "decisions.jsonl"), d)
    return d


def planned():
    """Записанные, но не выполненные решения всех заданий: [{job, pkey, decision}]."""
    out = []
    for jb in jobs():
        for r in items(jb["id"]):
            d = r.get("decision") or {}
            if d.get("decision") in ("move", "quarantine") and (d.get("exec") or {}).get("planned"):
                out.append({"job": jb["id"], "pkey": r["pkey"], "decision": d["decision"]})
    return out


def run_planned(job, pkey):
    """Выполнить записанное решение (кнопка «Перенести сейчас»)."""
    rec = next((r for r in items(job) if r["pkey"] == pkey), None)
    d = (rec or {}).get("decision") or {}
    if not d.get("exec", {}).get("planned"):
        raise ValueError("решение уже выполнено или отменено")
    return decide(job, pkey, d["decision"], d.get("name", ""), d.get("folder", ""), run=True)


def undo(job, prev):
    ex = (prev or {}).get("exec") or {}
    if not ex.get("ok") or not ex.get("to"):
        return {"ok": True, "note": "на Диске ничего не делалось"}
    rec = next((r for r in items(job) if r["pkey"] == prev["pkey"]), {})
    dst = C_on_mount(ex.get("to_abs")) or os.path.join(MOUNT, *ex["to"].split("/"))
    if not os.path.exists(dst):
        return {"ok": False, "note": "файла уже нет там, куда он был перенесён"}
    with lock:
        if ex.get("how") == "copy":
            # копия (оригинал цел): не удаляем, а убираем в карантин эталона/Диска – вернуть можно руками
            jb = job_of(job)
            base = jb.get("etalon_abs") or os.path.join(MOUNT, (ex.get("to") or "").split("/")[0])
            qd = os.path.join(base, QUAR, time.strftime("%Y-%m-%d"), "отменённые копии")
            os.makedirs(qd, exist_ok=True)
            q = os.path.join(qd, os.path.basename(dst))
            i = 2
            while os.path.exists(q):
                b, e = os.path.splitext(os.path.basename(dst))
                q = os.path.join(qd, f"{b}_{i}{e}")
                i += 1
            shutil.move(dst, q)
        elif ex.get("how") == "move":
            src = rec.get("src")
            if os.path.exists(src):
                return {"ok": False, "note": "на прежнем месте уже есть файл с таким именем"}
            os.makedirs(os.path.dirname(src), exist_ok=True)
            shutil.move(dst, src)
        elif ex.get("how") == "rename":
            src = rec.get("src")
            os.makedirs(os.path.dirname(src), exist_ok=True)
            if os.path.exists(src):
                return {"ok": False, "note": "на прежнем месте уже есть файл с таким именем"}
            os.rename(dst, src)
        append(JOURNAL, {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "job": job, "pkey": prev["pkey"], "undo": True, "from": dst, "to": rec.get("src")})
    return {"ok": True, "note": "возвращено"}


if __name__ == "__main__":
    if sys.argv[1:2] == ["run"]:
        worker()
    elif sys.argv[1:2] == ["new"]:
        print(new_job(sys.argv[2]))
