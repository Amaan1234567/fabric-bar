"""A wallpaper selector widget that allows users to preview and
apply different wallpapers for their desktop background.
"""

import math
import os
from threading import Thread

from fabric.utils.helpers import cooldown, exec_shell_command_async, monitor_file
from fabric.widgets.box import Box
from fabric.widgets.button import Button
from fabric.widgets.eventbox import EventBox
from fabric.widgets.label import Label
from fabric.widgets.scrolledwindow import ScrolledWindow
from fabric.widgets.wayland import WaylandWindow as Window
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk  # type: ignore
from loguru import logger
from PIL import Image
from screeninfo import get_monitors

from custom_widgets.animated_revealer import AnimatedRevealerBox, _cubic_bezier_1d
from services.background_op_service import BackgroundOpService

scale_map = {
    1920: 1280,
    2560: 1080,
    3840: 2560,
}

INITIAL_BATCH_SIZE = 10
STREAM_BATCH_SIZE = 12
NORMAL_CARD_WIDTH = 256
FOCUS_CARD_WIDTH = 512
FOCUS_ANIM_MS = 320
FOCUS_BEZIER = (0.22, 1.0, 0.36, 1.0)  # quick start, soft landing


class WallpaperThumbnail(Gtk.DrawingArea):
    """Draws a cached GdkPixbuf with cover cropping and rounded corners."""

    def __init__(self, pixbuf: GdkPixbuf.Pixbuf | None, radius: float = 12.0):
        super().__init__()
        self._pixbuf = pixbuf
        self._surface = self._make_surface(pixbuf)
        self._radius = radius
        self.set_hexpand(True)
        self.set_vexpand(True)
        self.connect("draw", self._on_draw)

    @staticmethod
    def _make_surface(pixbuf: GdkPixbuf.Pixbuf | None):
        """Convert once, so drawing does not convert the pixbuf every frame."""
        if pixbuf is None:
            return None
        return Gdk.cairo_surface_create_from_pixbuf(pixbuf, 1, None)

    def set_pixbuf(self, pixbuf: GdkPixbuf.Pixbuf | None) -> None:
        if self._pixbuf is pixbuf:
            return
        self._pixbuf = pixbuf
        self._surface = self._make_surface(pixbuf)
        self.queue_draw()

    def _on_draw(self, _widget, cr) -> bool:
        alloc = self.get_allocation()
        w = float(alloc.width)
        h = float(alloc.height)
        if w <= 1.0 or h <= 1.0:
            return False

        r = min(self._radius, w * 0.5, h * 0.5)
        deg = math.pi / 180.0
        cr.new_sub_path()
        cr.arc(w - r, r, r, -90.0 * deg, 0.0 * deg)
        cr.arc(w - r, h - r, r, 0.0 * deg, 90.0 * deg)
        cr.arc(r, h - r, r, 90.0 * deg, 180.0 * deg)
        cr.arc(r, r, r, 180.0 * deg, 270.0 * deg)
        cr.close_path()
        cr.clip()

        if self._pixbuf is None:
            cr.set_source_rgb(0.15, 0.15, 0.15)
            cr.paint()
            return True

        pw = float(self._pixbuf.get_width())
        ph = float(self._pixbuf.get_height())
        if pw <= 0 or ph <= 0:
            return False

        scale = max(w / pw, h / ph)
        draw_w = pw * scale
        draw_h = ph * scale
        offset_x = (w - draw_w) * 0.5
        offset_y = (h - draw_h) * 0.5

        cr.save()
        cr.translate(offset_x, offset_y)
        cr.scale(scale, scale)
        cr.set_source_surface(self._surface, 0.0, 0.0)
        cr.paint()
        cr.restore()
        return True


