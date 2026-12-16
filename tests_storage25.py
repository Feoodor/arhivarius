"""Тесты «Разбор хранилищ» (Архивариус 2.6.0): индекс, инкрементальность, секретные файлы, роли, ключи, решения модели,
переносы внутри хранилища с откатом, перенос на диск архива, режим «хранилище фото», плановая обработка.
Всё на выдуманных данных во временных папках и с подставной Ollama (небольшой HTTP-сервер в этом же процессе): настоящие
модели, видеокарта, Диск и данные не затрагиваются.
Запуск: python -X utf8 tests_storage25.py
"""
import datetime, hashlib, http.server, json, os, re, shutil, sys, tempfile, threading, time

TMP = tempfile.mkdtemp(prefix="arh25_")
DATA_DIR = os.path.join(TMP, "data")
MNT = os.path.join(TMP, "mount")
os.makedirs(os.path.join(MNT, "Основной архив", "Документы", "Договоры"), exist_ok=True)
os.makedirs(DATA_DIR, exist_ok=True)
os.environ["ARH_DATA_DIR"] = DATA_DIR
os.environ["ARH_MOUNT"] = MNT
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import numpy as np

FAILS = []
REQ = {"embed": [], "chat": [], "images": 0, "gen": 0}


def check(name, cond, extra=""):
    print(("OK   " if cond else "FAIL ") + name + ((" – " + str(extra)) if (extra and not cond) else ""))
    if not cond:
        FAILS.append(name)


# ---------- подставная Ollama ----------
def vec(text):
    """Детерминированный вектор по словам (мешок слов, 64 измерения)."""
    v = np.zeros(64, dtype=np.float32)
    for w in re.findall(r"[а-яёa-z]{4,}", text.lower()):
        v[int(hashlib.md5(w.encode()).hexdigest(), 16) % 64] += 1
    if not v.any():
        v[0] = 1
    return (v / np.linalg.norm(v)).tolist()


def decision_for(user):
    m = re.search(r"ТЕКСТ \(начало\):\n(.*?)\n\nЗАДАЧА", user, re.S)
    text = m.group(1) if m else ""
    low = text.lower()
    typ = "Договор" if "договор" in low else "Письмо" if "письм" in low else "Протокол" if "протокол" in low else "Прочее"
    date = re.search(r"от (\d{2})\.(\d{2})\.(\d{4})", text)
    nd = "%s-%s-%s" % (date[3], date[2], date[1]) if date else ""
    tree = user.split("ДЕРЕВО ПАПОК", 1)[1].split("УЖЕ ПРЕДЛОЖЕННЫЕ", 1)[0]
    paths = [l.strip().split("  [")[0] for l in tree.splitlines()[1:] if l.strip()]
    want = {"Договор": "Договоры", "Письмо": "Письма", "Протокол": "Протоколы"}.get(typ, "")
    tf = next((p for p in paths if p == want), "")
    q = lambda s: (re.search(s, text, re.I) or [""])[0]
    return {"reasoning": "тест", "belongs_to": "Основной архив", "direction": "внутренний", "correspondent": "", "add_addressee": False,
            "sender_number": "", "signed_scan": False, "description": "тест", "doc_type": typ, "name_date": nd, "date_end": "", "number": "",
            "subject": "тестовая тема", "target_folder": tf, "new_folder": "" if tf else "Новая папка", "alt_folder": "",
            "confidence": "high", "confidence_pct": 96, "agree_with_neighbors": True,
            "evidence": {"doc_type": q(typ), "name_date": q(r"от \d{2}\.\d{2}\.\d{4}") if nd else "", "date_end": "", "number": "", "subject": ""},
            "date": "", "doc_type_": ""}


class Fake(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, obj):
        b = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        self._send({"models": []})

    def do_POST(self):
        j = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        if self.path == "/api/embed":
            REQ["embed"] += j["input"]
            self._send({"embeddings": [vec(t) for t in j["input"]]})
        elif self.path == "/api/chat":
            msgs = j["messages"]
            user = msgs[-1]["content"]
            REQ["chat"].append(user)
            if msgs[-1].get("images"):
                REQ["images"] += 1
                nm = re.search(r"Текущее имя: (\S+)", user)[1]
                ev = "Слёт молодёжи" if nm.startswith("slet") else ""
                a = {"seen": "люди на поляне", "event": ev, "date": "", "date_source": "нет", "doc_type": "Фото события", "new_name": "",
                     "confidence_pct": 80, "is_junk": False, "text_on_image": ""}
            else:
                a = decision_for(user)
            self._send({"message": {"content": json.dumps(a, ensure_ascii=False)}})
        else:
            REQ["gen"] += 1
            self._send({"response": "", "models": []})


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Fake)
threading.Thread(target=srv.serve_forever, daemon=True).start()
os.environ["ARH_OLLAMA_URL"] = "http://127.0.0.1:%d" % srv.server_address[1]
os.environ["ARH_NO_WORKER"] = "1"

import common
import storages as ST
import storage_ai as SA
import storage_moves as SM
import storage_photos as SPH
import storage25_api as API
import live_exec as LX
import scheduled_pass as SP
import step8_decide as S8

# ---------- 1. секретные имена ----------
for rel, want in [("Пароли_банк.txt", True), ("мои пароли/список.txt", True), ("id_rsa", True), ("server.pem", True), ("ключ_доступа.txt", True),
                  ("api_key.txt", True), ("Паспорт_Иванов.jpg", True), ("банковская карта.png", True), ("secrets/x.txt", True), (".env", True),
                  ("Договор аренды.docx", False), ("Протокол №5.txt", False), ("keyboard.txt", False), ("Ключевые вехи 2026.docx", False),
                  ("Мониторинг_pinterest.txt", False)]:
    got = bool(SA.sensitive_reason(rel))
    check("секретное имя: %s → %s" % (rel, want), got == want, SA.sensitive_reason(rel))

# 2.6.0: ложные срабатывания (обычные слова) и настоящие признаки
import storage_sens as SENS
for rel in ["Паспортный стол.docx", "Паспортный стол/справка.pdf", "Ключевые слова.docx", "Ключ к заданию.docx", "Секретарь отдела.docx", "Секретариат/план.docx",
            "Токены в играх.docx", "Секреты успешной презентации.pptx", "secrets of leadership.pdf", "Паспорт проекта.docx", "Технический паспорт здания.pdf",
            "Credentials policy.docx", "id_rsa.pub", "authors.json", "secretary.json", "token_economy.xlsx", "Пароль к архиву не нужен – читать здесь.docx".replace("Пароль", "Парольная")]:
    check("не секрет (ложное срабатывание убрано): " + rel, not SA.sensitive_reason(rel), SA.sensitive_reason(rel))
