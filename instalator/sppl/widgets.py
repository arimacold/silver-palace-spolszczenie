"""Widżety w stylu „szkło + eter”: przyciski, przełączniki, pasek postępu, status, panele i okna dialogowe.

Każda klatka sceny odrysowuje wszystko, co na niej leży, dlatego widżety malują się raz do bufora (`Painted`),
a co klatkę tylko go kopiują i dokładają drobne efekty. Wszystkie animacje napędza jeden zegar (`Motion`),
ten sam co scenę – ruch jest równy, a okno rysuje się raz na klatkę.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import Callable, Optional

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import (QBrush, QColor, QFont, QFontMetrics, QFontMetricsF, QLinearGradient, QPainter, QPainterPath, QPen,
                           QPixmap, QPolygonF)
from PySide6.QtWidgets import (QApplication, QDialog, QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton,
                               QSizePolicy, QVBoxLayout, QWidget)

from .anim import Spring, clamp, damp, ease_in_out, ease_out, ease_out_back, smoothstep

BODY_FONT = "Segoe UI"
TITLE_FAMILIES = ["Palatino Linotype", "Book Antiqua", "Georgia", "Times New Roman", "serif"]
HINTS = QPainter.Antialiasing | QPainter.SmoothPixmapTransform | QPainter.TextAntialiasing
TAU = math.tau


# ------------------------------------------------------------------------------ napęd animacji
class Motion(QObject):
    """Wspólny napęd: `run(praca)` rejestruje funkcję `praca(dt) -> bool`, wywoływaną co klatkę, dopóki zwraca True."""

    def __init__(self):
        super().__init__()
        self.t = 0.0
        self.driven = False             # True: tyka scena; False: własny timer (widżet bez sceny)
        self._jobs: dict = {}
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.timeout.connect(self._own_tick)
        self._last = 0.0

    def run(self, job: Callable[[float], bool]) -> None:
        self._jobs[job] = True
        if not self.driven and not self._timer.isActive():
            self._last = time.perf_counter()
            self._timer.start(16)

    def stop(self, job) -> None:
        self._jobs.pop(job, None)

    def _own_tick(self) -> None:
        now = time.perf_counter()
        dt, self._last = min(0.05, now - self._last), now
        if self.driven or not self._jobs:
            self._timer.stop()
        else:
            self.advance(dt)

    def advance(self, dt: float) -> None:
        self.t += dt
        for job in list(self._jobs):
            try:
                alive = job(dt)
            except RuntimeError:        # widżet już usunięty
                alive = False
            if not alive:
                self._jobs.pop(job, None)


class Theme:
    """Globalny dostęp do kolorów bieżącego nastroju sceny, kursorów i zegara animacji."""
    mood = None
    hover_cursor = None
    normal_cursor = None
    icon: Optional[QPixmap] = None
    stage: Optional[QWidget] = None     # scena: względem niej liczy się kolejność wejścia elementów
    intro: Optional[float] = None       # sekundy od pokazania okna; None – wejście zakończone
    INTRO = 1.25
    _motion: Optional[Motion] = None

    @classmethod
    def color(cls, key: str, alpha: float = 1.0) -> QColor:
        if cls.mood is not None:
            return cls.mood.color(key, alpha)
        c = QColor("#3b9be0")
        c.setAlphaF(alpha)
        return c

    @classmethod
    def motion(cls) -> Motion:
        if cls._motion is None:
            cls._motion = Motion()
        return cls._motion

    @classmethod
    def advance(cls, dt: float) -> None:
        if cls.intro is not None:
            cls.intro += dt
            if cls.intro > cls.INTRO:
                cls.intro = None
        cls.motion().advance(dt)

    @classmethod
    def reveal(cls, widget: QWidget) -> float:
        """Krycie widżetu podczas wejścia: elementy pojawiają się falą z góry na dół."""
        if cls.intro is None or cls.stage is None or widget.window() is not cls.stage.window():
            return 1.0
        y = widget.mapTo(cls.stage, QPoint(0, 0)).y() / max(1, cls.stage.height())
        return ease_out((cls.intro - 0.08 - 0.62 * clamp(y)) / 0.45)


# ---------------------------------------------------------------------------------- pomocnicze
def body_font(size: float, bold: bool = False, spacing: float = 0.0) -> QFont:
    f = QFont(BODY_FONT)
    f.setPointSizeF(size)
    f.setBold(bold)
    if spacing:
        f.setLetterSpacing(QFont.AbsoluteSpacing, spacing)
    return f


def with_alpha(c: QColor, a: float) -> QColor:
    out = QColor(c)
    out.setAlphaF(max(0.0, min(1.0, a)))
    return out


def mix(a: QColor, b: QColor, u: float) -> QColor:
    u = clamp(u)
    return QColor(int(a.red() + (b.red() - a.red()) * u), int(a.green() + (b.green() - a.green()) * u),
                  int(a.blue() + (b.blue() - a.blue()) * u), int(a.alpha() + (b.alpha() - a.alpha()) * u))


def blank(w: float, h: float, dpr: float) -> QPixmap:
    pm = QPixmap(max(1, math.ceil(w * dpr)), max(1, math.ceil(h * dpr)))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.transparent)
    return pm


def rounded(r: QRectF, radius: float) -> QPainterPath:
    path = QPainterPath()
    path.addRoundedRect(r, radius, radius)
    return path


def draw_glyph(p: QPainter, name: str, color: QColor, s: float = 1.0, width: float = 2.0) -> None:
    """Prosty znak wokół punktu (0, 0): check, up, down, swap, warn, cross, lock, info, redo, undo."""
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(color, width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    pt = lambda x, y: QPointF(x * s, y * s)                                                     # noqa: E731
    if name == "check":
        p.drawPolyline(QPolygonF([pt(-4.2, 0.2), pt(-1.2, 3.4), pt(4.4, -3.4)]))
    elif name in ("up", "down"):
        d = -1 if name == "up" else 1
        p.drawLine(pt(0, -4.2 * d), pt(0, 4.2 * d))
        p.drawPolyline(QPolygonF([pt(-3.4, 0.9 * d), pt(0, 4.2 * d), pt(3.4, 0.9 * d)]))
    elif name == "swap":
        for y, d in ((-2.4, 1), (2.4, -1)):
            p.drawLine(pt(-4.2, y), pt(4.2, y))
            p.drawPolyline(QPolygonF([pt(2.0 * d, y - 2.1), pt(4.2 * d, y), pt(2.0 * d, y + 2.1)]))
    elif name == "warn":
        p.drawLine(pt(0, -4.4), pt(0, 0.8))
        p.drawPoint(pt(0, 4.2))
    elif name == "cross":
        p.drawLine(pt(-3.3, -3.3), pt(3.3, 3.3))
        p.drawLine(pt(-3.3, 3.3), pt(3.3, -3.3))
    elif name == "lock":
        p.drawArc(QRectF(-2.7 * s, -4.9 * s, 5.4 * s, 6.4 * s), 0, 180 * 16)
        p.drawRoundedRect(QRectF(-3.9 * s, -1.4 * s, 7.8 * s, 5.8 * s), 1.4 * s, 1.4 * s)
    elif name == "info":
        p.drawPoint(pt(0, -4.0))
        p.drawLine(pt(0, -0.8), pt(0, 4.2))
    elif name in ("redo", "undo"):
        d = 1 if name == "redo" else -1
        p.drawArc(QRectF(-4.0 * s, -4.0 * s, 8.0 * s, 8.0 * s), (60 if d > 0 else 120) * 16, 290 * 16 * d)
        p.drawPolyline(QPolygonF([pt(-1.1 * d, -5.6), pt(2.1 * d, -3.5), pt(-0.9 * d, -1.4)]))


def draw_mark(p: QPainter, name: str, color: QColor, radius: float, line: float = 1.0) -> None:
    """Znak w cienkim pierścieniu wokół (0, 0) – ten sam styl w statusie i w okienkach, bez poświaty."""
    p.setPen(QPen(with_alpha(color, 0.9 * line), 1.1 + radius * 0.035))
    p.setBrush(with_alpha(color, 0.14))
    p.drawEllipse(QPointF(0, 0), radius, radius)
    draw_glyph(p, name, color.lighter(112), radius * 0.094, 1.0 + radius * 0.096)


# Znaki na początku napisu przycisku rysujemy sami – w czcionkach Windows bywają maleńkie albo krzywe.
BUTTON_ICONS = {"✓": "check", "✕": "cross", "↺": "undo"}


class Painted:
    """Domieszka do QWidget: `_key()` opisuje wygląd, `_draw(p)` maluje go do bufora (raz, do zmiany klucza),
    a `_live(p, a)` dokłada efekty ruchome. `a` to krycie (wejście okna)."""
    _pm: Optional[QPixmap] = None
    _pm_key: Optional[tuple] = None

    def _key(self) -> tuple:
        return ()

    def _draw(self, p: QPainter) -> None:
        pass

    def _live(self, p: QPainter, a: float) -> None:
        pass

    def _buffer(self) -> QPixmap:
        dpr = self.devicePixelRatioF()
        key = (self.width(), self.height(), dpr) + self._key()
        if self._pm is None or key != self._pm_key:
            pm = blank(self.width(), self.height(), dpr)
            p = QPainter(pm)
            p.setRenderHints(HINTS)
            self._draw(p)
            p.end()
            self._pm, self._pm_key = pm, key
        return self._pm

    def _paint(self, p: QPainter, a: float) -> None:
        p.drawPixmap(0, 0, self._buffer())
        self._live(p, a)

    def paintEvent(self, event) -> None:
        a = Theme.reveal(self)
        if a <= 0.004:
            return
        p = QPainter(self)
        p.setRenderHints(HINTS)
        if a < 1.0:
            p.setOpacity(a)
            p.translate(0, 12.0 * (1.0 - a))
        self._paint(p, a)
        p.end()


# ---------------------------------------------------------------------------------------- tekst
class TextLabel(Painted, QWidget):
    """Tekst z bufora. QLabel ze stylami liczy układ i odrysowuje się od zera w każdej klatce sceny.
    Z `fade` zmiana treści przenika, chyba że zmienia się tylko licznik w nawiasie (postęp pobierania)."""

    def __init__(self, text: str = "", font: Optional[QFont] = None, alpha: int = 215, parent=None,
                 align=Qt.AlignLeft | Qt.AlignVCenter, wrap: bool = False, fade: bool = False):
        super().__init__(parent)
        self._text, self._alpha, self._align, self._wrap, self.fade = text, alpha, align, wrap, fade
        self._old: Optional[QPixmap] = None
        self._u = 1.0
        self.setFont(font or body_font(10))
        policy = QSizePolicy(QSizePolicy.Preferred, QSizePolicy.Minimum if wrap else QSizePolicy.Fixed)
        policy.setHeightForWidth(wrap)
        self.setSizePolicy(policy)

    def text(self) -> str:
        return self._text

    def setText(self, text: str) -> None:
        if text == self._text:
            return
        if self.fade and self.isVisible() and text.split("(")[0] != self._text.split("(")[0] and self._u >= 1.0:
            self._old, self._u = self._buffer(), 0.0
            Theme.motion().run(self._tick)
        self._text = text
        if not self.fade:
            self.updateGeometry()
        self.update()

    def setAlignment(self, align) -> None:
        self._align = align
        self.update()

    def _tick(self, dt: float) -> bool:
        self._u = min(1.0, self._u + dt / 0.22)
        if self._u >= 1.0:
            self._old = None
        self.update()
        return self._u < 1.0

    def _bounds(self, width: int) -> QRect:
        flags = int(self._align) | (int(Qt.TextWordWrap) if self._wrap else 0)
        return QFontMetrics(self.font()).boundingRect(QRect(0, 0, max(10, width), 10000), flags, self._text or " ")

    def hasHeightForWidth(self) -> bool:
        return self._wrap

    def heightForWidth(self, width: int) -> int:
        m = self.contentsMargins()
        return self._bounds(width - m.left() - m.right()).height() + m.top() + m.bottom()

    def sizeHint(self) -> QSize:
        m = self.contentsMargins()
        fm = QFontMetrics(self.font())
        if self._wrap:
            return QSize(260, self.heightForWidth(max(260, self.width())))
        return QSize(fm.horizontalAdvance(self._text) + 2 + m.left() + m.right(), fm.height() + m.top() + m.bottom())

    def minimumSizeHint(self) -> QSize:
        hint = self.sizeHint()
        return QSize(40 if (self._wrap or self.fade) else hint.width(), hint.height())

    def _key(self) -> tuple:
        return (self._text, self._alpha, int(self._align))

    def _draw(self, p: QPainter) -> None:
        r = QRectF(self.contentsRect())
        p.setFont(self.font())
        p.setPen(QColor(255, 255, 255, self._alpha))
        if self._wrap:
            p.drawText(r, int(self._align) | int(Qt.TextWordWrap), self._text)
        else:
            p.drawText(r, int(self._align), QFontMetrics(self.font()).elidedText(self._text, Qt.ElideRight,
                                                                                 int(r.width()) + 1))

    def _paint(self, p: QPainter, a: float) -> None:
        if self._old is not None:
            p.setOpacity(a * (1.0 - smoothstep(self._u)))
            p.drawPixmap(0, 0, self._old)
            p.setOpacity(a * smoothstep(self._u))
        p.drawPixmap(0, 0, self._buffer())


class ShadowLabel(Painted, QWidget):
    """Tekst z miękkim cieniem – czytelny na każdym tle sceny. Wyśrodkowany po rzeczywistym obrysie liter,
    opcjonalnie z pionowym gradientem. `shine()` puszcza po literach refleks światła i zostawia błysk gwiazdy."""

    def __init__(self, text: str, font: QFont, color: QColor = QColor("white"), parent=None, gradient=None,
                 shine_every: float = 0.0):
        super().__init__(parent)
        self.text, self._font, self.color, self.gradient = text, font, color, gradient
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setFixedHeight(int(QFontMetrics(font).height() * 1.25))
        self._path = QPainterPath()
        self._path.addText(0, 0, font, text)
        self._ink = self._path.boundingRect()
        self._mask: Optional[QPixmap] = None
        self._mask_size = None
        self._sweep: Optional[float] = None
        self._every, self._wait = shine_every, 1.6
        if shine_every:
            Theme.motion().run(self._tick)

    def _baseline(self) -> float:
        fm = QFontMetrics(self._font)
        return (self.height() - fm.height()) / 2 + fm.ascent()

    def text_width(self) -> float:
        return self._ink.width()

    def text_left(self) -> float:
        return (self.width() - self._ink.width()) / 2

    def cap_top(self) -> float:
        """Górna krawędź najwyższych liter (w układzie widgetu)."""
        return self._baseline() + self._ink.top()

    def shine(self) -> None:
        self._sweep = 0.0
        Theme.motion().run(self._tick)

    def _tick(self, dt: float) -> bool:
        if self._sweep is not None:
            self._sweep += dt / 1.5
            if self._sweep >= 1.0:
                self._sweep = None
        elif self._every:
            self._wait -= dt
            if self._wait <= 0:
                self._wait, self._sweep = self._every, 0.0
        self.update()
        return self._sweep is not None or bool(self._every)

    def _draw(self, p: QPainter) -> None:
        p.translate(self.text_left() - self._ink.left(), self._baseline())
        for width, alpha, dy in ((7, 0.10, 3), (4.5, 0.18, 2), (2.5, 0.28, 1)):
            p.setPen(QPen(QColor(8, 14, 40, int(255 * alpha)), width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(Qt.NoBrush)
            p.drawPath(self._path.translated(0, dy))
        p.setPen(Qt.NoPen)
        if self.gradient:
            g = QLinearGradient(0, self._ink.top(), 0, self._ink.bottom())
            for stop, color in self.gradient:
                g.setColorAt(stop, QColor(color))
            p.setBrush(QBrush(g))
        else:
            p.setBrush(self.color)
        p.drawPath(self._path)

    def _live(self, p: QPainter, a: float) -> None:
        if self._sweep is None:
            return
        dpr = self.devicePixelRatioF()
        if self._mask is None or self._mask_size != (self.width(), self.height(), dpr):
            self._mask = blank(self.width(), self.height(), dpr)
            self._mask_size = (self.width(), self.height(), dpr)
            mp = QPainter(self._mask)
            mp.setRenderHints(HINTS)
            mp.translate(self.text_left() - self._ink.left(), self._baseline())
            mp.fillPath(self._path, QColor("white"))
            mp.end()
        left, width = self.text_left(), self.text_width()
        u = ease_in_out(min(1.0, self._sweep / 0.72))
        x = left - 70 + (width + 140) * u
        glint = QPixmap(self._mask)
        gp = QPainter(glint)
        gp.setCompositionMode(QPainter.CompositionMode_SourceIn)
        g = QLinearGradient(x - 46, 0, x + 46, 26)
        gold = Theme.color("glow")
        for at, alpha in ((0.0, 0.0), (0.35, 0.55), (0.5, 1.0), (0.65, 0.55), (1.0, 0.0)):
            g.setColorAt(at, with_alpha(mix(gold, QColor("white"), 0.55 if at == 0.5 else 0.1), alpha))
        gp.fillRect(self.rect(), QBrush(g))
        gp.end()
        p.drawPixmap(0, 0, glint)
        if self._sweep > 0.6:                           # błysk na krawędzi ostatniej litery
            k = (self._sweep - 0.6) / 0.4
            size = 15 * math.sin(math.pi * clamp(k))
            p.save()
            p.translate(left + width - 2, self.cap_top() + 3)
            p.rotate(22 * k)
            star = QPainterPath(QPointF(0, -size))
            for i in range(1, 8):
                ang = -math.pi / 2 + i * math.pi / 4
                r = size if i % 2 == 0 else size * 0.16
                star.lineTo(math.cos(ang) * r, math.sin(ang) * r)
            star.closeSubpath()
            p.fillPath(star, with_alpha(QColor("white"), 0.95))
            p.restore()


# ---------------------------------------------------------------------------------------- karty
class GlassCard(Painted, QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_StyledBackground, False)
        self.fill_alpha = (212, 226)    # krycie tła (góra, dół); panel pływający ustawia prawie pełne
        self.phase = 0.0

    def _key(self) -> tuple:
        return self.fill_alpha

    def _draw(self, p: QPainter) -> None:
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        g = QLinearGradient(0, r.top(), 0, r.bottom())
        g.setColorAt(0, QColor(14, 20, 40, self.fill_alpha[0]))
        g.setColorAt(1, QColor(8, 12, 28, self.fill_alpha[1]))
        p.setBrush(QBrush(g))
        p.setPen(QPen(QColor(255, 255, 255, 46), 1.2))
        p.drawRoundedRect(r, 16, 16)

    def _live(self, p: QPainter, a: float) -> None:
        """Świetlna krawędź u góry: przy wejściu rośnie od środka, potem co kilka sekund biegnie po niej iskra."""
        left, right, y = 25.0, self.width() - 25.0, 1.0
        mid, half = (left + right) / 2, (right - left) / 2 * a
        accent = Theme.color("accent2")
        g = QLinearGradient(mid - half, 0, mid + half, 0)
        g.setColorAt(0, with_alpha(accent, 0.0))
        g.setColorAt(0.5, with_alpha(accent, 0.9))
        g.setColorAt(1, with_alpha(accent, 0.0))
        p.setPen(QPen(QBrush(g), 1.6))
        p.drawLine(QPointF(mid - half, y), QPointF(mid + half, y))
        u = ((Theme.motion().t + self.phase) % 7.0) / 1.6
        if u < 1.0 and a >= 1.0:
            x = left + (right - left) * ease_in_out(u)
            bright = math.sin(math.pi * u)
            g = QLinearGradient(x - 60, 0, x + 60, 0)
            g.setColorAt(0, QColor(255, 255, 255, 0))
            g.setColorAt(0.5, QColor(255, 255, 255, int(235 * bright)))
            g.setColorAt(1, QColor(255, 255, 255, 0))
            p.setPen(QPen(QBrush(g), 2.0))
            p.drawLine(QPointF(max(left, x - 60), y), QPointF(min(right, x + 60), y))


# ------------------------------------------------------------------------------------ przyciski
class GlowButton(Painted, QPushButton):
    """Przycisk: primary / success / warn (pełne), busy (trwa praca), done („masz najnowszą wersję”), ghost, danger, link.
    `attention` – przycisk, którego teraz potrzeba: oddycha poświatą i co kilka sekund przebiega po nim refleks."""
    takes_clicks = True     # kliknięcie ma tu swój skutek, więc detektyw nie bierze tego za poszlakę
    SOLID = ("primary", "success", "warn")
    LEVELS = 6
    _level = 0

    def __init__(self, text: str, kind: str = "primary", parent=None, height: int = 44, size: float = 11.5):
        super().__init__(text, parent)
        self.kind = kind
        self.pad = 8 if kind in self.SOLID else 4
        self.attention = False
        self._hover, self._press = Spring(0.0, 3.4, 0.9), Spring(0.0, 7.0, 0.55)
        self._over = False
        self._sweep: Optional[float] = None
        self._next_sweep = 2.5
        self._ripples: list = []            # [x, y, wiek]
        self._tone = self._tone_from = self._target_tone()
        self._tone_u = 1.0
        self._texts: dict = {}
        self._old_text: Optional[tuple] = None
        self._text_u = 1.0
        self.set_face_height(height)
        self.setFont(body_font(size, bold=kind in self.SOLID + ("done",)))
        self.setFocusPolicy(Qt.NoFocus)
        if Theme.hover_cursor is not None:
            self.setCursor(Theme.hover_cursor)

    # ------------------------------------------------------------------ stan
    def set_face_height(self, height: int) -> None:
        """Wysokość samego przycisku; margines na poświatę dochodzi na zewnątrz."""
        self.setFixedHeight(height + 2 * (self.pad - 4))

    def set_kind(self, kind: str) -> None:
        if kind != self.kind:
            self._tone_from, self._tone_u = QColor(self._tone), 0.0
            self.kind = kind
            self._wake()

    def set_attention(self, on: bool) -> None:
        if on != self.attention:
            self.attention = on
            self._next_sweep = 1.2
            self._wake()

    def setText(self, text: str) -> None:
        if text != self.text():
            if self.isVisible() and self.text():
                self._old_text, self._text_u = self._text_key(), 0.0
                self._wake()
            super().setText(text)

    def _target_tone(self) -> QColor:
        if self.kind == "done":
            return QColor("#2fc474")
        if self.kind == "busy":
            return Theme.color("accent2")
        if not self.isEnabled():
            return QColor(96, 104, 128)
        fixed = {"success": "#2fc474", "warn": "#dc9122", "danger": "#e0495a"}.get(self.kind)
        return QColor(fixed) if fixed else Theme.color("accent")

    def _wake(self) -> None:
        Theme.motion().run(self._tick)
        self.update()

    def _tick(self, dt: float) -> bool:
        live = self.isEnabled()
        self._hover.update(1.0 if self._over and live else 0.0, dt)
        self._press.update(1.0 if self.isDown() else 0.0, dt)
        if self._sweep is not None:
            self._sweep += dt / (1.5 if self.kind == "busy" else 0.95)
            if self._sweep >= 1.0:
                self._sweep = None
        elif self.kind == "busy":
            self._sweep = 0.0
        elif self.attention and live:
            self._next_sweep -= dt
            if self._next_sweep <= 0:
                self._next_sweep, self._sweep = 5.5, 0.0
        for r in self._ripples:
            r[2] += dt / 0.55
        self._ripples = [r for r in self._ripples if r[2] < 1.0]
        self._tone_u = min(1.0, self._tone_u + dt / 0.35)
        self._text_u = min(1.0, self._text_u + dt / 0.24)
        if self._text_u >= 1.0:
            self._old_text = None
        self.update()
        return (self.attention or self._over or self.kind == "busy" or bool(self._ripples) or self._sweep is not None or self._tone_u < 1.0
                or self._text_u < 1.0 or abs(self._hover.value) > 0.004 or abs(self._press.value) > 0.004
                or abs(self._press.vel) > 0.02)

    # ------------------------------------------------------------------ zdarzenia
    def enterEvent(self, event):
        self._over = True
        if self.isEnabled() and self.kind in self.SOLID:
            self._sweep = 0.0
        self._wake()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._over = False
        self._wake()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.isEnabled() and self.kind != "done":
            self._ripples.append([event.position().x(), event.position().y(), 0.0])
        super().mousePressEvent(event)
        self._wake()

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        try:
            self._wake()
        except RuntimeError:
            pass                            # przycisk zamknął swoje okno

    def changeEvent(self, event):
        if event.type() == QEvent.EnabledChange and hasattr(self, "_tone_u"):
            self._tone_from, self._tone_u = QColor(self._tone), 0.0
            self._wake()
        super().changeEvent(event)

    # ------------------------------------------------------------------ rysowanie
    def _face(self) -> tuple:
        r = QRectF(self.rect()).adjusted(self.pad, self.pad, -self.pad, -self.pad)
        return r, min(13.0, r.height() / 2)

    def _key(self) -> tuple:
        return (self.kind, self.isEnabled(), self._tone.rgba(), self._level)

    def _draw(self, p: QPainter) -> None:
        r, radius = self._face()
        hv, on = self._level / self.LEVELS, self.isEnabled()
        path = rounded(r, radius)
        if self.kind in self.SOLID:
            base = self._tone
            for i in range(5, 0, -1):
                p.setPen(QPen(with_alpha(base, 0.05 * hv * (6 - i) / 5), i * 2.6))
                p.setBrush(Qt.NoBrush)
                p.drawPath(path)
            g = QLinearGradient(0, r.top(), 0, r.bottom())
            g.setColorAt(0, base.lighter(int(108 + 14 * hv)))
            g.setColorAt(1, base.darker(int(138 - 10 * hv)))
            p.fillPath(path, QBrush(g))
            p.save()
            p.setClipPath(path)
            gloss = QLinearGradient(0, r.top(), 0, r.center().y())
            gloss.setColorAt(0, QColor(255, 255, 255, 62))
            gloss.setColorAt(1, QColor(255, 255, 255, 0))
            p.fillRect(QRectF(r.left(), r.top(), r.width(), r.height() / 2), QBrush(gloss))
            p.restore()
            p.setPen(QPen(QColor(255, 255, 255, 60 + int(60 * hv)), 1.0))
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)
        elif self.kind in ("done", "busy"):     # stan, a nie zachęta do klikania
            deep = mix(QColor(10, 16, 34), self._tone, 0.26)
            g = QLinearGradient(0, r.top(), 0, r.bottom())
            g.setColorAt(0, with_alpha(deep, 0.90))
            g.setColorAt(1, with_alpha(mix(deep, QColor(6, 10, 24), 0.5), 0.94))
            p.fillPath(path, QBrush(g))
            p.setPen(QPen(with_alpha(self._tone, 0.75), 1.3))
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)
        elif self.kind in ("ghost", "danger"):
            # ciemne, półprzezroczyste tło – czytelne także na jasnym niebie
            tint = QColor("#ff8a97") if self.kind == "danger" else QColor("white")
            p.setPen(QPen(with_alpha(tint, (120 + 110 * hv if on else 70) / 255), 1.3))
            p.setBrush(QColor(12, 18, 40, int(150 + 50 * hv) if on else 105))
            p.drawPath(path)
            if hv > 0.01:
                p.fillPath(path, with_alpha(self._tone if self.kind == "danger" else tint,
                                            hv * (0.34 if self.kind == "danger" else 0.10)))
        elif hv > 0.01:                     # link
            p.fillPath(path, QColor(255, 255, 255, int(28 * hv)))

    def _text_key(self) -> tuple:
        on = self.isEnabled()
        alpha = {"done": 250, "busy": 235, "ghost": 255 if on else 165, "danger": 255 if on else 165}.get(self.kind, 255 if on else 120)
        tint = "#bff5d5" if self.kind == "done" else "#ffffff"
        return (self.text(), tint, alpha, self.width(), self.height(), self.devicePixelRatioF())

    def _text_pm(self, key: tuple) -> QPixmap:
        pm = self._texts.get(key)
        if pm is None:
            text, tint, alpha, w, h, dpr = key
            pm = blank(w, h, dpr)
            p = QPainter(pm)
            p.setRenderHints(HINTS)
            p.setFont(self.font())
            p.setPen(with_alpha(QColor(tint), alpha / 255))
            # środek według wysokości wersalików: napisy z ikonką (inny krój) stoją równo z pozostałymi
            face, fm = self._face()[0], QFontMetricsF(self.font())
            icon = BUTTON_ICONS.get(text[:1])
            label = text[1:].strip() if icon else text
            width = fm.horizontalAdvance(label) - self.font().letterSpacing() if label else 0.0
            scale = fm.capHeight() / 8.2
            lead = 10 * scale + (10 if label else 0) if icon else 0.0
            x, y = face.center().x() - (lead + width) / 2, face.center().y()
            p.drawText(QPointF(x + lead, y + fm.capHeight() / 2), label)
            if icon:
                p.translate(x + 5 * scale, y)
                draw_glyph(p, icon, with_alpha(QColor(tint), alpha / 255), scale, 1.7 * scale)
            p.end()
            if len(self._texts) > 6:
                self._texts.clear()
            self._texts[key] = pm
        return pm

    def _halo(self, p: QPainter, r: QRectF, radius: float, power: float) -> None:
        p.setBrush(Qt.NoBrush)
        for i in range(4, 0, -1):
            p.setPen(QPen(with_alpha(self._tone.lighter(125), power * 0.13 * (5 - i) / 2), i * 3.6))
            p.drawRoundedRect(r, radius, radius)

    def _paint(self, p: QPainter, a: float) -> None:
        self._level = int(round(clamp(self._hover.value) * self.LEVELS))
        self._tone = mix(self._tone_from, self._target_tone(), smoothstep(self._tone_u))
        r, radius = self._face()
        press = self._press.value
        if abs(press) > 0.002:              # wciśnięcie lekko zapada przycisk, puszczenie odbija
            c = r.center()
            k = 1.0 - 0.028 * press
            p.translate(c.x(), c.y())
            p.scale(k, k)
            p.translate(-c.x(), -c.y())
        if self.attention and self.isEnabled():
            self._halo(p, r, radius, 0.5 + 0.5 * math.sin(Theme.motion().t * 2.6))
        p.drawPixmap(0, 0, self._buffer())
        if self._sweep is not None or self._ripples:
            p.save()
            p.setClipPath(rounded(r, radius))
            p.setPen(Qt.NoPen)
            if self._sweep is not None:
                u = ease_in_out(self._sweep)
                x = r.left() - 70 + (r.width() + 140) * u
                g = QLinearGradient(x - 34, 0, x + 34, 10)
                g.setColorAt(0, QColor(255, 255, 255, 0))
                g.setColorAt(0.5, QColor(255, 255, 255, 88 if self.kind != "busy" else 46))
                g.setColorAt(1, QColor(255, 255, 255, 0))
                p.fillRect(QRectF(x - 40, r.top(), 80, r.height()), QBrush(g))
            for x, y, age in self._ripples:
                size = 12 + (r.width() * 0.62) * ease_out(age)
                p.setBrush(QColor(255, 255, 255, int(64 * (1.0 - age) ** 1.4)))
                p.drawEllipse(QPointF(x, y), size, size)
            p.restore()
        link = 0.78 + 0.22 * clamp(self._hover.value) if self.kind == "link" else 1.0
        if self._old_text is not None:
            u = smoothstep(self._text_u)
            p.setOpacity(a * (1.0 - u) * link)
            p.drawPixmap(QPointF(0, -7 * u), self._text_pm(self._old_text))
            p.setOpacity(a * u * link)
            p.drawPixmap(QPointF(0, 7 * (1.0 - u)), self._text_pm(self._text_key()))
        else:
            p.setOpacity(a * link)
            p.drawPixmap(0, 0, self._text_pm(self._text_key()))


class HoverWidget(Painted, QWidget):
    """Baza małych przycisków: sprężysty najazd, sygnał `clicked`, kursor."""
    takes_clicks = True
    clicked = Signal()

    def __init__(self, parent=None, freq: float = 3.4, zeta: float = 0.7):
        super().__init__(parent)
        self._hover = Spring(0.0, freq, zeta)
        self._over = False
        if Theme.hover_cursor is not None:
            self.setCursor(Theme.hover_cursor)

    @property
    def hv(self) -> float:
        return self._hover.value

    def _tick(self, dt: float) -> bool:
        self._hover.update(1.0 if self._over else 0.0, dt)
        self.update()
        return self._over or abs(self._hover.value) > 0.004 or abs(self._hover.vel) > 0.02

    def enterEvent(self, event):
        self._over = True
        Theme.motion().run(self._tick)

    def leaveEvent(self, event):
        self._over = False
        Theme.motion().run(self._tick)

    def mousePressEvent(self, event):
        event.accept()      # bez tego zdarzenie trafia do paska tytułu, który zaczyna przeciągać okno

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()


class IconButton(HoverWidget):
    """Ikona na pasku tytułu: close, min, layout, weather."""

    def __init__(self, kind: str, parent=None):
        super().__init__(parent)
        self.kind, self.tall = kind, False
        self.badge = False                  # mała kropka: ręcznie wybrana pogoda
        self.setFixedSize(34, 28)

    def _paint(self, p: QPainter, a: float) -> None:
        hv = clamp(self.hv)
        if hv > 0.01:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(232, 64, 82, int(205 * hv)) if self.kind == "close" else QColor(255, 255, 255, int(42 * hv)))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 8, 8)
        p.setPen(QPen(QColor(255, 255, 255, 230), 1.6, Qt.SolidLine, Qt.RoundCap))
        p.translate(self.width() / 2, self.height() / 2)
        if self.kind == "close":            # najazd obraca krzyżyk o ćwierć obrotu
            p.rotate(90 * self.hv)
            p.drawLine(QPointF(-4.5, -4.5), QPointF(4.5, 4.5))
            p.drawLine(QPointF(-4.5, 4.5), QPointF(4.5, -4.5))
        elif self.kind == "layout":         # ikona pokazuje układ, na który przełączysz
            w, h = (8, 13) if not self.tall else (14, 9)
            k = 1.0 + 0.12 * self.hv
            p.scale(k, k)
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(-w / 2, -h / 2, w, h), 2, 2)
            p.drawLine(QPointF(-w / 2 + 1.5, -h / 2 + 3.2), QPointF(w / 2 - 1.5, -h / 2 + 3.2))
        elif self.kind == "weather":        # chmurka z kroplami; pod kursorem krople spadają
            cloud = QPainterPath()
            cloud.setFillRule(Qt.WindingFill)
            cloud.addEllipse(QPointF(-3.5, -0.5), 4.2, 3.6)
            cloud.addEllipse(QPointF(1.0, -2.8), 4.8, 4.4)
            cloud.addEllipse(QPointF(5.0, -0.2), 3.6, 3.2)
            cloud.addRect(QRectF(-3.5, -0.4, 8.5, 3.6))
            p.setBrush(QColor(255, 255, 255, 60))
            p.drawPath(cloud.simplified())
            for i, dx in enumerate((-2.5, 1.5, 5.0)):
                fall = ((Theme.motion().t * 1.5 + i * 0.37) % 1.0) * hv
                p.setPen(QPen(QColor(150, 205, 255, int(235 * (1.0 - 0.8 * fall))), 1.6, Qt.SolidLine, Qt.RoundCap))
                p.drawLine(QPointF(dx - 1.2 * fall, 5.2 + 3 * fall), QPointF(dx - 1.2 - 1.2 * fall, 8.0 + 3 * fall))
            if self.badge:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor("#ffd36b"))
                p.drawEllipse(QPointF(self.width() / 2 - 7, 7 - self.height() / 2), 2.6, 2.6)
        else:
            p.drawLine(QPointF(-5, 3 + hv), QPointF(5, 3 + hv))


class InfoDot(HoverWidget):
    """Małe „i” w kółku: otwiera objaśnienie."""

    def __init__(self, tip: str = "", parent=None):
        super().__init__(parent)
        self.setFixedSize(22, 22)
        self.setToolTip(tip)

    def _paint(self, p: QPainter, a: float) -> None:
        hv = self.hv
        p.translate(11, 11)
        p.scale(1.0 + 0.1 * hv, 1.0 + 0.1 * hv)
        accent = Theme.color("accent2")
        p.setPen(QPen(mix(QColor(255, 255, 255, 140), with_alpha(accent, 1.0), hv), 1.3))
        p.setBrush(with_alpha(accent, 0.30 * clamp(hv)))
        p.drawEllipse(QPointF(0, 0), 7.6, 7.6)
        draw_glyph(p, "info", QColor(255, 255, 255, int(190 + 65 * clamp(hv))), 0.78, 1.8)


class TitleBar(Painted, QWidget):
    takes_clicks = True

    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        self.title = title
        self.setFixedHeight(40)
        self.btn_min, self.btn_close = IconButton("min", self), IconButton("close", self)
        self.btn_layout = IconButton("layout", self)
        self.btn_layout.setToolTip("Przełącz układ: poziomy / pionowy")
        self.btn_weather = IconButton("weather", self)
        self.btn_weather.setToolTip("Pogoda w Silvernii: Auto")
        self.btn_min.clicked.connect(lambda: self.window().showMinimized())

    def resizeEvent(self, event):
        self.btn_close.move(self.width() - 44, 6)
        self.btn_min.move(self.width() - 82, 6)
        self.btn_layout.move(self.width() - 120, 6)
        self.btn_weather.move(self.width() - 158, 6)

    def mousePressEvent(self, event):
        handle = self.window().windowHandle()
        if event.button() == Qt.LeftButton and handle is not None:
            handle.startSystemMove()

    def _key(self) -> tuple:
        return (self.title,)

    def _draw(self, p: QPainter) -> None:
        x = 16
        if Theme.icon is not None:
            p.drawPixmap(QRectF(x, 9, 22, 22), Theme.icon, QRectF(Theme.icon.rect()))
            x += 30
        if self.title:
            p.setFont(body_font(9.5, bold=True, spacing=1.0))
            p.setPen(QColor(8, 14, 40, 110))
            p.drawText(QPointF(x, 25.5), self.title)
            p.setPen(QColor(255, 255, 255, 235))
            p.drawText(QPointF(x, 24.5), self.title)


# --------------------------------------------------------------------------------- przełącznik
class Segmented(Painted, QWidget):
    """Przełącznik z pigułką na dwóch sprężynach: krawędź w stronę ruchu jest szybsza, więc pigułka się rozciąga."""
    takes_clicks = True
    changed = Signal(str)
    picked = Signal(str)                    # każde kliknięcie, także w pozycję już wybraną

    def __init__(self, items: list, value: str, parent=None):
        super().__init__(parent)
        self.items = items
        self.index = [v for v, _ in items].index(value)
        self._hover = -1
        self._lit = [1.0 if i == self.index else 0.0 for i in range(len(items))]
        self.setMouseTracking(True)
        self.setFixedHeight(36)
        self.setFont(body_font(10.5, bold=True))
        fm = QFontMetrics(self.font())
        self.seg = max(fm.horizontalAdvance(t) for _, t in items) + 40
        self.setFixedWidth(self.seg * len(items) + 8)
        self._left = Spring(float(self.index * self.seg), 3.2, 0.78)
        self._right = Spring(float((self.index + 1) * self.seg), 3.2, 0.78)
        self._glyphs: Optional[list] = None
        if Theme.hover_cursor is not None:
            self.setCursor(Theme.hover_cursor)

    @property
    def value(self) -> str:
        return self.items[self.index][0]

    def set_value(self, value: str, emit: bool = True) -> None:
        idx = [v for v, _ in self.items].index(value)
        if idx == self.index:
            return
        ahead, behind = (self._right, self._left) if idx > self.index else (self._left, self._right)
        ahead.freq, behind.freq = 4.4, 2.7
        self.index = idx
        Theme.motion().run(self._tick)
        if emit:
            self.changed.emit(value)

    def item_center(self, index: Optional[int] = None) -> float:
        return 4 + (self.index if index is None else index) * self.seg + self.seg / 2

    def _tick(self, dt: float) -> bool:
        a, b = float(self.index * self.seg), float((self.index + 1) * self.seg)
        self._left.update(a, dt)
        self._right.update(b, dt)
        busy = abs(self._left.value - a) + abs(self._right.value - b) > 0.05 or abs(self._left.vel) + abs(self._right.vel) > 1
        for i in range(len(self.items)):
            goal = 1.0 if i == self.index else (0.62 if i == self._hover and self.isEnabled() else 0.0)
            self._lit[i] = damp(self._lit[i], goal, 16.0, dt)
            busy = busy or abs(self._lit[i] - goal) > 0.01
        if not busy:
            self._left.snap(a)
            self._right.snap(b)
        self.update()
        return busy

    def _at(self, pos) -> int:
        return max(0, min(len(self.items) - 1, int((pos.x() - 4) // self.seg)))

    def mouseMoveEvent(self, event):
        hover = self._at(event.position())
        if hover != self._hover:
            self._hover = hover
            Theme.motion().run(self._tick)

    def leaveEvent(self, event):
        self._hover = -1
        Theme.motion().run(self._tick)

    def mousePressEvent(self, event):
        if self.isEnabled() and event.button() == Qt.LeftButton:
            value = self.items[self._at(event.position())][0]
            self.set_value(value)
            self.picked.emit(value)

    def _key(self) -> tuple:
        return (self.isEnabled(),)

    def _draw(self, p: QPainter) -> None:
        on = self.isEnabled()
        p.setPen(QPen(QColor(255, 255, 255, 50 if on else 25), 1.0))
        p.setBrush(QColor(0, 0, 0, 80 if on else 50))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 11, 11)

    def _live(self, p: QPainter, a: float) -> None:
        on = self.isEnabled()
        left, right = self._left.value, max(self._right.value, self._left.value + 24)
        pill = QRectF(4 + left, 4, right - left, self.height() - 8)
        base = Theme.color("accent") if on else QColor(96, 104, 128)
        g = QLinearGradient(0, pill.top(), 0, pill.bottom())
        g.setColorAt(0, base.lighter(118))
        g.setColorAt(1, base.darker(125))
        p.setPen(QPen(QColor(255, 255, 255, 70), 1.0))
        p.setBrush(QBrush(g))
        p.drawRoundedRect(pill, 8, 8)
        dpr = self.devicePixelRatioF()
        if self._glyphs is None or self._glyphs[0] != dpr:
            self._glyphs = [dpr]
            for _, text in self.items:
                pm = blank(self.seg, self.height() - 8, dpr)
                tp = QPainter(pm)
                tp.setRenderHints(HINTS)
                tp.setFont(self.font())
                tp.setPen(QColor("white"))
                tp.drawText(QRectF(0, 0, self.seg, self.height() - 8), Qt.AlignCenter, text)
                tp.end()
                self._glyphs.append(pm)
        for i in range(len(self.items)):
            p.setOpacity(a * ((0.64 + 0.36 * self._lit[i]) if on else 0.43))
            p.drawPixmap(QPointF(4 + i * self.seg, 4), self._glyphs[i + 1])
        p.setOpacity(a)


class PathPill(Painted, QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.path: Optional[str] = None
        self.setFixedHeight(36)
        self.setFont(body_font(9.5))

    def set_path(self, path: Optional[str]) -> None:
        self.path = path
        self.setToolTip(path or "")
        self.update()

    def _key(self) -> tuple:
        return (self.path, Theme.color("accent2").rgba())

    def _draw(self, p: QPainter) -> None:
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(QPen(QColor(255, 255, 255, 40), 1.0))
        p.setBrush(QColor(0, 0, 0, 90))
        p.drawRoundedRect(r, 11, 11)
        p.setPen(Qt.NoPen)                  # ikona folderu
        p.setBrush(with_alpha(Theme.color("accent2"), 0.95))
        fx, fy = r.left() + 14, r.center().y() - 6
        p.drawRoundedRect(QRectF(fx, fy + 2, 16, 11), 2.5, 2.5)
        p.drawRoundedRect(QRectF(fx, fy, 7, 4.5), 2, 2)
        text_rect = QRectF(r.left() + 40, r.top(), r.width() - 52, r.height())
        text = self.path or "Nie odnaleziono gry – wskaż folder ręcznie"
        p.setPen(QColor(255, 255, 255, 235) if self.path else QColor(255, 140, 140, 235))
        p.setFont(self.font())
        p.drawText(text_rect, Qt.AlignVCenter | Qt.AlignLeft,
                   QFontMetrics(self.font()).elidedText(text, Qt.ElideMiddle, int(text_rect.width())))


# --------------------------------------------------------------------------------------- status
class StatusBadge(Painted, QWidget):
    """Stan spolszczenia: znak w kółku (albo kręcący się łuk w trakcie sprawdzania), nagłówek i objaśnienie.
    Nowy stan wjeżdża pod starym, a znak „wyskakuje” na sprężynie."""
    MARK, RADIUS, TEXT_X = QPointF(16, 31), 14.5, 44      # znak na środku obu linijek tekstu, równo z etykietami karty

    def __init__(self, parent=None):
        super().__init__(parent)
        self.text, self.sub, self.color = "Sprawdzanie…", "", QColor("#9aa4c0")
        self.glyph = ""                     # pusty = łuk „sprawdzam”
        self.pulse = False
        self.t = 0.0
        self._old: Optional[QPixmap] = None
        self._u = 1.0
        self._pop = Spring(1.0, 3.4, 0.42)
        self._reserve = 0                   # miejsce zajęte po prawej przez przycisk „Co nowego?”
        self.setFixedHeight(54)

    def reserve(self, pixels: int) -> None:
        if pixels != self._reserve:
            self._reserve = pixels
            self.update()

    def set_status(self, text: str, color: str, sub: str = "", pulse: bool = False, glyph: str = "warn") -> None:
        if (text, sub, QColor(color), glyph) == (self.text, self.sub, self.color, self.glyph):
            self.pulse = pulse
            return
        if self.isVisible():
            self._old, self._u = self._buffer(), 0.0
        if glyph != self.glyph or QColor(color) != self.color:
            self._pop.snap(0.35)
        self.text, self.sub, self.color, self.pulse, self.glyph = text, sub, QColor(color), pulse, glyph
        self.setToolTip("")
        self.update()

    def checking(self) -> None:
        self.set_status("Sprawdzanie…", "#9aa4c0", "", False, "")

    def advance(self, dt: float) -> None:
        self.t += dt
        self._u = min(1.0, self._u + dt / 0.3)
        if self._u >= 1.0:
            self._old = None
        self._pop.update(1.0, dt)

    def _key(self) -> tuple:
        return (self.text, self.sub, self.color.rgba(), self._reserve)

    def _draw(self, p: QPainter) -> None:
        room = self.width() - self.TEXT_X - 4 - self._reserve
        font = body_font(13, bold=True, spacing=0.6)
        while font.pointSizeF() > 9.5 and QFontMetrics(font).horizontalAdvance(self.text) > room:
            font.setPointSizeF(font.pointSizeF() - 0.5)
        p.setFont(font)
        p.setPen(self.color.lighter(112))
        p.drawText(QPointF(self.TEXT_X, 26 if self.sub else self.MARK.y() + QFontMetrics(font).capHeight() / 2), self.text)
        small = body_font(9.5)
        while small.pointSizeF() > 8.5 and QFontMetrics(small).horizontalAdvance(self.sub) > room:
            small.setPointSizeF(small.pointSizeF() - 0.25)
        p.setFont(small)
        p.setPen(QColor(255, 255, 255, 175))
        fm = QFontMetrics(small)
        line = fm.elidedText(self.sub, Qt.ElideRight, room)
        if line != self.sub and self.toolTip() != self.sub:
            self.setToolTip(self.sub)
        p.drawText(QPointF(self.TEXT_X, 46), line)

    def _paint(self, p: QPainter, a: float) -> None:
        u = smoothstep(self._u)
        if self._old is not None:
            p.setOpacity(a * (1.0 - u))
            p.drawPixmap(QPointF(0, -8 * u), self._old)
            p.setOpacity(a * u)
            p.drawPixmap(QPointF(0, 8 * (1.0 - u)), self._buffer())
            p.setOpacity(a)
        else:
            p.drawPixmap(0, 0, self._buffer())
        p.translate(self.MARK)
        s = max(0.05, self._pop.value)
        p.scale(s, s)
        if not self.glyph:
            r = self.RADIUS - 2.5
            p.setPen(QPen(with_alpha(self.color, 0.25), 2.4))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(0, 0), r, r)
            p.setPen(QPen(self.color.lighter(120), 2.4, Qt.SolidLine, Qt.RoundCap))
            p.drawArc(QRectF(-r, -r, 2 * r, 2 * r), int(-self.t * 420 * 16) % 5760, 100 * 16)
            return
        # gdy trzeba coś zrobić, pierścień spokojnie jaśnieje i przygasa
        draw_mark(p, self.glyph, self.color, self.RADIUS, 0.78 + 0.22 * math.cos(self.t * 2.6) if self.pulse else 1.0)


class ProgressTrack(Painted, QWidget):
    """Pasek postępu: gładkie wypełnienie z biegnącymi smugami, jasne czoło i błysk na koniec.
    Po górnej krawędzi idzie detektyw (pozycję bierze z `displayed`)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.value, self.shown, self.t = 0.0, 0.0, 0.0
        self.busy = False
        self._glow = 0.0                    # jasność czoła
        self._flash = 0.0                   # błysk po dojściu do końca
        self._stripes: Optional[QPixmap] = None
        self._digits: dict = {}
        self.setFixedHeight(26)

    def set_value(self, value: float) -> None:
        value = max(0.0, min(1.0, value))
        if value >= 1.0 > self.value:
            self._flash = 1.0
        self.value = value

    def displayed(self) -> float:
        return self.shown

    def advance(self, dt: float) -> None:
        self.t += dt
        if self.value < self.shown - 0.2:
            self.shown = self.value         # nowa operacja – bez cofania animacją
        moving = self.value - self.shown
        self.shown += moving * min(1.0, dt * 7)
        if abs(self.value - self.shown) < 0.003:
            self.shown = self.value
        self._glow = damp(self._glow, 1.0 if self.busy and self.shown < 0.999 else 0.0, 5.0, dt)
        if self.shown > 0.985:
            self._flash = max(0.0, self._flash - dt / 1.1)

    def _draw(self, p: QPainter) -> None:
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(QPen(QColor(255, 255, 255, 50), 1.0))
        p.setBrush(QColor(4, 8, 22, 150))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)

    def _stripe_tile(self, h: int, dpr: float) -> QPixmap:
        if self._stripes is None or self._stripes.devicePixelRatio() != dpr:
            pm = blank(46, h, dpr)
            p = QPainter(pm)
            p.setRenderHints(HINTS)
            for x in (-46, 0, 46):
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(255, 255, 255, 34))
                p.drawPolygon(QPolygonF([QPointF(x, h), QPointF(x + 14, h), QPointF(x + 28, 0), QPointF(x + 14, 0)]))
            p.end()
            self._stripes = pm
        return self._stripes

    def _live(self, p: QPainter, a: float) -> None:
        inner = QRectF(self.rect()).adjusted(4, 4, -4, -4)
        width = inner.width() * self.shown
        if width > 1:
            fill = QRectF(inner.left(), inner.top(), max(width, inner.height()), inner.height())
            path = rounded(fill, fill.height() / 2)
            g = QLinearGradient(fill.left(), 0, fill.right(), 0)
            g.setColorAt(0, Theme.color("accent").darker(120))
            g.setColorAt(1, Theme.color("accent2"))
            p.fillPath(path, QBrush(g))
            p.save()
            p.setClipPath(path)
            shift = (self.t * (64 if self.busy else 20)) % 46
            p.drawTiledPixmap(fill, self._stripe_tile(int(inner.height()), self.devicePixelRatioF()),
                              QPointF(46 - shift, 0))
            gloss = QLinearGradient(0, fill.top(), 0, fill.center().y())
            gloss.setColorAt(0, QColor(255, 255, 255, 60))
            gloss.setColorAt(1, QColor(255, 255, 255, 0))
            p.fillRect(QRectF(fill.left(), fill.top(), fill.width(), fill.height() / 2), QBrush(gloss))
            if self._glow > 0.02:           # rozżarzone czoło paska
                power = self._glow * (0.75 + 0.25 * math.sin(self.t * 7))
                edge = QLinearGradient(fill.right() - 54, 0, fill.right(), 0)
                edge.setColorAt(0, QColor(255, 255, 255, 0))
                edge.setColorAt(1, QColor(255, 255, 255, int(190 * power)))
                p.fillRect(QRectF(fill.right() - 54, fill.top(), 54, fill.height()), QBrush(edge))
            if self._flash > 0.0 and self.shown > 0.985:
                x = fill.left() - 90 + (fill.width() + 180) * ease_in_out(1.0 - self._flash)
                band = QLinearGradient(x - 80, 0, x + 80, 0)
                band.setColorAt(0, QColor(255, 255, 255, 0))
                band.setColorAt(0.5, QColor(255, 255, 255, 220))
                band.setColorAt(1, QColor(255, 255, 255, 0))
                p.fillRect(fill, QColor(255, 255, 255, int(70 * self._flash)))
                p.fillRect(QRectF(x - 80, fill.top(), 160, fill.height()), QBrush(band))
            p.restore()
        # liczba: biała na ciemnym torze, granatowa, gdy wypełnienie wejdzie pod nią
        show = clamp(self.shown * 40) if not self.busy else 1.0
        covered = clamp((inner.left() + width - (self.width() - 52)) / 30)
        for dark, strength in ((False, 1.0 - covered), (True, covered)):
            if strength * show > 0.01:
                p.setOpacity(a * strength * show)
                p.drawPixmap(QPointF(self.width() - 62, 0), self._digits_pm(int(self.shown * 100 + 1e-6), dark))
        p.setOpacity(a)

    def _digits_pm(self, percent: int, dark: bool) -> QPixmap:
        key = (percent, dark, self.devicePixelRatioF())
        pm = self._digits.get(key)
        if pm is None:
            pm = blank(48, self.height(), key[2])
            p = QPainter(pm)
            p.setRenderHints(HINTS)
            p.setFont(body_font(8.5, bold=True))
            p.setPen(QColor(16, 22, 50, 235) if dark else QColor(255, 255, 255, 240))
            p.drawText(QRectF(0, 0, 48, self.height()), Qt.AlignVCenter | Qt.AlignRight, f"{percent}%")
            p.end()
            self._digits[key] = pm
        return pm


