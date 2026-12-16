"""Тесты плановой обработки (scheduled_pass.py) на вымышленных данных во временной папке.

Настоящие данные и Диск не затрагиваются: ARH_DATA_DIR и ARH_MOUNT указывают во временную папку, Ollama и schtasks не вызываются
(подменяются), процессы python и ollama не трогаются. Запуск: python -X utf8 tests_schedule.py
"""
import datetime, io, json, os, subprocess, sys, tempfile, time

TMP = tempfile.mkdtemp(prefix="arh_sched_test_")
import atexit, shutil
atexit.register(shutil.rmtree, TMP, ignore_errors=True)  # временные данные теста не копятся
DATA_DIR = os.path.join(TMP, "sandbox", "data")
MOUNT_DIR = os.path.join(TMP, "sandbox", "mount")
os.makedirs(DATA_DIR)
os.makedirs(os.path.join(DATA_DIR, "text"))
for d in ("Основной архив/Документы/00_Разобрать", "Основной архив/Документы/Письма", "Проект"):
    os.makedirs(os.path.join(MOUNT_DIR, *d.split("/")))
open(os.path.join(TMP, "sandbox", "_ПЕСОЧНИЦА_АРХИВАРИУСА.txt"), "w").write("тест")  # app_api: SANDBOX = True
os.environ.update(ARH_DATA_DIR=DATA_DIR, ARH_MOUNT=MOUNT_DIR, ARH_NO_WORKER="1", FULL_TREE="0", PYTHONIOENCODING="utf-8")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import common
import scheduled_pass as SP

assert os.path.normcase(SP.DATA) == os.path.normcase(DATA_DIR), "тесты должны работать только на временных данных"

NOW = datetime.datetime(2026, 12, 16, 12, 0, 0)
CUR = common.rules_version()
OLD_TS = "2026-10-01T10:00:00"        # 76 дней назад
NEW_TS = "2026-12-10T10:00:00"        # 6 дней назад
MO = "Основной архив"
OK = []


def case(f):
    f()
    OK.append(f.__name__)
    return f


def w(name, lines):
    with open(os.path.join(DATA_DIR, name), "w", encoding="utf-8") as f:
        for l in lines:
            f.write((l if isinstance(l, str) else json.dumps(l, ensure_ascii=False)) + "\n")


def row(i, name, folder, root=MO, mime="application/pdf", modified="2026-01-01 10:00"):
    return {"key": "drive:file:%s" % i, "id": str(i), "root": root, "folder": folder, "name": name, "mime": mime, "size": "10",
            "modified": modified, "md5": "", "local": ""}


def final(folder="Документы/Письма", conf="high"):
    return {"belongs_to": "Основной архив", "doc_type": "Письмо", "target_folder": folder, "new_folder": "", "confidence": conf}


def rec(i, ts=None, ver=None, bad=None, agree=True, conf="high", folder="Документы/Письма"):
    r = {"key": "drive:file:%s" % i, "name": "f%s" % i, "final": final(folder, conf), "bad_final": bad or [], "agree": agree, "auto": 1}
    if ts:
        r["ts"] = ts
    if ver is not None:
        r["rules_ver"] = ver
    return r


def k(i):
    return "drive:file:%s" % i


