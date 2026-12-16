"""Проверка обновлений «Архивариуса» по выпускам (Releases) на GitHub.

В настройках указывается репозиторий «владелец/имя». Раз в 6 часов программа спрашивает GitHub о последнем выпуске
(без входа и без отправки каких-либо данных о вас: обычный открытый запрос api.github.com) и, если версия новее,
показывает «Доступна версия …». Установщик выпуска скачивается и запускается только по нажатию кнопки.
"""
import json, os, re, sys, tempfile, time, urllib.error, urllib.request

from version import VERSION

try:
    from common import DATA
except Exception:  # отдельная программа без данных отдела
    DATA = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "Arhivarius")
CACHE = os.path.join(DATA, "update_check.json")
REPO_RE = re.compile(r"^[\w.-]+/[\w.-]+$")
DEFAULT_REPO = "Feoodor/arhivarius"  # пустая настройка – проверять здесь (в 2.0 пустая настройка выключала проверку совсем)


def vtuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", v or "")[:3]) or (0,)


def _fetch_page(repo):
    """Запасной путь без API: страница /releases/latest переадресует на тег, установщик назван по версии.
    API GitHub без входа даёт 60 запросов в час на адрес – в общей сети лимит кончается, и проверка молчала."""
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    op = urllib.request.build_opener(NoRedirect)
    req = urllib.request.Request(f"https://github.com/{repo}/releases/latest", headers={"User-Agent": "Arhivarius-update-check"})
    try:
        op.open(req, timeout=8)
        raise IOError("GitHub не сообщил последний выпуск")
    except urllib.error.HTTPError as e:
        loc = e.headers.get("Location", "")
    tag = loc.rstrip("/").rsplit("/", 1)[-1]
    if "/releases/tag/" not in loc or not tag:
        raise IOError("на GitHub нет выпусков")
    ver = ".".join(str(x) for x in vtuple(tag))
    base = f"https://github.com/{repo}/releases/download/{tag}/"
    return {"tag": tag, "name": tag, "page": loc, "notes": "", "published": "",
            "assets": [{"name": f"Arhivarius-{ver}-setup.exe", "url": base + f"Arhivarius-{ver}-setup.exe", "size": 0}]}


def _fetch(repo):
    req = urllib.request.Request(f"https://api.github.com/repos/{repo}/releases/latest",
                                 headers={"Accept": "application/vnd.github+json", "User-Agent": "Arhivarius-update-check"})
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            j = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code in (403, 429):  # лимит API – идём через обычную страницу
            return _fetch_page(repo)
        raise
    assets = [{"name": a["name"], "url": a["browser_download_url"], "size": a.get("size", 0)} for a in j.get("assets", [])]
    return {"tag": j.get("tag_name", ""), "name": j.get("name", ""), "page": j.get("html_url", ""), "notes": (j.get("body") or "")[:3000],
            "published": j.get("published_at", ""), "assets": assets}


def status(repo, force=False):
    repo = (repo or "").strip() or DEFAULT_REPO
    out = {"version": VERSION, "repo": repo, "frozen": bool(getattr(sys, "frozen", False)), "latest": None, "newer": False}
    if repo.lower() in ("-", "нет", "no", "off"):
        out["repo"] = ""
        return out
    if not REPO_RE.match(repo):
        out["error"] = "репозиторий пишется так: владелец/имя"
        return out
    c = {}
    try:
        c = json.load(open(CACHE, encoding="utf-8"))
    except (OSError, ValueError):
        pass
    if force or c.get("repo") != repo or time.time() - c.get("t", 0) > 6 * 3600:
        try:
            c = {"repo": repo, "t": time.time(), "latest": _fetch(repo)}
        except Exception as e:
            # после ошибки (нет сети, лимит GitHub) – повторить через 30 минут, а не через 6 часов
            c = {"repo": repo, "t": time.time() - 6 * 3600 + 1800, "latest": None, "error": f"{type(e).__name__}: {e}"[:200]}
        try:
            os.makedirs(os.path.dirname(CACHE), exist_ok=True)
            json.dump(c, open(CACHE, "w", encoding="utf-8"), ensure_ascii=False)
        except OSError:
            pass
    out["latest"], out["error"] = c.get("latest"), c.get("error")
    if out["latest"]:
        out["newer"] = vtuple(out["latest"]["tag"]) > vtuple(VERSION)
        out["installer"] = next((a for a in out["latest"]["assets"] if a["name"].lower().endswith("setup.exe")), None)
    return out


_dl = {"busy": False, "done": 0, "total": 0, "error": "", "file": "", "started": False}


def install(repo):
    """Скачать установщик последнего выпуска и запустить его (только по нажатию кнопки).
    В 2.0 не работало: проверка была выключена пустой настройкой, кнопка видна только в собранной программе,
    а запущенная программа держала свои файлы – установщик не мог их заменить. Теперь: скачивание в фоне с ходом,
    запуск установщика и выход программы через несколько секунд (установщик откроет новую версию сам)."""
    if _dl["busy"]:
        return {"ok": True, "note": "уже скачиваю", **_dl}
    st = status(repo, force=True)
    a = st.get("installer")
    if not (st.get("newer") and a and a["url"].startswith("https://github.com/")):
        return {"ok": False, "note": "нового установщика нет", "page": (st.get("latest") or {}).get("page", "")}
    if not st.get("frozen"):
        return {"ok": False, "note": "эта копия запущена из рабочей папки с исходным кодом – она обновляется вместе с папкой, установщик не нужен",
                "page": st["latest"]["page"]}
    import threading
    _dl.update(busy=True, done=0, total=a.get("size") or 0, error="", file="", started=False)

    def run():
        try:
            # 13.12: скачиваем в папку данных программы (обычно D:), а не во временную на C: – там часто нет места
            try:
                os.makedirs(os.path.join(DATA, "updates"), exist_ok=True)
                tmp = tempfile.mkdtemp(prefix="arh_update_", dir=os.path.join(DATA, "updates"))
            except OSError:
                tmp = tempfile.mkdtemp(prefix="arh_update_")
            dst = os.path.join(tmp, os.path.basename(a["name"]))
            req = urllib.request.Request(a["url"], headers={"User-Agent": "Arhivarius-update-check"})
            with urllib.request.urlopen(req, timeout=60) as r, open(dst, "wb") as f:
                _dl["total"] = int(r.headers.get("Content-Length") or _dl["total"] or 0)
                while True:
                    b = r.read(1 << 20)
                    if not b:
                        break
                    f.write(b)
                    _dl["done"] += len(b)
            if _dl["total"] and os.path.getsize(dst) != _dl["total"]:
                raise IOError("скачалось не полностью – попробуйте ещё раз")
            _dl["file"] = dst
            if os.name == "nt":
                os.startfile(dst)
                _dl["started"] = True
                time.sleep(4)
                os._exit(0)  # освободить файлы программы: установщик заменит их и запустит новую версию
        except Exception as e:
            _dl["error"] = f"{type(e).__name__}: {e}"[:200]
        finally:
            _dl["busy"] = False
    threading.Thread(target=run, daemon=True).start()
    return {"ok": True, "note": "скачиваю установщик", **_dl}


def install_status():
    return dict(_dl)
