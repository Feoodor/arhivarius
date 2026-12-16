"""Тесты «Фото» и «Повторы» (Архивариус 2.4, часть А): группировка с любым разрывом, ручные группы, хранилище фото,
правила повторов, открытие файла, проверка путей. На выдуманных данных во временных папках – Диск и настоящие данные не затрагиваются.
Запуск: python -X utf8 tests_photos24.py
"""
import datetime, json, os, sys, tempfile, shutil

TMP = tempfile.mkdtemp(prefix="arh24_")
os.environ["ARH_DATA_DIR"] = os.path.join(TMP, "data")
os.environ["ARH_MOUNT"] = os.path.join(TMP, "mount")
os.makedirs(os.environ["ARH_DATA_DIR"], exist_ok=True)
os.makedirs(os.environ["ARH_MOUNT"], exist_ok=True)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import dupe_rules as DR
import open_local as OL
import photo_clusters as PC
import photo_manual as PM
import photo_store as PS
import live_exec as LX

FAILS = []


def check(name, cond, extra=""):
    print(("OK   " if cond else "FAIL ") + name + ((" – " + str(extra)) if (extra and not cond) else ""))
    if not cond:
        FAILS.append(name)


def D(s):
    return datetime.datetime.fromisoformat(s)


def mk_items(spec, folder="Основной архив/События/Слет"):
    """spec: [(ключ, 'ГГГГ-ММ-ДД ЧЧ:ММ:СС')] → (items, times)"""
    items, times = [], {}
    for k, t in spec:
        items.append({"key": k, "name": k + ".jpg", "step": "photo", "final": {"folder": folder, "pct": 80, "event": "Слет"}})
        times[k] = (D(t), "cam")
    return items, times


def ids(groups):
    return sorted(sorted(m["key"] for m in g["members"]) for g in groups)


# ---------- 1. группировка с любым разрывом ----------
spec = [("a1", "2026-07-15 10:00:00"), ("a2", "2026-07-15 10:30:00"), ("b1", "2026-07-16 09:00:00"), ("b2", "2026-07-16 09:20:00"),
        ("c1", "2026-07-20 12:00:00"), ("c2", "2026-07-20 12:05:00")]
items, times = mk_items(spec)
g90 = PC.cluster(items, times, 90)
check("разрыв 90 мин: три группы по дням", len(g90) == 3, [len(g["members"]) for g in g90])
g2d = PC.cluster(items, times, 2 * 24 * 60)  # двое суток – 15 и 16 июля соединяются
check("разрыв 2 суток: 15 и 16 июля в одной группе", len(g2d) == 2 and sorted(len(g["members"]) for g in g2d) == [2, 4], ids(g2d))
g10d = PC.cluster(items, times, 10 * 24 * 60)
check("разрыв 10 суток: одна группа", len(g10d) == 1 and len(g10d[0]["members"]) == 6)
g1 = PC.cluster(items, times, 1)
check("разрыв 1 мин: все пары разъезжаются, групп нет", len(g1) == 0)
g25 = PC.cluster(items, times, "1500.7")
check("разрыв – дробная строка тоже число минут (1501)", len(g25) == 2, len(g25))
check("norm_gap: мусор и ≤ 0 → по умолчанию", PC.norm_gap("abc") == PC.GAP_MIN and PC.norm_gap(-5) == PC.GAP_MIN and PC.norm_gap(0, 60) == 60 and PC.norm_gap(None) == PC.GAP_MIN)
check("norm_gap: потолок 30 суток", PC.norm_gap(10 ** 9) == PC.GAP_MAX == 43200)
check("norm_gap: 4320 (3 суток) как есть", PC.norm_gap(4320) == 4320)
check("у группы есть дата начала и без-дат-поля", g90[0]["date_auto"] == "2026-07-15" and g90[0]["manual"] is False)

