"""Zapis do „Program Files”. Gra leży w folderze, do którego zwykłe konto nie ma prawa zapisu, więc sam zapis dwóch
plików wykonuje drugi, krótki przebieg tego samego programu po zgodzie w oknie Windows (UAC). Okno instalatora,
pobieranie i sprawdzanie sum działają cały czas bez uprawnień administratora.

Pomocnik dostaje plik zlecenia z folderu %LOCALAPPDATA%\\SilverPalace-Spolszczenie i sam jeszcze raz sprawdza:
czy to naprawdę folder gry, czy cel jest jednym z dwóch dozwolonych plików, czy źródło leży w naszym folderze
i czy ma zapowiedzianą sumę SHA-256."""
from __future__ import annotations

import ctypes
import json
import os
import re
import secrets
import sys
from ctypes import wintypes
from pathlib import Path, PurePosixPath

from .core import (ALLOWED, HEX, IS_WINDOWS, Cancelled, Change, Journal, OperationError, file_hash, game_running,
                   is_valid_game_path, matches, temporary_file)

SWITCH = "--wykonaj"
REFUSED = 1223                  # użytkownik kliknął „Nie” w oknie UAC


def writable(root) -> bool:
    """Czy da się pisać w miejscu dodatku (próba utworzenia i skasowania pustego pliku tymczasowego)."""
    folder = Path(root, *PurePosixPath(ALLOWED[0]).parts).parent
    while not folder.is_dir() and folder != folder.parent:
        folder = folder.parent
    try:
        temporary_file(folder, ".tmp").unlink()
        return True
    except OSError:
        return False


def own_command() -> tuple:
    """(program, początek argumentów) – gotowy EXE albo Python ze źródeł."""
    if "__compiled__" in globals():
        buffer = ctypes.create_unicode_buffer(32768)
        ctypes.windll.kernel32.GetModuleFileNameW(None, buffer, len(buffer))
        return buffer.value, ""
    return sys.executable, f'"{Path(__file__).resolve().parents[1] / "main.py"}" '


class _ExecuteInfo(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("fMask", wintypes.ULONG), ("hwnd", wintypes.HWND),
                ("lpVerb", wintypes.LPCWSTR), ("lpFile", wintypes.LPCWSTR), ("lpParameters", wintypes.LPCWSTR),
                ("lpDirectory", wintypes.LPCWSTR), ("nShow", ctypes.c_int), ("hInstApp", wintypes.HINSTANCE),
                ("lpIDList", ctypes.c_void_p), ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY),
                ("dwHotKey", wintypes.DWORD), ("hIcon", wintypes.HANDLE), ("hProcess", wintypes.HANDLE)]


