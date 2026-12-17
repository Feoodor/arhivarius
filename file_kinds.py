"""Тип файла по имени и папке: документ, служебный файл или программа.

Программы и служебные файлы не разбираются, если в настройках включено «не разбирать программы и служебные файлы».
Решение только по расширению и по папкам, характерным для установленных программ и кэшей; содержимое не читается.
"""
import os

PROGRAM_EXT = {".exe", ".dll", ".msi", ".so", ".dylib", ".pyc", ".pyd", ".apk", ".jar", ".bat", ".cmd", ".com", ".sys", ".msix"}
SERVICE_EXT = {".ini", ".cfg", ".dat", ".db", ".sqlite", ".sqlite3", ".log", ".tmp", ".cache", ".pak", ".bin", ".lock", ".pdb", ".map"}
PROGRAM_DIRS = {"node_modules", ".git", "__pycache__", "_internal", ".venv", "venv", "site-packages", "appdata",
                "program files", "program files (x86)", "temp", "cache", "logs", "crashpad", "gpucache", "code cache"}


def kind(name, folder=""):
    """'program' – исполняемые и установочные файлы; 'service' – служебные, кэш, логи; 'doc' – всё остальное."""
    ext = os.path.splitext(name or "")[1].lower()
    if ext in PROGRAM_EXT:
        return "program"
    parts = {p.strip().lower() for p in (folder or "").replace("\\", "/").split("/") if p.strip()}
    if parts & PROGRAM_DIRS:
        return "program" if ext in PROGRAM_EXT or ext == "" else "service"
    if ext in SERVICE_EXT:
        return "service"
    return "doc"


def skipped(item_kind, skip_kinds):
    """Нужно ли скрыть элемент из разбора при выбранных типах (настройка skip_kinds, например ['program','service'])."""
    return bool(item_kind) and item_kind != "doc" and item_kind in (skip_kinds or [])