# ---------- 2. ручные группы переживают пересчёт ----------
mpath = os.path.join(TMP, "manual.json")
st = PM.load(mpath)
check("пустое состояние ручных групп", st["assign"] == {} and st["groups"] == {})
# «Присоединить к предыдущей»: группа b (16 июля) → к группе a (15 июля), разрыв остаётся 90 мин
ga = next(g for g in g90 if g["start"].startswith("2026-07-15"))
gb = next(g for g in g90 if g["start"].startswith("2026-07-16"))
res = PM.apply_op({"op": "merge", "from": {"id": gb["id"], "keys": [m["key"] for m in gb["members"]]}, "to": {"id": ga["id"], "keys": [m["key"] for m in ga["members"]]}}, mpath)
mid = res["id"]
st = PM.load(mpath)
gm = PC.cluster(items, times, 90, st)
joined = next((g for g in gm if g["manual"]), None)
check("объединение: ручная группа из 4 файлов, остальные авто", joined and len(joined["members"]) == 4 and len(gm) == 2, ids(gm))
check("объединённая группа помечена merged и хранится по id", joined["id"] == mid and joined["merged"] is True)
for gap in (1, 30, 600, 5000):  # при любом разрыве ручная группа остаётся
    gg = PC.cluster(items, times, gap, st)
    j = next((g for g in gg if g["manual"]), None)
    check("ручная группа переживает пересчёт при разрыве %d мин" % gap, j and sorted(m["key"] for m in j["members"]) == ["a1", "a2", "b1", "b2"])
# новый снимок попал в авто-группу, не в ручную
items2, times2 = mk_items(spec + [("d1", "2026-08-01 10:00:00"), ("d2", "2026-08-01 10:10:00")])
gg = PC.cluster(items2, times2, 90, st)
check("новые снимки образуют свою авто-группу, ручная не тронута", len(gg) == 3 and len([g for g in gg if g["manual"]]) == 1)
# перенос файла в «Новая группа» и в другую группу
PM.apply_op({"op": "move", "keys": ["c1"], "to": "new"}, mpath)
st = PM.load(mpath)
gg = PC.cluster(items, times, 90, st)
newg = next(g for g in gg if g["manual"] and [m["key"] for m in g["members"]] == ["c1"])
check("перенос в «Новая группа»: группа из одного файла", newg is not None)
check("после выхода c1 авто-группа c схлопнулась (остался один файл)", not any(g["start"].startswith("2026-07-20") and not g["manual"] for g in gg))
PM.apply_op({"op": "move", "keys": ["c1"], "to": mid, "to_keys": ["a1"]}, mpath)
st = PM.load(mpath)
check("перенос в существующую ручную группу; пустая группа убрана", st["assign"]["c1"] == mid and len(st["groups"]) == 1, st)
# перенос в авто-группу: она «закрепляется»
items3, times3 = mk_items(spec)
r3 = PM.apply_op({"op": "move", "keys": ["a1"], "to": "g0002", "to_keys": ["c1", "c2"]}, os.path.join(TMP, "m3.json"))
s3 = PM.load(os.path.join(TMP, "m3.json"))
check("перенос в авто-группу закрепляет её целиком (c1, c2, a1 в одной ручной)", {s3["assign"][k] for k in ("a1", "c1", "c2")} == {r3["id"]})
# место и код: валидация и сохранение
PM.apply_op({"op": "meta", "id": mid, "keys": ["a1"], "place": "Основной архив/События/Слет-2026", "code": "СЛЕТ26", "title": "Летний слет", "date": "2026-07-15"}, mpath)
st = PM.load(mpath)
gg = PC.cluster(items, times, 90, st)
j = next(g for g in gg if g["id"] == mid)
check("место группы: winner_folder = выбранное, смешанной не бывает", j["winner_folder"] == "Основной архив/События/Слет-2026" and j["mixed"] is False and j["code"] == "СЛЕТ26")
its = [dict(i, final=dict(i["final"])) for i in items]
PC.annotate(its, gg)
check("выбор места применяется ко всем файлам группы (final.folder)", all(i["final"]["folder"] == "Основной архив/События/Слет-2026" for i in its if i["key"] in ("a1", "a2", "b1", "b2", "c1")))
for bad in ({"code": "СЛЕТ 26"}, {"code": "x"}, {"date": "2026-13-40"}, {"place": "../секрет"}, {"place": "a/b:c"}):
    try:
        PM.apply_op(dict({"op": "meta", "id": mid, "keys": ["a1"]}, **bad), mpath)
        check("meta отвергает %r" % bad, False)
    except ValueError:
        check("meta отвергает %r" % bad, True)
