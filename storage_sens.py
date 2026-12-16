"""Секретные и чувствительные файлы хранилищ (2.6.0): что считается «данными доступа» и почему файл не читается.

Смотрит только на ПУТЬ и ИМЯ файла; содержимое никогда не читается. Цель – не отдавать модели и не разбирать то, что похоже на настоящие
данные доступа: пароли, секретные и закрытые ключи, ключи API и токены доступа, файлы ключей и сертификатов, `.env`, `client_secret`,
`credentials`, номера и данные банковских карт, кошельки. В 2.5.0 список был слишком широким (срабатывал на «Паспортный стол», «ключевые слова»,
«секретарь», «токен» в любом смысле); теперь признаки точные, а слабые признаки не применяются к обычным документам (docx, pdf, pptx…).

Виды признаков:
  «жёсткие»   файлы ключей и секретов по имени и расширению: .pem .key .pfx .p12 .ppk .kdbx .jks .gpg, .env, id_rsa, client_secret*.json,
              credentials*.json, secrets.yaml, token.json, wallet.dat, папка .ssh. Разрешить их разбирать нельзя никогда;
  «сильные»   в имени есть слово из данных доступа (пароль, password, секретный ключ, api key, access token, номер карты, cvv…) – действует для
              любого типа файла; человек может отметить «это не секрет» (по файлу или маске);
  «слабые»    более общие слова (credentials, банковская карта, wallet) – только для не-документов: в docx, pdf, pptx и т. п. не применяются;
  «сканы»     паспорт, СНИЛС, id card – только для картинок и PDF (скан документа), и без «паспорт проекта», «технический паспорт» и т. п.

check(rel, name) → None или {"label", "hit", "part", "where", "hard", "text"}; reason(rel, name) → название причины или пусто.
"""
import os
import re

L = "a-zа-я0-9"
B0, B1 = r"(?<![%s])" % L, r"(?![%s])" % L

# расширения: что считается «текстом/конфигом» и что – документом (для слабых признаков)
PLAIN = {"", ".txt", ".json", ".yml", ".yaml", ".toml", ".ini", ".cfg", ".conf", ".env", ".csv", ".md", ".properties", ".xml", ".log", ".key", ".pem", ".dat", ".xls", ".xlsx", ".ods"}
DOCS = {".doc", ".docx", ".odt", ".rtf", ".pdf", ".ppt", ".pptx", ".odp", ".pps", ".ppsx", ".pub", ".epub", ".fb2", ".djvu", ".html", ".htm", ".dot", ".wbk"}
SCANS = {".jpg", ".jpeg", ".png", ".heic", ".gif", ".webp", ".bmp", ".tif", ".tiff", ".pdf"}
KEY_EXT = {".pem", ".key", ".pfx", ".p12", ".ppk", ".kdbx", ".kdb", ".keystore", ".jks", ".gpg", ".pgp", ".env"}
CONFIG_EXT = r"(?:json|ya?ml|toml|ini|cfg|conf|env|properties)"

LABELS = ("пароли", "ключи и токены", "банковские карты", "документы личности", "файл ключей или секретов")
EXPLAIN = {
    "пароли": "в названии есть слово «%s»: так обычно называют файлы с паролями и данными для входа",
    "ключи и токены": "в названии есть «%s»: похоже на секретный ключ, ключ API или токен доступа",
    "банковские карты": "в названии есть «%s»: похоже на номер или данные банковской карты",
    "документы личности": "в названии есть «%s»: похоже на скан паспорта или другого документа личности",
    "файл ключей или секретов": "это файл ключей или секретов (%s): такие файлы программа не читает и не разбирает никогда",
}

