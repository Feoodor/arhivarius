"""Кто разбирает файлы: ИИ на этом компьютере (Ollama) или облачный по ключу API.

Настройки – DATA/app_settings.json: ai_provider (ollama | openrouter | gemini | opencode | custom), ai_model, ai_vision_model.
Ключ API – DATA/secrets/ai_key_<провайдер>.txt (вне репозитория, в интерфейс не возвращается).
Облачные провайдеры подключаются через совместимый с OpenAI адрес /chat/completions:
  OpenRouter – https://openrouter.ai/api/v1 (сотни моделей, оплата по факту);
  Google Gemini – https://generativelanguage.googleapis.com/v1beta/openai (есть бесплатный уровень).
Функция chat_json(...) – единая точка: step8_decide.call и step13_images.call идут сюда, если выбран облачный ИИ.
"""
import base64, ctypes, json, os, re, subprocess, threading, time
import requests
from common import DATA
from config import OLLAMA_URL

SETTINGS = os.path.join(DATA, "app_settings.json")
SECRETS = os.path.join(DATA, "secrets")
PROVIDERS = {
    "custom": {"title": "Свой адрес (OpenAI-совместимый, в сети или в интернете)", "base": None,
               "keys_url": "", "credits_url": "", "model": "", "vision": ""},
    "openrouter": {"title": "OpenRouter", "base": "https://openrouter.ai/api/v1",
                   "keys_url": "https://openrouter.ai/settings/keys", "credits_url": "https://openrouter.ai/settings/credits",
                   "model": "deepseek/deepseek-v4.1-flash", "vision": "deepseek/deepseek-v4.1-flash"},
    "gemini": {"title": "Google Gemini", "base": "https://generativelanguage.googleapis.com/v1beta/openai",
               "keys_url": "https://aistudio.google.com/apikey", "credits_url": "",
               "model": "gemini-3.8-flash", "vision": "gemini-3.8-flash"},
    "opencode_app": {"title": "OpenCode (подключения из приложения OpenCode)", "base": "",
                     "keys_url": "", "credits_url": "", "model": "anthropic:claude-haiku-5-5", "vision": "anthropic:claude-haiku-5-5"},
}
# Проверенные варианты для русских документов (цены OpenRouter на декабрь 2026, $ за миллион токенов запрос/ответ).
# Остальные модели показываются ниже, только те, что умеют отвечать по схеме.
PICKS = {
    "openrouter": [
        ("openrouter/free", "Бесплатный маршрутизатор OpenRouter – сам выбирает доступную бесплатную модель; для пробы, возможны дневные лимиты"),
        ("nvidia/nemotron-3.5-super-vl:free", "Nemotron 3.5 Super VL – бесплатная, читает фото и отвечает по схеме"),
        ("z-ai/glm-5.3:free", "GLM 5.3 – бесплатная, отвечает по схеме"),
        ("deepseek/deepseek-v4.1-flash", "DeepSeek V4.1 Flash – лучший по цене и качеству, хорошо знает русский, читает фото"),
        ("qwen/qwen4-35b-a3b", "Qwen 4 35B – самый дешёвый из толковых, читает фото; проверьте на десятке файлов"),
        ("z-ai/glm-5.3-flash", "GLM 5.3 Flash – дешёвый, читает фото"),
        ("openai/gpt-6-luna", "GPT-6 Luna – надёжный, чуть дороже"),
        ("anthropic/claude-haiku-5.5", "Claude Haiku 5.5 – аккуратный в правилах, чуть дороже"),
        ("google/gemini-3.8-flash", "Gemini 3.8 Flash – сильный, но в 5–8 раз дороже DeepSeek"),
    ],
    "gemini": [
        ("gemini-3.8-flash", "Gemini 3.8 Flash – бесплатно в пределах дневного лимита"),
        ("gemini-3.5-flash-lite", "Gemini 3.5 Flash-Lite – быстрее, лимит больше, качество ниже"),
    ],
    # Модели из подключений приложения OpenCode (ключи настроены там, здесь не нужны).
    "opencode_app": [
        ("anthropic:claude-haiku-5-5", "Claude Haiku 5.5 – быстрый и аккуратный в правилах, читает фото (подключение Anthropic)"),
        ("google:gemini-3.5-flash-lite", "Gemini 3.5 Flash Lite – дешёвый, читает фото (подключение Google)"),
        ("anthropic:claude-sonnet-5-5", "Claude Sonnet 5.5 – сильнее в трудных случаях, дороже (подключение Anthropic)"),
    ],
}
OC_STATE = os.path.join(os.path.expanduser("~"), ".local", "state", "opencode", "service.json")
OC_CHAMBER = os.path.join(os.path.expanduser("~"), ".config", "openchamber", "settings.json")
OC_PROVIDERS = ("anthropic", "google", "openrouter", "opencode")
# Локальные модели (Ollama): что качать при какой видеопамяти. Имена – из библиотеки ollama.com.
LOCAL = [  # (мин. видеопамять ГБ, модель для документов, модель для фото, размер на диске ГБ)
    (20, "qwen3.8:27b", "gemma4:26b-a4b", 17),
    (12, "gemma4:12b", "gemma4:12b", 8),
    (6, "gemma4:e4b", "gemma4:e4b", 4),
]


