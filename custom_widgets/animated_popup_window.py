import math

import cairo
from fabric.widgets.wayland import WaylandWindow
from gi.repository import GLib, GObject, Gtk, GtkLayerShell

# If PopupWindow lives in another module, import it instead of redefining:
# from .popup_window import PopupWindow


def _sample_bezier(p0: float, p1: float, p2: float, p3: float, t: float) -> float:
    mt = 1.0 - t
    return 3.0 * mt * mt * t * p1 + 3.0 * mt * t * t * p2 + t * t * t * p3


def _sample_bezier_derivative(p1: float, p2: float, t: float) -> float:
    mt = 1.0 - t
    return 3.0 * mt * mt * p1 + 6.0 * mt * t * (p2 - p1) + 3.0 * t * t * (1.0 - p2)


def cubic_bezier_ease(x1: float, y1: float, x2: float, y2: float, u: float) -> float:
    """Evaluate a CSS-style cubic-bezier(x1, y1, x2, y2) curve at progress u in [0.0, 1.0]."""
    u = max(0.0, min(1.0, u))
    if u == 0.0 or u == 1.0:
        return u

    t = u
    lo, hi = 0.0, 1.0
    for _ in range(12):
        x = _sample_bezier(0.0, x1, x2, 1.0, t) - u
        if abs(x) < 1e-6:
            break
        if x < 0.0:
            lo = max(lo, t)
        else:
            hi = min(hi, t)
        dx = _sample_bezier_derivative(x1, x2, t)
        if abs(dx) > 1e-6:
            candidate = t - x / dx
            if lo < candidate < hi:
                t = candidate
                continue
        t = 0.5 * (lo + hi)

    return _sample_bezier(0.0, y1, y2, 1.0, t)


class BezierLUT:
    """Precomputed lookup table for fast per-frame cubic Bezier evaluation."""

    def __init__(self, bezier: tuple[float, float, float, float], samples: int = 256):
        self.bezier = tuple(bezier)
        self.samples = max(16, int(samples))
        x1, y1, x2, y2 = self.bezier
        self._table = [
            cubic_bezier_ease(x1, y1, x2, y2, i / self.samples)
            for i in range(self.samples + 1)
        ]

    def eval(self, u: float) -> float:
        u = max(0.0, min(1.0, u))
        if u == 0.0 or u == 1.0:
            return u
        pos = u * self.samples
        idx = min(self.samples - 1, int(pos))
        frac = pos - idx
        v0 = self._table[idx]
        v1 = self._table[idx + 1]
        return v0 + (v1 - v0) * frac


class SpringLUT:
    """Damped-spring step response, normalized so it settles at u = 1.

    Drop-in replacement for ``BezierLUT`` (same ``eval(u)`` interface).

    damping_ratio: < 1 rings (0.3 = very bouncy, 0.5 = bouncy but tasteful,
    0.7 = one soft overshoot), >= 1 = no overshoot.
    """

    SETTLE = 5.3  # e^-5.3 ~ 0.5% residual at u = 1

    def __init__(self, damping_ratio: float = 0.55, samples: int = 256):
        self.damping_ratio = float(damping_ratio)
        self.samples = max(16, int(samples))
        z = self.damping_ratio
        self._table = [
            self._response(i / self.samples, z) for i in range(self.samples + 1)
        ]
        # Force exact settle so the animation ends precisely on target.
        self._table[-1] = 1.0

    @classmethod
    def _response(cls, t: float, z: float) -> float:
        if z >= 1.0:
            w0 = 7.5
            return 1.0 - math.exp(-w0 * t) * (1.0 + w0 * t)
        decay = cls.SETTLE  # z * w0
        w0 = decay / max(z, 0.05)
        wd = w0 * math.sqrt(1.0 - z * z)
        return 1.0 - math.exp(-decay * t) * (
            math.cos(wd * t) + (decay / wd) * math.sin(wd * t)
        )

    def eval(self, u: float) -> float:
        u = max(0.0, min(1.0, u))
        if u == 0.0 or u == 1.0:
            return u
        pos = u * self.samples
        idx = min(self.samples - 1, int(pos))
        frac = pos - idx
        v0 = self._table[idx]
        v1 = self._table[idx + 1]
        return v0 + (v1 - v0) * frac


VALID_ORIGINS = frozenset(
    {
        "auto",
        "top",
        "bottom",
        "left",
        "right",
        "top-left",
        "top-right",
        "bottom-left",
        "bottom-right",
        "center",
    }
)

