"""Haiku по подписке Claude из программы: запуск `claude -p` (Claude Code CLI) без инструментов, один ход на партию.

Так дешевле всего: системный промпт = сжатые правила (prompts/rules_compact.md + верх дерева), в запросе – партия файлов,
в ответе – по строке JSON на файл. CLI возвращает и расход токенов (usage), он пишется в DATA/haiku_usage.jsonl.

  import haiku_runner as HR
  answers, usage = HR.run(blocks)        # blocks – тексты заданий «=== ФАЙЛ key=… ===» (см. haiku_trial.py / inbox)
  python haiku_runner.py test            – проверка на одном вымышленном файле (сколько токенов уходит на служебное)
"""
import datetime, json, os, re, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL = os.environ.get("ARH_HAIKU_MODEL", "haiku")
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def claude_exe():
    return os.environ.get("ARH_CLAUDE") or shutil.which("claude") or os.path.expanduser(r"~\.local\bin\claude.exe")


def header(extra=""):
    rules = open(os.path.join(HERE, "prompts", "rules_compact.md"), encoding="utf-8").read()
    try:
        import lessons
        les = lessons.prompt_block()
    except Exception:
        les = ""
    fmt = ('ФОРМАТ ОТВЕТА: только строки JSON, по одной на файл, без пояснений и без ```:\n'
           '{"key":"…","facts":{"author":"…","addressee":"…","owner":"…","direction":"Исх|Вх|внутренний","doc_type":"…",'
           '"date":"…","number":"…","subject":"…","temple":"…"},"new_name":"…","target_folder":"…","new_folder":false,'
           '"confidence_pct":0,"why":"до 200 знаков","doubts":["…"]}')
    return "\n\n".join(x for x in (rules, les, extra, fmt) if x)


def run(blocks, sys_extra="", model=None, timeout=900, log_dir=None):
    exe = claude_exe()
    if not exe or not os.path.exists(exe):
        raise RuntimeError("Claude Code (claude.exe) не найден – Haiku недоступна")
    tmp = tempfile.mkdtemp(prefix="arh_haiku_")
    sp = os.path.join(tmp, "system.md")
    open(sp, "w", encoding="utf-8").write(header(sys_extra))
    prompt = "\n\n".join(blocks) + "\n\nОтветь строками JSON по формату, по одной на каждый файл выше."
    cmd = [exe, "-p", "--model", model or MODEL, "--system-prompt-file", sp, "--tools", "", "--strict-mcp-config",
           "--output-format", "json", "--no-session-persistence", "--disable-slash-commands"]
    t0 = datetime.datetime.now()
    p = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                       cwd=tmp, creationflags=NOWIN)
    shutil.rmtree(tmp, ignore_errors=True)
    if p.returncode != 0:
        raise RuntimeError("claude -p: " + (p.stderr or p.stdout)[-400:])
    out = json.loads(p.stdout)
    text = out.get("result") or ""
    answers = {}
    for line in text.splitlines():
        line = line.strip().strip("`")
        if not line.startswith("{"):
            continue
        try:
            j = json.loads(line)
            if j.get("key"):
                answers[j["key"]] = j
        except ValueError:
            continue
    u = out.get("usage") or {}
    usage = {"ts": t0.isoformat(timespec="seconds"), "files": len(blocks), "answered": len(answers), "model": model or MODEL,
             "input": u.get("input_tokens", 0), "cache_create": u.get("cache_creation_input_tokens", 0),
             "cache_read": u.get("cache_read_input_tokens", 0), "output": u.get("output_tokens", 0),
             "cost_usd": out.get("total_cost_usd"), "sec": round((datetime.datetime.now() - t0).total_seconds(), 1)}
    usage["total"] = usage["input"] + usage["cache_create"] + usage["cache_read"] + usage["output"]
    if log_dir:
        with open(os.path.join(log_dir, "haiku_usage.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps(usage, ensure_ascii=False) + "\n")
    return answers, usage


def block(key, where, text, siblings=(), cands=(), branch=""):
    return (f"=== ФАЙЛ key={key} ===\nСейчас: {where}\nРядом лежат: {'; '.join(siblings) or '—'}\n"
            f"Кандидаты папок: {'; '.join(cands) or '—'}\n" + (f"Ветка дерева:\n{branch}\n" if branch else "") +
            f"--- ТЕКСТ (начало) ---\n{(text or '')[:2500]}\n")


if __name__ == "__main__":
    if sys.argv[1:] == ["test"]:
        b = block("test:1", "Основной архив/Документы/00_Разобрать/рапорт.docx",
                  "Основной архив\nИсх. № 209 от 03.10.2026\nЕго Высокопреосвященству\nРАПОРТ\n"
                  "Докладываю о деятельности за сентябрь 2026 года.\nКоординатор молодежного отдела И. И. Иванов",
                  cands=["Документы/Отчеты и планы по работе/Рапорты за период/2026"])
        a, u = run([b])
        print(json.dumps(a, ensure_ascii=False, indent=1))
        print(json.dumps(u, ensure_ascii=False))
    else:
        print(__doc__)