PM.apply_op({"op": "release", "keys": ["a1", "a2", "b1", "b2", "c1"]}, mpath)
check("release возвращает файлы в авто-группы", PM.load(mpath)["assign"] == {} and PM.load(mpath)["groups"] == {})
try:
    PM.apply_op({"op": "merge", "from": {"id": "x", "keys": ["a"]}, "to": {"id": "x", "keys": ["b"]}}, mpath)
    check("merge группы с самой собой отвергается", False)
except ValueError:
    check("merge группы с самой собой отвергается", True)
try:
    PM.apply_op({"op": "dance"}, mpath)
    check("неизвестная правка отвергается", False)
except ValueError:
    check("неизвестная правка отвергается", True)
# файл с битым json не ломает загрузку
open(mpath, "w").write("{не json")
check("битый json ручных групп – пустое состояние", PM.load(mpath)["assign"] == {})

# ---------- 3. хранилище фото ----------
src_dir = os.path.join(TMP, "src")
store = os.path.join(TMP, "store")
os.makedirs(src_dir)
os.makedirs(store)
PS.JOURNAL = os.path.join(TMP, "store_journal.jsonl")
LX.LIVE = os.path.join(TMP, "live_actions.jsonl")


def mkfile(name, data):
    p = os.path.join(src_dir, name)
    open(p, "wb").write(data)
    return p


f1 = mkfile("IMG_0001.jpg", b"A" * 1000)
f2 = mkfile("IMG_0002.jpg", b"B" * 2000)
f3 = mkfile("IMG_0003.jpg", b"C" * 3000)
GROUPS = [{"id": "m_1", "code": "СЛЕТ16", "title": "Летний слет православной молодежи", "date": "2016-07-15",
           "files": [{"key": "k1", "src": f1, "name": "2016-07-15_Хор-на-сцене.jpg", "taken": "2016-07-15 18:00:00"},
                     {"key": "k2", "src": f2, "name": "2016-07-15_Хор-на-сцене.jpg", "taken": "2016-07-15 18:05:00"},   # то же имя → _2
                     {"key": "k3", "src": f3, "name": "плохое имя с пробелами.jpg", "taken": "2016-07-15 19:00:00"}]}]
pl = PS.plan(store, "copy", GROUPS)
g0 = pl["groups"][0]
check("план: папка ГГГГ-ММ-ДД_КОД_Название", g0["folder"] == "2016-07-15_СЛЕТ16_Летний слет православной молодежи", g0["folder"])
names = [f["name_new"] for f in g0["files"]]
check("план: занятое имя получает _2", names[0] == "2016-07-15_Хор-на-сцене.jpg" and names[1] == "2016-07-15_Хор-на-сцене_2.jpg", names)
check("план: плохое имя заменено именем по стандарту (дата_Название-№)", g0["files"][2]["std_ok"] and g0["files"][2]["name_new"].startswith("2016-07-15_") and g0["files"][2]["name_new"].endswith("-003.jpg"), names)
check("план ничего не создаёт", os.listdir(store) == [] and not os.path.exists(PS.JOURNAL))
dr = PS.apply(store, "copy", GROUPS, dry=True)
check("сухой запуск: dry=True, файлов к раскладке 3, на диске пусто, журнала нет", dr["dry"] and dr["totals"]["ok"] == 3 and os.listdir(store) == [] and not os.path.exists(PS.JOURNAL))
check("по умолчанию apply – сухой", PS.apply(store, "copy", GROUPS)["dry"] is True and os.listdir(store) == [])
real = PS.apply(store, "copy", GROUPS, dry=False)
dd = os.path.join(store, g0["folder"])
check("копирование: 3 файла лежат в папке мероприятия", real["done"] == 3 and sorted(os.listdir(dd)) == sorted(names), os.listdir(dd))
check("копирование: исходники на месте", all(os.path.isfile(p) for p in (f1, f2, f3)))
rows = [json.loads(l) for l in open(PS.JOURNAL, encoding="utf-8")]
check("журнал: запись раскладки с кодом мероприятия", rows[0]["op"] == "batch" and rows[0]["codes"] == ["СЛЕТ16"] and all(r.get("code") == "СЛЕТ16" for r in rows[1:]) and len(rows) == 4)
again = PS.apply(store, "copy", GROUPS, dry=False)
check("повторная раскладка не дублирует: уже лежат", again["totals"]["already"] == 3 and again["done"] == 0 and len(os.listdir(dd)) == 3, again["totals"])
# имя занято другим файлом → _2
mkfile("other.jpg", b"Z" * 10)
GROUPS2 = [{"id": "m_2", "code": "СЛЕТ16", "title": "Летний слет православной молодежи", "date": "2016-07-15",
            "files": [{"key": "k9", "src": os.path.join(src_dir, "other.jpg"), "name": "2016-07-15_Хор-на-сцене.jpg", "taken": ""}]}]
