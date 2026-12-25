"""Udawana gra Silver Palace + repozytorium spolszczenia serwowane po HTTP – jak na GitHubie."""
import functools
import hashlib
import http.server
import json
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sppl.core import MOD_FILE, MOD_PAK  # noqa: E402

PLUGIN = json.dumps({"FileVersion": 3, "FriendlyName": "Silver Palace PL", "EnabledByDefault": True}).encode()


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class World:
    def __init__(self, tmp: Path, build: str = "1.0.1.16"):
        self.tmp = tmp
        self.launcher = tmp / "Program Files" / "SilverPalaceLauncherGlobal"
        self.game = self.launcher / "Silver Palace" / "SilverPalace"
        (self.game / "Content" / "Paks").mkdir(parents=True)
        (self.game / "Binaries" / "Win64").mkdir(parents=True)
        self.exe = self.game / "Binaries" / "Win64" / "SilverPalaceClient-Win64-Shipping.exe"
        self.exe.write_bytes(b"MZ")
        self.base = self.game / "Content" / "Paks" / "pakchunk0-Project-WindowsClient.pak"
        self.base.write_bytes(b"GRA" * 100)
        self.repo = tmp / "repo"
        self.polish, self.dialogs = b"POLSKI-PAK-v1-" * 4000, b"TYLKO-DIALOGI-" * 3000
        self.set_build(build, "1.0.1.14")

    def set_build(self, build: str, texts: str = "") -> None:
        (self.game / "Saved" / "Version").mkdir(parents=True, exist_ok=True)
        (self.game / "Saved" / "Version" / "Version.txt").write_text(build, encoding="utf-8")
        folder = self.game / "Saved" / "PersistentDownloadDir" / "Paks"
        for number, name in ((build, "Script_Release"), (texts, "Text")):
            if number:
                place = folder / f"Base-{number}-{name}-001"
                place.mkdir(parents=True, exist_ok=True)
                (place / f"pakchunk0-{name}-WindowsClient_1_P.pak").write_bytes(b"x")

    @property
    def pak(self) -> Path:
        return self.game / MOD_PAK

    @property
    def plugin(self) -> Path:
        return self.game / MOD_FILE

    def tree(self) -> dict:
        """Wszystkie pliki i foldery gry – do porównania przed instalacją i po odinstalowaniu."""
        return {str(p.relative_to(self.game)): p.read_bytes() if p.is_file() else None for p in self.game.rglob("*")}

    def publish(self, version: str = "1.0", polish: bytes = None, dialogs: bytes = None, build: str = "1.0.1.16",
                texts: str = "1.0.1.14", split: int = 0, single: bool = False, installer_version: str = "",
                notes: str = "Pierwsze wydanie.") -> None:
        files = self.repo / "files"
        entries = []

        def put(source: str, blob: bytes) -> dict:
            place = files / source
            place.parent.mkdir(parents=True, exist_ok=True)
            entry = {"source": source, "sha256": sha(blob), "size": len(blob)}
            if split and len(blob) > split:
                entry["parts"] = []
                for i in range(0, len(blob), split):
                    part = f"{source}.{i // split + 1:03d}"
                    (files / part).write_bytes(blob[i:i + split])
                    entry["parts"].append(part)
            else:
                place.write_bytes(blob)
            return entry

        plugin = put("SpLocalContent.uplugin", PLUGIN)
        for vid, blob in (("full", polish or self.polish), ("dialogs", dialogs or self.dialogs)):
            if vid == "full" or not single:
                entries.append({"id": vid, "label": vid, "files": {MOD_PAK: put(f"{vid}/SilverPalacePL_99_P.pak", blob),
                                                                   MOD_FILE: plugin}})
        manifest = {"schema": 1, "version": version, "game_build": build, "builds": [build], "texts": texts, "slot": "en",
                    "notes": notes, "installer_version": installer_version, "files": entries[0]["files"], "variants": entries}
        (files / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


class Server:
    def __init__(self, directory: Path):
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(directory))
        handler.func.log_message = lambda *a, **k: None
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}/"

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    w = World(tmp_path)
    w.publish()
    return w


@pytest.fixture
def server(world):
    s = Server(world.repo)
    yield s
    s.stop()


# ------------------------------------------------------------------ okno (bez pokazywania na ekranie)
@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def pump(seconds: float, until=None) -> None:
    from PySide6.QtCore import QCoreApplication

    end = time.time() + seconds
    while time.time() < end:
        QCoreApplication.processEvents()
        if until is not None and until():
            return
        time.sleep(0.005)


@pytest.fixture
def window(qapp, world, server, monkeypatch):
    from PySide6.QtCore import Qt

    from sppl import app as appmod
    from sppl.widgets import MessageDialog

    monkeypatch.setattr(appmod, "find_game_path", lambda: str(world.game))
    monkeypatch.setattr(appmod, "SCREEN_MARGIN", -400)
    monkeypatch.setattr(MessageDialog, "exec", lambda self: 1)
    w = appmod.MainWindow(base_url=server.url)
    w.setAttribute(Qt.WA_DontShowOnScreen)
    w.show()
    pump(3.0, lambda: w.status is not None)
    yield w
    w.busy = False
    w.close()
    pump(0.1)
