"""Rdzeń instalatora spolszczenia Silver Palace (bez GUI): manifest z serwera, sumy SHA-256, zapis atomowy,
dziennik odzyskiwania, blokada, status instalacji i wykrywanie gry.

Czym różni się od gier z podmienianym plikiem języka: Silver Palace wczytuje polskie teksty z małego dodatku
Mods\\SpLocalContent (paczka PAK + opis .uplugin). W czystej grze tych plików nie ma – instalacja je dodaje,
a odinstalowanie usuwa dokładnie te dwa pliki i puste foldery po nich. Żaden oryginalny plik gry nie jest zmieniany.

Zasady „bez fałszywych alarmów antywirusa”:
* żadnych poleceń systemowych (tasklist, PowerShell, cmd) i żadnego zaglądania do procesów gry,
* z rejestru czytamy tylko miejsce instalacji gry (lista „Zainstalowane aplikacje”),
* pobieramy wyłącznie przez HTTPS z raw.githubusercontent.com i zawsze sprawdzamy SHA-256,
* to, czy gra działa, mówi Restart Manager – usługa Windows zrobiona właśnie dla instalatorów,
* pobrane pliki i stan trzymamy w %LOCALAPPDATA%\\SilverPalace-Spolszczenie.
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import secrets
import shutil
import stat
from contextlib import contextmanager
from ctypes import wintypes
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Callable, Optional

try:
    import msvcrt
except ImportError:  # poza Windowsem (testy)
    msvcrt = None
    import fcntl

try:
    import winreg
except ImportError:
    winreg = None

IS_WINDOWS = os.name == "nt"

GITHUB_USER = "arimacold"
REPO_NAME = "silver-palace-spolszczenie"
BRANCH = "main"
RAW_URL = f"https://raw.githubusercontent.com/{GITHUB_USER}/{REPO_NAME}/{BRANCH}/"
REPO_URL = f"https://github.com/{GITHUB_USER}/{REPO_NAME}"
RELEASES_URL = REPO_URL + "/releases"
LATEST_URL = RELEASES_URL + "/latest"
COFFEE_URL = "https://buycoffee.to/arima"
AUTHOR = "Arima"
GAME_NAME = "Silver Palace"

APP_DIR_NAME = "SilverPalace-Spolszczenie"
SCHEMA = 1
# Tylko te dwa pliki w folderze gry instalator może dodać lub usunąć (ochrona przed błędnym albo podmienionym manifestem).
MOD_DIR = "Mods/SpLocalContent"
MOD_PAK = MOD_DIR + "/Content/Paks/WindowsClient/SilverPalacePL_99_P.pak"
MOD_FILE = MOD_DIR + "/SpLocalContent.uplugin"
ALLOWED = (MOD_PAK, MOD_FILE)
# foldery dodane razem z plikami; przy odinstalowaniu znikają od najgłębszego i tylko puste
MOD_FOLDERS = (MOD_DIR + "/Content/Paks/WindowsClient", MOD_DIR + "/Content/Paks", MOD_DIR + "/Content", MOD_DIR, "Mods")
PLUGIN_NAME = "Silver Palace PL"        # FriendlyName w naszym pliku .uplugin
NATIVE_NAMES = {"en": "English", "de": "Deutsch", "fr": "Français", "ru": "Русский"}

VARIANT_LABELS = {"full": "Pełna", "dialogs": "Tylko dialogi"}
HEX = re.compile(r"[0-9a-f]{64}")
SEGMENT = re.compile(r"[\w.\-]+")


class OperationError(Exception):
    """Błąd z komunikatem dla gracza."""


class Cancelled(Exception):
    pass


# --------------------------------------------------------------------------- pliki

def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def file_hash(path: Path) -> Optional[str]:
    try:
        return sha256_file(path)
    except (FileNotFoundError, IsADirectoryError, NotADirectoryError):
        return None


def matches(path: Path, digest: Optional[str]) -> bool:
    return digest is not None and file_hash(path) == digest


def make_writable(path: Path) -> None:
    if path.exists():
        path.chmod(stat.S_IWRITE | stat.S_IREAD)


def temporary_file(folder: Path, suffix: str) -> Path:
    """Nowy pusty plik w folderze. Zamiast modułu tempfile: ten w folderze bez prawa zapisu nie zgłasza odmowy,
    tylko próbuje kolejnych nazw (w Windows do 2 miliardów razy), więc instalator stawał w miejscu."""
    path = Path(folder) / f"sppl{secrets.token_hex(8)}{suffix}"
    path.open("xb").close()
    return path


def atomic_copy(source: Path, target: Path) -> None:
    """Kopiuje przez plik tymczasowy w katalogu docelowym i podmienia jednym ruchem."""
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = temporary_file(target.parent, ".tmp")
    try:
        with Path(source).open("rb") as original, temporary.open("wb") as stream:
            shutil.copyfileobj(original, stream, 1024 * 1024)
            stream.flush()
            os.fsync(stream.fileno())
        make_writable(target)
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)


def remove_file(target: Path) -> None:
    if target.exists():
        make_writable(target)
        target.unlink(missing_ok=True)


# ----------------------------------------------------------------------- manifest

def safe_relative(text: str) -> Optional[str]:
    """Ścieżka względna w stylu a/b/c bez „..”, dysków i dziwnych znaków; None = odrzucona."""
    if not isinstance(text, str) or not text or "\\" in text or text.startswith("/"):
        return None
    parts = PurePosixPath(text).parts
    if not parts or any(p in ("", ".", "..") or not SEGMENT.fullmatch(p) for p in parts):
        return None
    return "/".join(parts)


@dataclass(frozen=True)
class FileSpec:
    target: str                 # ścieżka w folderze gry (np. Mods/SpLocalContent/SpLocalContent.uplugin)
    source: str                 # ścieżka w repozytorium względem files/
    sha256: str                 # plik ze spolszczeniem
    size: int = 0
    parts: tuple = ()           # duże pliki dzielimy na części (limit GitHuba 100 MB)
    kind: str = "pak"           # pak | plugin

    @property
    def name(self) -> str:
        return PurePosixPath(self.target).name

    @property
    def is_plugin(self) -> bool:
        return self.kind == "plugin"

    def path(self, root: Path) -> Path:
        return Path(root, *PurePosixPath(self.target).parts)

    def to_json(self) -> dict:
        data = {"source": self.source, "sha256": self.sha256, "size": self.size, "kind": self.kind}
        if self.parts:
            data["parts"] = list(self.parts)
        return data


@dataclass
class Variant:
    """Jedna wersja spolszczenia (pełna albo tylko dialogi) i jej pliki."""
    id: str
    label: str
    description: str
    files: dict                 # target -> FileSpec

    @property
    def pak(self) -> FileSpec:
        return self.files[MOD_PAK]

    @property
    def plugin(self) -> FileSpec:
        return self.files[MOD_FILE]


@dataclass
class Manifest:
    version: str
    game_build: str
    slot: str
    variants: list              # list[Variant] – co najmniej jeden
    builds: tuple = ()          # wersje gry (Saved/Version/Version.txt), dla których wydano spolszczenie
    texts: str = ""             # ostatnia aktualizacja gry, która zmieniała teksty (nowsze poprawki silnika nie szkodzą)
    notes: str = ""
    installer_version: str = ""  # najnowsza wersja instalatora (podpowiedź „pobierz nowy instalator”)
    selected: Optional[str] = None  # id wybranego wariantu (None = pierwszy)

    @staticmethod
    def _parse_files(entries) -> dict:
        if not isinstance(entries, dict) or not entries:
            raise OperationError("Nieprawidłowy manifest spolszczenia.")
        files = {}
        for target, info in entries.items():
            rel = safe_relative(target)
            if rel is None or not isinstance(info, dict):
                raise OperationError(f"Nieprawidłowa ścieżka w manifeście: {target!r}")
            if rel not in ALLOWED:
                raise OperationError(f"Manifest wskazuje niedozwolony plik: {target}")
            kind = "plugin" if rel == MOD_FILE else "pak"
            source = safe_relative(info.get("source", ""))
            sha = info.get("sha256")
            if source is None or not (isinstance(sha, str) and HEX.fullmatch(sha)):
                raise OperationError(f"Nieprawidłowe dane pliku {target}.")
            parts = info.get("parts") or []
            if not isinstance(parts, list) or not all(safe_relative(x) for x in parts):
                raise OperationError(f"Nieprawidłowe dane pliku {target}.")
            size = info.get("size", 0)
            files[rel] = FileSpec(rel, source, sha, int(size) if isinstance(size, int) else 0,
                                  tuple(parts), kind)
        if set(files) != set(ALLOWED):
            raise OperationError("Manifest nie zawiera kompletu plików spolszczenia.")
        return files

    @classmethod
    def parse(cls, payload) -> "Manifest":
        if not isinstance(payload, dict):
            raise OperationError("Nieprawidłowy manifest spolszczenia.")
        if payload.get("schema", SCHEMA) != SCHEMA:
            raise OperationError("Ten instalator jest za stary dla nowego spolszczenia – pobierz nową wersję instalatora.")
        version = payload.get("version")
        if not isinstance(version, str) or not version.strip():
            raise OperationError("Nieprawidłowy manifest spolszczenia.")
        slot = payload.get("slot") if isinstance(payload.get("slot"), str) else "en"
        raw = payload.get("variants")
        if isinstance(raw, list) and raw:
            variants = []
            for v in raw:
                if not isinstance(v, dict):
                    raise OperationError("Nieprawidłowy wariant w manifeście.")
                vid = v.get("id")
                if not isinstance(vid, str) or not SEGMENT.fullmatch(vid):
                    raise OperationError("Nieprawidłowy identyfikator wariantu.")
                label = VARIANT_LABELS.get(vid) or (v.get("label") if isinstance(v.get("label"), str) else "") or vid
                desc = v.get("description") if isinstance(v.get("description"), str) else ""
                variants.append(Variant(vid, label, desc, cls._parse_files(v.get("files"))))
            if len({v.id for v in variants}) != len(variants):
                raise OperationError("Powtórzony identyfikator wariantu.")
        else:
            variants = [Variant("full", VARIANT_LABELS["full"], "", cls._parse_files(payload.get("files")))]
        build = str(payload.get("game_build") or "")
        builds = payload.get("builds") or ([build] if build else [])
        builds = tuple(str(b) for b in builds if isinstance(b, (str, int)))
        notes = payload.get("notes") if isinstance(payload.get("notes"), str) else ""
        inst = payload.get("installer_version") if isinstance(payload.get("installer_version"), str) else ""
        texts = payload.get("texts") if isinstance(payload.get("texts"), str) else ""
        sel = payload.get("selected")
        selected = sel if isinstance(sel, str) and any(v.id == sel for v in variants) else None
        return cls(version.strip(), build, slot, variants, builds, texts, notes, inst.strip(), selected)

    @property
    def variant(self) -> "Variant":
        if self.selected:
            for v in self.variants:
                if v.id == self.selected:
                    return v
        return self.variants[0]

    def variant_by_id(self, variant_id) -> Optional["Variant"]:
        return next((v for v in self.variants if v.id == variant_id), None)

    def choose(self, variant_id) -> "Manifest":
        if variant_id and self.variant_by_id(variant_id):
            self.selected = variant_id
        return self

    def dump(self) -> dict:
        data = {"schema": SCHEMA, "version": self.version, "game_build": self.game_build, "builds": list(self.builds),
                "texts": self.texts, "slot": self.slot, "notes": self.notes, "installer_version": self.installer_version,
                "files": {t: s.to_json() for t, s in self.variant.files.items()},
                "variants": [{"id": v.id, "label": v.label, "description": v.description,
                              "files": {t: s.to_json() for t, s in v.files.items()}} for v in self.variants]}
        if self.selected:
            data["selected"] = self.selected
        return data

    @property
    def files(self) -> dict:
        return self.variant.files

    @property
    def language_name(self) -> str:
        return NATIVE_NAMES.get(self.slot, self.slot)

    def fits(self, build: Optional[str], texts: Optional[str]) -> bool:
        """Czy spolszczenie zna wszystkie teksty tej wersji gry. Paczka zawiera całe tabele, więc w nowszej grze
        zasłoniłaby nowe teksty. Bez danych o wersji (gra jeszcze nie pobrała plików) zakładamy, że pasuje."""
        if not build or build in self.builds or not (self.builds or self.texts):
            return True
        if self.texts and texts:
            return version_tuple(texts) <= version_tuple(self.texts)
        return max(map(version_tuple, self.builds), default=()) >= version_tuple(build)


# ------------------------------------------------------------- dane lokalne (AppData)

def app_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".config")
    return Path(base) / APP_DIR_NAME


def root_key(root: Path) -> str:
    norm = os.path.normcase(os.path.abspath(str(root)))
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]


def data_root(root: Path) -> Path:
    """Kopie, pobrane pliki i dziennik dla danej instalacji gry – poza folderem gry."""
    return app_dir() / "gry" / root_key(root)


def payload_path(data: Path, spec: FileSpec) -> Path:
    return data / "payload" / (spec.sha256 + ".pl")


def backup_path(data: Path, spec: FileSpec, digest: str) -> Path:
    return data / "kopie" / digest / spec.name


@dataclass
class LocalState:
    """Co zainstalowaliśmy i jaki plik opisu dodatku był w grze wcześniej (do odinstalowania)."""
    manifest: Optional[Manifest] = None
    before: dict = field(default_factory=dict)   # target -> suma pliku sprzed instalacji (None = nie istniał)

    @classmethod
    def load(cls, data: Path) -> "LocalState":
        try:
            raw = json.loads((data / "stan.json").read_text(encoding="utf-8"))
            manifest = Manifest.parse(raw["manifest"]) if raw.get("manifest") else None
            before = {k: v for k, v in (raw.get("before") or {}).items()
                      if safe_relative(k) and (v is None or (isinstance(v, str) and HEX.fullmatch(v)))}
            return cls(manifest, before)
        except (OSError, ValueError, KeyError, TypeError, OperationError):
            return cls()

    def save(self, data: Path) -> None:
        data.mkdir(parents=True, exist_ok=True)
        payload = {"manifest": self.manifest.dump() if self.manifest else None, "before": self.before}
        draft = data / "stan.tmp"
        draft.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        draft.replace(data / "stan.json")


# ------------------------------------------------------------------------ blokada

@contextmanager
def game_lock(root: Path):
    directory = data_root(root)
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / "operacja.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            if msvcrt:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise OperationError("Inny instalator pracuje już na tym folderze gry.") from error
        try:
            yield
        finally:
            try:
                lock.seek(0)
                if msvcrt:
                    msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass


# ------------------------------------------------------------ dziennik odzyskiwania

@dataclass
class Change:
    target: Path
    before: Optional[str]    # oczekiwana suma przed zmianą (None = plik nie istnieje)
    source: Optional[Path]   # skąd skopiować (None = usunąć)
    after: Optional[str]


class Journal:
    """Zapisuje stan przed zmianą, aby przerwana operacja (błąd, anulowanie, zanik prądu)
    została cofnięta przy następnym uruchomieniu."""

    def __init__(self, root: Path, data: Optional[Path] = None):
        self.root = Path(root)
        self.directory = (Path(data) if data else data_root(self.root)) / "odzyskiwanie"
        self.pending = self.directory / "pending.json"

    def _allowed(self, target: Path) -> bool:
        return target.relative_to(self.root).as_posix() in ALLOWED

    def prepare(self, entries) -> None:
        if self.pending.exists():
            raise OperationError("Najpierw zakończ odzyskiwanie poprzedniej operacji.")
        self.directory.mkdir(parents=True, exist_ok=True)
        records = []
        for index, (target, before, afters) in enumerate(entries):
            if file_hash(target) != before:
                raise OperationError(f"Plik {target.name} zmienił się w trakcie operacji.")
            if before is not None:
                snapshot = self.directory / f"{index}.before"
                atomic_copy(target, snapshot)
                if not matches(snapshot, before):
                    raise OperationError(f"Nie udało się zweryfikować kopii pliku {target.name}.")
            records.append({"path": target.relative_to(self.root).as_posix(), "before": before, "after": list(afters)})
        draft = self.directory / "pending.draft"
        try:
            with draft.open("w", encoding="utf-8") as stream:
                json.dump(records, stream)
                stream.flush()
                os.fsync(stream.fileno())
            draft.replace(self.pending)
        finally:
            draft.unlink(missing_ok=True)

    def finish(self) -> None:
        self.pending.unlink(missing_ok=True)
        for snapshot in self.directory.glob("*.before"):
            try:
                snapshot.unlink()
            except OSError:
                pass

    def recover(self) -> bool:
        if not self.pending.is_file():
            return False
        try:
            records = json.loads(self.pending.read_text(encoding="utf-8"))
            targets = []
            for r in records:
                rel = safe_relative(r["path"])
                if rel is None:
                    raise ValueError(r["path"])
                targets.append(Path(self.root, *PurePosixPath(rel).parts))
        except (ValueError, KeyError, TypeError):
            raise OperationError("Uszkodzony dziennik odzyskiwania. Odinstaluj spolszczenie i zainstaluj je ponownie.")
        if len(set(targets)) != len(targets) or not all(self._allowed(t) for t in targets):
            raise OperationError("Nieprawidłowa lista plików do odzyskania.")
        unresolved = []
        for index in reversed(range(len(records))):
            record, target = records[index], targets[index]
            before = record["before"]
            current = file_hash(target)
            if current == before:
                continue
            snapshot = self.directory / f"{index}.before"
            if current not in record["after"] or (before is not None and not matches(snapshot, before)):
                unresolved.append(target.name)
                continue
            if before is None:
                remove_file(target)
            else:
                atomic_copy(snapshot, target)
        if unresolved:
            raise OperationError("Nie udało się dokończyć przerwanej operacji. "
                                 f"Sprawdź pliki: {', '.join(unresolved)}.")
        prune_folders(self.root)
        self.finish()
        return True

    def apply(self, changes: list, check_cancelled: Callable[[], None]) -> None:
        changes = [c for c in changes if c.before != c.after]
        if not changes:
            return
        check_cancelled()
        self.prepare((c.target, c.before, [c.after]) for c in changes)
        try:
            for change in changes:
                check_cancelled()
                if file_hash(change.target) != change.before:
                    raise OperationError(f"Plik {change.target.name} zmienił się w trakcie operacji.")
                if change.source is None:
                    remove_file(change.target)
                else:
                    atomic_copy(change.source, change.target)
            check_cancelled()
            prune_folders(self.root)
            self.finish()
        except BaseException:
            self.recover()
            raise


def prune_folders(root: Path) -> None:
    """Usuwa puste foldery po naszym dodatku (od najgłębszego). Foldery z czymkolwiek w środku zostają."""
    for rel in MOD_FOLDERS:
        try:
            os.rmdir(Path(root, *PurePosixPath(rel).parts))
        except OSError:
            continue


# ------------------------------------------------------------------- nasz dodatek w grze

def pak_path(root) -> Path:
    return Path(root, *PurePosixPath(MOD_PAK).parts)


def plugin_path(root) -> Path:
    return Path(root, *PurePosixPath(MOD_FILE).parts)


def our_plugin(path: Path) -> bool:
    """Czy plik .uplugin jest nasz (także z ręcznie wgranej, starszej paczki)."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        return isinstance(data, dict) and data.get("FriendlyName") == PLUGIN_NAME
    except (OSError, ValueError):
        return False


