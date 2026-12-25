"""Silvernia rysowana od zera: Srebrny Pałac, wieża zegarowa, kamienice z oświetlonymi oknami, latarnie i mokry bruk.

Układ miasta (gdzie stoi który dom, okno i komin) powstaje raz dla rozmiaru okna i jest ten sam o każdej porze dnia.
Kolory nadaje paleta pory dnia: `paint_band` rysuje jeden plan miasta do bufora, a scena potem tylko go kopiuje."""
from __future__ import annotations

import math
import random

from PySide6.QtCore import QLineF, QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QPolygonF, QRadialGradient

from .anim import clamp

TAU = math.tau
MARGIN = 44                     # zapas po bokach bufora na paralaksę
HORIZON = (0.70, 0.86, 0.945)   # podstawa planów (ułamek wysokości okna)
KEYS = ("far", "mid", "near")
WHITE, BLACK = [255.0, 255.0, 255.0], [0.0, 0.0, 0.0]


def rgb(c, alpha: float = 1.0) -> QColor:
    return QColor(int(c[0]), int(c[1]), int(c[2]), int(255 * clamp(alpha)))


def mix(a, b, u: float) -> list:
    return [a[i] + (b[i] - a[i]) * u for i in range(3)]


def poly(*points) -> QPolygonF:
    return QPolygonF([QPointF(x, y) for x, y in points])


class House:
    __slots__ = ("x", "w", "body", "roof", "kind", "windows", "chimneys", "tone", "dormer")

    def __init__(self, rnd: random.Random, x: float, w: float, body: float, plan: int):
        self.x, self.w, self.body = x, w, body
        self.kind = rnd.choice(("gable", "mansard", "gable", "hip"))
        self.roof = w * rnd.uniform(0.42, 0.72) if self.kind != "mansard" else w * rnd.uniform(0.32, 0.42)
        self.tone = rnd.uniform(-0.10, 0.12)
        cell = (9.0, 13.0, 17.0)[plan]
        columns = max(1, int((w - 6) / cell))
        rows = max(1, int(body / (cell * 1.45)))
        gap = (w - 6) / columns
        self.windows = [(3 + gap * (c + 0.5), 7 + cell * 1.45 * r, rnd.random(), rnd.random())
                        for r in range(rows) for c in range(columns)]
        self.chimneys = [rnd.uniform(0.14, 0.34) if rnd.random() < 0.5 else rnd.uniform(0.66, 0.86)
                         for _ in range(rnd.choice((0, 1, 1, 2)))]
        self.dormer = self.kind == "mansard" and w > 40


class City:
    """Rozmieszczenie budynków dla danego rozmiaru okna."""

    def __init__(self, w: int, h: int):
        self.w, self.h = w, h
        rnd = random.Random(1897)
        self.rows = []
        for plan, (low, high, wide) in enumerate(((0.05, 0.13, (20, 40)), (0.17, 0.245, (38, 66)), (0.015, 0.05, (60, 100)))):
            row, x = [], -MARGIN - 10.0
            while x < w + MARGIN + 10:
                width = rnd.uniform(*wide)
                row.append(House(rnd, x, width, h * rnd.uniform(low, high), plan))
                x += width + rnd.choice((0, 0, 2, 5))
            self.rows.append(row)
        self.palace = (w * 0.805, h * HORIZON[0])
        self.clock = (max(46.0, w * 0.135) if w > h else w * 0.098, h * 0.222, 19.0)          # środek tarczy i promień
        self.lamps = [18.0, w - 18.0]
        self.lamp_top = h * HORIZON[2] - 148.0
        mid = self.rows[1]
        self.smoke = []
        for house in mid:
            for at in house.chimneys:
                self.smoke.append((house.x + house.w * at, self._chimney_top(house, at, h * HORIZON[1])))
        self.smoke = [s for i, s in enumerate(self.smoke) if i % 2 == 0][:6]
        self.twinkle = [(house.x + wx, h * HORIZON[1] - house.body + wy, u) for house in mid
                        for wx, wy, u, lit in house.windows if lit < 0.16][:20]
        self.stones = [(rnd.uniform(0, w), rnd.random(), rnd.uniform(0.6, 1.3)) for _ in range(int(w / 2.6))]

    @staticmethod
    def _chimney_top(house: House, at: float, base: float) -> float:
        slope = 1.0 - abs(at - 0.5) * 2 if house.kind == "gable" else 0.8
        return base - house.body - house.roof * slope - max(6.0, house.w * 0.16)