def _settings():
    try:
        return json.load(open(SETTINGS, encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def provider():
    return _settings().get("ai_provider") or "ollama"


def _key_path(p):
    return os.path.join(SECRETS, f"ai_key_{p}.txt")


def has_key(p):
    return os.path.exists(_key_path(p))


def save_key(p, key):
    if p not in PROVIDERS:
        raise ValueError("неизвестный провайдер")
    key = (key or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_\-.:]{20,200}", key):
        raise ValueError("ключ не похож на ключ API: скопируйте его целиком, без пробелов")
    os.makedirs(SECRETS, exist_ok=True)
    with open(_key_path(p), "w", encoding="utf-8") as f:
        f.write(key)


def forget_key(p):
    if os.path.exists(_key_path(p)):
        os.remove(_key_path(p))


def _key(p):
    try:
        return open(_key_path(p), encoding="utf-8").read().strip()
    except OSError:
        raise RuntimeError(f"нет ключа API для {PROVIDERS[p]['title']}: «Настройки → Настроить ИИ»")


def _headers(p):
    if p == "custom" and not has_key(p):
        return {"Content-Type": "application/json"}
    h = {"Authorization": "Bearer " + _key(p), "Content-Type": "application/json"}
    if p == "openrouter":
        h.update({"X-Title": "Arhivarius"})
    return h


def base_of(p):
    """Адрес облачного ИИ: для «свой адрес» – из настроек (ai_custom_base), иначе встроенный адрес провайдера."""
    if p == "custom":
        b = str(_settings().get("ai_custom_base") or "").strip().rstrip("/")
        if not re.match(r"^https?://[^\s]+$", b):
            raise RuntimeError("укажите адрес своего ИИ в настройках: например http://192.168.1.20:1234/v1")
        return b
    return PROVIDERS[p]["base"]


def model_for(kind="text"):
    s, p = _settings(), provider()
    if p == "ollama":
        return None
    return (s.get("ai_vision_model") if kind == "image" else s.get("ai_model")) or PROVIDERS[p]["vision" if kind == "image" else "model"]


# ---------- OpenCode: подключения из приложения OpenCode ----------
def _oc_service():
    """Сервер OpenCode на этом компьютере. Сначала – локальный сервер OpenChamber (порт из его настроек, как у самого OpenChamber,
    без пароля), иначе – сервис приложения OpenCode с паролем из его файла. Пароль читается при каждом запросе и нигде не сохраняется."""
    try:
        with open(OC_CHAMBER, encoding="utf-8-sig") as f:
            port = int(json.load(f).get("desktopLocalPort") or 0)
    except (OSError, ValueError, TypeError):
        port = 0
    if port:
        url = f"http://127.0.0.1:{port}"
        try:
            if requests.get(url + "/api/info", timeout=3).status_code == 200:
                return url, {"Content-Type": "application/json"}
        except requests.RequestException:
            pass
    try:
        with open(OC_STATE, encoding="utf-8-sig") as f:
            s = json.load(f)
    except (OSError, ValueError):
        raise RuntimeError("OpenCode не запущен на этом компьютере – откройте OpenCode или OpenChamber: подключения провайдеров работают через них")
    url = re.sub(r"^(https?://)0\.0\.0\.0", r"\g<1>127.0.0.1", str(s.get("url") or "").rstrip("/"))
    if not url or not s.get("password"):
        raise RuntimeError("OpenCode не сообщил адрес сервиса – перезапустите OpenCode")
    auth = base64.b64encode(("opencode:" + s["password"]).encode("utf-8")).decode("ascii")
    return url, {"Authorization": "Basic " + auth, "Content-Type": "application/json"}


def _oc_req(method, path, body=None, timeout=120):
    url, h = _oc_service()
    try:
        r = requests.request(method, url + path, headers=h, json=body, timeout=timeout)
    except requests.RequestException as e:
        raise RuntimeError("OpenCode не отвечает: " + str(e)[:150])
    if r.status_code == 401:
        raise RuntimeError("OpenCode не принял пароль сервиса – перезапустите OpenCode")
    if r.status_code >= 400:
        raise RuntimeError(f"OpenCode ответил {r.status_code}: {r.text[:200]}")
    return r.json() if r.content else {}


def oc_models():
    """Чат-модели подключённых в OpenCode провайдеров: [{id: 'провайдер:модель', name, …}]."""
    d = _oc_req("GET", "/api/model", timeout=60).get("data", [])
    out, seen = [], set()
    for m in d:
        pid, mid = m.get("providerID"), m.get("modelID") or m.get("id")
        if pid not in OC_PROVIDERS or m.get("type", "chat") != "chat" or not mid or f"{pid}:{mid}" in seen:
            continue
        seen.add(f"{pid}:{mid}")
        out.append({"id": f"{pid}:{mid}", "name": m.get("name") or mid, "in": None, "out": None,
                    "image": True, "schema": True, "note": "подключение " + pid})
    order = {p: i for i, p in enumerate(OC_PROVIDERS)}
    out.sort(key=lambda x: (order.get(x["id"].split(":")[0], 9), x["id"]))
    return out[:80]


def oc_status():
    try:
        _oc_service()
        return {"running": True, "models": oc_models(), "note": ""}
    except RuntimeError as e:
        return {"running": False, "models": [], "note": str(e)}


def oc_call(model, system, user, img_b64=None, timeout=300, mime="image/jpeg"):
    """Один ответ модели через OpenCode. Без картинки – одноразовый запрос; с картинкой – временная сессия, она удаляется сразу."""
    pid, _, mid = (model or "").partition(":")
    if not pid or not mid:
        raise RuntimeError("выберите модель OpenCode в «Настроить ИИ»")
    ref = {"id": mid, "providerID": pid}
    text = system + "\n\n" + user
    if not img_b64:
        return _oc_req("POST", "/api/experimental/generate/text", {"prompt": text, "model": ref}, timeout)["data"]["text"]
    sid = _oc_req("POST", "/api/session", {"title": "Архивариус", "model": ref,
                  "permissions": [{"action": "*", "resource": "*", "effect": "deny"}]}, 60)["data"]["id"]
    try:
        _oc_req("POST", f"/api/session/{sid}/prompt",
                {"text": text, "files": [{"uri": f"data:{mime};base64," + img_b64, "name": "foto"}]}, 60)
        _oc_req("POST", f"/api/experimental/session/{sid}/wait", None, timeout)
        msgs = _oc_req("GET", f"/api/session/{sid}/message", None, 60).get("data", [])
    finally:
        try:
            _oc_req("DELETE", f"/api/session/{sid}", None, 60)
        except RuntimeError:
            pass
    last = next((m for m in reversed(msgs) if m.get("type") == "assistant"), None)
    if not last:
        raise RuntimeError("OpenCode не вернул ответ модели")
    if last.get("error"):
        raise RuntimeError("модель ответила ошибкой: " + str(last["error"])[:200])
    return "".join(c.get("text", "") for c in last.get("content", []) if c.get("type") == "text")


class _OcReply:
    """Ответ OpenCode в формате Ollama, как у _ChatReply."""

    status_code = 200

    def __init__(self, text):
        self.text = text

    def raise_for_status(self):
        pass

    def json(self):
        return {"message": {"content": self.text}}


class _ChatReply:
    """Ответ в формате Ollama (/api/chat): .json() → {"message": {"content": …}}, .raise_for_status()."""

    def __init__(self, r):
        self._r = r
        self.status_code = r.status_code
        self.text = r.text

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"ИИ ответил с ошибкой {self.status_code}: {self.text[:200]}")

    def json(self):
        d = self._r.json()
        return {"message": {"content": d["choices"][0]["message"]["content"]}}


def _oc_from_payload(payload, timeout):
    msgs = payload.get("messages", [])
    imgs = [i for m in msgs for i in (m.get("images") or [])]
    system = "\n\n".join(m.get("content", "") for m in msgs if m.get("role") == "system")
    user = "\n\n".join(m.get("content", "") for m in msgs if m.get("role") != "system")
    schema = payload.get("format")
    if isinstance(schema, dict) and schema:
        system += "\n\nОтвечай строго одним JSON-объектом по схеме:\n" + json.dumps(schema, ensure_ascii=False)
    return _OcReply(oc_call(model_for("image" if imgs else "text"), system, user, imgs[0] if imgs else None, timeout))


def post_chat(payload=None, timeout=600, json=None):
    """Тот же запрос, что к Ollama (/api/chat), для выбранного ИИ: на компьютере – Ollama, в облаке – по ключу.
    В облаке payload переводится в формат OpenAI: options → temperature/max_tokens, format → схема ответа,
    images → части сообщения с картинкой. Ответ возвращается в формате Ollama, чтобы вызывающий код не менялся."""
    payload = json if json is not None else payload
    p = provider()
    if p == "opencode_app":
        return _oc_from_payload(payload, timeout)
    if p not in PROVIDERS:
        return requests.post(OLLAMA_URL + "/api/chat", timeout=timeout, json=payload)
    opts = payload.get("options") or {}
    msgs, has_img = [], False
    for m in payload.get("messages", []):
        imgs = m.get("images") or []
        if imgs:
            has_img = True
            content = [{"type": "text", "text": m.get("content", "")}] + \
                      [{"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + i}} for i in imgs]
        else:
            content = m.get("content", "")
        msgs.append({"role": m.get("role", "user"), "content": content})
    schema = payload.get("format")
    body = {"model": model_for("image" if has_img else "text") or payload.get("model"),
            "temperature": opts.get("temperature", 0.2), "max_tokens": opts.get("num_predict", 1500), "messages": msgs}
    if isinstance(schema, dict) and schema:
        body["response_format"] = {"type": "json_schema", "json_schema": {"name": "answer", "strict": False, "schema": schema}}
    else:
        body["response_format"] = {"type": "json_object"}
    last = None
    for attempt in range(4):
        try:
            r = requests.post(base_of(p) + "/chat/completions", headers=_headers(p), json=body, timeout=timeout)
        except requests.RequestException as e:
            last = e
            time.sleep(3 * (attempt + 1))
            continue
        if r.status_code in (429, 500, 502, 503, 504):
            last = RuntimeError(f"{PROVIDERS[p]['title']}: {r.status_code} {r.text[:200]}")
            time.sleep(int(r.headers.get("retry-after") or 0) or 10 * (attempt + 1))
            continue
        if r.status_code == 400 and body.get("response_format", {}).get("type") == "json_schema" and attempt == 0:
            body["response_format"] = {"type": "json_object"}
            continue
        if r.status_code in (401, 403):
            raise RuntimeError(f"{PROVIDERS[p]['title']} не принял ключ API ({r.status_code}). Проверьте ключ в «Настроить ИИ».")
        return _ChatReply(r)
    raise last or RuntimeError(f"{PROVIDERS[p]['title']}: нет ответа")


def chat_json(system, user, schema=None, img_b64=None, kind="text", temperature=0.2, max_tokens=1500, timeout=300):
    """Ответ облачной модели как JSON-объект (по схеме, если провайдер умеет)."""
    p = provider()
    if p == "opencode_app":
        sys_txt = system + ("\n\nОтвечай строго одним JSON-объектом по схеме:\n" + json.dumps(schema, ensure_ascii=False) if schema
                            else "\n\nОтвечай одним JSON-объектом.")
        txt = oc_call(model_for("image" if img_b64 else kind), sys_txt, user, img_b64, timeout)
        txt = re.sub(r"^```(?:json)?\s*|\s*```$", "", txt.strip())
        m = re.search(r"\{.*\}", txt, re.S)
        try:
            return json.loads(m.group() if m else txt)
        except json.JSONDecodeError as e:
            raise RuntimeError(f"модель ответила не JSON: {e}")
    if p not in PROVIDERS:
        raise RuntimeError("выбран ИИ на компьютере – облачный вызов не нужен")
    content = user if not img_b64 else [{"type": "text", "text": user},
                                        {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + img_b64}}]
    body = {"model": model_for("image" if img_b64 else kind), "temperature": temperature, "max_tokens": max_tokens,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}]}
    if schema:
        body["response_format"] = {"type": "json_schema", "json_schema": {"name": "answer", "strict": False, "schema": schema}}
    else:
        body["response_format"] = {"type": "json_object"}
    last = None
    for attempt in range(4):
        try:
            r = requests.post(base_of(p) + "/chat/completions", headers=_headers(p), json=body, timeout=timeout)
        except requests.RequestException as e:
            last = e
            time.sleep(3 * (attempt + 1))
            continue
        if r.status_code in (429, 500, 502, 503, 504):  # лимит бесплатного уровня или сбой – подождать и повторить
            last = RuntimeError(f"{PROVIDERS[p]['title']}: {r.status_code} {r.text[:200]}")
            time.sleep(int(r.headers.get("retry-after") or 0) or 10 * (attempt + 1))
            continue
        if r.status_code == 400 and "response_format" in body and attempt == 0:  # модель не умеет схему – просим просто JSON
            body["response_format"] = {"type": "json_object"}
            body["messages"][0]["content"] = system + "\n\nОтвечай строго одним JSON-объектом по схеме:\n" + json.dumps(schema or {}, ensure_ascii=False)
            continue
        if r.status_code in (401, 403):
            raise RuntimeError(f"{PROVIDERS[p]['title']} не принял ключ API ({r.status_code}). Проверьте ключ в «Настроить ИИ».")
        if r.status_code == 402:
            raise RuntimeError("На счёте OpenRouter закончились деньги – пополните баланс.")
        r.raise_for_status()
        choice = r.json()["choices"][0]
        txt = (choice["message"].get("content") or "").strip()
        if not txt:  # рассуждения модели съели лимит токенов: повторить с бо́льшим лимитом
            last = RuntimeError("пустой ответ модели (причина: %s)" % choice.get("finish_reason"))
            body["max_tokens"] = min(body["max_tokens"] * 2, 8000)
            continue
        txt = re.sub(r"^```(?:json)?\s*|\s*```$", "", txt)
        try:
            return json.loads(txt)
        except json.JSONDecodeError as e:
            last = e
            m = re.search(r"\{.*\}", txt, re.S)
            if m:
                try:
                    return json.loads(m.group())
                except json.JSONDecodeError:
                    pass
    raise RuntimeError(f"облачный ИИ не ответил: {last}")


