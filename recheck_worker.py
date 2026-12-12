"""Повторный разбор отдельных файлов по просьбе из таблицы одобрения (кнопка «Разобрать заново»).

Берёт ключи по одному из DATA/recheck_queue.txt и вызывает
  step8_decide.py --keys <временный файл> --out decide_recheck
с FULL_TREE=1, NUM_CTX=49152, LLM_MODEL=gemma4:26b-a4b. Ответ попадает в DATA/decide_recheck.jsonl,
таблица показывает его в строке как вариант «повтор».
Пока Ollama занята конвейером (есть DATA/pipeline.lock или в pipeline.log идёт этап decide/second/review/verify,
ещё не отмеченный в pipeline_state.json как сделанный), воркер ждёт и проверяет раз в минуту.
Запускается сервером compare_server.py один раз в фоне; второй экземпляр сразу выходит (DATA/recheck_worker.pid).
Состояние для страницы: DATA/recheck_status.json.
"""
import ctypes, json, os, re, subprocess, sys, tempfile, time
from common import DATA

HERE = os.path.dirname(os.path.abspath(__file__))
QUEUE = os.path.join(DATA, "recheck_queue.txt")
OUT = os.path.join(DATA, "decide_recheck.jsonl")
PREV = os.path.join(DATA, "decide_recheck_prev.jsonl")
PID = os.path.join(DATA, "recheck_worker.pid")
STATUS = os.path.join(DATA, "recheck_status.json")
LOG = os.path.join(DATA, "recheck_worker.log")
BUSY_STAGES = {"decide", "second", "review", "verify"}
ENV = {**os.environ, "FULL_TREE": "1", "NUM_CTX": "49152", "LLM_MODEL": "gemma4:26b-a4b", "PYTHONIOENCODING": "utf-8"}
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def log(msg):
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")


def status(state, key="", note=""):
    json.dump({"state": state, "key": key, "note": note, "time": time.strftime("%d.%m %H:%M")},
              open(STATUS, "w", encoding="utf-8"), ensure_ascii=False)


def alive(pid):
    k = ctypes.windll.kernel32
    h = k.OpenProcess(0x1000, False, pid)
    if not h:
        return False
    code = ctypes.c_ulong()
    ok = k.GetExitCodeProcess(h, ctypes.byref(code))
    k.CloseHandle(h)
    return bool(ok) and code.value == 259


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


def pipeline_busy():
    """Причина ожидания или пустая строка."""
    if private_busy():
        return "идёт частный разбор"
    if os.path.exists(os.path.join(DATA, "pipeline.lock")):
        return "идёт конвейер (pipeline.lock)"
    try:
        stages = re.findall(r"== этап (\w+)", open(os.path.join(DATA, "pipeline.log"), encoding="utf-8").read())
    except OSError:
        return ""
    if not stages or stages[-1] not in BUSY_STAGES:
        return ""
    try:
        st = json.load(open(os.path.join(DATA, "pipeline_state.json"), encoding="utf-8"))
    except (OSError, ValueError):
        st = {}
    return "" if st.get(stages[-1]) in ("done", "failed") else f"видеокарта занята конвейером (этап {stages[-1]})"


def queue():
    try:
        return [l.strip() for l in open(QUEUE, encoding="utf-8") if l.strip()]
    except OSError:
        return []


def drop(key):
    q = [x for x in queue() if x != key]
    tmp = QUEUE + ".tmp"
    open(tmp, "w", encoding="utf-8").write("".join(x + "\n" for x in q))
    os.replace(tmp, QUEUE)


def set_aside(key):
    """step8 пропускает ключи, уже разобранные в --out: прежний ответ по этому ключу переносим в decide_recheck_prev.jsonl."""
    if not os.path.exists(OUT):
        return
    keep, old = [], []
    for l in open(OUT, encoding="utf-8"):
        try:
            (old if json.loads(l).get("key") == key else keep).append(l)
        except ValueError:
            keep.append(l)
    if old:
        open(PREV, "a", encoding="utf-8").writelines(old)
        open(OUT + ".tmp", "w", encoding="utf-8").writelines(keep)
        os.replace(OUT + ".tmp", OUT)


def run(key):
    set_aside(key)
    fd, kf = tempfile.mkstemp(prefix="recheck_", suffix=".txt", dir=DATA)
    os.write(fd, (key + "\n").encode("utf-8"))
    os.close(fd)
    try:
        with open(LOG, "a", encoding="utf-8") as lf:
            p = subprocess.run([sys.executable, os.path.join(HERE, "step8_decide.py"), "--keys", kf, "--out", "decide_recheck"],
                               cwd=HERE, env=ENV, stdout=lf, stderr=subprocess.STDOUT, creationflags=NOWIN, timeout=3600)
        return p.returncode
    finally:
        os.remove(kf)


def main():
    try:
        if alive(int(open(PID).read().strip())):
            return  # уже работает
    except (OSError, ValueError):
        pass
    open(PID, "w").write(str(os.getpid()))
    log("воркер запущен")
    status("свободен")
    while True:
        q = queue()
        if not q:
            status("свободен")
            time.sleep(15)
            continue
        why = pipeline_busy()
        if why:
            status("ждёт", q[0], why + "; проверка раз в минуту")
            time.sleep(60)
            continue
        key = q[0]
        status("разбирает", key)
        log("разбор " + key)
        try:
            code = run(key)
            log(f"готово {key}, код {code}")
        except Exception as e:
            log(f"ошибка {key}: {type(e).__name__}: {e}")
        drop(key)
        status("свободен")


if __name__ == "__main__":
    main()