def fixture():
    """Индекс: 1 новый в «Разобрать»; 2 новый в устроенной папке с текстом; 3 ярлык; 4 чужой корень; 5 решён человеком; 6 решён живым действием;
    7 отменённое решение (undo) в «Разобрать»; 8 возврат (back); 9 замечания проверок; 10 только мягкое замечание; 11 модели не согласны;
    12 старое решение с ts; 13 решение без ts и rules_ver; 14 перепроверен по нынешним правилам; 15 свежее решение; 16 сверка «нужен человек»."""
    rows = [row(1, "новый.docx", "/Документы/00_Разобрать"), row(2, "письмо.docx", "/Документы/Письма"),
            row(3, "ярлык.lnk", "/Документы/00_Разобрать", mime="application/vnd.google-apps.shortcut"),
            row(4, "чужой.docx", "/", root="Проект"), row(5, "решён.docx", "/Документы/00_Разобрать"),
            row(6, "перенесён.docx", "/Документы/00_Разобрать"), row(7, "отмена.docx", "/Документы/00_Разобрать"),
            row(8, "возврат.docx", "/Документы/00_Разобрать")]
    for i in range(9, 17):
        rows.append(row(i, "r%d.docx" % i, "/Документы/Письма"))
    rows.append(row(1, "новый.docx", "/Документы/00_Разобрать"))  # дубль строки индекса
    with open(os.path.join(DATA_DIR, "index.csv"), "w", encoding="utf-8-sig", newline="") as f:
        import csv
        wr = csv.DictWriter(f, fieldnames=list(rows[0]))
        wr.writeheader()
        wr.writerows(rows)
    open(os.path.join(DATA_DIR, "text", "2.txt"), "w", encoding="utf-8").write("Исх. № 1")
    w("proposals.csv", ["key,unsorted,root,neighbors,cands"])
    w("decisions.jsonl", [{"key": k(5), "decision": "move", "to": "x"}, {"key": k(7), "decision": "move", "to": "x"}, {"key": k(7), "decision": "undo"}])
    w("live_actions.jsonl", [{"ts": "2026-12-09T10:00:00", "key": k(6), "op": "move"}, {"ts": "2026-12-09T10:00:00", "key": k(8), "op": "move"},
                             {"ts": "2026-12-09T11:00:00", "key": k(8), "op": "back"}])
    w("decide.jsonl", [rec(5), rec(6), rec(7), rec(8),
                       rec(9, NEW_TS, CUR, bad=["целевая папка не существует"]),
                       rec(10, NEW_TS, CUR, bad=["дата без цитаты"]),
                       rec(11, NEW_TS, CUR, agree=False),
                       rec(12, OLD_TS, CUR),
                       rec(13),
                       rec(15, NEW_TS, CUR),
                       rec(16, NEW_TS, CUR)])
    w("decide_sched.jsonl", [rec(14, NEW_TS, CUR, agree=False), {"key": k(2), "error": "Timeout"}])
    w("review.jsonl", [{"key": k(16), "verdict": "human", "note": "?"}])
    for n in ("scheduled_pass_state.json", "scheduled_pass.log"):
        try:
            os.remove(os.path.join(DATA_DIR, n))
        except OSError:
            pass


def cfg(**kw):
    c = dict(SP.DEFAULTS, folder=MO)
    c.update(kw)
    return c


def keys(**kw):
    return set(SP.build_queue(cfg(**kw), now=NOW)["keys"])


SP.busy_reason = lambda: ""        # не обращаться к списку процессов и Ollama
SP.unload_models = lambda: 0
SP.lower_priority = lambda: None
fixture()


@case
def rules_version_stable_and_hash():
    import hashlib
    a = common.rules_version()
    assert a == common.rules_version() and len(a) == 8 and int(a, 16) >= 0
    h = hashlib.sha1()
    here = os.path.dirname(os.path.abspath(common.__file__))
    for f in (os.path.join(here, "archivist_rules.md"), os.path.join(here, "prompts", "rules_compact.md")):
        h.update(open(f, "rb").read().replace(b"\r\n", b"\n"))
    assert a == h.hexdigest()[:8]


@case
def queue_new_only_unsorted_on_whole_disk():
    q = keys()
    assert k(1) in q                      # новый в «Разобрать»
    assert k(2) not in q                  # устроенная папка при выборе всего диска не трогается
    assert k(3) not in q and k(4) not in q  # ярлык и чужой корень


@case
def queue_explicit_folder_takes_all_with_text():
    q = keys(folder=MO + "/Документы/Письма")
    assert k(2) in q                      # конкретная папка: файл с текстом, хотя решения нет (строка с ошибкой не в счёт)
    assert k(1) not in q                  # вне выбранной папки


@case
def queue_excludes_human_decisions():
    q = keys(redo_on_new_rules=True, redo_after_days=7)
    assert k(5) not in q and k(6) not in q     # решение человека и живое действие
    assert k(7) in q                           # решение отменено (undo) – снова ждёт
    assert k(8) in q                           # перенос возвращён (back)


