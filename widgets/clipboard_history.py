"""widget to show clipboard history"""

import hashlib
import os
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor

from fabric.utils.helpers import exec_shell_command_async
from fabric.widgets.box import Box
from fabric.widgets.button import Button
from fabric.widgets.entry import Entry
from fabric.widgets.eventbox import EventBox
from fabric.widgets.label import Label
from fabric.widgets.scrolledwindow import ScrolledWindow
from fabric.widgets.wayland import WaylandWindow as Window
from gi.repository import Gdk, GdkPixbuf, GLib  # type: ignore
from loguru import logger
from rapidfuzz.process import extract

from custom_widgets.image_rounded import CustomImage
from utils.helper_functions import truncate

IMAGE_PATTERN = re.compile(r"^[0-9]+\s+\[\[ binary.*(jpg|jpeg|png|bmp)")
THUMB_WIDTH, THUMB_HEIGHT = 720, 405
PAGE_SIZE = 30  # rows added at a time
PRELOAD_DELAY_S = 6  # wait until the shell has finished starting
THUMB_DIR = os.path.join(GLib.get_user_cache_dir(), "clipboard_thumbs")


def _thumb_name(line: str) -> str:
    return hashlib.sha1(line.encode()).hexdigest() + ".png"


class ClipboardButton(Button):
    """One history entry. Images start as an empty box of the final size."""

    def __init__(self, line: str, on_chosen):
        self.line = line
        self.item_id, _, preview = line.partition("\t")
        self.is_image = bool(IMAGE_PATTERN.match(line))
        self.requested = False

        if self.is_image:
            self.holder = Box(h_align="center", v_align="center")
            self.holder.set_size_request(THUMB_WIDTH, THUMB_HEIGHT)
            child, extra = self.holder, {}
        else:
            child = Label(label=truncate(preview.strip(), 70), h_align="start")
            extra = {"h_align": "fill", "h_expand": True}

        super().__init__(
            name="clipboard-element",
            child=child,
            on_clicked=lambda _btn: on_chosen(self.item_id),
            **extra,
        )
        self.show_all()

    def set_thumbnail(self, pixbuf: GdkPixbuf.Pixbuf):
        image = CustomImage(
            name="clipboard-image", pixbuf=pixbuf, size=[THUMB_WIDTH, THUMB_HEIGHT]
        )
        self.holder.add(image)
        image.show()