def launch(verb: str, arguments: str, hwnd: int = 0) -> int:
    """Uruchamia drugi przebieg programu i czeka na jego koniec; zwraca kod wyjścia."""
    program, prefix = own_command()
    shell, kernel = ctypes.WinDLL("shell32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    ole = ctypes.WinDLL("ole32")
    started = ole.CoInitializeEx(None, 0x2 | 0x4) in (0, 1)
    info = _ExecuteInfo(fMask=0x40 | 0x100, hwnd=hwnd or None, lpVerb=verb, lpFile=program,
                        lpParameters=prefix + arguments, lpDirectory=str(Path(program).parent), nShow=0)
    info.cbSize = ctypes.sizeof(info)
    try:
        if not shell.ShellExecuteExW(ctypes.byref(info)):
            error = ctypes.get_last_error()
            if error == REFUSED:
                raise OperationError("Windows nie dostał zgody na zapis w folderze gry, więc nic nie zmieniłem. "
                                     "Kliknij jeszcze raz i wybierz „Tak” w oknie Windows.")
            raise OperationError(f"Nie udało się poprosić Windows o zgodę na zapis (błąd {error}).")
        try:
            kernel.WaitForSingleObject(info.hProcess, 0xFFFFFFFF)
            code = wintypes.DWORD()
            kernel.GetExitCodeProcess(info.hProcess, ctypes.byref(code))
            return code.value
        finally:
            kernel.CloseHandle(info.hProcess)
    finally:
        if started:
            ole.CoUninitialize()


def apply_changes(root: Path, data: Path, changes: list, check_cancelled, hwnd: int = 0, verb: str = "runas") -> None:
    """Zapis zmian: wprost, gdy wolno, a w chronionym folderze przez pomocnika z uprawnieniami administratora."""
    check_cancelled()
    if not IS_WINDOWS or writable(root):
        Journal(root, data).apply(changes, check_cancelled)
        return
    run_job(root, data, changes, hwnd, verb)


def recover(root: Path, data: Path, hwnd: int = 0, verb: str = "runas") -> bool:
    journal = Journal(root, data)
    if not journal.pending.exists():
        return False
    if not IS_WINDOWS or writable(root):
        return journal.recover()
    run_job(root, data, [], hwnd, verb)
    return True


def run_job(root: Path, data: Path, changes: list, hwnd: int, verb: str) -> None:
    folder = Path(data) / "zlecenie"
    folder.mkdir(parents=True, exist_ok=True)
    name = secrets.token_hex(8)
    job, answer = folder / f"{name}.json", folder / f"{name}.wynik"
    payload = {"root": str(root), "data": str(data),
               "changes": [{"target": c.target.relative_to(root).as_posix(), "before": c.before,
                            "source": str(c.source) if c.source else None, "after": c.after} for c in changes]}
    job.write_text(json.dumps(payload), encoding="utf-8")
    try:
        launch(verb, f'{SWITCH} "{job}"', hwnd)
        try:
            result = json.loads(answer.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise OperationError("Zapis w folderze gry został przerwany. Spróbuj ponownie.") from None
        if not result.get("ok"):
            raise OperationError(str(result.get("error") or "Zapis w folderze gry się nie udał."))
    finally:
        job.unlink(missing_ok=True)
        answer.unlink(missing_ok=True)


# ------------------------------------------------------------------ strona pomocnika

def _perform(payload: dict) -> None:
    root, data = Path(payload["root"]), Path(payload["data"])
    if not is_valid_game_path(root):
        raise OperationError("To nie jest folder Silver Palace.")
    changes = []
    for entry in payload["changes"]:
        target, before, source, after = entry["target"], entry["before"], entry["source"], entry["after"]
        if target not in ALLOWED or any(h is not None and not HEX.fullmatch(h) for h in (before, after)) \
                or (source is None) != (after is None):
            raise OperationError("Zlecenie wskazuje niedozwolony plik.")
        if source is not None:
            path = Path(source).resolve()
            if data.resolve() not in path.parents or not matches(path, after):
                raise OperationError("Plik spolszczenia jest uszkodzony. Spróbuj ponownie.")
            source = path
        changes.append(Change(Path(root, *PurePosixPath(target).parts), before, source, after))
    if game_running(root):
        raise OperationError("Silver Palace jest uruchomione. Zamknij grę i spróbuj ponownie.")
    journal = Journal(root, data)
    journal.recover()
    journal.apply(changes, lambda: None)
    for change in changes:
        if file_hash(change.target) != change.after:
            raise OperationError(f"Plik {change.target.name} nie zapisał się poprawnie (może go blokować antywirus).")


def helper(path: str) -> int:
    """Wejście pomocnika: `program --wykonaj zlecenie.json`. Nie pokazuje okna, wynik zapisuje obok zlecenia."""
    job = Path(path)
    if job.parent.name != "zlecenie" or not re.fullmatch(r"[0-9a-f]{16}\.json", job.name):
        return 2
    try:
        payload = json.loads(job.read_text(encoding="utf-8"))
        if Path(payload["data"]).resolve() != job.resolve().parents[1]:
            raise OperationError("Nieprawidłowe zlecenie.")
        _perform(payload)
        result = {"ok": True}
    except (OperationError, Cancelled) as error:
        result = {"ok": False, "error": str(error)}
    except PermissionError as error:
        result = {"ok": False, "error": f"Odmowa zapisu: {os.path.basename(str(error.filename or ''))}. Zamknij grę "
                                        "i launcher, a potem spróbuj ponownie."}
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        result = {"ok": False, "error": f"Zapis się nie udał: {error}"}
    draft = job.with_suffix(".tmp")
    draft.write_text(json.dumps(result), encoding="utf-8")
    draft.replace(job.with_suffix(".wynik"))
    return 0 if result["ok"] else 1