# ----------------------------------------------------------------------- objaśnienie wersji
@dataclass(frozen=True)
class VariantInfo:
    """Opis wersji spolszczenia do okienka: co jest po polsku, a co zostaje po angielsku."""
    label: str
    tagline: str
    polish: tuple
    english: tuple
    note: str = ""


class InfoPopover(QWidget):
    """Okienko z opisem wersji, wyrastające spod przełącznika. Zamyka je ✕, Esc albo kliknięcie obok."""
    takes_clicks = True
    closed = Signal()
    ROW = 21
    NOTCH = 9

    def __init__(self, stage: QWidget):
        super().__init__(stage)
        self.info: Optional[VariantInfo] = None
        self._all: list = []
        self._open = Spring(0.0, 3.0, 0.68)
        self._shown = False
        self._swap = 1.0
        self._pm: Optional[QPixmap] = None
        self._old: Optional[QPixmap] = None
        self._anchor = 100.0
        self._notch = Spring(100.0, 3.4, 0.8)
        self._x_rect = QRectF()
        self._x_hover = 0.0
        self._x_over = False
        self.partners: tuple = ()           # widżety, których kliknięcie samo steruje okienkiem
        self.setMouseTracking(True)
        if Theme.normal_cursor is not None:
            self.setCursor(Theme.normal_cursor)
        self.hide()

    @property
    def active(self) -> bool:
        return self._shown

    def height_for(self, infos, width: int) -> int:
        rows = max(max(len(i.polish), len(i.english)) for i in infos)
        fm = QFontMetrics(body_font(9.2))
        note = max(fm.boundingRect(QRect(0, 0, width - 48, 1000), int(Qt.TextWordWrap), i.note).height() if i.note else 0
                   for i in infos)
        return self.NOTCH + 82 + rows * self.ROW + (note + 24 if note else 6)

    def open(self, info: VariantInfo, anchor_x: float, x: int, y: int, width: int, infos=()) -> None:
        """Pokaż opis; `anchor_x` – środek wybranej pozycji przełącznika (w układzie sceny)."""
        self._all = list(infos) or [info]
        self.setGeometry(x, y, width, self.height_for(self._all, width))
        self._anchor = clamp(anchor_x - x, 30.0, width - 30.0)
        if self._shown and self.info is not info and self._pm is not None:
            self._old, self._swap = self._pm, 0.0
        elif not self._shown:
            self._open.snap(0.0)
            self._notch.snap(self._anchor)
            self._old, self._swap = None, 1.0
        if not self._shown:                 # kliknięcia obok i Esc śledzimy tylko, gdy okienko jest otwarte
            QApplication.instance().installEventFilter(self)
        self.info, self._pm, self._shown = info, None, True
        self.show()
        self.raise_()
        Theme.motion().run(self._tick)

    def dismiss(self) -> None:
        if self._shown:
            self._shown = False
            QApplication.instance().removeEventFilter(self)
            Theme.motion().run(self._tick)
            self.closed.emit()

    def _tick(self, dt: float) -> bool:
        if self._shown:
            self._open.freq, self._open.zeta = 3.0, 0.68
        else:
            self._open.freq, self._open.zeta = 4.2, 1.0
        self._open.update(1.0 if self._shown else 0.0, dt)
        self._notch.update(self._anchor, dt)
        self._swap = min(1.0, self._swap + dt / 0.26)
        if self._swap >= 1.0:
            self._old = None
        self._x_hover = damp(self._x_hover, 1.0 if self._x_over else 0.0, 18.0, dt)
        self.update()
        if not self._shown and self._open.value < 0.02:
            self.hide()
            return False
        return (self._swap < 1.0 or abs(self._open.value - (1.0 if self._shown else 0.0)) > 0.002
                or abs(self._open.vel) > 0.02 or abs(self._notch.value - self._anchor) > 0.1
                or abs(self._x_hover - (1.0 if self._x_over else 0.0)) > 0.01)

    def eventFilter(self, obj, event):
        if not self._shown:
            return False
        if event.type() == QEvent.MouseButtonPress and isinstance(obj, QWidget) and obj not in self.partners:
            spot = self.mapFromGlobal(event.globalPosition().toPoint())
            if obj.window() is self.window() and not self.rect().contains(spot):
                self.dismiss()
        elif event.type() == QEvent.KeyPress and event.key() == Qt.Key_Escape:
            self.dismiss()
            return True
        return False

    def mouseMoveEvent(self, event):
        over = self._x_rect.adjusted(-4, -4, 4, 4).contains(event.position())
        if over != self._x_over:
            self._x_over = over
            cursor = Theme.hover_cursor if over else Theme.normal_cursor
            if cursor is not None:
                self.setCursor(cursor)
            Theme.motion().run(self._tick)

    def leaveEvent(self, event):
        self._x_over = False
        Theme.motion().run(self._tick)

    def mousePressEvent(self, event):
        event.accept()

    def mouseReleaseEvent(self, event):
        if self._x_rect.adjusted(-4, -4, 4, 4).contains(event.position()):
            self.dismiss()

    # ------------------------------------------------------------------ rysowanie
    def _render(self) -> QPixmap:
        info, w, h = self.info, self.width(), self.height()
        pm = blank(w, h, self.devicePixelRatioF())
        p = QPainter(pm)
        p.setRenderHints(HINTS)
        top = float(self.NOTCH)
        p.setFont(body_font(14, bold=True))
        p.setPen(QColor("white"))
        p.drawText(QPointF(24, top + 33), info.label)
        tag_x = 24 + QFontMetrics(p.font()).horizontalAdvance(info.label) + 12
        p.setFont(body_font(9.8))
        p.setPen(QColor(255, 255, 255, 185))
        p.drawText(QPointF(tag_x, top + 32), QFontMetrics(p.font()).elidedText(info.tagline, Qt.ElideRight,
                                                                              int(w - tag_x - 48)))
        col = (w - 48) / 2
        green, blue = QColor("#5fe3a0"), QColor("#9fb4e6")
        y0 = top + 66
        for k, (head, items, tint, glyph) in enumerate((("PO POLSKU", info.polish, green, "check"),
                                                        ("ZOSTAJE PO ANGIELSKU", info.english, blue, "dash"))):
            x = 24 + k * (col + 6)
            if k == 0:                      # mała flaga
                p.fillRect(QRectF(x, y0 - 9, 15, 5), QColor("#f7f7fb"))
                p.fillRect(QRectF(x, y0 - 4, 15, 5), QColor("#e11d3f"))
            else:
                p.setPen(QPen(with_alpha(blue, 0.8), 1.0))
                p.setBrush(with_alpha(blue, 0.16))
                p.drawRoundedRect(QRectF(x, y0 - 10, 20, 12), 3, 3)
                p.setFont(body_font(6.6, bold=True))
                p.setPen(QColor(225, 233, 255))
                p.drawText(QRectF(x, y0 - 10, 20, 12), Qt.AlignCenter, "EN")
            p.setFont(body_font(8.2, bold=True, spacing=0.8))
            p.setPen(with_alpha(tint, 0.95))
            p.drawText(QPointF(x + (22 if k == 0 else 27), y0), head)
            p.setFont(body_font(9.6))
            for i, text in enumerate(items):
                y = y0 + 20 + i * self.ROW
                p.save()
                p.translate(x + 7, y - 4)
                if glyph == "check":
                    draw_glyph(p, "check", tint, 0.9, 1.9)
                else:
                    p.setPen(Qt.NoPen)
                    p.setBrush(with_alpha(tint, 0.85))
                    p.drawEllipse(QPointF(0, 0), 2.3, 2.3)
                p.restore()
                p.setPen(QColor(255, 255, 255, 228))
                p.drawText(QPointF(x + 22, y), QFontMetrics(p.font()).elidedText(text, Qt.ElideRight, int(col - 22)))
        if info.note:
            rows = max(max(len(i.polish), len(i.english)) for i in self._all)
            line = y0 + 14 + rows * self.ROW
            p.setPen(QPen(QColor(255, 255, 255, 32), 1))
            p.drawLine(QPointF(24, line), QPointF(w - 24, line))
            p.setFont(body_font(9.2))
            p.setPen(QColor(255, 255, 255, 170))
            p.drawText(QRectF(24, line + 8, w - 48, h - line), int(Qt.TextWordWrap), info.note)
        p.end()
        return pm

    def paintEvent(self, event):
        k = self._open.value
        if k <= 0.01 or self.info is None:
            return
        w, h, top = self.width(), self.height(), self.NOTCH
        p = QPainter(self)
        p.setRenderHints(HINTS)
        alpha = clamp(k * 1.25)
        p.setOpacity(alpha)
        s = 0.9 + 0.1 * k
        p.translate(self._notch.value, 0)
        p.scale(s, s)
        p.translate(-self._notch.value, 0)
        body = rounded(QRectF(1, top, w - 2, h - top - 1), 16)
        nx = clamp(self._notch.value, 26.0, w - 26.0)
        tip = QPainterPath(QPointF(nx - 10, top + 1))
        tip.lineTo(nx, 1)
        tip.lineTo(nx + 10, top + 1)
        tip.closeSubpath()
        shape = body.united(tip)
        g = QLinearGradient(0, top, 0, h)
        g.setColorAt(0, QColor(26, 35, 70, 253))
        g.setColorAt(1, QColor(11, 16, 36, 254))
        p.setPen(QPen(with_alpha(Theme.color("accent2"), 0.75), 1.4))
        p.setBrush(QBrush(g))
        p.drawPath(shape)
        if self._pm is None:
            self._pm = self._render()
        if self._old is not None:
            u = smoothstep(self._swap)
            p.setOpacity(alpha * (1.0 - u))
            p.drawPixmap(QPointF(-14 * u, 0), self._old)
            p.setOpacity(alpha * u)
            p.drawPixmap(QPointF(14 * (1.0 - u), 0), self._pm)
            p.setOpacity(alpha)
        else:
            p.drawPixmap(0, 0, self._pm)
        self._x_rect = QRectF(w - 42, top + 14, 26, 26)
        hv = self._x_hover
        if hv > 0.01:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, int(40 * hv)))
            p.drawRoundedRect(self._x_rect, 8, 8)
        p.translate(self._x_rect.center())
        p.rotate(90 * hv)
        draw_glyph(p, "cross", QColor(255, 255, 255, 215), 1.2, 1.7)
        p.end()