def foreign_files(root) -> list:
    """Pliki innej modyfikacji w tym samym dodatku (np. tłumaczenia na inny język)."""
    base, found = Path(root, *PurePosixPath(MOD_DIR).parts), []
    ours = {os.path.normcase(str(pak_path(root))), os.path.normcase(str(plugin_path(root)))}
    try:
        for item in base.rglob("*"):
            if item.is_file() and os.path.normcase(str(item)) not in ours and item.suffix.lower() != ".tmp":
                found.append(item.name)
    except OSError:
        pass
    if plugin_path(root).is_file() and not our_plugin(plugin_path(root)):
        found.append(plugin_path(root).name)
    return sorted(found)[:6]


# ---------------------------------------------------------------- status instalacji

# Co zrobi główny przycisk w danym stanie.
STATE_ACTIONS = {"no_game": "locate", "running": "wait", "none": "install", "switch": "switch", "current": "current",
                 "outdated": "update", "restored": "reinstall", "game_updated": "recheck", "foreign": "install",
                 "unknown": "recheck", "offline": "recheck", "error": "recheck"}


@dataclass
class Status:
    # no_game | none | switch | current | outdated | restored | game_updated | foreign | unknown | offline | running | error
    state: str
    message: str
    local_version: Optional[str] = None     # None = spolszczenia nie ma w grze; „?” = jest, ale nie znamy wersji
    server_version: Optional[str] = None
    game_build: Optional[str] = None
    sub: Optional[str] = None
    cached: bool = False        # spolszczenie leży w kopii lokalnej – ponowna instalacja bez pobierania
    label: str = ""             # wybrana wersja spolszczenia („Pełna” / „Tylko dialogi”)
    notes: str = ""             # co nowego w wersji z serwera

    @property
    def action(self) -> str:
        """install | update | switch | reinstall | current | recheck | locate | wait"""
        return STATE_ACTIONS.get(self.state, "install")

    @property
    def installed(self) -> bool:
        return self.local_version is not None


