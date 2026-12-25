"""Silnik animacji instalatora: zegar klatek zgrany z odświeżaniem monitora, krzywe ruchu, sprężyny i szum.

Płynność zależy od trzech rzeczy:
* klatka musi się narysować w czasie (warstwy sceny są buforowane – patrz scene.py),
* klatki muszą trafiać równo w odświeżenia ekranu: zegar czyta z DWM moment ostatniego odświeżenia i budzi się
  tuż po nim (60 Hz → 60 kl./s, 120/144 Hz → co drugie odświeżenie, 165 Hz → 82,5 kl./s),
* czas animacji to czas WYŚWIETLENIA klatki (następne odświeżenie), a nie chwila wywołania timera – dzięki temu
  ruch przesuwa się o identyczny krok w każdej klatce, bez drgań wynikających z nierównych wywołań.
Bez DWM (inne systemy, testy) zegar działa na zwykłym precyzyjnym timerze z krokiem równym okresowi ekranu.
"""
from __future__ import annotations

import ctypes
import math
import sys
import time

from PySide6.QtCore import QObject, Qt, QTimer, Signal

TAU = math.tau


# ------------------------------------------------------------------------- funkcje pomocnicze
def clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return lo if x < lo else hi if x > hi else x


def lerp(a: float, b: float, u: float) -> float:
    return a + (b - a) * u


def inv_lerp(a: float, b: float, x: float) -> float:
    return 0.0 if b == a else clamp((x - a) / (b - a))


def smoothstep(u: float) -> float:
    u = clamp(u)
    return u * u * (3.0 - 2.0 * u)


def smoother(u: float) -> float:
    u = clamp(u)
    return u * u * u * (u * (u * 6.0 - 15.0) + 10.0)


def ease_in(u: float) -> float:
    u = clamp(u)
    return u * u * u


def ease_out(u: float) -> float:
    u = 1.0 - clamp(u)
    return 1.0 - u * u * u


def ease_in_out(u: float) -> float:
    u = clamp(u)
    return 4.0 * u * u * u if u < 0.5 else 1.0 - (-2.0 * u + 2.0) ** 3 / 2.0


def ease_out_back(u: float, s: float = 1.70158) -> float:
    u = clamp(u) - 1.0
    return 1.0 + (s + 1.0) * u * u * u + s * u * u


def ease_in_back(u: float, s: float = 1.70158) -> float:
    u = clamp(u)
    return (s + 1.0) * u * u * u - s * u * u


def ease_out_elastic(u: float) -> float:
    u = clamp(u)
    if u in (0.0, 1.0):
        return u
    return 2.0 ** (-10.0 * u) * math.sin((u * 10.0 - 0.75) * TAU / 3.0) + 1.0


def ease_out_bounce(u: float) -> float:
    u = clamp(u)
    n, d = 7.5625, 2.75
    if u < 1 / d:
        return n * u * u
    if u < 2 / d:
        u -= 1.5 / d
        return n * u * u + 0.75
    if u < 2.5 / d:
        u -= 2.25 / d
        return n * u * u + 0.9375
    u -= 2.625 / d
    return n * u * u + 0.984375


EASE = {
    "linear": clamp,
    "smooth": smoother,
    "inout": ease_in_out,
    "in": ease_in,
    "out": ease_out,
    "back": ease_out_back,
    "inback": ease_in_back,
    "elastic": ease_out_elastic,
    "bounce": ease_out_bounce,
    "step": lambda u: 1.0 if u >= 1.0 else 0.0,
}


def window(u: float, a: float, b: float, fade: float = 0.12) -> float:
    """1 w przedziale [a, b] z miękkimi brzegami – do efektów trwających część animacji."""
    if u <= a - fade or u >= b + fade:
        return 0.0
    if u < a:
        return smoothstep((u - (a - fade)) / fade)
    if u > b:
        return 1.0 - smoothstep((u - b) / fade)
    return 1.0


def damp(current: float, target: float, rate: float, dt: float) -> float:
    """Wygładzanie wykładnicze niezależne od liczby klatek na sekundę."""
    return target + (current - target) * math.exp(-rate * dt)


def damp_angle(current: float, target: float, rate: float, dt: float) -> float:
    diff = (target - current + 180.0) % 360.0 - 180.0
    return current + diff * (1.0 - math.exp(-rate * dt))


def wrap(x: float, period: float) -> float:
    return x - math.floor(x / period) * period


