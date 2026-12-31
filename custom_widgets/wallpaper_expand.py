"""Fullscreen layer that grows a carousel card into the wallpaper."""

import math

import gi
from fabric.widgets.wayland import WaylandWindow as Window
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk  # type: ignore

gi.require_version("GtkLayerShell", "0.1")
from gi.repository import GtkLayerShell  # type: ignore

from custom_widgets.animated_revealer import _cubic_bezier_1d, _rounded_rect_path

EXPAND_MS = 600
HOLD_MS = 2500  # time for the wallpaper script to finish underneath
BEZIER = (0.65, 0.0, 0.35, 1.0)


def load_cover(path: str, width: int, height: int) -> GdkPixbuf.Pixbuf:
    """Decode an image just large enough to cover width x height."""
    info, iw, ih = GdkPixbuf.Pixbuf.get_file_info(path)
    if info is None:
        raise ValueError(f"unsupported image: {path}")
    s = max(width / iw, height / ih)
    return GdkPixbuf.Pixbuf.new_from_file_at_scale(
        path, math.ceil(iw * s), math.ceil(ih * s), False
    )


class CardExpand(Window):
    def __init__(self, pixbuf, card, window_size, zoom, on_shown, on_full):
        """card is (x, y, w, h) relative to the centred selector window."""
        super().__init__(
            title="wallpaper-expand",
            layer="bottom",  # above the wallpaper, below the shell
            anchor="top bottom left right",
            exclusivity="none",
            pass_through=True,
            visible=False,
            style="background-color: transparent;",
        )
        GtkLayerShell.set_exclusive_zone(self, -1)  # cover bars too

        self._surface = Gdk.cairo_surface_create_from_pixbuf(pixbuf, 1, None)
        self._image_size = (pixbuf.get_width(), pixbuf.get_height())
        self._card = card
        self._window_size = window_size
        self._zoom = zoom
        self._on_shown = on_shown
        self._on_full = on_full
        self._progress = 0.0
        self._start_us = 0
        self._started = False

        self.area = Gtk.DrawingArea()
        self.area.connect("draw", self._on_draw)
        self.add(self.area)
        self.show_all()

    def _on_draw(self, _widget, cr):
        sw = self.area.get_allocated_width()
        sh = self.area.get_allocated_height()
        iw, ih = self._image_size
        p = self._progress

        x, y, w, h = self._card
        x += (sw - self._window_size[0]) / 2
        y += (sh - self._window_size[1]) / 2
        # match the crop shown in the card (cache keeps the middle 40%)
        start = max(w / (iw * 0.4), h / ih) * self._zoom
        end = max(sw / iw, sh / ih)
        scale = start + (end - start) * p
        cx = x + w / 2 + (sw / 2 - x - w / 2) * p
        cy = y + h / 2 + (sh / 2 - y - h / 2) * p
        w += (sw - w) * p
        h += (sh - h) * p

        _rounded_rect_path(cr, cx - w / 2, cy - h / 2, w, h, max(0.01, 14 * (1 - p)))
        cr.clip()
        cr.translate(cx - iw * scale / 2, cy - ih * scale / 2)
        cr.scale(scale, scale)
        cr.set_source_surface(self._surface, 0, 0)
        cr.paint()

        if not self._started:
            self._started = True
            GLib.idle_add(self._begin)
        return True

    def _begin(self):
        self._on_shown()
        self.area.add_tick_callback(self._on_expand)
        return False

    def _elapsed(self, clock, duration_ms) -> float:
        now = clock.get_frame_time()
        self._start_us = self._start_us or now
        return min(1.0, (now - self._start_us) / (duration_ms * 1000))

    def _on_expand(self, _widget, clock):
        t = self._elapsed(clock, EXPAND_MS)
        self._progress = _cubic_bezier_1d(t, *BEZIER)
        self.area.queue_draw()
        if t < 1.0:
            return GLib.SOURCE_CONTINUE
        self._on_full()
        GLib.timeout_add(HOLD_MS, self.destroy)
        return GLib.SOURCE_REMOVE