class WallpaperButton(Button):
    """Button widget for wallpapers with smooth focus width interpolation."""

    def __init__(
        self,
        wallpaper_folder,
        child,
        wallpaper_name,
        normal_width: int = NORMAL_CARD_WIDTH,
        focus_width: int = FOCUS_CARD_WIDTH,
        **kwargs,
    ):
        super().__init__(
            name="wallpaper-button",
            child=child,
            **kwargs,
        )

        self.wallpaper_folder = wallpaper_folder
        self.wallpaper_name = wallpaper_name
        self._normal_width = normal_width
        self._focus_width = focus_width
        self._progress = 0.0
        self._target = 0.0
        self._anim_from = 0.0
        self._anim_start_us = 0
        self._tick_id: int | None = None
        self._last_applied_width: int | None = None
        self._freeze_focus_anim = False

        self._apply_width(force=True)
        self.connect("focus-in-event", self._on_focus_in)
        self.connect("focus-out-event", self._on_focus_out)
        self.connect("destroy", self._on_destroy)

    def _on_destroy(self, _widget):
        if self._tick_id is not None:
            self.remove_tick_callback(self._tick_id)
            self._tick_id = None

    def freeze_for_hide(self):
        """Stop width ticks and keep current visual size during hide animation."""
        if self._tick_id is not None:
            self.remove_tick_callback(self._tick_id)
            self._tick_id = None
        self._freeze_focus_anim = True

    def reset_after_hide(self):
        """Reset width/progress while hidden so no layout shift occurs on close."""
        if self._tick_id is not None:
            self.remove_tick_callback(self._tick_id)
            self._tick_id = None
        self._freeze_focus_anim = False
        self._progress = 0.0
        self._target = 0.0
        self._apply_width(force=True)

    def unfreeze_for_show(self):
        """Resume width animation and move towards the current focus state."""
        self._freeze_focus_anim = False
        self._animate_to(1.0 if self.has_focus() else 0.0)

    def _on_focus_in(self, _widget, _event):
        if self._freeze_focus_anim:
            return False
        self._animate_to(1.0)
        return False

    def _on_focus_out(self, _widget, _event):
        if self._freeze_focus_anim:
            return False
        self._animate_to(0.0)
        return False

    def _animate_to(self, target: float):
        if self._freeze_focus_anim:
            return
        if self._tick_id is not None and target == self._target:
            return  # already heading there
        # start from the current width, so interrupting stays smooth
        self._anim_from = self._progress
        self._target = target
        self._anim_start_us = 0
        if self._tick_id is None and self._progress != target:
            self._tick_id = self.add_tick_callback(self._on_tick)

    def _on_tick(self, _widget, frame_clock) -> bool:
        if self._freeze_focus_anim:
            self._tick_id = None
            return False
        now_us = frame_clock.get_frame_time()
        if self._anim_start_us == 0:
            self._anim_start_us = now_us
        t = min(1.0, (now_us - self._anim_start_us) / (FOCUS_ANIM_MS * 1000))
        eased = _cubic_bezier_1d(t, *FOCUS_BEZIER)
        self._progress = self._anim_from + (self._target - self._anim_from) * eased
        self._apply_width()
        if t >= 1.0:
            self._tick_id = None
            return False
        return True

    def _apply_width(self, force: bool = False):
        width = round(
            self._normal_width
            + (self._focus_width - self._normal_width) * self._progress
        )
        if not force and width == self._last_applied_width:
            return
        self._last_applied_width = width
        child = self.get_child()
        if child is not None:
            child.set_size_request(width, -1)

    def apply_wallpaper(self):
        wallpaper_path = os.path.join(self.wallpaper_folder, self.wallpaper_name)
        logger.info(f"changing wallpaper: {self.wallpaper_name}")
        exec_shell_command_async(
            f"bash -c 'scripts/switch_wallpaper.sh \"{wallpaper_path}\"'"
        )