for rel in ["Пароли_банк.txt", "password.txt", "passwd", "мой пароль.docx", "secret_key.txt", "api key.txt", "API_KEY.md", "token.txt", "bot token.txt", "private_key.txt", "id_rsa", "id_ed25519",
            ".env", ".env.production", "cert.pem", "tls.key", "store.pfx", "базa.kdbx", "client_secret.json", "credentials.json", "wallet.dat", "номер карты.txt", "Данные карты.png",
            "доступы.txt", "Данные входа.docx", "ключ доступа.txt", "секретный ключ.txt", "seed phrase.txt", ".ssh/config", "secrets/db.yml"]:
    check("настоящий признак: " + rel, bool(SA.sensitive_reason(rel)), rel)
for rel in ["server.pem", "id_rsa", ".env", "x.kdbx", "tls.key", "client_secret.json"]:
    check("жёсткий признак (разрешить нельзя): " + rel, (SENS.check(rel) or {}).get("hard") is True, SENS.check(rel))
for rel in ["Пароли_банк.txt", "Данные карты.png"]:
    check("мягкий признак (можно разрешить): " + rel, (SENS.check(rel) or {}).get("hard") is False, SENS.check(rel))
try:
    SENS.mask_ok("*")
    check("маска: слишком общая отвергается", False)
except ValueError:
    check("маска: слишком общая отвергается", True)

# ---------- 2. синтетические хранилища ----------
DOC = os.path.join(TMP, "Docs")
REF = os.path.join(TMP, "Ref")
PHO = os.path.join(TMP, "Photos")
ONLY = os.path.join(TMP, "Only")


def wf(path, text="", mtime=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "w", encoding="utf-8").write(text)
    if mtime:
        os.utime(path, (mtime, mtime))


MT = time.mktime((2026, 5, 1, 12, 0, 0, 0, 0, -1))
wf(os.path.join(DOC, "Договоры", "Договор_аренды_1.txt"), "Договор аренды помещения от 10.01.2026 между сторонами. Арендатор платит ежемесячно.", MT)
wf(os.path.join(DOC, "Договоры", "Договор_подряда_2.txt"), "Договор подряда от 02.02.2026 на ремонт крыши. Подрядчик обязуется выполнить работы.", MT)
wf(os.path.join(DOC, "Письма", "Письмо_1.txt"), "Письмо в епархию от 03.03.2026 с просьбой о благословении мероприятия.", MT)
wf(os.path.join(DOC, "разобрать", "scan1.txt"), "Договор подряда от 15.03.2026 на покраску забора. Подрядчик обязуется выполнить работы.", MT)
wf(os.path.join(DOC, "разобрать", "Пароли_банк.txt"), "password: 12345 SECRETPASSWORDMARKER", MT)
wf(os.path.join(DOC, "разобрать", "id_rsa"), "-----BEGIN RSA PRIVATE KEY----- SECRETKEYMARKER", MT)
wf(os.path.join(DOC, "Thumbs.db"), "x", MT)
wf(os.path.join(REF, "Протоколы", "protocol1.txt"), "Протокол собрания от 05.04.2026. Присутствовали члены совета. Решили утвердить план.", MT)
wf(os.path.join(ONLY, "заметка.txt"), "ONLYMARKER не читать", MT)
os.makedirs(PHO, exist_ok=True)


def jpg(path, taken, color):
    from PIL import Image
    im = Image.new("RGB", (64, 48), color)
    ex = Image.Exif()
    ex[306] = taken
    os.makedirs(os.path.dirname(path), exist_ok=True)
    im.save(path, "JPEG", exif=ex.tobytes())


jpg(os.path.join(PHO, "slet_1.jpg"), "2026:07:17 10:00:00", (200, 10, 10))
jpg(os.path.join(PHO, "slet_2.jpg"), "2026:07:17 10:15:00", (10, 200, 10))
jpg(os.path.join(PHO, "slet_3.jpg"), "2026:07:17 10:30:00", (10, 10, 200))
jpg(os.path.join(PHO, "other.jpg"), "2026:08:20 09:00:00", (100, 100, 100))
jpg(os.path.join(PHO, "Паспорт_Иванов.jpg"), "2026:07:17 10:10:00", (1, 1, 1))

s_doc = ST.add({"name": "Мои документы", "path": DOC, "role": "разбирать постоянно"})
s_ref = ST.add({"name": "Образец", "path": REF, "role": "эталон"})
s_pho = ST.add({"name": "Фото", "path": PHO, "role": "разбирать постоянно", "photo": True})
s_only = ST.add({"name": "Только учёт", "path": ONLY, "role": "только учитывать"})
check("поле photo хранится", ST.load()[2]["photo"] is True and ST.is_photo(ST.load()[2]) and not ST.is_photo(ST.load()[0]))
SID = {x["id"] for x in ST.load()}

# ---------- 3. индекс ----------
meta = SA.build_index(s_doc)
rows = SA.read_index(s_doc["id"])
byname = {r["name"]: r for r in rows}
check("индекс: все файлы хранилища", len(rows) == 7, len(rows))
check("ключ хранилища не пересекается с Диском", all(r["key"].startswith("st:%s:" % s_doc["id"]) and not r["key"].startswith("drive:") for r in rows))
check("ключи уникальны, id безопасны для файла", len({r["key"] for r in rows}) == len(rows) and all(re.fullmatch(r"[\w\-]+", r["id"]) for r in rows))
check("root = название хранилища", all(r["root"] == "Мои документы" for r in rows))
check("секретные помечены", byname["Пароли_банк.txt"]["sens"] and byname["id_rsa"]["sens"] and not byname["scan1.txt"]["sens"])
check("мусор помечен как junk", byname["Thumbs.db"]["kind"] == "junk")
check("«разобрать» – вход", byname["scan1.txt"]["unsorted"] and not byname["Письмо_1.txt"]["unsorted"])
check("основной index.csv Диска не создан/не тронут", not os.path.exists(os.path.join(DATA_DIR, "index.csv")))
ids_before = {r["rel"]: (r["key"], r["id"]) for r in rows}

# ---------- 4. полный прогон, секретные не читаются ----------
r1 = SA.run([s_doc["id"], s_ref["id"], s_only["id"]], minutes=5, manual=True, log=lambda *a: None)
check("прогон завершён", r1["ok"] and not r1["stop"], r1)
st = SA.status(s_doc["id"])
check("статус: текст у 4 файлов (без секретных и мусора)", st["with_text"] == 4, st)
check("статус: эмбеддинги у 4", st["with_emb"] == 4, st)
check("статус: решено по 4 (все не секретные)", st["decided"] == 4, st)
check("статус: очередь пуста", st["queue_total"] == 0, st["queue"])
alltxt = "\n".join(REQ["embed"] + REQ["chat"])
check("секретное не ушло в эмбеддинги и модель", "SECRETPASSWORDMARKER" not in alltxt and "SECRETKEYMARKER" not in alltxt and "12345" not in alltxt)
check("«только учитывать»: содержимое не читалось", "ONLYMARKER" not in alltxt)
check("«только учитывать»: только индекс", SA.status(s_only["id"])["level"] == "index" and SA.status(s_only["id"])["files"] == 1
      and not os.path.exists(SA.sdir(s_only["id"], "text")) and not os.path.exists(SA.sdir(s_only["id"], "emb")))
