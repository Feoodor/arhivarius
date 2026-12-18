"""Единый конфиг Индексатора: все пути и адреса, которые раньше были вписаны в скрипты.

Порядок: переменная окружения > indexer/config.json (или файл из ARH_CONFIG) > значение по умолчанию.
Значения по умолчанию совпадают с прежними жёсткими путями (ПК на Windows), поэтому без настройки ничего не меняется.
Без побочных эффектов: ничего не создаёт и не читает, кроме config.json. Только стандартная библиотека.

Ключ в config.json = имя в нижнем регистре без префикса ARH_ (например "data_dir", "mount").
Секреты (client_secret.json, token.json) лежат ТОЛЬКО в каталоге SECRETS, вне репозитория и вне Диска;
в config.json пишется путь к каталогу, а не сам ключ. config.json в репозиторий не попадает (.gitignore).

  ARH_DATA_DIR    рабочие данные (индекс, кэш текстов, отчёты)       прежнее имя ARCHIVARIUS_DATA тоже работает
  ARH_MOUNT       «Диск для компьютера», каталог «Общие диски»
  ARH_AI_DIR      корень локальных ИИ-средств (venv PaddleOCR, кэши)
  ARH_SECRETS_DIR каталог с client_secret.json и token.json
  ARH_OLLAMA_URL  адрес Ollama
  ARH_SOFFICE, ARH_FONT, ARH_MM_MODEL_DIR, ARH_MM_SERVER, ARH_PADDLE_PY, ARH_DRIVEFS_DIR
"""
import json, os, re

HERE = os.path.dirname(os.path.abspath(__file__))

DEFAULTS = {
    "data_dir": r"D:\Arhivarius\Data",  # на C: мало места
    "mount": r"G:\Общие диски",
    "ai_dir": r"E:\AI",
    "secrets_dir": "D:/Arhivarius/Data/secrets",
    "ollama_url": "http://localhost:11434",
    "soffice": r"C:\Program Files\LibreOffice\program\soffice.exe",
    "font": r"C:\Windows\Fonts\arial.ttf",  # с кириллицей
    "mm_model_dir": r"C:\Users\User\AppData\Roaming\com.mesa.desktop\models\embeddinggemma-2",
    "mm_server": r"D:\Programs\Mesa\llama\llama-server.exe",
}
LEGACY_ENV = {"data_dir": "ARCHIVARIUS_DATA"}


def user_config_path():
    """Файл настроек, который пишет сама программа (папки этого компьютера): %LOCALAPPDATA%\\Arhivarius\\config.json."""
    return os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "Arhivarius", "config.json")


def config_path():
    if os.environ.get("ARH_CONFIG"):
        return os.environ["ARH_CONFIG"]
    if os.path.isfile(user_config_path()):
        return user_config_path()
    return os.path.join(HERE, "config.json")


def save_user_config(values):
    """Сохранить папки, выбранные в программе, в user_config_path(). Остальные ключи – из текущего файла настроек.
    Пустое значение убирает ключ: путь тогда ищется сам (для mount) или берётся значение по умолчанию."""
    base = dict(_file_values())
    for k, v in values.items():
        if v:
            base[k] = v
        else:
            base.pop(k, None)
    path = user_config_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(base, f, ensure_ascii=False, indent=1)
    return path


def _user_values():
    path = user_config_path()
    if not os.path.isfile(path):
        return {}
    with open(path, encoding="utf-8-sig") as f:
        data = json.load(f)
    return {k.lower(): v for k, v in data.items() if not k.startswith("_") and isinstance(v, str) and v}


def _file_values():
    path = config_path()
    if not os.path.isfile(path):
        return {}
    with open(path, encoding="utf-8-sig") as f:
        data = json.load(f)
    return {k.lower(): v for k, v in data.items() if not k.startswith("_") and isinstance(v, str) and v}


def _join(base, *parts):
    """Склеить путь в стиле базы: «E:\\AI» + части → «E:\\AI\\a\\b», «/srv/ai» → «/srv/ai/a/b»."""
    sep = "\\" if "\\" in base else "/"
    return sep.join([base.rstrip("\\/")] + list(parts))


DRIVE_NAMES = ("Общие диски", "Shared drives")


