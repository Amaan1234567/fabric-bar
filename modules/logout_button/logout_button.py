"""holds the logout button and its associated popup."""

from fabric.widgets.box import Box
from fabric.widgets.button import Button
from fabric.widgets.eventbox import EventBox
from gi.repository import GLib  # type: ignore


from custom_widgets.animated_popup_window import AnimatedPopupWindow as PopupWindow


class LogoutPopup(PopupWindow):
    """popup for logout options."""

    def __init__(self, parent, pointing_to, **kwargs):

        open_cfg = kwargs.pop(
                    "open_config",
                    {
                        "duration_ms": 450,
                        "bezier": (0.22, 1.25, 0.36, 1.0),
                        "clip_mode": "rounded",
                        "corner_radius": 12.0,
                        "scale_from": 0.84,
                        "slide_offset": 24.0,
                        "fade": False,
                        "reverse_on_close": True,
                    },
                )

        super().__init__(
            parent=parent,
            pointing_to=pointing_to,
             origin="top-right",
                        open_config=open_cfg,
            layer="top",
            type="popup",
            margin="15 0 0 0",
            title="logout_popup",
            visible=False,
            **kwargs,
        )

        self._auto_hide_timer = None
        self._is_hovering = False

        self.box = Box(
            name="logout-box",
            orientation="vertical",
            spacing=5,
            children=[
                Button(
                    label="󰗽 Logout",
                    on_clicked=lambda *a: self._trigger_cmd(
                        "hyprctl dispatch 'hl.dsp.exit()'"
                    ),
                ),
                Button(
                    label="󰤄 Suspend",
                    on_clicked=lambda *a: self._trigger_cmd("systemctl suspend"),
                ),
                Button(
                    label="󰜉 Reboot",
                    on_clicked=lambda *a: self._trigger_cmd("systemctl reboot"),
                ),
                Button(
                    label=" Shutdown",
                    on_clicked=lambda *a: self._trigger_cmd("systemctl poweroff"),
                ),
                Button(
                    label="󰌾 Lock", on_clicked=lambda *a: self._trigger_cmd("hyprlock")
                ),
            ],
        )

        

        self.add(self.box)

        self.connect("enter-notify-event", self.on_popup_enter)
        self.connect("leave-notify-event", self.on_popup_leave)

    def on_popup_enter(self, *_):
        """Called when the mouse enters the popup area. Sets hovering state
        and cancels auto-hide timer.
        """
        self._is_hovering = True
        self._cancel_auto_hide_timer()

    def on_popup_leave(self, *_):
        """Called when the mouse leaves the popup area.
        Clears hovering state and starts auto-hide timer.
        """
        self._is_hovering = False
        self._start_auto_hide_timer()

    def _start_auto_hide_timer(self):
        self._cancel_auto_hide_timer()
        self._auto_hide_timer = GLib.timeout_add(1500, self._auto_hide_popup)

    def _cancel_auto_hide_timer(self):
        if self._auto_hide_timer:
            GLib.source_remove(self._auto_hide_timer)
            self._auto_hide_timer = None

    def _auto_hide_popup(self):
        if not self._is_hovering and self.get_visible():
            self.toggle_popup()
        self._auto_hide_timer = None
        return False

    def _trigger_cmd(self, cmd):
        self.toggle_popup()
        GLib.timeout_add(350, self._run_cmd, cmd)

    def _run_cmd(self, cmd):
        GLib.spawn_command_line_async(cmd)
        return False

    def toggle_popup(self):
        """Toggle the visibility of the popup with animation."""
        if self.is_visible():
            self.hide_animated()
            GLib.timeout_add(450, self.hide)
        else:
            self.show()
            self.reveal()
            self.on_popup_enter()  # Start with hover active


class LogoutButton(Box):
    """logout trigger button."""

    def __init__(self, window, **kwargs):
        super().__init__(**kwargs, name="logout-button-container")
        self.window = window
        self.button = Button(label="⏻", name="logout")
        self.content = EventBox(
            on_button_release_event=self._trigger_logout,
            on_enter_notify_event=lambda *a: self.popup.on_popup_enter(),
            on_leave_notify_event=lambda *a: self.popup.on_popup_leave(),
        )

        self.content.add(self.button)
        self.add(self.content)

        self.popup = LogoutPopup(parent=window, pointing_to=self)

    def _trigger_logout(self, *_):
        self.popup.toggle_popup()
        return True