class UpdateBanner(QWidget):
    """Pigułka na belce okna: „Nowy instalator 1.2.0 – Pobierz”. Leży na belce, więc nie zasłania treści ani detektywa.
    `blocking` – bez nowej wersji nie da się już instalować, więc nie można jej odłożyć."""
    takes_clicks = True
    download = Signal()
    dismissed = Signal()
    HEIGHT, HIDDEN, REST = 38, -44.0, 1.0

    def __init__(self, stage: QWidget):
        super().__init__(stage)
        self.head, self.line, self.blocking = "", "", False
        self._y = Spring(self.HIDDEN, 2.2, 0.62)
        self._to = self.HIDDEN
        self._max = 380
        self.setFixedHeight(self.HEIGHT)
        self.btn_get = GlowButton("Pobierz", "primary", self, height=30, size=9)
        self.btn_get.setFixedWidth(90)
        self.btn_get.clicked.connect(self.download.emit)
        self.btn_close = IconButton("close", self)
        self.btn_close.setToolTip("Przypomnij przy następnym uruchomieniu")
        self.btn_close.clicked.connect(self.dismiss)
        self.hide()

    @property
    def active(self) -> bool:
        return self._to == self.REST

    def announce(self, head: str, line: str, blocking: bool) -> None:
        self.head, self.line, self.blocking = head, line, blocking
        self.setToolTip(line)
        self.btn_close.setVisible(not blocking)
        self.btn_get.set_kind("warn" if blocking else "primary")
        self.btn_get.set_attention(True)
        self.fit(self._max)
        self._to = self.REST
        self.move(self.x(), int(self._y.value))
        self.show()
        self.raise_()
        Theme.motion().run(self._tick)

    def dismiss(self) -> None:
        self._to = self.HIDDEN
        self.btn_get.set_attention(False)
        Theme.motion().run(self._tick)
        self.dismissed.emit()

    def fit(self, max_width: int) -> None:
        """Szerokość według napisu, ale najwyżej tyle, ile wolnej belki; gdy jest miejsce, mieści się też opis."""
        self._max = max_width
        ends = 40 + 6 + self.btn_get.width() + (4 if self.blocking else 32)
        text = QFontMetrics(body_font(9.6, bold=True)).horizontalAdvance(self.head) + 2
        if self.line:
            text += 14 + QFontMetrics(body_font(9)).horizontalAdvance(self.line)
        head = QFontMetrics(body_font(9.6, bold=True)).horizontalAdvance(self.head) + 2
        self.setFixedWidth(ends + (text if ends + text <= max_width else min(head, max_width - ends)))
        right = self.width() - (4 if self.blocking else 32)
        self.btn_get.move(right - self.btn_get.width(), 0)
        self.btn_close.move(self.width() - 36, 5)

    def _tick(self, dt: float) -> bool:
        self._y.update(self._to, dt)
        self.move(self.x(), int(round(self._y.value)))
        if self._to == self.HIDDEN and self._y.value < self.HIDDEN + 6:
            self.hide()
            return False
        self.update()
        return True                         # dopóki widać pigułkę, strzałka w niej delikatnie skacze

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHints(HINTS)
        r = QRectF(1, 3, self.width() - 2, self.height() - 6)
        tint = QColor("#ffb84d") if self.blocking else Theme.color("accent2")
        p.setPen(QPen(with_alpha(tint, 0.85), 1.3))
        p.setBrush(QColor(14, 20, 46, 236))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        p.save()
        p.translate(20, r.center().y())
        p.setPen(Qt.NoPen)
        p.setBrush(with_alpha(tint, 0.24))
        p.drawEllipse(QPointF(0, 0), 10.5, 10.5)
        p.translate(0, 1.5 * math.sin(Theme.motion().t * 3.4))
        draw_glyph(p, "down", tint.lighter(118), 0.95, 2.0)
        p.restore()
        room = self.btn_get.x() - 40 + 4
        font = body_font(9.6, bold=True)
        fm = QFontMetrics(font)
        base = r.center().y() + fm.capHeight() / 2
        p.setFont(font)
        p.setPen(QColor("white"))
        p.drawText(QPointF(38, base), fm.elidedText(self.head, Qt.ElideRight, room))
        x = 38 + fm.horizontalAdvance(self.head) + 14
        if self.line and self.btn_get.x() - x > 90:
            p.setFont(body_font(9))
            p.setPen(QColor(255, 255, 255, 185))
            p.drawText(QPointF(x, base), QFontMetrics(p.font()).elidedText(self.line, Qt.ElideRight,
                                                                          int(self.btn_get.x() - x + 4)))
        p.end()


