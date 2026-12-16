"""Шаг 3. Метаданные фото, видео и аудио (без ИИ).

Фото: EXIF DateTimeOriginal, камера, размеры. Видео/аудио: ffprobe (длительность,
creation_time, теги). Затем серии фото: одна папка + один день съёмки + одна камера.
Возобновляемый: уже обработанные ID берутся из DATA/media.jsonl.
Выход: DATA/media.jsonl, DATA/media.csv, DATA/photo_series.csv
"""
import collections, concurrent.futures as cf, csv, json, os, subprocess, sys, threading
from common import DATA, load_index

IMG = (".jpg", ".jpeg", ".png", ".webp", ".heic", ".tif", ".tiff", ".gif", ".bmp")
AV = (".mp4", ".mov", ".avi", ".mkv", ".webm", ".flv", ".3gp", ".m4v", ".wmv",
      ".mp3", ".m4a", ".wav", ".ogg", ".opus", ".aac", ".wma", ".flac", ".amr")
OUT = os.path.join(DATA, "media.jsonl")
lock = threading.Lock()

try:
    from pillow_heif import register_heif_opener
    register_heif_opener()
except ImportError:
    pass


def img_meta(path):
    from PIL import Image
    with Image.open(path) as im:
        ex = im.getexif()
        sub = ex.get_ifd(0x8769) if ex else {}
        dt = sub.get(36867) or ex.get(306) or ""  # DateTimeOriginal, иначе DateTime
        cam = " ".join(str(x).strip() for x in (ex.get(271, ""), ex.get(272, "")) if x).strip()
        return {"taken": str(dt).replace(":", "-", 2), "camera": cam, "w": im.width, "h": im.height}


def av_meta(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                        "format=duration:format_tags=creation_time,title,artist,date",
                        "-of", "json", path], capture_output=True, timeout=120)
    fmt = json.loads(r.stdout or b"{}").get("format", {})
    tags = {k.lower(): v for k, v in fmt.get("tags", {}).items()}
    return {"duration": round(float(fmt.get("duration", 0) or 0)), "taken": tags.get("creation_time", tags.get("date", "")),
            "title": tags.get("title", ""), "artist": tags.get("artist", "")}


def work(r):
    ext = os.path.splitext(r["name"])[1].lower()
    rec = {"key": r["key"], "kind": "photo" if ext in IMG else "av"}
    try:
        rec.update(img_meta(r["local"]) if ext in IMG else av_meta(r["local"]))
    except Exception as e:  # нечитаемый файл – фиксируем, не падаем
        rec["error"] = f"{type(e).__name__}: {e}"[:200]
    with lock, open(OUT, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def series(index, meta):
    by = collections.defaultdict(list)
    for r in index:
        m = meta.get(r["key"])
        if not m or m["kind"] != "photo":
            continue
        day = (m.get("taken") or "")[:10]
        by[(r["root"], r["folder"], day, m.get("camera", ""))].append(r)
    rows = []
    for (root, folder, day, cam), items in sorted(by.items(), key=lambda kv: -len(kv[1])):
        rows.append({"root": root, "folder": folder, "day": day or "нет EXIF", "camera": cam, "count": len(items),
                     "ids": " ".join(r["key"].split(":")[-1] for r in items)})
    return rows


def main():
    index = load_index()
    done = set()
    if os.path.exists(OUT):
        done = {json.loads(l)["key"] for l in open(OUT, encoding="utf-8")}
    todo = [r for r in index if os.path.splitext(r["name"])[1].lower() in IMG + AV and r["key"] not in done]
    print(f"к обработке {len(todo)}, уже есть {len(done)}", flush=True)
    with cf.ThreadPoolExecutor(int(os.environ.get("WORKERS", 8))) as ex:
        for i, _ in enumerate(ex.map(work, todo), 1):
            if i % 200 == 0:
                print(f"{i}/{len(todo)}", flush=True)
    meta = {}
    for l in open(OUT, encoding="utf-8"):
        m = json.loads(l)
        meta[m["key"]] = m
    with open(os.path.join(DATA, "media.csv"), "w", newline="", encoding="utf-8-sig") as f:
        cols = ["key", "kind", "taken", "camera", "w", "h", "duration", "title", "artist", "error"]
        w = csv.DictWriter(f, cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(meta.values())
    s = series(index, meta)
    with open(os.path.join(DATA, "photo_series.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, ["root", "folder", "day", "camera", "count", "ids"])
        w.writeheader()
        w.writerows(s)
    errs = sum(1 for m in meta.values() if "error" in m)
    print(f"готово: {len(meta)} медиафайлов, ошибок {errs}, серий фото {len(s)}")


if __name__ == "__main__":
    main()
