"""Scena Silvernii: niebo z porami dnia, Srebrny Pałac, wieża zegarowa z prawdziwą godziną, kamienice z oknami, dym
z kominów, sterowiec, latarnie na mokrym bruku, pogoda (deszcz, burza, śnieg, mgła, wiatr, zorza, tęcza) i drobne życie
miasta (ptaki, spadające gwiazdy, smugi wiatru, srebrny pył, płatki róż).

Wydajność: wszystko, co nie zmienia się z klatki na klatkę (niebo, plany miasta, chmury, poświata słońca i księżyca),
jest rysowane raz do buforów – osobno dla każdej pory dnia – i potem tylko kopiowane z dokładnością do ułamka piksela.
Zmiana pory dnia to płynne przenikanie dwóch zestawów buforów."""
from __future__ import annotations

import datetime
import math
import random

from PySide6.QtCore import QEvent, QLineF, QPointF, QRectF, Qt
from PySide6.QtGui import (QBrush, QColor, QCursor, QImage, QLinearGradient, QPainter, QPainterPath, QPen,
                           QPixmap, QPolygonF, QRadialGradient, QTransform)
from PySide6.QtWidgets import QApplication, QWidget

from .anim import FrameClock, clamp, noise, smoother
from .city import MARGIN, City, draw_clock_hands, paint_airship, paint_band
from .hero import Detective

TAU = math.tau
SUB = 1.00001      # skala „prawie 1”: wymusza filtrowanie, więc kopia trafia w ułamkowe położenie (Qt inaczej zaokrągla)


def C(h: str) -> list:
    h = h.lstrip("#")
    return [float(int(h[i:i + 2], 16)) for i in (0, 2, 4)]


_BASE = dict(sun=0.0, sun_y=0.8, moon=0.0, moon_y=0.8, stars=0.0, motes=0.5, petals=0.5, clouds=0.6, fog=0.3, lit=0.0,
             rays=0.0, birds=0.0, smoke=0.6)


def _pal(**kw) -> dict:
    out = dict(_BASE)
    out.update(kw)
    return out


PALETTES = {
    "day": _pal(
        sky_top=C("#5f83b8"), sky_bottom=C("#f3e7d8"), glow=C("#fff2cf"), far=C("#a4b1ca"), mid=C("#71809f"),
        near=C("#46536f"), mist=C("#efe9e4"), ground=C("#2a3246"), lamp=C("#ffd98a"), petal=C("#d8405a"),
        accent=C("#4f74b8"), accent2=C("#dbe8ff"), aether=C("#f4f8ff"),
        sun=1.0, sun_y=0.20, motes=0.4, petals=0.6, clouds=1.0, fog=0.3, rays=0.35, birds=1.0, lit=0.12),
    "dawn": _pal(
        sky_top=C("#4a4585"), sky_bottom=C("#ffc2a1"), glow=C("#ffd9a0"), far=C("#ad8fae"), mid=C("#745f86"),
        near=C("#443a5e"), mist=C("#ffdccb"), ground=C("#251f38"), lamp=C("#ffcf80"), petal=C("#e0566e"),
        accent=C("#c9617c"), accent2=C("#ffdccb"), aether=C("#ffeadb"),
        sun=1.0, sun_y=0.40, stars=0.15, motes=0.6, petals=0.8, clouds=1.0, fog=0.7, rays=0.8, birds=0.8, lit=0.45),
    "dusk": _pal(
        sky_top=C("#2c2860"), sky_bottom=C("#ff8f6a"), glow=C("#ffb46a"), far=C("#8d668f"), mid=C("#573f6b"),
        near=C("#33284a"), mist=C("#f0b3a8"), ground=C("#1b152b"), lamp=C("#ffc566"), petal=C("#e2415c"),
        accent=C("#d2495f"), accent2=C("#ffd2ae"), aether=C("#ffe0c0"),
        sun=1.0, sun_y=0.42, stars=0.35, motes=0.8, petals=0.7, clouds=0.8, fog=0.45, rays=0.7, birds=0.6, lit=0.85),
    "night": _pal(
        sky_top=C("#0a1030"), sky_bottom=C("#3a4479"), glow=C("#93a6ea"), far=C("#4a5688"), mid=C("#2a325c"),
        near=C("#181d3c"), mist=C("#7d8ac4"), ground=C("#0c0f22"), lamp=C("#ffc868"), petal=C("#b83350"),
        accent=C("#6f7fe0"), accent2=C("#cfd8ff"), aether=C("#dfe7ff"),
        moon=1.0, moon_y=0.155, stars=1.0, motes=0.8, petals=0.35, clouds=0.35, fog=0.5, lit=1.0, smoke=0.8),
    # Triumf: po instalacji – srebrno-złote światło nad miastem
    "triumph": _pal(
        sky_top=C("#4a80cc"), sky_bottom=C("#ffe9b8"), glow=C("#fff0b0"), far=C("#bfc8d8"), mid=C("#8795ae"),
        near=C("#53637c"), mist=C("#fff4dd"), ground=C("#2c3549"), lamp=C("#ffe39a"), petal=C("#e23b57"),
        accent=C("#c8982f"), accent2=C("#fff0c4"), aether=C("#fff6d8"),
        sun=1.0, sun_y=0.17, motes=1.2, petals=1.3, clouds=0.5, fog=0.2, rays=1.0, birds=1.0, lit=0.5),
}

WEATHERS = {
    # nazwa: (opis, wartości docelowe)
    "clear": ("Pogodnie", dict()),
    "wind": ("Wietrznie", dict(wind=1.0, overcast=0.15)),
    "rain": ("Deszcz", dict(rain=1.0, overcast=0.6, fog=0.2, wind=0.3)),
    "storm": ("Burza", dict(rain=1.5, storm=1.0, overcast=0.95, wind=0.8, fog=0.15)),
    "snow": ("Śnieg", dict(snow=1.0, overcast=0.4, fog=0.25, wind=0.2)),
    "fog": ("Mgła", dict(fog=1.0, overcast=0.3)),
    "aurora": ("Zorza", dict(aurora=1.0)),
}
WEATHER_ORDER = ["auto", "clear", "wind", "rain", "storm", "snow", "fog", "aurora"]
WEATHER_KEYS = ("rain", "storm", "snow", "fog", "wind", "aurora", "overcast", "rainbow")


# ------------------------------------------------------------------------------- kolory
def qc(rgb, alpha: float = 1.0) -> QColor:
    return QColor(int(rgb[0]), int(rgb[1]), int(rgb[2]), int(255 * clamp(alpha)))


def mixrgb(a, b, u: float) -> list:
    return [a[i] + (b[i] - a[i]) * u for i in range(3)]


def mixq(a: QColor, b: QColor, u: float) -> QColor:
    u = clamp(u)
    return QColor(int(a.red() + (b.red() - a.red()) * u), int(a.green() + (b.green() - a.green()) * u),
                  int(a.blue() + (b.blue() - a.blue()) * u), int(a.alpha() + (b.alpha() - a.alpha()) * u))


RAY_LEN, RAY_W = 440, 56        # bufor promienia światła; na ekranie jest powiększany
WHITE = [255.0, 255.0, 255.0]
BLACK = [0.0, 0.0, 0.0]


def new_pixmap(w: float, h: float, dpr: float) -> QPixmap:
    pm = QPixmap(max(1, int(math.ceil(w * dpr))), max(1, int(math.ceil(h * dpr))))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.transparent)
    return pm


def blit(p: QPainter, pm: QPixmap, x: float, y: float, scale: float = 1.0) -> None:
    """Kopia bufora w ułamkowym położeniu (z filtrowaniem). Zostawia ustawione przekształcenie."""
    p.setTransform(QTransform(SUB * scale, 0.0, 0.0, SUB * scale, x, y))
    p.drawPixmap(0, 0, pm)


class Mood:
    """Paleta pory dnia. Zmiana trwa FADE sekund: kolory płyną od starej do nowej, a scena przenika bufory."""
    FADE = 2.6

    def __init__(self, name: str):
        self.name = self.prev = name
        self.fade = 1.0
        self.queued = None
        self.cur = {k: (list(v) if isinstance(v, list) else v) for k, v in PALETTES[name].items()}
        self._from = {k: (list(v) if isinstance(v, list) else v) for k, v in PALETTES[name].items()}

    def set(self, name: str) -> None:
        if name not in PALETTES:
            return
        if self.fade < 1.0:
            if name == self.name:
                self.queued = None
            elif name == self.prev:            # odwrócenie trwającego przejścia – bez skoku kolorów
                self.prev, self.name = self.name, self.prev
                self.fade = 1.0 - self.fade
                self._from = {k: (list(v) if isinstance(v, list) else v) for k, v in PALETTES[self.prev].items()}
                self.queued = None
            else:
                self.queued = name
            return
        if name == self.name:
            return
        self.prev, self.name, self.fade = self.name, name, 0.0
        self._from = {k: (list(v) if isinstance(v, list) else v) for k, v in self.cur.items()}

    def update(self, dt: float) -> None:
        if self.fade >= 1.0:
            return
        self.fade = min(1.0, self.fade + dt / self.FADE)
        u = smoother(self.fade)
        for key, target in PALETTES[self.name].items():
            start = self._from[key]
            if isinstance(target, list):
                cur = self.cur[key]
                for i in range(3):
                    cur[i] = start[i] + (target[i] - start[i]) * u
            else:
                self.cur[key] = start + (target - start) * u
        if self.fade >= 1.0 and self.queued:
            queued, self.queued = self.queued, None
            self.set(queued)

    @property
    def blend(self) -> float:
        return smoother(self.fade)

    def color(self, key: str, alpha: float = 1.0) -> QColor:
        return qc(self.cur[key], alpha)

    def mix(self, a: str, b: str, u: float) -> QColor:
        return qc(mixrgb(self.cur[a], self.cur[b], u))

    def darkness(self) -> float:
        r, g, b = self.cur["sky_top"]
        return clamp(1.0 - (0.3 * r + 0.55 * g + 0.15 * b) / 170.0)

    def __getitem__(self, key):
        return self.cur[key]