# (метка, регулярка по нормализованному имени, вид)
RULES = [
    ("пароли", r"%s(?:парол(?:ь|я|ю|е|и|ей|ем|ям|ях|ями)|passw(?:or)?ds?|passwd|pwd|passphrase|pass phrase)%s" % (B0, B1), "strong"),
    ("пароли", r"%sданные (?:для )?(?:входа|доступа)%s|%sдоступы%s" % (B0, B1, B0, B1), "strong"),
    ("пароли", r"%s(?:credentials?|учетн\w* (?:данн\w*|запис\w*))%s" % (B0, B1), "weak"),
    ("ключи и токены", r"%s(?:секретн\w*|закрыт\w*|приватн\w*|скрыт\w*) ключ\w*%s" % (B0, B1), "strong"),
    ("ключи и токены", r"%s(?:secret key|private key|secret access key|api ?key|api ключ\w*|ключ\w* api|ssh key|ssh ключ\w*|ключ\w* ssh|gpg key|pgp key)%s" % (B0, B1), "strong"),
    ("ключи и токены", r"%s(?:client|app|application) secret%s|%ssecret key%s" % (B0, B1, B0, B1), "strong"),
    ("ключи и токены", r"%sid (?:rsa|dsa|ecdsa|ed25519)%s" % (B0, B1), "strong"),
    ("ключи и токены", r"%s(?:access|auth|bearer|refresh|api|bot|jwt|oauth|github|gitlab|telegram|slack|discord|session|personal access|secret) tokens?%s" % (B0, B1), "strong"),
    ("ключи и токены", r"%stokens? (?:api|bot|secret|key)%s|%sтокен\w* (?:доступа|бота|api|апи|авторизации)%s|%s(?:api|апи|доступа|авторизации|телеграм\w*|бот\w*) токен\w*%s" % (B0, B1, B0, B1, B0, B1), "strong"),
    ("ключи и токены", r"%sключ\w* (?:доступа|шифрования|безопасности|для входа)%s" % (B0, B1), "strong"),
    ("ключи и токены", r"%sключ\w* от (?:аккаунт\w*|сервер\w*|кошел\w*|почт\w*|wifi|вайфай|роутер\w*|облак\w*)%s" % (B0, B1), "strong"),
    ("ключи и токены", r"%s(?:seed phrase|сид фраз\w*|мнемоническ\w* фраз\w*|секретн\w* фраз\w*|recovery (?:code|key|phrase)s?|backup codes|резервн\w* коды?|коды? восстановления|2fa (?:codes?|backup|key|secret|коды?|ключ\w*))%s" % (B0, B1), "strong"),
    ("ключи и токены", r"%s(?:wallet|крипто ?кошел\w*)%s" % (B0, B1), "weak"),
    ("банковские карты", r"%s(?:номер\w* (?:\w+ )?карт\w*|(?:данные|реквизиты) (?:\w+ )?карт\w*|card number|cvv2?|cvc2?|пин код|pin code|pin код)%s" % (B0, B1), "strong"),
    ("банковские карты", r"%s(?:банковск\w* карт\w*|кредитн\w* карт\w*|дебетов\w* карт\w*|кредитк\w*|credit card|debit card|bank card)%s" % (B0, B1), "weak"),
    ("документы личности", r"%s(?:паспорт(?:а|у|ом|е)?|passport|загранпаспорт\w*|снилс|ssn|id card|удостоверение личности|свидетельство о рождении)%s" % (B0, B1), "scan"),
]
_RULES = [(lab, re.compile(rx), kind) for lab, rx, kind in RULES]
# «паспорт проекта», «технический паспорт» и т. п. – это не документ личности
_PASSPORT_OK = re.compile(r"паспорт(?:а|у|ом|е)?\s+(?:проект|объект|безопасн|здоров|качеств|издели|продукц|сайт|курс|программ|мероприят|помещени|кабинет|оборудован|услуг|здани|маршрут|территор|район|станц|дорог|сад|школ|класс|групп|приход|храм|собор|стол)"
                          r"|(?:техническ|кадастров|ветеринарн|санитарн|экологическ|энергетическ)\w*\s+паспорт")