@case
def queue_flagged():
    q = SP.build_queue(cfg(), now=NOW)
    ks = set(q["keys"])
    assert k(9) in ks and k(11) in ks and k(16) in ks
    assert k(10) not in ks                     # мягкое замечание «без цитаты» – не проблема
    assert k(14) not in ks                     # перепроверен по нынешним правилам: больше не в очереди
    assert k(15) not in ks and k(12) not in ks  # ни замечаний, ни повтора
    why = {it["key"]: it["reasons"] for it in q["items"]}
    assert any("замечания" in x for x in why[k(9)]) and any("не согласны" in x for x in why[k(11)])


@case
def queue_old_by_days_and_rules():
    assert k(12) in keys(redo_after_days=28)             # решению 76 дней
    assert k(15) not in keys(redo_after_days=28)         # 6 дней
    assert k(12) not in keys()                           # по умолчанию повтор выключен
    q = keys(redo_on_new_rules=True)
    assert k(13) in q                                    # записи без rules_ver – «старая редакция»
    assert k(15) not in q and k(12) not in q             # редакция совпадает
    assert k(14) not in q                                # «план» с нынешней редакцией
    # запись без ts: по давности не берётся, по правилам – да
    assert k(13) not in keys(redo_after_days=1) and k(13) in keys(redo_on_new_rules=True)


@case
def queue_other_rules_ver_is_old():
    w("decide.jsonl", [rec(15, NEW_TS, "deadbeef")])
    try:
        assert k(15) in keys(redo_on_new_rules=True) and k(15) not in keys()
    finally:
        fixture()


@case
def queue_no_duplicates_and_counts():
    q = SP.build_queue(cfg(redo_on_new_rules=True, redo_after_days=28), now=NOW)
    assert len(q["keys"]) == len(set(q["keys"])) == q["total"]
    assert q["new"] + q["flagged"] + q["old"] == q["total"]
    assert q["human_skipped"] >= 2


@case
def queue_priority_order():
    kw = dict(redo_on_new_rules=True, redo_after_days=28)
    first = {p: SP.build_queue(cfg(priority=p, **kw), now=NOW)["items"][0]["main"] for p in SP.PRIORITIES}
    assert first["проблемные сначала"] == "flagged" and first["новые сначала"] == "new" and first["старые сначала"] == "old"


@case
def validate_ok_and_normalizes():
    s = SP.validate({"budget_minutes": "120", "start_time": "3:05", "every_days": 3, "redo_after_days": 28, "redo_on_new_rules": True,
                     "priority": "новые сначала", "model": "qwen3.8:27b", "folder": MO + "\\Документы\\Письма", "enabled": True, "лишнее": 1})
    assert s["budget_minutes"] == 120 and s["start_time"] == "03:05" and s["every_days"] == 3 and s["folder"] == MO + "/Документы/Письма"
    assert "лишнее" not in s
    # путь из окна выбора папки (на компьютере, внутри Диска) превращается в путь архива
    s = SP.validate({"folder": os.path.join(MOUNT_DIR, "Основной архив", "Документы", "00_Разобрать")})
    assert s["folder"] == MO + "/Документы/00_Разобрать"


def bad(j, word):
    try:
        SP.validate(j)
    except ValueError as e:
        assert word in str(e), str(e)
        return
    raise AssertionError("ожидалась ошибка: %r" % (j,))


@case
def validate_rejects_bad_values():
    bad({"budget_minutes": 0}, "от 5")
    bad({"budget_minutes": 5000}, "до 720")
    bad({"budget_minutes": "abc"}, "число")
    bad({"budget_minutes": 1.5}, "целое")
    bad({"budget_minutes": True}, "число")
    bad({"every_days": 15}, "до 14")
    bad({"every_days": -1}, "от 0")
    bad({"redo_after_days": -3}, "от 0")
    bad({"start_time": "25:00"}, "ЧЧ:ММ")
    bad({"start_time": "2pm"}, "ЧЧ:ММ")
    bad({"priority": "как попало"}, "порядок")
    bad({"enabled": "да"}, "да")
    bad({"model": "x; rm -rf /"}, "модели")