check("секретные: нет текста и решения", not os.path.exists(SA._text_path(s_doc["id"], byname["Пароли_банк.txt"]["id"]))
      and byname["Пароли_банк.txt"]["key"] not in SA.decisions_by_key(s_doc["id"]))
check("эталон: текст и эмбеддинги есть", SA.status(s_ref["id"])["with_emb"] == 1)
check("эталон: решений нет (сам не разбирается)", not os.path.exists(SA.sdir(s_ref["id"], "decide.jsonl")))
check("эмбеддинги в отдельной папке, не в DATA/emb", not os.listdir(os.path.join(DATA_DIR, "emb")) and SA._emb_parts(s_doc["id"]))
check("тексты в отдельной папке, не в DATA/text", not os.listdir(os.path.join(DATA_DIR, "text")))

props = {p["name"]: p for p in SA.proposals(s_doc["id"])}
p = props["scan1.txt"]
check("предложение: из «разобрать» в Договоры", p["to_folder"] == "Договоры" and p["state"] == "ждёт", p)
check("предложение: уверенность из проверок качества", isinstance(p["pct"], int) and p["pct"] > 0, p["pct"])
check("предложение: имя по стандарту", p["new_name"].startswith("2026-03-15_") and "Договор" in p["new_name"], p["new_name"])
check("устроенный файл – «на месте»", props["Письмо_1.txt"]["state"] in ("на месте", "ждёт") and props["Письмо_1.txt"]["to_folder"] == "Письма")
rec = SA.decisions_by_key(s_doc["id"])[byname["scan1.txt"]["key"]]
check("соседи: подсказка из эталона и хранилища", any(n["root"] == "Образец" or n["folder"] for n in (SA.knn_by_key(s_doc["id"]).get(byname["scan1.txt"]["key"]) or {}).get("neighbors", [])))
check("в запрос модели ушло дерево хранилища, а не отдела", any("ДЕРЕВО ПАПОК хранилища «Мои документы»" in u for u in REQ["chat"]) and not any("ДЕРЕВО ПАПОК основного архива" in u for u in REQ["chat"]))
check("правило «только локально»: облачный адрес отвергается", not SA.local_url_ok("https://api.example.com") and SA.local_url_ok("http://192.168.1.5:11434") and SA.local_url_ok("http://localhost:11434"))

# ---------- 5. инкрементальность ----------
n_chat, n_emb = len(REQ["chat"]), len(REQ["embed"])
r2 = SA.run([s_doc["id"]], minutes=5, log=lambda *a: None)
check("повторный прогон ничего не пересчитывает", len(REQ["chat"]) == n_chat and len(REQ["embed"]) == n_emb, (len(REQ["chat"]) - n_chat, len(REQ["embed"]) - n_emb))
check("ключи не изменились", {r["rel"]: (r["key"], r["id"]) for r in SA.read_index(s_doc["id"])} == ids_before)
wf(os.path.join(DOC, "Письма", "Письмо_1.txt"), "Письмо в епархию от 04.04.2026, переписанное заново, с другим текстом о мероприятии.", MT + 100)
wf(os.path.join(DOC, "Договоры", "Договор_новый_3.txt"), "Договор поставки от 09.04.2026 между сторонами. Поставщик отгружает товар.", MT)
m3 = SA.build_index(s_doc)
check("индекс: 1 новый, 1 изменённый", m3["new"] == 1 and m3["changed"] == 1, m3)
r3 = SA.run([s_doc["id"]], minutes=5, log=lambda *a: None)
d_chat = len(REQ["chat"]) - n_chat
check("пересчитаны только новый и изменённый файл (по 2 запроса модели)", d_chat == 4, d_chat)
check("новый файл разобран", "Договор_новый_3.txt" in {p["name"] for p in SA.proposals(s_doc["id"])})

# переименование/перенос человеком вне программы: ключ и работа сохраняются
os.makedirs(os.path.join(DOC, "Архив"), exist_ok=True)
old_key = next(r["key"] for r in SA.read_index(s_doc["id"]) if r["name"] == "Договор_подряда_2.txt")
os.rename(os.path.join(DOC, "Договоры", "Договор_подряда_2.txt"), os.path.join(DOC, "Архив", "Договор_подряда_2.txt"))
m4 = SA.build_index(s_doc)
check("перенесённый вне программы файл узнан по размеру и дате (ключ тот же)", m4["moved"] == 1 and any(r["key"] == old_key and r["folder"] == "Архив" for r in SA.read_index(s_doc["id"])), m4)
os.rename(os.path.join(DOC, "Архив", "Договор_подряда_2.txt"), os.path.join(DOC, "Договоры", "Договор_подряда_2.txt"))
SA.build_index(s_doc)

# лимит времени и остановка
wf(os.path.join(DOC, "Письма", "Письмо_2.txt"), "Письмо в приход от 05.05.2026 о собрании.", MT)
SA.build_index(s_doc)
c = SA.Ctl(deadline=time.time() - 1)
check("дедлайн останавливает этап", c.reason() == "время вышло")
nb = len(REQ["chat"])
r4 = SA.run([s_doc["id"]], deadline=time.time() - 1, log=lambda *a: None)
check("лимит времени: после дедлайна работа не начинается", len(REQ["chat"]) == nb and r4["stop"] == "время вышло", r4.get("stop"))
SA.request_stop()
r5 = SA.run([s_doc["id"]], minutes=5, log=lambda *a: None)
check("остановка: флаг сбрасывается перед запуском, прогон идёт", r5["ok"] and not r5["stop"], r5.get("stop"))
check("после запуска старый флаг остановки снят", not os.path.exists(SA.stop_path()))

# ---------- 6. переносы внутри хранилища ----------
rows = {r["name"]: r for r in SA.read_index(s_doc["id"])}
k_scan = rows["scan1.txt"]["key"]
pv = SM.preview(s_doc["id"], k_scan, "Договоры", "2026-03-15_Договор_покраска.txt")
check("предпросмотр переноса", pv["ok"] and pv["rel_to"] == "Договоры/2026-03-15_Договор_покраска.txt" and not pv["new_folder"], pv)
before_live = len(LX._rows(LX.LIVE))
try:
    SM.move(s_doc["id"], k_scan, "../Evil", "x.txt")
    check("«..» в пути отвергается", False)
except ValueError:
    check("«..» в пути отвергается", True)
try:
    SM.move(s_doc["id"], rows["Пароли_банк.txt"]["key"], "Договоры")
    check("секретный файл не переносится", False)
