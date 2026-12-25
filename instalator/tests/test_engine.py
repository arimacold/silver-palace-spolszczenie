import json
import os
import shutil
import subprocess
import sys
import threading

import pytest

from conftest import PLUGIN, Server, sha
from sppl import elevate, operations
from sppl.core import (ALLOWED, MOD_FILE, MOD_PAK, Cancelled, Change, Journal, LocalState, Manifest, OperationError,
                       compute_status, data_root, files_in_use, game_lock, is_valid_game_path, resolve_game_root)
from sppl.operations import Engine, fetch_installer_info, fetch_server_manifest


def engine(world, server, **options):
    options.setdefault("confirm", lambda kind, detail: False)
    return Engine(world.game, lambda value, text: None, base_url=server.url, **options)


def status(world, server, selected="full"):
    return compute_status(world.game, fetch_server_manifest(server.url) if server else None, selected)


def test_install_and_uninstall_leaves_game_untouched(world, server):
    before = world.tree()
    assert status(world, server).state == "none"
    engine(world, server).install()
    assert world.pak.read_bytes() == world.polish and world.plugin.read_bytes() == PLUGIN
    assert {k: v for k, v in world.tree().items() if not k.startswith("Mods")} == before
    assert status(world, server).state == "current"
    assert engine(world, server).restore() == []
    assert world.tree() == before
    assert status(world, server).state == "none"
    with pytest.raises(OperationError):
        engine(world, server).restore()


def test_update_switch_and_offline(world, server):
    engine(world, server).install()
    assert status(world, server, "dialogs").state == "switch"
    engine(world, server, variant="dialogs").install()
    assert world.pak.read_bytes() == world.dialogs
    assert status(world, server, "dialogs").state == "current"
    world.publish("1.1", polish=b"NOWE" * 5000, dialogs=b"DIAL" * 5000)
    s = status(world, server, "dialogs")
    assert (s.state, s.local_version, s.server_version, s.action) == ("outdated", "1.0", "1.1", "update")
    engine(world, server, variant="dialogs").install()
    assert world.pak.read_bytes() == b"DIAL" * 5000
    assert status(world, None).state == "unknown"


def test_offline_reinstall_from_cache(world, server):
    engine(world, server).install()
    shutil.rmtree(world.game / "Mods")
    s = status(world, server)
    assert s.state == "restored" and s.cached
    server.stop()
    Engine(world.game, lambda v, t: None, base_url="http://127.0.0.1:9/").install()
    assert world.pak.read_bytes() == world.polish


def test_missing_plugin_file(world, server):
    engine(world, server).install()
    world.plugin.unlink()
    assert status(world, server).state == "restored"
    engine(world, server).install()
    assert status(world, server).state == "current"


def test_older_hand_installed_pack_is_recognised(world, server):
    """Paczka wgrana ręcznie (WGRAJ_DO_GRY.bat): instalator jej nie zna, ale umie ją zaktualizować i usunąć."""
    world.pak.parent.mkdir(parents=True)
    world.pak.write_bytes(b"stara")
    world.plugin.write_bytes(PLUGIN)
    s = status(world, server)
    assert s.state == "outdated" and s.local_version == "?" and s.installed
    engine(world, server).restore()
    assert not (world.game / "Mods").exists()


def test_game_update(world, server):
    world.set_build("1.0.1.20")                 # poprawka bez nowych tekstów – spolszczenie nadal pasuje
    assert status(world, server).state == "none"
    engine(world, server).install()
    world.set_build("1.0.2.1", "1.0.2.1")
    s = status(world, server)
    assert s.state == "game_updated" and s.installed and "odinstalować" in s.sub
    asked = []
    with pytest.raises(OperationError):
        engine(world, server, confirm=lambda *a: asked.append(a)).install()
    assert asked == [("wersja", "1.0.1.16|1.0.2.1")]
    engine(world, server, confirm=lambda *a: True).install()
    engine(world, server).restore()
    assert status(world, server).state == "game_updated" and not status(world, server).installed
    world.publish("2.0", build="1.0.2.1", texts="1.0.2.1")
    assert status(world, server).state == "none"


def test_other_modification_comes_back(world, server):
    other = json.dumps({"FriendlyName": "Other"}).encode()
    world.plugin.parent.mkdir(parents=True)
    world.plugin.write_bytes(other)
    extra = world.pak.parent / "Other_P.pak"
    extra.parent.mkdir(parents=True)
    extra.write_bytes(b"inne")
    before = world.tree()
    assert status(world, server).state == "foreign"
    with pytest.raises(OperationError):
        engine(world, server).install()
    assert world.tree() == before
    engine(world, server, confirm=lambda *a: True).install()
    engine(world, server, confirm=lambda *a: True).install()        # druga instalacja nie gubi kopii
    engine(world, server).restore()
    assert world.tree() == before