# ----------------------------------------------------------------------------------- malowanie
def _window(p: QPainter, x: float, y: float, w: float, h: float, lit: bool, P: dict, wall) -> None:
    if lit:
        g = QLinearGradient(x, y - h / 2, x, y + h / 2)
        g.setColorAt(0, rgb(mix(P["lamp"], WHITE, 0.25)))
        g.setColorAt(1, rgb(P["lamp"], 0.9))
        p.setBrush(QBrush(g))
    else:
        p.setBrush(rgb(mix(wall, P["sky_top"], 0.45) if P["lit"] > 0.4 else mix(wall, BLACK, 0.32)))
    p.setPen(Qt.NoPen)
    arch = QPainterPath()
    arch.addRoundedRect(QRectF(x - w / 2, y - h / 2, w, h), w * 0.45, w * 0.45)
    arch.addRect(QRectF(x - w / 2, y, w, h / 2))
    arch.setFillRule(Qt.WindingFill)
    p.drawPath(arch)
    if w > 4:
        p.setPen(QPen(rgb(mix(wall, BLACK, 0.4), 0.8), 0.7))
        p.drawLine(QLineF(x, y - h / 2, x, y + h / 2))
        p.drawLine(QLineF(x - w / 2, y, x + w / 2, y))


def _roof_shape(house: House, top: float) -> QPolygonF:
    x, w, r = house.x, house.w, house.roof
    if house.kind == "gable":
        return poly((x - 2, top), (x + w / 2, top - r), (x + w + 2, top))
    if house.kind == "hip":
        return poly((x - 2, top), (x + w * 0.24, top - r * 0.8), (x + w * 0.76, top - r * 0.8), (x + w + 2, top))
    return poly((x - 2, top), (x + w * 0.10, top - r * 0.86), (x + w * 0.14, top - r), (x + w * 0.86, top - r),
                (x + w * 0.90, top - r * 0.86), (x + w + 2, top))


