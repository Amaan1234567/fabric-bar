"""Animated Box revealer using Cairo clipping, sliding, scaling, and fading."""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any, ClassVar

import cairo
from fabric.widgets.box import Box
from gi.repository import GObject, Gtk  # type: ignore


def _clamp(val: float, lo: float, hi: float) -> float:
    return lo if val < lo else min(val, hi)


def _cubic_bezier_1d(t: float, p1x: float, p1y: float, p2x: float, p2y: float) -> float:
    """Evaluate a 1D cubic bezier curve x(u) = t for u in [0, 1], returning y(u)."""
    t = _clamp(t, 0.0, 1.0)
    if t <= 0.0:
        return 0.0
    if t >= 1.0:
        return 1.0

    u = t
    for _ in range(8):
        inv = 1.0 - u
        x = 3.0 * inv * inv * u * p1x + 3.0 * inv * u * u * p2x + u * u * u
        dx = (
            3.0 * inv * inv * p1x
            + 6.0 * inv * u * (p2x - p1x)
            + 3.0 * u * u * (1.0 - p2x)
        )
        if abs(dx) < 1e-7:
            break
        u = _clamp(u - (x - t) / dx, 0.0, 1.0)

    lo_u, hi_u = 0.0, 1.0
    for _ in range(12):
        mid = 0.5 * (lo_u + hi_u)
        inv = 1.0 - mid
        x = 3.0 * inv * inv * mid * p1x + 3.0 * inv * mid * mid * p2x + mid * mid * mid
        if x < t:
            lo_u = mid
        else:
            hi_u = mid
        u = 0.5 * (lo_u + hi_u)

    inv = 1.0 - u
    return 3.0 * inv * inv * u * p1y + 3.0 * inv * u * u * p2y + u * u * u


def _spring(t: float, damping: float) -> float:
    """Damped spring from 0 to 1, settled by t = 1. Lower damping bounces more."""
    if t >= 1.0:
        return 1.0
    z = _clamp(damping, 0.05, 0.99)
    w = 6.9 / z  # envelope decays to about 0.1% by t = 1
    wd = w * math.sqrt(1.0 - z * z)
    decay = math.exp(-z * w * t)
    return 1.0 - decay * (math.cos(wd * t) + z * w / wd * math.sin(wd * t))


def _rounded_rect_path(cr, x: float, y: float, w: float, h: float, r: float) -> None:
    r = max(0.0, min(r, w * 0.5, h * 0.5))
    if r <= 0.0:
        cr.rectangle(x, y, w, h)
        return
    deg = math.pi / 180.0
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -90.0 * deg, 0.0 * deg)
    cr.arc(x + w - r, y + h - r, r, 0.0 * deg, 90.0 * deg)
    cr.arc(x + r, y + h - r, r, 90.0 * deg, 180.0 * deg)
    cr.arc(x + r, y + r, r, 180.0 * deg, 270.0 * deg)
    cr.close_path()


DEFAULT_OPEN_CONFIG: dict[str, Any] = {
    "duration_ms": 300,
    "bezier": (0.3, -0.06, 0.0, 1.02),
    "corner_radius": 10.0,
    "scale_from": 0.96,
    "slide": True,
    "slide_offset": 12.0,
    "fade": True,
    "clip_rounded": True,
    "collapse_height": True,
}

DEFAULT_CLOSE_CONFIG: dict[str, Any] = {
    "duration_ms": 220,
    "bezier": (0.4, 0.0, 1.0, 1.0),
    "corner_radius": 10.0,
    "scale_from": 1.0,
    "scale_to": 0.96,
    "slide": True,
    "slide_offset": 10.0,
    "fade": True,
    "clip_rounded": True,
    "collapse_height": True,
}