def test_split_and_corrupted_download(world, server):
    world.publish("1.0", split=20000)
    engine(world, server).install()
    assert world.pak.read_bytes() == world.polish
    before = world.tree()
    world.publish("1.2", polish=b"Z" * 1000)
    (world.repo / "files" / "full" / "SilverPalacePL_99_P.pak").write_bytes(b"popsute")
    with pytest.raises(OperationError, match="uszkodzony"):
        engine(world, server).install()
    assert world.tree() == before


def test_cancel_and_crash_recovery(world, server, monkeypatch):
    before, event = world.tree(), threading.Event()
    event.set()
    with pytest.raises(Cancelled):
        engine(world, server, cancelled=event).install()
    assert world.tree() == before

    # „zanik prądu” w połowie: paczka jest, pliku dodatku brak, dziennik został
    source = world.tmp / "p"
    source.write_bytes(world.polish)
    journal = Journal(world.game)
    journal.prepare([(world.pak, None, [sha(world.polish)]), (world.plugin, None, [sha(PLUGIN)])])
    world.pak.parent.mkdir(parents=True)
    shutil.copy(source, world.pak)
    assert Journal(world.game).recover()
    assert world.tree() == before


def test_write_failure_rolls_back(world, server, monkeypatch):
    engine(world, server).install()
    before = world.tree()
    world.publish("1.1", polish=b"NOWE" * 5000)
    from sppl import core
    real, calls = core.atomic_copy, []

    def failing(source, target):
        if str(target).startswith(str(world.game)):
            calls.append(target)
            if len(calls) == 1:
                raise PermissionError(13, "zablokowany", str(target))
        return real(source, target)
    monkeypatch.setattr(core, "atomic_copy", failing)
    with pytest.raises(PermissionError):
        engine(world, server).install()
    assert world.tree() == before


def test_running_game(world, server, monkeypatch):
    monkeypatch.setattr(operations, "game_running", lambda root: True)
    with pytest.raises(OperationError, match="uruchomione"):
        engine(world, server).install()
    assert not files_in_use([world.exe])
    if os.name == "nt":
        copy = world.exe
        copy.unlink()
        shutil.copy(os.path.join(os.environ["SystemRoot"], "System32", "ping.exe"), copy)
        process = subprocess.Popen([str(copy), "-n", "20", "127.0.0.1"], stdout=subprocess.DEVNULL)
        try:
            assert compute_status(world.game, None).state == "running"
        finally:
            process.kill()
            process.wait()
        assert compute_status(world.game, None).state != "running"


def test_lock(world, server):
    with game_lock(world.game), pytest.raises(OperationError, match="Inny instalator"):
        engine(world, server).install()


# ---------------------------------------------------------------- pomocnik z uprawnieniami
def test_helper_process(world, server, monkeypatch):
    """Cała droga przez drugi proces – tak jak po zgodzie w oknie Windows (tu bez podnoszenia uprawnień)."""
    before = world.tree()
    monkeypatch.setattr(elevate, "writable", lambda root: False)
    real = elevate.run_job
    monkeypatch.setattr(elevate, "run_job", lambda r, d, c, h, verb: real(r, d, c, h, "open"))
    engine(world, server).install()
    assert world.pak.read_bytes() == world.polish and status(world, server).state == "current"
    engine(world, server).restore()
    assert world.tree() == before
    assert not list((data_root(world.game) / "zlecenie").iterdir())



@pytest.fixture
def locked(world):
    """Folder gry naprawdę bez prawa zapisu, jak w „Program Files” (nie udawany – udawany nie wykrył zawieszenia)."""
    if sys.platform != "win32":
        pytest.skip("uprawnienia Windows")
    def icacls(*arguments):
        subprocess.run(["icacls", str(world.game), *arguments], check=True, capture_output=True)
    icacls("/deny", "*S-1-1-0:(OI)(CI)(WD,AD)")
    yield lambda: icacls("/remove:d", "*S-1-1-0")
    icacls("/remove:d", "*S-1-1-0")


def in_time(work, seconds=20):
    """Uruchamia pracę w wątku; zawieszenie = błąd testu, a nie wieczne czekanie."""
    result = []
    def run():
        try:
            result.append(work())
        except Exception as error:
            result.append(error)
    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(seconds)
    assert not thread.is_alive(), "zawieszenie"
    return result[0]


def test_protected_folder_is_detected_at_once(world, locked):
    assert in_time(lambda: elevate.writable(world.game), 5) is False
    locked()
    assert elevate.writable(world.game) is True


