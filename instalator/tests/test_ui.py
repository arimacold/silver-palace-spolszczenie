"""Testy interfejsu (offscreen): okno, statusy, instalacja z GUI, pogoda, strony, układy, pożegnanie."""
import json
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from sppl import app as appmod  # noqa: E402
from sppl import operations  # noqa: E402
from conftest import pump  # noqa: E402
from sppl.scene import PALETTES, WEATHERS, SceneWidget  # noqa: E402
from sppl.widgets import MessageDialog  # noqa: E402


def test_window_starts_and_detects_game(window, world):
    assert window.game_path == str(world.game)
    assert window.status.state == "none"
    assert window.btn_install.isEnabled()
    assert not window.btn_restore.isEnabled()
    assert "English" in window.hint.text()


def test_install_from_gui_then_restore(window, world):
    window.run_install()
    pump(10.0, lambda: not window.busy and window.status and window.status.state == "current")
    assert window.status.state == "current"
    assert world.pak.read_bytes() == world.polish
    assert "NAJNOWSZĄ" in window.btn_install.text() and not window.btn_install.isEnabled()
    assert window.btn_again.isVisible() and window.btn_again.text() == "ZAINSTALUJ PONOWNIE"
    assert window.scene.mood.name == "triumph"
    assert window.btn_restore.isEnabled()
    window.run_restore()
    pump(10.0, lambda: not window.busy and window.status and window.status.state == "none")
    assert not world.pak.exists()


def test_weather_cycle_and_look(window):
    seen = []
    for _ in range(len(appmod.WEATHER_ORDER)):
        window.cycle_weather()
        seen.append(window.weather_mode)
        pump(0.05)
    assert set(seen) == set(appmod.WEATHER_ORDER)
    assert window.weather_mode == "auto"
    window.seg_look.set_value("he")
    assert window.scene.hero.look == "he" and appmod.settings.load()["look"] == "he"


def test_layout_toggle_keeps_hero_on_rails(window):
    before = window.layout_mode
    window.toggle_layout()
    pump(0.6)
    assert window.layout_mode != before
    assert window.size().width() == appmod.SIZES[window.layout_mode][0]
    assert window.scene.hero.placed
    window.toggle_layout()
    pump(0.3)


def test_no_launch_button_and_farewell_after_install(window, world):
    assert not hasattr(window, "btn_launch")
    window.run_install()
    pump(12.0, lambda: window.scene.hero.mode == "farewell")
    assert window.scene.hero.mode == "farewell"
    window._countdown.cancel()
    pump(2.8)
    assert window.scene.hero.mode == "patrol"


def test_running_game_blocks_buttons(window, monkeypatch):
    """Włączenie gry widać samo z siebie: sprawdzanie chodzi w tle i blokuje przyciski."""
    from sppl import core
    window.watch_game()
    pump(2.0, lambda: window.last_running is not None)
    for module in (core, appmod):
        monkeypatch.setattr(module, "game_running", lambda root: True)
    window.watch_game()
    pump(3.0, lambda: window.status and window.status.state == "running")
    assert window.status.state == "running"
    assert not window.btn_install.isEnabled() and not window.btn_restore.isEnabled()


def test_first_install_needs_consent_once(window, world, monkeypatch):
    asked = []
    monkeypatch.setattr(MessageDialog, "exec", lambda self: asked.append(self.windowTitle()) or self.reject() or 0)
    before = world.tree()
    window.main_action()
    assert not window.busy and len(asked) == 1 and world.tree() == before
    monkeypatch.setattr(MessageDialog, "exec", lambda self: 1)
    assert window.accept_terms()
    monkeypatch.setattr(MessageDialog, "exec", lambda self: asked.append("znowu") or 1)
    assert window.accept_terms() and len(asked) == 1


def test_old_hand_made_pack_can_be_removed(window, world):
    """Paczka wgrana dawniej plikiem .bat: instalator umie ją odinstalować."""
    window.run_install()
    pump(10.0, lambda: not window.busy and window.status and window.status.state == "current")
    world.pak.write_bytes(b"stara paczka z pliku bat" * 100)
    window.refresh_status()
    pump(5.0, lambda: window.status is not None)
    assert window.status.installed and window.btn_restore.isEnabled()
    window.run_restore()
    pump(10.0, lambda: not window.busy and window.status and window.status.state == "none")
    assert not world.pak.exists() and not world.plugin.exists()


def test_not_released_yet_is_not_called_offline(window, world):
    (world.repo / "files" / "manifest.json").unlink()
    window.fetched_at = 0
    recheck(window, "offline")
    assert "NIEWYDANE" in window.status.message and window.status.action == "recheck"


