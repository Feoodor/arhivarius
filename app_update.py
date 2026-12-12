"""Проверка обновлений «Архивариуса» по выпускам (Releases) на GitHub.

В настройках указывается репозиторий «владелец/имя». Раз в 6 часов программа спрашивает GitHub о последнем выпуске
(без входа и без отправки каких-либо данных о вас: обычный открытый запрос api.github.com) и, если версия новее,
показывает «Доступна версия …». Установщик выпуска скачивается и запускается только по нажатию кнопки.
"""
import json, os, re, sys, tempfile, time, urllib.request

from version import VERSION

try:
    from common import DATA
except Exception:  # отдельная программа без данных отдела
    DATA = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "Arhivarius")
CACHE = os.path.join(DATA, "update_check.json")
REPO_RE = re.compile(r"^[\w.-]+/[\w.-]+$")


def vtuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", v or "")[:3]) or (0,)


def _fetch(repo):
    req = urllib.request.Request(f"https://api.github.com/repos/{repo}/releases/latest",
                                 headers={"Accept": "application/vnd.github+json", "User-Agent": "Arhivarius-update-check"})
    with urllib.request.urlopen(req, timeout=8) as r:
        j = json.loads(r.read().decode("utf-8"))
    assets = [{"name": a["name"], "url": a["browser_download_url"], "size": a.get("size", 0)} for a in j.get("assets", [])]
    return {"tag": j.get("tag_name", ""), "name": j.get("name", ""), "page": j.get("html_url", ""), "notes": (j.get("body") or "")[:3000],
            "published": j.get("published_at", ""), "assets": assets}


def status(repo, force=False):
    out = {"version": VERSION, "repo": repo or "", "frozen": bool(getattr(sys, "frozen", False)), "latest": None, "newer": False}
    if not repo:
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


def install(repo):
    """Скачать установщик последнего выпуска во временную папку и запустить его (только по нажатию кнопки)."""
    st = status(repo, force=True)
    a = st.get("installer")
    if not (st.get("newer") and a and a["url"].startswith("https://github.com/")):
        return {"ok": False, "note": "нового установщика нет", "page": (st.get("latest") or {}).get("page", "")}
    dst = os.path.join(tempfile.mkdtemp(prefix="arh_update_"), os.path.basename(a["name"]))
    req = urllib.request.Request(a["url"], headers={"User-Agent": "Arhivarius-update-check"})
    with urllib.request.urlopen(req, timeout=120) as r, open(dst, "wb") as f:
        f.write(r.read())
    if os.name == "nt":
        os.startfile(dst)  # установщик сам закроет программу и поставит новую версию поверх
    return {"ok": True, "file": dst}