def detect_mount(drives=None):
    """Каталог «Общие диски» Google Диска на этом компьютере. Дисков может быть несколько (G:\\ и ссылка
    E:\\Google Drive (…) для разных аккаунтов): берём тот, где больше общих дисков. Нет ни одного – пусто."""
    if drives is None:
        if os.name != "nt":
            return ""
        drives = ["%s:\\" % c for c in "CDEFGHIJKLMNOPQRSTUVWXYZ" if os.path.isdir("%s:\\" % c)]
    best, best_n = "", 0
    for root in drives:
        try:
            cands = [os.path.join(root, n) for n in DRIVE_NAMES]
            cands += [os.path.join(root, d, n) for d in os.listdir(root) if d.lower().startswith("google drive") for n in DRIVE_NAMES]
            for c in cands:
                if os.path.isdir(c):
                    n = sum(1 for e in os.scandir(c) if e.is_dir())
                    if n > best_n:
                        best, best_n = c, n
        except OSError:
            continue
    return best


SOURCES = {}  # откуда взято каждое значение: для экрана «Папки программы»


def load():
    """Словарь всех значений с учётом окружения и config.json. Вызывается один раз при импорте."""
    vals, file_vals, user_vals = dict(DEFAULTS), _file_values(), _user_values()
    SOURCES.clear()
    for k in DEFAULTS:
        vals[k] = file_vals.get(k, vals[k])
        SOURCES[k] = "config.json рядом с программой" if k in file_vals else "по умолчанию"
        env = os.environ.get("ARH_" + k.upper()) or os.environ.get(LEGACY_ENV.get(k, ""))
        if env:
            vals[k] = env
            SOURCES[k] = "переменная ARH_" + k.upper()
        if k in user_vals:  # выбрано в самой программе – важнее переменных окружения
            vals[k] = user_vals[k]
            SOURCES[k] = "настройки программы"
    if "data_dir" in user_vals and "secrets_dir" not in user_vals:  # секреты переезжают вместе с папкой данных
        vals["secrets_dir"] = _join(vals["data_dir"], "secrets")
        SOURCES["secrets_dir"] = "папка данных"
    elif not (os.environ.get("ARH_SECRETS_DIR") or file_vals.get("secrets_dir")):  # секреты – внутри папки данных
        vals["secrets_dir"] = _join(vals["data_dir"], "secrets")
        SOURCES["secrets_dir"] = "папка данных"
    if "mount" not in user_vals and not (os.environ.get("ARH_MOUNT") or file_vals.get("mount")):  # путь не задан – ищем на этом компьютере
        found = detect_mount()
        if found:
            vals["mount"] = found
            SOURCES["mount"] = "найдено на этом компьютере"
    ai = vals["ai_dir"]
    for k, parts in (("paddle_py", ("venvs", "paddleocr", "Scripts", "python.exe")),
                     ("paddle_cache", ("paddlex-cache",)), ("hf_home", ("huggingface",))):
        vals[k] = (os.environ.get("ARH_" + k.upper()) or file_vals.get(k) or _join(ai, *parts))
    vals["ollama_url"] = vals["ollama_url"].rstrip("/")
    return vals


_V = load()
DATA = _V["data_dir"]
MOUNT = _V["mount"]
AI_DIR = _V["ai_dir"]
SECRETS = _V["secrets_dir"]
OLLAMA_URL = _V["ollama_url"]
SOFFICE = _V["soffice"]
FONT = _V["font"]
MM_MODEL_DIR = _V["mm_model_dir"]
MM_SERVER = _V["mm_server"]
PADDLE_PY = _V["paddle_py"]
PADDLE_CACHE = _V["paddle_cache"]
HF_HOME = _V["hf_home"]


def foreign_drive(path):
    """Путь вида «D:\\…» на Linux/macOS: там это не диск, а имя папки в текущем каталоге (К-17). Такие папки не создаём."""
    return os.name != "nt" and bool(re.match(r"^[A-Za-z]:[\\/]", str(path or "")))


def drivefs_dir():
    """Каталог DriveFS (метаданные Google Drive for Desktop); LOCALAPPDATA читается только при вызове."""
    return (os.environ.get("ARH_DRIVEFS_DIR") or _file_values().get("drivefs_dir")
            or os.path.join(os.environ["LOCALAPPDATA"], "Google", "DriveFS"))