class WallpaperSelector(Window):
    """Wallpaper selector widget."""

    def __init__(self, **kwargs):
        monitor = get_monitors()[0]
        self.screen_width = monitor.width
        self.screen_height = monitor.height
        base_width = scale_map.get(self.screen_width, self.screen_width)
        self.preview_target_width = int(base_width * 0.2)
        self.preview_target_height = int(base_width * (9 / 16))

        super().__init__(
            name="wallpaper-selector-window",
            title="wallpaper-selector",
            layer="top",
            anchor="",
            exclusivity="auto",
            keyboard_mode="on-demand",
            visible=False,
            type="top-level",
            **kwargs,
        )

        self.content = Box(
            name="main-wallpaper-container",
            h_expand=True,
            v_expand=True,
        )
        self.content.set_size_request(
            self.preview_target_width * 5 + 130, self.preview_target_height + 55
        )

        home = os.environ.get("HOME", "")
        self.wallpaper_folder = os.path.join(home, "Pictures", "backgrounds")
        self.cache_folder = os.path.join(home, ".cache", "wallpapers_cache")
        os.makedirs(self.wallpaper_folder, exist_ok=True)
        os.makedirs(self.cache_folder, exist_ok=True)

        self._buttons_by_name: dict[str, WallpaperButton] = {}
        self._thumbs_by_name: dict[str, WallpaperThumbnail] = {}
        self._pixbuf_cache: dict[str, GdkPixbuf.Pixbuf] = {}
        self._current_order: list[str] = []

        self._stream_source_id: int | None = None
        self._focus_source_id: int | None = None
        self._pending_apply: WallpaperButton | None = None
        self._pending_sync = False
        self._animating = False
        self._transition_seq = 0

        self.wallpaper_folder_monitor = monitor_file(
            self.wallpaper_folder,
            self._process_wallpaper_handler,
            flags="watch-moves",
            initial_call=True,
        )

        self.scrolling_container = ScrolledWindow(
            name="wallpaper-scroll-container", h_expand=True
        )
        self.scrolling_container.set_can_focus(False)

        self.event_box = EventBox(child=self.scrolling_container, h_expand=True)
        self.event_box.set_can_focus(False)
        self.connect("key-press-event", self._handle_key_press)

        self.buttons_box = Box(
            name="wallpapers-container", orientation="h", spacing=20, h_expand=True
        )

        self.scrolling_container.children = [self.buttons_box]
        self.content.add(self.event_box)

        # transparent room around the popup so the bounce is not clipped
        self.content.set_margin_top(32)
        self.content.set_margin_start(24)
        self.content.set_margin_end(24)

        self.revealer = AnimatedRevealerBox(
            name="wallpaper-selector-revealer",
            child=self.content,
            origin="bottom",
            open_config={
                "spring": 0.5,  # damping ratio
                "duration_ms": 650,  # settle time
                "corner_radius": 14.0,
                "scale_from": 0.84,
                "slide": True,
                "slide_offset": 24.0,
                "fade": False,
                "collapse_height": False,
            },
            close_config={
                "duration_ms": 320,
                "bezier": (0.36, 0.0, 0.66, -0.56),  # small swell, then shrink
                "overshoot": True,
                "scale_to": 0.84,
                "slide": True,
                "slide_offset": 24.0,
                "corner_radius": 14.0,
                "fade": False,
                "snapshot": True,
            },
        )
        self.children = [self.revealer]
        self.is_hidden = True

    @cooldown(1)
    def _process_wallpaper_handler(self):
        Thread(target=self._process_new_wallpapers, daemon=True).start()

    def _handle_key_press(self, _, key: Gdk.EventKey):
        if self.is_hidden:  # ignore keys while closing
            return True
        if key.keyval == Gdk.KEY_Escape:  # type: ignore
            self.toggle_window()
            return True
        if key.keyval == Gdk.KEY_Right:  # type: ignore
            self._navigate_buttons(1)
            return True
        if key.keyval == Gdk.KEY_Left:  # type: ignore
            self._navigate_buttons(-1)
            return True
        return False

    def _navigate_buttons(self, direction: int):
        """Custom keyboard navigation for buttons box."""
        buttons = [
            child
            for child in self.buttons_box.children
            if isinstance(child, WallpaperButton)
        ]
        if not buttons:
            return

        current_idx = next((i for i, btn in enumerate(buttons) if btn.has_focus()), -1)
        target_idx = (
            0
            if current_idx == -1
            else max(0, min(len(buttons) - 1, current_idx + direction))
        )
        buttons[target_idx].grab_focus()

    def _process_new_wallpapers(self):
        wallpapers = set(os.listdir(self.wallpaper_folder))
        cache = set(os.listdir(self.cache_folder))
        logger.info("detected change in wallpaper folder, checking for new wallpapers")

        unprocessed_wallpapers = sorted(
            name for name in wallpapers if name not in cache
        )

        if unprocessed_wallpapers:
            service = BackgroundOpService()
            background_op = service.set_background_op(
                "wallpaper_cache_build", "building wallpaper cache", 0
            )
            if background_op is None:
                background_op = service.get_background_op("wallpaper_cache_build")
                if background_op:
                    background_op.connect(
                        "op_complete", self._process_wallpaper_handler
                    )
                    return
            else:
                total_work = len(unprocessed_wallpapers)
                for i, wallpaper in enumerate(unprocessed_wallpapers):
                    self._process_wallpaper(wallpaper)
                    progress = ((i + 1) / total_work) * 100
                    GLib.idle_add(background_op.set_progress, progress)
                    GLib.idle_add(
                        background_op.set_display_text, f"processing {wallpaper}"
                    )
                    logger.debug(f"wallpaper_cache_progress: {progress}")

        cache_images = sorted(
            name for name in os.listdir(self.cache_folder) if ".gif" not in name.lower()
        )
        for name in cache_images:
            if name not in self._pixbuf_cache:
                path = os.path.join(self.cache_folder, name)
                try:
                    pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(
                        path,
                        self.preview_target_width * 2,
                        self.preview_target_height,
                        preserve_aspect_ratio=True,
                    )
                    self._pixbuf_cache[name] = pixbuf
                except Exception as exc:
                    logger.warning(f"failed to decode pixbuf for {name}: {exc}")

        GLib.idle_add(self._request_sync_buttons)
        return True

    def _process_wallpaper(self, wallpaper: str):
        src_path = os.path.join(self.wallpaper_folder, wallpaper)
        dst_path = os.path.join(self.cache_folder, wallpaper)

        target_w = scale_map.get(self.screen_width, self.screen_width)
        target_h = int(target_w * (9 / 16))

        with Image.open(src_path) as img:
            scaled_wallpaper = img.resize(
                (target_w, target_h), Image.Resampling.LANCZOS
            )
            left = scaled_wallpaper.size[0] // 2 - int(scaled_wallpaper.size[0] * 0.2)
            right = scaled_wallpaper.size[0] // 2 + int(scaled_wallpaper.size[0] * 0.2)
            cropped_image = scaled_wallpaper.crop((left, 0, right, target_h))
            cropped_image.save(dst_path)

    def _get_or_load_pixbuf(self, image_file_name: str) -> GdkPixbuf.Pixbuf | None:
        cached = self._pixbuf_cache.get(image_file_name)
        if cached is not None:
            return cached
        cache_path = os.path.join(self.cache_folder, image_file_name)
        try:
            pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(
                cache_path,
                self.preview_target_width * 2,
                self.preview_target_height,
                preserve_aspect_ratio=True,
            )
            self._pixbuf_cache[image_file_name] = pixbuf
            return pixbuf
        except Exception as exc:
            logger.warning(f"failed to load pixbuf for {image_file_name}: {exc}")
            return None

    def _build_wallpaper_button(self, image_file_name: str) -> WallpaperButton:
        pixbuf = self._get_or_load_pixbuf(image_file_name)
        if pixbuf is None:
            logger.warning(f"pixbuf is None for {image_file_name}")

        thumb = WallpaperThumbnail(pixbuf=pixbuf, radius=12.0)
        self._thumbs_by_name[image_file_name] = thumb

        box = Box(
            name="wallpaper-container",
            orientation="v",
            children=[thumb],
            h_expand=True,
            v_expand=True,
        )
        button = WallpaperButton(
            wallpaper_folder=self.wallpaper_folder,
            wallpaper_name=image_file_name,
            child=box,
            normal_width=NORMAL_CARD_WIDTH,
            focus_width=FOCUS_CARD_WIDTH,
        )
        button.connect("clicked", self._on_wallpaper_clicked)
        button.show_all()
        return button

    def _on_wallpaper_clicked(self, button: WallpaperButton):
        if self.is_hidden:  # ignore clicks while closing
            return
        self._pending_apply = button
        self.toggle_window()

    def _apply_pending(self):
        if self._pending_apply is not None:
            self._pending_apply.apply_wallpaper()
            self._pending_apply = None

    def _cancel_stream(self):
        if self._stream_source_id is not None:
            GLib.source_remove(self._stream_source_id)
            self._stream_source_id = None

    def _cancel_focus(self):
        if self._focus_source_id is not None:
            GLib.source_remove(self._focus_source_id)
            self._focus_source_id = None

    def _request_sync_buttons(self):
        if self._animating:
            self._pending_sync = True
            return GLib.SOURCE_REMOVE  # type: ignore
        self._sync_buttons()
        return GLib.SOURCE_REMOVE  # type: ignore

    def _sync_buttons(self):
        """Incrementally sync buttons without reordering or re-showing settled items."""
        self._pending_sync = False
        self._cancel_stream()

        images = sorted(
            name for name in os.listdir(self.cache_folder) if ".gif" not in name.lower()
        )
        desired = set(images)

        for name in list(self._buttons_by_name.keys()):
            if name not in desired:
                btn = self._buttons_by_name.pop(name)
                self._thumbs_by_name.pop(name, None)
                self._pixbuf_cache.pop(name, None)
                self.buttons_box.remove(btn)
                btn.destroy()

        if not images:
            for child in list(self.buttons_box.children):
                self.buttons_box.remove(child)
                child.destroy()
            self._current_order = []
            lbl = Label(
                name="loading-label",
                label="No wallpapers found...",
                h_align="center",
                v_align="center",
                h_expand=True,
                v_expand=True,
            )
            lbl.show()
            self.buttons_box.add(lbl)
            return

        for child in list(self.buttons_box.children):
            if not isinstance(child, WallpaperButton):
                self.buttons_box.remove(child)
                child.destroy()

        for name, thumb in self._thumbs_by_name.items():
            cached = self._pixbuf_cache.get(name)
            if cached is not None:
                thumb.set_pixbuf(cached)

        missing = [name for name in images if name not in self._buttons_by_name]
        if missing:
            initial = missing[:INITIAL_BATCH_SIZE]
            remaining = missing[INITIAL_BATCH_SIZE:]

            for name in initial:
                btn = self._build_wallpaper_button(name)
                self._buttons_by_name[name] = btn
                self.buttons_box.add(btn)

            if remaining:
                self._stream_source_id = GLib.idle_add(
                    self._append_button_batch, remaining, 0
                )

        if images != self._current_order:
            for idx, name in enumerate(images):
                btn = self._buttons_by_name.get(name)
                if btn is not None and btn.get_parent() is self.buttons_box:
                    self.buttons_box.reorder_child(btn, idx)
            self._current_order = list(images)

        if not self.is_hidden and not self._animating:
            self._schedule_focus(self._transition_seq)

    def _append_button_batch(self, images: list[str], start_idx: int):
        if self._animating:
            self._pending_sync = True
            self._stream_source_id = None
            return GLib.SOURCE_REMOVE  # type: ignore

        end_idx = min(start_idx + STREAM_BATCH_SIZE, len(images))
        for i in range(start_idx, end_idx):
            name = images[i]
            if name in self._buttons_by_name:
                continue
            btn = self._build_wallpaper_button(name)
            self._buttons_by_name[name] = btn
            self.buttons_box.add(btn)

        if end_idx < len(images):
            self._stream_source_id = GLib.idle_add(
                self._append_button_batch, images, end_idx
            )
        else:
            self._stream_source_id = None
        return GLib.SOURCE_REMOVE  # type: ignore

    def _schedule_focus(self, seq: int):
        self._cancel_focus()
        self._focus_source_id = GLib.idle_add(self._activate_focus, seq)

    def toggle_window(self):
        """Toggle window visibility with serialized transitions."""
        self._transition_seq += 1
        seq = self._transition_seq

        self._cancel_focus()

        if self.is_hidden:
            self.is_hidden = False
            self._animating = True
            # reopened before the close finished: apply the choice now
            self._apply_pending()
            for btn in self._buttons_by_name.values():
                btn.freeze_for_hide()
            self.show()
            self._start_reveal(seq)
        else:
            self.is_hidden = True
            self._animating = True
            for btn in self._buttons_by_name.values():
                btn.freeze_for_hide()
            self.revealer.hide_animated(on_complete=lambda: self._finish_hide(seq))

    def _start_reveal(self, seq: int):
        self.revealer.reveal(on_complete=lambda: self._on_open_settled(seq))
        self._expand_focused_card()

    def _expand_focused_card(self):
        """Start the card animation together with the window reveal."""
        cards = [c for c in self.buttons_box.children if isinstance(c, WallpaperButton)]
        for card in cards:
            card.unfreeze_for_show()
        if cards and not cards[0].has_focus():
            cards[0].grab_focus()

    def _on_open_settled(self, seq: int):
        if seq != self._transition_seq or self.is_hidden:
            return GLib.SOURCE_REMOVE  # type: ignore
        self._animating = False
        for btn in self._buttons_by_name.values():
            btn.unfreeze_for_show()
        self._schedule_focus(seq)
        if self._pending_sync:
            self._sync_buttons()
        return GLib.SOURCE_REMOVE  # type: ignore

    def _finish_hide(self, seq: int):
        if seq != self._transition_seq or not self.is_hidden:
            return GLib.SOURCE_REMOVE  # type: ignore
        self.hide()
        self.set_focus(None)  # must come before reset_after_hide
        for btn in self._buttons_by_name.values():
            btn.reset_after_hide()
        self._apply_pending()
        self._animating = False
        if self._pending_sync:
            self._sync_buttons()
        return GLib.SOURCE_REMOVE  # type: ignore

    def _activate_focus(self, seq: int):
        self._focus_source_id = None
        if seq != self._transition_seq or self.is_hidden or self._animating:
            return GLib.SOURCE_REMOVE  # type: ignore
        if not self.get_mapped():
            return GLib.SOURCE_REMOVE  # type: ignore
        for child in self.buttons_box.children:
            if isinstance(child, WallpaperButton):
                if not child.has_focus():
                    child.grab_focus()
                break
        return GLib.SOURCE_REMOVE  # type: ignore