class Pop(QWidget):
    """Wejście i zejście złożonego panelu (dziennik): animuje jego zdjęcie, a prawdziwy widżet pokazuje na końcu."""

    def __init__(self, stage: QWidget):
        super().__init__(stage)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._pm: Optional[QPixmap] = None
        self._k = 0.0
        self._opening = True
        self._target: Optional[QWidget] = None
        self._origin = QPointF()
        self.hide()

    def play(self, target: QWidget, opening: bool, origin: QPointF) -> None:
        """`origin` – punkt, z którego panel wyrasta (układ panelu)."""
        self._pm = target.grab()
        self.setGeometry(target.geometry())
        self._target, self._opening, self._origin = target, opening, origin
        self._k = 0.0
        target.hide()
        self.show()
        self.raise_()
        Theme.motion().run(self._tick)

    def _tick(self, dt: float) -> bool:
        self._k = min(1.0, self._k + dt / (0.30 if self._opening else 0.18))
        self.update()
        if self._k >= 1.0:
            if self._opening and self._target is not None:
                self._target.show()
                self._target.raise_()
            self.hide()
            self._pm = None
            return False
        return True

    @property
    def running(self) -> bool:
        return self.isVisible()

    def paintEvent(self, event):
        if self._pm is None:
            return
        u = ease_out_back(self._k, 1.2) if self._opening else 1.0 - ease_in_out(self._k)
        p = QPainter(self)
        p.setRenderHints(HINTS)
        p.setOpacity(clamp(self._k * 2.2) if self._opening else clamp(u))
        s = 0.86 + 0.14 * u
        p.translate(self._origin)
        p.scale(s, s)
        p.translate(-self._origin)
        p.drawPixmap(0, 0, self._pm)
        p.end()


