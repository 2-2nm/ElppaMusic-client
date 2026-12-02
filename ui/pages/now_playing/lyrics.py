import re
import time
from bisect import bisect_right
from math import ceil, floor

from PySide6.QtCore import QEasingCurve, QPointF, QRect, QRectF, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics, QImage, QLinearGradient, QPainter, QPen, QPixmap, QTextLayout, QTextOption
from PySide6.QtWidgets import QGraphicsBlurEffect, QGraphicsPixmapItem, QGraphicsScene, QWidget

from ui import theme
from ui.components.smooth_scroll import SCROLL_ANIMATION_MS, WHEEL_PIXELS_PER_NOTCH, FrameAnimation, WheelInput

BASE = 22       # px: font size every line is laid out (and wrapped) at
MAX_SCALE = 1.35  # the active line is drawn at BASE * MAX_SCALE (~30 px)
GAP = 24        # px between lines (measured at the line's own scale)
PAD = 6         # left / right padding
EDGE_FADE = 90  # px: lines only fade out over this distance at the top / bottom edge of the view
RESUME_MS = 3000  # after this long without scrolling, the view glides back to the playing line

# Karaoke fill: the active line lights up from left to right while it is sung. LRC files only have the time a
# line starts, so the time of each word is estimated: the line is sung until the next line starts (or, after a
# long pause, for about as long as its text takes) and the words share that time by their length.
FEATHER = 16          # px: soft edge at the front of the fill
FILL_LEAD_MS = 0      # the fill runs this much ahead of the song (raise it if the fill feels late)
TICK_MS = 25          # redraw rate of the fill; the player reports its position less often than that
STALE_S = 0.35        # no position update for this long = paused: the fill stops
LONG_GAP_MS = 6000    # a gap to the next line longer than this contains a pause (instrumental, silence)
SUNG_PART = 0.94      # share of a normal gap that the line is sung (the rest is the breath before the next line)
MS_PER_CHAR = 90      # singing speed used for a line followed by a long pause
_WORD = re.compile(r"\S+")
_VOWELS = re.compile(r"[aeiouy]+")
PAUSE_SOFT = 0.5      # extra "syllables" of silence after a word ending in , ; : - ) (a small breath)
PAUSE_HARD = 0.9      # ... after . ! ? ... (a longer breath)
TEMPO_PCTL = 0.35     # share of the lines that are faster than the song's typical singing speed (tight lines only)
TEMPO_MIN, TEMPO_MAX, TEMPO_DEFAULT = 140.0, 520.0, 260.0   # ms per syllable
CAP_FACTOR = 1.3      # a line is never filled slower than 1.3 x its estimated singing time, even if the gap is long


def _syllables(word: str) -> float:
    """Syllables of a word. English-like words: groups of vowels (silent final e dropped). Other scripts (Korean, Japanese,
    Thai, Arabic ...): about one per letter, because their letters stand for syllables or morae."""
    letters = [c for c in word if c.isalnum()]
    if not letters:
        return 0.3
    latin = "".join(c for c in letters if c.isascii() and c.isalpha()).lower()
    if len(latin) < len(letters) * 0.6:
        return float(max(1, len(letters)))
    n = len(_VOWELS.findall(latin))
    if n > 1 and latin.endswith("e") and not latin.endswith(("le", "ee", "ie", "ye")):
        n -= 1
    if latin.endswith("ed") and n > 1 and not latin.endswith(("ted", "ded")):
        n -= 1
    return float(max(1, n))


def _word_weight(word: str) -> float:
    """Time a word takes relative to the others: its syllables plus the breath after punctuation."""
    w = word.rstrip("\"')]}")
    pause = PAUSE_HARD if w.endswith((".", "!", "?", "\u2026")) else PAUSE_SOFT if w.endswith((",", ";", ":", "-", "\u2014", "\u2013")) else 0.0
    return _syllables(word) + pause