def _houses(p: QPainter, city: City, plan: int, P: dict, snow: bool) -> None:
    base, col = city.h * HORIZON[plan], P[KEYS[plan]]
    detail = (0.35, 1.0, 0.8)[plan]
    ww, wh = ((2.6, 4.2), (5.0, 8.2), (6.4, 10.0))[plan]
    if not snow:                    # ciemne podwórka między kamienicami
        lowest = min(house.body for house in city.rows[plan])
        p.fillRect(QRectF(-MARGIN, base - lowest * 0.94, city.w + 2 * MARGIN, lowest + 40), rgb(mix(col, P["ground"], 0.35)))
    for house in city.rows[plan]:
        x, w, top = house.x, house.w, base - house.body
        roof = _roof_shape(house, top)
        if snow:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(240, 245, 255, 235))
            cap = QPainterPath()
            cap.addPolygon(roof)
            cut = QPainterPath()
            cut.addPolygon(roof.translated(0, max(3.0, house.roof * 0.2)))
            p.drawPath(cap.subtracted(cut))
            for at in house.chimneys:
                ct = City._chimney_top(house, at, base)
                p.drawRoundedRect(QRectF(x + w * at - w * 0.07, ct - 3, w * 0.14, 3.4), 1.6, 1.6)
            continue
        wall = mix(col, WHITE if house.tone > 0 else BLACK, abs(house.tone) * detail)
        dark = mix(wall, P["ground"], 0.42)
        p.setPen(Qt.NoPen)
        for at in house.chimneys:
            ct, cw = City._chimney_top(house, at, base), max(3.0, w * 0.11)
            p.setBrush(rgb(mix(wall, BLACK, 0.22)))
            p.drawRect(QRectF(x + w * at - cw / 2, ct, cw, base - house.body - ct + 4))
            p.drawRect(QRectF(x + w * at - cw * 0.7, ct, cw * 1.4, 2.2))
        g = QLinearGradient(x, 0, x + w, 0)
        g.setColorAt(0.0, rgb(mix(wall, P["glow"], 0.10 * detail)))
        g.setColorAt(1.0, rgb(mix(wall, P["ground"], 0.22 * detail)))
        p.setBrush(QBrush(g))
        p.drawRect(QRectF(x, top, w, base - top + 40))
        g = QLinearGradient(x, top - house.roof, x + w, top)
        g.setColorAt(0.0, rgb(mix(dark, P["glow"], 0.16 * detail)))
        g.setColorAt(1.0, rgb(dark))
        p.setBrush(QBrush(g))
        p.drawPolygon(roof)
        if plan:                    # gzyms, okienko na strychu i jasna krawędź dachu
            p.setBrush(rgb(mix(wall, WHITE, 0.16)))
            p.drawRect(QRectF(x - 1.5, top - 0.5, w + 3, 2.0))
            p.setPen(QPen(rgb(mix(dark, P["accent2"], 0.55), 0.55), 0.9))
            p.drawLine(QLineF(roof[0].x(), roof[0].y(), roof[1].x(), roof[1].y()))
            if house.dormer:
                p.setPen(Qt.NoPen)
                for at in (0.32, 0.68):
                    dx, dy = x + w * at, top - house.roof * 0.42
                    p.setBrush(rgb(wall))
                    p.drawPolygon(poly((dx - 6, dy + 8), (dx - 6, dy - 3), (dx, dy - 9), (dx + 6, dy - 3), (dx + 6, dy + 8)))
                    _window(p, dx, dy + 1, 5, 8, at < 0.5, P, wall)
            elif house.kind == "gable":
                p.setPen(Qt.NoPen)
                p.setBrush(rgb(P["lamp"], 0.9) if house.tone > 0.02 and P["lit"] > 0.3 else rgb(mix(dark, BLACK, 0.3)))
                p.drawEllipse(QPointF(x + w / 2, top - house.roof * 0.36), w * 0.055 + 1, w * 0.055 + 1)
        for wx, wy, _u, lit in house.windows:
            if top + wy < base + 30:
                _window(p, x + wx, top + wy, ww, wh, lit < P["lit"] * 0.62, P, wall)


def _spire(p: QPainter, x: float, base: float, top: float, w: float, light, shade, P: dict, roof: float) -> None:
    """Wieżyczka pałacu: trzon ze światłem i cieniem, smukły hełm, iglica i wąskie okna."""
    p.setPen(Qt.NoPen)
    g = QLinearGradient(x - w / 2, 0, x + w / 2, 0)
    g.setColorAt(0.0, rgb(light))
    g.setColorAt(0.45, rgb(mix(light, shade, 0.4)))
    g.setColorAt(1.0, rgb(shade))
    p.setBrush(QBrush(g))
    p.drawRect(QRectF(x - w / 2, top, w, base - top))
    p.drawRect(QRectF(x - w * 0.62, top - 1, w * 1.24, 4))
    for at in (0.34, 0.68):
        p.drawRect(QRectF(x - w * 0.56, top + (base - top) * at, w * 1.12, 2.4))
    helm = QPainterPath(QPointF(x - w * 0.62, top))
    helm.cubicTo(x - w * 0.42, top - roof * 0.34, x - w * 0.12, top - roof * 0.5, x, top - roof)
    helm.cubicTo(x + w * 0.12, top - roof * 0.5, x + w * 0.42, top - roof * 0.34, x + w * 0.62, top)
    g = QLinearGradient(x - w * 0.6, 0, x + w * 0.6, 0)
    g.setColorAt(0.0, rgb(mix(light, P["accent"], 0.30)))
    g.setColorAt(1.0, rgb(mix(shade, P["accent"], 0.25)))
    p.setBrush(QBrush(g))
    p.drawPath(helm)
    p.setPen(QPen(rgb(mix(light, WHITE, 0.4)), 1.1, Qt.SolidLine, Qt.RoundCap))
    p.drawLine(QLineF(x, top - roof, x, top - roof - w * 0.7))
    p.setPen(Qt.NoPen)
    p.setBrush(rgb(mix(light, WHITE, 0.6)))
    p.drawEllipse(QPointF(x, top - roof), 1.7, 1.7)
    rows = int((base - top) / 26)
    for k in range(rows):
        _window(p, x, top + 14 + k * 26, max(2.4, w * 0.2), 9, (k * 7 + int(x)) % 3 != 0 and P["lit"] > 0.25, P, shade)


