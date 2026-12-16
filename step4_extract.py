"""Шаг 4. Извлечение текста из документов (без ИИ).

docx/pptx/xlsx/odt – разбор XML; pdf – PyMuPDF (если текста почти нет – статус needs_ocr);
doc/rtf/ppt/pub/wbk – конвертация LibreOffice в txt; txt/html/csv/md – как есть;
zip – список вложенных имён. Google Docs (.gdoc и т.п.) локально – заглушки,
статус gdoc_api (их текст берётся через Drive API отдельно).
Возобновляемый. Выход: DATA/text/<id>.txt и DATA/extract.jsonl
"""
import concurrent.futures as cf, html, json, os, re, shutil, subprocess, tempfile, threading, zipfile
from common import DATA, load_index

TXT_DIR = os.path.join(DATA, "text")
OUT = os.path.join(DATA, "extract.jsonl")
from config import SOFFICE
MAX_CHARS = 300_000
LO_PROFILE = os.path.join(DATA, "lo_profile")  # один профиль LibreOffice: новый на каждый файл – это ~10 с
os.makedirs(TXT_DIR, exist_ok=True)
lock, office_lock = threading.Lock(), threading.Lock()

XML_DOCS = {".docx": ["word/document.xml", "word/header", "word/footer", "word/footnotes.xml"],
            ".pptx": ["ppt/slides/slide", "ppt/notesSlides/"],
            ".odt": ["content.xml"], ".odp": ["content.xml"], ".ods": ["content.xml"]}
OFFICE = (".doc", ".rtf", ".ppt", ".pub", ".wbk", ".dot", ".xls", ".pps")
PLAIN = (".txt", ".csv", ".md", ".html", ".htm", ".xml", ".json")
GDOC = (".gdoc", ".gsheet", ".gslides", ".gform", ".gdraw", ".gscript")


def xml_text(path, parts):
    out = []
    with zipfile.ZipFile(path) as z:
        names = sorted(z.namelist(), key=lambda n: [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", n)])
        for n in names:
            if n.endswith(".xml") and any(n.startswith(p) for p in parts):
                x = z.read(n).decode("utf-8", "replace")
                x = re.sub(r"</(w:p|a:p|text:p|text:h)>", "\n", x)
                x = re.sub(r"<(w:tab|w:br)[^>]*/>", " ", x)
                out.append(html.unescape(re.sub(r"<[^>]+>", "", x)))
    return "\n".join(out)


def xlsx_text(path):
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    out = []
    for ws in wb.worksheets:
        out.append(f"## Лист: {ws.title}")
        for row in ws.iter_rows(values_only=True):
            vals = [str(v) for v in row if v is not None]
            if vals:
                out.append(" | ".join(vals))
    return "\n".join(out)


def pdf_text(path):
    import fitz
    with fitz.open(path) as d:
        pages = [p.get_text() for p in d]
    text = "\n\f".join(pages)
    dense = len(re.sub(r"\s", "", text)) / max(len(pages), 1)
    return text, len(pages), dense < 80  # мало текста на страницу – вероятно скан


def office_text(path):
    tmp = tempfile.mkdtemp(prefix="lo_")
    try:
        src = os.path.join(tmp, "in" + os.path.splitext(path)[1].lower())
        shutil.copyfile(path, src)
        with office_lock:
            subprocess.run([SOFFICE, "--headless", f"-env:UserInstallation=file:///{LO_PROFILE}".replace("\\", "/"),
                            "--convert-to", "txt:Text (encoded):UTF8", "--outdir", tmp, src],
                           capture_output=True, timeout=180)
        out = os.path.join(tmp, "in.txt")
        return open(out, encoding="utf-8", errors="replace").read() if os.path.exists(out) else None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def extract_one(r):
    """Текст одного файла: r – запись индекса (нужны key, name, local). Возвращает (запись о статусе, текст или None).
    Без побочных эффектов и без сети; общая для конвейера Диска (work) и разбора хранилищ (storage_ai.py)."""
    ext = os.path.splitext(r["name"])[1].lower()
    rec, text = {"key": r["key"], "ext": ext}, None
    try:
        if ext in XML_DOCS:
            text = xml_text(r["local"], XML_DOCS[ext])
        elif ext in (".xlsx", ".xlsm"):
            text = xlsx_text(r["local"])
        elif ext == ".pdf":
            text, rec["pages"], scan = pdf_text(r["local"])
            if scan:
                rec["status"] = "needs_ocr"
        elif ext in OFFICE:
            text = office_text(r["local"])
            if text is None:
                rec["status"] = "convert_failed"
        elif ext in PLAIN:
            raw = open(r["local"], "rb").read()
            text = raw.decode("utf-8") if not raw.startswith(b"\xff\xfe") else raw.decode("utf-16")
            if ext in (".html", ".htm"):
                text = html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"(?is)<(script|style).*?</\1>", "", text)))
        elif ext == ".zip":
            with zipfile.ZipFile(r["local"]) as z:
                text = "Состав архива:\n" + "\n".join(z.namelist())
        elif ext in GDOC:
            rec["status"] = "gdoc_api"
        else:
            rec["status"] = "unsupported"
    except UnicodeDecodeError:
        text = open(r["local"], encoding="cp1251", errors="replace").read()
    except Exception as e:
        rec["status"], rec["error"] = "error", f"{type(e).__name__}: {e}"[:200]
    if text is not None:
        text = re.sub(r"[ \t]+", " ", re.sub(r"\n{3,}", "\n\n", text)).strip()[:MAX_CHARS]
        rec["chars"] = len(text)
        rec.setdefault("status", "ok" if text else "empty")
    return rec, text


def work(r):
    rec, text = extract_one(r)
    if text is not None:
        with open(os.path.join(TXT_DIR, r["id"] + ".txt"), "w", encoding="utf-8") as f:
            f.write(text)
    with lock, open(OUT, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def main():
    from step3_media import IMG, AV
    index = load_index()
    done = {json.loads(l)["key"] for l in open(OUT, encoding="utf-8")} if os.path.exists(OUT) else set()
    todo = [r for r in index if os.path.splitext(r["name"])[1].lower() not in IMG + AV and r["key"] not in done]
    print(f"к обработке {len(todo)}, уже есть {len(done)}", flush=True)
    with cf.ThreadPoolExecutor(int(os.environ.get("WORKERS", 6))) as ex:
        for i, _ in enumerate(ex.map(work, todo), 1):
            if i % 250 == 0:
                print(f"{i}/{len(todo)}", flush=True)
    import collections
    st = collections.Counter(json.loads(l).get("status") for l in open(OUT, encoding="utf-8"))
    print("итог по статусам:", dict(st))


if __name__ == "__main__":
    main()
