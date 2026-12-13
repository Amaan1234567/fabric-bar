import math
import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("GtkLayerShell", "0.1")
from gi.repository import Gtk, GLib, GtkLayerShell


def _sample_bezier(p0, p1, p2, p3, t):
    mt = 1.0 - t
    return (
        3.0 * mt * mt * t * p1
        + 3.0 * mt * t * t * p2
        + t * t * t * p3
    )


def _sample_bezier_derivative(p1, p2, t):
    mt = 1.0 - t
    return (
        3.0 * mt * mt * p1
        + 6.0 * mt * t * (p2 - p1)
        + 3.0 * t * t * (1.0 - p2)
    )


def cubic_bezier_ease(x1, y1, x2, y2, u):
    """Evaluate CSS-style cubic-bezier(x1, y1, x2, y2) at progress u in [0.0, 1.0]."""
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
    """Cached lookup table for fast per-frame cubic Bezier evaluation."""

    def __init__(self, bezier, samples=256):
        self.bezier = tuple(bezier)
        self.samples = max(16, int(samples))
        x1, y1, x2, y2 = self.bezier
        self._table = [
            cubic_bezier_ease(x1, y1, x2, y2, i / self.samples)
            for i in range(self.samples + 1)
        ]

    def eval(self, u):
        u = max(0.0, min(1.0, u))
        if u == 0.0 or u == 1.0:
            return u
        pos = u * self.samples
        idx = min(self.samples - 1, int(pos))
        frac = pos - idx
        v0 = self._table[idx]
        v1 = self._table[idx + 1]
        return v0 + (v1 - v0) * frac