VALID_CLIP_MODES = frozenset(
    {
        "rect",
        "rounded",
        "circle",
        "diagonal",
        "blinds",
        "split-v",
        "angle",
    }
)

DEFAULT_OPEN_CONFIG = {
    "duration_ms": 600,  # springs need a bit more time to ring out
    "bezier": (0.22, 1.25, 0.36, 1.0),  # used when "spring" is None
    "spring": 0.55,  # damping ratio; None to use "bezier" instead
    "clip_mode": "rounded",  # "rect", "rounded", "circle", "diagonal", "blinds", "split-v", "angle"
    "angle_deg": 35.0,
    "corner_radius": 16.0,
    "blinds_count": 6,
    "scale_from": 0.92,
    "scale_to": 1.0,
    "slide_offset": 18.0,
    "edge_glow": False,
    "glow_color": (0.53, 0.75, 0.82, 0.85),
    "fade": False,
    # A spring played backwards looks odd, so closing uses close_cfg by default.
    "reverse_on_close": False,
}

DEFAULT_CLOSE_CONFIG = {
    "duration_ms": 260,
    "bezier": (0.4, 0.0, 1.0, 1.0),
    "spring": None,
    "clip_mode": "rounded",
    "angle_deg": 35.0,
    "corner_radius": 16.0,
    "blinds_count": 6,
    "scale_from": 1.0,
    "scale_to": 0.95,
    "slide_offset": 12.0,
    "edge_glow": False,
    "glow_color": (0.53, 0.75, 0.82, 0.6),
    "fade": True,
}


def _build_rounded_rect_path(
    cr, x: float, y: float, w: float, h: float, r: float
) -> None:
    r = max(0.0, min(r, abs(w) * 0.5, abs(h) * 0.5))
    cr.new_path()
    if r <= 0.0 or w <= 0.0 or h <= 0.0:
        cr.rectangle(x, y, w, h)
        return
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi * 0.5, 0.0)
    cr.arc(x + w - r, y + h - r, r, 0.0, math.pi * 0.5)
    cr.arc(x + r, y + h - r, r, math.pi * 0.5, math.pi)
    cr.arc(x + r, y + r, r, math.pi, math.pi * 1.5)
    cr.close_path()