def chat_text(system, user, img_b64=None, mime="image/png", timeout=300):
    """Текстовый ответ выбранного облачного ИИ, без JSON: для OCR сканов. Картинка – base64 PNG/JPEG."""
    p = provider()
    if p == "opencode_app":
        return oc_call(model_for("image" if img_b64 else "text"), system, user, img_b64, timeout, mime).strip()
    if p not in PROVIDERS:
        raise RuntimeError("выбран ИИ на компьютере – облачный вызов не нужен")
    content = user if not img_b64 else [{"type": "text", "text": user},
                                        {"type": "image_url", "image_url": {"url": f"data:{mime};base64," + img_b64}}]
    body = {"model": model_for("image" if img_b64 else "text"), "temperature": 0, "max_tokens": 3000,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}]}
    last = None
    for attempt in range(4):
        try:
            r = requests.post(base_of(p) + "/chat/completions", headers=_headers(p), json=body, timeout=timeout)
        except requests.RequestException as e:
            last = e
            time.sleep(3 * (attempt + 1))
            continue
        if r.status_code in (429, 500, 502, 503, 504):
            last = RuntimeError(f"{PROVIDERS[p]['title']}: {r.status_code} {r.text[:200]}")
            time.sleep(int(r.headers.get("retry-after") or 0) or 10 * (attempt + 1))
            continue
        if r.status_code in (401, 403):
            raise RuntimeError(f"{PROVIDERS[p]['title']} не принял ключ API ({r.status_code}). Проверьте ключ в «Настроить ИИ».")
        r.raise_for_status()
        return (r.json()["choices"][0]["message"].get("content") or "").strip()
    raise last or RuntimeError(f"{PROVIDERS[p]['title']}: нет ответа")