class Weather:
    """Natężenia zjawisk pogodowych płynnie dążą do celu. Tryb Auto sam zmienia pogodę co kilkadziesiąt sekund."""

    def __init__(self, rnd: random.Random):
        self.rnd = rnd
        self.cur = {k: 0.0 for k in WEATHER_KEYS}
        self.name = "clear"
        self.auto = True
        self.forced = None
        self.timer = rnd.uniform(25, 40)
        self.on_change = None
        self._rainbow_t = 0.0

    @property
    def label(self) -> str:
        return WEATHERS[self.name][0]

    def set_mode(self, mode: str) -> None:
        """'auto' albo nazwa pogody wybrana ręcznie."""
        if mode == "auto":
            self.auto, self.forced = True, None
            self.timer = 0.0
        elif mode in WEATHERS:
            self.auto, self.forced = False, mode
            self._switch(mode)

    def suggest(self, name, seconds: float = 30.0) -> None:
        """Stan instalatora może na chwilę „zamówić” pogodę – tylko w trybie Auto."""
        if self.auto and name in WEATHERS:
            self._switch(name)
            self.timer = seconds

    def rainbow(self, seconds: float = 16.0) -> None:
        """Tęcza po udanej instalacji (deszcz ustępuje słońcu)."""
        if self.auto:
            self._switch("clear")
            self.timer = max(self.timer, seconds + 10)
        self.cur["rainbow"] = max(self.cur["rainbow"], 0.01)
        self._rainbow_t = seconds

    def _switch(self, name: str) -> None:
        old = self.name
        self.name = name
        if old in ("rain", "storm") and name in ("clear", "wind"):
            self.cur["rainbow"] = max(self.cur["rainbow"], 0.01)
            self._rainbow_t = 14.0
        if self.on_change and old != name:
            self.on_change(name)

    def _pick(self, darkness: float) -> str:
        weights = {"clear": 3.0, "wind": 1.4, "rain": 1.6, "storm": 0.8, "snow": 1.0, "fog": 1.0,
                   "aurora": 2.5 * darkness}
        weights[self.name] = 0.0
        roll = self.rnd.uniform(0, sum(weights.values()))
        for name, wgt in weights.items():
            roll -= wgt
            if roll <= 0:
                return name
        return "clear"

    def update(self, dt: float, darkness: float) -> None:
        if self.auto:
            self.timer -= dt
            if self.timer <= 0:
                if self.name == "clear" or self.rnd.random() >= 0.55:
                    self._switch(self._pick(darkness))
                else:
                    self._switch("clear")
                self.timer = self.rnd.uniform(35, 70)
        target = WEATHERS[self.name][1]
        k = 1 - math.exp(-dt * 0.6)
        for key in WEATHER_KEYS:
            if key != "rainbow":
                self.cur[key] += (target.get(key, 0.0) - self.cur[key]) * k
        if self._rainbow_t > 0:
            self._rainbow_t -= dt
            goal = 1.0 if self._rainbow_t > 4.0 else 0.0
            self.cur["rainbow"] += (goal - self.cur["rainbow"]) * (1 - math.exp(-dt * 0.8))
        else:
            self.cur["rainbow"] *= math.exp(-dt * 0.8)

    def __getitem__(self, key):
        return self.cur[key]


class Drop:
    __slots__ = ("x", "y", "speed", "length", "depth")

    def __init__(self, rnd, w, h, spread=True):
        self.reset(rnd, w, h, spread)

    def reset(self, rnd, w, h, spread=False):
        self.depth = rnd.random()
        self.x = rnd.uniform(-80, w + 40)
        self.y = rnd.uniform(-h * 0.2, h) if spread else rnd.uniform(-80, -10)
        self.speed = 560 + 440 * self.depth
        self.length = 9 + 15 * self.depth


class Flake:
    __slots__ = ("x", "y", "depth", "vy", "size", "phase", "sway", "group")

    def __init__(self, rnd, w, h, spread=True):
        self.reset(rnd, w, h, spread)

    def reset(self, rnd, w, h, spread=False):
        self.x = rnd.uniform(-30, w + 30)
        self.y = rnd.uniform(-10, h) if spread else rnd.uniform(-40, -5)
        self.depth = rnd.random()
        self.group = 0 if self.depth < 0.4 else 1 if self.depth < 0.78 else 2
        self.vy = 14 + 34 * self.depth + rnd.uniform(-4, 4)
        self.size = (1.6, 2.6, 3.8)[self.group]
        self.phase = rnd.uniform(0, TAU)
        self.sway = rnd.uniform(8, 26)


class Petal:
    __slots__ = ("x", "y", "vx", "vy", "rot", "vrot", "size", "phase", "tone")

    def __init__(self, rnd, w, h, spread=True):
        self.reset(rnd, w, h, spread)

    def reset(self, rnd, w, h, spread=False):
        self.x = rnd.uniform(-40, w + 40)
        self.y = rnd.uniform(-20, h) if spread else rnd.uniform(-60, -10)
        self.vy = rnd.uniform(14, 30)
        self.vx = rnd.uniform(4, 18)
        self.rot = rnd.uniform(0, 360)
        self.vrot = rnd.uniform(-90, 90)
        self.size = rnd.uniform(0.75, 1.25)
        self.phase = rnd.uniform(0, TAU)
        self.tone = rnd.randrange(2)


# --------------------------------------------------------------------------------- bufory
def _soft_disc(p: QPainter, cx: float, cy: float, r: float, stops: list, sy: float = 1.0) -> None:
    g = QRadialGradient(QPointF(cx, cy), r)
    for at, col in stops:
        g.setColorAt(at, col)
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(g))
    if sy == 1.0:
        p.drawEllipse(QPointF(cx, cy), r, r)
    else:
        p.save()
        p.translate(cx, cy)
        p.scale(1.0, sy)
        p.translate(-cx, -cy)
        p.drawEllipse(QPointF(cx, cy), r, r)
        p.restore()