class AnimatedRevealerBox(Box):
    """A Box container that reveals/hides child content with slide, scale, fade, and clip."""

    __gsignals__: ClassVar = {
        "reveal-changed": (GObject.SignalFlags.RUN_FIRST, None, (bool,)),
        "animation-finished": (GObject.SignalFlags.RUN_FIRST, None, (bool,)),
    }

    def __init__(
        self,
        child: Gtk.Widget | None = None,
        *,
        origin: str = "top",
        transition_type: str | None = None,
        open_config: dict[str, Any] | None = None,
        close_config: dict[str, Any] | None = None,
        child_revealed: bool = False,
        **kwargs,
    ):
        super().__init__(**kwargs)

        self.origin = self._resolve_origin(origin, transition_type)
        self.open_cfg = {**DEFAULT_OPEN_CONFIG, **(open_config or {})}
        self.close_cfg = {**DEFAULT_CLOSE_CONFIG, **(close_config or {})}

        self._child: Gtk.Widget | None = None
        self._tick_id: int | None = None
        self._start_time_us: int = 0
        self._duration_us: int = 0
        self._animating: bool = False
        self._closing: bool = False
        self._snapshot: cairo.Surface | None = None

        self.revealed: bool = bool(child_revealed)
        self.progress: float = 1.0 if self.revealed else 0.0
        self.scale: float = 1.0 if self.revealed else float(self.open_cfg["scale_from"])
        self.slide_x: float = 0.0
        self.slide_y: float = 0.0
        self.alpha: float = 1.0 if self.revealed else 0.0

        if not self.revealed:
            self._update_slide_offsets(1.0, is_open=True)

        if child is not None:
            self.set_child(child)

        self.connect("draw", self._on_draw)
        self.connect("size-allocate", self._on_size_allocate)
        self.connect("map", self._on_map)

        if self.revealed:
            self.set_no_show_all(False)
            self.set_size_request(-1, -1)
            super().set_visible(True)
            if self._child is not None:
                self._child.show_all()
        else:
            if self.open_cfg.get("collapse_height", True):
                self.set_size_request(-1, 0)
                self.set_no_show_all(True)
                super().set_visible(False)

    @staticmethod
    def _resolve_origin(origin: str, transition_type: str | None) -> str:
        if transition_type:
            mapping = {
                "slide-down": "top",
                "slide-up": "bottom",
                "slide-right": "left",
                "slide-left": "right",
            }
            if transition_type in mapping:
                return mapping[transition_type]
        return origin

    # ── Child management ─────────────────────────────────────────

    def set_child(self, widget: Gtk.Widget | None) -> None:
        if self._child is not None:
            super().remove(self._child)
            self._child = None

        if widget is not None:
            self._child = widget
            super().add(widget)
            if self.revealed:
                widget.show_all()

    def add(self, widget: Gtk.Widget) -> None:  # type: ignore[override]
        self.set_child(widget)

    def get_child(self) -> Gtk.Widget | None:  # type: ignore[override]
        return self._child

    # ── Public API ───────────────────────────────────────────────

    def get_reveal_child(self) -> bool:
        return self.revealed

    def set_reveal_child(self, reveal: bool, animate: bool = True) -> None:
        reveal = bool(reveal)
        if not animate:
            if reveal:
                self.reveal_immediate()
            else:
                self.hide_immediate()
            return

        if reveal:
            self.reveal()
        else:
            self.hide_animated()

    def reveal(self, on_complete: Callable[[], None] | None = None) -> None:
        if self.revealed and not self._animating:
            if on_complete:
                on_complete()
            return

        self._stop_tick()
        self._snapshot = None
        self._animating = True
        self._closing = False
        self.revealed = True

        self.set_no_show_all(False)
        self.set_size_request(-1, -1)
        if self.open_cfg.get("collapse_height", True):
            super().set_visible(True)
        if self._child is not None:
            self._child.show_all()

        duration_ms = max(1, int(self.open_cfg.get("duration_ms", 300)))
        self._duration_us = duration_ms * 1000
        self._start_time_us = 0

        self._apply_progress(max(self.progress, 0.0), is_open=True)
        self.emit("reveal-changed", True)
        self._start_tick(on_complete)

    def hide_animated(self, on_complete: Callable[[], None] | None = None) -> None:
        if not self.revealed and not self._animating:
            if on_complete:
                on_complete()
            return

        self._stop_tick()
        self._snapshot = None
        self._closing = True
        self.revealed = False
        self._close_scale_from = float(self.scale)
        self._animating = True

        duration_ms = max(1, int(self.close_cfg.get("duration_ms", 220)))
        self._duration_us = duration_ms * 1000
        self._start_time_us = 0

        self._apply_progress(min(self.progress, 1.0), is_open=False)
        self.emit("reveal-changed", False)
        self._start_tick(on_complete)

    def reveal_immediate(self) -> None:
        self._stop_tick()
        self._animating = False
        self._closing = False
        self.revealed = True
        self.progress = 1.0
        self.scale = 1.0
        self.slide_x = 0.0
        self.slide_y = 0.0
        self.alpha = 1.0

        self.set_no_show_all(False)
        self.set_size_request(-1, -1)
        super().set_visible(True)
        if self._child is not None:
            self._child.show_all()
        self.queue_resize()
        self.queue_draw()
        self.emit("reveal-changed", True)
        self.emit("animation-finished", True)

    def hide_immediate(self) -> None:
        self._stop_tick()
        self._animating = False
        self._closing = False
        self.revealed = False
        self.progress = 0.0
        self.scale = float(self.open_cfg["scale_from"])
        self._update_slide_offsets(1.0, is_open=False)
        self.alpha = 0.0 if self.open_cfg.get("fade", True) else 1.0

        if self.open_cfg.get("collapse_height", True):
            self.set_size_request(-1, 0)
            self.set_no_show_all(True)
            super().set_visible(False)
        self.queue_resize()
        self.queue_draw()
        self.emit("reveal-changed", False)
        self.emit("animation-finished", False)

    # ── Internal animation loop ──────────────────────────────────

    def _start_tick(self, on_complete: Callable[[], None] | None) -> None:
        def _tick(_widget, frame_clock):
            now_us = frame_clock.get_frame_time()
            if self._start_time_us == 0:
                self._start_time_us = now_us

            elapsed = now_us - self._start_time_us
            raw_t = _clamp(elapsed / max(1, self._duration_us), 0.0, 1.0)

            cfg = self.close_cfg if self._closing else self.open_cfg
            p1x, p1y, p2x, p2y = cfg.get("bezier", (0.25, 0.1, 0.25, 1.0))
            spring = None if self._closing else cfg.get("spring")
            if spring:
                eased = _spring(raw_t, float(spring))
            else:
                eased = _cubic_bezier_1d(raw_t, p1x, p1y, p2x, p2y)

            val = 1.0 - eased if self._closing else eased
            if not (spring or cfg.get("overshoot")):
                val = _clamp(val, 0.0, 1.0)
            self._apply_progress(val, is_open=not self._closing)

            if raw_t >= 1.0:
                self._tick_id = None
                self._snapshot = None
                self._animating = False
                finished_revealed = not self._closing
                self._closing = False

                if not finished_revealed and self.open_cfg.get("collapse_height", True):
                    self.progress = 0.0
                    self.set_size_request(-1, 0)
                    self.set_no_show_all(True)
                    super().set_visible(False)
                elif finished_revealed:
                    self.progress = 1.0
                    self.set_size_request(-1, -1)

                self.queue_resize()
                self.queue_draw()
                self.emit("animation-finished", finished_revealed)
                if on_complete:
                    on_complete()
                return False

            return True

        self._tick_id = self.add_tick_callback(_tick)

    def _stop_tick(self) -> None:
        if self._tick_id is not None:
            self.remove_tick_callback(self._tick_id)
            self._tick_id = None

    def _update_slide_offsets(self, rem: float, *, is_open: bool) -> None:
        cfg = self.open_cfg if is_open else self.close_cfg
        if not cfg.get("slide", True):
            self.slide_x = 0.0
            self.slide_y = 0.0
            return

        offset = float(cfg.get("slide_offset", 12.0)) * rem
        ox, oy = 0.0, 0.0
        if "left" in self.origin:
            ox = -offset
        elif "right" in self.origin:
            ox = offset
        if "top" in self.origin:
            oy = -offset
        elif "bottom" in self.origin:
            oy = offset
        if ox == 0.0 and oy == 0.0:
            oy = -offset
        self.slide_x = ox
        self.slide_y = oy

    def _apply_progress(self, p: float, *, is_open: bool) -> None:
        self.progress = p
        rem = 1.0 - p

        if is_open:
            s_from = float(self.open_cfg.get("scale_from", 0.96))
            self.scale = s_from + (1.0 - s_from) * p
            self.alpha = p if self.open_cfg.get("fade", True) else 1.0
        else:
            s_start = getattr(
                self,
                "_close_scale_from",
                float(self.close_cfg.get("scale_from", 1.0)),
            )
            s_end = float(self.close_cfg.get("scale_to", 0.96))
            # rem goes 0.0 -> 1.0 as close progresses
            self.scale = s_start + (s_end - s_start) * rem
            self.alpha = p if self.close_cfg.get("fade", True) else 1.0

        self._update_slide_offsets(rem, is_open=is_open)

        if self.open_cfg.get("collapse_height", True):
            self.queue_resize()
        self.queue_draw()

    # ── Size allocation & Cairo drawing ──────────────────────────

    def _on_map(self, *_args) -> None:
        if self.revealed:
            self.queue_draw()

    def _on_size_allocate(self, _widget, allocation) -> None:
        if not self._animating and not self.revealed:
            return
        if self._child is not None and self._child.get_visible():  # noqa: SIM102
            if self.open_cfg.get("collapse_height", True):
                alloc_h = max(
                    1, int(allocation.height * _clamp(self.progress, 0.05, 1.0))
                )
                child_alloc = allocation.copy()
                child_alloc.height = alloc_h
                self._child.size_allocate(child_alloc)

    def _on_draw(self, _widget, cr) -> bool:
        if self._child is None or not self._child.get_visible():
            return False

        alloc = self.get_allocation()  # type: ignore
        w = float(alloc.width)
        h = float(alloc.height)
        if w <= 1.0 or h <= 1.0:
            return False

        cfg = self.close_cfg if self._closing else self.open_cfg
        radius = float(cfg.get("corner_radius", 10.0))
        collapse_h = bool(self.open_cfg.get("collapse_height", True))
        progress = _clamp(self.progress, 0.0, 1.0)
        vis_h = h * progress if collapse_h else h

        scale = float(self.scale)
        slide_x = float(self.slide_x)
        slide_y = float(self.slide_y)
        fade = bool(cfg.get("fade", True))
        alpha = _clamp(self.alpha, 0.0, 1.0) if fade else 1.0

        needs_transform = (
            abs(scale - 1.0) > 1e-4 or abs(slide_x) > 0.25 or abs(slide_y) > 0.25
        )
        needs_collapse = collapse_h and progress < 0.999
        needs_clip = bool(cfg.get("clip_rounded", True)) and (
            self._animating or needs_collapse or radius > 0.0
        )

        # Fast path when settled and opaque: avoid extra group/clip/matrix overhead
        if not needs_transform and not needs_clip and (not fade or alpha >= 0.999):
            self.propagate_draw(self._child, cr)
            return True

        cr.save()

        if needs_clip:
            _rounded_rect_path(cr, 0.0, 0.0, w, max(1.0, vis_h), radius)
            cr.clip()

        if needs_transform:
            cx = w * 0.5
            cy = vis_h * 0.5
            if "left" in self.origin:
                cx = 0.0
            elif "right" in self.origin:
                cx = w
            if "top" in self.origin:
                cy = 0.0
            elif "bottom" in self.origin:
                cy = vis_h

            # Snap anchor math to whole/half pixels to reduce subpixel shimmer
            tx = round((cx + slide_x) * 2.0) * 0.5
            ty = round((cy + slide_y) * 2.0) * 0.5
            cr.translate(tx, ty)
            cr.scale(scale, scale)
            cr.translate(-cx, -cy)

        if self._animating and cfg.get("snapshot", False):
            # Render the child once, then only transform that image each frame
            child_alloc = self._child.get_allocation()
            if self._snapshot is None:
                self._snapshot = cr.get_target().create_similar(
                    cairo.CONTENT_COLOR_ALPHA,
                    child_alloc.width,
                    child_alloc.height,
                )
                self._child.draw(cairo.Context(self._snapshot))  # type: ignore
            cr.set_source_surface(
                self._snapshot, child_alloc.x - alloc.x, child_alloc.y - alloc.y
            )
            cr.paint_with_alpha(alpha)
        else:
            if fade:
                cr.push_group()

            self.propagate_draw(self._child, cr)

            if fade:
                cr.pop_group_to_source()
                cr.paint_with_alpha(alpha)

        cr.restore()
        return True
