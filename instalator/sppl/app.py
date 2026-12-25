"""Okno główne instalatora spolszczenia Silver Palace (PySide6)."""
from __future__ import annotations

import copy
import ctypes
import datetime
import io
import os
import sys
import threading
import time
import webbrowser
from ctypes import wintypes
from pathlib import Path
from typing import Optional

import requests
from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QIcon
from PySide6.QtWidgets import (QApplication, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QVBoxLayout, QWidget)

from . import __version__, logs, settings
from .core import (AUTHOR, COFFEE_URL, LATEST_URL, NATIVE_NAMES, RAW_URL, REPO_URL, VARIANT_LABELS, Cancelled, Journal,
                   LocalState, OperationError, Status, compute_status, data_root, describe_game_folder, find_game_path,
                   game_lock, game_running, is_valid_game_path, resolve_game_root)
from .elevate import writable
from .operations import Engine, InstallerInfo, fetch_installer_info, fetch_server_manifest
from .scene import WEATHER_ORDER, WEATHERS, FxOverlay, SceneWidget, make_cursor, make_icon
from .widgets import (TITLE_FAMILIES, CountdownToast, GlassCard, GlowButton, IconTile, InfoDot, InfoPopover, LogCard,
                      MessageDialog, PathPill, Pop, ProgressTrack, Segmented, ShadowLabel, StatusBadge, TextLabel, Theme,
                      TitleBar, UpdateBanner, VariantInfo, body_font)

APP_VERSION = __version__
# Dwie wersje spolszczenia; id muszą pasować do tych w manifeście z serwera, nazwy nadaje core.VARIANT_LABELS.
VARIANTS = list(VARIANT_LABELS.items())
VARIANT_IDS = set(VARIANT_LABELS)
VARIANT_INFO = {
    "full": VariantInfo(
        VARIANT_LABELS["full"], "cała gra po polsku",
        ("Dialogi, napisy i dymki", "Zadania i śledztwa", "Menu, przyciski i komunikaty",
         "Umiejętności i wyposażenie", "Przedmioty i ich opisy", "Poradniki i osiągnięcia"),
        ("Głosy postaci", "Napisy na obrazkach", "Teksty jeszcze nieprzetłumaczone"),
        "Czego jeszcze nie ma po polsku, to gra pokaże po angielsku – nic nie znika."),
    "dialogs": VariantInfo(
        VARIANT_LABELS["dialogs"], "fabuła po polsku, interfejs po angielsku",
        ("Dialogi, napisy i dymki", "Zadania i śledztwa", "Streszczenia scen", "Listy, prasa i czytanki",
         "Imiona, miejsca i przeciwnicy"),
        ("Menu, przyciski i komunikaty", "Przedmioty i wyposażenie", "Umiejętności i efekty",
         "Poradniki i osiągnięcia"),
        "Dla grających z angielskimi poradnikami, którzy fabułę chcą mieć po polsku."),
}
STATUS_COLORS = {"running": "#ff9f43", "current": "#3ddc84", "outdated": "#ffc94d", "restored": "#ffc94d",
                 "unknown": "#8fd3ff", "game_updated": "#ff9f43", "foreign": "#ff9f43", "none": "#ff8a7a",
                 "switch": "#8fb8ff", "offline": "#ff7a7a", "no_game": "#ff5d5d", "error": "#ff7a7a"}
STATUS_GLYPHS = {"running": "lock", "current": "check", "outdated": "up", "restored": "redo", "unknown": "check",
                 "game_updated": "warn", "foreign": "warn", "none": "down", "switch": "swap", "offline": "cross",
                 "no_game": "cross", "error": "warn"}
PULSE = ("outdated", "restored", "game_updated", "foreign", "running", "switch")
# Główny przycisk dla każdej akcji ze stanu: (napis, styl, czy przyciąga uwagę)
ACTION_BUTTONS = {
    "install": ("ZAINSTALUJ SPOLSZCZENIE", "primary", True),
    "update": ("AKTUALIZUJ DO {version}", "primary", True),
    "switch": ("ZMIEŃ NA: {label}", "primary", True),
    "reinstall": ("ZAINSTALUJ PONOWNIE", "primary", True),
    "current": ("✓   MASZ NAJNOWSZĄ WERSJĘ", "done", False),
    "recheck": ("SPRAWDŹ PONOWNIE", "primary", False),
    "locate": ("WSKAŻ FOLDER GRY", "primary", True),
    "wait": ("ZAMKNIJ GRĘ, ABY KONTYNUOWAĆ", "primary", False),
}
WORK_LABELS = {"install": "INSTALUJĘ…", "update": "AKTUALIZUJĘ…", "switch": "ZMIENIAM WERSJĘ…",
               "reinstall": "INSTALUJĘ PONOWNIE…", "restore": "ODINSTALOWUJĘ…"}
# pogoda „zamawiana” przez stan instalacji (tylko w trybie Auto)
STATUS_WEATHER = {"outdated": "rain", "game_updated": "storm", "foreign": "fog", "error": "storm"}
SIZES = {"wide": (900, 790), "tall": (600, 960)}
SCREEN_MARGIN = 40
LOOK_NAMES = {"she": "Ona", "he": "On"}
RECHECK_AFTER = 900.0       # po tylu sekundach powrót do okna sprawdza serwer jeszcze raz
MANIFEST_FRESH = 60.0       # tyle sekund zmiana wersji na przełączniku nie pyta serwera ponownie
IDLE_FPS = 24.0             # tyle klatek, gdy instalator jest w tle (oszczędza procesor)
TERMS = 1                   # numer ostrzeżenia przed pierwszą instalacją (większy = pokaż ponownie)


class Bridge(QObject):
    """Most wątek roboczy → interfejs (sygnały są kolejkowane do wątku GUI)."""
    progress = Signal(float, str)
    status = Signal(int, object, object)
    done = Signal(str, object)
    failed = Signal(str, str)
    info = Signal(str, str)
    ask = Signal(object, object)
    installer = Signal(object)
    running = Signal(bool)
    finished = Signal()


def small_label(text: str, bold: bool = False, alpha: int = 215, size: float = 10.0, **options) -> TextLabel:
    return TextLabel(text, body_font(size, bold=bold), alpha, **options)


def round_corners(window: QWidget) -> None:
    """Windows 11: zaokrąglone rogi i cień od systemu. Okno może wtedy być nieprzezroczyste, więc rysuje się
    kilka razy szybciej. Na starszych systemach rogi zostają proste."""
    if sys.platform != "win32" or QGuiApplication.platformName() != "windows":
        return
    try:
        dwm = ctypes.windll.dwmapi
        for attribute, value in ((33, 2), (34, 0x0044301C)):       # zaokrąglenie rogów, kolor cienkiej ramki
            data = ctypes.c_int(value)
            dwm.DwmSetWindowAttribute(ctypes.c_void_p(int(window.winId())), attribute, ctypes.byref(data), 4)
    except Exception:
        pass


def mood_for(hour: Optional[int] = None) -> str:
    """Pora dnia nad miastem według zegara komputera."""
    hour = datetime.datetime.now().hour if hour is None else hour
    if 5 <= hour < 8:
        return "dawn"
    if 8 <= hour < 17:
        return "day"
    if 17 <= hour < 20:
        return "dusk"
    return "night"