# ----------------------------------------------------------------------------------- sprężyna
class Spring:
    """Sprężyna 2. rzędu (częstotliwość w Hz, tłumienie: 1 = bez odbicia, <1 = z odbiciem).
    Liczona w krokach po 1/240 s, więc zachowuje się tak samo przy każdej liczbie klatek."""
    __slots__ = ("value", "vel", "freq", "zeta", "_acc")

    STEP = 1.0 / 240.0

    def __init__(self, value: float = 0.0, freq: float = 3.0, zeta: float = 0.6):
        self.value, self.vel, self.freq, self.zeta, self._acc = value, 0.0, freq, zeta, 0.0

    def update(self, target: float, dt: float, force: float = 0.0) -> float:
        w = TAU * self.freq
        k, c = w * w, 2.0 * self.zeta * w
        self._acc += min(dt, 0.1)
        while self._acc >= self.STEP:
            self._acc -= self.STEP
            a = k * (target - self.value) - c * self.vel + force
            self.vel += a * self.STEP
            self.value += self.vel * self.STEP
        return self.value

    def kick(self, impulse: float) -> None:
        self.vel += impulse

    def snap(self, value: float) -> None:
        self.value, self.vel = value, 0.0


# ------------------------------------------------------------------------------------- szum
def _hash(i: int, seed: int) -> float:
    n = (i * 374761393 + seed * 668265263) & 0xFFFFFFFF
    n = ((n ^ (n >> 13)) * 1274126177) & 0xFFFFFFFF
    return ((n ^ (n >> 16)) & 0xFFFF) / 65535.0


def noise(x: float, seed: int = 0) -> float:
    """Gładki szum wartości w zakresie [-1, 1] (do wiatru, kołysania, migotania)."""
    i = math.floor(x)
    f = x - i
    u = f * f * (3.0 - 2.0 * f)
    a, b = _hash(i, seed), _hash(i + 1, seed)
    return (a + (b - a) * u) * 2.0 - 1.0


def fbm(x: float, seed: int = 0) -> float:
    return noise(x, seed) * 0.6 + noise(x * 2.13 + 7.1, seed + 3) * 0.28 + noise(x * 4.7 + 2.3, seed + 7) * 0.12


# ------------------------------------------------------------------------------ zegar klatek
class _UnsignedRatio(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("num", ctypes.c_uint32), ("den", ctypes.c_uint32)]


class _DwmTimingInfo(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("cbSize", ctypes.c_uint32),
                ("rateRefresh", _UnsignedRatio),
                ("qpcRefreshPeriod", ctypes.c_uint64),
                ("rateCompose", _UnsignedRatio),
                ("qpcVBlank", ctypes.c_uint64),
                ("cRefresh", ctypes.c_uint64),
                ("cDXRefresh", ctypes.c_uint32),
                ("qpcCompose", ctypes.c_uint64),
                ("cFrame", ctypes.c_uint64),
                ("cDXPresent", ctypes.c_uint32),
                ("cRefreshFrame", ctypes.c_uint64),
                ("cFrameSubmitted", ctypes.c_uint64),
                ("cDXPresentSubmitted", ctypes.c_uint32),
                ("cFrameConfirmed", ctypes.c_uint64),
                ("cDXPresentConfirmed", ctypes.c_uint32),
                ("cRefreshConfirmed", ctypes.c_uint64),
                ("cDXRefreshConfirmed", ctypes.c_uint32),
                ("cFramesLate", ctypes.c_uint64),
                ("cFramesOutstanding", ctypes.c_uint32),
                ("cFrameDisplayed", ctypes.c_uint64),
                ("qpcFrameDisplayed", ctypes.c_uint64),
                ("cRefreshFrameDisplayed", ctypes.c_uint64),
                ("cFrameComplete", ctypes.c_uint64),
                ("qpcFrameComplete", ctypes.c_uint64),
                ("cFramePending", ctypes.c_uint64),
                ("qpcFramePending", ctypes.c_uint64),
                ("cFramesDisplayed", ctypes.c_uint64),
                ("cFramesComplete", ctypes.c_uint64),
                ("cFramesPending", ctypes.c_uint64),
                ("cFramesAvailable", ctypes.c_uint64),
                ("cFramesDropped", ctypes.c_uint64),
                ("cFramesMissed", ctypes.c_uint64),
                ("cRefreshNextDisplayed", ctypes.c_uint64),
                ("cRefreshNextPresented", ctypes.c_uint64),
                ("cRefreshesDisplayed", ctypes.c_uint64),
                ("cRefreshesPresented", ctypes.c_uint64),
                ("cRefreshStarted", ctypes.c_uint64),
                ("cPixelsReceived", ctypes.c_uint64),
                ("cPixelsDrawn", ctypes.c_uint64),
                ("cBuffersEmpty", ctypes.c_uint64)]