@case
def validate_folder_is_confined():
    bad({"folder": "C:\\Windows\\System32"}, "на Google Диске")
    bad({"folder": os.path.join(TMP, "вне")}, "на Google Диске")
    bad({"folder": MO + "/../../Windows"}, "недопустимые")
    bad({"folder": "Несуществующий диск/Папка"}, "нет такого диска")
    bad({"folder": MO + "/a|b"}, "недопустимые")
    assert SP.normalize_folder("Проект") == "Проект"
    assert SP.normalize_folder("") == SP.main_root()


@case
def settings_roundtrip_keeps_other_keys():
    w("app_settings.json", [json.dumps({"main_root": MO, "theme": "dark"}, ensure_ascii=False, indent=1)])
    s = SP.save_schedule({"budget_minutes": 60, "enabled": True})
    st = json.load(open(os.path.join(DATA_DIR, "app_settings.json"), encoding="utf-8"))
    assert st["theme"] == "dark" and st["schedule"]["budget_minutes"] == 60 and st["schedule"]["enabled"] is True
    assert SP.load_schedule()["folder"] == MO and s["folder"] == MO       # папка по умолчанию – main_root
    st["schedule"]["budget_minutes"] = "мусор"                            # испорченное значение не ломает загрузку
    w("app_settings.json", [json.dumps(st, ensure_ascii=False)])
    assert SP.load_schedule()["budget_minutes"] == 90
    os.remove(os.path.join(DATA_DIR, "app_settings.json"))


@case
def estimate_uses_history_then_logs():
    q = {"total": 500}
    w("scheduled_pass_state.json", [json.dumps({"history": [{"seconds": 3000, "processed": 100}, {"seconds": 1000, "processed": 20}]})])
    e = SP.estimate(q, 90)
    assert e["sec_per_file"] == round(4000 / 120, 1) and e["speed_source"] == "по прошлым запускам"
    assert e["fits"] == int((90 * 60 - SP.STARTUP_SEC) / (4000 / 120))
    os.remove(os.path.join(DATA_DIR, "scheduled_pass_state.json"))
    open(os.path.join(DATA_DIR, "decide_x.log"), "w", encoding="utf-8").write("10/50  30 с/файл\n20/50  28 с/файл\n")
    e = SP.estimate(q, 90)
    assert e["sec_per_file"] == 28 and "decide_x.log" in e["speed_source"]
    os.remove(os.path.join(DATA_DIR, "decide_x.log"))
    e = SP.estimate({"total": 3}, 90)
    assert e["fits"] == 3 and e["sec_per_file"] == SP.DEFAULT_SEC_PER_FILE      # не больше очереди; умолчание без данных


@case
def dry_run_prints_and_changes_nothing():
    before = sorted(os.listdir(DATA_DIR))
    buf = io.StringIO()
    res = SP.run(minutes=90, dry_run=True, out=buf)
    text = buf.getvalue()
    assert "сухой режим" in text and "В очереди:" in text and "успеет около" in text, text
    assert res["queue_total"] > 0
    assert sorted(os.listdir(DATA_DIR)) == before     # ни состояния, ни ответов, ни pid
    assert not os.path.exists(os.path.join(DATA_DIR, "decide_sched.jsonl.tmp"))


@case
def schtasks_command_is_built_right():
    c = cfg(enabled=True, every_days=2, start_time="03:30")
    a = SP.schtasks_create_args(c)
    assert a[:2] == ["schtasks", "/Create"] and a[a.index("/TN") + 1] == "Arhivarius scheduled pass"
    assert a[a.index("/SC") + 1] == "DAILY" and a[a.index("/MO") + 1] == "2" and a[a.index("/ST") + 1] == "03:30"
    assert "/RL" in a and a[a.index("/RL") + 1] == "LIMITED" and "/F" in a
    assert "/RU" not in a and "/RP" not in a and "/IT" not in a        # без пароля и администратора: только когда пользователь вошёл
    tr = a[a.index("/TR") + 1]
    assert "pythonw" in tr.lower() or "python" in tr.lower()
    assert "-X utf8" in tr and "scheduled_pass.py" in tr and tr.rstrip().endswith("run")
    assert len(tr) <= 261
    d = SP.register(c, dry_run=True)
    assert d["dry_run"] and d["command"].startswith("schtasks /Create")
    assert SP.unregister(dry_run=True)["command"] == 'schtasks /Delete /TN "Arhivarius scheduled pass" /F'
    try:
        SP.schtasks_create_args(cfg(every_days=0))
        raise AssertionError("every_days=0 не должен создавать задачу")
    except ValueError:
        pass