class MainWindow(QWidget):
    def __init__(self, base_url: str = RAW_URL):
        super().__init__()
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Window | Qt.WindowMinimizeButtonHint)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.setWindowTitle("Silver Palace – Instalator spolszczenia")
        self.log = logs.setup(f"v{APP_VERSION}")
        app = QApplication.instance()
        if app is not None and "QToolTip" not in app.styleSheet():
            app.setStyleSheet(app.styleSheet() + """
                QToolTip { color: #ffffff; background-color: #1a1f42; border: 1px solid #aebcf0;
                           border-radius: 8px; padding: 7px 9px; font-size: 9.5pt; }""")
        saved = settings.load()
        self.layout_mode = self.initial_layout()
        self.win_w, self.win_h = SIZES[self.layout_mode]
        self.setFixedSize(self.win_w, self.win_h)
        self.base_url = base_url
        self.look = saved.get("look") if saved.get("look") in LOOK_NAMES else "she"
        self.variant = saved.get("variant") if saved.get("variant") in VARIANT_IDS else "full"
        self.weather_mode = saved.get("weather") if saved.get("weather") in WEATHER_ORDER else "auto"
        self.game_path: Optional[str] = None
        self.status: Optional[Status] = None
        self.server = None
        self.installer: Optional[InstallerInfo] = None      # najnowszy instalator (z instalator.json)
        self.installer_checked = False
        self.checked_at = self.fetched_at = 0.0
        self.work_kind = ""           # trwająca operacja: install | update | switch | reinstall | restore
        self.noticed = None           # stan, na który detektyw już zareagował
        self.started = False
        self.keep_progress = False    # pełny pasek po udanej operacji zostaje do następnego sprawdzenia
        self._rails_key = None
        self.busy = self.closing = False
        self.cancelled = threading.Event()
        self.generation = 0
        self.mood_hold = 0.0          # chwilowy nastrój (triumf) – potem wraca pora dnia
        self.last_running = None
        self.watching = False

        Theme.hover_cursor = make_cursor(True)
        Theme.normal_cursor = make_cursor(False)
        Theme.icon = make_icon(64)
        self.setWindowIcon(QIcon(make_icon(256)))
        self.scene = SceneWidget(self, self.base_mood())
        Theme.stage = self.scene
        Theme.motion().driven = True
        self.scene.setGeometry(0, 0, self.win_w, self.win_h)
        self.scene.setCursor(Theme.normal_cursor)
        self.scene.hero.look = self.look
        self.scene.weather.set_mode(self.weather_mode)
        self.scene.weather.on_change = lambda name: self.update_weather_tip()
        Theme.mood = self.scene.mood
        self._build_ui()
        self.overlay = FxOverlay(self.scene, self)
        self.overlay.setGeometry(0, 0, self.win_w, self.win_h)
        self.overlay.raise_()
        self.overlay.cursors = (Theme.normal_cursor, Theme.hover_cursor)
        self.overlay.blocked_click = self.blocked_click

        self.bridge = Bridge()
        self.bridge.progress.connect(self.on_progress)
        self.bridge.status.connect(self.on_status)
        self.bridge.done.connect(self.on_done)
        self.bridge.failed.connect(self.on_failed)
        self.bridge.info.connect(lambda title, text: self.show_message(title, text))
        self.bridge.ask.connect(self.on_ask)
        self.bridge.installer.connect(self.on_installer_info)
        self.bridge.finished.connect(self.on_finished)
        self.bridge.running.connect(self.on_running)

        self.scene.progress_source = self.track.displayed
        self.scene.hooks.append(self._frame)
        self.clock = QTimer(self)
        self.clock.timeout.connect(self.refresh_mood)
        self.clock.start(60_000)
        # plików nie zmieniamy przy włączonej grze: co 3 s pytamy Windows (w tle), czy Silver Palace nie wystartowało
        self.watch = QTimer(self)
        self.watch.timeout.connect(self.watch_game)
        self.watch.start(3000)
        self.update_weather_tip()
        self.refresh_path()
        QTimer.singleShot(0, self.update_rails)
        app.applicationStateChanged.connect(self.on_app_state)
        # światło na finał gotowe na zapas
        QTimer.singleShot(4000, lambda: self.scene.prepare("triumph"))

    def base_mood(self) -> str:
        return mood_for()

    def watch_game(self) -> None:
        if self.busy or self.watching or not self.game_path:
            return
        self.watching = True
        path = self.game_path

        def work():
            try:
                running = game_running(path)
            except OSError:
                running = False
            self.bridge.running.emit(running)

        threading.Thread(target=work, daemon=True).start()

    def on_running(self, running: bool) -> None:
        self.watching = False
        if self.last_running is not None and running != self.last_running and not self.busy:
            self.log.info("Gra %s", "uruchomiona – blokuję instalator" if running else "zamknięta")
            self.refresh_status()
        self.last_running = running

    def refresh_mood(self) -> None:
        if self.mood_hold <= 0 and not self.busy:
            self.scene.set_mood(self.base_mood())

    @staticmethod
    def initial_layout() -> str:
        saved = settings.load().get("layout")
        screen = QApplication.primaryScreen()
        room = screen.availableGeometry().height() if screen else 10_000
        fits_tall = room >= SIZES["tall"][1] + SCREEN_MARGIN
        if saved == "wide":
            return "wide"
        if saved == "tall" and fits_tall:
            return "tall"
        return "tall" if fits_tall else "wide"

    # ------------------------------------------------------------------ budowa UI
    def _build_ui(self) -> None:
        root = QVBoxLayout(self.scene)
        self.root_layout = root
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.titlebar = TitleBar("", self.scene)
        self.titlebar.btn_close.clicked.connect(self.request_close)
        self.titlebar.btn_layout.clicked.connect(self.toggle_layout)
        self.titlebar.btn_weather.clicked.connect(self.cycle_weather)
        root.addWidget(self.titlebar)
        root.addSpacing(30)

        title_font = QFont()
        title_font.setFamilies(TITLE_FAMILIES)
        title_font.setPointSizeF(33)
        title_font.setBold(True)
        title_font.setLetterSpacing(QFont.AbsoluteSpacing, 3.0)
        self.title = ShadowLabel("SILVER PALACE", title_font, QColor("white"), self.scene, shine_every=9.0,
                                 gradient=[(0.0, "#ffffff"), (0.5, "#f6f8ff"), (1.0, "#c3d3fa")])
        self.subtitle = ShadowLabel("INSTALATOR POLSKIEGO TŁUMACZENIA", body_font(10, bold=True, spacing=5.0),
                                    QColor(255, 255, 255, 235), self.scene)
        root.addWidget(self.title)
        root.addWidget(self.subtitle)
        root.addSpacing(12)

        body = QVBoxLayout()
        body.setContentsMargins(56, 0, 56, 0)
        body.setSpacing(0)
        self.body_layout = body

        card = GlassCard(self.scene)
        grid = QGridLayout(card)
        grid.setContentsMargins(26, 18, 26, 16)
        grid.setHorizontalSpacing(24)
        grid.setVerticalSpacing(7)
        self.card_grid = grid
        self.lbl_look = small_label("TWÓJ DETEKTYW", True, 150, 8.5)
        self.seg_look = Segmented(list(LOOK_NAMES.items()), self.look, card)
        self.seg_look.setToolTip("Tylko wygląd instalatora: kto oprowadza Cię po Silvernii.\n"
                                 "Spolszczenie jest to samo.")
        self.seg_look.changed.connect(self.on_look)
        self.variant_box = QWidget(card)
        row = QHBoxLayout(self.variant_box)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self.lbl_variant = small_label("WERSJA SPOLSZCZENIA", True, 150, 8.5)
        self.dot_variant = InfoDot("Co dokładnie jest po polsku w każdej wersji?")
        self.dot_variant.clicked.connect(self.toggle_variant_info)
        row.addWidget(self.lbl_variant)
        row.addWidget(self.dot_variant)
        row.addStretch()
        self.seg_variant = Segmented(VARIANTS, self.variant, card)
        self.seg_variant.setToolTip("Kliknij wersję, aby zobaczyć, co dokładnie jest w niej po polsku.")
        self.seg_variant.changed.connect(self.on_variant)
        self.seg_variant.picked.connect(self.show_variant_info)
        self.lbl_game = small_label("FOLDER GRY", True, 150, 8.5)
        self.hint = small_label("", False, 190, 9.5, wrap=True, align=Qt.AlignLeft | Qt.AlignTop)
        self.hint.setContentsMargins(2, 6, 0, 4)
        path_row = QHBoxLayout()
        path_row.setSpacing(8)
        self.pill = PathPill(card)
        self.btn_browse = GlowButton("Zmień folder", "ghost", height=38, size=9.5)
        self.btn_open = GlowButton("Otwórz", "ghost", height=38, size=9.5)
        self.btn_browse.setFixedWidth(116)
        self.btn_open.setFixedWidth(88)
        self.btn_browse.clicked.connect(self.browse_path)
        self.btn_open.clicked.connect(self.open_folder)
        path_row.addWidget(self.pill, 1)
        path_row.addWidget(self.btn_browse)
        path_row.addWidget(self.btn_open)
        self.path_row = path_row
        line = QFrame(card)
        line.setFixedHeight(1)
        line.setStyleSheet("background: rgba(255,255,255,40);")
        self.card_line = line
        self.badge = StatusBadge(card)
        self.btn_notes = GlowButton("Co nowego?", "ghost", card, height=32, size=9)
        self.btn_notes.setFixedWidth(104)
        self.btn_notes.clicked.connect(self.show_notes)
        self.btn_notes.hide()
        body.addWidget(card)
        body.addSpacing(70)   # tu detektyw przelatuje z tytułu na pasek (indeks 1, zmieniany w apply_layout)

        self.progress_card = GlassCard(self.scene)
        pv = QVBoxLayout(self.progress_card)
        pv.setContentsMargins(22, 16, 22, 10)
        pv.setSpacing(6)
        self.track = ProgressTrack(self.progress_card)
        self.progress_card.phase = 3.1      # iskry na krawędziach kart nie biegną równocześnie
        self.detail = small_label("Gotowy.", False, 200, 9.5, align=Qt.AlignCenter, fade=True)
        pv.addWidget(self.track)
        pv.addWidget(self.detail)

        self.btn_holder = QWidget(self.scene)
        box = QVBoxLayout(self.btn_holder)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(2)
        self.btn_install = GlowButton("SPRAWDZAM…", "primary", height=54, size=12.5)
        self.btn_again = GlowButton("ZAINSTALUJ PONOWNIE", "ghost", height=42, size=9.5)
        self.btn_restore = GlowButton("✕   ODINSTALUJ SPOLSZCZENIE", "ghost", height=42, size=9.5)
        for button in (self.btn_again, self.btn_restore):
            button.setFont(body_font(9.5, bold=True, spacing=0.6))
        self.btn_install.clicked.connect(self.main_action)
        self.btn_again.clicked.connect(self.run_install)
        self.btn_restore.clicked.connect(self.restore_or_cancel)
        self.btn_again.hide()
        second = QHBoxLayout()
        second.setSpacing(0)
        second.addWidget(self.btn_again, 1)
        second.addWidget(self.btn_restore, 1)
        self.btn_row = second
        box.addWidget(self.btn_install)
        box.addLayout(second)

        # dziennik: pływający panel otwierany ikonką w stopce (nie zabiera miejsca w układzie)
        self.log_card = LogCard(self.scene, self.log_context, closable=True)
        self.log_card.close_requested.connect(self.hide_logs)
        self.log_card.hide()
        self.log_pop = Pop(self.scene)
        self.logs_open = False
        self.lower = QGridLayout()
        self.lower.setContentsMargins(0, 0, 0, 0)
        body.addLayout(self.lower, 1)
        root.addLayout(body, 1)

        footer = QHBoxLayout()
        footer.setContentsMargins(40, 0, 40, 10)
        footer.setSpacing(12)
        self.tile_guide = IconTile("guide", "Strona projektu – opis i pomoc", self.scene)
        self.tile_support = IconTile("support", "Wesprzyj projekt – postaw kawę dla Arimy", self.scene)
        self.tile_logs = IconTile("logs", "Dziennik instalatora – log na żywo, Kopiuj i Folder (do zgłoszeń)", self.scene)
        self.tile_guide.clicked.connect(lambda: self.open_link(REPO_URL, "guide"))
        self.tile_support.clicked.connect(lambda: self.open_link(COFFEE_URL, "coffee"))
        self.tile_logs.clicked.connect(self.toggle_logs)
        self.lbl_version = small_label(f"v{APP_VERSION}", False, 130, 8.5)
        self.lbl_version.setFixedWidth(112)
        self.lbl_version.setToolTip(f"Wersja instalatora. Spolszczenie i instalator: {AUTHOR}")
        balance = QWidget(self.scene)
        balance.setFixedWidth(112)
        footer.addWidget(self.lbl_version)
        footer.addStretch()
        footer.addWidget(self.tile_guide)
        footer.addWidget(self.tile_support)
        footer.addWidget(self.tile_logs)
        footer.addStretch()
        footer.addWidget(balance)
        root.addLayout(footer)
        self.popover = InfoPopover(self.scene)
        self.popover.partners = (self.seg_variant, self.dot_variant)
        self.banner = UpdateBanner(self.scene)
        self.banner.download.connect(self.open_installer_page)
        self.update_hint()
        self.apply_layout(self.layout_mode, initial=True)

    # ------------------------------------------------------------------ układ okna
    def toggle_layout(self) -> None:
        if not self.busy:
            self.apply_layout("tall" if self.layout_mode == "wide" else "wide")
            self.scene.hero.react("layout")

    def apply_layout(self, mode: str, initial: bool = False) -> None:
        """Te same widżety w układzie pionowym albo poziomym (rozmiary w SIZES)."""
        self.popover.dismiss()
        tall = mode == "tall"
        self.layout_mode = mode
        self.win_w, self.win_h = SIZES[mode]
        grid = self.card_grid
        while grid.count():
            grid.takeAt(0)
        if tall:                            # napis obok przełącznika
            grid.setContentsMargins(22, 18, 22, 20)
            grid.addWidget(self.lbl_look, 0, 0)
            grid.addWidget(self.seg_look, 0, 1, Qt.AlignRight)
            grid.addWidget(self.variant_box, 1, 0, Qt.AlignVCenter)
            grid.addWidget(self.seg_variant, 1, 1, Qt.AlignRight)
        else:                               # szerokie okno: przełączniki w jednym rzędzie, napisy nad nimi
            grid.setContentsMargins(26, 14, 26, 12)
            grid.addWidget(self.lbl_look, 0, 0, Qt.AlignLeft | Qt.AlignVCenter)
            grid.addWidget(self.variant_box, 0, 1)
            grid.addWidget(self.seg_look, 1, 0, Qt.AlignLeft)
            grid.addWidget(self.seg_variant, 1, 1, Qt.AlignRight)
        grid.setColumnStretch(0, 1)
        grid.addWidget(self.hint, 2, 0, 1, 2)
        grid.addWidget(self.lbl_game, 3, 0, 1, 2)
        grid.addLayout(self.path_row, 4, 0, 1, 2)
        grid.addWidget(self.card_line, 5, 0, 1, 2)
        grid.addWidget(self.badge, 6, 0, 1, 2)
        grid.addWidget(self.btn_notes, 6, 1, Qt.AlignRight | Qt.AlignVCenter)
        margin = 32 if tall else 48
        self.body_layout.setContentsMargins(margin, 0, margin, 0)
        self.body_layout.itemAt(1).spacerItem().changeSize(0, 84 if tall else 60)
        grid.setVerticalSpacing(9 if tall else 7)
        self.root_layout.itemAt(1).spacerItem().changeSize(0, 92 if tall else 56)
        lower = self.lower
        while lower.count():
            lower.takeAt(0)
        for i in range(4):
            lower.setRowStretch(i, 0)
            lower.setColumnStretch(i, 0)
        lower.setVerticalSpacing(8)
        lower.setRowStretch(2, 1)
        if tall:
            lower.addWidget(self.progress_card, 0, 0)
            lower.addWidget(self.btn_holder, 1, 0)
            lower.setColumnStretch(0, 1)
        else:
            lower.setHorizontalSpacing(14)
            lower.addWidget(self.progress_card, 0, 1)
            lower.addWidget(self.btn_holder, 1, 1)
            for column, stretch in ((0, 1), (1, 5), (2, 1)):
                lower.setColumnStretch(column, stretch)
        self.btn_install.set_face_height(54 if tall else 52)
        self.btn_restore.set_face_height(42 if tall else 40)
        self.btn_again.set_face_height(42 if tall else 40)
        self.banner.move(46, self.banner.y())
        self.banner.fit(self.win_w - 46 - 166)
        self.body_layout.invalidate()
        self.titlebar.btn_layout.tall = not tall
        self.titlebar.btn_layout.update()
        if hasattr(self, "overlay"):
            centre = self.frameGeometry().center() if self.isVisible() else None
            self.setFixedSize(self.win_w, self.win_h)
            self.scene.setGeometry(0, 0, self.win_w, self.win_h)
            self.overlay.setGeometry(0, 0, self.win_w, self.win_h)
            if centre is not None:
                geo = self.frameGeometry()
                geo.moveCenter(centre)
                area = (self.screen() or QApplication.primaryScreen()).availableGeometry()
                self.move(max(area.left(), min(geo.x(), area.right() - self.win_w)),
                          max(area.top(), min(geo.y(), area.bottom() - self.win_h)))
            hero = self.scene.hero
            hero.placed, hero.jump, hero.rail = False, None, "title"
            hero.flight = None
        self.scene.layout().activate()
        QTimer.singleShot(0, self.update_rails)
        QTimer.singleShot(80, self.update_rails)
        if self.logs_open:
            QTimer.singleShot(0, self.place_logs)
        if not initial:
            settings.save(layout=mode)

    # ------------------------------------------------------------------ dziennik (panel z ikonki)
    def toggle_logs(self) -> None:
        if self.logs_open:
            self.hide_logs()
        else:
            self.show_logs()

    def _log_origin(self) -> QPointF:
        """Panel wyrasta z ikonki dziennika w stopce."""
        tile = self.tile_logs.mapTo(self.scene, QPoint(self.tile_logs.width() // 2, 0))
        return QPointF(tile.x() - self.log_card.x(), self.log_card.height() + 24.0)

    def show_logs(self) -> None:
        if self.log_pop.running:
            return
        self.popover.dismiss()
        self.logs_open = True
        self.scene.hero.react("logs")
        self.place_logs()
        bar = self.log_card.view.verticalScrollBar()
        bar.setValue(bar.maximum())
        self.log_pop.play(self.log_card, True, self._log_origin())

    def hide_logs(self) -> None:
        if self.logs_open and not self.log_pop.running:
            self.logs_open = False
            self.log_pop.play(self.log_card, False, self._log_origin())

    def place_logs(self) -> None:
        """Panel nad stopką, na szerokość treści okna."""
        tall = self.layout_mode == "tall"
        margin = 32 if tall else 48
        bottom = self.tile_logs.mapTo(self.scene, QPoint(0, 0)).y() - 10
        card = self.card_grid.parentWidget()
        top = card.mapTo(self.scene, QPoint(0, 0)).y() + card.height() + 10
        if bottom - top < 250:              # pod kartą za ciasno – zasłoń jej dolny wiersz
            top = max(60, bottom - 300)
        self.log_card.setGeometry(margin, top, self.win_w - 2 * margin, bottom - top)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Escape and self.logs_open:
            self.hide_logs()
            return
        super().keyPressEvent(event)

    def log_context(self) -> dict:
        s = self.status
        return {"Instalator": f"v{APP_VERSION}", "Folder gry": self.game_path or "nie wykryto",
                "Wersja gry": (s.game_build if s else None) or "?",
                "Status": s.state if s else "—",
                "Spolszczenie": f"lokalnie={s.local_version if s else None}, serwer={s.server_version if s else None}"}

    # ----------------------------------------------------------------- pogoda i wygląd
    def cycle_weather(self) -> None:
        i = WEATHER_ORDER.index(self.weather_mode) if self.weather_mode in WEATHER_ORDER else 0
        self.weather_mode = WEATHER_ORDER[(i + 1) % len(WEATHER_ORDER)]
        self.scene.weather.set_mode(self.weather_mode)
        settings.save(weather=self.weather_mode)
        self.update_weather_tip()
        label = "Auto (zmienia się sama)" if self.weather_mode == "auto" else WEATHERS[self.weather_mode][0]
        self.detail.setText(f"Pogoda w Silvernii: {label}")
        self.log.info("Pogoda: %s", self.weather_mode)
        self.scene.hero.react(self.weather_mode)

    def update_weather_tip(self) -> None:
        wx = self.scene.weather
        if self.weather_mode == "auto":
            tip = f"Pogoda w Silvernii: Auto – teraz {wx.label.lower()}.\nKliknij, by wybrać pogodę."
        else:
            tip = f"Pogoda w Silvernii: {wx.label} (ustawiona ręcznie).\nKliknij, by zmienić."
        self.titlebar.btn_weather.setToolTip(tip)
        self.titlebar.btn_weather.badge = self.weather_mode != "auto"
        self.titlebar.btn_weather.update()

    def on_look(self, value: str) -> None:
        self.look = value
        self.scene.hero.look = value
        settings.save(look=value)
        self.scene.hero.react(value)

    def on_variant(self, value: str) -> None:
        self.variant = value
        settings.save(variant=value)
        self.log.info("Wersja spolszczenia: %s", value)
        self.scene.hero.react(value)
        self.refresh_status(reuse=True)

    def show_variant_info(self, value: str = "") -> None:
        """Okienko pod przełącznikiem: co w tej wersji jest po polsku, a co zostaje po angielsku."""
        value = value or self.variant
        info = VARIANT_INFO.get(value)
        if info is None:
            return
        card = self.card_grid.parentWidget()
        x = card.mapTo(self.scene, QPoint(0, 0)).x() + 10
        seg = self.seg_variant.mapTo(self.scene, QPoint(0, 0))
        index = [vid for vid, _ in VARIANTS].index(value)
        self.popover.open(info, seg.x() + self.seg_variant.item_center(index), x, seg.y() + self.seg_variant.height() + 2,
                          card.width() - 20, VARIANT_INFO.values())

    def toggle_variant_info(self) -> None:
        if self.popover.active:
            self.popover.dismiss()
        else:
            self.show_variant_info()

    # ----------------------------------------------------------------- pokazanie okna
    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self.update_rails)
        if self.started:
            return
        self.started = True
        round_corners(self)
        screen = self.screen()
        if screen is not None:
            self.scene.clock.set_fallback_hz(screen.refreshRate())
        Theme.intro = 0.0
        self.scene.hero.fly_in()
        if QGuiApplication.platformName() == "windows":
            self._opacity = 0.0
            self.setWindowOpacity(0.0)
            Theme.motion().run(self._fade_in)

    def _fade_in(self, dt: float) -> bool:
        self._opacity = min(1.0, self._opacity + dt / 0.28)
        self.setWindowOpacity(self._opacity)
        return self._opacity < 1.0

    def on_app_state(self, state) -> None:
        """W tle wystarczy mniej klatek; po dłuższej nieobecności od razu sprawdzamy, czy nie ma nowej wersji."""
        active = state == Qt.ApplicationActive
        self.scene.clock.throttle_fps = None if active else IDLE_FPS
        if active and not self.busy and self.checked_at and time.monotonic() - self.checked_at > RECHECK_AFTER:
            self.refresh_status()

    # --------------------------------------------------------------------- szyny
    def update_rails(self) -> None:
        """Krawędzie, po których chodzi detektyw: tytuł, pasek postępu, narożnik z krzyżykiem."""
        s = self.scene
        origin = self.title.mapTo(s, QPoint(0, 0))
        x0 = origin.x() + self.title.text_left()
        tp = self.track.mapTo(s, QPoint(0, 0))
        s.hero.set_rails({
            "title": (x0 + 6, x0 + self.title.text_width() - 6, origin.y() + self.title.cap_top()),
            "bar": (tp.x() + 6, tp.x() + self.track.width() - 6, tp.y() + 3),
            "corner": self.close_button_center(),
        })

    def close_button_center(self) -> tuple:
        b = self.titlebar.btn_close
        c = b.mapTo(self.scene, QPoint(b.width() // 2, b.height() // 2))
        return (float(c.x()), float(c.y()))

    def _frame(self, dt: float) -> None:
        Theme.advance(dt)
        self.track.advance(dt)
        self.track.busy = self.busy
        self.badge.advance(dt)
        if self.mood_hold > 0:
            self.mood_hold -= dt
            if self.mood_hold <= 0:
                self.scene.set_mood(self.base_mood())
        # układ potrafi się przesunąć (np. przybył wiersz z wyborem wersji) – ścieżki detektywa idą za nim
        spot = QPoint(0, 0)
        key = (self.title.mapTo(self.scene, spot).toTuple(), self.track.mapTo(self.scene, spot).toTuple(),
               self.title.width(), self.track.width())
        if key != self._rails_key:
            self._rails_key = key
            self.update_rails()

    # ------------------------------------------------------------- ścieżka i status
    def language_name(self) -> str:
        return self.server.language_name if self.server else NATIVE_NAMES["en"]

    def update_hint(self) -> None:
        self.hint.setText(f"Polski zastępuje język {self.language_name()} – taki język tekstu wybierz w ustawieniach gry.")

    def refresh_path(self) -> None:
        saved = settings.load().get("game_path")
        if saved and is_valid_game_path(saved):
            self.game_path = saved
            self.log.info("Folder gry z ustawień: %s", saved)
        else:
            self.game_path = find_game_path()
            self.log.info("Folder gry wykryty automatycznie: %s", self.game_path or "BRAK")
        if self.game_path:
            self.log.info("Gra: %s", describe_game_folder(self.game_path))
        self.pill.set_path(self.game_path)
        self.follow_installed_version()
        self.refresh_status()

    def follow_installed_version(self) -> None:
        """Przełącznik na starcie pokazuje wersję, która jest w grze – bez namawiania do przypadkowej zmiany."""
        local = LocalState.load(data_root(Path(self.game_path))).manifest if self.game_path else None
        if local is not None and local.variant.id in VARIANT_IDS and local.variant.id != self.variant:
            self.variant = local.variant.id
            self.seg_variant.set_value(self.variant, emit=False)

    def refresh_status(self, reuse: bool = False) -> None:
        """Sprawdza w tle grę i serwer. `reuse` – wystarczy niedawno pobrany manifest, więc odpowiedź jest od razu
        (zmiana wersji na przełączniku)."""
        self.generation += 1
        generation, path, base, variant = self.generation, self.game_path, self.base_url, self.variant
        known = copy.copy(self.server) if reuse and time.monotonic() - self.fetched_at < MANIFEST_FRESH else None
        check_installer, self.installer_checked = not self.installer_checked, True
        self.status = None                  # do czasu odpowiedzi przyciski nic nie robią
        if known is None:
            self.badge.checking()
            self.refresh_buttons()

        def work():
            problems: list = []
            server = known or fetch_server_manifest(base, problems=problems)
            if server is not None and known is None:
                self.fetched_at = time.monotonic()
            try:
                if path:
                    root = Path(path)
                    journal = Journal(root)
                    if journal.pending.exists() and writable(root):    # inaczej dokończy to instalacja po zgodzie Windows
                        with game_lock(root):
                            journal.recover()
                status = compute_status(Path(path) if path else None, server, variant)
                if problems and status.state == "offline":
                    status.message, status.sub = "SPOLSZCZENIE JESZCZE NIEWYDANE", "Na serwerze nie ma żadnej wersji. Zajrzyj później."
                elif problems and status.state == "unknown":
                    status.sub = "Na serwerze nie ma jeszcze żadnej wersji."
            except (OSError, OperationError) as error:
                status = Status("error", "SPRAWDŹ STAN INSTALACJI", None, server.version if server else None)
                status.sub = str(error)
            self.bridge.status.emit(generation, status, server)
            if check_installer:
                self.bridge.installer.emit(fetch_installer_info(base, manifest=server))

        threading.Thread(target=work, daemon=True).start()

    def on_status(self, generation: int, status: Status, server) -> None:
        if generation != self.generation:
            return
        self.status, self.server = status, server
        self.checked_at = time.monotonic()
        multi = bool(server and len(server.variants) > 1)
        self.variant_box.setVisible(multi)
        self.seg_variant.setVisible(multi)
        if server and not server.variant_by_id(self.variant) and server.variants[0].id in VARIANT_IDS:
            self.variant = server.variants[0].id
            self.seg_variant.set_value(self.variant, emit=False)
        self.update_hint()
        self.log.info("Status: %s | lokalnie=%s serwer=%s gra=%s", status.state, status.local_version,
                      status.server_version, status.game_build)
        sub = status.sub
        if sub is None:
            if status.state == "no_game":
                sub = "Wskaż folder gry albo jej launchera (SilverPalaceLauncherGlobal)."
            else:
                sub = f"Najnowsze spolszczenie: {status.server_version or 'brak połączenia'}"
                if status.game_build:
                    sub += f"   •   gra: {status.game_build}"
        self.badge.set_status(status.message, STATUS_COLORS.get(status.state, "#9aa4c0"), sub, status.state in PULSE,
                              STATUS_GLYPHS.get(status.state, "warn"))
        notes = bool(status.notes) and status.action in ("install", "update", "current")
        self.btn_notes.setVisible(notes)
        self.badge.reserve(self.btn_notes.width() + 4 if notes else 0)
        if self.keep_progress:
            self.keep_progress = False
        elif not self.busy:
            self.track.set_value(0.0)
            self.detail.setText(self.idle_text(status))
        if not self.busy and status.state in STATUS_WEATHER:
            self.scene.weather.suggest(STATUS_WEATHER[status.state], 40.0)
        elif not self.busy and status.state == "current" and self.scene.weather.name in ("rain", "storm"):
            self.scene.weather.suggest("clear", 40.0)
        self.refresh_buttons()
        self.hero_reacts(status)

    def idle_text(self, status: Status) -> str:
        """Podpis pod paskiem, gdy nic się nie dzieje: czego się spodziewać po kliknięciu."""
        if status.action in ("install", "update", "switch", "reinstall"):
            variant = self.server.variant if self.server else None
            if status.cached:
                return "Wszystko jest w kopii na dysku – bez pobierania."
            size = sum(s.size for s in variant.files.values()) if variant else 0
            return f"Do pobrania: {size / 1048576:.1f} MB".replace(".", ",") if size > 104858 else "Gotowy."
        return {"current": f"Wszystko gotowe. Język tekstu w grze: {self.language_name()}.",
                "wait": "Pliki można zmieniać tylko przy wyłączonej grze."}.get(status.action, "Gotowy.")

    def hero_reacts(self, status: Status) -> None:
        """Detektyw komentuje stan: pokazuje przycisk, kciuk w górę, skrzyżowane ręce przy włączonej grze."""
        if status.state == self.noticed or self.busy:
            return
        first, self.noticed = self.noticed is None, status.state
        button = self.btn_install.mapTo(self.scene, QPoint(self.btn_install.width() // 2, 0))
        target = (float(button.x()), float(button.y()))
        kind, text = {
            "none": ("update", "Tu zainstalujesz spolszczenie!"),
            "outdated": ("update", f"Jest nowa wersja {status.server_version}!"),
            "restored": ("update", "Trzeba wgrać ponownie."),
            "switch": ("update", f"Zmieniamy na: {status.label}?"),
            "current": ("current", "Wszystko aktualne!" if first else ""),
            "running": ("running", "Najpierw zamknij grę."),
            "game_updated": ("error", "Gra dostała aktualizację. Czekamy!"),
            "foreign": ("error", "Ktoś tu już grzebał…"),
            "no_game": ("error", "Nie widzę tu gry…"),
            "offline": ("error", "Jeszcze nic tu nie ma!" if "NIEWYDANE" in status.message else "Nie mam połączenia…"),
        }.get(status.state, ("", ""))
        if text:
            self.scene.hero.notice(kind, target, text)

    def apply_enabled(self) -> None:
        self.refresh_buttons()

    def refresh_buttons(self) -> None:
        """Napisy, styl i dostępność przycisków wynikają ze stanu: zainstaluj, aktualizuj, zmień wersję itd."""
        free = not self.busy
        status = self.status
        action = status.action if status else None
        blocked = bool(self.installer and self.installer.blocks(APP_VERSION))
        self.seg_look.setEnabled(True)
        self.seg_variant.setEnabled(free)
        self.btn_browse.setEnabled(free)
        self.btn_open.setEnabled(free and bool(self.game_path))

        main = self.btn_install
        if self.busy:
            main.set_kind("busy")
            main.setText(WORK_LABELS.get(self.work_kind, "PRACUJĘ…"))
            main.set_attention(False)
            main.setEnabled(False)
        elif status is None:
            main.set_kind("busy")
            main.setText("SPRAWDZAM…")
            main.set_attention(False)
            main.setEnabled(False)
        elif blocked and action not in ("locate", "wait"):
            main.set_kind("warn")
            main.setText("POBIERZ NOWY INSTALATOR")
            main.set_attention(True)
            main.setEnabled(True)
        else:
            text, kind, attention = ACTION_BUTTONS.get(action, ACTION_BUTTONS["install"])
            main.set_kind(kind)
            main.setText(text.format(version=status.server_version or "", label=status.label.upper()))
            main.set_attention(attention)
            main.setEnabled(action not in ("wait", "current"))

        # drugi przycisk: naprawa bieżącej wersji albo instalacja wbrew ostrzeżeniu o wersji gry
        again = {"current": "ZAINSTALUJ PONOWNIE",
                 "game_updated": "ZAINSTALUJ MIMO TO" if self.server and status and not status.installed else ""}.get(status.state if status else "", "")
        show_again = free and bool(again) and not blocked
        if show_again:
            self.btn_again.setText(again)
        self.btn_again.setVisible(show_again)

        restore = self.btn_restore
        if self.busy:
            stopping = self.cancelled.is_set()
            restore.set_kind("danger")
            restore.setText("ANULUJĘ…" if stopping else "✕   ANULUJ")
            restore.setEnabled(not stopping)
        else:
            restore.set_kind("ghost")
            restore.setText("✕   ODINSTALUJ" if show_again else "✕   ODINSTALUJ SPOLSZCZENIE")
            restore.setEnabled(bool(status and status.installed) and status.state != "running")

    # ------------------------------------------------------------------ nowa wersja instalatora
    def on_installer_info(self, info: Optional[InstallerInfo]) -> None:
        if info is None:
            self.installer_checked = False      # bez odpowiedzi serwera spróbujemy przy następnym sprawdzeniu
            return
        self.installer = info
        if not info.newer_than(APP_VERSION):
            self.lbl_version.setToolTip(f"Instalator {APP_VERSION} – to najnowsza wersja. Autor: {AUTHOR}")
            return
        blocking = info.blocks(APP_VERSION)
        self.log.info("Dostępny nowszy instalator: %s (mam %s)%s", info.version, APP_VERSION,
                      " – bez niego nie da się instalować" if blocking else "")
        self.lbl_version.setText(f"v{APP_VERSION}  →  {info.version}")
        self.lbl_version.setToolTip("Dostępna jest nowsza wersja instalatora.")
        line = info.notes or ("Ta wersja jest za stara dla nowych wydań spolszczenia." if blocking
                              else f"Masz {APP_VERSION}. Nadal działa, ale nowa ma poprawki.")
        self.banner.announce(f"Nowy instalator {info.version}", line, blocking)
        self.scene.hero.notice("update", (self.banner.x() + self.banner.width() - 60.0, 24.0),
                               f"Jest nowy instalator {info.version}!", topic="installer")
        self.refresh_buttons()

    def open_installer_page(self) -> None:
        self.scene.hero.react("installer")
        webbrowser.open(self.installer.url if self.installer else LATEST_URL)

    def show_notes(self) -> None:
        if self.status and self.status.notes:
            self.scene.hero.react("notes")
            self.show_message(f"Co nowego w {self.status.server_version}", self.status.notes)

    def open_link(self, url: str, reaction: str) -> None:
        self.scene.hero.react(reaction)
        webbrowser.open(url)

    # ---------------------------------------------------------------- akcje użytkownika
    def browse_path(self) -> None:
        self.scene.hero.react("browse")
        path = QFileDialog.getExistingDirectory(self, "Wskaż folder gry Silver Palace albo jej launchera")
        if not path:
            return
        root = resolve_game_root(path)
        self.log.info("Ręcznie wskazano: %s -> %s", path, root or "BRAK")
        if root is None:
            self.show_message(
                "Nie znaleziono gry",
                "We wskazanym folderze nie ma plików Silver Palace.\n\nWskaż folder launchera – zwykle "
                "„C:\\Program Files\\SilverPalaceLauncherGlobal” – albo folder „Silver Palace” w jego środku.", "error")
            return
        self.game_path = str(root)
        settings.save(game_path=self.game_path)
        self.log.info("Gra: %s", describe_game_folder(root))
        self.pill.set_path(self.game_path)
        self.follow_installed_version()
        self.refresh_status()

    def open_folder(self) -> None:
        opener = getattr(os, "startfile", None)
        if self.game_path and opener:
            self.scene.hero.react("folder")
            opener(self.game_path)

    def show_message(self, title: str, text: str, kind: str = "info", extra=None) -> None:
        if self.closing:
            return
        MessageDialog(self, title, text, kind, extra).exec()

    def blocked_click(self, widget) -> None:
        """Kliknięto nieczynny przycisk – detektyw mówi, dlaczego nie działa."""
        reaction = {"current": "have", "wait": "game_on"}.get(self.status.action if self.status else "")
        if widget is self.btn_install and not self.busy and reaction:
            self.scene.hero.react(reaction)

    def main_action(self) -> None:
        """Główny przycisk robi to, co na nim napisane."""
        action = self.status.action if self.status else None
        if self.installer and self.installer.blocks(APP_VERSION) and action not in ("locate", "wait"):
            self.open_installer_page()
        elif action == "locate":
            self.browse_path()
        elif action == "recheck":
            self.refresh_status()
        elif action in ("install", "update", "switch", "reinstall"):
            self.run_install()

    def run_install(self) -> None:
        action = self.status.action if self.status else "install"
        if not self.accept_terms():
            return
        self.begin_work(action if action in ("update", "switch") else "reinstall" if action in ("reinstall", "current")
                        else "install")

    def accept_terms(self) -> bool:
        """Raz, przed pierwszą instalacją: uczciwie o ryzyku. Bez zgody niczego nie zmieniamy."""
        if settings.load().get("terms") == TERMS:
            return True
        dialog = MessageDialog(
            self, "Zanim zaczniemy",
            "To nieoficjalne, fanowskie tłumaczenie. Instalator dodaje do gry tylko dwa pliki z tekstami i nie zmienia "
            "żadnego pliku gry – w każdej chwili usuniesz je jednym przyciskiem.\n\nSilver Palace używa zabezpieczenia "
            "AntiCheatExpert, a regulaminy gier zwykle nie pozwalają na modyfikacje. Instalator niczego nie obchodzi "
            "ani nie ukrywa, ale nikt nie zagwarantuje, że wydawca nie ukarze konta. Instalujesz na własną "
            "odpowiedzialność.", "warn", ok_text="Rozumiem, instaluj", cancel_text="Rezygnuję")
        if not dialog.exec() or dialog.cancel_clicked:
            self.log.info("Użytkownik zrezygnował przed pierwszą instalacją")
            return False
        settings.save(terms=TERMS)
        return True

    def run_restore(self) -> None:
        self.begin_work("restore")

    def restore_or_cancel(self) -> None:
        if self.busy:
            self.cancel_work()
        else:
            self.run_restore()

    def cancel_work(self) -> None:
        if self.busy and not self.cancelled.is_set():
            self.log.info("Użytkownik anulował operację")
            self.cancelled.set()
            self.scene.hero.react("cancel")
            self.detail.setText("Anulowanie operacji i przywracanie plików…")
            self.refresh_buttons()

    # ------------------------------------------------------------------ praca w tle
    def begin_work(self, kind: str) -> None:
        if self.busy:
            return
        if not self.game_path:
            self.show_message("Błąd", "Wskaż folder gry przed rozpoczęciem.", "error")
            return
        self.busy, self.work_kind = True, kind
        self.cancelled.clear()
        self.popover.dismiss()
        self.refresh_buttons()
        self.track.shown = 0.0
        self.track.set_value(0.0)
        self.scene.hero.set_mode("bar")
        if kind != "restore":
            self.scene.prepare("triumph")       # światło na finał powstaje w trakcie, po kawałku
        self.window_id = int(self.winId())
        threading.Thread(target=self._worker, args=(kind, self.game_path), daemon=True).start()

    def _worker(self, kind: str, path: str) -> None:
        bridge = self.bridge

        def confirm(kind: str, detail: str) -> bool:
            box = {"answer": False, "event": threading.Event()}
            bridge.ask.emit((kind, detail), box)
            while not box["event"].wait(0.2):
                if self.cancelled.is_set():
                    return False
            return bool(box["answer"])

        engine = Engine(path, bridge.progress.emit, self.cancelled, self.base_url,
                        notify=lambda text: bridge.info.emit("Informacja", text), confirm=confirm,
                        variant=self.variant, hwnd=self.window_id)
        try:
            if kind == "restore":
                bridge.done.emit("restore", engine.restore())
            else:
                bridge.done.emit(kind, engine.install())
        except Cancelled:
            self.log.info("%s: anulowano", kind)
            bridge.done.emit("cancelled", None)
        except OperationError as error:
            self.log.error("%s nie powiodło się: %s", kind, error)
            bridge.failed.emit("Nie udało się", str(error))
        except PermissionError:
            self.log.exception("Brak uprawnień podczas %s", kind)
            bridge.failed.emit("Brak uprawnień", "Odmowa dostępu do plików gry. Zamknij grę i launcher, a potem "
                               "spróbuj ponownie.")
        except requests.RequestException as error:
            self.log.exception("Błąd sieci podczas %s", kind)
            bridge.failed.emit("Błąd sieci", f"Sprawdź połączenie z internetem.\n\n{error}")
        except OSError as error:
            self.log.exception("Błąd pliku podczas %s", kind)
            bridge.failed.emit("Błąd pliku", f"{error}\n\nUpewnij się, że gra jest wyłączona.")
        except Exception as error:
            self.log.exception("Nieoczekiwany błąd podczas %s", kind)
            bridge.failed.emit("Nieoczekiwany błąd", f"{error}\n\nSzczegóły są w logach (ikona w stopce) – "
                               "skopiuj je i wyślij autorowi.")
        finally:
            bridge.finished.emit()

    def ask_install_anyway(self, kind: str, detail: str) -> bool:
        if kind == "wersja":
            made_for, mine = (detail.split("|") + [""])[:2]
            title = "Gra jest nowsza niż spolszczenie"
            text = (f"Spolszczenie powstało dla gry {made_for}, a Ty masz {mine}.\n\nPaczka zawiera całe tabele tekstów, więc "
                    "nowe teksty mogą się nie pokazywać albo wyglądać dziwnie. Zawsze możesz ją odinstalować.\n\n"
                    "Zalecane: poczekaj na aktualizację spolszczenia.")
        else:
            title = "W grze jest inna modyfikacja"
            text = (f"Znalezione pliki: {detail}.\n\nDwie modyfikacje tekstów mogą sobie przeszkadzać i gra pokaże część "
                    "napisów w innym języku. Najlepiej najpierw usuń tamtą.\n\nPlik, który podmienię, zostanie zachowany "
                    "i wróci przy odinstalowaniu.")
        dialog = MessageDialog(self, title, text, "warn", ok_text="Poczekam", cancel_text="Zainstaluj mimo to")
        dialog.exec()
        return dialog.cancel_clicked        # Esc i zamknięcie okna znaczą „poczekam”

    def on_ask(self, question, box) -> None:
        answer = False
        try:
            if not self.closing:
                answer = self.ask_install_anyway(*question)
        finally:
            box["answer"] = answer
            box["event"].set()

    def on_progress(self, value: float, text: str) -> None:
        self.track.set_value(value)
        self.detail.setText(text)

    def celebrate(self, seconds: float) -> None:
        self.scene.hero.set_mode("celebrate")
        QTimer.singleShot(int(seconds * 1000), lambda: None if self.busy or self.scene.hero.mode != "celebrate"
                          else self.scene.hero.set_mode("patrol"))

    def on_done(self, kind: str, payload) -> None:
        self.keep_progress = True
        if kind == "cancelled":
            self.detail.setText("Anulowano operację.")
            self.track.set_value(0.0)
        elif kind in ("install", "update", "switch", "reinstall"):
            self.scene.set_mood("triumph")
            self.title.shine()
            self.mood_hold = 14.0
            self.scene.weather.rainbow()
            self.celebrate(6.0)
            self.track.set_value(1.0)
            what = {"update": f"Zaktualizowano do {payload.version}.",
                    "switch": f"Zmieniono wersję na: {payload.variant.label}."}.get(kind, f"Zainstalowano {payload.version}.")
            self.detail.setText(f"{what} Język tekstu w grze: {payload.language_name}.")

            def thanks():
                self.show_message(
                    "Gotowe!", f"{what}\n\nUruchom grę jak zwykle. Jeśli teksty nie są po polsku, ustaw w grze język tekstu: "
                    f"{payload.language_name} – to jego zastępuje polski.\n\nPo większej aktualizacji gry zajrzyj tu po nową "
                    "wersję. Jeśli podoba Ci się projekt, możesz go wesprzeć.",
                    "success", ("Postaw kawę dla Arimy", lambda: self.open_link(COFFEE_URL, "coffee")))
                QTimer.singleShot(300, self.offer_auto_close)
            QTimer.singleShot(1800, thanks)
        elif kind == "restore":
            if payload:
                self.detail.setText("Spolszczenie usunięte, ale zabrakło kopii.")
                self.track.set_value(0.0)
                self.show_message("Prawie gotowe",
                                  f"Polskie teksty zostały usunięte, ale nie mam kopii pliku innej modyfikacji: "
                                  f"{', '.join(payload)}. Zainstaluj tamtą modyfikację jeszcze raz.", "error")
            else:
                self.detail.setText("Spolszczenie usunięte. Gra jest taka jak przed instalacją.")
                self.scene.hero.react("removed")
                self.show_message("Odinstalowano", "Polskie pliki zostały usunięte. Gra znów pokazuje oryginalne teksty.")

    COUNTDOWN = 10

    def offer_auto_close(self) -> None:
        """Po instalacji: detektyw się żegna, a mały pasek odlicza do zamknięcia instalatora (można zostawić)."""
        if self.closing or self.busy:
            self.celebrate(3.0)
            return
        self.update_rails()
        self.scene.hero.start_farewell(self.COUNTDOWN)
        toast = CountdownToast(self, self.COUNTDOWN)
        self._countdown = toast
        toast.finished_countdown.connect(self._farewell_strike)
        toast.cancelled.connect(self._farewell_cancelled)
        tile = self.tile_guide.mapTo(self, QPoint(0, 0))
        toast.start((self.win_w - toast.width()) // 2, tile.y() + self.tile_guide.height() // 2 - toast.height() // 2)

    def _farewell_cancelled(self) -> None:
        self.log.info("Użytkownik zostawił instalator otwarty")
        self.scene.hero.cancel_farewell()

    def _farewell_strike(self) -> None:
        """Zero: wizytówka detektywa trafia w krzyżyk, a okno rozsypuje się w płatki róż i znika."""
        self.log.info("Automatyczne zamknięcie instalatora po instalacji")
        self.scene.hero.strike()
        cx, cy = self.close_button_center()

        def cut():
            self.overlay.slash_streak(cx, cy)
            self.overlay.shatter(cx, cy)
            self._fade = QVariantAnimation(self, duration=750, startValue=1.0, endValue=0.0)
            self._fade.valueChanged.connect(lambda v: self.setWindowOpacity(float(v)))
            self._fade.finished.connect(self.close)
            self._fade.start()

        QTimer.singleShot(300, cut)

    def on_failed(self, title: str, text: str) -> None:
        self.keep_progress = True
        self.noticed = self.status.state if self.status else None      # o błędzie mówi detektyw, nie o starym stanie
        self.detail.setText("Operacja nie powiodła się.")
        self.track.set_value(0.0)
        self.scene.hero.set_mode("patrol")
        self.scene.flash()
        self.scene.hero.notice("error", None, "Ups… trop się urwał.")
        self.show_message(title, text, "error")

    def on_finished(self) -> None:
        self.busy = False
        if self.closing:
            self.close()
            return
        if self.scene.hero.mode == "bar":
            self.scene.hero.set_mode("patrol")
        self.refresh_status()

    def changeEvent(self, event):
        if event.type() == QEvent.WindowStateChange:
            if self.isMinimized():
                self.scene.clock.stop()
            else:
                self.scene.clock.start()
        super().changeEvent(event)

    # ------------------------------------------------------------------- zamykanie
    def request_close(self) -> None:
        if self.busy:
            self.closing = True
            self.cancel_work()
        else:
            self.close()

    def closeEvent(self, event):
        if self.busy:
            event.ignore()
            self.request_close()
        else:
            event.accept()
            self.scene.clock.stop()
            QApplication.quit()


def fit_small_screen() -> None:
    """Laptop z powiększeniem 150% ma tylko ok. 670 punktów wysokości – wtedy całe okno odpowiednio się zmniejsza.
    Trzeba to ustawić, zanim powstanie QApplication."""
    if sys.platform != "win32" or os.environ.get("QT_SCALE_FACTOR"):
        return
    try:
        user32, area = ctypes.windll.user32, wintypes.RECT()
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))       # to samo ustawia później Qt
        user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(area), 0)  # obszar ekranu bez paska zadań
        scale = user32.GetDpiForSystem() / 96
        factor = min((area.bottom - area.top) / scale / (SIZES["wide"][1] + 12),
                     (area.right - area.left) / scale / (SIZES["wide"][0] + 12))
        if 0.3 < factor < 1.0:
            os.environ["QT_SCALE_FACTOR"] = f"{max(0.6, factor):.3f}"
    except Exception:
        pass


def main() -> int:
    fit_small_screen()
    if sys.stderr is None:
        sys.stderr = io.StringIO()
    if sys.stdout is None:
        sys.stdout = io.StringIO()
    if sys.platform == "win32":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("arima.silverpalace.spolszczenie.installer")
        except Exception:
            pass
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setApplicationName("Silver Palace – Instalator spolszczenia")
    window = MainWindow()
    window.show()
    return app.exec()
