"""Шаг 6. Эмбеддинги текстов документов (локально, Ollama qwen3-embedding:8b).

Берёт DATA/text/<id>.txt (первые 3000 символов), документы без инструкции.
Пишет пачки DATA/emb/part_NNNN.npz (ids + float16-векторы). Возобновляемый.
Запуск повторяется безопасно: уже посчитанные ID пропускаются.
"""
import glob, json, os, sys, time
from config import OLLAMA_URL
import numpy as np, requests
from common import DATA, load_index

MODEL = os.environ.get("EMB_MODEL", "qwen3-embedding:8b")
EMB_DIR = os.path.join(DATA, "emb")
os.makedirs(EMB_DIR, exist_ok=True)
BATCH, CHUNK_CHARS, SAVE_EVERY = 8, 3000, 400


def done_ids():
    s = set()
    for p in glob.glob(os.path.join(EMB_DIR, "part_*.npz")):
        s.update(np.load(p, allow_pickle=False)["ids"].tolist())
    return s


def embed(texts):
    for attempt in range(5):
        try:
            r = requests.post(OLLAMA_URL + "/api/embed", timeout=600,
                              json={"model": MODEL, "input": texts, "truncate": True, "keep_alive": "30m",
                                    "options": {"num_ctx": 2048}})  # малый контекст: модель целиком в видеопамяти
            r.raise_for_status()
            return r.json()["embeddings"]
        except requests.RequestException:
            time.sleep(5 * (attempt + 1))
    raise SystemExit("Ollama не отвечает")


def main():
    idx = {r["id"]: r for r in load_index()}
    done = done_ids()
    todo = []
    for p in glob.glob(os.path.join(DATA, "text", "*.txt")):
        i = os.path.basename(p)[:-4]
        if i in idx and i not in done and os.path.getsize(p) > 30:  # пустые тексты не нужны
            todo.append(i)
    print(f"к эмбеддингу {len(todo)}, уже {len(done)}", flush=True)
    part = len(glob.glob(os.path.join(EMB_DIR, "part_*.npz")))
    ids, vecs, t0 = [], [], time.time()
    for b in range(0, len(todo), BATCH):
        chunk = todo[b:b + BATCH]
        texts = [open(os.path.join(DATA, "text", i + ".txt"), encoding="utf-8").read()[:CHUNK_CHARS] for i in chunk]
        vecs.extend(embed(texts))
        ids.extend(chunk)
        if len(ids) >= SAVE_EVERY or b + BATCH >= len(todo):
            np.savez(os.path.join(EMB_DIR, f"part_{part:04d}.npz"), ids=np.array(ids), v=np.array(vecs, dtype=np.float16))
            part += 1
            print(f"{b + len(chunk)}/{len(todo)}  {(b + len(chunk)) / (time.time() - t0):.1f} док/с", flush=True)
            ids, vecs = [], []


if __name__ == "__main__":
    main()