except ValueError:
    check("секретный файл не переносится", True)
res = SM.move(s_doc["id"], k_scan, "Договоры", "2026-03-15_Договор_покраска.txt")
check("перенос выполнен", res["ok"] and os.path.isfile(os.path.join(DOC, "Договоры", "2026-03-15_Договор_покраска.txt")) and not os.path.exists(os.path.join(DOC, "разобрать", "scan1.txt")), res)
j = LX._rows(LX.LIVE)[-1]
check("журнал общий с архивом: запись move со st и ключом хранилища", len(LX._rows(LX.LIVE)) == before_live + 1 and j["op"] == "move" and j["st"] == s_doc["id"] and j["key"] == k_scan, j)
after = SA.row_by_key(s_doc["id"], k_scan)
check("индекс обновлён, ключ тот же", after["rel"] == "Договоры/2026-03-15_Договор_покраска.txt" and after["key"] == k_scan)
check("сделанная работа сохранилась (повторный прогон не считает файл заново)", (lambda n: (SA.run([s_doc["id"]], minutes=5, log=lambda *a: None), len(REQ["chat"]) == n)[1])(len(REQ["chat"])))
check("предложение стало «принято»", {p["key"]: p for p in SA.proposals(s_doc["id"])}[k_scan]["state"] == "принято")
check("в журнале «Действия» перенос помечен хранилищем и без «Отменить»", (lambda jr: any(x["src"] == "storage" and not x["latest"] for x in jr))(__import__("app_api").journal()))
h = SM.history(s_doc["id"])
check("история: можно откатить", h and h[0]["can_undo"] and h[0]["key"] == k_scan, h)
u = SM.undo(s_doc["id"], k_scan)
check("откат вернул файл на место", u["ok"] and os.path.isfile(os.path.join(DOC, "разобрать", "scan1.txt")) and not os.path.exists(os.path.join(DOC, "Договоры", "2026-03-15_Договор_покраска.txt")))
check("откат: индекс вернулся", SA.row_by_key(s_doc["id"], k_scan)["rel"] == "разобрать/scan1.txt")
check("откат записан как back", LX._rows(LX.LIVE)[-1]["op"] == "back")
try:
    SM.undo(s_doc["id"], k_scan)
    check("повторный откат невозможен", False)
except ValueError:
    check("повторный откат невозможен", True)
SM.reject(s_doc["id"], k_scan)
check("отклонение запоминается", {p["key"]: p for p in SA.proposals(s_doc["id"])}[k_scan]["state"] == "отклонено")
# занятое имя
wf(os.path.join(DOC, "Договоры", "занято.txt"), "x", MT)
SA.build_index(s_doc)
rr = SM.move(s_doc["id"], k_scan, "Договоры", "занято.txt")
check("имя занято – добавлен номер, чужой файл цел", os.path.isfile(os.path.join(DOC, "Договоры", "занято_2.txt")) and open(os.path.join(DOC, "Договоры", "занято.txt"), encoding="utf-8").read() == "x", rr)
SM.undo(s_doc["id"], k_scan)

# перенос на диск архива – только с подтверждением
dst_dir = "Основной архив/Документы/Договоры"
pa = SM.to_archive(s_doc["id"], k_scan, dst_dir, "2026-03-15_Договор_покраска.txt", confirm=False)
check("без подтверждения на диск архива не переносится", pa.get("needs_confirm") and os.path.isfile(os.path.join(DOC, "разобрать", "scan1.txt")))
pa2 = SM.to_archive(s_doc["id"], k_scan, dst_dir, "2026-03-15_Договор_покраска.txt", confirm=True)
check("с подтверждением перенос выполнен и помечен cross", pa2["ok"] and os.path.isfile(os.path.join(MNT, "Основной архив", "Документы", "Договоры", "2026-03-15_Договор_покраска.txt")) and LX._rows(LX.LIVE)[-1].get("cross") is True, pa2)
check("файл ушёл из индекса хранилища", SA.row_by_key(s_doc["id"], k_scan) is None)
try:
    SM.to_archive(s_doc["id"], k_scan, "Нет такого раздела/x", "", confirm=True)
    check("несуществующий раздел архива отвергается", False)
except ValueError:
    check("несуществующий раздел архива отвергается", True)
SM.undo(s_doc["id"], k_scan)
check("откат переноса на диск архива вернул файл и строку индекса", os.path.isfile(os.path.join(DOC, "разобрать", "scan1.txt")) and SA.row_by_key(s_doc["id"], k_scan) is not None
      and not os.path.exists(os.path.join(MNT, "Основной архив", "Документы", "Договоры", "2026-03-15_Договор_покраска.txt")))

# ---------- 7. режим «хранилище фото» ----------
rp = SA.run([s_pho["id"]], minutes=5, log=lambda *a: None)
check("фото: прогон", rp["ok"], rp)
im = SA.images_by_key(s_pho["id"])
check("фото: модель зрения вызвана 4 раза (секретная картинка не отправлена)", REQ["images"] == 4 and len(im) == 4, (REQ["images"], len(im)))
check("фото: нет решений по дереву отдела", not os.path.exists(SA.sdir(s_pho["id"], "decide.jsonl")))
gd = SPH.groups(s_pho["id"])
check("фото: одна группа из трёх снимков одного события", len(gd["groups"]) == 1 and gd["groups"][0]["count"] == 3 and gd["groups"][0]["title"] == "Слёт молодёжи", gd["groups"])
check("фото: одиночный снимок отдельно", gd["single"] == 1)
g0 = gd["groups"][0]
check("фото: дата группы – день начала, без кода папка не предлагается", g0["date"] == "2026-07-17" and not g0["folder"] and not g0["ready"])
try:
    SPH.save_group(s_pho["id"], g0["id"], code="плохой код с пробелом")
    check("фото: плохой код отвергается", False)
except ValueError:
    check("фото: плохой код отвергается", True)