VALID_ORIGINS = {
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

VALID_CLIP_MODES = {
    "rect",
    "rounded",
    "circle",
    "diagonal",
    "blinds",
    "split-v",
    "angle",
}

DEFAULT_OPEN_CONFIG = {
    "duration_ms": 500,
    "bezier": (0.22, 1.25, 0.36, 1.0),
    "clip_mode": "rounded",       # "rect", "rounded", "circle", "diagonal", "blinds", "split-v", "angle"
    "angle_deg": 35.0,            # Used when clip_mode == "angle"
    "corner_radius": 16.0,
    "blinds_count": 6,
    "scale_from": 0.90,
    "scale_to": 1.0,
    "slide_offset": 24.0,
    "edge_glow": False,           # Subtle leading-edge accent highlight while animating
    "glow_color": (0.53, 0.75, 0.82, 0.85),
    "fade": False,
    "reverse_on_close": True,
}

DEFAULT_CLOSE_CONFIG = {
    "duration_ms": 320,
    "bezier": (0.4, 0.0, 1.0, 1.0),
    "clip_mode": "rounded",
    "angle_deg": 35.0,
    "corner_radius": 16.0,
    "blinds_count": 6,
    "scale_from": 1.0,
    "scale_to": 0.94,
    "slide_offset": 14.0,
    "edge_glow": False,
    "glow_color": (0.53, 0.75, 0.82, 0.6),
    "fade": True,
}


def _build_rounded_rect_path(cr, x, y, w, h, r):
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


class LayerSurfaceRevealer(Gtk.Window):
    def __init__(
        self,
        origin="bottom-right",
        open_config=None,
        close_config=None,
        interval_sec=3,
        namespace="cairo-layer-revealer",
    ):
        super().__init__()
        if origin not in VALID_ORIGINS:
            raise ValueError(f"Invalid origin '{origin}'. Expected one of {sorted(VALID_ORIGINS)}")

        self.set_default_size(380, 240)
        self.set_app_paintable(True)
        self.connect("destroy", self._on_destroy)

        GtkLayerShell.init_for_window(self)
        GtkLayerShell.set_layer(self, GtkLayerShell.Layer.TOP)
        GtkLayerShell.set_namespace(self, namespace)
        GtkLayerShell.set_keyboard_mode(self, GtkLayerShell.KeyboardMode.NONE)

        screen = self.get_screen()
        visual = screen.get_rgba_visual()
        if visual is not None and screen.is_composited():
            self.set_visual(visual)

        self.origin = origin
        self.open_cfg = {**DEFAULT_OPEN_CONFIG, **(open_config or {})}
        self.close_cfg = {**DEFAULT_CLOSE_CONFIG, **(close_config or {})}
        self._validate_cfg(self.open_cfg)
        self._validate_cfg(self.close_cfg)

        self._lut_cache = {}
        self._rebuild_luts()

        self.interval_sec = interval_sec

        self.progress = 0.0
        self.scale = self.open_cfg["scale_from"]
        self.shift_factor = 1.0
        self.alpha = 1.0
        self._animating = False

        self._start_progress = 0.0
        self._start_scale = self.scale
        self._start_shift_factor = self.shift_factor
        self._start_alpha = self.alpha

        self.revealed = False
        self.start_time = None
        self.tick_id = None
        self._input_hidden = None

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_top(24)
        box.set_margin_bottom(24)
        box.set_margin_start(24)
        box.set_margin_end(24)

        self.status_label = Gtk.Label(label=f"Origin: {self.origin} | Mode: {self.open_cfg['clip_mode']}")
        btn = Gtk.Button(label="Toggle Now")
        btn.connect("clicked", lambda _: self.toggle())

        box.pack_start(self.status_label, False, False, 0)
        box.pack_start(btn, False, False, 0)
        self.add(box)

        self.connect("realize", self._on_realize)
        self.connect("draw", self.on_draw)

        self._timer_id = None
        if self.interval_sec and self.interval_sec > 0:
            self._timer_id = GLib.timeout_add_seconds(self.interval_sec, self._on_auto_toggle)

    def _get_lut(self, bezier):
        key = tuple(bezier)
        lut = self._lut_cache.get(key)
        if lut is None:
            lut = BezierLUT(key)
            self._lut_cache[key] = lut
        return lut

    def _rebuild_luts(self):
        self._lut_cache.clear()
        self._get_lut(self.open_cfg["bezier"])
        self._get_lut(self.close_cfg["bezier"])

    def _validate_cfg(self, cfg):
        mode = cfg.get("clip_mode")
        if mode not in VALID_CLIP_MODES:
            raise ValueError(f"Invalid clip_mode '{mode}'. Expected one of {sorted(VALID_CLIP_MODES)}")

    def _active_cfg(self):
        if self.revealed or self.open_cfg.get("reverse_on_close", True):
            return self.open_cfg
        return self.close_cfg

    def set_open_config(self, **kwargs):
        self.open_cfg.update(kwargs)
        self._validate_cfg(self.open_cfg)
        self._rebuild_luts()
        self._update_label()
        self.queue_draw()

    def set_close_config(self, **kwargs):
        self.close_cfg.update(kwargs)
        self._validate_cfg(self.close_cfg)
        self._rebuild_luts()
        self.queue_draw()

    def set_origin(self, origin):
        if origin not in VALID_ORIGINS:
            raise ValueError(f"Invalid origin '{origin}'")
        self.origin = origin
        self._update_label()
        self.queue_draw()

    def _update_label(self):
        if hasattr(self, "status_label"):
            self.status_label.set_text(f"Origin: {self.origin} | Mode: {self.open_cfg['clip_mode']}")

    def _on_auto_toggle(self):
        self.toggle()
        return GLib.SOURCE_CONTINUE

    def _on_destroy(self, widget):
        if self._timer_id is not None:
            GLib.source_remove(self._timer_id)
            self._timer_id = None
        if self.tick_id is not None:
            self.remove_tick_callback(self.tick_id)
            self.tick_id = None
        Gtk.main_quit()

    def _on_realize(self, widget):
        self._sync_input_region()

    def _sync_input_region(self):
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

    def toggle(self):
        self.revealed = not self.revealed
        self.start_time = GLib.get_monotonic_time()
        self._start_progress = self.progress
        self._start_scale = self.scale
        self._start_shift_factor = self.shift_factor
        self._start_alpha = self.alpha
        self._animating = True

        if self.tick_id is None:
            self.tick_id = self.add_tick_callback(self._on_tick)

    def _eval_curve(self, cfg, raw_t, is_reverse=False):
        lut = self._get_lut(cfg["bezier"])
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
            self.scale = self._start_scale + (cfg["scale_to"] - self._start_scale) * eased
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
            self.scale = target_scale_hidden + (self._start_scale - target_scale_hidden) * rev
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
            self.scale = self._start_scale + (cfg["scale_to"] - self._start_scale) * eased
            self.shift_factor = self._start_shift_factor + (1.0 - self._start_shift_factor) * eased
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
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    def _origin_anchor_and_shift(self, width, height, slide_offset):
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
        return mapping.get(self.origin, (width * 0.5, height * 0.5, 0.0, 0.0))

    def _angle_wipe_data(self, width, height, angle_deg, p):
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

    def _build_clip_path(self, cr, width, height, ax, ay, cfg):
        """Construct the Cairo path for the active clip_mode without applying cr.clip() yet."""
        mode = cfg["clip_mode"]
        p = max(0.0, min(1.0, self.progress))
        cr.new_path()

        if p <= 0.0:
            cr.rectangle(0.0, 0.0, 0.0, 0.0)
            return

        if mode == "rect":
            if self.origin == "top":
                cr.rectangle(0.0, 0.0, width, height * p)
            elif self.origin == "bottom":
                h = height * p
                cr.rectangle(0.0, height - h, width, h)
            elif self.origin == "left":
                cr.rectangle(0.0, 0.0, width * p, height)
            elif self.origin == "right":
                w = width * p
                cr.rectangle(width - w, 0.0, w, height)
            elif self.origin == "top-left":
                cr.rectangle(0.0, 0.0, width * p, height * p)
            elif self.origin == "top-right":
                w, h = width * p, height * p
                cr.rectangle(width - w, 0.0, w, h)
            elif self.origin == "bottom-left":
                w, h = width * p, height * p
                cr.rectangle(0.0, height - h, w, h)
            elif self.origin == "bottom-right":
                w, h = width * p, height * p
                cr.rectangle(width - w, height - h, w, h)
            else:  # "center"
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

    def on_draw(self, widget, cr):
        width = widget.get_allocated_width()
        height = widget.get_allocated_height()

        cr.save()
        cr.set_operator(cairo.Operator.CLEAR)
        cr.paint()
        cr.restore()

        if not self.revealed and self.progress <= 0.0:
            return True

        cfg = self._active_cfg()
        ax, ay, sx, sy = self._origin_anchor_and_shift(width, height, cfg["slide_offset"])

        cr.save()
        self._build_clip_path(cr, width, height, ax, ay, cfg)
        cr.clip()

        scale = max(0.01, self.scale)
        cr.translate(ax + sx, ay + sy)
        cr.scale(scale, scale)
        cr.translate(-ax, -ay)

        if cfg["fade"]:
            cr.push_group()

        cr.set_source_rgba(0.18, 0.20, 0.25, 1.0)
        cr.paint()

        Gtk.Window.do_draw(widget, cr)

        if cfg["fade"]:
            cr.pop_group_to_source()
            cr.paint_with_alpha(max(0.0, min(1.0, self.alpha)))

        cr.restore()

        if self._animating and cfg.get("edge_glow", False) and 0.0 < self.progress < 1.0:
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


if __name__ == "__main__":
    win = LayerSurfaceRevealer(
        origin="bottom-right",
        open_config={
            "duration_ms": 550,
            "bezier": (0.22, 1.25, 0.36, 1.0),
            "clip_mode": "rounded",
            "angle_deg": 35.0,
            "corner_radius": 18.0,
            "blinds_count": 6,
            "scale_from": 0.90,
            "scale_to": 1.0,
            "slide_offset": 24.0,
            "edge_glow": False,
            "fade": False,
            "reverse_on_close": True,
        },
        close_config={
            "duration_ms": 340,
            "bezier": (0.4, 0.0, 1.0, 1.0),
            "clip_mode": "circle",
            "angle_deg": 35.0,
            "scale_from": 1.0,
            "scale_to": 0.94,
            "slide_offset": 16.0,
            "edge_glow": False,
            "fade": True,
        },
        interval_sec=3,
    )
    win.show_all()
    Gtk.main()