"""Arhivarius.exe – запуск «Архивариуса» одним щелчком (портативная версия и установка).

1. Находит настройки: config.json рядом с программой или в %LOCALAPPDATA%\\Arhivarius (ARH_CONFIG).
   Если папки данных по умолчанию нет (другой компьютер), данные кладутся в %LOCALAPPDATA%\\Arhivarius\\data.
2. Если программа уже запущена – просто открывает окно; иначе поднимает сервер на 127.0.0.1.
3. Открывает интерфейс отдельным окном Edge/Chrome (--app), без вкладок браузера.
Внутренние вызовы вида «Arhivarius.exe script.py …» выполняют скрипт (так фоновые разборщики работают без Python).
"""
import os, runpy, socket, subprocess, sys, threading, time, webbrowser

HERE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
APPDIR = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else HERE
LOCAL = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "Arhivarius")


def run_script():
    """Arhivarius.exe some_script.py args… → выполнить скрипт из комплекта (вместо python.exe)."""
    script = sys.argv[1]
    if not os.path.isabs(script):
        script = os.path.join(HERE, script)
    sys.argv = [script] + sys.argv[2:]
    sys.path.insert(0, os.path.dirname(script))
    runpy.run_path(script, run_name="__main__")


def setup_env():
    for cand in (os.path.join(LOCAL, "config.json"), os.path.join(APPDIR, "config.json")):  # настройки, выбранные в программе, главнее
        if not os.environ.get("ARH_CONFIG") and os.path.isfile(cand):
            os.environ["ARH_CONFIG"] = cand
    sys.path.insert(0, HERE)
    import config
    if not os.path.isdir(config.DATA) and not os.environ.get("ARH_DATA_DIR"):
        os.environ["ARH_DATA_DIR"] = os.path.join(LOCAL, "data")
    os.makedirs(os.environ.get("ARH_DATA_DIR", config.DATA), exist_ok=True)
    if not os.path.isdir(config.MOUNT) and not os.environ.get("ARH_MOUNT"):
        # Google Диск подключается не сразу после входа в систему: ждём до минуты. Раньше программа в этот момент
        # молча писала загрузки в локальную папку «Документы\Архив», и файлы «пропадали» из архива.
        for _ in range(60):
            if os.path.isdir(config.MOUNT):
                break
            time.sleep(1)
    os.environ.setdefault("ARH_PORT", "8766")
    import importlib
    importlib.reload(config)  # пути могли измениться выше


def busy(port):
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def open_window(url):
    """Окно программы – Edge/Chrome в режиме приложения со СВОИМ чистым профилем.
    Без отдельного профиля окно открывалось в профиле пользователя, и в нём появлялись
    его расширения (плавающие кнопки ИИ-помощников и т.п.). Внешние ссылки (Google Диск,
    GitHub) программа открывает в обычном браузере пользователя – см. /api/app/open."""
    if os.environ.get("ARH_NO_WINDOW") == "1":  # проверка сборки без окна
        return
    prof = os.path.join(LOCAL, "window")
    os.makedirs(prof, exist_ok=True)
    for exe in (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
                r"C:\Program Files\Google\Chrome\Application\chrome.exe"):
        if os.path.exists(exe):
            subprocess.Popen(window_command(exe, url, prof))
            return
    webbrowser.open(url)


APP_ID = "Arhivarius"  # одна иконка на панели задач: окно программы и закреплённый ярлык с этим же идентификатором


def window_command(exe, url, prof):
    """Команда окна программы. --app-id связывает окно с идентификатором программы, а не с Edge."""
    return [exe, "--app=" + url, "--app-id=" + APP_ID, "--window-size=1280,860", "--user-data-dir=" + prof,
            "--disable-extensions", "--no-first-run", "--no-default-browser-check",
            "--disable-sync", "--disable-features=msEdgeSidebarV2,msHubApps,EdgeShoppingAssistantEnabled"]


def main():
    if len(sys.argv) > 1 and sys.argv[1].lower().endswith(".py"):
        return run_script()
    setup_env()
    port = int(os.environ["ARH_PORT"])
    url = f"http://localhost:{port}/app"
    if busy(port):  # уже работает – только окно
        return open_window(url)

    def later():
        for _ in range(120):
            if busy(port):
                break
            time.sleep(0.25)
        open_window(url)
    threading.Thread(target=later, daemon=True).start()
    os.chdir(HERE)
    import compare_server
    compare_server.main()


if __name__ == "__main__":
    main()
