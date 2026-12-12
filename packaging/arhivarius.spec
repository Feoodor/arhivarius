# PyInstaller: портативная сборка «Архивариуса» (папка dist/Arhivarius с Arhivarius.exe).
# Сборка: из папки indexer  ->  pyinstaller packaging/arhivarius.spec --noconfirm
import glob, os
ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
py = [(f, ".") for f in glob.glob(os.path.join(ROOT, "*.py"))]          # скрипты фоновых разборщиков (Arhivarius.exe x.py)
data = [(os.path.join(ROOT, "app"), "app"), (os.path.join(ROOT, "prompts"), "prompts")]
data += [(f, ".") for f in glob.glob(os.path.join(ROOT, "*.md")) + glob.glob(os.path.join(ROOT, "*.html"))]
hidden = [os.path.splitext(os.path.basename(f))[0] for f, _ in py if not os.path.basename(f).startswith(("test", "tests_"))]

a = Analysis([os.path.join(ROOT, "launcher.py")], pathex=[ROOT], datas=py + data, hiddenimports=hidden,
             excludes=["tkinter", "matplotlib", "torch", "paddle", "paddleocr", "cv2"], noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="Arhivarius", console=False,
          icon=os.path.join(SPECPATH, "arhivarius.ico") if os.path.exists(os.path.join(SPECPATH, "arhivarius.ico")) else None)
coll = COLLECT(exe, a.binaries, a.datas, name="Arhivarius")
