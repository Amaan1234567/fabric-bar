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

DEFAULT_OPEN_CONFIG = {
    "duration_ms": 500,
    "bezier": (0.34, 1.45, 0.64, 1.0),
    "scale_from": 0.88,
    "scale_to": 1.0,
    "slide_offset": 28.0,
    "fade": False,
    "reverse_on_close": True,  # True = exact reverse of open curve; False = use close_config directly
}

DEFAULT_CLOSE_CONFIG = {
    "duration_ms": 300,
    "bezier": (0.4, 0.0, 1.0, 1.0),
    "scale_from": 1.0,
    "scale_to": 0.94,
    "slide_offset": 16.0,
    "fade": True,
}


class LayerSurfaceRevealer(Gtk.Window):
    def __init__(
        self,
        origin="bottom-right",
        open_config=None,
        close_config=None,
        interval_sec=5,
        namespace="cairo-layer-revealer",
    ):
        super().__init__()
        if origin not in VALID_ORIGINS:
            raise ValueError(f"Invalid origin '{origin}'. Expected one of {sorted(VALID_ORIGINS)}")

        self.set_default_size(360, 220)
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
        self.interval_sec = interval_sec

        # Current visual animation state
        self.progress = 0.0
        self.scale = self.open_cfg["scale_from"]
        self.shift_factor = 1.0  # 1.0 = full slide_offset away from rest, 0.0 = at rest
        self.alpha = 1.0

        # Snapshot at the moment a transition starts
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

        label = Gtk.Label(label=f"Origin: {self.origin}")
        btn = Gtk.Button(label="Toggle Now")
        btn.connect("clicked", lambda _: self.toggle())

        box.pack_start(label, False, False, 0)
        box.pack_start(btn, False, False, 0)
        self.add(box)

        self.connect("realize", self._on_realize)
        self.connect("draw", self.on_draw)

        self._timer_id = None
        if self.interval_sec and self.interval_sec > 0:
            self._timer_id = GLib.timeout_add_seconds(self.interval_sec, self._on_auto_toggle)

    def set_open_config(self, **kwargs):
        self.open_cfg.update(kwargs)

    def set_close_config(self, **kwargs):
        self.close_cfg.update(kwargs)

    def set_origin(self, origin):
        if origin not in VALID_ORIGINS:
            raise ValueError(f"Invalid origin '{origin}'")
        self.origin = origin
        self.queue_draw()

    def _on_auto_toggle(self):
        self.toggle()
        return GLib.SOURCE_CONTINUE

    def _on_destroy(self, widget):
        if self._timer_id is not None:
            GLib.source_remove(self._timer_id)
            self._timer_id = None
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

        if self.tick_id is None:
            self.tick_id = self.add_tick_callback(self._on_tick)

    def _eval_curve(self, cfg, raw_t, is_reverse=False):
        x1, y1, x2, y2 = cfg["bezier"]
        u = (1.0 - raw_t) if is_reverse else raw_t
        return cubic_bezier_ease(x1, y1, x2, y2, u)

    def _on_tick(self, widget, frame_clock):
        now = GLib.get_monotonic_time()
        elapsed_ms = (now - self.start_time) / 1000.0

        if self.revealed:
            cfg = self.open_cfg
            duration = max(1, cfg["duration_ms"])
            raw_t = min(1.0, elapsed_ms / duration)
            eased = self._eval_curve(cfg, raw_t, is_reverse=False)

            # Opening goes from current state -> target open state (progress=1, scale=scale_to, shift=0, alpha=1)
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
            # Exact time-reversed replay of the opening curve/scale/slide
            cfg = self.open_cfg
            duration = max(1, cfg["duration_ms"])
            raw_t = min(1.0, elapsed_ms / duration)
            rev = self._eval_curve(cfg, raw_t, is_reverse=True)

            self.progress = self._start_progress * rev
            target_scale_hidden = cfg["scale_from"]
            self.scale = target_scale_hidden + (self._start_scale - target_scale_hidden) * rev
            self.shift_factor = self._start_shift_factor * rev
            self.alpha = (1.0 - rev) * 0.0 + rev * self._start_alpha if cfg["fade"] else 1.0

            done = raw_t >= 1.0
            if done:
                self.progress = 0.0
                self.scale = cfg["scale_from"]
                self.shift_factor = 1.0
                self.alpha = 0.0 if cfg["fade"] else 1.0

        else:
            # Independent closing animation parameters
            cfg = self.close_cfg
            duration = max(1, cfg["duration_ms"])
            raw_t = min(1.0, elapsed_ms / duration)
            eased = self._eval_curve(cfg, raw_t, is_reverse=False)

            self.progress = self._start_progress * (1.0 - eased)
            self.scale = self._start_scale + (cfg["scale_to"] - self._start_scale) * eased
            # shift_factor goes from current _start_shift_factor -> 1.0 (away from rest)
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
            self.tick_id = None
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    def _origin_geometry(self, width, height):
        """Return (ax, ay, shift_x, shift_y, clip_rect) for current origin and state."""
        active_cfg = self.open_cfg if (self.revealed or self.open_cfg.get("reverse_on_close", True)) else self.close_cfg
        c = max(0.0, min(1.0, self.progress))
        d = active_cfg["slide_offset"] * self.shift_factor

        if self.origin == "top":
            ax, ay = width * 0.5, 0.0
            sx, sy = 0.0, -d
            clip = (0.0, 0.0, width, height * c)
        elif self.origin == "bottom":
            ax, ay = width * 0.5, height
            sx, sy = 0.0, d
            h = height * c
            clip = (0.0, height - h, width, h)
        elif self.origin == "left":
            ax, ay = 0.0, height * 0.5
            sx, sy = -d, 0.0
            clip = (0.0, 0.0, width * c, height)
        elif self.origin == "right":
            ax, ay = width, height * 0.5
            sx, sy = d, 0.0
            w = width * c
            clip = (width - w, 0.0, w, height)
        elif self.origin == "top-left":
            ax, ay = 0.0, 0.0
            sx, sy = -d, -d
            clip = (0.0, 0.0, width * c, height * c)
        elif self.origin == "top-right":
            ax, ay = width, 0.0
            sx, sy = d, -d
            w, h = width * c, height * c
            clip = (width - w, 0.0, w, h)
        elif self.origin == "bottom-left":
            ax, ay = 0.0, height
            sx, sy = -d, d
            w, h = width * c, height * c
            clip = (0.0, height - h, w, h)
        elif self.origin == "bottom-right":
            ax, ay = width, height
            sx, sy = d, d
            w, h = width * c, height * c
            clip = (width - w, height - h, w, h)
        else:  # "center"
            ax, ay = width * 0.5, height * 0.5
            sx, sy = 0.0, 0.0
            w, h = width * c, height * c
            clip = ((width - w) * 0.5, (height - h) * 0.5, w, h)

        return ax, ay, sx, sy, clip

    def on_draw(self, widget, cr):
        width = widget.get_allocated_width()
        height = widget.get_allocated_height()

        cr.save()
        cr.set_operator(cairo.Operator.CLEAR)
        cr.paint()
        cr.restore()

        if not self.revealed and self.progress <= 0.0:
            return True

        ax, ay, sx, sy, (rx, ry, rw, rh) = self._origin_geometry(width, height)

        cr.save()
        if rw > 0.0 and rh > 0.0:
            cr.rectangle(rx, ry, rw, rh)
            cr.clip()

        scale = max(0.01, self.scale)
        cr.translate(ax + sx, ay + sy)
        cr.scale(scale, scale)
        cr.translate(-ax, -ay)

        # Draw into a temporary group if fading so background + widgets fade together as one layer
        use_fade = self.open_cfg["fade"] if (self.revealed or self.open_cfg.get("reverse_on_close", True)) else self.close_cfg["fade"]
        if use_fade:
            cr.push_group()

        cr.set_source_rgba(0.18, 0.20, 0.25, 1.0)
        cr.paint()

        Gtk.Window.do_draw(widget, cr)

        if use_fade:
            cr.pop_group_to_source()
            cr.paint_with_alpha(max(0.0, min(1.0, self.alpha)))

        cr.restore()
        return True


if __name__ == "__main__":
    win = LayerSurfaceRevealer(
        origin="bottom-right",
        open_config={
            "duration_ms": 500,
            "bezier": (0.34, 1.45, 0.64, 1.0),  # Bouncy overshoot open
            "scale_from": 0.85,
            "scale_to": 1.0,
            "slide_offset": 28.0,
            "fade": False,
            "reverse_on_close": False,  # Set True if you want exact mirror-reverse of open
        },
        close_config={
            "duration_ms": 260,
            "bezier": (0.4, 0.0, 1.0, 1.0),    # Crisp accelerate-out close
            "scale_from": 1.0,
            "scale_to": 0.95,
            "slide_offset": 14.0,
            "fade": True,
        },
        interval_sec=5,
    )
    win.show_all()
    Gtk.main()