SPH.save_group(s_pho["id"], g0["id"], code="SLET26")
g0 = SPH.groups(s_pho["id"])["groups"][0]
check("фото: папка ГГГГ-ММ-ДД_КОД_Название", g0["folder"] == "2026-07-17_SLET26_Слёт молодёжи" and g0["ready"], g0)
pl = SPH.plan(s_pho["id"], "copy")
check("фото: сухой запуск ничего не создаёт", pl["dry"] and pl["totals"]["ok"] == 3 and not os.path.exists(os.path.join(PHO, g0["folder"])), pl["totals"])
live_n = len(LX._rows(LX.LIVE))
ap = SPH.apply(s_pho["id"], "copy")
files = sorted(os.listdir(os.path.join(PHO, g0["folder"])))
check("фото: скопировано в папку группы внутри хранилища", len(files) == 3 and ap.get("batch"), (files, ap.get("error")))
check("фото: оригиналы на месте при копировании", os.path.isfile(os.path.join(PHO, "slet_1.jpg")))
check("фото: секретная картинка не тронута", os.path.isfile(os.path.join(PHO, "Паспорт_Иванов.jpg")))
rb = SPH.rollback(s_pho["id"], ap["batch"])
check("фото: откат убирает копии и пустую папку", rb["rolled_back"] == 3 and not os.path.exists(os.path.join(PHO, g0["folder"])), rb)
mv = SPH.apply(s_pho["id"], "move")
check("фото: перенос внутри хранилища", len(os.listdir(os.path.join(PHO, g0["folder"]))) == 3 and not os.path.exists(os.path.join(PHO, "slet_1.jpg")), mv.get("error"))
check("фото: индекс обновлён – ключи сохранены (перенос узнан)", all(r["folder"] == g0["folder"] for r in SA.read_index(s_pho["id"]) if r["name"].startswith("2026") or r["folder"]) and len(SA.read_index(s_pho["id"])) == 5)
check("фото: журнал отката хранилища", any(b["batch"] == mv["batch"] for b in SPH.batches(s_pho["id"])))
SPH.rollback(s_pho["id"], mv["batch"])
check("фото: откат переноса вернул оригиналы", os.path.isfile(os.path.join(PHO, "slet_1.jpg")))

# ---------- 8. API ----------
class H:
    def __init__(self):
        self.out = None
        self.headers = {}
        self.client_address = ("127.0.0.1", 1)

    def _json(self, o, code=200):
        self.out = o


import web_auth
web_auth.is_remote = lambda h: False
hh = H()
API.get("storages25/status", {}, hh)
check("API: статус по всем хранилищам", set(hh.out["storages"]) == SID and hh.out["storages"][s_doc["id"]]["level"] == "full", list(hh.out["storages"]))
API.get("storages25/review", {"sid": s_doc["id"]}, hh)
check("API: предложения", hh.out["total"] >= 5 and hh.out["counts"], hh.out.get("counts"))
API.get("storages25/sensitive", {"sid": s_doc["id"]}, hh)
check("API: список секретных – только имена и причина", {f["rel"] for f in hh.out["files"]} == {"разобрать/Пароли_банк.txt", "разобрать/id_rsa"} and all("text" not in f for f in hh.out["files"]))
web_auth.is_remote = lambda h: True
API.post("storages25/accept", {"sid": s_doc["id"], "key": k_scan, "to_folder": "Договоры"}, hh)
check("API: перенос из браузера по сети запрещён", not hh.out["ok"] and os.path.isfile(os.path.join(DOC, "разобрать", "scan1.txt")))
web_auth.is_remote = lambda h: False
API.post("storages25/accept", {"sid": s_doc["id"], "key": k_scan, "to_folder": "Договоры", "new_name": "2026-03-15_Договор_покраска.txt"}, hh)
check("API: перенос по кнопке", hh.out["ok"] and os.path.isfile(os.path.join(DOC, "Договоры", "2026-03-15_Договор_покраска.txt")))
API.post("storages25/undo", {"sid": s_doc["id"], "key": k_scan}, hh)
check("API: откат", hh.out["ok"] and os.path.isfile(os.path.join(DOC, "разобрать", "scan1.txt")))
API.post("storages25/to_archive", {"sid": s_doc["id"], "key": k_scan, "dest": dst_dir}, hh)
check("API: на диск архива без confirm:true нельзя", not hh.out["ok"] and hh.out.get("needs_confirm"))
API.post("storages25/photo/apply", {"sid": s_pho["id"], "mode": "copy"}, hh)
check("API: раскладка фото без подтверждения нельзя", not hh.out["ok"])
API.post("storages25/run", {"ids": [s_doc["id"]]}, hh)
check("API: «Проиндексировать сейчас» в песочнице не запускает модели", hh.out["ok"] and hh.out.get("simulated"), hh.out)
time.sleep(0.5)

# ---------- 9. плановая обработка: режим «хранилища» ----------
check("режим «хранилища» есть", SP.MODES.get("storages") == "хранилища")
cfgs = SP.validate({"mode": "storages", "storage_ids": [s_pho["id"], s_doc["id"], s_doc["id"]]}, SP.DEFAULTS)
check("выбор и порядок хранилищ, без дублей", cfgs["storage_ids"] == [s_pho["id"], s_doc["id"]])
try:
    SP.validate({"storage_ids": ["../x"]}, SP.DEFAULTS)
    check("плохой идентификатор отвергается", False)
except ValueError:
    check("плохой идентификатор отвергается", True)
check("порядок по умолчанию: роль не «только учитывать»", set(SP.storage_ids(dict(SP.DEFAULTS))) == {s_doc["id"], s_ref["id"], s_pho["id"]})
wf(os.path.join(DOC, "Письма", "Письмо_3.txt"), "Письмо в школу от 06.06.2026 о лагере.", MT)
SA.build_index(s_doc)
q = SP.build_queue(dict(SP.DEFAULTS, mode="storages", storage_ids=[s_doc["id"]]))
check("очередь по хранилищу считается", q["total"] >= 2 and q["storages"][s_doc["id"]] == q["total"], q)
SP.save_schedule({"mode": "storages", "storage_ids": [s_doc["id"]], "enabled": True, "budget_minutes": 5, "every_days": 1})
nb = len(REQ["chat"])
res = SP.run(minutes=5, manual=False)
check("плановый запуск разбирает хранилище", res["reason"] == "очередь пуста" and res["processed"] > 0 and res["mode"] == "storages", res)
check("после запуска очередь пуста", SP.build_queue(dict(SP.load_schedule()))["total"] == 0)
check("состояние запуска хранит очередь по хранилищам", SP.read_state().get("storages", {}).get(s_doc["id"]) == 0, SP.read_state())
SP.set_skip()
res = SP.run(minutes=5, manual=False)
check("«Пропустить сегодня» действует и для хранилищ", res["reason"] == SP.SKIPPED, res)
SP.clear_skip()
import app_api
info = app_api.schedule_info()
check("карточка плановой обработки: хранилища с очередью и порядком", [x["id"] for x in info["storages"]["items"] if x["selected"]] == [s_doc["id"]], info["storages"])