def test(p, model=None):
    """Проверка подключения: короткий запрос. Возвращает {ok, note, ms}."""
    if p == "ollama":
        st = ollama_status()
        return {"ok": st["running"] and bool(st["models"]), "note": st["note"]}
    if p == "opencode_app":
        t = time.time()
        try:
            txt = oc_call(model or _settings().get("ai_model") or PROVIDERS[p]["model"], "Ты проверка связи.",
                          "Ответь одним словом: работает?", None, 60)
        except RuntimeError as e:
            return {"ok": False, "note": str(e)}
        ms = int((time.time() - t) * 1000)
        return {"ok": bool(txt.strip()), "note": "ИИ ответил за %.1f с" % (ms / 1000), "ms": ms}
    s = _settings()
    old = s.get("ai_provider")
    t = time.time()
    try:
        r = requests.post(base_of(p) + "/chat/completions", headers=_headers(p), timeout=60, json={
            "model": model or s.get("ai_model") or PROVIDERS[p]["model"], "max_tokens": 20,
            "messages": [{"role": "user", "content": "Ответь одним словом: работает?"}]})
    except requests.RequestException as e:
        return {"ok": False, "note": "нет связи с сервисом: " + str(e)[:150]}
    ms = int((time.time() - t) * 1000)
    if r.status_code == 200:
        return {"ok": True, "note": "ИИ ответил за %.1f с" % (ms / 1000), "ms": ms}
    msg = {401: "ключ не принят", 403: "нет доступа по этому ключу", 402: "на счёте нет денег",
           404: "такой модели нет", 429: "превышен лимит запросов – подождите минуту"}.get(r.status_code, "")
    return {"ok": False, "note": f"ошибка {r.status_code}{': ' + msg if msg else ''} – {r.text[:160]}"}


