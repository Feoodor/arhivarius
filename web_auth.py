"""Вход по паролю для доступа к программе через интернет (адрес вроде archive.example.com через Cloudflare Tunnel).

На самом компьютере (localhost) пароль не нужен. Запрос считается внешним, если пришёл не на localhost/127.0.0.1
или несёт заголовки Cloudflare (туннель подключается к серверу изнутри, с 127.0.0.1, поэтому смотрим на Host и Cf-*).

Пароль задаёт сам владелец в «Настройках → Доступ из интернета» – только с этого компьютера. Хранится не пароль,
а его хеш PBKDF2-SHA256 с солью: DATA/secrets/web_password.json. Сессии – случайные токены (в файле только их SHA-256),
30 дней, cookie HttpOnly + Secure + SameSite=Lax. Неверный пароль: не больше 5 попыток за 15 минут с одного адреса
и 30 в час со всех адресов.
"""
import hashlib, hmac, html, json, os, secrets, threading, time, urllib.parse

from common import DATA

SECRETS = os.path.join(DATA, "secrets")
PW_FILE = os.path.join(SECRETS, "web_password.json")
SESS_FILE = os.path.join(SECRETS, "web_sessions.json")
COOKIE = "arh_s"
TTL = 30 * 24 * 3600
ITER = 310_000
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "[::1]"}
OPEN_PATHS = {"/login", "/auth/login", "/app/icon.svg", "/app/manifest.webmanifest", "/app/sw.js", "/favicon.ico"}
_lock = threading.Lock()
_fails = {}  # адрес → [время неверных попыток]


def is_remote(h):
    host = (h.headers.get("Host") or "").strip().lower()
    host = host.split("]")[0] + "]" if host.startswith("[") else host.split(":")[0]
    if h.client_address[0] not in ("127.0.0.1", "::1"):
        return True
    if any(k.lower().startswith("cf-") for k in h.headers.keys()):
        return True
    return host not in LOCAL_HOSTS


def password_set():
    return os.path.exists(PW_FILE)


def _hash(pw, salt, it=ITER):
    return hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt, it).hex()


def set_password(pw):
    pw = pw or ""
    if len(pw) < 8:
        raise ValueError("пароль – не короче 8 знаков")
    if len(pw) > 200:
        raise ValueError("слишком длинный пароль")
    salt = secrets.token_bytes(16)
    os.makedirs(SECRETS, exist_ok=True)
    with _lock:
        tmp = PW_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"salt": salt.hex(), "hash": _hash(pw, salt), "iter": ITER, "t": int(time.time())}, f)
        os.replace(tmp, PW_FILE)
        _save_sessions({})  # новый пароль – все входы с телефонов и чужих браузеров сбрасываются


def clear_password():
    with _lock:
        for f in (PW_FILE, SESS_FILE):
            if os.path.exists(f):
                os.remove(f)