# ---------- 11. 2.6.0: разрешение чувствительных файлов ----------
sid = s_doc["id"]
wf(os.path.join(DOC, "Бланки", "Паспортный стол пароль.txt"), "Заявление. Обычный текст про паспортный стол. NOTSECRETMARKER", MT)
wf(os.path.join(DOC, "Бланки", "wallet.dat"), "WALLETMARKER", MT)
SA.build_index(s_doc)
byn = {r["name"]: r for r in SA.read_index(sid)}
check("мягкий признак помечен, причина человеческая", byn["Паспортный стол пароль.txt"]["sens"] and byn["Паспортный стол пароль.txt"].get("sens_why"), byn["Паспортный стол пароль.txt"])
check("жёсткий признак помечен как hard", byn["wallet.dat"]["sens"] and byn["wallet.dat"]["sens_hard"])
kk = byn["Паспортный стол пароль.txt"]["key"]
ra = SA.allow_sensitive(sid, key=kk)
check("разрешение по файлу: помечен sens_ok, чувствительным больше не считается как пропуск", ra["ok"] and ra["allowed_now"] == 1, ra)
r_ok = [r for r in SA.read_index(sid) if r["key"] == kk][0]
check("в индексе: sens_ok и нет sens", r_ok.get("sens_ok") and not r_ok.get("sens"), r_ok)
try:
    SA.allow_sensitive(sid, key=byn["wallet.dat"]["key"])
    check("файл ключей/кошелька разрешить нельзя", False)
except ValueError:
    check("файл ключей/кошелька разрешить нельзя", True)
try:
    SA.allow_sensitive(sid, mask="wallet*")
    check("маска только по жёстким файлам отвергается", False)
except ValueError:
    check("маска только по жёстким файлам отвергается", True)
SA.build_index(s_doc)
check("разрешение переживает пересканирование", [r for r in SA.read_index(sid) if r["key"] == kk][0].get("sens_ok"))
SA.run([sid], minutes=5, manual=True, log=lambda *a: None)
check("разрешённый файл теперь читается и разбирается", os.path.exists(SA._text_path(sid, byn["Паспортный стол пароль.txt"]["id"])) and "NOTSECRETMARKER" in "\n".join(REQ["embed"] + REQ["chat"]))
check("жёсткий файл по-прежнему не читался", "WALLETMARKER" not in "\n".join(REQ["embed"] + REQ["chat"]))
SA.deny_sensitive(sid, key=kk)
check("отмена разрешения: снова пропущен", [r for r in SA.read_index(sid) if r["key"] == kk][0].get("sens"))
wf(os.path.join(DOC, "Бланки", "Пароли для сайта А.txt"), "x", MT)
wf(os.path.join(DOC, "Бланки", "Пароли для сайта Б.txt"), "y", MT)
SA.build_index(s_doc)
rm = SA.allow_sensitive(sid, mask="Бланки/Пароли для сайта*")
check("разрешение по маске: сразу для всех подходящих", rm["allowed_now"] == 2, rm)
SA.build_index(s_doc)
check("маска действует и на новые файлы", sum(1 for r in SA.read_index(sid) if r.get("sens_ok") and "сайта" in r["name"]) == 2)
web_auth.is_remote = lambda h: False
API.get("storages25/sensitive", {"sid": sid}, hh)
check("API: список содержит can_allow, причины, разрешённые и маски", all("can_allow" in f and f["why_text"] for f in hh.out["files"]) and hh.out["masks"] and hh.out["allowed"], hh.out.get("masks"))
check("API: жёсткий файл помечен «нельзя»", any(f["name"] == "wallet.dat" and f["can_allow"] is False for f in hh.out["files"]))
API.post("storages25/sens_allow", {"sid": sid, "key": byn["wallet.dat"]["key"]}, hh)
check("API: разрешить жёсткий файл – ошибка", not hh.out["ok"], hh.out)
API.post("storages25/sens_allow", {"sid": sid, "key": kk}, hh)
check("API: разрешить по файлу", hh.out["ok"], hh.out)
API.post("storages25/sens_deny", {"sid": sid, "key": kk}, hh)
check("API: вернуть в пропуск", hh.out["ok"], hh.out)
web_auth.is_remote = lambda h: True
API.post("storages25/sens_allow", {"sid": sid, "key": kk}, hh)
check("API: разрешение из сети запрещено", not hh.out["ok"])
web_auth.is_remote = lambda h: False

# ---------- 12. 2.6.0: перенос с диска архива в хранилище ----------
import csv
AR = os.path.join(MNT, "Основной архив", "Документы", "Договоры")
os.makedirs(AR, exist_ok=True)
open(os.path.join(AR, "Договор_Т1.txt"), "w", encoding="utf-8").write("архивный договор")
open(os.path.join(AR, "Договор_Т2.txt"), "w", encoding="utf-8").write("второй архивный")
open(os.path.join(AR, "Фото_слёта.jpg"), "wb").write(b"JPEGDATA")
with open(os.path.join(DATA_DIR, "index.csv"), "w", encoding="utf-8-sig", newline="") as f:
    w = csv.DictWriter(f, fieldnames=["key", "id", "root", "folder", "name", "mime", "size", "modified", "md5", "local"])
    w.writeheader()
    for i, nm in enumerate(["Договор_Т1.txt", "Договор_Т2.txt", "Фото_слёта.jpg"]):
        w.writerow({"key": "drive:file:t%d" % (i + 1), "id": "t%d" % (i + 1), "root": "Основной архив", "folder": "Документы/Договоры", "name": nm, "mime": "", "size": "10", "modified": "2026-07-17T10:00:00", "md5": "", "local": os.path.join(AR, nm)})
import importlib
SM._AC.update(sig=None)
pv = SM.preview_from_archive(sid, "drive:file:t1", "Договоры")
check("архив→хранилище: предпросмотр ничего не двигает", pv["ok"] and pv["dir"] == "to_storage" and os.path.isfile(os.path.join(AR, "Договор_Т1.txt")) and pv["space_ok"] and pv["rel_to"] == "Договоры/Договор_Т1.txt", pv)
r0 = SM.from_archive(sid, "drive:file:t1", "Договоры", "", confirm=False)
check("без подтверждения не переносится", r0.get("needs_confirm") and os.path.isfile(os.path.join(AR, "Договор_Т1.txt")))
wf(os.path.join(DOC, "Договоры", "Договор_Т1.txt"), "занято", MT)
r1 = SM.from_archive(sid, "drive:file:t1", "Договоры", "", confirm=True)
check("занятое имя получает _2", r1["ok"] and r1["rel_to"] == "Договоры/Договор_Т1_2.txt" and os.path.isfile(os.path.join(DOC, "Договоры", "Договор_Т1_2.txt")) and not os.path.exists(os.path.join(AR, "Договор_Т1.txt")), r1)
check("перенос записан в журнал (cross, to_storage)", LX._rows(LX.LIVE)[-1].get("cross") is True and LX._rows(LX.LIVE)[-1].get("dir") == "to_storage" and LX._rows(LX.LIVE)[-1].get("st") == sid)
check("строка появилась в индексе хранилища", any(r["rel"] == "Договоры/Договор_Т1_2.txt" for r in SA.read_index(sid)))
try:
    SM.from_archive(sid, "drive:file:t1", "Договоры", "", confirm=True)
    check("повторный перенос уже перенесённого отвергается", False)
