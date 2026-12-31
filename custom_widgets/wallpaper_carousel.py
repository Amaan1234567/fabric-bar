"""Cairo-drawn looping carousel with a raised centre card and parallax."""

import math

import cairo
from gi.repository import Gdk, GLib, Gtk  # type: ignore

from custom_widgets.animated_revealer import _cubic_bezier_1d, _rounded_rect_path

ANIM_MS = 420
SURFACE_LIMIT = 16  # drawable copies kept in memory
MOVE_COOLDOWN_MS = 50  # minimum gap between two moves
BEZIER = (0.22, 1.0, 0.36, 1.0)
PARALLAX_ZOOM = 1.12

# values at distance 0, 1, 2, 3, 4 from the centre
X = (0, 390, 590, 735, 830)  # horizontal position
W = (512, 240, 190, 150, 120)  # width
H = (1.0, 0.85, 0.75, 0.67, 0.60)  # height, as a fraction of the centre card
DIM = (0.0, 0.25, 0.42, 0.55, 0.65)
DESIGN_WIDTH = 1630  # X and W are scaled to fit this into the widget


def _at(table, a: float) -> float:
    i = min(int(a), len(table) - 2)
    return table[i] + (table[i + 1] - table[i]) * min(a - i, 1.0)


class WallpaperCarousel(Gtk.DrawingArea):
    def __init__(self, on_activate, on_select=lambda name: None):
        super().__init__()
        self.set_name("wallpaper-carousel")
        self._on_activate = on_activate
        self._on_select = on_select
        self._names: list[str] = []
        self._status = "Loading wallpapers…"  # shown while there are no cards
        self._pixbufs: dict = {}
        self._surfaces: dict = {}  # name -> (pixbuf, surface), recently drawn only
        self._hits: list = []  # front-most last
        self._pos = 0.0
        self._from = 0.0
        self._target = 0
        self._intro = 1.0
        self._start_us = 0
        self._intro_start_us = 0
        self._tick_id: int | None = None
        self._last_move_us = 0

        self.set_hexpand(True)
        self.set_vexpand(True)
        self.set_can_focus(True)
        self.add_events(
            Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.SCROLL_MASK
            | Gdk.EventMask.SMOOTH_SCROLL_MASK
        )
        self._scroll_sum = 0.0
        self.connect("draw", self._on_draw)
        self.connect("button-press-event", self._on_click)
        self.connect("scroll-event", self._on_scroll)

    # ── data ──
    def set_items(self, pixbufs: dict):
        selected = self.selected()
        self._names = list(pixbufs)
        self._pixbufs = dict(pixbufs)
        self._surfaces = {
            name: entry
            for name, entry in self._surfaces.items()
            if pixbufs.get(name) is entry[0]
        }
        index = self._names.index(selected) if selected in self._names else 0
        self.stop()
        self._pos = float(index)
        self._target = index
        self.queue_draw()
        self._notify()

    def set_status(self, text: str):
        self._status = text
        self.queue_draw()

    def set_pixbuf(self, name: str, pixbuf):
        if name in self._pixbufs:
            self._pixbufs[name] = pixbuf
            self.queue_draw()

    def _surface(self, name: str):
        """Create drawable copies only for cards that are actually shown."""
        entry = self._surfaces.pop(name, None)
        if entry is None:
            pixbuf = self._pixbufs[name]
            if pixbuf is None:  # not decoded yet
                return None
            entry = (pixbuf, Gdk.cairo_surface_create_from_pixbuf(pixbuf, 1, None))
        self._surfaces[name] = entry  # most recently used goes last
        while len(self._surfaces) > SURFACE_LIMIT:
            del self._surfaces[next(iter(self._surfaces))]
        return entry

    def selected(self) -> str | None:
        if not self._names:
            return None
        return self._names[self._target % len(self._names)]

    def card_rect(self):
        """(x, y, w, h) of the selected card as last drawn, or None."""
        for x, y, w, h, step, _name in self._hits:
            if step == 0:
                return (x, y, w, h)
        return None

    # ── animation ──
    def move(self, step: int):
        if len(self._names) < 2:
            return
        now = GLib.get_monotonic_time()
        if now - self._last_move_us < MOVE_COOLDOWN_MS * 1000:
            return
        self._last_move_us = now
        self._from = self._pos
        self._target += step
        self._start_us = 0
        self._run()
        self._notify()

    def _notify(self):
        if self._names:
            self._on_select(self.selected())

    def replay(self):
        """Spread the cards out and lift the centre one."""
        self._intro = 0.0
        self._intro_start_us = 0
        self._from = self._pos
        self._start_us = 0
        self._run()
        self._notify()

    def stop(self):
        if self._tick_id is not None:
            self.remove_tick_callback(self._tick_id)
            self._tick_id = None

    def _run(self):
        if self._tick_id is None:
            self._tick_id = self.add_tick_callback(self._on_tick)

    def _on_tick(self, _widget, clock) -> bool:
        now = clock.get_frame_time()
        self._start_us = self._start_us or now
        t = min(1.0, (now - self._start_us) / (ANIM_MS * 1000))
        self._pos = self._from + (self._target - self._from) * _cubic_bezier_1d(
            t, *BEZIER
        )
        done = t >= 1.0

        if self._intro < 1.0:
            self._intro_start_us = self._intro_start_us or now
            u = min(1.0, (now - self._intro_start_us) / 600_000)
            self._intro = 1.0 if u >= 1.0 else _cubic_bezier_1d(u, *BEZIER)
            done = done and u >= 1.0

        self.queue_draw()
        if done:
            self._tick_id = None
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    # ── input ──
    def _on_click(self, _widget, event):
        if event.button != 1 or event.type != Gdk.EventType.BUTTON_PRESS:
            return False
        for x, y, w, h, step, name in reversed(self._hits):
            if x <= event.x <= x + w and y <= event.y <= y + h:
                if name == self.selected():
                    self._on_activate(name)
                else:
                    self.move(step)
                return True
        return False

    def _on_scroll(self, _widget, event):
        if event.direction == Gdk.ScrollDirection.SMOOTH:
            _, dx, dy = event.get_scroll_deltas()
            self._scroll_sum += dx + dy
            if abs(self._scroll_sum) >= 1.0:
                self.move(1 if self._scroll_sum > 0 else -1)
                self._scroll_sum = 0.0
        else:
            forward = (Gdk.ScrollDirection.DOWN, Gdk.ScrollDirection.RIGHT)
            self.move(1 if event.direction in forward else -1)
        return True

    # ── drawing ──
    def _on_draw(self, _widget, cr):
        width = self.get_allocated_width()
        height = self.get_allocated_height()
        self._hits = []
        n = len(self._names)
        if n == 0:
            cr.set_source_rgb(0.8, 0.8, 0.8)
            cr.set_font_size(18)
            text_width = cr.text_extents(self._status)[2]
            cr.move_to((width - text_width) / 2, height / 2)
            cr.show_text(self._status)
            return True

        unit = width / DESIGN_WIDTH
        full_h = height - 40
        first = math.ceil(self._pos - min(4.0, n / 2))
        cards = []
        for k in range(first, first + min(n, 9)):
            d = k - self._pos
            if abs(d) <= 4.0:
                cards.append((d, k))

        accent = self.get_style_context().get_color(Gtk.StateFlags.NORMAL)
        moving = self._tick_id is not None
        spread = 0.6 + 0.4 * self._intro

        rects = {}
        for d, k in cards:
            a = abs(d)
            focus = max(0.0, 1.0 - a)
            w = _at(W, a) * unit
            h = full_h * _at(H, a)
            x = width / 2 + math.copysign(_at(X, a) * unit * spread, d) - w / 2
            y = (height - h) / 2 + 8 * (1 - focus) - 8 * focus * self._intro
            rects[k] = (x, y, w, h)

        # furthest first, so nearer cards overlap them
        for d, k in sorted(cards, key=lambda c: -abs(c[0])):
            a = abs(d)
            focus = max(0.0, 1.0 - a)
            x, y, w, h = rects[k]
            alpha = min(1.0, max(0.0, 4.0 - a))  # fade in and out at the edges
            if alpha <= 0.0:
                continue
            name = self._names[k % n]
            entry = self._surface(name)
            self._hits.append((x, y, w, h, k - self._target, name))

            # only paint the strip that the nearer card leaves visible
            left, right = x - 16, x + w + 16
            near = k - 1 if d > 0 else k + 1
            if near in rects and abs(near - self._pos) < a:
                nx, _, nw, nh = rects[near]
                if nh - h >= 28 and abs(near - self._pos) <= 3.0:
                    if d > 0:
                        left = max(left, nx + nw - 16)
                    else:
                        right = min(right, nx + 16)
            if right <= left:
                continue

            cr.save()
            cr.rectangle(left, 0, right - left, height)
            cr.clip()

            if focus > 0.01:  # shadow rings around the raised card only
                cr.set_line_width(4)
                for i in (1, 2, 3):
                    o = 4 * i - 2
                    _rounded_rect_path(
                        cr, x - o, y - o + 4, w + 2 * o, h + 2 * o, 14 + o
                    )
                    cr.set_source_rgba(0, 0, 0, 0.22 / i * focus * self._intro)
                    cr.stroke()

            _rounded_rect_path(cr, x, y, w, h, 14)
            if entry is None:  # placeholder until the thumbnail is ready
                cr.set_source_rgba(0.15, 0.15, 0.15, alpha)
                cr.fill_preserve()
            else:
                pixbuf, surface = entry
                cr.save()
                cr.clip_preserve()
                pw, ph = pixbuf.get_width(), pixbuf.get_height()
                scale = max(w / pw, h / ph) * PARALLAX_ZOOM
                slack = (pw * scale - w) / 2
                shift = max(-1.0, min(1.0, d / 2))
                cr.save()
                cr.translate(x - slack * (1 + shift), y - (ph * scale - h) / 2)
                cr.scale(scale, scale)
                cr.set_source_surface(surface, 0, 0)
                # nearest-neighbour (FAST) looks blocky in motion, so stay bilinear
                cr.get_source().set_filter(
                    cairo.FILTER_BILINEAR if moving else cairo.FILTER_GOOD
                )
                cr.paint_with_alpha(alpha)
                cr.restore()  # undo the image transform
                cr.restore()  # remove the rounded clip

            # the path survives restore, so reuse it for dim and border
            dim = _at(DIM, a) * alpha
            if dim > 0.0:
                cr.set_source_rgba(0, 0, 0, dim)
                cr.fill_preserve()
            if focus > 0.0:
                cr.set_source_rgba(accent.red, accent.green, accent.blue, focus)
                cr.set_line_width(2)
                cr.stroke_preserve()
            cr.new_path()
            cr.restore()

        self._hits.sort(key=lambda hit: -abs(hit[4] + self._target - self._pos))
        return True