class PopupWindow(WaylandWindow):
    """Base Wayland popup window positioned relative to a parent and optional widget."""

    def __init__(
        self,
        parent: WaylandWindow,
        pointing_to: Gtk.Widget | None = None,
        margin: tuple[int, ...] | str = "0px 0px 0px 0px",
        **kwargs,
    ):
        super().__init__(**kwargs)
        self.exclusivity = "none"

        self._parent: WaylandWindow = parent
        self._pointing_widget: Gtk.Widget | None = pointing_to
        self._base_margin = self.extract_margin(margin)
        self.margin: tuple[int, ...] = tuple(self._base_margin.values())
        self.title: str = "fabric-popup"

        self.connect("notify::visible", self.do_update_handlers)

    def get_coords_for_widget(self, widget: Gtk.Widget) -> tuple[int, int]:
        if not ((toplevel := widget.get_toplevel()) and toplevel.is_toplevel()):
            return 0, 0
        allocation = widget.get_allocation()  # type: ignore
        x, y = widget.translate_coordinates(toplevel, allocation.x, allocation.y) or (  # type: ignore
            0,
            0,
        )
        return round(x / 2), round(y / 2)

    def set_pointing_to(self, widget: Gtk.Widget | None) -> bool:
        if self._pointing_widget:
            try:
                self._pointing_widget.disconnect_by_func(self.do_handle_size_allocate)
            except Exception:
                pass
        self._pointing_widget = widget
        return self.do_update_handlers()  # type: ignore

    def do_update_handlers(self, *_):
        if not self._pointing_widget:
            return

        if not self.get_visible():
            try:
                self._pointing_widget.disconnect_by_func(self.do_handle_size_allocate)
                self.disconnect_by_func(self.do_handle_size_allocate)
            except Exception:
                pass
            return

        self._pointing_widget.connect("size-allocate", self.do_handle_size_allocate)
        self.connect("size-allocate", self.do_handle_size_allocate)

        return self.do_handle_size_allocate()

    def do_handle_size_allocate(self, *_):
        return self.do_reposition(self.do_calculate_edges())

    def do_calculate_edges(self) -> str:
        move_axe = "x"
        parent_anchor = self._parent.anchor

        if len(parent_anchor) != 3:
            return move_axe

        if (
            GtkLayerShell.Edge.LEFT in parent_anchor
            and GtkLayerShell.Edge.RIGHT in parent_anchor
        ):
            move_axe = "x"
            if GtkLayerShell.Edge.TOP in parent_anchor:
                self.anchor = "left top"
            else:
                self.anchor = "left bottom"
        elif (
            GtkLayerShell.Edge.TOP in parent_anchor
            and GtkLayerShell.Edge.BOTTOM in parent_anchor
        ):
            move_axe = "y"
            if GtkLayerShell.Edge.RIGHT in parent_anchor:
                self.anchor = "top right"
            else:
                self.anchor = "top left"

        return move_axe

    def do_reposition(self, move_axe: str):
        parent_margin = self._parent.margin
        parent_x_margin, parent_y_margin = parent_margin[0], parent_margin[3]

        height = self.get_allocated_height()
        width = self.get_allocated_width()

        screen = self.get_screen()
        display = screen.get_display() if screen else None
        window = self.get_window()
        monitor = (
            display.get_monitor_at_window(window)
            if (display and window)
            else (display.get_primary_monitor() if display else None)
        )

        monitor_width = 1920
        monitor_height = 1080
        if monitor:
            geo = monitor.get_geometry()  # type: ignore
            monitor_width = geo.width
            monitor_height = geo.height

        if self._pointing_widget:
            coords = self.get_coords_for_widget(self._pointing_widget)
            coords_centered = (
                round(coords[0] + self._pointing_widget.get_allocated_width() / 2),
                round(coords[1] + self._pointing_widget.get_allocated_height() / 2),
            )
        else:
            coords_centered = (
                round(self._parent.get_allocated_width() / 2),
                round(self._parent.get_allocated_height() / 2),
            )

        if move_axe == "x":
            desired_x = round((parent_x_margin + coords_centered[0]) - (width / 2))
            clamped_x = max(16, min(desired_x, monitor_width - width - 16))
            offset_tuple = (0, 0, 0, clamped_x)
        else:
            desired_y = round((parent_y_margin + coords_centered[1]) - (height / 2))
            clamped_y = max(16, min(desired_y, monitor_height - height - 16))
            offset_tuple = (clamped_y, 0, 0, 0)

        self.margin = tuple(  # type: ignore
            a + b for a, b in zip(offset_tuple, self._base_margin.values())
        )


