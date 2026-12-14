"""holds the network widget shown in bar."""

from fabric.utils.helpers import exec_shell_command_async
from fabric.widgets.box import Box
from fabric.widgets.button import Button
from fabric.widgets.entry import Entry
from fabric.widgets.eventbox import EventBox
from fabric.widgets.label import Label
from fabric.widgets.revealer import Revealer
from gi.repository import Gdk, GLib  # type: ignore
from loguru import logger

from custom_widgets.animated_popup_window import AnimatedPopupWindow as PopupWindow
from services.network_service import EthernetService, NetworkService, WifiService
from utils.popup_manager import popup_manager


class NetworkWidget(Box):
    """A Fabric widget displaying network type & strength using JetBrainsMono Nerd Font glyphs.
    Polls ActiveConnections via NetworkManager for both Wi-Fi and Ethernet.
    """

    def __init__(self, window, interval=1, **kwargs):
        super().__init__(**kwargs)

        self.interval = interval
        self.window = window
        self.networks = []
        self._scanning = False
        self.wifi_on = False
        self.ethernet_on = False
        self.connected_ssid = ""
        self.saved_connections = []
        self._service = NetworkService()
        self._ethernet_device: EthernetService | None = None
        self._wifi_device: WifiService | None = None
        self._service.connect("device_ready", self._init_device)
        self.current_tooltip = ""

        # Glyph label
        self.content = EventBox(
            on_enter_notify_event=self._on_hover,
            on_button_release_event=self.on_left_click,
        )
        self.icon = Label(name="network-icon", label="󰤯", justification="center")
        self.content.add(self.icon)
        self.add(self.content)

        self.connect("enter-notify-event", self._on_hover)
        self.connect(
            "state-flags-changed",
            lambda btn, *_: (
                (
                    btn.set_cursor("pointer")
                    if btn.get_state_flags() & 2  # type: ignore
                    else btn.set_cursor("default")
                ),
            ),
        )

        self.networks_box = Box(
            name="wifi-networks-box",
            orientation="vertical",
            spacing=4,
        )

        open_cfg = kwargs.pop(
            "open_config",
            {
                "duration_ms": 400,
                "bezier": (0.3, -0.06, 0.0, 1.02),
                "clip_mode": "rounded",
                "corner_radius": 14.0,
                "scale_from": 0.94,
                "slide_offset": 14.0,
                "reverse_on_close": True,
            },
        )
        close_cfg = kwargs.pop(
            "close_config",
            {
                "duration_ms": 250,
                "bezier": (0.4, 0.0, 1.0, 1.0),
                "clip_mode": "rounded",
                "corner_radius": 14.0,
                "scale_from": 1.0,
                "scale_to": 0.95,
                "slide_offset": 10.0,
                "fade": True,
            },
        )

        # Popup window
        self.networks_popup = PopupWindow(
            parent=self.window,
            pointing_to=self,
            origin="top",
            open_config=open_cfg,
            close_config=close_cfg,
            hide_on_close_complete=True,
            title="fabric-networks-popup",
            name="networks-overlay-window",
            layer="top",
            type="popup",
            anchor="top",
            visible=False,
            v_expand=False,
            h_expand=False,
            keyboard_mode="on_demand",
        )
        self.networks_popup.add(self.networks_box)
        self.networks_box.show_all()

        self._auto_hide_timer = None
        self._is_hovering = False

        self.content.add_events(
            Gdk.EventMask.ENTER_NOTIFY_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK
        )
        self.networks_popup.add_events(
            Gdk.EventMask.ENTER_NOTIFY_MASK
            | Gdk.EventMask.LEAVE_NOTIFY_MASK
            | Gdk.EventMask.POINTER_MOTION_MASK
        )

        self.networks_popup.connect("enter-notify-event", self._on_popup_enter)
        self.networks_popup.connect("leave-notify-event", self._on_popup_leave)
        self.networks_popup.connect("motion-notify-event", self._on_popup_motion)

    def _init_device(self):
        logger.debug("device ready initialising")
        self._ethernet_device = self._service.ethernet_device
        self._wifi_device = self._service.wifi_device
        if self._wifi_device is not None:
            self._wifi_device.connect("scanning", self._scanning_handler)
            self._wifi_device.connect("scan_complete", self._scan_complete_handler)
            self._wifi_device.connect("network_change", self._refresh)
            self._wifi_device.connect("enabled", self._wifi_enabled)
            self._wifi_device.connect("disabled", self._wifi_disabled)
            self.wifi_on = self._wifi_device.wireless_enabled
        if self._ethernet_device is not None:
            self._ethernet_device.connect("enabled", self._ethernet_enabled)
            self._ethernet_device.connect("changed", self._refresh)
        self._refresh()

    def _ethernet_enabled(self, is_enabled: bool):
        self.ethernet_on = is_enabled
        self._refresh()

    def _wifi_enabled(self):
        self.wifi_on = True
        self._refresh()

    def _wifi_disabled(self):
        self.wifi_on = False
        self._refresh()

    def _scanning_handler(self):
        self._scanning = True

    def _scan_complete_handler(self):
        self._scanning = False

    def _on_popup_enter(self, *_):
        """Called when mouse enters the popup."""
        self._is_hovering = True
        self._cancel_auto_hide_timer()
        return False

    def _on_popup_motion(self, *_):
        """Cancel pending hide while moving inside the popup."""
        self._is_hovering = True
        if self._auto_hide_timer is not None:
            self._cancel_auto_hide_timer()
        return False

    def _on_popup_leave(self, _widget, event):
        """Called when mouse leaves the popup."""
        if getattr(event, "detail", None) == Gdk.NotifyType.INFERIOR:
            return False
        self._is_hovering = False
        self._start_auto_hide_timer()
        return False

    def _start_auto_hide_timer(self):
        """Start the auto-hide timer (1.5 seconds)."""
        self._cancel_auto_hide_timer()
        self._auto_hide_timer = GLib.timeout_add(1500, self._auto_hide_popup)

    def _cancel_auto_hide_timer(self):
        """Cancel the auto-hide timer if it exists."""
        if self._auto_hide_timer:
            GLib.source_remove(self._auto_hide_timer)
            self._auto_hide_timer = None

    def _auto_hide_popup(self):
        """Hide the popup automatically (called by timer)."""
        if not self._is_hovering and self.networks_popup.get_visible():
            self.networks_popup.hide_animated()
            popup_manager.request_hide(self.networks_popup, self)

        self._auto_hide_timer = None
        return False  # Don't repeat timer

    def on_left_click(self, _, event):
        """Handle click events."""
        if event.button == Gdk.BUTTON_PRIMARY:  # type: ignore
            self._toggle_networks_popup()

    def _toggle_networks_popup(self):
        """Toggle the networks popup."""
        if not self.wifi_on:
            return

        if self.networks_popup.get_visible():
            self._cancel_auto_hide_timer()
            self._is_hovering = False
            self.networks_popup.hide_animated()
            popup_manager.request_hide(self.networks_popup, self)
        else:
            if self._wifi_device is not None:
                self._wifi_device.trigger_scan()
                self._get_saved_connections_async()

            self._on_popup_enter()
            self._populate_networks_ui()
            popup_manager.request_show(self.networks_popup, self)

    def _populate_networks_ui(self):
        """Populate networks UI (called on main thread)."""
        if self._wifi_device is None:
            logger.exception("Wifi not available")
            return
        self.networks = self._wifi_device.list_all_network()
        logger.debug(f"Updating networks list, {len(self.networks)} networks available")
        logger.debug(self.networks)

        for child in self.networks_box.children:
            self.networks_box.remove(child)

        if not self._wifi_device.wireless_enabled:
            logger.debug("Wifi is Off or not available")
            no_networks = Label(name="wifi-no-networks", label="Wifi is Off")
            self.networks_box.add(no_networks)
            self.networks_box.show_all()
            return

        if len(self.networks) == 0 or self._scanning:
            logger.debug("No networks found, showing message")
            no_networks = Label(
                name="wifi-no-networks", label="🔄 Scanning for networks..."
            )
            self.networks_box.add(no_networks)
            self.networks_box.show_all()
            return

        # Add network buttons (limit to 8)
        network_containers = self._create_network_containers()
        self.networks_box.children = network_containers
        self.networks_box.show_all()

    def _on_connections_complete(self, result):
        try:
            stdout = result

            saved_ssids = []
            if stdout:
                for line in stdout.strip().split("\n"):
                    if not line:
                        continue
                    parts = line.split(":")
                    if len(parts) >= 2 and parts[1] == "802-11-wireless":
                        saved_ssids.append(parts[0])
            self.saved_connections.extend(saved_ssids)
            self._populate_networks_ui()

        except Exception as e:
            logger.exception(f"Failed to parse connections: {e}")

    def _on_connections_received(self):
        self._populate_networks_ui()

    def _get_saved_connections_async(self):
        """Get saved connections asynchronously."""
        try:
            self.saved_connections = []
            exec_shell_command_async(
                ["nmcli", "-t", "-f", "NAME,TYPE", "connection", "show"],
                self._on_connections_complete,
            )
        except Exception as e:
            logger.exception(f"Failed to get connections async: {e}")
            self._on_connections_received()

    def _create_network_containers(self):
        network_containers = []
        for network in self.networks[:8]:
            try:
                ssid, signal, is_secure = self._get_network_details(network)

                logger.debug(f"Processing network: {ssid}, secure: {is_secure}")
                if ssid == "":
                    continue
                is_saved = ssid in self.saved_connections
                # Create network container
                network_container, network_button = self._create_network_container(
                    ssid, signal, is_secure, is_saved
                )
                # Add password entry if network is secured and not saved
                logger.debug(f"ssid:{ssid}" + f"is_saved: {is_saved}")
                logger.debug(self.saved_connections)
                if not is_saved:
                    self._add_password_entry_box(
                        ssid, is_secure, network_container, network_button
                    )

                network_containers.append(network_container)
                logger.debug(f"Added network button for: {ssid}")

            except Exception as e:
                logger.exception(f"Error adding network {network}: {e}")
                continue
        return network_containers

    def _get_network_details(self, network):
        ssid = network.get("ssid", "")
        signal = network.get("strength", 0)
        is_secure = bool(network.get("security", ""))
        return ssid, signal, is_secure

    def _add_password_entry_box(self, *args):
        ssid, is_secure, network_container, network_button = args

        if is_secure:
            password_box = Box(
                name="wifi-password-box",
                orientation="horizontal",
                spacing=4,
                h_align="start",
            )

            password_entry = Entry(
                name="wifi-password-entry",
                placeholder_text="Password",
                password=True,
                h_expand=True,
            )
            password_entry.get_style_context().add_class("wifi-password-entry")
            password_entry.connect(
                "activate",
                lambda entry, s=ssid: self._connect_to_network(
                    s, password_entry.get_text()
                ),
            )

            cancel_btn = Button(
                name="wifi-password-cancel",
                label="✕",
                on_clicked=lambda btn, container=network_container: (
                    self._hide_password_entry(container)
                ),
            )

            password_box.children = [password_entry, cancel_btn]

            password_revealer = Revealer(
                name="wifi-password-revealer",
                transition_type="slide-down",
                transition_duration=200,
                child_revealed=False,
            )
            password_revealer.add(password_box)

            network_container.add(password_revealer)

            # Store revealer reference on the button for later access
            network_button.password_revealer = password_revealer
            network_button.password_entry = password_entry

    def _create_network_container(self, ssid, signal, is_secure, is_saved):
        network_container = Box(
            name="wifi-network-container",
            orientation="vertical",
            spacing=2,
        )

        # Create network button
        lock_icon = ""
        label = f"{lock_icon} {ssid} ({signal}%)"

        network_button = Button(
            name="wifi-network-available",
            label=label,
            h_align="start",
            on_clicked=lambda btn, s=ssid, sec=is_secure, saved=is_saved: (
                self._handle_network_click(s, sec, saved, btn)
            ),
        )
        network_button.connect(
            "state-flags-changed",
            lambda btn, *_: (
                (
                    btn.set_cursor("pointer")
                    if btn.get_state_flags() & 2  # type: ignore
                    else btn.set_cursor("default")
                ),
            ),
        )

        network_container.add(network_button)
        return network_container, network_button

    def _handle_network_click(self, ssid, is_secure, is_saved, button):
        """Handle network button click."""
        logger.debug(f"Network clicked: {ssid}, secure: {is_secure}, saved: {is_saved}")

        if not is_secure:
            # Open network - connect directly
            self._connect_to_network(ssid, None)
        else:
            if is_saved:
                self._connect_to_network(ssid, None)
                logger.debug(f"attempting to connect to {ssid}")
            if hasattr(button, "password_revealer"):
                # Hide all other password entries first
                self._hide_all_password_entries()
                # Show this network's password entry
                button.password_revealer.set_reveal_child(True)

    def _hide_all_password_entries(self):
        """Hide all password entry revealers."""
        for container in self.networks_box.children:
            if hasattr(container, "children"):
                for child in container.children:
                    if isinstance(child, Button) and hasattr(
                        child, "password_revealer"
                    ):
                        child.password_revealer.set_reveal_child(False)

    def _hide_password_entry(self, container):
        """Hide password entry for a specific container."""
        for child in container.children:
            if isinstance(child, Button) and hasattr(child, "password_revealer"):
                child.password_revealer.set_reveal_child(False)

    def _connection_attempt_callback(self, output) -> bool:
        if "successfully" in output:
            assert self._wifi_device is not None
            exec_shell_command_async(
                f'notify-send "Network Updated" "Successfully connected to {self._wifi_device.ssid}"'
            )
            GLib.idle_add(self.networks_popup.hide_animated)
            GLib.idle_add(popup_manager.request_hide, self.networks_popup, self)
            return True
        return False

    def _connect_to_network(self, ssid, password):
        """Connect to a network with optional password."""
        logger.debug(
            f"Connecting to {ssid} with {'<actual password>' if password else 'no password'}"
        )
        if self._wifi_device is not None:
            self._wifi_device.connect_to_ssid(
                ssid=ssid, password=password, callback=self._connection_attempt_callback
            )

    def _on_hover(self, *_):
        self._refresh()
        self.icon.set_tooltip_text(self.current_tooltip)
        return False

    def _refresh(self):
        status, strength, tooltip = self._get_active_connection_info()
        self.current_tooltip = tooltip or "Network"
        glyph = self._map_glyph(status, strength)
        self.icon.set_label(glyph)

    def _get_active_connection_info(self):
        """Get active connection info with minimal D-Bus calls."""
        tooltip = ""
        status = ""
        strength = None
        if self._wifi_device is not None:
            status = "wifi"
            strength = None
            ip = self._wifi_device.ip
            if self._wifi_device.wireless_enabled:
                strength = self._wifi_device.strength
                tooltip += (
                    f"Wi-Fi: {self._wifi_device.ssid}\nIP: {ip}\nStrength: {strength}%"
                )
                return status, strength, tooltip
            else:
                status = "off"
                tooltip += "Wifi disabled\n"
                strength = 0
        if self._ethernet_device is not None:
            status = "ethernet"
            interface = self._ethernet_device.interface_type
            ip = self._ethernet_device.ip
            if interface == "usb":
                status = "tether"
            tooltip += f"Ethernet:\nInterface: {interface}\nIP: {ip}"

        if status == "":
            return "none", None, "No Network devices found"
        else:
            return status, strength, tooltip

    def _map_glyph(self, status: str, strength: int | None) -> str:
        """Maps connection status and signal strength to JetBrainsMono Nerd Font glyphs."""
        wifi = {"empty": "󰤯", "low": "󰤟", "medium": "󰤢", "high": "󰤥", "full": "󰤨"}
        eth = "󰈀"
        usb = ""
        off = "󰤭"
        logger.debug(f"status: {status}")
        logger.debug(f"strength: {strength}")
        if status == "wifi" and strength is not None and self.wifi_on:
            if strength < 25:
                lvl = "empty"
            elif strength < 50:
                lvl = "low"
            elif strength < 75:
                lvl = "medium"
            elif strength < 95:
                lvl = "high"
            else:
                lvl = "full"
            glyph = wifi.get(lvl, off)
            return glyph
        if status == "ethernet":
            return eth
        if status == "tether":
            return usb
        return off
