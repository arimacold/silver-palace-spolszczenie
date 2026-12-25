"""Operacje instalatora: instalacja / aktualizacja i odinstalowanie spolszczenia.
Instalator nigdy nie uruchamia gry i nie zmienia plików, gdy gra działa.
Brak zależności od GUI – postęp i pytania przekazywane są przez wywołania zwrotne."""
from __future__ import annotations

import shutil
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

import requests

from . import elevate, logs
from .core import (LATEST_URL, MOD_FILE, MOD_PAK, RAW_URL, RELEASES_URL, Cancelled, Change, FileSpec, LocalState,
                   Manifest, OperationError, atomic_copy, backup_path, data_root, file_hash, foreign_files, game_lock,
                   game_running, game_version, matches, our_plugin, pak_path, payload_path, plugin_path, temporary_file,
                   text_version, version_tuple)

Progress = Callable[[float, str], None]
USER_AGENT = "SilverPalace-Spolszczenie-Instalator"


def _session() -> requests.Session:
    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    return session


def fetch_server_version(base_url: str = RAW_URL, session=None, timeout: float = 6) -> Optional[str]:
    try:
        response = (session or _session()).get(base_url + "version.txt", timeout=timeout)
        response.raise_for_status()
        return response.text.strip() or None
    except requests.RequestException:
        return None


def fetch_server_manifest(base_url: str = RAW_URL, session=None, timeout: float = 10,
                          problems: Optional[list] = None) -> Optional[Manifest]:
    """Manifest z serwera albo None (szczegóły w logu). `problems` dostaje „brak wydania”, gdy serwer działa, ale nie ma
    na nim jeszcze spolszczenia."""
    log = logs.get()
    try:
        response = (session or _session()).get(base_url + "files/manifest.json", timeout=timeout)
        if response.status_code == 404 and problems is not None:
            problems.append("brak wydania")
        response.raise_for_status()
        return Manifest.parse(response.json())
    except (requests.RequestException, ValueError) as error:
        log.warning("Manifest z serwera niedostępny: %s", error)
    except OperationError as error:
        log.error("Manifest z serwera odrzucony: %s", error)
    return None


@dataclass(frozen=True)
class InstallerInfo:
    """Najnowszy instalator według pliku `instalator.json` w repozytorium spolszczenia."""
    version: str
    url: str = LATEST_URL           # strona pobierania (tylko w naszym repozytorium)
    notes: str = ""                 # jedno zdanie: co nowego
    min_version: str = ""           # starsze instalatory nie mogą już instalować (zmienił się format wydań)

    def newer_than(self, version: str) -> bool:
        return version_tuple(self.version) > version_tuple(version)

    def blocks(self, version: str) -> bool:
        return bool(self.min_version) and version_tuple(version) < version_tuple(self.min_version)


def fetch_installer_info(base_url: str = RAW_URL, session=None, timeout: float = 6,
                         manifest: Optional[Manifest] = None) -> Optional[InstallerInfo]:
    """Informacja o najnowszym instalatorze; gdy nie ma `instalator.json`, wersję podaje manifest spolszczenia."""
    text = lambda value: value.strip() if isinstance(value, str) else ""                          # noqa: E731
    try:
        response = (session or _session()).get(base_url + "instalator.json", timeout=timeout)
        response.raise_for_status()
        data = response.json()
        if isinstance(data, dict) and version_tuple(text(data.get("version"))):
            url = text(data.get("url"))
            return InstallerInfo(text(data["version"]), url if url.startswith(RELEASES_URL) else LATEST_URL,
                                 text(data.get("notes"))[:200], text(data.get("min_version")))
    except (requests.RequestException, ValueError) as error:
        logs.get().info("Brak informacji o wersji instalatora: %s", error)
    if manifest is not None and version_tuple(manifest.installer_version):
        return InstallerInfo(manifest.installer_version)
    return None


def _mb(size: int) -> str:
    return f"{size / (1024 * 1024):.1f} MB"