def _palace(p: QPainter, city: City, P: dict) -> None:
    x, base = city.palace
    h = city.h
    silver = mix(P["far"], [226, 232, 246], 0.34)
    light, shade = mix(silver, WHITE, 0.24), mix(silver, P["mid"], 0.45)
    # poświata za pałacem
    g = QRadialGradient(QPointF(x, h * 0.34), h * 0.30)
    g.setColorAt(0.0, rgb(P["glow"], 0.34))
    g.setColorAt(1.0, rgb(P["glow"], 0.0))
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(g))
    p.drawEllipse(QPointF(x, h * 0.34), h * 0.30, h * 0.30)
    back = mix(silver, P["sky_bottom"], 0.35)
    for dx, top, w, roof in ((-74, 0.345, 13, 46), (78, 0.33, 13, 50), (-28, 0.255, 11, 44), (32, 0.25, 11, 44)):
        _spire(p, x + dx, base, h * top, w, mix(back, WHITE, 0.12), back, P, roof)
    for dx, top, w, roof in ((-52, 0.285, 18, 62), (54, 0.272, 18, 64)):
        _spire(p, x + dx, base, h * top, w, light, shade, P, roof)
    # korpus z rozetą i przyporami
    body = QLinearGradient(x - 62, 0, x + 62, 0)
    body.setColorAt(0.0, rgb(light))
    body.setColorAt(1.0, rgb(shade))
    p.setBrush(QBrush(body))
    p.drawPolygon(poly((x - 62, base), (x - 62, h * 0.40), (x - 24, h * 0.365), (x + 24, h * 0.365), (x + 62, h * 0.40),
                       (x + 62, base)))
    _spire(p, x, base, h * 0.215, 26, mix(light, WHITE, 0.2), shade, P, 92)
    p.setBrush(rgb(P["lamp"], 0.35 + 0.6 * P["lit"]))
    p.drawEllipse(QPointF(x, h * 0.262), 8.4, 8.4)
    p.setPen(QPen(rgb(shade), 1.1))
    for k in range(6):
        a = TAU * k / 6
        p.drawLine(QLineF(x, h * 0.262, x + math.cos(a) * 8.4, h * 0.262 + math.sin(a) * 8.4))
    # przęsła mostków między wieżami
    p.setPen(QPen(rgb(mix(silver, WHITE, 0.15)), 2.0))
    p.setBrush(Qt.NoBrush)
    for side in (-1, 1):
        for y0 in (0.30, 0.335):
            path = QPainterPath(QPointF(x + side * 12, h * y0))
            path.quadTo(x + side * 28, h * y0 + 12, x + side * 44, h * y0 + 3)
            p.drawPath(path)