@case
def schtasks_long_path_refused_and_runner_used():
    old = SP.HERE
    SP.HERE = "C:\\" + "очень_длинная_папка\\" * 20
    try:
        try:
            SP.schtasks_create_args(cfg(every_days=1))
            raise AssertionError("длинный путь должен отклоняться")
        except ValueError as e:
            assert "261" in str(e)
    finally:
        SP.HERE = old

    calls = []

    class R:
        returncode, stdout, stderr = 0, "УСПЕХ".encode("utf-8"), b""
    r = SP.register(cfg(every_days=1), runner=lambda args, **kw: calls.append(args) or R())
    assert r["ok"] and calls and calls[0][1] == "/Create"
    r = SP.unregister(runner=lambda args, **kw: calls.append(args) or R())
    assert r["ok"] and calls[1][1] == "/Delete"
    assert SP.task_info(runner=lambda args, **kw: R())["registered"] is True


# ---------- запуск: подставной step8 ----------
class FakeProc:
    """Подставной дочерний процесс: дописывает ответы в decide_sched.jsonl и завершается."""
    def __init__(self, cmd, n=3, tail="", stop=False, rc=0, **kw):
        self.cmd, self.rc, self._polls, self.returncode = cmd, rc, 0, None
        self.stop = stop
        keys_file = cmd[cmd.index("--keys") + 1]
        self.keys = [l.strip() for l in open(keys_file, encoding="utf-8") if l.strip()][:n]
        with open(os.path.join(DATA_DIR, "decide_sched.jsonl"), "a", encoding="utf-8") as f:
            for key in self.keys:
                f.write(json.dumps({"key": key, "final": final(), "ts": "2026-12-16T12:00:01", "rules_ver": CUR}, ensure_ascii=False) + "\n")
        kw["stdout"].write(tail)
        kw["stdout"].flush()

    def poll(self):
        self._polls += 1
        if self.stop and self._polls == 1:
            SP.request_stop()
        if self._polls >= 2:
            self.returncode = self.rc
        return self.returncode

    def wait(self, timeout=None):
        return self.returncode

    def terminate(self):
        self.returncode = 1


def run_fake(**kw):
    orig = SP.subprocess.Popen, SP.time.sleep
    seen = {}
    SP.subprocess.Popen = lambda cmd, **k2: seen.setdefault("p", FakeProc(cmd, **{**kw, **k2}))
    SP.time.sleep = lambda s: None
    try:
        res = SP.run(minutes=30, manual=True)
    finally:
        SP.subprocess.Popen, SP.time.sleep = orig
    return res, seen.get("p")


@case
def run_builds_step8_command_with_deadline():
    fixture()
    t0 = time.time()
    res, pr = run_fake(n=2, tail="[итог] разобрано 2 из 5, остановка: deadline\n")
    cmd = pr.cmd
    assert "step8_decide.py" in cmd[1] and cmd[cmd.index("--out") + 1] == "decide_sched" and "--redo" in cmd
    dl = float(cmd[cmd.index("--deadline") + 1])
    assert abs((dl - t0) - 30 * 60) < 30                      # общий дедлайн = бюджет 30 минут
    assert cmd[cmd.index("--stop-file") + 1].endswith("scheduled_pass.STOP")
    assert res["reason"] == "время вышло" and res["processed"] == 2 and res["queue_left"] >= 0
    assert not os.path.exists(os.path.join(DATA_DIR, "scheduled_pass.pid"))          # pid снят
    st = json.load(open(os.path.join(DATA_DIR, "scheduled_pass_state.json"), encoding="utf-8"))
    assert st["reason"] == "время вышло" and st["running"] is False and st["history"][-1]["processed"] == 2
    assert not [f for f in os.listdir(DATA_DIR) if f.startswith("sched_") and f.endswith(".txt")]   # файл ключей удалён
    assert not os.path.exists(os.path.join(DATA_DIR, "decide.jsonl.tmp"))
    # decide.jsonl не тронут: ответы пишутся только в decide_sched.jsonl
    assert "ts" not in open(os.path.join(DATA_DIR, "decide.jsonl"), encoding="utf-8").read().split("\n")[0]


