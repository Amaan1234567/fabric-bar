"""A wallpaper selector widget that allows users to preview and
apply different wallpapers for their desktop background.
"""

import os
from threading import Thread

from fabric.utils.helpers import cooldown, exec_shell_command_async, monitor_file
from fabric.widgets.box import Box
from fabric.widgets.wayland import WaylandWindow as Window
from gi.repository import Gdk, GdkPixbuf, GLib  # type: ignore
from loguru import logger
from PIL import Image
from screeninfo import get_monitors

from custom_widgets.animated_revealer import AnimatedRevealerBox
from custom_widgets.wallpaper_carousel import WallpaperCarousel
from services.background_op_service import BackgroundOpService

scale_map = {
    1920: 1280,
    2560: 1080,
    3840: 2560,
}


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

        self._pixbuf_cache: dict[str, GdkPixbuf.Pixbuf] = {}
        self._pending_apply: str | None = None
        self._transition_seq = 0

        self.carousel = WallpaperCarousel(on_activate=self._on_wallpaper_chosen)
        for side in ("top", "bottom", "start", "end"):
            getattr(self.carousel, f"set_margin_{side}")(20)
        self.carousel.show()
        self.content.add(self.carousel)
        self.connect("key-press-event", self._handle_key_press)

        self.wallpaper_folder_monitor = monitor_file(
            self.wallpaper_folder,
            self._process_wallpaper_handler,
            flags="watch-moves",
            initial_call=True,
        )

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
            name
            for name in os.listdir(self.cache_folder)
            if ".gif" not in name.lower()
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

        GLib.idle_add(self._sync_carousel)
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

    def _sync_carousel(self):
        names = sorted(
            name
            for name in os.listdir(self.cache_folder)
            if ".gif" not in name.lower() and name in self._pixbuf_cache
        )
        self.carousel.set_items({name: self._pixbuf_cache[name] for name in names})
        return GLib.SOURCE_REMOVE  # type: ignore

    def _handle_key_press(self, _, key: Gdk.EventKey):
        if self.is_hidden:  # ignore keys while closing
            return True
        if key.keyval == Gdk.KEY_Escape:  # type: ignore
            self.toggle_window()
        elif key.keyval == Gdk.KEY_Right:  # type: ignore
            self.carousel.move(1)
        elif key.keyval == Gdk.KEY_Left:  # type: ignore
            self.carousel.move(-1)
        elif key.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter, Gdk.KEY_space):  # type: ignore
            name = self.carousel.selected()
            if name:
                self._on_wallpaper_chosen(name)
        else:
            return False
        return True

    def _on_wallpaper_chosen(self, name: str):
        if self.is_hidden:
            return
        self._pending_apply = name
        self.toggle_window()

    def _apply_pending(self):
        if self._pending_apply is None:
            return
        path = os.path.join(self.wallpaper_folder, self._pending_apply)
        logger.info(f"changing wallpaper: {self._pending_apply}")
        self._pending_apply = None
        exec_shell_command_async(f"bash -c 'scripts/switch_wallpaper.sh \"{path}\"'")

    def toggle_window(self):
        """Toggle window visibility."""
        self._transition_seq += 1
        seq = self._transition_seq

        if self.is_hidden:
            self.is_hidden = False
            self._apply_pending()
            self.show()
            self.revealer.reveal()
            self.carousel.replay()
            self.carousel.grab_focus()
        else:
            self.is_hidden = True
            self.carousel.stop()
            self.revealer.hide_animated(on_complete=lambda: self._finish_hide(seq))

    def _finish_hide(self, seq: int):
        if seq != self._transition_seq or not self.is_hidden:
            return
        self.hide()
        self._apply_pending()