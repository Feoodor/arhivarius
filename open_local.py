"""Открытие файла и ссылки на этом компьютере (Архивариус 2.4, часть А).

Файл – программой по умолчанию Windows (os.startfile), без браузера. Ссылка на Google Диск – браузером по умолчанию
системы (os.startfile на адрес, иначе webbrowser), а не «окном программы» на Edge. Программы и скрипты не запускаются –
только показываются в папке. Вынесено из app_api.py, чтобы проверять тестами с подставными startfile/Popen.
"""
import os, re, subprocess, sys

OPEN_HOSTS = ("https://drive.google.com/", "https://docs.google.com/", "https://github.com/", "https://ollama.com/",
              "https://openrouter.ai/", "https://aistudio.google.com/", "https://ai.google.dev/")
RISKY_EXT = (".exe", ".bat", ".cmd", ".com", ".msi", ".ps1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh", ".scr", ".lnk", ".url",
             ".reg", ".hta", ".cpl", ".jar", ".py", ".pyw", ".psm1", ".appx", ".msix")
LOCAL = ("127.0.0.1", "::1")
DRIVE_ID = re.compile(r"^[A-Za-z0-9_-]{10,}$")


def drive_url(file_id):
    """Адрес файла на Google Диске или '' (песочница и пустые ID ссылок не дают)."""
    fid = (file_id or "").strip()
    if not DRIVE_ID.match(fid) or fid.lower().startswith(("sbx", "sandbox")):
        return ""
    return "https://drive.google.com/file/d/" + fid + "/view"


def open_url(url, client, startfile=None, browser_open=None):
    """Открыть ссылку в браузере по умолчанию. Только с этого компьютера и только Диск/GitHub/…"""
    if client not in LOCAL:
        return {"ok": False, "error": "только с этого компьютера"}
    if not url.startswith(OPEN_HOSTS) or any(c in url for c in "\r\n\"'<> "):
        return {"ok": False, "error": "ссылка не разрешена"}
    sf = startfile or getattr(os, "startfile", None)
    if sf:  # Windows: оболочка сама выберет браузер по умолчанию (а не окно программы)
        sf(url)
        return {"ok": True, "via": "startfile"}
    import webbrowser
    return {"ok": bool((browser_open or webbrowser.open)(url)), "via": "webbrowser"}


def open_path(path, client, reveal=False, startfile=None, popen=None):
    """Файл – в программе по умолчанию (os.startfile). reveal или «опасный» тип – показать в папке."""
    if client not in LOCAL:
        return {"ok": False, "error": "открыть файл можно только на этом компьютере"}
    if not path or not os.path.exists(path):
        return {"ok": False, "error": "файла нет на месте – возможно, Диск ещё синхронизируется", "missing": True}
    if reveal or path.lower().endswith(RISKY_EXT):
        (popen or subprocess.Popen)('explorer.exe /select,"%s"' % path if os.name == "nt" else ["xdg-open", os.path.dirname(path)])
        return {"ok": True, "revealed": True}
    sf = startfile or getattr(os, "startfile", None)
    if not sf:
        return {"ok": False, "error": "на этой системе нет os.startfile (Windows)"}
    sf(path)
    return {"ok": True}