class VSync:
    """Odczyt momentu odświeżenia ekranu z kompozytora Windows (DWM). Tylko odczyt – nic nie zmienia w systemie."""

    def __init__(self):
        self.ok = False
        if sys.platform != "win32":
            return
        try:
            self._dwm = ctypes.WinDLL("dwmapi")
            k32 = ctypes.WinDLL("kernel32")
            freq = ctypes.c_int64()
            k32.QueryPerformanceFrequency(ctypes.byref(freq))
            self._freq = float(freq.value)
            self._qpc = k32.QueryPerformanceCounter
            self._info = _DwmTimingInfo()
            self.ok = self._freq > 0 and self.read() is not None
        except Exception:
            self.ok = False

    def now(self) -> float:
        value = ctypes.c_int64()
        self._qpc(ctypes.byref(value))
        return value.value / self._freq

    def read(self):
        """(czas ostatniego odświeżenia w s, okres w s) albo None."""
        info = self._info
        ctypes.memset(ctypes.byref(info), 0, ctypes.sizeof(info))
        info.cbSize = ctypes.sizeof(info)
        try:
            if self._dwm.DwmGetCompositionTimingInfo(None, ctypes.byref(info)) != 0:
                return None
        except Exception:
            return None
        period = info.qpcRefreshPeriod / self._freq
        if not (1 / 400 < period < 1 / 20) or info.qpcVBlank == 0:
            return None
        return info.qpcVBlank / self._freq, period


class FrameClock(QObject):
    """Wywołuje `frame(dt, t)` raz na klatkę, równo z odświeżaniem ekranu (patrz opis modułu)."""
    frame = Signal(float, float)

    def __init__(self, parent=None, max_fps: float = 85.0, fallback_hz: float = 60.0):
        super().__init__(parent)
        self.max_fps = max_fps
        self.throttle_fps = None          # np. 30 kl./s, gdy okno jest w tle
        self.vsync = VSync()
        self.fallback_period = 1.0 / max(20.0, fallback_hz)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.timeout.connect(self._fire)
        self._last = None                 # czas wyświetlenia poprzedniej klatki
        self._running = False
        self.t = 0.0
        self.period = self.fallback_period
        self.stats = []                   # czasy rysowania (ostatnie klatki) – do pomiarów

    def now(self) -> float:
        return self.vsync.now() if self.vsync.ok else time.perf_counter()

    @property
    def running(self) -> bool:
        return self._running

    def set_fallback_hz(self, hz: float) -> None:
        if hz and hz > 20:
            self.fallback_period = 1.0 / hz

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._last = None
        self._timer.start(0)

    def stop(self) -> None:
        self._running = False
        self._timer.stop()

    def _divisor(self, period: float) -> int:
        fps_cap = self.throttle_fps or self.max_fps
        return max(1, math.ceil((1.0 / period) / fps_cap - 1e-6))

    def _fire(self) -> None:
        if not self._running:
            return
        now = self.now()
        timing = self.vsync.read() if self.vsync.ok else None
        if timing:
            vblank, period = timing
            last_vblank = vblank + math.floor((now - vblank) / period) * period
            shown = last_vblank + period                     # klatka pojawi się przy następnym odświeżeniu
        else:
            period = self.fallback_period
            shown = now
            last_vblank = now
        self.period = period
        step = period * self._divisor(period)
        if self._last is None:
            dt = step
        else:
            dt = shown - self._last
            if not timing:                                   # bez DWM: krok wyrównany do okresu ekranu
                frames = max(1, round(dt / period))
                dt = frames * period
                shown = self._last + dt
        if dt < period * 0.5:                                # dwa wywołania w jednym odświeżeniu – czekamy
            self._schedule(last_vblank + period + 0.0012 - now)
            return
        self._last = shown
        self.t = shown
        started = time.perf_counter()
        self.frame.emit(min(dt, 0.1), shown)
        spent = time.perf_counter() - started
        self.stats.append(spent)
        if len(self.stats) > 240:
            del self.stats[:120]
        if not self._running:
            return
        # następna klatka: tuż po odświeżeniu, które poprzedza kolejną klatkę do pokazania
        target = last_vblank + step + 0.0012
        after = self.now()
        while target - after < 0.0005:
            target += period
        self._schedule(target - after)

    def _schedule(self, seconds: float) -> None:
        self._timer.start(max(0, int(seconds * 1000.0 + 0.5)))