class ClipboardHistory(Window):
    """widget to show clipboard history"""

    def __init__(self, **kwargs):
        super().__init__(
            name="clipboard-history-window",
            title="clipboard_history",
            layer="top",
            anchor="center",
            exclusivity="auto",
            keyboard_mode="exclusive",
            visible=False,
            type="top-level",
            **kwargs,
        )
        self.is_hidden = True
        # one worker: parallel decoding only competes with the UI on a slow CPU
        self._executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="cliphist"
        )
        self._lines: list[str] = []  # full history, newest first
        self._matches: list[str] = []  # after the search filter
        self._rows: dict[str, ClipboardButton] = {}  # kept between openings
        self._limit = PAGE_SIZE
        self._check_queued = False

        self.scrolled_window = ScrolledWindow(
            name="clipboard-history-scrolled-window",
            orientation="h",
            min_content_size=(740, 600),
            max_content_size=(740, 600),
        )
        self.element_box = Box(
            name="clipboard-history-content", orientation="v", spacing=10
        )
        self.search_box = Entry(
            name="clipboard-history-search-box", placeholder="Search clipboard"
        )
        self.search_box.connect("changed", self._process_search)
        self.content = Box(orientation="v", v_expand=True, h_align="fill")
        self.content.add(self.search_box)
        self.scrolled_window.add(self.element_box)
        self.content.add(self.scrolled_window)
        self.event_box = EventBox(child=self.content)
        self.event_box.connect("key-release-event", self._handle_key_press)
        self.add(self.event_box)

        adjustment = self.scrolled_window.get_vadjustment()
        adjustment.connect("value-changed", self._queue_check)
        self.element_box.connect("size-allocate", self._queue_check)
        GLib.timeout_add_seconds(PRELOAD_DELAY_S, self._preload)

    def _preload(self):
        """Refresh the list in the background so opening is never empty."""
        self._executor.submit(self._fetch_list)
        return False

    def show(self):
        super().show()
        self.grab_focus()

    def _handle_key_press(self, _, key: Gdk.EventKey):
        if key.keyval == Gdk.KEY_Escape:  # type: ignore
            self.toggle_window()
        return True

    def _choose(self, item_id: str):
        exec_shell_command_async(f'bash -c "cliphist decode {item_id} | wl-copy"')
        self.toggle_window()

    # ── history list (one subprocess per opening) ──

    def _fetch_list(self):
        result = subprocess.run(
            ["cliphist", "list"],
            capture_output=True,
            text=True,
            errors="replace",
            check=False,
        )
        if result.returncode != 0:
            logger.warning(f"cliphist list failed: {result.stderr}")
            return
        lines = [line for line in result.stdout.split("\n") if line.strip()]
        GLib.idle_add(self._set_lines, lines)

        # drop thumbnails of entries that have left the history
        if os.path.isdir(THUMB_DIR):
            keep = {_thumb_name(line) for line in lines}
            for name in os.listdir(THUMB_DIR):
                if name not in keep:
                    os.remove(os.path.join(THUMB_DIR, name))

    def _set_lines(self, lines: list[str]):
        if lines != self._lines:
            self._lines = lines
            current = set(lines)
            for line in list(self._rows):
                if line not in current:
                    self._rows.pop(line).destroy()
            self._apply_filter()
        if self.is_hidden:  # have the first two images ready too
            images = [r for r in self.element_box.children if r.is_image]
            for row in images[:2]:
                if not row.requested:
                    row.requested = True
                    self._executor.submit(self._load_thumbnail, row)
        return False

    def _apply_filter(self):
        query = self.search_box.get_text().strip()
        if query:
            choices = {
                line: line.partition("\t")[2] for line in self._lines
            }
            found = extract(query, choices, limit=50)
            matched = {match[2] for match in found if match[1] > 0}
            self._matches = [line for line in self._lines if line in matched]
        else:
            self._matches = self._lines
        self._render()

    def _process_search(self, _entry):
        self._limit = PAGE_SIZE
        self.scrolled_window.get_vadjustment().set_value(0)
        self._apply_filter()

    def _render(self):
        for child in list(self.element_box.children):
            self.element_box.remove(child)  # removed, not destroyed
        for line in self._matches[: self._limit]:
            row = self._rows.get(line)
            if row is None:
                row = self._rows[line] = ClipboardButton(line, self._choose)
            self.element_box.add(row)

    # ── load only what is on screen ──

    def _queue_check(self, *_args):
        if not self._check_queued:
            self._check_queued = True
            GLib.idle_add(self._check_visible)

    def _check_visible(self):
        self._check_queued = False
        if self.is_hidden:
            return False
        adjustment = self.scrolled_window.get_vadjustment()
        top = adjustment.get_value()
        bottom = top + adjustment.get_page_size()

        for row in self.element_box.children:
            if not row.is_image or row.requested:
                continue
            area = row.get_allocation()
            if area.height > 1 and area.y < bottom and area.y + area.height > top:
                row.requested = True
                self._executor.submit(self._load_thumbnail, row)

        near_end = bottom >= adjustment.get_upper() - adjustment.get_page_size()
        if near_end and self._limit < len(self._matches):
            self._limit += PAGE_SIZE
            self._render()
        return False

    def _load_thumbnail(self, row: ClipboardButton):
        try:
            path = os.path.join(THUMB_DIR, _thumb_name(row.line))
            if os.path.exists(path):
                pixbuf = GdkPixbuf.Pixbuf.new_from_file(path)
            else:
                data = subprocess.run(
                    ["cliphist", "decode", row.item_id],
                    capture_output=True,
                    check=True,
                ).stdout
                loader = GdkPixbuf.PixbufLoader()
                # scale while decoding instead of afterwards
                loader.connect(
                    "size-prepared",
                    lambda ldr, _w, _h: ldr.set_size(THUMB_WIDTH, THUMB_HEIGHT),
                )
                loader.write(data)  # type: ignore
                loader.close()
                pixbuf = loader.get_pixbuf()
                os.makedirs(THUMB_DIR, mode=0o700, exist_ok=True)
                pixbuf.savev(path, "png", [], [])
            GLib.idle_add(self._show_thumbnail, row, pixbuf)
        except Exception as exc:
            logger.warning(f"thumbnail failed for {row.item_id}: {exc}")

    def _show_thumbnail(self, row: ClipboardButton, pixbuf: GdkPixbuf.Pixbuf):
        if self._rows.get(row.line) is row:  # still part of the history
            row.set_thumbnail(pixbuf)
        return False

    def toggle_window(self):
        """Toggle the visibility of the clipboard history window."""
        if self.is_hidden:
            self.is_hidden = False
            self._limit = PAGE_SIZE
            self.search_box.set_text("")
            self.scrolled_window.get_vadjustment().set_value(0)
            self.show()  # previous rows appear at once
            self._executor.submit(self._fetch_list)
            self._queue_check()
        else:
            self.is_hidden = True
            self.hide()
            # pick up what was just copied, ready for the next opening
            GLib.timeout_add(500, self._preload)