@case
def run_reason_queue_empty_stop_busy_off():
    fixture()
    res, _ = run_fake(n=999, tail="[итог] разобрано 3 из 3, остановка: очередь пуста\n")
    assert res["reason"] == "очередь пуста", res
    fixture()
    res, _ = run_fake(n=1, stop=True, tail="")
    assert res["reason"] == "остановлено вручную" and res["processed"] == 1, res
    assert not os.path.exists(SP.stop_flag())                                         # флаг снят после остановки
    fixture()
    res, _ = run_fake(n=0, tail="[итог] разобрано 0 из 3, остановка: errors\n", rc=0)
    assert res["reason"] == "ошибка" and "Ollama" in res["note"], res
    SP.busy_reason = lambda: "идёт конвейер (pipeline.lock)"
    try:
        res = SP.run(minutes=30, manual=True)
        assert res["reason"] == "занято" and "конвейер" in res["note"], res
        assert not os.path.exists(os.path.join(DATA_DIR, "scheduled_pass.pid"))
    finally:
        SP.busy_reason = lambda: ""
    res = SP.run(minutes=30)                      # запуск по расписанию при выключенном расписании
    assert res["reason"] == "выключено"
    SP.save_schedule({"enabled": True})
    fixture()
    w("index.csv", [])
    res = SP.run(minutes=30)
    assert res["reason"] == "очередь пуста"
    os.remove(os.path.join(DATA_DIR, "app_settings.json"))
    fixture()


@case
def second_instance_refused():
    open(os.path.join(DATA_DIR, "scheduled_pass.pid"), "w").write(str(os.getppid()))   # живой чужой процесс
    try:
        res = SP.run(minutes=30, manual=True)
        assert res["reason"] == "занято" and "уже идёт" in res["note"], res
    finally:
        os.remove(os.path.join(DATA_DIR, "scheduled_pass.pid"))


# ---------- step8_decide: --deadline, --stop-file, --redo, ts и rules_ver ----------
def run_step8(extra, n_keys=4):
    """Запуск main() step8_decide в этом же процессе с подставной моделью (без Ollama)."""
    import importlib
    S8 = importlib.import_module("step8_decide")
    fixture()
    kf = os.path.join(DATA_DIR, "keys_t.txt")
    open(kf, "w", encoding="utf-8").write("".join(k(i) + "\n" for i in (1, 1, 5, 7)[:n_keys]))  # с дублем
    calls = []

    def fake(r, text, neighbors, siblings, tree, folders, folder_files, proposed, cands=()):
        calls.append(r["key"])
        return {"first": {}, "final": final(), "bad_first": [], "bad_final": [], "agree": True, "auto": 1, "new_name": None}
    S8.decide_one, old_argv = fake, sys.argv
    S8.folder_desc = lambda: {}
    sys.argv = ["step8_decide.py", "--keys", kf, "--out", "decide_t", *extra]
    out = os.path.join(DATA_DIR, "decide_t.jsonl")
    try:
        os.remove(out)
    except OSError:
        pass
    buf, old_out = io.StringIO(), sys.stdout
    sys.stdout = buf
    try:
        S8.main()
    finally:
        sys.stdout, sys.argv = old_out, old_argv
    recs = [json.loads(l) for l in open(out, encoding="utf-8")] if os.path.exists(out) else []
    return calls, recs, buf.getvalue()


@case
def step8_writes_ts_and_rules_ver_and_dedupes():
    calls, recs, out = run_step8([])
    assert calls == [k(1), k(5), k(7)] and len(recs) == 3                 # дубль ключа не разбирается дважды
    assert all(r["rules_ver"] == CUR and len(r["ts"]) == 19 and r["ts"][4] == "-" and "T" in r["ts"] for r in recs)


@case
def step8_deadline_in_past_stops_before_first_file():
    calls, recs, out = run_step8(["--deadline", str(time.time() - 5)])
    assert calls == [] and recs == [] and "остановка: deadline" in out, out