def models(p):
    """Модели провайдера (живой список) с ценой за миллион токенов, рекомендуемые – первыми."""
    out = []
    if p == "openrouter":
        d = requests.get(base_of(p) + "/models", timeout=30).json().get("data", [])
        for m in d:
            pr = m.get("pricing") or {}
            try:
                i, o = float(pr.get("prompt", 0)) * 1e6, float(pr.get("completion", 0)) * 1e6
            except (TypeError, ValueError):
                continue
            if i > 2 or m["id"].startswith("~") or (":" in m["id"] and not m["id"].endswith(":free")):
                continue
            ins = (m.get("architecture") or {}).get("input_modalities") or []
            out.append({"id": m["id"], "name": m.get("name") or m["id"], "in": round(i, 3), "out": round(o, 3),
                        "image": "image" in ins, "schema": "structured_outputs" in (m.get("supported_parameters") or [])})
        out = [m for m in out if m["schema"]]
    elif p == "gemini":
        d = requests.get(base_of(p) + "/models", headers=_headers(p), timeout=30).json().get("data", [])
        for m in d:
            mid = m["id"].split("/")[-1]
            if "gemini" in mid and not re.search(r"embed|tts|audio|live|image|veo|imagen", mid):
                out.append({"id": mid, "name": mid, "in": None, "out": None, "image": True, "schema": True})
        out.sort(key=lambda m: ("flash" not in m["id"], m["id"]))
    elif p == "opencode_app":
        out = oc_models()
    # рекомендуемые – первыми и с пояснением, остальные – по цене
    note = dict(PICKS.get(p, []))
    order = [mid for mid, _ in PICKS.get(p, [])]
    for m in out:
        m["note"] = note.get(m["id"], "")
    out.sort(key=lambda m: (order.index(m["id"]) if m["id"] in order else 99, (m["in"] or 0) + (m["out"] or 0) / 4))
    return out[:80]