def _clock_tower(p: QPainter, city: City, P: dict, snow: bool) -> None:
    cx, cy, r = city.clock
    base, w = city.h * HORIZON[1], r * 2.9
    wall = mix(P["mid"], P["glow"], 0.10)
    light, shade = mix(wall, WHITE, 0.14), mix(wall, P["ground"], 0.36)
    top = cy - r * 1.7
    helm = poly((cx - w * 0.62, top), (cx - w * 0.30, top - 26), (cx - w * 0.16, top - 30), (cx, top - 88),
                (cx + w * 0.16, top - 30), (cx + w * 0.30, top - 26), (cx + w * 0.62, top))
    if snow:
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(240, 245, 255, 235))
        cap, cut = QPainterPath(), QPainterPath()
        cap.addPolygon(helm)
        cut.addPolygon(helm.translated(0, 7))
        p.drawPath(cap.subtracted(cut))
        return
    p.setPen(Qt.NoPen)
    g = QLinearGradient(cx - w / 2, 0, cx + w / 2, 0)
    g.setColorAt(0.0, rgb(light))
    g.setColorAt(1.0, rgb(shade))
    p.setBrush(QBrush(g))
    p.drawRect(QRectF(cx - w / 2, top, w, base - top + 30))
    for side in (-1, 1):                    # narożne lizeny
        p.setBrush(rgb(mix(light if side < 0 else shade, WHITE, 0.10)))
        p.drawRect(QRectF(cx + side * w * 0.47 - 3, top, 6, base - top + 30))
        p.drawPolygon(poly((cx + side * w * 0.47 - 4, top), (cx + side * w * 0.47, top - 24), (cx + side * w * 0.47 + 4, top)))
    p.setBrush(rgb(mix(light, WHITE, 0.15)))
    for y in (top - 1, cy + r * 1.5, cy + r * 1.5 + 74):
        p.drawRect(QRectF(cx - w * 0.60, y, w * 1.2, 4.2))
    g = QLinearGradient(cx - w * 0.6, 0, cx + w * 0.6, 0)
    g.setColorAt(0.0, rgb(mix(mix(shade, P["accent"], 0.30), WHITE, 0.10)))
    g.setColorAt(1.0, rgb(mix(shade, BLACK, 0.18)))
    p.setBrush(QBrush(g))
    p.drawPolygon(helm)
    p.setPen(QPen(rgb(mix(light, WHITE, 0.4)), 1.3, Qt.SolidLine, Qt.RoundCap))
    p.drawLine(QLineF(cx, top - 88, cx, top - 104))
    p.drawLine(QLineF(cx - 4, top - 98, cx + 4, top - 98))
    for k in range(3):                      # dzwonnica pod zegarem
        _window(p, cx + (k - 1) * w * 0.27, cy + r * 1.5 + 38, 9, 34, P["lit"] > 0.3, P, wall)
    for k in range(6):
        _window(p, cx, cy + r * 1.5 + 100 + k * 40, 9, 17, k % 2 == 0 and P["lit"] > 0.3, P, wall)
    # tarcza (wskazówki dochodzą w scenie i pokazują prawdziwą godzinę)
    p.setPen(QPen(rgb(mix(light, WHITE, 0.35)), 3.0))
    face = QRadialGradient(QPointF(cx, cy), r)
    warm = mix([246, 242, 228], P["lamp"], 0.45 * P["lit"])
    face.setColorAt(0.0, rgb(mix(warm, WHITE, 0.5)))
    face.setColorAt(1.0, rgb(warm))
    p.setBrush(QBrush(face))
    p.drawEllipse(QPointF(cx, cy), r, r)
    p.setPen(QPen(QColor(46, 40, 60), 1.4, Qt.SolidLine, Qt.FlatCap))
    for k in range(12):
        a = TAU * k / 12
        inner = r * (0.72 if k % 3 == 0 else 0.80)
        p.drawLine(QLineF(cx + math.sin(a) * inner, cy - math.cos(a) * inner, cx + math.sin(a) * r * 0.9, cy - math.cos(a) * r * 0.9))