# папки, внутри которых файлы-конфиги считаются секретными («secrets/x.txt»), а обычные документы – нет
_SECRET_DIR = re.compile(r"^(?:secrets?|секреты|private|credentials?|\.secrets?)$")
_HARD_NAME = re.compile(
    r"^\.env(?:\..+)?$"
    r"|^id_(?:rsa|dsa|ecdsa|ed25519)$"
    r"|^\.?(?:htpasswd|netrc|pgpass|git-credentials)$"
    r"|^wallet\.dat$"
    r"|^(?:client[_-]?secret|credentials?|secrets?|service[_-]?account|tokens?|oauth)(?![a-z])[^/]*\.%s$"
    r"|^auth\.json$" % CONFIG_EXT, re.I)
_HARD_DIR = {".ssh", ".gnupg", ".aws"}


def norm(s):
    return re.sub(r"[_\-.\s]+", " ", (s or "").lower().replace("ё", "е")).strip()


def _split(rel, name):
    rel = (rel or "").replace("\\", "/")
    parts = [x for x in rel.split("/") if x]
    if name and (not parts or parts[-1] != name):
        parts.append(name)
    return parts


def check(rel, name=None):
    """None, если файл не похож на данные доступа; иначе словарь с причиной (см. заголовок модуля)."""
    parts = _split(rel, name)
    if not parts:
        return None
    base = parts[-1]
    ext = os.path.splitext(base)[1].lower()
    # --- жёсткие: файлы ключей и секретов ---
    if base.lower().endswith(".pub") and re.match(r"^id_", base, re.I):
        return None  # открытый ключ: не секрет
    if ext in KEY_EXT or _HARD_NAME.match(base):
        return _out("файл ключей или секретов", base, base, "file", True)
    for d in parts[:-1]:
        if d.lower() in _HARD_DIR:
            return _out("файл ключей или секретов", d, d, "folder", True)
    # --- по словам в имени файла и папок ---
    for i, part in enumerate(parts):
        last = i == len(parts) - 1
        stem = os.path.splitext(part)[0] if last else part
        if last and part.startswith(".") and not os.path.splitext(part)[0]:
            stem = part.lstrip(".")
        n = norm(stem)
        if not n:
            continue
        for lab, rx, kind in _RULES:
            if kind in ("weak", "scan") and not last:
                continue  # слабые признаки – только по имени самого файла
            if kind == "weak" and ext in DOCS:
                continue
            if kind == "scan" and ext not in SCANS:
                continue
            m = rx.search(n)
            if not m:
                continue
            if kind == "scan" and _PASSPORT_OK.search(n):
                continue
            return _out(lab, m.group(0), part, "file" if last else "folder", False)
        if last and n in ("token", "tokens", "токен", "токены", "secret", "secrets", "секрет", "секреты") and ext in PLAIN:
            return _out("ключи и токены", n, part, "file", False)
    # --- «secrets/x.txt»: файл-конфиг в папке с таким названием ---
    for d in parts[:-1]:
        if _SECRET_DIR.match(norm(d).replace(" ", "")) and ext in PLAIN and ext not in (".csv", ".md", ".log", ".xml", ".xls", ".xlsx", ".ods"):
            return _out("ключи и токены", d, d, "folder", False)
    return None


def _out(label, hit, part, where, hard):
    h = hit.strip()
    txt = EXPLAIN[label] % (part if hard else h)
    if where == "folder":
        txt = "папка «%s»: %s" % (part, txt)
    return {"label": label, "hit": h, "part": part, "where": where, "hard": hard, "text": txt}


def reason(rel, name=None):
    r = check(rel, name)
    return r["label"] if r else ""


def mask_ok(mask):
    """Маска вида «*Протокол*» или «Договоры/*» (регистр не важен): должна содержать хотя бы 3 знака, кроме подстановочных."""
    m = (mask or "").strip().replace("\\", "/")
    if len(re.sub(r"[*?\[\]/]", "", m)) < 3:
        raise ValueError("маска слишком общая: нужно хотя бы 3 буквы или цифры, например «*протокол*» или «Договоры/*»")
    return m