class AnimatedPopupWindow(PopupWindow):
    """``PopupWindow`` subclass with custom Cairo reveal animations.

    Preserves relative positioning against ``parent`` and ``pointing_to``, while
    clipping and transforming the popup surface with configurable cubic-Bezier
    or damped-spring curves, directional/corner origins, and clip modes.

    Signals:
        reveal-changed (bool): Emitted when target open/closed state changes.
        animation-finished (bool): Emitted when an open or close animation ends.
    """

    __gsignals__ = {  # noqa: RUF012
        "reveal-changed": (GObject.SignalFlags.RUN_FIRST, None, (bool,)),
        "animation-finished": (GObject.SignalFlags.RUN_FIRST, None, (bool,)),
    }

    def __init__(
        self,
        parent: WaylandWindow,
        pointing_to: Gtk.Widget | None = None,
        margin: tuple[int, ...] | str = "0px 0px 0px 0px",
        origin: str = "auto",
        open_config: dict | None = None,
        close_config: dict | None = None,
        hide_on_close_complete: bool = True,
        **kwargs,
    ):
        """Initialize an animated popup window.

        Args:
            parent: Parent ``WaylandWindow`` (e.g., your top bar).
            pointing_to: Optional widget in the bar to align near.
            margin: Base margin tuple or CSS-like margin string.
            origin: Reveal anchor/direction (``"auto"``, ``"top"``, ``"bottom"``,
                ``"left"``, ``"right"``, ``"top-left"``, ``"top-right"``,
                ``"bottom-left"``, ``"bottom-right"``, or ``"center"``).
            open_config: Overrides for :data:`DEFAULT_OPEN_CONFIG`. Set
                ``"spring"`` to a damping ratio (e.g. 0.5) for a spring curve,
                or ``None`` to use ``"bezier"``.
            close_config: Overrides for :data:`DEFAULT_CLOSE_CONFIG`.
            hide_on_close_complete: When ``True``, hides the window after the
                close animation finishes; when ``False``, keeps the surface
                realized/transparent with input passthrough until opened again.
            **kwargs: Forwarded to :class:`PopupWindow` / :class:`WaylandWindow`.
        """
        super().__init__(
            parent=parent, pointing_to=pointing_to, margin=margin, **kwargs
        )

        if origin not in VALID_ORIGINS:
            raise ValueError(
                f"Invalid origin '{origin}'. Expected one of {sorted(VALID_ORIGINS)}"
            )

        self.origin = origin
        self.open_cfg = {**DEFAULT_OPEN_CONFIG, **(open_config or {})}
        self.close_cfg = {**DEFAULT_CLOSE_CONFIG, **(close_config or {})}
        self._validate_cfg(self.open_cfg)
        self._validate_cfg(self.close_cfg)
        self.hide_on_close_complete = hide_on_close_complete

        self.set_app_paintable(True)
        screen = self.get_screen()
        visual = screen.get_rgba_visual() if screen else None
        if visual is not None and screen is not None and screen.is_composited():
            self.set_visual(visual)

        self._lut_cache: dict[tuple, BezierLUT | SpringLUT] = {}
        self._rebuild_luts()

        self.progress = 0.0
        self.scale = self.open_cfg["scale_from"]
        self.shift_factor = 1.0
        self.alpha = 1.0
        self._animating = False
        self._closing_to_hide = False

        self._start_progress = 0.0
        self._start_scale = self.scale
        self._start_shift_factor = self.shift_factor
        self._start_alpha = self.alpha

        self.revealed = False
        self.start_time: int | None = None
        self.tick_id: int | None = None
        self._input_hidden: bool | None = None

        self.connect("realize", self._on_realize)
        self.connect("draw", self.on_draw)
        self.connect("destroy", self._on_destroy_cleanup)

    # ------------------------------------------------------------------
    # Public Control & Configuration API
    # ------------------------------------------------------------------

    @property
    def is_revealed(self) -> bool:
        return self.revealed

    @property
    def is_animating(self) -> bool:
        return self._animating

    def toggle(self) -> bool:
        """Toggle the popup open or closed with animation."""
        return self.set_revealed(not self.revealed)

    def reveal(self) -> bool:
        """Show and animate the popup open."""
        return self.set_revealed(True)

    def hide_animated(self) -> bool:
        """Animate the popup closed."""
        return self.set_revealed(False)

    def set_revealed(self, target_revealed: bool) -> bool:
        """Set target open/closed state and run the corresponding animation."""
        target_revealed = bool(target_revealed)
        already_at_target = target_revealed == self.revealed and (
            self._animating
            or (target_revealed and self.progress >= 1.0)
            or (not target_revealed and self.progress <= 0.0)
        )
        if already_at_target:
            return self.revealed

        self.revealed = target_revealed
        self.start_time = GLib.get_monotonic_time()
        self._start_progress = self.progress
        self._start_scale = self.scale
        self._start_shift_factor = self.shift_factor
        self._start_alpha = self.alpha
        self._animating = True

        if target_revealed:
            self._closing_to_hide = False
            if not self.get_visible():
                self.show_all()
            self.do_handle_size_allocate()
        else:
            self._closing_to_hide = self.hide_on_close_complete

        self._sync_input_region()
        self.emit("reveal-changed", self.revealed)

        if self.tick_id is None:
            self.tick_id = self.add_tick_callback(self._on_tick)

        return self.revealed

    def hide_immediate(self) -> bool:
        """Immediately hide and reset the popup without running a close animation."""
        if self.tick_id is not None:
            self.remove_tick_callback(self.tick_id)
            self.tick_id = None

        was_revealed_or_animating = (
            self.revealed
            or self._animating
            or self.progress > 0.0
            or self.get_visible()
        )

        self.revealed = False
        self._animating = False
        self._closing_to_hide = False
        self.progress = 0.0
        self.scale = self.open_cfg["scale_from"]
        self.shift_factor = 1.0
        self.alpha = 0.0 if self.open_cfg.get("fade", False) else 1.0

        self._input_hidden = None
        self._sync_input_region()
        self.hide()

        if was_revealed_or_animating:
            self.emit("reveal-changed", False)
            self.emit("animation-finished", False)

        return self.revealed

    def set_origin(self, origin: str) -> None:
        if origin not in VALID_ORIGINS:
            raise ValueError(
                f"Invalid origin '{origin}'. Expected one of {sorted(VALID_ORIGINS)}"
            )
        self.origin = origin
        self.queue_draw()

    def set_open_config(self, **kwargs) -> None:
        self.open_cfg.update(kwargs)
        self._validate_cfg(self.open_cfg)
        self._rebuild_luts()
        self.queue_draw()

    def set_close_config(self, **kwargs) -> None:
        self.close_cfg.update(kwargs)
        self._validate_cfg(self.close_cfg)
        self._rebuild_luts()
        self.queue_draw()

    # ------------------------------------------------------------------
    # Internal Animation & Cairo Drawing Pipeline
    # ------------------------------------------------------------------

    def _effective_origin(self) -> str:
        if self.origin != "auto":
            return self.origin
        anchor = getattr(self._parent, "anchor", ())
        if GtkLayerShell.Edge.TOP in anchor:
            return "top"
        if GtkLayerShell.Edge.BOTTOM in anchor:
            return "bottom"
        if GtkLayerShell.Edge.LEFT in anchor:
            return "left"
        if GtkLayerShell.Edge.RIGHT in anchor:
            return "right"
        return "top"

    def _get_lut(self, cfg: dict) -> BezierLUT | SpringLUT:
        spring = cfg.get("spring")
        if spring is not None:
            key = ("spring", float(spring))
        else:
            key = ("bezier", tuple(cfg["bezier"]))
        lut = self._lut_cache.get(key)
        if lut is None:
            if spring is not None:
                lut = SpringLUT(float(spring))
            else:
                lut = BezierLUT(cfg["bezier"])
            self._lut_cache[key] = lut
        return lut

    def _rebuild_luts(self) -> None:
        self._lut_cache.clear()
        self._get_lut(self.open_cfg)
        self._get_lut(self.close_cfg)

    def _validate_cfg(self, cfg: dict) -> None:
        mode = cfg.get("clip_mode")
        if mode not in VALID_CLIP_MODES:
            raise ValueError(
                f"Invalid clip_mode '{mode}'. Expected one of {sorted(VALID_CLIP_MODES)}"
            )

    def _active_cfg(self) -> dict:
        if self.revealed or self.open_cfg.get("reverse_on_close", True):
            return self.open_cfg
        return self.close_cfg

    def _on_destroy_cleanup(self, widget) -> None:
        if self.tick_id is not None:
            self.remove_tick_callback(self.tick_id)
            self.tick_id = None

    def _on_realize(self, widget) -> None:
        self._sync_input_region()

    def _sync_input_region(self) -> None:
        gdk_win = self.get_window()
        if gdk_win is None:
            return

        should_pass_through = (not self.revealed) and self.progress <= 0.0
        if should_pass_through == self._input_hidden:
            return

        if should_pass_through:
            gdk_win.input_shape_combine_region(cairo.Region(), 0, 0)
        else:
            alloc = self.get_allocation()
            w = max(1, alloc.width)
            h = max(1, alloc.height)
            full_region = cairo.Region(cairo.RectangleInt(0, 0, w, h))
            gdk_win.input_shape_combine_region(full_region, 0, 0)

        self._input_hidden = should_pass_through

    def _eval_curve(self, cfg: dict, raw_t: float, is_reverse: bool = False) -> float:
        lut = self._get_lut(cfg)
        u = (1.0 - raw_t) if is_reverse else raw_t
        return lut.eval(u)

    def _on_tick(self, widget, frame_clock):
        now = GLib.get_monotonic_time()
        elapsed_ms = (now - self.start_time) / 1000.0

        if self.revealed:
            cfg = self.open_cfg
            duration = max(1, cfg["duration_ms"])
            raw_t = min(1.0, elapsed_ms / duration)
            eased = self._eval_curve(cfg, raw_t, is_reverse=False)

            self.progress = self._start_progress + (1.0 - self._start_progress) * eased
            self.scale = (
                self._start_scale + (cfg["scale_to"] - self._start_scale) * eased
            )
            self.shift_factor = self._start_shift_factor * (1.0 - eased)
            self.alpha = self._start_alpha + (1.0 - self._start_alpha) * eased

            done = raw_t >= 1.0
            if done:
                self.progress = 1.0
                self.scale = cfg["scale_to"]
                self.shift_factor = 0.0
                self.alpha = 1.0

        elif self.open_cfg.get("reverse_on_close", True):
            cfg = self.open_cfg
            duration = max(1, cfg["duration_ms"])
            raw_t = min(1.0, elapsed_ms / duration)
            rev = self._eval_curve(cfg, raw_t, is_reverse=True)

            self.progress = self._start_progress * rev
            target_scale_hidden = cfg["scale_from"]
            self.scale = (
                target_scale_hidden + (self._start_scale - target_scale_hidden) * rev
            )
            self.shift_factor = self._start_shift_factor * rev
            self.alpha = rev * self._start_alpha if cfg["fade"] else 1.0

            done = raw_t >= 1.0
            if done:
                self.progress = 0.0
                self.scale = cfg["scale_from"]
                self.shift_factor = 1.0
                self.alpha = 0.0 if cfg["fade"] else 1.0

        else:
            cfg = self.close_cfg
            duration = max(1, cfg["duration_ms"])
            raw_t = min(1.0, elapsed_ms / duration)
            eased = self._eval_curve(cfg, raw_t, is_reverse=False)

            self.progress = self._start_progress * (1.0 - eased)
            self.scale = (
                self._start_scale + (cfg["scale_to"] - self._start_scale) * eased
            )
            self.shift_factor = (
                self._start_shift_factor + (1.0 - self._start_shift_factor) * eased
            )
            target_alpha = 0.0 if cfg["fade"] else 1.0
            self.alpha = self._start_alpha + (target_alpha - self._start_alpha) * eased

            done = raw_t >= 1.0
            if done:
                self.progress = 0.0
                self.scale = cfg["scale_to"]
                self.shift_factor = 1.0
                self.alpha = 0.0 if cfg["fade"] else 1.0

        self._sync_input_region()
        self.queue_draw()

        if done:
            self._animating = False
            self.tick_id = None
            if (not self.revealed) and self._closing_to_hide:
                self._closing_to_hide = False
                super().set_visible(False)
            self.emit("animation-finished", self.revealed)
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    def _origin_anchor_and_shift(
        self, width: float, height: float, slide_offset: float
    ):
        origin = self._effective_origin()
        d = slide_offset * self.shift_factor
        mapping = {
            "top": (width * 0.5, 0.0, 0.0, -d),
            "bottom": (width * 0.5, height, 0.0, d),
            "left": (0.0, height * 0.5, -d, 0.0),
            "right": (width, height * 0.5, d, 0.0),
            "top-left": (0.0, 0.0, -d, -d),
            "top-right": (width, 0.0, d, -d),
            "bottom-left": (0.0, height, -d, d),
            "bottom-right": (width, height, d, d),
            "center": (width * 0.5, height * 0.5, 0.0, 0.0),
        }
        return mapping.get(origin, (width * 0.5, 0.0, 0.0, -d))

    def _angle_wipe_data(self, width: float, height: float, angle_deg: float, p: float):
        theta = math.radians(angle_deg)
        ux, uy = math.cos(theta), math.sin(theta)
        nx, ny = -uy, ux

        corners = [(0.0, 0.0), (width, 0.0), (0.0, height), (width, height)]
        projections = [cx * ux + cy * uy for cx, cy in corners]
        p_min = min(projections)
        p_max = max(projections)

        cutoff = p_min + (p_max - p_min) * p
        lx, ly = ux * cutoff, uy * cutoff
        return ux, uy, nx, ny, lx, ly

    def _build_clip_path(
        self, cr, width: float, height: float, ax: float, ay: float, cfg: dict
    ) -> None:
        origin = self._effective_origin()
        mode = cfg["clip_mode"]
        p = max(0.0, min(1.0, self.progress))
        cr.new_path()

        if p <= 0.0:
            cr.rectangle(0.0, 0.0, 0.0, 0.0)
            return

        if mode == "rect":
            if origin == "top":
                cr.rectangle(0.0, 0.0, width, height * p)
            elif origin == "bottom":
                h = height * p
                cr.rectangle(0.0, height - h, width, h)
            elif origin == "left":
                cr.rectangle(0.0, 0.0, width * p, height)
            elif origin == "right":
                w = width * p
                cr.rectangle(width - w, 0.0, w, height)
            elif origin == "top-left":
                cr.rectangle(0.0, 0.0, width * p, height * p)
            elif origin == "top-right":
                w, h = width * p, height * p
                cr.rectangle(width - w, 0.0, w, h)
            elif origin == "bottom-left":
                w, h = width * p, height * p
                cr.rectangle(0.0, height - h, w, h)
            elif origin == "bottom-right":
                w, h = width * p, height * p
                cr.rectangle(width - w, height - h, w, h)
            else:
                w, h = width * p, height * p
                cr.rectangle((width - w) * 0.5, (height - h) * 0.5, w, h)

        elif mode == "rounded":
            w = max(1.0, width * p)
            h = max(1.0, height * p)
            rx_ratio = ax / max(1.0, width)
            ry_ratio = ay / max(1.0, height)
            x = max(0.0, min(width - w, ax - rx_ratio * w))
            y = max(0.0, min(height - h, ay - ry_ratio * h))
            _build_rounded_rect_path(cr, x, y, w, h, cfg["corner_radius"])

        elif mode == "circle":
            dx = max(ax, width - ax)
            dy = max(ay, height - ay)
            max_r = math.hypot(dx, dy)
            cr.arc(ax, ay, max_r * p, 0.0, 2.0 * math.pi)

        elif mode == "diagonal":
            span = (width + height) * p
            cr.move_to(0.0, 0.0)
            cr.line_to(span, 0.0)
            cr.line_to(0.0, span)
            cr.close_path()

        elif mode == "blinds":
            count = max(1, int(cfg["blinds_count"]))
            slat_h = height / count
            stagger = 0.35
            for i in range(count):
                denom = max(0.01, 1.0 - stagger)
                local_p = (p - (i / count) * stagger) / denom
                local_p = max(0.0, min(1.0, local_p))
                h = slat_h * local_p
                if h > 0.0:
                    cr.rectangle(0.0, i * slat_h, width, h)

        elif mode == "split-v":
            half_h = height * 0.5 * p
            if half_h > 0.0:
                cr.rectangle(0.0, 0.0, width, half_h)
                cr.rectangle(0.0, height - half_h, width, half_h)

        elif mode == "angle":
            ux, uy, nx, ny, lx, ly = self._angle_wipe_data(
                width, height, cfg.get("angle_deg", 35.0), p
            )
            reach = math.hypot(width, height) * 2.0
            back_x = lx - ux * reach
            back_y = ly - uy * reach

            cr.move_to(back_x + nx * reach, back_y + ny * reach)
            cr.line_to(lx + nx * reach, ly + ny * reach)
            cr.line_to(lx - nx * reach, ly - ny * reach)
            cr.line_to(back_x - nx * reach, back_y - ny * reach)
            cr.close_path()

    def on_draw(self, widget, cr) -> bool:
        width = widget.get_allocated_width()
        height = widget.get_allocated_height()

        cr.save()
        cr.set_operator(cairo.Operator.CLEAR)
        cr.paint()
        cr.restore()

        if not self.revealed and self.progress <= 0.0:
            return True

        cfg = self._active_cfg()
        ax, ay, sx, sy = self._origin_anchor_and_shift(
            width, height, cfg["slide_offset"]
        )

        cr.save()
        self._build_clip_path(cr, width, height, ax, ay, cfg)
        cr.clip()

        scale = max(0.01, self.scale)
        cr.translate(ax + sx, ay + sy)
        cr.scale(scale, scale)
        cr.translate(-ax, -ay)

        if cfg["fade"]:
            cr.push_group()

        # Let CSS/theme paint the window container inside the clipped transform
        Gtk.Window.do_draw(widget, cr)

        if cfg["fade"]:
            cr.pop_group_to_source()
            cr.paint_with_alpha(max(0.0, min(1.0, self.alpha)))

        cr.restore()

        if (
            self._animating
            and cfg.get("edge_glow", False)
            and 0.0 < self.progress < 1.0
        ):
            gr, gg, gb, ga = cfg.get("glow_color", (0.53, 0.75, 0.82, 0.85))
            cr.save()
            cr.set_source_rgba(gr, gg, gb, ga)
            cr.set_line_width(2.5)

            if cfg["clip_mode"] == "angle":
                p = max(0.0, min(1.0, self.progress))
                _, _, nx, ny, lx, ly = self._angle_wipe_data(
                    width, height, cfg.get("angle_deg", 35.0), p
                )
                span = math.hypot(width, height)
                cr.move_to(lx - nx * span, ly - ny * span)
                cr.line_to(lx + nx * span, ly + ny * span)
                cr.stroke()
            else:
                self._build_clip_path(cr, width, height, ax, ay, cfg)
                cr.stroke()

            cr.restore()

        return True