@case
def step8_deadline_stops_between_files_without_breaking_record():
    S8 = sys.modules["step8_decide"]
    inner = S8.decide_one
    state = {"dl": time.time() + 3600}

    calls, recs, out = run_step8(["--deadline", str(state["dl"] + 0)])
    assert len(recs) == 3                                                   # времени хватило на всё
    # дедлайн наступает во время первого файла: файл дописан целиком, второй не начинается
    import importlib
    S8 = importlib.import_module("step8_decide")
    fixture()
    dl = time.time() + 2
    seen = []

    def slow(r, *a, **kw):
        seen.append(r["key"])
        time.sleep(2.2)
        return {"first": {}, "final": final(), "bad_first": [], "bad_final": [], "agree": True, "auto": 1, "new_name": None}
    S8.decide_one = slow
    kf = os.path.join(DATA_DIR, "keys_t.txt")
    open(kf, "w", encoding="utf-8").write(k(1) + "\n" + k(5) + "\n")
    sys.argv = ["step8_decide.py", "--keys", kf, "--out", "decide_t2", "--deadline", str(dl)]
    buf, old = io.StringIO(), sys.stdout
    sys.stdout = buf
    try:
        S8.main()
    finally:
        sys.stdout = old
    lines = open(os.path.join(DATA_DIR, "decide_t2.jsonl"), encoding="utf-8").read().splitlines()
    assert seen == [k(1)] and len(lines) == 1 and json.loads(lines[0])["key"] == k(1)   # запись целая, второй файл не начат
    assert "остановка: deadline" in buf.getvalue()


@case
def step8_stop_file_and_redo():
    fixture()
    stop = os.path.join(DATA_DIR, "t.STOP")
    open(stop, "w").write("1")
    calls, recs, out = run_step8(["--stop-file", stop])
    assert calls == [] and "остановка: stop" in out
    os.remove(stop)
    # --redo: ключ, уже разобранный в --out, разбирается заново, новая строка дописывается
    calls, recs, out = run_step8([], n_keys=1)
    S8 = sys.modules["step8_decide"]
    sys.argv = ["step8_decide.py", "--keys", os.path.join(DATA_DIR, "keys_t.txt"), "--out", "decide_t"]
    buf, old = io.StringIO(), sys.stdout
    sys.stdout = buf
    try:
        S8.main()
    finally:
        sys.stdout = old
    n_plain = len(open(os.path.join(DATA_DIR, "decide_t.jsonl"), encoding="utf-8").read().splitlines())
    assert n_plain == 1                                                      # без --redo повторно не берётся
    sys.argv += ["--redo"]
    sys.stdout = io.StringIO()
    try:
        S8.main()
    finally:
        sys.stdout = old
    assert len(open(os.path.join(DATA_DIR, "decide_t.jsonl"), encoding="utf-8").read().splitlines()) == 2


@case
def step8_five_errors_in_a_row_stop_scheduled_run():
    import importlib
    S8 = importlib.import_module("step8_decide")
    fixture()

    def boom(*a, **kw):
        raise RuntimeError("Ollama не отвечает")
    S8.decide_one = boom
    kf = os.path.join(DATA_DIR, "keys_t.txt")
    open(kf, "w", encoding="utf-8").write("".join(k(i) + "\n" for i in (1, 2, 5, 7, 8, 9, 10, 11)))
    sys.argv = ["step8_decide.py", "--keys", kf, "--out", "decide_t3", "--deadline", str(time.time() + 600)]
    buf, old = io.StringIO(), sys.stdout
    sys.stdout = buf
    try:
        S8.main()
    finally:
        sys.stdout = old
    n = len(open(os.path.join(DATA_DIR, "decide_t3.jsonl"), encoding="utf-8").read().splitlines())
    assert n == 5 and "остановка: errors" in buf.getvalue(), (n, buf.getvalue())