def estimate(model_in, model_out, files=1000):
    """Грубая оценка стоимости: ~15 тыс. токенов запроса и ~700 токенов ответа на документ."""
    if model_in is None:
        return None
    return round(files * (15000 * model_in + 700 * model_out) / 1e6, 2)


# ---------- компьютер и локальный ИИ ----------
def hardware():
    """Память и видеокарта: хватит ли сил для ИИ на этом компьютере."""
    ram = 0
    try:
        class MS(ctypes.Structure):
            _fields_ = [("l", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong), ("avail", ctypes.c_ulonglong),
                        ("tp", ctypes.c_ulonglong), ("ap", ctypes.c_ulonglong), ("tv", ctypes.c_ulonglong), ("av", ctypes.c_ulonglong),
                        ("ae", ctypes.c_ulonglong)]
        m = MS()
        m.l = ctypes.sizeof(MS)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        ram = round(m.total / 2 ** 30)
    except Exception:
        try:
            ram = round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2 ** 30)
        except Exception:
            pass
    gpus = []
    flags = 0x08000000 if os.name == "nt" else 0  # без окна консоли
    try:
        o = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=10, creationflags=flags).stdout
        for line in o.strip().splitlines():
            n, mem = line.rsplit(",", 1)
            gpus.append({"name": n.strip(), "vram": round(int(mem) / 1024)})
    except Exception:
        pass
    if not gpus and os.name == "nt":
        try:
            o = subprocess.run(["powershell", "-NoProfile", "-Command",
                                "Get-CimInstance Win32_VideoController | ForEach-Object { $_.Name + '|' + $_.AdapterRAM }"],
                               capture_output=True, text=True, timeout=20, creationflags=flags).stdout
            for line in o.strip().splitlines():
                n, _, mem = line.partition("|")
                v = round(int(mem or 0) / 2 ** 30) if (mem or "").strip().isdigit() else 0
                gpus.append({"name": n.strip(), "vram": v, "approx": True})  # AdapterRAM не больше 4 ГБ – только ориентир
        except Exception:
            pass
    vram = max([g["vram"] for g in gpus if not g.get("approx")] or [0])
    pick = next((x for x in LOCAL if vram >= x[0]), None)
    if pick:
        verdict = (f"Видеокарта с {vram} ГБ памяти потянет ИИ на этом компьютере: {pick[1]} (около {pick[3]} ГБ на диске). "
                   "Это бесплатно, документы никуда не уходят.")
    elif any(g.get("approx") for g in gpus) and not vram:
        verdict = ("Видеокарта не NVIDIA или память не определяется. ИИ на компьютере может идти очень медленно – "
                   "проще подключить облачный ИИ по ключу.")
    else:
        verdict = "Для ИИ на компьютере нужна видеокарта NVIDIA от 6 ГБ. Здесь удобнее облачный ИИ по ключу API."
    return {"ram": ram, "gpus": gpus, "vram": vram, "local_ok": bool(pick),
            "local_model": pick[1] if pick else "", "local_vision": pick[2] if pick else "", "local_size": pick[3] if pick else 0,
            "verdict": verdict}