# ------------------------------------------------------------------------------ okna dialogowe
class MessageDialog(QDialog):
    """Okno komunikatu w stylu aplikacji (bez systemowej ramki): wyskakuje z lekkim odbiciem, znak się rysuje."""
    TONES = {"error": ("#ff6b78", "cross"), "success": ("#5fe3a0", "check"), "warn": ("#ffc94d", "warn"),
             "info": ("", "info")}

    def __init__(self, parent, title: str, text: str, kind: str = "info",
                 extra: Optional[tuple] = None, ok_text: str = "OK", cancel_text: Optional[str] = None):
        super().__init__(parent)
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setModal(True)
        if Theme.normal_cursor is not None:
            self.setCursor(Theme.normal_cursor)
        self.kind = kind
        self._t = 0.0
        self._home: Optional[QPoint] = None
        self._closing = False
        self.cancel_clicked = False         # wybrano drugi przycisk (Esc i zamknięcie okna się nie liczą)
        self.setFixedWidth(478)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(30, 26, 30, 24)
        outer.setSpacing(10)
        head = QLabel(title)
        head.setFont(body_font(15, bold=True))
        head.setStyleSheet("color:white; background:transparent;")
        body = QLabel(text)
        body.setFont(body_font(10.5))
        body.setStyleSheet("color:rgba(255,255,255,215); background:transparent;")
        head_row = QHBoxLayout()
        head_row.addSpacing(54)             # miejsce na znak rysowany w paintEvent
        head_row.addWidget(head, 1)
        inner = self.width() - 60
        for label, width in ((head, inner - 54), (body, inner)):
            label.setWordWrap(True)         # wysokość liczona dla stałej szerokości, inaczej tekst się obcina
            label.setMinimumHeight(label.heightForWidth(width))
        head.setMinimumHeight(max(44, head.minimumHeight()))
        outer.addLayout(head_row)
        outer.addWidget(body)
        outer.addSpacing(6)
        row = QHBoxLayout()
        row.setSpacing(6)
        if extra:
            extra_btn = GlowButton(extra[0], "ghost", height=42)
            extra_btn.clicked.connect(extra[1])
            row.addWidget(extra_btn)
        if cancel_text:
            cancel = GlowButton(cancel_text, "ghost", height=42)
            cancel.clicked.connect(self._cancel)
            row.addWidget(cancel)
        ok = GlowButton(ok_text, "primary", height=42)
        ok.clicked.connect(self.accept)
        row.addWidget(ok)
        outer.addLayout(row)
        # wysokość dokładnie na treść – adjustSize() zgaduje ją dla innej szerokości i rozpycha tytuł względem znaku
        self.setFixedHeight(max(outer.heightForWidth(self.width()), outer.minimumSize().height()))
        self._head = head
        self._anim = QVariantAnimation(self, duration=420, startValue=0.0, endValue=1.0)
        self._anim.valueChanged.connect(self._pop)
        self._out = QVariantAnimation(self, duration=130, startValue=1.0, endValue=0.0)
        self._out.valueChanged.connect(lambda v: self.setWindowOpacity(float(v)))

    def showEvent(self, event):
        parent = self.parentWidget()
        if parent is not None:
            geo = parent.window().frameGeometry()
            self._home = QPoint(geo.center().x() - self.width() // 2, geo.center().y() - self.height() // 2)
        else:
            self._home = self.pos()
        self.setWindowOpacity(0.0)
        self.move(self._home + QPoint(0, 26))
        self._anim.start()
        super().showEvent(event)

    def _cancel(self) -> None:
        self.cancel_clicked = True
        self.reject()

    def _pop(self, v) -> None:
        self._t = float(v)
        if not self._closing:
            self.setWindowOpacity(clamp(self._t * 2.6))
            if self._home is not None:
                self.move(self._home + QPoint(0, int(round(26 * (1.0 - ease_out_back(self._t, 1.5))))))
        self.update()

    def done(self, result: int) -> None:
        if self._closing or not self.isVisible():
            super().done(result)
            return
        self._closing = True
        self._anim.stop()
        self._out.finished.connect(lambda: QDialog.done(self, result))
        self._out.start()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHints(HINTS)
        r = QRectF(self.rect()).adjusted(8, 8, -8, -10)
        for i in range(7, 0, -1):
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 13))
            p.drawRoundedRect(r.adjusted(-i, -i + 3, i, i + 3), 18 + i, 18 + i)
        tone, glyph = self.TONES.get(self.kind, self.TONES["info"])
        accent = QColor(tone) if tone else Theme.color("accent2")
        g = QLinearGradient(0, r.top(), 0, r.bottom())
        g.setColorAt(0, QColor(24, 33, 66, 252))
        g.setColorAt(1, QColor(10, 14, 32, 253))
        p.setBrush(QBrush(g))
        p.setPen(QPen(with_alpha(accent, 0.6), 1.4))
        p.drawRoundedRect(r, 18, 18)
        fm = QFontMetricsF(self._head.font())       # znak na środku wielkich liter tytułu
        box = QRectF(self._head.geometry())
        mark = QPointF(52, box.center().y() + fm.ascent() - fm.capHeight() / 2 - fm.height() / 2)
        p.save()
        p.translate(mark)
        k = ease_out_back(clamp((self._t - 0.12) / 0.6), 2.4)
        if self._t < 1.0 and self._t > 0.2:     # rozchodzący się pierścień
            u = (self._t - 0.2) / 0.8
            p.setPen(QPen(with_alpha(accent, 0.7 * (1.0 - u)), 2))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(0, 0), 20 + 18 * u, 20 + 18 * u)
        p.scale(max(0.01, k), max(0.01, k))
        draw_mark(p, glyph, accent, 20)
        p.restore()
        p.end()


