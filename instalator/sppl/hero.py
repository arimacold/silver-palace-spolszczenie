"""Mały detektyw – maskotka instalatora, rysowany wektorowo klatka po klatce (bez gotowych obrazków).

Chodzi po napisie z tytułem, zagląda przez lupę, notuje, popija herbatę, reaguje na pogodę i przyciski, szybuje na
parasolu na pasek postępu i idzie jego krawędzią za śladami, a po instalacji się żegna.

Ruch: scenki podają tylko docelową pozę (kąty rąk, pochylenie, przysiad…), a każda część ciała dogania ją wygładzeniem,
więc przejście między dowolnymi dwiema pozami jest płynne. Włosy, płaszcz i rondo mają własne sprężyny.
Kąty rąk: 0 = w dół, dodatnie = do przodu, π = w górę."""
from __future__ import annotations

import math
import random
from typing import Optional

from PySide6.QtCore import QLineF, QPointF, QRectF, Qt
from PySide6.QtGui import (QBrush, QColor, QFont, QFontMetricsF, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
                           QPolygonF, QRadialGradient)

from .anim import Spring, clamp, damp, ease_out, ease_out_back, lerp, noise, smoother, window

TAU, PI = math.tau, math.pi
INK = QColor(30, 22, 48)
SCALE = 0.98

LOOKS = {
    "she": dict(hair="#6b4636", hair_light="#a87356", coat="#2c3f70", coat_dark="#1c294f", lining="#c5324c",
                vest="#f3efe6", scarf="#d53a54", legs="#23233c", boots="#4a2b28", hat="#26375f", band="#d53a54",
                eye="#3f7fc4", skin="#ffe6d6", brolly="#c5324c"),
    "he": dict(hair="#2b2a3b", hair_light="#565674", coat="#6b4a3a", coat_dark="#49312a", lining="#2f6f78",
               vest="#efe7d8", scarf="#2f7f88", legs="#2b2b36", boots="#3a251f", hat="#6b4a3a", band="#2f7f88",
               eye="#8a5a2c", skin="#fbdcc8", brolly="#2c5f78"),
}
# poza spoczynkowa; każda scenka nadpisuje tylko to, co zmienia
REST = dict(arm_n=0.42, elbow_n=0.55, arm_f=0.10, elbow_f=0.25, lean=0.0, crouch=0.0, head=0.0, sit=0.0, lift=0.0)

ACTS = {        # nazwa: czas trwania w sekundach
    "inspect": 4.2, "notes": 4.4, "watch": 3.0, "tea": 4.8, "paper": 6.0, "twirl": 1.8, "tip": 1.9, "nap": 8.0, "wave": 2.0,
    "point": 3.2, "thumbs": 2.0, "crossed": 2.8, "shrug": 2.2, "cheer": 2.4, "pat": 1.8, "startle": 0.9, "huff": 4.2,
    "sad": 2.8, "love": 2.6, "catch": 3.0, "hold_hat": 2.6, "look": 2.4, "flag": 2.8, "hop": 1.0, "card": 0.8, "tickle": 1.6}
IDLE_ACTS = ("inspect", "notes", "watch", "tea", "paper", "twirl", "tip", "nap", "look")

LINES = {
    "hello": ("Witaj w Silvernii!", "Mamy nową sprawę!", "Dobrze Cię widzieć!"),
    "head": ("Miło mi!", "Tylko nie pognieć kapelusza!", "Hihi!"),
    "body": ("Halo, tu się pracuje!", "Szukasz poszlak?", "To mój najlepszy płaszcz!"),
    "legs": ("Hop!", "Uważaj na buty!", "Świeżo wypastowane!"),
    "grumpy": ("Ej, wystarczy!", "Jestem detektywem, nie przyciskiem!"),
    "huff": ("Foch!", "Bez komentarza.", "Hmpf!"),
    "forgive": ("No dobrze, zgoda.", "Sprawa umorzona."),
    "nap": ("Co? Nie śpię!", "To była… obserwacja."),
    "away": ("Poszlaka?", "Tam coś jest!", "Hmm, ciekawe…", "Notuję!"),
    "bar": ("Trop jest świeży!", "Nie teraz, śledzę!", "Już prawie!"),
    "celebrate": ("Sprawa rozwiązana!", "Udało się!"),
    "inspect": ("Hmm…", "Ślad!", "Elementarne!", "", ""), "tea": ("Chwila na herbatę.", "", ""),
    "notes": ("Zapisuję…", "", ""), "watch": ("Punktualnie!", "", ""), "paper": ("Co piszą w „Kurierze”?", "", ""),
    "hint": ("Psst, możesz mnie kliknąć!",),
}
# Reakcje na przyciski okna: nazwa -> (scenka, słowa)
WINDOW_REACTIONS = {
    "she": ("tip", "Do usług!"), "he": ("tip", "Do usług!"), "full": ("flag", "Całe miasto po polsku!"),
    "dialogs": ("thumbs", "Fabuła po polsku!"), "auto": ("thumbs", "Zdajmy się na los!"),
    "clear": ("tip", "Od razu lepiej!"), "wind": ("hold_hat", "Trzymaj kapelusz!"), "rain": ("", "Dobrze, że mam parasol."),
    "storm": ("startle", "Pogoda jak z kryminału!"), "snow": ("catch", "Śnieg!"), "fog": ("look", "Nic nie widać…"),
    "aurora": ("look", "Jaka piękna zorza!"), "folder": ("inspect", "Zaglądamy do akt?"),
    "browse": ("inspect", "Poszukajmy gry."), "guide": ("notes", "Tu jest wszystko opisane!"),
    "coffee": ("love", "Ooo, kawa!"), "logs": ("notes", "Akta sprawy, proszę."), "notes": ("paper", "Świeże wiadomości!"),
    "layout": ("hop", "Hop! Przemeblowanie."), "have": ("thumbs", "Już wszystko masz!"),
    "game_on": ("crossed", "Najpierw zamknij grę!"), "installer": ("thumbs", "Nowy instalator? Świetnie!"),
    "cancel": ("", "Dobrze, zawracam!"), "removed": ("sad", "Szkoda… Będę tu czekać."),
}
NOTICE_ACTS = {"update": "point", "current": "thumbs", "running": "crossed", "error": "shrug"}
CONFETTI = ("#ffffff", "#e23b57", "#ffffff", "#e23b57", "#ffd98a")


def mixc(a: QColor, b: QColor, u: float) -> QColor:
    return QColor(int(lerp(a.red(), b.red(), u)), int(lerp(a.green(), b.green(), u)), int(lerp(a.blue(), b.blue(), u)))


def curve(start, *parts) -> QPainterPath:
    """Skrót: punkt startowy i odcinki (2 liczby = linia, 4 = łuk kwadratowy, 6 = krzywa sześcienna)."""
    path = QPainterPath(QPointF(*start))
    for q in parts:
        if len(q) == 2:
            path.lineTo(*q)
        elif len(q) == 4:
            path.quadTo(*q)
        else:
            path.cubicTo(*q)
    return path