def compute_status(root: Optional[Path], server: Optional[Manifest], selected: Optional[str] = None,
                   running: Optional[bool] = None) -> Status:
    if root is None:
        return Status("no_game", "NIE ODNALEZIONO GRY")
    root = Path(root)
    data = data_root(root)
    local = LocalState.load(data).manifest
    if server is not None and selected:
        server.choose(selected)
    build, texts = game_version(root), text_version(root)
    live = file_hash(pak_path(root))
    sv = server.version if server else None
    inside = next((v for v in server.variants if v.pak.sha256 == live), None) if server and live else None
    mine = local is not None and live == local.variant.pak.sha256
    lv = None if live is None else sv if inside else local.version if mine else "?"
    now = inside.label if inside else local.variant.label if mine else ""

    def st(state, message, sub=None, cached=False):
        return Status(state, message, lv, sv, build, sub, cached, server.variant.label if server else "",
                      server.notes if server else "")

    if game_running(root) if running is None else running:
        return st("running", "ZAMKNIJ SILVER PALACE",
                  "Instalator działa tylko przy wyłączonej grze – po jej zamknięciu odblokuje się sam.")
    if live is not None:
        if server is None:
            sub = "Brak połączenia – nie sprawdzono aktualizacji."
            if mine and not local.fits(build, texts):
                sub = f"Gra ma nowszą wersję ({build}) niż spolszczenie – nowe teksty mogą się nie pokazywać."
            return st("unknown", f"ZAINSTALOWANO ({lv})" if lv != "?" else "SPOLSZCZENIE JEST W GRZE", sub)
        if not server.fits(build, texts):
            return st("game_updated", "GRA MA NOWSZĄ WERSJĘ",
                      f"Spolszczenie zna grę {server.game_build}, masz {build} – nowe teksty mogą się nie pokazywać. "
                      "Do czasu nowego wydania najlepiej je odinstalować.")
        if inside is None:
            known = f"Masz {lv}" + (f", wersja: {now}." if now else ".") if lv != "?" else "W grze jest inna paczka spolszczenia."
            return st("outdated", f"JEST NOWA WERSJA: {sv}", known)
        if not our_plugin(plugin_path(root)):
            return st("restored", "SPOLSZCZENIE JEST NIEKOMPLETNE", "Brakuje pliku dodatku – zainstaluj ponownie.",
                      _cached(data, server))
        if inside.id != server.variant.id:
            return st("switch", f"ZMIANA WERSJI NA: {server.variant.label.upper()}",
                      f"Teraz w grze: {now}. Kliknij przycisk poniżej, aby zmienić.")
        return st("current", f"SPOLSZCZENIE AKTUALNE ({sv})", f"Wersja: {now}" + (f"   •   gra: {build}" if build else ""))
    if server is None:
        return st("offline", "BRAK POŁĄCZENIA Z SERWEREM", "Sprawdź internet i spróbuj ponownie.")
    if not server.fits(build, texts):
        return st("game_updated", "GRA MA NOWSZĄ WERSJĘ",
                  f"Spolszczenie {sv} jest dla gry {server.game_build}, masz {build}. Nowe wydanie wkrótce!")
    others = foreign_files(root)
    if others:
        return st("foreign", "W GRZE JEST INNA MODYFIKACJA", f"Znalezione pliki: {', '.join(others[:3])}")
    if local is not None:
        cached = _cached(data, server)
        return st("restored", "GRA USUNĘŁA SPOLSZCZENIE",
                  "Zainstaluj je ponownie" + (" – wgra się z kopii, bez pobierania." if cached else "."), cached)
    return st("none", "BRAK SPOLSZCZENIA")