class Engine:
    def __init__(self, root, progress: Progress, cancelled: Optional[threading.Event] = None,
                 base_url: str = RAW_URL, notify: Optional[Callable[[str], None]] = None, session=None,
                 confirm: Optional[Callable[[str, str], bool]] = None, variant: Optional[str] = None,
                 hwnd: int = 0):
        self.root = Path(root)
        self.variant = variant
        self.data = data_root(self.root)
        self.progress = progress
        self.cancelled = cancelled or threading.Event()
        self.base_url = base_url if base_url.endswith("/") else base_url + "/"
        self.notify = notify or (lambda text: None)
        self.http = session or _session()
        self.confirm = confirm          # pytanie „zainstalować mimo ostrzeżenia?”; bez niego – odmowa
        self.hwnd = hwnd                # okno, nad którym Windows pokaże prośbę o zgodę
        self.log = logs.get()

    # ------------------------------------------------------------------ pomocnicze
    def check_cancelled(self) -> None:
        if self.cancelled.is_set():
            raise Cancelled()

    def _ensure_closed(self) -> None:
        if game_running(self.root):
            raise OperationError("Silver Palace jest uruchomione. Zamknij grę i spróbuj ponownie.")

    def fetch_manifest(self) -> Manifest:
        self.check_cancelled()
        try:
            response = self.http.get(self.base_url + "files/manifest.json", timeout=15)
            response.raise_for_status()
            payload = response.json()
        except (requests.RequestException, ValueError) as error:
            if getattr(getattr(error, "response", None), "status_code", None) == 404:
                raise OperationError("Spolszczenie nie zostało jeszcze wydane. Zajrzyj tu później.") from error
            raise OperationError(f"Nie udało się pobrać informacji o spolszczeniu: {error}") from error
        return Manifest.parse(payload)

    def _download(self, spec: FileSpec, base: float, share: float) -> Path:
        """Pobiera plik (lub jego części) do kopii lokalnej i sprawdza SHA-256."""
        target = payload_path(self.data, spec)
        if matches(target, spec.sha256):
            self.log.info("Kopia lokalna aktualna: %s", spec.name)
            self.progress(base + share, f"Plik {spec.name} już pobrany")
            return target
        target.parent.mkdir(parents=True, exist_ok=True)
        parts = spec.parts or (spec.source,)
        temporary = temporary_file(target.parent, ".part")
        try:
            with temporary.open("wb") as stream:
                for index, part in enumerate(parts):
                    offset = stream.tell()
                    url = f"{self.base_url}files/{part}"
                    for attempt in range(3):
                        stream.seek(offset)
                        stream.truncate()
                        try:
                            with self.http.get(url, stream=True, timeout=30) as response:
                                response.raise_for_status()
                                total = int(response.headers.get("Content-Length", 0))
                                done = 0
                                for chunk in response.iter_content(chunk_size=256 * 1024):
                                    self.check_cancelled()
                                    stream.write(chunk)
                                    done += len(chunk)
                                    fraction = done / total if total else 0
                                    tail = f" ({_mb(done)} / {_mb(total)})" if total else ""
                                    self.progress(base + share * (index + fraction) / len(parts),
                                                  f"Pobieranie: {spec.name}{tail}")
                            break
                        except requests.RequestException as error:
                            self.log.warning("Pobieranie %s – próba %d nieudana: %s", url, attempt + 1, error)
                            if attempt == 2:
                                raise
                stream.flush()
            if file_hash(temporary) != spec.sha256:
                raise OperationError(f"Pobrany plik {spec.name} jest uszkodzony (zła suma kontrolna). Spróbuj ponownie.")
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)
        self.log.info("Pobrano %s (%s)", spec.name, spec.sha256[:12])
        return target

    def _backup(self, spec: FileSpec, digest: Optional[str]) -> None:
        """Kopia pliku innej modyfikacji sprzed instalacji (raz na daną wersję pliku)."""
        if digest is None:
            return
        backup = backup_path(self.data, spec, digest)
        if matches(backup, digest):
            return
        atomic_copy(spec.path(self.root), backup)
        if not matches(backup, digest):
            raise OperationError(f"Plik {spec.name} zmienił się w trakcie tworzenia kopii.")
        self.log.info("Kopia oryginału: %s (%s)", spec.name, digest[:12])

    def _prune_backups(self, keep: set) -> None:
        folder = self.data / "kopie"
        try:
            for item in folder.iterdir():
                if item.is_dir() and item.name not in keep:
                    shutil.rmtree(item, ignore_errors=True)
        except OSError:
            pass

    def _prune_payload(self, keep: set) -> None:
        folder = self.data / "payload"
        try:
            for item in folder.iterdir():
                if item.stem not in keep:
                    item.unlink(missing_ok=True)
        except OSError:
            pass

    # ------------------------------------------------------------------ instalacja
    def _ask(self, kind: str, detail: str, refusal: str) -> None:
        self.log.warning("Ostrzeżenie przed instalacją (%s): %s", kind, detail)
        if self.confirm is None or not self.confirm(kind, detail):
            raise OperationError(refusal)
        self.log.warning("Użytkownik zdecydował: instaluj mimo ostrzeżenia")

    def _choose_manifest(self) -> Manifest:
        try:
            return self.fetch_manifest().choose(self.variant)
        except OperationError:
            # bez internetu: ponowna instalacja tej samej wersji z kopii lokalnej
            cached = LocalState.load(self.data).manifest
            if cached is None or not all(payload_path(self.data, s).is_file() for s in cached.files.values()):
                raise
            self.log.warning("Brak połączenia – instaluję ponownie wersję %s z kopii lokalnej", cached.version)
            return cached

    def install(self) -> Manifest:
        self.progress(0.02, "Sprawdzanie folderu gry…")
        with game_lock(self.root):
            if elevate.recover(self.root, self.data, self.hwnd):
                self.log.warning("Cofnięto przerwaną wcześniej operację")
            self._ensure_closed()
            manifest = self._choose_manifest()
            build, texts = game_version(self.root), text_version(self.root)
            self.log.info("Instalacja spolszczenia %s (dla gry %s, w grze %s, teksty %s)", manifest.version,
                          manifest.game_build, build, texts)
            if not manifest.fits(build, texts):
                self._ask("wersja", f"{manifest.game_build}|{build}", "Instalacja przerwana: gra jest nowsza niż to "
                          "spolszczenie. Poczekaj na jego aktualizację.")
            others = foreign_files(self.root)
            if others:
                self._ask("modyfikacja", ", ".join(others), "Instalacja przerwana: w grze jest inna modyfikacja tekstów.")

            specs = list(manifest.files.values())
            sources = {}
            total = sum(max(1, s.size) for s in specs)
            done = 0
            for spec in specs:
                self.check_cancelled()
                share = 0.75 * max(1, spec.size) / total
                sources[spec.target] = self._download(spec, 0.05 + 0.75 * done / total, share)
                done += max(1, spec.size)

            self.progress(0.84, "Przygotowuję zapis…")
            before = dict(LocalState.load(self.data).before)
            before[MOD_PAK] = None              # paczka o tej nazwie jest zawsze nasza
            plugin = plugin_path(self.root)
            if plugin.is_file() and not our_plugin(plugin):
                before[MOD_FILE] = file_hash(plugin)
                self._backup(manifest.files[MOD_FILE], before[MOD_FILE])
            else:
                before.setdefault(MOD_FILE, None)
            changes = [Change(s.path(self.root), file_hash(s.path(self.root)), sources[s.target], s.sha256) for s in specs]
            self._write(changes, "Wgrywanie spolszczenia…")
            for spec in specs:
                if not matches(spec.path(self.root), spec.sha256):
                    raise OperationError(f"Plik {spec.name} nie zapisał się poprawnie. Spróbuj ponownie.")
            LocalState(manifest, before).save(self.data)
            self._prune_backups({d for d in before.values() if d})
            self._prune_payload({s.sha256 for s in specs})
            self.progress(1.0, f"Zainstalowano spolszczenie {manifest.version}.")
            self.log.info("Instalacja zakończona: %s, wersja %s", manifest.version, manifest.variant.label)
            return manifest

    def _write(self, changes: list, text: str) -> None:
        if not any(c.before != c.after for c in changes):
            return
        if elevate.IS_WINDOWS and not elevate.writable(self.root):
            self.log.info("Folder gry jest chroniony – proszę Windows o zgodę administratora")
            self.progress(0.88, "Potwierdź zapis w oknie Windows…")
        else:
            self.progress(0.88, text)
        elevate.apply_changes(self.root, self.data, changes, self.check_cancelled, self.hwnd)

    # --------------------------------------------------------------- odinstalowanie
    def restore(self) -> list:
        """Usuwa spolszczenie z gry. Plik innej modyfikacji, który był tu przed nami, wraca z kopii.
        Zwraca listę plików, których nie dało się bezpiecznie przywrócić."""
        self.progress(0.05, "Szukam plików spolszczenia…")
        with game_lock(self.root):
            elevate.recover(self.root, self.data, self.hwnd)
            self._ensure_closed()
            state = LocalState.load(self.data)
            changes, skipped = [], []
            pak, plugin = pak_path(self.root), plugin_path(self.root)
            if pak.is_file():
                changes.append(Change(pak, file_hash(pak), None, None))
            if plugin.is_file() and our_plugin(plugin):
                original = state.before.get(MOD_FILE)
                backup = self.data / "kopie" / original / plugin.name if original else None
                if original and matches(backup, original):
                    changes.append(Change(plugin, file_hash(plugin), backup, original))
                elif original:
                    self.log.error("Brak kopii pliku innej modyfikacji (%s)", original[:12])
                    skipped.append(plugin.name)
                else:
                    changes.append(Change(plugin, file_hash(plugin), None, None))
            if not changes and not skipped:
                raise OperationError("W tej grze nie ma spolszczenia – nie ma czego usuwać.")
            self._write(changes, "Usuwanie plików spolszczenia…")
            if not skipped:
                LocalState().save(self.data)
                self._prune_payload(set())
                self._prune_backups(set())
            self.progress(1.0, "Odinstalowano spolszczenie.")
            self.log.info("Odinstalowano spolszczenie, pominięto: %s", skipped or "nic")
            return skipped
