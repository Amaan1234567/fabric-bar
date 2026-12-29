"""Holds the battery module that shows the current battery percentage
and also extra details in tooltip.
"""

import colorsys
import html

from fabric.widgets.box import Box
from fabric.widgets.label import Label
from gi.repository import Gdk, Gtk
from loguru import logger

from services.system_service import SystemService, UPowerDevice, UPowerDeviceState

_STATE_CLASSES = ("battery-charging", "battery-discharging", "battery-full-state")
_PROVIDER_KEY = "_battery_color_provider"


def _color_for(percent: float, primary: Gdk.RGBA) -> Gdk.RGBA:
    """Shift the hue from red (0%) to the primary color's hue (100%)."""
    t = max(0.0, min(1.0, percent / 100.0))
    hue, light, sat = colorsys.rgb_to_hls(primary.red, primary.green, primary.blue)
    # Signed distance from red, going the short way round the color wheel.
    offset = (hue + 0.5) % 1.0 - 0.5
    r, g, b = colorsys.hls_to_rgb((offset * t) % 1.0, light, sat)
    return Gdk.RGBA(r, g, b, primary.alpha)


def set_battery_color(
    widget: Gtk.Widget, percent: float | None, primary: Gdk.RGBA | None = None
) -> None:
    """Apply the blended color, or pass None to fall back to the stylesheet."""
    ctx = widget.get_style_context()

    old = getattr(widget, _PROVIDER_KEY, None)
    if old is not None:
        ctx.remove_provider(old)
        setattr(widget, _PROVIDER_KEY, None)

    if percent is None or primary is None:
        return

    color = _color_for(percent, primary)
    provider = Gtk.CssProvider()
    provider.load_from_data(f"* {{ color: {color.to_string()}; }}".encode())  # type: ignore
    ctx.add_provider(provider, Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)  # type: ignore
    setattr(widget, _PROVIDER_KEY, provider)


