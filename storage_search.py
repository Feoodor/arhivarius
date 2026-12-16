"""Поиск по всем хранилищам и архиву (2.6.0): по имени и папке (индекс) и, по желанию, по тексту (уже извлечённые тексты).

  search(q, scope="all", text=False, limit=60)
      scope: «all» – архив и все включённые хранилища; «archive» – только архив отдела; <id хранилища> – одно хранилище.
      Все слова запроса должны найтись (регистр и «ё/е» не важны). Сначала файлы, у которых слова в имени или папке; потом (если text=True)
      файлы, у которых слова есть в тексте: тексты читаются по готовым файлам (хранилища – DATA/storages/<id>/text, архив – DATA/text),
      не дольше budget секунд на запрос – если не успели всё, в ответе partial=True и сколько просмотрено.
Ничего не меняет и никуда не отправляет. Файлы, помеченные как секретные, находятся по имени, их текста нет (он не читался).
"""
import os
import re
import time

import live_exec as LX
import storage_ai as SA
import storage_moves as SM
import storages
from common import DATA, MOUNT

_nc = {}


def _norm(s):
    return re.sub(r"\s+", " ", (s or "").lower().replace("ё", "е"))


def _terms(q):
    return [t for t in _norm(q).split(" ") if t]


def _names(src_id, sig, rows):
    """Нормализованные «папка/имя» для строк; кэш по подписи индекса (не пересчитывается между запросами)."""
    c = _nc.get(src_id)
    if c and c[0] == sig:
        return c[1]
    v = [_norm((r.get("folder") or "") + "/" + (r.get("name") or "")) for r in rows]
    _nc[src_id] = (sig, v)
    return v


def _fsig(p):
    try:
        s = os.stat(p)
        return (s.st_mtime_ns, s.st_size)
    except OSError:
        return None


def _snippet(text, terms, n=70):
    low = _norm(text)
    i = min((low.find(t) for t in terms if low.find(t) >= 0), default=-1)
    if i < 0:
        return ""
    a = max(0, i - n)
    return ("…" if a else "") + re.sub(r"\s+", " ", text[a:i + n * 2]).strip() + "…"


def _sources(scope):
    """[(id, название, строки, подпись, функция пути к тексту, «архив?»)]."""
    out = []
    if scope in ("all", "archive"):
        rows = list(SM.archive_rows().values())
        out.append(("archive", "Архив отдела", rows, _fsig(os.path.join(DATA, "index.csv")),
                    lambda r: os.path.join(DATA, "text", (r.get("id") or "") + ".txt"), True))
    if scope != "archive":
        for st in storages.load():
            if not st["enabled"] or (scope not in ("all", st["id"])):
                continue
            rows = SA.read_index(st["id"])
            out.append((st["id"], st["name"], rows, _fsig(SA.sdir(st["id"], "index.jsonl")), (lambda r, sid=st["id"]: SA._text_path(sid, r["id"])), False))
    return out


def _item(src, label, r, arch, how, snippet=""):
    try:
        size = int(r.get("size") or 0)
    except ValueError:
        size = 0
    return {"src": "archive" if arch else "storage", "sid": "" if arch else src, "where": (r.get("root") or label) if arch else label, "key": r["key"],
            "name": r.get("name", ""), "folder": r.get("folder", ""), "size": size, "modified": r.get("modified", ""), "match": how, "snippet": snippet,
            "sensitive": bool(r.get("sens"))}


def search(q, scope="all", text=False, limit=60, budget=4.0):
    terms = _terms(q)
    if sum(len(t) for t in terms) < 2:
        raise ValueError("введите хотя бы два знака для поиска")
    t0 = time.time()
    res, seen_text, by_name = [], 0, 0
    pend_text = []
    srcs = _sources(scope)
    moved = None
    for sid, label, rows, sig, tpath, arch in srcs:
        names = _names(sid, sig, rows)
        for r, n in zip(rows, names):
            if all(t in n for t in terms):
                if arch:
                    moved = moved if moved is not None else LX.where_map()
                    w = moved.get(r.get("key"))
                    if w and MOUNT and not SM._inside(w, MOUNT):
                        continue  # файл уже перенесён из архива (в хранилище) – найдётся там
                res.append((0 if all(re.search(r"(?<![a-zа-я0-9])" + re.escape(t), (r.get("name") or "").lower().replace("ё", "е")) for t in terms) else 1,
                            _item(sid, label, r, arch, "имя")))
                by_name += 1
            elif text and not (r.get("sens") and not arch):
                pend_text.append((sid, label, r, tpath, arch))
    res.sort(key=lambda x: (x[0], x[1]["name"]))
    out = [x[1] for x in res][:limit]
    total_text = len(pend_text)
    partial = False
    if text and len(out) < limit:
        for sid, label, r, tpath, arch in pend_text:
            if time.time() - t0 > budget:
                partial = True
                break
            seen_text += 1
            try:
                with open(tpath(r), encoding="utf-8", errors="replace") as f:
                    body = f.read(400000)
            except OSError:
                continue
            low = _norm(body)
            if all(t in low for t in terms):
                if arch:
                    moved = moved if moved is not None else LX.where_map()
                    w = moved.get(r.get("key"))
                    if w and MOUNT and not SM._inside(w, MOUNT):
                        continue
                out.append(_item(sid, label, r, arch, "текст", _snippet(body, terms)))
                if len(out) >= limit:
                    break
    return {"ok": True, "q": q, "scope": scope, "items": out[:limit], "by_name": by_name, "text": bool(text), "text_scanned": seen_text, "text_total": total_text,
            "partial": partial or (text and len(out) >= limit and seen_text < total_text), "limit": limit, "seconds": round(time.time() - t0, 2),
            "sources": [{"id": x[0], "name": x[1], "files": len(x[2])} for x in srcs]}
