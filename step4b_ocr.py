"""Шаг 4b. OCR сканов локальной моделью (Ollama, qwen3-vl:8b) – без облака и без Tesseract.

Берёт из extract.jsonl файлы со статусом needs_ocr (PDF без текстового слоя),
рендерит страницы и просит модель переписать текст дословно. Результат дописывает
в DATA/text/<id>.txt и в DATA/ocr.jsonl. Возобновляемый.
Переменные: OCR_MODEL (по умолчанию gemma4:12b – стоит на ПК отдела), OCR_MAX_PAGES (по умолчанию 40).
"""
import base64, json, os, re, time
from config import OLLAMA_URL
import fitz, requests
from common import DATA, load_index

MODEL = os.environ.get("OCR_MODEL", "gemma4:12b")
MAX_PAGES = int(os.environ.get("OCR_MAX_PAGES", 40))
OUT = os.path.join(DATA, "ocr.jsonl")
PROMPT = ("Перепиши весь текст с этой страницы документа дословно, сохраняя порядок строк. "
          "Ничего не добавляй и не комментируй. Если текста нет – ответь пустой строкой.")


def ocr_page(png):
    import ai_provider as AP
    if AP.provider() != "ollama":  # облачный ИИ по выбранному подключению («Настроить ИИ»)
        return re.sub(r"(?s)<think>.*?</think>", "", AP.chat_text(PROMPT, "Страница:", base64.b64encode(png).decode(), "image/png")).strip()
    r = requests.post(OLLAMA_URL + "/api/generate", timeout=600, json={
        "model": MODEL, "prompt": PROMPT, "images": [base64.b64encode(png).decode()],
        "stream": False, "think": False, "options": {"temperature": 0, "num_ctx": 8192}})
    r.raise_for_status()
    return re.sub(r"(?s)<think>.*?</think>", "", r.json().get("response", "")).strip()


def main():
    idx = {r["key"]: r for r in load_index()}
    need = [json.loads(l)["key"] for l in open(os.path.join(DATA, "extract.jsonl"), encoding="utf-8")
            if json.loads(l).get("status") == "needs_ocr"]
    done = {json.loads(l)["key"] for l in open(OUT, encoding="utf-8")} if os.path.exists(OUT) else set()
    todo = [k for k in need if k not in done and k in idx]
    print(f"сканов к OCR: {len(todo)} (уже {len(done)})", flush=True)
    for i, key in enumerate(todo, 1):
        r, t0, rec = idx[key], time.time(), {"key": key}
        try:
            with fitz.open(r["local"]) as d:
                rec["pages"] = len(d)
                texts = [ocr_page(p.get_pixmap(dpi=150).tobytes("png")) for p in list(d)[:MAX_PAGES]]
            rec["truncated"] = len(d) > MAX_PAGES
            text = "\n\f".join(texts)
            with open(os.path.join(DATA, "text", r["id"] + ".txt"), "w", encoding="utf-8") as f:
                f.write(text)
            rec.update(status="ok" if text.strip() else "empty", chars=len(text), sec=round(time.time() - t0))
        except Exception as e:
            rec.update(status="error", error=f"{type(e).__name__}: {e}"[:200])
        with open(OUT, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        print(f"{i}/{len(todo)} {rec.get('status')} {rec.get('sec', '')}с", flush=True)


if __name__ == "__main__":
    main()
