"""holds cava widget."""

import configparser
import ctypes
import math
import os
import re
import signal
import struct
import subprocess

from fabric.utils import get_relative_path
from fabric.widgets.box import Box
from fabric.widgets.overlay import Overlay
from gi.repository import Gdk, GLib, Gtk  # type: ignore
from loguru import logger

DEFAULT_CAVA_HEIGHT = 24  # up from 20; tune to taste


class CavaWidget(Box):
    def __init__(
        self,
        height: int = DEFAULT_CAVA_HEIGHT,
        max_bar_height: int | None = None,
        **kwargs,
    ):
        super().__init__(
            orientation="v",
            size=2,
            spacing=4,
            name="cava",
            visible=True,
            all_visible=True,
            **kwargs,
        )
        self.bars = 14
        renderer = SpectrumRender(height=height, max_bar_height=max_bar_height)
        self.add(renderer.get_spectrum_box())


def get_bars(file_path):
    config = configparser.ConfigParser()
    config.read(file_path)
    return 14


CAVA_CONFIG = get_relative_path("../config/cavalcade/cava.ini")

bars = get_bars(CAVA_CONFIG)


def set_death_signal():
    """Set the death signal of the child process to SIGTERM so that if the parent
    process is killed, the child (cava) is automatically terminated.
    """
    libc = ctypes.CDLL("libc.so.6")
    PR_SET_PDEATHSIG = 1
    libc.prctl(PR_SET_PDEATHSIG, signal.SIGTERM)


def _add_rounded_rect(cr, x: float, y: float, w: float, h: float, r: float) -> None:
    if w <= 0.0 or h <= 0.0:
        return
    r = max(0.0, min(r, w * 0.5, h * 0.5))
    if r <= 0.0:
        cr.rectangle(x, y, w, h)
        return
    deg = math.pi / 180.0
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -90.0 * deg, 0.0)
    cr.arc(x + w - r, y + h - r, r, 0.0, 90.0 * deg)
    cr.arc(x + r, y + h - r, r, 90.0 * deg, 180.0 * deg)
    cr.arc(x + r, y + r, r, 180.0 * deg, 270.0 * deg)
    cr.close_path()


