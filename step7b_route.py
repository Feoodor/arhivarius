"""Шаг 7b. Куда класть – второй способ: локальная LLM выбирает категорию из существующих папок.

Для документов, где соседи (шаг 7) не уверены. Категории = папки 2-го уровня устроенной части
основного архива (>= 15 файлов), у каждой – 4 примера имён. Модель отвечает номером категории
(0 = ни одна не подходит) и уверенностью high/medium/low.
Точность измеряется на справочных файлах (тот же запрос, сам файл из примеров исключён):
доверяем только тем значениям уверенности, где точность >= PRECISION при >= MIN_CELL примерах.
Выход: DATA/route.jsonl (все ответы), DATA/route_calibration.json.  Возобновляемый.
Запуск: LLM_MODEL=qwen3.8:27b python step7b_route.py [число_калибровочных_файлов=400]
"""
import collections, csv, json, os, random, re, sys, time
from config import OLLAMA_URL
import requests
from common import DATA, load_index

MODEL = os.environ.get("LLM_MODEL", "gemma4:12b")
PRECISION, MIN_CELL = 0.95, 30
UNSORTED = re.compile(r"разобрать|перенести|неразобр", re.I)
TAG = os.environ.get("ROUTE_TAG", "")  # "" – первый проход; "2" – второй, только сложные файлы
TEXT_CHARS = int(os.environ.get("TEXT_CHARS", 2500))
OUT = os.path.join(DATA, f"route{TAG}.jsonl")
CAL = os.path.join(DATA, f"route_calibration{TAG}.json")
SCHEMA = {"type": "object", "required": ["folder", "confidence", "reason"], "properties": {
    "folder": {"type": "integer"}, "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
    "reason": {"type": "string"}}}
PROMPT = """Ты архивариус владельца архива. Определи, в какую папку архива должен лежать документ.
Папки (номер, путь, примеры файлов в ней):
{taxonomy}
0. Ни одна не подходит.

Выбери ОДИН номер. Если документ явно не относится ни к одной папке или данных мало – 0 и confidence low.
confidence: high – уверен, что именно эта папка; medium – вероятно; low – догадка.
reason: одна короткая фраза.

Имя файла: {name}

Текст (начало):
{text}"""


def taxonomy(rows):
    by = collections.defaultdict(list)
    for r in rows:
        if r["root"].startswith("Основной архив") and not UNSORTED.search(r["folder"]):
            c = r["folder"].strip("/").split("/")
            if len(c) >= 2:
                by["/".join(c[:2])].append(r["name"])
    return {k: v for k, v in by.items() if len(v) >= 15}


def render(tax, skip_name=None):
    random.seed(7)
    lines, keys = [], sorted(tax)
    for n, k in enumerate(keys, 1):
        ex = [x for x in tax[k] if x != skip_name]
        lines.append(f"{n}. {k} (файлов {len(tax[k])}; примеры: {'; '.join(random.sample(ex, min(4, len(ex))))})")
    return keys, "\n".join(lines)


def call(prompt):
    r = requests.post(OLLAMA_URL + "/api/chat", timeout=900, json={
        "model": MODEL, "stream": False, "think": False, "format": SCHEMA, "keep_alive": "30m",
        "options": {"temperature": 0, "num_ctx": 8192 if TEXT_CHARS > 3000 else 6144},
        "messages": [{"role": "user", "content": prompt}]})
    r.raise_for_status()
    return json.loads(r.json()["message"]["content"])


def trusted():
    """key -> целевая папка (с корнем) для ответов модели с измеренной точностью >= PRECISION."""
    idx = {r["key"]: r for r in load_index()}
    res = {}
    for tag in ("", "2"):
        out, cp = os.path.join(DATA, f"route{tag}.jsonl"), os.path.join(DATA, f"route_calibration{tag}.json")
        if not (os.path.exists(out) and os.path.exists(cp)):
            continue
        cal = json.load(open(cp, encoding="utf-8"))
        ok = {k for k, v in cal.items() if v["precision"] >= PRECISION and v["n"] >= MIN_CELL}
        for l in open(out, encoding="utf-8"):
            j = json.loads(l)
            if j["kind"] == "real" and j.get("folder") and j.get("conf") in ok:
                res.setdefault(j["key"], idx[j["key"]]["root"] + "/" + j["folder"])
    return res


def main():
    n_cal = int(sys.argv[1]) if len(sys.argv) > 1 else 400
    rows = load_index()
    idx = {r["key"]: r for r in rows}
    tax = taxonomy(rows)
    done = {json.loads(l)["key"] for l in open(OUT, encoding="utf-8")} if os.path.exists(OUT) else set()
    props = list(csv.DictReader(open(os.path.join(DATA, "proposals.csv"), encoding="utf-8-sig")))
    todo_cal = [p for p in props if p["unsorted"] == "0" and p["root"].startswith("Основной архив")
                and "/".join(p["folder"].strip("/").split("/")[:2]) in tax]
    random.seed(11)
    todo_cal = random.sample(todo_cal, min(n_cal, len(todo_cal)))
    todo_real = [p for p in props if p["decision"] == "human_low_confidence" and p["root"].startswith("Основной архив")]
    if TAG == "2":  # второй проход: калибруем на файлах, которые первый проход не осилил, и решаем нерешённое
        first = [json.loads(l) for l in open(os.path.join(DATA, "route.jsonl"), encoding="utf-8")]
        hard = {j["key"] for j in first if j["kind"] == "cal" and ("error" in j or j["folder"] != j["truth"] or j["conf"] != "high")}
        todo_cal = [p for p in props if p["key"] in hard]
        solved = set(trusted())
        todo_real = [p for p in todo_real if p["key"] not in solved]
    t0, n = time.time(), 0
    for kind, items in (("cal", todo_cal), ("real", todo_real)):
        for p in items:
            if p["key"] in done:
                continue
            r = idx[p["key"]]
            text = open(os.path.join(DATA, "text", r["id"] + ".txt"), encoding="utf-8").read()[:TEXT_CHARS]
            keys, tx = render(tax, skip_name=r["name"] if kind == "cal" else None)
            rec = {"key": p["key"], "kind": kind}
            try:
                a = call(PROMPT.format(taxonomy=tx, name=r["name"], text=text))
                rec.update(folder=keys[a["folder"] - 1] if 1 <= a["folder"] <= len(keys) else "", conf=a["confidence"], why=a["reason"][:200])
                if kind == "cal":
                    rec["truth"] = "/".join(p["folder"].strip("/").split("/")[:2])
            except Exception as e:
                rec["error"] = f"{type(e).__name__}: {e}"[:200]
            with open(OUT, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            n += 1
            if n % 25 == 0:
                print(f"{n} ответов, {(time.time() - t0) / n:.1f} с/файл", flush=True)
    # калибровка
    st = collections.defaultdict(lambda: [0, 0])
    for l in open(OUT, encoding="utf-8"):
        j = json.loads(l)
        if j["kind"] == "cal" and "error" not in j:
            c = st[j["conf"]]
            c[0] += 1
            c[1] += j["folder"] == j["truth"]
    cal = {k: {"n": v[0], "precision": round(v[1] / v[0], 3)} for k, v in st.items()}
    json.dump(cal, open(CAL, "w"), indent=1)
    print("калибровка по уверенности:", cal)


if __name__ == "__main__":
    main()