def _cached(data: Path, manifest: Manifest) -> bool:
    return all(payload_path(data, s).is_file() for s in manifest.files.values())


def version_tuple(text: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", text or "")[:4])


# ------------------------------------------------------------------ wersja gry

def game_version(root) -> Optional[str]:
    """Wersja zapisana przez grę po ostatniej aktualizacji, np. 1.0.1.16."""
    try:
        text = Path(root, "Saved", "Version", "Version.txt").read_text(encoding="utf-8-sig", errors="replace").strip()
    except OSError:
        return None
    return text if re.fullmatch(r"\d+(\.\d+){1,5}", text) else None


def text_version(root) -> Optional[str]:
    """Numer ostatniej pobranej aktualizacji, w której są teksty albo tabele (np. BaseSpecial-1.0.1.14-…)."""
    best = ()
    try:
        folders = list(Path(root, "Saved", "PersistentDownloadDir", "Paks").iterdir())
    except OSError:
        return None
    for folder in folders:
        found = re.search(r"\d+(?:\.\d+){2,4}", folder.name)
        number = version_tuple(found.group(0)) if found else ()
        if number <= best:
            continue
        try:
            names = os.listdir(folder)
        except OSError:
            continue
        if any(re.search(r"Text|BaseTable", name) for name in names if name.endswith(".pak")):
            best = number
    return ".".join(map(str, best)) or None


# ------------------------------------------------------------------ znajdowanie gry

GAME_TAIL = ("Silver Palace", "SilverPalace")       # launcher\Silver Palace\SilverPalace
LAUNCHER_DIR = "SilverPalaceLauncherGlobal"
UNINSTALL = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"


def is_valid_game_path(path) -> bool:
    if not path:
        return False
    root = Path(path)
    try:
        return (root / "Content" / "Paks").is_dir() and bool(game_exes(root))
    except OSError:
        return False


def resolve_game_root(path) -> Optional[Path]:
    """Wskazany folder może być launcherem, folderem „Silver Palace” albo czymś w środku gry."""
    if not path:
        return None
    try:
        start = Path(os.path.abspath(os.path.normpath(str(path))))
    except (OSError, ValueError):
        return None
    current = start
    for _ in range(8):
        for candidate in (current, current / GAME_TAIL[1], current.joinpath(*GAME_TAIL),
                          current.joinpath(LAUNCHER_DIR, *GAME_TAIL)):
            # w górę idziemy tylko po folderach, w których naprawdę leży wskazane miejsce
            if is_valid_game_path(candidate) and (current == start or candidate == start or candidate in start.parents
                                                  or current.name in GAME_TAIL):
                return candidate
        if current.parent == current:
            break
        current = current.parent
    return None


def install_locations() -> list:
    """Foldery z listy „Zainstalowane aplikacje” Windows, tylko wpisy Silver Palace."""
    found = []
    if winreg is None:
        return found
    for hive, view in ((winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_64KEY), (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_32KEY),
                       (winreg.HKEY_CURRENT_USER, 0)):
        try:
            with winreg.OpenKey(hive, UNINSTALL, 0, winreg.KEY_READ | view) as key:
                for index in range(winreg.QueryInfoKey(key)[0]):
                    name = winreg.EnumKey(key, index)
                    if "silverpalace" not in name.lower().replace(" ", ""):
                        continue
                    with winreg.OpenKey(key, name) as entry:
                        found.append(Path(str(winreg.QueryValueEx(entry, "InstallLocation")[0]).strip('"')))
        except OSError:
            continue
    return found


def find_game_path() -> Optional[str]:
    from . import logs
    log = logs.get()
    places = install_locations()
    if IS_WINDOWS:
        for letter in "CDEFGH":
            if os.path.exists(f"{letter}:\\"):
                for rel in ("Program Files", "Program Files (x86)", "Games", "Gry", ""):
                    places.append(Path(f"{letter}:\\", rel, LAUNCHER_DIR))
                    places.append(Path(f"{letter}:\\", rel, GAME_TAIL[0]))
    for place in places:
        root = next((c for c in (place, place / GAME_TAIL[1], place.joinpath(*GAME_TAIL)) if is_valid_game_path(c)), None)
        if root is not None:
            log.info("Znaleziono grę: %s", root)
            return str(root)
    log.warning("Nie znaleziono Silver Palace")
    return None


def describe_game_folder(root) -> str:
    live = file_hash(pak_path(root))
    return (f"wersja={game_version(root) or '?'}; teksty={text_version(root) or '?'}; "
            f"spolszczenie={live[:12] if live else 'brak'}; inne pliki dodatku={', '.join(foreign_files(root)) or 'brak'}")


# ---------------------------------------------------------------- czy gra działa

def game_exes(root) -> list:
    """Pliki programu gry (bez launchera – ten może zostać otwarty)."""
    root, found = Path(root), []
    for folder in (root / "Binaries" / "Win64", root.parent):
        try:
            found += [item for item in folder.iterdir()
                      if item.suffix.lower() == ".exe" and item.name.casefold().startswith("silverpalaceclient")]
        except OSError:
            continue
    return found


class _RmProcess(ctypes.Structure):
    _fields_ = [("pid", wintypes.DWORD), ("started", wintypes.FILETIME), ("name", wintypes.WCHAR * 256),
                ("service", wintypes.WCHAR * 64), ("type", ctypes.c_int), ("status", wintypes.ULONG),
                ("session", wintypes.DWORD), ("restartable", wintypes.BOOL)]


def files_in_use(paths) -> bool:
    """Restart Manager: czy któryś z plików jest teraz używany. Działa bez uprawnień administratora."""
    try:
        manager = ctypes.WinDLL("rstrtmgr")
    except (AttributeError, OSError):
        return False
    session, key = wintypes.DWORD(), ctypes.create_unicode_buffer(64)
    if manager.RmStartSession(ctypes.byref(session), 0, key):
        return False
    try:
        names = (wintypes.LPCWSTR * len(paths))(*map(str, paths))
        if manager.RmRegisterResources(session, len(paths), names, 0, None, 0, None):
            return False
        needed, count, reason = wintypes.UINT(), wintypes.UINT(4), wintypes.DWORD()
        result = manager.RmGetList(session, ctypes.byref(needed), ctypes.byref(count), (_RmProcess * 4)(),
                                   ctypes.byref(reason))
        return result in (0, 234) and needed.value > 0      # 234 = na liście jest więcej programów
    finally:
        manager.RmEndSession(session)


def game_running(root) -> bool:
    if not IS_WINDOWS or root is None:
        return False
    exes = game_exes(root)
    return bool(exes) and files_in_use(exes)
