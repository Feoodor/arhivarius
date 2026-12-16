"""Тесты части «ИИ» версии 2.4.0 (связи, пропуск дня, хранилища, структура для ИИ, уроки в правила) на вымышленных данных.

Настоящие данные, Диск и DriveFS не затрагиваются: ARH_DATA_DIR, ARH_MOUNT и ARH_DRIVEFS_DIR указывают во временную папку,
модели и Ollama не запускаются, процессы python/ollama не трогаются. Запуск: python -X utf8 tests_group24.py
"""
import datetime, json, os, sys, tempfile, time

TMP = tempfile.mkdtemp(prefix="arh_g24_test_")
import atexit, shutil
atexit.register(shutil.rmtree, TMP, ignore_errors=True)
DATA_DIR = os.path.join(TMP, "sandbox", "data")
MOUNT_DIR = os.path.join(TMP, "sandbox", "mount")
EXT = os.path.join(TMP, "external")          # «компьютерные» папки для хранилищ
os.makedirs(os.path.join(DATA_DIR, "text"))
os.makedirs(os.path.join(DATA_DIR, "emb"))
os.makedirs(os.path.join(TMP, "nodrivefs"))
for d in ("Основной архив/Документы/00_Разобрать", "Основной архив/Документы/Письма", "Основной архив/Документы/Отчеты", "Проект/Финансы"):
    os.makedirs(os.path.join(MOUNT_DIR, *d.split("/")))
open(os.path.join(TMP, "sandbox", "_ПЕСОЧНИЦА_АРХИВАРИУСА.txt"), "w").write("тест")
os.environ.update(ARH_DATA_DIR=DATA_DIR, ARH_MOUNT=MOUNT_DIR, ARH_NO_WORKER="1", ARH_DRIVEFS_DIR=os.path.join(TMP, "nodrivefs"),
                  FULL_TREE="1", PYTHONIOENCODING="utf-8")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import numpy as np

import common
import group_pass as G
import lessons
import scheduled_pass as SP
import storages as ST
import ai_structure as AS

assert os.path.normcase(common.DATA) == os.path.normcase(DATA_DIR), "тесты должны работать только на временных данных"

MO = "Основной архив"
# Изолированная тестовая конфигурация: имитируем один встроенный диск Google Диска.
common.ROOTS = {"test-drive": MO}
OK = []


def case(f):
    f()
    OK.append(f.__name__)
    return f


def jl(name, lines, mode="w"):
    with open(os.path.join(DATA_DIR, name), mode, encoding="utf-8") as f:
        for l in lines:
            f.write(json.dumps(l, ensure_ascii=False) + "\n")


def settings(**kw):
    p = os.path.join(DATA_DIR, "app_settings.json")
    st = json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}
    st.update(kw)
    json.dump(st, open(p, "w", encoding="utf-8"), ensure_ascii=False)


# ---------- вымышленный архив с эмбеддингами ----------
DIM = 24
rng = np.random.default_rng(7)
CENTERS = rng.normal(size=(6, DIM))
CENTERS /= np.linalg.norm(CENTERS, axis=1, keepdims=True)


def vec(c, s):
    v = CENTERS[c] + rng.normal(size=DIM) * s
    return v / np.linalg.norm(v)


ROWS, VECS = [], []


def add(i, name, folder, c, s=0.05, root=MO, mime="application/pdf"):
    ROWS.append({"key": "drive:file:%s" % i, "id": str(i), "root": root, "folder": folder, "name": name, "mime": mime, "size": "10",
                 "modified": "2026-01-01 10:00", "md5": "", "local": ""})
    VECS.append(vec(c, s) if c is not None else rng.normal(size=DIM))


n = 0
for k in range(9):    # устроенные: письма (центр 0), отчёты (центр 1), счета в Проекте (центр 2)
    n += 1; add(n, "письмо_%d.docx" % k, "/Документы/Письма", 0)
for k in range(9):
    n += 1; add(n, "отчёт_%d.docx" % k, "/Документы/Отчеты", 1)