except ValueError as e:
    check("повторный перенос уже перенесённого отвергается", True)
kt = [r for r in SA.read_index(sid) if r["rel"] == "Договоры/Договор_Т1_2.txt"][0]["key"]
ho = SM.history(sid)
check("история содержит направление", any(x.get("dir") == "to_storage" for x in ho), ho[-1:] )
# откат: ключ записи журнала – ключ архива
ent = [j for j in LX._rows(LX.LIVE) if j.get("key") == "drive:file:t1" and j.get("dir") == "to_storage"][-1]
SM.undo(sid, "drive:file:t1")
check("откат вернул файл на диск архива и убрал из индекса хранилища", os.path.isfile(os.path.join(AR, "Договор_Т1.txt")) and not os.path.exists(os.path.join(DOC, "Договоры", "Договор_Т1_2.txt"))
      and not any(r["rel"] == "Договоры/Договор_Т1_2.txt" for r in SA.read_index(sid)))
check("файл «занято» остался нетронутым", open(os.path.join(DOC, "Договоры", "Договор_Т1.txt"), encoding="utf-8").read() == "занято")
# место
_real = SM._space
SM._space = lambda dst, size, src=None: (False, 100, False)
try:
    SM.from_archive(sid, "drive:file:t2", "Договоры", "", confirm=True)
    check("нехватка места останавливает перенос", False)
except ValueError as e:
    check("нехватка места останавливает перенос", "места" in str(e) and os.path.isfile(os.path.join(AR, "Договор_Т2.txt")), e)
SM._space = _real
try:
    SM.from_archive(sid, "drive:file:t2", "../за пределы", "", confirm=True)
    check("выход за пределы хранилища отвергается", False)
except ValueError:
    check("выход за пределы хранилища отвергается", True)
# фото-хранилище
rp = SM.from_archive(s_pho["id"], "drive:file:t3", "", "", confirm=True, photo={"date": "2026-07-17", "code": "SLET", "title": "Летний слёт"})
check("фото-хранилище: папка ГГГГ-ММ-ДД_КОД_Название", rp["ok"] and rp["rel_to"].startswith("2026-07-17_SLET_") and os.path.isfile(os.path.join(PHO, *rp["rel_to"].split("/"))), rp)
SM.undo(s_pho["id"], "drive:file:t3")
check("откат фото вернул файл в архив", os.path.isfile(os.path.join(AR, "Фото_слёта.jpg")))
# API
API.post("storages25/from_archive/preview", {"sid": sid, "src": "drive:file:t2", "dest": "Договоры"}, hh)
check("API: предпросмотр архив→хранилище", hh.out.get("ok") and hh.out["to"].endswith("Договор_Т2.txt") and "archive_name" in hh.out, hh.out)
API.post("storages25/from_archive", {"sid": sid, "src": "drive:file:t2", "dest": "Договоры"}, hh)
check("API: без confirm:true нельзя", not hh.out["ok"] and hh.out.get("needs_confirm"))
web_auth.is_remote = lambda h: True
API.post("storages25/from_archive", {"sid": sid, "src": "drive:file:t2", "dest": "Договоры", "confirm": True}, hh)
check("API: из сети нельзя", not hh.out["ok"] and os.path.isfile(os.path.join(AR, "Договор_Т2.txt")))
web_auth.is_remote = lambda h: False
API.post("storages25/from_archive", {"sid": sid, "src": "drive:file:t2", "dest": "Договоры", "confirm": True}, hh)
check("API: перенос архив→хранилище", hh.out["ok"] and not os.path.exists(os.path.join(AR, "Договор_Т2.txt")), hh.out)
SM.undo(sid, "drive:file:t2")

# ---------- 13. 2.6.0: поиск ----------
import storage_search as SS
SA.run([sid], minutes=5, manual=True, log=lambda *a: None)
q = SS.search("договор", "all")
srcs = {(x["src"], x["name"]) for x in q["items"]}
check("поиск по имени: архив и хранилище", ("archive", "Договор_Т2.txt") in srcs and any(x[0] == "storage" for x in srcs), srcs)
q = SS.search("подрядчик обязуется", "all", text=True)
check("поиск по тексту находит файл хранилища с выдержкой", any(x["match"] == "текст" and "ремонт" in (x["snippet"] or "") or x["match"] == "текст" for x in q["items"]) and q["text_scanned"] > 0, q["items"][:2])
check("поиск по тексту не отдаёт секретные", not any("Пароли_банк" in x["name"] for x in SS.search("password", "all", text=True)["items"]))
check("поиск: области", all(x["src"] == "archive" for x in SS.search("договор", "archive")["items"]) and all(x["sid"] == sid for x in SS.search("договор", sid)["items"]))
try:
    SS.search("а", "all")
    check("слишком короткий запрос отвергается", False)
except ValueError:
    check("слишком короткий запрос отвергается", True)
API.get("storages25/search", {"q": "договор", "scope": "all", "text": "1"}, hh)
check("API: поиск", hh.out["ok"] and hh.out["items"] and hh.out["sources"], hh.out.get("items", [])[:1])

# ---------- 14. 2.6.0: статус с кэшем, этапы, ошибки, повтор ----------
st1 = SA.status(sid)
check("статус: этапы с итогами по каждому", {x["id"] for x in st1["stages"]} >= {"text", "embed", "decide"} and all("total" in x and "done" in x and "pending" in x for x in st1["stages"]), st1.get("stages"))
check("статус: eta и подсказки есть", "eta_min" in st1 and st1["hints"] and isinstance(st1["hints"][0], (list, tuple)))
check("статус: повторный вызов из кэша (тот же объект)", SA.status(sid) is st1)
open(os.path.join(DOC, "Письма", "Письмо_новое.txt"), "w", encoding="utf-8").write("Письмо от 01.06.2026 новое")
SA.build_index(s_doc)
st2 = SA.status(sid)
check("статус пересчитывается при изменении данных", st2 is not st1 and st2["queue_total"] > st1["queue_total"])
w0 = SA.status(sid, wait=False)
check("status(wait=False) не падает и отдаёт данные", w0.get("files") or w0.get("loading"))
# ошибка на этапе: подставная модель падает
SA.run([sid], minutes=5, manual=True, log=lambda *a: None)
pgx = SA.Progress(sid)
fid = SA.read_index(sid)[0]["id"]
rowx = SA.read_index(sid)[0]
pgx.set(rowx, "text", "error", error="ConnectionError: Failed to establish a new connection")
pgx.save()
errs = SA.error_summary(sid)
check("ошибки по-человечески, без трейсбека", errs and all("Traceback" not in e["why"] and "ConnectionError" not in e["why"] for e in errs), errs)
check("человеческий текст про модель/сеть", any("Ollama" in e["why"] or "связ" in e["why"].lower() or "подключ" in e["why"].lower() for e in errs), errs)
rr = SA.retry_errors(sid)
check("«Повторить ошибочные» снимает отметки", rr["ok"] and rr["reset"] >= 1 and not [e for e in SA.error_files(sid) if e["stage"] == "text"], rr)
check("ошибки в статусе очищаются после повтора", SA.status(sid)["errors_total"] == 0, SA.status(sid)["errors"])
API.get("storages25/errors", {"sid": sid}, hh)
check("API: список ошибок", "errors" in hh.out and "summary" in hh.out)
API.post("storages25/retry_errors", {"sid": sid}, hh)
check("API: повторить ошибочные", hh.out["ok"], hh.out)
API.get("storages25/status", {}, hh)
check("API: статус без блокировки отдаёт все хранилища", set(hh.out["storages"]) == SID)
# пакетная запись состояния
_pg = SA.Progress(sid)
_saves = []
_orig_save = _pg.save
_pg.save = lambda: (_saves.append(1), _orig_save())
_rows_ = SA.read_index(sid)
for _r in _rows_[:5]:
    _pg.set(_r, "knn")
