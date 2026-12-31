"""Brightness OSD that appears when brightness changes."""

from fabric.utils import remove_handler
from fabric.widgets.box import Box
from fabric.widgets.label import Label
from fabric.widgets.wayland import WaylandWindow as Window
from gi.repository import GLib  # type: ignore
from loguru import logger

from custom_widgets.animated_revealer import AnimatedRevealerBox as Revealer
from custom_widgets.animated_scale import AnimatedScale
from services.brightness_service import BrightnessService
from utils.monitor import get_monitor_info


class BrightnessOSD(Window):
    """Brightness OSD that appears when brightness changes.

    It listens to the BrightnessService for changes and shows an OSD with the current
    brightness level. It automatically hides after a few seconds.
    """

    def __init__(self, monitor_id=0, **kwargs):
        self.device_type, self.hardware_id = get_monitor_info(monitor_id)
        logger.info(
            f"BrightnessOSD initialized for {self.device_type} with ID {self.hardware_id}, monitor_id={monitor_id}"
        )

        super().__init__(
            layer="top",
            title="brightness_osd",
            name="brightness-osd-window",
            anchor="bottom right",
            type="popup",
            pass_through=True,
            exclusivity="none",
            all_visible=False,
            monitor=monitor_id,
            **kwargs,
        )

        self.is_closing = False
        self.last_revealer_handler = None
        self.last_window_handler = None
        self._last_val = -1
        self._reveal_requested = False

        self.service = BrightnessService()
        self.icon = Label(name="brightness-osd-icon", label="󰃠")
        self.scale = AnimatedScale(
            name="brightness-osd-scale",
            orientation="v",
            min_value=0,
            max_value=100,
            inverted=True,
            value=0,
            h_expand=True,
            v_expand=True,
            has_origin=True,
        )

        self.box = Box(
            name="brightness-osd-box",
            orientation="vertical",
            spacing=10,
            children=[self.scale, self.icon],
        )

        self.revealer = Revealer(
            child=self.box,
            name="brightness-osd-revealer",
            origin="bottom right",
            child_revealed=False,
            open_config={
                "spring": None,
                "bezier": (0.3, -0.06, 0, 1.02),
                "duration_ms": 250,
                "scale_from": 0.78,
                "slide_offset": 28.0,
                "corner_radius": 12.0,
                "fade": False,
                "reverse_on_close": True,
            },
        )

        self.add(self.revealer)
        self.service.connect("changed", self._on_brightness_changed)
        self.hide()

    def _clear_timers(self):
        if self.last_revealer_handler is not None:
            remove_handler(self.last_revealer_handler)
            self.last_revealer_handler = None
        if self.last_window_handler is not None:
            remove_handler(self.last_window_handler)
            self.last_window_handler = None

    def _on_brightness_changed(self, _, dev_type, dev_id, value):
        logger.debug(
            f"BrightnessOSD received change signal: dev_type={dev_type}, dev_id={dev_id}, value={value}, expected_type={self.device_type}, expected_id={self.hardware_id}"
        )
        if dev_type != self.device_type or str(dev_id) != str(self.hardware_id):
            return

        if value == self._last_val:
            return

        self._last_val = value
        self._show_popup()
        self.scale.animate_value(value)
        self._hide_popup()

    def _hide_revealer_timeout(self):
        self.last_revealer_handler = None
        self._reveal_requested = False
        self.revealer.set_reveal_child(False)
        return False

    def _hide_window_timeout(self):
        self.last_window_handler = None
        self.is_closing = False
        self.hide()
        return False

    def _hide_popup(self):
        self._clear_timers()
        self.is_closing = True
        self.last_revealer_handler = GLib.timeout_add(2500, self._hide_revealer_timeout)
        self.last_window_handler = GLib.timeout_add(2850, self._hide_window_timeout)

    def _show_popup(self):
        self._clear_timers()
        self.is_closing = False
        if not self.get_visible():
            self.show_all()
        # Only start the open animation once; repeat calls would restart it.
        if not self._reveal_requested:
            self._reveal_requested = True
            self.revealer.set_reveal_child(True)