def test_protected_folder_install(world, server, locked, monkeypatch):
    before, steps, real = world.tree(), [], elevate.run_job
    def consent(root, data, changes, hwnd, verb):
        assert verb == "runas"
        locked()                                    # „Tak” w oknie Windows
        real(root, data, changes, hwnd, "open")
    monkeypatch.setattr(elevate, "run_job", consent)
    installer = Engine(world.game, lambda value, text: steps.append(text), base_url=server.url, confirm=lambda *a: False)
    assert isinstance(in_time(installer.install), Manifest)
    assert "Potwierdź zapis w oknie Windows…" in steps
    assert world.pak.read_bytes() == world.polish and status(world, server).state == "current"
    engine(world, server).restore()
    assert world.tree() == before


def test_protected_folder_refusal_and_cancel(world, server, locked, monkeypatch):
    before = world.tree()
    def refuse(*a):
        raise OperationError("nie dostał zgody")
    monkeypatch.setattr(elevate, "launch", refuse)
    assert "zgody" in str(in_time(engine(world, server).install))
    installer = engine(world, server)
    installer.progress = lambda value, text: "Potwierdź" in text and installer.cancelled.set()
    assert isinstance(in_time(installer.install), Cancelled)
    assert world.tree() == before


def job(world, **change):
    data = data_root(world.game)
    folder = data / "zlecenie"
    folder.mkdir(parents=True, exist_ok=True)
    source = data / "payload" / "x.pl"
    source.parent.mkdir(exist_ok=True)
    source.write_bytes(b"abc")
    entry = {"target": MOD_PAK, "before": None, "source": str(source), "after": sha(b"abc"), **change}
    path = folder / "0123456789abcdef.json"
    path.write_text(json.dumps({"root": str(world.game), "data": str(data), "changes": [entry]}), encoding="utf-8")
    code = elevate.helper(str(path))
    return code, json.loads(path.with_suffix(".wynik").read_text(encoding="utf-8"))


def test_helper_refuses_anything_else(world):
    before = world.tree()
    outside = world.tmp / "obcy.pl"
    outside.write_bytes(b"abc")
    for change in ({"target": "Content/Paks/pakchunk0-Project-WindowsClient.pak"}, {"target": "../../x.pak"},
                   {"source": str(outside)}, {"after": sha(b"inne")}, {"source": None}):
        code, answer = job(world, **change)
        assert code == 1 and not answer["ok"], change
    assert world.tree() == before
    assert elevate.helper(str(outside)) == 2
    assert job(world)[0] == 0 and world.pak.read_bytes() == b"abc"


def test_manifest_guards(world, server):
    good = json.loads((world.repo / "files" / "manifest.json").read_text("utf-8"))
    assert Manifest.parse(good).variant.pak.sha256 == sha(world.polish)
    assert Manifest.parse(Manifest.parse(good).dump()).texts == "1.0.1.14"
    entry = good["variants"][0]["files"][MOD_PAK]
    for bad in ("../x.pak", "Content/Paks/x.pak", "Binaries/Win64/x.exe", "C:/x"):
        files = {MOD_FILE: entry, bad: entry}
        with pytest.raises(OperationError):
            Manifest.parse({"version": "1", "files": files})
    with pytest.raises(OperationError):
        Manifest.parse({**good, "schema": 2})
    with pytest.raises(OperationError):
        Manifest.parse({"version": "1", "files": {MOD_PAK: entry}})


def test_finding_game(world):
    for place in (world.game, world.launcher, world.launcher / "Silver Palace", world.game / "Content" / "Paks",
                  world.game / "Binaries" / "Win64", world.launcher.parent):
        assert resolve_game_root(place) == world.game, place
    (world.tmp / "obok").mkdir()
    assert resolve_game_root(world.tmp / "obok") is None
    assert not is_valid_game_path(world.launcher)
    assert set(ALLOWED) == {MOD_PAK, MOD_FILE}


def test_installer_info(world, server):
    assert fetch_installer_info(server.url) is None
    (world.repo / "instalator.json").write_text(json.dumps({"version": "9.0", "url": "https://zlo.example/x.exe",
                                                            "min_version": "2.0"}), "utf-8")
    info = fetch_installer_info(server.url)
    assert info.newer_than("1.0.0") and info.blocks("1.0.0") and info.url.startswith("https://github.com/arimacold/")


def test_not_released_yet(world, server):
    shutil.rmtree(world.repo / "files")
    with pytest.raises(OperationError, match="nie zostało jeszcze wydane"):
        engine(world, server).install()
    assert LocalState.load(data_root(world.game)).manifest is None