def _check(pw):
    try:
        j = json.load(open(PW_FILE, encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return hmac.compare_digest(_hash(pw or "", bytes.fromhex(j["salt"]), int(j.get("iter", ITER))), j["hash"])


def _sessions():
    try:
        s = json.load(open(SESS_FILE, encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    now = time.time()
    return {k: v for k, v in s.items() if v > now}


def _save_sessions(s):
    os.makedirs(SECRETS, exist_ok=True)
    tmp = SESS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(s, f)
    os.replace(tmp, SESS_FILE)


def _token_of(h):
    for part in (h.headers.get("Cookie") or "").split(";"):
        k, _, v = part.strip().partition("=")
        if k == COOKIE and v:
            return v
    return ""


def logged_in(h):
    t = _token_of(h)
    return bool(t) and hashlib.sha256(t.encode()).hexdigest() in _sessions()


def status(h):
    return {"set": password_set(), "remote": is_remote(h), "sessions": len(_sessions())}


def _client(h):
    return h.headers.get("Cf-Connecting-Ip") or h.client_address[0]


def _limited(ip):
    now = time.time()
    with _lock:
        for k in list(_fails):
            _fails[k] = [t for t in _fails[k] if now - t < 3600]
            if not _fails[k]:
                del _fails[k]
        mine = [t for t in _fails.get(ip, []) if now - t < 900]
        total = sum(len(v) for v in _fails.values())
    return len(mine) >= 5 or total >= 30


def _send(h, code, body, ctype="text/html", headers=()):
    b = body.encode("utf-8")
    h.send_response(code)
    h.send_header("Content-Type", ctype + "; charset=utf-8")
    h.send_header("Content-Length", str(len(b)))
    h.send_header("Cache-Control", "no-store")
    h.send_header("X-Frame-Options", "DENY")
    h.send_header("Referrer-Policy", "same-origin")
    for k, v in headers:
        h.send_header(k, v)
    h.end_headers()
    h.wfile.write(b)


def _safe_next(n):
    n = n or "/app"
    return n if n.startswith("/") and not n.startswith("//") and "\\" not in n else "/app"


PAGE = """<!doctype html><html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"><meta name="color-scheme" content="light dark">
<title>Вход · Архивариус</title><link rel="icon" href="/app/icon.svg">
<style>
:root{--bg:#f7f7f5;--surf:#fff;--tx:#191919;--mu:#6b6b6b;--ln:#e6e6e3;--ac:#2383e2;--bad:#d44c47}
@media(prefers-color-scheme:dark){:root{--bg:#191919;--surf:#232323;--tx:#ececec;--mu:#9b9b9b;--ln:#333;--ac:#529cca;--bad:#ff7369}}
*{box-sizing:border-box}body{margin:0;min-height:100vh;display:grid;place-items:center;background:var(--bg);color:var(--tx);
font:15px/1.45 -apple-system,"Segoe UI",Roboto,sans-serif;padding:20px}
.c{width:min(360px,100%);background:var(--surf);border:1px solid var(--ln);border-radius:14px;padding:24px}
.l{width:44px;height:44px;border-radius:11px;background:linear-gradient(135deg,#2383e2,#5ab0f0);color:#fff;display:grid;place-items:center;font-weight:700;font-size:20px;margin-bottom:14px}
h1{font-size:20px;margin:0 0 4px}p{margin:0 0 16px;color:var(--mu)}
input{width:100%;height:44px;border-radius:9px;border:1px solid var(--ln);background:transparent;color:inherit;padding:0 12px;font-size:16px;outline:none}
input:focus{border-color:var(--ac);box-shadow:0 0 0 3px color-mix(in srgb,var(--ac) 25%,transparent)}
button{width:100%;height:44px;margin-top:12px;border:0;border-radius:9px;background:var(--ac);color:#fff;font-size:16px;font-weight:600;cursor:pointer}
.e{color:var(--bad);margin:10px 0 0;font-size:14px}</style></head><body>
<form class="c" method="post" action="/auth/login"><div class="l">А</div><h1>Архивариус</h1>%BODY%</form></body></html>"""


def _page(h, msg="", nxt="/app", code=200):
    if not password_set():
        body = ("<p>Доступ из интернета закрыт: пароль ещё не задан. Задайте его на компьютере с программой: "
                "«Настройки → Доступ из интернета».</p>")
    else:
        body = ('<p>Введите пароль, чтобы открыть архив.</p>'
                f'<input type="hidden" name="next" value="{html.escape(nxt)}">'
                '<input type="password" name="password" autocomplete="current-password" autofocus required placeholder="Пароль">'
                '<button type="submit">Войти</button>' + (f'<div class="e">{html.escape(msg)}</div>' if msg else ""))
    _send(h, code, PAGE.replace("%BODY%", body))


def _drain(h):
    n = int(h.headers.get("Content-Length", 0) or 0)
    while n > 0:
        chunk = h.rfile.read(min(n, 1 << 20))
        if not chunk:
            break
        n -= len(chunk)


def gate(h, method):
    """True – запрос можно обрабатывать дальше; False – ответ уже отправлен (страница входа, отказ, вход/выход)."""
    u = urllib.parse.urlparse(h.path)
    p = u.path
    if p == "/auth/logout" and method == "POST":
        t = _token_of(h)
        if t:
            with _lock:
                s = _sessions()
                s.pop(hashlib.sha256(t.encode()).hexdigest(), None)
                _save_sessions(s)
        _send(h, 200, "{}", "application/json", [("Set-Cookie", f"{COOKIE}=; Path=/; Max-Age=0; HttpOnly; Secure; SameSite=Lax")])
        return False
    if not is_remote(h):
        return True
    if p == "/auth/login" and method == "POST":
        n = int(h.headers.get("Content-Length", 0) or 0)
        form = urllib.parse.parse_qs(h.rfile.read(min(n, 4096)).decode("utf-8", "replace"))
        pw, nxt = (form.get("password") or [""])[0], _safe_next((form.get("next") or ["/app"])[0])
        ip = _client(h)
        if not password_set():
            _page(h, code=403)
        elif _limited(ip):
            _page(h, "Слишком много неверных попыток. Подождите 15 минут.", nxt, 429)
        elif _check(pw):
            t = secrets.token_urlsafe(32)
            with _lock:
                s = _sessions()
                s[hashlib.sha256(t.encode()).hexdigest()] = time.time() + TTL
                _save_sessions(s)
            h.send_response(303)
            h.send_header("Location", nxt)
            h.send_header("Set-Cookie", f"{COOKIE}={t}; Path=/; Max-Age={TTL}; HttpOnly; Secure; SameSite=Lax")
            h.send_header("Content-Length", "0")
            h.send_header("Cache-Control", "no-store")
            h.end_headers()
        else:
            with _lock:
                _fails.setdefault(ip, []).append(time.time())
            time.sleep(1)
            _page(h, "Неверный пароль.", nxt, 401)
        return False
    if p in OPEN_PATHS and p != "/auth/login":
        if p == "/login":
            q = urllib.parse.parse_qs(u.query)
            if logged_in(h):
                h.send_response(302)
                h.send_header("Location", _safe_next((q.get("next") or ["/app"])[0]))
                h.send_header("Content-Length", "0")
                h.end_headers()
            else:
                _page(h, nxt=_safe_next((q.get("next") or ["/app"])[0]))
            return False
        return True
    if password_set() and logged_in(h):
        return True
    _drain(h)  # тело запроса вычитываем до ответа: иначе браузер видит обрыв связи, а не отказ входа
    if p.startswith("/api/"):
        _send(h, 401, json.dumps({"error": "нужен вход: откройте /login и введите пароль", "login": "/login"}, ensure_ascii=False), "application/json")
    else:
        h.send_response(302)
        h.send_header("Location", "/login?next=" + urllib.parse.quote(p + ("?" + u.query if u.query else "")))
        h.send_header("Content-Length", "0")
        h.end_headers()
    return False
