"""A wallpaper selector widget that allows users to preview and
apply different wallpapers for their desktop background.
"""

import os
from concurrent.futures import Future, ThreadPoolExecutor
from threading import Thread

import gi
from fabric.utils.helpers import cooldown, exec_shell_command_async, monitor_file
from fabric.widgets.box import Box
from fabric.widgets.wayland import WaylandWindow as Window
from gi.repository import Gdk, GdkPixbuf, GLib  # type: ignore
from loguru import logger
from PIL import Image

from custom_widgets.animated_revealer import AnimatedRevealerBox
from custom_widgets.wallpaper_carousel import PARALLAX_ZOOM, WallpaperCarousel
from custom_widgets.wallpaper_expand import CardExpand, load_cover
from services.background_op_service import BackgroundOpService

gi.require_version("GtkLayerShell", "0.1")
from gi.repository import GtkLayerShell  # type: ignore

HEIGHT_FRACTION = 0.8  # share of the screen height the selector takes


class WallpaperSelector(Window):
    """Wallpaper selector widget."""

    def __init__(self, **kwargs):
        # GTK's logical size, so display scaling is taken into account
        monitor = Gdk.Display.get_default().get_monitor(0)
        geometry = monitor.get_geometry()
        self.screen_width = geometry.width
        self.screen_height = geometry.height
        self.pixel_width = geometry.width * monitor.get_scale_factor()
        self.preview_target_height = int(self.screen_height * HEIGHT_FRACTION)
        self.preview_target_width = int(self.preview_target_height * 0.4)

        super().__init__(
            name="wallpaper-selector-window",
            title="wallpaper-selector",
            layer="top",
            anchor="",
            exclusivity="none",
            keyboard_mode="on-demand",
            visible=False,
            type="top-level",
            **kwargs,
        )
        # centre on the whole output so the card position can be computed
        GtkLayerShell.set_exclusive_zone(self, -1)

        self.content = Box(
            name="main-wallpaper-container",
            h_expand=True,
            v_expand=True,
        )
        self.content.set_size_request(
            self.screen_width,
            self.preview_target_height - 32,  # top margin
        )

        home = os.environ.get("HOME", "")
        self.wallpaper_folder = os.path.join(home, "Pictures", "backgrounds")
        self.cache_folder = os.path.join(home, ".cache", "wallpapers_cache")
        os.makedirs(self.wallpaper_folder, exist_ok=True)
        os.makedirs(self.cache_folder, exist_ok=True)

        self._pixbuf_cache: dict[str, GdkPixbuf.Pixbuf] = {}
        self._expanding = False
        self._full: dict[str, Future] = {}  # full-size images, newest last
        self._loader = ThreadPoolExecutor(max_workers=1)

        self.carousel = WallpaperCarousel(
            on_activate=self._on_wallpaper_chosen, on_select=self._preload
        )
        for side in ("top", "bottom", "start", "end"):
            getattr(self.carousel, f"set_margin_{side}")(20)
        self.carousel.show()
        self.content.add(self.carousel)
        self.connect("key-press-event", self._handle_key_press)

        self.wallpaper_folder_monitor = monitor_file(
            self.wallpaper_folder,
            self._process_wallpaper_handler,
            flags="watch-moves",
            initial_call=False,
        )

        # transparent room around the popup so the bounce is not clipped
        self.content.set_margin_top(32)

        self.revealer = AnimatedRevealerBox(
            name="wallpaper-selector-revealer",
            child=self.content,
            origin="bottom",
            open_config={
                "spring": 0.65,  # damping ratio
                "duration_ms": 650,  # settle time
                "corner_radius": 14.0,
                "scale_from": 0.6,
                "slide": True,
                "slide_offset": 24.0,
                "fade": False,
                "collapse_height": False,
            },
            close_config={
                "duration_ms": 320,
                "bezier": (0.36, 0.0, 0.66, -0.56),  # small swell, then shrink
                "overshoot": True,
                "scale_to": 0.6,
                "slide": True,
                "slide_offset": 24.0,
                "corner_radius": 14.0,
                "fade": False,
                "snapshot": True,
            },
        )
        self.children = [self.revealer]
        self.is_hidden = True
        self._process_wallpaper_handler()  # build the cache at shell startup

    @cooldown(1)
    def _process_wallpaper_handler(self, *_):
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
                    GLib.idle_add(
                        self.carousel.set_status,
                        f"Building wallpaper cache… {i + 1} of {total_work}",
                    )
                    try:
                        self._process_wallpaper(wallpaper)
                    except Exception as exc:
                        logger.warning(f"failed to cache {wallpaper}: {exc}")
                    progress = ((i + 1) / total_work) * 100
                    GLib.idle_add(background_op.set_progress, progress)
                    GLib.idle_add(
                        background_op.set_display_text, f"processing {wallpaper}"
                    )
                    logger.debug(f"wallpaper_cache_progress: {progress}")

        names = sorted(
            name for name in os.listdir(self.cache_folder) if ".gif" not in name.lower()
        )
        GLib.idle_add(self._show_names, names)

        # decode outwards from the first card, wrapping round like the carousel
        count = len(names)
        for i in sorted(range(count), key=lambda i: min(i, count - i)):
            name = names[i]
            if name in self._pixbuf_cache:
                continue
            try:
                pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(
                    os.path.join(self.cache_folder, name),
                    self.preview_target_width * 2,
                    self.preview_target_height,
                    preserve_aspect_ratio=True,
                )
            except Exception as exc:
                logger.warning(f"failed to decode pixbuf for {name}: {exc}")
                continue
            self._pixbuf_cache[name] = pixbuf
            GLib.idle_add(self.carousel.set_pixbuf, name, pixbuf)

    def _process_wallpaper(self, wallpaper: str):
        src_path = os.path.join(self.wallpaper_folder, wallpaper)
        dst_path = os.path.join(self.cache_folder, wallpaper)

        target_w = self.pixel_width
        target_h = int(target_w * (9 / 16))

        with Image.open(src_path) as img:
            scaled_wallpaper = img.resize(
                (target_w, target_h), Image.Resampling.LANCZOS
            )
            left = scaled_wallpaper.size[0] // 2 - int(scaled_wallpaper.size[0] * 0.2)
            right = scaled_wallpaper.size[0] // 2 + int(scaled_wallpaper.size[0] * 0.2)
            cropped_image = scaled_wallpaper.crop((left, 0, right, target_h))
            cropped_image.save(dst_path)

    def _show_names(self, names: list[str]):
        self.carousel.set_status("No wallpapers found")
        self.carousel.set_items({n: self._pixbuf_cache.get(n) for n in names})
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

    def _preload(self, name: str) -> Future | None:
        """Start decoding the full image before it is chosen."""
        if self.is_hidden or self.get_window() is None:
            return None
        future = self._full.pop(name, None)
        if future is None:
            monitor = self.get_display().get_monitor_at_window(self.get_window())
            geometry = monitor.get_geometry()
            for old in self._full.values():
                old.cancel()  # only affects loads that have not started
            self._full = {k: f for k, f in self._full.items() if not f.cancelled()}
            future = self._loader.submit(
                load_cover,
                os.path.join(self.wallpaper_folder, name),
                geometry.width,
                geometry.height,
            )
        self._full[name] = future
        while len(self._full) > 3:
            del self._full[next(iter(self._full))]
        return future

    def _on_wallpaper_chosen(self, name: str):
        if self.is_hidden:
            return
        path = os.path.join(self.wallpaper_folder, name)
        card = self.carousel.card_rect()
        origin = self.carousel.translate_coordinates(self, 0, 0)
        if card is None or origin is None:
            self.toggle_window()
            self._apply(path)
            return

        x, y, w, h = card
        card = (x + origin[0], y + origin[1], w, h)
        size = (self.get_allocated_width(), self.get_allocated_height())
        future = self._preload(name)

        self.is_hidden = True  # ignore further input
        self._expanding = True
        self.carousel.stop()

        future.add_done_callback(
            lambda f: GLib.idle_add(self._expand, path, f, card, size)
        )

    def _expand(self, path, future, card, size):
        try:
            pixbuf = future.result()
        except Exception as exc:
            logger.warning(f"failed to load {path}: {exc}")
            self._finish_close()
            self._apply(path)
        else:
            CardExpand(
                pixbuf,
                card,
                size,
                PARALLAX_ZOOM,
                on_shown=self._finish_close,
                on_full=lambda: self._apply(path),
            )
        return GLib.SOURCE_REMOVE

    def _finish_close(self):
        self._expanding = False
        self._full.clear()  # free the decoded images
        self.hide()

    def _apply(self, path: str):
        logger.info(f"changing wallpaper: {path}")
        exec_shell_command_async(f"bash -c 'scripts/switch_wallpaper.sh \"{path}\"'")

    def toggle_window(self):
        """Toggle visibility. The compositor animates the whole window."""
        if self._expanding:
            return
        if self.is_hidden:
            self.is_hidden = False
            self.revealer.reveal_immediate()
            self.show()
            self.carousel.replay()
            self.carousel.grab_focus()
        else:
            self.is_hidden = True
            self.carousel.stop()
            self._full.clear()
            self.hide()