def ollama_status():
    try:
        r = requests.get(OLLAMA_URL + "/api/tags", timeout=5)
        ms = [m["name"] for m in r.json().get("models", [])]
        return {"running": True, "models": ms, "note": ("модели: " + ", ".join(ms[:6])) if ms else "Ollama работает, но моделей нет"}
    except requests.RequestException:
        return {"running": False, "models": [], "note": "Ollama не запущена или не установлена"}


_pull = {"model": "", "status": "", "done": 0, "total": 0, "error": "", "busy": False}


def pull(model):
    """Скачать модель в Ollama (в фоне, без терминала). Ход – pull_status()."""
    if _pull["busy"]:
        return dict(_pull)
    _pull.update(model=model, status="начинаю", done=0, total=0, error="", busy=True)

    def run():
        try:
            with requests.post(OLLAMA_URL + "/api/pull", json={"model": model, "stream": True}, stream=True, timeout=None) as r:
                r.raise_for_status()
                for line in r.iter_lines():
                    if not line:
                        continue
                    j = json.loads(line)
                    if j.get("error"):
                        _pull["error"] = j["error"]
                        break
                    _pull.update(status=j.get("status", ""), done=j.get("completed") or _pull["done"], total=j.get("total") or _pull["total"])
        except Exception as e:
            _pull["error"] = str(e)[:200]
        finally:
            _pull["busy"] = False
    threading.Thread(target=run, daemon=True).start()
    return dict(_pull)


def pull_status():
    return dict(_pull)