def draw_clock_hands(p: QPainter, cx: float, cy: float, r: float, hours: float) -> None:
    ink = QColor(38, 30, 52)
    for value, length, width in ((hours / 12, 0.50, 2.4), (hours % 1.0, 0.76, 1.5)):
        a = TAU * value
        p.setPen(QPen(ink, width, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QLineF(cx - math.sin(a) * r * 0.14, cy + math.cos(a) * r * 0.14, cx + math.sin(a) * r * length,
                          cy - math.cos(a) * r * length))
    p.setPen(Qt.NoPen)
    p.setBrush(ink)
    p.drawEllipse(QPointF(cx, cy), 2.1, 2.1)


def _street(p: QPainter, city: City, P: dict, snow: bool) -> None:
    w, h, top = city.w, city.h, city.h * HORIZON[2]
    deep = h - top
    if snow:
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(236, 242, 255, 215))
        path = QPainterPath(QPointF(-MARGIN, top + 3))
        for k in range(13):
            x = -MARGIN + (w + 2 * MARGIN) * (k + 1) / 13
            path.quadTo(x - 28, top - 5 - 4 * (k % 3), x, top + 2 + (k % 2) * 3)
        path.lineTo(w + MARGIN, top + 12)
        path.lineTo(-MARGIN, top + 12)
        p.drawPath(path)
        for x in city.lamps:
            p.drawRoundedRect(QRectF(x - 11, city.lamp_top - 17, 22, 4), 2, 2)
        return
    g = QLinearGradient(0, top, 0, h)
    g.setColorAt(0.0, rgb(mix(P["ground"], P["mist"], 0.20)))
    g.setColorAt(0.35, rgb(P["ground"]))
    g.setColorAt(1.0, rgb(mix(P["ground"], BLACK, 0.4)))
    p.fillRect(QRectF(-MARGIN, top, w + 2 * MARGIN, deep + 2), QBrush(g))
    p.setBrush(Qt.NoBrush)
    for x, u, size in city.stones:           # kocie łby: coraz większe ku dołowi
        y = top + 4 + (deep - 4) * u
        s = (3.0 + 7.0 * u) * size
        p.setPen(QPen(rgb(mix(P["ground"], P["accent2"], 0.40), 0.20 + 0.18 * u), 1.0))
        p.drawArc(QRectF(x - s, y - s * 0.4, 2 * s, s * 0.8), 20 * 16, 140 * 16)
    p.setPen(QPen(rgb(mix(P["ground"], P["accent2"], 0.55), 0.6), 1.2))
    p.drawLine(QLineF(-MARGIN, top + 0.5, w + MARGIN, top + 0.5))
    # odbicia latarni w mokrym bruku
    p.setPen(Qt.NoPen)
    for x in city.lamps:
        g = QLinearGradient(0, top, 0, h)
        g.setColorAt(0.0, rgb(P["lamp"], 0.50 * P["lit"]))
        g.setColorAt(1.0, rgb(P["lamp"], 0.0))
        p.setBrush(QBrush(g))
        for k in range(5):
            half = (9, 13, 8, 15, 6)[k]
            p.drawRect(QRectF(x - half, top + 4 + k * deep / 5.4, 2 * half, deep / 9))
    # żeliwna balustrada i latarnie
    iron = mix(P["ground"], BLACK, 0.30)
    edge = mix(iron, P["accent2"], 0.40)
    p.setPen(QPen(rgb(iron), 2.6))
    p.drawLine(QLineF(-MARGIN, top - 17, w + MARGIN, top - 17))
    p.setPen(QPen(rgb(iron), 1.7))
    p.drawLines([QLineF(x, top - 17, x, top + 1) for x in range(-MARGIN, int(w) + MARGIN, 9)])
    p.setPen(QPen(rgb(edge, 0.8), 0.9))
    p.drawLine(QLineF(-MARGIN, top - 18.4, w + MARGIN, top - 18.4))
    for x in city.lamps:
        y = city.lamp_top
        p.setPen(QPen(rgb(iron), 4.4, Qt.SolidLine, Qt.FlatCap))
        p.drawLine(QLineF(x, y + 10, x, top + 5))
        p.setPen(QPen(rgb(edge, 0.7), 1.0))
        p.drawLine(QLineF(x - 1.6, y + 12, x - 1.6, top + 2))
        p.setPen(Qt.NoPen)
        p.setBrush(rgb(iron))
        for yy, half, tall in ((top - 4, 7, 9), (top - 34, 4.4, 4), (y + 42, 4.4, 4), (y + 8, 5.5, 4)):
            p.drawRoundedRect(QRectF(x - half, yy, 2 * half, tall), 1.5, 1.5)
        p.drawRoundedRect(QRectF(x - 11, y + 30, 22, 2.6), 1.3, 1.3)
        glass = poly((x - 5.5, y + 8), (x - 9, y - 9), (x + 9, y - 9), (x + 5.5, y + 8))
        p.setBrush(rgb(mix(mix(P["mid"], WHITE, 0.4), P["lamp"], P["lit"]), 0.95))
        p.drawPolygon(glass)
        p.setPen(QPen(rgb(iron), 1.6))
        p.setBrush(Qt.NoBrush)
        p.drawPolygon(glass)
        p.drawLine(QLineF(x, y - 9, x, y + 8))
        p.setPen(Qt.NoPen)
        p.setBrush(rgb(iron))
        p.drawPolygon(poly((x - 11, y - 9), (x - 4, y - 16), (x + 4, y - 16), (x + 11, y - 9)))
        p.drawEllipse(QPointF(x, y - 18), 2.4, 2.4)