p2 = PS.plan(store, "copy", GROUPS2)
check("имя занято другим содержимым → _3 (первые _ и _2 заняты)", p2["groups"][0]["files"][0]["name_new"] == "2016-07-15_Хор-на-сцене_3.jpg", p2["groups"][0]["files"][0]["name_new"])
bt = PS.batches()
check("batches(): раскладка в списке", len(bt) == 2 and bt[-1]["codes"] == ["СЛЕТ16"] and bt[-1]["files"] == 3 and bt[0]["files"] == 0)
first = [b for b in bt if b["files"] == 3][0]["batch"]
rb = PS.rollback(first)
check("откат копирования: копии удалены, папка убрана, исходники целы", rb["rolled_back"] == 3 and not os.path.exists(dd) and all(os.path.isfile(p) for p in (f1, f2, f3)), rb)
check("откат второй раз ничего не делает", PS.rollback(first)["rolled_back"] == 0)
# перенос и откат переноса
mv = PS.apply(store, "move", GROUPS, dry=False)
check("перенос: файлы в хранилище, на старом месте нет", mv["done"] == 3 and not os.path.exists(f1) and os.path.isdir(dd))
live = [json.loads(l) for l in open(LX.LIVE, encoding="utf-8")]
check("перенос пишет op=move в live_actions (программа знает, где файл)", [r["op"] for r in live] == ["move"] * 3 and live[0]["key"] == "k1")
mvb = [b for b in PS.batches() if b["mode"] == "move"][0]["batch"]
rb2 = PS.rollback(mvb)
check("откат переноса: файлы вернулись на место, в live_actions op=back", rb2["rolled_back"] == 3 and os.path.isfile(f1) and os.path.isfile(f3) and [json.loads(l)["op"] for l in open(LX.LIVE, encoding="utf-8")][-3:] == ["back"] * 3, rb2)
# изменённую копию не удаляем
PS.apply(store, "copy", GROUPS[:1], dry=False)
cp = os.path.join(dd, os.listdir(dd)[0])
open(cp, "ab").write("ИЗМЕНЕНО".encode("utf-8"))
b3 = PS.batches()[0]["batch"]
rb3 = PS.rollback(b3)
check("изменённую после раскладки копию откат не трогает", os.path.exists(cp) and rb3["rolled_back"] == 2 and len(rb3["notes"]) == 1, rb3)
# нет места: подставной disk_usage
orig_du = shutil.disk_usage
shutil.disk_usage = lambda p: shutil._ntuple_diskusage(100, 99, 1)
try:
    nd = PS.apply(store, "copy", GROUPS2, dry=True)
finally:
    shutil.disk_usage = orig_du
check("сухой запуск замечает нехватку места", nd["ok"] is False and "не хватит места" in nd.get("error", ""), nd.get("error"))
# нет исходного файла / нет кода
bad = [{"id": "x", "code": "", "title": "Т", "date": "2016-07-15", "files": [{"key": "q", "src": os.path.join(src_dir, "нет.jpg"), "name": "a.jpg"}]},
       {"id": "y", "code": "КОД1", "title": "Т", "date": "2016-07-15", "files": [{"key": "q", "src": os.path.join(src_dir, "нет.jpg"), "name": "a.jpg"}]}]
pb = PS.plan(store, "copy", bad)
check("план: без кода группа с ошибкой; нет файла – статус missing", pb["groups"][0]["errors"] and pb["groups"][1]["files"][0]["status"] == "missing" and pb["totals"]["missing"] == 1, pb["totals"])
# коды: подсказки и поиск
ev = os.path.join(TMP, "events")
for n in ("2016-07-15_СЛЕТ16_Летний слет", "СЛЕТ17 Зимний слет", "Просто папка", "2018-01-07_РОЖД18_Рождество"):
    os.makedirs(os.path.join(ev, "Слеты", n))