class BatteryWidget(Box):
    """Battery widget whose color is derived from the theme's primary color."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)

        self.service = SystemService()
        self.glyph_label = Label(name="battery-glyph", label="󰠠")
        self.percent_label = Label(name="battery-percent", label="100%")

        self.add(self.glyph_label)
        self.add(self.percent_label)

        self.service.battery_info_update.connect(self._on_battery_info_update)
        # The box is never overridden, so its CSS color is always the live primary.
        # This fires when the stylesheet is first applied and on every theme change.
        self.get_style_context().add_class("battery-widget")
        self.connect("style-updated", self._on_battery_info_update)
        self._refresh()
        # from gi.repository import GLib
        # GLib.timeout_add(100, self._test_sweep)

    def refresh_theme(self) -> None:
        self._refresh()

    def _on_battery_info_update(self, *_) -> None:
        self._refresh()

    def _set_classes(self, widget: Gtk.Widget, classes: tuple[str, ...]) -> None:
        ctx = widget.get_style_context()
        for cls in _STATE_CLASSES:
            ctx.remove_class(cls)
        for cls in classes:
            ctx.add_class(cls)

    def _refresh(self) -> bool:
        device: UPowerDevice | None = getattr(
            self.service.power, "primary_battery", None
        )
        if device is None:
            self.glyph_label.set_label("󰂑")
            self.percent_label.set_label("")
            for lbl in (self.glyph_label, self.percent_label):
                self._set_classes(lbl, ())
                set_battery_color(lbl, None)
                lbl.set_tooltip_text("No Battery Detected")
            return True

        percent = device.percentage
        health = self._compute_health(device)
        plugged_in = self.service.power.is_plugged_in
        charging = plugged_in or device.state in (
            UPowerDeviceState.CHARGING,
            UPowerDeviceState.PENDING_CHARGE,
            UPowerDeviceState.FULLY_CHARGED,
        )

        if device.state == UPowerDeviceState.FULLY_CHARGED or (
            charging and percent > 99
        ):
            status = "fully-charged"
            secs = 0
            state_cls = "battery-full-state"
        elif charging:
            status = "charging"
            secs = device.time_to_full
            state_cls = "battery-charging"
        elif device.state == UPowerDeviceState.DISCHARGING:
            status = "discharging"
            secs = device.time_to_empty
            state_cls = "battery-discharging"
        else:
            status = device.state.name.lower().replace("_", "-")
            secs = (
                device.time_to_empty
                if device.time_to_empty > 0
                else device.time_to_full
            )
            state_cls = "battery-discharging"

        glyph = self._map_glyph(percent, charging)
        self.glyph_label.set_label(glyph)
        self.percent_label.set_label(f"{percent:.0f}%")

        ctx = self.get_style_context()
        primary = ctx.get_color(ctx.get_state())  # type: ignore
        for lbl in (self.glyph_label, self.percent_label):
            self._set_classes(lbl, (state_cls,))
            # While charging, show the plain primary color.
            set_battery_color(
                lbl, None if state_cls == "battery-charging" else percent, primary
            )

        time_left = self._format_time(secs, status)
        voltage_line = f"<tt>{device.voltage:.2f} V</tt>" if device.voltage > 0 else ""
        tooltip = self._make_tooltip(status, percent, time_left, health, voltage_line)
        self.glyph_label.set_tooltip_markup(tooltip)
        self.percent_label.set_tooltip_markup(tooltip)
        return True

    def _compute_health(self, device: UPowerDevice) -> str:
        if device.energy_full > 0 and device.energy_full_design > 0:
            health_pct = (device.energy_full / device.energy_full_design) * 100
            return f"{health_pct:.1f}%"
        if device.capacity > 0:
            return f"{device.capacity:.1f}%"
        return "Unknown"

    def _map_glyph(self, percent: float, charging: bool) -> str:
        if charging:
            return "󰠠"
        # Nerd Font battery icons, empty to full.
        glyphs = ["\uf244", "\uf243", "\uf242", "\uf241", "\uf240"]
        index = min(int(percent // 20), 4)
        return glyphs[index]

    def _format_time(self, secs: int, status: str) -> str:
        if status == "fully-charged":
            return " "
        if secs <= 0:
            logger.warning("UPower reported no time estimate (0s)")
            return "Unknown"
        hours = secs // 3600
        minutes = (secs % 3600) // 60
        return f"{hours}h {minutes}m"

    def _test_sweep(self) -> bool:
        ctx = self.get_style_context()
        primary = ctx.get_color(ctx.get_state())  # type: ignore
        self._test_percent = (getattr(self, "_test_percent", -1) + 1) % 101
        self.percent_label.set_label(f"{self._test_percent}%")
        for lbl in (self.glyph_label, self.percent_label):
            set_battery_color(lbl, self._test_percent, primary)
        return True  # keep repeating

    def _make_tooltip(
        self, state: str, percent: float, time: str, health: str, voltage: str
    ) -> str:
        percent_str = f"{percent:.0f}%"
        safe_health = html.escape(health)
        safe_time = html.escape(time)
        voltage_markup = f"<b>Voltage:</b> <tt>{voltage}</tt>" if voltage else ""

        if state == "charging":
            lines = [
                "<b>Charging</b>",
                f"<b>Level:</b> {percent_str}",
                f"<b>Time to Full:</b> <tt>{safe_time}</tt>",
                f"<b>Health:</b> {safe_health}",
            ]
        elif state == "discharging":
            lines = [
                "<b>On Battery</b>",
                f"<b>Level:</b> {percent_str}",
                f"<b>Time Left:</b> <tt>{safe_time}</tt>",
                f"<b>Health:</b> {safe_health}",
            ]
        elif state == "fully-charged":
            lines = [
                "<b>Fully Charged</b>",
                f"<b>Level:</b> {percent_str}",
                f"<b>Health:</b> {safe_health}",
            ]
        else:
            lines = [
                f"<b>Status:</b> {html.escape(state.capitalize())}",
                f"<b>Level:</b> {percent_str}",
                f"<b>Health:</b> {safe_health}",
            ]

        if voltage_markup:
            lines.append(voltage_markup)

        return "\n".join(lines)