def test_log_card_shows_lines(window):
    window.log.info("test-wpis-do-dziennika")
    pump(0.3)
    assert "test-wpis-do-dziennika" in window.log_card.view.toPlainText()


def recheck(window, state):
    window.refresh_status()
    pump(5.0, lambda: window.status and window.status.state == state)
    assert window.status.state == state


def test_main_button_says_install_or_update(window, world):
    assert window.btn_install.text() == "ZAINSTALUJ SPOLSZCZENIE" and window.btn_install.attention
    window.main_action()
    assert window.work_kind == "install" and not window.btn_install.isEnabled()
    pump(10.0, lambda: not window.busy and window.status and window.status.state == "current")
    assert "NAJNOWSZĄ" in window.btn_install.text()
    world.publish("1.1", polish=b"POLSKI-PAK-v2-" * 4000)
    recheck(window, "outdated")
    assert window.btn_install.text() == "AKTUALIZUJ DO 1.1" and window.btn_install.isEnabled()
    assert not window.btn_again.isVisible()
    window.main_action()
    assert window.work_kind == "update"
    pump(10.0, lambda: not window.busy and window.status and window.status.state == "current")
    assert world.pak.read_bytes() == b"POLSKI-PAK-v2-" * 4000
    assert "Zaktualizowano do 1.1" in window.detail.text()