class Layers:
    """Bufory jednej pory dnia (dla bieżącego rozmiaru okna). Powstają porcjami: `step` buduje jeden element,
    `finish` wszystkie naraz."""

    def __init__(self, scene: "SceneWidget", name: str):
        P = PALETTES[name]
        self.name, self.P = name, P
        w, h, dpr = scene.width(), scene.height(), scene.devicePixelRatioF()
        self.w, self.h, self.dpr, self.city = w, h, dpr, scene.city
        self.sun = self.ray = self.moon = None
        self.bands, self.bands_snow, self._snow_t = [], [None] * 3, None
        self.storm = None
        self._todo = [lambda i=i: self.bands.append(paint_band(i, self.city, P, dpr, snow=False)) for i in range(3)]
        self._todo += [lambda: self._set(sky=self._sky(P, w, h, dpr, scene)),
                       lambda: self._lights(P, dpr),
                       lambda: self._set(clouds=[self._cloud(seed, P, dpr, storm=False) for seed in (1, 2, 3)],
                                         fog=self._fog(P, dpr)),
                       lambda: self._set(mote=self._glow(P["aether"], 32, dpr, core=True),
                                         lamp_glow=self._glow(P["lamp"], 120, dpr),
                                         puff=self._glow(mixrgb(P["mist"], P["far"], 0.35), 48, dpr),
                                         airship=paint_airship(P, dpr),
                                         petals=[self._petal(P, dpr, tone) for tone in (0, 1)])]

    def _set(self, **items) -> None:
        self.__dict__.update(items)

    def _lights(self, P, dpr) -> None:
        if P["sun"] > 0:
            self.sun = self._sun(P, dpr)
            if P["rays"] > 0:
                self.ray = self._ray(P)
        if P["moon"] > 0:
            self.moon = self._moon(P, dpr)

    def step(self) -> bool:
        """Zbuduj kolejny element. Zwraca True, gdy komplet jest gotowy."""
        if self._todo:
            self._todo.pop(0)()
        return not self._todo

    def finish(self) -> "Layers":
        while not self.step():
            pass
        return self

    @staticmethod
    def _sky(P, w, h, dpr, scene) -> QPixmap:
        img = QImage(max(1, round(w * dpr)), max(1, round(h * dpr)), QImage.Format_RGB32)
        img.setDevicePixelRatio(dpr)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        top, bot = P["sky_top"], P["sky_bottom"]
        g = QLinearGradient(0, 0, 0, h)
        g.setColorAt(0.0, qc(mixrgb(top, BLACK, 0.12)))
        g.setColorAt(0.30, qc(top))
        g.setColorAt(0.58, qc(mixrgb(top, bot, 0.62)))
        g.setColorAt(0.74, qc(bot))
        g.setColorAt(1.0, qc(mixrgb(bot, P["far"], 0.35)))
        p.fillRect(QRectF(0, 0, w, h), QBrush(g))
        # poświata nad horyzontem po stronie słońca
        _soft_disc(p, w * 0.62, h * 0.60, w * 0.95, [(0.0, qc(P["glow"], 0.55)), (0.45, qc(P["glow"], 0.18)),
                                                       (1.0, qc(P["glow"], 0.0))], sy=0.42)
        # nocą: delikatne obłoki mgławic i pasmo drogi mlecznej (ciemne pory dnia)
        stars = P["stars"]
        if stars > 0.05:
            rnd = random.Random(77)
            for _ in range(5):
                cx, cy = rnd.uniform(0, w), rnd.uniform(0, h * 0.45)
                col = (P["accent"], P["mist"], P["glow"])[rnd.randrange(3)]
                _soft_disc(p, cx, cy, rnd.uniform(w * 0.18, w * 0.4),
                           [(0.0, qc(col, 0.09 * stars)), (1.0, qc(col, 0.0))], sy=rnd.uniform(0.35, 0.7))
            p.save()
            p.translate(w * 0.5, h * 0.22)
            p.rotate(-24)
            band = QLinearGradient(0, -h * 0.09, 0, h * 0.09)
            band.setColorAt(0.0, qc(WHITE, 0.0))
            band.setColorAt(0.5, qc(mixrgb(WHITE, P["glow"], 0.4), 0.10 * stars))
            band.setColorAt(1.0, qc(WHITE, 0.0))
            p.fillRect(QRectF(-w, -h * 0.09, w * 2, h * 0.18), QBrush(band))
            dots = []
            for _ in range(int(380 * stars)):
                dots.append(QPointF(rnd.uniform(-w, w), rnd.gauss(0, h * 0.04)))
            p.setPen(QPen(qc(WHITE, 0.55 * stars), 1.0))
            p.drawPoints(QPolygonF(dots))
            p.restore()
            # drobne, nieruchome gwiazdy tła (jasne i migoczące rysuje klatka)
            faint = [QPointF(rnd.uniform(0, w), rnd.uniform(0, h * 0.62) ** 1.0) for _ in range(int(260 * stars))]
            p.setPen(QPen(qc(WHITE, 0.45 * stars), 1.0))
            p.drawPoints(QPolygonF(faint))
        # drobny szum – usuwa pasy w gładkich przejściach kolorów
        p.setOpacity(1.0)
        p.drawTiledPixmap(QRectF(0, 0, w, h), scene.noise_tile())
        p.end()
        return QPixmap.fromImage(img)

    @staticmethod
    def _sun(P, dpr) -> QPixmap:
        R = 210
        pm = new_pixmap(2 * R, 2 * R, dpr)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        glow = P["glow"]
        _soft_disc(p, R, R, R, [(0.0, qc(glow, 0.8)), (0.12, qc(glow, 0.45)), (0.4, qc(glow, 0.14)), (1.0, qc(glow, 0.0))])
        _soft_disc(p, R, R, 46, [(0.0, qc(WHITE, 1.0)), (0.55, qc(mixrgb(WHITE, glow, 0.25), 1.0)),
                                 (0.7, qc(mixrgb(WHITE, glow, 0.5), 0.6)), (1.0, qc(glow, 0.0))])
        p.end()
        return pm

    @staticmethod
    def _moon(P, dpr) -> QPixmap:
        """Wielki księżyc nad pałacem."""
        R, r = 190, 47
        pm = new_pixmap(2 * R, 2 * R, dpr)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        glow = P["glow"]
        _soft_disc(p, R, R, R, [(0.0, qc(glow, 0.65)), (0.25, qc(glow, 0.30)), (0.55, qc(glow, 0.08)), (1.0, qc(glow, 0.0))])
        g = QRadialGradient(QPointF(R - 14, R - 16), r * 1.5)
        g.setColorAt(0.0, QColor(255, 254, 248))
        g.setColorAt(1.0, QColor(196, 204, 230))
        p.setBrush(QBrush(g))
        p.setPen(Qt.NoPen)
        p.drawEllipse(QPointF(R, R), r, r)
        clip = QPainterPath()
        clip.addEllipse(QPointF(R, R), r, r)
        p.setClipPath(clip)
        for dx, dy, rr, a in ((-16, -10, 13, 60), (14, 12, 11, 55), (6, -24, 7, 60), (-9, 20, 6, 60), (24, -8, 5, 55),
                              (-27, 9, 6, 50), (1, 3, 5, 40), (28, 24, 9, 45)):
            p.setBrush(QColor(150, 160, 196, a))
            p.drawEllipse(QPointF(R + dx, R + dy), rr, rr)
            p.setBrush(QColor(255, 255, 255, 34))
            p.drawEllipse(QPointF(R + dx + rr * 0.14, R + dy + rr * 0.16), rr * 0.8, rr * 0.8)
        p.end()
        return pm

    @staticmethod
    def _cloud(seed: int, P, dpr, storm: bool) -> QPixmap:
        rnd = random.Random(seed * 13 + (5 if storm else 0))
        W, H = (360, 150) if not storm else (440, 170)
        pm = new_pixmap(W, H, dpr)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        base = H * 0.68
        n = rnd.randint(6, 9)
        for k in range(n):
            u = (k + 0.5) / n
            cx = 40 + (W - 80) * u + rnd.uniform(-12, 12)
            r = (28 + 34 * math.sin(math.pi * u) ** 0.8) * rnd.uniform(0.85, 1.15) * (1.15 if storm else 1.0)
            cy = base - r * rnd.uniform(0.35, 0.65)
            _soft_disc(p, cx, cy, r, [(0.0, QColor(255, 255, 255, 235)), (0.55, QColor(255, 255, 255, 170)),
                                      (1.0, QColor(255, 255, 255, 0))], sy=0.72)
        # płaska podstawa cumulusa
        p.setCompositionMode(QPainter.CompositionMode_DestinationOut)
        cut = QLinearGradient(0, base - 6, 0, base + 16)
        cut.setColorAt(0, QColor(0, 0, 0, 0))
        cut.setColorAt(1, QColor(0, 0, 0, 255))
        p.fillRect(QRectF(0, base - 6, W, H), QBrush(cut))
        # oświetlenie: jasna góra, cieniowany spód
        p.setCompositionMode(QPainter.CompositionMode_SourceAtop)
        if storm:
            lit, shade = mixrgb(P["mid"], [92, 98, 116], 0.6), mixrgb(P["near"], [30, 33, 44], 0.6)
        else:
            lit = mixrgb(WHITE, P["glow"], 0.35)
            shade = mixrgb(mixrgb(P["mid"], P["sky_top"], 0.35), WHITE, 0.35)
        g = QLinearGradient(0, H * 0.15, 0, base + 4)
        g.setColorAt(0, qc(lit))
        g.setColorAt(1, qc(shade))
        p.fillRect(QRectF(0, 0, W, H), QBrush(g))
        p.end()
        return pm

    @staticmethod
    def _fog(P, dpr) -> QPixmap:
        pm = new_pixmap(640, 150, dpr)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        mist = mixrgb(P["mist"], WHITE, 0.4)
        _soft_disc(p, 320, 75, 320, [(0.0, qc(mist, 0.55)), (0.6, qc(mist, 0.22)), (1.0, qc(mist, 0.0))], sy=0.23)
        p.end()
        return pm

    @staticmethod
    def _glow(rgb, size: int, dpr, core: bool = False) -> QPixmap:
        pm = new_pixmap(size, size, dpr)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        r = size / 2
        stops = [(0.0, qc(WHITE, 1.0)), (0.22, qc(mixrgb(WHITE, rgb, 0.5), 0.75)), (1.0, qc(rgb, 0.0))] if core \
            else [(0.0, qc(rgb, 0.7)), (0.4, qc(rgb, 0.28)), (1.0, qc(rgb, 0.0))]
        _soft_disc(p, r, r, r, stops)
        p.end()
        return pm

    @staticmethod
    def _petal(P, dpr, tone: int) -> QPixmap:
        """Płatek róży (rysowany 2× większy – ostry przy obrocie)."""
        W, H = 26, 18
        pm = new_pixmap(W, H, dpr * 2)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        col = mixrgb(P["petal"], WHITE, 0.22 if tone else 0.0)
        path = QPainterPath(QPointF(2, H / 2))
        path.cubicTo(6, 0, 20, 0, 24, H * 0.40)
        path.quadTo(21, H * 0.52, 24.5, H * 0.66)
        path.cubicTo(18, H, 7, H, 2, H / 2)
        g = QLinearGradient(0, 0, W, 0)
        g.setColorAt(0, qc(mixrgb(col, BLACK, 0.30), 0.95))
        g.setColorAt(1, qc(mixrgb(col, WHITE, 0.18), 0.95))
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(g))
        p.drawPath(path)
        p.setPen(QPen(qc(mixrgb(col, WHITE, 0.5), 0.45), 0.9))
        p.setBrush(Qt.NoBrush)
        vein = QPainterPath(QPointF(4, H / 2))
        vein.quadTo(12, H * 0.34, 20, H * 0.42)
        p.drawPath(vein)
        p.end()
        return pm

    @staticmethod
    def _ray(P) -> QPixmap:
        """Jeden promień: klin z miękkim brzegiem (złożony z cieńszych), wierzchołek pośrodku lewej krawędzi.
        Liczony w 16 bitach na kanał, bo przy tak słabych przezroczystościach w 8 bitach widać schodki."""
        img = QImage(RAY_LEN, RAY_W, QImage.Format_RGBA64_Premultiplied)
        img.fill(Qt.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        r, g_, b = (c / 255 for c in P["glow"])
        steps, mid = 10, RAY_W / 2
        for k in range(steps):
            part = 0.5 - 0.5 * math.cos(math.pi * (k + 0.5) / steps)
            g = QLinearGradient(0, 0, RAY_LEN, 0)
            for at, alpha in ((0.0, 0.0), (0.08, 0.34), (0.45, 0.15), (0.97, 0.0)):
                g.setColorAt(at, QColor.fromRgbF(r, g_, b, alpha / steps))
            p.setBrush(QBrush(g))
            half = (mid - 1) * (1.0 - 0.94 * part)
            p.drawPolygon(QPolygonF([QPointF(0, mid), QPointF(RAY_LEN, mid - half), QPointF(RAY_LEN, mid + half)]))
        p.end()
        return QPixmap.fromImage(img.convertToFormat(QImage.Format_ARGB32_Premultiplied))

    # ------------------------------------------------------------ na żądanie
    def snow_band(self, scene, i: int):
        """Czapy śniegu na dachach albo None: co odświeżenie powstaje najwyżej jeden plan (śnieg i tak pojawia się powoli)."""
        if self.bands_snow[i] is None and self._snow_t != scene.t:
            self._snow_t = scene.t
            self.bands_snow[i] = paint_band(i, self.city, self.P, self.dpr, snow=True)
        return self.bands_snow[i]

    def ensure_storm(self) -> None:
        if self.storm is None:
            self.storm = [self._cloud(seed, self.P, self.dpr, storm=True) for seed in (4, 5)]


# ---------------------------------------------------------------------------------- scena
class SceneWidget(QWidget):
    def __init__(self, parent=None, mood: str = "day"):
        super().__init__(parent)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.setMouseTracking(True)
        self.mood = Mood(mood)
        self.rnd = random.Random(11)
        self.weather = Weather(self.rnd)
        self.t = 0.0
        self.px = 0.0
        self.hero = Detective()
        self.motes = [(self.rnd.random(), self.rnd.random(), self.rnd.uniform(10, 26), self.rnd.uniform(0.3, 1.0),
                       self.rnd.uniform(0, TAU)) for _ in range(28)]
        self.clouds = [(self.rnd.random(), self.rnd.uniform(0.02, 0.26), self.rnd.uniform(0.55, 1.2),
                        self.rnd.uniform(4, 11), k % 3) for k in range(6)]
        self.low_clouds = [(self.rnd.random(), self.rnd.uniform(0.50, 0.60), self.rnd.uniform(0.6, 0.95),
                            self.rnd.uniform(6, 12), k % 3) for k in range(3)]
        self.overlay = None
        self.progress_source = None
        self.hooks: list = []
        self.flash_a = 0.0
        self.bolts: list = []           # [punkty, gałąź, wiek]
        self.splashes: list = []        # [x, y, wiek]
        self.shooting: list = []        # [x, y, vx, vy, wiek, życie]
        self.streaks: list = []         # smugi wiatru [x, y, prędkość, długość, amplituda, faza]
        self.flock = None               # stado ptaków przelatujące nad dachami
        self.airship_x = 0.62           # położenie sterowca (0–1 toru)
        self.hour = None                # godzina na wieży wymuszona w podglądach (None = zegar komputera)
        self.lightning_in = 6.0
        self.shooting_in = 4.0
        self.birds_in = 6.0
        self._layers: dict = {}
        self._order: list = []
        self._wanted: list = []         # pory dnia do przygotowania na zapas
        self._shared: dict = {}
        self._size = None
        self._noise = None
        self._world = None              # świat bez drobnicy: odświeżany rzadziej niż klatka (patrz _world_stale)
        self._world_t = self._world_px = 0.0
        self._rays = None               # wachlarz promieni w pomniejszeniu
        self._rays_t = -1.0
        self._build_geometry()
        self.clock = FrameClock(self)
        self.clock.frame.connect(self._on_frame)
        self.clock.start()

    # ------------------------------------------------------------------ geometria
    def _build_geometry(self) -> None:
        w, h = max(self.width(), 100), max(self.height(), 100)
        self.city = City(w, h)
        self.drops = [Drop(self.rnd, w, h) for _ in range(240)]
        self.flakes = [Flake(self.rnd, w, h) for _ in range(150)]
        self.petals = [Petal(self.rnd, w, h) for _ in range(16)]
        rnd = random.Random(4)
        stars = [[], [], [], []]
        for _ in range(70):
            stars[rnd.randrange(4)].append(QPointF(rnd.uniform(0, w), rnd.uniform(0, h * 0.42)))
        self.star_groups = [QPolygonF(g) for g in stars]

    def resizeEvent(self, event):
        self._build_geometry()
        super().resizeEvent(event)

    def noise_tile(self) -> QPixmap:
        if self._noise is None:
            img = QImage(64, 64, QImage.Format_ARGB32_Premultiplied)
            rnd = random.Random(1)
            for y in range(64):
                for x in range(64):
                    v = rnd.random()
                    a = int(abs(v - 0.5) * 9)
                    img.setPixelColor(x, y, QColor(255, 255, 255, a) if v > 0.5 else QColor(0, 0, 0, a))
            self._noise = QPixmap.fromImage(img)
        return self._noise

    def _check_size(self) -> None:
        key = (self.width(), self.height(), self.devicePixelRatioF())
        if key != self._size:
            self._size = key
            self._layers.clear()
            self._order.clear()
            self._shared.clear()
            self._world = self._rays = None

    def _layer_set(self, name: str) -> Layers:
        """Zestaw buforów pory dnia, być może jeszcze niekompletny. W pamięci zostają najwyżej cztery."""
        L = self._layers.get(name)
        if L is None:
            L = self._layers[name] = Layers(self, name)
        if name in self._order:
            self._order.remove(name)
        self._order.append(name)
        keep = {self.mood.name, self.mood.prev, self.mood.queued, name}
        while len(self._order) > 4:
            old = next((n for n in self._order if n not in keep), None)
            if old is None:
                break
            self._order.remove(old)
            self._layers.pop(old, None)
        return L

    def layers(self, name: str) -> Layers:
        return self._layer_set(name).finish()

    def prepare(self, *names) -> None:
        """Zbuduj bufory pór dnia zawczasu, po kawałku na klatkę (np. „triumph” tuż przed końcem instalacji)."""
        for name in names:
            if name in PALETTES and name not in self._wanted and name not in self._layers:
                self._wanted.append(name)

    def _grow_layers(self) -> bool:
        """Jedna porcja buforów na klatkę. Zwraca True, gdy bieżąca pora dnia jest gotowa do pokazania."""
        if self.width() < 10 or self._size is None:
            return True
        m = self.mood
        if m.fade < 1.0 and m.name != m.prev:
            return self._layer_set(m.name).step()
        if self._wanted:
            name = self._wanted[0]
            if self._layer_set(name).step():
                self._wanted.pop(0)
        return True

    def _shared_pm(self, key: str):
        pm = self._shared.get(key)
        if pm is None:
            pm = getattr(self, f"_build_{key}")()
            self._shared[key] = pm
        return pm

    def _build_vignette(self) -> QPixmap:
        w, h, dpr = self.width(), self.height(), self.devicePixelRatioF()
        pm = new_pixmap(w, h, dpr)
        p = QPainter(pm)
        g = QRadialGradient(QPointF(w / 2, h * 0.5), max(w, h) * 0.75)
        g.setColorAt(0.0, QColor(0, 0, 0, 0))
        g.setColorAt(0.62, QColor(0, 0, 0, 0))
        g.setColorAt(1.0, QColor(0, 0, 0, 125))
        p.fillRect(QRectF(0, 0, w, h), QBrush(g))
        p.end()
        return pm

    def _build_rainbow(self) -> QPixmap:
        w, h, dpr = self.width(), self.height(), self.devicePixelRatioF()
        pm = new_pixmap(w, h, dpr)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        cx, cy, radius = w * 0.32, h * 0.98, h * 0.62
        cols = ("#ff5a5a", "#ffa94d", "#ffe66b", "#7be08a", "#6fb6ff", "#a88bff")
        p.setBrush(Qt.NoBrush)
        for i, col in enumerate(cols):
            c = QColor(col)
            c.setAlphaF(0.34)
            p.setPen(QPen(c, 7.5, Qt.SolidLine, Qt.FlatCap))
            r = radius - i * 7
            p.drawArc(QRectF(cx - r, cy - r, 2 * r, 2 * r), 12 * 16, 156 * 16)
        p.setCompositionMode(QPainter.CompositionMode_DestinationIn)     # końce łuku znikają w mgle
        fade = QLinearGradient(0, cy - radius, 0, cy)
        fade.setColorAt(0.0, QColor(0, 0, 0, 255))
        fade.setColorAt(0.55, QColor(0, 0, 0, 230))
        fade.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.fillRect(QRectF(0, 0, w, h), QBrush(fade))
        p.end()
        return pm

    # ------------------------------------------------------------------ sterowanie
    def set_mood(self, name: str) -> None:
        self.mood.set(name)

    def flash(self, x: float = None) -> None:
        """Piorun: błysk całej sceny i rozgałęziony zygzak (także jako efekt błędu)."""
        w, h = max(1, self.width()), max(1, self.height())
        x = self.rnd.uniform(w * 0.1, w * 0.9) if x is None else x
        pts, y = [QPointF(x, -5)], -5.0
        bottom = h * self.rnd.uniform(0.45, 0.62)
        while y < bottom:
            y += self.rnd.uniform(12, 28)
            x += self.rnd.uniform(-18, 18)
            pts.append(QPointF(x, y))
        branches = []
        for _ in range(2):
            if len(pts) > 5:
                k = self.rnd.randrange(2, len(pts) - 2)
                bx, by = pts[k].x(), pts[k].y()
                branch = [QPointF(bx, by)]
                side = self.rnd.choice((-1, 1))
                for _ in range(self.rnd.randint(3, 5)):
                    bx += self.rnd.uniform(6, 20) * side
                    by += self.rnd.uniform(8, 20)
                    branch.append(QPointF(bx, by))
                branches.append(QPolygonF(branch))
        self.bolts.append([QPolygonF(pts), branches, 0.0])
        self.flash_a = 0.75
        self.hero.startle()

    def _on_frame(self, dt: float, _t: float) -> None:
        self.step(dt)
        self.update()
        if self.overlay is not None:
            self.overlay.update()

    def tick(self, dt: float = 1 / 60) -> None:
        """Krok symulacji bez rysowania (testy, podglądy)."""
        self.step(dt)

    def step(self, dt: float) -> None:
        self.t += dt
        if self._grow_layers():
            self.mood.update(dt)
        wx = self.weather
        wx.update(dt, self.mood.darkness())
        target = 0.0
        pos = self.mapFromGlobal(QCursor.pos())
        if self.width() > 0 and self.rect().contains(pos):
            target = (pos.x() / self.width() - 0.5) * 2
        self.px += (target - self.px) * (1 - math.exp(-dt * 2.5))
        w, h = max(1, self.width()), max(1, self.height())
        wind = wx["wind"]
        ground = h * 0.95
        rnd = self.rnd
        if wx["rain"] > 0.02:
            slant = 70 + 170 * wind
            for drop in self.drops:
                drop.y += drop.speed * dt
                drop.x += slant * dt * (0.6 + drop.depth)
                if drop.y > ground + drop.depth * 30:
                    if drop.depth > 0.55 and len(self.splashes) < 70 and rnd.random() < wx["rain"]:
                        self.splashes.append([drop.x, drop.y, 0.0])
                    drop.reset(rnd, w, h)
        if self.splashes:
            for s in self.splashes:
                s[2] += dt
            self.splashes = [s for s in self.splashes if s[2] < 0.3]
        if wx["snow"] > 0.02:
            t = self.t
            for flake in self.flakes:
                flake.y += flake.vy * dt
                flake.x += (6 + 46 * wind + math.sin(t * 0.9 + flake.phase) * flake.sway * 0.08) * dt * (0.5 + flake.depth)
                if flake.y > h + 6 or flake.x > w + 40:
                    flake.reset(rnd, w, h)
        for f in self.petals:
            f.x += (f.vx + 90 * wind + math.sin(self.t * 1.1 + f.phase) * 14) * dt
            f.y += f.vy * dt
            f.rot += f.vrot * dt
            if f.y > h + 20 or f.x > w + 60:
                f.reset(rnd, w, h)
        self.airship_x = (self.airship_x + dt * (0.006 + 0.010 * wind)) % 1.0
        self._step_life(dt, w, h, wind)
        if wx["storm"] > 0.5:
            self.lightning_in -= dt
            if self.lightning_in <= 0:
                self.flash()
                self.lightning_in = rnd.uniform(3.5, 9.0)
        if self.bolts:
            for b in self.bolts:
                b[2] += dt
            self.bolts = [b for b in self.bolts if b[2] < 0.4]
        self.flash_a *= math.exp(-dt * 7.0)
        if self.progress_source is not None:
            self.hero.set_progress(self.progress_source())
        self.hero.env = {"rain": wx["rain"], "snow": wx["snow"], "storm": wx["storm"], "wind": wind,
                         "aurora": wx["aurora"] * self.mood.darkness(), "dark": self.mood.darkness()}
        for hook in self.hooks:
            hook(dt)
        self.hero.update(dt)
        if self.overlay is not None:
            self.overlay.step(dt)

    def _step_life(self, dt: float, w: float, h: float, wind: float) -> None:
        """Spadające gwiazdy, stada ptaków i smugi wiatru."""
        m, wx, rnd = self.mood, self.weather, self.rnd
        clear = 1.0 - wx["overcast"]
        if m["stars"] > 0.5 and clear > 0.6:
            self.shooting_in -= dt
            if self.shooting_in <= 0:
                self.shooting_in = rnd.uniform(5.0, 14.0)
                side = rnd.choice((-1, 1))
                speed = rnd.uniform(520, 760)
                ang = math.radians(rnd.uniform(18, 34))
                self.shooting.append([rnd.uniform(w * 0.15, w * 0.85), rnd.uniform(h * 0.03, h * 0.28),
                                      side * math.cos(ang) * speed, math.sin(ang) * speed, 0.0, rnd.uniform(0.6, 0.9)])
        for s in self.shooting:
            s[0] += s[2] * dt
            s[1] += s[3] * dt
            s[4] += dt
        self.shooting = [s for s in self.shooting if s[4] < s[5]]
        birds_ok = m["birds"] > 0.3 and wx["rain"] < 0.2 and wx["snow"] < 0.4
        if self.flock is None and birds_ok:
            self.birds_in -= dt
            if self.birds_in <= 0:
                self.birds_in = rnd.uniform(22, 50)
                d = rnd.choice((-1, 1))
                n = rnd.randint(4, 7)
                birds = [(-k * 13 - rnd.uniform(0, 5), (k % 2) * rnd.uniform(5, 9) * (1 if k % 4 < 2 else -1),
                          rnd.uniform(0, TAU), rnd.uniform(0.8, 1.2)) for k in range(n)]
                self.flock = {"x": -60.0 if d > 0 else w + 60.0, "y": rnd.uniform(h * 0.16, h * 0.36), "d": d,
                              "v": rnd.uniform(38, 58), "birds": birds, "t": 0.0}
        if self.flock is not None:
            f = self.flock
            f["t"] += dt
            f["x"] += f["d"] * (f["v"] + 25 * wind) * dt
            f["y"] += math.sin(f["t"] * 0.7) * 6 * dt
            if f["x"] < -160 or f["x"] > w + 160:
                self.flock = None
        if wind > 0.25:
            while len(self.streaks) < int(2 + 6 * wind):
                self.streaks.append([rnd.uniform(-260, -40), rnd.uniform(h * 0.08, h * 0.85), rnd.uniform(260, 460),
                                     rnd.uniform(70, 170), rnd.uniform(3, 9), rnd.uniform(0, TAU)])
        for s in self.streaks:
            s[0] += s[2] * (0.6 + 0.6 * wind) * dt
        self.streaks = [s for s in self.streaks if s[0] - s[3] < w + 20 and (wind > 0.2 or s[0] > -20)]

    # ------------------------------------------------------------------ rysowanie
    def _world_stale(self) -> bool:
        """Niebo, miasto i chmury suną po kilka pikseli na sekundę – wystarczy im 24-36 odświeżeń. Co klatkę
        odświeża się je tylko wtedy, gdy ruch byłby widoczny: paralaksa za kursorem, spadająca gwiazda."""
        if self._world is None or self.shooting:
            return True
        if abs(self.px - self._world_px) * 34 > 0.4:
            return True
        age = self.t - self._world_t
        return age < 0 or age >= (1 / 36 if self.weather["wind"] > 0.3 else 1 / 24) - 0.002

    def _refresh_world(self, w: int, h: int) -> None:
        if self._world is None:
            dpr = self.devicePixelRatioF()
            self._world = QPixmap(int(math.ceil(w * dpr)), int(math.ceil(h * dpr)))
            self._world.setDevicePixelRatio(dpr)
        self._world_t, self._world_px = self.t, self.px
        p = QPainter(self._world)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        self._paint_world(p, w, h, *self._mix())
        p.end()

    def _mix(self):
        """Bufory warstw z wagami: w trakcie zmiany pory dnia przenikają się dwa zestawy."""
        m = self.mood
        f = m.blend
        if f <= 0.0 and m.prev != m.name and m.prev in self._layers:      # nowy zestaw jeszcze powstaje
            frm = self.layers(m.prev)
            return [(frm, 1.0)], [(frm, 1.0)]
        to = self.layers(m.name)
        frm = self.layers(m.prev) if f < 1.0 and m.prev != m.name else None
        solid = [(frm, 1.0), (to, f)] if frm else [(to, 1.0)]       # warstwy kryjące
        soft = [(frm, 1.0 - f), (to, f)] if frm else [(to, 1.0)]    # poświaty i półprzezroczyste
        return solid, soft

    def paintEvent(self, event):
        w, h = self.width(), self.height()
        if w < 10 or h < 10:
            return
        self._check_size()
        if self._world_stale():
            self._refresh_world(w, h)
        solid, soft = self._mix()
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        p.drawPixmap(0, 0, self._world)
        self._draw_particles(p, soft, w, h, self.t, self.px)
        self._draw_weather(p, w, h, self.t, self.px)
        self._draw_bolts(p)
        if self.flash_a > 0.01:
            p.fillRect(QRectF(0, 0, w, h), QColor(235, 240, 255, int(255 * self.flash_a * 0.5)))
        p.end()

    def _paint_world(self, p, w, h, solid, soft) -> None:
        m, wx, t, px = self.mood, self.weather, self.t, self.px
        over = wx["overcast"]
        clear = 1.0 - over * 0.9
        snow = wx["snow"]
        for L, a in solid:
            p.setOpacity(a)
            p.drawPixmap(0, 0, L.sky)
        p.setOpacity(1.0)
        self._draw_stars(p, w, h, clear)
        self._draw_aurora(p, w, h)
        self._draw_lights(p, w, h, clear, soft)
        rb = wx["rainbow"] * (1 - m.darkness())
        if rb > 0.02:
            p.setOpacity(rb)
            blit(p, self._shared_pm("rainbow"), px * -8, 0)
            p.resetTransform()
            p.setOpacity(1.0)

        cloud_a = clamp(m["clouds"] * 0.85 + over * 0.6)
        self._draw_clouds(p, soft, self.clouds, w, h, t, px * -10, cloud_a * 0.92, 1.0 + 0.4 * over)
        self._draw_airship(p, solid, w, h, t, px)
        self._draw_band(p, 0, solid, px, snow)
        if m["fog"] > 0.05:
            self._draw_fog(p, soft, w, h * 0.665, m["fog"])
        self._draw_smoke(p, soft, t, px)
        self._draw_band(p, 1, solid, px, snow)
        self._draw_windows(p, soft, t, px)
        self._draw_clouds(p, soft, self.low_clouds, w, h, t, px * -16, cloud_a * 0.30, 1.0)
        if m["fog"] > 0.05:
            self._draw_fog(p, soft, w, h * 0.80, m["fog"] * 0.8)
        self._draw_band(p, 2, solid, px, snow)
        self._draw_lamps(p, soft, w, h, t, px)
        if wx["fog"] > 0.05:
            self._draw_fog(p, soft, w, h * 0.72, wx["fog"] * 1.2, fast=True)
            self._draw_fog(p, soft, w, h * 0.30, wx["fog"] * 0.9, fast=True)
        if over > 0.02:
            self._draw_overcast(p, soft, w, h, t, over)
        p.setOpacity(1.0 if over < 0.3 else 1.0 + 0.4 * (over - 0.3))
        p.drawPixmap(0, 0, self._shared_pm("vignette"))

    # ------------------------------------------------------------------ warstwy
    PARALLAX = (5, 12, 24)

    def _draw_band(self, p, i, solid, px, snow) -> None:
        shift = -MARGIN + px * self.PARALLAX[i]
        passes = [(L.bands[i], a) for L, a in solid]
        if snow > 0.02:
            for L, a in solid:
                white = L.snow_band(self, i)
                if white is not None:
                    passes.append((white, a * clamp(snow) * (0.7, 0.9, 0.9)[i]))
        for pm, a in passes:
            if a > 0.004:
                p.setOpacity(a)
                blit(p, pm, shift, 0)
        if i == 1:                          # zegar na wieży pokazuje godzinę z komputera
            now = datetime.datetime.now()
            cx, cy, r = self.city.clock
            p.setOpacity(1.0)
            p.setTransform(QTransform.fromTranslate(px * self.PARALLAX[1], 0))
            draw_clock_hands(p, cx, cy, r, now.hour + now.minute / 60 if self.hour is None else self.hour)
        p.resetTransform()
        p.setOpacity(1.0)

    def _draw_airship(self, p, solid, w, h, t, px) -> None:
        if self.weather["storm"] > 0.5:
            return
        x = -130 + (w + 260) * self.airship_x + px * -4
        y = h * 0.075 + math.sin(t * 0.6) * 4
        for L, a in solid:
            p.setOpacity(a * (1 - 0.5 * self.weather["fog"]))
            blit(p, L.airship, x, y, 0.82)
        p.resetTransform()
        p.setOpacity(1.0)

    def _draw_smoke(self, p, soft, t, px) -> None:
        amount, wind = self.mood["smoke"], self.weather["wind"]
        for L, a in soft:
            if a <= 0.004:
                continue
            for k, (x, y) in enumerate(self.city.smoke):
                for i in range(6):
                    u = (t * 0.085 + i / 6 + k * 0.137) % 1.0
                    s = 0.22 + 0.95 * u
                    sx = x + px * self.PARALLAX[1] + (14 + 90 * wind) * u ** 1.4 + math.sin(t * 0.8 + k + u * 5) * 5 * u
                    p.setOpacity(a * amount * 0.55 * math.sin(math.pi * min(1.0, u * 1.1 + 0.06)))
                    blit(p, L.puff, sx - 24 * s, y - 82 * u - 24 * s, s)
        p.resetTransform()
        p.setOpacity(1.0)

    def _draw_windows(self, p, soft, t, px) -> None:
        """Kilka okien mruga: ktoś przechodzi z lampą, ktoś gasi światło."""
        lit = self.mood["lit"]
        if lit < 0.2:
            return
        for L, a in soft:
            if a <= 0.004:
                continue
            for k, (x, y, u) in enumerate(self.city.twinkle):
                p.setOpacity(a * lit * clamp(0.42 + 0.42 * noise(t * (0.25 + 0.5 * u) + k * 9.1, k)))
                blit(p, L.lamp_glow, x + px * self.PARALLAX[1] - 15, y - 15, 0.25)
        p.resetTransform()
        p.setOpacity(1.0)

    def _draw_lamps(self, p, soft, w, h, t, px) -> None:
        lit = clamp(self.mood["lit"] + 0.5 * self.weather["overcast"])
        if lit < 0.03:
            return
        for L, a in soft:
            if a <= 0.004:
                continue
            for k, x in enumerate(self.city.lamps):
                p.setOpacity(a * lit * (0.86 + 0.14 * noise(t * 3.1, 5 + k)))
                for s in (2.0, 0.8):
                    blit(p, L.lamp_glow, x + px * self.PARALLAX[2] - 60 * s, self.city.lamp_top - 60 * s, s)
        p.resetTransform()
        p.setOpacity(1.0)

    def _draw_stars(self, p, w, h, clear) -> None:
        amount = self.mood["stars"] * clear
        if amount < 0.02:
            return
        t = self.t
        for grp, pts in enumerate(self.star_groups):
            a = amount * (0.45 + 0.55 * math.sin(t * (0.8 + grp * 0.45) + grp * 1.7)) ** 2
            p.setPen(QPen(QColor(255, 255, 255, int(255 * clamp(a))), 1.6 + grp * 0.35, Qt.SolidLine, Qt.RoundCap))
            p.drawPoints(pts)
        for x, y, vx, vy, age, life in self.shooting:
            u = age / life
            a = amount * math.sin(math.pi * u)
            sp = math.hypot(vx, vy)
            tail = 70 + 50 * u
            tx, ty = x - vx / sp * tail, y - vy / sp * tail
            g = QLinearGradient(QPointF(x, y), QPointF(tx, ty))
            g.setColorAt(0, QColor(255, 255, 255, int(255 * a)))
            g.setColorAt(1, QColor(200, 220, 255, 0))
            p.setPen(QPen(QBrush(g), 1.7, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(x, y), QPointF(tx, ty))
            p.setPen(QPen(QColor(255, 255, 255, int(230 * a)), 3.2, Qt.SolidLine, Qt.RoundCap))
            p.drawPoint(QPointF(x, y))

    def _draw_aurora(self, p, w, h) -> None:
        amount = self.weather["aurora"] * (0.25 + 0.75 * self.mood.darkness())
        if amount < 0.02:
            return
        t = self.t
        colors = ((90, 255, 170), (110, 210, 255), (200, 120, 255))
        p.setPen(Qt.NoPen)
        for k, (r, g, b) in enumerate(colors):
            base = h * (0.15 + 0.07 * k)
            low, high = [], []
            for i in range(0, 37):
                x = w * i / 36
                y = base + math.sin(x * 0.011 + t * (0.32 + 0.1 * k) + k * 2) * 18 + noise(x * 0.01 + t * 0.25, k) * 9
                height = 55 + 35 * (0.5 + 0.5 * math.sin(x * 0.019 + t * 0.4 + k * 1.3))
                low.append(QPointF(x, y))
                high.append(QPointF(x, y - height))
            path = QPainterPath(low[0])
            for pt in low[1:]:
                path.lineTo(pt)
            for pt in reversed(high):
                path.lineTo(pt)
            path.closeSubpath()
            grad = QLinearGradient(0, base - 90, 0, base + 22)
            grad.setColorAt(0.0, QColor(r, g, b, 0))
            grad.setColorAt(0.72, QColor(r, g, b, int(110 * amount)))
            grad.setColorAt(0.86, QColor(r, g, b, int(170 * amount)))
            grad.setColorAt(1.0, QColor(r, g, b, 0))
            p.setBrush(QBrush(grad))
            p.drawPath(path)

    def _draw_lights(self, p, w, h, clear, soft) -> None:
        m, px = self.mood, self.px
        sun = m["sun"] * (0.35 + 0.65 * clear)
        sx, sy = w * 0.52 + px * -6, h * m["sun_y"]
        if sun > 0.01:
            for L, a in soft:
                if L.sun is not None and a > 0.004:
                    p.setOpacity(sun * a)
                    blit(p, L.sun, sx - 210, sy - 210)
            p.resetTransform()
            p.setOpacity(1.0)
            rays = m["rays"] * sun * (0.5 + 0.5 * clamp(1.0 - abs(self.weather["overcast"] - 0.45) * 2.0)
                                      if self.weather["overcast"] > 0.1 else 1.0)
            if rays > 0.02:
                self._draw_rays(p, soft, sx, sy, h, rays)
        moon = m["moon"] * clear
        mx, my = w * 0.64 + px * -5, h * m["moon_y"]
        if moon > 0.01:
            for L, a in soft:
                if L.moon is not None and a > 0.004:
                    p.setOpacity(moon * a)
                    blit(p, L.moon, mx - 190, my - 190)
        p.resetTransform()
        p.setOpacity(1.0)

    def _draw_rays(self, p, soft, sx, sy, h, amount) -> None:
        """Promienie światła: miękkie kliny od słońca w dół, delikatnie się kołyszą. Wachlarz powstaje
        w czterokrotnym pomniejszeniu i kilka razy na sekundę – obrót dużych obrazów jest najdroższą operacją sceny."""
        t, q, pad = self.t, 4.0, 10.0
        x0 = self.width() * 0.52
        if self._rays is None or not 0 <= t - self._rays_t < 0.1 or self.mood.fade < 1.0:
            if self._rays is None:
                self._rays = QPixmap(int((self.width() + 2 * pad) / q) + 2, int(h / q) + 2)
            self._rays_t = t
            self._rays.fill(Qt.transparent)
            rp = QPainter(self._rays)
            rp.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
            scale = h * 1.1 / RAY_LEN / q
            ax, ay = (x0 + pad) / q, sy / q
            for L, a in soft:
                if a <= 0.004 or L.ray is None:
                    continue
                for k in range(6):
                    ang = math.radians(96 + k * 10.5 + math.sin(t * 0.15 + k * 1.7) * 2.2)
                    wide = scale * (0.8 + 0.7 * (0.5 + 0.5 * math.sin(t * 0.21 + k)))
                    c, s = math.cos(ang), math.sin(ang)
                    rp.setOpacity(clamp(a * (0.72 + 0.28 * math.sin(t * 0.33 + k * 2.1))))
                    rp.setTransform(QTransform(c * scale, s * scale, -s * wide, c * wide,
                                               ax + s * wide * RAY_W / 2, ay - c * wide * RAY_W / 2))
                    rp.drawPixmap(0, 0, L.ray)
            rp.end()
        p.setOpacity(clamp(amount))
        p.setTransform(QTransform(q, 0, 0, q, sx - x0 - pad, 0))
        p.drawPixmap(0, 0, self._rays)
        p.resetTransform()
        p.setOpacity(1.0)

    def _draw_clouds(self, p, soft, clouds, w, h, t, shift, amount, grow) -> None:
        if amount <= 0.015:
            return
        speed_k = 1.0 + 4.0 * self.weather["wind"]
        for L, a in soft:
            if a <= 0.004:
                continue
            p.setOpacity(clamp(amount * a))
            for cx, cy, scale, speed, shape in clouds:
                pm = L.clouds[shape]
                s = scale * grow
                pw = pm.width() / pm.devicePixelRatio() * s
                x = ((cx * (w + pw + 80) + t * speed * speed_k + shift) % (w + pw + 80)) - pw
                blit(p, pm, x, cy * h, s)
        p.resetTransform()
        p.setOpacity(1.0)

    def _draw_fog(self, p, soft, w, base, amount, fast=False) -> None:
        speed = 7 + 30 * self.weather["wind"]
        for L, a in soft:
            if a <= 0.004:
                continue
            p.setOpacity(clamp(amount * (0.9 if fast else 1.3)) * a)
            for i in range(5 if fast else 4):
                x = ((i * 380 + self.t * (speed + i * 3) * (1.6 if fast else 1.0) - self.px * 14) % (w + 700)) - 650
                blit(p, L.fog, x, base - 30 + (i % 2) * 40)
        p.resetTransform()
        p.setOpacity(1.0)

    def _draw_particles(self, p, soft, w, h, t, px) -> None:
        m, wx = self.mood, self.weather
        amount = m["motes"] * (1 - 0.6 * wx["rain"] / 1.5)
        if amount > 0.02:
            p.setCompositionMode(QPainter.CompositionMode_Plus)
            for L, a in soft:
                if a <= 0.004:
                    continue
                for fx, fy, speed, size, ph in self.motes:
                    y = h - ((fy * h + t * speed) % (h * 1.05))
                    x = (fx * w + math.sin(t * 0.7 + ph) * 26 + px * 14 + t * 30 * wx["wind"]) % w
                    s = (10 + 16 * size) / 32
                    p.setOpacity(clamp(amount) * a * (0.3 + 0.6 * (0.5 + 0.5 * math.sin(t * 2.1 + ph * 3))))
                    blit(p, L.mote, x - 16 * s, y - 16 * s, s)
            p.setCompositionMode(QPainter.CompositionMode_SourceOver)
            p.resetTransform()
            p.setOpacity(1.0)
        count = int(len(self.petals) * clamp(m["petals"] * (1 - 0.8 * min(1.0, wx["rain"])) * 0.8))
        if count:
            for L, a in soft:
                if a <= 0.004:
                    continue
                p.setOpacity(0.92 * a)
                for pe in self.petals[:count]:
                    turn = 0.35 + 0.65 * abs(math.sin(t * 1.7 + pe.phase))      # płatek obraca się w locie
                    ang = math.radians(pe.rot + math.sin(t * 2 + pe.phase) * 25)
                    c, s, k = math.cos(ang), math.sin(ang), pe.size * 0.44
                    x, y = pe.x + px * 10, pe.y
                    p.setTransform(QTransform(c * k, s * k, -s * k * turn, c * k * turn,
                                              x - (c * 13 - s * 9 * turn) * k, y - (s * 13 + c * 9 * turn) * k))
                    p.drawPixmap(0, 0, L.petals[pe.tone])
            p.resetTransform()
            p.setOpacity(1.0)
        if self.flock is not None:
            f = self.flock
            dark = m.mix("near", "sky_top", 0.25)
            dark.setAlpha(int(200 * clamp(m["birds"] * 1.3)))
            p.setPen(QPen(dark, 1.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            lines = []
            for dx, dy, ph, size in f["birds"]:
                bx = f["x"] + dx * f["d"]
                by = f["y"] + dy + math.sin(f["t"] * 1.3 + ph) * 2
                flap = math.sin(f["t"] * 9.0 * size + ph)
                span = 4.6 * size
                lift = flap * 3.2 * size
                lines.append(QLineF(bx - span, by - lift, bx, by + 0.8))
                lines.append(QLineF(bx, by + 0.8, bx + span, by - lift))
            p.drawLines(lines)

    def _draw_weather(self, p, w, h, t, px) -> None:
        wx = self.weather
        snow = wx["snow"]
        if snow > 0.02:
            groups = ([], [], [])
            for fl in self.flakes:
                x = fl.x + px * (4 + 14 * fl.depth) + math.sin(t * 1.2 + fl.phase) * fl.sway * 0.3
                groups[fl.group].append(QPointF(x, fl.y))
            a = min(1.0, snow)
            for gi, pts in enumerate(groups):
                if not pts:
                    continue
                size = (1.6, 2.6, 3.8)[gi]
                poly = QPolygonF(pts)
                p.setPen(QPen(QColor(90, 125, 170, int(90 * a)), size + 1.6, Qt.SolidLine, Qt.RoundCap))
                p.drawPoints(poly)
                p.setPen(QPen(QColor(255, 255, 255, int(255 * a * (0.6 + 0.2 * gi))), size, Qt.SolidLine, Qt.RoundCap))
                p.drawPoints(poly)
        rain = wx["rain"]
        if rain > 0.02:
            n = int(len(self.drops) * min(1.0, rain / 1.5))
            slant = (70 + 170 * wx["wind"]) / 700
            far, near = [], []
            for d in self.drops[:n]:
                line = QLineF(d.x, d.y, d.x - d.length * slant * 2.2, d.y - d.length)
                (near if d.depth > 0.5 else far).append(line)
            alpha = min(1.0, rain)
            p.setPen(QPen(QColor(200, 220, 255, int(85 * alpha)), 1.0, Qt.SolidLine, Qt.RoundCap))
            p.drawLines(far)
            p.setPen(QPen(QColor(215, 230, 255, int(150 * alpha)), 1.4, Qt.SolidLine, Qt.RoundCap))
            p.drawLines(near)
            if self.splashes:
                lines = []
                for x, y, age in self.splashes:
                    u = age / 0.3
                    r = 2 + 6 * u
                    lines.append(QLineF(x, y, x - r, y - 3 * (1 - u)))
                    lines.append(QLineF(x, y, x + r, y - 3 * (1 - u)))
                p.setPen(QPen(QColor(220, 235, 255, int(120 * alpha)), 1.0, Qt.SolidLine, Qt.RoundCap))
                p.drawLines(lines)
        if self.streaks:
            wind = wx["wind"]
            for x, y, speed, length, amp, ph in self.streaks:
                path = QPainterPath(QPointF(x - length, y))
                for k in range(1, 7):
                    u = k / 6
                    path.lineTo(x - length + length * u, y + math.sin(ph + u * 4 + t * 2) * amp * math.sin(math.pi * u))
                g = QLinearGradient(QPointF(x - length, y), QPointF(x, y))
                a = int(95 * clamp(wind * 1.3))
                g.setColorAt(0.0, QColor(255, 255, 255, 0))
                g.setColorAt(0.6, QColor(255, 255, 255, a))
                g.setColorAt(1.0, QColor(255, 255, 255, 0))
                p.setPen(QPen(QBrush(g), 1.3, Qt.SolidLine, Qt.RoundCap))
                p.setBrush(Qt.NoBrush)
                p.drawPath(path)

    def _draw_overcast(self, p, soft, w, h, t, over) -> None:
        """Ciężkie chmury burzowe u góry i przyciemnienie świata."""
        p.fillRect(QRectF(0, 0, w, h), QColor(40, 46, 62, int(95 * over)))
        if over > 0.25:
            a = (over - 0.25) / 0.75
            speed = 5 + 14 * self.weather["wind"]
            for L, wgt in soft:
                if wgt <= 0.004:
                    continue
                L.ensure_storm()
                for k in range(5):
                    pm = L.storm[k % 2]
                    pw = pm.width() / pm.devicePixelRatio()
                    span = w + pw
                    x = ((k * 230 + t * speed * (1 + 0.15 * k)) % span) - pw
                    p.setOpacity(clamp(a * 0.85) * wgt)
                    blit(p, pm, x, -60 + (k % 3) * 22, 1.0 + 0.15 * (k % 2))
            p.resetTransform()
            p.setOpacity(1.0)

    def _draw_bolts(self, p) -> None:
        for pts, branches, age in self.bolts:
            u = age / 0.4
            fade = (1 - u) * (0.6 + 0.4 * math.sin(age * 60))
            for width, alpha in ((10, 0.16), (4.5, 0.42), (1.8, 1.0)):
                pen = QPen(QColor(232, 238, 255, int(255 * alpha * clamp(fade))), width, Qt.SolidLine, Qt.RoundCap,
                           Qt.RoundJoin)
                p.setPen(pen)
                p.drawPolyline(pts)
                pen.setWidthF(width * 0.55)
                p.setPen(pen)
                for br in branches:
                    p.drawPolyline(br)


class FxOverlay(QWidget):
    """Warstwa na wierzchu okna: detektyw, srebrny pył za kursorem, fale po kliknięciu, cięcie i rozsypka płatków i kart."""

    def __init__(self, scene: SceneWidget, parent=None):
        super().__init__(parent)
        self.scene = scene
        scene.overlay = self
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.sparks: list = []        # [x, y, vx, vy, życie, rozmiar]
        self.ripples: list = []       # [x, y, wiek]
        self.shards: list = []        # płatki i karty po rozsypce okna
        self.streaks: list = []       # [x, y, wiek]
        self.last_pos = None
        self.cursors = None           # (zwykły, łapka) – łapka, gdy kursor jest nad detektywem
        self.blocked_click = lambda widget: None    # kliknięto nieczynny przycisk
        self._over_hero = False
        self._stamp = None
        self._spark_pm = None
        QApplication.instance().installEventFilter(self)

    def eventFilter(self, obj, event):
        """Każde kliknięcie w oknie: fala, a detektyw reaguje. To samo zdarzenie Qt podaje po kolei wszystkim elementom
        pod kursorem, a drugie z szybkich kliknięć nazywa podwójnym – liczy się każde, ale tylko raz."""
        if event.type() not in (QEvent.MouseButtonPress, QEvent.MouseButtonDblClick) or not self.isVisible():
            return False
        if not isinstance(obj, QWidget) or obj.window() != self.window() or event.timestamp() == self._stamp:
            return False
        self._stamp = event.timestamp()
        pos = self.mapFromGlobal(event.globalPosition().toPoint())
        if self.rect().contains(pos):
            self.ripples.append([pos.x(), pos.y(), 0.0])
            hero, target = self.scene.hero, obj
            while target is not None and not getattr(target, "takes_clicks", False):
                target = target.parentWidget()
            if target is None:
                if not hero.poke_at(pos.x(), pos.y()):
                    hero.click_away(pos.x(), pos.y())
            else:
                hero.glance(pos.x())
                if not target.isEnabled():
                    self.blocked_click(target)
        return False

    def step(self, dt: float) -> None:
        pos = self.mapFromGlobal(QCursor.pos())
        inside = self.rect().contains(pos)
        hero = self.scene.hero
        hero.look_at = (pos.x(), pos.y()) if inside else None
        over = inside and hero.part_at(pos.x(), pos.y()) is not None
        if over != self._over_hero and self.cursors:
            self._over_hero = over
            self.scene.setCursor(self.cursors[over])
        if inside:
            if self.last_pos is not None:
                dx, dy = pos.x() - self.last_pos.x(), pos.y() - self.last_pos.y()
                dist = math.hypot(dx, dy)
                if dist > 2 and len(self.sparks) < 90:
                    for _ in range(min(3, 1 + int(dist / 14))):
                        self.sparks.append([pos.x() + random.uniform(-3, 3), pos.y() + random.uniform(-3, 3),
                                            random.uniform(-12, 12), random.uniform(-30, -6),
                                            random.uniform(0.45, 0.9), random.uniform(0.7, 1.3)])
            self.last_pos = pos
        else:
            self.last_pos = None
        if self.sparks:
            for s in self.sparks:
                s[0] += s[2] * dt
                s[1] += s[3] * dt
                s[4] -= dt
            self.sparks = [s for s in self.sparks if s[4] > 0]
        if self.ripples:
            for r in self.ripples:
                r[2] += dt
            self.ripples = [r for r in self.ripples if r[2] < 0.6]
        if self.shards:
            for sh in self.shards:
                sh[0] += sh[2] * dt
                sh[1] += sh[3] * dt
                sh[3] += 120 * dt
                sh[2] *= 1 - 0.8 * dt
                sh[4] += sh[5] * dt
                sh[6] -= dt
            self.shards = [sh for sh in self.shards if sh[6] > 0]
        if self.streaks:
            for st in self.streaks:
                st[2] += dt
            self.streaks = [st for st in self.streaks if st[2] < 0.5]

    def slash_streak(self, x: float, y: float) -> None:
        self.streaks.append([x, y, 0.0])

    def shatter(self, origin_x: float, origin_y: float, count: int = 170) -> None:
        """Okno rozsypuje się w płatki róż i wizytówki (i śnieg, jeśli pada)."""
        w, h = max(1, self.width()), max(1, self.height())
        for _ in range(count):
            x, y = random.uniform(0, w), random.uniform(0, h)
            dx, dy = x - origin_x, y - origin_y
            dist = max(30.0, math.hypot(dx, dy))
            push = random.uniform(60, 190)
            self.shards.append([x, y, dx / dist * push + random.uniform(-30, 30),
                                dy / dist * push * 0.4 - random.uniform(40, 140),
                                random.uniform(0, 360), random.uniform(-200, 200), random.uniform(0.9, 1.6),
                                random.uniform(0.8, 1.6), random.random()])

    def _spark(self) -> QPixmap:
        if self._spark_pm is None:
            self._spark_pm = Layers._glow([255, 255, 255], 24, self.devicePixelRatioF(), core=True)
        return self._spark_pm

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        m = self.scene.mood
        self.scene.hero.draw(p, m)
        if self.sparks:
            p.setCompositionMode(QPainter.CompositionMode_Plus)
            spark = self._spark()
            tint = m.color("accent2")
            for x, y, vx, vy, life, size in self.sparks:
                p.setOpacity(clamp(life * 1.3) * 0.9)
                s = size * 0.55
                blit(p, spark, x - 12 * s, y - 12 * s, s)
            p.resetTransform()
            p.setOpacity(1.0)
            p.setCompositionMode(QPainter.CompositionMode_SourceOver)
            dots = [QPointF(x, y) for x, y, vx, vy, life, size in self.sparks if life > 0.25]
            if dots:
                tint.setAlpha(170)
                p.setPen(QPen(tint, 1.6, Qt.SolidLine, Qt.RoundCap))
                p.drawPoints(QPolygonF(dots))
        for x, y, age in self.ripples:
            u = age / 0.6
            e = 1 - (1 - u) ** 3
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(m.color("accent2", (1 - u) * 0.85), 2.2 * (1 - u) + 0.6))
            p.drawEllipse(QPointF(x, y), 4 + 28 * e, 4 + 28 * e)
            p.setPen(QPen(m.color("aether", (1 - u) * 0.5), 1.0))
            p.drawEllipse(QPointF(x, y), 2 + 15 * e, 2 + 15 * e)
        for x, y, age in self.streaks:
            u = age / 0.5
            for width, alpha in ((14, 0.25), (6, 0.6), (2.2, 1.0)):
                p.setPen(QPen(QColor(255, 255, 255, int(255 * alpha * (1 - u))), width * (1 - 0.5 * u),
                              Qt.SolidLine, Qt.RoundCap))
                reach = 34 + 30 * min(1.0, u * 3)
                p.drawLine(QLineF(x - reach, y + reach * 0.55, x + reach, y - reach * 0.55))
        if self.shards:
            snow = self.scene.weather["snow"] > 0.5
            sprites = self.scene.hero.shard_sprites(self.devicePixelRatioF())
            for x, y, vx, vy, rot, vrot, life, size, tone in self.shards:
                a = clamp(life * 1.4)
                if snow and tone < 0.4:
                    p.resetTransform()
                    p.setOpacity(1.0)
                    p.setPen(QPen(QColor(255, 255, 255, int(255 * a)), size * 3, Qt.SolidLine, Qt.RoundCap))
                    p.drawPoint(QPointF(x, y))
                    continue
                pm = sprites[int(tone * len(sprites)) % len(sprites)]
                ang = math.radians(rot)
                c, s = math.cos(ang) * size, math.sin(ang) * size
                p.setOpacity(a)
                p.setTransform(QTransform(c, s, -s, c, x - (c * 11 - s * 4.5), y - (s * 11 + c * 4.5)))
                p.drawPixmap(0, 0, pm)
            p.resetTransform()
            p.setOpacity(1.0)
        p.end()


# ---------------------------------------------------------------- kursor i ikona

def make_cursor(hover: bool = False) -> QCursor:
    """Kursor: stalówka wiecznego pióra (nad przyciskiem złota)."""
    pix = QPixmap(36, 36)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    nib = QPainterPath(QPointF(3, 3))
    nib.cubicTo(13, 5, 21, 11, 22, 17)
    nib.lineTo(26.5, 21.5)
    nib.lineTo(21.5, 26.5)
    nib.lineTo(17, 22)
    nib.cubicTo(11, 21, 5, 13, 3, 3)
    g = QLinearGradient(4, 4, 24, 24)
    g.setColorAt(0, QColor("#ffffff"))
    g.setColorAt(1, QColor("#a9b7da") if not hover else QColor("#f0b84a"))
    p.setPen(QPen(QColor(22, 18, 44, 235), 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(QBrush(g))
    p.drawPath(nib)
    p.setPen(QPen(QColor(22, 18, 44, 200), 1.2))
    p.drawLine(QLineF(5, 5, 13.5, 13.5))
    p.setBrush(QColor(22, 18, 44))
    p.drawEllipse(QPointF(14.6, 14.6), 1.6, 1.6)
    p.setPen(QPen(QColor("#d23a55"), 3.0, Qt.SolidLine, Qt.RoundCap))
    p.drawLine(QLineF(25.5, 25.5, 28.5, 28.5))
    p.end()
    return QCursor(pix, 3, 3)


def make_icon(size: int = 256) -> QPixmap:
    """Ikona: lupa detektywa, a w jej szkle Srebrny Pałac na tle księżyca."""
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(size / 256, size / 256)
    p.setPen(Qt.NoPen)
    bg = QLinearGradient(0, 0, 0, 256)
    bg.setColorAt(0, QColor("#39457f"))
    bg.setColorAt(1, QColor("#0e1230"))
    p.setBrush(QBrush(bg))
    p.drawRoundedRect(QRectF(8, 8, 240, 240), 52, 52)
    # rączka
    for color, width in (("#170d1e", 38), ("#c22f4b", 28), ("#ec6a80", 8)):
        off = -5 if width == 8 else 0
        p.setPen(QPen(QColor(color), width, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QLineF(176 + off, 178 - off * 0.2, 214 + off, 216 - off * 0.2))
    cx, cy, r = 112.0, 112.0, 74.0
    glass = QPainterPath()
    glass.addEllipse(QPointF(cx, cy), r, r)
    sky = QLinearGradient(0, cy - r, 0, cy + r)
    sky.setColorAt(0, QColor("#5d74c8"))
    sky.setColorAt(1, QColor("#f0c9c4"))
    p.save()
    p.setClipPath(glass)
    p.fillRect(QRectF(cx - r, cy - r, 2 * r, 2 * r), QBrush(sky))
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#fffbe9"))
    p.drawEllipse(QPointF(cx + 20, cy - 22), 36, 36)
    for dx, top, half, roof, light in ((-44, 24, 9, 34, "#aeb9dc"), (46, 18, 9, 34, "#8c97c4"), (-22, 2, 11, 44, "#dfe6fb"),
                                       (24, -2, 11, 44, "#a3aed6"), (0, -18, 14, 52, "#f4f7ff")):
        x, y = cx + dx, cy + top
        g = QLinearGradient(x - half, 0, x + half, 0)
        g.setColorAt(0, QColor(light))
        g.setColorAt(1, QColor("#5f6ba0"))
        p.setBrush(QBrush(g))
        p.drawRect(QRectF(x - half, y, 2 * half, 120))
        p.setBrush(QColor("#2f3a72"))
        p.drawPolygon(QPolygonF([QPointF(x - half - 3, y), QPointF(x, y - roof), QPointF(x + half + 3, y)]))
        p.setBrush(QColor("#ffd27a"))
        p.drawRoundedRect(QRectF(x - 3, y + 14, 6, 15), 3, 3)
    p.fillRect(QRectF(cx - r, cy + 54, 2 * r, 40), QColor("#232b57"))
    p.setBrush(QColor(255, 255, 255, 60))
    shine = QPainterPath(QPointF(cx - r, cy - 6))
    shine.quadTo(cx - 40, cy - 60, cx + 10, cy - r)
    shine.lineTo(cx - 26, cy - r)
    shine.lineTo(cx - r, cy - 34)
    p.drawPath(shine)
    p.restore()
    p.setBrush(Qt.NoBrush)
    for color, width in (("#12142e", 22), ("#dfe5f7", 14), ("#ffffff", 4)):
        p.setPen(QPen(QColor(color), width))
        p.drawEllipse(QPointF(cx, cy), r - (2 if width == 4 else 0), r - (2 if width == 4 else 0))
    p.end()
    return pix
