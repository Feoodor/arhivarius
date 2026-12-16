"""Правила «какой файл оставить» для раздела «Повторы» (Архивариус 2.4, часть А). Чистая логика без сети и диска.

Идея – как «Помощник выбора» в Duplicate Cleaner: человеку не нужно отмечать файл в каждой группе вручную, достаточно
выбрать правило, и оно применяется к группе или ко всем группам на странице.

  pick(files, rule, main="", hint_key=None) -> ключ файла, который остаётся
файлы – словари с полями key, name, size, modified (ГГГГ-ММ-ДД…), w, h (пиксели, если известны), root, folder.
Ничья всегда решается одинаково: подсказка Архивариуса → крупнее → старше → ключ (результат не «прыгает»).
"""
import re

RULES = {
    "hint": "Подсказка Архивариуса",
    "big": "Самый большой файл",
    "res": "Лучшее разрешение",
    "old": "Самый старый",
    "new": "Самый новый",
    "long": "Самое длинное имя",
    "short": "Самое короткое имя",
    "main": "Лежит в «основной» папке",
    "sorted": "Лежит в разобранной папке",
    "shortpath": "Самый короткий путь",
}
UNSORTED = re.compile(r"00_Разобрать|Разобрать|_Карантин", re.I)


def _norm(s):
    return (s or "").replace("\\", "/").strip("/").lower().replace("ё", "е")


def path_of(f):
    return "/".join(x for x in (f.get("root") or "", (f.get("folder") or "").strip("/")) if x)


def pixels(f):
    try:
        return int(f.get("w") or 0) * int(f.get("h") or 0)
    except (TypeError, ValueError):
        return 0


def pick(files, rule, main="", hint_key=None):
    if not files:
        return None
    if rule not in RULES:
        raise ValueError("неизвестное правило: %r" % (rule,))

    def tie(f):  # общий порядок при равенстве
        return (0 if f["key"] == hint_key else 1, -int(f.get("size") or 0), f.get("modified") or "~", f["key"])

    if rule == "hint":
        score = lambda f: 0 if f["key"] == hint_key else 1
    elif rule == "big":
        score = lambda f: -int(f.get("size") or 0)
    elif rule == "res":
        score = lambda f: -pixels(f)
    elif rule == "old":
        score = lambda f: f.get("modified") or "~"           # пустая дата – последней
    elif rule == "new":
        score = lambda f: (0, tuple(-ord(c) for c in f["modified"])) if f.get("modified") else (1, ())  # свежая дата первой, пустая – последней
    elif rule == "long":
        score = lambda f: -len(f.get("name") or "")
    elif rule == "short":
        score = lambda f: len(f.get("name") or "")
    elif rule == "shortpath":
        score = lambda f: len(path_of(f))
    elif rule == "sorted":
        score = lambda f: 1 if UNSORTED.search(f.get("folder") or "") else 0
    else:  # main
        m = _norm(main)
        score = lambda f: 0 if m and (_norm(path_of(f)) == m or _norm(path_of(f)).startswith(m + "/")) else 1
    return min(files, key=lambda f: (score(f),) + tie(f))["key"]


def differs(files):
    """Чем файлы группы отличаются: {size, modified, res, name} → True, если значения разные (подсветка в окне)."""
    def many(vals):
        return len(set(vals)) > 1
    return {"size": many(int(f.get("size") or 0) for f in files), "modified": many((f.get("modified") or "")[:10] for f in files),
            "res": many(pixels(f) for f in files), "name": many(f.get("name") or "" for f in files)}