class Cava:
    """CAVA wrapper.
    Launch cava process with certain settings and read output.
    """

    NONE = 0
    RUNNING = 1
    RESTARTING = 2
    CLOSING = 3

    def __init__(self, mainapp):
        self.bars = 14
        self.path = "/tmp/cava.fifo"

        self.cava_config_file = "modules/cava/cava_config"
        self.data_handler = mainapp.draw.update
        self.command = ["cava", "-p", self.cava_config_file]
        self.state = self.NONE
        self.process = None

        self.env = dict(os.environ)
        self.env["LC_ALL"] = "en_US.UTF-8"  # not sure if it's necessary

        is_16bit = True
        self.byte_type, self.byte_size, self.byte_norm = (
            ("H", 2, 65535) if is_16bit else ("B", 1, 255)
        )

        if not os.path.exists(self.path):
            os.mkfifo(self.path)

        self.fifo_fd = None
        self.fifo_dummy_fd = None
        self.io_watch_id = None

    def _run_process(self):
        try:
            self.process = subprocess.Popen(
                self.command,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=self.env,
                preexec_fn=set_death_signal,  # Ensure cava gets killed when the parent dies.  # noqa: PLW1509
            )
            self.state = self.RUNNING
        except Exception:
            logger.exception("Fail to launch cava")

    def _start_io_reader(self):
        # Open FIFO in non-blocking mode for reading
        self.fifo_fd = os.open(self.path, os.O_RDONLY | os.O_NONBLOCK)
        # Open dummy write end to prevent getting an EOF on our FIFO
        self.fifo_dummy_fd = os.open(self.path, os.O_WRONLY | os.O_NONBLOCK)
        self.io_watch_id = GLib.io_add_watch(
            self.fifo_fd,  # type: ignore
            GLib.IO_IN,  # type: ignore
            self._io_callback,  # type: ignore
        )

    def _io_callback(self, source, condition):
        chunk = self.byte_size * self.bars  # number of bytes for given format
        try:
            if self.fifo_fd is None:
                return False

            data = os.read(self.fifo_fd, chunk)
        except OSError as e:
            if e.errno == 11:  # EAGAIN - would block, normal for non-blocking
                return True
            elif e.errno == 9:  # EBADF - bad file descriptor
                GLib.idle_add(self.restart)
                return False
            else:
                return False
        except Exception:
            return False

        # When no data is read, do not remove the IO watch immediately.
        if len(data) < chunk:
            if len(data) == 0:
                # No data available, continue watching
                return True
            else:
                return True

        try:
            fmt = self.byte_type * self.bars  # format string for struct.unpack
            sample = [i / self.byte_norm for i in struct.unpack(fmt, data)]
            GLib.idle_add(self.data_handler, sample)
        except (struct.error, Exception):
            return True

        return True

    def _on_stop(self):
        if self.state == self.RESTARTING:
            self.start()
        elif self.state == self.RUNNING:
            self.state = self.NONE

    def start(self):
        """Launch cava."""
        self._start_io_reader()
        self._run_process()

    def restart(self):
        """Restart cava process."""
        if self.state == self.RUNNING:
            self.state = self.RESTARTING
            if self.process and self.process.poll() is None:
                self.process.kill()
        elif self.state == self.NONE:
            self.start()

    def close(self):
        """Stop cava process."""
        self.state = self.CLOSING

        # Stop IO watch first
        if self.io_watch_id:
            GLib.source_remove(self.io_watch_id)
            self.io_watch_id = None

        # Close file descriptors safely
        if self.fifo_fd is not None:
            try:
                os.close(self.fifo_fd)
            except OSError:
                pass
            finally:
                self.fifo_fd = None

        if self.fifo_dummy_fd is not None:
            try:
                os.close(self.fifo_dummy_fd)
            except OSError:
                pass
            finally:
                self.fifo_dummy_fd = None

        # Kill process if still running
        if self.process and self.process.poll() is None:
            try:
                self.process.kill()
                self.process.wait(timeout=2.0)  # Wait up to 2 seconds
            except subprocess.TimeoutExpired:
                self.process.kill()
            except Exception:
                pass

        # Remove FIFO file
        if os.path.exists(self.path):
            try:
                os.remove(self.path)
            except OSError:
                pass


class AttributeDict(dict):
    """Dictionary with keys as attributes. Does nothing but easy reading."""

    def __getattr__(self, attr):
        return self.get(attr, 3)

    def __setattr__(self, attr, value):
        self[attr] = value