for k in range(6):
    n += 1; add(n, "счёт_%d.pdf" % k, "/Финансы", 2, root="Проект")
PEND_L, PEND_O, PEND_LOOSE, PEND_RAND, PEND_C = [], [], [], [], []
for k in range(5):    # очередь: похожи на письма
    n += 1; add(n, "входящее_%d.docx" % k, "/Документы/00_Разобрать", 0); PEND_L.append(n)
for k in range(4):    # похожи на отчёты
    n += 1; add(n, "доклад_%d.docx" % k, "/Документы/00_Разобрать", 1); PEND_O.append(n)
for k in range(2):    # одинокие: нужна пачка не меньше 3
    n += 1; add(n, "счёт-одиночка_%d.pdf" % k, "/Документы/00_Разобрать", 2); PEND_C.append(n)
for k in range(3):    # ни на что не похожи
    n += 1; add(n, "странное_%d.bin" % k, "/Документы/00_Разобрать", None); PEND_RAND.append(n)
n += 1; add(n, "письмо_но_лежит_в_отчётах.docx", "/Документы/Отчеты", 0); MISPLACED = n   # лежит не там
V0 = np.array(VECS)
CUR = [r["key"] for r in ROWS]


def write_emb(vs=None, rows=None, name="part_0000.npz"):
    rows = rows or ROWS
    vs = V0 if vs is None else vs
    np.savez(os.path.join(DATA_DIR, "emb", name), ids=np.array([r["id"] for r in rows]), v=vs.astype(np.float16))