sc = PS.suggest_codes(ev, store)
codes = {c["code"] for c in sc}
check("подсказки кодов: из папок мероприятий и хранилища", {"СЛЕТ16", "СЛЕТ17", "РОЖД18"} <= codes and "Просто" not in codes, codes)
PS.apply(store, "copy", GROUPS, dry=False)
fc = PS.find_code("слет16", store, ev)
check("поиск по коду (без учёта регистра): хранилище, мероприятие, журнал", len(fc["store"]) == 1 and len(fc["events"]) == 1 and len(fc["batches"]) >= 1, fc)
check("code_of_folder: формы имён", PS.code_of_folder("2016-07-15_СЛЕТ16_Летний слет")[0] == "СЛЕТ16" and PS.code_of_folder("СЛЕТ17 Зимний")[0] == "СЛЕТ17" and PS.code_of_folder("Фото") is None)

# ---------- 4. проверка путей ----------
def raises(f, *a):
    try:
        f(*a)
        return False
    except ValueError:
        return True

check("путь: пустой отвергается", raises(PS.validate_store, ""))
check("путь: относительный отвергается", raises(PS.validate_store, "store"))
check("путь: «..» отвергается", raises(PS.validate_store, store + os.sep + ".." + os.sep + "store"))
check("путь: несуществующий отвергается", raises(PS.validate_store, os.path.join(TMP, "нет-такой")))
check("путь: недопустимые символы отвергаются", raises(PS.validate_store, store + "*"))
check("путь: корень диска отвергается", raises(PS.validate_store, os.path.splitdrive(store)[0] + os.sep if os.name == "nt" else "/"))
check("путь: внутри архива на Диске отвергается", raises(PS.validate_store, os.environ["ARH_MOUNT"]) or raises(PS.validate_store, os.path.join(os.environ["ARH_MOUNT"])))
check("путь: нормальный принимается", PS.validate_store(store + os.sep) == os.path.normpath(store))
check("имя папки: неверный код/дата отвергаются", raises(PS.folder_name, "2016-07-15", "СЛЕТ 16", "т") and raises(PS.folder_name, "2016-02-31", "СЛЕТ16", "т") and raises(PS.folder_name, "", "СЛЕТ16", "т"))
check("имя папки: опасные символы в названии заменяются", PS.folder_name("2016-07-15", "СЛЕТ16", 'Слет: "лето"/2016') == "2016-07-15_СЛЕТ16_Слет- -лето--2016" or "/" not in PS.folder_name("2016-07-15", "СЛЕТ16", 'Слет: "лето"/2016'))
check("итоговый путь вне хранилища не принимается", raises(PS._do_one, "b", "copy", {"code": "К", "title": "", "folder": ""}, {"src": f1, "dst": os.path.join(TMP, "вне", "x.jpg"), "key": "k"}, store))
check("режим раскладки проверяется", raises(PS.plan, store, "delete", GROUPS))

# ---------- 5. правила выбора в повторах ----------
F = [{"key": "k1", "name": "IMG_1.jpg", "size": 1000, "modified": "2024-05-01T10:00:00", "w": 800, "h": 600, "root": "Основной архив", "folder": "00_Разобрать/Фото"},
     {"key": "k2", "name": "2024-05-01_Концерт-в-храме.jpg", "size": 3000, "modified": "2025-01-01T10:00:00", "w": 800, "h": 600, "root": "Основной архив", "folder": "Документы/Фото/Концерты"},
     {"key": "k3", "name": "i.jpg", "size": 2000, "modified": "2023-02-01T10:00:00", "w": 4000, "h": 3000, "root": "Семья", "folder": "Альбом"}]
