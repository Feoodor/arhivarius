# Меню проводника Архивариуса: «на разбор», «переименовать», «разобрать папку».
# Запускается из реестра (HKCU\Software\Classes\...\shell\Arhivarius*) так:  pythonw menu_send.py <sort|rename|folder|photos> "<путь>"
# Проводник вызывает команду отдельно для каждого выделенного файла; программа сама собирает их в одну партию.
import json, os, sys, time, urllib.request, webbrowser

PORT = int(os.environ.get("ARH_PORT", 8766))
BASE = "http://127.0.0.1:%d" % PORT


def say(text):
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, "Архивариус", 0x40)
    except Exception:
        pass


def post(mode, paths):
    req = urllib.request.Request(BASE + "/api/app/menu", data=json.dumps({"mode": mode, "paths": paths}).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=90) as r:  # сервер может ждать, пока Google Диск подтянет файл
        return json.loads(r.read().decode("utf-8"))


def main():
    if len(sys.argv) < 3:
        say("Откройте файл через меню проводника: «Архивариус: на разбор» или «Архивариус: переименовать».")
        return
    mode, paths = sys.argv[1], sys.argv[2:]
    for i in range(3):  # программа могла только что запуститься из автозапуска
        try:
            res = post(mode, paths)
            break
        except OSError:
            if i == 2:
                say("Архивариус не запущен. Откройте программу и повторите.")
                return
            time.sleep(2)
    if not res.get("ok"):
        say("Не получилось: " + str(res.get("error") or res))
    elif res.get("open"):
        webbrowser.open("http://localhost:%d%s" % (PORT, res.get("url") or "/app#/inbox"))


main()