class CountdownToast(QWidget):
    """Pasek nad stopką: pierścień z sekundami, krótki tekst i „Nie zamykaj”."""
    takes_clicks = True
    finished_countdown = Signal()
    cancelled = Signal()

    def __init__(self, parent, seconds: int = 10):
        super().__init__(parent)
        self.total = float(seconds)
        self._started = time.perf_counter()
        self.setFixedSize(410, 46)
        row = QHBoxLayout(self)
        row.setContentsMargins(50, 0, 10, 0)
        row.setSpacing(6)
        self.caption = TextLabel("", body_font(9.5), 235, self)
        self.btn_keep = GlowButton("Nie zamykaj", "link", height=32, size=9)
        self.btn_keep.setFixedWidth(100)
        self.btn_keep.clicked.connect(self.cancel)
        row.addWidget(self.caption, 1)
        row.addWidget(self.btn_keep)
        self._timer = QTimer(self)          # odliczanie po zegarze systemowym – działa też przy zwiniętym oknie
        self._timer.timeout.connect(self._count)
        self._y = Spring(0.0, 2.6, 0.7)
        self._to = 0.0
        self._done = False
        self._update_caption()

    @property
    def left(self) -> float:
        return max(0.0, self.total - (time.perf_counter() - self._started))

    def start(self, x: int, y: int) -> None:
        floor = float(self.parentWidget().height())
        self._started = time.perf_counter()
        self._y.snap(floor)
        self._to = float(y)
        self.move(x, int(floor))
        self.show()
        self.raise_()
        Theme.motion().run(self._tick)
        self._timer.start(100)

    def _update_caption(self) -> None:
        self.caption.setText(f"Zainstalowano. Zamykam za {math.ceil(self.left - 1e-6)} s")

    def _count(self) -> None:
        self._update_caption()
        if self.left <= 0 and not self._done:
            self._done = True
            self._timer.stop()
            self.finished_countdown.emit()
            self._slide_out()

    def cancel(self) -> None:
        if self._done:
            return
        self._done = True
        self._timer.stop()
        self.cancelled.emit()
        self._slide_out()

    def _slide_out(self) -> None:
        self._to = float(self.parentWidget().height() + 12)
        Theme.motion().run(self._tick)

    def _tick(self, dt: float) -> bool:
        self._y.update(self._to, dt)
        self.move(self.x(), int(round(self._y.value)))
        self.update()
        if self._done and self._y.value > self.parentWidget().height():
            self.hide()
            return False
        return True

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHints(HINTS)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(QPen(QColor(61, 220, 132, 130), 1.3))
        p.setBrush(QColor(10, 16, 36))          # kryjące – pod spodem są ikony stopki
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        c, radius, left = QPointF(24, r.center().y()), 13.0, self.left
        p.setPen(QPen(QColor(255, 255, 255, 40), 3))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(c, radius, radius)
        p.setPen(QPen(QColor("#3ddc84"), 3, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(QRectF(c.x() - radius, c.y() - radius, radius * 2, radius * 2), 90 * 16,
                  int(360 * 16 * (left / self.total if self.total else 0.0)))
        beat = left - math.floor(left)      # cyfra lekko podskakuje przy każdej sekundzie
        p.translate(c)
        k = 1.0 + 0.22 * max(0.0, beat - 0.75) / 0.25
        p.scale(k, k)
        p.setFont(body_font(9, bold=True))
        p.setPen(QColor("white"))
        p.drawText(QRectF(-radius, -radius, radius * 2, radius * 2), Qt.AlignCenter, str(math.ceil(left - 1e-6)))
        p.end()


# -------------------------------------------------------------------------------------- stopka
class IconTile(HoverWidget):
    """Kwadratowa ikonka w stopce. Pod kursorem ożywa: książka się otwiera, serce bije, kartka się zapisuje."""

    def __init__(self, kind: str, tip: str, parent=None, size: int = 44):
        super().__init__(parent, freq=3.0, zeta=0.5)
        self.kind = kind
        self.setFixedSize(size, size)
        self.setToolTip(tip)

    def _key(self) -> tuple:
        return (Theme.color("accent").rgba(), int(round(clamp(self.hv) * 6)))

    def _draw(self, p: QPainter) -> None:
        hv = int(round(clamp(self.hv) * 6)) / 6
        r = QRectF(self.rect()).adjusted(4, 4, -4, -4)
        accent = Theme.color("accent")
        p.setBrush(Qt.NoBrush)
        for i in range(4, 0, -1):
            p.setPen(QPen(with_alpha(accent, 0.08 * hv * (5 - i) / 4), i * 2.0))
            p.drawRoundedRect(r, 12, 12)
        g = QLinearGradient(0, r.top(), 0, r.bottom())
        g.setColorAt(0, QColor(30, 40, 72, 215))
        g.setColorAt(1, QColor(12, 18, 40, 225))
        p.setPen(QPen(QColor(255, 255, 255, int(55 + 120 * hv)), 1.2))
        p.setBrush(QBrush(g))
        p.drawRoundedRect(r, 12, 12)
        p.fillPath(rounded(r, 12), with_alpha(accent, 0.30 * hv))

    def _live(self, p: QPainter, a: float) -> None:
        hv, t = self.hv, Theme.motion().t
        ink = QColor(255, 255, 255, int(215 + 40 * clamp(hv)))
        p.translate(self.width() / 2, self.height() / 2 - 1.2 * hv)
        k = 1.0 + 0.08 * hv
        if self.kind == "support":
            k += 0.10 * clamp(hv) * max(0.0, math.sin(t * 7.5)) ** 3
        p.scale(k, k)
        p.setPen(QPen(ink, 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        if self.kind == "guide":            # otwarta książka z przewracaną kartką
            lift = 1.6 * clamp(hv)
            for sx in (-1, 1):
                page = QPainterPath(QPointF(0, -5))
                page.cubicTo(sx * 4, -8 - lift, sx * 8, -8 - lift, sx * 10, -6.5 - lift)
                page.lineTo(sx * 10, 7 - lift)
                page.cubicTo(sx * 8, 5.5 - lift, sx * 4, 5.5 - lift, 0, 8)
                page.closeSubpath()
                p.drawPath(page)
            if hv > 0.3:
                u = (t * 0.8) % 1.0
                x = 10 * math.cos(math.pi * u)
                leaf = QPainterPath(QPointF(0, -5))
                leaf.quadTo(x * 0.5, -9.5 - 3 * math.sin(math.pi * u), x, -7 - 3 * math.sin(math.pi * u))
                p.setPen(QPen(with_alpha(ink, 0.65 * math.sin(math.pi * u)), 1.3, Qt.SolidLine, Qt.RoundCap))
                p.drawPath(leaf)
        elif self.kind == "support":        # serce
            heart = QPainterPath(QPointF(0, 8))
            heart.cubicTo(-14, -1, -8, -11, 0, -4)
            heart.cubicTo(8, -11, 14, -1, 0, 8)
            p.setBrush(with_alpha(QColor("#ff6f91"), clamp(0.35 + 0.5 * hv)))
            p.setPen(QPen(QColor("#ffd0dc"), 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawPath(heart)
        elif self.kind == "logs":           # kartka z wierszami, które się dopisują
            page = QPainterPath(QPointF(-7, -9))
            for x, y in ((3.5, -9), (7.5, -5), (7.5, 9), (-7, 9)):
                page.lineTo(x, y)
            page.closeSubpath()
            p.setBrush(with_alpha(ink, 0.18))
            p.drawPath(page)
            p.drawPolyline(QPolygonF([QPointF(3.5, -9), QPointF(3.5, -5), QPointF(7.5, -5)]))
            p.setPen(QPen(with_alpha(QColor("#9fe3d2"), 0.95), 1.6, Qt.SolidLine, Qt.RoundCap))
            for i, w in enumerate((8.0, 10.5, 6.5)):
                y = -1.5 + i * 3.6
                grow = 1.0 if hv < 0.3 else clamp(((t * 0.9) % 1.4) * 3.0 - i * 0.8, 0.05, 1.0)
                p.drawLine(QPointF(-4.2, y), QPointF(-4.2 + w * grow, y))


# ------------------------------------------------------------------------------------ dziennik
class _LogBridge(QObject):
    """Przenosi nowe linie logu z dowolnego wątku do wątku interfejsu."""
    line = Signal(str)


class LogCard(GlassCard):
    """Panel „Dziennik”: ostatnie wpisy logu na żywo + Kopiuj i Folder (do zgłoszeń); z closable – także ✕."""
    takes_clicks = True
    close_requested = Signal()

    def __init__(self, parent, context: Callable[[], dict], closable: bool = False):
        super().__init__(parent)
        from . import logs
        self._logs = logs
        self.context = context
        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 12, 14, 12)
        outer.setSpacing(6)
        head = QHBoxLayout()
        head.setSpacing(6)
        title = TextLabel("DZIENNIK INSTALATORA", body_font(8.5, bold=True, spacing=1.0), 150)
        self.btn_copy = GlowButton("Kopiuj", "ghost", height=26, size=8.5)
        self.btn_copy.setFixedWidth(74)
        self.btn_copy.setToolTip("Kopiuje log z informacjami o grze – wklej go przy zgłaszaniu problemu.")
        self.btn_folder = GlowButton("Folder", "ghost", height=26, size=8.5)
        self.btn_folder.setFixedWidth(70)
        self.btn_folder.setToolTip("Otwiera folder z plikami logów")
        self.btn_copy.clicked.connect(self.copy)
        self.btn_folder.clicked.connect(self.open_folder)
        head.addWidget(title, 1)
        head.addWidget(self.btn_copy)
        head.addWidget(self.btn_folder)
        if closable:
            self.fill_alpha = (255, 255)    # pływa nad oknem – tekst spod spodu nie może prześwitywać
            self.btn_close = GlowButton("✕", "ghost", height=26, size=9)
            self.btn_close.setFixedWidth(34)
            self.btn_close.setToolTip("Zamknij dziennik (Esc)")
            self.btn_close.clicked.connect(self.close_requested.emit)
            head.addWidget(self.btn_close)
        outer.addLayout(head)
        self.view = QPlainTextEdit(self)
        self.view.setReadOnly(True)
        self.view.setLineWrapMode(QPlainTextEdit.WidgetWidth)
        self.view.setMaximumBlockCount(logs.MAX_LINES)
        self.view.setFocusPolicy(Qt.NoFocus)
        mono = QFont("Consolas")
        mono.setStyleHint(QFont.Monospace)
        mono.setPointSizeF(8.4)
        self.view.setFont(mono)
        self.view.setStyleSheet(
            "QPlainTextEdit { background: rgba(0,0,0,70); color: rgba(225,235,255,215); border: 1px solid "
            "rgba(255,255,255,26); border-radius: 9px; padding: 4px 6px; selection-background-color: rgba(150,130,255,120); }"
            "QScrollBar:vertical, QScrollBar:horizontal { background: transparent; width: 7px; height: 7px; }"
            "QScrollBar::handle { background: rgba(255,255,255,55); border-radius: 3px; }"
            "QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }")
        outer.addWidget(self.view, 1)
        self._bridge = _LogBridge()
        self._bridge.line.connect(self._append)
        for line in logs.recent():
            self._append(line)
        logs.subscribe(self._bridge.line.emit)

    @staticmethod
    def _format(line: str) -> Optional[str]:
        """„2026-12-02 23:10:01  INFO    tekst” -> kolorowy wiersz „23:10:01  tekst”."""
        import html
        parts = line.split(None, 3)
        if len(parts) < 4 or ":" not in parts[1]:
            return html.escape(line)
        time_, level, text = parts[1], parts[2], parts[3]
        if set(text) <= {"="}:
            return None
        color = {"WARNING": "#ffd27a", "ERROR": "#ff8a8a", "CRITICAL": "#ff8a8a", "DEBUG": "#8f9bc0"}.get(level, "#dfe7ff")
        mark = {"WARNING": "⚠ ", "ERROR": "✖ ", "CRITICAL": "✖ "}.get(level, "")
        return (f'<span style="color:#8f9bc0">{time_}</span>&nbsp;&nbsp;'
                f'<span style="color:{color}">{mark}{html.escape(text)}</span>')

    def _append(self, line: str) -> None:
        formatted = self._format(line)
        if formatted is None:
            return
        bar = self.view.verticalScrollBar()
        at_end = bar.value() >= bar.maximum() - 4
        self.view.appendHtml(formatted)
        if at_end:
            bar.setValue(bar.maximum())

    def copy(self) -> None:
        QApplication.clipboard().setText(self._logs.report_text(self.context()))
        self.btn_copy.setText("✓")
        QTimer.singleShot(1500, lambda: self.btn_copy.setText("Kopiuj"))

    def open_folder(self) -> None:
        import os
        folder = self._logs.log_dir()
        folder.mkdir(parents=True, exist_ok=True)
        opener = getattr(os, "startfile", None)
        if opener:
            opener(str(folder))