class Spectrum:
    """Spectrum drawing."""

    DEFAULT_RGBA = (0.647, 0.784, 1.0, 1.0)

    def __init__(
        self, height: int = DEFAULT_CAVA_HEIGHT, max_bar_height: int | None = None
    ):
        self.silence_value = 0
        self.audio_sample = []
        self.color: tuple[float, float, float, float] = self.DEFAULT_RGBA
        self._cached_color: tuple[float, float, float, float] | None = None
        self._color_file_mtime = 0.0

        self.area = Gtk.DrawingArea()
        self.area.set_visible(True)
        self.area.connect("draw", self.redraw)
        self.area.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)  # type: ignore

        self.sizes = AttributeDict()
        self.sizes.area = AttributeDict()
        self.sizes.bar = AttributeDict()

        self.silence = 10
        self.height = height
        self.max_height = (
            max_bar_height if max_bar_height is not None else max(16, height - 4)
        )
        self.area.set_size_request(-1, self.height)
        self.area.connect("configure-event", self.size_update)
        self.color_update()

    @staticmethod
    def _extract_hex_color(content: str) -> str | None:
        patterns = (
            r"@define-color\s+background\s+(#[0-9a-fA-F]{6})\b",
            r"--background\s*:\s*(#[0-9a-fA-F]{6})\b",
        )
        for pattern in patterns:
            match = re.search(pattern, content)
            if match:
                return match.group(1)
        return None

    @staticmethod
    def _hex_to_rgba(hex_string: str) -> tuple[float, float, float, float]:
        red = int(hex_string[1:3], 16) / 255.0
        green = int(hex_string[3:5], 16) / 255.0
        blue = int(hex_string[5:7], 16) / 255.0
        return (red, green, blue, 1.0)

    def is_silence(self, value):
        """Check if volume level critically low during last iterations."""
        self.silence_value = 0 if value > 0 else self.silence_value + 1
        return self.silence_value > self.silence

    def update(self, data):
        """Audio data processing."""
        self.color_update_cached()
        self.audio_sample = data
        if not self.is_silence(self.audio_sample[0]):
            self.area.queue_draw()
        elif self.silence_value == (self.silence + 1):
            self.audio_sample = [0] * self.sizes.number
            self.area.queue_draw()

    def redraw(self, widget, cr):
        """Draw spectrum graph clipped to a rounded box, shifted slightly down."""
        area_w = float(self.sizes.area.width or widget.get_allocated_width())
        area_h = float(self.sizes.area.height or widget.get_allocated_height())
        if area_w <= 0.0 or area_h <= 0.0:
            return

        y_offset = 0.0  # bump to 4.0–5.0 if you want it even lower
        box_radius = min(area_h * 0.5, 3.0)

        cr.save()
        _add_rounded_rect(cr, 0.0, 0.0, area_w, area_h, box_radius)
        cr.clip()

        rgba = self.color or self._cached_color or self.DEFAULT_RGBA
        cr.set_source_rgba(*rgba)  # type: ignore
        dx = 0.0
        center_y = area_h + y_offset

        for value in self.audio_sample:
            width = self.sizes.area.width / self.sizes.number - self.sizes.padding
            height = min(self.sizes.area.height * value, float(self.max_height))
            cr.rectangle(dx, center_y - height, width, height * 2.0)
            cr.close_path()
            dx += width + self.sizes.padding

        cr.fill()
        cr.restore()

    def size_update(self, *args):
        """Update drawing geometry."""
        self.sizes.number = bars
        self.sizes.padding = 0
        self.sizes.zero = 0

        self.sizes.area.width = self.area.get_allocated_width()
        self.sizes.area.height = self.area.get_allocated_height() - 2

        tw = self.sizes.area.width - self.sizes.padding * (self.sizes.number - 1)
        self.sizes.bar.width = max(int(tw / self.sizes.number), 1)
        self.sizes.bar.height = self.sizes.area.height

    def color_update_cached(self):
        """Set drawing color with caching to avoid file reads on every frame."""
        color_file = get_relative_path("../../styles/colors.css")
        try:
            current_mtime = os.path.getmtime(color_file)
            if current_mtime != self._color_file_mtime or self._cached_color is None:
                self._color_file_mtime = current_mtime

                with open(color_file, "r") as f:
                    content = f.read()

                hex_string = self._extract_hex_color(content)
                if hex_string:
                    logger.debug(
                        "color in hex obtained from colors.css in cava: " + hex_string
                    )
                    self._cached_color = self._hex_to_rgba(hex_string)
                elif self._cached_color is None:
                    self._cached_color = self.DEFAULT_RGBA

            self.color = self._cached_color
        except Exception as e:
            logger.exception(e)
            if self._cached_color is None:
                self._cached_color = self.DEFAULT_RGBA
            self.color = self._cached_color

    def color_update(self):
        """Set drawing color according to current settings by reading background color from CSS."""
        color_file = get_relative_path("../../styles/colors.css")
        try:
            with open(color_file, "r") as f:
                content = f.read()

            hex_string = self._extract_hex_color(content)
            rgba = self._hex_to_rgba(hex_string) if hex_string else self.DEFAULT_RGBA
            self._color_file_mtime = os.path.getmtime(color_file)
        except Exception as e:
            logger.exception(e)
            rgba = self.DEFAULT_RGBA

        self._cached_color = rgba
        self.color = rgba


class SpectrumRender:
    def __init__(
        self,
        mode=None,
        height: int = DEFAULT_CAVA_HEIGHT,
        max_bar_height: int | None = None,
        **kwargs,
    ):
        super().__init__(**kwargs)
        self.mode = mode
        self.height = height
        self.draw = Spectrum(height=height, max_bar_height=max_bar_height)
        self.cava = Cava(self)
        self.cava.start()

    def get_spectrum_box(self):
        box = Overlay(
            h_align="center",
            v_align="center",
            visible_all=True,
            h_expand=True,
            v_expand=True,
        )
        box.set_size_request(120, self.height)
        box.add_overlay(self.draw.area)
        return box