# ---------- compare_server: вариант «повтор» ----------
@case
def compare_server_merges_sched_into_recheck():
    import compare_server as C
    fixture()
    w("decide_recheck.jsonl", [dict(rec(2), ts="2026-11-01T10:00:00", name="кнопка"), dict(rec(12), ts="2026-12-15T10:00:00", name="кнопка")])
    w("decide_sched.jsonl", [dict(rec(2, "2026-12-10T10:00:00", CUR), name="план"), dict(rec(12, "2026-12-01T10:00:00", CUR), name="план"),
                             rec(14, "2026-12-16T10:00:00", CUR)])
    C._fcache.clear()
    a = C.recheck_answers()
    assert a[k(2)]["name"] == "план" and a[k(12)]["name"] == "кнопка" and k(14) in a   # побеждает более поздний ответ
    assert "decide_sched.jsonl" in [os.path.basename(x) for x in C.source_files()]


# ---------- API (песочница: ни модели, ни Windows) ----------
@case
def api_validation_and_sandbox_actions():
    fixture()
    import app_api as A
    assert A.SANDBOX is True
    info = A.schedule_info()
    assert info["settings"]["budget_minutes"] == 90 and info["queue"]["total"] > 0 and info["estimate"]["fits"] >= 0
    assert list(info["limits"]["every_days"]) == [0, 14] and "mount" in info and info["sandbox"] is True
    for payload, word in (({"budget_minutes": 1}, "от 5"), ({"every_days": 30}, "до 14"), ({"start_time": "99:99"}, "ЧЧ:ММ"),
                          ({"folder": "C:/Windows"}, "на Google Диске"), ({"priority": "?"}, "порядок")):
        try:
            A.schedule_save(payload)
            raise AssertionError("ожидалась ошибка " + word)
        except ValueError as e:
            assert word in str(e)
    assert not os.path.exists(os.path.join(DATA_DIR, "app_settings.json")) or "schedule" not in json.load(open(os.path.join(DATA_DIR, "app_settings.json"), encoding="utf-8"))
    r = A.schedule_save({"enabled": True, "every_days": 2, "start_time": "04:15", "budget_minutes": 60})
    assert r["ok"] and r["task"]["simulated"] and r["task"]["action"] == "register" and "/ST 04:15" in r["task"]["command"], r
    r = A.schedule_save({"enabled": False})
    assert r["task"]["action"] == "unregister" and r["task"]["simulated"]
    r = A.schedule_save({"enabled": True, "every_days": 0})
    assert r["task"]["action"] == "unregister"                                      # «только вручную»: задача не нужна
    r = A.schedule_save({"enabled": True, "every_days": 1}, remote=True)
    assert r["task"]["action"] == "skipped"                                         # из интернета задачу Windows не создаём
    e = A.schedule_estimate({"budget_minutes": 180})
    assert e["settings"]["budget_minutes"] == 180 and e["estimate"]["fits"] >= info["estimate"]["fits"]
    r = A.schedule_run({"minutes": 45})
    assert r["ok"] and r["simulated"] and r["minutes"] == 45                        # в песочнице модель не запускается
    try:
        A.schedule_run({"minutes": 1})
        raise AssertionError("минуты вне допустимых")
    except ValueError:
        pass
    try:
        A.schedule_run({"minutes": 30, "folder": "../../Windows"})
        raise AssertionError("папка вне Диска")
    except ValueError:
        pass
    assert A.schedule_stop()["ok"] is False                                         # ничего не идёт
    open(os.path.join(DATA_DIR, "scheduled_pass.pid"), "w").write(str(os.getppid()))
    try:
        r = A.schedule_stop()
        assert r["ok"] and os.path.exists(SP.stop_flag())                           # флаг STOP записан
    finally:
        os.remove(os.path.join(DATA_DIR, "scheduled_pass.pid"))
        os.remove(SP.stop_flag())


@case
def settings_post_cannot_overwrite_schedule():
    import app_api as A
    A.save_settings({"schedule": {"budget_minutes": 99999}, "theme": "dark"})
    s = json.load(open(os.path.join(DATA_DIR, "app_settings.json"), encoding="utf-8"))
    assert s["theme"] == "dark" and s["schedule"]["budget_minutes"] != 99999     # общий сохранитель настроек расписание не принимает


if __name__ == "__main__":
    print("OK: %d тестов (%s)" % (len(OK), ", ".join(OK)))