class Detective:
    PATIENCE = 5.0

    def __init__(self):
        self.t = 0.0
        self.x = self.y = 0.0
        self.placed = False
        self.rails: dict = {}
        self.rail = "title"
        self.mode = "patrol"            # patrol | bar | celebrate | farewell
        self.jump = None
        self.flight = None              # [x0, y0, x1, y1, t, czas, cel]
        self.progress = 0.0
        self.facing, self.face = 1, 1.0
        self.goal_x: Optional[float] = None
        self.walk = 0.0                 # faza kroku
        self.pace = 0.0                 # 0 = stoi, 1 = idzie
        self.vy = self.air = 0.0        # podskok: prędkość i wysokość nad krawędzią
        self.idle_t = 2.0
        self.act: Optional[str] = None
        self.act_t = self.act_dur = 0.0
        self.recent: list = []
        self.pose = dict(REST)
        self.env: dict = {}
        self.look_at = None
        self.gaze = [0.0, 0.0]
        self.blink = 2.0
        self.brolly = 0.0               # 0 = zwinięty, 1 = otwarty parasol
        self.hair, self.cape, self.hat = Spring(0.0, 1.9, 0.32), Spring(0.0, 1.5, 0.38), Spring(0.0, 3.2, 0.3)
        self.last = (0.0, 0.0)
        self.fx: list = []              # [x, y, vx, vy, wiek, czas, rodzaj, kolor, obrót, prędkość obrotu]
        self.prints: list = []          # ślady na pasku: [x, y, wiek, strona]
        self.step_mark = 0.0
        self.bubble_text, self.bubble_left, self.bubble_a = "", 0.0, 0.0
        self.notices: dict = {}
        self.point_target = None
        self.temper, self.pokes = 0.0, 0
        self.hint_in = 28.0
        self.fired: set = set()
        self.entering = self.greet = False
        self.fw = None                  # pożegnanie: [czas, cały czas, chwila rzutu wizytówką]
        self.card = None                # lecąca wizytówka: [x0, y0, x1, y1, wiek]
        self.head_at = (0.0, 0.0)
        self.hand_at = (0.0, 0.0)
        self._look = "she"
        self._bags: dict = {}
        self._sprites = None
        self._font = None

    # ================================================================== sterowanie z okna
    @property
    def look(self) -> str:
        return self._look

    @look.setter
    def look(self, value: str) -> None:
        if value in LOOKS and value != self._look:
            self._look = value
            if self.placed:
                self._sparkle(16)

    @property
    def grounded(self) -> bool:
        return self.flight is None and self.air <= 0.01

    def set_rails(self, rails: dict) -> None:
        self.rails = rails
        if "title" not in rails:
            return
        if not self.placed:
            x0, x1, y = rails["title"]
            self.x, self.y, self.placed = lerp(x0, x1, 0.24), y, True
            self.rail, self.flight, self.air, self.vy = "title", None, 0.0, 0.0
            if self.entering:
                self._enter()
        elif self.flight is None:
            self.y = rails[self.rail][2]

    def set_mode(self, mode: str) -> None:
        if mode == self.mode:
            return
        self.mode = mode
        self._stop()
        self.fw = None if mode != "farewell" else self.fw
        self.goal_x = None
        if mode == "bar":
            x0, _x1, _y = self.rails.get("bar", (self.x, 0, 0))
            self._fly("bar", x0 + 8)
        elif mode == "patrol" and self.rail != "title":
            self._fly_home()
        elif mode == "celebrate":
            self.fired = set()
            self.line("celebrate", 2.6)

    def set_progress(self, value: float) -> None:
        self.progress = clamp(value)

    def fly_in(self) -> None:
        """Początek: detektyw nadlatuje na parasolu zza krawędzi okna i ląduje na tytule."""
        self.entering = self.greet = True
        if self.placed:
            self._enter()

    def _enter(self) -> None:
        self.entering = False
        x0, x1, y = self.rails["title"]
        self.x, self.y = x0 - 170.0, y - 130.0
        self._fly("title", lerp(x0, x1, 0.32), 2.3)

    def _fly(self, rail: str, x: float, seconds: Optional[float] = None) -> None:
        if rail not in self.rails:
            return
        y = self.rails[rail][2]
        if seconds is None:
            seconds = clamp(math.hypot(x - self.x, y - self.y) / 330.0, 0.7, 2.2)
        self._stop()
        self.air = self.vy = 0.0
        self.flight = [self.x, self.y, x, y, 0.0, seconds, rail]
        if abs(x - self.x) > 4:
            self.facing = 1 if x > self.x else -1

    def _fly_home(self) -> None:
        if "title" in self.rails:
            x0, x1, _y = self.rails["title"]
            self._fly("title", clamp(self.x, lerp(x0, x1, 0.2), lerp(x0, x1, 0.8)))

    def startle(self) -> None:
        """Piorun."""
        if self.mode == "patrol" and self.grounded and self.act not in ("huff", "nap"):
            self._start("startle")
            self.vy = 120.0

    def start_farewell(self, total: float = 10.0) -> None:
        self.mode = "farewell"
        self._stop()
        self.fired = set()
        self.fw = [0.0, float(total), None]
        if self.rail != "title" or self.flight is not None:
            self._fly_home()

    def strike(self) -> None:
        """Koniec odliczania: wizytówka leci w krzyżyk okna."""
        if self.mode == "farewell" and self.fw and self.fw[2] is None:
            self.fw[2] = 0.0
            self._start("card")
            corner = self.rails.get("corner")
            if corner:
                self.facing = 1 if corner[0] > self.x else -1
                self.card = [self.x + 14 * self.facing, self.y - 44, corner[0], corner[1], 0.0]

    def cancel_farewell(self) -> None:
        if self.mode == "farewell" and self.fw and self.fw[2] is None:
            self.fw = None
            self.mode = "patrol"
            self._start("cheer")
            self.say("Zostaję na służbie!", 2.4)

    def say(self, text: str, seconds: float = 2.4) -> None:
        if text:
            if text != self.bubble_text:
                self.bubble_a = min(self.bubble_a, 0.35)
            self.bubble_text, self.bubble_left = text, seconds

    def line(self, key: str, seconds: float = 2.0) -> None:
        """Losowa kwestia bez powtórek, dopóki nie padną wszystkie z danego tematu."""
        bag = self._bags.get(key)
        if not bag:
            bag = self._bags[key] = random.sample(LINES[key], len(LINES[key]))
        self.say(bag.pop(), seconds)

    def notice(self, kind: str, target=None, text: str = "", topic: str = "status") -> None:
        """Reakcja na stan instalatora. Nowsza wiadomość zastępuje czekającą o tym samym temacie."""
        self.notices[topic] = (NOTICE_ACTS.get(kind, "look"), target, text)

    def react(self, name: str) -> None:
        act, text = WINDOW_REACTIONS[name]
        if self.act == "huff" and name != "coffee":
            self.line("huff")
            return
        if name == "coffee":
            self.temper = 0.0
        if self.mode != "patrol" or not self.grounded:
            if name == "cancel":
                self.say(text)
            elif self.mode != "farewell":
                self.notices["react"] = (act, None, text)
            return
        self._stop()
        self.goal_x = None
        if act:
            self._start(act)
        if act == "hop":
            self.vy = 150.0
        self.say(text)

    # ================================================================== kliknięcia
    def part_at(self, x: float, y: float) -> Optional[str]:
        if not self.placed:
            return None
        dx, dy = x - self.x, y - (self.y - self.air)
        if math.hypot(x - self.head_at[0], y - self.head_at[1]) < 21 * SCALE:
            return "head"
        if abs(dx) < 17 * SCALE and -50 * SCALE < dy <= 3:
            return "legs" if dy > -20 * SCALE else "body"
        return None

    def poke_at(self, x: float, y: float) -> bool:
        part = self.part_at(x, y)
        if part is None:
            return False
        self.pokes += 1
        self.hint_in = math.inf
        if self.mode != "patrol" or not self.grounded:
            self._sparkle(8, (x, y))
            self.line("celebrate" if self.mode == "celebrate" else "bar")
            return True
        self.goal_x = None
        if self.act == "huff":
            if part == "head":
                self.temper = 0.0
                self._start("pat")
                self._hearts(4)
                self.line("forgive")
            else:
                self.line("huff")
                self._emit(3, "steam", self.head_at, 22, 0.8)
            return True
        self.temper = max(0.0, self.temper - 1) if part == "head" else self.temper + 1
        if self.temper >= self.PATIENCE:
            self._start("huff")
            self.facing = -1 if x > self.x else 1
            self.line("huff")
            return True
        if self.act == "nap":
            self._start("startle")
            self.vy = 120.0
            self.line("nap")
            return True
        self._start({"head": "pat", "body": "tickle", "legs": "hop"}[part])
        if part == "head":
            self._hearts(1)
        elif part == "legs":
            self.vy = 150.0
        self.hat.kick(2.2)
        self.line("grumpy" if self.temper > self.PATIENCE * 0.6 else part)
        return True

    def glance(self, x: float) -> None:
        if self.mode == "patrol" and self.grounded and self.act is None and abs(x - self.x) > 10:
            self.goal_x = None
            self.idle_t = max(self.idle_t, 1.0)
            self.facing = 1 if x > self.x else -1

    def click_away(self, x: float, y: float) -> None:
        """Kliknięcie w tło: detektyw sięga po lupę i patrzy w tę stronę."""
        if self.mode != "patrol" or not self.grounded or self.act in ("huff", "nap", "point", "sad"):
            return
        self.glance(x)
        self._emit(5, "spark", (x, y), 60, 0.6)
        if self.act != "inspect":
            self._start("inspect")
            self.act_dur = 1.8
            if random.random() < 0.45:
                self.line("away")

    # ================================================================== scenki
    def _start(self, name: str) -> None:
        self.act, self.act_t, self.act_dur = name, 0.0, ACTS[name]
        self.fired = set()

    def _stop(self) -> None:
        self.act = None
        self.point_target = None

    def _once(self, key: str, at: float, now: float) -> bool:
        if key not in self.fired and now >= at:
            self.fired.add(key)
            return True
        return False

    def _pick_act(self) -> str:
        env = self.env
        pool = [a for a in IDLE_ACTS if a not in self.recent[-4:]]
        if env.get("snow", 0) > 0.5:
            pool += ["catch", "catch"]
        if env.get("wind", 0) > 0.6:
            pool += ["hold_hat"] * 3
        if env.get("aurora", 0) > 0.4:
            pool += ["look"] * 3
        if env.get("rain", 0) > 0.3:                 # pod parasolem jedna ręka jest zajęta
            pool = ["watch", "look", "wave"]
        return random.choice(pool)

    # ================================================================== klatka
    def update(self, dt: float) -> None:
        if not self.placed or dt <= 0:
            return
        self.t += dt
        x_before, y_before = self.x, self.y - self.air
        if self.flight is not None:
            self._step_flight(dt)
        elif self.mode == "patrol":
            self._step_patrol(dt)
        elif self.mode == "bar":
            self._step_bar(dt)
        elif self.mode == "celebrate":
            self._step_celebrate(dt)
        else:
            self._step_farewell(dt)
        if self.act is not None:
            self.act_t += dt
            self._act_events()
            if self.act_t >= self.act_dur:
                self._stop()
                self.idle_t = random.uniform(0.8, 2.4)
        if self.vy or self.air > 0:                 # podskok
            self.air += self.vy * dt
            self.vy -= 560.0 * dt
            if self.air <= 0:
                self.air = self.vy = 0.0
                self.hat.kick(1.6)
        self.temper = max(0.0, self.temper - 0.4 * dt)
        self.face = damp(self.face, float(self.facing), 13.0, dt)
        rain = self.env.get("rain", 0) > 0.25
        want = 1.0 if self.flight is not None or (rain and self.act not in ("huff", "nap", "paper", "flag")) else 0.0
        self.brolly = damp(self.brolly, want, 7.0, dt)
        target = self._target_pose()
        for key, value in target.items():
            self.pose[key] = damp(self.pose[key], value, 11.0, dt)
        # bezwładność włosów, płaszcza i kapelusza
        vx, vy = (self.x - x_before) / dt, (self.y - self.air - y_before) / dt
        gust = self.env.get("wind", 0) * (0.5 + 0.5 * noise(self.t * 1.7, 3))
        self.hair.update(clamp(-vx * self.facing * 0.0045 - gust * 0.5 * self.facing, -1.1, 1.1), dt)
        self.cape.update(clamp(-vx * self.facing * 0.0055 - gust * 0.7 * self.facing + max(0.0, vy) * 0.002, -1.3, 1.3), dt)
        self.hat.update(clamp(vy * 0.001, -0.3, 0.3), dt)
        self.blink -= dt
        if self.blink < -0.13:
            self.blink = random.uniform(1.6, 5.0)
        gx = gy = 0.0
        if self.look_at is not None:
            dx, dy = self.look_at[0] - self.head_at[0], self.look_at[1] - self.head_at[1]
            far = max(40.0, math.hypot(dx, dy))
            gx, gy = dx / far * self.facing, dy / far
        self.gaze[0], self.gaze[1] = damp(self.gaze[0], gx, 8, dt), damp(self.gaze[1], gy, 8, dt)
        self.bubble_left -= dt
        self.bubble_a = damp(self.bubble_a, 1.0 if self.bubble_left > 0 else 0.0, 12.0, dt)
        self._step_fx(dt)

    def _step_flight(self, dt: float) -> None:
        f = self.flight
        f[4] += dt
        u = clamp(f[4] / f[5])
        e = smoother(u)
        lift = 34.0 + 0.10 * abs(f[2] - f[0])
        self.x = lerp(f[0], f[2], e) + math.sin(u * PI * 3) * 5 * (1 - u)
        self.y = lerp(f[1], f[3], e) - math.sin(PI * u) * lift
        self.pace = damp(self.pace, 0.0, 8, dt)
        if u >= 1.0:
            self.x, self.y, self.rail, self.flight = f[2], f[3], f[6], None
            self.hat.kick(2.0)
            self.pose["crouch"] = 5.0
            if self.greet and self.rail == "title":
                self.greet = False
                self._start("tip")
                self.line("hello", 2.8)

    def _walk_to(self, x: float, speed: float, dt: float) -> bool:
        gap = x - self.x
        if abs(gap) < 1.5:
            self.pace = damp(self.pace, 0.0, 10, dt)
            return True
        self.facing = 1 if gap > 0 else -1
        move = min(abs(gap), speed * dt)
        self.x += math.copysign(move, gap)
        self.walk += move / 15.0 * PI
        self.pace = damp(self.pace, 1.0, 9, dt)
        return False

    def _step_patrol(self, dt: float) -> None:
        if self.rail != "title":
            self._fly_home()
            return
        x0, x1, _y = self.rails["title"]
        if self.act not in (None, "huff", "point") or not self.notices:
            pass
        else:
            topic = next(iter(self.notices))
            act, target, text = self.notices.pop(topic)
            self.goal_x = None
            if act:
                self._start(act)
            self.point_target = target
            if target is not None:
                self.facing = 1 if target[0] >= self.x else -1
            self.say(text, 3.0)
        if self.act is not None:
            self.pace = damp(self.pace, 0.0, 10, dt)
            return
        self.hint_in -= dt
        if self.hint_in <= 0:
            self.hint_in = math.inf
            self._start("wave")
            self.line("hint", 3.2)
            return
        if self.goal_x is not None:
            if self._walk_to(clamp(self.goal_x, x0, x1), 46.0, dt):
                self.goal_x, self.idle_t = None, random.uniform(0.6, 1.8)
            return
        self.pace = damp(self.pace, 0.0, 10, dt)
        self.x = clamp(self.x, x0, x1)
        self.idle_t -= dt
        if self.idle_t <= 0:
            if random.random() < 0.45:
                self.goal_x = random.uniform(x0, x1)
            else:
                act = self._pick_act()
                self.recent.append(act)
                self._start(act)
                if act in LINES:
                    self.line(act)

    def _step_bar(self, dt: float) -> None:
        """Idzie po krawędzi paska za postępem i zostawia ślady."""
        if self.rail != "bar":
            self._fly("bar", self.rails["bar"][0] + 8)
            return
        x0, x1, y = self.rails["bar"]
        goal = x0 + (x1 - x0) * self.progress
        before = self.x
        if self._walk_to(max(goal, x0 + 6), 40.0 + abs(goal - self.x) * 2.2, dt):
            self.facing = 1
        self.step_mark += abs(self.x - before)
        if self.step_mark > 11:
            self.step_mark = 0.0
            self.prints.append([self.x - 5 * self.facing, y, 0.0, len(self.prints) % 2])
            del self.prints[:-40]

    def _step_celebrate(self, dt: float) -> None:
        rail = self.rails.get(self.rail)
        if rail and self.act is None and self.rail == "bar" and not self._walk_to((rail[0] + rail[1]) / 2, 300.0, dt):
            return                                      # najpierw wbiega na środek paska
        self.pace = damp(self.pace, 0.0, 10, dt)
        if self.act is None:
            self._start("cheer")
        if self._once(f"c{int(self.t * 1.6)}", 0, 1):
            self._confetti(12)

    def _step_farewell(self, dt: float) -> None:
        self.pace = damp(self.pace, 0.0, 10, dt)
        if self.fw is None:
            return
        self.fw[0] += dt
        now, total, thrown = self.fw
        if thrown is None:
            if "a" not in self.fired_fw and self.act is None:
                self.fired_fw.add("a")
                self._start("tip")
                self.say("Dziękuję, detektywie!", 3.0)
            elif now > 4.0 and "b" not in self.fired_fw and self.act is None:
                self.fired_fw.add("b")
                self._start("wave")
                self.say("Miłej gry w Silvernii!", 3.0)
            elif now > total - 3.0 and "c" not in self.fired_fw and self.act is None:
                self.fired_fw.add("c")
                self._start("watch")
                self.say("Czas na mnie…", 2.6)

    @property
    def fired_fw(self) -> set:
        if not hasattr(self, "_fired_fw") or self.fw is None or self.fw[0] < 0.05:
            self._fired_fw = set()
        return self._fired_fw

    def _act_events(self) -> None:
        a, now = self.act, self.act_t
        if a == "cheer":
            for k, at in enumerate((0.1, 0.85, 1.6)):
                if self._once(f"j{k}", at, now) and self.air <= 0:
                    self.vy = 165.0
                    self._confetti(8)
        elif a == "nap":
            for k in range(6):
                if self._once(f"z{k}", 1.0 + k * 1.15, now):
                    self.fx.append([self.head_at[0] + 8 * self.facing, self.head_at[1] - 12, 7.0 * self.facing, -13.0, 0.0,
                                    1.8, "zzz", QColor("white"), 0.0, 0.0])
        elif a == "tea":
            for k in range(8):
                if self._once(f"s{k}", 0.6 + k * 0.45, now):
                    self._emit(1, "steam", (self.hand_at[0] + 3 * self.facing, self.hand_at[1] - 9), 6, 1.1)
        elif a == "love":
            for k in range(5):
                if self._once(f"h{k}", 0.3 + k * 0.35, now):
                    self._hearts(1)
        elif a == "inspect" and self._once("g", 1.1, now):
            self._emit(3, "spark", self.hand_at, 30, 0.5)
        elif a == "flag" and self._once("f", 0.4, now):
            self._confetti(10)
        elif a == "sad":
            for k, at in enumerate((0.7, 1.6)):
                if self._once(f"d{k}", at, now):
                    self.fx.append([self.head_at[0] + 8 * self.facing, self.head_at[1] + 3, 3.0 * self.facing, 8.0, 0.0, 0.6,
                                    "drop", QColor("#bfe4ff"), 0.0, 0.0])
        elif a == "huff":
            for k, at in enumerate((0.3, 1.6, 2.9)):
                if self._once(f"p{k}", at, now):
                    self._emit(3, "steam", self.head_at, 22, 0.8)

    # ================================================================== pozy
    def _target_pose(self) -> dict:
        q, t = dict(REST), self.t
        breath = math.sin(t * 2.1)
        q["crouch"] = 0.5 + 0.5 * breath
        q["elbow_n"] += 0.03 * breath
        swing = math.sin(self.walk) * self.pace
        q["arm_n"] = lerp(q["arm_n"], 0.35 - 0.35 * swing, self.pace)
        q["arm_f"] += 0.55 * swing
        q["lean"] = 0.05 * self.pace
        if self.flight is not None:
            q.update(arm_n=2.55, elbow_n=0.05, arm_f=0.5 + 0.2 * math.sin(t * 3), elbow_f=0.4, lean=0.10, head=-0.08)
            return q
        if self.mode == "bar":
            q.update(arm_n=1.15, elbow_n=0.45, arm_f=-0.45, elbow_f=0.9, lean=0.20, crouch=2.4 + 0.8 * math.sin(self.walk * 2),
                     head=0.10)
            return q
        if self.brolly > 0.5:
            q.update(arm_n=1.05, elbow_n=1.55)
        a, u = self.act, clamp(self.act_t / self.act_dur) if self.act_dur else 0.0
        if a is None:
            return q
        k = window(u, 0.04, 0.88, 0.05)
        want: dict = {}
        if a == "inspect":
            want = dict(arm_n=1.55 + 0.12 * math.sin(t * 1.9), elbow_n=0.75, lean=0.17, head=0.10, crouch=2.0, arm_f=-0.4, elbow_f=1.0)
        elif a in ("notes", "paper"):
            write = 0.10 * math.sin(t * 17) if a == "notes" and int(t * 1.4) % 3 else 0.0
            want = dict(arm_n=0.75 + write, elbow_n=1.35 + write, arm_f=0.85, elbow_f=1.15, head=0.16 if a == "notes" else 0.05)
        elif a == "watch":
            want = dict(arm_n=0.55, elbow_n=1.75, head=0.20)
        elif a == "tea":
            sip = window(u, 0.42, 0.62, 0.07)
            want = dict(arm_n=lerp(0.55, 1.10, sip), elbow_n=lerp(1.45, 1.95, sip), head=-0.16 * sip)
        elif a == "twirl":
            want = dict(arm_n=1.45, elbow_n=0.25, lean=-0.05)
        elif a == "tip":
            want = dict(arm_n=2.70, elbow_n=0.30, lean=0.16, head=0.20)
        elif a == "nap":
            want = dict(sit=1.0, head=0.34 + 0.05 * math.sin(t * 1.6), arm_n=0.55, elbow_n=0.9, arm_f=0.45, elbow_f=0.9)
        elif a == "wave":
            want = dict(arm_n=2.30, elbow_n=0.18 + 0.42 * math.sin(t * 11), head=-0.06)
        elif a == "point":
            angle = 1.75
            if self.point_target is not None:
                dx = abs(self.point_target[0] - self.x)
                angle = clamp(math.atan2(dx, self.point_target[1] - (self.y - 44)), 0.25, 2.8)
            want = dict(arm_n=angle + 0.05 * math.sin(t * 6), elbow_n=0.0, lean=0.07, arm_f=-0.45, elbow_f=1.5)
        elif a == "thumbs":
            want = dict(arm_n=1.05, elbow_n=1.05, head=-0.07, lean=-0.03)
        elif a == "crossed":
            want = dict(arm_n=-0.15, elbow_n=2.05, arm_f=-0.25, elbow_f=2.05, head=0.02)
        elif a == "shrug":
            want = dict(arm_n=0.75, elbow_n=1.45, arm_f=-0.75, elbow_f=-1.45, head=0.12 * math.sin(t * 4), crouch=1.0)
        elif a in ("cheer", "flag"):
            want = dict(arm_n=2.50 + 0.12 * math.sin(t * 12), elbow_n=0.1, arm_f=-2.35 if a == "cheer" else -0.4,
                        elbow_f=-0.2 if a == "cheer" else 1.3, head=-0.10)
        elif a == "pat":
            want = dict(crouch=3.2 + 1.1 * math.sin(t * 8), head=0.13 + 0.09 * math.sin(t * 8), arm_n=0.6, elbow_n=1.5)
        elif a == "tickle":
            want = dict(arm_n=0.35, elbow_n=2.0, arm_f=0.2, elbow_f=1.9, lean=0.07 * math.sin(t * 22), crouch=2.2)
        elif a == "startle":
            want = dict(arm_n=2.3, elbow_n=0.1, arm_f=-1.9, elbow_f=-0.5, head=-0.14)
        elif a == "huff":
            want = dict(arm_n=-0.15, elbow_n=2.05, arm_f=-0.25, elbow_f=2.05, head=-0.20,
                        crouch=1.2 * max(0.0, math.sin(t * 7)))
        elif a == "sad":
            want = dict(head=0.36, arm_n=0.05, elbow_n=0.1, arm_f=0.02, elbow_f=0.1, crouch=2.2, lean=0.08)
        elif a == "love":
            want = dict(arm_n=0.55, elbow_n=2.0, arm_f=0.4, elbow_f=1.95, head=0.08 * math.sin(t * 4), crouch=1.5)
        elif a == "catch":
            want = dict(arm_n=1.55, elbow_n=0.35, head=-0.20, lean=0.04)
        elif a == "hold_hat":
            want = dict(arm_n=2.55, elbow_n=0.55, lean=0.12, head=0.14, crouch=1.6)
        elif a == "look":
            want = dict(arm_n=2.12, elbow_n=1.25, head=-0.10, lean=0.06)
        elif a == "card":
            want = dict(arm_n=lerp(2.4, 1.6, smoother(u * 4)), elbow_n=lerp(0.3, 0.0, smoother(u * 4)), lean=0.16)
        elif a == "hop":
            want = dict(arm_n=1.4, elbow_n=0.5, arm_f=-1.2, elbow_f=-0.4)
        for key, value in want.items():
            q[key] = lerp(q[key], value, k)
        return q

    def _expression(self) -> tuple:
        a = self.act
        eyes, mouth = {
            "tip": ("open", "smile"), "nap": ("closed", "o"), "wave": ("happy", "open"), "thumbs": ("wink", "grin"),
            "crossed": ("angry", "flat"), "shrug": ("open", "flat"), "cheer": ("happy", "open"), "flag": ("happy", "open"),
            "pat": ("happy", "smile"), "tickle": ("happy", "open"), "startle": ("wide", "o"), "huff": ("closed", "pout"),
            "sad": ("sad", "pout"), "love": ("happy", "smile"), "catch": ("open", "open"), "hop": ("wide", "smile"),
            "hold_hat": ("squint", "flat"), "card": ("wink", "grin"), "point": ("open", "open"), "look": ("open", "smile"),
            "watch": ("open", "flat"), "inspect": ("squint", "flat"), "tea": ("open", "smile"),
        }.get(a, ("open", "smile"))
        if self.mode == "bar":
            eyes, mouth = "squint", "flat"
        if a == "tea" and 0.4 < self.act_t / self.act_dur < 0.65:
            eyes = "closed"
        if eyes in ("open", "wide", "squint") and self.blink < 0:
            eyes = "closed"
        if self.bubble_left > 0 and mouth in ("smile", "flat") and math.sin(self.t * 19) > 0.1 and self.bubble_a > 0.5 \
                and self.bubble_left > 0.9:
            mouth = "open"
        return eyes, mouth

    # ================================================================== efekty
    def _emit(self, count: int, kind: str, at, speed: float, life: float, color: QColor = None) -> None:
        for _ in range(count):
            ang = random.uniform(0, TAU)
            v = speed * random.uniform(0.3, 1.0)
            up = 14.0 if kind == "steam" else 0.0
            self.fx.append([at[0] + random.uniform(-3, 3), at[1] + random.uniform(-3, 3), math.cos(ang) * v,
                            math.sin(ang) * v - up, 0.0, life * random.uniform(0.7, 1.2), kind, color or QColor("#fff4cf"),
                            random.uniform(0, 360), random.uniform(-300, 300)])

    def _sparkle(self, count: int, at=None) -> None:
        self._emit(count, "spark", at or (self.x, self.y - 45), 80, 0.8)

    def _hearts(self, count: int) -> None:
        for _ in range(count):
            self.fx.append([self.head_at[0] + random.uniform(-20, 20), self.head_at[1] - random.uniform(2, 12),
                            random.uniform(-6, 6), random.uniform(-26, -16), 0.0, 1.2, "heart", QColor("#ff5c7c"), 0.0, 0.0])

    def _confetti(self, count: int) -> None:
        for _ in range(count):
            self.fx.append([self.x + random.uniform(-8, 8), self.y - 70, random.uniform(-85, 85), random.uniform(-165, -60), 0.0,
                            random.uniform(1.2, 2.0), "confetti", QColor(random.choice(CONFETTI)), random.uniform(0, 360),
                            random.uniform(-500, 500)])

    def _step_fx(self, dt: float) -> None:
        for f in self.fx:
            f[0] += f[2] * dt
            f[1] += f[3] * dt
            f[4] += dt
            f[8] += f[9] * dt
            if f[6] in ("confetti", "drop"):
                f[3] += 190.0 * dt
                f[2] *= 1 - 0.9 * dt
            elif f[6] == "spark":
                f[2] *= 1 - 2.5 * dt
                f[3] *= 1 - 2.5 * dt
        self.fx = [f for f in self.fx if f[4] < f[5]][-160:]
        for s in self.prints:
            s[2] += dt
        self.prints = [s for s in self.prints if s[2] < 3.6]
        if self.card is not None:
            self.card[4] += dt
            if self.card[4] > 0.34:
                self._emit(14, "spark", self.card[2:4], 120, 0.7)
                self.card = None

    # ================================================================== rysowanie
    def draw(self, p: QPainter, mood) -> None:
        if not self.placed:
            return
        colors = {key: QColor(value) for key, value in LOOKS[self._look].items()}
        self._draw_prints(p)
        x, y = self.x, self.y - self.air
        # miękka poświata odcina postać od nocnego nieba
        glow = QRadialGradient(QPointF(x, y - 44), 74)
        tint = mood.color("accent2", 0.20 + 0.14 * mood.darkness())
        glow.setColorAt(0.0, tint)
        glow.setColorAt(1.0, QColor(tint.red(), tint.green(), tint.blue(), 0))
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(glow))
        p.drawEllipse(QPointF(x, y - 44), 74, 74)
        if self.flight is None:
            k = clamp(1 - self.air / 60)
            p.setBrush(QColor(12, 8, 26, int(80 * k)))
            p.drawEllipse(QPointF(x, self.y + 0.5), 15 * k, 2.6 * k)
        p.save()
        p.translate(x, y)
        face = self.face if abs(self.face) > 0.14 else math.copysign(0.14, self.face or 1.0)
        p.scale(face * SCALE, SCALE)
        self._draw_body(p, colors)
        p.restore()
        self._draw_fx(p)
        self._draw_bubble(p)

    def _to_world(self, x: float, y: float) -> tuple:
        return self.x + x * self.face * SCALE, self.y - self.air + y * SCALE

    def _draw_body(self, p: QPainter, c: dict) -> None:
        q = self.pose
        sit, crouch = q["sit"], q["crouch"] * 0.8
        hip = -23.0 + crouch + 17.0 * sit
        lean = q["lean"]
        chest = (math.sin(lean) * 23, hip - 23 * math.cos(lean))
        neck = (chest[0] + math.sin(lean) * 3, chest[1] - 2.5)
        head = (neck[0] + 1.5 + 5 * math.sin(q["head"] * 0.8 + lean), neck[1] - 13.5 + abs(q["head"]) * 2.5)
        outline = QPen(INK, 1.25, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)

        def arm(near: bool) -> tuple:
            a, e = (q["arm_n"], q["elbow_n"]) if near else (q["arm_f"], q["elbow_f"])
            a += lean * 0.4
            up = smoother((abs(a) - 1.75) / 0.5)                    # uniesiona ręka idzie obok twarzy, nie przed nią
            sx, sy, long = chest[0] + (-3.4 if near else 4.6), chest[1] + 3.2, 1.0 + 0.26 * up
            sx += 10.5 * up * (1 if near and a > 0 else 0)
            ex, ey = sx + 9.2 * long * math.sin(a), sy + 9.2 * long * math.cos(a)
            return (sx, sy), (ex, ey), (ex + 9.6 * long * math.sin(a + e), ey + 9.6 * long * math.cos(a + e)), a + e

        near, far = arm(True), arm(False)
        self.hand_at = self._to_world(*near[2])
        self.head_at = self._to_world(*head)
        self._draw_tail(p, c, head, outline)
        if self.brolly > 0.03 and (self.brolly > 0.5 or self.flight is not None):
            self._draw_brolly(p, c, near[2], outline)
        self._draw_cape(p, c, chest, hip - 11.0 * sit, outline)
        self._draw_arm(p, c, far, outline, shade=True)
        self._draw_legs(p, c, hip, sit, outline)
        # tułów: płaszcz z rozcięciem, kamizelka, pas
        flare, low = 9.4 + self.cape.value * 0.8, hip - 9.0 * sit
        coat = curve((chest[0] - 6.4, chest[1]), (chest[0] - 8.4, hip - 9, -flare, low + 7.5),
                     (-1, low + 10.5, flare * 0.9, low + 7.0), (chest[0] + 8.8, hip - 9, chest[0] + 6.4, chest[1]),
                     (chest[0], chest[1] - 3.4, chest[0] - 6.4, chest[1]))
        g = QLinearGradient(chest[0] - 9, 0, chest[0] + 9, 0)
        g.setColorAt(0.0, c["coat_dark"])
        g.setColorAt(0.65, c["coat"])
        g.setColorAt(1.0, mixc(c["coat"], QColor("white"), 0.16))
        p.setPen(outline)
        p.setBrush(QBrush(g))
        p.drawPath(coat)
        p.setPen(Qt.NoPen)
        p.setBrush(c["vest"])
        p.drawPath(curve((chest[0] + 1.4, chest[1] + 0.8), (chest[0] + 5.6, chest[1] + 0.8), (chest[0] + 6.0, hip - 8, chest[0] * 0.4 + 4.4, hip - 2),
                         (chest[0] * 0.4 + 2.0, hip - 2), (chest[0] + 1.4, chest[1] + 0.8)))
        p.setPen(QPen(QColor("#e9bd55"), 1.0))
        for k in range(3):
            p.drawPoint(QPointF(chest[0] + 3.7 - k * chest[0] * 0.15, chest[1] + 7 + k * 4.6))
        p.setPen(QPen(mixc(c["coat_dark"], INK, 0.4), 2.2))
        p.drawLine(QLineF(chest[0] * 0.5 - 8.0, hip - 4.6, chest[0] * 0.5 + 7.8, hip - 4.6))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#e9bd55"))
        p.drawRoundedRect(QRectF(chest[0] * 0.5 + 2.2, hip - 6.4, 3.6, 3.6), 0.8, 0.8)
        # pelerynka na ramionach i szalik
        p.setPen(outline)
        p.setBrush(mixc(c["coat"], QColor("white"), 0.07))
        p.drawPath(curve((neck[0] - 4, neck[1] + 1), (chest[0] - 9.6, chest[1] + 1, chest[0] - 10.2, chest[1] + 8.4),
                         (chest[0] - 4, chest[1] + 10.4, chest[0] + 0.6, chest[1] + 5.0),
                         (chest[0] + 5, chest[1] + 9, chest[0] + 9.4, chest[1] + 6.4), (chest[0] + 8.4, chest[1], neck[0] + 4, neck[1] + 1)))
        self._draw_head(p, c, head, outline)
        p.setPen(outline)
        p.setBrush(c["scarf"])
        fly = self.cape.value
        p.drawPath(curve((neck[0] - 3.5, neck[1] + 1.5), (neck[0] - 10 + fly * 9, neck[1] + 3, neck[0] - 14 + fly * 12, neck[1] + 9 - abs(fly) * 5),
                         (neck[0] - 9 + fly * 11, neck[1] + 10.5 - abs(fly) * 4), (neck[0] - 5, neck[1] + 6, neck[0] - 0.5, neck[1] + 4)))
        p.drawRoundedRect(QRectF(neck[0] - 5.8, neck[1] - 1.8, 11.6, 5.2), 2.6, 2.6)
        self._draw_prop(p, c, near, outline)
        self._draw_arm(p, c, near, outline, shade=False)

    def _draw_legs(self, p, c, hip, sit, outline) -> None:
        swing, lift = math.sin(self.walk) * self.pace, math.cos(self.walk) * self.pace
        air = 1.0 if self.flight is not None else clamp(self.air / 14)
        for side in (1, -1):                        # dalsza noga pierwsza
            s = swing * side
            hx = 2.4 * side + 0.5
            fx, fy = 3.2 * side + 9.5 * s, -max(0.0, lift * -side) * 5.0
            if air:
                fx = lerp(fx, 3.2 * side - 3.5 + 1.8 * math.sin(self.t * 4 + side), air)
                fy = lerp(fy, 1.0 if side > 0 else -3.0, air)
            if sit > 0.02:
                fx, fy = lerp(fx, 17.0 + 2 * side, sit), lerp(fy, -0.5, sit)
            kx, ky = (hx + fx) / 2 + 2.6 + 3 * sit, (hip + fy) / 2 - 2 - 6 * sit
            shade = side > 0
            leg = curve((hx, hip), (kx, ky, fx, fy - 5))
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(INK, 8.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawPath(leg)
            p.setPen(QPen(mixc(c["legs"], QColor("white"), 0.0 if shade else 0.10), 5.7, Qt.SolidLine, Qt.RoundCap))
            p.drawPath(leg)
            boot = curve((fx - 3.9, fy - 9.5), (fx - 3.8, fy), (fx + 7.4, fy), (fx + 7.8, fy - 4.2, fx + 3.4, fy - 4.8), (fx + 3.4, fy - 9.5),
                         (fx - 3.9, fy - 9.5))
            p.setPen(outline)
            p.setBrush(mixc(c["boots"], INK, 0.3 if shade else 0.0))
            p.drawPath(boot)
            p.setPen(QPen(mixc(c["boots"], QColor("white"), 0.35), 0.9))
            p.drawLine(QLineF(fx - 2.6, fy - 7.8, fx + 2.4, fy - 7.8))

    def _draw_cape(self, p, c, chest, hip, outline) -> None:
        """Tył płaszcza z czerwoną podszewką – faluje w ruchu i na wietrze."""
        sway = self.cape.value
        wave = 1.4 * math.sin(self.t * 3.2) * (0.4 + abs(sway))
        bx, by = -11.5 + sway * 17, hip + 13.0 - abs(sway) * 6
        back = curve((chest[0] + 3, chest[1] + 1), (chest[0] - 10, chest[1] + 7, bx - 2.5, by - 9, bx, by + wave),
                     (bx + 6, by + 3 - wave, bx + 10, by + 0.5), (4, hip + 5, chest[0] + 6, chest[1] + 9))
        p.setPen(outline)
        p.setBrush(c["lining"])
        p.drawPath(back)
        p.setPen(Qt.NoPen)
        p.setBrush(c["coat_dark"])
        p.drawPath(curve((chest[0] + 1, chest[1] + 1), (chest[0] - 9.4, chest[1] + 7, bx - 1.8, by - 9, bx + 0.6, by + wave - 0.7),
                         (bx + 3.6, by - 8, chest[0] - 2, chest[1] + 10, chest[0] + 2, chest[1] + 8)))

    def _draw_arm(self, p, c, points, outline, shade: bool) -> None:
        (sx, sy), (ex, ey), (hx, hy), _angle = points
        path = curve((sx, sy), (ex, ey, hx, hy))
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(INK, 7.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPath(path)
        p.setPen(QPen(c["coat_dark"] if shade else mixc(c["coat"], QColor("white"), 0.05), 5.3, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPath(path)
        ux, uy = hx - ex, hy - ey
        n = math.hypot(ux, uy) or 1.0
        p.setPen(QPen(c["vest"], 5.6, Qt.SolidLine, Qt.FlatCap))
        p.drawLine(QLineF(hx - ux / n * 1.4, hy - uy / n * 1.4, hx + ux / n * 0.4, hy + uy / n * 0.4))
        p.setPen(outline)
        p.setBrush(c["skin"])
        p.drawEllipse(QPointF(hx + ux / n * 1.8, hy + uy / n * 1.8), 2.9, 2.9)

    def _draw_tail(self, p, c, head, outline) -> None:
        """Włosy za głową: jej długie fale, jego krótki kark."""
        x, y = head
        s = self.hair.value
        p.setPen(outline)
        g = QLinearGradient(x, y - 10, x - 6, y + 28)
        g.setColorAt(0.0, c["hair"])
        g.setColorAt(1.0, c["hair_light"])
        p.setBrush(QBrush(g))
        if self._look == "she":
            w1, w2 = 1.6 * math.sin(self.t * 2.3), 1.6 * math.sin(self.t * 2.3 + 1.2)
            tx, ty = x - 13 + s * 19, y + 29 - abs(s) * 9
            p.drawPath(curve((x + 2, y - 8), (x - 17, y - 6, x - 18 + s * 6, y + 9 + w1), (x - 21 + s * 12, y + 20, tx, ty + w2),
                             (tx + 5, ty - 3, tx + 6.5, ty - 6), (tx + 9, ty - 1, tx + 11, ty + 0.5 - w1), (x - 1 + s * 4, y + 17, x + 5, y + 8)))
            p.setPen(QPen(mixc(c["hair_light"], QColor("white"), 0.25), 1.0))
            p.setBrush(Qt.NoBrush)
            p.drawPath(curve((x - 12, y + 3), (x - 16 + s * 9, y + 14, tx + 3, ty - 6)))
        else:
            p.drawPath(curve((x - 2, y - 10), (x - 16, y - 4, x - 14 + s * 3, y + 7), (x - 11 + s * 4, y + 13), (x - 8, y + 9), (x - 4, y + 13), (x + 4, y + 8)))

    def _draw_head(self, p, c, head, outline) -> None:
        x, y = head
        p.save()
        p.translate(x, y)
        p.rotate(math.degrees(self.pose["head"]) * 0.75)
        skin = QRadialGradient(QPointF(4, -2), 18)
        skin.setColorAt(0.0, mixc(c["skin"], QColor("white"), 0.35))
        skin.setColorAt(1.0, c["skin"])
        p.setPen(outline)
        p.setBrush(QBrush(skin))
        p.drawPath(curve((-12, -4), (-12.5, 6, -5, 12, 3.4, 12.6), (9.5, 11.6, 14, 5, 13.4, -4), (12, -14, -10, -15, -12, -4)))
        p.drawEllipse(QPointF(-7.6, 2.4), 2.3, 3.0)
        self._draw_face(p, c)
        # grzywka i pasma przy twarzy
        p.setPen(outline)
        g = QLinearGradient(-8, -14, 12, 2)
        g.setColorAt(0.0, c["hair"])
        g.setColorAt(1.0, c["hair_light"])
        p.setBrush(QBrush(g))
        s = self.hair.value * 1.6
        if self._look == "she":
            p.drawPath(curve((-13.2, -5), (-14.5 + s, 5, -11 + s, 11), (-8.6 + s * 0.5, 4, -7.6, -1.5), (-3, -1.5, 0.5, -6), (1, -3.4, 2.8, -1.4),
                             (6, -3.6, 6.8, -6.4), (8, -3.6, 11, -2.4), (13.2 + s, 3, 12.6 + s, 8), (16 + s * 0.5, 2, 14.4, -6), (10, -17, -9, -17, -13.2, -5)))
        else:
            p.drawPath(curve((-13, -4), (-13.6, 2, -9.6 + s, 4.4), (-9.2, 0, -7.4, -2.6), (-5, 0.4), (-2, -4.4), (1.6, -0.2), (4.2, -5), (7.6, -1), (9, -5.4),
                             (12.6, -1.6), (15.4, -5, 13.6, -8), (8, -17, -9, -17, -13, -4)))
        p.setPen(QPen(mixc(c["hair_light"], QColor("white"), 0.45), 1.3, Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        p.drawPath(curve((-5.4, -8.4), (1, -11, 8, -8.8)))
        lifted = 0.0
        if self.act == "tip":
            lifted = window(clamp(self.act_t / self.act_dur), 0.25, 0.72, 0.1)
        self._draw_hat(p, c, outline, lifted)
        p.restore()

    def _draw_hat(self, p, c, outline, lifted: float) -> None:
        p.save()
        p.translate(2.0 * lifted, -9.2 - 6.5 * lifted - max(0.0, self.hat.value) * 3)
        p.rotate(-7 + 16 * lifted + self.hat.value * 7)
        body = QLinearGradient(-11, 0, 13, 0)
        body.setColorAt(0.0, mixc(c["hat"], INK, 0.35))
        body.setColorAt(1.0, mixc(c["hat"], QColor("white"), 0.14))
        p.setPen(outline)
        p.setBrush(QBrush(body))
        if self._look == "she":                     # mały cylinder z kokardą i zębatką
            p.drawPath(curve((-9.2, 0), (-10.4, -8, -9.6, -14.4), (0.6, -17.4, 11.2, -13.8), (10.4, -7, 10.6, 0.2), (0, 3, -9.2, 0)))
            p.setBrush(c["band"])
            p.drawPath(curve((-9.5, -0.6), (-9.8, -4.6), (0.4, -1.8, 10.5, -4.4), (10.6, 0), (0.4, 2.9, -9.5, -0.6)))
            p.setBrush(QBrush(body))
            p.drawPath(curve((-16.6, -1.2), (-14, 3.6, 0, 4.6), (14, 4.2, 18.2, -0.6), (12, 1.9, 0.4, 2.0), (-10, 1.6, -16.6, -1.2)))
            for side in (-1, 1):
                p.setBrush(c["band"])
                p.drawPath(curve((-6.4, -2.6), (-6.4 + side * 6.4, -7.6), (-6.4 + side * 7.0, 0.6), (-6.4, -2.6)))
            p.setBrush(QColor("#ecc25c"))
            p.drawEllipse(QPointF(-6.4, -2.6), 2.3, 2.3)
        else:                                       # czapka tropiciela z daszkami
            p.drawPath(curve((-11.6, 0.6), (-12.4, -10, -2, -13.6, 0.8, -13.6), (6, -13.6, 14, -9, 13.0, 0.4), (0, 3.4, -11.6, 0.6)))
            p.setPen(QPen(mixc(c["hat"], INK, 0.45), 0.9))
            p.drawPath(curve((0.8, -13.4), (-1.5, -6, -0.6, 1.8)))
            p.drawPath(curve((0.8, -13.4), (7, -8, 7.2, 1.4)))
            p.drawPath(curve((-10.8, -5), (0, -8.2, 11.8, -5.4)))
            p.setPen(outline)
            p.setBrush(mixc(c["hat"], INK, 0.22))
            p.drawPath(curve((6, 1.4), (14, -0.8, 20.6, 4.2), (13, 5.0, 5.4, 3.6)))
            p.drawPath(curve((-7, 1.6), (-14, 0.6, -18.4, 6.0), (-11, 5.6, -6, 3.6)))
            p.setBrush(c["band"])
            p.drawEllipse(QPointF(0.8, -13.8), 2.2, 1.7)
        p.restore()

    def _draw_face(self, p, c) -> None:
        eyes, mouth = self._expression()
        gx, gy = self.gaze[0] * 1.0, self.gaze[1] * 0.9
        ink = QPen(INK, 1.5, Qt.SolidLine, Qt.RoundCap)
        for k, (ex, w, h) in enumerate(((1.2, 2.7, 4.2), (9.6, 2.3, 4.0))):
            ey = 1.8
            kind = "closed" if eyes == "wink" and k == 0 else "open" if eyes == "wink" else eyes
            p.setBrush(Qt.NoBrush)
            if kind in ("happy", "closed"):
                p.setPen(ink)
                bend = -3.2 if kind == "happy" else 2.4
                p.drawPath(curve((ex - w, ey + (0.8 if bend < 0 else 0.4)), (ex, ey + bend, ex + w, ey + (0.8 if bend < 0 else 0.4))))
            else:
                if kind == "squint":
                    h *= 0.72
                elif kind == "wide":
                    h *= 1.12
                p.setPen(Qt.NoPen)
                p.setBrush(QColor("white"))
                p.drawEllipse(QPointF(ex, ey), w, h)
                iris = QLinearGradient(0, ey - h, 0, ey + h)
                iris.setColorAt(0.0, mixc(c["eye"], INK, 0.55))
                iris.setColorAt(1.0, mixc(c["eye"], QColor("white"), 0.35))
                p.setBrush(QBrush(iris))
                small = 0.62 if kind == "wide" else 0.86
                p.drawEllipse(QPointF(ex + gx * 0.8, ey + gy + 0.2), w * small, h * 0.86 * (small / 0.86))
                p.setBrush(INK)
                p.drawEllipse(QPointF(ex + gx * 0.9, ey + gy + 0.3), w * 0.40, h * 0.42)
                p.setBrush(QColor("white"))
                p.drawEllipse(QPointF(ex + gx * 0.8 + 0.9, ey + gy - h * 0.38), 1.0, 1.2)
                p.setPen(QPen(INK, 1.7, Qt.SolidLine, Qt.RoundCap))
                p.setBrush(Qt.NoBrush)
                p.drawPath(curve((ex - w - 0.4, ey - h * 0.28), (ex, ey - h * 1.5, ex + w + 0.4, ey - h * 0.32)))
            slope = {"angry": 1.5, "sad": -1.4, "squint": 0.8}.get(eyes, 0.0) * (1 if k == 0 else -1)
            raised = 1.2 if eyes in ("wide", "happy") else 0.0
            p.setPen(QPen(mixc(c["hair"], INK, 0.3), 1.2, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QLineF(ex - 2.2, ey - 6.2 - raised - slope * 0.5, ex + 2.2, ey - 6.2 - raised + slope * 0.5))
        blush = QColor(255, 110, 120, 150 if self.act in ("pat", "love", "tickle") else 75)
        p.setPen(Qt.NoPen)
        p.setBrush(blush)
        p.drawEllipse(QPointF(-1.4, 6.6), 2.5, 1.4)
        p.drawEllipse(QPointF(11.0, 6.4), 1.8, 1.3)
        p.setPen(QPen(INK, 1.15, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        if mouth == "smile":
            p.drawPath(curve((3.6, 7.6), (5.8, 9.6, 8.0, 7.4)))
        elif mouth == "flat":
            p.drawLine(QLineF(4.4, 8.4, 7.4, 8.2))
        elif mouth == "pout":
            p.drawPath(curve((4.2, 9.2), (5.8, 7.4, 7.6, 9.0)))
        elif mouth == "o":
            p.setBrush(QColor("#a23a4a"))
            p.drawEllipse(QPointF(5.9, 8.8), 1.4, 1.8)
        else:
            p.setBrush(QColor("#b03c4e"))
            deep = 12.4 if mouth == "open" else 11.0
            p.drawPath(curve((3.2, 7.2), (5.8, 8.0, 8.6, 7.0), (8.0, deep, 5.8, deep), (3.8, deep, 3.2, 7.2)))

    # ---------------------------------------------------------------- rekwizyty
    def _prop(self) -> str:
        if self.flight is not None or self.brolly > 0.5:
            return "umbrella"
        if self.mode == "bar":
            return "lens"
        return {"inspect": "lens", "notes": "notebook", "paper": "paper", "watch": "watch", "tea": "cup", "flag": "flag",
                "twirl": "twirl", "card": "", "thumbs": "thumb", "cheer": "", "wave": "", "crossed": "", "huff": "", "shrug": "",
                "tip": "", "nap": "", "love": "", "startle": "", "tickle": "", "pat": "", "catch": "", "hold_hat": "",
                "point": "finger", "look": "", "sad": "", "hop": ""}.get(self.act, "cane")

    def _draw_brolly(self, p, c, hand, outline) -> None:
        k = ease_out_back(clamp(self.brolly))
        hx, hy = hand
        tall = 0.0 if self.flight is not None else 27.0         # stojąc trzyma niżej, więc kij jest dłuższy
        tilt = 0.10 + 0.05 * math.sin(self.t * 2.2) + self.cape.value * -0.10
        p.save()
        p.translate(hx, hy)
        p.rotate(math.degrees(tilt))
        p.setPen(QPen(INK, 2.4, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QLineF(0, 4, 0, -46 - tall))
        p.setPen(QPen(QColor("#c9a267"), 1.2, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QLineF(0, 4, 0, -46 - tall))
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor("#8a5a34"), 2.2, Qt.SolidLine, Qt.RoundCap))
        p.drawPath(curve((0, 4), (0, 10, -4.4, 8.4)))
        w, top = 33 * k, -54.0 - tall
        low = top + 21 - 5 * k
        dome = curve((-w, low), (-w * 0.92, top - 4, w * 0.92, top - 4, w, low))
        for i in range(4, 0, -1):
            x0, x1 = -w + (i - 1) * w / 2, -w + i * w / 2
            dome.quadTo((x0 + x1) / 2, low - 4.6, x0, low)
        g = QLinearGradient(-w, top, w, low)
        g.setColorAt(0.0, mixc(c["brolly"], QColor("white"), 0.22))
        g.setColorAt(1.0, mixc(c["brolly"], INK, 0.38))
        p.setPen(outline)
        p.setBrush(QBrush(g))
        p.drawPath(dome)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(mixc(c["brolly"], INK, 0.5), 0.9))
        for dx in (-0.5, 0.0, 0.5):
            p.drawPath(curve((0, top + 0.6), (dx * w * 1.35, top + 4, dx * w, low)))
        p.setPen(QPen(INK, 1.8, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QLineF(0, top + 0.5, 0, top - 5))
        p.restore()

    def _draw_prop(self, p, c, near, outline) -> None:
        prop, (hx, hy), angle = self._prop(), near[2], near[3]
        dx, dy = math.sin(angle), math.cos(angle)
        gold, wood = QColor("#ecc25c"), QColor("#7a4b30")
        p.save()
        if prop in ("cane", "twirl"):
            if prop == "twirl":
                p.translate(hx + dx * 2, hy + dy * 2)
                p.rotate(1080 * smoother(clamp((self.act_t - 0.15) / 1.3)))
                top, bottom = (0, -16), (0, 16)
            else:
                ground = -(hy + self.pose["crouch"] * 0) if self.air <= 0 else 20.0
                swing = 5.0 * math.sin(self.walk) * self.pace
                top, bottom = (hx + 1.5, hy - 4), (hx + 4.5 - swing, hy + ground - max(0.0, math.cos(self.walk)) * 4 * self.pace)
            path = curve(bottom, top)
            for pen in (QPen(INK, 3.2, Qt.SolidLine, Qt.RoundCap), QPen(wood, 1.7, Qt.SolidLine, Qt.RoundCap)):
                p.setPen(pen)
                p.drawPath(path)
            p.setPen(outline)
            p.setBrush(QColor("#dfe5f7"))
            p.drawEllipse(QPointF(top[0], top[1] - 1.6), 2.6, 2.6)
        elif prop == "lens":
            cx, cy = hx + dx * 14, hy + dy * 14
            p.setPen(QPen(INK, 4.4, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QLineF(hx, hy, hx + dx * 7, hy + dy * 7))
            p.setPen(QPen(c["band"], 2.6, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QLineF(hx, hy, hx + dx * 6, hy + dy * 6))
            glass = QRadialGradient(QPointF(cx - 2, cy - 2), 9)
            glass.setColorAt(0.0, QColor(255, 255, 255, 190))
            glass.setColorAt(1.0, QColor(170, 210, 255, 95))
            p.setBrush(QBrush(glass))
            p.setPen(QPen(INK, 3.6))
            p.drawEllipse(QPointF(cx, cy), 7.6, 7.6)
            p.setPen(QPen(QColor("#e4e9f8"), 1.9))
            p.drawEllipse(QPointF(cx, cy), 7.6, 7.6)
            glint = 0.5 + 0.5 * math.sin(self.t * 2.4)
            p.setPen(QPen(QColor(255, 255, 255, int(120 + 135 * glint)), 1.5, Qt.SolidLine, Qt.RoundCap))
            p.drawArc(QRectF(cx - 5, cy - 5, 10, 10), 100 * 16, 60 * 16)
        elif prop == "notebook":
            p.translate(hx + 4.5, hy - 1.5)
            p.rotate(-16)
            p.setPen(outline)
            p.setBrush(c["band"])
            p.drawRoundedRect(QRectF(-1.5, -7, 12, 14), 1.4, 1.4)
            p.setBrush(QColor("#fffaf0"))
            p.drawRect(QRectF(0.2, -5.8, 9, 11.4))
            p.setPen(QPen(QColor(90, 90, 130), 0.8))
            for k in range(4):
                p.drawLine(QLineF(1.6, -3.6 + k * 2.4, 1.6 + 6 * clamp(self.act_t * 0.7 - k * 0.6), -3.6 + k * 2.4))
        elif prop == "paper":
            p.translate(hx + 5, hy - 5)
            p.setPen(outline)
            p.setBrush(QColor("#f6f0e2"))
            flutter = 0.8 * math.sin(self.t * 5)
            p.drawPath(curve((-9, -9), (0, -11 + flutter, 10, -9), (10, 9), (0, 7 + flutter, -9, 9), (-9, -9)))
            p.setPen(QPen(QColor(60, 54, 80), 1.7))
            p.drawLine(QLineF(-6, -5.6, 7, -5.6))
            p.setPen(QPen(QColor(120, 112, 136), 0.8))
            for k in range(4):
                p.drawLine(QLineF(-6, -2 + k * 2.4, -0.6, -2 + k * 2.4))
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(150, 160, 190))
            p.drawRect(QRectF(1.4, -2.6, 6, 7))
        elif prop == "watch":
            p.setPen(QPen(gold, 1.0))
            p.setBrush(Qt.NoBrush)
            p.drawPath(curve((hx, hy), (hx - 5, hy + 10, hx - 9, hy + 6)))
            p.setPen(outline)
            p.setBrush(gold)
            p.drawEllipse(QPointF(hx + 2, hy - 4.6), 5.2, 5.2)
            p.setBrush(QColor("#fffaf0"))
            p.drawEllipse(QPointF(hx + 2, hy - 4.6), 3.6, 3.6)
            p.setPen(QPen(INK, 0.9, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QLineF(hx + 2, hy - 4.6, hx + 2, hy - 7.2))
            p.drawLine(QLineF(hx + 2, hy - 4.6, hx + 4, hy - 4.2))
        elif prop == "cup":
            p.translate(hx + 3.5, hy - 3)
            p.setPen(outline)
            p.setBrush(QColor("#fdfdff"))
            p.drawPath(curve((-4.6, -4), (-4.4, 4, 0, 4.2), (4.6, 4, 4.8, -4), (-4.6, -4)))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(5.6, -0.6), 2.0, 2.2)
            p.setPen(QPen(c["band"], 1.3))
            p.drawLine(QLineF(-3.8, -1.4, 4.0, -1.4))
        elif prop == "flag":
            p.setPen(QPen(INK, 2.8, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QLineF(hx, hy + 6, hx + 1, hy - 24))
            p.setPen(QPen(wood, 1.4, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QLineF(hx, hy + 6, hx + 1, hy - 24))
            for row, color in ((0, "#ffffff"), (1, "#dc143c")):
                y0 = hy - 24 + row * 6.5
                wave = [math.sin(self.t * 7 - k * 0.9) * 1.3 * k / 5 for k in range(6)]
                points = [QPointF(hx + 1 + k * 4, y0 + wave[k]) for k in range(6)]
                points += [QPointF(hx + 1 + k * 4, y0 + 6.5 + wave[k]) for k in reversed(range(6))]
                p.setPen(QPen(INK, 0.9))
                p.setBrush(QColor(color))
                p.drawPolygon(QPolygonF(points))
        elif prop in ("thumb", "finger"):
            p.setPen(QPen(INK, 4.0, Qt.SolidLine, Qt.RoundCap))
            tip = (hx + 1.2, hy - 6.4) if prop == "thumb" else (hx + dx * 7.6, hy + dy * 7.6)
            p.drawLine(QLineF(hx, hy, *tip))
            p.setPen(QPen(c["skin"], 2.2, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QLineF(hx, hy, *tip))
        p.restore()

    # ---------------------------------------------------------------- ślady, iskry, dymek
    def _draw_prints(self, p) -> None:
        p.setPen(Qt.NoPen)
        for x, y, age, side in self.prints:
            a = clamp((3.6 - age) / 1.6) * 0.85
            p.setBrush(QColor(255, 255, 255, int(200 * a)))
            yy = y + 7.5 + side * 5
            p.drawEllipse(QPointF(x, yy), 2.9, 1.5)
            p.drawEllipse(QPointF(x - 4.6, yy), 1.4, 1.2)

    def _draw_fx(self, p) -> None:
        for x, y, _vx, _vy, age, life, kind, color, rot, _vr in self.fx:
            u = age / life
            a = clamp((1 - u) * 1.8)
            ink = QColor(color)
            ink.setAlphaF(a)
            p.setPen(Qt.NoPen)
            p.setBrush(ink)
            if kind == "spark":
                r = 3.6 * (1 - u)
                star = QPolygonF([QPointF(x + math.cos(k * PI / 4) * (r if k % 2 == 0 else r * 0.3),
                                          y + math.sin(k * PI / 4) * (r if k % 2 == 0 else r * 0.3)) for k in range(8)])
                p.drawPolygon(star)
            elif kind == "confetti":
                p.save()
                p.translate(x, y)
                p.rotate(rot)
                p.scale(1.0, 0.3 + 0.7 * abs(math.cos(math.radians(rot * 1.7))))
                p.drawRect(QRectF(-2.6, -1.8, 5.2, 3.6))
                p.restore()
            elif kind == "steam":
                p.setBrush(QColor(255, 255, 255, int(120 * a * min(1.0, u * 6))))
                p.drawEllipse(QPointF(x, y), 1.4 + 3 * u, 1.4 + 3 * u)
            elif kind == "drop":
                p.drawEllipse(QPointF(x, y), 1.4, 2.1)
            elif kind == "heart":
                s = 0.6 + 0.5 * ease_out(min(1.0, u * 4))
                heart = curve((x, y + 5 * s), (x - 8 * s, y - 1 * s, x - 4 * s, y - 6.4 * s, x, y - 2 * s),
                              (x + 4 * s, y - 6.4 * s, x + 8 * s, y - 1 * s, x, y + 5 * s))
                p.setPen(QPen(QColor(60, 10, 30, int(150 * a)), 0.9))
                p.drawPath(heart)
            elif kind == "zzz":
                font = QFont("Segoe UI", 1)
                font.setPixelSize(int(9 + 6 * u))
                font.setBold(True)
                p.setFont(font)
                p.setPen(ink)
                p.drawText(QPointF(x + math.sin(u * 7) * 3, y), "z")
        if self.card is not None:
            x0, y0, x1, y1, age = self.card
            u = clamp(age / 0.32)
            p.save()
            p.translate(lerp(x0, x1, u), lerp(y0, y1, u) - 26 * math.sin(PI * u))
            p.rotate(1300 * u)
            p.setPen(QPen(INK, 1.0))
            p.setBrush(QColor("white"))
            p.drawRoundedRect(QRectF(-8, -5, 16, 10), 1.4, 1.4)
            p.setPen(QPen(QColor("#d53a54"), 1.6))
            p.drawLine(QLineF(-4.6, 0, 4.6, 0))
            p.restore()

    def _draw_bubble(self, p) -> None:
        if self.bubble_a < 0.02 or not self.bubble_text:
            return
        if self._font is None:
            self._font = QFont()
            self._font.setFamilies(["Segoe UI", "Arial"])
            self._font.setPixelSize(12)
            self._font.setBold(True)
        metrics = QFontMetricsF(self._font)
        w, h = metrics.horizontalAdvance(self.bubble_text) + 20, 25.0
        k = ease_out_back(clamp(self.bubble_a), 1.2)
        wide, (hx, hy) = p.device().width() / p.device().devicePixelRatioF() if isinstance(p.device(), QPixmap) \
            else float(p.device().width()), self.head_at
        above = 60 if self.brolly > 0.4 else 27
        beside = hy - above - h - 6 < 40                # brak miejsca nad głową: dymek staje obok
        if beside:
            side = self.facing if self.brolly < 0.4 else -self.facing
            gap = w / 2 + 30
            if not w / 2 + 8 <= hx + side * gap <= wide - w / 2 - 8:
                side = -side
            x, y = hx + side * gap, max(44.0, hy - h / 2 - 2)
        else:
            x, y = hx, hy - above - h - 6
        x = clamp(x, w / 2 + 8, max(w / 2 + 8, wide - w / 2 - 8))
        p.save()
        p.setOpacity(clamp(self.bubble_a * 1.2))
        p.translate(x, y + h)
        p.scale(0.7 + 0.3 * k, 0.7 + 0.3 * k)
        box = QPainterPath()
        box.addRoundedRect(QRectF(-w / 2, -h, w, h), 11, 11)
        if beside:
            edge = -side * (w / 2)
            box = box.united(curve((edge + side * 2, -h / 2 - 6), (edge - side * 8, -h / 2 + 1), (edge + side * 2, -h / 2 + 6),
                                   (edge + side * 2, -h / 2 - 6)))
        else:
            at = clamp(hx - x, -w / 2 + 14, w / 2 - 14)
            box = box.united(curve((at - 6, -2), (at, 8), (at + 6, -2), (at - 6, -2)))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(10, 8, 30, 60))
        p.drawPath(box.translated(0, 2.4))
        p.setPen(QPen(INK, 1.5))
        p.setBrush(QColor(255, 255, 255, 250))
        p.drawPath(box)
        p.setFont(self._font)
        p.setPen(INK)
        p.drawText(QRectF(-w / 2, -h, w, h), Qt.AlignCenter, self.bubble_text)
        p.restore()

    # ---------------------------------------------------------------- rozsypka przy zamknięciu
    def shard_sprites(self, dpr: float) -> list:
        """Płatki róż i małe wizytówki, w które rozsypuje się okno."""
        if self._sprites is None:
            self._sprites = []
            for color in ("#d8405a", None, "#f08a9c", "#b92b45"):
                pm = QPixmap(int(22 * dpr * 2), int(9 * dpr * 2))
                pm.setDevicePixelRatio(dpr * 2)
                pm.fill(Qt.transparent)
                p = QPainter(pm)
                p.setRenderHint(QPainter.Antialiasing)
                if color is None:
                    p.setPen(QPen(QColor(60, 50, 90, 160), 0.8))
                    p.setBrush(QColor("#fffdf6"))
                    p.drawRect(QRectF(4, 0.8, 14, 7.4))
                    p.setPen(QPen(QColor("#d53a54"), 1.0))
                    p.drawLine(QLineF(7, 3.6, 15, 3.6))
                else:
                    p.setPen(Qt.NoPen)
                    p.setBrush(QColor(color))
                    p.drawPath(curve((5, 4.5), (7, 0.4, 14, 0, 17, 3), (15.6, 4.6), (17, 6), (14, 9, 7, 8.8, 5, 4.5)))
                p.end()
                self._sprites.append(pm)
        return self._sprites