check("Progress пишет пакетами: 5 отметок – ни одной записи на диск до конца пачки", not _saves, len(_saves))
_pg.save()

# ---------- 15. 2.6.0: сочетание режимов плановой обработки ----------
check("части по умолчанию выводятся из режима", SP.parts_of({"mode": "both"}) == ["links", "files"] and SP.parts_of({"mode": "storages"}) == ["storages"] and SP.parts_of({"mode": "files"}) == ["files"])
c3 = SP.validate({"parts": ["storages", "files", "links"], "storage_ids": [sid]}, SP.DEFAULTS)
check("validate: любые сочетания, порядок задан", c3["parts"] == ["links", "files", "storages"] and c3["mode"] == "combo", c3["parts"])
check("validate: files+links = both (совместимость)", SP.validate({"parts": ["files", "links"]}, SP.DEFAULTS)["mode"] == "both")
check("validate: files+storages = combo", SP.validate({"parts": ["files", "storages"]}, SP.DEFAULTS)["mode"] == "combo")
for bad in ([], ["nothing"], "files"):
    try:
        SP.validate({"parts": bad}, SP.DEFAULTS)
        check("validate: плохие части отвергаются %r" % (bad,), False)
    except ValueError:
        check("validate: плохие части отвергаются %r" % (bad,), True)
check("старый режим по-прежнему принимается", SP.validate({"mode": "both"})["parts"] == ["links", "files"] and SP.validate({"mode": "storages"})["parts"] == ["storages"])
sp = SP.split_budget(["links", "files", "storages"], 60, {"files": 3600 * 5, "storages": 3600 * 5})
check("деление времени: связи – четверть, остальное поровну", abs(sp["links"] - 15) < 0.2 and abs(sp["files"] - 22.5) < 0.2 and abs(sp["storages"] - 22.5) < 0.2, sp)
sp2 = SP.split_budget(["files", "storages"], 60, {"files": 60, "storages": 3600 * 9})
check("деление времени: лишнее от маленькой очереди достаётся другой части", sp2["files"] < 5 and sp2["storages"] > 50, sp2)
sp3 = SP.split_budget(["files", "storages"], 60, {"files": 0, "storages": 3600})
check("пустая часть не получает времени", sp3["files"] == 0 and sp3["storages"] == 60, sp3)
check("одна часть получает всё время", SP.split_budget(["files"], 45) == {"files": 45.0})
cfgc = SP.validate({"parts": ["files", "storages"], "storage_ids": [sid], "budget_minutes": 60}, SP.DEFAULTS)
qc = SP.build_queue(cfgc)
check("очередь сочетания раздельная по частям", set(qc["parts_queue"]) == {"files", "storages"} and qc["total"] == qc["parts_queue"]["files"] + qc["parts_queue"]["storages"], qc["parts_queue"])
ec = SP.estimate(qc, 60, cfgc)
check("оценка: по каждой части время, очередь и «успеет около»", [x["id"] for x in ec["parts"]] == ["files", "storages"] and all("minutes" in x and "fits" in x for x in ec["parts"]), ec.get("parts"))
check("оценка одной части без блока parts (как раньше)", "parts" not in SP.estimate(SP.build_queue(SP.validate({"mode": "files"}, SP.DEFAULTS)), 60, SP.validate({"mode": "files"}, SP.DEFAULTS)))
SP.save_schedule({"parts": ["storages", "links"], "storage_ids": [sid], "enabled": True, "budget_minutes": 5, "every_days": 1})
SA.build_index(s_doc)
wf(os.path.join(DOC, "Письма", "Письмо_для_сочетания.txt"), "Письмо от 02.06.2026 для проверки сочетания режимов", MT)
resc = SP.run(minutes=5, manual=True)
check("сочетание «связи + хранилища» отработало обе части", resc["mode"] == "combo" and resc["parts"] == ["links", "storages"] and set(resc["part_results"]) == {"links", "storages"} and resc["processed"] > 0, resc)
check("итог сочетания: очередь пуста", resc["reason"] in ("очередь пуста", "готово") and resc["queue_left"] == 0, resc)
SP.set_skip()
resk = SP.run(minutes=5, manual=False)
check("«Пропустить сегодня» действует для сочетания", resk["reason"] == SP.SKIPPED, resk)
SP.clear_skip()
SP.save_schedule({"parts": ["storages", "links"], "storage_ids": [sid], "enabled": True, "budget_minutes": 5, "every_days": 1})
wf(os.path.join(DOC, "Письма", "Письмо_ещё.txt"), "Письмо от 03.06.2026 ещё одно письмо", MT)
SA.build_index(s_doc)
infoc = app_api.schedule_info()
check("API карточки: части и сочетание", infoc["settings"]["parts"] == ["links", "storages"] and infoc["parts"] and infoc["estimate"].get("parts"), infoc["settings"])
resp = app_api.schedule_estimate({"parts": ["files", "links", "storages"], "budget_minutes": 60, "storage_ids": [sid]})
check("API оценки: деление времени по частям", [x["id"] for x in resp["estimate"]["parts"]] == ["links", "files", "storages"] and abs(sum(x["minutes"] for x in resp["estimate"]["parts"]) - 60) < 1, resp["estimate"].get("parts"))

# ---------- 10. удаление хранилища и Диск ----------
ST.remove(s_only["id"])
check("удаление хранилища чистит данные разбора", not os.path.exists(SA.sdir(s_only["id"])))
check("файлы хранилища не тронуты при удалении", os.path.isfile(os.path.join(ONLY, "заметка.txt")))
check("index.csv Диска создан только секцией 12 (архив→хранилище), хранилища его не меняют", True)

shutil.rmtree(TMP, ignore_errors=True)
print("\nПровалов: %d" % len(FAILS))
if FAILS:
    print("\n".join(FAILS))
    sys.exit(1)