def paint_band(plan: int, city: City, P: dict, dpr: float, snow: bool) -> QPixmap:
    """Bufor planu miasta (0 = pałac i dalekie dachy, 1 = wieża zegarowa i kamienice, 2 = ulica). `snow` – same czapy."""
    w = city.w + 2 * MARGIN
    pm = QPixmap(int(math.ceil(w * dpr)), int(math.ceil(city.h * dpr)))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.translate(MARGIN, 0)
    if plan == 0:
        if not snow:
            _palace(p, city, P)
        _houses(p, city, 0, P, snow)
    elif plan == 1:
        _clock_tower(p, city, P, snow)
        _houses(p, city, 1, P, snow)
    else:
        if not snow:
            _houses(p, city, 2, P, snow)
        _street(p, city, P, snow)
    if plan < 2 and not snow:               # mgła u podstawy oddziela plany
        base = city.h * HORIZON[plan]
        g = QLinearGradient(0, base - city.h * 0.11, 0, base + 8)
        g.setColorAt(0.0, rgb(P["mist"], 0.0))
        g.setColorAt(1.0, rgb(P["mist"], 0.62 if plan == 0 else 0.45))
        p.setCompositionMode(QPainter.CompositionMode_SourceAtop)
        p.fillRect(QRectF(-MARGIN, base - city.h * 0.11, w, city.h * 0.3), QBrush(g))
    p.end()
    return pm


def paint_airship(P: dict, dpr: float) -> QPixmap:
    """Sterowiec kursujący nad miastem."""
    W, H = 118, 52
    pm = QPixmap(int(W * dpr), int(H * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    hull = mix(mix(P["far"], [224, 229, 242], 0.45), P["glow"], 0.10)
    dark = mix(hull, P["near"], 0.6)
    p.setBrush(rgb(dark))
    p.drawPolygon(poly((10, 20), (1, 6), (14, 9), (24, 18)))
    p.drawPolygon(poly((10, 24), (1, 38), (14, 35), (24, 26)))
    body = QPainterPath(QPointF(6, 22))
    body.cubicTo(24, 2, 88, 1, 114, 21)
    body.cubicTo(90, 42, 26, 42, 6, 22)
    g = QLinearGradient(0, 4, 0, 40)
    g.setColorAt(0.0, rgb(mix(hull, WHITE, 0.5)))
    g.setColorAt(0.5, rgb(hull))
    g.setColorAt(1.0, rgb(dark))
    p.setBrush(QBrush(g))
    p.drawPath(body)
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(rgb(dark, 0.55), 0.9))
    for k in (-1, 0, 1):
        rib = QPainterPath(QPointF(6, 22))
        rib.cubicTo(26, 22 + k * 11, 90, 22 + k * 11, 114, 21)
        p.drawPath(rib)
    p.setPen(Qt.NoPen)
    p.setBrush(rgb(mix(P["accent"], BLACK, 0.1)))
    p.drawRect(QRectF(50, 5.6, 5, 32))
    p.setBrush(rgb(mix(dark, BLACK, 0.35)))
    p.drawRoundedRect(QRectF(48, 39, 30, 9), 4, 4)
    p.setBrush(rgb(P["lamp"], 0.4 + 0.6 * P["lit"]))
    for k in range(4):
        p.drawEllipse(QPointF(54 + k * 6, 43.4), 1.7, 1.7)
    p.end()
    return pm