def test_clicking_version_explains_it(window, world):
    world.publish("1.0", dialogs=b"POLSKI-TYLKO-DIALOGI-" * 3000)
    recheck(window, "none")
    seg = window.seg_variant
    assert seg.isVisible() and not window.popover.active
    for index, name in ((1, "Tylko dialogi"), (0, "Pełna")):
        QTest.mouseClick(seg, Qt.LeftButton, Qt.NoModifier, QPoint(int(seg.item_center(index)), seg.height() // 2))
        pump(0.4)
        assert window.popover.active and window.popover.info.label == name
        assert window.variant == appmod.VARIANTS[index][0]
    QTest.keyClick(window, Qt.Key_Escape)
    assert not window.popover.active
    pump(0.6)
    assert not window.popover.isVisible()
    QTest.mouseClick(window.dot_variant, Qt.LeftButton)
    assert window.popover.active
    QTest.mouseClick(window.dot_variant, Qt.LeftButton)
    assert not window.popover.active


def test_switching_version_and_reopening(window, world, server):
    """Zmiana wersji: przycisk mówi wprost, co zrobi, a po ponownym otwarciu przełącznik stoi na tym, co jest w grze."""
    dialogs = b"POLSKI-TYLKO-DIALOGI-" * 3000
    world.publish("1.0", dialogs=dialogs)
    recheck(window, "none")
    window.run_install()
    pump(10.0, lambda: not window.busy and window.status and window.status.state == "current")
    requests_before = window.fetched_at
    window.seg_variant.set_value("dialogs")
    pump(3.0, lambda: window.status is not None)
    assert window.fetched_at == requests_before                      # bez ponownego pytania serwera
    assert window.btn_install.text() == "ZMIEŃ NA: TYLKO DIALOGI"
    window.main_action()
    pump(10.0, lambda: not window.busy and window.status and window.status.state == "current")
    assert world.pak.read_bytes() == dialogs and "Tylko dialogi" in window.detail.text()
    appmod.settings.save(variant="full")
    again = appmod.MainWindow(base_url=server.url)
    pump(3.0, lambda: again.status is not None)
    assert again.variant == again.seg_variant.value == "dialogs" and again.status.state == "current"
    again.scene.clock.stop()


def announce_installer(window, world, **data):
    (world.repo / "instalator.json").write_text(json.dumps(data), encoding="utf-8")
    window.installer_checked = False
    window.refresh_status()
    pump(5.0, lambda: window.installer is not None and window.status is not None)


def test_newer_installer_is_announced(window, world, monkeypatch):
    opened = []
    monkeypatch.setattr(appmod.webbrowser, "open", opened.append)
    assert not window.banner.active
    announce_installer(window, world, version="9.9.0", notes="Nowe scenki detektywa.")
    assert window.banner.active and "9.9.0" in window.banner.head
    assert window.btn_install.text() == "ZAINSTALUJ SPOLSZCZENIE"          # starsza wersja nadal działa
    pump(0.5)
    assert window.banner.geometry().right() < window.titlebar.btn_weather.x()
    QTest.mouseClick(window.banner.btn_get, Qt.LeftButton)
    assert opened == [appmod.LATEST_URL]
    QTest.mouseClick(window.banner.btn_close, Qt.LeftButton)
    assert not window.banner.active


def test_same_installer_version_stays_quiet(window, world):
    announce_installer(window, world, version=appmod.APP_VERSION)
    assert not window.banner.active


def test_too_old_installer_cannot_install(window, world, monkeypatch):
    opened = []
    monkeypatch.setattr(appmod.webbrowser, "open", opened.append)
    announce_installer(window, world, version="9.9.0", min_version="9.0.0")
    assert window.btn_install.text() == "POBIERZ NOWY INSTALATOR"
    window.main_action()
    assert opened and not window.busy
    assert not window.banner.btn_close.isVisible()


def test_cancel_button_stops_download(window, world, monkeypatch):
    reached = []
    real = operations.Engine.install

    def slow(self):
        reached.append(1)
        while not window.cancelled.is_set():
            time.sleep(0.01)
        return real(self)
    monkeypatch.setattr(operations.Engine, "install", slow)
    window.run_install()
    pump(3.0, lambda: bool(reached))
    assert "ANULUJ" in window.btn_restore.text() and window.btn_restore.isEnabled()
    QTest.mouseClick(window.btn_restore, Qt.LeftButton)
    pump(5.0, lambda: not window.busy and window.status is not None)
    assert not world.pak.exists()
    assert window.detail.text() == "Anulowano operację." and window.status.state == "none"


def test_escape_in_version_warning_means_wait(window, monkeypatch):
    """Zamknięcie pytania (Esc, ✕) nie może oznaczać zgody na instalację w niepasującej wersji gry."""
    monkeypatch.setattr(MessageDialog, "exec", lambda self: self.reject() or 0)
    assert window.ask_install_anyway("modyfikacja", "x.pak") is False
    monkeypatch.setattr(MessageDialog, "exec", lambda self: self._cancel() or 0)
    assert window.ask_install_anyway("wersja", "1.0.1.16|1.0.2.0") is True


def test_mood_for_clock():
    assert [appmod.mood_for(h) for h in (6, 12, 19, 2)] == ["dawn", "day", "dusk", "night"]


@pytest.fixture
def bare_scene(qapp):
    scene = SceneWidget(None, "day")
    scene.resize(600, 890)
    scene.hero.set_rails({"title": (150, 450, 200), "bar": (60, 540, 600), "corner": (570, 20)})
    yield scene
    scene.clock.stop()


@pytest.mark.parametrize("mood", sorted(PALETTES))
def test_scene_renders_every_mood_and_weather(bare_scene, mood):
    bare_scene.set_mood(mood)
    for weather in WEATHERS:
        bare_scene.weather.set_mode(weather)
        for _ in range(3):
            bare_scene.tick()
        assert not bare_scene.grab().isNull()


def test_scene_effects_and_hero_modes(bare_scene):
    bare_scene.flash()
    bare_scene.weather.rainbow()
    for mode in ("bar", "celebrate", "patrol"):
        bare_scene.hero.set_mode(mode)
        for _ in range(30):
            bare_scene.hero.update(1 / 30)
    assert not bare_scene.grab().isNull()


@pytest.mark.parametrize("look", ("she", "he"))
def test_every_act_and_reaction_draws(bare_scene, look):
    from PySide6.QtGui import QPainter, QPixmap

    from sppl import hero as hero_module
    hero = bare_scene.hero
    hero.look = look
    canvas = QPixmap(600, 890)
    for name in hero_module.ACTS:
        hero._start(name)
        for _ in range(12):
            hero.update(0.12)
            painter = QPainter(canvas)
            hero.draw(painter, bare_scene.mood)
            painter.end()
    for name in hero_module.WINDOW_REACTIONS:
        hero.react(name)
        hero.update(0.05)
    for _ in range(9):
        hero.poke_at(*hero.head_at)
        hero.poke_at(hero.x, hero.y - 30)
        hero.update(0.3)


def test_frame_is_fast_enough(bare_scene):
    """Klatka z deszczem i detektywem ma się mieścić w budżecie płynnej animacji."""
    bare_scene.weather.set_mode("storm")
    for _ in range(40):
        bare_scene.step(1 / 60)
    bare_scene.grab()
    times = []
    for _ in range(40):
        t = time.perf_counter()
        bare_scene.step(1 / 60)
        bare_scene.grab()
        times.append(time.perf_counter() - t)
    times.sort()
    print(f"klatka: mediana {times[20] * 1000:.1f} ms, najgorsza {times[-1] * 1000:.1f} ms")
    assert times[20] < 0.030