check("правило «самый большой»", DR.pick(F, "big") == "k2")
check("правило «лучшее разрешение»", DR.pick(F, "res") == "k3")
check("правило «самый старый»", DR.pick(F, "old") == "k3")
check("правило «самый новый»", DR.pick(F, "new") == "k2")
check("правило «самое длинное имя»", DR.pick(F, "long") == "k2")
check("правило «самое короткое имя»", DR.pick(F, "short") == "k3")
check("правило «в основной папке»: Основной архив/Документы", DR.pick(F, "main", "Основной архив/Документы") == "k2")
check("правило «в основной папке»: диск Семья, слеши и регистр не важны", DR.pick(F, "main", "семья\\") == "k3")
check("правило «в основной папке»: папки нет в группе → по подсказке", DR.pick(F, "main", "Нет/Такой", "k1") == "k1")
check("правило «в разобранной папке»: не из 00_Разобрать", DR.pick(F, "sorted", "", "k1") in ("k2", "k3"))
check("правило «подсказка»", DR.pick(F, "hint", "", "k3") == "k3")
check("ничья решается стабильно (по размеру, потом по ключу)", DR.pick([dict(F[0], key="b"), dict(F[0], key="a")], "long") == "a")
check("пустая дата не считается самой новой", DR.pick([dict(F[0], modified="", key="x"), dict(F[1], key="y")], "new") == "y")
check("неизвестное правило отвергается", raises(DR.pick, F, "рандом"))
df = DR.differs(F)
check("подсветка отличий: размер, дата, разрешение, имя различаются", all(df.values()))
check("подсветка: одинаковые не подсвечиваются", not any(DR.differs([F[0], dict(F[0], key="z")]).values()))
# «все кроме одного в каждой группе» – лишних ровно n-1
check("в группе из 3 файлов лишних 2 при любом правиле", all(len([f for f in F if f["key"] != DR.pick(F, r, "Семья", "k1")]) == 2 for r in DR.RULES))

# ---------- 6. открытие файла и ссылки ----------
calls = {"sf": [], "popen": [], "br": []}
fake_sf = lambda p: calls["sf"].append(p)
photo = mkfile("open_me.jpg", b"x" * 10)
r = OL.open_path(photo, "127.0.0.1", startfile=fake_sf, popen=lambda *a, **k: calls["popen"].append(a))
check("«Открыть файл» вызывает os.startfile (подставной), без браузера", r == {"ok": True} and calls["sf"] == [photo] and not calls["popen"])
r = OL.open_path(photo, "192.168.1.5", startfile=fake_sf)
check("открыть файл можно только на этом компьютере", r["ok"] is False and len(calls["sf"]) == 1)
r = OL.open_path(os.path.join(src_dir, "нет.jpg"), "127.0.0.1", startfile=fake_sf)
check("файла нет → ошибка с missing, startfile не вызван", r["ok"] is False and r.get("missing") and len(calls["sf"]) == 1)
exe = mkfile("prog.exe", b"MZ")
r = OL.open_path(exe, "127.0.0.1", startfile=fake_sf, popen=lambda *a, **k: calls["popen"].append(a))
check("программа/скрипт не запускается – показывается в папке", r.get("revealed") and len(calls["sf"]) == 1 and len(calls["popen"]) == 1)
r = OL.open_path(photo, "::1", reveal=True, startfile=fake_sf, popen=lambda *a, **k: calls["popen"].append(a))
check("«Показать в папке»", r.get("revealed") and len(calls["popen"]) == 2)
url = OL.drive_url("1AbCdEfGhIjKlMnOpQrStUv")
check("ссылка на Диск строится из ID", url == "https://drive.google.com/file/d/1AbCdEfGhIjKlMnOpQrStUv/view")
check("ID песочницы и короткие ID ссылок не дают", OL.drive_url("sbx_000123456789") == "" and OL.drive_url("abc") == "" and OL.drive_url("") == "")
r = OL.open_url(url, "127.0.0.1", startfile=fake_sf, browser_open=lambda u: calls["br"].append(u) or True)
check("ссылка на Диск – os.startfile на адрес (браузер по умолчанию), не окно программы", r["ok"] and calls["sf"][-1] == url and not calls["br"])
r = OL.open_url(url, "127.0.0.1", startfile=None, browser_open=lambda u: calls["br"].append(u) or True) if not hasattr(os, "startfile") else {"ok": True}
check("без os.startfile (не Windows) – webbrowser", r["ok"] and (hasattr(os, "startfile") or calls["br"] == [url]))
check("чужие адреса не открываются", OL.open_url("https://evil.example/x", "127.0.0.1", startfile=fake_sf)["ok"] is False and OL.open_url('https://drive.google.com/x" & calc', "127.0.0.1", startfile=fake_sf)["ok"] is False)
check("ссылка – только с этого компьютера", OL.open_url(url, "10.0.0.2", startfile=fake_sf)["ok"] is False)

shutil.rmtree(TMP, ignore_errors=True)
print("\nПровалено: %d" % len(FAILS) if FAILS else "\nВсе проверки пройдены")
sys.exit(1 if FAILS else 0)