class LyricsView(QWidget):
    """Synced lyrics: the active line is big and white, the others fade out with distance.

    A line that is wider than the panel wraps onto the next row(s) and pushes the lines below it down.
    Every line is wrapped once at the base size and then only *scaled* for the active-line effect, so the
    wrapping never reflows while the view scrolls.

    The wheel scrolls the lyrics freely (browse mode, same glide as the song list). The view follows the
    song again once the user has stopped scrolling for RESUME_MS, or as soon as a line is clicked."""
    seekRequested = Signal(int)  # ms, when a line is clicked

    def __init__(self, parent=None):
        super().__init__(parent)
        self._lines: list[tuple] = []   # (ms, text) or (ms, text, end ms) when the source knows when the line ends
        self._times: list[int] = []
        self._layouts: dict[int, QTextLayout] = {}   # line -> text layout of the active line (the fill needs positions)
        self._blur_cache: dict[tuple[int, int], QPixmap] = {}
        self._spans: dict[int, tuple[list, list]] = {}  # line -> (word character ranges, running word weights)
        self._syl: dict[int, float] = {}                # line -> syllables (singing time estimate)
        self._tempo: float | None = None                # ms per syllable typical for this song
        self._ms = 0
        self._ms_t = 0.0   # time.monotonic() of the last position the player reported
        self._tick = QTimer(self, interval=TICK_MS)
        self._tick.timeout.connect(self._on_tick)
        self._idx = -1
        self._pos = 0.0  # scroll position in "lines"
        self._heights: list[int] | None = None  # wrapped height of each line at BASE size
        self._hits: list[tuple[int, float, float]] = []  # (line, top, bottom) from the last paint
        self._anim = QVariantAnimation(self, duration=380)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_anim)

        # browse mode: the user scrolls, so the view is anchored to `_anchor` (in lines) instead of the active line
        self._browsing = False
        self._resuming = False
        self._anchor = 0.0
        self._glide_from = 0.0
        self._glide_target = 0.0
        self._glide = FrameAnimation(self, SCROLL_ANIMATION_MS, QEasingCurve(QEasingCurve.Type.OutCubic))
        self._glide.valueChanged.connect(self._on_glide)
        self._glide.finished.connect(self._on_glide_done)
        self._wheel_input = WheelInput()
        self._resume_timer = QTimer(self, singleShot=True, interval=RESUME_MS)
        self._resume_timer.timeout.connect(self._resume)

    def set_lines(self, lines: list[tuple]):
        self._lines = lines
        self._times = [l[0] for l in lines]
        self._layouts = {}
        self._spans = {}
        self._syl = {}
        self._tempo = None
        self._blur_cache = {}
        self._tick.stop()
        self._idx = -1
        self._heights = None
        self._hits = []
        self._anim.stop()
        self._glide.stop()
        self._resume_timer.stop()
        self._browsing = self._resuming = False
        self._pos = 0.0
        self.setCursor(Qt.PointingHandCursor if lines else Qt.ArrowCursor)
        self.update()

    def set_position(self, ms: int):
        if not self._lines:
            return
        self._ms, self._ms_t = ms, time.monotonic()
        if not self._tick.isActive() and self.isVisible():
            self._tick.start()
        i = max(0, bisect_right(self._times, ms + 150) - 1)
        if i != self._idx:
            self._idx = i
            self._anim.stop()
            self._anim.setStartValue(float(self._pos))
            self._anim.setEndValue(float(i))
            self._anim.start()

    def _on_anim(self, v):
        self._pos = float(v)
        self.update()

    # ---------- karaoke fill ----------
    def _on_tick(self):
        """Redraws the fill between two position reports of the player; stops when no report comes (paused)."""
        if time.monotonic() - self._ms_t > STALE_S or not self.isVisible():
            self._tick.stop()
        self.update()

    def _now_ms(self) -> float:
        """The song position now: the last reported one plus the time since, so the fill moves smoothly."""
        return self._ms + min(time.monotonic() - self._ms_t, STALE_S) * 1000 + FILL_LEAD_MS

    def _sung_span(self, i: int) -> tuple[float, float]:
        """(start, end) in ms of the time the singer is busy with line i."""
        line = self._lines[i]
        start = line[0]
        end = line[2] if len(line) > 2 and line[2] else 0
        if end <= start:
            gap = (self._times[i + 1] - start) if i + 1 < len(self._times) else LONG_GAP_MS * 2
            # what the singing itself takes at this song's speed (a long gap is mostly silence, not slow singing)
            sing = self._line_syllables(i) * self._song_tempo() * CAP_FACTOR + 250
            if gap <= LONG_GAP_MS:
                end = start + min(gap * SUNG_PART, max(sing, 700))
            else:
                end = start + min(gap, sing)
        return start, max(end, start + 300)

    def _line_syllables(self, i: int) -> float:
        self._word_spans(i)
        return self._syl[i]

    def _song_tempo(self) -> float:
        """ms per syllable of this song: taken from the lines that follow each other closely (the singer is busy the
        whole gap there), so a fast rap and a slow ballad each get their own speed."""
        if self._tempo is None:
            samples = []
            for i in range(len(self._lines) - 1):
                gap = self._times[i + 1] - self._times[i]
                syl = self._line_syllables(i)
                if 0 < gap <= LONG_GAP_MS and syl >= 3:
                    samples.append(gap * SUNG_PART / syl)
            if len(samples) >= 4:
                samples.sort()
                self._tempo = min(TEMPO_MAX, max(TEMPO_MIN, samples[int(len(samples) * TEMPO_PCTL)]))
            else:
                self._tempo = TEMPO_DEFAULT
        return self._tempo

    def _word_spans(self, i: int) -> tuple[list, list]:
        """([(first char, end char)] per word, running total of the word weights): longer words take more time."""
        hit = self._spans.get(i)
        if hit is None:
            text = self._lines[i][1]
            spans = [m.span() for m in _WORD.finditer(text)]
            total, run, syl = 0.0, [], 0.0
            for a, b in spans:
                word = text[a:b]
                total += _word_weight(word)
                syl += _syllables(word)
                run.append(total)
            hit = self._spans[i] = (spans, run)
            self._syl[i] = syl
        return hit

    def _chars_sung(self, i: int) -> float:
        """How far into the text of line i the singer is now, in characters (fractional)."""
        text = self._lines[i][1]
        start, end = self._sung_span(i)
        t = (self._now_ms() - start) / (end - start)
        if t <= 0:
            return 0.0
        if t >= 1:
            return float(len(text))
        spans, run = self._word_spans(i)
        if not spans:
            return 0.0
        target = t * run[-1]
        k = bisect_right(run, target)
        prev = run[k - 1] if k else 0.0
        a, b = spans[k]
        return a + (target - prev) / (run[k] - prev) * (b - a)

    def _text_layout(self, i: int, width: int) -> QTextLayout:
        lay = self._layouts.get(i)
        if lay is None:
            lay = QTextLayout(self._lines[i][1], self._font())
            opt = QTextOption()
            opt.setWrapMode(QTextOption.WrapMode.WordWrap)  # the same wrapping as drawText(Qt.TextWordWrap)
            lay.setTextOption(opt)
            lay.beginLayout()
            y = 0.0
            while True:
                row = lay.createLine()
                if not row.isValid():
                    break
                row.setLineWidth(width)
                row.setPosition(QPointF(0, y))
                y += row.height()
            lay.endLayout()
            self._layouts[i] = lay
        return lay

    @staticmethod
    def _x_of(row, pos: float) -> float:
        """x of a (fractional) character position inside one row of the layout."""
        def x_at(c: int) -> float:
            r = row.cursorToX(c)
            return float(r[0] if isinstance(r, tuple) else r)
        c = int(pos)
        x0 = x_at(c)
        return x0 + (x_at(c + 1) - x0) * (pos - c) if pos > c else x0

    def _draw_karaoke(self, p: QPainter, i: int, width: int, dim: int, bright: int):
        """Line i with the part that has been sung in bright white and the rest dimmed."""
        lay = self._text_layout(i, width)
        done = self._chars_sung(i)
        p.setPen(QColor(255, 255, 255, dim))
        lay.draw(p, QPointF(0, 0))
        for n in range(lay.lineCount()):
            row = lay.lineAt(n)
            a = row.textStart()
            b = a + row.textLength()
            if done <= a:
                break
            if done >= b:   # this row is sung completely
                p.setPen(QColor(255, 255, 255, bright))
            else:           # the row being sung: bright up to the fill, a soft edge, then nothing
                x = self._x_of(row, done)
                g = QLinearGradient(x - FEATHER, 0, x + FEATHER * 0.25, 0)
                g.setColorAt(0.0, QColor(255, 255, 255, bright))
                g.setColorAt(1.0, QColor(255, 255, 255, 0))
                p.setPen(QPen(QBrush(g), 1))
            row.draw(p, QPointF(0, 0))

    # ---------- layout ----------
    def _wrap_width(self) -> int:
        # Narrow enough that the active line, scaled up by MAX_SCALE, still fits the panel
        return max(40, int((self.width() - 2 * PAD) / MAX_SCALE))

    def _font(self) -> QFont:
        return theme.font(BASE, QFont.Weight.Bold)

    def _measure(self) -> list[int]:
        if self._heights is None:
            fm = QFontMetrics(self._font())
            w = self._wrap_width()
            self._heights = [
                fm.boundingRect(QRect(0, 0, w, 100000), int(Qt.TextWordWrap | Qt.AlignLeft), text).height()
                for _, text, *_ in self._lines
            ]
        return self._heights

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._heights = None  # wrapping depends on the width
        self._layouts = {}
        self._blur_cache = {}

    def _scale(self, i: int) -> float:
        return 1.0 + (MAX_SCALE - 1.0) * max(0.0, 1.0 - abs(i - self._pos))

    def _anchor_pos(self) -> float:
        return self._anchor if self._browsing else self._pos

    def _move(self, pos: float, px: float) -> float:
        """`pos` (in lines) moved by `px` pixels of lyrics (positive = further down the song), clamped."""
        hs = self._measure()
        n = len(hs)
        pos = min(max(pos, 0.0), n - 1.0)
        while px and n > 1:
            if px > 0:
                i = int(floor(pos))
                if i + 1 >= n:
                    return n - 1.0
                d = (hs[i] + hs[i + 1]) / 2 + GAP  # distance between the centres of line i and i + 1
                room = d * (i + 1 - pos)
                if px < room:
                    return pos + px / d
                px -= room
                pos = float(i + 1)
            else:
                i = int(ceil(pos))
                if i - 1 < 0:
                    return 0.0
                d = (hs[i - 1] + hs[i]) / 2 + GAP
                room = d * (pos - (i - 1))
                if -px < room:
                    return pos + px / d
                px += room
                pos = float(i - 1)
        return pos

    def _layout(self) -> list[tuple[int, float, float]]:
        """[(line, top, height)] for every line near the viewport, in widget coordinates."""
        n = len(self._lines)
        hs = self._measure()
        h = self.height()
        pos = min(max(self._anchor_pos(), 0.0), n - 1.0)
        i0 = min(int(floor(pos)), n - 1)
        frac = pos - i0

        def height_of(i):
            return hs[i] * self._scale(i)

        # tops relative to line i0; the scroll anchor is between the centres of i0 and i0 + 1
        rel = {i0: 0.0}
        i, y = i0, 0.0
        while i + 1 < n:
            y += height_of(i) + GAP * self._scale(i)
            i += 1
            rel[i] = y
            if y > h * 2:
                break
        i, y = i0, 0.0
        while i - 1 >= 0:
            i -= 1
            y -= height_of(i) + GAP * self._scale(i)
            rel[i] = y
            if -y > h * 2:
                break

        c0 = rel[i0] + height_of(i0) / 2
        c1 = (rel[i0 + 1] + height_of(i0 + 1) / 2) if (i0 + 1) in rel else c0
        anchor = c0 + frac * (c1 - c0)
        shift = h / 2 - anchor

        out = []
        for i, top in sorted(rel.items()):
            t, hh = top + shift, height_of(i)
            if t + hh < -20 or t > h + 20:
                continue
            out.append((i, t, hh))
        return out


    def _blurred_line(self, i: int, width: int, height: int, level: int) -> QPixmap:
        """Cached real Gaussian blur (QGraphicsBlurEffect) for non-active lyric lines."""
        key = (i, level)
        hit = self._blur_cache.get(key)
        if hit is not None:
            return hit
        pad = 12
        src = QPixmap(width + pad * 2, height + pad * 2)
        src.fill(Qt.transparent)
        sp = QPainter(src)
        sp.setRenderHint(QPainter.Antialiasing)
        sp.setRenderHint(QPainter.TextAntialiasing)
        sp.setFont(self._font())
        sp.setPen(QColor(255, 255, 255, 255))
        sp.drawText(QRectF(pad, pad, width, height), int(Qt.TextWordWrap | Qt.AlignLeft | Qt.AlignTop), self._lines[i][1])
        sp.end()

        radius = (0.0, 2.2, 4.0, 6.2)[min(3, max(0, level))]
        scene = QGraphicsScene()
        item = QGraphicsPixmapItem(src)
        eff = QGraphicsBlurEffect()
        eff.setBlurRadius(radius)
        eff.setBlurHints(QGraphicsBlurEffect.BlurHint.QualityHint)
        item.setGraphicsEffect(eff)
        scene.addItem(item)

        out = QPixmap(src.size())
        out.fill(Qt.transparent)
        op = QPainter(out)
        op.setRenderHint(QPainter.Antialiasing)
        op.setRenderHint(QPainter.SmoothPixmapTransform)
        scene.render(op, QRectF(out.rect()), QRectF(src.rect()))
        op.end()

        if len(self._blur_cache) > 240:
            self._blur_cache.clear()
        self._blur_cache[key] = out
        return out

    # ---------- painting ----------
    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        if not self._lines:
            self._hits = []
            p.setFont(theme.font(18, QFont.Weight.DemiBold))
            p.setPen(QColor(theme.MUTED))
            p.drawText(QRectF(0, h / 2 - 34, w, 30), Qt.AlignCenter, "No lyrics found")
            p.setFont(theme.font(13))
            p.setPen(QColor(theme.DIM))
            p.drawText(QRectF(20, h / 2 - 2, w - 40, 44), Qt.AlignHCenter | Qt.AlignTop | Qt.TextWordWrap,
                       "Put a synced .lrc file next to the song or in a lyrics folder.")
            return
        p.setFont(self._font())
        ww = self._wrap_width()
        hs = self._measure()
        self._hits = []
        for i, top, hh in self._layout():
            k = max(0.0, 1.0 - abs(i - self._pos))  # 1 on the active line
            # fade by pixels from the top / bottom edge (not by number of lines), so a tall panel is filled
            edge = h / 2 - abs(top + hh / 2 - h / 2)  # distance of the line's centre from the nearest edge
            t = min(1.0, max(0.0, edge / min(EDGE_FADE, h / 4)))
            fade = t * t * (3 - 2 * t)  # smoothstep
            s = self._scale(i)
            self._hits.append((i, top - GAP * s / 2, top + hh + GAP * s / 2))
            alpha = int(255 * (0.28 + 0.72 * k) * fade)
            if alpha <= 0:
                continue
            p.save()
            p.translate(PAD, top)
            p.scale(s, s)
            if i == self._idx and self._ms_t:   # the line being sung: the fill runs through it
                try:
                    self._draw_karaoke(p, i, ww, int(255 * 0.28 * fade), alpha)
                    p.restore()
                    continue
                except Exception:   # never leave the lyrics blank: fall back to the plain line
                    pass
            dist = abs(i - self._pos)
            blur_lvl = 0 if (self._browsing or dist < 0.45) else min(3, max(1, int(dist + 0.35)))
            if blur_lvl > 0:
                pm = self._blurred_line(i, ww, hs[i], blur_lvl)
                p.setOpacity(alpha / 255.0)
                p.setRenderHint(QPainter.SmoothPixmapTransform, True)
                p.drawPixmap(QRectF(-12, -12, ww + 24, hs[i] + 24), pm, QRectF(pm.rect()))
            else:
                p.setPen(QColor(255, 255, 255, alpha))
                p.drawText(QRectF(0, 0, ww, hs[i]), int(Qt.TextWordWrap | Qt.AlignLeft | Qt.AlignTop), self._lines[i][1])
            p.restore()

    def mousePressEvent(self, e):
        if not self._lines or e.button() != Qt.LeftButton:
            return
        y = e.position().y()
        for i, top, bottom in self._hits:
            if top <= y < bottom:
                self.seekRequested.emit(self._times[i])
                if self._browsing:
                    self._resume_timer.stop()
                    self._resume()  # go back to following the song right away
                return

    # ---------- scrolling ----------
    def wheelEvent(self, e):
        if not self._lines or e.modifiers() or e.angleDelta().y() == 0:
            e.ignore()
            return
        if not self._browsing:
            self._browsing = True
            self._anchor = self._pos
        self._resuming = False
        if self._wheel_input.is_precision(e):  # touchpad: scroll the content directly
            self._glide.stop()
            self._anchor = self._move(self._anchor, -self._wheel_input.pixels(e))
            self.update()
        else:  # mouse wheel: glide, quick notches stack onto the running glide
            base = self._glide_target if self._glide.isRunning() else self._anchor
            self._glide_to(self._move(base, -round(e.angleDelta().y() * WHEEL_PIXELS_PER_NOTCH / 120)))
        self._resume_timer.start()
        e.accept()

    def _glide_to(self, target: float):
        self._glide_from = self._anchor
        self._glide_target = target
        self._glide.stop()
        if target != self._anchor:
            self._glide.start()

    def _on_glide(self, progress: float):
        self._anchor = self._glide_from + (self._glide_target - self._glide_from) * progress
        self.update()

    def _on_glide_done(self):
        if self._resuming:
            self._finish_resume()

    def _resume(self):
        """Glide back to the line that is playing, then follow the song again."""
        if not self._browsing:
            return
        self._resuming = True
        target = float(max(0, self._idx))
        if abs(self._anchor - target) < 1e-3:
            self._glide.stop()
            self._finish_resume()
        else:
            self._glide_to(target)

    def _finish_resume(self):
        self._resuming = False
        self._browsing = False
        self.update()