def write_index():
    import csv
    with open(os.path.join(DATA_DIR, "index.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, list(ROWS[0]))
        w.writeheader()
        w.writerows(ROWS)


write_index()


# ================= связи =================
@case
def links_no_embeddings_message():
    r = G.run()
    assert not r["ok"] and r["need"] == "эмбеддинги" and "шаг 6" in r["note"] and "qwen3-embedding" in r["note"], r
    assert not os.path.exists(os.path.join(DATA_DIR, "group_suggestions.jsonl")), "без эмбеддингов предложений быть не должно"


write_emb()


@case
def links_packs_clusters_and_explanations():
    r = G.run()
    assert r["ok"], r
    packs = [json.loads(l) for l in open(os.path.join(DATA_DIR, "group_suggestions.jsonl"), encoding="utf-8")]
    pend = {p["target"]: p for p in packs if p["kind"] == "pending"}
    assert set(pend) == {MO + "/Документы/Письма", MO + "/Документы/Отчеты"}, set(pend)   # одиночки (2 файла) и случайные – не пачки
    pl = pend[MO + "/Документы/Письма"]
    assert pl["size"] == 5 and {f["key"] for f in pl["files"]} == {"drive:file:%d" % i for i in PEND_L}, pl["size"]
    assert pend[MO + "/Документы/Отчеты"]["size"] == 4
    assert "Перенести 5 файлов в «Документы/Письма»" == pl["title"], pl["title"]
    assert "в очереди ещё 5" in pl["why"] and "Группа согласована" in pl["why"], pl["why"]
    assert pl["examples"] and all(e["folder"].startswith(MO) for e in pl["examples"])
    assert 60 <= pl["conf"] <= 99 and pl["coherence"] > 0.8
    assert all(f["conf"] >= 50 for f in pl["files"])
    assert not any(f["key"] in ("drive:file:%d" % i for i in PEND_RAND + PEND_C) for p in packs if p["kind"] == "pending" for f in p["files"])


@case
def links_misplaced_found():
    packs = [json.loads(l) for l in open(os.path.join(DATA_DIR, "group_suggestions.jsonl"), encoding="utf-8")]
    mis = [p for p in packs if p["kind"] == "misplaced"]
    assert len(mis) == 1, [p["title"] for p in mis]
    m = mis[0]
    assert m["target"] == MO + "/Документы/Письма" and [f["key"] for f in m["files"]] == ["drive:file:%d" % MISPLACED]
    f = m["files"][0]
    assert f["from"] == MO + "/Документы/Отчеты" and f["own_sim"] < f["own_mean"], f
    assert "догадка" in m["why"] and m["conf"] >= 70
    assert not any(f["key"] in {x["key"] for x in p["files"]} for p in packs if p["kind"] == "pending" for f in m["files"])


@case
def links_cluster_consistency_changes_confidence():
    """Согласованность группы меняет уверенность: при той же близости и доле голосов плотная группа выше базовой, разрозненная – ниже."""
    assert G._file_conf(0.8, 0.8, 0.95) > G._file_conf(0.8, 0.8, 0.7) > G._file_conf(0.8, 0.8, 0.5)
    assert G._file_conf(0.8, 0.8, 0.5) < 80 < G._file_conf(0.8, 0.8, 0.95)
    rows, vs = [r for r in ROWS], list(VECS)
    tight_ids, loose_ids = [], []
    for k in range(5):      # плотная группа возле отчётов
        r = dict(ROWS[0], key="drive:file:%d" % (9000 + k), id=str(9000 + k), name="тесные_%d" % k, folder="/Документы/00_Разобрать")
        rows.append(r); vs.append(vec(1, 0.03)); tight_ids.append(r["key"])
    for k in range(5):      # рыхлая возле писем: каждый ближе всего к письмам, но друг на друга мало похожи
        r = dict(ROWS[0], key="drive:file:%d" % (9100 + k), id=str(9100 + k), name="рыхлые_%d" % k, folder="/Документы/00_Разобрать")
        v = CENTERS[0] * 0.8 + rng.normal(size=DIM) * 0.16
        rows.append(r); vs.append(v / np.linalg.norm(v)); loose_ids.append(r["key"])
    items, vr = G.build_items(rows, [r["id"] for r in rows], {}, set(), set())
    A = G.analyze(items, np.array(vs, dtype=np.float32)[vr], {"min_pack_conf": 0, "min_file_conf": 0, "cluster_drop": 1.0, "min_sim": 0.5, "min_share": 0.3})
    def pack(keys):
        return next(p for p in A["packs"] if p["kind"] == "pending" and {f["key"] for f in p["files"]} >= set(keys))
    pt, pl = pack(tight_ids), pack(loose_ids)
    assert pt["coherence"] > pl["coherence"], (pt["coherence"], pl["coherence"])
    mt = sum(f["conf"] for f in pt["files"]) / pt["size"]
    ml = sum(f["conf"] for f in pl["files"] if f["key"] in loose_ids) / len(loose_ids)
    assert mt > ml, (mt, ml)
    assert all(f["conf"] >= f["base_conf"] for f in pt["files"])


@case
def links_outlier_dropped_from_pack():
    rows = [dict(r) for r in ROWS]
    vs = list(VECS)
    for k in range(5):
        r = dict(ROWS[0], key="drive:file:%d" % (9300 + k), id=str(9300 + k), name="свой_%d" % k, folder="/Документы/00_Разобрать")
        rows.append(r); vs.append(vec(0, 0.03))
    r = dict(ROWS[0], key="drive:file:9399", id="9399", name="чужак", folder="/Документы/00_Разобрать")
    v = CENTERS[0] * 0.55 + CENTERS[3] * 0.83           # далеко от остальных, но ближе всего всё ещё к письмам
    rows.append(r); vs.append(v / np.linalg.norm(v))
    items, vr = G.build_items(rows, [x["id"] for x in rows], {}, set(), set())
    A = G.analyze(items, np.array(vs, dtype=np.float32)[vr], {"min_sim": 0.5, "min_share": 0.3, "cluster_drop": 0.1})
    pk = [p for p in A["packs"] if p["kind"] == "pending" and p["target"].endswith("Письма") and any(f["name"].startswith("свой") for f in p["files"])][0]
    assert not any(f["name"] == "чужак" for f in pk["files"]), "непохожий файл не должен попадать в пачку"


@case
def links_human_decisions_count_and_hide():
    # человек положил два «странных» файла в Письма: они становятся примерами (вес выше), а сами из очереди уходят
    k1, k2 = "drive:file:%d" % PEND_L[0], "drive:file:%d" % PEND_L[1]
    jl("decisions.jsonl", [{"key": k1, "decision": "move", "to": MO + "/Документы/Письма", "choice": "manual"},
                           {"key": k2, "decision": "move", "to": MO + "/Документы/Письма", "choice": "manual"}])
    r = G.run()
    packs = [json.loads(l) for l in open(os.path.join(DATA_DIR, "group_suggestions.jsonl"), encoding="utf-8")]
    pl = [p for p in packs if p["kind"] == "pending" and p["target"].endswith("Письма")][0]
    keys = {f["key"] for f in pl["files"]}
    assert k1 not in keys and k2 not in keys and pl["size"] == 3, pl["size"]
    assert any(e["human"] for e in pl["examples"]), "объяснение должно ссылаться на ваши решения"
    assert "Вы раньше положили" in pl["why"], pl["why"]
    open(os.path.join(DATA_DIR, "decisions.jsonl"), "w").close()


@case
def links_accept_and_reject_flow():
    G.run()
    d = G.list_packs()
    pk = next(p for p in d["packs"] if p["kind"] == "pending" and p["target"].endswith("Отчеты"))
    saved = []

    def saver(items, exec_now):
        saved.append((items, exec_now))
        return [{"key": i["key"], "decision": "move", "exec": {"ok": True}} for i in items]
    sub = [f["key"] for f in pk["files"][:2]]
    res = G.accept(pk["id"], sub, exec_now=False, saver=saver)
    assert res["saved"] == 2 and not res["executed"]
    items, ex = saved[0]
    assert ex is False and all(i["decision"] == "move" and i["folder"] == "Документы/Отчеты" and i["choice"] == "group" for i in items), items
    st = G.state_rows()
    assert st[-1]["op"] == "accept" and st[-1]["target"] == pk["target"] and sorted(st[-1]["keys"]) == sorted(sub)
    # отклонение: пара «файл – папка» не возвращается после пересчёта
    pk2 = next(p for p in G.list_packs()["packs"] if p["id"] != pk["id"] and p["kind"] == "pending")
    rej_keys = [f["key"] for f in pk2["files"]]
    G.reject(pk2["id"])
    assert not any(p["id"] == pk2["id"] for p in G.list_packs()["packs"])
    G.run()
    again = {(f["key"], p["target"]) for p in G.list_packs()["packs"] for f in p["files"]}
    assert not any((k, pk2["target"]) in again for k in rej_keys), "отклонённое вернулось"
    # принятое «человеком» исчезает из пачек
    jl("decisions.jsonl", [{"key": sub[0], "decision": "move", "to": MO + "/Документы/Отчеты"}])
    sizes = [p for p in G.list_packs()["packs"] if p["id"] == pk["id"]]
    assert not sizes or sub[0] not in {f["key"] for f in sizes[0]["files"]}
    open(os.path.join(DATA_DIR, "decisions.jsonl"), "w").close()
    try:
        G.accept("нет-такой", None, saver=saver)
        assert False
    except ValueError:
        pass


@case
def links_cross_drive_folder_param():
    assert G.decision_folder(MO + "/Документы/Письма", MO) == "Документы/Письма"
    assert G.decision_folder("Проект/Финансы", MO) == "Проект/Финансы"      # другой диск – путь с названием диска (compare_server.place)


@case
def links_deadline_and_stop():
    items, vr = G.build_items(ROWS, [r["id"] for r in ROWS], {}, set(), set())
    A = G.analyze(items, V0[vr], deadline=time.time() - 1)
    assert A["stats"]["timed_out"] and not A["packs"]
    A = G.analyze(items, V0[vr], stop=lambda: True)
    assert A["stats"]["timed_out"]


@case
def links_mixed_dimensions_use_majority():
    d = os.path.join(TMP, "emb_mixed")
    os.makedirs(d)
    np.savez(os.path.join(d, "part_0000.npz"), ids=np.array(["a", "b", "c"]), v=np.ones((3, 8), dtype=np.float16))
    np.savez(os.path.join(d, "part_0001.npz"), ids=np.array(["z"]), v=np.ones((1, 4), dtype=np.float16))
    ids, V, info = G.load_embeddings(d)
    assert ids == ["a", "b", "c"] and info["other_dim"] == 1 and V.shape == (3, 8)


# ================= плановая обработка: пропуск дня и режим =================
@case
def schedule_skip_next_run_date():
    cfg = dict(SP.DEFAULTS, start_time="02:00", every_days=1)
    assert SP.next_run_date(cfg, datetime.datetime(2026, 12, 16, 1, 0)) == "2026-12-16"
    assert SP.next_run_date(cfg, datetime.datetime(2026, 12, 16, 12, 0)) == "2026-12-17"
    d = SP.set_skip(datetime.datetime(2026, 12, 16, 12, 0))
    assert d == "2026-12-17"
    assert SP.load_schedule(datetime.datetime(2026, 12, 16, 12, 0))["skip_until"] == "2026-12-17"
    assert SP.skip_active(None, datetime.datetime(2026, 12, 17, 2, 0))
    assert not SP.skip_active(None, datetime.datetime(2026, 12, 18, 2, 0))
    assert SP.load_schedule(datetime.datetime(2026, 12, 18, 0, 5))["skip_until"] == "", "прошедший пропуск снимается сам"
    SP.clear_skip()
    assert SP.load_schedule()["skip_until"] == ""


@case
def schedule_skip_blocks_only_scheduled_runs():
    settings(schedule={"enabled": True, "every_days": 1, "start_time": "02:00", "mode": "links", "skip_until": SP.today()})
    SP.write_state(history=[])
    r = SP.run(manual=False)
    assert r["reason"] == SP.SKIPPED == "пропущено пользователем", r
    st = SP.snapshot()
    assert st["skip_active"] and st["skip_until"] == SP.today() and st["reason"] == SP.SKIPPED and not st["running"]
    # расписание осталось включённым, ручной запуск доступен
    assert SP.load_schedule()["enabled"] is True
    r2 = SP.run(manual=True, minutes=5)
    assert r2["reason"] != SP.SKIPPED and r2["reason"] in ("нечего разбирать", "готово", "ошибка"), r2
    # сохранение настроек со страницы не снимает и не возвращает пропуск
    SP.save_schedule({"budget_minutes": 60, "skip_until": ""})
    assert SP.load_schedule()["skip_until"] == SP.today()
    SP.clear_skip()
    SP.save_schedule({"budget_minutes": 60, "skip_until": "2099-01-01"})
    assert SP.load_schedule()["skip_until"] == "", "дату пропуска можно задать только кнопкой"
    r3 = SP.run(manual=False)
    assert r3["reason"] != SP.SKIPPED


@case
def schedule_mode_validation_and_links_run():
    assert SP.validate({"mode": "both"})["mode"] == "both"
    for bad in ("всё", "", None, 1):
        try:
            SP.validate({"mode": bad})
            assert False, bad
        except ValueError:
            pass
    try:
        SP.validate({"skip_until": "завтра"})
        assert False
    except ValueError:
        pass
    settings(schedule={"enabled": True, "mode": "links", "every_days": 1})
    emb = os.path.join(DATA_DIR, "emb")
    os.rename(emb, emb + "_off")
    try:
        r = SP.run(manual=True, minutes=5)       # эмбеддингов нет → только понятная причина, ни модель, ни подпроцесс не стартуют
    finally:
        os.rename(emb + "_off", emb)
    assert r["mode"] == "links" and r["reason"] == "нечего разбирать" and "шаг 6" in r["links"]["note"] and r["note"], r


@case
def links_run_in_scheduled_pass_with_embeddings():
    write_emb()
    r = SP.run(manual=True, minutes=5)
    assert r["reason"] == "готово" and r["links"]["packs"] >= 2, r
    h = SP.read_state().get("history") or []
    assert r["processed"] == 0 and r["mode"] == "links"


# ================= хранилища =================
os.makedirs(os.path.join(EXT, "Pictures from Google Photos", "2024", "Лето"))
os.makedirs(os.path.join(EXT, "Pictures from Google Photos", "2025"))
os.makedirs(os.path.join(EXT, "Флешка", "Документы"))
for rel, nm in (("2024/Лето", "a.jpg"), ("2024/Лето", "b.jpg"), ("2025", "c.jpg"), ("", "root.txt")):
    d = os.path.join(EXT, "Pictures from Google Photos", *rel.split("/")) if rel else os.path.join(EXT, "Pictures from Google Photos")
    open(os.path.join(d, nm), "wb").write(b"x" * 10)
PH = os.path.join(EXT, "Pictures from Google Photos")


def bad(item, part, others=None):
    try:
        ST.validate(item, ST.load() if others is None else others)
    except ValueError as e:
        assert part in str(e), (part, str(e))
        return
    raise AssertionError("ожидалась ошибка «%s» для %r" % (part, item))


@case
def storages_validation():
    bad({"path": ""}, "укажите папку")
    bad({"path": "Pictures"}, "полный путь")
    bad({"path": os.path.join(EXT, "нет такой")}, "не найдена")
    bad({"path": os.path.splitdrive(PH)[0] + os.sep}, "диск целиком")
    bad({"path": os.path.expanduser("~")}, "целиком подключать нельзя")
    sysdir = os.environ.get("SystemRoot") or "/usr"
    bad({"path": sysdir}, "системная")
    bad({"path": os.path.join(sysdir, "System32") if os.name == "nt" else "/usr/lib"}, "системная")
    if os.name == "nt":
        bad({"path": "\\\\server\\share\\folder"}, "локальная")
    bad({"path": MOUNT_DIR}, "Google Диске")
    bad({"path": os.path.join(MOUNT_DIR, MO, "Документы")}, "Google Диске")
    bad({"path": DATA_DIR}, "рабочими данными")
    bad({"path": os.path.join(DATA_DIR, "text")}, "рабочими данными")
    bad({"path": os.path.dirname(os.path.abspath(__file__))}, "программой")
    bad({"path": PH, "role": "самый главный"}, "роль")
    bad({"path": PH, "name": "x" * 61}, "60")
    bad({"path": PH, "name": MO}, "занято диском отдела")
    ok = ST.validate({"path": PH + os.sep, "role": "эталон"}, [])
    assert ok["name"] == "Pictures from Google Photos" and ok["role"] == "эталон" and ok["in_structure"] and ok["enabled"]


@case
def storages_add_overlap_update_remove():
    a = ST.add({"path": PH, "name": "Google Фото", "role": "только учитывать"})
    assert [s["name"] for s in ST.load()] == ["Google Фото"] and ST.load()[0]["id"] == a["id"]
    saved = json.load(open(os.path.join(DATA_DIR, "app_settings.json"), encoding="utf-8"))["storages"]
    assert saved[0]["path"] == os.path.abspath(PH) and saved[0]["role"] == "только учитывать"
    bad({"path": PH}, "пересекается с хранилищем")                                  # то же самое
    bad({"path": os.path.join(PH, "2024")}, "пересекается с хранилищем")           # внутри существующего
    bad({"path": EXT}, "пересекается с хранилищем")                                 # снаружи существующего
    b = ST.add({"path": os.path.join(EXT, "Флешка"), "name": "флешка", "role": "разбирать постоянно"})
    bad({"path": os.path.join(EXT, "Флешка", "Документы"), "name": "другое"}, "пересекается")
    os.makedirs(os.path.join(TMP, "ещё"))
    bad({"path": os.path.join(TMP, "ещё"), "name": "google фото"}, "уже есть")      # название без учёта регистра
    u = ST.update(a["id"], {"enabled": False, "in_structure": False, "role": "эталон", "name": "Фото Google"})
    assert (u["enabled"], u["in_structure"], u["role"], u["name"]) == (False, False, "эталон", "Фото Google")
    ST.update(a["id"], {"enabled": True, "in_structure": True})
    try:
        ST.update("нет", {})
        assert False
    except ValueError:
        pass
    ST.remove(b["id"])
    assert [s["name"] for s in ST.load()] == ["Фото Google"]
    assert os.path.exists(os.path.join(EXT, "Флешка", "Документы")), "файлы при удалении из списка не трогаются"


@case
def storages_scan_and_model_block():
    st = ST.load()[0]
    info = ST.scan(st)
    assert info["files"] == 4 and not info["truncated"] and not info["error"], info
    assert info["folders"]["2024"] == [2, 0] and info["folders"]["2024/Лето"] == [2, 2] and info["folders"]["2025"] == [1, 1]
    assert [json.loads(l)["name"] for l in open(os.path.join(DATA_DIR, "storages", st["id"] + ".files.jsonl"), encoding="utf-8")].count("a.jpg") == 1
    blk = ST.model_block()
    assert "Фото Google" in blk and "4 файлов" in blk and "Лето" in blk, blk
    ST.update(st["id"], {"in_structure": False})
    assert ST.model_block() == "", "не учитываемое в структуре в промпт не попадает"
    ST.update(st["id"], {"in_structure": True})
    assert ST.scan(dict(st), max_files=2)["truncated"]
    ST.scan(st)
    over = ST.overview()
    assert any(o["builtin"] and o["name"] == MO and o["role"] == "основной архив" for o in over)
    me = next(o for o in over if o["name"] == "Фото Google")
    assert me["files"] == 4 and me["exists"] and me["scanned"]
    ST.scan({"id": "x", "path": os.path.join(TMP, "нет-папки")})
    assert ST.scan_info("x")["error"]


# ================= структура, которую видит ИИ =================
@case
def structure_file_generated_and_fresh():
    r = AS.regenerate(scan=True)
    assert r["ok"] and os.path.exists(AS.OUT) and r["model_chars"] > 0
    t = open(AS.OUT, encoding="utf-8").read()
    assert t.startswith("# Структура папок, которую видит ИИ") and "```text" in t
    assert "Документы/Письма" in t and "Фото Google" in t and "Лето" in t and "только для сведения" in t, t[:1500]
    assert "00_Разобрать" in t and "⏳" in t, "неразобранная папка помечается"
    assert "ДРУГИЕ ХРАНИЛИЩА НА КОМПЬЮТЕРЕ" in t
    assert AS.ensure_fresh() is False
    # индекс изменился → файл пересоздаётся сам
    time.sleep(0.05)
    ROWS.append(dict(ROWS[0], key="drive:file:777", id="777", name="новое.docx", folder="/Документы/Новая папка"))
    VECS.append(vec(0, .05))
    write_index()
    assert AS.ensure_fresh() is True
    assert "Новая папка" in open(AS.OUT, encoding="utf-8").read()
    ROWS.pop(); VECS.pop(); write_index()


@case
def structure_view_nodes_marks_and_search_data():
    v = AS.view()
    by = {n["path"]: n for n in v["nodes"]}
    p = MO + "/Документы/Письма"
    assert by[p]["files"] == 9 and by[p]["direct"] == 9 and not by[p]["unsorted"] and by[p]["in_model"], by[p]
    q = MO + "/Документы/00_Разобрать"
    assert by[q]["unsorted"] and by[q]["direct"] == 14 and not by[q]["in_model"], by[q]
    assert by[MO + "/Документы"]["pending"] == 14 and by[MO]["files"] >= 14
    assert by["Хранилище: Фото Google/2024/Лето"]["files"] == 2 and by["Хранилище: Фото Google"]["kind"] == "storage"
    assert any(s["name"] == "Фото Google" for s in v["storages"]) and v["download"].endswith("/structure/download")
    assert v["model_chars"] > 100 and v["generated"]
    ST.update(ST.load()[0]["id"], {"enabled": False})
    assert not AS.view()["nodes"][0]["path"].startswith("zzz")
    assert "Фото Google" not in AS.text(), "выключенное хранилище в тексте для модели не нужно"
    ST.update(ST.load()[0]["id"], {"enabled": True})


@case
def structure_model_text_matches_step8_full_tree():
    import step8_decide as S8
    rows = common.load_index()
    info, _ = S8.folder_tree(rows)
    assert AS.text().startswith(S8.compact_lines(info.keys(), info, {})[:200])


# ================= уроки → правила =================
RULES = "# Правила\n\nОсновной текст.\n"
LESSONS = [{"id": "a", "on": True, "kind": "cap", "count": 5, "msg": "m1", "ai": "Не клади в «А»: такие файлы переносят в «Б».", "examples": ["x.docx"]},
           {"id": "b", "on": False, "kind": "hint", "count": 3, "msg": "m2", "ai": "ВЫКЛЮЧЕННОЕ"},
           {"id": "c", "on": True, "kind": "replace", "count": 2, "msg": "m3", "ai": "Тип «Рапорт» исправляют на «Прошение»."}]


@case
def lessons_embed_replaces_not_duplicates():
    t1 = lessons.embed(RULES, LESSONS, today="16.12.2026")
    assert "## Выученное из ваших правок" in t1 and "Не клади в «А»" in t1 and "ВЫКЛЮЧЕННОЕ" not in t1 and t1.startswith(RULES.strip())
    assert "(5 раз). Например: x.docx" in t1 and "(2 раза)" in t1
    lessons_2 = [dict(LESSONS[0], ai="Новый текст урока.")] + LESSONS[1:]
    t2 = lessons.embed(t1, lessons_2, today="17.12.2026")
    assert t2.count(lessons.EMB_BEGIN) == 1 and "Новый текст урока." in t2 and "Не клади в «А»" not in t2 and "17.12.2026" in t2
    try:
        lessons.embed(RULES, [LESSONS[1]])
        assert False
    except ValueError as e:
        assert "нет включённых" in str(e)


@case
def lessons_embed_draft_based_on_existing_draft_and_prompt_block_skip():
    live = os.path.join(TMP, "rules_live.md")
    draft = os.path.join(TMP, "draft", "archivist_rules.md")
    r = lessons.embed_draft(RULES, draft, LESSONS, today="16.12.2026")
    assert r["based_on"] == "действующих правил" and r["lines"] == 2
    assert open(draft, encoding="utf-8").read().count("## Выученное") == 1
    open(draft, "w", encoding="utf-8").write(RULES + "\nМоя правка черновика.\n")
    r = lessons.embed_draft(RULES, draft, LESSONS)
    assert r["based_on"] == "уже лежавшего черновика" and "Моя правка черновика." in r["text"] and r["text"].count(lessons.EMB_BEGIN) == 1
    # уроки уже в правилах → в промпт второй раз не добавляются
    open(os.path.join(DATA_DIR, "learned_rules.json"), "w", encoding="utf-8").write(json.dumps(LESSONS, ensure_ascii=False))
    assert "Не клади в «А»" in lessons.prompt_block()
    open(live, "w", encoding="utf-8").write(r["text"])
    assert lessons.embedded_in_rules(live) and not lessons.embedded_in_rules(os.path.join(TMP, "нет.md"))
    saved = lessons.RULES_FILE
    lessons.RULES_FILE = live
    try:
        assert lessons.prompt_block(skip_if_embedded=True) == "" and "Не клади" in lessons.prompt_block()
    finally:
        lessons.RULES_FILE = saved


print("OK: %d проверок" % len(OK))
for n in OK:
    print("  ✓ " + n)
