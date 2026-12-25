"""Zrzuty okna instalatora (bez pokazywania go na ekranie): python tests/ui_preview.py FOLDER SCENARIUSZ…
Scenariusze: wybor, instalacja, baner, szeroki, pory, dialogi (bez podania – wszystkie, po dwa naraz)."""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ALL = ("wybor", "instalacja", "baner", "szeroki", "pory", "dialogi")
out = Path(sys.argv[1] if len(sys.argv) > 1 else "podglady/okno").resolve()
wanted = sys.argv[2:] or list(ALL)
if len(wanted) > 1:
    for i in range(0, len(wanted), 3):
        for job in [subprocess.Popen([sys.executable, __file__, str(out), name]) for name in wanted[i:i + 3]]:
            job.wait()
    sys.exit(0)

tmp = Path(tempfile.mkdtemp(prefix="sp"))
os.environ["LOCALAPPDATA"] = str(tmp / "appdata")
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from PySide6.QtCore import QCoreApplication, QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from sppl import app as appmod, settings  # noqa: E402
from sppl.widgets import MessageDialog  # noqa: E402
from conftest import Server, World  # noqa: E402

out.mkdir(parents=True, exist_ok=True)
world = World(tmp)
world.publish("0.1.0")
server = Server(world.repo)
hour = [22]
clock_mood = appmod.mood_for
appmod.mood_for = lambda _hour=None: clock_mood(hour[0])
appmod.find_game_path = lambda: str(world.game)
appmod.SCREEN_MARGIN = -400
real_exec = MessageDialog.exec
MessageDialog.exec = lambda self: 1
appmod.MainWindow.offer_auto_close = lambda self: None
app = QApplication([])


def pump(seconds, until=None):
    end = time.time() + seconds
    while time.time() < end and not (until and until()):
        QCoreApplication.processEvents()
        time.sleep(0.004)


def shot(widget, name):
    widget.grab().save(str(out / f"{name}.png"))


def window(layout="tall", weather="clear", look="she", wait=3.4):
    settings.save(layout=layout, weather=weather, look=look)
    w = appmod.MainWindow(base_url=server.url)
    w.scene.hour = hour[0] + 0.35
    w.setAttribute(Qt.WA_DontShowOnScreen)
    w.show()
    pump(wait)
    return w


def wybor():
    w = window()
    shot(w, "wybor_start")
    seg = w.seg_variant
    QTest.mouseClick(seg, Qt.LeftButton, Qt.NoModifier, QPoint(int(seg.item_center(1)), seg.height() // 2))
    pump(1.0)
    shot(w, "wybor_dialogi")


def instalacja():
    hour[0] = 18
    w = window()
    w.run_install()
    pump(8.0, lambda: not w.busy and w.status is not None)
    pump(1.6)
    shot(w, "instalacja_gotowe")
    world.publish("0.2.0", polish=b"POLSKI-PAK-v2-" * 4000)
    w.mood_hold = 0.01
    w.scene.hero.set_mode("patrol")
    w.refresh_status()
    pump(3.0)
    w.busy, w.work_kind = True, "update"
    w.refresh_buttons()
    w.scene.hero.set_mode("bar")
    w.track.set_value(0.58)
    w.detail.setText("Pobieranie: 1,4 z 2,4 MB")
    pump(4.0)
    shot(w, "instalacja_postep")


def baner():
    hour[0] = 11
    (world.repo / "instalator.json").write_text(json.dumps({"version": "9.9.0", "notes": "Nowe scenki detektywa."}), "utf-8")
    w = window(wait=4.0, look="he")
    shot(w, "baner")
    w.toggle_logs()
    pump(0.7)
    shot(w, "baner_dziennik")


def szeroki():
    w = window(layout="wide", look="he")
    shot(w, "szeroki")


def pory():
    for name, at, weather, look in (("swit", 6, "wind", "she"), ("dzien", 12, "clear", "he"), ("zmierzch", 18, "rain", "she"),
                                    ("snieg", 23, "snow", "he")):
        hour[0] = at
        w = window(weather=weather, look=look, wait=5.5)
        shot(w, f"pora_{name}")
        w.scene.clock.stop()
        w.hide()


def dialogi():
    w = window(wait=1.5)
    MessageDialog.exec = lambda self: (self.setAttribute(Qt.WA_DontShowOnScreen), self.show(), pump(0.8),
                                       shot(self, "dialog_" + self.windowTitle()[:6] + str(len(list(out.iterdir())))), 1)[-1]
    w.accept_terms()
    w.ask_install_anyway("wersja", "1.0.1.16|1.0.2.3")
    w.on_done("restore", [])


globals()[wanted[0]]()
os._exit(0)
